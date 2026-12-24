"""Find reusable local render caches without touching either library.

Immutable artifacts can fill missing files. Native shader and pipeline journals
share content-addressed references; existing journals may need a per-record
merge. Build- and path-specific completion flags never stand in for cache hits.
"""
import ctypes
from ctypes import wintypes
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
from uuid import UUID

from . import gpu
from .engine_packages import PACKAGES
from .health import TITLE, TITLE_SHA256, TITLE_SIZE, identity
from .migration import _absolute
from .paths import read_json


# Both digests were computed over the same retail 1.0.2.1 executable verified
# by health.integrity. Previous Darner launchers write BLAKE3 into .book-meta.
_TITLE_BLAKE3 = "b99f876b74d4a77f03af5f878223b27bd647b5c35a79d5decd9f716504239e93"
# Emitted as translator.txt by this exact Darner release's 'shaders' command.
_DARNER_TRANSLATORS = {
    "v2026.12.08.01": "d1b91c779da98303bbdc19439fa12a8d4c24f38234fdad7455508b5f71ca885a 4",
}
_HEX = re.compile(r"[0-9a-f]+\Z")
_VERSION = re.compile(r"v?(\d+\.\d+(?:\.\d+)?)(?:-amd)?(?P<prerelease>-(?:rc|beta|alpha)\.\d+)?", re.I)
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _adapter_hash(data):
    """BLAKE3, one chunk. DXGI's 128 UTF-16 path units plus PCI IDs fit in 272 bytes."""
    if not 0 < len(data) <= 1024:
        raise ValueError("适配器标识长度无效。")
    iv = (0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
          0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19)
    perm = (2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8)
    mask = 0xffffffff
    def rotate(v, n):
        return (v >> n | v << (32 - n)) & mask
    def mix(a, b, c, d, x, y):
        s[a] = (s[a] + s[b] + x) & mask
        s[d] = rotate(s[d] ^ s[a], 16)
        s[c] = (s[c] + s[d]) & mask
        s[b] = rotate(s[b] ^ s[c], 12)
        s[a] = (s[a] + s[b] + y) & mask
        s[d] = rotate(s[d] ^ s[a], 8)
        s[c] = (s[c] + s[d]) & mask
        s[b] = rotate(s[b] ^ s[c], 7)
    cv = list(iv)
    for off in range(0, len(data), 64):
        block = data[off:off + 64]
        words = struct.unpack("<16I", block.ljust(64, b"\0"))
        flags = (1 if off == 0 else 0) | (10 if off + 64 >= len(data) else 0)
        s = cv + list(iv[:4]) + [0, 0, len(block), flags]
        for _ in range(7):
            columns = ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15))
            diagonals = ((0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14))
            for index, positions in enumerate(columns + diagonals):
                mix(*positions, words[2 * index], words[2 * index + 1])
            words = [words[i] for i in perm]
        cv = [s[i] ^ s[i+8] for i in range(8)]
    return struct.pack("<8I", *cv).hex()


@lru_cache(maxsize=1)
def _adapter_scopes():
    """The LARP and Darner cache folder names for Windows' preferred actual card."""
    if os.name != "nt":
        return None
    class AdapterName(ctypes.Structure):
        _fields_ = [("type", wintypes.UINT), ("size", wintypes.UINT), ("low", wintypes.DWORD),
                    ("high", wintypes.LONG), ("id", wintypes.UINT), ("path", wintypes.WCHAR * 128)]
    idxgi_device = gpu._GUID.from_buffer_copy(UUID("54ec77fa-1377-44e6-8c32-88fd5f44c84c").bytes_le)
    try:
        get_name = ctypes.WinDLL("user32").DisplayConfigGetDeviceInfo
        get_name.argtypes = [ctypes.POINTER(AdapterName)]
        get_name.restype = wintypes.LONG
        for adapter, desc in gpu._adapters():
            if desc.VendorId not in (0x1002, 0x10de) or desc.Flags & 1 or not desc.DeviceId:
                continue
            # DISPLAYCONFIG_DEVICE_INFO_GET_ADAPTER_NAME = 4. LARP's identity
            # falls back to the same "desc:" prefix on a display-less adapter.
            packet = AdapterName(4, ctypes.sizeof(AdapterName), desc.LuidLow, desc.LuidHigh, 0)
            name = packet.path if get_name(ctypes.byref(packet)) == 0 else ""
            name = name or ("desc:" + desc.Description)
            name = "".join(ch.lower() if ch.isascii() else ch for ch in name)
            pci = (desc.VendorId, desc.DeviceId, desc.SubSysId, desc.Revision)
            scope = "hardware-%04x-%04x-%08x-%02x" % pci
            driver = ctypes.c_int64()
            check = gpu._method(adapter, 9, wintypes.LONG, ctypes.POINTER(gpu._GUID), ctypes.POINTER(ctypes.c_int64))
            if check(adapter, ctypes.byref(idxgi_device), ctypes.byref(driver)) < 0 or not driver.value:
                return scope, None
            digest = _adapter_hash(struct.pack("<4I", *pci) + name.encode("utf-16-le"))
            return scope, "blobs-windows-v1-%s-%016x-plain" % (digest, driver.value & 0xffffffffffffffff)
    except (AttributeError, OSError, ValueError):
        return None
    return None


def _regular(path):
    try:
        s = path.lstat()
        return s.st_size if stat.S_ISREG(s.st_mode) and not getattr(s, "st_file_attributes", 0) & 0x400 else None
    except (FileNotFoundError, NotADirectoryError):
        return None


def _directory(path):
    try:
        s = path.lstat()
        return stat.S_ISDIR(s.st_mode) and not getattr(s, "st_file_attributes", 0) & 0x400
    except (FileNotFoundError, NotADirectoryError):
        return False


def _head(path, n):
    with path.open("rb") as f:
        return f.read(n)


def _text(path, limit):
    size = _regular(path)
    return _head(path, limit).decode("utf-8-sig", "replace").strip() if size and size <= limit else ""


@lru_cache(maxsize=12)
def _sha(path, size, stamp, number):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _digest(path):
    s = path.stat()
    return _sha(path, s.st_size, s.st_mtime_ns, s.st_ino)


def _game_matches(row, game, pipeline):
    given = row.get("gameDirectory")
    if not game or not _regular(game / TITLE):
        return False
    facts = identity(game)
    if facts.get("titleId") != "7952987a" or not facts.get("exe"):
        return False
    title = game / TITLE
    same_game = False
    if given:
        other = _absolute(given) / TITLE
        same_game = (_regular(other) == _regular(title)
                     and (other.samefile(title) or _digest(other) == _digest(title)))
        if not same_game:
            return False
    if row["engine"] != "darner":
        return same_game
    meta = pipeline / ".book-meta.json"
    if not os.path.lexists(meta):
        return same_game
    if not _regular(meta) or _regular(meta) > 65536:
        return False
    try:
        digest = read_json(meta, {}).get("game_exe_blake3")
    except ValueError:
        return False
    if not digest:
        return same_game
    # A current config may already point at another build. The catalog's
    # recorded digest, when present, takes precedence for this supported title.
    if digest == _TITLE_BLAKE3:
        return _regular(title) == TITLE_SIZE and _digest(title) == TITLE_SHA256
    # The custom digest does not identify the verified game build above.
    return False


def _same_catalog(pipeline, other, engine):
    """Both journals matching a known old installation associate a loose copy with that game."""
    names = ("created-shaders.bin", "created-pipelines.bin") if engine == "larp" else ("known-shaders.bin", "known-pipelines.bin")
    try:
        _absolute(other)
        return all(_regular(pipeline / n) and _regular(pipeline / n) == _regular(other / n)
                   and _digest(pipeline / n) == _digest(other / n) for n in names)
    except (OSError, ValueError):
        return False


def _copied_sources(paths, game, directory, previous):
    """Recognize common copied layouts by their native journals. No broad drive search."""
    rows = []
    seen = set()
    base = _absolute(directory) if directory else paths.cache_base
    if directory and not _directory(base):
        raise ValueError("请选择存放旧缓存的文件夹。")
    scopes = _adapter_scopes()
    for engine in ("larp", "darner"):
        variant = paths.selected_larp_variant if engine == "larp" else None
        target = paths.cache_for_engine(engine, variant)
        roots = [base] if directory else [base, target]
        names = ("larp", "larp-amd") if engine == "larp" else ("darner", "victory")
        candidates = []
        for root in roots:
            if root.name.lower() == "pipelines":
                candidates.append((root.parent, root))
            candidates.extend((p, p / "pipelines") for p in (root, root / "cache"))
            for name in names:
                for p in (root / name, root / "cache" / name, root / name / "cache"):
                    candidates.append((p, p / "pipelines"))
            # Some players copied only the four contents of "pipelines" to a cache root.
            candidates.append((root, root))
        for old, pipeline in candidates:
            key = engine, pipeline
            if key in seen or not _directory(pipeline):
                continue
            seen.add(key)
            try:
                _absolute(pipeline)
            except (ValueError, OSError):
                continue
            # Preserve the more specific version and game identity from a discovered
            # launcher when an explicitly selected folder points at the very same data.
            if any(r.get("engine") == engine and
                   (Path(r["customPipeline"]) if r.get("customPipeline") else Path(r["cacheRoot"])/"pipelines") == pipeline
                   for r in previous if r.get("cacheRoot")):
                continue
            if not directory and old == target and pipeline == target / "pipelines":
                continue
            try:
                if not _recipe_pair(pipeline, engine):
                    continue
            except (ValueError, OSError):
                continue
            # A native title book contains no executable identity in the LARP format.
            # Match the journal pair to an identified install, or require the player
            # to select this directory for their current game.
            match = next((r for r in previous if r.get("engine") == engine and r.get("cacheRoot")
                          and _same_catalog(pipeline, Path(r.get("customPipeline") or Path(r["cacheRoot"]) / "pipelines"), engine)), None)
            identified_variant = "unknown"
            if engine == "larp" and scopes and scopes[1] and _directory(pipeline / scopes[1]):
                identified_variant = paths.selected_larp_variant
            rows.append({"engine": engine, "origin": "manual" if directory else "copied",
                         "cacheRoot": str(old), "customPipeline": str(pipeline),
                         "gameDirectory": match.get("gameDirectory") if match else str(game) if directory and game else None,
                         "variant": match.get("variant", identified_variant) if match else identified_variant,
                         "version": match.get("version") if match else None,
                         "metadata": match.get("metadata", {}) if match else {}})
    return rows


def _recipe_pair(pipeline, engine):
    if engine == "larp":
        pair = [pipeline / n for n in ("created-shaders.bin", "created-pipelines.bin")]
    else:
        pair = [pipeline / n for n in ("known-shaders.bin", "known-pipelines.bin")]
    size_s, size_p = (_regular(p) for p in pair)
    if not size_s or not size_p:
        return []
    shader, pso = _head(pair[0], 48), _head(pair[1], 1024)
    if engine == "larp":
        if len(shader) < 16 or len(pso) < 14 or shader[:8] != b"VICPSHD1" or pso[:8] != b"VICPSOS1":
            return []
        shader_size, record_size = struct.unpack_from("<I", shader, 8)[0], struct.unpack_from("<I", pso, 8)[0]
        if shader[12:16] != b"DXBC" or not 4 <= shader_size <= size_s - 12 or record_size > size_p - 12:
            return []
        start, stride, count = 13, 9, pso[12]
        minimum = 2 + count * stride
    else:
        if len(shader) < 41 or len(pso) < 22 or shader[0] >= 8 or shader[37:41] != b"DXBC":
            return []
        shader_size, record_size = struct.unpack_from("<I", shader, 33)[0], struct.unpack_from("<I", pso)[0]
        if not 4 <= shader_size <= size_s - 37 or record_size > size_p - 4:
            return []
        start, stride, count = 21, 33, pso[20]
        minimum = 18 + count * stride
    if record_size < minimum or start + stride*count >= len(pso):
        return []
    if any(pso[start + i*stride] >= 8 for i in range(count)):
        return []
    return pair


def _cache_entry(path, kind, size):
    if not size:
        return False
    head = _head(path, 32)
    if kind == "blob":
        return size > 32 and head[:8] == b"VICBLOB1" and int.from_bytes(head[8:16], "little") == size - 32
    return (len(head) >= 16 and head[:4] == b"VSH1" and head[12:16] == b"DXBC"
            and int.from_bytes(head[4:8], "little") < 8 and 4 <= int.from_bytes(head[8:12], "little") <= size - 12)


def _shards(old, new, kind):
    if (not _directory(old) or (os.path.lexists(new) and not _directory(new))):
        return
    suffix = 30 if kind == "blob" else 62
    for shard in old.iterdir():
        if len(shard.name) != 2 or not _HEX.fullmatch(shard.name) or not _directory(shard):
            continue
        dst = new / shard.name
        if os.path.lexists(dst) and not _directory(dst):
            continue
        try:
            existing = {n.lower() for n in os.listdir(dst)}
        except FileNotFoundError:
            existing = set()
        with os.scandir(shard) as entries:
            for entry in entries:
                if entry.name in existing or len(entry.name) != suffix or not _HEX.fullmatch(entry.name):
                    continue
                info = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                    continue
                path = Path(entry.path)
                if _cache_entry(path, kind, info.st_size):
                    yield path, dst / entry.name


def _matches_target_version(source, target):
    a, b = (_VERSION.fullmatch(str(tag or "").strip().lower()) for tag in (source, target))
    return bool(a and b and a.groups() == b.groups())


def _shader_change_note(source, target, variant):
    if _matches_target_version(source, "v1.3.1") and _matches_target_version(target, "v1.4-rc.1"):
        return "从 LARP v1.3.1 升到 v1.4-rc.1 后，首次启动会重新编译全部着色器。无需手动清理缓存。"
    # Both v1.3.1 RC1 releases change the translator keys from v1.3.0.
    # The release measurements describe programs, not the machine's PSO count.
    if _matches_target_version(source, "v1.3.0") and _matches_target_version(target, "v1.3.1-rc.1"):
        if variant == "nvidia":
            return ("LARP NVIDIA 从 v1.3.0 升至 v1.3.1-rc.1 后，首次会重新翻译着色器。"
                    "上游测得 1,110 个程序中有 711 个输出变化，其余 399 个的管线仍可复用。")
        if variant == "amd":
            return ("LARP AMD 从 v1.3.0 升至 v1.3.1-amd-rc.1 后，首次会重新翻译着色器。"
                    "上游在 64 通道显卡测得 1,110 个程序的输出均相同；显卡、驱动和配置匹配时可复用原管线。")
    return "LARP 着色器按当前编译器重新翻译，管线记录与驱动缓存分别核对。"


def _last_build(row):
    variant, version = row.get("variant"), row.get("version")
    log = (row.get("metadata") or {}).get("lastRun")
    if log:
        log = _absolute(log)
        if _regular(log):
            head = _ANSI.sub("", _head(log, 192*1024).decode("utf-8", "replace"))
            build = re.search(r"larp build (v\d+\.\d+\.\d+(?:[-.a-z0-9]*))", head, re.I)
            card = re.search(r"selected high-performance adapter[^\r\n]*?\bvendor=0x(10de|1002)\b", head, re.I)
            if build and card:
                variant = "nvidia" if card[1].lower() == "10de" else "amd"
                version = build[1]
    return variant, version


def _keys_file(path, name):
    size = _regular(path)
    if not size or size > 64 * (1 << 20):
        return False
    lines = _head(path, 512).splitlines()
    if not lines:
        return False
    line = lines[0]
    if name == "static-samplers.txt":
        return bool(re.fullmatch(rb"(?:[a-fA-F0-9]+ ){9}[a-fA-F0-9]+", line))
    if name == "slow-pipelines.txt":
        return bool(re.fullmatch(rb"[a-fA-F0-9]{32} [0-9]+", line))
    return bool(re.fullmatch(rb"[a-fA-F0-9]{32}", line))


def _overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def plan_cache(paths, source, *, game=None, directory=None):
    """Inspect a discovery result (or previous Hub root); every returned path is absolute."""
    if isinstance(source, (str, os.PathLike)):
        from .previous_install import discover
        source = discover(paths, source=source)
    if not isinstance(source, dict):
        return {"files": [], "skipped": []}
    if game is None:
        game = paths.game_dir or source.get("gameDirectory")
    game = _absolute(game) if game else None
    notes, files, catalogs, reviewed = set(), {}, [], []
    scopes = _adapter_scopes()
    gpu_variant = paths.selected_larp_variant
    previous = [r for r in source.get("caches", []) if isinstance(r, dict)]
    copied = _copied_sources(paths, game, directory, previous)
    if directory:
        selected = _absolute(directory)
        previous = [r for r in previous if r.get("cacheRoot") and
                    any(_overlap(Path(str(p)), selected) for p in (r["cacheRoot"], r.get("customPipeline")) if p)]
    for row in previous + copied:
        engine = row.get("engine")
        if engine not in ("larp", "darner") or not row.get("cacheRoot"):
            continue
        record = None
        before = len(files)
        try:
            old = _absolute(row["cacheRoot"])
            custom = row.get("customPipeline")
            pipeline = _absolute(custom) if custom else old / "pipelines"
            target = _absolute(paths.cache_for_engine(engine, gpu_variant if engine == "larp" else None))
            if (not _directory(old) and not (custom and _directory(pipeline))
                    or os.path.lexists(pipeline) and not _directory(pipeline)):
                continue
            out = _absolute(paths.pipeline_for_engine(engine, gpu_variant if engine == "larp" else None))
            record = {"engine": engine, "source": str(pipeline), "target": str(out), "cacheRoot": str(old),
                      "targetCacheRoot": str(target),
                      "candidateFiles": 0, "catalogRecords": 0, "reuseStatus": "待核对"}
            reviewed.append(record)
            if _directory(pipeline) and _directory(out) and pipeline.samefile(out):
                record["reuseStatus"] = "已在有效目录"
                continue
            protected = (paths.local, paths.storage, paths.bundle, target, out) if row.get("origin") not in ("manual", "copied") else (paths.bundle,)
            overlap = (pipeline == out or any(_overlap(origin, dest) for origin in (old, pipeline)
                                              for dest in protected))
            if overlap:
                record["reuseStatus"] = "已在有效目录"
                notes.add("缓存源与 Club 资料重叠，已沿用现有内容。")
                continue
            if not _game_matches(row, game, pipeline):
                record["reuseStatus"] = "游戏版本未匹配"
                if row.get("origin") == "copied":
                    notes.add("手工复制的缓存缺少可核对的游戏来源；确认属于当前游戏后可选择旧目录接续。")
                else:
                    notes.add("有一份旧缓存无法对应到当前游戏版本。")
                continue
            known_files = ("created-shaders.bin", "created-pipelines.bin") if engine == "larp" else (
                "known-shaders.bin", "known-pipelines.bin")
            has_catalog = any(os.path.lexists(pipeline / n) for n in known_files)
            pair = _recipe_pair(pipeline, engine) if has_catalog else []
            mark = old / "translator.txt"
            # The two projects both use VSH1 shard data. Without a catalog, an
            # identified engine/version or a Darner translator mark must establish provenance.
            if not pair and (engine == "larp" and (old / "translator.txt").exists()
                             or engine == "darner" and (pipeline / "created-pipelines.bin").exists()):
                record["reuseStatus"] = "内核格式未匹配"
                notes.add("有一份缓存无法验证所属内核。")
                continue
            if has_catalog and not pair:
                notes.add("有一份缓存缺少完整、可读的管线记录。")
            if os.path.lexists(out) and not _directory(out):
                continue
            names = (("drawn-pipelines.txt", "quad-pipelines.txt") if engine == "larp" else
                     ("early-pipelines.txt", "slow-pipelines.txt", "static-samplers.txt"))
            pair_targets = [out / p.name for p in pair]
            # Identical or missing files can be copied directly. Otherwise parse
            # and combine native records while preserving the existing pair.
            present = [os.path.lexists(d) for d in pair_targets]
            if pair:
                compatible = (not any(d in files for d in pair_targets)
                              and all(not exists or (_regular(d) == _regular(p) and _digest(d) == _digest(p))
                                      for p, d, exists in zip(pair, pair_targets, present)))
                if compatible:
                    files.update((d, p) for p, d, exists in zip(pair, pair_targets, present) if not exists)
                    if all(present):
                        record["reuseStatus"] = "已有相同的管线记录"
                else:
                    catalogs.append({"engine": engine, "source": str(pipeline), "files": list(zip(pair, pair_targets))})
                    record["reuseStatus"] = "检查并合并管线记录"
            if pair:
                for n in names:
                    if not os.path.lexists(out / n) and _keys_file(pipeline / n, n):
                        files.setdefault(out / n, pipeline / n)
            if engine == "larp":
                variant, version = _last_build(row)
                if variant in ("amd", "nvidia") and variant != gpu_variant:
                    notes.add("LARP 所属显卡与当前版本不同，仅复用游戏管线记录。")
                    continue
                if variant != gpu_variant:
                    notes.add("LARP 来源显卡版本未确认，只复用游戏管线记录及与本机显卡驱动标识一致的缓存。")
                if variant == "amd":
                    current = PACKAGES["larp-amd"].version
                else:
                    current = read_json(paths.bundle / "runtime" / "Larp" / "manifest.json", {}).get("coreVersion")
                if variant == gpu_variant and _matches_target_version(version, current):
                    if old != target:
                        for p, d in _shards(old / "shaders", target / "shaders", "shader"):
                            files.setdefault(d, p)
                else:
                    notes.add(_shader_change_note(version, current, variant))
                if scopes and scopes[1]:
                    name = scopes[1]
                    files.update((d, p) for p, d in _shards(pipeline / name, out / name, "blob") if d not in files)
                    if _directory(pipeline / name):
                        notes.add("LARP 的快速预热清单绑定缓存路径和内核程序；首次可重新检查已有驱动缓存。")
                continue
            expected = _DARNER_TRANSLATORS.get(PACKAGES["darner"].version)
            translator = _text(old / "translator.txt", 160)
            marked = bool(translator)
            if not marked and scopes:
                # Named cache roots do not get translator.txt on every native run.
                # A stored adapter library can independently identify the translator.
                translator = _text(pipeline / "adapters" / scopes[0] / "host-pipelines.translator", 160)
            if not expected or not translator:
                notes.add("缺少可核对的 Darner 着色器版本标记，已优先检查游戏管线记录。")
                continue
            if translator != expected:
                notes.add("Darner 更新后，部分缓存将自动重建。")
                continue
            mark = target / "translator.txt"
            if os.path.lexists(mark) and _text(mark, 160) != expected:
                notes.add("Club 已有其他 Darner 译码版本的缓存，仅补充管线记录。")
                continue
            if marked and not os.path.lexists(mark):
                files.setdefault(mark, old / "translator.txt")
            if old != target:
                files.update((d, p) for p, d in _shards(old / "shaders", target / "shaders", "shader") if d not in files)
            if scopes and _directory(pipeline / "adapters"):
                folder = pipeline / "adapters" / scopes[0]
                dest = out / "adapters" / scopes[0]
                for part in (out / "adapters", dest):
                    _absolute(part)
                lib, stamp = folder / "host-pipelines.bin", folder / "host-pipelines.translator"
                valid_lib = (_directory(folder) and _regular(lib) and _text(stamp, 160) == expected
                             and (not os.path.lexists(dest / stamp.name) or _text(dest / stamp.name, 160) == expected))
                if valid_lib and not os.path.lexists(dest / lib.name):
                    if not os.path.lexists(dest / stamp.name):
                        files.setdefault(dest / stamp.name, stamp)
                    files.setdefault(dest / lib.name, lib)
                # Darner trusts done entries only when its own runtime fingerprint
                # matches. Transfer them only alongside an identical scoped library.
                done = pipeline / "warm-done.txt"
                if (valid_lib and not os.path.lexists(out / done.name) and _regular(done)
                        and (files.get(dest / lib.name) == lib or
                             _regular(dest / lib.name) == _regular(lib) and _digest(dest / lib.name) == _digest(lib))
                        and re.match(rb"^[a-f0-9]{16} [a-f0-9]{32}(?:\r?\n|$)", _head(done, 51))):
                    files.setdefault(out / done.name, done)
        except (OSError, ValueError):
            notes.add("已跳过不可读取或指向其他位置的缓存。")
            if record:
                record["reuseStatus"] = "源目录不可读取"
        finally:
            if record is not None:
                record["candidateFiles"] = len(files) - before
                if record["reuseStatus"] == "待核对":
                    record["reuseStatus"] = "有可补充的缓存" if record["candidateFiles"] else "没有缺少的兼容文件"
    if directory and not reviewed:
        notes.add("所选目录中没有找到可验证的 LARP 或 Darner 缓存。")
    return {"files": [(origin, dest) for dest, origin in files.items()], "catalogs": catalogs,
            "sources": reviewed, "skipped": sorted(notes)}
