"""Recognize TenEight's external release and manage its documented keyboard preferences."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from zipfile import ZipFile

from .darner import DarnerSettings
from .fidelityfx import _valid
from .migration import _absolute
from .paths import atomic_bytes, read_json, update_json
from .runtime import _CORE_NAMES, _file_hash, _operation, _processes
from .settings import _Ini, _bytes, _commit


VERSION = "v0.4.0"
RELEASE_URL = "https://github.com/uknowgreyson23/teneight/releases/latest"
BUNDLE = "runtime/Extensions/teneight/TenEight-v0.4.0.zip"
BUNDLE_SPEC = (69182136, "ae86947d3e25c401a64b7dd9a5e1bc1ca9a9abd998db1595e34cb64cca95c591")
_OWNER = ".gta6club-teneight"
_PARKED = ".club-disabled-ten_eight"
# Read from the author's v0.4.0 ZIP (SHA-256 ae86947d3e25c401a64b7dd9a5e1bc1ca9a9abd998db1595e34cb64cca95c591).
# These Z-ROX modules have a different loading contract from ordinary LARP ASI plugins.
_FILES = {
    "TenEight.exe": (820224, "963855bb58ab9111ba39739dc9870a8240d31a6d01ce7203ea1f70555a79f577"),
    "TenEight.Backup.asi": (325632, "182ae5665c840769d957b638f67688ee699ae78e3e7b9d4c691a9fa85329c6d9"),
    "TenEight.Cad.asi": (295424, "553c8e8c4d782a903ccfcb6c709c8c14e640cef0a3b9fdd161ab6371582a90d4"),
    "TenEight.Detain.asi": (455680, "b312cc035c2fd1e49f396a10d56b06705c669c892484004dff35ead3f317838a"),
    "TenEight.Duty.asi": (256000, "f7b040473a11e34e0ecea34760ba07b6933d8fe9473d0a9daa4f01a6a0a0d0c5"),
    "TenEight.ELS.asi": (476160, "95bd077a765f392ab2beaa390a7539032c882cd168ab35464a40a6d3e00b804e"),
    "TenEight.IdCheck.asi": (526848, "9a1c8065f598ebe98f1e6b36db1b1c8722e05146b7248c17e4eea855d3b10f59"),
    "TenEight.Loadout.asi": (285696, "63fbce28f1e28fd6f416ebc96ac8e69020b50dd9842224267b151286433f4384"),
    "TenEight.Patrol.asi": (340992, "e8e3c0ba995fe2be3e0e87acc8e74bc541ddae53935688aca9434895e039b6b2"),
    "TenEight.Traffic.asi": (307200, "a62fc770d26eca0e93631984443ead7f1d12852e5f21abf8a2eefa615d00e67e"),
    "TenEight.Uniform.asi": (331264, "9ff92e2dcca33da656e7837b6b351af4c514b79aa7eb0c020229a727834a0122"),
}
_ASI_DIGESTS = {digest for name, (_, digest) in _FILES.items() if name.endswith(".asi")}
_ASI_SIZES = {size for name, (size, _) in _FILES.items() if name.endswith(".asi")}
_ASI_NAMES = {Path(name).stem.casefold() for name in _FILES if name.endswith(".asi")}
_BY_ENGINE = {
    "vodka": {"label": "VODKA 兼容性待验证", "detail": "巡逻模式请切换至 Darner。"},
    "darner": {"label": "作者演示过 Darner", "detail": "作者在 Darner 上展示过巡逻。TenEight 使用独立启动器，Club 当前内核的游戏内效果待验证。"},
    "larp": {"label": "LARP 兼容性待验证", "detail": "TenEight v0.4.0 的发行说明列出 VIctory 和 Darner，LARP 的巡逻兼容性仍待验证。"},
}
# Published defaults. Only keys that collide with a Club control are changed.
# The hold-to-flip and hold-to-honk actions must follow their tap keys.
_ACTIONS = {
    "IdCheck": (("keys", "ask_for_id", "I", "查证件"), ("keys", "show_badge", "Shift+I", "出示警徽"),
                ("mod", "flip_key", "I", "翻转证件")),
    "ELS": (("keys", "light_stage", "J", "切换警灯"), ("keys", "interior_light", "Shift+J", "车内灯"),
            ("keys", "all_off", "Ctrl+J", "关闭警灯和警笛"), ("keys", "siren", "G", "警笛"),
            ("keys", "tone_wail", "1", "警笛长鸣"), ("keys", "tone_yelp", "2", "警笛短鸣"),
            ("keys", "tone_phaser", "3", "警笛急鸣"), ("keys", "tone_hilo", "4", "双音警笛"),
            ("keys", "horn", "5", "警用喇叭"), ("mod", "horn_key", "5", "按住鸣笛"),
            ("keys", "pattern", "N", "警灯模式"), ("keys", "panel", "P", "警灯面板"),
            ("keys", "cruise_lights", "Comma", "巡航灯"), ("keys", "indicator_left", "Shift+Comma", "左转向灯"),
            ("keys", "takedowns", "Period", "前照明灯"), ("keys", "indicator_right", "Shift+Period", "右转向灯"),
            ("keys", "scene_lights", "Minus", "侧照明灯"), ("keys", "hazards", "Shift+Minus", "危险警告灯")),
    "Patrol": (("keys", "patrol_car", "K", "呼叫巡逻车"), ("keys", "save_this_car", "Shift+K", "保存巡逻车"),
               ("keys", "repair_car", "Ctrl+K", "修理巡逻车")),
    "Detain": (("keys", "let_go", "L", "放行"), ("keys", "stop_or_detain", "U", "拦停或拘留")),
    "Duty": (("keys", "toggle_duty", "F10", "开始或结束执勤"),),
    "Traffic": (("keys", "ticket", "V", "开罚单"), ("keys", "warning", "Shift+V", "书面警告"),
                ("keys", "pull_over", "T", "拦车")),
    "Cad": (("keys", "where_am_i", "Ctrl+M", "记录巡逻位置"),),
    "Backup": (("keys", "call_backup", "B", "呼叫支援"),),
    "Uniform": (("keys", "copy_uniform", "O", "复制制服"), ("keys", "uniform_on_off", "Ctrl+O", "切换制服"),
                ("keys", "save_my_look", "Shift+O", "保存制服")),
}
_PREFERRED_PAD = {"I": "8", "J": "4", "K": "5", "L": "6", "F10": "0", "M": "2", "V": "3"}
_PAD = tuple("Numpad" + key for key in "0123456789") + (
    "NumpadMultiply", "NumpadDivide", "NumpadDecimal", "NumpadAdd", "NumpadSubtract")
_PAD_ALIASES = {str(i): name for i, name in enumerate(_PAD[:10])}
for _entry, _names in ((_PAD[10], ("*", "multiply", "star")), (_PAD[11], ("/", "divide", "slash")),
                       (_PAD[12], (".", "decimal", "dot")), (_PAD[13], ("+", "add", "plus")),
                       (_PAD[14], ("-", "subtract", "minus"))):
    _PAD_ALIASES.update(dict.fromkeys(_names, _entry))
_KEY_ALIASES = {",": "COMMA", ".": "PERIOD", "-": "MINUS", "OEM_COMMA": "COMMA",
                "OEM_PERIOD": "PERIOD", "OEM_MINUS": "MINUS"}
_HOTKEY_REVISION = 2


def _physical_key(chord):
    # Darner uses NUM0 aliases and TenEight uses Numpad0. Both describe VK_NUMPAD0.
    key = re.sub(r"^(?:(?:ctrl|control|shift|alt)\s*\+\s*)+", "", chord.strip(), flags=re.I)
    if re.fullmatch(r"(?:VK\s+)?0x6[0-9a-f]", key, re.I):
        digit = int(key[-2:], 16)
        if digit <= 0x69:
            return "NUMPAD" + str(digit - 0x60)
        return {0x6A: "NUMPADMULTIPLY", 0x6B: "NUMPADADD", 0x6D: "NUMPADSUBTRACT",
                0x6E: "NUMPADDECIMAL", 0x6F: "NUMPADDIVIDE"}.get(digit, key.upper())
    num = re.fullmatch(r"(?:numpad|num|kp)[ _]?(.*)", key, re.I)
    if num and num[1].casefold() in _PAD_ALIASES:
        return _PAD_ALIASES[num[1].casefold()].upper()
    return _KEY_ALIASES.get(key.upper(), key.upper())


def _regular(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
        return None
    return st


def is_external_plugin(path, digest=None):
    path = Path(path)
    if path.suffix.lower() not in (".asi", ".dll"):
        return False
    if path.stem.casefold() in _ASI_NAMES:
        return True
    if digest is None:
        st = _regular(path)
        if not st or st.st_size not in _ASI_SIZES:
            return False
        digest = _file_hash(str(path), st.st_size, st.st_mtime_ns)
    return digest in _ASI_DIGESTS


def _version(folder):
    # Only recognize the expected whole suite. A VERSION.txt by itself is ambiguous.
    marker = folder / "VERSION.txt"
    st = _regular(marker)
    if not st or st.st_size > 192:
        return None
    raw = marker.read_bytes()
    match = re.fullmatch(rb"(?:\xef\xbb\xbf)?TenEight\s+v(\d{1,4}\.\d{1,4}\.\d{1,4}(?:-[a-z0-9.-]+)?)\s*", raw, re.I)
    if not match:
        return None
    version = "v" + match[1].decode("ascii")
    for name, (size, digest) in _FILES.items():
        path = folder / name
        st = _regular(path)
        if not st or st.st_size <= 0:
            return None
        if version == VERSION and (st.st_size != size or _file_hash(str(path), size, st.st_mtime_ns) != digest):
            return None
    return version


class TenEight:
    def __init__(self, paths):
        self.paths = paths
        self.registry = paths.local / "mod-library" / "teneight.json"
        self._sync_lock = threading.Lock()

    @property
    def selected(self):
        from .component_store import active
        return active(self.paths, "teneight")

    @property
    def version(self):
        return (self.selected or {}).get("version", VERSION)

    @property
    def archive(self):
        selected = self.selected
        if selected:
            return selected["root"] / "teneight.zip"
        from .component_store import previous_asset
        return previous_asset(self.paths, BUNDLE, {"bytes":BUNDLE_SPEC[0], "sha256":BUNDLE_SPEC[1]})

    @property
    def spec(self):
        selected = self.selected
        if selected:
            s = selected["files"]["teneight.zip"]
            return s["bytes"], s["sha256"]
        return BUNDLE_SPEC

    def _bundled(self):
        source = _absolute(self.archive)
        return _valid(source, self.spec)

    def _target(self):
        game = self.paths.game_dir
        if game and _regular(_absolute(game / "game_scarlett_master.exe")):
            return _absolute(game / "mods/ten_eight")
        return None

    def _ours(self, folder):
        if not folder:
            return False
        marker = _absolute(folder / _OWNER)
        info = _regular(marker)
        return bool(info and info.st_size == len(self.spec[1]) and marker.read_bytes() == self.spec[1].encode("ascii"))

    def _prepare_bundle(self, folder):
        parked = folder.with_name(_PARKED)
        if os.path.lexists(folder):
            raise ValueError("巡逻目录已有其他文件，请在巡逻页关联完整安装，或先核对该目录。")
        if os.path.lexists(parked):
            if not self._ours(parked) or _version(parked) != self.version:
                raise ValueError("已停用的巡逻目录有变化，请先核对。")
            parked.rename(folder)
            return
        if not self._bundled():
            raise ValueError("请在「游戏扩展」安装 TenEight 巡逻包，或在「巡逻设置」关联已有安装。")
        # The author's standalone UI and modules must stay together two levels below the title.
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".club-patrol-") as work:
            with _absolute(self.archive).open("rb") as stream:
                digest = hashlib.sha256()
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
                if (stream.tell(), digest.hexdigest()) != self.spec:
                    raise ValueError("巡逻包校验失败，请在「组件更新」重新下载或导入原版 ZIP。")
                stream.seek(0)
                with ZipFile(stream) as archive:
                    # Only the pinned, unmodified upstream archive reaches this private staging directory.
                    from .component_payloads import safe_members
                    list(safe_members(archive))
                    archive.extractall(work)
            stage = Path(work) / "ten_eight"
            if _version(stage) != self.version:
                raise ValueError("巡逻包未包含完整的发行文件。")
            (stage / _OWNER).write_bytes(self.spec[1].encode("ascii"))
            stage.rename(folder)

    def set_enabled(self, enabled, engine):
        if engine != "darner" or engine != self.paths.selected_engine:
            raise ValueError("请先选择 Darner 内核再管理巡逻工具。")
        if not isinstance(enabled, bool):
            raise ValueError("请选择开启或关闭巡逻工具。")
        with self._sync_lock, _operation(self.paths.local):
            if _processes(_CORE_NAMES | {"teneight.exe"}):
                raise ValueError("请先退出游戏和 TenEight 后再更改巡逻开关。")
            folder, version = self._location()
            target = self._target()
            if folder and version != self.version:
                raise ValueError("已有其他版本的巡逻工具，请先核对版本。")
            if folder is None and not target:
                raise ValueError("请先在首页选择游戏目录。")
            location = folder or target
            moved = None
            old = read_json(self.registry, {})
            changes = {"directory": str(location), "enabled": enabled}
            if Path(old.get("directory") or ".") != location:
                changes.update(keyRevision=0, assignedKeys=[])
            if enabled and folder is None:
                self._prepare_bundle(target)
                moved = (target, target.with_name(_PARKED))
            elif not enabled and folder is not None and folder == target and self._ours(folder):
                parked = folder.with_name(_PARKED)
                if os.path.lexists(parked):
                    raise ValueError("停用目录已被占用，巡逻文件保留在原位置。")
                folder.rename(parked)
                moved = (parked, folder)
            changes["managed"] = location == target and self._ours(location if enabled else location.with_name(_PARKED))
            try:
                update_json(self.registry, changes)
            except OSError:
                if moved:
                    moved[0].rename(moved[1])
                raise
        self.ensure_associated_keys(engine)
        return self.item(engine)

    def _location(self, selected=None):
        if selected is None:
            state = read_json(self.registry, {})
            saved = state.get("directory") if not state.get("managed") else self._target()
            selected = saved or self.paths.game_dir
        if not isinstance(selected, (Path, str)) or not selected:
            return None, None
        root = _absolute(selected)
        for candidate in (root, root / "ten_eight", root / "mods/ten_eight", root / "mods/TenEight"):
            _absolute(candidate)
            version = _version(candidate)
            if version:
                return candidate, version
        return None, None

    def item(self, engine):
        compatibility = _BY_ENGINE.get(engine)
        if not compatibility:
            raise ValueError("请选择 LARP 或 Darner。")
        try:
            folder, version = self._location()
        except (ValueError, OSError):
            folder, version = None, None
        known = version == self.version
        state = read_json(self.registry, {})
        bundled = self._bundled()
        saved_on = state.get("enabled", bool(state.get("directory")))
        if self._ours(folder):
            saved_on = True
        target = self._target() if engine == "darner" else None
        ready = bundled or known and bool(target or state.get("directory"))
        if not ready and target and not folder:
            parked = target.with_name(_PARKED)
            ready = self._ours(parked) and _version(parked) == self.version
        enabled = bool(ready and known and saved_on) and engine == "darner"
        can_toggle = ready and engine == "darner" and (known or bool(target) and not folder)
        label = ("巡逻工具已就绪" if enabled else "巡逻工具已关闭") if ready else (
            ("已识别作者发行包" if known else "已识别本地版本，待核对") if folder else "未关联本地安装")
        if engine == "darner" and not (folder or target):
            label = "请先在首页选择游戏目录"
        elif target and not ready and not folder:
            label = "可按需下载"
        return {"id": "teneight", "name": "TenEight 警察巡逻", "version": self.version,
                "displayVersion": version or self.version, "installedVersion": version, "installed": bool(folder),
                "associatedPath": str(folder) if folder else "", "engine": engine,
                "compatibility": "external" if engine == "darner" else "unverified",
                "compatibilityLabel": compatibility["label"],
                "description": "穿上制服值勤、拦车查证和开罚单。巡逻使用作者独立的 Z-ROX 环境。",
                "statusLabel": label, "bundled": bundled, "ready": ready, "available": engine == "darner", "hasGame": bool(target),
                "source": RELEASE_URL, "author": "uknowgreyson23", "license": "GPL-3.0-or-later",
                "canInstall": False, "canToggle": can_toggle and not _processes(_CORE_NAMES | {"teneight.exe"}),
                "enabled": enabled, "kind": "巡逻工具"}

    def associate(self, directory, engine=None):
        if not isinstance(directory, (str, Path)) or not directory:
            raise ValueError("请选择已经解压的 TenEight 文件夹。")
        folder, version = self._location(directory)
        if not folder or not version:
            raise ValueError("未识别完整的 TenEight 安装。请选择含 VERSION.txt、TenEight.exe 及巡逻模块的原版目录。")
        selected = engine or self.paths.selected_engine
        with self._sync_lock, _operation(self.paths.local):
            original = read_json(self.registry, {})
            changes = {"directory": str(folder), "enabled": True, "managed": self._ours(folder)}
            if Path(original.get("directory") or ".") != folder:
                changes.update(keyRevision=0, assignedKeys=[])
            update_json(self.registry, changes)
        self.ensure_associated_keys(selected)
        return self.item(selected)

    def open_folder(self):
        folder, _ = self._location()
        if not folder:
            raise ValueError("请先关联本机已安装的 TenEight 目录。")
        os.startfile(str(folder))
        return True

    def open_release(self):
        from .online_updates import sole_cnb
        channel = sole_cnb(self.paths.bundle)
        os.startfile(channel.address.rsplit("/", 1)[0] + "/tag/components" if channel else RELEASE_URL)
        return True

    def _backup(self, folder):
        location = os.path.normcase(os.fspath(folder.resolve()))
        name = hashlib.sha256(location.encode("utf-8")).hexdigest()
        return self.registry.parent / "teneight-keys" / (name + ".json")

    def ensure_associated_keys(self, engine):
        """Once per explicitly associated release, including an existing v0.5.2 test install."""
        if engine != "darner":
            return
        with self._sync_lock:
            try:
                registration = read_json(self.registry, {})
                selected = registration.get("directory")
                if not selected or registration.get("enabled") is False or registration.get("keyRevision") == _HOTKEY_REVISION:
                    return
                with _operation(self.paths.local):
                    latest = read_json(self.registry, {})
                    if (self.paths.selected_engine != engine or latest.get("directory") != selected
                            or latest.get("enabled") is False or latest.get("keyRevision") == _HOTKEY_REVISION):
                        return
                    if _processes(_CORE_NAMES | {"teneight.exe"}):
                        return  # Recheck at the next safe opportunity.
                    folder, version = self._location(selected)
                    if folder and version == self.version:
                        self._apply_defaults(folder)
            except (OSError, ValueError):
                # An unreadable/changed TOML cannot prevent starting Club or a game.
                # The patrol page explains the issue and allows an explicit retry.
                return

    def detail(self, engine):
        self.ensure_associated_keys(engine)
        row = self.item(engine)
        keys = {"canApply": False, "canRestore": False, "summary": "", "changes": []}
        if engine == "darner" and row["installedVersion"] == self.version and read_json(self.registry, {}).get("enabled") is not False:
            try:
                folder = Path(row["associatedPath"])
                backup = self._backup(folder)
                active = _processes(_CORE_NAMES | {"teneight.exe"})
                if active:
                    keys["summary"] = "退出游戏和 TenEight 后即可调整巡逻键位。"
                elif backup.exists():
                    self._restore_edits(folder, read_json(backup, {}))
                    assigned = read_json(self.registry, {}).get("assignedKeys", [])
                    keys.update(canRestore=True, changes=assigned, summary="冲突键已调整，原配置已备份。使用小键盘数字时请开启 Num Lock。")
                else:
                    changes, _ = self._key_plan(folder)
                    keys.update(canApply=bool(changes), changes=changes,
                                summary="可将冲突的巡逻键位改为未占用的小键盘键。" if changes else "当前的巡逻默认键均已避开已有绑定。")
            except (OSError, ValueError) as error:
                keys["summary"] = str(error)
        return {**row, "compatibilityByEngine": _BY_ENGINE, "keys": keys}

    def _key_plan(self, folder):
        # Read the saved Darner bindings and all ten mod key tables before proposing unused keys.
        home = self.paths.player_for_engine("darner")
        darner = DarnerSettings(self.paths)
        bindings = darner._binding_document(_bytes(darner.bindings)).values()
        reserved = {_physical_key(key) for value in bindings.values() for key in value.split(",")}
        # GHST's unmodified F10 is spawn_companion, even if GHST is installed later.
        reserved.add("F10")
        ghst_file = home / "mods/ghst-trainer.ini"
        for _, section, _, pair in _Ini(_bytes(ghst_file)).entries():
            if section == "keys":
                reserved.add(_physical_key(pair[4]))
        # Worldsmith's regular controls use function keys, but its optional
        # first-person binding can be any virtual key, including a numpad digit.
        from .worldsmith_language import worldsmith_preferences
        pref = worldsmith_preferences(home / "profile/worldsmith", legacy_dir=home / "mods/worldsmith")
        reserved.add(_physical_key(pref.get("firstPersonHotkey", "")))
        occupied = set(reserved)
        files = {}
        for binary in _FILES:
            if not binary.endswith(".asi"):
                continue
            name = Path(binary).with_suffix(".toml").name
            raw = _cfg_bytes(folder / name)
            parsed = _Ini(raw)
            values = {}
            for _, section, key, pair in parsed.entries():
                if section != "keys" and not (section == "mod" and key.lower() in ("flip_key", "horn_key")):
                    continue
                ident = section, key.lower()
                if ident in values:
                    raise ValueError("巡逻配置存在重复键位，请先检查 " + name)
                value = pair[4].strip()
                values[ident] = value
                occupied.add(_physical_key(value.strip("'\"")))
            files[name] = (raw, parsed, values)
        assigned, changes, records = {}, [], {}
        for mod, actions in _ACTIONS.items():
            name = "TenEight." + mod + ".toml"
            raw, parsed, values = files[name]
            fields = []
            for section, key, default, label in actions:
                original = values.get((section, key))
                if original is None:
                    raise ValueError("巡逻配置缺少键位 " + name + " / " + key + "，可在目录中查看原配置。")
                if len(original) < 2 or original[0] not in "'\"" or original[-1] != original[0]:
                    raise ValueError("巡逻键位格式无法识别：" + name + " / " + key)
                if original[1:-1].lower() != default.lower():
                    continue
                physical = _physical_key(default)
                if physical not in reserved:
                    continue
                if physical not in assigned:
                    preferred = _PREFERRED_PAD.get(physical)
                    choices = ("Numpad" + preferred, *_PAD) if preferred else _PAD
                    new_key = next((n for n in choices if n.upper() not in occupied), None)
                    if new_key is None:
                        raise ValueError("小键盘已分配给其他操作，可在巡逻配置目录手动改键。")
                    assigned[physical] = new_key
                    occupied.add(new_key.upper())
                modifier, plus, _ = default.rpartition("+")
                value = modifier + plus + assigned[physical]
                changed = original[0] + value + original[-1]
                parsed.set(section, key, changed)
                fields.append([section, key, original, changed])
                changes.append({"action": label, "from": original[1:-1], "to": value})
            if fields:
                after = parsed.encode()
                records[name] = {"before": _sha(raw), "after": _sha(after), "fields": fields}
        return changes, records

    def _require_edit(self):
        if self.paths.selected_engine != "darner":
            raise ValueError("巡逻键位方案适用于 Darner。")
        if _processes(_CORE_NAMES | {"teneight.exe"}):
            raise ValueError("请先退出游戏和 TenEight。")
        folder, version = self._location()
        if not folder or version != self.version:
            raise ValueError("请先关联已核验的 TenEight " + self.version + " 安装目录。")
        return folder

    def apply_camera_safe_keys(self):
        with self._sync_lock, _operation(self.paths.local):
            folder = self._require_edit()
            backup = self._backup(folder)
            if backup.exists():
                raise ValueError("已有巡逻键位备份，请先还原。")
            if not self._apply_defaults(folder):
                raise ValueError("当前没有冲突的默认巡逻键。")
        return self.detail("darner")

    def _apply_defaults(self, folder):
        backup = self._backup(folder)
        previous = read_json(backup, {})
        if previous:
            self._restore_edits(folder, previous)  # Refuse to replace a user-edited setup.
        changes, records = self._key_plan(folder)
        edits = []
        for name, record in records.items():
            path = folder / name
            raw = _cfg_bytes(path)
            if _sha(raw) != record["before"]:
                raise ValueError("巡逻配置刚有变化，请刷新后再试。")
            parsed = _Ini(raw)
            for section, key, _, changed in record["fields"]:
                parsed.set(section, key, changed)
            edits.append((path, raw, parsed.encode()))
            prior = previous.get("files", {}).get(name)
            if prior and record["before"] != prior["before"]:
                # A retry may see the older applied layout if the extended
                # journal was stored before changes reached these TOMLs.
                record["baseline"] = record["before"]
                record["before"] = prior["before"]
                current = parsed.values()
                updated = {(s, k) for s, k, _, _ in record["fields"]}
                kept = [field for field in prior["fields"] if tuple(field[:2]) not in updated
                        and current.get(tuple(field[:2])) == field[3]]
                record["fields"] = kept + record["fields"]
        all_records = {**previous.get("files", {}), **records}
        if all_records:
            journal = {"version": self.version, "files": all_records}
            atomic_bytes(backup, json.dumps(journal, ensure_ascii=False).encode("utf-8"))
            _commit(edits)
        assigned = []
        for mod, actions in _ACTIONS.items():
            labels = {(section, key): label for section, key, _, label in actions}
            row = all_records.get("TenEight." + mod + ".toml", {})
            for section, key, before, after in row.get("fields", []):
                assigned.append({"action": labels[(section, key)], "from": before[1:-1], "to": after[1:-1]})
        update_json(self.registry, {"directory": str(folder), "keyRevision": _HOTKEY_REVISION, "assignedKeys": assigned})
        return changes

    @staticmethod
    def _restore_edits(folder, journal):
        records = journal.get("files")
        if not re.fullmatch(r"v\d+\.\d+\.\d+(?:-[a-z0-9.-]+)?", str(journal.get("version", ""))) or not isinstance(records, dict) or not records:
            raise ValueError("巡逻键位备份记录无效。")
        valid = {"TenEight." + mod + ".toml": {(s, key): default for s, key, default, _ in actions} for mod, actions in _ACTIONS.items()}
        edits = []
        for name, record in records.items():
            if name not in valid or not isinstance(record, dict) or not isinstance(record.get("fields"), list):
                raise ValueError("巡逻键位备份记录无效。")
            path = folder / name
            raw = _cfg_bytes(path)
            digest = _sha(raw)
            if digest == record.get("before"):
                continue
            if digest not in (record.get("after"), record.get("baseline")):
                raise ValueError("巡逻配置在调整后被修改，已保留当前设置：" + name)
            parsed = _Ini(raw)
            for field in record["fields"]:
                if not isinstance(field, list) or len(field) != 4 or not all(isinstance(v, str) for v in field):
                    raise ValueError("巡逻键位备份记录无效。")
                section, key, before, _ = field
                default = valid[name].get((section, key))
                if (not default or len(before) < 3 or before[0] not in "'\"" or before[-1] != before[0]
                        or before[1:-1].casefold() != default.casefold()):
                    raise ValueError("巡逻键位备份记录无效。")
                parsed.set(section, key, before)
            restored = parsed.encode()
            if _sha(restored) != record.get("before"):
                raise ValueError("巡逻配置与备份不匹配：" + name)
            edits.append((path, raw, restored))
        return edits

    def restore_keys(self):
        with self._sync_lock, _operation(self.paths.local):
            folder = self._require_edit()
            backup = self._backup(folder)
            edits = self._restore_edits(folder, read_json(backup, {}))
            _commit(edits)
            update_json(self.registry, {"directory": str(folder), "keyRevision": _HOTKEY_REVISION, "assignedKeys": []})
            backup.unlink()
        return self.detail("darner")


def _cfg_bytes(path):
    _absolute(path)
    st = _regular(path)
    if not st or st.st_size > 1024 * 1024:
        raise ValueError("巡逻配置缺失或格式无效：" + path.name)
    with path.open("rb") as source:
        raw = source.read(st.st_size + 1)
    if len(raw) != st.st_size:
        raise ValueError("巡逻配置刚有变化，请刷新后再试。")
    return raw


def _sha(value):
    return hashlib.sha256(value).hexdigest()

