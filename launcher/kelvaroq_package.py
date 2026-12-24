"""Read Kelvaroq release files without executing their setup program."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
from zipfile import BadZipFile, ZipFile

from . import component_store as store
from .component_payloads import _copy, _native, safe_members
from .component_sources import key
from .single_format import _certificate_offset

NOTES = "RELEASE_NOTES.md"
BUILD = "native/build.json"
ENGINE = "native/kelvaroq-engine.exe"
WATCH = "native/kelvaroq-watch.exe"
REQUIRED = (ENGINE, WATCH, "native/D3D12/D3D12Core.dll", "native/SDL3.dll")
# test.37 records pre-signing digests. Club stores the exact distributed bytes separately.
_ORIGINAL_37 = {
    ENGINE: "9c5ce50d6f297d03c5127a0f0bb1432d58e267ddc2a7dd4abfacc2cc9821ba8b",
    WATCH: "2b753bc4c4b800119a47f493dee4043571a2699b556d1b6d45acf5bbcb0da497",
}
_OPTIONAL = ("LICENSE.txt", "THIRD_PARTY.md", "native/streamline/nvngx_dlss.dll",
             "native/streamline/nvngx_dlssg.dll", "native/streamline/nvngx_dlss.license.txt",
             "native/streamline/reflex.license.txt")
LOCALIZED_37 = "d695d15dcdafdb280789e7e6c8cf2d9c77a2fd00f4241102732daed50cea4d84"
_LOCALIZED_ENGINE = "636e805323d621a66d2c1743ac62e8f6c01f2a188f2bf002aec9a16f7caa9153"
_RESOURCES_37 = "1ec55ca6061c26abb1ee0227616d087c36dc19c59ccb32223893656e9a86932e"
MISSING_ENGINE = "已保留 test.37 的配套文件。请补齐同版原始 kelvaroq-engine.exe，或直接导入新版完整原包。"
_MODIFIED = "这份 Kelvaroq 的内核或监控程序与原始清单不符。请选择原版安装目录里的 Kelvaroq.exe，或完整的原版压缩包。"


def _matches_build(path, digest):
    if store.hash_file(path) == digest:
        return True
    if path.suffix.lower() != ".exe":
        return False
    # The build inventory precedes Authenticode. Compare the same image bytes
    # while keeping the original signed file intact for Windows and Club.
    with path.open("rb") as stream:
        signed_at = _certificate_offset(stream, path.stat().st_size)
        if not signed_at:
            return False
        stream.seek(60)
        optional = struct.unpack("<I", stream.read(4))[0] + 24
        stream.seek(optional)
        if stream.read(2) != b"\x0b\x02" or optional + 152 > signed_at:
            return False
        stream.seek(0)
        h = hashlib.sha256()
        for offset, count in ((optional + 64, 4), (optional + 144, 8), (signed_at, 0)):
            while stream.tell() < offset:
                chunk = stream.read(min(offset - stream.tell(), 1 << 20))
                if not chunk:
                    return False
                h.update(chunk)
            h.update(bytes(count))
            stream.seek(count, 1)
        return h.hexdigest() == digest


def _verify_publishers(stage, version):
    # New builds carry their own inventory. Check publisher identities as well
    # for the native executables and for NVIDIA libraries outside that inventory.
    expected = {}
    for name in (ENGINE, WATCH):
        file = stage / name
        if store.ordinary(file) and (version != "v0.3.1-test.37" or store.hash_file(file) != _ORIGINAL_37[name]):
            expected[str(file)] = "STELLARR STUDIO"
    for file in (stage / "native/streamline").glob("nvngx_*.dll"):
        expected[str(file)] = "NVIDIA Corporation"
    if not expected:
        return
    ps = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = """
$ErrorActionPreference = 'Stop'
Import-Module -Name (Join-Path $PSHOME 'Modules/Microsoft.PowerShell.Security/Microsoft.PowerShell.Security.psd1')
$files = ConvertFrom-Json -InputObject $env:CLUB_KELVAROQ_SIGNERS
foreach ($file in $files.PSObject.Properties) {
    $signature = Get-AuthenticodeSignature -LiteralPath $file.Name
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne $file.Value) { exit 1 }
}
"""
    try:
        result = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", script],
                                env=dict(os.environ, PSMODULEPATH=str(ps.parent / "Modules"),
                                         CLUB_KELVAROQ_SIGNERS=json.dumps(expected)),
                                capture_output=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Windows 暂时无法验证 Kelvaroq 发行签名，请重试。") from exc
    if result.returncode:
        raise ValueError("Kelvaroq 或配套图形库的发行签名校验失败，请选择完整原包。")


def _version(raw):
    line = raw.decode("utf-8-sig").split("\n", 1)[0].strip()
    found = re.fullmatch(r"#+\s+Kelvaroq\s+v?([0-9][\w.+-]{0,60})", line, re.I)
    if not found or key("kelvaroq", "v" + found[1]) is None:
        raise ValueError("无法从 Kelvaroq 发行说明中识别版本。")
    return "v" + found[1]


def package_version(path):
    try:
        with ZipFile(path) as archive:
            info = archive.getinfo(NOTES)
            if info.file_size <= 1 << 20:
                return _version(archive.read(info))
    except (KeyError, BadZipFile) as exc:
        raise ValueError("请选择已安装的 Kelvaroq.exe 或包含 native 和发行说明的完整压缩包。") from exc
    raise ValueError("Kelvaroq 发行说明过大。")


def resources(paths):
    return store.safe_location(paths.local / "components/kelvaroq/test.37-resources")


def _verify_resources(root):
    files = {p.relative_to(root).as_posix(): store.hash_file(store.safe_location(p))
             for p in root.rglob("*") if store.ordinary(p)}
    if hashlib.sha256(store.canonical(files)).hexdigest() != _RESOURCES_37:
        raise ValueError("test.37 配套文件发生变化，请重新导入完整原包。")


def save_resources(paths, archive_path, stage):
    root = resources(paths)
    if root.exists():
        _verify_resources(root)
        return
    stage.mkdir()
    with ZipFile(archive_path) as archive:
        extract_runtime(archive, dict(safe_members(archive)), {"version": "v0.3.1-test.37"},
                        stage, resources_only=True)
    _verify_resources(stage)
    root.parent.mkdir(parents=True, exist_ok=True)
    stage.rename(root)


def can_complete(paths):
    return (resources(paths) / BUILD).is_file()


def discard_completed_resources(paths):
    root = resources(paths)
    if root.exists():
        _verify_resources(root)
        shutil.rmtree(root)


def directory_record(root):
    root = store.safe_location(root)
    notes = store.safe_location(root / NOTES)
    manifest = store.safe_location(root / BUILD)
    if (not root.is_absolute() or not store.ordinary(notes) or notes.stat().st_size > 1 << 20
            or not store.ordinary(manifest) or manifest.stat().st_size > 1 << 20
            or not all(store.ordinary(root / name) for name in REQUIRED)):
        raise ValueError("该目录缺少 Kelvaroq 原版程序、发行说明或文件清单。")
    if store.hash_file(store.safe_location(root / ENGINE)) == _LOCALIZED_ENGINE:
        raise ValueError(_MODIFIED)
    return dict(id="kelvaroq", version=_version(notes.read_bytes()), origin="installed",
                channel="local", revision=0, asset="Kelvaroq.exe", directory=str(root),
                sha256=store.hash_file(manifest), size=0)


def installed_releases(paths):
    saved = store.choices(paths).get("items", {}).get("kelvaroq", {}).get("installRoot")
    roots = [Path(saved)] if isinstance(saved, str) else []
    for env, suffix in (("LOCALAPPDATA", "Programs/Kelvaroq"), ("ProgramFiles", "Kelvaroq")):
        if os.getenv(env):
            roots.append(Path(os.environ[env]) / suffix)
    for root in dict.fromkeys(roots):
        try:
            if (root / BUILD).is_file():
                yield directory_record(root)
        except (OSError, ValueError):
            continue


def _runtime_files(build, version):
    table = build.get("sha256") if isinstance(build, dict) else None
    if not isinstance(table, dict) or len(table) > 5000:
        raise ValueError("Kelvaroq 的内核清单无效。")
    files = {}
    seen = set()
    for name, digest in table.items():
        relative = "native/" + name
        if (not store.safe_path(relative) or relative.casefold() in seen or relative.casefold() == BUILD
                or not isinstance(digest, str) or not store.HEX.fullmatch(digest)):
            raise ValueError("Kelvaroq 的文件路径或校验值无效。")
        seen.add(relative.casefold())
        if not name.startswith("benchmark/"):
            files[relative] = digest
    if not all(n in files for n in REQUIRED) or not any(n.startswith("native/shader-replace/") for n in files):
        raise ValueError("Kelvaroq 清单缺少必要的内核文件或着色器。")
    if files[ENGINE] == _LOCALIZED_ENGINE or (
            version == "v0.3.1-test.37" and any(files[n] != h for n, h in _ORIGINAL_37.items())):
        raise ValueError(_MODIFIED)
    return files


def extract_runtime(source, members, record, stage, *, resources_only=False, replacement=None):
    """Copy only the engine, its packaged graphics libraries and licenses."""
    folder = isinstance(source, Path)
    if replacement:
        _verify_resources(source)
    total = 0

    def copy(name, optional=False):
        nonlocal total
        target = stage / name
        if folder:
            item = store.safe_location(replacement if replacement and name == ENGINE else source / name)
            if optional and not item.exists():
                return
            if not store.ordinary(item):
                raise ValueError("Kelvaroq 缺少文件 " + name)
            size = item.stat().st_size
        else:
            item = members.get(name)
            if not item:
                if optional:
                    return
                raise ValueError("Kelvaroq 压缩包缺少 " + name)
            size = item.file_size
        total += size
        if size > (1 << 20 if name in (NOTES, BUILD) else 256 << 20) or total > 900 << 20:
            raise ValueError("Kelvaroq 发行文件超过大小限制。")
        if folder:
            target.parent.mkdir(parents=True, exist_ok=True)
            with item.open("rb") as src, target.open("xb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
        else:
            _copy(source, item, target)

    copy(NOTES)
    copy(BUILD)
    version = _version((stage / NOTES).read_bytes())
    if version != record["version"] or folder and not replacement and store.hash_file(stage / BUILD) != record["sha256"]:
        raise ValueError("Kelvaroq 发行版本已变化，请重新选择。")
    files = _runtime_files(json.loads((stage / BUILD).read_bytes()), version)
    for name in dict.fromkeys((*REQUIRED, *files)):
        if resources_only and name == ENGINE:
            continue
        copy(name)
        if not _matches_build(stage / name, files[name]):
            if name in (ENGINE, WATCH):
                raise ValueError(_MODIFIED)
            raise ValueError("Kelvaroq 文件校验失败 " + name)
        if name in REQUIRED:
            _native(stage / name, name.endswith(".dll"))
    for name in _OPTIONAL:
        if name not in files:
            copy(name, optional=True)
    if folder:
        licenses = store.safe_location(source / "licenses")
        documents = ("licenses/" + item.name for item in licenses.glob("*") if store.ordinary(item))
    else:
        documents = (name for name in members if name.startswith("licenses/") and name.count("/") == 1)
    for name in documents:
        if name.lower().endswith((".txt", ".md", ".html")):
            copy(name)
    if folder and not replacement and directory_record(source) != record:
        raise ValueError("Kelvaroq 正在更新，请等更新完成后重新导入。")
    _verify_publishers(stage, version)
    return {"coreVersion": version}
