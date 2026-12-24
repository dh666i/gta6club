"""Explicit local upgrade of a previous GTA 6 Club library. Never run during discovery."""

import hashlib
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .library import Library
from .paths import Paths, atomic_bytes
from .settings import Settings, _FIELD_MAP, _GLOBAL_LABELS, _HELPERS, _Ini, _MOUSE, _PICTURE, _SCENES, _bytes, _commit

_TITLE = "7952987A"
_GRAPHICS = set(_FIELD_MAP) | {"mfg_unlocker", "host_max_wave", "fsr_auto_exposure", "amd_glass_prepass"}


def _absolute(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("请选择完整的原资料目录。")
    for parent in [*reversed(path.parents), path]:
        try:
            info = parent.lstat()
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("资料包含链接，请选择实际存放资料的目录：" + str(parent))
    return path


def _object(path):
    if path.stat().st_size > 16*1024*1024:
        raise ValueError("原配置文件异常过大：" + path.name)
    try:
        result = json.loads(path.read_bytes())
    except (UnicodeError, ValueError) as exc:
        raise ValueError("无法读取原配置：" + path.name) from exc
    if not isinstance(result, dict):
        raise ValueError("原配置文件结构无效：" + path.name)
    return result


def _old_path(value, base, default):
    if not value:
        return default
    if not isinstance(value, str):
        raise ValueError("原资料目录设置无效。")
    result = Path(os.path.expandvars(value.strip()))
    return _absolute(result if result.is_absolute() else base / result)


def _signature(path):
    entry = path.lstat()
    if not stat.S_ISREG(entry.st_mode) or getattr(entry, "st_file_attributes", 0) & 0x400:
        raise ValueError("只能导入普通文件：" + str(path))
    return entry.st_size, entry.st_mtime_ns, entry.st_ino


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _walk(root, accept=None):
    _absolute(root)
    if not root.exists():
        return
    if not root.is_dir():
        raise ValueError("指定目录不是文件夹：" + str(root))
    pending = [root]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                p = Path(entry.path)
                if accept and not accept(p):
                    continue
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise ValueError("不能导入指向其他位置的文件或目录：" + str(p))
                if stat.S_ISDIR(info.st_mode):
                    pending.append(p)
                    yield p, None
                elif stat.S_ISREG(info.st_mode):
                    # On Windows DirEntry.stat omits the file index. Use the
                    # same stat call for this snapshot and the pre-copy check.
                    yield p, _signature(p)
                else:
                    raise ValueError("不能导入特殊文件：" + str(p))


def _profile_contents(paths, path):
    obj=_object(path)
    # Validate using the same reader as the application's input settings.
    Settings(paths)._profile_data(path.read_bytes(), _Ini(None))
    ans={"version":obj.get("version",1), "active_profile_id":obj["active_profile_id"], "profiles":[]}
    for p in obj["profiles"]:
        entry={k:p[k] for k in ("id","name","readonly","source","updated_at") if k in p}
        origin=p["bindings"]
        entry["bindings"]={k:origin[k] for k in ("sensitivity","driver_duck_mode","walk_key") if k in origin}
        for key, fields in (("entries",("action","label","keys")),("scene_rules",("scene","target","keys"))):
            value = origin.get(key,[])
            if not isinstance(value,list):
                raise ValueError("旧版键位方案结构无效。")
            entry["bindings"][key]=[{k:r[k] for k in fields if k in r} for r in value]
        if entry.get("readonly") and entry.get("id")=="official" and entry.get("name")=="官方预设":
            entry["name"]="默认键鼠"
        ans["profiles"].append(entry)
    return _json_bytes(ans)


def _player_settings(paths, found, notes):
    """Only supported player fields can enter the independent library."""
    from . import darner
    previous = found.get("settings") or {}
    edits = []
    signatures = {}

    @contextmanager
    def optional(label):
        try:
            yield
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            notes.append(label + "暂时无法读取，已保留现有设置。")

    def merge_json(category, dest, additions):
        if not additions:
            return
        value = None
        with optional("本地配置"):
            raw = _bytes(_absolute(dest))
            value = json.loads(raw) if raw and raw.strip() else {}
        if not isinstance(value, dict):
            return  # Keep a user-owned file of an unknown format.
        if category == "profiles" and not value.get("profiles"):
            value.pop("profiles", None)
            value.pop("active_profile_id", None)
        pending = {k: v for k, v in additions.items() if k not in value or value[k] is None
                   or k == "game_dir" and value[k] == ""}
        if pending:
            edits.append((category, dest, raw, _json_bytes({**value, **pending})))

    def source(name):
        value = previous.get(name)
        if not value:
            return None
        with optional("原玩家设置"):
            path = _absolute(value)
            sig = _signature(path)
            if sig[0] <= 16 * 1024 * 1024:
                signatures[path] = sig
                return path
        return None

    def merge_ini(category, dest, src, allowed, fallback=None):
        if src is None:
            return
        previous_rows = None
        with optional("玩家设置"):
            raw = _bytes(_absolute(dest))
            document = _Ini(raw)
            previous_rows = list(_Ini(src.read_bytes()).entries())
        if previous_rows is None:
            return
        existing = document.values()
        for _, section, key, pair in previous_rows:
            name = key.lower()
            if (section, name) not in existing and allowed(section, name):
                value = pair[4].strip()
                if len(value) <= 512:
                    document.set(section, key, value)
                    existing[section, name] = value
        for name, value in (fallback or {}).items():
            if not any(key == name for _, key in existing):
                document.set("picture", name, value)
        result = document.encode()
        if result and result != raw:
            edits.append((category, dest, raw, result))

    cfg = {}
    if found.get("gameDirectory"):
        cfg["game_dir"] = str(found["gameDirectory"])
    if found.get("hubRoot"):
        with optional("原启动器偏好"):
            orig = _absolute(Path(found["hubRoot"]) / "hub-config.json")
            if orig.is_file():
                signatures[orig] = _signature(orig)
                flag = _object(orig).get("cheat_menu_enabled")
                if isinstance(flag, bool):
                    cfg["cheat_menu_enabled"] = flag
    merge_json("game", paths.config_json, cfg)
    # Existing JSON and the game's shared INI may have been written by different
    # Club versions. Both contain player choices; never reintroduce a conflicting
    # value from an older Hub into the other representation.
    existing_ini, existing_graphics = {}, {}
    with optional("本地共享画质"):
        existing_ini = {key: val for (_, key), val in _Ini(_bytes(_absolute(paths.shared_settings))).values().items()}
    with optional("本地画质"):
        saved_raw = _bytes(_absolute(paths.settings_json))
        if saved_raw and saved_raw.strip():
            existing_graphics = json.loads(saved_raw)
    if not isinstance(existing_graphics, dict):
        existing_graphics = {}
    with optional("原画质配置"):
        graphics = source("graphics")
        obj = _object(graphics) if graphics else {}
        valid = {}
        for name, item in _FIELD_MAP.items():
            value = obj.get(name)
            if name in existing_ini and name not in existing_graphics:
                continue
            if (item["type"] == "bool" and isinstance(value, bool) or
                    item["type"] != "bool" and any(row["value"] == value for row in item.get("options", []))):
                valid[name] = value
        merge_json("graphics", paths.settings_json, valid)
    with optional("原键位方案"):
        profiles = source("profiles")
        if profiles:
            merge_json("profiles", paths.profiles, json.loads(_profile_contents(paths, profiles)))
    keys = {k.lower() for k in _GLOBAL_LABELS} | set(_HELPERS) | set(_MOUSE) | {"lmb_melee", "driverduckmode"}
    keys.update(key for _, key in _Ini(_bytes(paths.default_controls)).values())
    merge_ini("controls", paths.controls, source("controls"),
              lambda s, k: k in keys and (not s or s.startswith("scene.") and s[6:] in _SCENES))
    picture = set(_FIELD_MAP) | {"language", "render_mode", "camera", "console"}
    fallback = {k: ("on" if v else "off") if isinstance(v, bool) else str(v or "default")
                for k, v in existing_graphics.items() if k in _PICTURE and isinstance(v, (str, bool))}
    merge_ini("settings", paths.shared_settings, source("shared"),
              lambda s, k: k in picture and k not in existing_graphics and
              s in ("", "picture", "display", "graphics", "system", "game"), fallback)
    merge_ini("settings", paths.shared_settings.with_name("menu_style.ini"), source("menu"),
              lambda s, k: k in picture | {"theme", "accent", "menu_style", "ui_size", "contrast"} and not s)
    trainer_default = paths.bundle / "runtime/Larp/mods/ghst-trainer.example.ini"
    trainer_keys = set(_Ini(_bytes(trainer_default)).values()) | {("trainer", "menu_side")}
    merge_ini("trainer", paths.player_for_engine("larp", "nvidia") / "mods/ghst-trainer.ini",
              source("trainer"), lambda s, k: (s, k) in trainer_keys)
    darner_config = darner.DarnerSettings(paths)
    menu_keys = {row[0].lower() for row in darner._MENU_KEYS.values()} | {
        row[0].lower() for row in darner._MOUSE.values()} | {
        "darner_menu_res", "darner_menu_s_res", "darner_menu_s_out", "darner_menu_preset"}
    merge_ini("settings", darner_config.file, source("darnerMenu"), lambda s, k: not s and k in menu_keys)
    bind_keys = {k.lower() for k in darner._BINDINGS}
    merge_ini("controls", darner_config.bindings, source("darnerBindings"), lambda s, k: not s and k in bind_keys)
    if any(_signature(path) != sig for path, sig in signatures.items()):
        raise ValueError("原设置正在变化，稍后可重新接续。")
    return edits


def merge_player_settings(paths, found, notes=None):
    edits = _player_settings(paths, found, notes if notes is not None else [])
    _commit([(dest, old, new) for _, dest, old, new in edits])
    return [category for category, _, _, _ in edits]


def _save_slot(rel):
    # XGameSave versions and manifest files belong together in one container.
    parts = Path(rel).parts
    version = next((i for i, part in enumerate(parts[:-1]) if re.fullmatch(r"v\d+", part, re.I)), None)
    return parts[:version] if version is not None and version > 0 else parts[:-1]


def merge_active_saves(paths, source, *, publish_guard=None):
    """Publish whole missing containers, keeping every populated Club slot."""
    from .library import _safe_name
    from .previous_install import _disk_manifest, committed_save_files, _MAX_SAVE_ITEMS
    src, dest = _absolute(source), _absolute(paths.saves)
    if src == dest or src in dest.parents or dest in src.parents:
        return 0
    guard = publish_guard or Library(paths).launch_guard
    def entries_in(folder):
        files = {}
        for item, sig in _walk(folder):
            if sig is not None:
                if len(files) >= _MAX_SAVE_ITEMS:
                    raise ValueError("旧存档目录中的文件过多，已停止导入。")
                rel = item.relative_to(src).as_posix()
                if _safe_name(rel):
                    files[rel] = sig
        valid = committed_save_files(files, read_manifest=lambda rel: _disk_manifest(src, rel))
        return {Path(rel): val for rel, val in valid.items()}

    groups = {}
    for rel, sig in entries_in(src).items():
        slot = _save_slot(rel)
        if slot:
            groups.setdefault(slot, {})[rel] = sig
    copied = 0
    for slot, entries in groups.items():
        target = _absolute(dest.joinpath(*slot))
        if target.exists() and any(info is not None for _, info in _walk(target)):
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".club-save-import-") as tmp:
            staging = Path(tmp) / "incoming"
            staging.mkdir()
            for rel, sig in entries.items():
                item = src / rel
                to = staging / rel.relative_to(Path(*slot))
                to.parent.mkdir(parents=True, exist_ok=True)
                if _signature(item) != sig:
                    raise ValueError("原存档正在变化，稍后再试。")
                shutil.copy2(item, to)
                if _digest(to) != _digest(item) or _signature(item) != sig:
                    raise ValueError("原存档正在变化，稍后再试。")
            if entries_in(src.joinpath(*slot)) != entries:
                raise ValueError("原存档正在变化，稍后再试。")
            # Slow reads and verification never hold the launch lock. A player
            # who skipped the import while copying must not receive a late slot.
            with guard():
                _absolute(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if any(info is not None for _, info in _walk(target)):
                        continue
                    # Empty directories may have been created on the first game run.
                    for folder, _, _ in os.walk(target, topdown=False):
                        Path(folder).rmdir()
                staging.rename(target)
                copied += len(entries)
    return copied


def import_previous_backups(paths, candidates):
    """Convert old active-save snapshots into restorable library backups, never active slots."""
    from .library import _safe_name, _stream
    from .previous_install import committed_save_files
    count = 0
    for row in candidates:
        if not isinstance(row, dict) or row.get("format") != "xgamesave":
            continue
        source = _absolute(row["path"])
        signature = _signature(source)
        if signature[0] > 2 * 1024 ** 3:
            continue
        created = datetime.fromtimestamp(signature[1] / 1e9, timezone.utc)
        stamp = created.strftime("%Y%m%dT%H%M%S%fZ")
        dest = _absolute(paths.backups / ("manual-" + stamp + "-" + _digest(source)[:12] + ".zip"))
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(source) as original:
            members = original.infolist()
            if len(members) > 10000 or sum(i.file_size for i in members) > 4 * 1024 ** 3:
                continue
            rows, folded = {}, set()
            for info in members:
                name = info.filename.rstrip("/")
                mode = stat.S_IFMT(info.external_attr >> 16)
                if (not _safe_name(name) or name.casefold() in folded or info.flag_bits & 1 or
                        mode not in (0, stat.S_IFREG, stat.S_IFDIR) or
                        info.external_attr & 0x400 or info.file_size > 256 * 1024 ** 2):
                    rows = {}
                    break
                folded.add(name.casefold())
                if name.startswith("saves/") and not info.is_dir():
                    rows[name[6:]] = info
            selected = committed_save_files({n: (info.file_size, 0) for n, info in rows.items()},
                                            read_manifest=lambda rel: original.read(rows[rel]))
            rows = {n: rows[n] for n in selected}
            expected = sum(info.file_size for info in rows.values())
            if not rows:
                continue
            if shutil.disk_usage(dest.parent).free < expected:
                raise OSError("磁盘空间不足以保存历史存档备份。")
            # A deterministic destination also makes an interrupted import idempotent.
            with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".club-history-") as folder:
                target = Path(folder) / "incoming.zip"
                files, directories = {}, {}
                with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as out:
                    for name, info in rows.items():
                        with original.open(info) as inp, out.open("data/" + name, "w", force_zip64=True) as stream:
                            size, digest = _stream(inp, stream)
                        if size != info.file_size:
                            raise ValueError("原存档备份在读取期间发生变化。")
                        mtime = int(datetime(*info.date_time).timestamp() * 1e9)
                        files[name] = {"size": size, "mtime": mtime, "sha256": digest}
                        for parent in PurePosixPath(name).parents:
                            if parent.parts:
                                directories[parent.as_posix()] = max(directories.get(parent.as_posix(), 0), mtime)
                    out.writestr("manifest.json", _json_bytes(
                        {"format": "GTA6Club/saves/1", "files": files, "dirs": directories}), zipfile.ZIP_STORED)
                if _signature(source) != signature:
                    raise ValueError("原存档备份在读取期间发生变化。")
                if not dest.exists():
                    target.rename(dest)
                    count += 1
    return count


def _inventory(paths, source):
    source = _absolute(source)
    source_config = _absolute(source/"hub-config.json")
    if not source_config.is_file():
        raise ValueError("这个目录没有旧版游戏配置。")
    old = _object(source_config)
    kernel = _absolute(source/"kernels"/"larp")
    if not kernel.is_dir():
        raise ValueError("没有找到可迁移的 LARP 玩家配置。")
    def disjoint(a,b):
        if a==b or a in b.parents or b in a.parents:
            raise ValueError("原资料目录必须独立于新的玩家资料和程序目录。")
    disjoint(source.resolve(), paths.storage.resolve())
    config = {}
    game = _old_path(old.get("game_dir"), source, None)
    if game is not None:
        config["game_dir"] = str(game)
    if isinstance(old.get("cheat_menu_enabled"), bool):
        config["cheat_menu_enabled"] = old["cheat_menu_enabled"]
    files = {"launcher.json": (source_config, _signature(source_config), _json_bytes(config))}
    dirs = set()
    def add(path, rel, transform=None):
        _absolute(path)
        if path.exists():
            signature = _signature(path)
            files[rel] = (path, signature, transform(path) if transform else None)
    def graphics(path):
        obj = _object(path)
        return _json_bytes({k:v for k,v in obj.items() if k in _GRAPHICS})
    add(kernel/"larp-hub-settings.json","settings/graphics.json",graphics)
    add(source/"bindings-profiles.json","settings/profiles.json",lambda p: _profile_contents(paths, p))
    add(kernel/"controls.ini","settings/controls.ini")
    data = _old_path(old.get("data_dir"), source, source/"shared"/"data")
    disjoint(data.resolve(),paths.storage.resolve())
    title = _absolute(data/_TITLE)
    allowed = {"settings.ini","menu_style.ini","saves","storage"}
    if title.is_dir():
        for p in title.iterdir():
            if p.name.lower() not in allowed:continue
            _absolute(p)
            if p.name.lower() in {"saves","storage"}:
                dirs.add("data/"+_TITLE+"/"+p.name)
                for item,signature in _walk(p):
                    rel="data/"+_TITLE+"/"+item.relative_to(title).as_posix()
                    if signature is None:dirs.add(rel)
                    else: files[rel]=(item,signature,None)
            elif p.name.lower()=="settings.ini":
                raw=p.read_bytes();ini=_Ini(raw)
                for _,section,key,match in list(ini.entries()):
                    if key.lower()=="pipeline_cache_dir":
                        v=match[4].strip().strip('"')
                        if v and v.lower()!="default":
                            ini.set(section,key,"default")
                add(p,"data/"+_TITLE+"/settings.ini",lambda path:ini.encode())
            else:
                add(p,"data/"+_TITLE+"/"+p.name)
    for name in ("ghst-trainer.ini","ghst-trainer-vehicles.txt"):
        add(kernel/"mods"/name,"player/Larp/mods/"+name)
    return files, dirs


def _digest(path):
    digest=hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):
            digest.update(block)
    return digest.hexdigest()


def transfer_previous(paths, source, *, apply=False):
    """Explicit developer tool for migrating player settings and saves only."""
    source = _absolute(source)
    files, dirs = _inventory(paths, source)
    destination = paths.storage
    conflict = destination.exists() and (not destination.is_dir() or any(destination.iterdir()))
    save_files=[item for key,item in files.items() if key.startswith("data/"+_TITLE+"/saves/")]
    result={"gameDirectory":json.loads(files["launcher.json"][2]).get("game_dir"),
            "saveFiles":len(save_files),"saveBytes":sum(f[1][0] for f in save_files),
            "destination":str(destination),"destinationInUse":bool(conflict),"imported":False}
    if not apply: return result
    # A startup holds this same lock until the game is visible in the process table.
    with Library(paths).launch_guard():
        _absolute(paths.local); _absolute(destination)
        if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
            raise ValueError("GTA 6 Club 的目标目录已有资料，请保留现有内容。")
        expected=sum(len(content) if content is not None else sig[0] for _,sig,content in files.values())
        destination.parent.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(destination.parent).free < expected:
            raise ValueError("可用空间不足以独立保存导入的资料。")
        with tempfile.TemporaryDirectory(dir=destination.parent,prefix=".club-import-") as scratch:
            staging=Path(scratch)/"library"
            staging.mkdir()
            for rel in sorted(dirs):
                (staging/rel).mkdir(parents=True,exist_ok=True)
            for rel,(old,sig,content) in files.items():
                dest=staging/rel;dest.parent.mkdir(exist_ok=True,parents=True)
                if _signature(old)!=sig:
                    raise ValueError("原文件正在变化，请退出游戏后重试。")
                if content is None:
                    shutil.copy2(old,dest)
                    if _digest(old)!=_digest(dest):
                        raise ValueError("复制的内容未能通过校验，请重试。")
                else:dest.write_bytes(content)
            latest, latest_dirs = _inventory(paths, source)
            if files!=latest or dirs!=latest_dirs:
                raise ValueError("迁移期间原资料发生变化。请在原程序停止写入后重试。")
            # Verify no other app instance created its own data since the initial check.
            if destination.exists():
                destination.rmdir()
            staging.rename(destination)
    return {**result,"imported":True}

