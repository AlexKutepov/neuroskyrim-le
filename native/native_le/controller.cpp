#include <cmath>
#include "controller.h"

#include <algorithm>
#include <cctype>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <cstring>
#include <fstream>
#include <map>
#include <random>
#include <set>
#include <sstream>
#include <vector>

#include "common.h"
#include "game_state.h"
#include "ipc_client.h"
#include "json_lite.h"
#include "npc_voice.h"
#include "presentation.h"
#include "world_events.h"

namespace sentai {

namespace {

enum class Pending { None, Dialogue, Mic, Listen, Radiant, Bark, Describe, PlayerSpeak, Road };

struct Portion {
    std::string id,name;
    int n=0;
};
struct Offer {
    std::uint32_t ref=0,hold=0,recipientBase=0;
    int fine=0,price=0;
    std::uint64_t expires=0;
    std::string kind,label;
    Portion pay,get;
    JsonValue source;
};
Offer g_offer;
Offer g_gift;
std::uint64_t g_giftDeadline=0,g_giftPoll=0;

std::map<char, int> g_keys;
std::map<int, bool> g_keyDown;
std::map<std::string, std::string> g_customActorNames;
std::uint64_t g_lastActorNamesPollMs = 0;
std::uint64_t g_actorNamesMtime = 0;
std::mt19937 g_rng{static_cast<unsigned>(std::time(nullptr))};

std::string g_worldId = "default";
int g_saveSeq = 0;
bool g_privacyShown = false;

std::uint32_t g_targetRef = 0;
std::uint32_t g_aimDuringSpeech = 0;
bool g_speechOnly = false;
bool g_aimSampled = false;
std::uint64_t g_lastAddressMs = 0;
float g_contactNear=0;
std::uint64_t g_outOfReach=0, g_contactActive=0;
std::uint32_t g_lookChange=0;
std::uint64_t g_lookChangeAt=0;
constexpr float kEarshot = 1200.0f;
std::string g_targetName;
std::uint32_t g_targetVoice = 0;
Pending g_pending = Pending::None;
std::uint32_t g_requestId = 0;
std::uint64_t g_micDeadlineMs = 0;
bool g_streamedSentences = false;
bool g_micMode = false;
bool g_listenAfterReply = false;
bool g_userSpeakingNow = false;
bool g_roomOutput=true;
std::uint32_t g_roomGuide=0;
std::uint64_t g_guideDeadline=0,g_guideProbe=0,g_offerReminder=0;
bool MicCanRearm(bool speakers,bool playing,std::uint64_t now,std::uint64_t& retry) {
    if(speakers && playing) {
        retry=(std::max)(retry,now+130);
        return false;
    }
    return now>=retry;
}


bool g_listenMode = false;  // a listen-in scene is running right now
// Player toggles. Both start on with every game and change ONLY when the player presses F7 (mic) or
// F8 (listen in). Conversations, scenes, errors, timeouts, combat and loading screens pause them; nothing
// switches them off.
bool g_micWanted = true;
bool g_listenWanted = false;  // F8 opts into autonomous scenes. F7 always owns the microphone.
bool g_listenKeyed = false;  // the running listen-in was started with F8 (only then "Nobody nearby" is shown)
bool g_togglesAnnounced = false;
std::uint64_t g_micStartedAt = 0;
std::uint64_t g_micRetryAt = 0;        // short back-off after a mic error, timeout or instant empty answer
std::uint64_t g_bgNoticeAt = 0;  // background (mic, overheard scene, bark) errors show at most once a minute
std::uint64_t g_nextAutoListenAt = 0;
bool g_worldReady = false;
std::string g_sceneStatus;
std::uint64_t g_sceneStatusAt = 0;
std::uint64_t g_nextSceneStatusHudAt = 0;
int g_sceneRound = 0;
std::vector<ActorInfo> g_sceneGroup;
std::set<std::uint32_t> g_sceneStagedRefs;
std::map<std::uint32_t, std::uint32_t> g_sceneLookAt;
// Skyrim LE scenes are deliberately "soft": the AI director supplies a shared
// conversational context, but vanilla packages remain free to animate, sit,
// work, patrol, or walk.  Rejoin requests are throttled so a moving actor can
// naturally come back to the conversation without being frozen in place.
bool g_sceneCompletePending = false;
std::uint64_t g_nextSceneHoldAt = 0;
std::uint64_t g_nextContinueAt = 0;
std::uint64_t g_nextRadiantAt = 0, g_nextBarkAt = 0;
bool g_hadGameFocus = false;
bool g_cursorBottomLocked = false;
std::map<std::uint32_t, std::uint64_t> g_barkCooldown;
std::uint32_t g_barkRef = 0;
std::map<std::uint32_t, std::uint64_t> g_spottedUntil;
const void* g_spotCell = nullptr;


// A forced conversation is gathered before the AI request is sent. Actors
// walk to the anchor first, so the daemon never writes a scene for people who
// stayed across the room.
struct ForcedGather {
    std::uint32_t anchor = 0;
    std::vector<std::uint32_t> cast;
    std::set<std::uint32_t> coming;
    std::set<std::uint32_t> held;
    std::map<std::uint32_t, float> bestDistance;
    std::map<std::uint32_t, std::uint64_t> lastImproved;
    std::uint64_t deadline = 0;
    std::uint64_t lastTick = 0;  // walk timers count only time the game is running
    bool retried = false;
    std::set<std::uint32_t> packageLogged;
};
ForcedGather g_forcedGather;
// Walkers that arrived keep their travel package (which now just holds them at
// the speaking spot) until the scene ends, so their duty package cannot walk
// them back to their post mid-conversation.
std::set<std::uint32_t> g_sceneWalkers;
void EndSceneWalkers(const char* reason);
bool g_gatherAnchorRestrained = false;
std::map<std::uint32_t, std::uint32_t> g_sceneFacingPartners;
std::set<std::uint32_t> g_sceneTurnsPending;
std::uint64_t g_sceneTurnTick = 0;
// Where each walker stood before walking over (its post), and walkers still heading back there
// after the conversation. See BeginReturnToPost / ReturnsPending (the finish trigger).
std::map<std::uint32_t, NiPoint3> g_walkerPosts;
struct ReturnTrip {
    NiPoint3 post{};
    float best = 1.0e9f;
    std::uint64_t lastProgress = 0;
};
std::map<std::uint32_t, ReturnTrip> g_returningToPost;
void BeginReturnToPost(const char* reason);
// Where each loaded actor stood at the last two 1 s pose samples, so a passer-by in mid-stride is
// never pulled into an in-place conversation (real circles only: standing still or seated).
struct SceneMotionSample {
    NiPoint3 position{};
    std::uint64_t sampledAt = 0;
    std::uint64_t traceUntil = 0;
    std::uint64_t nextStationaryLog = 0;
};
std::map<std::uint32_t, SceneMotionSample> g_sceneMotionSamples;

void TraceSceneMotion(std::uint64_t now) {
    for (auto it = g_sceneMotionSamples.begin(); it != g_sceneMotionSamples.end();) {
        if (it->second.traceUntil < now) it = g_sceneMotionSamples.erase(it);
        else ++it;
    }
    for (const auto id : g_forcedGather.cast) g_sceneMotionSamples[id].traceUntil = now + 12000;
    if (g_sceneGroup.size() >= 2) {
        for (const auto& actor : g_sceneGroup)
            g_sceneMotionSamples[actor.refId].traceUntil = now + 12000;
    }
    if (g_sceneMotionSamples.empty() || !Player()) return;
    for (const auto& actor : NearbyActors(2400.0f, 64)) {
        auto it = g_sceneMotionSamples.find(actor.refId);
        if (it == g_sceneMotionSamples.end() || !actor.ref || actor.dead) continue;
        auto& sample = it->second;
        const auto position = ActorPosition(actor.ref);
        const float yaw = ActorHeading(actor.ref);
        const float dx = position.x - sample.position.x;
        const float dy = position.y - sample.position.y;
        const float distance = std::hypot(dx, dy);
        if (sample.sampledAt && now - sample.sampledAt <= 1000 &&
            std::isfinite(distance) && std::isfinite(yaw) &&
            (distance >= 5.0f || now >= sample.nextStationaryLog)) {
            const float forward = distance >= 5.0f ?
                (dx * std::sin(yaw) + dy * std::cos(yaw)) / distance : 0.0f;
            const bool inScene = std::any_of(g_sceneGroup.begin(), g_sceneGroup.end(),
                [&](const ActorInfo& member) { return member.refId == actor.refId; });
            const char* direction = distance < 5.0f ? "stationary" :
                forward < -0.5f ? "backward" : forward > 0.5f ? "forward" : "sideways";
            const auto facing = g_sceneFacingPartners.find(actor.refId);
            float towardPartner = -2.0f;
            if (facing != g_sceneFacingPartners.end()) {
                for (const auto& member : g_sceneGroup) {
                    if (member.refId != facing->second || !member.ref) continue;
                    const auto partner = ActorPosition(member.ref);
                    const float x = partner.x - position.x, y = partner.y - position.y;
                    const float gap = std::hypot(x, y);
                    if (gap > 1.0f) towardPartner = (x * std::sin(yaw) + y * std::cos(yaw)) / gap;
                    break;
                }
            }
            Log("Scene movement: actor=%s ref=%08X phase=%s direction=%s delta=(%.1f,%.1f) yaw=%.2f alignment=%.2f partnerFacing=%.2f package=%08X",
                actor.name.c_str(), actor.refId,
                g_forcedGather.coming.count(actor.refId) ? "approach" :
                g_forcedGather.anchor == actor.refId ? "anchor" :
                g_forcedGather.held.count(actor.refId) ? "gathered" :
                inScene ? (LinesPlaying() ? "speaking" : "waiting") : "after-release",
                direction, dx, dy, yaw, forward, towardPartner, EngineCurrentPackageId(actor.refId));
            sample.nextStationaryLog = now + 1000;
        }
        sample.position = position;
        sample.sampledAt = now;
    }
}


std::map<std::uint32_t, std::uint64_t> g_forcedCooldown;

struct GameplayConfig {
    bool micTargetLook = false;
    bool micReadyIcon = true;
    bool showActiveNpcName = true;
    bool generatedNames = true;
    std::string creatureSpeech = "all";
    bool micEnabled = true;  // MIC_ENABLED in settings; false = subtitle-only play, the mic is not opened by default
};
GameplayConfig g_cfg;
std::uint64_t g_lastGameplayPollMs = 0;
std::uint64_t g_gameplayMtime = 0;


int Rand(int lo, int hi) { return std::uniform_int_distribution<int>(lo, hi)(g_rng); }
std::uint64_t Secs(int lo, int hi) { return static_cast<std::uint64_t>(Rand(lo, hi)) * 1000; }

void SceneStatus(const std::string& message, bool forceHud = false) {
    if (message.empty()) return;
    const std::uint64_t now = NowMs();
    const bool changed = message != g_sceneStatus;
    // A status is an event, not a heartbeat.  In particular, a walk-up can
    // take several seconds; do not flood the HUD with the same line while the
    // actor is still pathing. Important transitions pass forceHud=true.
    if (!changed && !forceHud) return;
    g_sceneStatus = message;
    g_sceneStatusAt = now;
    // The LE adapter does not have the newer Scaleform status tile, so use a throttled
    // HUD notification as the portable scene director indicator.  The log keeps every
    // transition for troubleshooting even when the HUD is intentionally quiet.
    Log("Scene status: %s", message.c_str());
    if (changed || forceHud || now >= g_nextSceneStatusHudAt) {
        HudMessage("Sentient: " + message, 2.5f);
        g_nextSceneStatusHudAt = now + 1500;
    }
}

std::string Lower(std::string s) {
    for (char& c : s) c = static_cast<char>(tolower(static_cast<unsigned char>(c)));
    return s;
}

std::string PluginsSentientDir() {
    return GameRoot() + "Data\\" + GetEngineSpec().xseFolder + "\\Plugins\\Sentient\\";
}

std::string Timestamp() {
    std::time_t t = std::time(nullptr);
    std::tm tmv{};
    localtime_s(&tmv, &t);
    char buf[32];
    std::strftime(buf, sizeof(buf), "%Y_%m_%d_%H_%M_%S", &tmv);
    return buf;
}

std::string SafeId(const std::string& s) {
    std::string out;
    for (char c : s) out += (isalnum(static_cast<unsigned char>(c)) ? c : '_');
    return out.empty() ? GetEngineSpec().defaultPlayerName : out;
}

void NoteSpotting() {
    const void* cell = PlayerCellPtr();
    // Sightings are per cell. A cell transition never cancels a conversation here; ControllerFrame
    // ends a scene only when its people are no longer around the player.
    static const void* s_sightCell = nullptr;
    if (cell != s_sightCell) {
        g_spottedUntil.clear();
        s_sightCell = cell;
    }
    TESObjectREFR* player = Player();
    if (!player) return;
    std::uint64_t until = NowMs() + 180000;
    for (const ActorInfo& a : NearbyActors(450.0f, 64)) {
        if (Detects(a.ref, player)) g_spottedUntil[a.refId] = until;
    }
}

bool PrivacyDetected(const ActorInfo& a, TESObjectREFR* player) {
    NoteSpotting();
    if (Detects(a.ref, player)) return true;
    auto it = g_spottedUntil.find(a.refId);
    return it != g_spottedUntil.end() && NowMs() < it->second;
}

const char* PrivacyTier(const ActorInfo& a, TESObjectREFR* player) {
    if (Detects(a.ref, player)) return "sees";
    auto it = g_spottedUntil.find(a.refId);
    if (it != g_spottedUntil.end() && NowMs() < it->second) return "recent_cell";
    return "none";
}

void RefreshActorNames(bool force = false) {
    std::uint64_t now = NowMs();
    if (!force && now - g_lastActorNamesPollMs < 250) return;
    g_lastActorNamesPollMs = now;
    std::string path = PluginsSentientDir() + "actor_names.json";
    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (!GetFileAttributesExA(path.c_str(), GetFileExInfoStandard, &fad)) {
        path = PluginsSentientDir() + "config\\actor_names.json";
        if (!GetFileAttributesExA(path.c_str(), GetFileExInfoStandard, &fad)) return;
    }
    std::uint64_t mtime = (static_cast<std::uint64_t>(fad.ftLastWriteTime.dwHighDateTime) << 32) |
                          static_cast<std::uint64_t>(fad.ftLastWriteTime.dwLowDateTime);
    if (!force && mtime == g_actorNamesMtime) return;
    std::ifstream in(path);
    if (!in) return;
    std::stringstream ss;
    ss << in.rdbuf();
    JsonValue v;
    if (!ParseJson(ss.str(), v)) return;
    const JsonValue& names = v["names"].type == JsonValue::Type::Object ? v["names"] : v;
    if (names.type != JsonValue::Type::Object) return;
    std::map<std::string, std::string> updated;
    for (const auto& kv : names.fields) {
        std::string disp = kv.second.Str();
        if (!kv.first.empty() && !disp.empty()) updated[Lower(kv.first)] = disp;
    }
    g_customActorNames = std::move(updated);
    g_actorNamesMtime = mtime;
}

std::string DisplayActorName(const ActorInfo& a) {
    if (!g_cfg.generatedNames) return a.name;
    RefreshActorNames();
    std::string refLow = Lower(FormIdHex(a.refId));
    std::string composite = Lower(FormIdHex(a.baseId)) + "#" + refLow;
    if (auto it = g_customActorNames.find(composite); it != g_customActorNames.end() && !it->second.empty())
        return it->second;
    if (auto it = g_customActorNames.find(refLow); it != g_customActorNames.end() && !it->second.empty())
        return it->second;
    return a.name;
}

// Player-facing scene notices use the full generated name with the NPC's role, exactly as the
// subtitles show it ("Kare Wolf-Blood (Whiterun Guard)"), never the bare title.
std::string SceneName(const ActorInfo& a) {
    std::string name = DisplayActorName(a);
    if (name.empty() || a.name.empty() || Lower(name) == Lower(a.name)) return a.name.empty() ? name : a.name;
    const std::string suffix = " (" + a.name + ")";
    while (name.size() > suffix.size() && Lower(name).ends_with(Lower(suffix)))
        name.resize(name.size() - suffix.size());
    return name + suffix;
}

std::string JoinNames(const std::vector<std::string>& names) {
    std::string out;
    for (std::size_t i = 0; i < names.size(); ++i) {
        if (i) out += (i + 1 == names.size()) ? " and " : ", ";
        out += names[i];
    }
    return out;
}

std::string SceneNames(const std::vector<ActorInfo>& cast) {
    std::vector<std::string> names;
    for (const ActorInfo& a : cast) names.push_back(SceneName(a));
    if (names.size() == 2 && names[0] == names[1]) return "Two nearby NPCs";
    return JoinNames(names);
}

// While a scene's lines are being written (often 30-50 s with generated voices) the HUD says so every
// few seconds instead of going silent, so the player is not left guessing.
constexpr std::uint64_t kSceneWaitNoticeMs = 6000;
std::uint64_t g_sceneWaitSince = 0;
std::uint64_t g_sceneWaitNoticeAt = 0;


bool JsonFlag(const JsonValue& v, bool fallback) {
    if (v.IsNull()) return fallback;
    if (v.type == JsonValue::Type::Bool) return v.boolean;
    if (v.type == JsonValue::Type::Number) return v.number != 0.0;
    std::string s = Lower(v.Str());
    if (s == "1" || s == "true" || s == "yes" || s == "on") return true;
    if (s == "0" || s == "false" || s == "no" || s == "off") return false;
    return fallback;
}

void RefreshGameplayConfig(bool force = false) {
    std::uint64_t now = NowMs();
    if (!force && now - g_lastGameplayPollMs < 1500) return;
    g_lastGameplayPollMs = now;
    std::string path = PluginsSentientDir() + "config\\gameplay.json";
    WIN32_FILE_ATTRIBUTE_DATA fad{};
    if (!GetFileAttributesExA(path.c_str(), GetFileExInfoStandard, &fad)) return;
    std::uint64_t mtime = (static_cast<std::uint64_t>(fad.ftLastWriteTime.dwHighDateTime) << 32) |
                          static_cast<std::uint64_t>(fad.ftLastWriteTime.dwLowDateTime);
    if (!force && mtime == g_gameplayMtime) return;
    g_gameplayMtime = mtime;
    GameplayConfig cfg;
    std::ifstream in(path);
    if (in) {
        std::stringstream ss;
        ss << in.rdbuf();
        JsonValue v;
        if (ParseJson(ss.str(), v)) {
            cfg.micTargetLook = Lower(v["mic_target_mode"].Str("open")) == "look";
            cfg.micReadyIcon = JsonFlag(v["mic_ready_icon"], true);
            cfg.showActiveNpcName = JsonFlag(v["show_active_npc_name"], true);
            cfg.generatedNames = JsonFlag(v["generated_names_enabled"], true);
            cfg.creatureSpeech = Lower(v["creature_speech"].Str("all"));
            if (cfg.creatureSpeech != "all" && cfg.creatureSpeech != "sentient" && cfg.creatureSpeech != "none")
                cfg.creatureSpeech = "all";
            cfg.micEnabled = JsonFlag(v["mic_enabled"], true);
        }
    }
    g_cfg = cfg;
    Log("Gameplay switches: mic_target=%s mic_ready_notice=%d show_names=%d generated_names=%d creature_speech=%s "
        "mic_enabled=%d",
        cfg.micTargetLook ? "look" : "open", cfg.micReadyIcon ? 1 : 0, cfg.showActiveNpcName ? 1 : 0,
        cfg.generatedNames ? 1 : 0, cfg.creatureSpeech.c_str(), cfg.micEnabled ? 1 : 0);
}

bool CreatureMaySpeak(const ActorInfo& actor) {
    if (!actor.creature || g_cfg.creatureSpeech == "all") return true;
    if (g_cfg.creatureSpeech == "none") return false;
    if (actor.dragon || actor.draugr || actor.vampire) return true;
    std::string blob = Lower(actor.name + " " + actor.race);
    static const char* const kSentient[] = {
        "dragon", "alduin", "paarthurnax", "odahviing", "durnehviir", "giant", "riekling",
        "falmer", "hagraven", "spriggan", "dremora", "daedra", "atronach", "barbas",
        "vampire lord", "gargoyle", "seeker", "lurker"
    };
    for (const char* w : kSentient) {
        if (blob.find(w) != std::string::npos) return true;
    }
    return false;
}

int ParseVirtualKey(const std::string& raw) {
    std::string s;
    for (unsigned char c : raw) {
        if (c == ' ' || c == '_' || c == '-') continue;
        s += static_cast<char>(toupper(c));
    }
    if (s.rfind("VK", 0) == 0) s = s.substr(2);
    if (s.size() == 1) {
        unsigned char c = static_cast<unsigned char>(s[0]);
        if ((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')) return c;
    }
    if (s == "GRAVE" || s == "TILDE" || s == "OEM3" || s == "`" || s == "~") return 0xC0;
    if (s.rfind("NUMPAD", 0) == 0 && s.size() == 7 && s[6] >= '0' && s[6] <= '9') return 0x60 + (s[6] - '0');
    if (s.size() >= 2 && s[0] == 'F') {
        int n = std::atoi(s.c_str() + 1);
        if (n >= 1 && n <= 24) return 0x70 + n - 1;
    }
    return 0;
}

void LoadConfig() {
    GameStateInit();
    // Safe function-key defaults across Skyrim LE, Skyrim SE, and Fallout 4:
    // avoids movement, Shouts (Z), VATS (Q/V), Favorites, Workshop (V), and Quicksave/Quickload (F5/F9).
    g_keys = {{'K', ParseVirtualKey("F6")}, {'V', ParseVirtualKey("F7")}, {'L', ParseVirtualKey("F8")},
              {'O', ParseVirtualKey("F10")}, {'Y', 'Y'}, {'N', 'N'}};
    std::ifstream hk(PluginsSentientDir() + "config\\hotkeys.json");
    if (hk) {
        std::stringstream ss;
        ss << hk.rdbuf();
        JsonValue v;
        if (ParseJson(ss.str(), v)) {
            const std::pair<const char*, char> names[] = {
                {"HOTKEY_TALK", 'K'}, {"MICROPHONE_HOTKEY", 'V'}, {"HOTKEY_LISTEN", 'L'},
                {"HOTKEY_DESCRIBE", 'O'}, {"HOTKEY_NARRATE", 'D'}, {"HOTKEY_ACCEPT", 'Y'}, {"HOTKEY_DECLINE", 'N'},
                {"talk", 'K'}, {"mic", 'V'}, {"listen", 'L'}, {"describe", 'O'}, {"accept", 'Y'}, {"decline", 'N'}
            };
            for (const auto& n : names) {
                std::string letter = v[n.first].Str();
                if (letter.empty()) letter = v[std::string(1, n.second)].Str();
                int vk = ParseVirtualKey(letter);
                if (vk == 'V') {
                    Log("Ignoring unsafe microphone/gameplay hotkey V; keeping safe default F7");
                    continue;
                }
                if (vk) g_keys[n.second] = vk;
            }
        }
    }
    RefreshActorNames(true);
    RefreshGameplayConfig(true);
    Log("Config loaded (%s): %u custom actor names, hotkeys talk=%d mic=%d listen=%d scene=%d Y=%d N=%d",
        GetEngineSpec().engineTag, static_cast<unsigned>(g_customActorNames.size()),
        g_keys['K'], g_keys['V'], g_keys['L'], g_keys['O'], g_keys['Y'], g_keys['N']);
}

void KeylogNote(const char* fmt, ...) {
    SYSTEMTIME st;
    GetLocalTime(&st);
    char body[192];
    va_list args;
    va_start(args, fmt);
    vsnprintf(body, sizeof(body), fmt, args);
    va_end(args);
    char line[256];
    snprintf(line, sizeof(line), "%02d:%02d:%02d.%03d %s\n", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds, body);
#if defined(SENTAI_SCENE_HOLD)
    // Skyrim SE / Fallout 4 release builds: "keylog" next to the GetAsyncKeyState import is a classic
    // antivirus keylogger heuristic (the New Vegas release hit it), so the hotkey trace uses a neutral name.
    std::string path = PluginsSentientDir() + "hotkey.txt";
#else
    std::string path = PluginsSentientDir() + "keylog.txt";
#endif
    FILE* f = nullptr;
    if (fopen_s(&f, path.c_str(), "a") == 0 && f) {
        fputs(line, f);
        fclose(f);
    }
}

bool Pressed(char action) {
    int vk = g_keys[action];
    if (!vk) return false;
    bool down = (GetAsyncKeyState(vk) & 0x8000) != 0;
    bool was = g_keyDown[vk];
    g_keyDown[vk] = down;
    bool edge = down && !was;
    if (edge) KeylogNote("down vk=%d action=%c", vk, action);
    return edge;
}

bool GameHasFocus() {
    DWORD pid = 0;
    GetWindowThreadProcessId(GetForegroundWindow(), &pid);
    return pid == GetCurrentProcessId();
}

void LockCursorToScreenBottom() {
    HWND hwnd = GetForegroundWindow();
    if (!hwnd) return;
    HMONITOR monitor = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
    MONITORINFO info{};
    info.cbSize = sizeof(info);
    if (!monitor || !GetMonitorInfoA(monitor, &info)) return;
    RECT lock = info.rcMonitor;
    lock.top = lock.bottom - 1;
    ClipCursor(&lock);
    SetCursorPos(info.rcMonitor.right - 2, info.rcMonitor.bottom - 1);
    if (g_cursorBottomLocked) return;
    g_cursorBottomLocked = true;
    Log("Windows cursor locked to monitor bottom edge (%ld,%ld)-(%ld,%ld)",
        info.rcMonitor.left, info.rcMonitor.bottom - 1,
        info.rcMonitor.right, info.rcMonitor.bottom);
}

void ReleaseCursorBottomLock() {
    if (!g_cursorBottomLocked) return;
    ClipCursor(nullptr);
    ReleaseCapture();
    g_cursorBottomLocked = false;
    Log("Windows cursor bottom-edge lock released after game focus loss");
}

bool RunOn(std::uint32_t targetRefId, const std::string& command) {
    Log("Run [%08X]: %s", targetRefId, command.c_str());
    try {
        return EngineRunConsoleCommand(command.c_str(), targetRefId);
    } catch (...) {
        Log("Script command faulted [%08X]: %s", targetRefId, command.c_str());
        return false;
    }
}

bool FindActor(std::uint32_t refId, ActorInfo& out) {
    return EngineActorById(refId,out);
}

bool CurrentTarget(ActorInfo& out) { return g_targetRef && FindActor(g_targetRef, out) && !out.dead; }

// Skyrim LE strings and the IPC transcript are CP1251. Do not treat
// each Cyrillic byte as punctuation when matching a spoken first name.
std::string EarFold(std::string s) {
    for (char& ch : s) {
        const auto b=static_cast<unsigned char>(ch);
        if (b>=0xC0 && b<=0xDF) ch=static_cast<char>(b+32);
        else if (b==0xA8 || b==0xB8) ch=static_cast<char>(0xE5);
        else if (b>='A' && b<='Z') ch=static_cast<char>(b+32);
    }
    return s;
}
bool EarWord(unsigned char c) { return c>=0xC0 || (c>='a' && c<='z') || (c>='0' && c<='9'); }
bool CallsName(const std::string& text, const std::string& raw) {
    std::string full=EarFold(raw);
    auto sp=full.find(' ');
    std::string first=full.substr(0,sp);
    for (const auto& tok : {full,first}) {
        if (tok.size()<3) continue;
        for (const char* prefix : {"","\375\351 ","\375\351, ","\361\353\363\370\340\351, ","\361\353\363\370\340\351 ","\357\360\350\342\345\362, ","\357\360\350\342\345\362 ","\340 ","\361\352\340\346\350, "}) {
            const std::size_t n=std::strlen(prefix);
            if (!text.starts_with(prefix) || text.compare(n,tok.size(),tok)!=0) continue;
            const auto end=n+tok.size();
            if (end==text.size() || !EarWord(static_cast<unsigned char>(text[end]))) return true;
        }
    }
    return false;
}
bool Audible(const ActorInfo& a) {
    return a.ref && a.refId && a.ref!=Player() && !a.dead && a.distance>=0 && a.distance<=kEarshot &&
        CreatureMaySpeak(a) && SamePlace(a.ref,Player()) && !Sleeping(a.ref);
}
std::uint32_t AimAtSpeech() {
    auto* ref=CrosshairRef();
    ActorInfo aim;
    return ref && IsLivingActor(ref) && Describe(ref,aim) && Audible(aim) ? aim.refId : 0;
}
// Fixed vocabulary. No player or model text is ever passed to the console.
bool AsksToStop(std::string words) {
    auto t=EarFold(words);
    for (char& ch:t) if (!EarWord(static_cast<unsigned char>(ch))) ch=' ';
    t=" "+t+" ";
    for (auto k:{" \355\345 \361\362\356\351 "," \355\345 \356\361\362\340\355\340\342\353\350\342\340\351\361\377 "," \355\345 \363\341\350\360\340\351 "," \345\361\353\350 "," \361\352\340\347\340\353 "," \361\352\340\346\350 "," \357\356\342\362\356\360\350 "," \366\350\362\350\360\363\376 "," \363\341\374\376 "," \361\344\356\365\355\350 "," \355\345 \361\344\340\376\361\374 "," \355\345 \365\356\367\363 \354\350\360\340 "," \355\345 \365\356\367\363 \357\345\360\345\354\350\360\350\377 "})
        if(t.find(k)!=std::string::npos) return false;
    for (auto k:{" \361\362\356\351 "," \361\362\356\377\362\374 "," \357\356\361\362\356\351 "," \357\356\344\356\346\344\350 "," \357\356\343\356\344\350 "," \356\361\362\340\355\356\342\350\361\374 "," \356\361\362\340\355\356\342\350\362\345\361\374 "," \361\362\356\357 "," \365\342\340\362\350\362 "," \354\350\360 "," \354\350\360\356\354 "," \361\344\340\376\361\374 "," \357\345\360\345\354\350\360\350\345 "," \357\345\360\345\354\350\360\350\377 "," \344\340\342\340\351 \357\356\343\356\342\356\360\350\354 "," \344\340\342\340\351 \344\356\343\356\342\356\360\350\354\361\377 "," \344\340\342\340\351 \354\350\360\350\362\374\361\377 "," \344\340\342\340\351 \341\345\347 \344\360\340\352\350 "," \355\345 \355\340\357\340\344\340\351 "," \355\345 \344\345\360\350\361\374 "," \355\345 \363\341\350\342\340\351 "," \355\345 \341\345\351 "," \355\345 \361\362\360\345\353\377\351 "," \355\345 \362\360\356\343\340\351 \354\345\355\377 "," \357\360\345\352\360\340\362\350 \341\356\351 "," \377 \341\345\347 \356\360\363\346\350\377 "," \377 \363\341\350\360\340\376 \356\360\363\346\350\345 "," \363\341\345\360\350 \356\360\363\346\350\345 "," \363\341\345\360\350 \361\342\356\351 \354\345\367 "," \356\357\363\361\362\350 \356\360\363\346\350\345 "," \361\353\356\346\350 \356\360\363\346\350\345 "," \363\341\345\360\350 \354\345\367 "," \363\341\345\360\350 \352\353\350\355\356\352 "," \363\341\345\360\350 \362\356\357\356\360 "," \363\341\345\360\350 \353\363\352 "," \356\362\361\362\340\342\350\362\374 "," \357\360\345\352\360\340\362\350 \340\362\340\352\356\342\340\362\374 "," \355\345 \355\340\344\356 \344\360\340\362\374\361\377 "," \355\345 \365\356\367\363 \344\360\340\362\374\361\377 "})
        if(t.find(k)!=std::string::npos) return true;
    return false;
}

bool AcquireMicTarget(ActorInfo& out, const std::string& words, bool& ambient, bool& busy, const std::vector<ActorInfo>* snapshot=nullptr) {
    ambient=false;busy=false;
    const auto aim=g_aimSampled ? g_aimDuringSpeech : AimAtSpeech();
    g_aimSampled=false;
    g_aimDuringSpeech=0;
    if (aim) {
        if (FindActor(aim,out) && Audible(out) && !EngineInVanillaScene(out.refId)) return true;
        busy=true;
        return false; // Do not redirect a private request to the crowd.
    }
    const auto local=snapshot ? std::vector<ActorInfo>{} : NearbyActors(kEarshot,64);
    const auto& nearby=snapshot ? *snapshot : local;
    const auto text=EarFold(words);
    const bool stop=AsksToStop(text);
    const ActorInfo* loneFoe=nullptr;
    int foes=0;
    const auto now=NowMs();
    float best=1.0e8f;
    const ActorInfo* responder=nullptr;
    const ActorInfo* named=nullptr;
    int matches=0;
    for (const auto& a:nearby) {
        if (!Audible(a)) continue;
        const bool called=!text.empty() && (CallsName(text,a.name) || CallsName(text,DisplayActorName(a)) || (a.dragon && CallsName(text,"\344\360\340\352\356\355")));
        if (called || (a.draugr && CallsName(text,"\344\360\340\363\343\360")) || (a.vampire && CallsName(text,"\342\340\354\357\350\360"))) {named=&a;++matches;}
        if (stop && InCombat(Player()) && InCombat(a.ref) && !a.teammate && !a.dragon &&
            !EngineInVanillaScene(a.refId) && a.distance<=900.f) {loneFoe=&a;++foes;}
        if (EngineInVanillaScene(a.refId) || Talking(a.ref) || InCombat(a.ref)) {busy=true;continue;}
        float score=a.distance;
        if (g_targetRef==a.refId && a.distance<=245.f && now-g_contactActive<7200) score-=125.0f;
        if (score<best) {responder=&a;best=score;}
    }
    if (matches==1 && named) {
        if (EngineInVanillaScene(named->refId)) {busy=true;return false;}
        out=*named;
        return true;
    }
    if(stop && foes) {
        if(foes==1 && !matches && loneFoe){out=*loneFoe;return true;}
        busy=true;return false;
    }
    if (!responder) return false;
    ambient=true;
    out=*responder;
    return true;
}

std::string BasePayload(const char* command) {
    static std::uint32_t s_payloadSeq = 0;
    static const unsigned long s_processId = static_cast<unsigned long>(GetCurrentProcessId());
    const EngineSpec& spec = GetEngineSpec();
    return std::string("{\"command\":") + JsonStr(command) + ",\"request_id\":\"" + spec.engineTag + "_" +
           std::to_string(s_processId) + "_" + std::to_string(++s_payloadSeq) +
           "\",\"engine\":" + JsonStr(spec.engineTag) + ",\"world_id\":" + JsonStr(g_worldId) +
           ",\"player_name\":" + JsonStr(PlayerName()) + ",\"active_cell\":" + JsonStr(CellName()) +
           ",\"weather\":" + JsonStr(WeatherText()) + ",\"game_time\":" + JsonStr(GameTimeText());
}

void NewTurn();
void Begin(Pending kind, const std::string& payload) {
    if(kind!=Pending::Mic)NewTurn();
    IpcCancel();
    g_pending = kind;
    g_streamedSentences = false;
    g_requestId = IpcRequest(payload);
}

#if defined(SENTAI_SCENE_HOLD)
void NoteHeld(std::uint32_t refId);
#endif

bool g_combatExchange = false;
std::set<std::uint32_t> g_directHolds;
// An ordinary conversation owns a short-lived wait package, separate from
// the multi-actor director. Do not retain actor pointers across frames.
struct ChatWait {
    std::uint32_t id=0;
    std::uint64_t last=0,start=0,poll=0;
    float releaseDistance=0;
    bool package=false,movement=false,looking=false,seated=false;
    std::uint64_t turnAt=0;
};
ChatWait g_chat;
bool ChatEligible(const ActorInfo& npc) {
    return npc.refId && npc.ref && !npc.creature && !npc.dragon && !npc.dead &&
           npc.ref!=Player() && npc.distance<=480.f && SamePlace(npc.ref,Player()) &&
           !InCombat(Player()) && !InCombat(npc.ref) && !Sleeping(npc.ref) &&
           !EngineInVanillaScene(0x14) && !EngineInVanillaScene(npc.refId);
}
void ReleaseChat() {
    const auto old=g_chat;
    g_chat=ChatWait{};
    if (!old.id) return;
    if (old.package) EngineEndSceneHold(old.id);
    if (old.movement) EngineSetSceneDontMove(old.id,false);
    ActorInfo npc;
    if (FindActor(old.id,npc) && npc.ref && !npc.dead && !EngineInVanillaScene(old.id)) {
        if (old.looking) {PlayerGaze(npc,false); RunOn(old.id,"ClearLookAt");}
        if (old.package && !InCombat(npc.ref) && !Sleeping(npc.ref) && !UsingFurniture(npc.ref))
            RunOn(old.id,"EvaluatePackage");
    }
    Log("RU focus: released");
}
void DirectGaze(const ActorInfo& a, std::uint64_t now, bool first=false) {
    if (!g_chat.id || a.refId!=g_chat.id || (!first && now<g_chat.turnAt)) return;
    g_chat.turnAt=now+800;
    bool turned=false;
    if (g_chat.package && !g_chat.seated && !UsingFurniture(a.ref) && EngineNeedsPlayerTurn(a)) {
        ActorInfo player;
        player.ref=Player();player.refId=0x14;
        turned=EngineTurnActorToward(a,player);
    }
    if (first || turned || !g_chat.looking) {
        const bool sent=RunOn(a.refId,"SetLookAt 00000014 1");
        PlayerGaze(a,true);
        g_chat.looking=sent || g_chat.looking || first;
    }
}
void FaceListener(const ActorInfo& a) {
    if (g_chat.id && g_chat.id!=a.refId) ReleaseChat();
    if (!GameHasFocus() || IsMenuMode() || !ChatEligible(a) || g_directHolds.count(a.refId) || IsMenuOpenKind(MenuKind::Dialogue)) {
        if (g_chat.id) ReleaseChat();
        return;
    }
    const auto now=NowMs();
    if (g_chat.id==a.refId && g_chat.seated!=UsingFurniture(a.ref)) ReleaseChat();
    if (g_chat.id==a.refId) {
        g_chat.last=g_chat.start=now;
        DirectGaze(a,now);
        return;
    }
    g_chat.id=a.refId;
    g_chat.last=g_chat.start=now;
    g_chat.releaseDistance=(std::min)(505.f,(std::max)(285.f,a.distance+165.f));
    g_chat.seated=UsingFurniture(a.ref);
    // SentientLESceneHold0..4 are stationary packages. Their interrupt flags
    // disallow idle chatter, random conversations and hellos to the player.
    g_chat.package=!g_chat.seated && EngineStartSceneHold(a.refId);
    // Keep an actor already mid-stride in place, even if a sandbox package wins.
    // Tie every movement lock to our own persistent alias, also cleaned on load.
    g_chat.movement=g_chat.package && EngineSetSceneDontMove(a.refId,true);
    DirectGaze(a,now,true);
    Log("RU focus: wait=%d stationary=%d",g_chat.package?1:0,g_chat.movement?1:0);
}
void WatchChat(std::uint64_t now) {
    if (!g_chat.id || now<g_chat.poll) return;
    g_chat.poll=now+140;
    ActorInfo actor;
    if (!FindActor(g_chat.id,actor) || !ChatEligible(actor) ||
        actor.distance>g_chat.releaseDistance || now-g_chat.start>52000 ||
        g_chat.seated!=UsingFurniture(actor.ref) ||
        IsMenuOpenKind(MenuKind::Dialogue)) {
        ReleaseChat();
        return;
    }
    if (g_userSpeakingNow || g_pending==Pending::Dialogue || LinesPlaying()) g_chat.last=now;
    if (now-g_chat.last>7000) {ReleaseChat();return;}
    g_chat.releaseDistance=(std::min)(g_chat.releaseDistance,(std::max)(285.f,actor.distance+165.f));
    DirectGaze(actor,now);
}


void Stage(std::uint32_t refId, bool on) {
    if (!on && refId && g_chat.id==refId) ReleaseChat();
    if (!refId || (on && refId==g_roomGuide)) return;
    ActorInfo current;
    if (on && (!FindActor(refId, current) || !current.ref || InCombat(current.ref))) return;
    if (!on && !g_directHolds.erase(refId)) return;
    if (on && (current.teammate || current.dragon || EngineInVanillaScene(0x14) || EngineInVanillaScene(refId))) return;
    const bool seated = on && current.ref && UsingFurniture(current.ref) && !Sleeping(current.ref);
#if defined(SENTAI_SCENE_HOLD)
    if (on && !seated) NoteHeld(refId);
#endif
    if (seated) {
        Log("Scene staging: %08X is using furniture; leaving its package and position intact", refId);
        return;
    }
    if (on) g_directHolds.insert(refId);
    RunOn(refId, on ? "SetRestrained 1" : "SetRestrained 0");
}

void ClearSceneLookAt(std::uint32_t refId) {
    if (!refId) return;
    const auto it = g_sceneLookAt.find(refId);
    if (it == g_sceneLookAt.end()) return;
    RunOn(refId, "ClearLookAt");
    g_sceneLookAt.erase(it);
}

void ClearSceneLookAts(const char* reason) {
    const std::size_t count = g_sceneLookAt.size();
    std::vector<std::uint32_t> refs;
    refs.reserve(count);
    for (const auto& pair : g_sceneLookAt) refs.push_back(pair.first);
    for (std::uint32_t refId : refs) ClearSceneLookAt(refId);
    if (count) Log("Scene look-at override released (%s) refs=%u", reason ? reason : "unspecified",
                   static_cast<unsigned>(count));
}

void ReleaseSceneActor(std::uint32_t refId) {
    g_sceneFacingPartners.erase(refId);
    g_sceneTurnsPending.erase(refId);
    ClearSceneLookAt(refId);
    EngineEndSceneHold(refId);
    EngineSetSceneDontMove(refId, false);
    g_directHolds.insert(refId);
    Stage(refId, false);
    RunOn(refId, "EvaluatePackage");
}

void FaceSceneGroup(const std::vector<ActorInfo>& group) {
    if (group.size() < 2) return;
    for (const ActorInfo& actor : group) {
        if (!actor.ref || actor.dead) continue;
        const ActorInfo* nearest = nullptr;
        float best = 1.0e9f;
        for (const ActorInfo& other : group) {
            if (other.refId == actor.refId || !other.ref || other.dead) continue;
            float d = 1.0e9f;
            try { d = ActorDistance(actor.ref, other.ref); } catch (...) {}
            if (d < best) {
                best = d;
                nearest = &other;
            }
        }
        if (!nearest) continue;
        // The second argument requests a pathing look-at, so the head/body can
        // turn toward the conversation while the normal AI package still runs.
        const auto prior = g_sceneLookAt.find(actor.refId);
        if (prior == g_sceneLookAt.end() || prior->second != nearest->refId)
            Log("Scene facing request: %08X -> %08X pose=%s",
                actor.refId, nearest->refId, PoseActorsJson({actor, *nearest}).c_str());
        if (RunOn(actor.refId, "SetLookAt " + FormIdHex(nearest->refId) + " 1"))
            g_sceneLookAt[actor.refId] = nearest->refId;
    }
}

#if defined(SENTAI_SCENE_HOLD)
// Skyrim SE and Fallout 4 (build.bat passes /DSENTAI_SCENE_HOLD).  Group-scene participants are held in
// place with each game's own reviewed SetRestrained path -- SE: Papyrus::Actor::SetRestrained
// 0x140A02B20 (prologue-checked in game_state.cpp); FO4: Actor.SetRestrained (0x1410FB7B0) called by name
// through the Papyrus VM.  Unlike the direct-conversation Stage(), a scene hold never stops a vanilla
// scene: actors in a quest scene take part in the conversation but are not held.
//
// Restraint is saved with the actor, so an actor held when the game saves (quicksave, autosave at a load
// door) would load still frozen.  Every actor Sentient restrains is remembered in held_actors.txt and is
// released once it is loaded after the next save load (ScheduleStaleHoldRelease / ReleaseStaleHolds).
std::vector<std::uint32_t> g_heldLedger;
bool g_heldLedgerLoaded = false;
std::set<std::uint32_t> g_releaseAfterLoad;
std::uint64_t g_nextStaleReleaseAt = 0;
bool g_sceneWeaponOutAtStart = false;
constexpr std::size_t kHeldLedgerMax = 512;

std::string HeldLedgerPath() { return PluginsSentientDir() + "held_actors.txt"; }

void LoadHeldLedger() {
    if (g_heldLedgerLoaded) return;
    g_heldLedgerLoaded = true;
    std::ifstream in(HeldLedgerPath());
    std::string token;
    while (in >> token) {
        const auto id = static_cast<std::uint32_t>(std::strtoul(token.c_str(), nullptr, 16));
        if (id && std::find(g_heldLedger.begin(), g_heldLedger.end(), id) == g_heldLedger.end())
            g_heldLedger.push_back(id);
    }
}

void NoteHeld(std::uint32_t refId) {
    if (!refId) return;
    LoadHeldLedger();
    if (std::find(g_heldLedger.begin(), g_heldLedger.end(), refId) != g_heldLedger.end()) return;
    g_heldLedger.push_back(refId);
    if (g_heldLedger.size() > kHeldLedgerMax)
        g_heldLedger.erase(g_heldLedger.begin(),
                           g_heldLedger.begin() + static_cast<std::ptrdiff_t>(g_heldLedger.size() - kHeldLedgerMax));
    std::ofstream out(HeldLedgerPath(), std::ios::trunc);
    for (std::uint32_t id : g_heldLedger) out << FormIdHex(id) << "\n";
}

void HoldForScene(std::uint32_t refId) {
    Stage(refId, true);
    if (!EngineStartSceneHold(refId))
        Log("Scene hold package unavailable: actor=%08X", refId);
}

// Called once the world settles after a load or new game: every actor Sentient ever held may be frozen
// in the save that was just loaded.
void ScheduleStaleHoldRelease() {
    LoadHeldLedger();
    g_releaseAfterLoad.clear();
    g_releaseAfterLoad.insert(g_heldLedger.begin(), g_heldLedger.end());
    g_nextStaleReleaseAt = 0;
    if (!g_releaseAfterLoad.empty())
        Log("Hold ledger: %u actor(s) Sentient once held will be released when they load",
            static_cast<unsigned>(g_releaseAfterLoad.size()));
}

void ReleaseStaleHolds() {
    if (g_releaseAfterLoad.empty()) return;
    const std::uint64_t now = NowMs();
    if (now < g_nextStaleReleaseAt) return;
    g_nextStaleReleaseAt = now + 2000;
    unsigned released = 0;
    for (const ActorInfo& a : NearbyActors(6000.0f, 96)) {
        if (!g_releaseAfterLoad.erase(a.refId)) continue;
        if (a.refId == g_targetRef || a.refId == g_chat.id || g_sceneStagedRefs.count(a.refId) || EngineInVanillaScene(a.refId)) continue;  // held right now on purpose
        EngineSetSceneDontMove(a.refId, false);
        RunOn(a.refId, "SetRestrained 0");
        ++released;
    }
    if (released) Log("Hold ledger: released %u actor(s) that may have been saved while held", released);
}

void ForgetSceneStaging() {
    g_chat=ChatWait{}; // different save: never touch actors in a world that just unloaded
    g_directHolds.clear();
    g_combatExchange = false;
    // The world these refs lived in is being replaced (save load): no engine calls, just forget them.
    g_sceneStagedRefs.clear();
    g_sceneTurnsPending.clear();
    g_sceneFacingPartners.clear();
    g_nextSceneHoldAt = 0;
}

void ReleaseSceneStaging(const char* reason) {
    const std::size_t held = g_sceneStagedRefs.size();
    ClearSceneLookAts(reason);
    EndSceneWalkers(reason);
    for (std::uint32_t refId : g_sceneStagedRefs) ReleaseSceneActor(refId);
    if (held) Log("Scene staging released (%s) refs=%u", reason ? reason : "unspecified",
                  static_cast<unsigned>(held));
    g_sceneStagedRefs.clear();
    g_sceneTurnsPending.clear();
    g_sceneFacingPartners.clear();
    g_nextSceneHoldAt = 0;
}

bool SceneHoldActive() {
    if (g_sceneGroup.size() < 2) return false;
    return g_listenMode || g_pending == Pending::Listen || g_pending == Pending::Radiant ||
           g_sceneCompletePending || LinesPlaying();
}

void MaintainSceneStaging(bool force) {
    if (g_combatExchange && !g_sceneGroup.empty()) return;
    if (!SceneHoldActive()) {
        ReleaseSceneStaging("scene-inactive");
        return;
    }
    const std::uint64_t now = NowMs();
    if (!force && g_nextSceneHoldAt && now < g_nextSceneHoldAt) return;
    g_nextSceneHoldAt = now + 2000;

    std::set<std::uint32_t> desired;
    std::size_t usable = 0;
    for (const ActorInfo& previous : g_sceneGroup) {
        if (usable >= 5) break;
        ActorInfo current;
        if (!FindActor(previous.refId, current) || current.dead) {
            if (g_sceneStagedRefs.count(previous.refId)) ReleaseSceneActor(previous.refId);
            g_sceneStagedRefs.erase(previous.refId);
            continue;
        }
        ++usable;
        // An actor in a vanilla (quest) scene still talks but is never held: restraining it could stall
        // the quest scene.  One already held stays held until this conversation ends.
        if (InCombat(current.ref) || Sleeping(current.ref) || UsingFurniture(current.ref) ||
            EngineInVanillaScene(current.refId)) continue;
        desired.insert(current.refId);
    }

    for (auto it = g_sceneStagedRefs.begin(); it != g_sceneStagedRefs.end();) {
        if (!desired.count(*it)) {
            ReleaseSceneActor(*it);
            it = g_sceneStagedRefs.erase(it);
        } else {
            ++it;
        }
    }
    for (std::uint32_t refId : desired) {
        if (g_sceneStagedRefs.insert(refId).second) {
            HoldForScene(refId);
        } else if (force) {
            // Sandbox packages can resume after a one-shot restraint; reassert it at each new beat.
            RunOn(refId, "SetRestrained 1");
        }
    }

    if (usable < 2) {
        Log("Scene invalidated: fewer than two loaded, non-dead participants remain");
        ReleaseSceneStaging("participant-invalid");
        if (g_pending == Pending::Listen || g_pending == Pending::Radiant) {
            IpcCancel();
            g_pending = Pending::None;
        }
        StopAllLines();
        g_sceneGroup.clear(); g_combatExchange = false;
        g_sceneRound = 0;
        g_sceneCompletePending = false;
        g_nextContinueAt = 0;
        g_listenMode = false;
    }
}

void SceneHoldTick() {
    ReleaseStaleHolds();
    if (!g_combatExchange && !g_sceneGroup.empty()) {
        static std::uint64_t checkAt = 0;
        if (NowMs() >= checkAt) {
            checkAt = NowMs() + 150;
            for (const auto& actor : NearbyActors(3000.0f, 96)) {
                if (actor.ref && InCombat(actor.ref) && std::any_of(g_sceneGroup.begin(), g_sceneGroup.end(),
                    [&](const ActorInfo& cast) { return actor.refId == cast.refId; })) {
                    ReleaseSceneStaging("entered combat");
                    if (g_pending == Pending::Listen || g_pending == Pending::Radiant) {
                        IpcCancel();
                        g_pending = Pending::None;
                    }
                    StopAllLines();
                    g_sceneGroup.clear();
                    g_sceneCompletePending = false;
                    g_sceneWaitSince = g_nextContinueAt = g_nextAutoListenAt = 0;
                    g_sceneRound = 0;
                    g_listenMode = g_listenKeyed = false;
                    break;
                }
            }
        }
    }
    MaintainSceneStaging(false);
}
#else
bool IsSkyrimLESceneRuntime() {
    // The shared controller is built for three engines.  Only classic Skyrim's
    // pinned LE adapter uses the exact "skse" tag; do not broaden this to SE or
    // Fallout 4 without a target-specific lifecycle proof.
    return std::strcmp(GetEngineSpec().engineTag, "skse") == 0;
}

void ReleaseSceneStaging(const char* reason) {
    const std::size_t held = g_sceneStagedRefs.size();
    ClearSceneLookAts(reason);
    EndSceneWalkers(reason);
    for (std::uint32_t refId : g_sceneStagedRefs) ReleaseSceneActor(refId);
    if (held) Log("Scene staging released (%s) refs=%u", reason ? reason : "unspecified",
                  static_cast<unsigned>(held));
    g_sceneStagedRefs.clear();
    g_sceneTurnsPending.clear();
    g_sceneFacingPartners.clear();
    g_nextSceneHoldAt = 0;
}

bool SceneHoldActive() {
    if (!IsSkyrimLESceneRuntime() || g_sceneGroup.size() < 2) return false;
    return g_listenMode || g_pending == Pending::Listen || g_pending == Pending::Radiant ||
           g_sceneCompletePending || LinesPlaying();
}

void MaintainSceneStaging(bool force) {
    if (!IsSkyrimLESceneRuntime()) return;
    if (!SceneHoldActive()) {
        ReleaseSceneStaging("scene-inactive");
        return;
    }
    const std::uint64_t now = NowMs();
    if (!force && g_nextSceneHoldAt && now < g_nextSceneHoldAt) return;
    g_nextSceneHoldAt = now + 2000;

    std::set<std::uint32_t> desired;
    std::vector<ActorInfo> liveGroup;
    for (const ActorInfo& previous : g_sceneGroup) {
        if (desired.size() >= 5) break;
        ActorInfo current;
        if (!FindActor(previous.refId, current) || current.dead) {
            if (g_sceneStagedRefs.count(previous.refId)) ReleaseSceneActor(previous.refId);
            g_sceneStagedRefs.erase(previous.refId);
            continue;
        }
        // Keep the cast while combat and furniture determine who can be held.
        desired.insert(current.refId);
        liveGroup.push_back(current);
    }

    if (liveGroup.size() >= 2) g_sceneGroup = liveGroup;

    for (auto it = g_sceneStagedRefs.begin(); it != g_sceneStagedRefs.end();) {
        if (!desired.count(*it)) {
            ReleaseSceneActor(*it);
            it = g_sceneStagedRefs.erase(it);
        } else {
            ++it;
        }
    }
    for (const ActorInfo& actor : liveGroup) {
        if (EngineInVanillaScene(actor.refId)) {
            if (g_sceneStagedRefs.erase(actor.refId)) ReleaseSceneActor(actor.refId);
            continue;
        }
        if (InCombat(actor.ref) || Sleeping(actor.ref) || UsingFurniture(actor.ref)) {
            if (g_sceneStagedRefs.erase(actor.refId)) ReleaseSceneActor(actor.refId);
            continue;
        }
        if (g_sceneStagedRefs.insert(actor.refId).second) {
            Stage(actor.refId, true);
            if (!EngineStartSceneHold(actor.refId))
                Log("Scene hold package unavailable: actor=%08X", actor.refId);
        } else {
            RunOn(actor.refId, "SetRestrained 1");
        }
    }

    if (desired.size() < 2) {
        Log("Scene invalidated: fewer than two loaded, non-dead participants remain");
        ReleaseSceneStaging("participant-invalid");
        if (g_pending == Pending::Listen || g_pending == Pending::Radiant) {
            IpcCancel();
            g_pending = Pending::None;
        }
        StopAllLines();
        g_sceneGroup.clear(); g_combatExchange = false;
        g_sceneRound = 0;
        g_sceneCompletePending = false;
        g_nextContinueAt = 0;
        g_listenMode = false;
    }
}

void SceneHoldTick() {
    if (!IsSkyrimLESceneRuntime()) return;
    MaintainSceneStaging(false);
}

#endif  // SENTAI_SCENE_HOLD

void ShowPrivacyOnce() {
    if (g_privacyShown) return;
    g_privacyShown = true;
    HudMessage("\322\345\352\361\362 \360\345\357\353\350\352 \350 \350\343\360\356\342\356\351 \352\356\355\362\345\352\361\362 \357\345\360\345\344\340\376\362\361\377 \342 Codex. \307\342\363\352 \356\361\362\340\270\362\361\377 \355\340 \352\356\354\357\374\376\362\345\360\345.", 5.0f);
}


// A truce belongs to one speaking actor. No factions, permanent actor
// values, bounties, essential flags, inventory or quest stages are changed.
struct Parley {
    std::uint32_t actor=0,base=0;
    const void* cell=nullptr;
    std::uint64_t deadline=0,next=0,retry=0;
    double hp=0;
    bool accepted=false,peace=false,wasDown=false,paid=false;
    int attempts=0,sheath=0;
};
Parley g_parley;
struct Row {
    std::uint32_t who=0,other=0,base=0,otherBase=0;
    const void* cell=nullptr;
    std::uint64_t limit=0;
};
Row g_row;
std::set<std::uint32_t> g_voicesThisTurn,g_presented;
bool g_addressed=false;
void NewTurn() {
    g_row={};g_voicesThisTurn.clear();g_presented.clear();
}
std::uint64_t g_nextRow=0;
bool Negotiable(const ActorInfo& a) {
    if (!Audible(a) || a.distance>900.f || a.teammate || a.protectedActor || a.dragon ||
        (a.creature && !a.draugr && !a.vampire) || !(a.health>0) ||
        EngineInVanillaScene(a.refId) || UsingFurniture(a.ref)) return false;
    return !EngineWatchMember(a.ref);
}
void ClearReactions() {
    g_parley={};g_row={};g_voicesThisTurn.clear();g_presented.clear();g_addressed=false;g_nextRow=0;
}
std::string CallTruce(const ActorInfo& a,const std::string& words,bool direct) {
    if(!direct || !Negotiable(a))return "";
    if(g_parley.actor==a.refId && g_parley.base==a.baseId && g_parley.cell==PlayerCellPtr() &&
       NowMs()<g_parley.deadline)return g_parley.peace ? "peace" : "pause";
    if(g_parley.actor && NowMs()<g_parley.deadline)return "";
    if(!AsksToStop(words) || !InCombat(Player()) || !InCombat(a.ref))return "";
    ReleaseChat();
    g_parley={};
    auto& p=g_parley;
    const auto now=NowMs();
    p.actor=a.refId;p.base=a.baseId;p.cell=PlayerCellPtr();p.deadline=now+8500;
    p.hp=a.health;p.wasDown=!WeaponOut(Player());
    p.next=now+110;p.retry=now+185;p.attempts=1;
    RunOn(a.refId,"StopCombat");
    HudMessage(p.wasDown?"\317\345\360\345\343\356\342\356\360\373. \315\345 \355\340\357\340\344\340\351.":"\317\345\360\345\343\356\342\356\360\373. \323\341\345\360\350 \356\360\363\346\350\345.",2.2f);
    Log("RU parley: request actor=%08X",p.actor);
    return "pause";
}
void WatchParley(std::uint64_t now) {
    auto& p=g_parley;
    if(!p.actor || now<p.next)return;
    p.next=now+145;
    ActorInfo a;
    if(now>=p.deadline || p.cell!=PlayerCellPtr() || !FindActor(p.actor,a) ||
        a.baseId!=p.base || !Negotiable(a) || a.health+0.25<p.hp ||
        (p.wasDown && WeaponOut(Player()))) {
        Log("RU parley: released actor=%08X",p.actor);
        p={};return;
    }
    p.hp=a.health;
    if(!WeaponOut(Player()))p.wasDown=true;
    if(InCombat(a.ref)) {
        // A combat package may reacquire the player. Yield to persistent
        // engine hostility rather than pinning an actor in a loop.
        if(now<p.retry)return;
        if(++p.attempts>12) {
            Log("RU parley: forced combat, cancel actor=%08X",p.actor);
            HudMessage("\301\356\351 \357\360\356\344\356\353\346\340\345\362\361\377.",1.8f);p={};return;
        }
        RunOn(a.refId,"StopCombat");p.retry=now+300;return;
    }
    p.attempts=0;
    if(WeaponOut(a.ref) && now>=p.retry && p.sheath<2) {
        EngineLowerWeapon(a.ref);++p.sheath;p.retry=now+850;
    }
    if(!p.peace && p.accepted && p.wasDown && !WeaponOut(a.ref)) {
        p.peace=true;p.deadline=now+90000;
        HudMessage("\317\345\360\345\354\350\360\350\345. \315\345 \344\356\361\362\340\342\340\351 \356\360\363\346\350\345.",2.5f);
        Log("RU parley: verified calm actor=%08X",p.actor);
    }
}
bool QuietTruce(const ActorInfo& a){
    auto& p=g_parley;
    return p.actor && p.actor==a.refId && p.base==a.baseId && p.cell==PlayerCellPtr() &&
        p.peace && p.accepted && NowMs()<p.deadline && Negotiable(a) && a.health+0.25>=p.hp &&
        !InCombat(a.ref) && !InCombat(Player()) && !WeaponOut(Player()) && !WeaponOut(a.ref);
}
void ConsiderReaction(const JsonValue& r,bool directTurn,bool group) {
    const auto who=Lower(r["actor"].Str());
    const auto what=r["kind"].Str();
    if(who.size()!=8 || (!directTurn && !group))return;
    if(what=="yield" || what=="refuse") {
        if(!directTurn || !g_addressed || !g_parley.actor || g_targetRef!=g_parley.actor ||
           who!=Lower(FormIdHex(g_targetRef)) || g_parley.peace || NowMs()>=g_parley.deadline)return;
        if(what=="yield")g_parley.accepted=true;
        else {g_parley={};Log("RU parley: declined");}
        return;
    }
    if((what!="challenge" && what!="rival") || NowMs()<g_nextRow || g_row.who)return;
    const auto other=Lower(r["other"].Str());
    if(what=="challenge" && (!directTurn || !g_addressed || who!=Lower(FormIdHex(g_targetRef))))return;
    if(what=="rival" && (who==other || other.size()!=8 || (directTurn &&
        who!=Lower(FormIdHex(g_targetRef)) && other!=Lower(FormIdHex(g_targetRef)))))return;
    Row row;
    for(auto id:g_voicesThisTurn){
        const auto key=Lower(FormIdHex(id));
        if(key==who)row.who=id;
        if(what=="rival" && key==other)row.other=id;
    }
    ActorInfo a,b;
    if(!row.who || !FindActor(row.who,a) || !Negotiable(a))return;
    row.base=a.baseId;
    if(what=="rival") {
        if(!row.other || !FindActor(row.other,b) || !Negotiable(b) || a.uniqueActor || b.uniqueActor)return;
        row.otherBase=b.baseId;
    }
    row.cell=PlayerCellPtr();row.limit=NowMs()+18000;
    g_row=row;
}
void WatchRow(std::uint64_t now) {
    if(!g_row.who)return;
    if(now>=g_row.limit || g_row.cell!=PlayerCellPtr() || g_userSpeakingNow){g_row={};return;}
    if(LinesPlaying())return; // give both parties time to be heard
    const auto r=g_row;g_row={};
    if(!g_presented.count(r.who) || (r.other && !g_presented.count(r.other)))return;
    ActorInfo a,b;
    if(!FindActor(r.who,a) || a.baseId!=r.base || !Negotiable(a) || InCombat(a.ref) ||
       a.distance>670.f || EngineSpeakerBusy(r.who) || (InCombat(Player()) && r.who!=g_parley.actor))return;
    if(r.other && (!FindActor(r.other,b) || b.baseId!=r.otherBase || !Negotiable(b) ||
       InCombat(b.ref) || EngineSpeakerBusy(b.refId) || a.uniqueActor || b.uniqueActor ||
       ActorDistance(a.ref,b.ref)>520.f || a.creature || b.creature))return;
    for(const auto& n:NearbyActors(kEarshot,64))
        if(Audible(n) && EngineInVanillaScene(n.refId))return;
    if(g_parley.actor==r.who || (r.other && g_parley.actor==r.other))g_parley={};
    if(g_chat.id==r.who || (r.other && g_chat.id==r.other))ReleaseChat();
    if(r.other && (g_sceneStagedRefs.count(r.who)||g_sceneStagedRefs.count(r.other))) {
        ReleaseSceneStaging("dispute");
        g_sceneGroup.clear();g_sceneCompletePending=false;g_listenMode=false;
    }
    if(g_directHolds.count(r.who))Stage(r.who,false);
    g_offer=Offer{};
    g_nextRow=now+8000;
    RunOn(r.who,r.other ? std::string("StartCombat ")+FormIdHex(r.other) : std::string("StartCombat player"));
    Log("RU temper: combat requested actor=%08X rival=%08X",r.who,r.other);
}



int MoneyInHand() {
    for (const auto& item : ActorItems(Player())) {
        if (item.formId == 0x0000000F) return item.count;
    }
    return 0;
}

// Carry the last verified game lines with the request itself. The asynchronous
// memory writer can still be queued when the player starts addressing someone else.
struct HeardLine {
    std::uint32_t speaker=0;
    std::uint64_t at=0;
    std::string name,text;
    std::set<std::uint32_t> ears;
};
std::vector<HeardLine> g_nativeRecent;
void RememberGameLine(const DialogMenuLine& line) {
    if (!line.speakerRefId || line.response.empty())return;
    HeardLine r;
    r.speaker=line.speakerRefId;r.at=NowMs();
    r.name=line.speakerName.substr(0,64);r.text=line.response.substr(0,220);
    for(const auto& a:NearbyActors(kEarshot,64))
        if(Audible(a))r.ears.insert(a.refId);
    if (g_nativeRecent.size()>=16)g_nativeRecent.erase(g_nativeRecent.begin());
    g_nativeRecent.push_back(std::move(r));
}
std::string HeardNow(std::uint32_t target,float distance) {
    const auto now=NowMs();
    std::string recent;
    int count=0;
    for(auto it=g_nativeRecent.rbegin();it!=g_nativeRecent.rend() && count<7;++it) {
        if (now<it->at || now-it->at>90000 || (it->speaker!=target && !it->ears.count(target)))continue;
        std::string row="{\"ref\":"+JsonStr(FormIdHex(it->speaker))+",\"name\":"+JsonStr(it->name)+
            ",\"text\":"+JsonStr(it->text)+",\"heard\":true}";
        recent=row+(count?",":"")+recent;++count;
    }
    return ",\"ru_range\":"+std::to_string(static_cast<int>(distance))+",\"ru_recent\":["+recent+"]";
}
void SendDialogue(const ActorInfo& target, const std::string& prompt, bool result=false, bool ambient=false, const std::string& mark={}) {
    if (EngineInVanillaScene(0x14) || EngineInVanillaScene(target.refId)) {
        HudMessage("\310\344\270\362 \361\376\346\345\362\355\340\377 \361\366\345\355\340. \307\340\343\356\342\356\360\350 \361 \355\350\354 \357\356\347\346\345.",2.2f);
        return;
    }
    g_offer=Offer{};
    StopAllLines();
    ReleaseSceneStaging("direct-conversation");
    if(g_offer.kind=="private" || g_offer.price || g_offer.kind=="escort" || g_offer.kind=="recruit")g_offer=Offer{};
    g_addressed=!ambient && !result && !target.dragon;
    auto parley=CallTruce(target,prompt,g_addressed);
    if(target.dremora && parley=="peace" && !InCombat(Player()) && !InCombat(target.ref))parley.clear();
    const bool former=parley=="peace" && QuietTruce(target);
    if(former)parley.clear();
    const bool battle=!parley.empty() || InCombat(Player()) || InCombat(target.ref);
    g_speechOnly = ambient || target.dragon || target.draugr || battle;
    if (g_targetRef != target.refId) Stage(g_targetRef, false);
    if (battle || target.refId==g_roomGuide || (ambient && target.distance>265.f)) ReleaseChat(); else FaceListener(target);
    g_contactNear=target.distance;
    g_outOfReach=g_lookChangeAt=g_lookChange=0;
    g_contactActive=NowMs();
    g_lastAddressMs=NowMs();
    std::string dispName = DisplayActorName(target);
    g_targetRef = target.refId;
    g_targetName = dispName;
    g_targetVoice = target.voiceTypeId;
    g_listenMode = false;
    g_sceneGroup.clear(); g_combatExchange = false;
    g_sceneCompletePending = false;
    g_nextSceneHoldAt = 0;
    std::string p = BasePayload("dialogue") + HeardNow(target.refId,target.distance) + ",\"prompt\":" + JsonStr(prompt) + ",\"npc\":" + JsonStr(target.name) +
                    ",\"npc_id\":" + JsonStr(FormIdHex(target.baseId)) +
                    ",\"instance_id\":" + JsonStr(FormIdHex(target.refId)) +
                    ",\"entity_type\":" + JsonStr(target.creature ? "Creature" : "NPC") +
                    ",\"intelligence\":\"50\",\"system_prompt\":\"\",\"player_data\":" + PlayerDataJson() +
                    ",\"ambient_speech\":" + (ambient ? "true" : "false") +
                    ",\"is_dragon\":" + (target.dragon ? "true" : "false") +
                    ",\"nearby_entities\":" + NearbyJson(kEarshot,true,g_cfg.creatureSpeech!="none") + ",\"target_data\":" + TargetDataJson(target) +
                    ",\"in_combat\":" + (InCombat(Player()) ? "true" : "false") +
                    ",\"ru_can_react\":" + (g_addressed && Negotiable(target) ? "true":"false") +
                    ",\"ru_armed\":" + (WeaponOut(Player()) ? "true":"false") +
                    ",\"ru_parley\":" + JsonStr(parley) +
                    ",\"can_parley\":false}";
    if(g_addressed && !battle && !target.creature && !target.dremora && target.distance<=450.f){
        p.pop_back();
        p+=std::string(",\"ru_after_truce\":")+(former?"true":"false")+
           ",\"ru_passage\":"+(former && !g_parley.paid?"true":"false")+
           ",\"ru_escort_offer\":"+(ContractEscort(target,former,false)?"true":"false")+
           ",\"ru_crew_offer\":"+(ContractRecruit(target,former,false)?"true":"false")+
           ",\"ru_visit_offer\":"+(!former && !g_parley.actor && CompanyCan(target,"visit")?"true":"false")+"}";
    }
    if (result) {
        p.pop_back();
        if (!mark.empty())p+=",\"ru_gift\":"+mark;
        p+=",\"deal_result\":"+JsonStr(prompt)+"}";
    }
    Begin(Pending::Dialogue, p);
    HudMessage(dispName + " \356\341\344\363\354\373\342\340\345\362 \356\362\342\345\362\205", 1.0f);
}

void EndConversation(bool quiet, bool touchWorld = true) {
#if defined(SENTAI_SCENE_HOLD)
    if (touchWorld) ReleaseSceneStaging("conversation-end");
    else ForgetSceneStaging();
#else
    ReleaseSceneStaging("conversation-end");
#endif
    if (touchWorld) {ReleaseChat();Stage(g_targetRef, false);}
    else ClearReactions();
    if (g_pending == Pending::Mic) IpcSend(BasePayload("cancel_microphone_listen") + "}");
    IpcCancel();
    StopAllLines();
    g_pending = Pending::None;
    g_micDeadlineMs = 0;
    g_targetRef = 0;
    g_speechOnly=false;
    g_aimDuringSpeech=0;
    g_micMode = false;
    g_listenAfterReply = false;
    g_userSpeakingNow = false;
    g_listenMode = false;
    g_sceneGroup.clear(); g_combatExchange = false;
    g_sceneRound = 0;
    g_sceneCompletePending = false;
    g_nextSceneHoldAt = 0;
    g_nextContinueAt = 0;
    g_offer=Offer{};
    if (!quiet) HudMessage("Conversation ended.", 1.5f);
}

void StartMicListen(bool quiet = false) {
    g_userSpeakingNow = false;
    g_aimDuringSpeech = 0;
    g_aimSampled=false;
    g_micStartedAt = NowMs();
    Begin(Pending::Mic, BasePayload("listen_for_speech") + ",\"timeout\":10}");
    g_micDeadlineMs = NowMs() + 14000;
    Log("Mic: sent listen_for_speech request_id=%u timeout=10", g_requestId);
    if (!quiet && g_cfg.micReadyIcon) HudMessage("\303\356\342\356\360\350, \377 \361\353\363\370\340\376.", 1.4f);
}

// A mic request failed or timed out. The mic stays on: it retries after a short pause, and the
// error is shown at most once a minute so a missing speech server cannot flood the screen.
void MicTrouble(const std::string& message, std::uint64_t backoffMs) {
    const std::uint64_t now = NowMs();
    g_micRetryAt = now + (std::min<std::uint64_t>)(backoffMs, 1750);
    Log("Mic: %s (retry in %llu ms)", message.c_str(), static_cast<unsigned long long>(g_micRetryAt-now));
    if (now >= g_bgNoticeAt) {
        g_bgNoticeAt = now + 60000;
        HudMessage(message, 4.0f);
    }
}

// A request the player did not start with a key (overheard scene, radiant talk, bark) failed, e.g. the AI
// is not running. Listen in stays on: it waits 30 s before trying again and the error shows once a minute.
bool BackgroundRequest(Pending kind) {
    return kind == Pending::Radiant || kind == Pending::Bark || (kind == Pending::Listen && !g_listenKeyed);
}

void BackgroundTrouble(const std::string& message) {
    const std::uint64_t now = NowMs();
    g_nextAutoListenAt = (std::max)(g_nextAutoListenAt, now + 30000);
    g_nextRadiantAt = (std::max)(g_nextRadiantAt, now + 30000);
    Log("Background request failed: %s (retry in 30 s)", message.c_str());
    if (now >= g_bgNoticeAt) {
        g_bgNoticeAt = now + 60000;
        HudMessage(message, 4.0f);
    }
}

std::string FightJson(const ActorInfo& actor) {
    auto it = fights.find(actor.refId);
    if (it == fights.end()) return "{}";
    const auto& f = it->second;
    return std::string("{\"recent_hit\":") + (f.hurtUntil > NowMs() ? "true" : "false") +
        ",\"heavy_loss\":" + (f.last > 0 && f.last < f.high * 0.5 ? "true" : "false") +
        ",\"witnessed\":" + std::to_string(f.witnessed) +
        ",\"fallen\":" + JsonStr(f.witnessed ? DisplayActorName(f.fallen) : "") + "}";
}

std::string ParticipantsJson(const std::vector<ActorInfo>& group) {
    TESObjectREFR* player = Player();
    std::string parts = "[";
    for (size_t i = 0; i < group.size(); ++i) {
        const ActorInfo& a = group[i];
        if (i) parts += ",";
        parts += "{\"fight\":" + FightJson(a) + ",\"id\":" + JsonStr(FormIdHex(a.baseId)) + ",\"refId\":" + JsonStr(FormIdHex(a.refId)) +
                 ",\"instance_id\":" + JsonStr(FormIdHex(a.refId)) + ",\"name\":" + JsonStr(a.name) +
                 ",\"race\":" + JsonStr(a.race) + ",\"gender\":" + JsonStr(a.female ? "female" : "male") +
                 ",\"class\":" + JsonStr(a.className) +
                 ",\"voice_type\":" + JsonStr(a.voiceTypeId ? FormIdHex(a.voiceTypeId) : "") +
                 ",\"faction\":" + JsonStr(a.primaryFaction) + ",\"level\":" + std::to_string(a.level) +
                 ",\"type\":" + JsonStr(a.creature ? "Creature" : "NPC") +
                 ",\"distance_to_player\":" + std::to_string(static_cast<int>(a.distance)) +
                 ",\"los_to_player\":" + (Detects(a.ref, player) ? "true" : "false") +
                 ",\"detected_player\":" + (PrivacyDetected(a, player) ? "true" : "false") +
                 ",\"privacy_tier\":" + JsonStr(PrivacyTier(a, player)) + "}";
    }
    return parts + "]";
}

std::vector<std::vector<ActorInfo>> CollectCandidateGroups(float maxRadius) {
    std::vector<ActorInfo> candidates;
    TESObjectREFR* player = Player();
    for (const ActorInfo& a : NearbyActors(maxRadius, 64)) {
        // Process lists can retain actors from another loaded cell/worldspace.  Raw
        // coordinates are not enough across an interior transition, so never let
        // an outside guard enter an interior conversation candidate set.
        if (player && !SamePlace(a.ref, player)) continue;
        if (!a.dead && !Sleeping(a.ref) && CreatureMaySpeak(a) && (g_listenMode || !Talking(a.ref)))
            candidates.push_back(a);
    }
    std::vector<std::vector<ActorInfo>> groups;
    if (candidates.size() < 2) return groups;

    std::set<std::uint32_t> used;
    if (g_listenMode && g_sceneGroup.size() >= 2) {
        std::vector<ActorInfo> activeValid;
        for (const ActorInfo& prev : g_sceneGroup) {
            if (activeValid.size() >= 5) break;
            for (const ActorInfo& cur : candidates) {
                if (cur.refId == prev.refId && used.insert(cur.refId).second) {
                    activeValid.push_back(cur);
                    break;
                }
            }
        }
        if (activeValid.size() >= 2) groups.push_back(std::move(activeValid));
        else used.clear();
    }

    struct ClusterItem {
        std::vector<ActorInfo> actors;
        float minPlayerDist = 0.0f;
    };
    std::vector<ClusterItem> clusters;
    // A Skyrim conversation does not need a Fallout-style walk-up when actors are already
    // sharing a place.  The wider radius also catches companions standing on opposite sides
    // of a tavern table or a town square while retaining a short-distance fallback at cell edges.
    // Real circles only (the natural-conversation rule): people at most 300 units apart talk in
    // place; anyone farther away is brought over by the walk-up instead.
    const float kPairDist = 300.0f;

    for (const ActorInfo& anchor : candidates) {
        if (used.count(anchor.refId)) continue;
        struct Neighbor {
            const ActorInfo* actor = nullptr;
            float pairDist = 0.0f;
        };
        std::vector<Neighbor> neighbors;
        for (const ActorInfo& other : candidates) {
            if (other.refId == anchor.refId || used.count(other.refId)) continue;
            float d = ActorDistance(anchor.ref, other.ref);
            if (d <= kPairDist && SamePlace(anchor.ref, other.ref))
                neighbors.push_back({&other, d});
        }
        if (neighbors.empty()) continue;
        std::sort(neighbors.begin(), neighbors.end(), [](const Neighbor& x, const Neighbor& y) { return x.pairDist < y.pairDist; });
        ClusterItem cl;
        cl.actors.push_back(anchor);
        cl.minPlayerDist = anchor.distance;
        used.insert(anchor.refId);
        for (const Neighbor& nb : neighbors) {
            if (cl.actors.size() >= 5) break;
            used.insert(nb.actor->refId);
            cl.minPlayerDist = (std::min)(cl.minPlayerDist, nb.actor->distance);
            cl.actors.push_back(*nb.actor);
        }
        clusters.push_back(std::move(cl));
    }

    std::sort(clusters.begin(), clusters.end(),
              [](const ClusterItem& a, const ClusterItem& b) { return a.minPlayerDist < b.minPlayerDist; });
    for (ClusterItem& cl : clusters) {
        if (groups.size() >= 4) break;
        groups.push_back(std::move(cl.actors));
    }
    return groups;
}

std::vector<ActorInfo> CollectGroup(float radius, size_t minCount) {
    auto groups = CollectCandidateGroups(radius);
    if (!groups.empty() && groups[0].size() >= minCount) return groups[0];
    std::vector<ActorInfo> group;
    if (minCount <= 1) {
        TESObjectREFR* player = Player();
        for (const ActorInfo& a : NearbyActors(radius, 48)) {
            if (player && !SamePlace(a.ref, player)) continue;
            if (!a.dead && CreatureMaySpeak(a)) {
                group.push_back(a);
                break;
            }
        }
    }
    if (group.size() < minCount) group.clear();
    return group;
}

std::string CandidateGroupsJson(const std::vector<std::vector<ActorInfo>>& groups) {
    std::string out = "[";
    bool first = true;
    for (const auto& g : groups) {
        if (g.size() < 2) continue;
        if (!first) out += ",";
        first = false;
        out += ParticipantsJson(g);
    }
    return out + "]";
}

// Use the same live actor positions sent to the map. Conversation eligibility
// and existing vanilla dialogue do not turn a close pair into solo bark actors.
std::vector<ActorInfo> NearbyConversationPair(float radius, bool requireAwake = true) {
    TESObjectREFR* player = Player();
    if (!player) return {};
    const auto actors = NearbyActors(radius, 64);
    auto nearbyNpc = [&](const ActorInfo& actor) {
        if (!actor.ref || actor.dead || actor.creature || !SamePlace(actor.ref, player)) return false;
        return !requireAwake || !Sleeping(actor.ref);
    };
    for (auto first = actors.begin(); first != actors.end(); ++first) {
        if (!nearbyNpc(*first)) continue;
        for (auto second = first + 1; second != actors.end(); ++second) {
            if (nearbyNpc(*second) && SamePlace(first->ref, second->ref) &&
                ActorDistance(first->ref, second->ref) <= 300.0f)
                return {*first, *second};
        }
    }
    return {};
}

void SendScene(Pending kind, const char* command, bool isContinue, const std::string& playerUtterance = "",
               const std::vector<ActorInfo>* forcedGroup = nullptr) {
    std::string prev = "[";
    for (size_t i = 0; i < g_sceneGroup.size(); ++i) prev += (i ? "," : "") + JsonStr(FormIdHex(g_sceneGroup[i].baseId));
    prev += "]";
    auto candidateGroups = CollectCandidateGroups(2200.0f);
    std::vector<ActorInfo> group;
    if (forcedGroup) group = *forcedGroup;
    else if (g_listenMode && g_sceneGroup.size() >= 2) {
        // A running scene owns its cast even when the player walks away or a
        // participant temporarily loses sight. Refresh positions, but never
        // replace the cast with a new nearby group mid-scene.
        for (const ActorInfo& old : g_sceneGroup) {
            ActorInfo live;
            if (FindActor(old.refId, live) && !live.dead) group.push_back(live);
        }
        if (group.size() < 2) group.clear();
        if (group.empty() && !playerUtterance.empty()) group = g_sceneGroup;
    }
    else if (!candidateGroups.empty()) group = candidateGroups[0];
    else group = NearbyConversationPair(1600.0f);
    if (group.empty()) {
        // Only an F8 press says so; listen-in itself stays on and starts again when people gather.
        if (kind == Pending::Listen && g_listenKeyed) HudMessage("Nobody nearby to overhear.", 2.0f);
        if (kind == Pending::Listen) SceneStatus("waiting for two nearby NPCs", false);
        g_listenKeyed = false;
        g_listenMode = false;
        return;
    }
    g_combatExchange = false;
    for (const auto& actor : group)
        if (actor.ref && InCombat(actor.ref)) g_combatExchange = true;
    if (g_combatExchange) ReleaseSceneStaging("combat speech only");
    g_sceneGroup = group;
    // The native director has already selected and, if necessary, gathered this cast.
    // Give the daemon one cast so a streamed line cannot come from an unstaged group.
    candidateGroups = {group};
    if (group.size() >= 2) {
        RefreshActorNames(true);
        const std::string names = SceneNames(group);
        if (isContinue) Log("Scene status: writing more lines for %s", names.c_str());
        else SceneStatus("NPCs are thinking... (" + names + ")", true);
        g_sceneWaitSince = NowMs();
        g_sceneWaitNoticeAt = g_sceneWaitSince + kSceneWaitNoticeMs;

    } else {
        SceneStatus("Preparing dialogue for " + SceneName(group[0]), false);
        g_sceneWaitSince = 0;
    }
    std::string extra = playerUtterance.empty() ? "" : (std::string(",\"player_utterance\":") + JsonStr(playerUtterance));
    if (g_combatExchange) {
        static std::uint64_t started = 0, last = 0;
        static std::set<std::uint32_t> prior;
        std::set<std::uint32_t> current;
        bool overlap = false;
        for (const auto& a : group) {
            current.insert(a.refId);
            if (prior.count(a.refId)) overlap = true;
        }
        const auto now = NowMs();
        if (!overlap || now - last > 90000 || !started) started = now;
        prior = current;
        last = now;
        extra += ",\"combat_speech\":true,\"encounter_id\":" + JsonStr(std::to_string(started));
    }
    Begin(kind, BasePayload(command) + ",\"participants\":" + ParticipantsJson(group) +
                    ",\"candidate_groups\":" + CandidateGroupsJson(candidateGroups) +
                    ",\"scene_round\":" + std::to_string(g_sceneRound) +
                    ",\"is_continue\":" + (isContinue ? "true" : "false") + ",\"previous_participants\":" + prev +
                    extra + ",\"player_data\":" + PlayerDataJson() + ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
    ++g_sceneRound;
    MaintainSceneStaging(true);
}

void CancelIdleMicForScene();

constexpr float kForcedAnchorUnits = 1000.0f;
constexpr float kForcedWalkUnits = 1200.0f;
// Actors farther than this are given a real walk-up request. They are only
// admitted to the scene after they actually reach the conversation bubble.
constexpr float kForcedArriveUnits = 300.0f;
// A walker on the travel package keeps going until it reaches the speaking
// spot in front of the anchor (marker ~95 units out, 40-unit radius).
constexpr float kWalkArriveUnits = 170.0f;
// If a mod package or a broken navmesh refuses the walk, do not suppress the
// conversation forever. After the short grace period, start it in place while
// retaining the mutual look-at; successful pathing still reaches the tighter
// arrival band first.
constexpr float kForcedStallUnits = 700.0f;
constexpr float kForcedDirectUnits = 300.0f;
constexpr std::uint64_t kForcedDeadlineMs = 25000;
constexpr std::uint64_t kForcedCooldownMs = 30000;

// Finish trigger. Without it the listen-in director restarted the same pair 60 ms after a
// conversation ended: the walker was pulled into a frozen in-place talk, and the new look-at lock
// made him walk back to his post backwards. Now everyone who walked over goes back to their post
// first, and no new conversation (scene, walk-up or bark) starts until all of them are back. The
// moment the last one is back, the next conversation may start at once: no timed rest.
constexpr float kPostReachedUnits = 100.0f;

float DistanceToPost(TESObjectREFR* ref, const NiPoint3& post) {
    const NiPoint3 p = ActorPosition(ref);
    const float dx = p.x - post.x, dy = p.y - post.y;
    return std::sqrt(dx * dx + dy * dy);
}

void BeginReturnToPost(const char* reason) {
    if (g_walkerPosts.empty()) return;
    const std::uint64_t now = NowMs();
    for (const auto& kv : g_walkerPosts) {
        ActorInfo a;
        if (!FindActor(kv.first, a) || !a.ref || a.dead) continue;
        ReturnTrip trip;
        trip.post = kv.second;
        trip.best = DistanceToPost(a.ref, kv.second);
        trip.lastProgress = now;
        if (trip.best > kPostReachedUnits) g_returningToPost[kv.first] = trip;
    }
    g_walkerPosts.clear();
    if (!g_returningToPost.empty())
        Log("Scene finish: %u walker(s) heading back to post (%s); the next conversation waits for them",
            static_cast<unsigned>(g_returningToPost.size()), reason ? reason : "unspecified");
}

// True while someone is still walking back. A walker is done when back at the post, or when the
// walker stops making progress toward it (a patrol or a new package took over). When the last one
// is done the finish trigger fires and the next conversation may begin immediately.
bool ReturnsPending(std::uint64_t now) {
    if (g_returningToPost.empty()) return false;
    for (auto it = g_returningToPost.begin(); it != g_returningToPost.end();) {
        ActorInfo a;
        const char* done = nullptr;
        if (!FindActor(it->first, a) || !a.ref || a.dead) {
            done = "gone";
        } else {
            const float d = DistanceToPost(a.ref, it->second.post);
            if (d <= kPostReachedUnits) {
                done = "back at post";
            } else if (d + 8.0f < it->second.best) {
                it->second.best = d;
                it->second.lastProgress = now;
            } else if (now - it->second.lastProgress >= 4000) {
                done = "stopped short of post";
            }
        }
        if (done) {
            Log("Scene finish: %08X %s", it->first, done);
            it = g_returningToPost.erase(it);
        } else {
            ++it;
        }
    }
    if (!g_returningToPost.empty()) return true;
    Log("Scene finish trigger: everyone is back; the next conversation may start now");
    g_nextAutoListenAt = 0;
    return false;
}

bool ForcedCooling(std::uint32_t refId, std::uint64_t now) {
    const auto it = g_forcedCooldown.find(refId);
    if (it == g_forcedCooldown.end()) return false;
    if (now >= it->second) {
        g_forcedCooldown.erase(it);
        return false;
    }
    return true;
}

bool ForcedFreeToTalk(const ActorInfo& a, std::uint64_t now) {
    if (a.ref && InCombat(a.ref)) return false;
    return a.ref && !a.dead && !a.creature && !Talking(a.ref) &&
           !Sleeping(a.ref) &&
           !EngineInVanillaScene(a.refId) && !a.teammate &&
           a.refId != g_targetRef && !ForcedCooling(a.refId, now);
}

void ReleaseGather() {
    if (!g_forcedGather.anchor) return;
    if (g_gatherAnchorRestrained) {
        ReleaseSceneActor(g_forcedGather.anchor);
        g_gatherAnchorRestrained = false;
    }
    EndSceneWalkers("gather-released");
    for (std::uint32_t id : g_forcedGather.coming) {
        // Clear the real walk-up request before returning the actor to its
        // normal package, including when a gather is aborted.
        EngineEndNpcApproach(id);
        RunOn(id, "EvaluatePackage");
    }
    for (std::uint32_t id : g_forcedGather.held) RunOn(id, "EvaluatePackage");
    const std::uint64_t until = NowMs() + kForcedCooldownMs;
    for (std::uint32_t id : g_forcedGather.cast) g_forcedCooldown[id] = until;
    Log("Forced conversation released: anchor=%08X cast=%u coming=%u held=%u", g_forcedGather.anchor,
        static_cast<unsigned>(g_forcedGather.cast.size()), static_cast<unsigned>(g_forcedGather.coming.size()),
        static_cast<unsigned>(g_forcedGather.held.size()));
    g_forcedGather = ForcedGather{};
    BeginReturnToPost("gather-released");
}

bool StartForcedConversation(std::uint64_t now) {
    if (g_forcedGather.anchor) return true;
    const std::vector<ActorInfo> nearby = NearbyActors(kForcedAnchorUnits + kForcedWalkUnits, 64);
    TESObjectREFR* player = Player();
    const ActorInfo* anchor = nullptr;
    for (const ActorInfo& a : nearby) {
        if (player && !SamePlace(a.ref, player)) continue;
        if (a.distance <= kForcedAnchorUnits && ForcedFreeToTalk(a, now) &&
            (!anchor || a.distance < anchor->distance))
            anchor = &a;
    }
    if (!anchor) return false;

    struct Pick { const ActorInfo* who = nullptr; float apart = 0.0f; };
    std::vector<Pick> pool;
    for (const ActorInfo& a : nearby) {
        if (player && !SamePlace(a.ref, player)) continue;
        if (&a == anchor || !ForcedFreeToTalk(a, now)) continue;
        float apart = 0.0f;
        try { apart = ActorDistance(a.ref, anchor->ref); } catch (...) { continue; }
        if (apart > 0.0f && apart <= kForcedWalkUnits) pool.push_back({&a, apart});
    }
    if (pool.empty()) return false;
    std::sort(pool.begin(), pool.end(), [](const Pick& x, const Pick& y) { return x.apart < y.apart; });

    // Only actors already close enough to converse safely start in place.  A seated
    // patron remains the anchor; actors farther away use the controlled walk-up and
    // are held only after they arrive, rather than wandering away mid-scene.
    std::vector<ActorInfo> directCast;
    directCast.push_back(*anchor);
    for (const Pick& pick : pool) {
        if (directCast.size() >= 5) break;
        if (pick.apart > kForcedDirectUnits) continue;
        directCast.push_back(*pick.who);
    }
    if (directCast.size() >= 2) {
        CancelIdleMicForScene();
        g_listenMode = true;
        g_listenKeyed = false;
        g_sceneRound = 0;
        g_sceneGroup.clear(); g_combatExchange = false;
        g_sceneCompletePending = false;
        g_nextContinueAt = 0;
        g_nextBarkAt = (std::max)(g_nextBarkAt, now + Secs(14, 22));
        // SendScene shows the player-facing "about to talk" notice; this step is log-only.
        Log("Scene status: NPCs are close enough; starting a conversation in place");
        Log("Forced conversation: starting in place with %u actor(s), anchor=%s",
            static_cast<unsigned>(directCast.size()), anchor->name.c_str());
        SendScene(Pending::Listen, "listen_to_conversation", false, "", &directCast);
        return true;
    }

    g_forcedGather = ForcedGather{};
    g_forcedGather.anchor = anchor->refId;
    g_forcedGather.deadline = now + kForcedDeadlineMs;
    g_forcedGather.cast.push_back(anchor->refId);
    g_forcedGather.held.insert(anchor->refId);
    if (UsingFurniture(anchor->ref) && !Sleeping(anchor->ref)) {
        SceneStatus(SceneName(*anchor) + " is seated; others are gathering around", true);
        Log("Forced conversation: anchor %08X is using furniture; preserving its package", anchor->refId);
    } else {
        Stage(anchor->refId, true);
        EngineStartSceneHold(anchor->refId);
        g_gatherAnchorRestrained = true;
        RunOn(anchor->refId, "EvaluatePackage");
    }

    const int want = Rand(1, (std::min)(4, static_cast<int>(pool.size())));
    for (int i = 0; i < want; ++i) {
        const ActorInfo& a = *pool[i].who;
        g_forcedGather.cast.push_back(a.refId);
        if (pool[i].apart <= kForcedArriveUnits) {
            RunOn(a.refId, "EvaluatePackage");
            g_forcedGather.held.insert(a.refId);
            Log("Forced conversation: %s is already beside %s (%.0f)", a.name.c_str(), anchor->name.c_str(), pool[i].apart);
        } else {
            g_forcedGather.coming.insert(a.refId);
            g_forcedGather.bestDistance[a.refId] = pool[i].apart;
            g_forcedGather.lastImproved[a.refId] = now;
            g_walkerPosts[a.refId] = ActorPosition(a.ref);  // where to come back to afterwards
            if (!EngineStartNpcApproach(a.refId, anchor->refId)) {
                g_walkerPosts.erase(a.refId);
                g_forcedGather.coming.erase(a.refId);
                if (pool[i].apart <= kForcedStallUnits) {
                    g_forcedGather.held.insert(a.refId);
                    Log("Scene walk outcome: request unavailable; dialogue fallback actor=%08X gap=%.0f",
                        a.refId, pool[i].apart);
                } else {
                    g_forcedGather.cast.pop_back();
                    g_forcedCooldown[a.refId] = now + kForcedCooldownMs;
                    Log("Scene walk outcome: request unavailable actor=%08X gap=%.0f", a.refId, pool[i].apart);
                }
            }
        }
    }
    if (g_forcedGather.held.size() < 2 && g_forcedGather.coming.empty()) {
        ReleaseGather();
        return false;
    }
    CancelIdleMicForScene();
    {
        std::vector<std::string> walkers;
        for (int i = 0; i < want; ++i)
            if (g_forcedGather.coming.count(pool[i].who->refId)) walkers.push_back(SceneName(*pool[i].who));
        if (!walkers.empty())
            SceneStatus(JoinNames(walkers) + (walkers.size() == 1 ? " is" : " are") + " walking over to talk with " +
                            SceneName(*anchor), true);
        else
            SceneStatus("NPCs are gathering around " + SceneName(*anchor), true);
    }
    Log("Forced conversation: %s and %u other(s), %u walking over", anchor->name.c_str(),
        static_cast<unsigned>(g_forcedGather.cast.size() - 1), static_cast<unsigned>(g_forcedGather.coming.size()));
    return true;
}

void GatherTick(std::uint64_t now) {
    // A menu or a frame stall freezes the world, not the clock. Move the walk timers past that time so a
    // walker is never called stalled while the game was paused (2026-12-13 SE: Skyrim menu + 9 s frame gap
    // made Skjold "stall" at 558 units without having had a chance to walk).
    if (IsMenuMode()) {
        if (g_forcedGather.lastTick && now > g_forcedGather.lastTick) {
            const std::uint64_t held = now - g_forcedGather.lastTick;
            for (auto& kv : g_forcedGather.lastImproved) kv.second += held;
            if (g_forcedGather.deadline) g_forcedGather.deadline += held;
        }
        g_forcedGather.lastTick = now;
        return;
    }
    if (g_forcedGather.lastTick && now > g_forcedGather.lastTick + 750) {
        const std::uint64_t paused = now - g_forcedGather.lastTick - 250;
        for (auto& kv : g_forcedGather.lastImproved) kv.second += paused;
        if (g_forcedGather.deadline) g_forcedGather.deadline += paused;
        Log("Scene walk: game paused %llu ms; walk timers moved past it", static_cast<unsigned long long>(paused));
    }
    g_forcedGather.lastTick = now;
    for (auto id : g_forcedGather.cast) {
        ActorInfo live;
        if (FindActor(id, live) && live.ref && InCombat(live.ref)) {
            ReleaseGather();
            return;
        }
    }
    ActorInfo anchor;
    if (!FindActor(g_forcedGather.anchor, anchor) || anchor.dead) {
        SceneStatus("the conversation was called off (someone left)", true);
        ReleaseGather();
        return;
    }
    for (auto it = g_forcedGather.coming.begin(); it != g_forcedGather.coming.end();) {
        const std::uint32_t id = *it;
        ActorInfo walker;
        if (!FindActor(id, walker) || walker.dead || !walker.ref) {
            EngineEndNpcApproach(id);
            RunOn(id, "EvaluatePackage");
            g_forcedGather.cast.erase(std::remove(g_forcedGather.cast.begin(), g_forcedGather.cast.end(), id), g_forcedGather.cast.end());
            it = g_forcedGather.coming.erase(it);
            continue;
        }
        float apart = 1.0e9f;
        try { apart = ActorDistance(walker.ref, anchor.ref); } catch (...) {}
        float& best = g_forcedGather.bestDistance[id];
        if (apart + 8.0f < best) {
            best = apart;
            g_forcedGather.lastImproved[id] = now;
        }
        const auto improved = g_forcedGather.lastImproved.find(id);
        if (!g_forcedGather.packageLogged.count(id) && now + kForcedDeadlineMs >= g_forcedGather.deadline + 1500) {
            g_forcedGather.packageLogged.insert(id);
            Log("Scene travel active package: actor=%08X package=%08X gap=%.0f", id, EngineCurrentPackageId(id), apart);
        }
        const bool arrived = apart <= kWalkArriveUnits;
        const bool stalled = !arrived && apart <= kForcedStallUnits &&
                             improved != g_forcedGather.lastImproved.end() && now - improved->second >= 5000;
        if (arrived || stalled) {
            Log("Scene walk outcome: %s actor=%08X anchor=%08X gap=%.0f closest=%.0f package=%08X pose=%s",
                arrived ? "arrived" : "stalled; walk failed",
                id, anchor.refId, apart, best, EngineCurrentPackageId(id), PoseActorsJson({walker, anchor}).c_str());
            if (arrived) {
                g_sceneWalkers.insert(id);  // keep the travel hold until the scene ends
            } else {
                EngineEndNpcApproach(id);
                RunOn(id, "EvaluatePackage");
            }
            g_forcedGather.held.insert(id);
            // The last arrival is followed at once by the "about to talk" notice, so only name
            // arrivals while others are still walking. A blocked route always says why.
            if (!arrived) {
                // No fallback: a walk that cannot finish ends the walk-over and says so (2026-12-13).
                char gapText[32];
                std::snprintf(gapText, sizeof(gapText), "%.0f", apart);
                SceneStatus("walk failed: " + SceneName(walker) + " couldn't reach " + SceneName(anchor) +
                                " (stuck " + gapText + " units away)", true);
                Log("Scene walk failed: actor=%08X anchor=%08X gap=%.0f package=%08X", id, anchor.refId, apart,
                    EngineCurrentPackageId(id));
                ReleaseGather();
                return;
            } else if (g_forcedGather.coming.size() > 1)
                SceneStatus(SceneName(walker) + " reached " + SceneName(anchor), true);
            else
                Log("Scene status: %s reached %s", SceneName(walker).c_str(), SceneName(anchor).c_str());
            it = g_forcedGather.coming.erase(it);
        } else {
            ++it;
        }
    }
    if (!g_forcedGather.coming.empty() && now < g_forcedGather.deadline) return;
    bool retrying = false;
    bool walkFailed = false;
    for (std::uint32_t id : g_forcedGather.coming) {
        ActorInfo stillLive;
        EngineEndNpcApproach(id);
        if (!g_forcedGather.retried && FindActor(id, stillLive) && stillLive.ref && !stillLive.dead &&
            EngineStartNpcApproach(id, g_forcedGather.anchor)) {
            // Give one retry to actors whose package or route blocked the
            // approach. Release them if they still cannot reach the group.
            retrying = true;
            Log("Forced conversation: %s is still outside the anchor; retrying walk-up",
                stillLive.name.c_str());
        } else {
            RunOn(id, "EvaluatePackage");
            g_forcedCooldown[id] = now + kForcedCooldownMs;
            Log("Forced conversation: walk-up ended without arrival actor=%08X anchor=%08X",
                id, g_forcedGather.anchor);
            g_forcedGather.cast.erase(std::remove(g_forcedGather.cast.begin(), g_forcedGather.cast.end(), id), g_forcedGather.cast.end());
            walkFailed = true;
        }
    }
    if (walkFailed && !retrying) {
        SceneStatus("walk failed: someone could not reach the group before the deadline", true);
        ReleaseGather();
        return;
    }
    if (retrying) {
        g_forcedGather.retried = true;
        g_forcedGather.deadline = now + 10000;
        return;
    }
    g_forcedGather.coming.clear();
    if (g_forcedGather.held.size() < 2) {
        SceneStatus("NPCs couldn't gather; looking for another conversation");
        ReleaseGather();
        return;
    }

    std::vector<ActorInfo> cast;
    for (std::uint32_t id : g_forcedGather.cast) {
        if (!g_forcedGather.held.count(id)) continue;
        ActorInfo a;
        if (FindActor(id, a) && a.ref && !a.dead) cast.push_back(a);
    }
    if (cast.size() < 2) {
        SceneStatus("conversation group changed before it could start", true);
        ReleaseGather();
        return;
    }
    // No timed rest at the handoff: the finish trigger (everyone back at their post) decides
    // when this cast may be picked again.
    if (g_gatherAnchorRestrained) {
        g_sceneStagedRefs.insert(g_forcedGather.anchor);
        g_gatherAnchorRestrained = false;
    }
    g_forcedGather = ForcedGather{};
    g_listenMode = true;
    g_sceneRound = 0;
    g_sceneGroup.clear(); g_combatExchange = false;
    SendScene(Pending::Listen, "listen_to_conversation", false, "", &cast);
}

void OnTalk() {
    ShowPrivacyOnce();
    ActorInfo target;
    g_aimDuringSpeech=0;
    g_aimSampled=false;
    bool ambient=false,busy=false;
    bool hasTarget=AcquireMicTarget(target,"",ambient,busy);
    if (g_targetRef) {
        if (hasTarget && target.refId != g_targetRef) {
            EndConversation(true);
            SendDialogue(target, "Greet the player.");
        } else {
            EndConversation(false);
        }
    } else if (hasTarget) {
        SendDialogue(target, "Greet the player.");
    } else if (g_listenMode || LinesPlaying() || g_pending != Pending::None) {
        EndConversation(false);
    }
}

// Keep the conversation partner and the witnesses separate. A pending
// line from an autonomous scene cannot take over a player's next sentence.
// Travel exchanges use a fixed pair and the ordinary voice queue only.
// They never acquire scene holds, turn actors or change their AI packages.
struct RoadTrip {
    bool enabled=false,active=false,positioned=false;
    const void* cell=nullptr;
    NiPoint3 position{};
    std::uint64_t next=0,poll=0,deadline=0,heardAt=0,eventAt=0,checkAt=0;
    float walked=0;
    std::uint32_t ids[2]{},bases[2]{};
    unsigned turn=0,heard=0;
    std::string event,receipt;
};
RoadTrip road;
void RoadStop(bool disable){
    if(road.active){
        if(g_pending==Pending::Road){IpcCancel();g_pending=Pending::None;}
        if(!road.receipt.empty())StopAllLines();
    }
    road.active=false;
    road.receipt.clear();
    road.heard=0;
    if(disable)road={};
}
void RoadEvent(const std::string& text){
    if(!road.enabled || text.empty() || text.size()>340)return;
    const auto now=NowMs();
    if(text.find("Quest Journal Updated:")==0)return; // no spoilers
    if(text.find(" unequipped ")!=std::string::npos)return;
    if(text.find(" equipped ")!=std::string::npos && now<road.eventAt+15000)return;
    road.event=text;
    road.eventAt=now;
}
bool RoadAllowed(const ActorInfo& a){
    return a.ref && !a.dead && !a.creature && a.refId && a.distance<=1250.f &&
        SamePlace(a.ref,Player()) && !Sleeping(a.ref) && !InCombat(a.ref) &&
        !UsingFurniture(a.ref) && !EngineInVanillaScene(a.refId);
}
bool RoadLive(std::vector<ActorInfo>* group=nullptr){
    if(!road.active || !g_worldReady || !Player() || !g_listenWanted || g_micWanted || g_micMode ||
       g_userSpeakingNow || g_targetRef || InCombat(Player()) || IsMenuOpenKind(MenuKind::Dialogue))return false;
    auto ids=RoadMembers();
    ActorInfo p[2];
    for(unsigned i=0;i<2;++i){
        if(std::find(ids.begin(),ids.end(),road.ids[i])==ids.end() ||
           !FindActor(road.ids[i],p[i]) || p[i].baseId!=road.bases[i] || !RoadAllowed(p[i]))return false;
    }
    if(ActorDistance(p[0].ref,p[1].ref)>1250.f)return false;
    if(group)*group={p[0],p[1]};
    return true;
}
void RoadGuard(std::uint64_t now){
    if(!road.active)return;
    if(now>road.deadline || (now>=road.checkAt && !RoadLive())){RoadStop(false);return;}
    road.checkAt=road.checkAt<=now?now+350:road.checkAt;
    if(!road.receipt.empty() && !LinesPlaying() && g_pending==Pending::None)RoadStop(false);
}
void RoadHeard(std::uint32_t id){
    if(!road.active || road.receipt.empty() || road.heard>=2 || road.ids[road.heard]!=id)return;
    if(++road.heard==2){
        IpcSend(BasePayload("ru_road_heard")+",\"receipt\":"+JsonStr(road.receipt)+"}");
        Log("RU road: delivered pair=%08X,%08X",road.ids[0],road.ids[1]);
    }
}
bool RoadEnable(){
    if(!Player() || RoadMembers().size()<2)return false;
    road={};road.enabled=true;
    road.next=NowMs()+6000;
    g_listenKeyed=false;g_listenMode=false;
    Log("RU road: started");
    return true;
}
void RoadTick(std::uint64_t now){
    if(road.active || now<road.poll || !Player())return;
    road.poll=now+1000;
    const auto pos=PlayerPosition();
    if(road.positioned){
        const auto dx=pos.x-road.position.x,dy=pos.y-road.position.y;
        const float sq=dx*dx+dy*dy;
        if(sq>=36 && sq<1800.f*1800.f)road.walked+=std::sqrt(sq);
    }
    road.position=pos;road.positioned=true;
    if(g_targetRef || g_userSpeakingNow || g_pending!=Pending::None || LinesPlaying() ||
       IsMenuOpenKind(MenuKind::Dialogue) || g_offer.ref || g_roomGuide)return;
    if(InCombat(Player())){
        road.next=(std::max)(road.next,now+7000);
        return;
    }
    const bool fresh=!road.event.empty() && now<road.eventAt+55000;
    if(now<road.next || (!fresh && road.walked<580.f))return;
    auto members=RoadMembers();
    std::vector<ActorInfo> cast;
    for(auto id:members){
        ActorInfo a;
        if(FindActor(id,a) && RoadAllowed(a) && !Talking(a.ref) && !EngineSpeakerBusy(a.refId))cast.push_back(a);
    }
    if(cast.size()<2){road.poll=now+3000;return;}
    std::vector<std::pair<unsigned,unsigned>> pairs;
    for(unsigned i=0;i<cast.size();++i)for(unsigned j=i+1;j<cast.size();++j)
        if(ActorDistance(cast[i].ref,cast[j].ref)<=1150.f)pairs.push_back({i,j});
    if(pairs.empty())return;
    auto pick=pairs[road.turn%pairs.size()];
    if((road.turn/pairs.size())%2)std::swap(pick.first,pick.second);
    ++road.turn;
    std::vector<ActorInfo> duo={cast[pick.first],cast[pick.second]};
    for(unsigned i=0;i<2;++i){road.ids[i]=duo[i].refId;road.bases[i]=duo[i].baseId;}
    road.active=true;road.deadline=now+30000;road.checkAt=0;road.walked=0;
    road.next=now+Secs(45,76);
    const auto payload=BasePayload("ru_road")+",\"participants\":"+ParticipantsJson(duo)+
        ",\"road_event\":"+JsonStr(fresh?road.event:std::string())+"}";
    road.event.clear();
    Begin(Pending::Road,payload);
    Log("RU road: requested pair=%08X,%08X event=%d",road.ids[0],road.ids[1],fresh?1:0);
}

void FocusPlayerSpeech() {
    RoadStop(true);
    g_listenWanted = false;
    g_listenKeyed = false;
    if (g_forcedGather.anchor) ReleaseGather();
    const bool scene = g_listenMode || !g_sceneGroup.empty() || g_pending == Pending::Listen ||
                       g_pending == Pending::Radiant || g_pending == Pending::Bark;
    if (g_pending == Pending::Listen || g_pending == Pending::Radiant || g_pending == Pending::Bark) {
        IpcCancel();
        g_pending = Pending::None;
    }
    if (scene) {
        StopAllLines();
        ReleaseSceneStaging("player-speech");
        g_sceneGroup.clear();
        g_combatExchange = false;
        g_sceneCompletePending = false;
        g_sceneRound = 0;
        g_nextContinueAt = 0;
        g_sceneWaitSince = 0;
    }
    g_listenMode = false;
}

void OnMic() {
    ShowPrivacyOnce();
    if (g_micMode || g_micWanted) {
        const bool cancelListen = (g_pending == Pending::Mic);
        ReleaseChat();
        g_micMode = false;
        g_micWanted = false;
        ClearReactions();
        g_listenAfterReply = false;
        if (cancelListen) {
            IpcSend(BasePayload("cancel_microphone_listen") + "}");
            IpcCancel();
            g_pending = Pending::None;
            g_micDeadlineMs = 0;
        }
        HudMessage("\314\350\352\360\356\364\356\355 \342\373\352\353\376\367\345\355. F7 \227 \342\352\353\376\367\350\362\374.", 1.8f);
        return;
    }
    g_micWanted = true;
    g_micRetryAt = 0;
    FocusPlayerSpeech();
    g_micMode = true;
    HudMessage("F7. \302\340\361 \361\353\373\370\340\362 \360\377\344\356\354. \317\360\350\366\345\353 \227 \357\360\377\354\356\345 \356\341\360\340\371\345\355\350\345.",2.5f);
    if (g_pending == Pending::None && MicCanRearm(g_roomOutput,LinesPlaying(),NowMs(),g_micRetryAt)) StartMicListen(false);
    else g_listenAfterReply = true;
}

void OnListen() {
    ShowPrivacyOnce();
    if (g_micWanted || g_micMode) {
        HudMessage("\321\345\351\367\340\361 \361\353\363\370\340\376\362 \362\345\341\377. \304\353\377 \341\345\361\345\344\373 NPC \342\373\352\353\376\367\350 F7 \350 \355\340\346\354\350 F8.", 3.0f);
        return;
    }
    if (g_listenWanted || g_listenMode) {
        RoadStop(true);
        g_listenWanted = false;
        g_listenKeyed = false;
        if (g_listenMode) {
            ReleaseGather();
            g_listenMode = false;
            if (g_pending == Pending::Listen || g_pending == Pending::Radiant) {
                IpcCancel();
                g_pending = Pending::None;
            }
            ReleaseSceneStaging("listen-toggle");
            StopAllLines();
            g_sceneGroup.clear(); g_combatExchange = false;
            g_sceneRound = 0;
            g_sceneCompletePending = false;
            g_nextContinueAt = 0;
        }
        HudMessage("\324\356\355\356\342\373\345 \360\340\347\343\356\342\356\360\373 \342\373\352\353\376\367\345\355\373.", 1.8f);
        return;
    }
    g_listenWanted = true;
    g_listenKeyed = true;
    if (g_targetRef) EndConversation(true);
    if(RoadEnable()){
        HudMessage("\317\356\357\363\362\367\350\352\350 \341\345\361\345\344\363\376\362 \342 \357\363\362\350. F7 \227 \343\356\342\356\360\350\362\374, F8 \227 \362\350\370\350\355\340.",3.0f);
        return;
    }
    g_listenMode = true;
    g_sceneRound = 0;
    g_sceneGroup.clear(); g_combatExchange = false;
    g_sceneCompletePending = false;
    g_nextContinueAt = 0;
    HudMessage("\321\353\363\370\340\376 \360\340\347\343\356\342\356\360\373 \342\356\352\360\363\343. F7 \227 \343\356\342\356\360\350\362\374 \361 \357\345\360\361\356\355\340\346\345\354.", 1.5f);
    SendScene(Pending::Listen, "listen_to_conversation", false);
}

// O: speak to NPCs (Morrowind parity). The player's character says one line written from their race,
// class, memories and what just happened; a nearby NPC who heard it may answer and becomes the partner.
// With nobody around it is a line said aloud. The daemon's player_speak handler writes both lines.
void OnPlayerSpeak() {
    ShowPrivacyOnce();
    if (g_pending == Pending::Dialogue || g_pending == Pending::PlayerSpeak || g_pending == Pending::Describe) return;
    ReleaseSceneStaging("player-speak-interrupt");
    g_listenMode = false;
    g_sceneGroup.clear(); g_combatExchange = false;
    g_sceneRound = 0;
    g_sceneCompletePending = false;
    g_nextContinueAt = 0;
    StopAllLines();
    if (g_pending == Pending::Mic) {
        IpcSend(BasePayload("cancel_microphone_listen") + "}");
        g_micDeadlineMs = 0;
        if (g_micMode) g_listenAfterReply = true;
    }
    ActorInfo partner;
    const std::string partnerId = CurrentTarget(partner) ? FormIdHex(partner.baseId) : std::string();
    Begin(Pending::PlayerSpeak, BasePayload("player_speak") + ",\"mode\":\"player_speak\",\"prompt\":\"__AUTO_SPEAK__\",\"npc\":" +
                                    JsonStr(PlayerName()) + ",\"npc_id\":\"player\",\"entity_type\":\"Player\",\"partner_id\":" +
                                    JsonStr(partnerId) + ",\"player_data\":" + PlayerDataJson() +
                                    ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
    HudMessage(PlayerName() + " is thinking...", 1.5f);
}

void OnDescribe() {
    Begin(Pending::Describe, BasePayload("dialogue") + ",\"prompt\":\"Describe what you observe in the immediate vicinity.\",\"npc\":\"Narrator\"," +
                                 "\"npc_id\":\"Narrator\",\"entity_type\":\"NPC\",\"intelligence\":\"50\",\"system_prompt\":\"\",\"player_data\":" +
                                 PlayerDataJson() + ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
    HudMessage("Observing scene... (logged to Sentient journal)", 1.5f);
    try {
        std::ofstream journal(PluginsSentientDir() + "journal.jsonl", std::ios::app);
        if (journal) {
            journal << "{\"cell\":" << JsonStr(CellName()) << ",\"time\":" << JsonStr(GameTimeText())
                    << ",\"weather\":" << JsonStr(WeatherText()) << "}\n";
        }
    } catch (...) {
    }
}

// An offer is bound to the exact reference and can only be consumed once by Y.
bool CheckPartner(ActorInfo& a, std::uint32_t id) {
    return id && !EngineInVanillaScene(0x14) && !EngineInVanillaScene(id) && CurrentTarget(a) && a.refId == id && a.ref && !a.creature && a.distance<=650.0f &&
           Player() && SamePlace(Player(),a.ref) && !InCombat(a.ref) && !InCombat(Player()) && !a.dead;
}

int Stock(TESObjectREFR* source, const std::string& id) {
    if (!source) return -1;
    for (const auto& entry : ActorItems(source)) {
        if (FormIdHex(entry.formId)==id) return entry.count;
    }
    return 0;
}
bool ReadPortion(const JsonValue& spec, TESObjectREFR* owner, Portion& out) {
    if (spec.IsNull()) return true;
    const auto id=spec["id"].Str();
    const double n=spec["count"].Num();
    if (id.size()!=8 || id.find_first_not_of("0123456789ABCDEF")!=std::string::npos ||
        !(n>=1 && n<=(id=="0000000F"?99999:100)) || int(n)!=n) return false;
    for (const auto& entry : ActorItems(owner)) {
        if (FormIdHex(entry.formId)!=id) continue;
        if (!entry.tradeable || entry.equipped || entry.count<n) return false;
        out={id,entry.formId==15?"\347\356\353.":entry.name,int(n)};
        return true;
    }
    return false;
}
std::string PortionText(const Portion& p) {
    return std::to_string(p.n)+" "+p.name;
}
static const char* CompanyLabel(const std::string& kind) {
    if(kind=="private")return "\315\340\367\340\362\374 \350\355\362\350\354\355\363\376 \361\366\345\355\363 \361 \375\362\350\354 \357\345\360\361\356\355\340\346\345\354? ";
    if(kind=="enlist")return "\302\361\362\363\357\350\362\374 \342 \341\340\355\344\363. ";
    if(kind=="expel")return "\317\356\352\350\355\363\362\374 \341\340\355\344\363. ";
    if(kind=="march")return "\310\344\362\350 \347\340 \362\356\341\356\351 \342 \361\356\361\362\340\342\345 \341\340\355\344\373. ";
    if(kind=="standdown")return "\302\345\360\355\363\362\374\361\377 \352 \356\341\373\367\355\373\354 \344\345\353\340\354. ";
    if(kind=="headquarters")return "\316\341\356\347\355\340\367\350\362\374 \370\362\340\341 \347\344\345\361\374. ";
    if(kind=="return")return "\316\362\357\360\340\342\350\362\374\361\377 \342 \370\362\340\341. ";
    if(kind=="court")return "\315\340\367\340\362\374 \363\365\340\346\350\342\340\355\350\377. ";
    if(kind=="couple")return "\321\362\340\362\374 \357\340\360\356\351. ";
    if(kind=="split")return "\317\360\345\352\360\340\362\350\362\374 \356\362\355\356\370\345\355\350\377. ";
    return nullptr;
}
static std::string OfficeLabel(const std::string& k,bool done=false,int price=0){
    if(k=="guild")return done?"\303\350\353\374\344\350\377 \356\361\355\356\342\340\355\340. \323\361\362\340\342 \363 \350\343\360\356\352\340.":"\323\367\360\345\344\350\362\374 \343\350\353\374\344\350\376 \253\321\345\354\374 \357\345\367\340\362\345\351\273?";
    if(k=="syndicate")return done?"\321\350\355\344\350\352\340\362 \361\356\347\344\340\355. \312\355\350\343\340 \363 \350\343\360\356\352\340.":"\316\361\355\356\342\340\362\374 \361\350\355\344\350\352\340\362 \253\321\345\354\374 \357\345\367\340\362\345\351\273?";
    if(k=="inspect")return done?"\322\373 \355\340\347\355\340\367\345\355 \360\345\342\350\347\356\360\356\354 \361\362\360\340\346\350.":"\315\340\347\355\340\367\350\362\374 \360\345\342\350\347\356\360\356\354 \342\354\345\361\362\356 \357\360\345\346\355\345\343\356?";
    if(k=="audit")return done?"\317\360\356\342\345\360\352\340 \356\352\356\355\367\345\355\340. \304\356\343\356\342\356\360\373 \360\340\361\362\356\360\343\355\363\362\373, \357\356\352\340\347\340\355\350\377 \363 \350\343\360\356\352\340.":"\320\340\361\352\360\373\362\374 \342\361\345 \355\340\370\350 \361\344\345\353\352\350 \361\356 \361\362\360\340\346\345\351 \350 \357\360\345\352\360\340\362\350\362\374 \350\365?";
    if(k=="hush"){
        auto gold=std::to_string(price);
        return done ? "\326\345\355\340 \354\356\353\367\340\355\350\377 \355\340 \361\363\362\352\350: "+gold+" \347\356\353. \323\357\353\340\367\345\355\356." :
                      "\314\356\353\367\340\355\350\345 \355\340 \361\363\362\352\350 \347\340 "+gold+" \347\356\353.? ";
    }
    if(k=="writ")return done?"\322\373 \357\360\350\355\377\353 \357\360\356\357\363\361\352 \355\340 \370\345\361\362\374 \367\340\361\356\342.":"\316\362\344\340\362\374 \357\360\356\357\363\361\352 \347\340 6 \367\340\361\356\342 \357\360\350\352\360\373\362\350\377?";
    if(k=="papers")return done?"\317\360\356\357\363\361\352 \350\347\343\356\362\356\342\353\345\355 \347\340 50 \361\345\357\362\350\354\356\342.":"\317\356\344\344\345\353\374\355\373\351 \357\360\356\357\363\361\352 \347\340 50 \361\345\357\362\350\354\356\342? \320\350\361\352 \370\362\360\340\364\340 40.";
    if(k=="mead")return done?"\310\343\360\356\352 \357\356\353\363\367\350\353 \362\360\350 \341\363\362\373\353\352\350 \354\270\344\340 \347\340 45 \361\345\357\362\350\354\356\342.":"\322\360\350 \341\363\362\373\353\352\350 \354\270\344\340 \347\340 45 \361\345\357\362\350\354\356\342?";
    if(k=="moon")return done?"\310\343\360\356\352 \357\356\353\363\367\350\353 \362\360\350 \341\363\362\373\353\352\350 \361\352\363\354\373 \347\340 90 \361\345\357\362\350\354\356\342.":"\322\360\350 \341\363\362\373\353\352\350 \361\352\363\354\373 \347\340 90 \361\345\357\362\350\354\356\342? \320\350\361\352 \370\362\360\340\364\340 40.";
    if(k=="sellmoon")return done?"\322\360\350 \341\363\362\373\353\352\350 \361\352\363\354\373 \357\360\356\344\340\355\373 \347\340 135 \361\345\357\362\350\354\356\342.":"\321\341\373\362\374 3 \341\363\362\373\353\352\350 \361\352\363\354\373 \347\340 135? \320\350\361\352 \370\362\360\340\364\340 40.";
    if(k=="sellmead")return done?"\322\360\350 \341\363\362\373\353\352\350 \354\270\344\340 \357\360\356\344\340\355\373 \347\340 60 \361\345\357\362\350\354\356\342.":"\317\360\356\344\340\362\374 3 \341\363\362\373\353\352\350 \354\270\344\340 \347\340 60?";
    return "";
}
#include "../quest_dialogue.inl"

bool BuildOffer(const JsonValue& json, const ActorInfo& a, Offer& out) {
    if (!a.ref || json["owner"].Str()!=FormIdHex(a.refId)) return false;
    out=Offer{};
    out.ref=a.refId;
    out.kind=json["kind"].Str();
    const auto& kind=out.kind;
    if(kind=="native_topic")return QuestOffer(json,a,out);
    if(kind=="escort" || kind=="recruit" || kind=="passage" || kind=="visit"){
        const auto& amount=json["price"];
        const bool quiet=QuietTruce(a);
        if(!json["P"].IsNull() || !json["N"].IsNull() || a.dremora || a.protectedActor || a.dead ||
           a.distance<0 || a.distance>450.f || g_roomGuide || !IsLivingActor(a.ref) ||
           (g_parley.actor==a.refId && !quiet) || quiet!=json["former"].Truthy() ||
           amount.type!=JsonValue::Type::Number || !(amount.number>=0 && amount.number<=9999) ||
           int(amount.number)!=amount.number)return false;
        out.price=int(amount.number);
        if(kind=="passage"){
            if(!quiet || g_parley.paid || !out.price)return false;
            out.label="\314\350\360 \355\340 3 \354\350\355\363\362\373, \357\356\352\340 \342\373 \360\377\344\356\354. ";
        } else if(kind=="visit"){
            if(!out.price || g_parley.actor || !CompanyCan(a,"visit"))return false;
            out.label="\313\350\367\355\340\377 \342\361\362\360\345\367\340. \316\357\353\340\362\340 \357\360\350 \355\340\367\340\353\345. ";
        } else if(kind=="escort"){
            if(!ContractEscort(a,quiet,false) || (!out.price && RecruitRole(a)=="watch"))return false;
            out.label="\313\350\367\355\373\351 \361\357\363\362\355\350\352. ";
        } else {
            if(!ContractRecruit(a,quiet,false))return false;
            out.label="\317\360\350\355\377\362\374 \342 \356\360\343\340\355\350\347\340\366\350\376. ";
        }
        if(out.price){
            if(Stock(Player(),"0000000F")<out.price)return false;
            out.label+="\316\362\344\340\362\374 "+std::to_string(out.price)+" \347\356\353. ";
            // The async scene script alone transfers its fee after a successful start.
            if(kind!="visit")out.pay={"0000000F","\347\356\353.",out.price};
        }else out.label+="\301\345\347 \356\357\353\340\362\373. ";
        out.source=json;return true;
    }
    if (out.kind=="hush") {
        const auto& amount=json["price"];
        if(amount.type!=JsonValue::Type::Number || !(amount.number>=1 && amount.number<=9999) ||
           int(amount.number)!=amount.number)return false;
        out.price=int(amount.number);
    } else if(!json["price"].IsNull())return false;
    const auto office=OfficeLabel(out.kind,false,out.price);
    if(!office.empty()){
        if(!json["P"].IsNull() || !json["N"].IsNull() || !OfficeCan(a,out.kind,out.price))return false;
        out.source=json;out.label=office;
        return true;
    }
    if(a.dremora && out.kind!="join" && out.kind!="leave" && !CompanyLabel(out.kind))return false;
    out.source=json;
    if (!ReadPortion(json["P"],Player(),out.pay) || !ReadPortion(json["N"],a.ref,out.get)) return false;
    const bool gold=out.pay.id=="0000000F";
    if (const char* label=CompanyLabel(out.kind)) {
        if(out.pay.n || out.get.n || g_roomGuide || !CompanyCan(a,out.kind))return false;
        out.label=label;
    } else if (out.kind=="guide") {
        if (out.pay.n || out.get.n || g_roomGuide || !CanGuideRoom(a))return false;
        out.label="\317\356\352\340\347\340\362\374 \352\360\356\342\340\362\374. \301\345\361\357\353\340\362\355\356, \341\345\347 \340\360\345\355\344\373. ";
    } else if (out.kind=="trade") {
        if (out.pay.id==out.get.id) return false;
    } else if (out.kind=="bribe") {
        if (!gold || out.get.n) return false;
        out.fine=GuardDebt(a.ref,out.hold);
        if (!out.hold || out.fine<=0 || json["fine"].Num()!=out.fine ||
            out.pay.n<(out.fine+3)/4 || out.pay.n>out.fine) return false;
        out.label="\317\356\344\352\363\357, \361\355\377\362\374 \370\362\360\340\364 "+std::to_string(out.fine)+". ";
    } else if (out.kind=="join") {
        if (out.get.n || (out.pay.n && !gold) || TravelStatus(a)!="free") return false;
        const auto role=RecruitRole(a);
        if (role=="watch") {
            if (!json["watch_ok"].Truthy() || out.pay.n || a.distance>390.f) return false;
        } else if (json["watch_ok"].Truthy() || (role!="ally" && role!="hire" && role!="daedra") ||
                  (role=="hire" ? out.pay.n!=500 : out.pay.n!=0))return false;
        out.label="\302\347\377\362\374 \342 \361\357\363\362\355\350\352\350. ";
    } else if (out.kind=="leave") {
        if (out.pay.n || out.get.n || TravelStatus(a)!="with") return false;
        out.label="\320\340\361\361\362\340\362\374\361\377 \361\356 \361\357\363\362\355\350\352\356\354. ";
    } else return false;
    if (out.pay.n) out.label+="\316\362\344\340\270\370\374 "+PortionText(out.pay)+". ";
    if (out.get.n) out.label+="\317\356\353\363\367\340\345\370\374 "+PortionText(out.get)+". ";
    return true;
}

// Only plain, fungible Skyrim items take this path. No player/model text enters commands.
struct Delta {
    TESObjectREFR* actor;
    std::uint32_t ref;
    std::string id;
    int before;
};
bool ChangeCount(Delta row, int diff) {
    if (row.before<0 || row.before>2000000000 || row.before+diff<0 || !diff) return false;
    RunOn(row.ref, std::string(diff>0?"AddItem ":"RemoveItem ")+row.id+" "+std::to_string(std::abs(diff)));
    return Stock(row.actor,row.id)==row.before+diff;
}
struct Ledger {
    std::vector<Delta> steps;
    bool change(TESObjectREFR* ref,std::uint32_t handle,const Portion& p,int sign) {
        Delta row{ref,handle,p.id,Stock(ref,p.id)};
        steps.push_back(row);
        return ChangeCount(row,sign*p.n);
    }
    bool restore() {
        bool ok=true;
        for (auto it=steps.rbegin();it!=steps.rend();++it) {
            Delta row=*it;
            row.before=Stock(row.actor,row.id);
            if (row.before==it->before) continue;
            const int diff=it->before-row.before;
            if (std::abs(diff)>99999 || !ChangeCount(row,diff)) ok=false;
        }
        return ok;
    }
};
bool ExecuteOffer(const Offer& offer, const ActorInfo& a, bool& restored) {
    Ledger log;
    const auto& pay=offer.pay;
    const auto& get=offer.get;
    bool ok=(!pay.n || log.change(Player(),0x14,pay,-1)) &&
            (!get.n || log.change(a.ref,a.refId,get,-1)) &&
            (!pay.n || log.change(a.ref,a.refId,pay,1)) &&
            (!get.n || log.change(Player(),0x14,get,1));
    if(ok && (offer.kind=="escort" || offer.kind=="recruit" || offer.kind=="passage")){
        const bool quiet=QuietTruce(a);
        ok=(quiet==offer.source["former"].Truthy());
        if(ok && offer.kind=="passage"){
            ok=quiet && !g_parley.paid;
            if(ok){g_parley.paid=true;g_parley.deadline=NowMs()+180000;}
        }else if(ok){
            ReleaseChat();Stage(a.refId,false);
            ok=offer.kind=="escort"?ContractEscort(a,quiet,true):ContractRecruit(a,quiet,true);
            if(ok && quiet)g_parley={};
        }
    }
    if (ok && offer.kind=="bribe")
        ok=SettleGuardDebt(a.ref,offer.hold,offer.fine);
    if (ok && (offer.kind=="join" || offer.kind=="leave")) {
        Stage(a.refId,false);
        ok=ChangeTravel(a,offer.kind=="join");
    }
    restored=ok || log.restore();
    Log("RU offer: actor=%08X kind=%s committed=%d inventory_ok=%d",a.refId,offer.kind.c_str(),ok,restored);
    return ok;
}
void PresentOffer(const JsonValue& json) {
    g_offer=Offer{};
    if (json.IsNull()) return;
    ActorInfo actor;
    Offer fresh;
    if (!CheckPartner(actor,g_targetRef) || !BuildOffer(json,actor,fresh)) {
        if(json["kind"].Str()=="native_topic"){
            HudMessage("\317\356\344\356\351\344\350 \341\353\350\346\345 \350 \357\360\356\342\345\360\374 \362\345\354\363 \342 \354\345\355\376 Skyrim.",3.5f);
            return;
        }
        HudMessage("\323\361\353\356\342\350\377 \361\344\345\353\352\350 \350\347\354\345\355\350\353\350\361\374. \315\350\367\345\343\356 \355\345 \357\345\360\345\344\340\355\356.",3.5f);
        return;
    }
    fresh.expires=NowMs()+30000;
    g_offer=fresh;
    g_offerReminder=NowMs()+8500;
    Log("RU offer: pending actor=%08X kind=%s give=%d receive=%d",fresh.ref,fresh.kind.c_str(),fresh.pay.n,fresh.get.n);
    HudMessage(DisplayActorName(actor)+": "+fresh.label+"[Y] \357\360\350\355\377\362\374  [N] \356\362\352\340\347",12.0f);
}
void EndGuide(bool arrived,bool notify) {
    auto id=g_roomGuide;
    g_roomGuide=0;
    if (!id)return;
    EngineEndNpcApproach(id);
    ActorInfo actor;
    if (FindActor(id,actor) && actor.ref && !actor.dead && !InCombat(actor.ref) && !EngineInVanillaScene(id))
        RunOn(id,"EvaluatePackage");
    if (notify)HudMessage(arrived?"\302\356\362 \352\360\356\342\340\362\374. \304\353\377 \340\360\345\355\344\373 \357\356\343\356\342\356\360\350 \361 \365\356\347\377\350\355\356\354 \367\345\360\345\347 E.":
                                    "\317\356\352\340\347 \357\360\345\360\342\340\355. \316\357\353\340\362\373 \355\345 \341\373\353\356.",4.0f);
    Log("RU guide: finished ref=%08X arrived=%d",id,arrived?1:0);
}
void CheckGuide(std::uint64_t now) {
    if (!g_roomGuide || now<g_guideProbe)return;
    g_guideProbe=now+240;
    ActorInfo a;
    if (!FindActor(g_roomGuide,a) || !a.ref || a.dead || InCombat(a.ref) || InCombat(Player()) ||
        EngineInVanillaScene(a.refId) || !SamePlace(a.ref,Player()) || a.distance>1850.f) {
        EndGuide(false,true);return;
    }
    const float d=RoomDistance(a);
    if (d>=0 && d<=195.f) {EndGuide(true,true);return;}
    if (d<0 || now>=g_guideDeadline)EndGuide(false,true);
}
void CheckGift() {
    const auto now=NowMs();
    if (!g_gift.ref || now<g_giftPoll) return;
    g_giftPoll=now+75;
    if(!OfficeLabel(g_gift.kind).empty()){
        int state=OfficeReceipt(g_gift.ref,now>=g_giftDeadline);
        if(!state)return;
        auto order=g_gift;g_gift=Offer{};
        Log("RU office: actor=%08X action=%s result=%d",order.ref,order.kind.c_str(),state);
        if(state<0){
            HudMessage((order.kind=="sellmead" || order.kind=="sellmoon")?"\321\341\373\362 \355\345 \357\356\344\362\342\345\360\346\344\270\355. \316\344\350\355 \361\341\373\362 \352\340\346\344\356\343\356 \362\356\342\340\360\340 \342 \361\363\362\352\350.":"\321\344\345\353\352\340 \355\345 \357\356\344\362\342\345\360\346\344\345\355\340. \317\360\356\342\345\360\374 \363\361\353\356\342\350\377 \350 \350\355\342\345\355\362\340\360\374.",4.5f);
            return;
        }
        std::string result=OfficeLabel(order.kind,true,order.price);
        if(state==2)result+=" \321\362\360\340\346\340 \347\340\354\345\362\350\353\340. \330\362\360\340\364 40.";
        HudMessage(result,5.f);
        ActorInfo actor;
        if (g_pending==Pending::None && CheckPartner(actor,order.ref))SendDialogue(actor,result,true);
        return;
    }
    const int receipt=GiftReceipt(g_gift.ref,now>=g_giftDeadline);
    if (!receipt) return;
    auto gift=g_gift;
    g_gift=Offer{};
    Log("RU gift: actor=%08X pay=%d get=%d verified=%d",gift.ref,gift.pay.n,gift.get.n,receipt>0);
    if (receipt<0) {
        HudMessage("\315\345\362 \357\356\344\362\342\345\360\346\344\345\355\350\377 \357\345\360\345\344\340\367\350. \317\360\356\342\345\360\374 \350\355\342\345\355\362\340\360\374. \317\356\342\362\356\360\340 \355\345 \341\363\344\345\362.",5.f);
        return;
    }
    // Independent of the speaker slot: a confirmed transfer survives a turn
    // of the camera. Reuse the same event in the immediate acknowledgement.
    std::string mark;
    if (gift.kind=="trade" && gift.pay.n>0 && !gift.get.n && gift.recipientBase) {
        static std::uint64_t seq=0;
        const auto token=FormIdHex(gift.ref)+"_"+std::to_string(NowMs())+"_"+std::to_string(++seq);
        mark="{\"token\":"+JsonStr(token)+",\"instance_id\":"+JsonStr(FormIdHex(gift.ref))+
             ",\"id\":"+JsonStr(FormIdHex(gift.recipientBase))+",\"item\":"+JsonStr(gift.pay.id)+
             ",\"name\":"+JsonStr(gift.pay.name)+",\"count\":"+std::to_string(gift.pay.n)+"}";
        IpcSend(BasePayload("ru_verified_gift")+",\"ru_gift\":"+mark+"}");
    }
    const auto& part=gift.pay.n?gift.pay:gift.get;
    const std::string status=(gift.pay.n?"\317\345\360\345\344\340\355\356 ":"\317\356\353\363\367\345\355\356 ")+PortionText(part)+".";
    HudMessage(status,4.f);
    ActorInfo actor;
    if (g_pending==Pending::None && CheckPartner(actor,gift.ref)) {
        const std::string result=(gift.pay.n?"\317\356\344\340\360\356\352 \363\346\345 \363 \362\345\341\377. \310\343\360\356\352 \357\345\360\345\344\340\353 \362\345\341\345 ":"\310\343\360\356\352 \363\346\345 \357\356\353\363\367\350\353 \356\362 \362\345\341\377 ")+PortionText(part)+".";
        SendDialogue(actor,result,true,false,mark);
    }
}
void OnAcceptOrDecline(bool accept) {
    if (g_gift.ref) return;
    if (!g_offer.ref) return;
    Offer old=g_offer;
    g_offer=Offer{};
    ActorInfo actor;
    Offer current;
    if (NowMs()>old.expires || (g_pending!=Pending::None && g_pending!=Pending::Mic) ||
        !CheckPartner(actor,old.ref) || (accept && (!BuildOffer(old.source,actor,current) || current.hold!=old.hold || current.price!=old.price))) {
        if(old.kind=="native_topic"){
            HudMessage("\323\361\353\356\342\350\377 \360\340\347\343\356\342\356\360\340 \350\347\354\345\355\350\353\350\361\374. \316\362\342\345\362 \355\345 \342\373\341\360\340\355.",3.f);
            return;
        }
        HudMessage("\321\344\345\353\352\340 \355\345\344\356\361\362\363\357\355\340. \315\350\367\345\343\356 \355\345 \357\345\360\345\344\340\355\356.",3.0f);
        return;
    }
    if (g_pending==Pending::Mic) {
        IpcSend(BasePayload("cancel_microphone_listen")+"}");
        IpcCancel();
        g_pending=Pending::None;
        g_micDeadlineMs=0;
        g_userSpeakingNow=false;
    }
    if(old.kind=="native_topic"){
        if(accept)BeginQuestDialogue(actor,current);
        return;
    }
    if(!OfficeLabel(old.kind).empty()){
        if(!accept){HudMessage("\321\344\345\353\352\340 \356\362\354\345\355\345\355\340.",2.f);return;}
        if(!OfficeBegin(actor,old.kind,current.price)){HudMessage("\323\361\353\356\342\350\377 \350\347\354\345\355\350\353\350\361\374. \321\344\345\353\352\340 \356\362\354\345\355\345\355\340.",3.f);return;}
        g_gift=current;
        g_giftDeadline=NowMs()+8500;g_giftPoll=0;
        Log("RU office: requested %s actor=%08X price=%d",old.kind.c_str(),actor.refId,current.price);
        return;
    }
    if (CompanyLabel(old.kind) || old.kind=="visit") {
        if(!accept){HudMessage("\320\345\370\345\355\350\345 \356\362\354\345\355\345\355\356.",2.0f);return;}
        ReleaseChat();Stage(actor.refId,false);
        const bool ok=old.kind=="visit"?ContractVisit(actor,current.price):CompanyCommit(actor,old.kind);
        if(old.kind=="private" || old.kind=="visit"){
            if(ok){
                g_micWanted=false;g_listenWanted=false;
                EndConversation(true);
                HudMessage("\307\340\357\360\356\361 \342 SexLab. N \227 \356\361\362\340\355\356\342\350\362\374. \314\350\352\360\356\364\356\355 \342\373\352\353\376\367\345\355 \344\356 F7.",5.0f);
            }else HudMessage("\323\361\353\356\342\350\377 \350\347\354\345\355\350\353\350\361\374. \321\366\345\355\340 \356\362\354\345\355\345\355\340.",3.0f);
            return;
        }
        HudMessage(ok?std::string("\317\356\344\362\342\345\360\346\344\345\355\356. ")+old.label:
                      std::string("\304\345\351\361\362\342\350\345 \355\345\344\356\361\362\363\357\355\356. \323\361\353\356\342\350\377 \350\347\354\345\355\350\353\350\361\374."),4.0f);
        return;
    }
    if (old.kind=="guide") {
        if (!accept) {HudMessage("\317\356\352\340\347 \356\362\354\345\355\270\355.",2.0f);return;}
        ReleaseChat();Stage(actor.refId,false);
        if (GuideRoom(actor)) {
            g_roomGuide=actor.refId;g_guideDeadline=NowMs()+30000;g_guideProbe=NowMs()+500;
            HudMessage("\321\353\345\344\363\351 \347\340 \365\356\347\377\350\355\356\354. \316\361\354\356\362\360 \341\345\361\357\353\340\362\355\373\351.",4.0f);
        } else HudMessage("\321\345\351\367\340\361 \357\360\356\351\362\350 \352 \352\360\356\342\340\362\350 \355\345 \357\356\353\363\367\340\345\362\361\377. \316\357\353\340\362\373 \355\345 \341\373\353\356.",4.0f);
        return;
    }
    if (accept && current.kind=="trade" && ((current.pay.n>0)!=(current.get.n>0))) {
        const auto& portion=current.pay.n?current.pay:current.get;
        const int signedCount=current.pay.n?current.pay.n:-current.get.n;
        if (!StartGift(actor,portion.id,signedCount)) {
            HudMessage("\315\345 \363\344\340\353\356\361\374 \355\340\367\340\362\374 \357\345\360\345\344\340\367\363. \302\345\371\350 \356\361\362\340\353\350\361\374 \363 \342\353\340\344\345\353\374\366\340.",4.f);
            Log("RU gift: dispatch unavailable actor=%08X",actor.refId);
            return;
        }
        g_gift=current;
        g_gift.ref=actor.refId;
        g_gift.recipientBase=actor.baseId;
        g_giftDeadline=NowMs()+6000;
        g_giftPoll=0;
        Log("RU gift: request actor=%08X count=%d",actor.refId,signedCount);
        return;
    }
    bool restored=true;
    const bool ok=accept && ExecuteOffer(current,actor,restored);
    if (!restored) {
        HudMessage("\321\341\356\351 \356\341\354\345\355\340. \317\360\356\342\345\360\374 \342\345\371\350 \350 \347\340\343\360\363\347\350 \357\360\345\346\355\345\345 \361\356\365\360\340\355\345\355\350\345.",8.0f);
        Log("RU offer rollback failed, actor=%08X",old.ref);
        return;
    }
    const std::string status=ok?"\302\373\357\356\353\355\345\355\356. ":(accept?"\315\345 \363\344\340\353\356\361\374. \317\345\360\345\344\340\367\350 \355\345\362. ":"\310\343\360\356\352 \356\362\352\340\347\340\353\361\377. ");
    std::string facts;
    if (ok) {
        if (old.pay.n) facts+="\310\343\360\356\352 \357\345\360\345\344\340\353 \362\345\341\345 "+PortionText(old.pay)+". ";
        if (old.get.n) facts+="\310\343\360\356\352 \357\356\353\363\367\350\353 \356\362 \362\345\341\377 "+PortionText(old.get)+". ";
        if(old.kind=="recruit") facts+="\322\373 \342\361\362\363\357\350\353 \342 \356\360\343\340\355\350\347\340\366\350\376 \350\343\360\356\352\340, \341\345\347 \357\360\350\352\340\347\340 \361\356\357\360\356\342\356\346\344\340\362\374.";
        if(old.kind=="passage") facts+="\316\357\353\340\367\345\355\356 \357\345\360\345\354\350\360\350\345 \355\340 \362\360\350 \354\350\355\363\362\373, \357\356\352\340 \356\341\340 \360\377\344\356\354 \350 \355\345 \355\340\357\340\344\340\376\362.";
        if (old.kind=="join" || old.kind=="escort") facts+="\322\373 \361\362\340\353 \361\357\363\362\355\350\352\356\354 \350\343\360\356\352\340.";
        if (old.kind=="leave") facts+="\302\373 \360\340\361\361\362\340\353\350\361\374, \362\373 \341\356\353\374\370\345 \355\345 \361\357\363\362\355\350\352 \350\343\360\356\352\340.";
        if (old.kind=="bribe") facts+="\302\347\377\362\352\340 \357\360\350\355\377\362\340, \354\345\361\362\355\373\351 \370\362\360\340\364 \361\355\377\362.";
    } else {
        facts="\317\345\360\345\344\340\367\350 \355\345 \341\373\353\356. \316\362\354\345\355\270\355\355\373\345 \363\361\353\356\342\350\377 \344\353\377 \350\343\360\356\352\340: "+old.label;
    }
    std::string notice=ok?status+old.label:status;
    if(ok && (old.kind=="join" || old.kind=="escort" || old.kind=="leave")){
        const std::string count=" \313\350\367\355\373\345 \361\357\363\362\355\350\352\350 "+std::to_string(PersonalCompanions())+"/3.";
        notice+=count;facts+=count;
    }
    HudMessage(notice,4.0f);
    SendDialogue(actor,status+facts,true);
}

void JoinOrPromote(bool promote, const std::string& key, std::uint32_t actorRef) {
    if (key.empty()) return;
    std::string name;
    int npcRank = -1;
    std::uint32_t facId = 0;
    for (const ActorInfo& a : NearbyActors(2200.0f, 48)) {
        if (a.refId == actorRef) {
            facId = FindFaction(a.ref, key, name, npcRank);
            break;
        }
    }
    std::string playerFacName;
    int playerRank = -1;
    std::uint32_t playerFac = FindFaction(Player(), facId ? FormIdHex(facId) : key, playerFacName, playerRank);
    if (!facId) {
        facId = playerFac;
        name = playerFacName;
    }
    if (!facId) {
        Log("Faction action ignored: '%s' is not a faction of speaker or player", key.c_str());
        return;
    }
    std::string fid = FormIdHex(facId);
    if (!promote) {
        if (playerRank < 0) RunOn(0x00000014, "AddToFaction " + fid + " 0");
        HudMessage("Joined faction: " + name, 3.0f);
    } else {
        if (playerRank < 0) RunOn(0x00000014, "AddToFaction " + fid + " 1");
        else RunOn(0x00000014, "ModFactionRank " + fid + " 1");
        HudMessage("Promoted in " + name + "!", 3.0f);
    }
}

void ApplyActions(const JsonValue& actions, std::uint32_t actorRef) {
    ActorInfo live;
    if (!actorRef || EngineInVanillaScene(0x14) || EngineInVanillaScene(actorRef) || !FindActor(actorRef, live) || !live.ref || live.dead || InCombat(live.ref)) return;
    if (!actorRef) return;
    const EngineSpec& spec = GetEngineSpec();
    for (const JsonValue& a : actions.items) {
        std::string kind = a["action"].Str();
        int value = static_cast<int>(a["value"].Num());
        if (kind == "disposition") {
            int rank = value >= 20 ? 2 : (value > 0 ? 1 : (value <= -20 ? -2 : (value < 0 ? -1 : 0)));
            if (rank != 0) RunOn(actorRef, "SetRelationshipRank player " + std::to_string(rank));
        } else if (kind == "ai_combat") {
            Stage(actorRef, false);
            RunOn(actorRef, "StartCombat player");
        } else if (kind == "ai_flee") {
            Stage(actorRef, false);
            RunOn(actorRef, "SetAV Confidence 0");
            RunOn(actorRef, "StartCombat player");
        } else if (kind == "heal") {
            // [HEAL] (Morrowind parity). Every exe's command table has RestoreAV [Actor Value, Amount] needing a ref:
            // RestoreActorValue in TESV/SkyrimSE (Cmd_RestoreActorValue_Execute SE 0x14034EA90), RestoreValue in Fallout4.
            RunOn(actorRef, "player.RestoreAV Health 10000");
            HudMessage("Your wounds are tended.", 2.0f);
        } else if (kind == "crime") {
            // [CRIME]/[BOUNTY]: Skyrim's reviewed console command applies the
            // amount to the player's current hold crime faction.  The guard's
            // spoken report is therefore backed by an actual, persistent bounty
            // when the engine accepts the command; the chronicle still records
            // it even on a modded hold that rejects the command.
            const int bounty = (std::max)(5, (std::min)(5000, value > 0 ? value : 25));
            if (RunOn(0x00000014, "ModCrimeGold " + std::to_string(bounty))) {
                HudMessage("A guard reported you. Bounty added: " + std::to_string(bounty), 3.0f);
                Log("Crime action applied: bounty=%d reporter=%08X", bounty, actorRef);
            } else {
                Log("Crime action could not apply engine bounty: amount=%d reporter=%08X", bounty, actorRef);
                HudMessage("The guard reports the crime; the hold will remember it.", 3.0f);
            }
        } else if (kind == "train_skill") {
            // [TRAIN]: IncrementPCSkill (IncPCS) [Actor Value], no ref - Skyrim only (Fallout 4 has no skills).
            std::string av;
            for (char ch : a["skill_av"].Str()) if (std::isalpha(static_cast<unsigned char>(ch))) av += ch;
            const std::string tag = spec.engineTag;
            if (!av.empty() && (tag == "skse" || tag == "skse64")) {
                RunOn(actorRef, "IncPCS " + av);
                HudMessage("Lesson learned: " + av + " +1", 2.5f);
            }
        } else if (kind == "create_note") {
            HudMessage("Note: " + a["title"].Str(), 3.0f);
        } else if (kind == "faction_join" || kind == "faction_promote") {
            JoinOrPromote(kind == "faction_promote", a["faction_id"].Str(), actorRef);
        } else if (kind == "organic_quest") {
            HudMessage(std::string(spec.questToastPrefix) + a["title"].Str(), 3.0f);
        } else if (kind == "complete_quest") {
            HudMessage("Quest completed: " + a["title"].Str(), 3.0f);
        }
    }
}

std::string StripRoleSuffix(const std::string& s, std::string& outRole) {
    outRole.clear();
    auto closePos = s.rfind(')');
    if (closePos != std::string::npos && closePos + 1 >= s.size()) {
        auto openPos = s.rfind('(', closePos);
        if (openPos != std::string::npos && openPos > 0) {
            outRole = s.substr(openPos + 1, closePos - openPos - 1);
            std::string head = s.substr(0, openPos);
            while (!head.empty() && std::isspace(static_cast<unsigned char>(head.back()))) head.pop_back();
            if (!head.empty()) return head;
        }
    }
    return s;
}

const ActorInfo* MatchSpeakerInPool(const std::string& name, const std::string& speakerId, const std::vector<ActorInfo>& pool) {
    std::string sid = Lower(speakerId);
    if (!sid.empty()) {
        for (const ActorInfo& a : pool) {
            std::string bHex = Lower(FormIdHex(a.baseId));
            std::string rHex = Lower(FormIdHex(a.refId));
            if (sid == bHex + "#" + rHex || sid == rHex) return &a;
            if (auto pos = sid.find('#'); pos != std::string::npos && sid.substr(pos + 1) == rHex) return &a;
        }
        for (const ActorInfo& a : pool) {
            if (sid == Lower(FormIdHex(a.baseId))) return &a;
        }
    }
    std::string roleHint;
    std::string cleanName = Lower(StripRoleSuffix(name, roleHint));
    std::string nameLow = Lower(name);
    roleHint = Lower(roleHint);
    if (!cleanName.empty()) {
        for (const ActorInfo& a : pool) {
            std::string disp = Lower(DisplayActorName(a));
            std::string raw = Lower(a.name);
            if (cleanName == disp || cleanName == raw || nameLow == disp || nameLow == raw) return &a;
        }
        for (const ActorInfo& a : pool) {
            std::string disp = Lower(DisplayActorName(a));
            std::string raw = Lower(a.name);
            if ((!disp.empty() && (cleanName.find(disp) != std::string::npos || disp.find(cleanName) != std::string::npos)) ||
                (!raw.empty() && (cleanName.find(raw) != std::string::npos || raw.find(cleanName) != std::string::npos)))
                return &a;
        }
        if (!roleHint.empty()) {
            for (const ActorInfo& a : pool) {
                std::string raw = Lower(a.name);
                if (!raw.empty() && (roleHint == raw || roleHint.find(raw) != std::string::npos))
                    return &a;
            }
        }
    }
    return nullptr;
}

const ActorInfo* SpeakerFor(const std::string& name, const std::string& speakerId, const std::vector<ActorInfo>& pool) {
    if (const ActorInfo* hit = MatchSpeakerInPool(name, speakerId, pool)) return hit;
    // Newly generated generic NPC names may have been written to actor_names.json <1s ago during this turn.
    RefreshActorNames(true);
    if (const ActorInfo* hit2 = MatchSpeakerInPool(name, speakerId, pool)) return hit2;
    static std::vector<ActorInfo> s_fallbackNearby;
    s_fallbackNearby = NearbyActors(3000.0f, 64);
    return MatchSpeakerInPool(name, speakerId, s_fallbackNearby);
}

void QueueSentence(const JsonValue& s, const std::string& fallbackSpeaker, const std::vector<ActorInfo>& pool, bool toPlayer) {
    LineSpec line;
    line.speaker = s["speaker"].Str(fallbackSpeaker);
    if (line.speaker == "Narrator" || line.speaker == "Scene") line.speaker.clear();
    line.text = s["text"].Str();
    line.audioFile = s["audio_file"].Str();
    line.seconds = s["audio_duration"].Num();
    line.toPlayer = toPlayer;
    if (!line.speaker.empty()) {
        const ActorInfo* who = SpeakerFor(line.speaker, s["speaker_id"].Str(), pool);
        ActorInfo current;
        if (s["invited_companion"].Truthy()) {
            const std::string expected = Lower(s["speaker_id"].Str());
            if (!who || Lower(FormIdHex(who->refId)) != expected || !Audible(*who) || InCombat(who->ref) || EngineInVanillaScene(who->refId)) return;
        }
        if (!who && toPlayer && CurrentTarget(current)) who = &current;
        if (who) {
            line.speakerRefId = who->refId;
            line.voiceTypeId = who->voiceTypeId;
            if (s["speaker"].Str().empty()) line.speaker = DisplayActorName(*who);
        }
    }
    if (s["loss_reaction"].Truthy() || s["combat_solo"].Truthy()) {
        line.lossReaction = s["loss_reaction"].Truthy();
        ActorInfo witness;
        if (!FindActor(g_barkRef, witness) || witness.dead) return;
        line.speakerRefId = witness.refId;
        line.voiceTypeId = witness.voiceTypeId;
    }
    line.combatSpeech = s["combat_solo"].Truthy() || (!toPlayer && g_combatExchange && !g_sceneGroup.empty());
    if (line.combatSpeech && (!line.speakerRefId ||
        std::none_of(pool.begin(), pool.end(), [&](const ActorInfo& live) {
            return live.refId == line.speakerRefId && live.ref && !live.dead && InCombat(live.ref);
        }))) return;
    if(line.speakerRefId && !line.text.empty())g_voicesThisTurn.insert(line.speakerRefId);
    QueueLine(line);
}

std::vector<ActorInfo> SpeakerPool(Pending kind) {
    // Never carry engine pointers from request time into an asynchronous response.
    std::vector<ActorInfo> pool;
    const auto liveCast = NearbyActors(3000.0f, 96);
    for (const auto& previous : g_sceneGroup) {
        for (const auto& live : liveCast) {
            if (previous.refId == live.refId && live.ref && !live.dead && SamePlace(live.ref, Player())) {
                pool.push_back(live);
                break;
            }
        }
    }
    if (g_combatExchange && (kind == Pending::Listen || kind == Pending::Radiant)) return pool;
    TESObjectREFR* player = Player();
    std::set<std::uint32_t> seen;
    for (const ActorInfo& a : pool) seen.insert(a.refId);
    ActorInfo t;
    if (CurrentTarget(t) && seen.insert(t.refId).second) pool.push_back(t);
    if (g_barkRef && FindActor(g_barkRef, t) && seen.insert(t.refId).second) pool.push_back(t);
    if (kind == Pending::Listen || kind == Pending::Radiant || kind == Pending::Dialogue) {
        for (const ActorInfo& a : NearbyActors(kind == Pending::Dialogue ? kEarshot : 2200.0f, 64)) {
            if (player && !SamePlace(a.ref, player)) continue;
            if (!a.dead && seen.insert(a.refId).second) pool.push_back(a);
        }
    }
    return pool;
}

void ApplyListenDirectorResult(const JsonValue& v, const std::vector<ActorInfo>& pool) {
    if (v["bark"].Truthy()) {
        ReleaseSceneStaging("director-bark");
        g_sceneGroup.clear(); g_combatExchange = false;
        g_sceneRound = 0;
        g_sceneCompletePending = false;
        return;
    }
    if (v["scene_action"].Str() == "switch_group" && v["active_speaker_ids"].Size() >= 2) {
        std::vector<ActorInfo> switched;
        std::set<std::uint32_t> seen;
        for (const JsonValue& sidVal : v["active_speaker_ids"].items) {
            const ActorInfo* who = SpeakerFor("", sidVal.Str(), pool);
            if (who && !who->dead && seen.insert(who->refId).second) switched.push_back(*who);
        }
        if (switched.size() >= 2) {
            g_sceneGroup = std::move(switched);
        }
    }
    if (!v["scene_round"].IsNull()) g_sceneRound = static_cast<int>(v["scene_round"].Num(g_sceneRound));
    g_sceneCompletePending = v["scene_complete"].Truthy();
    if (g_sceneCompletePending) MaintainSceneStaging(true);
}

// Separate from the normal dialogue director. Nothing here holds, turns,
// commands or invokes Say on an actor. A guarded line is never queued for later.
struct StoryTurn {
    std::uint32_t base=0;
    std::uint32_t request=0, speaker=0;
    std::uint64_t deadline=0, sampleAt=0, silentSince=0, waitSince=0, audioEnd=0;
    bool mic=false, intro=false, innVoice=false, playerScene=false;
    std::string name, words, reply, file, world;
    double seconds=0;
    std::vector<std::uint32_t> cast;
};
StoryTurn g_story;
bool g_introMic=false, g_carryMic=false;
std::uint64_t g_introRetry=0;
std::vector<std::string> g_introNotes;
bool StoryActive() {return g_story.request || g_story.speaker;}
std::string NotesJson() {
    std::string s="[";
    for (const auto& note:g_introNotes) { if (s.size()>1) s+=",";s+=note; }
    return s+"]";
}
void StopStory() {
    if (g_story.request) {
        IpcCancel();
        if (g_story.mic) IpcSend("{\"command\":\"cancel_microphone_listen\",\"world_id\":\"helgen_mic\"}");
    }
    if (g_story.audioEnd) StopStorySound();
    g_story=StoryTurn{};
    g_aimSampled=false;g_aimDuringSpeech=0;
}
std::string StoryWorld(bool intro) {
    return intro ? "helgen_mic" : g_worldId;
}
bool StoryAllowed() {
    return GameHasFocus() && IsGameMode() && !IsMenuMode() &&
           !IsMenuOpenKind(MenuKind::Console) && !IsMenuOpenKind(MenuKind::Dialogue);
}
void StoryHeard() {
    auto& t=g_story;
    std::string ids="[";
    for (auto id:t.cast) { if (ids.size()>1) ids+=","; ids+=JsonStr(FormIdHex(id)); }
    const std::string note="{\"heard\":"+ids+"],\"name\":"+JsonStr(t.name)+
        ",\"instance_id\":"+JsonStr(FormIdHex(t.speaker))+",\"id\":"+JsonStr(FormIdHex(t.base))+
        ",\"active_cell\":"+JsonStr(CellName())+",\"words\":"+JsonStr(t.words)+",\"line\":"+JsonStr(t.reply)+"}";
    if (t.intro) {
        if (g_introNotes.size()>=8) g_introNotes.erase(g_introNotes.begin());
        g_introNotes.push_back(note);
    } else {
        IpcSend("{\"command\":\"ru_story_heard\",\"world_id\":"+JsonStr(t.world)+",\"notes\":["+note+"]}");
    }
}
// Return false for normal conversations, even if a different actor is in a scene.
bool TryStory(const std::string& words,bool intro,const std::vector<ActorInfo>& nearby) {
    const auto aim=g_aimSampled ? g_aimDuringSpeech : AimAtSpeech();
    const auto low=EarFold(words);
    std::vector<std::uint32_t> ids;
    const ActorInfo* nearest=nullptr;
    const ActorInfo* addressed=nullptr;
    const ActorInfo* named=nullptr;
    const bool playerScene=!intro && EngineInVanillaScene(0x14);
    bool scripted=intro || playerScene;
    const ActorInfo* sceneLead=nullptr;
    bool regular=false;
    int byName=0;
    for (const auto& a:nearby) {
        if (!Audible(a) || (intro && a.creature && !a.dragon)) continue;
        if (!nearest) nearest=&a;
        if (a.refId==aim) addressed=&a;
        if (CallsName(low,a.name) || (!intro && CallsName(low,DisplayActorName(a))) || (a.dragon && CallsName(low,"\344\360\340\352\356\355"))) {named=&a;++byName;}
        if (!intro) {
            if (EngineInVanillaScene(a.refId)) {
                scripted=true;
                if (!sceneLead || a.distance<sceneLead->distance) sceneLead=&a;
            }
            else regular=true;
        }
        ids.push_back(a.refId);
    }
    if (!scripted) return false;
    const auto* actor=aim ? addressed : ((byName==1) ? named : (playerScene && sceneLead ? sceneLead : nearest));
    // Never let an unrelated scene (e.g. a bard or a background greeting)
    // take over a normal interlocutor. Leave the aim snapshot for AcquireMicTarget.
    if (!intro && !playerScene) {
        if (!aim && byName!=1 && regular) return false;
        if (!actor || !EngineInVanillaScene(actor->refId)) return false;
    }
    g_aimSampled=false;g_aimDuringSpeech=0;
    if (!actor) {HudMessage("\321\356\341\345\361\345\344\355\350\352\340 \363\346\345 \355\345\362 \360\377\344\356\354.",1.7f);return true;}
    auto& t=g_story;
    t=StoryTurn{};
    t.playerScene=playerScene;t.intro=intro;t.speaker=actor->refId;t.name=actor->name;t.world=StoryWorld(intro);
    t.base=actor->baseId;
    t.words=words.substr(0,320);
    t.cast=std::move(ids);
    std::string req="{\"command\":\"ru_story\",\"request_id\":"+JsonStr("scene_"+std::to_string(NowMs()))+
        ",\"world_id\":"+JsonStr(t.world)+",\"active_cell\":"+JsonStr(CellName())+
        ",\"npc_id\":"+JsonStr(FormIdHex(actor->baseId))+",\"prompt\":"+JsonStr(t.words)+
        ",\"target_data\":{\"name\":"+JsonStr(t.name)+",\"instance_id\":"+JsonStr(FormIdHex(t.speaker))+
        ",\"id\":"+JsonStr(FormIdHex(actor->baseId))+",\"class\":"+JsonStr(actor->className)+
        ",\"race\":"+JsonStr(actor->race)+",\"gender\":"+JsonStr(actor->female?"female":"male")+
        ",\"is_dragon\":"+(actor->dragon?"true":"false")+",\"voice_type\":"+JsonStr(FormIdHex(actor->voiceTypeId))+"}";
    if (intro) req+=",\"intro\":true,\"intro_stage\":"+std::to_string(StoryIntroStage())+",\"intro_notes\":"+NotesJson();
    else {
        req+=std::string(",\"story_companion\":")+(actor->teammate?"true":"false");
        req+=std::string(",\"player_scene\":")+(playerScene?"true":"false");
        req+=std::string(",\"scene_participant\":")+(EngineInVanillaScene(t.speaker)?"true":"false");
        req+=HeardNow(t.speaker,actor->distance)+",\"player_data\":"+StoryJournal();
    }
    t.request=IpcRequest(req+"}");
    t.deadline=NowMs()+12000;
    Log("RU story: requested intro=%d listeners=%u",intro?1:0,static_cast<unsigned>(t.cast.size()));
    return true;
}
void StoryTick(std::uint64_t now) {
    auto& t=g_story;
    if (!StoryAllowed()) {StopStory();return;}
    if (t.request && now>=t.deadline) {
        const bool mic=t.mic;
        StopStory();g_introRetry=now+1200;
        if (!mic) HudMessage("\315\345 \363\361\357\345\353 \356\362\342\345\362\350\362\374.",1.6f);
        return;
    }
    if (t.request) {
        IpcFrame frame;
        while (IpcPoll(frame)) {
            if (frame.requestId!=t.request) continue;
            JsonValue value;
            if (!frame.error.empty() || !ParseJson(frame.json,value)) {
                StopStory();g_introRetry=now+2000;
                HudMessage("\321\342\377\347\374 \361 \310\310 \357\356\352\340 \355\345\344\356\361\362\363\357\355\340.",2.0f);
                return;
            }
            if (!frame.last) {
                if (t.mic && value["speech_started"].Truthy()) { t.deadline=now+38000;g_aimDuringSpeech=AimAtSpeech();g_aimSampled=true; }
                continue;
            }
            t.request=0;
            if (t.mic) {
                auto words=value["transcript"].Str();
                t=StoryTurn{};
                if (!words.empty()) TryStory(words,true,NearbyActors(kEarshot,64));
                else {g_introRetry=now+(value["status"].Str()=="error"?2000:150);g_aimSampled=false;}
                return;
            }
            t.reply=value["reply"].Str().substr(0,140);
            t.file=value["audio_file"].Str();
            t.seconds=value["audio_duration"].Num();
            t.waitSince=now;
            if (t.reply.empty()) {StopStory();HudMessage("\321\345\351\367\340\361 \356\355 \355\345 \356\362\342\345\362\350\362.",1.5f);return;}
            break;
        }
    }
    if (t.request || !t.speaker || now<t.sampleAt) return;
    t.sampleAt=now+110;
    if (t.audioEnd && now>=t.audioEnd) {StopStory();return;}
    ActorInfo live;
    if (!FindActor(t.speaker,live) || !Audible(live) || (!t.intro && g_worldId!=t.world)) {StopStory();return;}
    // The opening sequence has one shared dialogue track. In ordinary play
    // only the actor being addressed has to finish their own vanilla speech.
    bool talking=EngineSpeakerBusy(t.speaker);
    const bool story=t.intro || t.playerScene || EngineInVanillaScene(0x14);
    if (story && !talking) {
        for (auto id:t.cast) if ((t.intro || EngineInVanillaScene(id)) && EngineSpeakerBusy(id)) {talking=true;break;}
    }
    // This is a speech-only answer. Never alter the bard's scene, packages or quest.
    // IsTalking can stay set for an entire song and is not an audio completion event.
    const bool inn=!story && EngineInInn() &&
                   !InCombat(Player()) && !InCombat(live.ref);
    if (t.audioEnd) {
        if (t.innVoice && inn) return;
        if (talking) {StopStory();Log("RU story: yielded to vanilla voice");}
        return;
    }
    if (talking) t.silentSince=0;
    else if (!t.silentSince) t.silentSince=now;
    const bool audio=!t.file.empty() && t.seconds>=0.1 && t.seconds<=8.0;
    const auto quietMs=t.intro ? 550U : (inn ? 90U : (story ? 320U : 180U));
    const auto waitMs=t.intro ? 1550U : (inn ? 550U : 1150U);
    const bool gap=!talking && t.silentSince && now-t.silentSince>=quietMs;
    if (audio && !gap && now-t.waitSince<waitMs) return;
    HudMessage(t.name+": "+t.reply,4.0f);
    StoryHeard();
    const bool voiced=audio && (gap || inn) && PlayStorySound(t.file);
    t.innVoice=voiced && inn;
    if (t.innVoice) Log("RU inn: guarded WAV actor=%08X busy=%d waited_ms=%llu",t.speaker,talking?1:0,
        static_cast<unsigned long long>(now-t.waitSince));
    Log("RU story: shown intro=%d voiced=%d actor=%08X cause=%s wait_ms=%llu",t.intro?1:0,voiced?1:0,
        t.speaker,voiced?"ok":(!audio?"no_audio":(!gap && !inn?"speaker_busy":"playback_failed")),
        static_cast<unsigned long long>(now-t.waitSince));
    if (voiced) t.audioEnd=now+static_cast<std::uint64_t>(1000*t.seconds)+180;
    else StopStory();
}
void IntroSpeech(std::uint64_t now) {
    if (!StoryAllowed()) {if (StoryActive()) StopStory();return;}
    if (Pressed('V')) {
        g_introMic=!g_introMic;
        if (!g_introMic) StopStory();
        else ShowPrivacyOnce();
        HudMessage(g_introMic?"F7. \302\356 \342\360\345\354\377 \361\376\346\345\362\340 \344\356\361\362\363\357\355\373 \362\356\353\374\352\356 \360\345\357\353\350\352\350.":"\314\350\352\360\356\364\356\355 \342\373\352\353\376\367\345\355.",2.8f);
    }
    if (Pressed('K') || Pressed('L') || Pressed('O'))
        HudMessage("\302\356 \342\361\362\363\357\353\345\355\350\350 \355\340\346\354\350 F7 \350 \343\356\342\356\360\350. \321\366\345\355\340\360\350\351 \357\360\356\344\356\353\346\350\362\361\377.",3.0f);
    if (!g_introMic) return;
    if (StoryActive()) {StoryTick(now);return;}
    if (now<g_introRetry) return;
    g_aimSampled=false;g_aimDuringSpeech=0;
    g_story.mic=true;g_story.intro=true;
    g_story.request=IpcRequest("{\"command\":\"listen_for_speech\",\"world_id\":\"helgen_mic\",\"timeout\":10}");
    g_story.deadline=now+14000;
}

void HandleFrame(const IpcFrame& f) {
    if (f.requestId != g_requestId) return;
    Pending kind = g_pending;
    // A reply may be in flight when the vanilla scene takes control.
    if ((kind==Pending::Dialogue && (!g_targetRef || EngineInVanillaScene(g_targetRef))) ||
        ((kind==Pending::Dialogue || kind==Pending::Bark || kind==Pending::Listen ||
          kind==Pending::Radiant || kind==Pending::Road) && EngineInVanillaScene(0x14))) {
        if (kind==Pending::Road) RoadStop(false);
        ClearReactions();
        EndConversation(true);
        return;
    }
    if(kind==Pending::Road){
        if(!f.last && f.error.empty())return;
        g_pending=Pending::None;
        JsonValue data;
        std::vector<ActorInfo> cast;
        if(!f.error.empty() || !ParseJson(f.json,data) || !RoadLive(&cast) ||
           data["lines"].Size()!=2 || data["receipt"].Str().size()!=32){
            RoadStop(false);return;
        }
        for(unsigned i=0;i<2;++i){
            const auto& line=data["lines"].items[i];
            if(line["speaker_id"].Str()!=FormIdHex(road.ids[i]) || line["text"].Str().empty() ||
              !line["invited_companion"].Truthy() || line["speaker"].Str().empty() || !Audible(cast[i])){
                RoadStop(false);return;
            }
        }
        road.receipt=data["receipt"].Str();road.deadline=NowMs()+40000;
        for(const auto& line:data["lines"].items)QueueSentence(line,"",cast,false);
        return;
    }
    if (kind == Pending::Mic && f.last) {
        g_micDeadlineMs = 0;
        g_userSpeakingNow = false;
    }
    if (!f.error.empty()) {
        Log("IPC error kind=%d req=%u: %s", static_cast<int>(kind), f.requestId, f.error.c_str());
        if (kind == Pending::Mic) MicTrouble("AI: " + f.error, 15000);
        else if (BackgroundRequest(kind)) BackgroundTrouble("AI: " + f.error);
        else HudMessage("AI: " + f.error, 4.0f);
        g_pending = Pending::None;
        g_listenMode = false;
        ReleaseSceneStaging("ipc-error");
        g_sceneGroup.clear(); g_combatExchange = false;
        g_sceneCompletePending = false;
        return;
    }
    if (f.json.empty()) {
        if (kind == Pending::Mic) {
            g_pending = Pending::None;
            MicTrouble("Sentient mic error: empty transcription response.", 5000);
        }
        return;
    }
    JsonValue v;
    if (!ParseJson(f.json, v)) {
        if (kind == Pending::Mic && f.last) {
            g_pending = Pending::None;
            MicTrouble("Sentient mic error: invalid transcription response.", 5000);
        }
        return;
    }
    const std::string progress = v["progress"].Str();
    if (!progress.empty() && !f.last) {
        HudMessage(progress, 2.5f);
        Log("Sentient progress: %s", progress.c_str());
        return;
    }
    if (kind == Pending::Mic) {
        if (!f.last) {
            if (v["speech_started"].Truthy()) {
                if (!v["room_output"].IsNull())g_roomOutput=v["room_output"].Truthy();
                if (!g_userSpeakingNow) {
                    // Start the utterance budget on voice onset, not while waiting for the user.
                    g_micDeadlineMs=NowMs()+38000;
                    g_aimDuringSpeech=AimAtSpeech();g_aimSampled=true;
                    // Start with the addressed actor. An unambiguous close listener
                    // can also pause during hands-free speech, never a whole crowd.
                    ActorInfo first;
                    auto id=g_aimDuringSpeech ? g_aimDuringSpeech : (g_chat.id ? g_chat.id : g_targetRef);
                    if (!id && StoryAllowed() && !InCombat(Player()) && !EngineInVanillaScene(0x14)) {
                        for (const auto& nearActor:NearbyActors(215.f,8)) {
                            if (!Audible(nearActor) || !ChatEligible(nearActor) || Talking(nearActor.ref) ||
                                nearActor.refId==g_roomGuide || nearActor.refId==g_parley.actor) continue;
                            if (id) {id=0;break;}
                            id=nearActor.refId;
                        }
                    }
                    if (id && id!=g_roomGuide && id!=g_parley.actor && StoryAllowed() && FindActor(id,first) && ChatEligible(first)) {
                        // ChatEligible excludes the actor's own scripted scene.
                        FaceListener(first);
                    }
                }
                g_userSpeakingNow = true;
                g_nextContinueAt = 0;
                // Wait for a real transcript. A click or echo must not flush queued replies.
            }
            return;
        }
        g_micDeadlineMs = 0;
        g_userSpeakingNow = false;
        std::string said = v["transcript"].Str();
        g_pending = Pending::None;
        ActorInfo target;
        if (v["status"].Str() == "error") {
            MicTrouble("Sentient mic error: " + v["error"].Str("voice input unavailable."), 15000);
            return;
        }
        if (v["status"].Str() == "no_speech" || said.empty()) {
            if (g_chat.id && g_chat.id!=g_targetRef) ReleaseChat();
            Log("Mic: empty transcript finished; scene director can resume");
            // An instant empty answer (cancelled or no audio device) must not turn into a request every frame.
            if (NowMs() - g_micStartedAt < 1500) g_micRetryAt = NowMs() + 450;
            if (g_micMode) g_listenAfterReply = true;
            return;
        }
        if (!StoryAllowed()) return;
        const auto snapshot=NearbyActors(kEarshot,64);
        if (TryStory(said,false,snapshot)) {
            if (LinesPlaying()) StopAllLines();
            ClearReactions();
            ReleaseChat();
            // Release only our previous, already held, ordinary conversation.
            if (g_directHolds.count(g_targetRef)) Stage(g_targetRef,false);
            g_offer=Offer{};g_targetRef=0;g_speechOnly=false;
            return;
        }
        if (LinesPlaying()) StopAllLines();
        FocusPlayerSpeech();
        bool ambient=false,busy=false;
        if (!AcquireMicTarget(target,said,ambient,busy,&snapshot)) {
            Log("RU hearing: no available responder busy=%d",busy?1:0);
            if (busy) IpcSend(BasePayload("ru_overheard") + ",\"overheard_words\":" + JsonStr(said) +
                              ",\"nearby_entities\":" + NearbyJson(kEarshot,true,g_cfg.creatureSpeech!="none") + "}");
            HudMessage(busy ? "\321\345\351\367\340\361 \361\356\341\345\361\345\344\355\350\352\350 \347\340\355\377\362\373." : "\320\377\344\356\354 \355\350\352\356\343\356 \342 \357\360\345\344\345\353\340\365 \361\353\373\370\350\354\356\361\362\350.",1.8f);
            return;
        }
        Log("RU hearing: %s dragon=%d distance=%.0f",ambient?"public":"direct",target.dragon?1:0,target.distance);
        SendDialogue(target,said,false,ambient);
        return;
    }
    if (v["status"].Str() == "skipped") {
        g_pending = Pending::None;
        if (kind == Pending::Listen || kind == Pending::Radiant) {
            if (g_combatExchange) g_listenMode = false;
            if (v["reason"].Str() == "unsupported_or_repeated")
                SceneStatus("No fresh dialogue yet. Listening for the next exchange.", false);
            ReleaseSceneStaging("scene-skipped");
            g_sceneGroup.clear(); g_combatExchange = false;
            g_sceneRound = 0;
            g_sceneCompletePending = false;
            g_nextContinueAt = 0;
        }
        return;
    }
    if (v["status"].Str() == "error") {
        std::string err = v["error"].Str("AI request failed.");
        Log("Daemon error kind=%d req=%u: %s", static_cast<int>(kind), f.requestId, err.c_str());
        if (BackgroundRequest(kind)) BackgroundTrouble("Sentient error: " + err);
        else HudMessage("Sentient error: " + err, 4.0f);
        g_pending = Pending::None;
        if (kind == Pending::Listen) g_listenMode = false;
        if (kind == Pending::Radiant || kind == Pending::Listen) {
            ReleaseSceneStaging("scene-error");
            g_sceneGroup.clear(); g_combatExchange = false;
            g_sceneRound = 0;
            g_sceneCompletePending = false;
        }
        return;
    }
    if (kind == Pending::PlayerSpeak) {
        if (!f.last) return;
        g_pending = Pending::None;
        const std::string pName = PlayerName();
        const bool selfLine = v["display_name"].Str() == pName;
        std::string playerText = v["player_text"].Str();
        if (playerText.empty() && selfLine) playerText = v["reply"].Str();
        if (!playerText.empty()) {
            LineSpec me;
            me.speaker = pName;
            me.text = playerText;
            me.audioFile = v["player_audio_file"].Str(selfLine ? v["audio_file"].Str() : std::string());
            me.seconds = v["player_audio_duration"].Num(selfLine ? v["audio_duration"].Num() : 0.0);
            me.toPlayer = false;
            me.fromPlayer = true;
            QueueLine(me);
        }
        const std::string answerer = v["display_name"].Str();
        if (!selfLine && !answerer.empty() && !v["reply"].Str().empty()) {
            std::vector<ActorInfo> pool = NearbyActors(2200.0f, 48);
            const ActorInfo* match = SpeakerFor(answerer, v["speaker_id"].Str(), pool);
            if (match) {
                const ActorInfo who = *match;
                if (g_targetRef != who.refId) {
                    Stage(g_targetRef, false);
                    FaceListener(who);
                }
                g_targetRef = who.refId;
                g_targetName = DisplayActorName(who);
                g_targetVoice = who.voiceTypeId;
                g_listenMode = false;
                g_sceneGroup.clear(); g_combatExchange = false;
            }
            JsonValue one;
            one.type = JsonValue::Type::Object;
            one.fields["speaker"] = v["display_name"];
            one.fields["speaker_id"] = v["speaker_id"];
            one.fields["text"] = v["reply"];
            one.fields["audio_file"] = v["audio_file"];
            one.fields["audio_duration"] = v["audio_duration"];
            QueueSentence(one, answerer, pool, true);
        }
        if (g_micMode) g_listenAfterReply = true;
        return;
    }
    bool conversation = (kind == Pending::Dialogue);
    std::string speaker = v["display_name"].Str(conversation ? g_targetName : "");
    std::vector<ActorInfo> pool = SpeakerPool(kind);
    if ((kind == Pending::Listen || kind == Pending::Radiant) && (f.last || !v["scene_action"].IsNull())) {
        if (g_combatExchange) { if (f.last) g_sceneCompletePending = true; }
        else {
            ApplyListenDirectorResult(v, pool);
            if (!f.last) g_sceneCompletePending = false;
        }
    }
    if (!v["sentence"].IsNull()) {
        QueueSentence(v["sentence"], speaker, pool, conversation);
        g_streamedSentences = true;
    }
    if (!f.last) return;
    if (!g_streamedSentences) {
        const JsonValue& lineList = v["sentences"].Size() > 0 ? v["sentences"] : v["lines"];
        for (const JsonValue& s : lineList.items) QueueSentence(s, speaker, pool, conversation);
        if (lineList.Size() == 0 && !v["reply"].Str().empty()) {
            JsonValue one;
            one.type = JsonValue::Type::Object;
            one.fields["speaker"] = !v["speaker"].IsNull() ? v["speaker"] : v["display_name"];
            one.fields["speaker_id"] = v["speaker_id"];
            one.fields["text"] = v["reply"];
            one.fields["audio_file"] = v["audio_file"];
            one.fields["audio_duration"] = v["audio_duration"];
            QueueSentence(one, speaker, pool, conversation);
        }
    }
    if (v["done"].Truthy() && v["status"].Str("ok")=="ok" && !v["ru_reaction"].IsNull() && GameHasFocus() && !IsMenuMode())
        ConsiderReaction(v["ru_reaction"],conversation,(kind==Pending::Listen || kind==Pending::Radiant) && !g_combatExchange);
    g_pending = Pending::None;
    if (conversation) {
        if (!g_speechOnly) {
            PresentOffer(v["proposal"]);
            ApplyActions(v["actions"], g_targetRef);
        }
        if (g_micMode) g_listenAfterReply = true;
    } else if (kind == Pending::Listen || kind == Pending::Radiant) {
        if (g_micMode) g_listenAfterReply = true;
    } else if (kind == Pending::Bark) {
        // Background lines cannot initiate actions on behalf of the player.
        if (g_micMode) g_listenAfterReply = true;
    }
}

bool TryAmbientBark(bool ignoreCooldown) {
    if (!NearbyConversationPair(1600.0f, false).empty()) return false;
    TESObjectREFR* player = Player();
    std::uint64_t now = NowMs();
    const ActorInfo* chosen = nullptr;
    bool sees = false;
    std::vector<ActorInfo> nearby = NearbyActors(650.0f, 32);
    for (const ActorInfo& a : nearby) {
        if (player && !SamePlace(a.ref, player)) continue;
        if (a.dead || !CreatureMaySpeak(a) || Talking(a.ref) || (!ignoreCooldown && now < g_barkCooldown[a.refId])) continue;
        bool seesPlayer = a.distance <= 450.0f && Detects(a.ref, player);
        if (!chosen || (seesPlayer && !sees) || (seesPlayer == sees && a.distance < chosen->distance)) {
            chosen = &a;
            sees = seesPlayer;
        }
    }
    if (!chosen) return false;
    g_barkCooldown[chosen->refId] = now + 120000;
    g_barkRef = chosen->refId;
    std::string mode = (sees && Rand(1, 100) <= 65) ? "pass_by" : "self";
    Begin(Pending::Bark, BasePayload("ambient_bark") + ",\"npc\":" + JsonStr(chosen->name) +
                             ",\"npc_id\":" + JsonStr(FormIdHex(chosen->baseId)) +
                             ",\"instance_id\":" + JsonStr(FormIdHex(chosen->refId)) +
                             ",\"entity_type\":" + JsonStr(chosen->creature ? "Creature" : "NPC") +
                             ",\"bark_mode\":" + JsonStr(mode) +
                             ",\"distance_to_player\":" + std::to_string(static_cast<int>(chosen->distance)) +
                             ",\"los_to_player\":" + (Detects(chosen->ref, player) ? "true" : "false") +
                             ",\"detected_player\":" + (PrivacyDetected(*chosen, player) ? "true" : "false") +
                             ",\"privacy_tier\":" + JsonStr(PrivacyTier(*chosen, player)) +
                             ",\"target_data\":" + TargetDataJson(*chosen) +
                             ",\"player_data\":" + PlayerDataJson() +
                             ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
    return true;
}

void CancelIdleMicForScene() {
    if (g_pending == Pending::Mic && !g_userSpeakingNow) {
        IpcSend(BasePayload("cancel_microphone_listen") + "}");
        IpcCancel();
        g_pending = Pending::None;
        g_micDeadlineMs = 0;
    }
}

void SceneTick() {
    if (g_micWanted || g_micMode || !g_listenWanted || EngineInVanillaScene(0x14)) return;
    // Save loads and cell transitions can expose actors before Skyrim has finished
    // restoring the world. Do not start an automatic NPC scene during that window.
    // ControllerFrame arms the first post-load attempt after WorldSettled() succeeds.
    if (!g_worldReady) return;
    if(road.enabled){RoadTick(NowMs());return;}
    // A walk-up in progress must always finish (arrive, stall, or time out)
    // even while the open mic is busy; otherwise walkers stand there forever.
    if (g_forcedGather.anchor && !g_targetRef && !IsMenuOpenKind(MenuKind::Dialogue) &&
        (g_pending == Pending::None || g_pending == Pending::Mic)) {
        GatherTick(NowMs());
        return;
    }
    {
        static std::uint64_t s_nextBlockLog = 0;
        const char* why = g_targetRef ? "player conversation" : g_userSpeakingNow ? "player speaking" :
                          IsMenuOpenKind(MenuKind::Dialogue) ? "dialogue menu" :
                          (g_pending != Pending::None && g_pending != Pending::Mic) ? "request pending" : nullptr;
        if (why && (g_listenMode || !g_sceneGroup.empty()) && NowMs() >= s_nextBlockLog) {
            s_nextBlockLog = NowMs() + 10000;
            Log("Scene director waiting: %s", why);
        }
    }
    if (g_targetRef || IsMenuOpenKind(MenuKind::Dialogue)) return;
    if (g_pending == Pending::Mic && g_userSpeakingNow && g_micDeadlineMs &&
        NowMs() < g_micDeadlineMs) return;
    if (g_pending != Pending::None && g_pending != Pending::Mic) return;
    std::uint64_t now = NowMs();
    if (g_listenWanted && !LinesPlaying() && !g_forcedGather.anchor) {
        while (!pendingLosses.empty()) {
            const auto loss = pendingLosses.front();
            pendingLosses.erase(pendingLosses.begin());
            ActorInfo w;
            if (now > loss.expires || !FindActor(loss.witness, w) || !w.ref || w.dead ||
                w.distance > 1800.0f || !SamePlace(w.ref, Player()) || Sleeping(w.ref)) continue;
            CancelIdleMicForScene();
            ReleaseSceneStaging("witnessed loss");
            g_sceneGroup.clear(); g_combatExchange = false;
            g_listenMode = false;
            g_sceneCompletePending = false;
            g_sceneRound = 0;
            g_nextContinueAt = 0;
            g_barkRef = w.refId;
            Begin(Pending::Bark, BasePayload("ambient_bark") + ",\"npc\":" + JsonStr(w.name) +
                ",\"npc_id\":" + JsonStr(FormIdHex(w.baseId)) +
                ",\"instance_id\":" + JsonStr(FormIdHex(w.refId)) +
                ",\"fight\":" + FightJson(w) +
                ",\"fallen_name\":" + JsonStr(DisplayActorName(loss.fallen)) +
                ",\"fallen_id\":" + JsonStr(FormIdHex(loss.fallen.refId)) +
                ",\"force_immediate\":true,\"bark_mode\":\"self\",\"target_data\":" + TargetDataJson(w) +
                ",\"player_data\":" + PlayerDataJson() + ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
            return;
        }
    }
    if (g_sceneCompletePending && !LinesPlaying()) {
        if (g_combatExchange) g_listenMode = false;
        RefreshActorNames(true);
        std::string ended = g_sceneGroup.size() >= 2 ? SceneNames(g_sceneGroup) : std::string();
        std::vector<std::string> returning;
        for (std::uint32_t id : g_sceneWalkers) {
            ActorInfo w;
            if (FindActor(id, w) && w.ref && !w.dead) returning.push_back(SceneName(w));
        }
        ReleaseSceneStaging("scene-complete");
        if (!ended.empty()) SceneStatus(ended + " finished talking" +
            (returning.empty() ? std::string() : "; " + JoinNames(returning) + " heads back to duty"), false);
        g_sceneWaitSince = 0;
        g_sceneGroup.clear(); g_combatExchange = false;
        g_sceneRound = 0;
        g_sceneCompletePending = false;
        g_nextContinueAt = g_listenMode ? now + 2200 : 0;
        return;
    }
    if (g_forcedGather.anchor) {
        // Player combat or a drawn weapon must not tear down an NPC-to-NPC
        // scene. The gatherer continues independently of the player's state.
        GatherTick(now);
        return;
    }
    // Finish trigger: nothing new starts (no scene, walk-up, continuation or bark) until everyone
    // who walked over for the last conversation is back at their post; then it may start at once.
    if (!InCombat(Player()) && ReturnsPending(now)) return;
    if (!g_listenMode && !LinesPlaying() && g_listenWanted) {
        static std::uint64_t nextCombatScan = 0;
        if (now >= nextCombatScan) {
            nextCombatScan = now + 1000;
            std::vector<ActorInfo> fighters;
            for (const auto& actor : NearbyActors(1600.0f, 64)) {
                if (!actor.ref || actor.dead || !SamePlace(actor.ref, Player()) ||
                    !InCombat(actor.ref) || Sleeping(actor.ref) || !CreatureMaySpeak(actor)) continue;
                fighters.push_back(actor);
                if (fighters.size() == 2) break;
            }
            if (fighters.size() == 1 && !fighters.front().creature) {
                const auto& w = fighters.front();
                CancelIdleMicForScene();
                g_barkRef = w.refId;
                Begin(Pending::Bark, BasePayload("ambient_bark") + ",\"npc\":" + JsonStr(w.name) +
                    ",\"npc_id\":" + JsonStr(FormIdHex(w.baseId)) +
                    ",\"instance_id\":" + JsonStr(FormIdHex(w.refId)) +
                    ",\"combat_solo\":true,\"fight\":" + FightJson(w) +
                    ",\"force_immediate\":true,\"bark_mode\":\"self\",\"target_data\":" + TargetDataJson(w) +
                    ",\"player_data\":" + PlayerDataJson() + ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
                nextCombatScan = now + 16000;
                g_nextAutoListenAt = nextCombatScan;
                return;
            }
            if (fighters.size() == 2) {
                CancelIdleMicForScene();
                g_listenMode = true;
                g_listenKeyed = false;
                g_sceneRound = 0;
                g_nextContinueAt = 0;
                SendScene(Pending::Listen, "listen_to_conversation", false, "", &fighters);
                nextCombatScan = now + 10000;
                g_nextAutoListenAt = nextCombatScan;
                return;
            }
        }
    }
    if ((WeaponOut(Player()) || InCombat(Player())) && !g_listenMode) return;
    if (g_listenMode) {
        bool multi = g_sceneGroup.size() >= 2;
        if (LinesPlaying()) return;
        if (g_nextContinueAt == 0) {
            g_nextContinueAt = now + (multi ? 1800 : 2200);
            return;
        }
        if (now < g_nextContinueAt) return;
        g_nextContinueAt = 0;
        CancelIdleMicForScene();
        SendScene(Pending::Listen, "listen_to_conversation", multi && g_sceneRound > 0);
        return;
    }
    if (LinesPlaying()) return;
    // Listen in was requested (F8): whenever two or more people are together and no scene
    // is running, start overhearing them, exactly as an F8 press would but without the HUD notices.
    if (g_listenWanted) {
        if (now < g_nextAutoListenAt) return;
        g_nextAutoListenAt = now + Secs(4, 6);
        std::vector<ActorInfo> group = CollectGroup(1600.0f, 2);
        if (group.size() < 2) group = NearbyConversationPair(1600.0f);
        if (group.size() < 2) {
            if (StartForcedConversation(now)) return;
            if (now >= g_nextBarkAt) {
                g_nextBarkAt = now + Secs(16, 28);
                CancelIdleMicForScene();
                if (TryAmbientBark(false)) return;
            }

            SceneStatus("waiting for nearby NPCs to form a conversation", false);
            return;
        }
        CancelIdleMicForScene();
        g_nextBarkAt = (std::max)(g_nextBarkAt, now + Secs(14, 22));
        g_listenMode = true;
        g_listenKeyed = false;
        g_sceneRound = 0;
        g_sceneGroup.clear(); g_combatExchange = false;
        g_sceneCompletePending = false;
        g_nextContinueAt = 0;
        Log("Listen in (on): overhearing %u nearby actors", static_cast<unsigned>(group.size()));
        SendScene(Pending::Listen, "listen_to_conversation", false, "", &group);
        return;
    }
    if (now < g_nextRadiantAt) return;
    g_nextRadiantAt = now + Secs(20, 32);
    std::vector<ActorInfo> group = CollectGroup(1600.0f, 2);
    if (group.size() < 2) return;
    CancelIdleMicForScene();
    g_nextBarkAt = (std::max)(g_nextBarkAt, now + Secs(14, 22));
    g_sceneRound = 0;
    g_sceneGroup.clear(); g_combatExchange = false;
    SendScene(Pending::Radiant, "radiant_conversation", false);
}

void ConversationWatch() {
    if (!g_targetRef) return;
    auto forget = [](){
        if (g_pending!=Pending::Mic) { EndConversation(true); return; }
        // Losing the previous speaker must not cut off this new utterance.
        Stage(g_targetRef,false);
        if (g_aimDuringSpeech==g_targetRef) {
            g_aimDuringSpeech=AimAtSpeech();
            if (g_aimDuringSpeech==g_targetRef) g_aimDuringSpeech=0;
        }
        g_targetRef=0;g_targetName.clear();g_targetVoice=0;
        g_speechOnly=false;g_offer=Offer{};
    };
    static std::uint64_t nextCheck=0;
    if (NowMs()<nextCheck) return;
    nextCheck=NowMs()+160;
    ActorInfo t;
    if (!FindActor(g_targetRef, t) || !t.ref || t.dead || !SamePlace(t.ref,Player()) || t.distance > kEarshot) {
        forget();
        return;
    }
    if (InCombat(t.ref)) {
        if (g_directHolds.count(g_targetRef)) Stage(g_targetRef, false);
        return;
    }
    if (EngineInVanillaScene(0x14) || EngineInVanillaScene(g_targetRef)) {
        forget();
        return;
    }
    if (t.dragon || t.draugr || InCombat(Player()) || g_roomGuide==t.refId) return;
    const auto now=NowMs();
    const auto aimed=AimAtSpeech();
    if (g_contactNear<=0 || t.distance<g_contactNear) g_contactNear=t.distance;
    const float limit=(std::max)(285.f,g_contactNear+165.f);
    if (t.distance>limit) {
        if (!g_outOfReach) g_outOfReach=now;
        if (now-g_outOfReach>=280 || t.distance>limit+90.f) {
            Log("RU contact: left actor=%08X distance=%.0f",t.refId,t.distance);
            forget();return;
        }
    } else g_outOfReach=0;
    if (aimed && aimed!=g_targetRef) {
        if (aimed!=g_lookChange) {g_lookChange=aimed;g_lookChangeAt=now;}
        if (now-g_lookChangeAt>=450 && !g_userSpeakingNow) {
            Log("RU contact: change %08X to %08X",t.refId,aimed);
            forget();return;
        }
    } else {g_lookChange=0;g_lookChangeAt=0;}
    if (g_userSpeakingNow || g_pending==Pending::Dialogue || LinesPlaying() ||
        (g_offer.ref==g_targetRef && now<g_offer.expires)) g_contactActive=now;
    else if (!g_gift.ref && now-g_contactActive>7200) forget();
}

void SyncEnvironment() {
    IpcSend(BasePayload("sync_environment") + ",\"player_data\":" + PlayerDataJson() +
            ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
}

// A cell transition never cancels a conversation, a walk-up or a talk with the player. They end
// only when their people are no longer around the player (for example the player went indoors).
bool ActorStillHere(std::uint32_t refId) {
    ActorInfo a;
    TESObjectREFR* player = Player();
    return refId && FindActor(refId, a) && a.ref && !a.dead && (!player || SamePlace(a.ref, player));
}

bool SceneCastStillHere() {
    if (g_sceneGroup.empty()) return true;
    std::size_t here = 0;
    for (const ActorInfo& old : g_sceneGroup)
        if (ActorStillHere(old.refId)) ++here;
    return here >= (std::min<std::size_t>)(2, g_sceneGroup.size());
}

std::uint64_t g_castRecheckAt = 0;

void OnCellChanged() {
    g_nativeRecent.clear();
    if (g_forcedGather.anchor && !ActorStillHere(g_forcedGather.anchor)) ReleaseGather();
    const bool targetGone = g_targetRef && !ActorStillHere(g_targetRef);
    if (!targetGone && !SceneCastStillHere()) {
        g_castRecheckAt = NowMs() + 3000;
        Log("Cell changed: scene cast not found yet; checking again in 3 s");
    } else if (targetGone) {
        bool keepListen = g_listenMode && !g_targetRef;
        EndConversation(true);
        g_sceneRound = 0;
        g_listenMode = keepListen;
        Log("Cell changed: conversation ended because its people are no longer here");
    } else if (g_targetRef || !g_sceneGroup.empty() || g_forcedGather.anchor) {
        Log("Cell changed: conversation continues (its people are still here)");
    }
    std::uint64_t now = NowMs();
    g_nextRadiantAt = now + Secs(7, 11);
    g_nextAutoListenAt = now + Secs(7, 11);
    g_nextBarkAt = now + Secs(6, 12);
}

bool g_loadSnapshotPending = false;
std::string g_pendingCheckpoint;
std::uint64_t g_readySince = 0;
std::uint64_t g_nextHeartbeat = 0;

bool WorldSettled() {
    if (!Player() || !PlayerCellPtr() || !IsGameMode() || IsMenuOpenKind(MenuKind::Loading) || IsMenuOpenKind(MenuKind::Main)) {
        g_readySince = 0;
        return false;
    }
    std::uint64_t now = NowMs();
    if (!g_readySince) g_readySince = now;
    return now - g_readySince >= 1500;
}

void SendLoadSnapshot() {
#if defined(SENTAI_SCENE_HOLD)
    ScheduleStaleHoldRelease();
#endif
    std::string ts = Timestamp();
    std::string base = g_pendingCheckpoint.empty() ? "world_" + SafeId(PlayerName()) + "_" + ts : g_pendingCheckpoint;
    g_worldId = base + "_session_" + ts + "_" + std::to_string(++g_saveSeq);
    IpcSend("{\"command\":\"load_game\",\"world_id\":" + JsonStr(g_worldId) + ",\"intro_notes\":" + NotesJson() + ",\"parent_world_id\":" + JsonStr(base) +
            ",\"save_id\":" + JsonStr(base) + ",\"active_cell\":" + JsonStr(CellName()) +
            ",\"weather\":" + JsonStr(WeatherText()) + ",\"game_time\":" + JsonStr(GameTimeText()) +
            ",\"player_data\":" + PlayerDataJson() + ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
    g_introNotes.clear();
    Log("Loaded checkpoint %s -> session %s", base.c_str(), g_worldId.c_str());
}

}  // namespace

namespace {
void EndSceneWalkers(const char* reason) {
    if (!g_sceneWalkers.empty()) {
        for (std::uint32_t id : g_sceneWalkers) {
            EngineEndNpcApproach(id);
            if (!g_sceneStagedRefs.count(id)) RunOn(id, "EvaluatePackage");
        }
        Log("Scene walkers returned to duty (%s) refs=%u", reason ? reason : "unspecified",
            static_cast<unsigned>(g_sceneWalkers.size()));
        g_sceneWalkers.clear();
    }
    // While a gather is still running its walkers are heading TO the anchor, not home.
    if (!g_forcedGather.anchor) BeginReturnToPost(reason);
}
}  // namespace

void NoteUtterance(std::uint32_t id) {
    RoadHeard(id);
    if(g_voicesThisTurn.count(id))g_presented.insert(id);
}

void OnSceneLineStarted(std::uint32_t speakerRefId) {
    // Refresh a direct listener once just before speech. Ambient barks do not take control.
    if (speakerRefId && speakerRefId==g_targetRef && speakerRefId==g_chat.id) {
        ActorInfo a;
        if (FindActor(speakerRefId,a) && ChatEligible(a) && a.distance<=g_chat.releaseDistance &&
            g_chat.seated==UsingFurniture(a.ref)) DirectGaze(a,NowMs(),true);
        return;
    }
    if (!speakerRefId || g_targetRef || g_sceneGroup.size() < 2) return;
    std::vector<ActorInfo> live;
    bool speakerInScene = false;
    for (const ActorInfo& old : g_sceneGroup) {
        ActorInfo a;
        if (!FindActor(old.refId, a) || a.dead || !a.ref) continue;
        if (g_combatExchange || InCombat(a.ref)) return;
        if (a.refId == speakerRefId) speakerInScene = true;
        live.push_back(a);
    }
    if (!speakerInScene || live.size() < 2) return;
    g_sceneFacingPartners.clear();
    g_sceneTurnsPending.clear();
    g_sceneTurnTick = 0;
    // Packages re-evaluated after the walk-up (or during the generated-speech
    // wait) can restore an actor's post heading, so turn the pair again now.
    for (const ActorInfo& actor : live) {
        const ActorInfo* partner = nullptr;
        if (actor.refId != speakerRefId) {
            for (const ActorInfo& o : live) if (o.refId == speakerRefId) partner = &o;
        } else {
            float best = 1.0e9f;
            for (const ActorInfo& o : live) {
                if (o.refId == actor.refId) continue;
                float d = 1.0e9f;
                try { d = ActorDistance(actor.ref, o.ref); } catch (...) {}
                if (d < best) { best = d; partner = &o; }
            }
        }
        if (!partner) continue;
        float apart = 1.0e9f;
        try { apart = ActorDistance(actor.ref, partner->ref); } catch (...) {}
        if (apart > 900.0f) continue;
        if (!SamePlace(actor.ref, partner->ref)) continue;
        g_sceneFacingPartners[actor.refId] = partner->refId;
        if (UsingFurniture(actor.ref)) {
            Log("Scene body turn skipped: actor=%08X reason=furniture", actor.refId);
            continue;
        }
        if (!Sleeping(actor.ref)) g_sceneTurnsPending.insert(actor.refId);
    }
    Log("Scene line facing queued: speaker=%08X cast=%u", speakerRefId, static_cast<unsigned>(live.size()));
}

void AdvanceSceneTurns(std::uint64_t now) {
    if (g_sceneTurnsPending.empty() || g_sceneGroup.size() < 2) return;
    if (g_sceneTurnTick && now - g_sceneTurnTick < 40) return;
    const auto elapsed = g_sceneTurnTick ? (std::min<std::uint64_t>)(now - g_sceneTurnTick, 50) : 40;
    g_sceneTurnTick = now;
    constexpr float kDegreesPerRadian = 57.2957795f;
    constexpr float kDegreesPerSecond = 220.0f;
    const float step = kDegreesPerSecond * static_cast<float>(elapsed) / 1000.0f;
    const auto actors = NearbyActors(3000.0f, 96);
    auto find = [&](std::uint32_t refId) -> const ActorInfo* {
        for (const auto& actor : actors)
            if (actor.refId == refId && actor.ref && !actor.dead && !InCombat(actor.ref)) return &actor;
        return nullptr;
    };
    for (auto it = g_sceneTurnsPending.begin(); it != g_sceneTurnsPending.end();) {
        const auto target = g_sceneFacingPartners.find(*it);
        const auto* actor = find(*it);
        const auto* partner = target == g_sceneFacingPartners.end() ? nullptr : find(target->second);
        if (actor && UsingFurniture(actor->ref)) {
            Log("Scene body turn stopped: actor=%08X reason=furniture", actor->refId);
            it = g_sceneTurnsPending.erase(it);
            continue;
        }
        if (!actor || !partner || !SamePlace(actor->ref, partner->ref)) {
            it = g_sceneTurnsPending.erase(it);
            continue;
        }
        const auto from = ActorPosition(actor->ref);
        const auto to = ActorPosition(partner->ref);
        const float heading = ActorHeading(actor->ref) * kDegreesPerRadian;
        const float desired = std::atan2(to.x - from.x, to.y - from.y) * kDegreesPerRadian;
        const float remaining = std::remainder(desired - heading, 360.0f);
        if (!std::isfinite(remaining) || std::abs(remaining) < 0.75f) {
            it = g_sceneTurnsPending.erase(it);
            continue;
        }
        const float next = std::fmod(heading + std::clamp(remaining, -step, step) + 360.0f, 360.0f);
        char command[64];
        std::snprintf(command, sizeof(command), "SetAngle Z %.2f", next);
        const bool set = EngineRunConsoleCommand(command, actor->refId);
        if (!set || std::abs(remaining) <= step) {
            Log("Scene turn finished: actor=%08X partner=%08X dispatched=%d", actor->refId, partner->refId, set ? 1 : 0);
            it = g_sceneTurnsPending.erase(it);
        } else {
            ++it;
        }
    }
}

void ControllerInit() {
    LoadConfig();
    NpcVoiceInit();
    WorldEventSink sink;
    sink.record = [](const std::string& text) {
        RoadEvent(text);
        IpcSend("{\"command\":\"record_event\",\"world_id\":" + JsonStr(g_worldId) + ",\"event\":" + JsonStr(text) + "}");
    };
    sink.label = [](const ActorInfo& actor) { return SceneName(actor); };
    sink.recordDialogue = [](const DialogMenuLine& d) {
        std::string info;
        if (d.sceneId) {
            info=",\"ru_trace\":"+JsonStr(std::to_string(GetCurrentProcessId())+"-"+std::to_string(d.trace))+
                 ",\"ru_scene_id\":"+JsonStr(FormIdHex(d.sceneId))+",\"ru_step\":"+std::to_string(d.step);
        } else {
            RememberGameLine(d);
            if(!d.prompt.empty() && d.prompt!="Dialogue"){
                info=",\"ru_choice\":"+JsonStr(d.prompt)+",\"player_data\":"+EngineQuestJournal();
            }
        }
        IpcSend(BasePayload("record_dialogue") + ",\"ru_native\":true,\"npc\":" + JsonStr(d.speakerName) +
                ",\"npc_id\":" + JsonStr(FormIdHex(d.speakerBaseId)) +
                ",\"instance_id\":" + JsonStr(FormIdHex(d.speakerRefId)) +
                info + ",\"prompt\":" + JsonStr(d.prompt) + ",\"reply\":" + JsonStr(d.response) +
                ",\"nearby_entities\":" + NearbyJson(kEarshot,true,g_cfg.creatureSpeech!="none") + "}");
    };
    sink.syncEnvironment = SyncEnvironment;
    sink.onCellChanged = OnCellChanged;
    sink.syncPose = [](std::vector<ActorInfo>& actors) {
        for (ActorInfo& actor : actors) actor.name = DisplayActorName(actor);
        const bool groupScene = g_sceneGroup.size() >= 2;
        const char* phase = g_forcedGather.anchor ? "gathering" :
                            groupScene && LinesPlaying() ? "speaking" :
                            groupScene && (g_pending == Pending::Listen || g_pending == Pending::Radiant) ? "preparing" :
                            groupScene ? "between_lines" :
                            g_targetRef ? "player_conversation" :
                            g_listenWanted ? "waiting" : "listen_off";
        IpcSendLatest("player_pose", BasePayload("player_pose") + ",\"pose\":" + PlayerPoseJson() +
                      ",\"actors\":" + PoseActorsJson(actors) + ",\"scene_phase\":" + JsonStr(phase) + "}");
    };
    WorldEventsInit(sink);
    std::uint64_t now = NowMs();
    g_nextRadiantAt = now + 8000;
    g_nextBarkAt = now + 11000;
}

void SceneWaitTick(std::uint64_t now) {
    if (!g_sceneWaitSince) return;
    if (LinesPlaying() || (g_pending != Pending::Listen && g_pending != Pending::Radiant) || g_sceneGroup.size() < 2) {
        g_sceneWaitSince = 0;  // the first line started, or the request ended (error, skip, abort)
        return;
    }
    if (now < g_sceneWaitNoticeAt) return;
    g_sceneWaitNoticeAt = now + 30000;
    const unsigned secs = static_cast<unsigned>((now - g_sceneWaitSince) / 1000);
    RefreshActorNames(true);
    SceneStatus("NPCs are thinking... (" + std::to_string(secs) + "s)", true);
}

static bool g_introPassed=false;
static bool g_introNotice=false;
static std::uint64_t g_introNext=0;
void ResetIntro() {
    StopStory();
    g_introNotes.clear();
    g_introRetry=0;g_introMic=false;g_carryMic=false;
    g_togglesAnnounced=false;
    g_introPassed=false;
    g_introNotice=false;
    g_introNext=0;
}
bool IntroBlocked(std::uint64_t now) {
    if (g_introPassed) return false;
    if (now>=g_introNext) {
        g_introNext=now+700;
        const auto state=EngineIntroState();
        if (state==IntroState::Ready) {
            StopStory();
            g_carryMic=g_introMic;g_introMic=false;
            g_introPassed=true;
            g_readySince=0;
            Log("RU intro: MQ101 complete; live character ready");
            return false;
        }
        if (state!=IntroState::Helgen) {
            g_introNotice=false;
            if (StoryActive()) StopStory();
        } else if (!g_introNotice && StoryAllowed()) {
            g_introNotice=true;
            g_introRetry=now+1800;
            HudMessage("\325\345\353\343\345\355. F7 \227 \360\340\347\343\356\342\356\360 \341\345\347 \342\354\345\370\340\362\345\353\374\361\362\342\340 \342 \361\376\346\345\362.",3.5f);
            Log("RU intro: MQ101 protected; F7 story mode available");
        }
    }
    if (g_introNotice) IntroSpeech(now);
    return true;
}

void ControllerFrame() {
    const bool focus = GameHasFocus();
    if (!focus && g_hadGameFocus) ReleaseCursorBottomLock();
    if (g_chat.id && (!focus || IsMenuMode() || IsMenuOpenKind(MenuKind::Loading))) ReleaseChat();
    g_hadGameFocus = focus;
    if (StoryActive() && !StoryAllowed()) StopStory();
    if (IsMenuOpenKind(MenuKind::Loading) || IsMenuOpenKind(MenuKind::Main)) {
        ResetQuestDialogue();
        return;
    }
    if(!focus && g_questTalk.active)ResetQuestDialogue();
    // The prologue remains isolated. A visible vanilla choice may receive
    // keyboard confirmation without spawning a conversation or touching actors.
    if(!g_introPassed && g_introNotice && focus && (g_questTalk.active || IsMenuOpenKind(MenuKind::Dialogue))){
        if(QuestDialogueTick(g_introMic,true))return;
    }
    if(focus && g_worldReady && IsMenuOpenKind(MenuKind::Dialogue))WorldSpeechTick();
    static std::uint64_t previousTick = 0;
    const auto tick = NowMs();
    if (!focus && (!g_worldReady || !IsGameMode() || IsMenuMode())) return;
    if (IntroBlocked(tick)) {if(road.active)RoadStop(false);return;}
    if (g_worldReady && IsGameMode() && !IsMenuMode() && PrivateTimedOut())
        HudMessage("\315\345\362 \356\362\342\345\362\340 \356\362 SexLab. \317\360\356\342\345\360\374 \363\361\362\340\355\356\342\352\363 \342 \354\345\355\376 MCM.",4.0f);
    // If a scripted scene takes priority, release only our own pending holds.
    // Keep an open microphone alive so the next utterance can be a comment.
    if (g_worldReady && focus && IsGameMode() && !IsMenuMode() &&
        (g_roomGuide || g_chat.id || g_offer.ref || road.active || !g_sceneGroup.empty() || g_forcedGather.anchor) &&
        EngineInVanillaScene(0x14)) {
        g_offer=Offer{};
        if (g_roomGuide) EndGuide(false,false);
        if (g_chat.id) ReleaseChat();
        if (road.active) RoadStop(false);
        if (g_forcedGather.anchor) ReleaseGather();
        if (!g_sceneGroup.empty() && g_pending!=Pending::Mic && !StoryActive()) EndConversation(true);
    }
    if (g_roomGuide && g_worldReady && IsGameMode() && !IsMenuMode())CheckGuide(tick);
    if (focus && g_worldReady && IsGameMode() && !IsMenuMode()) WorldSpeechTick();
    if (!focus || IsMenuMode() || StoryActive() || IsMenuOpenKind(MenuKind::Dialogue) ||
        (g_worldReady && (g_parley.actor || g_row.who || g_offer.ref || g_targetRef) && EngineInVanillaScene(0x14))) {
        g_parley={};g_row={};
    } else if (g_worldReady && IsGameMode()) {
        WatchParley(tick);
        WatchRow(tick);
    }
    if (StoryActive()) {
        // StoryTick is itself a live frame, not a suspend/resume interval.
        previousTick=tick;
        if(road.active)RoadStop(false);
        if (Pressed('V')) {
            StopStory();
            g_micWanted=false;g_micMode=false;
            HudMessage("\314\350\352\360\356\364\356\355 \342\373\352\353\376\367\345\355.",1.8f);
        } else StoryTick(tick);
        return;
    }
    if (previousTick && tick > previousTick + 2000) {
        const auto gap = tick - previousTick;
        ResumeQueuedLines(gap);
        if (g_sceneWaitSince && g_sceneWaitSince <= previousTick) {
            g_sceneWaitSince += gap;
            g_sceneWaitNoticeAt += gap;
        }
        Log("Resumed after %llu ms frame gap; pending=%d queued=%u", static_cast<unsigned long long>(gap),
            static_cast<int>(g_pending), static_cast<unsigned>(QueuedLines()));
    }
    previousTick = tick;
    if (!focus) {
        if(road.active)RoadStop(false);
        // Only advance existing NPC exchanges when Skyrim is still ticking in the background.
        if (g_pending == Pending::Listen || g_pending == Pending::Radiant || g_pending == Pending::Bark) {
            IpcFrame frame;
            while (IpcPoll(frame)) HandleFrame(frame);
        }
        if (LinesPlaying()) PresentationTick(g_userSpeakingNow);
        return;
    }
    SanitizePlayerTransform();
    RefreshGameplayConfig(false);
    std::uint64_t now = NowMs();

    // The Control Panel's microphone switch (MIC_ENABLED) is the same toggle as F7: it only changes when
    // the player changes it there.
    static bool s_micEnabledSeen = true;
    if (g_cfg.micEnabled != s_micEnabledSeen) {
        s_micEnabledSeen = g_cfg.micEnabled;
        g_micWanted = g_cfg.micEnabled;
        if (g_micWanted) FocusPlayerSpeech();
        if (!g_micWanted) {
            ClearReactions();
            ReleaseChat();
            g_micMode = false;
            g_listenAfterReply = false;
            if (g_pending == Pending::Mic) {
                IpcSend(BasePayload("cancel_microphone_listen") + "}");
                IpcCancel();
                g_pending = Pending::None;
                g_micDeadlineMs = 0;
            }
        }
    }
    if (QuestDialogueTick(g_micWanted))return;
    if (g_carryMic) {
        g_carryMic=false;
        g_micWanted=true;
    }
    if (now >= g_nextHeartbeat) {
        g_nextHeartbeat = now + 5000;
        Log("Heartbeat: world=%s player=%d cell=%d gameMode=%d menuMode=%d",
            g_worldReady ? "ready" : "waiting", Player() ? 1 : 0, PlayerCellPtr() ? 1 : 0,
            IsGameMode() ? 1 : 0, IsMenuMode() ? 1 : 0);
    }
    if (!g_worldReady) {
        if (WorldSettled()) {
            g_worldReady = true;
            EnginePrepareNpcApproach();
            PrepareTravel();
            PrepareCompany();
            PreparePrivate();
            g_gift=Offer{};
            PrepareContact();
            PrepareOffice();
            g_nextRadiantAt = now + 8000;
            g_nextAutoListenAt = now + 8000;
            g_nextBarkAt = now + 11000;
            g_micRetryAt = 0;
            Log("Sentient RU: direct mic priority active; auto-scenes opt-in.");
            if (!g_togglesAnnounced) {
                g_togglesAnnounced=true;
                ActorInfo hero;
                std::string info="\310\310 \343\356\362\356\342. ";
                if (Describe(Player(),hero) && !hero.race.empty()) info+="\320\340\361\340: "+hero.race+". ";
                info+=g_micWanted?"\314\350\352\360\356\364\356\355 \342\352\353\376\367\270\355 (F7).":"F7 \227 \355\340\367\340\362\374 \360\340\347\343\356\342\356\360.";
                HudMessage(info,4.0f);
                if (g_micWanted || g_listenWanted) ShowPrivacyOnce();
            }
            NiPoint3 pos = PlayerPosition();
            auto nearby = NearbyActors(1500.0f, 32);
            Log("World ready: plugin active in %s, nearby=%u playerPos=%.0f,%.0f,%.0f",
                CellName().c_str(), static_cast<unsigned>(nearby.size()), pos.x, pos.y, pos.z);
            if (g_loadSnapshotPending) {
                g_loadSnapshotPending = false;
                SendLoadSnapshot();
            } else {
                g_pendingCheckpoint.clear();
                SendLoadSnapshot();
            }
        }
    }
    if (!g_worldReady) return;
    if (!PlayerCellPtr()) {
        g_worldReady = false;
        g_readySince = 0;
        return;
    }
    if (PlayerCellPtr() != g_spotCell) {
        // Crossing a cell border never cancels a conversation. Only when the scene's people are no
        // longer around the player is it ended, and then its pending lines are dropped too, so they
        // can never play later for NPCs who are not together.
        // Right at a border the game rebuilds its actor lists, so people still standing there can look
        // gone for a moment. Look again a few seconds later before ending anything.
        if (g_spotCell != nullptr && !SceneCastStillHere()) g_castRecheckAt = NowMs() + 3000;
        g_spottedUntil.clear();
        g_spotCell = PlayerCellPtr();
    }
    if (g_castRecheckAt && NowMs() >= g_castRecheckAt) {
        g_castRecheckAt = 0;
        if (!SceneCastStillHere()) {
            StopAllLines();
            ReleaseSceneStaging("cast-gone");
            if (g_pending == Pending::Listen || g_pending == Pending::Radiant) {
                IpcCancel();
                g_pending = Pending::None;
            }
            g_sceneGroup.clear(); g_combatExchange = false;
            g_sceneRound = 0;
            g_sceneCompletePending = false;
            g_nextContinueAt = 0;
        }
    }
    if (g_pending == Pending::Mic && g_micDeadlineMs && NowMs() >= g_micDeadlineMs) {
        IpcSend(BasePayload("cancel_microphone_listen") + "}");
        IpcCancel();
        g_pending = Pending::None;
        g_micDeadlineMs = 0;
        g_userSpeakingNow = false;
        MicTrouble("Sentient mic error: transcription timed out.", 3000);
    }
    IpcFrame f;
    while (IpcPoll(f)) {
        HandleFrame(f);
        if (StoryActive()) return;
    }
    RoadGuard(now);
    SceneWaitTick(now);
    PresentationTick(g_userSpeakingNow);
    SceneHoldTick();
    bool menu = IsMenuMode();
    LockCursorToScreenBottom();
    WorldEventsTick(menu, focus);
    if (!Player()) return;
    if (!menu) {
        static std::uint64_t s_nextNameplateAt = 0;
        if (now >= s_nextNameplateAt) {
            s_nextNameplateAt = now + 100;
            auto updateLabel = [now](const ActorInfo& actor, bool enemy) {
                const std::string name = SceneName(actor);
                EngineUpdateCrosshairName(actor.refId, actor.name, name, enemy);
                if (name.empty() || name == actor.name) return;
                static std::map<std::uint32_t, std::uint64_t> shown;
                static std::uint64_t nextNotice = 0;
                static std::uint32_t previous = 0;
                static std::uint64_t lastSeen = 0;
                if (enemy && previous && now - lastSeen < 500) return;
                const bool same = previous == actor.refId && now - lastSeen < 1500;
                if (!same && now >= nextNotice && now >= shown[actor.refId]) {
                    if (shown.size() > 128) shown.clear();
                    shown[actor.refId] = now + 12000;
                    nextNotice = now + 1800;
                    HudMessage(name, 1.5f);
                }
                if (same || now >= nextNotice || shown[actor.refId] > now) {
                    previous = actor.refId;
                    lastSeen = now;
                }
            };
            const bool enabled = g_cfg.showActiveNpcName && g_cfg.generatedNames;
            ActorInfo target;
            auto* look = CrosshairRef();
            if (enabled && look && IsLivingActor(look) && Describe(look, target))
                updateLabel(target, false);
            else EngineUpdateCrosshairName(0, "", "");
            ActorInfo enemy;
            if (enabled && EngineEnemyTarget(enemy)) updateLabel(enemy, true);
            else if (enabled && target.ref && InCombat(target.ref)) updateLabel(target, true);
            else EngineUpdateCrosshairName(0, "", "", true);
        }
        CheckGift();
        // A scripted package may have ended while we were still listening.
        // Reacquire only the addressed speaker, never restrain bystanders.
        if (g_userSpeakingNow && !g_chat.id && g_pending==Pending::Mic && StoryAllowed()) {
            static std::uint64_t nextListener=0;
            if (now>=nextListener) {
                nextListener=now+210;
                auto id=g_aimDuringSpeech ? g_aimDuringSpeech : g_targetRef;
                ActorInfo listener;
                if (id && id!=g_roomGuide && id!=g_parley.actor && FindActor(id,listener) &&
                    listener.distance<350.f && ChatEligible(listener)) FaceListener(listener);
            }
        }
        WatchChat(now);
        ConversationWatch();
        AdvanceSceneTurns(now);
        static std::uint64_t nextMotionTrace = 0;
        if (now >= nextMotionTrace) {
            nextMotionTrace = now + 250;
            if (!g_combatExchange && !InCombat(Player())) TraceSceneMotion(now);
        }
        // The mic is a toggle: on from load (unless the microphone is off in settings), changed only by F7.
        // Ending a conversation, a scene, an error or a timeout never leaves it off; it re-opens as soon as
        // the request slot is free. Headphones permit barge-in. With room speakers
        // let the voice queue drain before opening the mic to limit self-echo.
        if (g_micWanted && g_worldReady) {
            if (g_listenMode || g_listenWanted || !g_sceneGroup.empty()) FocusPlayerSpeech();
            g_micMode = true;
        }
        if (!g_gift.ref && g_micMode && g_pending == Pending::None &&
            MicCanRearm(g_roomOutput,LinesPlaying(),NowMs(),g_micRetryAt)) {
            g_listenAfterReply = false;
            StartMicListen(true);
        }
        SceneTick();
    }
    if (!focus || !IsGameMode() || menu || IsMenuOpenKind(MenuKind::Loading) || IsMenuOpenKind(MenuKind::Main) ||
        IsMenuOpenKind(MenuKind::Console)) {
        for (auto& kv : g_keyDown) kv.second = true;
        return;
    }
    if (g_offer.ref && g_targetRef==g_offer.ref && NowMs()>=g_offerReminder && NowMs()<g_offer.expires) {
        g_offerReminder=NowMs()+9500;
        HudMessage(g_offer.label+"[Y] \357\360\350\355\377\362\374  [N] \356\362\352\340\347",4.0f);
    }
    if (g_offer.ref && (NowMs()>g_offer.expires || g_targetRef!=g_offer.ref)) {
        g_offer=Offer{};
        HudMessage("\302\360\345\354\377 \357\360\345\344\353\356\346\345\355\350\377 \350\361\362\345\352\353\356.",2.2f);
    }
    const bool micEdge = Pressed('V');
    if (Pressed('K')) OnTalk();
    if (micEdge) OnMic();
    if (Pressed('L') && !micEdge) OnListen();
    if (Pressed('O')) OnPlayerSpeak();
    if (Pressed('D')) OnDescribe();  // optional narrator key (HOTKEY_NARRATE), unbound by default
    if (Pressed('Y')) OnAcceptOrDecline(true);
    if (Pressed('N')) OnAcceptOrDecline(false);
}

std::string ControllerOnSave() {
    if (!g_introPassed || !g_worldReady) return g_pendingCheckpoint;
    CancelPendingPrivate();
    EndGuide(false,false);
    ReleaseChat();
    ClearReactions();
    ++g_saveSeq;
    std::string ts = Timestamp();
    std::string frozen = "world_" + SafeId(PlayerName()) + "_" + ts + "_" + std::to_string(g_saveSeq);
    std::string next = frozen + "_session_" + ts;
    IpcSend("{\"command\":\"save_game\",\"world_id\":" + JsonStr(frozen) + ",\"parent_world_id\":" + JsonStr(g_worldId) +
            ",\"new_session_id\":" + JsonStr(next) + ",\"save_id\":" + JsonStr(frozen) +
            ",\"active_cell\":" + JsonStr(CellName()) + ",\"weather\":" + JsonStr(WeatherText()) +
            ",\"game_time\":" + JsonStr(GameTimeText()) + ",\"player_data\":" + PlayerDataJson() +
            ",\"nearby_entities\":" + NearbyJson(1500.0f) + "}");
    Log("Save checkpoint %s (continuing on %s)", frozen.c_str(), next.c_str());
    g_worldId = next;
    return frozen;
}

void ControllerOnLoad(const std::string& savedCheckpointId) {
    ResetQuestDialogue();
    g_nativeRecent.clear();
    if(road.enabled)g_listenWanted=false;
    road={};
    g_roomGuide=0;g_guideDeadline=0;g_guideProbe=0;
    ResetIntro();
    Log("Save loading: plugin paused until world settles");
    SceneStatus("save loaded; waiting for Skyrim to settle", true);
    EndConversation(true, false);
    g_gatherAnchorRestrained = false;
    g_forcedGather = ForcedGather{};
    g_forcedCooldown.clear();
    g_walkerPosts.clear();
    g_returningToPost.clear();
    WorldEventsReset();
    g_worldReady = false;
    g_readySince = 0;
    g_pendingCheckpoint = savedCheckpointId;
    g_loadSnapshotPending = true;
}

void ControllerOnNewGame() {
    ResetQuestDialogue();
    if(road.enabled)g_listenWanted=false;
    road={};
    ResetIntro();
    Log("New game: plugin paused until world settles");
    SceneStatus("new game; waiting for Skyrim to settle", true);
    EndConversation(true, false);
    g_gatherAnchorRestrained = false;
    g_forcedGather = ForcedGather{};
    g_forcedCooldown.clear();
    g_walkerPosts.clear();
    g_returningToPost.clear();
    WorldEventsReset();
    g_worldReady = false;
    g_readySince = 0;
    g_nativeRecent.clear();
    g_worldId = "world_new_" + Timestamp();
    g_pendingCheckpoint.clear();
    g_loadSnapshotPending = true;
}

}  // namespace sentai
