"""Read-only discovery of local player libraries from earlier Windows launchers."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import zipfile

from .health import identity
from .library import _safe_name, _tree
from .migration import _absolute, _object, _signature
from .settings import _Ini, _decode


_TITLE = "7952987A"
_EXE = "game_scarlett_master.exe"
_VERSION = re.compile(r"v?\d+(?:\.\d+){2,4}(?:[-.][a-zA-Z\d.]+)*", re.I)
_VERSIONED = re.compile(r"(?:[\w%-]+)~[0-9a-f]{16}\Z", re.I)
_PROVIDER = re.compile(r"(?:[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}|default)\Z", re.I)
_MAX_SAVE_ITEMS = 10000


def _safe(path):
    if path is None:
        return None
    try:
        return _absolute(path)
    except (OSError, ValueError):
        return None


def _folder(path):
    path = _safe(path)
    try:
        return path if path and path.is_dir() else None
    except OSError:
        return None


def _outside(path, paths):
    """Reject source/destination aliases as well as either containing the other."""
    if path is None:
        return None
    try:
        source = path.resolve()
        for owner in (paths.storage, paths.local, paths.bundle):
            dest = owner.resolve()
            if source == dest or source in dest.parents or dest in source.parents:
                return None
    except (RuntimeError, OSError):
        return None
    return path


def _file(path, limit=None):
    path = _safe(path)
    if path:
        try:
            size, _, _ = _signature(path)
            if size and (limit is None or size <= limit):
                return path
        except (OSError, ValueError):
            pass
    return None


def _text(path, limit=65536):
    file = _file(path, limit)
    if file:
        try:
            return _decode(file.read_bytes())[0]
        except (OSError, ValueError):
            pass
    return ""


def _record(path):
    file = _file(path, 4 * 1024 * 1024)
    if file:
        try:
            config = _object(file)
            return {key: config[key] for key in ("active_kernel", "game_dir", "cache_dir", "data_dir",
                                                 "installed_kernel_version") if key in config}
        except (OSError, ValueError):
            pass
    return {}


def _renamed_home(path, sibling):
    """Recognise the upstream Victory/Darner junction without following an arbitrary link."""
    if not _folder(sibling):
        return None
    try:
        target = os.readlink(path)
        if target.startswith("\\\\?\\"):
            target = target[4:]
        if target.startswith(("\\\\", "//", "UNC\\")):
            return None
        dest = Path(target)
        if not dest.is_absolute():
            dest = path.parent / dest
        return sibling if dest in (sibling, sibling.resolve()) else None
    except (RuntimeError, OSError):
        return None


def _configured(value, root, env):
    if not isinstance(value, str) or not value.strip() or len(value) > 32767 or "\0" in value:
        return None
    text = value.strip().strip('"')
    text = re.sub(r"%([^%]+)%", lambda m: str(env.get(m[1].upper(), m[0])), text)
    if "%" in text and re.search(r"%\w+%", text):
        return None
    path = Path(text)
    if (os.name == "nt" and (text.startswith(("\\\\", "//")) or (path.drive and not path.root)
                            or any(ch in text[len(path.drive):] for ch in ':<>|*?'))):
        return None
    path = path if path.is_absolute() else root / path
    # The upstream rename can leave the old home as a junction to its known
    # sibling. Canonicalize just that one hop, never links under the data.
    local = Path(env["LOCALAPPDATA"])
    for name, sibling in (("victory", "darner"), ("darner", "victory")):
        old = local / name
        if path == old or old in path.parents:
            canonical = _renamed_home(old, local / sibling)
            if canonical is not None:
                path = canonical / path.relative_to(old)
            break
    return _safe(path)


def _native_toml(path, env, *, saves_only=False):
    """Read just [paths] string entries from the documented native config."""
    if not path or path.suffix.lower() != ".toml":
        return {}
    result = {}
    section = ""
    for line in _text(path).splitlines():
        header = re.fullmatch(r"\s*\[([^\]]+)\]\s*(?:#.*)?", line)
        if header:
            section = header[1].strip()
            continue
        if section != "paths":
            continue
        pair = re.fullmatch(r"""\s*(data_dir|cache_dir|game_dir)\s*=\s*('([^']*)'|"(?:[^"\\]|\\.)*")\s*(?:#.*)?""", line)
        if not pair or (saves_only and pair[1] != "data_dir"):
            continue
        try:
            text = pair[3] if pair[3] is not None else json.loads(pair[2])
        except ValueError:
            continue
        result[pair[1]] = _configured(text, path.parent, env)
    return result


def _game(path):
    path = _folder(path)
    if path and _file(path / _EXE) and _file(path / "MicrosoftGame.config", 2 * 1024 * 1024):
        facts = identity(path)
        if facts.get("titleId") == _TITLE.lower() and facts.get("exe"):
            return path
    return None


def _id(kind, path):
    value = os.path.normcase(str(path.resolve()))
    return kind + "-" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:20]


def _append(rows, type_id, path, **info):
    ident = _id(type_id, path)
    prior = next((row for row in rows if row["id"] == ident), None)
    if prior is not None:
        return prior
    row = {"id": ident, "path": str(path), **info}
    rows.append(row)
    return row


def _blob_count(manifest):
    if not isinstance(manifest, bytes) or len(manifest) > 1024**2:
        return 0
    offset, entries = 0, 0
    try:
        while offset + 4 <= len(manifest):
            length = int.from_bytes(manifest[offset:offset + 4], "little")
            offset += 4
            if length > len(manifest) - offset or entries >= _MAX_SAVE_ITEMS:
                return 0
            manifest[offset:offset + length].decode("utf-8")
            offset += length
            entries += 1
    except UnicodeError:
        return 0
    return entries - 2 if offset == len(manifest) and entries > 2 else 0


def committed_save_files(files, read_manifest=None):
    """Keep the newest readable generation per slot, plus old flat blob containers."""
    versions, flat = {}, {}
    for rel, (size, modified, *_) in files.items():
        if not _safe_name(rel):
            continue
        parts = rel.split("/")
        if len(parts) not in (4, 5) or not re.fullmatch(r"[a-fA-F0-9]{16}", parts[0]) or not _PROVIDER.fullmatch(parts[1]):
            continue
        slot = "/".join(parts[:3])
        if _VERSIONED.fullmatch(parts[2]):
            if (len(parts) == 5 and re.fullmatch(r"v[1-9]\d{0,19}", parts[3])
                    and re.fullmatch(r"manifest|0|[1-9]\d{0,5}", parts[4])):
                versions.setdefault(slot, {}).setdefault(int(parts[3][1:]), {})[parts[4]] = rel
        # Old kernels escaped blob names with %XX, including spaces. They
        # stored .display beside the blobs until the next in-game migration.
        elif (len(parts) == 4 and re.fullmatch(r"(?:[a-zA-Z0-9_-]|%[\da-fA-F]{2})+", parts[2])
              and re.fullmatch(r"\.display|(?:[a-zA-Z0-9_-]|%[\da-fA-F]{2})+", parts[3])):
            flat.setdefault(slot, {})[parts[3]] = rel
    selected = set()
    for slot, generations in versions.items():
        for _, members in sorted(generations.items(), reverse=True):
            manifest = members.get("manifest")
            if not manifest or not 0 < files[manifest][0] <= 1024**2 or "0" not in members:
                continue
            count = _blob_count(read_manifest(manifest)) if read_manifest else len(members) - 1
            if not count or any(str(i) not in members for i in range(count)):
                continue
            selected.add(manifest)
            selected.update(members[str(i)] for i in range(count))
            # A prior flat copy can outlive a successful conversion.
            flat.pop(slot.rsplit("~", 1)[0], None)
            break
    for members in flat.values():
        if any(name != ".display" for name in members):
            selected.update(members.values())
    return {rel: files[rel] for rel in sorted(selected)}


def _slot_summary(files, read_manifest):
    files = committed_save_files(files, read_manifest)
    if not files:
        return None
    slots = {"/".join(name.split("/")[:3]) for name in files}
    return {"slots": len(slots), "files": len(files), "bytes": sum(v[0] for v in files.values()),
            "modifiedNs": max(v[1] for v in files.values())}


def _disk_manifest(root, rel):
    path = _file(root / rel, 1024**2)
    if not path:
        return b""
    with path.open("rb") as stream:
        return stream.read(1024**2 + 1)


def _saves(rows, data, origin, engine):
    if not data:
        return
    root = _folder(data / _TITLE / "saves")
    if not root:
        return
    try:
        files, _ = _tree(root)
        if len(files) > _MAX_SAVE_ITEMS:
            return
        summary = _slot_summary(files, lambda rel: _disk_manifest(root, rel))
        if summary:
            _append(rows, "saves", root, engine=engine, origin=origin, dataRoot=str(data), **summary)
    except (OSError, ValueError):
        return


def _backup(path):
    size, modified, _ = _signature(path)
    if not 0 < size <= 2 * 1024**3:
        return None
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > _MAX_SAVE_ITEMS or sum(i.file_size for i in entries) > 4 * 1024**3:
            return None
        files, seen = {}, set()
        for member in entries:
            name = member.filename.rstrip("/")
            if (not _safe_name(name) or name.casefold() in seen or member.flag_bits & 1
                    or stat.S_ISLNK(member.external_attr >> 16) or member.external_attr & 0x400):
                return None
            seen.add(name.casefold())
            if member.is_dir():
                continue
            if Path(name).suffix.lower() in {".exe", ".dll", ".asi", ".bat", ".cmd", ".ps1", ".vbs", ".lnk", ".scr"}:
                return None
            prefix, sep, rel = name.partition("/")
            if not sep or prefix not in ("saves", "storage"):
                return None
            if prefix == "saves":
                files[rel] = (member.file_size, modified)
        summary = _slot_summary(files, lambda rel: archive.read("saves/" + rel))
        if summary:
            return {**summary, "archiveBytes": size, "format": "xgamesave"}
    return None


def _backups(rows, game, origin):
    folder = _folder(game / "Saves")
    if not folder:
        return
    for path in sorted(folder.glob("*.zip")):
        if not _file(path):
            continue
        try:
            desc = _backup(path)
        except (OSError, ValueError, zipfile.BadZipFile, EOFError, NotImplementedError):
            continue
        if desc:
            _append(rows, "backup", path, origin=origin, **desc)


@lru_cache(maxsize=8)
def _binary_hash(exe, signature):
    digest = hashlib.sha256()
    with exe.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _larp_version(kernel):
    build = _text(kernel / "BUILD.txt")
    first = (build.splitlines() or [""])[0]
    tag = re.search(r"\bLarp\s+(v\d+[.\w-]+)", first, re.I)
    digest = re.search(r"larp\.exe\s+sha256[ :]+([\da-f]{64})", build, re.I)
    exe = _file(kernel / "bin" / "larp.exe", 256 * 1024**2)
    if tag and digest and exe and _VERSION.fullmatch(tag[1]):
        if _binary_hash(exe, _signature(exe)) == digest[1].lower():
            gpu = "nvidia" if "nvidia" in first.lower() else "amd" if "amd" in first.lower() else "unknown"
            return tag[1], gpu
    return None, "unknown"


def _kernel(rows, engine, root, executable, origin):
    file = _file(executable)
    if not file:
        return
    tag, variant = (_larp_version(root) if engine == "larp" else (None, "windows"))
    name = ".embedded-larp-v1.json" if engine == "larp" else ".embedded-kernel-v2.json"
    marker = _file(file.parent / name, 16384)
    stated = None
    if marker:
        try:
            stated = _object(marker).get("kernel_version")
        except (OSError, ValueError):
            pass
    _append(rows, "kernel-" + engine, file, engine=engine, variant=variant, origin=origin, root=str(root),
            version=tag, recordedVersion=stated if isinstance(stated, str) and _VERSION.fullmatch(stated) else None)


def _pipeline_setting(title, kernel, env):
    if title:
        path = _file(title / "settings.ini", 2 * 1024**2)
        if path:
            ini = _Ini(_text(path, 2 * 1024**2).encode("utf-8"))
            configured = [match[4].strip().strip('"') for _, _, key, match in ini.entries()
                          if key.lower() == "pipeline_cache_dir"]
            if configured and configured[-1].lower() not in ("", "default"):
                return _folder(_configured(configured[-1], kernel, env))
    return None


def _has_shaders(base):
    shaders = _folder(base / "shaders")
    if shaders:
        try:
            for shard in shaders.iterdir():
                if re.fullmatch(r"[\da-fA-F]{2}", shard.name) and _folder(shard):
                    if any(re.fullmatch(r"[\da-fA-F]{62,64}(?:\.bin)?", p.name) and _file(p) for p in shard.iterdir()):
                        return True
        except OSError:
            pass
    return False


def _cache(rows, engine, base, origin, kernel, game, custom=None):
    if not base or (not _folder(base) and not custom):
        return
    pipe = custom or base / "pipelines"
    metadata = {}
    for key, path in {
        "translator": base / "translator.txt", "book": pipe / ".book-meta.json",
        "knownPipelines": pipe / "known-pipelines.bin", "createdPipelines": pipe / "created-pipelines.bin",
        "knownShaders": pipe / "known-shaders.bin", "createdShaders": pipe / "created-shaders.bin",
        "embedded": kernel / "bin" / (".embedded-larp-v1.json" if engine == "larp" else ".embedded-kernel-v2.json"),
        "build": kernel / "BUILD.txt", "lastRun": kernel / "logs" / (engine + "-hub-last-run.log"),
    }.items():
        if _file(path):
            metadata[key] = str(path)
    index = "createdPipelines" if engine == "larp" else "knownPipelines"
    if not (index in metadata or ("createdShaders" if engine == "larp" else "knownShaders") in metadata
            or _has_shaders(base) or engine == "larp" and _folder(pipe) and
            any(_folder(p) for p in pipe.glob("blobs-windows-v1-*"))):
        return
    version, variant = _larp_version(kernel) if engine == "larp" else (None, "windows")
    _append(rows, "cache-" + engine, base, cacheRoot=str(base), customPipeline=str(custom) if custom else None,
            engine=engine, variant=variant, version=version, origin=origin,
            gameDirectory=str(game) if game else None, metadata=metadata)


def _present(settings, paths):
    for key, path in paths.items():
        if key not in settings and path and _file(path, 16 * 1024**2):
            settings[key] = str(path)


def _components(rows, root, origin):
    for kind, folder, required in (
        ("nvidia", root / "nvidia-sdk" / "Streamline" / "bin" / "x64", "sl.interposer.dll"),
        ("nvidia", root / "bin" / "dlss", "nvngx_dlss.dll"),
        ("fsr", root / "amd-fidelityfx", "amd_fidelityfx_loader_dx12.dll"),
        ("fsr", root / "bin" / "fsr", "amd_fidelityfx_loader_dx12.dll"),
        ("d3d12", root / "bin" / "D3D12", "D3D12Core.dll"),
    ):
        if _file(folder / required):
            _append(rows, kind, folder, kind=kind, origin=origin)


def discover(paths, source=None, environment=None, *, saves_only=False):
    """Return existing player artifacts; this function never creates or imports files."""
    base = paths.local.parent
    available = os.environ if environment is None else environment
    env_keys = ("USERPROFILE", "LOCALAPPDATA", "APPDATA", "HOMEDRIVE", "HOMEPATH", "SYSTEMDRIVE",
                "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
                *(prefix + "_" + key for prefix in ("DARNER", "VICTORY", "LARP")
                  for key in ("HOME", "GAME_DIR", "DATA_DIR", "CACHE_DIR", "CONFIG")))
    env = {key: available[key] for key in env_keys if key in available}
    env["LOCALAPPDATA"] = str(base)
    hub = _outside(_folder(Path(source) if source is not None else base / "GTA6Hub"), paths)
    result = {"hubRoot": None, "gameDirectory": None, "activeSaves": None, "dataRoot": None, "settings": {},
              "sources": [], "games": [], "saves": [], "backups": [], "caches": [], "components": [], "kernels": []}
    settings = result["settings"]
    # On first use, return only the source directories. The merger checks
    # committed generations itself, so no second inventory is needed here.
    def save_root(data, origin, engine):
        root = _outside(_folder(data / _TITLE / "saves"), paths) if data else None
        if root:
            _append(result["saves"], "saves", root, origin=origin, engine=engine, dataRoot=str(data))

    if hub:
        config = _record(hub / "hub-config.json")
        default_data = hub / "shared" / "data"
        data = _outside(_configured(config["data_dir"], hub, env) if config.get("data_dir") else default_data, paths)
        if saves_only:
            save_root(data, "hub", None)
        elif config:
            result["hubRoot"] = str(hub)
            engine = config.get("active_kernel")
            if engine not in ("larp", "darner"):
                engine = None
            game = _game(_configured(config.get("game_dir"), hub, env))
            if game:
                _append(result["games"], "game", game, origin="hub")
            cache = _outside(_configured(config["cache_dir"], hub, env) if config.get("cache_dir") else hub / "cache", paths)
            title = _folder(data / _TITLE) if data else None
            _saves(result["saves"], data, "hub", engine)
            if title:
                _present(settings, {"shared": title / "settings.ini", "menu": title / "menu_style.ini"})
            kernels = hub / "kernels"
            larp, darner = kernels / "larp", kernels / "darner"
            _present(settings, {"graphics": larp / "larp-hub-settings.json", "controls": larp / "controls.ini",
                                "profiles": hub / "bindings-profiles.json", "trainer": larp / "mods" / "ghst-trainer.ini",
                                "darnerMenu": darner / "darner-settings.txt", "darnerBindings": darner / "bindings.ini"})
            metadata = {"origin": "hub", "gameDirectory": str(game) if game else None,
                        "engine": engine, "dataRoot": str(data) if title else None, "settings": dict(settings)}
            _append(result["sources"], "hub", hub, **metadata)
            for name, kernel in (("larp", larp), ("darner", darner)):
                _kernel(result["kernels"], name, kernel, kernel / "bin" / (name + ".exe"), "hub")
                _kernel(result["kernels"], name, hub, hub / "bin" / (name + ".exe"), "hub")
                _components(result["components"], kernel, "hub")
                if not cache:
                    continue
                cache_root = cache if cache.name.casefold() == name else cache / name
                if cache.name.casefold() in ("larp", "darner") and cache.name.casefold() != name:
                    cache_root = cache.parent / name
                elif cache.name.casefold() not in ("larp", "darner") and not _folder(cache_root):
                    # A custom setting can already name the final cache. A
                    # namespaced sibling is authoritative when present.
                    index = "created-pipelines.bin" if name == "larp" else "known-pipelines.bin"
                    if _file(cache / "pipelines" / index) or (name == engine and _folder(cache / "shaders")):
                        cache_root = cache
                custom = _outside(_pipeline_setting(title, kernel, env), paths) if name == "larp" else None
                _cache(result["caches"], name, cache_root, "hub", kernel, game, custom)
            _components(result["components"], hub, "hub")
            if not any((game, settings, result["saves"], result["caches"], result["components"], result["kernels"])):
                result["hubRoot"] = None
                result["sources"].clear()

    # Victory was renamed Darner. These are allowed canonical siblings of the
    # known handoff junction. All other reparse paths, even within a save, fail closed.
    homes = []
    configured_file = _text(base / "darner" / "folders.txt")
    picked = dict(line.split("=", 1) for line in configured_file.splitlines() if "=" in line)
    def explicit_dir(key, prefix, fallback=None):
        value = env.get(prefix + "_" + key) or (picked.get("DARNER_" + key) if prefix == "DARNER" else None)
        return _outside(_configured(value, base, env) if value else fallback, paths)
    for prefix in ("DARNER", "VICTORY"):
        selected = _folder(explicit_dir("HOME", prefix))
        if selected and not any(path == selected for path, _ in homes):
            homes.append((selected, prefix))
    for name in ("darner", "victory"):
        at = base / name
        dir_path = _folder(at)
        if dir_path is None and os.path.lexists(at):
            dir_path = _renamed_home(at, base / ("victory" if name == "darner" else "darner"))
        if dir_path and not any(path == dir_path for path, _ in homes):
            homes.append((dir_path, name.upper()))
        elif not dir_path and not os.path.lexists(at) and any(env.get(name.upper() + "_" + k) for k in ("DATA_DIR", "CONFIG")):
            homes.append((at, name.upper()))
    for home, prefix in homes:
        origin = prefix.lower()
        native = _native_toml(explicit_dir("CONFIG", prefix, home / "darner.toml"), env, saves_only=saves_only)
        data = explicit_dir("DATA_DIR", prefix, native.get("data_dir") or home / "data")
        if saves_only:
            save_root(data, origin, "darner")
            continue
        specific = _file(home / "darner-settings.txt") or _file(home / "victory-settings.txt")
        game = (_game(explicit_dir("GAME_DIR", prefix, native.get("game_dir"))) or
                _game(_configured(_text(home / "launcher" / "游戏路径.txt"), home, env)))
        cache = explicit_dir("CACHE_DIR", prefix, native.get("cache_dir") or home / "cache")
        prior = len(result["saves"])
        _saves(result["saves"], data, origin, "darner")
        if not specific and not game and len(result["saves"]) == prior:
            continue
        local_settings = {}
        _present(local_settings, {"darnerMenu": specific, "darnerBindings": home / "bindings.ini"})
        for key, value in local_settings.items():
            settings.setdefault(key, value)
        _append(result["sources"], "darner", home, origin=origin, engine="darner",
                gameDirectory=str(game) if game else None, dataRoot=str(data) if data and _folder(data / _TITLE) else None,
                settings=local_settings)
        if game:
            _append(result["games"], "game", game, origin=origin)
        _cache(result["caches"], "darner", cache, origin, home, game)
        _components(result["components"], home, origin)
        for executable in (home / "bin/darner.exe", home / "darner.exe", home / "victory.exe"):
            _kernel(result["kernels"], "darner", home, executable, origin)
    # Standalone LarpCity stores the same title under its configured root. A
    # game-dir.txt hint or own executable/BUILD marker identifies this layout.
    known_larp = [base / "CNF-Larp-Community", base / "CNF-Larp-AMD", base / "larp"]
    chosen = _folder(explicit_dir("HOME", "LARP"))
    if chosen:
        known_larp.insert(0, chosen)
    if saves_only and env.get("LARP_DATA_DIR"):
        save_root(explicit_dir("DATA_DIR", "LARP"), "larp", "larp")
        known_larp.clear()
    for root in dict.fromkeys(known_larp):
        home = _outside(_folder(root), paths)
        if not home:
            continue
        data = explicit_dir("DATA_DIR", "LARP", home / "data")
        if saves_only:
            save_root(data, "larp", "larp")
            continue
        larp_exe = _file(home / "bin" / "larp.exe") or _file(home / "larp.exe")
        game = (_game(explicit_dir("GAME_DIR", "LARP")) or
                _game(_configured(_text(home / "game-dir.txt"), home, env)))
        before = len(result["saves"])
        _saves(result["saves"], data, "larp", "larp")
        if not larp_exe and not game and len(result["saves"]) == before:
            continue
        local_settings = {}
        _present(local_settings, {"controls": home / "controls.ini", "trainer": home / "mods" / "ghst-trainer.ini"})
        if data:
            _present(local_settings, {"shared": data / _TITLE / "settings.ini", "menu": data / _TITLE / "menu_style.ini"})
        for key, value in local_settings.items():
            settings.setdefault(key, value)
        _append(result["sources"], "larp", home, origin="larp", engine="larp",
                gameDirectory=str(game) if game else None, dataRoot=str(data) if data and _folder(data / _TITLE) else None,
                settings=local_settings)
        if game:
            _append(result["games"], "game", game, origin="larp")
        cache = explicit_dir("CACHE_DIR", "LARP", home / "cache")
        custom = _outside(_pipeline_setting(data / _TITLE if data else None, home, env), paths)
        _cache(result["caches"], "larp", cache, "larp", home, game, custom)
        _components(result["components"], home, "larp")
        if larp_exe:
            _kernel(result["kernels"], "larp", home, larp_exe, "larp")
    if result["games"]:
        result["gameDirectory"] = result["games"][0]["path"]
    if result["saves"]:
        result.update(activeSaves=result["saves"][0]["path"], dataRoot=result["saves"][0]["dataRoot"])
    for game in result["games"]:
        _backups(result["backups"], Path(game["path"]), game["origin"])
    return result
