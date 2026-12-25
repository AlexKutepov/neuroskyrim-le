"""Assemble a clean overlay outside Skyrim. This program never writes into the live game."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import urllib.request
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import ROOT, OUT, check_pe
from index_game import build_indexes
from scene_index import build_scenes
from quest_topics import build_routes

SOURCES = json.loads((ROOT / "tools/sources.json").read_text("utf-8"))
DEST = ROOT / "out/Skyrim"
SILERO = "voices/v5_6_ru.pt"


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(cache, key, fetch=False):
    item = SOURCES[key]
    file = cache / key
    if not file.is_file():
        if not fetch:
            raise FileNotFoundError(f"{file} missing. Supply it locally or pass --fetch.")
        print("Downloading", key, flush=True)
        file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=file.parent) as tmp:
            part = Path(tmp)/"download"
            with urllib.request.urlopen(item["url"], timeout=120) as response, part.open("wb") as target:
                if not response.geturl().startswith("https://"):
                    raise ValueError(f"Insecure redirect for {key}")
                shutil.copyfileobj(response, target, 1024*1024)
            if checksum(part) != item["sha256"]:
                raise ValueError(f"Unexpected download for {key}. Check upstream version.")
            part.rename(file)
    elif checksum(file) != item["sha256"]:
        raise ValueError(f"Wrong SHA-256 for {key}. Review the existing file in the cache.")
    return file


def put(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def unpack(archive, dest, whisper=False):
    # Both archives are pinned. Never extract the upstream DLL or one-click installers.
    with ZipFile(archive) as z:
        for record in z.infolist():
            if record.is_dir():
                continue
            path = PurePosixPath(record.filename.replace("\\", "/"))
            if path.is_absolute() or ".." in path.parts or ":" in str(path):
                raise ValueError("Invalid archive path")
            if whisper:
                if path.parts[0] != "Release" or path.suffix.lower() not in (".dll", ".exe"):
                    continue
                if path.suffix.lower() == ".exe" and path.name != "whisper-server.exe":
                    continue
            elif not (
                path.as_posix() in ("Data/Sentient.esp", "Data/SEQ/Sentient.seq",
                                    "game_lore.py", "prompt_generator.py", "sentient_game_profile.py",
                                    "sentient_components.py")
                or (path.parts[0] in ("sentient_core", "voice_core", "fallout3_adapters") and path.suffix in (".py", ".html"))
                or (path.parts[0] == "sentient_data" and path.suffix in (".csv", ".json"))
            ):
                continue
            target = dest.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(record) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)


def overlay(folder, dest):
    for path in folder.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in (".py", ".html", ".cmd", ".esp", ".pex"):
            continue
        if path.is_symlink() or "__pycache__" in path.parts:
            continue
        put(path, dest / path.relative_to(folder))


def assemble(game, deps, stage, private=False):
    launcher = stage/"SentientRU"
    parts = launcher/"components"
    unpack(deps["sentient.zip"], stage)
    unpack(deps["whisper.zip"], parts/"whisper", whisper=True)
    for name, file in deps.items():
        if not name.endswith(".zip"):
            put(file, parts/name)
    overlay(ROOT/"mod", stage)
    overlay(ROOT/"launcher", launcher)
    if private:
        overlay(ROOT/"optional", stage)
    for name in ("SkyrimLEAIChat.dll", "RoomReference.exe"):
        check_pe(OUT/name)
        put(OUT/name, launcher/name)
    put(ROOT/".env.example", stage/".env")
    put(ROOT/"NOTICE.md", launcher/"NOTICE.md")
    build_indexes(game, stage)
    build_scenes(game, stage)
    build_routes(game, stage)
    for must in ("Data/Sentient.esp", "Data/SEQ/Sentient.seq", "main.py", "game_lore.py",
                 "sentient_game_profile.py", "voice_core/__init__.py", "sentient_core/__init__.py",
                 "fallout3_adapters/normalization.py", "sentient_data/esm_npc_voices.json", "SentientRU/Play.cmd",
                 "SentientRU/components/whisper/Release/whisper-server.exe"):
        if not (stage/must).is_file():
            raise FileNotFoundError(must)
    if (stage/"Data/SKSE/Plugins/SkyrimLEAIChat.dll").exists():
        raise ValueError("Unexpected second plugin")
    for path in stage.rglob("*.py"):
        compile(path.read_bytes(), str(path), "exec")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, required=True, help="Skyrim LE folder containing TESV.exe")
    parser.add_argument("--cache", type=Path, default=ROOT/".cache", help="Local verified downloads")
    parser.add_argument("--fetch", action="store_true", help="Download missing files from tools/sources.json")
    parser.add_argument("--silero", action="store_true", help="Add optional Silero model (also needs torch)")
    parser.add_argument("--private", action="store_true", help="Include optional RUPrivate for an existing compatible setup")
    args = parser.parse_args()
    game = args.game.resolve()
    data = game/"Data"
    if not (game/"TESV.exe").is_file() or not (data/"Skyrim.esm").is_file():
        parser.error("--game must be the Skyrim LE root")
    if args.private and not all((data/x).is_file() for x in (
            "SexLab.esm", "SkyUI.esp", "FNIS.esp", "Scripts/FNISVersionGenerated.pex")):
        parser.error("Optional integration needs SexLab LE, SkyUI and generated FNIS behaviors")
    cache = args.cache.resolve()
    if any(p.resolve().is_relative_to(game) for p in (DEST, cache)):
        parser.error("Keep the checkout, output and cache outside the game")
    if DEST.exists():
        parser.error("Move the previous out/Skyrim directory aside before rebuilding.")
    for name in ("SkyrimLEAIChat.dll", "RoomReference.exe"):
        if not (OUT/name).is_file():
            parser.error("Run python tools/build.py first")
    deps = {key: verified(cache, key, args.fetch) for key in SOURCES if args.silero or key != SILERO}
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEST.parent) as tmp:
        stage = Path(tmp)/"Skyrim"
        assemble(game, deps, stage, args.private)
        stage.rename(DEST)
    print("Prepared", DEST)
    print("Install Python dependencies and follow the setup guide. Skyrim is unchanged.")


if __name__ == "__main__":
    main()
