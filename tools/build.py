"""Build the two Windows programs from an x86 Visual Studio developer shell."""
from pathlib import Path
import shutil
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build"
SRC = ROOT / "native"
LE = SRC / "native_le"


def check_pe(path):
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 60)[0]
    if data[:2] != b"MZ" or data[pe:pe+6] != b"PE\x00\x00L\x01":
        raise RuntimeError(f"{path.name} requires x86 MSVC")


def main():
    if not shutil.which("cl.exe") or not shutil.which("link.exe"):
        raise SystemExit("Open the x86 Native Tools Command Prompt for VS 2022.")
    OUT.mkdir(exist_ok=True)
    sources = [SRC/"plugin_main.cpp", SRC/"game_state.cpp"]
    sources += [LE/(n+".cpp") for n in (
        "controller", "presentation", "json_lite", "npc_voice", "world_events", "ipc_client"
    )]
    common = ["/nologo", "/O2", "/MT", "/std:c++20", "/utf-8", "/DWIN32"]
    dll = OUT / "SkyrimLEAIChat.dll"
    helper = OUT / "RoomReference.exe"

    def run(*cmd):
        subprocess.run(cmd, cwd=OUT, check=True)

    run("cl.exe", *common, "/c", "/MP3", "/EHa", "/W4", "/D_CRT_SECURE_NO_WARNINGS",
        "/DSENTAI_SCENE_HOLD", "/I"+str(LE), "/I"+str(SRC), *sources)
    run("link.exe", "/nologo", "/DLL", "/MACHINE:X86", "/NODEFAULTLIB:OLDNAMES.lib",
        "/OUT:"+str(dll), *[p.stem+".obj" for p in sources],
        "ws2_32.lib", "winmm.lib", "user32.lib")
    run("cl.exe", *common, "/EHsc", "/D_WIN32_WINNT=0x0A00", SRC/"reference.cpp",
        "/Fe:"+str(helper), "/link", "/NODEFAULTLIB:OLDNAMES.lib",
        "ole32.lib", "mmdevapi.lib", "uuid.lib")
    check_pe(dll)
    check_pe(helper)
    exports = subprocess.check_output(["link.exe", "/dump", "/exports", dll])
    if not all(name in exports for name in (b"SKSEPlugin_Load", b"SKSEPlugin_Query")):
        raise RuntimeError("Missing SKSE exports")
    print("OK: SkyrimLEAIChat.dll + RoomReference.exe (x86)")


if __name__ == "__main__":
    main()
