"""Allocate real plugin bindings. No global keyboard listener or game input remapping."""
from . import mod_scope
from . import club_addons as addons, component_store as store, menyoo, radio_tools, vise, visual_packages
from .keycodes import held_vk
from .paths import read_json
from .settings import _bytes, _commit, _Ini
from .worldsmith_language import (_GHST, _LABELS, _PAD, _chord, _ghst_keys, _key_name,
                                  _occupied_controls, ensure_worldsmith_language)

_FALLBACK = {189: "-", 187: "=", 186: "分号", 222: "单引号", 220: "反斜杠", 110: "小键盘 ."}
_MENU_KEYS = (113, 114, 112, 35, 33, 34, 145, 19, 46, 106, 109, 107, 111, *_FALLBACK)
_NAMES = {35: "End", 33: "PageUp", 34: "PageDown", 36: "Home", **_FALLBACK}
_FKEYS = set(range(112, 124))
_RADIO_KEYS = (33, 34, 35, 19, 145, 46, 114, 113, 112, 122, 123)
_VICE = (("对话", 114), ("短信", 113), ("设置", 34), ("按住说话", 78))


def _file(paths):
    return mod_scope.record(paths, paths.kernel / "club-menu-keys.json")


def _read(paths):
    data = read_json(_file(paths), {})
    return data if isinstance(data, dict) else {}


def _valid(code, choices):
    return type(code) is int and code in choices


def _radio_code(paths):
    if visual_packages.matches(radio_tools._root(paths, radio_tools.RADIO) / radio_tools.ASI, radio_tools.OLD_ASI):
        return 116
    code = _read(paths).get("radio")
    return code if _valid(code, _RADIO_KEYS) else 33


def radio_key(paths):
    return label(_radio_code(paths))


def _vice_codes(paths):
    saved = _read(paths)
    result = []
    for index, (_, default) in enumerate(_VICE):
        code = saved.get("vice"+str(index))
        result.append(code if _valid(code, (default, *_MENU_KEYS, 122, 123)) else default)
    return result


def vicenet_keys(paths):
    return {label(code): "ViceNet · " + row[0] for row, code in zip(_VICE, _vice_codes(paths))}


def prepare_env(paths, env, story):
    env.pop("GTA6CLUB_RADIO_KEY", None)
    env.pop("GTA6CLUB_VICENET_KEYS", None)
    if not story:
        return
    if radio_tools.radio_active(paths):
        env["GTA6CLUB_RADIO_KEY"] = str(_radio_code(paths))
    if vise.VICENET in vise.selected(paths):
        env["GTA6CLUB_VICENET_KEYS"] = ",".join(map(str, _vice_codes(paths)))


def label(code):
    return _NAMES.get(code) or _key_name(code)


def _key(text):
    try:
        return int(text, 0) if len(text) > 1 and text.isdecimal() else held_vk(text)
    except (ValueError, AttributeError):
        return None


def _jobs_ini(paths):
    return store.safe_location(radio_tools._target(paths) / "ViceMenu.ini")


def _jobs_code(value):
    raw = value.split(";", 1)[0].strip()
    if raw.lower().startswith("0x"):
        try:
            return int(raw, 16)
        except ValueError:
            return None
    return {"PRIOR": 33, "NEXT": 34}.get(raw.upper()) or _key(raw)


def jobs_key(paths):
    values = _Ini(_bytes(_jobs_ini(paths))).values()
    return label(_jobs_code(values.get(("keys", "open"), "F4")) or 115)


def _zombie_ini(paths):
    return store.safe_location(radio_tools._target(paths) / addons.INI)


def undead_key(paths):
    code = _key(_Ini(_bytes(_zombie_ini(paths))).values().get(("keys", "menu"), "115"))
    return label(code or 115)


def _trainer(paths):
    return store.safe_location(menyoo._mods(paths) / "ghst-trainer.ini")


def _chord_label(binding):
    code, mods = binding
    return "".join(m.title() + "+" for m in ("ctrl", "alt", "shift") if m in mods) + label(code)


def ghst_shortcuts(paths):
    if not read_json(paths.config_json, {}).get("cheat_menu_enabled"):
        return {}
    return {_chord_label(value): "GHST · " + _LABELS[action]
            for action, value in _ghst_keys(_bytes(_trainer(paths))).items() if value}


def _edit(edits, path, old, new):
    if old == new:
        return
    backup = store.safe_location(path.with_name(path.name + ".before-club-hotkeys"))
    if old is not None and not backup.exists():
        edits.append((backup, None, old))
    edits.append((path, old, new))


def _trainer_plan(paths, occupied, smith_active, edits, changes):
    if not read_json(paths.config_json, {}).get("cheat_menu_enabled"):
        return set()
    path = _trainer(paths)
    old = _bytes(path)
    keys = _ghst_keys(old)
    ini = _Ini(old)
    # GHST matches modifiers exactly. A single-key poll in a different plugin
    # still sees the base key. Reserve a complete F-key for Worldsmith if needed.
    blocked = set(occupied)
    if smith_active:
        free = _FKEYS - blocked - {v[0] for v in keys.values() if v}
        for candidate in (122, 123):
            if len(free) >= 2:
                break
            if candidate not in blocked and all(not v or v[0] != candidate or v == _chord(_GHST[k])
                                                for k, v in keys.items()):
                blocked.add(candidate)
                free.add(candidate)
    for action, value in list(keys.items()):
        if not value or value[0] not in blocked:continue
        compact=all(n in occupied for n in _PAD)
        if value!=_chord(_GHST[action]) and not (compact and 96<=value[0]<=111):continue
        pool=(122,123,145,19,189,187,186,222,220) if compact else _PAD
        options = [(code, value[1]) for code in pool if code not in blocked]
        options.extend((code, frozenset({modifier})) for modifier in ("ctrl", "alt", "shift")
                       for code in pool if code not in blocked)
        chosen = next((option for option in options if option not in keys.values()), None)
        if not chosen:
            continue
        code, mods = chosen
        text = "".join(k.title() + "+" for k in sorted(mods)) + f"0x{code:02X}"
        ini.set("keys", action, text)
        keys[action] = chosen
        changes.append(f"GHST {_LABELS[action]} → {_chord_label(chosen)}")
    if ini.encode() != (old or b""):
        if _ghst_keys(ini.encode()) != keys:
            raise ValueError("无法验证 GHST 快捷键，已保留原配置。")
        _edit(edits, path, old, ini.encode())
    return {v[0] for v in keys.values() if v}


def resolve(paths, incoming=None, *, preview=False, compact=False):
    """Called under the player write lock. Return a concise summary of actual changes."""
    from .worldsmith import Worldsmith
    scope = mod_scope.current(paths)
    if scope not in mod_scope.SUPPORTED:
        return []
    edits, changes = [], []
    used = _occupied_controls(paths, *scope)
    from .continuity import settings
    if compact or settings(paths).get("compact"):used.update(range(96,112))
    used.update(range(115, 122))  # F4..F10: trainer, engine and achievements
    from .mods import Mods
    tracker = Mods(paths)
    if incoming == "vicetrack" or tracker.tracker_enabled():
        used.add(111 + int(tracker.tracker_key()[1:]))
    used.add(45)  # ViceHook reload
    fish = radio_tools._enabled(paths, radio_tools.FISH) or incoming == radio_tools.FISH
    if fish:
        used.update((112, 113))
    radio = radio_tools._enabled(paths, radio_tools.RADIO) or incoming == radio_tools.RADIO
    if radio:
        used.update((80, 37, 39))
    from . import story_packs
    stories = story_packs.selected(paths)
    if incoming in story_packs.DETAILS:
        stories.add(incoming)
    if "companion-pets" in stories:used.update(range(96,105))
    if "vice-wars" in stories:used.add(46)
    if "rent-mod" in stories:used.add(114)  # Shift+F3 and F3 inside the editor
    for story in stories:
        for shortcut in story_packs.SHORTCUTS.get(story,[]):
            letter=shortcut.split("+")[-1]
            if len(letter)==1:used.add(ord(letter))
    if "patrol-next" in stories:
        used.update(map(ord,"UYEX"))
        used.add(36)
    if "pool-plus" in stories:
        used.add(ord("B"))
    active = vise.selected(paths)
    if incoming in vise.IDS:
        active.add(incoming)
    if active:
        used.add(36)
        if vise.PATROL in active:
            used.update(map(ord, "UYE"))
    from . import florinida
    if florinida.enabled(paths):
        used.update((ord("T"), 113, 104, 111))
    smith_id = "vodka" if scope[0] == "vodka" else "larp-nvidia"
    smith_active = incoming == "worldsmith" or Worldsmith(paths)._enabled(smith_id)
    used.update(_trainer_plan(paths, used, smith_active, edits, changes))
    smith = Worldsmith(paths)
    smith_data = None
    if smith_active:
        from .worldsmith_language import worldsmith_preferences
        folder = smith._data(smith_id)
        legacy = menyoo._mods(paths) / "worldsmith"
        reserved = set(used)
        prefs = worldsmith_preferences(folder, legacy_dir=legacy, engine=scope[0], reserved=reserved)
        for name in ("hotkey", "actionHotkey", "firstPersonHotkey"):
            key = prefs[name]
            used.add(held_vk(key.replace(" ", "")) or next((c for c in _PAD if _PAD[c] == key), None))
        smith_data = (folder, legacy, reserved)
    configs = []
    if incoming == menyoo.ID or read_json(menyoo.receipt(paths), {}).get("enabled"):
        path = store.safe_location(menyoo._mods(paths) / "menyooStuff/menyooConfig.ini")
        configs.append((menyoo.ID, "Menyoo", path, "settings", "open_key", 45, (35, 33, 34, *_MENU_KEYS)))
    if incoming == addons.UNDEAD or addons.enabled(paths):
        configs.append((addons.UNDEAD, "丧尸生存", _zombie_ini(paths), "keys", "menu", 115, _MENU_KEYS))
    if "vice-jobs" in stories:
        configs.append(("vice-jobs", "多职业菜单", _jobs_ini(paths), "keys", "open", 115,
                        (114, 113, 112, 33, 34, 35, 122, 123, *_MENU_KEYS)))
    # Keep existing assignments, then allocate the new menu. Don't take the
    # other menu's valid key even if the first menu has to move.
    rows = []
    for ident, name, path, section, field, default, candidates in configs:
        old = _bytes(path)
        ini = _Ini(old)
        if ident == "vice-jobs":
            code = _jobs_code(ini.values().get((section, field), "F4"))
            if old is None:
                ini.set("menu", "language", "zh-CN")
        else:
            code = _key(ini.values().get((section, field), str(default)))
        rows.append((ident, name, path, section, field, old, ini, code, candidates))
    stored = _read(paths)
    if radio and _radio_code(paths) != 116:
        rows.append((radio_tools.RADIO, "网易云电台", None, None, "radio", None, None,
                     _radio_code(paths), _RADIO_KEYS))
    if vise.VICENET in active:
        for n, ((name, default), code) in enumerate(zip(_VICE, _vice_codes(paths))):
            rows.append((vise.VICENET, "ViceNet "+name, None, None, "vice"+str(n), None, None,
                         code, (default, *_MENU_KEYS, 122, 123)))
    protected = {r[7] for r in rows} - used
    for ident, name, path, section, field, old, ini, code, candidates in sorted(rows, key=lambda r: r[0] == incoming):
        if code is None or not 0 < code < 255 or code in used:
            code = next((key for key in candidates if key not in used and key not in protected), None)
            if not code:
                raise ValueError(f"{name} 没有空闲菜单键，请在键鼠映射里腾出 End、PageUp 或 PageDown。")
            if ini is not None:
                ini.set(section, field, f"0x{code:02X}" if ident == "vice-jobs" else str(code))
                _edit(edits, path, old, ini.encode())
            changes.append(f"{name} → {label(code)}")
        if ini is None:
            stored[field] = code
        used.add(code)
    if preview:
        return changes
    if stored and stored != _read(paths):
        edits.append((_file(paths), _bytes(_file(paths)), store.canonical(stored)))
    if smith_data:
        folder, legacy, reserved = smith_data
        ensure_worldsmith_language(folder, legacy_dir=legacy, engine=scope[0], reserved=reserved)
    _commit(edits)
    return changes
