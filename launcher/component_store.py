"""Player-selected, immutable versions of independently updatable components."""
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path, PureWindowsPath
import re
import stat

from .paths import atomic_bytes, read_json

NAMES = {"vodka": "VODKA", "larp": "LARP · NVIDIA", "larp-amd": "LARP · AMD", "darner": "Darner", "kelvaroq": "Kelvaroq",
         "ghst": "GHST 修改器",
         "worldsmith": "Worldsmith 修改器", "teneight": "TenEight 警察巡逻",
         "xess-cuda": "XeSS-CUDA 帧生成",
         "dlss": "NVIDIA DLSS", "streamline": "NVIDIA Streamline", "fsr": "AMD FidelityFX"}
# Old signed catalogs and interrupted installs can still contain these IDs.
RETIRED = {"darner", "kelvaroq", "teneight"}
AVAILABLE = NAMES.keys() - RETIRED
LOCALIZED = {"ghst"}
LARP = {"larp", "larp-amd"}
# Engine digests distinguish 0.6.3's CNB alias from a withdrawn local build.
_SHORT_ENGINES = {
    "v1.4.0-rc.1": {
        "larp": "e3a956e4aa90b1059eb6ba79c0af3ea16ab7e2195807a9386b4594464e4dc174",
        "larp-amd": "82357eacf2a2c56ca0da674718ee200ee2d2af29c8525cae67db0310588e87cb",
    },
    "v1.4.0-rc.3": {
        "larp": "92a8f0b975b0671c986a39bf8d83e73d037805780222c89b02f11021cfddd3e6",
        "larp-amd": "3c28536ff5516222eb36b5e394a182bdeb823c2c3cb7cf5a9c6cd738589d3307",
    },
    "v1.4.0-rc.2": {
        "larp": "37d4adb13e9627a1068aed18f49b8676e58ec50b3152228c308a92de8fa897d2",
        "larp-amd": "490f6707dbda926efc8c4bcf45c3c96ec4d68e4edc057d02ca96e2daa4550167",
    },
}
ENGINES = LARP | {"vodka", "darner", "kelvaroq"}
# Only these official binaries have a verified nv-profile interface.
# An installation receipt alone must never authorize an elevated command.
NV_PROFILE_ENGINES = frozenset(_SHORT_ENGINES[tag]["larp"] for tag in ("v1.4.0-rc.1", "v1.4.0-rc.2", "v1.4.0-rc.3"))
HEX = re.compile(r"[a-f0-9]{64}\Z")
VERSION = re.compile(r"[0-9a-zA-Z][0-9a-zA-Z.+_-]{0,63}\Z")
BASE = "base"
# Runtime inventories recognized when reusing an engine from an earlier Club build.
LEGACY_LARP = {
    "d6ae0728ae93b7da22a05d47153fb49f50c000d8f3a0dd04ada5e1b613b87685",  # 0.4.0
    "abeb55ffdb1d3f9e2d67bbd704d80534513adb2ea9c7412342f884c5a35eed83",  # 0.5.0
    "e4d26470f30d42056e52e4d51b3c3626bc7e4460c84d9134783c60bddbc9c6e9",  # 0.5.1
    "610dc201ff5914e8287df1c5426a5890a348e0dff8bb48f7819a7a7e8350f4bf",  # 0.5.2
    "14bc54e501d78bd41b14f4d92cae094561f3fc824c542efe6e43dd343c86cbc6",  # 0.5.5 and earlier 0.5.6 builds
}


def safe_path(name):
    parts = name.split("/")
    return len(name) < 230 and all(part and part not in (".", "..") and not part.endswith((" ", "."))
        and not PureWindowsPath(part).is_reserved() and not re.search(r'[\\:<>"|?*\x00-\x1f]', part) for part in parts)


def ordinary(path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return not getattr(info, "st_file_attributes", 0) & 0x400 and (
        stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))


def safe_location(path):
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("组件位置包含目录联接或符号链接。")
    return path


def base_dir(paths):
    override = read_json(paths.local / "component-disk.json", {})
    if override.get("folder"):
        root = Path(override["folder"])
        if not root.is_absolute() or not re.fullmatch(r"GTA6Club-Components-[a-f0-9]{12}",root.name):
            raise ValueError("组件目录记录无效。")
        return safe_location(root / "versions")
    return paths.local / "components" / "versions"


def choices(paths):
    return read_json(base_dir(paths) / "selection.json", {})


def save_choices(paths, value):
    atomic_bytes(safe_location(base_dir(paths) / "selection.json"), json.dumps(value, ensure_ascii=False).encode("utf8"))


def hash_file(path):
    info = path.stat()
    return _cached_hash(path, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)


@lru_cache(maxsize=6000)
def _cached_hash(path, size, modified, changed, inode):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def matches(path, record):
    return ordinary(path) and path.stat().st_size == record["bytes"] and hash_file(path) == record["sha256"]


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf8")


def entry(paths, ident, token, verify=False):
    # Old ViceTrack receipts still identify DLLs that Club installed in player directories.
    if (ident not in NAMES and ident not in ("vicetrack", "mandy-lucia")) or not isinstance(token, str) or not HEX.fullmatch(token):
        raise ValueError("组件版本记录无效。")
    root = safe_location(base_dir(paths) / ident / token)
    data = read_json(root / "manifest.json", {})
    if hashlib.sha256(canonical(data)).hexdigest() != token or data.get("id") != ident:
        raise ValueError("组件版本清单校验失败，请在组件更新页还原。")
    if verify:
        for name, record in data["files"].items():
            if not safe_path(name) or not matches(safe_location(root / name), record):
                raise ValueError("组件文件校验失败：" + name)
    if (ident in LARP and data.get("version") in _SHORT_ENGINES
            and data["files"].get("bin/larp.exe", {}).get("sha256") == _SHORT_ENGINES[data["version"]][ident]):
        short = data["version"].replace(".0-rc.", "-rc.")
        data = dict(data, version=short, coreVersion=short)
    return dict(data, root=root, token=token)


def active(paths, ident):
    row = choices(paths).get("items", {}).get(ident, {})
    token = row.get("active", BASE)
    return None if token == BASE else entry(paths, ident, token)


def known_hashes(paths, ident, name):
    result = set()
    row = choices(paths).get("items", {}).get(ident, {})
    for token in row.get("history", []):
        if token != BASE:
            try:
                record = entry(paths, ident, token)["files"].get(name)
                if record:
                    result.add(record["sha256"])
            except (OSError, ValueError):
                continue
    return result


def on_demand(paths):
    return (paths.bundle / "component-defaults.json").is_file()


@lru_cache(maxsize=12)
def _bundles(folder, stamp):
    pattern = re.compile(r"\d+\.\d+\.\d+-[0-9a-f]{16}(?:-[0-9a-f]{32})?", re.ASCII)
    return tuple(sorted((p for p in folder.iterdir() if pattern.fullmatch(p.name) and ordinary(p, True)),
                        key=lambda p:(tuple(map(int, p.name.split("-")[0].split("."))), p.stat().st_mtime_ns), reverse=True))


def previous_bundles(paths):
    folder = paths.local / "app"
    if on_demand(paths) and ordinary(folder, True):
        return (p for p in _bundles(folder, folder.stat().st_mtime_ns) if p != paths.bundle)
    return ()


def previous_asset(paths, relative, record):
    target = paths.bundle / relative
    if not on_demand(paths) or matches(safe_location(target), record):
        return target
    for base in previous_bundles(paths):
        candidate = base / relative
        if ordinary(candidate) and matches(safe_location(candidate), record):
            return candidate
    return target


def trainer_root(paths):
    current = paths.bundle / "runtime/Larp"
    return current if ordinary(current / "bundled-mods/ghst-trainer.dll") else compatible_larp(paths)


def compatible_larp(paths):
    root = paths.bundle / "runtime/Larp"
    if not on_demand(paths):
        return root
    manifest = root / "manifest.json"
    if not ordinary(manifest):
        return root
    trusted = LEGACY_LARP | {hash_file(manifest)}
    for base in previous_bundles(paths):
        original = base / "runtime/Larp"
        candidate = original / "manifest.json"
        if ordinary(original/"bin/larp.exe") and ordinary(candidate) and hash_file(safe_location(candidate)) in trusted:
            files = read_json(candidate, {}).get("files", {})
            if all(n in files and matches(safe_location(original / n), files[n])
                   for n in ("bin/larp.exe", "bin/D3D12/D3D12Core.dll")):
                return original
    return root
