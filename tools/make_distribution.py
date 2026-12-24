"""Build the complete Windows x64 portable release from explicitly reviewed files."""

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import __version__
from launcher.updates import APP, REQUIRED, _native_version, version_key

SOURCE_ZIP = "licenses/sources/LARP-GHST-source.zip"
FPS_SOURCE_ZIP = "licenses/sources/LARP-FPS-GHST-source.zip"
ART = {
    "ui/assets/brand.png": "74e8f7ed92e11611d90c4cd390f76fdf8586e9256e49f3728e97c3b938478596",
    "ui/assets/launcher.ico": "1394bc2d13c711da22eacba191141cae4650b787634007034082986a799258a6",
    "ui/assets/club-coast.webp": "ffed0da9647197600c361c402cd650a657a060d8e13a84193809823a329eebdb",
    "ui/assets/vi-beach.jpg": "cb6ead2b6ba6f9b3041384f7b94db9133715decf6887130b18ca745d79526c6a",
    "ui/assets/vi-rooftop.jpg": "73be5d427997f180c120c1a98d4ead6a131a671a0c94c66ddfe912199b58429a",
    "ui/assets/vi-sunset.jpg": "613da4597a6c63da703fd3bc5c82a4ba606d4dc03739ed77fe0b7317d6adc4ab",
    "ui/assets/vi-dusk.jpg": "93b7d77f6e36d45b2c0f28cc502ce1113f7b44bb623819ffb0e416c4b9d60615",
    "ui/assets/vi-dock.jpg": "f90ef8611677397e9b989c28d41dfa8d542fcce577d339c0a3beab3bc78830cf",
    "ui/assets/vi-neon.jpg": "b8b5f7dcfc39af94a43495154d2a4aad27b72207443d2ee45e64ee6dd2a51018",
    "ui/assets/vi-bay.jpg": "f833d68e8916e9d423bbb512e519f3be2278a08dcbf0ab507d88f6f085b14d84",
    "ui/assets/vi-mural.jpg": "164bb35b2380fd155babccfe30010fb5b1fd782185d25c024c840c51157d4b8d",
    "ui/assets/support-wechat.png": "6e381be847d9ef4c9589db0ccd3d7873f4f7ba993a097cbab3bd1e358db4572f",
    "ui/assets/support-alipay.png": "5c261ead0c88fd55b8fedb75bbfaa3ff52df235f546702ecc6c600ecb55a28d2",
}
UI_FILES = {
    "ui/liquid-glass.js", "ui/liquid-glass.css",
    "ui/player-center.js", "ui/player-center.css", "ui/experience.js", "ui/glass.css", "ui/players.js", "ui/players.css", "ui/surface.js", "ui/surface.css",
    "ui/index.html", "ui/studio.js", "ui/studio.css", "ui/app.js", "ui/world-map.js", "ui/world-map.css", "ui/style.css", "ui/selects.js", "ui/keymap.js", "ui/keymap.css",
    "ui/input-tools.js", "ui/input-tools.css", "ui/performance.js", "ui/performance.css", "ui/lan.js", "ui/lan.css", "ui/club.css",
    "ui/cache-tools.js", "ui/tools.js", "ui/player-actions.js", "ui/release-notes.js", "ui/controls.css", "ui/workspace.css",
    "ui/assets/icons.css", "ui/assets/icons.woff2", "ui/assets/geist.woff2",
    "ui/assets/icons.LICENSE.txt", "ui/assets/geist.LICENSE.txt", "ui/assets/coast.LICENSE.txt",
    *ART,
}
STATIC_RUNTIME = {
    "BUILD.txt", "LICENSE.txt", "controls.default.ini", "bundled-mods/ghst-trainer.dll", "bundled-mods/vicetrack.dll",
    "mods/ghst-trainer.example.ini", "bin/larp.exe", "bin/D3D12/D3D12Core.dll",
    "bin/dlss/sl.dlss.dll",
    "bin/fsr/amd_fidelityfx_loader_dx12.dll", "bin/fsr/amd_fidelityfx_upscaler_dx12.dll",
    "bin/fsr/amd_fidelityfx_framegeneration_dx12.dll",
    "licenses/Direct3D-1.620.2.txt", "licenses/FidelityFX-third-party.md",
    "licenses/FidelityFX-v2.4.0.md", "licenses/LARP-Club.patch", "licenses/Optional-mods.md",
    "licenses/Streamline.txt", "licenses/GHST/GHST-v0.5.3-zh-CN.patch", "licenses/GHST/LICENSE",
    "licenses/GHST/NOTICE-zh.md", "licenses/GHST/NOTICE.md", "licenses/GHST/README-zh.txt",
    "licenses/GHST/THIRD_PARTY.md", "licenses/ViceTrack/CREDITS.md", "licenses/ViceTrack/LICENSE",
    "licenses/ViceTrack/ViceTrack-zh-CN.patch", "licenses/ViceTrack/FONT-LICENSE.txt",
}
NOTICES = {
    "QR-Code-generator-MIT.txt", "ViceHook-MIT.txt", "ViceHook-NOTICE.md", "ViceHook-NativeDB-CC-BY-4.0.txt", "MinHook-BSD.txt",
    "INDEX.txt", "terms.json", "Direct3D-1.620.2.txt", "Direct3D-1.620.2-CODE.txt", "FidelityFX-2.4.0.txt", "FidelityFX-third-party.md",
    "NVIDIA-DLSS.txt", "NVIDIA-Reflex.txt", "NVIDIA-NIS.txt", "Streamline.txt", "Streamline-third-party.md", "Microsoft-VC-Runtime.txt",
    "Microsoft-WebView2.txt", "Microsoft-WebView2-NOTICE.txt", "Python-LICENSE.txt", "PyInstaller-COPYING.txt", "LARP-GPL-3.0.txt",
    "GHST-GPL-3.0.txt", "GHST-NOTICE.md", "GHST-localization-NOTICE.md", "GHST-THIRD_PARTY.md",
    "Rust-crates.txt", "PyNaCl.txt", "libsodium.txt", "CFFI.txt", "Geist-OFL.txt", "Phosphor-MIT.txt", "Miami-Sunset-CC0.txt",
}
SHADER = re.compile(r"bin/shader-replace/(?:nvidia-od/)?(?:heap-2097152/)?[0-9a-f]{16}\.(compute|pixel|vertex|mesh|geometry|hull|domain|amplification)\.(dxil|interface|views)")
QUICK_START = """GTA 6 Club {version} · Windows x64

1. 将整个文件夹解压到你有写入权限的位置。请保留 GTA 6 Club.exe 旁边的子目录。
2. 双击 GTA 6 Club.exe，在首页选择你自己的游戏安装目录。
3. 在首页启动游戏。可以在设置里调整画质，在进度页备份或还原游戏进度。

系统依赖为 Windows x64、Microsoft Edge WebView2 Evergreen 和 Microsoft Visual C++ 2015–2022 x64。后两项可按启动器提示从 Microsoft 安装。
WebView2：https://developer.microsoft.com/microsoft-edge/webview2/
Visual C++：https://aka.ms/vs/17/release/vc_redist.x64.exe

首页可选择 LARP 或 Darner。NVIDIA 版 LARP 和中文 GHST 随启动器提供，AMD 版 LARP 和 Darner 可由启动器获取。图形增强可在画质页按需获取。第三方许可、署名和 GPL 组件对应源码在 licenses 目录内。
"""


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def checked_path(root, name):
    parts = PurePosixPath(name).parts
    if not parts or name != "/".join(parts) or name.startswith("/") or any(p in (".","..") or ":" in p or "\\" in p for p in parts):
        raise ValueError(f"Unexpected package path: {name}")
    path = root
    for part in parts:
        path /= part
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Linked package input: {name}")
    if not path.is_file():
        raise ValueError(f"Package input is not a regular file: {name}")
    return path


def selected_runtime(folder, static_files=None):
    static_files = STATIC_RUNTIME if static_files is None else static_files
    raw = json.loads(checked_path(folder, "manifest.json").read_bytes())
    if not isinstance(raw.get("files"), dict) or not static_files <= raw["files"].keys():
        raise ValueError("Packaged runtime is incomplete")
    records = {}
    inputs = {}
    for name, item in raw["files"].items():
        if name not in static_files and not SHADER.fullmatch(name):
            continue
        path = checked_path(folder, name)
        if path.stat().st_size != item.get("bytes") or file_hash(path) != item.get("sha256"):
            raise ValueError(f"Runtime has different content: {name}")
        records[name] = item
        inputs["runtime/Larp/"+name] = path
    if not any(n.endswith(".dxil") for n in records):
        raise ValueError("Compiled shaders are missing")
    meta = {k:raw[k] for k in ("coreVersion","trainerVersion","platform","coreCommit","trainerCommit")}
    meta["files"] = records
    return inputs, (json.dumps(meta, indent=2) + "\n").encode("utf8")


def public_sources(path, *, fps=False):
    with zipfile.ZipFile(path) as z:
        members = set(z.namelist())
        required = {"larp/Cargo.lock", "larp/Cargo.toml", "larp/LICENSE", "larp/apps/larp/src/main.rs",
                    "ghst/Cargo.toml", "ghst/Cargo.lock", "ghst/LICENSE",
                    "ghst/crates/leonida-menu/src/zh.tsv", "Build.ps1", "README.md"}
        if fps:
            required.update("larp/crates/larp-gpu/src/" + name for name in (
                "host.rs", "dlssfg.rs", "slfg.rs", "overlay/perf.rs", "overlay/painted.rs",
                "overlay/painted/paint.rs", "overlay/painted/small.rs"))
            if b"v1.3.1-club.1" not in z.read("Build.ps1") or b"output_counts" not in z.read("larp/crates/larp-gpu/src/host.rs"):
                raise ValueError("Missing LARP presentation counters in source archive")
        else:
            required.add("larp/crates/larp-hle/src/modules/gameinput/mouse/club.rs")
        if not required <= members or not any(n.startswith("vendor/") and n.endswith("/.cargo-checksum.json") for n in members):
            raise ValueError("Corresponding source is incomplete")
        # All resources in source/ are build inputs, never local target or test data.
        if any(PurePosixPath(n).is_absolute() or ".." in PurePosixPath(n).parts or n.startswith(("larp/target/","ghst/target/")) for n in members):
            raise ValueError("Unexpected directory in corresponding source archive")
        if z.testzip() is not None:
            raise ValueError("Source archive is damaged")


def verify_backend(path):
    # The packaging command runs in the same development environment as PyInstaller.
    # Inspect the signed-off public worker, not only the outer PE resource.
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(path))
    forbidden = [name for name in archive.toc if Path(name).name.lower().startswith(
        ("vcruntime140", "msvcp140", "ucrtbase", "api-ms-win-"))]
    pure = archive.open_embedded_archive("PYZ.pyz")
    leaked = set(pure.toc) & {"launcher.companion"}
    from tools.build_native import NATIVE_MODULES
    leaked.update(set(pure.toc) & set(NATIVE_MODULES))
    if "bridge" in archive.toc or any(not any(n.replace("\\", "/").startswith(module.replace(".", "/") + ".")
                                               and n.endswith(".pyd") for n in archive.toc) for module in NATIVE_MODULES):
        raise ValueError("Rebuild the desktop worker with the native Club controllers.")
    missing = {"launcher.darner", "launcher.engine_packages"} - set(pure.toc)
    if missing:
        raise ValueError("Rebuild the desktop worker with both game engines: " + ", ".join(sorted(missing)))
    if forbidden or leaked:
        raise ValueError(f"Rebuild the public worker with backend.spec. Unexpected embedded entries: {forbidden + sorted(leaked)}")


def verify_desktop_icon(program, icon):
    """All EXE sizes match the reviewed taskbar artwork, independently of the UI copy."""
    # pefile is a Windows build dependency of PyInstaller.
    import pefile
    import struct
    data = icon.read_bytes()
    count = struct.unpack_from("<H", data, 4)[0]
    wanted = set()
    for i in range(count):
        length, start = struct.unpack_from("<II", data, 6 + i * 16 + 8)
        wanted.add(fingerprint(data[start:start + length]))
    if len(wanted) < 3:
        raise ValueError("The public EXE icon is missing its size variants")
    pe = pefile.PE(str(program), fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        embedded = set()
        for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries:
            if entry.id == pefile.RESOURCE_TYPE["RT_ICON"]:
                for image in entry.directory.entries:
                    for language in image.directory.entries:
                        item = language.data.struct
                        embedded.add(fingerprint(pe.get_data(item.OffsetToData, item.Size)))
        if embedded != wanted:
            raise ValueError("The executable's icons differ from the approved public artwork")
    finally:
        pe.close()


def work_input_files(root):
    from launcher.work_input import BUNDLE_FOLDER, DIGESTS
    files = {}
    for name, sha in DIGESTS.items():
        member = BUNDLE_FOLDER + "/" + name
        path = checked_path(root, member)
        if file_hash(path) != sha:
            raise ValueError("Unexpected keyboard adapter digest: " + member)
        files[member] = path
    return files


def story_files(root):
    from launcher.updates import STORY_FILES
    result = {}
    for name, digest in STORY_FILES.items():
        file = checked_path(root, name)
        if file_hash(file) != digest:
            raise ValueError("Unexpected story extension file: " + name)
        result[name] = file
    return result


def preview_files(root):
    from launcher.ghst_previews import BUNDLE, RELEASE
    path = checked_path(root, BUNDLE)
    if path.stat().st_size != RELEASE["size"] or file_hash(path) != RELEASE["sha256"]:
        raise ValueError("The built-in GHST preview archive differs from the reviewed release.")
    return {BUNDLE: path}


def lan_files(root):
    from launcher.lan import PACKAGE
    member = PACKAGE.bundled_archive
    path = checked_path(root, member)
    if path.stat().st_size != PACKAGE.size or file_hash(path) != PACKAGE.sha256:
        raise ValueError("The built-in LAN component differs from the reviewed VI:MP release.")
    return {member: path}


def build(root, target, version=__version__):
    root = Path(root).resolve()
    target = Path(target).resolve()
    inputs = {n:checked_path(root,n) for n in REQUIRED | UI_FILES}
    inputs.update(work_input_files(root))
    inputs.update(lan_files(root))
    inputs.update(preview_files(root))
    inputs.update(story_files(root))
    for name, reference in ART.items():
        if file_hash(inputs[name]) != reference:
            raise ValueError(f"Artwork has not passed the public asset audit: {name}")
    if _native_version(inputs[APP]) != version_key(version)[:3]:
        raise ValueError("The built application's version does not match this release")
    verify_desktop_icon(inputs[APP], inputs["ui/assets/launcher.ico"])
    verify_backend(inputs["desktop/backend.exe"])
    runtime, manifest_bytes = selected_runtime(root/"runtime/Larp")
    inputs.update(runtime)
    inputs.update({"licenses/"+n:checked_path(root,"licenses/"+n) for n in NOTICES})
    inputs[SOURCE_ZIP] = checked_path(root,SOURCE_ZIP)
    public_sources(inputs[SOURCE_ZIP])
    terms = json.loads(inputs["licenses/terms.json"].read_bytes())
    for name, expected in terms["files"].items():
        if name not in NOTICES or file_hash(inputs["licenses/"+name]) != expected:
            raise ValueError(f"License digest mismatch: {name}")
    meta = json.loads(manifest_bytes)
    binaries = [runtime["runtime/Larp/bin/larp.exe"],runtime["runtime/Larp/bundled-mods/ghst-trainer.dll"]]
    for binary in binaries:
        content=binary.read_bytes().lower()
        checkout = str(root.resolve()).replace("/", "\\").encode("utf-8").lower()
        if re.search(rb"[a-z]:[\\/](?:users|code)[\\/]", content) or checkout in content:
            raise ValueError(f"Local build paths remain in {binary.name}")
    prefix = "GTA 6 Club/"
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False,suffix=".zip") as temp:
        pending=Path(temp.name)
    try:
        inventory = {n:file_hash(p) for n,p in sorted(inputs.items())}
        generated = {"runtime/Larp/manifest.json":manifest_bytes,
                     "开始使用.txt":QUICK_START.format(version="v"+version.lstrip("v")).replace("\n","\r\n").encode("utf-8-sig")}
        inventory.update({n:fingerprint(b) for n,b in generated.items()})
        release = {"product":"GTA 6 Club","version":version,"platform":"windows-x64",
                   "kernel":meta["coreVersion"],"trainer":meta["trainerVersion"],"files":inventory}
        with zipfile.ZipFile(pending,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for n,p in sorted(inputs.items()):
                if n.endswith(".zip"):
                    z.write(p, prefix+n, compress_type=zipfile.ZIP_STORED)
                else:
                    z.write(p, prefix+n)
            for n,b in generated.items():
                z.writestr(prefix+n,b)
            z.writestr(prefix+"distribution.json",(json.dumps(release,indent=2,ensure_ascii=False)+"\n").encode())
        with zipfile.ZipFile(pending) as archive:
            if set(archive.namelist()) != {prefix+n for n in inventory} | {prefix+"distribution.json"}:
                raise ValueError("Release contents changed during packaging")
            for n, expected in inventory.items():
                if fingerprint(archive.read(prefix+n)) != expected:
                    raise ValueError(f"Release verification failed: {n}")
        os.replace(pending,target)
        return target
    finally:
        pending.unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path)
    options=parser.parse_args()
    target=options.output or ROOT/"releases"/f"GTA6Club-v{__version__}-Windows-x64.zip"
    build(ROOT,target)
    print(f"{target} ({target.stat().st_size:,} bytes), SHA-256 {file_hash(target)}")


if __name__ == "__main__":
    main()

