"""Manage the official Worldsmith trainer through the engines' native mod folders."""

import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from .online_updates import sole_cnb

from .fidelityfx import _ordinary, _valid
from .mods import Mods, _linked
from .paths import atomic_bytes, read_json, update_json
from .runtime import _operation, game_running
from .settings import _bytes, _commit
from .worldsmith_language import (ensure_worldsmith_language, restore_shared_edits, shared_key_edits,
                                  worldsmith_first_person, worldsmith_key_plan, worldsmith_preferences)


VERSION = "v2026.12.09"
FILENAME = "worldsmith.dll"
SIZE = 13206016
SHA256 = "b2b2f15fec4677bbeb984b124b8ea81c2daef38562c70dd67adc1dfa87231456"
RELEASE = "https://git.gtahub.st/WorldSmith/WorldSmithTrainerVI/releases"
_DOWNLOAD = "https://github.com/worldsmithh/WorldSmithTrainerVI/releases/download/" + VERSION + "/" + FILENAME
_SOURCES = (
    (_DOWNLOAD, {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}),
    ("https://gh-proxy.com/" + _DOWNLOAD, {"gh-proxy.com"}),
    ("https://api.github.com/repos/worldsmithh/WorldSmithTrainerVI/releases/assets/852370028",
     {"api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}),
)


def _check_paths(*paths):
    for path in paths:
        if any(_linked(part) for part in (path, *path.parents)):
            raise ValueError("Worldsmith 文件夹包含链接，请检查实际目录。")


def _verify(data):
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Worldsmith 文件与作者的发行校验不符。")
    return data


def _download():
    for url, allowed in _SOURCES:
        request = Request(url, headers={"User-Agent": "GTA6Club-Worldsmith", "Accept": "application/octet-stream"})
        try:
            with urlopen(request, timeout=12) as stream:
                final = urlsplit(stream.geturl())
                if final.scheme == "https" and final.hostname in allowed:
                    return _verify(stream.read(SIZE + 1))
        except (OSError, URLError, HTTPException, ValueError):
            continue
    raise ValueError("暂时无法获取 Worldsmith，请重试或选择作者发布的 worldsmith.dll。")


class Worldsmith:
    def __init__(self, paths):
        self.paths = paths
        self.record = paths.local / "mod-library" / "worldsmith.json"
        self.shared_keys = self.record.with_name("worldsmith-darner-keys.json")

    @property
    def selected(self):
        from .component_store import active
        return active(self.paths, "worldsmith")

    @property
    def spec(self):
        selected = self.selected
        if selected:
            item = selected["files"][FILENAME]
            return item["bytes"], item["sha256"]
        return SIZE, SHA256

    @property
    def bundled(self):
        selected = self.selected
        if selected:
            return selected["root"] / FILENAME
        from .component_store import previous_asset
        return previous_asset(self.paths, "runtime/Extensions/worldsmith/" + FILENAME, {"bytes": SIZE, "sha256": SHA256})

    @property
    def package(self):
        return self.paths.local / "mod-library/packages" / (self.spec[1] + ".blob")

    def _verified_bytes(self, data):
        if (len(data), hashlib.sha256(data).hexdigest()) != self.spec:
            raise ValueError("Worldsmith 文件未通过版本校验。")
        return data

    def _scope(self, engine, variant):
        if engine in ("vodka", "darner"):
            return engine
        if engine == "larp":
            variant = variant or self.paths.selected_larp_variant
            if variant in ("amd", "nvidia"):
                return "larp-" + variant
        raise ValueError("请选择可用的 LARP 或 Darner 内核。")

    def _home(self, key):
        if key in ("vodka", "darner"):
            return self.paths.player_for_engine(key)
        return self.paths.player_for_engine("larp", key[5:])

    def _homes(self, key):
        home = self._home(key)
        return (home, home / "native") if key == "darner" else (home,)

    def _data(self, key):
        if key in ("vodka", "darner", "larp-amd"):
            return self._home(key) / "profile" / "worldsmith"
        return self.paths.player / "profile" / "worldsmith"

    def _enabled(self, key):
        return read_json(self.record, {}).get(key) is True

    def _key_plan(self, key):
        engine = key if key in ("vodka", "darner") else "larp"
        home = self._home(key)
        ghst_enabled = Mods(self.paths).trainer_enabled()
        first_person = {worldsmith_first_person(self._data(key), legacy_dir=folder / "mods" / "worldsmith")
                        for folder in self._homes(key)} if engine == "darner" and ghst_enabled else set()
        return worldsmith_key_plan(self.paths, engine, key[5:] if engine == "larp" else None,
                                   home, ghst_enabled=ghst_enabled, first_person=first_person)

    @staticmethod
    def _conflict():
        return "现有内核、游戏键位和 GHST 占用了可选功能键。Worldsmith 需要两个单独的空闲功能键。"

    def enabled(self, engine, variant=None):
        key = self._scope(engine, variant)
        return self._enabled(key) and not self._key_plan(key)["conflict"]

    def item(self, engine, variant=None):
        key = self._scope(engine, variant)
        home = self._home(key)
        ready = _valid(self.package, self.spec)
        bundled = _valid(self.bundled, self.spec)
        note = ""
        try:
            plan = self._key_plan(key)
            preferences = worldsmith_preferences(self._data(key), legacy_dir=home / "mods" / "worldsmith",
                                                 engine=None if plan["conflict"] else engine, reserved=plan["reserved"])
            if plan["conflict"]:
                note = self._conflict()
        except (OSError, ValueError):
            preferences = {"language": "unknown", "hotkey": "", "actionHotkey": "", "firstPersonHotkey": ""}
            plan = {"conflict": True, "changes": []}
            note = "请检查无法读取的游戏或修改器键位配置。"
        hotkey = preferences["hotkey"]
        detail = (f"{hotkey} 打开菜单，{preferences['actionHotkey']} 执行提示，"
                  f"第一人称键：{preferences['firstPersonHotkey']}。" if hotkey and not plan["conflict"] else "")
        return {"id": "worldsmith", "name": "Worldsmith 中文修改器", "version": (self.selected or {}).get("version", VERSION), "kind": "修改器",
                "author": "worldsmith by worldsmithh · 美术 Cavs", "license": "GPL-3.0-or-later",
                "source": RELEASE, "description": detail + "可换装、收藏载具和管理装备，支持简体中文。" + note,
                "bundled": bundled, "installed": ready, "enabled": self._enabled(key) and not plan["conflict"],
                "canInstall": not (ready or bundled),
                "canToggle": (ready or bundled) and not game_running() and not plan["conflict"], **preferences,
                "needsKeyPlan": plan["conflict"], "keyConflict": note if plan["conflict"] else "",
                "canApplySharedKeys": (ready or bundled) and bool(plan["changes"]) and not self.shared_keys.exists(),
                "canRestoreSharedKeys": engine == "darner" and self.shared_keys.is_file(),
                "sharedKeyChanges": [{k: row[k] for k in ("action", "from", "to")} for row in plan["changes"]],
                "bytes": self.spec[0], "engine": engine}

    def install(self, engine, variant=None, source=None):
        key = self._scope(engine, variant)
        _check_paths(self.package, self.record)
        if source is not None:
            source = Path(source)
            if not source.is_absolute() or source.suffix.lower() != ".dll" or not _ordinary(source):
                raise ValueError("请选择作者发布的 worldsmith.dll。")
            with source.open("rb") as f:
                data = self._verified_bytes(f.read(self.spec[0] + 1))
        elif _valid(self.package, self.spec):
            return self.item(engine, variant)
        elif self.bundled.exists():
            _check_paths(self.bundled)
            data = self._verified_bytes(self.bundled.read_bytes())
        else:
            # A player may already have the same release from a manual installation.
            candidate = next((p for p in (home / "mods" / FILENAME for home in self._homes(key))
                              if _valid(p, self.spec)), None)
            if not candidate and sole_cnb(self.paths.bundle):
                raise ValueError("请从组件更新安装 Worldsmith，或导入本地 DLL。")
            data = self._verified_bytes(candidate.read_bytes()) if candidate else _download()
        with _operation(self.paths.local):
            if not _valid(self.package, self.spec):
                atomic_bytes(self.package, self._verified_bytes(data))
        return self.item(engine, variant)

    @staticmethod
    def _changed():
        return ValueError("已有同名 Worldsmith 文件与已管理版本不同，原文件已保留。")

    def _write_live(self, target):
        _check_paths(self.package, target)
        if not _valid(self.package, self.spec):
            _check_paths(self.bundled)
            if not _valid(self.bundled, self.spec):
                raise ValueError("找不到完整的 Worldsmith 组件，请重新取得启动器或添加作者发行的文件。")
            atomic_bytes(self.package, self._verified_bytes(self.bundled.read_bytes()))
        if os.path.lexists(target) and not _valid(target, self.spec):
            raise self._changed()
        if not target.is_file():
            atomic_bytes(target, self._verified_bytes(self.package.read_bytes()))

    def _apply(self, key, enabled, home):
        target = home / "mods" / FILENAME
        _check_paths(target)
        if enabled:
            plan = self._key_plan(key)
            if plan["conflict"]:
                raise ValueError(self._conflict())
            self._write_live(target)
            ensure_worldsmith_language(self._data(key), legacy_dir=home / "mods" / "worldsmith",
                                       engine=key if key in ("vodka", "darner") else "larp", reserved=plan["reserved"])
        elif os.path.lexists(target):
            if not _valid(target, self.spec):
                raise self._changed()
            target.unlink()

    def set_enabled(self, enabled, engine, variant=None):
        if not isinstance(enabled, bool):
            raise ValueError("修改器开关需要开启或关闭。")
        key = self._scope(engine, variant)
        with _operation(self.paths.local):
            if game_running():
                raise ValueError("请退出游戏后再更改 Worldsmith。")
            self._set_enabled(key, enabled)
        return self.item(engine, variant)

    def _set_enabled(self, key, enabled):
        _check_paths(self.record)
        homes = self._homes(key)[:1] if enabled else self._homes(key)
        touched = []
        try:
            for home in homes:
                live = home / "mods" / FILENAME
                # Include the path before staging: saving preferences can fail.
                touched.append((live, _valid(live, self.spec)))
                self._apply(key, enabled, home)
            update_json(self.record, {key: enabled})
        except (OSError, ValueError):
            for live, was_present in reversed(touched):
                if was_present and not os.path.lexists(live):
                    self._write_live(live)
                elif not was_present and _valid(live, self.spec):
                    live.unlink()
            raise

    def apply_shared_keys(self, engine, variant=None):
        key = self._scope(engine, variant)
        if key != "darner":
            raise ValueError("此共用键位方案适用于 Darner。")
        with _operation(self.paths.local):
            if game_running():
                raise ValueError("请退出游戏后再调整修改器热键。")
            _check_paths(self.shared_keys)
            if self.shared_keys.exists():
                raise ValueError("已有共用键位方案，请先还原。")
            plan = self._key_plan(key)
            if not plan["changes"]:
                raise ValueError("没有适用的共用方案，请刷新后查看当前按键。")
            edits, changes = shared_key_edits(plan)
            encoded = json.dumps(changes, ensure_ascii=True).encode("utf-8")
            # Record the affected files before the first change. An interrupted
            # write can be recovered independently for each native home.
            _commit([(self.shared_keys, None, encoded), *edits])
            try:
                self._set_enabled(key, True)
            except (OSError, ValueError):
                self._restore_shared(key)
                raise
        return self.item(engine, variant)

    def _restore_shared(self, key):
        _check_paths(self.shared_keys)
        saved = read_json(self.shared_keys, None)
        if not isinstance(saved, dict) or not saved or not saved.keys() <= {"0", "1"}:
            raise ValueError("没有可还原的共用键位记录。")
        docs = self._key_plan(key)["documents"]
        edits = restore_shared_edits(docs, saved)
        _commit(edits)
        for i, (path, _) in enumerate(docs):
            if str(i) in saved and not saved[str(i)]["existed"] and _bytes(path) == b"":
                path.unlink()
        self.shared_keys.unlink()

    def restore_shared_keys(self, engine, variant=None):
        key = self._scope(engine, variant)
        if key != "darner":
            raise ValueError("此共用键位方案适用于 Darner。")
        with _operation(self.paths.local):
            if game_running():
                raise ValueError("请退出游戏后再还原修改器热键。")
            self._restore_shared(key)
            if self._enabled(key) and self._key_plan(key)["conflict"]:
                self._set_enabled(key, False)
        return self.item(engine, variant)

    def prepare(self, engine, variant=None, home=None):
        # Called with the runtime's existing launch lock. Avoid changing an unmanaged manual
        # installation until the player specifically uses the Worldsmith switch.
        key = self._scope(engine, variant)
        settings = read_json(self.record, {})
        if key in settings:
            if settings[key] is True and self._key_plan(key)["conflict"]:
                for target_home in self._homes(key):
                    self._apply(key, False, target_home)
            else:
                self._apply(key, settings[key] is True, home or self._home(key))
