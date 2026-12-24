"""Strict Creation Engine voice boundary (Skyrim LE, Skyrim SE, Fallout 4):
T-one / whisper-server microphone input and local Silero/Piper RU output.
"""
from __future__ import annotations

import hashlib
import errno
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Optional

import creation_lip
from sentient_game_profile import PROFILE
from sentient_core.http_local import urlopen_local
from voice_core import (
    VoiceConfigurationError,
    VoicePipelineConfig,
    VoiceServiceUnavailableError,
    normalize_transcript,
)

_ROOT = Path(__file__).resolve().parent
VOICE_CONFIG: dict[str, object] = {
    "enabled": True,
    "mic_enabled": True,
    "tts_enabled": True,
    "provider": "xtts",
    "volume": 1.0,
}
_config: VoicePipelineConfig | None = None
_recording_lock = threading.RLock()
_recording_path: Path | None = None
_MCI_ALIAS = "sentientMic"
_VOICE_SLOT_COUNT = 64
_ESP_TOPIC_SLOTS = 16
_ESP_LOCAL_INFO_BASE = 0x000810
_voice_slot_lock = threading.Lock()
_voice_slot_index = 0
_esp_voice_slots_seeded = False
_cancel_listen_event = threading.Event()
_UNSUPPORTED_SPEAKER_KEYS: set[str] = set()
_VOICE_NOTICE: str = ""


def _set_voice_notice(msg: str) -> None:
    global _VOICE_NOTICE
    _VOICE_NOTICE = str(msg or "").strip()


def pop_voice_notice() -> str:
    global _VOICE_NOTICE
    msg, _VOICE_NOTICE = _VOICE_NOTICE, ""
    return msg


def _wait_for_xtts_ready(max_seconds: float = 30.0) -> bool:
    """Poll the clone server's /status until it reports 'ok' during cold-start warm-up."""
    if _config is None:
        return False
    url = _config.xtts.service_url.rstrip("/") + "/status"
    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline:
        try:
            with urlopen_local(url, timeout=2.0) as response:
                status = json.loads(response.read().decode("utf-8", errors="replace") or "{}").get("status")
            if status == "ok":
                return True
            if status == "error":
                return False
        except Exception:
            pass
        time.sleep(1.0)
    return False

_DATA_DIR = _ROOT / "sentient_data"
_VOICE_INDEX_LOCK = threading.Lock()
_VOICE_INDEX: tuple[dict[str, str], dict[str, str]] | None = None
_SPACED_DASH_RE = re.compile(r"\s+(?:--|—|–|-)\s+")
_MULTI_EXCLAIM_RE = re.compile(r"!{2,}")
_MULTI_QUEST_RE = re.compile(r"\?{2,}")
_MIXED_PUNCT_RE = re.compile(r"(?:\?!|!\?)+")
_ROLE_PAREN_RE = re.compile(r"\(([^()]+)\)\s*$")


def _ensure_recordings_dir() -> Path:
    """Create the recording directory once, tolerating the MO2/Windows mkdir race."""
    output_dir = _ROOT / "Data" / "Sound" / "sentient_voice" / "recordings"
    last_exists_error: OSError | None = None
    with _recording_lock:
        for _ in range(20):
            if output_dir.is_dir():
                return output_dir
            try:
                output_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                if exc.errno != errno.EEXIST and getattr(exc, "winerror", None) != 183:
                    raise
                last_exists_error = exc
            if output_dir.is_dir():
                return output_dir
            time.sleep(0.01)
    if last_exists_error is not None:
        raise last_exists_error
    raise OSError(errno.ENOENT, f"recording directory was not created: {output_dir}")


def _silent_wav_bytes(sample_rate: int = 44100, duration_ms: int = 40) -> bytes:
    import io
    num_samples = max(1, int(sample_rate * duration_ms / 1000))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * num_samples)
    return buf.getvalue()


def ensure_esp_voice_slots() -> None:
    """Pre-seed Data/Sound/Voice/Sentient.esp/<VoiceType>/ slot pairs before game launch
    so Creation Engine / MO2 USVFS indexes all 16 topic INFO files at startup.
    """
    global _esp_voice_slots_seeded
    if _esp_voice_slots_seeded:
        return
    with _voice_slot_lock:
        if _esp_voice_slots_seeded:
            return
        by_formid, _ = _voice_index()
        edids = sorted({str(v).strip() for v in by_formid.values() if str(v).strip()})
        if not edids:
            _esp_voice_slots_seeded = True
            return
        base_dir = _ROOT / "Data" / "Sound" / "Voice" / "Sentient.esp"
        # The launcher has verified all 16 pairs in all 183 folders on install.
        # Check the directory names in one pass on this HDD. Rebuild if any folder is missing.
        if (base_dir / "slots-verified-v1.txt").is_file():
            known = {item.name.casefold() for item in base_dir.iterdir()}
            if all(k.casefold() in known for k in edids):
                _esp_voice_slots_seeded = True
                return
        placeholder_wav = _silent_wav_bytes()
        placeholder_lip = creation_lip.encode_lip(
            [[0.015] + [0.0] * (PROFILE.lip_tracks - 1), [0.0] * PROFILE.lip_tracks],
            start_offset=-8 if PROFILE.game_id == "fallout4" else 0,
            profile=PROFILE,
        )
        prefixes = ("SentQ_SentTopic_",) if PROFILE.universe == "tes" else ("", "SentQ_SentTopic_")
        for edid in edids:
            vt_dir = base_dir / edid
            try:
                vt_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue
            # NTFS directory entries already include sizes. Avoid thousands of extra lookups on a game HDD.
            with os.scandir(vt_dir) as entries:
                sizes = {e.name.casefold(): e.stat().st_size for e in entries if e.is_file()}
            for slot in range(_ESP_TOPIC_SLOTS):
                local_hex = f"{_ESP_LOCAL_INFO_BASE + slot:08X}"
                for prefix in prefixes:
                    stem = f"{prefix}{local_hex}_1"
                    wav_p = vt_dir / f"{stem}.wav"
                    lip_p = vt_dir / f"{stem}.lip"
                    if sizes.get(wav_p.name.casefold(), 0) < 44:
                        try:
                            wav_p.write_bytes(placeholder_wav)
                        except OSError:
                            pass
                    if sizes.get(lip_p.name.casefold(), 0) < len(placeholder_lip):
                        try:
                            lip_p.write_bytes(placeholder_lip)
                        except OSError:
                            pass
        _esp_voice_slots_seeded = True


def ensure_voice_slots() -> Path:
    output_dir = _ROOT / "Data" / "Sound" / "sentient_voice" / "generated"
    output_dir.mkdir(parents=True, exist_ok=True)
    if _esp_voice_slots_seeded:
        return output_dir
    placeholder = _silent_wav_bytes()
    for idx in range(_VOICE_SLOT_COUNT):
        slot_file = output_dir / f"voice_slot_{idx:02d}.wav"
        if not slot_file.is_file() or slot_file.stat().st_size < 44:
            try:
                slot_file.write_bytes(placeholder)
            except OSError:
                pass
    ensure_esp_voice_slots()
    return output_dir


def _prepare_tts_prosody_text(text: str) -> str:
    cleaned = str(text or "").strip()
    if not cleaned:
        return ""
    cleaned = cleaned.replace("\u2026", "...")
    cleaned = _SPACED_DASH_RE.sub(", ", cleaned)
    cleaned = _MIXED_PUNCT_RE.sub("?", cleaned)
    cleaned = _MULTI_EXCLAIM_RE.sub("!", cleaned)
    cleaned = _MULTI_QUEST_RE.sub("?", cleaned)
    return cleaned


def _sanitize_voice_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


def _voice_index() -> tuple[dict[str, str], dict[str, str]]:
    global _VOICE_INDEX
    if _VOICE_INDEX is not None:
        return _VOICE_INDEX
    with _VOICE_INDEX_LOCK:
        if _VOICE_INDEX is None:
            loaded = []
            for name in ("esm_voice_types.json", "esm_npc_voices.json"):
                try:
                    loaded.append(json.loads((_DATA_DIR / name).read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    loaded.append({})
            _VOICE_INDEX = (loaded[0], loaded[1])
        return _VOICE_INDEX


def _fallback_clone_candidates(vtyp_clean: str, race: str, female: bool) -> list[str]:
    if vtyp_clean:
        return [f"{PROFILE.voice_prefix}_{vtyp_clean}"]
    low_r = _sanitize_voice_key(race)
    if PROFILE.universe == "tes":
        sex_word = "female" if female else "male"
        for r_key, sk_vtype in (
            ("khajiit", f"{sex_word}khajiit"),
            ("argonian", f"{sex_word}argonian"),
            ("orc", f"{sex_word}orc"),
            ("orsimer", f"{sex_word}orc"),
            ("dunmer", f"{sex_word}darkelf"),
            ("darkelf", f"{sex_word}darkelf"),
            ("altmer", f"{sex_word}elfhaughty"),
            ("highelf", f"{sex_word}elfhaughty"),
            ("bosmer", "femaleuniquegerdur" if female else "maleyoungeager"),
            ("woodelf", "femaleuniquegerdur" if female else "maleyoungeager"),
            ("redguard", f"{sex_word}redguard"),
            ("breton", f"{sex_word}eventoned"),
            ("imperial", f"{sex_word}imperial"),
            ("nord", f"{sex_word}nord"),
        ):
            if r_key in low_r:
                return [f"{PROFILE.voice_prefix}_{sk_vtype}"]
        return [f"{PROFILE.voice_prefix}_{sex_word}nord"]
    return [f"{PROFILE.voice_prefix}_{'playervoicefemale01' if female else 'playervoicemale01'}"]


def resolve_speaker_candidates(
    race: str = "",
    gender: str = "m",
    *,
    npc_name: Optional[str] = None,
    creature_key: Optional[str] = None,
    creature_type: Optional[str] = None,
    voice_type: Optional[str] = None,
    npc_id: Optional[str] = None,
) -> list[str]:
    by_formid, npc_voice = _voice_index()
    vt = str(voice_type or "").strip()
    if vt and re.fullmatch(r"(?:0x)?[0-9a-fA-F]{1,8}", vt):
        vt = by_formid.get(vt.lower().replace("0x", "").zfill(8), vt)
    if not vt:
        for probe in (str(npc_id or "").strip().lower(), " ".join(str(npc_name or "").strip().lower().split())):
            if probe and probe in npc_voice:
                vt = npc_voice[probe]
                break
    vtyp_clean = _sanitize_voice_key(vt)
    low_gender = str(gender or "").strip().lower()
    female = low_gender in ("f", "female") or vtyp_clean.startswith("female")
    extra_race = " ".join(x for x in (race, creature_key or "", creature_type or "") if x)
    return _fallback_clone_candidates(vtyp_clean, extra_race, female)


def resolve_fallout3_speaker(
    race: str = "",
    gender: str = "m",
    *,
    npc_name: Optional[str] = None,
    creature_key: Optional[str] = None,
    creature_type: Optional[str] = None,
    voice_type: Optional[str] = None,
    npc_id: Optional[str] = None,
) -> str:
    return resolve_speaker_candidates(
        race or PROFILE.default_race,
        gender,
        npc_name=npc_name,
        creature_key=creature_key,
        creature_type=creature_type,
        voice_type=voice_type,
        npc_id=npc_id,
    )[0]


def _flag(values: dict[str, str], key: str, default: bool) -> bool:
    raw = values.get(key)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def init_voice_config(env_dict: dict) -> None:
    global _config
    values = {str(k): str(v) for k, v in env_dict.items()}
    _config = VoicePipelineConfig.from_mapping(values)
    issues = _config.diagnostics()
    if issues:
        raise VoiceConfigurationError("; ".join(issue.message for issue in issues))

    legacy_voice = _flag(values, "VOICE_ENABLED", True)
    mic_enabled = _flag(values, "MIC_ENABLED", legacy_voice)
    tts_enabled = _flag(values, "VOICE_OUTPUT_ENABLED", legacy_voice)
    VOICE_CONFIG.update(
        enabled=tts_enabled,
        mic_enabled=mic_enabled,
        tts_enabled=tts_enabled,
        provider=os.getenv("SKYRIMAI_VOICE_NAME","Piper RU"),
        volume=float(values.get("VOICE_VOLUME", "1.0") or "1.0"),
    )
    ensure_voice_slots()
    print(
        f"[{PROFILE.engine_tag.upper()} VOICE] Speech-recognition backend {'available' if mic_enabled else 'disabled'} "
        f"(in-game mic toggle decides use; whisper-server {_config.whisper.service_url}), "
        f"Voice output={'ON' if tts_enabled else 'OFF'} ({os.getenv('SKYRIMAI_VOICE_NAME', 'Piper RU')}, local)."
    )


_room_output = True

def _detect_room_output():
    # The per-game endpoint can differ from the Windows default.
    try:
        import skyrim_audio
        dev=skyrim_audio.choose(0,skyrim_audio.read()['output'])
        return not dev or not any(k in dev[2].casefold() for k in
            ('наушник','headphone','headset','гарнитур','hs-m500','earbud','airpods'))
    except Exception:
        return True

def room_output():
    return _room_output


def _post_xtts_candidates(text: str, candidates: list[str], req_id: str, delivery: str = "", gender="m", identity="") -> str:
    if _config is None:
        raise VoiceConfigurationError("voice is not initialized")
    from skyrim_ru_voice import synth,engine
    key=next((str(k) for k in candidates if not str(k).lower().endswith('.wav')),str(candidates[0]))
    data = synth(text, key, gender, identity, delivery)
    colored = engine.adjust(data,key,identity)
    if colored is not data:
        # Keep the original game voice's pitch. Emotional contours still apply.
        data=colored
        delivery=delivery.partition('|')[0]
    global _voice_slot_index
    output_dir = ensure_voice_slots()
    with _voice_slot_lock:
        slot_num = _voice_slot_index % _VOICE_SLOT_COUNT
        _voice_slot_index += 1
    safe_req = re.sub(r"[^A-Za-z0-9_-]+", "_", str(req_id or "voice"))[:48].strip("_") or "voice"
    digest = hashlib.sha256(f"{req_id}\0{slot_num}\0{time.time_ns()}".encode("utf-8", "replace")).hexdigest()[:12]
    raw_target = output_dir / f"voice_raw_{safe_req}_{slot_num:02d}_{digest}.wav"
    final_wav = output_dir / f"voice_line_ru_{slot_num:02d}.wav"
    final_lip = final_wav.with_suffix(".lip")
    for stale in (final_wav, final_lip):
        try:
            stale.unlink()
        except OSError:
            pass
    raw_target.write_bytes(data)
    if _room_output:
        from skyrim_ru_room import spoken
        spoken(text)
    threading.Thread(
        target=_encode_creation_voice_pair,
        args=(raw_target, final_wav, final_lip, text, delivery),
        name=f"{PROFILE.engine_tag}-voice-encode",
        daemon=True,
    ).start()
    return f"Sound/sentient_voice/generated/{final_wav.name}"


_lip_module_mtime: float = 0.0


def _encode_creation_voice_pair(raw_wav: Path, final_wav: Path, final_lip: Path, text: str, delivery: str = "") -> None:
    global _lip_module_mtime
    try:
        lip_file = Path(getattr(creation_lip, "__file__", "") or "")
        if lip_file.is_file():
            mt = lip_file.stat().st_mtime
            if _lip_module_mtime and mt > _lip_module_mtime:
                import importlib
                importlib.reload(creation_lip)
            _lip_module_mtime = mt
        creation_lip.normalize_pcm_wav(raw_wav, final_wav, target_rate=44100, delivery=delivery)
        creation_lip.generate_lip_from_wav(final_wav, text, final_lip, profile=PROFILE)
    except Exception as exc:
        print(f"[{PROFILE.engine_tag.upper()} VOICE ERROR] Voice/LIP encode failed for {final_wav.name}: {exc}")
    finally:
        try:
            raw_wav.unlink()
        except OSError:
            pass


_EMO_ANGER = re.compile(r"\b(damn|curse|bastard|fool|idiot|liar|how dare|get out|shut up|enough|i swear|kill you|filth|traitor|milk-drinker|s'wit|fetcher|hate|furious|leave me be|back off|never again)\b", re.I)
_EMO_FEAR = re.compile(r"\b(afraid|scared|terrified|run|hide|help|please|gods help|they're coming|watch out|look out|hurry|quick|danger)\b", re.I)
_EMO_GRIEF = re.compile(r"\b(dead|died|gone|lost|miss (him|her|them)|grave|funeral|mourn|buried|never came back|killed)\b", re.I)
_EMO_JOY = re.compile(r"\b(ha+|haha\w*|wonderful|glad|love|thank you|thank the gods|good to see|finally|beautiful|perfect|celebrate|mead|laugh\w*)\b", re.I)
_EMO_SHOCK = re.compile(r"\b(what in oblivion|by the gods|by the nine|by ysmir|can't believe|impossible|no, no)\b", re.I)


def _infer_line_emotion(text: str) -> str:
    """Pick a delivery for non-combat lines from what is actually said."""
    t = str(text or "")
    bangs = t.count("!")
    if re.search(r"(?i)\b(убирайся|вон отсюда|прочь|проклят\w*|убью|мерзавец|негодяй|предател\w*)\b",t):
        return "anger" if bangs else "strain"
    if re.search(r"(?i)\b(спасайтесь|беги|на помощь|осторожно|берегись|скорее|быстрее|опасность)\b",t):
        return "urgent" if bangs else "fear"
    if re.search(r"(?i)\b(погиб\w*|умер\w*|могил\w*|оплакива\w*|похорон\w*|скорб\w*)\b",t):
        return "grief"
    if re.search(r"(?i)\b(благодарю|спасибо|рад[аы]? видеть|прекрасно|славно|наконец-то|веселись)\b",t):
        return "joy"
    if _EMO_ANGER.search(t) and bangs:
        return "anger"
    if _EMO_SHOCK.search(t) and bangs:
        return "shock"
    if _EMO_FEAR.search(t):
        return "urgent" if bangs else "fear"
    if _EMO_JOY.search(t):
        return "joy"
    if _EMO_GRIEF.search(t):
        return "grief"
    if _EMO_ANGER.search(t):
        return "strain"
    if bangs:
        return "urgent"
    if t.rstrip().endswith("?"):
        return "question"
    return ""


def generate_npc_speech(
    text: str,
    race_code: str = "",
    gender: str = "m",
    output_path: Optional[str] = None,
    creature_key: Optional[str] = None,
    npc_name: Optional[str] = None,
    race: Optional[str] = None,
    req_id: str = "",
    creature_type: Optional[str] = None,
    voice_type: Optional[str] = None,
    npc_id: Optional[str] = None,
    delivery: str = "",
) -> Optional[str]:
    if not VOICE_CONFIG.get("tts_enabled") or not str(text or "").strip():
        return None
    race_name = race or race_code or PROFILE.default_race
    candidates = resolve_speaker_candidates(
        race_name,
        gender,
        npc_name=npc_name,
        creature_key=creature_key,
        creature_type=creature_type,
        voice_type=voice_type,
        npc_id=npc_id,
    )
    tts_text = _prepare_tts_prosody_text(text)
    if not tts_text:
        return None
    inferred = False
    if not delivery and not creature_key:
        delivery = _infer_line_emotion(tts_text)
        inferred = bool(delivery)
    # Combat cues and clearly heated conversation lines select the actor's angry performance.
    # XTTS accepts a local reference WAV path and caches conditioning by path.
    if not creature_key and candidates and delivery in ({"anger", "shock"} if inferred else {"urgent", "shock", "strain", "anger"}):
        key = candidates[0].lower()
        if re.fullmatch(r"skyrim_[a-z0-9_]+", key):
            clip = Path(__file__).resolve().parent / "sentient_data" / "combat_voices" / (key + ".wav")
            if clip.is_file():
                candidates = [str(clip), *candidates]
                print(f"[Combat voice] {key} using angry reference ({delivery})")
    if delivery in ("anger", "urgent", "shock", "strain") and tts_text.endswith(".") and not tts_text.endswith("..."):
        tts_text = tts_text[:-1] + "!"

    # Generic NPCs share a voice-type clone; give each a stable pitch/timbre offset so two Nords differ.
    if not creature_key and candidates and re.fullmatch(r"skyrim_[a-z0-9_]+", next((str(c) for c in candidates if not str(c).lower().endswith(".wav")), "").lower()) \
            and (npc_id or npc_name):
        import hashlib
        h = int(hashlib.md5(str(npc_id or npc_name).encode()).hexdigest()[:8], 16)
        step = (h % 11) - 5  # -5..+5
        if step:
            delivery = f"{delivery}|{1.0 + step * 0.012:.3f}"
    return _post_xtts_candidates(tts_text, candidates, req_id or candidates[0], delivery, gender, npc_id or npc_name)


def generate_npc_voice(*args, **kwargs) -> Optional[str]:
    return generate_npc_speech(*args, **kwargs)


def generate_multi_npc_speech(text: str, participants: list, req_id: str = "") -> Optional[str]:
    p = participants[0] if participants else {}
    if hasattr(p, "get"):
        return generate_npc_speech(
            text,
            p.get("race", p.get("race_code", PROFILE.default_race)),
            p.get("gender", "m"),
            npc_name=p.get("name", "speaker"),
            req_id=req_id,
            voice_type=p.get("voice_type"),
            npc_id=p.get("id"),
        )
    return generate_npc_speech(
        text,
        getattr(p, "race", PROFILE.default_race),
        getattr(p, "gender", "m"),
        npc_name=getattr(p, "display_name", "speaker"),
        req_id=req_id,
        voice_type=getattr(p, "voice_type", None),
        npc_id=getattr(p, "id", None),
    )


def generate_player_speech(
    text: str,
    player_name: str = "",
    race_code: str = "",
    gender: str = "m",
    req_id: str = "",
) -> Optional[str]:
    return generate_npc_speech(text, race_code or PROFILE.default_race, gender, npc_name=player_name or "player", req_id=req_id)


def _encode_multipart(file_name: str, audio_bytes: bytes, fields: dict[str, str]) -> tuple[bytes, str]:
    boundary = f"----SentientBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for key, value in fields.items():
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    chunks.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{file_name}"\r\n'
            f"Content-Type: audio/wav\r\n\r\n"
        ).encode("utf-8")
        + audio_bytes
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def transcribe_audio(audio_path: str) -> str:
    if _config is None:
        raise VoiceConfigurationError("voice is not initialized")
    if not VOICE_CONFIG.get("mic_enabled"):
        raise VoiceConfigurationError("microphone input is disabled by configuration")
    _config.validate()
    source = Path(audio_path).expanduser().resolve()
    if not source.is_file():
        raise VoiceServiceUnavailableError(f"toggle-to-talk recording is unavailable: {source}")

    # 50 encoder frames per second plus a safety margin for the end of the phrase.
    context = 0
    try:
        with wave.open(str(source), "rb") as wav:
            context = min(1500,max(240,round(50*wav.getnframes()/wav.getframerate())+100))
    except (OSError,wave.Error,EOFError):
        pass
    body, content_type = _encode_multipart(
        source.name,
        source.read_bytes(),
        {"language": _config.whisper.language, "response_format": "json", "audio_ctx":str(context), "prompt": "Скайрим. Вайтран, Ривервуд, Ривервуда, Солитьюд, Виндхельм, Рифтен, Маркарт, Хелген, Довакин, Ульфрик, Лидия, Балгруф, каджит, септимы."},
    )
    url = _config.whisper.service_url.rstrip("/") + "/inference"
    raw = ""
    for attempt in range(2):
        request = urllib.request.Request(url, data=body, headers={"Content-Type": content_type}, method="POST")
        try:
            with urlopen_local(request, timeout=_config.whisper.timeout_seconds) as response:
                raw = response.read().decode("utf-8", errors="replace")
            break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace").strip() if exc.fp else str(exc)
            if 500 <= exc.code < 600 and attempt == 0:
                time.sleep(0.6)
                continue
            raise VoiceServiceUnavailableError(f"whisper-server HTTP {exc.code}: {detail[-300:]}") from exc
        except (urllib.error.URLError, OSError) as exc:
            if attempt == 0:
                time.sleep(0.4)
                continue
            raise VoiceServiceUnavailableError(f"whisper-server unavailable at {url}: {exc}") from exc

    text_raw = raw
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            text_raw = str(parsed.get("text") or "")
    except ValueError:
        pass

    transcript = normalize_transcript(text_raw)
    if not transcript:
        raise VoiceServiceUnavailableError("whisper-server returned an empty transcript")
    return transcript


def _mci_command(command: str, *, ignore_errors: bool = False) -> None:
    if sys.platform != "win32":
        raise VoiceServiceUnavailableError("native toggle-to-talk capture requires Windows")
    try:
        import ctypes
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW.restype = ctypes.c_uint
        error_code = int(winmm.mciSendStringW(command, None, 0, None))
    except Exception as exc:
        if ignore_errors:
            return
        raise VoiceServiceUnavailableError(f"native microphone capture unavailable: {exc}") from exc
    if error_code and not ignore_errors:
        raise VoiceServiceUnavailableError(f"native microphone capture command failed ({error_code}): {command}")


def start_microphone_recording(req_id: str = "") -> str:
    global _recording_path
    if _config is None:
        raise VoiceConfigurationError("voice is not initialized")
    if not VOICE_CONFIG.get("mic_enabled"):
        raise VoiceConfigurationError("microphone input is disabled by configuration")
    _config.validate()
    with _recording_lock:
        if _recording_path is not None:
            return str(_recording_path)
        output_dir = _ensure_recordings_dir()
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(req_id or "toggle"))[:48] or "toggle"
        target = output_dir / f"mic_{safe_id}_{os.getpid()}.wav"
        _mci_command(f"close {_MCI_ALIAS}", ignore_errors=True)
        _mci_command(f"open new type waveaudio alias {_MCI_ALIAS}")
        _mci_command(
            f"set {_MCI_ALIAS} time format ms bitspersample 16 channels 1 samplespersec 16000 alignment 2 bytespersec 32000",
            ignore_errors=True,
        )
        try:
            _mci_command(f"record {_MCI_ALIAS}")
        except Exception:
            _mci_command(f"close {_MCI_ALIAS}", ignore_errors=True)
            raise
        _recording_path = target
        return str(target)


def stop_microphone_recording() -> str:
    global _recording_path
    with _recording_lock:
        if _recording_path is None:
            raise VoiceServiceUnavailableError("no toggle-to-talk recording is active")
        target = _recording_path
        try:
            _mci_command(f"stop {_MCI_ALIAS}")
            escaped = str(target).replace('"', "")
            _mci_command(f'save {_MCI_ALIAS} "{escaped}"')
            _mci_command(f"close {_MCI_ALIAS}", ignore_errors=True)
        finally:
            _recording_path = None
        if not target.is_file():
            raise VoiceServiceUnavailableError(f"native microphone recording was not saved: {target}")
        return str(target)


def get_audio_duration_seconds(path: Optional[str]) -> float:
    if not path:
        return 0.0
    candidate = Path(path)
    if not candidate.is_file():
        candidate = _ROOT / "Data" / path.replace("/", "\\")
    if not candidate.is_file():
        for _ in range(40):
            if candidate.is_file():
                break
            time.sleep(0.025)
    if not candidate.is_file():
        return 0.0
    try:
        with wave.open(str(candidate), "rb") as wav:
            return wav.getnframes() / max(wav.getframerate(), 1)
    except Exception:
        return 0.0


def play_host_audio_async(path: Optional[str]) -> bool:
    if not path or sys.platform != "win32":
        return False
    candidate = Path(path)
    if not candidate.is_file():
        candidate = _ROOT / "Data" / path.replace("/", "\\")
    if not candidate.is_file():
        return False
    try:
        import winsound
        winsound.PlaySound(str(candidate), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        return True
    except Exception as exc:
        print(f"[AI VOICE WARNING] Host winsound fallback failed for '{candidate}': {exc}")
        return False


def cancel_microphone_listen() -> None:
    _cancel_listen_event.set()


def listen_for_speech_auto_vad(
    req_id: str = "",
    *,
    max_wait_for_speech_seconds: float = 12.0,
    silence_after_speech_seconds: float = 0.70,
    max_utterance_seconds: float = 26.0,
    on_speech_start=None,
    streaming=False,
) -> Optional[str | tuple[str,int]]:
    if _config is None:
        raise VoiceConfigurationError("voice is not initialized")
    if not VOICE_CONFIG.get("mic_enabled"):
        raise VoiceConfigurationError("microphone input is disabled by configuration")
    if sys.platform != "win32":
        raise VoiceServiceUnavailableError("native hands-free microphone capture requires Windows")

    import ctypes
    import struct
    from collections import deque

    class WAVEFORMATEX(ctypes.Structure):
        _fields_ = [
            ("wFormatTag", ctypes.c_ushort),
            ("nChannels", ctypes.c_ushort),
            ("nSamplesPerSec", ctypes.c_uint),
            ("nAvgBytesPerSec", ctypes.c_uint),
            ("nBlockAlign", ctypes.c_ushort),
            ("wBitsPerSample", ctypes.c_ushort),
            ("cbSize", ctypes.c_ushort),
        ]

    class WAVEHDR(ctypes.Structure):
        _fields_ = [
            ("lpData", ctypes.c_char_p),
            ("dwBufferLength", ctypes.c_uint),
            ("dwBytesRecorded", ctypes.c_uint),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", ctypes.c_uint),
            ("dwLoops", ctypes.c_uint),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]

    sample_rate = 16000
    chunk_ms = 100
    chunk_samples = (sample_rate * chunk_ms) // 1000
    chunk_bytes = chunk_samples * 2
    num_buffers = 8

    with _recording_lock:
        _cancel_listen_event.clear()
        winmm = ctypes.windll.winmm
        wfx = WAVEFORMATEX(1, 1, sample_rate, sample_rate * 2, 2, 16, 0)
        hwi = ctypes.c_void_p()
        from skyrim_audio import mic_index
        global _room_output
        _room_output=_detect_room_output()
        import skyrim_ru_room as room
        room.ref.start()
        try:
            device_index=mic_index()
        except OSError as err:
            raise VoiceServiceUnavailableError(str(err)) from err
        rc = int(winmm.waveInOpen(ctypes.byref(hwi), device_index, ctypes.byref(wfx), 0, 0, 0))
        if rc != 0:
            raise VoiceServiceUnavailableError(f"waveInOpen failed with error code {rc}")

        buffers = [ctypes.create_string_buffer(chunk_bytes) for _ in range(num_buffers)]
        headers = [WAVEHDR(ctypes.cast(buf, ctypes.c_char_p), chunk_bytes, 0, 0, 0, 0, None, 0) for buf in buffers]
        for hdr in headers:
            winmm.waveInPrepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))

        deadline = time.monotonic() + 12.0
        winmm.waveInStart(hwi)
        pre_roll: deque[bytes] = deque(maxlen=6)
        recorded_chunks: list[bytes] = []
        noise_samples: list[int] = []
        # Thresholds follow the measured room noise.  Fixed minimums of 340 (start) / 250 (keep
        # recording) were above a typical headset's normal speech level (100-250 RMS, peaks
        # 350-600 at default Windows gain), so speech was missed or cut off mid-sentence.
        noise_floor = 16.0
        peak_waiting_rms = 0
        start_threshold_used = 0.0
        end_threshold_used = 0.0
        # A loud phrase can be followed by a quiet steady fan or leaked game audio.
        # Measure actual speech, never a click in pre-roll. Protect quiet voices.
        speech_level = 0.0
        recent_levels = []
        speech_started = False
        speech_trigger_count = 0
        silence_chunks = 0
        silence_chunks_needed = max(5, int(round(silence_after_speech_seconds / 0.10)))
        if streaming:
            from skyrim_ru_scene import option
            silence_chunks_needed={"adaptive":7,"patient":11,"fast":5}.get(option("RU_LISTEN","adaptive"),7)
        max_wait_chunks = min(29, max(20, int(round(max_wait_for_speech_seconds / 0.10))))
        max_speech_chunks = min(260,max(40,int(round(max_utterance_seconds / 0.10))))
        if not streaming:max_speech_chunks=min(110,max_speech_chunks)
        pause_goal=None
        preview=None
        voiced=0
        preview_ms=0
        continuations=0
        capped=False
        total_chunks = 0
        speech_chunks = 0
        buf_idx = 0
        decoded = 0
        stream = None
        if streaming and os.getenv('SKYRIMAI_STREAM_ASR') == '1':
            try:
                from skyrim_ru_asr import open_stream
                stream = open_stream()
            except Exception as exc:
                print("[RU ASR] Stream init:",type(exc).__name__)

        try:
            while not _cancel_listen_event.is_set() and time.monotonic() < deadline:
                if stream is not None and decoded < len(recorded_chunks):
                    try:
                        stream.feed(b"".join(recorded_chunks[decoded:]))
                        decoded = len(recorded_chunks)
                    except Exception as exc:
                        print("[RU ASR] Stream fallback:",type(exc).__name__)
                        stream = None
                hdr = headers[buf_idx]
                wait_loops = 0
                while not (hdr.dwFlags & 0x01):
                    if _cancel_listen_event.is_set():
                        break
                    time.sleep(0.01)
                    wait_loops += 1
                    if wait_loops > 150 or time.monotonic() >= deadline:
                        break
                if _cancel_listen_event.is_set() or not (hdr.dwFlags & 0x01):
                    break

                n_bytes = int(hdr.dwBytesRecorded)
                raw_pcm = buffers[buf_idx].raw[:n_bytes] if n_bytes > 0 else b""
                hdr.dwFlags &= ~0x01
                hdr.dwBytesRecorded = 0
                winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
                buf_idx = (buf_idx + 1) % num_buffers

                if len(raw_pcm) < 4:
                    continue
                if _room_output:
                    raw_pcm=room.ref.clean(raw_pcm)
                n_short = len(raw_pcm) // 2
                samples = struct.unpack(f"<{n_short}h", raw_pcm[: n_short * 2])
                rms = (sum(s * s for s in samples) / max(1, n_short)) ** 0.5
                total_chunks += 1

                if not speech_started:
                    pre_roll.append(raw_pcm)
                    peak_waiting_rms = max(peak_waiting_rms, int(rms))
                    if len(noise_samples) < 4 and rms < 65:
                        noise_samples.append(int(rms))
                        noise_floor = max(10.0, float(sorted(noise_samples)[len(noise_samples) // 2]))
                    threshold = max(70.0, min(1400.0, noise_floor * 2.7 + 34.0))
                    start_threshold_used = threshold
                    if rms >= threshold:
                        speech_trigger_count += 1
                        if speech_trigger_count >= 2:
                            speech_started = True
                            deadline=time.monotonic()+max_speech_chunks*.10+1.0
                            voiced=speech_trigger_count
                            room.ref.cmd(b'D')
                            recorded_chunks.extend(pre_roll)
                            speech_chunks = len(recorded_chunks)
                            silence_chunks = 0
                            if callable(on_speech_start):
                                try:
                                    on_speech_start()
                                except Exception:
                                    pass
                    else:
                        speech_trigger_count = 0
                        if rms < noise_floor:
                            # Fall quickly toward real silence (e.g. after an NPC voice tail
                            # leaked into the first chunks); rise slowly in steady noise.
                            noise_floor = max(10.0, 0.7 * noise_floor + 0.3 * rms)
                        elif rms < noise_floor * 1.5:
                            noise_floor = 0.95 * noise_floor + 0.05 * rms
                    if total_chunks >= max_wait_chunks and not speech_started and speech_trigger_count == 0:
                        break
                else:
                    recorded_chunks.append(raw_pcm)
                    speech_chunks += 1
                    end_threshold = max(44.0, min(1000.0, noise_floor * 1.75 + 22.0))
                    if stream is not None:
                        recent_levels.append(rms)
                        if len(recent_levels)>3:recent_levels.pop(0)
                        if len(recent_levels)==3:
                            speech_level=max(speech_level,sorted(recent_levels)[1])
                        if _room_output:
                            end_threshold=max(end_threshold,min(380.0,speech_level*0.115))
                            speech_level*=0.971
                        else:
                            end_threshold=max(end_threshold,min(145.0,speech_level*0.075))
                    end_threshold_used = end_threshold
                    if rms < end_threshold:
                        silence_chunks += 1
                        if stream is not None and silence_chunks>=5 and pause_goal is None:
                            try:
                                if hasattr(stream,'preview'):
                                    from skyrim_ru_asr import wait_chunks
                                    stream.feed(b"".join(recorded_chunks[decoded:]))
                                    decoded=len(recorded_chunks)
                                    started=time.monotonic()
                                    preview=stream.preview()
                                    preview_ms+=round((time.monotonic()-started)*1000)
                                    pause_goal=wait_chunks(preview,silence_chunks_needed)
                                else:
                                    pause_goal=stream.pause_chunks(silence_chunks_needed)
                            except Exception as exc:
                                print("[RU ASR] Preview unavailable:",type(exc).__name__)
                                preview=None
                                pause_goal=max(silence_chunks_needed,12)
                        goal=pause_goal if stream is not None else (max(silence_chunks_needed,13) if streaming else silence_chunks_needed)
                        if goal is not None and silence_chunks>=goal:
                            # Speech may have resumed while finalising the partial text.
                            # Read queued buffers in order, never drop a fresh voiced frame.
                            queued=False
                            for offset in range(num_buffers):
                                idx=(buf_idx+offset)%num_buffers
                                nxt=headers[idx]
                                if not (nxt.dwFlags & 1):break
                                size=min(chunk_bytes,int(nxt.dwBytesRecorded))//2
                                if size:
                                    samples=struct.unpack(f"<{size}h",buffers[idx].raw[:size*2])
                                    if sum(x*x for x in samples)>=size*end_threshold*end_threshold:
                                        queued=True;break
                            if not queued:break
                    else:
                        if silence_chunks>=5:continuations+=1
                        voiced+=1
                        pause_goal=preview=None
                        silence_chunks = 0
                    if speech_chunks>=max_speech_chunks:
                        capped=True
                        break
        finally:
            try:
                room.ref.end()
                winmm.waveInReset(hwi)
                for hdr in headers:
                    winmm.waveInUnprepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
                winmm.waveInClose(hwi)
            except Exception:
                pass

        if _cancel_listen_event.is_set():
            return None
        if not speech_started or len(recorded_chunks) < 4:
            print(
                f"[AI VOICE] VAD: no speech detected (loudest {peak_waiting_rms} RMS, needed "
                f"{int(start_threshold_used)} RMS twice in a row; room noise {int(noise_floor)} RMS)"
            )
            return None
        print(
            f"[AI VOICE] VAD: captured {len(recorded_chunks) / 10:.1f} s (start {int(start_threshold_used)} RMS, "
            f"kept recording above {int(end_threshold_used)} RMS, room noise {int(noise_floor)} RMS)"
        )

        if capped and silence_chunks<4:
            print("[RU listen] utterance limit during speech; incomplete command discarded")
            return None
        print(f"[RU listen] voiced_ms={voiced*100} silence_ms={silence_chunks*100} resumed={continuations} preview_ms={preview_ms} cap={int(capped)}")
        if stream is not None:
            try:
                start_flush = time.monotonic()
                stream.feed(b"".join(recorded_chunks[decoded:]))
                spoken = preview if preview else stream.finish()
                if spoken:
                    if hasattr(stream,'preview'):
                        from skyrim_ru_asr import strip_controls
                        spoken=strip_controls(spoken)
                        if not spoken:return None
                    if not preview:print(f"[RU ASR] Streaming flush {(time.monotonic()-start_flush)*1000:.0f} ms")
                    return spoken, sum(map(len,recorded_chunks))
            except Exception as exc:
                print("[RU ASR] Finalize fallback:",type(exc).__name__)
        # Skip clicks and very short empty recognitions. Retain the backup
        # recognizer for real speech, including when streaming is unavailable.
        if stream is not None and voiced<=3 and not getattr(stream,'chars',None):
            print("[RU listen] short non-speech ignored")
            return None
        if streaming and silence_chunks>3:
            recorded_chunks=recorded_chunks[:len(recorded_chunks)-silence_chunks+3]
        # Avoid writing the microphone spool to the heavily loaded game HDD.
        output_dir = Path(os.environ["SKYRIMAI_COMPONENTS"]) / "speech_tmp"
        output_dir.mkdir(parents=True,exist_ok=True)
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(req_id or "vad"))[:48] or "vad"
        target = output_dir / f"mic_{safe_id}_{os.getpid()}.wav"
        with wave.open(str(target), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(b"".join(recorded_chunks))
        return str(target)


ensure_voice_slots()
