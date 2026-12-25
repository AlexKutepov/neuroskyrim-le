# Installing NeuroSkyrim LE

[Home](../README.md) · [Руководство на русском](ru.md)

This build targets **The Elder Scrolls V Skyrim 1.9.32.0** on Steam, app 72850. Look for `TESV.exe` in your game directory. The plugin uses the 32-bit engine and is incompatible with Special Edition, Anniversary Edition and VR. Use Russian game files and speak Russian. The English translations below explain the example phrases.

## 1. Before you start

- Use 64-bit Windows. Start with a separate installation or back up your game directory, mod lists and saves. Make a separate manual save for testing.
- Select Russian in Steam. Launch the unmodified game once, reach the main menu and exit. Install [SKSE Classic 1.7.3](https://skse.silverlock.org/) including its scripts. Make sure `skse_loader.exe` is next to `TESV.exe`.
- Install Git, [64-bit Python](https://www.python.org/downloads/windows/) with pip and Tk, and [Build Tools for Visual Studio 2022](https://visualstudio.microsoft.com/downloads/). Select Desktop development with C++, the x86 MSVC toolchain and a Windows SDK. Python 3.11 or newer is required. The build was tested with Python 3.13 and SDK 10.0.26100.
- Sign in to [Codex](https://github.com/openai/codex) using your own account. The launcher looks for `codex.exe` on PATH or in the Windows Codex app. For the CLI, run `codex login` and check `codex login status`. You need network access, app-server support and a model that supports low reasoning effort and priority service.
- Keep local ports `11439`, `18087`, `50007` and `50008` available. Do not expose them to the internet.

**Privacy and usage.** Speech recognition and synthesis run on your PC. The mod sends dialogue text, character names, game context and excerpts from memory to Codex. The launcher sends a warm-up request on startup. Replies and ambient conversations use your Codex allowance. Keep your `.env`, memory databases, logs and prepared game directory private.

## 2. Build

Open the **x86 Native Tools Command Prompt for VS 2022** outside the Skyrim folder. Replace the path after `--game` with your own. The compiler must target x86 and Python must be x64. Run each command separately and stop if a step fails.

```bat
git clone https://github.com/AlexKutepov/neuroskyrim-le.git
cd neuroskyrim-le
python -c "import sys,struct; print(sys.version); assert sys.version_info >= (3,11) and struct.calcsize('P') == 8"
python tools\build.py
python tools\prepare.py --game "D:\SteamLibrary\steamapps\common\Skyrim" --fetch
python -m pip install --target "out\Skyrim\SentientRU\components\pylibs" -r requirements.txt
python -m unittest discover -s tests -v
```

The `prepare.py` command reads your game files and assembles a folder at **`out\Skyrim`**. The Steam installation remains untouched. Character profiles and quest indexes are built locally from your game and installed expansions.

The `--fetch` flag downloads Sentient Oldrim 1.0, whisper.cpp b5907, Whisper weights, T-one and four Russian Piper voices. Allow roughly 610 MB for the base downloads, plus pip packages. The script verifies SHA-256 checksums against [the manifest](../tools/sources.json). To supply downloads yourself, place the files under `.cache` using the paths in that manifest, or pass `--cache "D:\NeuroCache"`, and omit `--fetch`. Move the previous `out\Skyrim` directory aside before rebuilding.

### Optional components

- **Silero**. Add `--silero` to the initial `prepare.py` command. Run the additional command below after installing the requirements. Piper voices remain available.
- **RUPrivate**. Add `--private` only for the optional integration between consenting adult characters. It requires a separate LE installation of SexLab 1.61b, SkyUI 5.1 and FNIS Behavior with generated behaviors. The tested configuration used FNIS 6.3. Third-party animations are excluded. The main dialogue system works without these mods.

```bat
python -m pip install --target "out\Skyrim\SentientRU\components\speech" torch --index-url https://download.pytorch.org/whl/cpu
```

## 3. Install and start a conversation

1. Close the game. Copy **the contents** of `out\Skyrim`, including `.env`, into the directory containing `TESV.exe`. The resulting folder contains `main.py`, `.env`, `Data` and `SentientRU` alongside the game executable. Back up any previous Sentient installation separately. A conflicting copy of `SkyrimLEAIChat.dll` will prevent launch.
2. Check `LOCAL_LLM_MODEL` in `Skyrim\.env`. The template uses `gpt-6-luna`. If unavailable, enter a compatible model ID from your Codex account without quotes and restart the launcher. Keep `API_PROVIDER=local` and `http://127.0.0.1:11439/v1`. That address points to the local Codex bridge. You do not need an API key in the file.
3. For separate speaker and microphone selection, open a command prompt in your game directory and run `python SentientRU\skyrim_audio.py`. The first dropdown selects game audio output and the second selects microphone input. Save before starting the game.
4. Sign in to Steam. Launch **`SentientRU\Play.cmd`** and keep the window open until the game exits. Wait for the message “Диалоги Codex готовы”.
5. Find an idle NPC outside a scripted scene. Aim at them, press **F7** and ask “Ты меня слышишь?” (Can you hear me?). This runs a local check. Ask a second question such as “Что ты думаешь о войне?” (What do you think about the war?) to test a complete round trip through Codex.

## 4. Controls and settings

Load your character, then open the Russian control panel. The footer links to [the full Sentient interface](http://127.0.0.1:50008/?classic=1#overview) for maps and advanced settings.

- [Мой герой · My character](http://127.0.0.1:50008/#character) lets you set a dialogue name, personality, background and goals. Clear the name and save the profile to use your Skyrim name again. The name in the game save stays unchanged.
- [Жители · People](http://127.0.0.1:50008/#people) supports searching by Russian name or ID. Review the original character traits, add your own notes and read previous encounters. Guards with the same name can have different reference IDs and memories.
- [История · History](http://127.0.0.1:50008/#history) shows recent conversations. Older saves are read-only. Loading an earlier save keeps later events separate.

Save your game after editing a profile to carry the changes into the next session. Enable both general and dialogue subtitles in Skyrim. A local index can also match observed speakers to dialogue in some Skyrim.esm scenes. Ambiguous lines are skipped. The mod does not infer a full conversation from a scene name alone.

Profile text can be included in Codex requests. Keep personal details and credentials out of these fields. The local `ru_local_scenes.json` index is derived from your own game files. Keep it private.

| Control | Action |
| --- | --- |
| **F7** | Toggle the microphone. It starts off. |
| **F6** | Select a conversation partner. Aim at someone or use their name to address them. |
| **F8** | With your microphone off, toggle travel chatter between two or more companions. |
| **Y / N** | Accept or decline a proposed deal within 30 seconds. Check the items and amount first. |
| **E** | Use standard Skyrim interactions, including room rental. |

Open the [local settings panel](http://127.0.0.1:50008/#settings) while the mod is running. You can also edit `.env` with the game closed, one `NAME=value` per line.

| Setting | Values |
| --- | --- |
| `RU_LISTEN` | `adaptive` starts at 0.7 seconds, `patient` at 1.1 seconds and `fast` at 0.5 seconds. An unfinished sentence can extend the wait. |
| `RU_TONE` | `gritty`, `lore` for a classic Skyrim tone, `friendly`, or `wry`. |
| `RU_SWEARING` | `off`, `natural` for situational language, or `strong`. |
| `VOICE_OUTPUT_ENABLED` | `true` for voiced replies or `false` for text. |

For a longer turn, start with “Слушай до конца” (Hear me out). Streaming recognition allows up to six seconds of silence between fragments. End with “Всё, отвечай” (Go ahead). Say “Дай подумать” (Let me think) to allow about 4.5 seconds. These thresholds control end-of-speech detection. Network and synthesis time come on top.

## 5. Phrases to try

| Say this in Russian | Meaning and expected behavior |
| --- | --- |
| Пойдёшь со мной за пятьсот септимов? | Will you join me for 500 septims? You can have up to three personal companions independently of your crew. |
| Я создаю новую гильдию воров. | I'm starting a new thieves' guild. Use “Вступай в мою банду” to invite someone and “Здесь будет наш штаб” to propose a base. |
| Сколько хочешь за молчание? | How much to keep quiet? You can bargain with one guard. Such agreements cover mod-specific mechanics and do not clear a hold's bounty. |
| Смотри, у меня есть железный меч. | Look, I have an iron sword. Show an item you actually carry. |
| Дарю тебе десять септимов. | I'm giving you ten septims. Check the exchange prompt. |
| Покажи комнату. | Show me the room. Ask an innkeeper and use the standard interaction to rent it. |

An NPC can refuse. A spoken promise alone does not confirm an inventory or status change. The introduction and protected story scenes restrict actions. Replies can be text-only while vanilla speech is playing. Characters can discuss quest context without necessarily changing quest stages.

<a id="quests"></a>
### Voice choices in Skyrim dialogue

Enable general and dialogue subtitles. The mod remembers observed game lines and pairs a confirmed choice with the following reply when the two can be matched. Questions can bring back older exchanges from the last 120 vanilla lines that the character witnessed.

1. Speak to a nearby NPC. If your question matches a potential topic, **Y** opens Skyrim dialogue. You can also ask “Открой обычный диалог” or open it directly with **E**.
2. With the microphone on, read a visible line, paraphrase it in Russian or say “второй вариант” for the second option. **F7** toggles the microphone. If two replies sound similar, use the number.
3. Check the highlighted row. **Y** confirms that single response. **N** cancels the suggestion. Each new page needs a fresh choice. Normal mouse and keyboard controls remain available.

The plugin reads the current list of answers, including main story decisions and expansion dialogue. It needs no per-character or per-quest configuration. Scenes with no available choices continue normally. Skyrim checks prerequisites and advances its own quests. In Helgen, voice input can select a displayed response without starting conversations or controlling actors.

Pre-menu search uses a local index of the base game, Update and installed official expansions. For other mods, press **E** and speak an option in the standard dialogue menu. Custom interfaces that hide the list from the plugin require manual selection. Paraphrase matching is approximate, so check the highlighted option.

The [quest panel](http://127.0.0.1:50008/#quests) distinguishes discussion, choice and journal confirmation. If the link to a specific quest is ambiguous, only the choice is recorded. Check the Skyrim journal for the current objective. Rebuild as described in section 2 when upgrading. The local `ru_local_topics.json` index is derived from your own game files. Keep it private.

## 6. Troubleshooting and rollback

| Symptom | What to check |
| --- | --- |
| Build fails | Check `where cl` and `where python`. Target x86 for the plugin and use x64 Python for speech. |
| SHA-256 mismatch | Check the named file and its upstream version. Move the mismatched file out of the cache and retry. Keep verification enabled. |
| Steam Error or SKSE missing | Start Skyrim from the Steam library once, exit at the menu and verify SKSE Classic is installed in the correct folder. |
| Port in use | Close the previous launch and wait for Skyrim to exit. Use `netstat -ano \| findstr :18087` to identify the PID and check it in Task Manager. |
| Text without speech | Check audio routing, `VOICE_OUTPUT_ENABLED`, `components\voices` and `components\pylibs`. Try again outside a scripted line. |
| NPCs hear their own voices | Lower speaker volume, move the microphone away and check the input device. Echo filtering can miss loud lines. |
| No reply to the second question | Check Codex sign-in, model availability and quota. Review `error.log`, `sentient.log` and `codex-voice.log` in `SentientRU\logs`. |

On normal exit, the launcher restores temporary plugin and load-order changes. After an interrupted exit, it tries to recover them at the next launch. Files copied during installation remain on disk. For a full rollback, restore your game backup and load the save made before installation.

[Credits, dependencies and redistribution terms](../NOTICE.md)
