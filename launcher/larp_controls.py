"""Keyboard file understood by the unmodified NVIDIA and Radeon LARP builds."""
from . import component_store
from .keycodes import held_vk
from .settings import (Settings, _Ini, _MOUSE, _STICK_DRAGS, _bytes, _commit, _mouse_value, _action_keys,
                       free_stick_keys)


def author_nvidia(paths):
    selected = component_store.active(paths, "larp")
    return bool(selected and selected["channel"] != "enhanced")


# Actual native identifiers differ from the actions named in the game's Default pad scheme:
# e.g. sprint emits A (jump), while crouch emits L3 (sprint). Each row is
# (ini key, player label, Club Classic binding, native fallback in a Modern or Custom file).
_SCENES = {
    "global": ("通用", [
        ("move_up", "向前 / 油门", "W", "W"), ("move_down", "向后 / 刹车", "S", "S"),
        ("move_left", "向左", "A", "A"), ("move_right", "向右", "D", "D"),
        ("walk", "按住慢走", "G", "none"), ("sprint", "跳跃", "Space", "Shift"),
        ("crouch", "冲刺", "Shift", "Ctrl"), ("reload", "下蹲 / 返回", "Ctrl", "R"),
        ("jump", "近战", "B", "Space"), ("enter_vehicle", "互动 / 上下车", "F, E", "F"),
        ("interact", "互动（方向键右）", "none", "E"), ("weapon_wheel", "武器轮盘", "Tab", "Tab"),
        ("cover", "掩体", "Q, Mouse3", "Q"), ("look_behind", "向后看", "C", "C"),
        ("focus", "特殊能力", "CapsLock", "CapsLock"), ("shoot_key", "射击辅助键", "X", "X"),
        ("aim_key", "瞄准辅助键", "Z", "Z"), ("view", "地图 / 视角", "V, M", "V"),
        ("menu", "暂停菜单", "Esc", "Esc"), ("pause", "暂停备用键", "P", "P"),
        ("confirm", "菜单确认", "Enter", "Enter"), ("cancel", "菜单返回", "Backspace", "Backspace"),
        ("map", "菜单备用键", "none", "M"), ("dpad_up", "方向上 / 手机", "Up, T", "Up"),
        ("dpad_down", "方向下", "Down", "Down"), ("dpad_left", "方向左", "Left", "Left"),
        ("dpad_right", "方向右", "Right", "Right"), ("right_stick_mouse", "鼠标模拟右摇杆", "Alt", "Alt"),
        ("left_stick_drag", "按住拖动左摇杆（钓鱼等操作）", "Mouse4", "none"), ("right_stick_drag", "按住拖动右摇杆（钓鱼等操作）", "R, Mouse5", "none"),
    ]),
    "car": ("载具", [
        ("handbrake", "手刹", "Space", "Space"), ("horn", "鸣笛", "G", "none"),
        ("radio_wheel", "电台 / 载具菜单", "Q", "none"), ("headlights", "车灯", "H", "none"),
    ]),
    "flight": ("飞行", [
        ("flight_pitch_down", "前进 / 压低机头", "W", "none"), ("flight_pitch_up", "后退 / 抬高机头", "S", "none"),
        ("flight_throttle_up", "上升 / 加大油门", "Shift", "none"),
        ("flight_throttle_down", "下降 / 减小油门", "Ctrl", "none"),
        ("flight_fire", "开火 / 机载武器", "Mouse1, Space", "none"),
        ("flight_yaw_left", "机头左转", "A, Num7", "none"), ("flight_yaw_right", "机头右转", "D, Num9", "none"),
        ("flight_roll_left", "向左倾斜", "Num4, J", "none"), ("flight_roll_right", "向右倾斜", "Num6, L", "none"),
        ("flight_gear", "起落架", "G", "none"),
    ]),
}
_BINDINGS = {key: (sid, classic) for sid, (_, rows) in _SCENES.items() for key, _, classic, _ in rows}
_SINGLE = {"shoot_key", "aim_key", "handbrake", "right_stick_mouse"}
_ALIASES = {
    "sprint": ("a",), "jump": ("x",), "reload": ("b",), "enter_vehicle": ("y",),
    "weapon_wheel": ("lb",), "cover": ("rb",), "crouch": ("ls",), "look_behind": ("rs",),
    "menu": ("start",), "view": ("back", "select"), "aim_key": ("lt",), "shoot_key": ("rt",),
}
for _key in _BINDINGS:
    if _key.startswith(("move_", "dpad_", "flight_")) or _key == "right_stick_mouse":
        _ALIASES[_key] = (_key.replace("_", ""),)
_MOUSE_FIELDS = ("sensitivity", "ads_sensitivity", "invert_y", "keyboard_driving", "vehicle_auto_center")


def _key_value(values, key, fallback):
    aliases = _ALIASES.get(key, ())
    names = (key, *aliases) if key.startswith("flight_") or key in ("view", "menu") else (*aliases, key)
    return next((values[name] for name in names if name in values), fallback)


def _classic_layout(values):
    if values.get("profile", "").lower() in ("modern", "custom"):
        return False
    if not any(_key_value(values, key, None) is not None for key in _BINDINGS):
        return True
    # Upstream infers the profile from its button bindings. Earlier Classic
    # files may lack the later flight/puzzle keys; the loader fills those.
    def normalized(value):
        return tuple(part.strip().casefold() for part in value.split(","))
    for _, rows in _SCENES.values():
        for key, _, classic, modern in rows:
            if key.startswith("flight_") or key in ("left_stick_drag", "right_stick_drag"):
                continue
            if normalized(_key_value(values, key, modern)) != normalized(classic):
                return False
    return True


def _native_keys(key, value):
    keys = _action_keys(key, value)
    parts = [token.strip().lower() for token in keys.split(",")]
    if any(":" in token or token in ("wheelup", "wheeldown") for token in parts):
        raise ValueError("该内核的此操作支持键盘键和鼠标按钮，滚轮用于切换物品。")
    if key in _SINGLE and len(parts) > 1:
        raise ValueError("该内核的此操作只能指定一个按键。")
    return keys


def _entries(ini):
    return {name.lower(): match[4].strip() for _, _, name, match in ini.entries()}


_PILOT_DEFAULTS = {
    "flight_pitch_down": ("W", "Num8", "I"), "flight_pitch_up": ("S", "Num5", "K"),
    "flight_throttle_up": ("Shift", "NumAdd"), "flight_throttle_down": ("Ctrl", "NumSubtract"),
    "flight_fire": ("Mouse1", "Space", "Num0"),
}
_PILOT_EDITED = "# Club: custom flight bindings"


def _fill_flight(ini, values):
    """Claim Mouse1 for RB before LARP can also map it to the hard RT fallback."""
    def codes(value):
        return tuple(held_vk(t) for t in value.split(",")) if value else ()

    def sides(value):
        return {side for vk in codes(value) for side in {16:(160,161), 17:(162,163)}.get(vk, (vk,))}

    flight = {k: _key_value(values, k, "") for k, *_ in _SCENES["flight"][1]}
    replace = {k for k in _PILOT_DEFAULTS if not flight[k]}
    if not any(line.strip() == _PILOT_EDITED for line in ini.lines):
        # Match complete known pairs only. A single custom direction, including
        # an explicit unbind, is never inferred to be an old preset.
        pitch = tuple(codes(flight[k]) for k in ("flight_pitch_down", "flight_pitch_up"))
        lift = tuple(codes(flight[k]) for k in ("flight_throttle_up", "flight_throttle_down"))
        def matches(pair, *known):
            return any(pair == (codes(a), codes(b)) for a, b in known)
        old_pitch = matches(pitch, ("Num8,I", "Num5,K"), ("I","K"), ("Num8","Num5"), ("",""))
        old_lift = matches(lift, ("W,NumAdd","S,NumSubtract"), ("W","S"), ("NumAdd","NumSubtract"), ("",""))
        previous_classic = matches(pitch, ("W,Num8","S,Num5")) and matches(lift, ("NumAdd","NumSubtract"))
        if (old_pitch and old_lift) or previous_classic:
            replace.update(k for k in _PILOT_DEFAULTS if k != "flight_fire")
        if codes(flight["flight_fire"]) in (codes("Space,Num0"), codes("Space")):
            replace.add("flight_fire")
    occupied = set().union(*(sides(v) for k,v in flight.items() if k not in replace))
    for key, candidates in _PILOT_DEFAULTS.items():
        if key not in replace:
            continue
        free = [t for t in candidates if not sides(t) & occupied]
        if not free:
            continue
        # Retain old non-conflicting alternates, especially numpad controls.
        old = codes(flight[key])
        selected = [t for t in free if t == free[0] or held_vk(t) in old or key == "flight_fire" and t == "Space"]
        value = ", ".join(selected)
        name = next((n for n in (key, *_ALIASES[key]) if n in values), key)
        section = next((sec for _,sec,n,_ in reversed(list(ini.entries())) if n.lower() == name), "")
        ini.set(section, name, value)
        occupied.update(sides(value))


class NativeLarpControls:
    stick_layout = "native"

    def __init__(self, paths, variant):
        self.paths = paths
        self.variant = variant
        self.controls_path = paths.kernel / ("larp-" + variant) / "controls.ini"
        self.work_vehicle_path = self.controls_path.with_name("club-work-vehicle")

    @staticmethod
    def _classic_ini():
        lines = ["profile = custom", "keyboard_driving = 1"]
        for _, rows in _SCENES.values():
            lines.extend(f"{key} = {classic}" for key, _, classic, _ in rows)
        return _Ini(("\r\n".join(lines) + "\r\n").encode("ascii"))

    def _document(self, raw):
        if raw is not None:
            ini = _Ini(raw)
            values = _entries(ini)
            if not _classic_layout(values):
                # Modern and Custom have no implicit puzzle drag. Only fill
                # missing options. An explicit "none" belongs to the player.
                for key, candidates in _STICK_DRAGS.items():
                    if key not in values:
                        ini.set("", key, free_stick_keys(candidates, values.values()))
            else:
                # Adding a pilot binding changes native preset detection. Keep
                # Classic PC's movement, vehicle, drag and button defaults.
                for key, (_, default) in _BINDINGS.items():
                    if key not in _PILOT_DEFAULTS and _key_value(values, key, None) is None:
                        ini.set("", key, default)
                if "keyboard_driving" not in values:
                    ini.set("", "keyboard_driving", "1")
            _fill_flight(ini, _entries(ini))
            return ini
        ini = self._classic_ini()
        if self.variant == "amd":
            return ini
        # Stock NVIDIA reads a flat map. Carry over compatible global keys
        # once, then let Club and F10 edit this independent, persistent file.
        previous = _bytes(self.paths.controls)
        if previous:
            old = _Ini(previous)
            if (not any(sec.startswith("scene.") for _, sec, _, _ in old.entries())
                    and _entries(old).get("profile", "").lower() in ("classic", "modern", "custom")):
                return self._document(previous)
        source = Settings(self.paths)._files()[-1]
        values = {name.lower(): pair[4].strip() for _, section, name, pair in source.entries() if not section}
        ini.set("", "profile", "custom")
        carry = {"focus": "ls+rs", "horn": "driverhorn", "headlights": "driverheadlights"}
        for key in _BINDINGS:
            value = _key_value(values, key, values.get(carry.get(key)))
            if value is None:
                continue
            tokens = [part.strip() for part in value.split(",") if ":" not in part and part.strip().lower() not in ("wheelup", "wheeldown")]
            if not tokens:
                continue
            try:
                binding = _native_keys(key, tokens[0] if key in _SINGLE else ", ".join(tokens))
            except ValueError:
                continue
            ini.set("", key, binding)
        for key in _MOUSE_FIELDS:
            if key in values:
                ini.set("", key, values[key])
        _fill_flight(ini, _entries(ini))
        return ini

    def use_work_vehicle(self):
        return _bytes(self.work_vehicle_path) in (b"on", b"off")

    @staticmethod
    def _driving(ini, value):
        # Stock parses the file as a flat map, including keys under headers.
        for section, name in list(ini.values()):
            if section and name == "keyboard_driving":
                ini.set(section, name, None)
        ini.set("", "keyboard_driving", value)

    def prepare_controls(self):
        raw = _bytes(self.controls_path)
        ini = self._document(raw)
        from .work_input import supports_larp
        old_mode = _bytes(self.work_vehicle_path)
        edits = []
        if old_mode in (b"on", b"off") and supports_larp(self.paths, self.variant):
            self._driving(ini, "1" if old_mode == b"on" else "0")
            edits.append((self.work_vehicle_path, old_mode, b""))
        elif self.use_work_vehicle():
            self._driving(ini, "0")
        _commit([(self.controls_path, raw, ini.encode()), *edits])
        return self.controls_path

    def keyboard(self):
        raw = _bytes(self.controls_path)
        values = _entries(self._document(raw))
        work_vehicle = self.use_work_vehicle()
        if work_vehicle:
            from .work_input import supports_larp
            if supports_larp(self.paths, self.variant):
                values["keyboard_driving"] = "1" if _bytes(self.work_vehicle_path) == b"on" else "0"
                work_vehicle = False
            else:
                values["keyboard_driving"] = "0"
        # A native Modern or Custom file can omit bindings that fall back to
        # different physical keys from Classic PC.
        classic = _classic_layout(values)
        scenes = []
        for sid, (name, rows) in _SCENES.items():
            bindings = []
            for key, label, default, modern in rows:
                binding = _key_value(values, key, default if classic else modern)
                bindings.append({"key": key, "label": label,
                                 **({"shortLabel": label.partition(" / ")[0]} if key.startswith("flight_") else {}),
                                 "value": binding, "inherited": False, "supportsAlternates": key not in _SINGLE})
            scenes.append({"id": sid, "label": name, "bindings": bindings})
        fallback = {"keyboard_driving": "1" if classic else "0", "vehicle_auto_center": "1"}
        mouse = []
        for key in _MOUSE_FIELDS:
            value = values.get(key, fallback.get(key, _MOUSE[key]["default"]))
            if _MOUSE[key]["type"] == "select":
                value = {"on": "1", "true": "1", "off": "0", "false": "0"}.get(value.lower(), value)
            mouse.append({**_MOUSE[key], "key": key, "value": value})
        return {"engine": "larp", "variant": self.variant, "stickLayout": self.stick_layout, "available": True, "active": "native",
                "workVehicle": work_vehicle,
                "profiles": [{"id": "native", "name": "AMD 键鼠方案" if self.variant == "amd" else "LARP 作者版键鼠", "readonly": False}], "scenes": scenes, "mouse": mouse,
                "supportsProfiles": False, "supportsInputTools": False, "supportsGestures": False,
                "supportsInherit": False, "supportsAlternates": True, "supportsWheel": False}

    def save_keys(self, changes):
        if not isinstance(changes, list):
            raise ValueError("键位修改应为列表。")
        if not changes:
            return self.keyboard()
        raw = _bytes(self.controls_path)
        ini = self._document(raw)
        original = _entries(ini)
        classic = _classic_layout(original)
        old_mode = _bytes(self.work_vehicle_path)
        mode = old_mode
        for row in changes:
            if not isinstance(row, dict):
                raise ValueError("键位条目格式无效。")
            key, scene = row.get("key"), row.get("scene")
            if not isinstance(key, str):
                raise ValueError("请选择可编辑的 键鼠操作。")
            if scene == "car" and key == "work_vehicle":
                if row.get("value") not in ("1", "0"):
                    raise ValueError("请选择作业或普通驾驶。")
                if row["value"] == "1" and mode not in (b"on", b"off"):
                    # Remember the normal setting while work mode is enabled.
                    normal = _entries(ini).get("keyboard_driving", "1" if classic else "0").lower()
                    mode = b"on" if normal in ("1","true","on","yes") else b"off"
                elif row["value"] == "0" and mode in (b"on", b"off"):
                    self._driving(ini, "1" if mode == b"on" else "0")
                    mode = b""
                continue
            if scene == "mouse" and key in _MOUSE_FIELDS:
                value = _mouse_value(key, row.get("value"))
                if key == "keyboard_driving" and mode in (b"on", b"off"):
                    mode = b"on" if value == "1" else b"off"
                else:
                    ini.set("", key, value)
                continue
            if key not in _BINDINGS or scene != _BINDINGS[key][0] or row.get("inherit"):
                raise ValueError("请选择当前场景的 原生动作。")
            binding = _native_keys(key, row.get("value"))
            if key in _PILOT_DEFAULTS and not any(line.strip() == _PILOT_EDITED for line in ini.lines):
                ini._insert(len(ini.lines), _PILOT_EDITED)
            if classic:
                # On the first explicit rebind native LARP switches to Custom.
                # In short Classic files that would change every omitted binding.
                for action, (_, default) in _BINDINGS.items():
                    if _key_value(original, action, None) is None:
                        ini.set("", action, default)
                if ("", "keyboard_driving") not in ini.values():
                    ini.set("", "keyboard_driving", "1")
                classic = False
            # Native parsing ignores section headers and gives certain pad
            # aliases precedence. Remove a shadowing alias in the flat file.
            for section, alias in list(ini.values()):
                if alias in _ALIASES.get(key, ()) or (alias == key and section):
                    ini.set(section, alias, None)
            ini.set("", key, binding)
            ini.set("", "profile", "custom")
        if mode in (b"on", b"off"):
            self._driving(ini, "0")
        docs = [(self.controls_path, raw, ini.encode())]
        if mode != old_mode:
            docs.append((self.work_vehicle_path, old_mode, mode))
        _commit(docs)
        return self.keyboard()
