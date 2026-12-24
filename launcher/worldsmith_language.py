"""Use the language and keyboard preferences of worldsmith by worldsmithh."""

import hashlib
import os
import re
import stat
from itertools import combinations
from pathlib import Path

from .migration import _absolute
from .settings import _bytes, _commit, _Ini


_LANGUAGES = {code.casefold(): code for code in ("en", "zh-CN", "zh-TW", "ru", "pt-BR", "tr", "es", "fr", "it", "uk")}
_FKEY = re.compile(r"0*7[0-9ab]", re.I)


def _settings_file(data_dir, legacy_dir):
    """legacy_dir is the native loader's <DLL directory>/worldsmith folder."""
    home = Path(os.environ.get("WORLDSMITH_DATA_DIR") or data_dir)
    if legacy_dir is None:
        return _absolute(home / "settings.txt")
    legacy = _absolute(legacy_dir)
    if (legacy.parent / "worldsmith.dev").exists():
        return _absolute(legacy.parent / "settings.txt")
    config = _absolute(home / "settings.txt")
    if not config.exists() and legacy.is_dir() and any(legacy.iterdir()):
        # Creating the new settings file would skip the loader's migration
        # of this entire folder, including outfits, saved locations and cars.
        return _absolute(legacy / "settings.txt")
    return config


def _read(config):
    try:
        meta = config.lstat()
    except FileNotFoundError:
        return None, {}
    if not stat.S_ISREG(meta.st_mode) or meta.st_size > 16 * 1024 * 1024:
        raise ValueError("Worldsmith 的设置文件无法读取，请检查文件类型和大小。")
    raw = config.read_bytes()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Worldsmith 的设置文件不是 UTF-8。") from exc
    values = {}
    for line in content.splitlines():
        name, sep, value = line.partition("=")
        if sep and name in ("lang", "lang_chosen", "key_open", "key_act", "key_fp"):
            values.setdefault(name, value.strip())
    return raw, values


_ORIGINAL_KEYS = (0x77, 0x75, 0x74)
# The official release accepts only distinct F1..F12 values for the first
# two keys. key_fp accepts a generic Windows virtual key, or zero for off.
_DEFAULT_KEYS = {"larp": (0x72, 0x70, 0x91), "vodka": (0x72, 0x70, 0x91), "darner": (0x7A, 0x7B, 0x91)}


# Defaults and validation follow the public GHST v0.5.3 hotkeys.rs. An F-key
# chord still collides with a Worldsmith single-key poll when a modifier is held.
_GHST = {
    "spawn_vehicle": "F5", "give_weapons": "F6",
    "clear_wanted": "Shift+F5", "never_wanted": "Shift+F6",
    "invincible": "Shift+F10", "spawn_companion": "F10", "spawn_prop": "F11",
    "inspect": "F12", "look": "Shift+F12",
}
_LABELS = dict(spawn_vehicle="生成载具", give_weapons="快速装备", clear_wanted="清除通缉",
               never_wanted="关闭通缉", invincible="无敌", spawn_companion="生成同伴",
               spawn_prop="生成道具", inspect="检视", look="查看外观")
_GHST_REFUSED = {0x70, 0x71, 0x72, 0x76, 0x77, 0x78, 0xDB, 0xDD, 0x73,
                 0x26, 0x28, 0x25, 0x27, 0x68, 0x62, 0x64, 0x66, 0x0D, 0x65, 0x08, 0x60,
                 0x09, 0x69, 0x67}
_PAD = {0x6A: "小键盘 *", 0x6D: "小键盘 -", 0x6B: "小键盘 +", 0x6F: "小键盘 /"}
_BEGIN = b"# GTA6Club Worldsmith keys ["
_END = b"# GTA6Club Worldsmith keys ]"
_VK_ALIASES = {"SCROLLLOCK": 0x91, "PAUSE": 0x13, "INSERT": 0x2D, "DELETE": 0x2E,
               "MULTIPLY": 0x6A, "SUBTRACT": 0x6D, "ADD": 0x6B, "DIVIDE": 0x6F}


def _vk(name):
    token = name.strip().upper()
    if re.fullmatch(r"F(?:[1-9]|1[0-9]|2[0-4])", token):
        return int(token[1:]) + 0x6F
    if re.fullmatch(r"NUM(?:PAD)?[0-9]", token):
        return int(token[-1]) + 0x60
    if re.fullmatch(r"0X[0-9A-F]{1,2}", token):
        return int(token[2:], 16)
    if re.fullmatch(r"[A-Z0-9]", token):
        return ord(token)
    compact = token.replace("NUMPAD", "").replace("NUM", "").replace("_", "").replace(" ", "")
    symbols = {"*": 0x6A, "-": 0x6D, "+": 0x6B, "/": 0x6F}
    return _VK_ALIASES.get(compact, symbols.get(compact) if token.startswith("NUM") else None)


def _chord(text):
    parts = [p.strip().lower() for p in text.split("+")]
    vk = _vk(parts[-1])
    modifiers = {p.replace("control", "ctrl") for p in parts[:-1]}
    if not vk or vk in _GHST_REFUSED or not modifiers <= {"ctrl", "alt", "shift"}:
        return None
    return vk, frozenset(modifiers)


def _ghst_keys(raw):
    binds = {name: _chord(value) for name, value in _GHST.items()}
    try:
        text = (raw or b"").decode("utf-8")  # GHST uses Rust's read_to_string.
    except UnicodeError as exc:
        raise ValueError("GHST 的快捷键文件需要使用 UTF-8。") from exc
    section = ""
    for row in text.splitlines():
        line = row.split("#", 1)[0].split(";", 1)[0].strip()
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        key, eq, value = line.partition("=")
        name, value = key.strip().casefold(), value.strip()
        if not eq or section != "keys" or name not in binds:
            continue
        if value.casefold() in ("off", ""):
            binds[name] = None
        else:
            chord = _chord(value)
            if chord and not any(other != name and chord == used for other, used in binds.items()):
                binds[name] = chord
    return binds


def _occupied_controls(paths, engine, variant):
    if engine == "vodka":
        from .vodka_controls import VodkaControls
        config = VodkaControls(paths).controls_path
    elif engine == "darner":
        config = paths.player_for_engine("darner") / "bindings.ini"
    elif variant == "amd":
        config = paths.kernel / "larp-amd" / "controls.ini"
    else:
        config = paths.controls
    buttons = set()
    for value in _Ini(_bytes(_absolute(config))).values().values():
        for token in value.split(","):
            vk = _vk(token.partition(":")[0])
            if vk is not None:
                buttons.add(vk)
    if engine == "larp" and variant == "nvidia":
        from .keycodes import held_vk
        for file in (config, paths.kernel / "larp-nvidia/controls.ini"):
            for value in _Ini(_bytes(_absolute(file))).values().values():
                for token in value.split(","):
                    key = held_vk(token.partition(":")[0])
                    if key:
                        buttons.add(key)
    return buttons


def _block(rows, newline):
    lines = [_BEGIN, b"[keys]"]
    lines.extend(f"{row['name']} = 0x{row['button']:02X}".encode("ascii") for row in rows)
    return newline.join([*lines, _END, b""])


def shared_key_edits(plan):
    edits, records = [], {}
    for i, (path, original) in enumerate(plan["documents"]):
        rows = [row for row in plan["changes"] if i in row["homes"]]
        if not rows:
            continue
        raw = original or b""
        nl = b"\r\n" if b"\r\n" in raw else b"\n"
        if _BEGIN in raw or _END in raw:
            raise ValueError("已存在 Club 共用键位记录，请先还原。")
        suffix = (nl if raw and not raw.endswith(b"\n") else b"") + _block(rows, nl)
        edits.append((path, original, raw + suffix))
        records[str(i)] = {"suffix": suffix.decode("ascii"), "existed": original is not None,
                           "before": hashlib.sha256(raw).hexdigest()}
    return edits, records


def restore_shared_edits(docs, saved):
    edits = []
    for i, (path, original) in enumerate(docs):
        record = saved.get(str(i))
        if not record:
            continue
        if not isinstance(record, dict) or type(record.get("existed")) is not bool:
            raise ValueError("无法识别原快捷键的备份。")
        try:
            suffix = record["suffix"].encode("ascii")
        except (KeyError, AttributeError, UnicodeError) as exc:
            raise ValueError("无法识别原快捷键的备份。") from exc
        if not suffix.lstrip(b"\r\n").startswith(_BEGIN + b"\n") and not suffix.lstrip(b"\r\n").startswith(_BEGIN + b"\r\n"):
            raise ValueError("无法识别原快捷键的备份。")
        # May still be at the original state if a previous apply or restore
        # exited between the two profiles. Only remove Club's exact block.
        if hashlib.sha256(original or b"").hexdigest() == record.get("before"):
            continue
        if not original or original.count(suffix) != 1:
            raise ValueError("GHST 的共用键位已被修改，请核对配置后再还原。")
        raw = original.replace(suffix, b"", 1)
        edits.append((path, original, raw))
    return edits


def worldsmith_key_plan(paths, engine, variant, home, *, ghst_enabled, first_person=()):
    """Read current bindings and compute the minimum approved auxiliary reassignments."""
    controls = _occupied_controls(paths, engine, variant)
    reserved = set(controls)
    # Keep F8 for ViceTrack, F4 for GHST, and F5/F6 for the established GHST
    # actions even when they are currently disabled. LARP: F5..F10 control
    # walking/capture/camera/overlay. Darner: F1..F3 and F7..F10 are kernel keys.
    reserved.update(range(0x73, 0x7A) if engine in ("larp", "vodka") else
                    (0x70, 0x71, 0x72, 0x73, 0x76, 0x77, 0x78, 0x79))
    if engine == "darner" and not ghst_enabled:
        reserved.update((0x74, 0x75))
    plans = []
    docs = []
    for candidate in ((home, home / "native") if engine == "darner" else (home,)):
        path = _absolute(candidate / "mods" / "ghst-trainer.ini")
        try:
            meta = path.stat()
        except FileNotFoundError:
            raw = None
        else:
            if not stat.S_ISREG(meta.st_mode) or meta.st_size > 1024 * 1024:
                raise ValueError("GHST 快捷键配置无法读取，请检查文件类型和大小。")
            raw = path.read_bytes()
        docs.append((path, raw))
    saved = [_ghst_keys(raw) for _, raw in docs]
    def bound(binds):
        return {vk[0] for vk in binds.values() if vk}
    # LARP F1 and F3 are refused by GHST itself and available on both LARP
    # variants. Respect any valid custom GHST bindings as well.
    old_keys = set().union(*(bound(binds) for binds in saved))
    if engine in ("larp", "vodka") or ghst_enabled:
        reserved.update(old_keys)
    if engine == "darner" and ghst_enabled and len(set(range(0x70, 0x7C)) - reserved) < 2:
        # The only two default freeable keys are F11/F12. F5/F6 can also be
        # used here when the player has already moved/disarmed those actions.
        fixed = set(controls) | {0x70, 0x71, 0x72, 0x73, 0x76, 0x77, 0x78, 0x79}
        choices = [k for k in (0x7A, 0x7B, 0x74, 0x75) if k not in fixed]
        if len(choices) >= 2:
            def impact(pair):
                conflicts = [(name, b[name]) for name in _GHST for b in saved if b[name] and b[name][0] in pair]
                return (any(chord != _chord(_GHST[name]) for name, chord in conflicts),
                        len({name for name, _ in conflicts}),
                        sum(k in (0x74, 0x75) for k in pair))
            pair = min(combinations(choices, 2), key=impact)
            available = [k for k in _PAD if k not in fixed and k not in old_keys and k not in first_person]
            for name, default in _GHST.items():
                homes = [i for i, b in enumerate(saved) if b[name] and b[name][0] in pair]
                if not homes:
                    continue
                # An optional shared preset never displaces a player's custom GHST key.
                if any(saved[i][name] != _chord(default) for i in homes) or not available:
                    plans.clear()
                    break
                preferred = {"spawn_prop": 0x6A, "inspect": 0x6D, "look": 0x6B}.get(name)
                key = preferred if preferred in available else available[0]
                available.remove(key)
                plans.append({"name": name, "action": _LABELS[name], "from": default, "to": _PAD[key],
                              "button": key, "homes": homes})
            if plans:
                after = set(fixed)
                after.update(k for k in old_keys if k not in pair)
                after.update(row["button"] for row in plans)
                return {"reserved": reserved, "conflict": True, "changes": plans, "after": after,
                        "documents": docs}
    if engine == "larp" and variant == "nvidia":
        from . import radio_tools
        if radio_tools._enabled(paths, radio_tools.FISH):
            reserved.update((112, 113))
            if not ghst_enabled:
                reserved.difference_update({122, 123} - controls)
    free = set(range(0x70, 0x7C)) - reserved
    if engine == "darner" and not ghst_enabled and len(free) < 2:
        # F5/F6 are reserved on this engine only when GHST is present.
        # Leave the established defaults free unless user game bindings have
        # taken F11/F12 and there would otherwise be no possible solution.
        reserved.difference_update({0x74, 0x75} - controls)
        free = set(range(0x70, 0x7C)) - reserved
    return {"reserved": reserved, "conflict": len(free) < 2, "changes": plans, "after": reserved,
            "documents": docs}


def _native_keys(values):
    opening, action = values.get("key_open", ""), values.get("key_act", "")
    keys = _ORIGINAL_KEYS
    if _FKEY.fullmatch(opening) and _FKEY.fullmatch(action) and int(opening, 16) != int(action, 16):
        keys = (int(opening, 16), int(action, 16), keys[2])
    first_person = values.get("key_fp", "")
    if re.fullmatch(r"0*[a-fA-F0-9]{1,2}", first_person) and int(first_person, 16) < 0xFF:
        return (*keys[:2], int(first_person, 16))
    return keys


def _key_name(vk):
    if 0x70 <= vk <= 0x87:
        return "F" + str(vk - 0x6F)
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if vk in _PAD:
        return _PAD[vk]
    return {0: "关闭", 0x91: "Scroll Lock", 0x13: "Pause", 0x2D: "Insert", 0x2E: "Delete"}.get(vk, f"VK 0x{vk:02X}")


def _project_keys(keys, engine, reserved):
    if engine is None:
        return keys
    desired = _DEFAULT_KEYS[engine]
    # Keep the player's valid alternative for either action if possible before
    # allocating a new key to its neighbour.
    protected = {k for k in keys[:2] if k not in reserved}
    used = set()
    result = []
    for current, preferred in zip(keys[:2], desired[:2]):
        target = current
        if current in reserved:
            choices = (preferred, *desired[:2], *range(0x70, 0x7C))
            target = next((k for k in choices if k not in reserved and k not in used and k not in protected), None)
            if target is None:
                raise ValueError("Worldsmith 需要两个不同的空闲功能键。请核对已配置的快捷键。")
        result.append(target)
        used.add(target)
    fp = keys[2]
    if fp and (fp in reserved or fp in used):
        fp = next((k for k in (desired[2], 0x13, 0x6F) if k not in reserved and k not in used), 0)
    return (*result, fp)


def worldsmith_first_person(data_dir, *, legacy_dir=None):
    _, values = _read(_settings_file(data_dir, legacy_dir))
    return _native_keys(values)[2]


def _info(values, keys):
    lang = _LANGUAGES.get(values.get("lang", "").casefold(), "auto")
    if lang == "en" and values.get("lang_chosen") != "1":
        lang = "auto"
    return {"language": lang, "hotkey": _key_name(keys[0]), "actionHotkey": _key_name(keys[1]),
            "firstPersonHotkey": _key_name(keys[2])}


def _setting_bytes(raw, edits):
    body = raw or b""
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:]  # The native reader treats a BOM as part of the first key.
    nl = b"\r\n" if b"\r\n" in body else b"\n"
    names = tuple((name + "=").encode("ascii") for name in edits)
    # Upstream consumes the first assignment. Remove all stale duplicates.
    body = b"".join(line for line in body.splitlines(keepends=True) if not line.startswith(names))
    if body and not body.endswith(b"\n"):
        body += nl
    return body + b"".join((name + "=" + value).encode("ascii") + nl for name, value in edits.items())


def worldsmith_preferences(data_dir, *, legacy_dir=None, engine=None, reserved=()):
    """Read effective choices; an uninstalled item can preview its assigned keys."""
    config = _settings_file(data_dir, legacy_dir)
    _, values = _read(config)
    keys = _native_keys(values)
    return _info(values, _project_keys(keys, engine, set(reserved)))


def ensure_worldsmith_language(data_dir, *, legacy_dir=None, engine=None, reserved=()):
    """Seed the language and update only keys that conflict with other controls."""
    config = _settings_file(data_dir, legacy_dir)
    raw, values = _read(config)
    original = _native_keys(values)
    keys = _project_keys(original, engine, set(reserved))
    result = _info(values, keys)
    edits = {}
    if result["language"] == "auto":
        edits.update(lang="zh-CN", lang_chosen="1")
        result["language"] = "zh-CN"
    if keys[:2] != original[:2]:
        # Both settings are required by the key parser even if only one changed.
        edits.update(key_open=f"{keys[0]:x}", key_act=f"{keys[1]:x}")
    if keys[2] != original[2]:
        edits["key_fp"] = f"{keys[2]:x}"
    if edits:
        changes = []
        if raw is not None and original != keys:
            backup = _absolute(config.with_name("settings.before-club-hotkeys.txt"))
            if not backup.exists():
                changes.append((backup, None, raw))
        changes.append((config, raw, _setting_bytes(raw, edits)))
        _commit(changes)
    return result
