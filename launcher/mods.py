"""Manage optional local LARP extensions without modifying the game installation."""

import hashlib
from http.client import HTTPException
import json
from pathlib import Path, PureWindowsPath
import re
import stat
import struct
from urllib.error import URLError
from urllib.request import Request, urlopen

from . import mod_scope
from . import component_store, ghst_previews, optional_assets
from .paths import atomic_bytes, read_json, update_json
from .runtime import _bool, _file_hash, _operation, game_running
from . import florinida, protagonist_swap
from . import work_input
from . import mod_archives
from .settings import _bytes, _commit


_VICE_UPSTREAM = "541bb1e1418b3a7304ef6eef2013212945471c87cdb25255be1fff019d39ea2d"
_VICE_ZH_R1 = "8bc3b544499fdef226fc1b6d23e4d369e82393b2584abea319980defc1444f19"
_VICE_ZH_R2 = "b35a72fb082c9dad233020e6f141b392c8d9bbfe8f6f75db5c05e20300ff6653"
_VICE_OFFICIAL_101 = "9e9dcf750f154fc08b53b85cd2fdcf8d98a3ce809f38f20272fb2281a50e2311"
VICETRACK = {
    "id": "vicetrack", "name": "ViceTrack 成就记录", "version": "v1.0.1", "kind": "成就追踪",
    "description": "高清中文版。开启后，在游戏内按 F8 查看 55 项成就及解锁条件。",
    "source": "https://github.com/alonesch/ViceTrack/releases/tag/v1.0.1",
    "author": "Cristian Schmidt", "license": "MIT（软件）",
    "file": "vicetrack.dll", "bundled": "runtime/Larp/bundled-mods/vicetrack.dll", "revision": 1,
    "sha256": "0319ef63f33c480ebe6cf78b014c96d20d342127455ee25bc9c885612d75e731", "size": 428032,
}
_CATALOG = {"vicetrack": VICETRACK}
_GHST = "ghst-trainer.dll"
_MAX_LOCAL_BYTES = 128 * 1024 * 1024
_PLUGIN_EXTENSIONS = {".dll", ".asi"}


def _linked(path):
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _safe_file(name):
    return (isinstance(name, str) and 0 < len(name) <= 180 and PureWindowsPath(name).name == name
            and not PureWindowsPath(name).is_reserved() and name[-1] not in " ."
            and not any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
            and Path(name).suffix.lower() in _PLUGIN_EXTENSIONS)


def _hash(path):
    if not path.is_file() or _linked(path):
        return None
    s = path.stat()
    return _file_hash(str(path), s.st_size, s.st_mtime_ns)


def _ordinary_location(path):
    return not any(_linked(part) for part in (path, *path.parents))


def _local_summary(item):
    """Read display fields only. Never rewrite receipts or weaken file validation."""
    row = {}
    for key in ("name", "version", "kind", "description", "source", "author", "license"):
        value = item.get(key)
        if isinstance(value, str):
            row[key] = re.sub(r"[\ud800-\udfff]", "\ufffd", value)
    if not row.get("name"):
        row["name"] = item["file"]
    size = item.get("size")
    row["bytes"] = size if type(size) is int and 0 <= size <= 2**53 - 1 else None
    return row


def _local_files(item):
    return {item["file"]: item["sha256"], **item.get("resources", {})}


def _valid_resources(item, key):
    values = item.get(key, {})
    return isinstance(values, dict) and len(values) <= mod_archives.MAX_COUNT and all(
        component_store.safe_path(n) and n.casefold() != item["file"].casefold()
        and Path(n).suffix.casefold() in _PLUGIN_EXTENSIONS | mod_archives.DATA
        and isinstance(d, str) and component_store.HEX.fullmatch(d) for n, d in values.items())


def _native_dll(head):
    if len(head) < 64 or head[:2] != b"MZ":
        return False
    offset = struct.unpack_from("<I", head, 60)[0]
    if offset < 64 or offset + 26 > len(head) or head[offset:offset+4] != b"PE\0\0":
        return False
    machine, sections = struct.unpack_from("<HH", head, offset+4)
    opt_size, flags, fmt = struct.unpack_from("<HHH", head, offset+20)
    return machine == 0x8664 and 0 < sections <= 96 and opt_size >= 112 and flags & 0x2000 and fmt == 0x20b


def _download(item):
    """Only authored release endpoints and the published length/digest are accepted."""
    message = ""
    endpoints = [item["api"], item["url"]]
    for url in endpoints:
        try:
            req = Request(url, headers={"User-Agent": "GTA6Club-Mods", "Accept": "application/octet-stream"})
            with urlopen(req, timeout=12) as stream:
                data = stream.read(item["size"] + 1)
            if len(data) == item["size"] and hashlib.sha256(data).hexdigest() == item["sha256"]:
                return data
            message = "下载内容与作者公布的 SHA-256 不符"
        except (OSError, URLError, HTTPException) as exc:
            message = str(exc)
    raise ValueError("下载失败，请稍后重试：" + message)


def merge_preferences(suffix, base, current, incoming):
    """Update untouched defaults, preserving edited values. Unknown formats stay intact."""
    if suffix not in {".json",".ini"} or max(map(len,(base,current,incoming)))>1024*1024:
        return current
    import configparser, io
    try:
        if suffix==".json":
            original,actual,fresh=(json.loads(b.decode("utf-8-sig")) for b in (base,current,incoming))
            def merge(a,b,c):
                if type(a) is not type(b) or type(b) is not type(c):
                    raise ValueError
                if b==a:return c
                if isinstance(b,dict):
                    if any(k not in c and (k not in a or v!=a[k]) for k,v in b.items()):
                        raise ValueError
                    for key in a.keys()&c.keys():
                        if key in b:c[key]=merge(a[key],b[key],c[key])
                        else:c.pop(key,None)
                    if any(k not in a and v!=c[k] for k,v in b.items()):raise ValueError
                    return c
                return b
            output=json.dumps(merge(original,actual,fresh),ensure_ascii=False,indent=2,allow_nan=False)+"\n"
        else:
            def parse(buf):
                config=configparser.ConfigParser(interpolation=None)
                config.optionxform=str
                config.read_string(buf.decode("utf-8-sig"))
                if config.defaults():raise ValueError
                return config
            original,actual,fresh=map(parse,(base,current,incoming))
            for section in actual.sections():
                for key,value in actual[section].items():
                    if value!=original.get(section,key,fallback=None):
                        if not fresh.has_option(section,key):return current
                        fresh.set(section,key,value)
            buffer=io.StringIO()
            fresh.write(buffer,space_around_delimiters=False)
            output=buffer.getvalue()
        return output.encode("utf-8-sig" if current.startswith(b"\xef\xbb\xbf") else "utf-8")
    except (ValueError,UnicodeError,configparser.Error,TypeError,RecursionError):
        return current


class Mods:
    def __init__(self, paths):
        self.paths = paths
        self.root = component_store.compatible_larp(paths)
        self.library = paths.local / "mod-library"
        self.registry = self.library / "mods.json"

    @property
    def active(self):
        return self.paths.mods_dir

    def _vice_source(self, install=False):
        folder = optional_assets.folder(self.paths, "vicetrack", install=install)
        path = folder / VICETRACK["file"]
        spec = {"bytes": VICETRACK["size"], "sha256": VICETRACK["sha256"]}
        return path if _ordinary_location(path) and component_store.matches(path, spec) else None

    def _vice_known(self):
        return {_VICE_UPSTREAM, _VICE_ZH_R1, _VICE_ZH_R2, _VICE_OFFICIAL_101, VICETRACK["sha256"]} | component_store.known_hashes(
            self.paths, "vicetrack", VICETRACK["file"])

    def _vice_files(self, item):
        """Follow the three directories in LARP's normal mod search order."""
        folders = (self.active, self.paths.runtime_home / "bin/mods", self.paths.runtime_profile / "larp/mods")
        files = [folder / item["file"] for folder in folders]
        return {path: _hash(path) if _ordinary_location(path) else None for path in files
                if path.exists() or path.is_symlink()}

    def tracker_key(self):
        path = self.paths.runtime_profile / "ViceTrack/atalho.txt"
        try:
            if _ordinary_location(path) and path.is_file() and path.stat().st_size <= 32:
                key = path.read_text("utf-8-sig").strip().upper()
                if re.fullmatch(r"F0*(?:[1-9]|1[0-2])", key):
                    return "F" + str(int(key[1:]))
        except (OSError, UnicodeError):
            pass
        return "F8"

    def tracker_enabled(self, state=None):
        """Match the extension list, including installations made before the registry."""
        if state is None:
            state = self._state()
        if "vicetrack" in state["catalog"]:
            return self._enabled(state, "vicetrack")
        digest = next(iter(self._vice_files(VICETRACK).values()), None)
        return bool(digest and digest in self._vice_known())

    def _apply_vicetrack(self, item, enabled):
        live = self._vice_files(item)
        known = self._vice_known()
        candidates = list(live) or [self.active / item["file"]]
        for path in candidates:
            if (path in live and live[path] not in known) or not _ordinary_location(path):
                raise ValueError("同名成就插件由玩家自行安装或修改，请先核对原文件：" + str(path))
        if not enabled:
            for path, digest in live.items():
                cached = self._blob(digest)
                if digest != item["sha256"] and _ordinary_location(cached) and _hash(cached) != digest:
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != digest:
                        raise ValueError("成就记录文件已更改，请重试。")
                    atomic_bytes(cached, data)
        source = self._vice_source() if enabled else None
        if enabled and source is None and not (self.paths.bundle / item["bundled"]).exists():
            if live and all(digest == item["sha256"] for digest in live.values()):
                return
            source = self._vice_source(install=True)
        if enabled and source is None:
            raise ValueError("内置或下载的成就记录文件损坏，请重新下载。")
        # Reuse manual installations at their original paths so LARP loads the
        # same filename once. Only the DLL changes; ViceTrack's own data stays put.
        for path in candidates:
            self._put_plugin(item["file"], item["sha256"], source, enabled, path=path, previous=known)

    def _state(self):
        state = read_json(self.registry, {})
        for key in ("catalog", "local"):
            state.setdefault(key, {})
            if not isinstance(state[key], dict):
                raise ValueError("本地模组记录格式有误。")
        for ident, item in state["local"].items():
            if (not isinstance(item, dict) or not _safe_file(item.get("file"))
                    or not re.fullmatch(r"local-[a-f0-9]{20}", ident)
                    or not re.fullmatch(r"[a-f0-9]{64}", str(item.get("sha256", "")))
                    or not _valid_resources(item, "resources") or not _valid_resources(item, "previousResources")):
                raise ValueError("本地模组记录损坏。")
        return state

    def _save(self, state):
        atomic_bytes(self.registry, (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def _blob(self, digest):
        return self.library / "packages" / (digest + ".blob")

    def trainer_enabled(self):
        return _bool(read_json(self.paths.config_json, {}).get("cheat_menu_enabled", False))

    def _preview_directory(self, directory):
        if directory is not None:
            return Path(directory)
        if self.paths.selected_engine == "darner":
            return self.paths.player_for_engine("darner") / "mods"
        return self.active

    def trainer_preview_status(self, directory=None):
        return ghst_previews.status(self._preview_directory(directory), self.trainer_enabled())

    def start_trainer_previews(self, directory=None, retry=False):
        return ghst_previews.start(self.paths, self._preview_directory(directory), self.trainer_enabled(),
                                   self._blob(ghst_previews.RELEASE["sha256"]), retry=retry)

    def _trainer_digest(self):
        selected = component_store.active(self.paths, "ghst")
        if selected:
            return selected["files"][_GHST]["sha256"]
        files = read_json(component_store.trainer_root(self.paths) / "manifest.json", {}).get("files", {})
        for key in ("bundled-mods/" + _GHST, "mods/" + _GHST):
            digest = files.get(key, {}).get("sha256", "")
            if re.fullmatch(r"[0-9a-f]{64}", digest):
                return digest
        return None

    def _trainer_sources(self, digest):
        selected = component_store.active(self.paths, "ghst")
        if selected:
            return [selected["root"] / _GHST]
        from .component_deploy import _source, homes
        verified, _ = _source(self.paths, "ghst", None, _GHST)
        return [verified, self.paths.bundle / "runtime/Larp/bundled-mods" / _GHST,
                self.root / "bundled-mods" / _GHST, self.root / "mods" / _GHST, self._blob(digest),
                *(home / "mods" / _GHST for home in homes(self.paths))]

    def trainer_ready(self):
        digest = self._trainer_digest()
        return bool(digest and any(p.is_file() and _ordinary_location(p) and _hash(p) == digest
                                   for p in self._trainer_sources(digest)))

    def _optional(self, state):
        return {**_CATALOG, **state["local"]}

    def _enabled(self, state, ident):
        if ident == "ghst":
            return self.trainer_enabled()
        if ident in _CATALOG:
            return bool(state["catalog"].get(ident))
        return bool(state["local"][ident].get("enabled"))

    def _external(self, reserved):
        from . import club_addons, dlss5, menyoo, radio_tools, visual_packages
        entries = []
        folders = [self.active, self.paths.runtime_home / "bin" / "mods"]
        vodka = self.paths.selected_engine == "vodka"
        from . import story_packs
        story = mod_scope.current(self.paths) in mod_scope.SUPPORTED
        owned = story_packs.owned_mod_files(self.paths) if story else {}
        if not vodka:
            folders.append(self.paths.runtime_profile / "larp" / "mods")
        for directory in folders:
            if not directory.is_dir() or _linked(directory):
                continue
            for path in directory.iterdir():
                if story:
                    if path in owned and component_store.ordinary(path) and _hash(path)==owned[path]:
                        continue
                    if (path.name.casefold() in ("zombiemode.asi", "vicehook.dll")
                            and club_addons.enabled(self.paths) and directory == radio_tools._target(self.paths)
                            and _hash(path) in (club_addons.HOST_HASH, club_addons.undead_files.PREVIOUS["mods/ZombieMode.asi"][1], club_addons.undead_files.PREVIOUS["mods/ViceHook.dll"][1], club_addons.addon_files.UNDEAD["mods/ZombieMode.asi"][1], club_addons.undead_files.FILES["mods/ZombieMode.asi"][1])):
                        continue
                    if (path == folders[1] / protagonist_swap.DLL and protagonist_swap.loading(self.paths)
                            and protagonist_swap._owned(path)):
                        continue
                    if (path in (self.active / florinida.DLL, self.active / florinida.LIGHTS) and florinida.enabled(self.paths)
                            and (component_store.matches(path, florinida.FILES[path.name]) or
                                 path.name in florinida.PREVIOUS and component_store.matches(path, florinida.PREVIOUS[path.name]))):
                        continue
                if (path.name.casefold() == menyoo.DLL.casefold() and directory == self.active
                        and read_json(menyoo.receipt(self.paths), {}).get("enabled")
                        and _hash(path) in menyoo.TRAINER.values()):
                    continue
                if (path.name.casefold() == radio_tools.ASI.casefold() and radio_tools.radio_active(self.paths)
                        and directory == radio_tools._target(self.paths)
                        and _hash(path) == radio_tools.RADIO_FILES[radio_tools.ASI][1]):
                    continue
                if path.name == dlss5.LOADER and visual_packages.matches(path, dlss5.FILES["ReShade64.dll"]):
                    continue
                if path.name.lower() in ("clubworkinput.asi", "vicehook.dll"):
                    managed = work_input.PLUGIN if path.suffix.lower() == ".asi" else work_input.HOST
                    if _hash(path) == work_input.DIGESTS[managed]:
                        continue
                if (_safe_file(path.name) and path.is_file() and not _linked(path)
                        and (directory != self.active or path.name.lower() not in reserved)):
                    entries.append(path)
        return entries

    def should_load(self):
        from . import club_addons, menyoo, radio_tools
        if (self.paths.selected_engine, self.paths.selected_larp_variant) == club_addons.SCOPE and club_addons.enabled(self.paths):
            return True
        if radio_tools.radio_active(self.paths):
            return True
        if (self.paths.selected_engine, self.paths.selected_larp_variant) == menyoo.SCOPE and read_json(menyoo.receipt(self.paths), {}).get("enabled"):
            return True
        state = self._state()
        opts = self._optional(state)
        if ((self.paths.selected_engine, self.paths.selected_larp_variant) == protagonist_swap.SCOPE
                and (protagonist_swap.loading(self.paths) or florinida.enabled(self.paths))):
            return True
        from . import story_packs
        if mod_scope.current(self.paths) in mod_scope.SUPPORTED and story_packs.selected(self.paths) & {"vice-jobs","vice-wars","companion-pets","homestead","that-rv-life"}:
            return True
        if self.trainer_enabled() or any("file" in item and self._enabled(state, ident) for ident, item in opts.items()):
            return True
        managed = set(state["catalog"]) | set(state["local"])
        known = {_GHST} | {item["file"].lower() for ident, item in opts.items() if ident in managed and "file" in item}
        # If the only DLLs elsewhere are disabled copies, the stock global switch is sufficient.
        return any(p.name.lower() not in known for p in self._external(known))

    def list(self):
        state = self._state()
        busy = game_running()
        ghst = self.trainer_enabled()
        trainer_ready = self.trainer_ready()
        items = [{"id": "ghst", "name": "GHST 中文修改器", "version": "v0.5.3", "kind": "修改器",
                  "description": "简体中文单人游戏修改器，F4 打开菜单。", "author": "GHST Trainer",
                  "source": "https://github.com/ghstace/ghst-trainer/tree/v0.5.3", "license": "GPL-3.0-or-later",
                  "enabled": ghst, "installed": trainer_ready, "bundled": trainer_ready,
                  "canToggle": not busy and (trainer_ready or ghst), "canInstall": False,
                  "previews": self.trainer_preview_status()}]
        selected = component_store.active(self.paths, "ghst")
        if selected:
            items[0].update(version=selected["version"])
            if selected["channel"] != "enhanced":
                items[0].update(name="GHST 修改器", description="F4 打开菜单，语言随所选发行包。")
        reserved = {_GHST}
        reserved.update(n.casefold() for item in state["local"].values() for n in _local_files(item))
        managed_vice_files = set()
        for ident, item in self._optional(state).items():
            builtin = ident in _CATALOG
            if ident != "vicetrack" and "file" in item and (not builtin or ident in state["catalog"]):
                reserved.add(item["file"].lower())
            if builtin:
                row = {k: item[k] for k in ("name", "version", "kind", "description", "source", "author", "license", "requires") if k in item}
                row["bytes"] = item.get("size")
            else:
                row = _local_summary(item)
            enabled = self._enabled(state, ident)
            conflict = False
            bundled = False
            if ident == "vicetrack":
                current = item["sha256"]
                source = self._vice_source()
                bundled = source == self.paths.bundle / item["bundled"]
                row["downloadBytes"] = optional_assets.archives()[ident][1].size
                live = self._vice_files(item)
                running_digest = next(iter(live.values()), None)
                known = self._vice_known()
                managed_vice_files = {p for p, digest in live.items() if digest in known}
                conflict = bool(set(live) - managed_vice_files)
                if ident not in state["catalog"] and running_digest in known:
                    enabled = True
                have = source is not None
                row["language"] = "en" if running_digest in (_VICE_UPSTREAM, _VICE_OFFICIAL_101) else "zh-CN"
                row["hotkey"] = self.tracker_key()
                row["description"] = f"按 {row['hotkey']} 查看 55 项成就。在菜单左下角点「快捷键」可改键。"
                if conflict:
                    row["description"] = "模组目录已有其它版本的成就插件。移走同名文件后可启用 Club 中文版。"
                elif running_digest in known and running_digest != current:
                    row["description"] = "下次启用或启动游戏时会使用高清中文版，沿用现有成就进度。"
                if running_digest in known:
                    reserved.add(item["file"].lower())
            else:
                have = self._local_ready(item) if not builtin else _hash(self._blob(item["sha256"])) == item["sha256"]
            row.update(id=ident, enabled=enabled, installed=have, bundled=bundled,
                       canToggle=(have or ident == "vicetrack" and enabled) and not busy and not conflict,
                       canInstall=builtin and ident != "vicetrack" and not have,
                       local=not builtin)
            items.append(row)
        for p in self._external(reserved):
            if p in managed_vice_files:
                continue
            ident = hashlib.sha256(str(p).casefold().encode()).hexdigest()[:20]
            items.append({"id": "manual-" + ident, "name": p.name, "version": "", "kind": "手动安装",
                          "description": str(p), "source": "", "enabled": True, "installed": True,
                          "canToggle": False, "canInstall": False, "local": True})
        return {"items": items, "running": busy, "folder": str(self.active),
                "rollbackIds": [key for key, entry in state["local"].items() if entry.get("previous")]}

    def install(self, ident):
        item = _CATALOG.get(ident)
        if item is None:
            raise ValueError("没有此模组的下载项。")
        if ident == "vicetrack":
            if self._vice_source(install=True) is None:
                raise ValueError("内置或下载的成就记录文件损坏，请重新下载。")
            return self.list()
        dest = self._blob(item["sha256"])
        if _hash(dest) != item["sha256"]:
            data = _download(item)
            if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError("模组与发布校验值不符。")
            if "file" in item and not _native_dll(data):
                raise ValueError("此资源不是 Windows x64 模组。")
            atomic_bytes(dest, data)
        return self.list()

    def _local_ready(self, item):
        return all(_hash(self._blob(d)) == d for d in _local_files(item).values())

    def local_update_items(self):
        items = []
        for ident, row in self._state()["local"].items():
            summary = _local_summary(row)
            items.append(dict(id=ident, name=summary["name"], version=summary.get("version") or row["sha256"][:10],
                              ready=self._local_ready(row), channel="local",
                              localOnly=True, rollback=bool(row.get("previous"))))
        return items

    def _local_edits(self, old, new):
        before, after = _local_files(old) if old else {}, _local_files(new) if new else {}
        paths = {n.casefold(): n for n in (*before, *after)}
        before = {n.casefold(): d for n, d in before.items()}
        after = {n.casefold(): d for n, d in after.items()}
        preserved = {n.casefold() for row in (old, new) if row for n in row.get("preserved", [])}
        edits = []
        for key, name in paths.items():
            path = component_store.safe_location(self.active / name)
            if path.exists() and not path.is_file():
                raise ValueError("扩展路径已有同名目录：" + str(path))
            current, wanted = _hash(path), after.get(key)
            if current == wanted:
                continue
            native = path.suffix.casefold() in _PLUGIN_EXTENSIONS
            if not native and key in preserved:
                continue
            if current is not None and current != before.get(key):
                if native:
                    raise ValueError("同名扩展由其他程序管理，原文件已保留：" + str(path))
                if wanted and before.get(key) and wanted!=before[key] and path.suffix.lower() in (".json",".ini"):
                    base,latest=self._blob(before[key]),self._blob(wanted)
                    if _hash(base)==before[key] and _hash(latest)==wanted and path.stat().st_size<=1024*1024:
                        snapshot=_bytes(path)
                        if snapshot is None or hashlib.sha256(snapshot).hexdigest()!=current:
                            raise ValueError("扩展设置刚刚变更，请重试。")
                        result=merge_preferences(path.suffix.lower(),base.read_bytes(),snapshot,latest.read_bytes())
                        if result!=snapshot:
                            backup=self.library/"preferences"/current/name
                            edits.extend([(backup,_bytes(backup),snapshot),(path,snapshot,result)])
                continue  # Preserve player-edited resources and settings.
            if wanted is None and path.suffix.casefold() in mod_archives.CONFIG:
                continue
            if wanted and _hash(self._blob(wanted)) != wanted:
                raise ValueError("本地扩展的配套文件缺失，请重新导入：" + name)
            snapshot = _bytes(path)
            if (hashlib.sha256(snapshot).hexdigest() if snapshot is not None else None) != current:
                raise ValueError("扩展文件刚被修改，请重试：" + name)
            edits.append((path, snapshot, self._blob(wanted).read_bytes() if wanted else None))
        return edits

    def _preserve_resources(self, old, new):
        owned = {n.casefold() for n in _local_files(old)} if old and old.get("enabled") else set()
        kept = {n.casefold() for n in (old or {}).get("preserved", [])}
        new["preserved"] = [n for n in new.get("resources", {}) if Path(n).suffix.casefold() not in _PLUGIN_EXTENSIONS
                            and (n.casefold() in kept or n.casefold() not in owned and
                                 component_store.safe_location(self.active / n).exists())]

    def _check_local_paths(self, state, ident, item):
        names = {n.casefold() for n in _local_files(item)}
        for other, row in state["local"].items():
            if other != ident and any(n.casefold() in names for n in _local_files(row)):
                raise ValueError("包内文件与另一个已导入的扩展同名：" + row["name"])
        previous = state["local"].get(ident, {})
        owned = {n.casefold() for n in _local_files(previous)} if previous.get("enabled") else set()
        for name in _local_files(item):
            path = component_store.safe_location(self.active / name)
            if path.exists() and path.suffix.casefold() in _PLUGIN_EXTENSIONS and name.casefold() not in owned:
                raise ValueError("同名模组已手动安装，请先核对原文件：" + str(path))

    def _replace_local(self, state, ident, digest, resources):
        item = state["local"][ident]
        from .continuity import settings
        if ident in settings(self.paths).get("pins",[]):raise ValueError("请先解除版本锁定。")
        if digest == item["sha256"] and resources == item.get("resources", {}):
            return
        if not re.fullmatch(r"[a-f0-9]{64}", str(digest)):
            raise ValueError("找不到完整的本地扩展版本。")
        updated = dict(item, sha256=digest, resources=resources, previous=item["sha256"],
                       previousResources=item.get("resources", {}))
        if not self._local_ready(updated):
            raise ValueError("找不到完整的本地扩展版本。")
        files = _local_files(updated)
        updated["size"] = sum(self._blob(d).stat().st_size for d in files.values())
        updated["version"] = (hashlib.sha256(component_store.canonical(files)).hexdigest() if resources else digest)[:10]
        self._check_local_paths(state, ident, updated)
        self._preserve_resources(item, updated)
        edits = self._local_edits(item, updated) if item.get("enabled") else []
        state["local"][ident] = updated
        edits.append((self.registry, _bytes(self.registry), component_store.canonical(state)))
        _commit(edits)

    def rollback_local(self, ident):
        with _operation(self.paths.local):
            self._require_idle()
            state = self._state()
            item = state["local"][ident]
            self._replace_local(state, ident, item.get("previous"), item.get("previousResources", {}))

    def import_file(self, source, expected=None):
        source = Path(source)
        if source.suffix.casefold() in mod_archives.FORMATS:
            with mod_archives.open_package(source) as (_, archive, entries):
                main, files = mod_archives.local_payload(archive, entries)
                return self.import_files(main, files, expected)
        if not source.is_absolute() or not _safe_file(source.name) or _linked(source) or not source.is_file():
            raise ValueError("请选择 Windows x64 的 .dll 或 .asi 模组文件。")
        if source.stat().st_size > _MAX_LOCAL_BYTES:
            raise ValueError("单个本地模组最大为 128 MB。")
        return self.import_files(source.name, {source.name: source.read_bytes()}, expected)

    def import_files(self, main, files, expected=None):
        from .character_pack import is_character_component
        from .teneight import is_external_plugin
        if not _safe_file(main) or main not in files or sum(map(len, files.values())) > _MAX_LOCAL_BYTES:
            raise ValueError("请选择 128 MiB 以内的 x64 插件包。")
        hashes = {}
        for rel, data in files.items():
            file = Path(rel)
            if not component_store.safe_path(rel) or file.suffix.casefold() not in _PLUGIN_EXTENSIONS | mod_archives.DATA:
                raise ValueError("扩展文件路径或格式无效：" + rel)
            digest = hashes[rel] = hashlib.sha256(data).hexdigest()
            if file.suffix.casefold() not in _PLUGIN_EXTENSIONS:
                continue
            if not _native_dll(data):
                raise ValueError("所选文件不是 Windows x64 动态库：" + rel)
            if is_character_component(file, digest) or file.name.casefold() in protagonist_swap.RESERVED:
                raise ValueError("请在游戏扩展中开启「露西亚 → 曼迪」。")
            if file.name.casefold() == florinida.DLL.casefold():
                raise ValueError("请在游戏扩展中开启「Florinida FR · 巡警执勤」。")
            if is_external_plugin(file, digest):
                raise ValueError("这个文件属于 TenEight 警察巡逻。请选择完整巡逻发行包。")
            if file.name.casefold() in {_GHST, "worldsmith.dll", "menyoodx12.dll", "clubworkinput.asi", "dxgi.dll", "zombiemode.asi",
                                        "xinput1_4.dll", "dinput8.dll", "version.dll"}:
                raise ValueError("这个文件由专用扩展或加载器管理，请选择它的完整发行包：" + rel)
            if len(files) > 1 and any(file.name.casefold() == it["file"].casefold() for it in _CATALOG.values() if "file" in it):
                raise ValueError("包内包含由 Club 单独管理的扩展：" + rel)
        digest = hashes.pop(main)
        name = main.casefold()
        ident = "local-" + hashlib.sha256(name.encode("utf-8")).hexdigest()[:20]
        if expected is not None and ident != expected:
            raise ValueError("请选择该扩展的同名发行文件。")
        for catalog_id, item in _CATALOG.items():
            if item.get("file", "").lower() == name:
                if catalog_id == "vicetrack" and digest in self._vice_known():
                    return dict(self.install(catalog_id), importedId=catalog_id)
                if digest != item["sha256"]:
                    raise ValueError("这个文件名属于内置模组目录，版本校验未通过。")
                atomic_bytes(self._blob(digest), files[main])
                return dict(self.list(), importedId=catalog_id)
        with _operation(self.paths.local):
            self._require_idle()
            state = self._state()
            previous = state["local"].get(ident)
            if expected is not None and not previous:
                raise ValueError("已选的本地扩展已被移除。")
            row = {"name": Path(main).stem, "file": main, "sha256": digest, "resources": hashes,
                   "size": sum(map(len, files.values())), "kind": "本地模组", "source": "", "version": "",
                   "description": "本地导入的扩展，开启后随游戏加载。", "enabled": False}
            self._check_local_paths(state, ident, row)
            for rel, sha in _local_files(row).items():
                blob = component_store.safe_location(self._blob(sha))
                if _hash(blob) != sha:
                    atomic_bytes(blob, files[rel])
            if previous:
                self._replace_local(state, ident, digest, hashes)
                return dict(self.list(), importedId=ident)
            state["local"][ident] = row
            self._save(state)
        return dict(self.list(), importedId=ident)

    @staticmethod
    def _require_idle():
        if game_running():
            raise ValueError("退出游戏后即可更改扩展。")

    def _put_plugin(self, filename, digest, source, enabled, *, path=None, previous=()):
        path = path if path is not None else self.active / filename
        if _linked(path.parent) or _linked(path):
            raise ValueError("模组目录或文件是链接，请先检查实际路径。")
        if not enabled:
            if not path.exists():
                return
            if path.is_file() and _hash(path) in (digest, *previous):
                path.unlink()
                return
            raise ValueError("同名模组文件已由其他程序修改，原文件已保留：" + str(path))
        if _hash(path) == digest:
            return
        if path.exists() and _hash(path) not in previous:
            raise ValueError("mods 目录存在不同的同名文件，原文件已保留：" + str(path))
        if source is None or _hash(source) != digest:
            raise ValueError("模组文件缺失或内容已更改，请重新安装。")
        atomic_bytes(path, source.read_bytes())

    def _toggle_trainer(self, enabled, directory=None):
        digest = self._trainer_digest()
        if not digest:
            if enabled:
                raise ValueError("GHST 版本清单缺失。")
            return
        live = (self.active if directory is None else directory) / _GHST
        if not _ordinary_location(live):
            raise ValueError("GHST 所在目录或文件是链接，请检查实际路径。")
        source = next((p for p in self._trainer_sources(digest) if _ordinary_location(p) and _hash(p) == digest), None)
        if not enabled and source == live and _hash(self._blob(digest)) != digest:
            atomic_bytes(self._blob(digest), live.read_bytes())
        if not enabled and live.is_file() and _hash(live) != digest:
            # Never discard a manually modified trainer when the trainer is disabled.
            if _linked(live):
                raise ValueError("GHST 文件是链接，请先检查实际路径。")
            data = live.read_bytes()
            backup = self.library / "conflicts" / (hashlib.sha256(data).hexdigest() + "-" + _GHST)
            atomic_bytes(backup, data)
            live.unlink()
            return
        self._put_plugin(_GHST, digest, source, enabled, path=live, previous=component_store.known_hashes(self.paths, "ghst", _GHST))

    def _apply(self, state, ident, enabled):
        if ident == "ghst":
            self._toggle_trainer(enabled, self._preview_directory(None))
            if not enabled and self.paths.selected_engine == "darner":
                self._toggle_trainer(False, self.paths.player_for_engine("darner") / "native/mods")
            return
        item = self._optional(state)[ident]
        if ident == "vicetrack":
            self._apply_vicetrack(item, enabled)
            return
        if ident in state["local"]:
            if enabled:
                _commit(self._local_edits(item, item))
            return
        self._put_plugin(item["file"], item["sha256"], self._blob(item["sha256"]), enabled,
                         previous=(item["previous"],) if item.get("previous") else ())

    def set_enabled(self, ident, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("模组开关需要布尔值。")
        with _operation(self.paths.local):
            self._require_idle()
            state = self._state()
            if ident != "ghst" and ident not in self._optional(state):
                raise ValueError("找不到这个可管理的模组。")
            if ident in state["local"]:
                row = state["local"][ident]
                if enabled == row.get("enabled"):
                    return self.list()
                updated = dict(row, enabled=enabled)
                if enabled:
                    self._check_local_paths(state, ident, updated)
                    self._preserve_resources(row, updated)
                    if not self._local_ready(updated):
                        raise ValueError("本地扩展文件不完整，请重新导入。")
                edits = self._local_edits(row if row.get("enabled") else None, updated if enabled else None)
                state["local"][ident] = updated
                edits.append((self.registry, _bytes(self.registry), component_store.canonical(state)))
                _commit(edits)
                return self.list()
            old = self.tracker_enabled(state) if ident == "vicetrack" else self._enabled(state, ident)
            if enabled and ident not in ("ghst", "vicetrack"):
                digest = self._optional(state)[ident]["sha256"]
                if _hash(self._blob(digest)) != digest:
                    raise ValueError("模组缺失或内容已更改，请先安装模组。")
            self._apply(state, ident, enabled)
            try:
                if ident == "ghst":
                    update_json(self.paths.config_json, {"cheat_menu_enabled": enabled})
                elif ident in _CATALOG:
                    state["catalog"][ident] = enabled
                    self._save(state)
                else:
                    state["local"][ident]["enabled"] = enabled
                    self._save(state)
            except Exception:
                if old != enabled:
                    self._apply(state, ident, old)
                raise
        if ident == "ghst" and enabled:
            self.start_trainer_previews(retry=True)
        return self.list()

    def prepare_trainer(self):
        """Stage just the verified bundled trainer for the active LARP variant."""
        self._toggle_trainer(self.trainer_enabled())
        self.start_trainer_previews(self.active)

    def prepare(self):
        """Called under Runtime's launch lock; also honors the saved enable/disable choice."""
        state = self._state()
        ghst = self.trainer_enabled()
        self._toggle_trainer(ghst)
        self.start_trainer_previews(self.active)
        if mod_scope.current(self.paths) in mod_scope.SUPPORTED:
            from . import radio_tools
            protagonist_swap.prepare(self.paths)
            florinida.prepare(self.paths)
            radio_tools.prepare_radio(self.paths)
        managed = {ident: item for ident, item in self._optional(state).items()
                   if ident in state["catalog"] or ident in state["local"]}
        if "vicetrack" not in managed:
            prior = self._vice_known() - {VICETRACK["sha256"]}
            if any(digest in prior for digest in self._vice_files(VICETRACK).values()):
                self._apply_vicetrack(VICETRACK, True)
        for ident in managed:
            self._apply(state, ident, self._enabled(state, ident))
        if self.paths.selected_engine == "vodka" or self.should_load():
            blocked = {_GHST} if not ghst else set()
            blocked.update(item["file"].lower() for ident, item in managed.items()
                           if "file" in item and not self._enabled(state, ident))
            reserved = {_GHST} | {i.get("file", "").lower() for i in managed.values()}
            for path in self._external(set() if self.paths.selected_engine == "vodka" else reserved):
                if path.name.lower() in blocked:
                    raise ValueError("另一个 LARP 模组目录仍有已关闭模组的副本，请先移出：" + str(path))


