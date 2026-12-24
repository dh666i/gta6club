"""Collect only the upstream VI:MP sources, translated client, and build inputs."""
from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


INSTALL = r"""VI:MP 0.2.8 · Club 简体中文适配 r1
VI:MP contributors, GPL-3.0. See VI-MP/LICENSE and VI-MP/THIRD_PARTY.md.
Upstream https://github.com/VI-MP/VI-MP/tree/3234fe6c1500d02143409774cb9ea2f7e01a7034
ViceHook SDK https://github.com/ACDevkit/vicehook/tree/a204bbbc2bf056a11dd3f5813e0d8736288297d9

2026-12-14 Club changes in VI-MP/client
Chinese text, Chinese font selection and UI preview in settings.h, ui_kit.h,
ui.h, voice_ui.h and ui_preview.cpp. No game or launcher files are required.

Build the translated client and its UI preview in a Visual Studio 2022 x64
developer command prompt with CMake and Ninja available. Start in this folder.

tar -xzf opus-1.5.2.tar.gz
lib /machine:x64 /def:ViceHook\build\ViceHook.def /out:ViceHook\build\ViceHook.lib
cmake -S VI-MP/client -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DVICEHOOK_DIR="%CD%\ViceHook" -DOPUS_DIR="%CD%\opus-1.5.2"
cmake --build build --target vimp ui_preview

The client is build\vimp.asi. The unmodified server is from the v0.2.8
release. See VI-MP/README.md and VI-MP/tools/package-release.ps1 for server
build and distribution instructions. Update the vimp.asi SHA-256 in
client.sha256 after rebuilding. Microsoft YaHei UI is a Windows system font.
"""

DEPS = {
    "opus-1.5.2.tar.gz": "65c1d2f78b9f2fb20082c38cbe47c951ad5839345876e46941612ee87f9a7ce1",
    "vimp-sdk/build/ViceHook.def": "2d59fc26bbb87cb3dcb38625552bab0c3b24f4fe44b39dd6d5798fccfa0a7d9c",
    "vimp-sdk/sdk/inc/main.h": "6132c3a61ae5387dfd193bbe049d8a060cd4bc5128d6d2cfb6f2bf21922f1d05",
    "vimp-sdk/sdk/inc/nativecaller.h": "e58040f98946d93a1909ef73e5805b2b33178f2a2e721e7b3b38e311a0c7bfb0",
    "vimp-sdk/sdk/inc/natives.h": "75647ba7e6633c78c773dd7e614bdc5a8bd4e5903a8f1bc55cde946d156cc1d0",
    "vimp-sdk/sdk/inc/types.h": "14e437491598f71cf956cbc17276ff65c70fb1c41847fb15fcf477770fe1d359",
}


def verified(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(path.name)
    return data


def build(work, target):
    files = {"BUILD.txt": INSTALL.encode("utf8")}
    original = work / "vimp-upstream.zip"
    verified(original, "d045f5fc978f28e7178862e2b4671c1f585ef024d42ad71e2ea78afd79480542")
    with ZipFile(original) as archive:
        for member in archive.namelist():
            if member.endswith('/'):
                continue
            rel = member.split('/', 1)[1]
            data = archive.read(member)
            if rel in {"client/"+n for n in ("settings.h", "ui_kit.h", "ui.h", "voice_ui.h", "ui_preview.cpp")}:
                data = (work/"vimp-src"/rel).read_bytes()
            files["VI-MP/"+rel] = data
    if "联机设置".encode() not in files["VI-MP/client/ui_kit.h"]:
        raise ValueError("先构建中文客户端")
    for rel, digest in DEPS.items():
        files[rel.replace("vimp-sdk/", "ViceHook/")] = verified(work/rel, digest)
    with ZipFile(target.parent/"windows-x64.zip") as archive:
        for name in ("LICENSE-ViceHook.txt", "NOTICE-ViceHook.md"):
            files["ViceHook/"+name] = archive.read(next(n for n in archive.namelist() if n.endswith("/licenses/"+name)))
    with ZipFile(target, "w") as dest:
        for name, data in sorted(files.items()):
            dest.writestr(ZipInfo(name), data, ZIP_DEFLATED, 9)
    print(len(files), target.stat().st_size, sha256(target.read_bytes()).hexdigest())


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
