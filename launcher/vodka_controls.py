"""Edit the same bindings.ini that VODKA reads and its F10 menu updates."""
import math

from .larp_controls import NativeLarpControls
from .keycodes import held_vk
from .settings import _Ini, _MOUSE, _bytes, _commit, _normal_keys, _select


# The game assigns face-button actions according to the controller scheme in the save.
_SCENES = {
    "global": ("通用", [
        ("MoveUp", "前进 / 左摇杆向上", "W", "move_up"), ("MoveDown", "后退 / 左摇杆向下", "S", "move_down"),
        ("MoveLeft", "左移 / 左摇杆向左", "A", "move_left"), ("MoveRight", "右移 / 左摇杆向右", "D", "move_right"),
        ("LookUp", "右摇杆向上", "I", None), ("LookDown", "右摇杆向下", "K", None),
        ("LookLeft", "右摇杆向左", "J", None), ("LookRight", "右摇杆向右", "L", None),
        ("RT", "右扳机 / 射击", "Mouse1", "shoot_key"), ("LT", "左扳机 / 瞄准", "Mouse2", "aim_key"),
        ("A", "A 键 / 菜单确认", "Shift, Enter", "sprint"), ("B", "B 键 / 菜单返回", "R, Backspace", "reload"),
        ("X", "X 键", "Space, X", "jump"), ("Y", "Y 键 / 上下车", "F", "enter_vehicle"),
        ("LB", "武器轮盘（LB）", "Tab", "weapon_wheel"), ("RB", "掩体 / 控制绳索（RB）", "Q, Mouse5", "cover"),
        ("LS", "按下左摇杆", "Ctrl", "crouch"), ("RS", "按下右摇杆", "C, Mouse3", "look_behind"),
        ("Focus", "特殊能力", "CapsLock, Mouse4", "focus"), ("Sprint", "独立冲刺键", "none", None),
        ("Menu", "暂停菜单", "Esc", "menu"), ("View", "地图 / 视角", "V", "view"),
        ("DpadUp", "方向键上", "Up", "dpad_up"), ("DpadDown", "方向键下", "Down", "dpad_down"),
        ("DpadLeft", "方向键左", "Left", "dpad_left"), ("DpadRight", "方向键右", "E, Right", "dpad_right"),
        ("RightStickMouse", "按住并用鼠标转动右摇杆", "Alt", "right_stick_mouse"),
        ("QuickThrow", "快速投掷", "G", None), ("SwitchShoulder", "切换瞄准肩侧", "X", None),
        ("Dive", "下潜", "Ctrl", None),
    ]),
    "car": ("载具", [("Headlights", "车灯", "H", "headlights"), ("Handbrake", "手刹", "Space", "handbrake"),
                    ("VehicleAim", "载具瞄准", "Mouse2", None)]),
    "flight": ("飞行", [("AircraftYawLeft", "机头左转", "Q", "flight_yaw_left"),
                       ("AircraftYawRight", "机头右转", "E", "flight_yaw_right"),
                       ("AircraftGear", "起落架", "G", None)]),
}
_SINGLE = {"Headlights", "Handbrake", "VehicleAim", "QuickThrow", "SwitchShoulder", "Dive",
           "AircraftYawLeft", "AircraftYawRight", "RightStickMouse", "AircraftGear"}
# The engine reads one set of physical bindings. The scene views below
# describe the actual pad outputs and edit those same bindings.
_SCENE_KEYS = {
    "car": {"MoveUp": "油门", "MoveDown": "刹车 / 倒车", "MoveLeft": "向左转向", "MoveRight": "向右转向",
            "Y": "上下车"},
    "work": {"MoveUp": "油门", "MoveDown": "刹车 / 倒车", "RB": "控制绳索",
             "LookUp": "右摇杆向上", "LookDown": "右摇杆向下", "LookLeft": "右摇杆向左", "LookRight": "右摇杆向右",
             "RT": "抬起支臂", "LT": "放下支臂", "MoveLeft": "向左转向", "MoveRight": "向右转向", "Y": "上下车"},
    "fishing": {"RightStickMouse": "按住用鼠标转动摇杆", "LookUp": "右摇杆向上", "LookDown": "右摇杆向下",
                "LookLeft": "右摇杆向左", "LookRight": "右摇杆向右"},
}
_SPECIAL_KEYS = {"numadd": "0x6B", "numsubtract": "0x6D", "nummultiply": "0x6A", "numdivide": "0x6F",
                 "numdecimal": "0x6E", "[": "LBracket", "]": "RBracket", ";": "Semicolon", "=": "Equals",
                 "/": "Slash", ".": "Period", "-": "Minus", "'": "Quote", "\\": "Backslash", "`": "Grave"}
for _key, _aliases in (("numadd", ("numpadadd", "numplus", "num+")), ("numsubtract", ("numpadsubtract", "numminus", "num-")),
                       ("nummultiply", ("numpadmultiply", "num*")), ("numdivide", ("numpaddivide", "num/")),
                       ("numdecimal", ("numpaddecimal", "num."))):
    _SPECIAL_KEYS.update(dict.fromkeys(_aliases, _SPECIAL_KEYS[_key]))
_ALIASES = {"aircraft_gear": "aircraftgear", "landinggear": "aircraftgear", "mousesensitivity": "aimsensitivity", "keyboard_driving": "keyboarddriving", "vehicle_auto_center": "vehicleautocenter",
            "right_stick_mouse": "rightstickmouse", "quick_throw": "quickthrow", "switch_shoulder": "switchshoulder",
            "vehicle_aim": "vehicleaim", "aircraft_yaw_left": "aircraftyawleft", "yawleft": "aircraftyawleft",
            "aircraft_yaw_right": "aircraftyawright", "yawright": "aircraftyawright",
            "aircraftpitchdown": "aircraftpitchforward", "aircraftpitchup": "aircraftpitchback"}
_MULTI = {key.lower() for _, rows in _SCENES.values() for key, *_ in rows if key not in _SINGLE}
_UNBOUND = {"", "none", "off", "unbound"}
_MISSING_BINDINGS = {"Focus": "CapsLock"}
_MISSING_OPTIONS = {"prompts": "auto", "sensitivity": "0.045"}
_MOUSE_FIELDS = {
    "sensitivity": ("Sensitivity", {**_MOUSE["sensitivity"], "default": "0.135", "min": 0.001}),
    "aim_sensitivity": ("AimSensitivity", {"type": "number", "label": "原生瞄准灵敏度", "default": "0.0015",
                                           "min": 0.0001, "max": 1, "step": 0.0001}),
    "invert_y": ("InvertY", _MOUSE["invert_y"]),
    "vehicle_auto_center": ("VehicleAutoCenter", {**_MOUSE["vehicle_auto_center"], "default": "auto"}),
    "prompts": ("Prompts", _select("prompts", "游戏按键图标", "鼠标", "keys",
                [("keys", "显示当前键帽"), ("auto", "跟随输入设备"), ("xbox", "Xbox"), ("playstation", "PlayStation")])),
}


def _binding(key, value):
    if isinstance(value, str):
        value = ", ".join(_SPECIAL_KEYS.get(p.strip().lower(), p.strip()) for p in value.split(","))
    text = _normal_keys(value)
    if text == "none":
        return text
    parts = []
    for part in text.split(","):
        token = part.strip()
        name = token.lower()
        if ":" in token or (name.startswith("0x") and not 0 < int(name, 16) < 255):
            raise ValueError("VODKA 无法识别这个按键：" + part.strip())
        parts.append(token)
    if key in _SINGLE and len(parts) > 1:
        raise ValueError("该动作只能绑定一个按键。")
    return ", ".join(parts)


def _merge(*values):
    result = {}
    for value in values:
        for part in value.split(","):
            token = part.strip()
            if token.lower() not in _UNBOUND:
                result.setdefault(token.lower(), token)
    return ", ".join(result.values()) or "none"


def _name(key):
    return _ALIASES.get(key.lower(), key.lower())


def _set(ini, key, value):
    # Native bindings ignore section headings and accumulate repeated button/axis rows.
    hits = [(i, section, name) for i, section, name, _ in ini.entries() if _name(name) == key.lower()]
    for i, _, _ in reversed(hits[1:]):
        del ini.lines[i]
    _, section, name = hits[0] if hits else (None, "", key)
    ini.set(section, name, value)


_PITCH = ("AircraftPitchForward", "AircraftPitchBack")
_MULTI.update(k.lower() for k in _PITCH)
_PITCH_PAIRS = (("Shift", "Ctrl"), ("Y", "H"), ("U", "J"), ("Num8", "Num5"), ("Num8", "Num2"))
_FLIGHT = {
    "AircraftPitchForward": ("前进 / 压低机头", "W"),
    "AircraftPitchBack": ("后退 / 抬高机头", "S"),
    "AircraftThrottleUp": ("上升 / 加大油门", "Shift"),
    "AircraftThrottleDown": ("下降 / 减小油门", "Ctrl"),
    "AircraftFire": ("开火 / 机载武器", "Mouse1, Space"),
}
_TAG = " # GTA6Club pilot"


def _values(ini):
    values = {}
    for _, _, key, entry in ini.entries():
        name, value = _name(key), entry[4].strip()
        values[name] = _merge(values.get(name, ""), value) if name in _MULTI else value
    return values


def _sides(token):
    vk = held_vk(token)
    return {16:{160,161}, 17:{162,163}, 18:{164,165}}.get(vk, {vk} if vk else set())


def _pilot(values):
    """Mirror VODKA FlightControls::resolve. Both directions must have a usable key."""
    def keys(name, default=""):
        return set().union(*(_sides(t) for t in values.get(name.lower(), default).split(",")))
    busy = set(range(0x74,0x7a)) | {0xdb,0xdd}
    for name in ("LT","RT","MoveLeft","MoveRight","MoveUp","MoveDown","LookLeft","LookRight","LookUp","LookDown"):
        busy.update(keys(name))
    for name, default in (("AircraftYawLeft","Q"), ("AircraftYawRight","E"), ("RightStickMouse","Alt"), ("Focus","CapsLock")):
        busy.update(keys(name, default))
    buttons = {name:keys(name) for name in ("A","B","X","Y","LB","RB","LS","RS","Menu","View",
                                          "DpadUp","DpadDown","DpadLeft","DpadRight")}
    gear = keys("AircraftGear","G")
    if gear & busy or any(gear & bound for name,bound in buttons.items() if name != "LS"):
        gear = set()
    busy.update(gear)
    for name,bound in buttons.items():
        if name == "A":
            bound -= _sides("Shift")
        if name == "LS" and gear:
            bound -= _sides("Ctrl")
        busy.update(bound)

    def usable(pair):
        a,b = pair
        def direction(value, opposite):
            blocked = busy.union(*(_sides(t) for t in opposite.split(",")))
            return ", ".join(t.strip() for t in value.split(",") if _sides(t) and not _sides(t) & blocked)
        return (direction(a,b),direction(b,a))

    explicit = any(k.lower() in values for k in _PITCH)
    raw = tuple(values.get(k.lower(),"none") for k in _PITCH) if explicit else _PITCH_PAIRS[0]
    active = usable(raw)
    suggested = next((pair for pair in _PITCH_PAIRS if all(usable(pair))), None)
    return explicit, active if all(active) else None, suggested


def _flight_keys(ini, values):
    # Club 0.8.1 used Shift/Ctrl or the first available alternate pair.
    # Keep effective, individually assigned F10 pitch keys as the initial
    # physical bindings. Never treat MoveUp or RT as an editable pilot key.
    explicit, active, suggested = _pilot(values)
    keys = {key: default for key, (_, default) in _FLIGHT.items()}
    if explicit and active:
        # Ignore case and aliases on older presets. Never import a pitch
        # alternate that would simultaneously fire or change altitude.
        blocked = _sides("Shift") | _sides("Ctrl") | _sides("Mouse1") | _sides("Space")
        pitch = tuple(", ".join(t.strip() for t in value.split(",") if not _sides(t) & blocked)
                      for value in active)
        if all(pitch) and (not suggested or tuple(map(held_vk, pitch)) != tuple(map(held_vk, suggested))):
            keys.update(zip(_PITCH, pitch))
    saved = ini.values()
    return {k: saved.get(("", k.lower()), value) for k,value in keys.items()}


def _pilot_routes(ini, flight, separate_pitch, *, native_fire=False):
    """Give the foreground pilot adapter one isolated keyboard output per action.

    Repeated bindings are native alternatives. Use non-primary F13..F24 slots,
    never mouse messages (VODKA reconciles those with physical button state).
    The original rows stay intact for foot, cars, passengers and F10.
    """
    from .work_input import physical_groups
    values = _values(ini)
    explicit, active, _ = _pilot(values)
    if not separate_pitch:
        active = None
    move = ("MoveUp", "MoveDown")
    # In 0.9 the alternate yaw layout can consume RB. Route the Club fire
    # action through the pilot-only override in that layout, leaving foot RB
    # and the original single-value AircraftFire row intact after cleanup.
    use_fire = native_fire and values.get("aircraftbumperyaw", "").lower() in ("1", "true", "on", "yes")
    targets = (*(_PITCH if active else move), "RT", "LT", "AircraftFire" if use_fire else "RB")
    occupied = {held_vk(t) for value in (*values.values(), *flight.values()) for t in value.split(",")}
    available = [vk for vk in range(0x7C, 0x88) if vk not in occupied]
    if len(available) < len(targets):
        raise ValueError("飞行控制需要 5 个空闲的 F13 到 F24 按键，请在键鼠映射中调整。")
    # AutoPadLayout is inferred from *all* bindings when the setting is
    # absent. Preserve that decision before adding any extra alternatives.
    if "autopadlayout" not in values and "auto_pad_layout" not in values:
        def codes(text):
            return tuple(dict.fromkeys(held_vk(t) for t in text.split(",") if held_vk(t)))
        stock = all(codes(values.get(k.lower(), default if k in _SINGLE else _MISSING_BINDINGS.get(k, "none"))) == codes(default)
                    for _,rows in _SCENES.values() for k,_,default,_ in rows)
        stock = stock and active == _PITCH_PAIRS[0] and codes(values.get("horn", "N")) == (ord("N"),)
        if stock:
            ini._insert(len(ini.lines), "AutoPadLayout = 1" + _TAG)
    # Adding even one explicit pitch line disables both implicit directions.
    # Keep those defaults available to fixed-wing pilots without the adapter.
    if active and not explicit:
        for key, value in zip(_PITCH, active):
            ini._insert(len(ini.lines), f"{key} = {value}" + _TAG)
    outputs = available[:len(targets)]
    for key,vk in zip(targets, outputs):
        ini._insert(len(ini.lines), f"{key} = 0x{vk:02X}" + _TAG)
    # Suppress the old triggers and both axes, even if a new binding was
    # cleared. Otherwise an unclaimed Mouse1 or W still raises the helicopter.
    masked = _merge(*(values.get(k.lower(),"") for k in (*move, "RT", "LT")), *(active or ()))
    return physical_groups([*(flight[k] for k in _FLIGHT), masked]) + "/" + "".join(f"{vk:02X}" for vk in outputs)


def _without_routes(raw):
    ini = _Ini(raw)
    ini.lines = [line for line in ini.lines if not line.rstrip().endswith(_TAG)]
    return ini


class VodkaControls:
    stick_layout = "vodka"

    def __init__(self, paths):
        self.paths = paths
        self.controls_path = paths.kernel / "vodka/bindings.ini"
        self.flight_path = self.controls_path.with_name("club-flight.ini")

    def _document(self, raw):
        if raw is not None:
            ini = _without_routes(raw)
            values = _values(ini)
            # The core seeds its stock actions only for option-only files.
            # Adding our extra RT/LT rows first would prevent that fallback.
            if _MULTI.isdisjoint(values):
                for _, rows in _SCENES.values():
                    for key, _, default, _ in rows:
                        if key.lower() not in values:
                            ini.set("", key, default)
            # A former Club switch wrote 0 here for the entire session. The
            # runtime adapter now owns that transition; keep the baseline normal.
            _set(ini, "KeyboardDriving", "1")
            _set(ini, "Enabled", "1")
            return ini
        ini = _Ini(b"")
        old = NativeLarpControls(self.paths, self.paths.selected_larp_variant)
        previous = {}
        if old.controls_path.is_file() or self.paths.controls.is_file():
            view = old.keyboard()
            previous = {row["key"]: row["value"] for scene in view["scenes"] for row in scene["bindings"]}
            previous.update({row["key"]: row["value"] for row in view["mouse"]})
        for name, value in (("Enabled", "1"), ("NativeAim", "1"), ("MenuMouse", "1"), ("NativeActions", "1"),
                            ("WheelWeaponSwitch", "1"), ("SprintMode", "tap"), ("KeyboardDriving", "1")):
            ini.set("", name, value)
        for key, (name, field) in _MOUSE_FIELDS.items():
            carry = key in ("vehicle_auto_center", "invert_y")
            ini.set("", name, previous.get(key, field["default"]) if carry else field["default"])
        global_keys = _Ini(_bytes(self.paths.controls)).values()
        for _, rows in _SCENES.values():
            for key, _, default, old_key in rows:
                value = previous.get(old_key, default)
                explicit = global_keys.get(("", key.lower()))
                if key.startswith("Look"):
                    value = global_keys.get(("", key.lower()), default)
                elif key in ("RT", "LT"):
                    value = _merge(global_keys.get(("", key.lower()), default), previous.get(old_key, "none"))
                elif key in ("A", "B"):
                    value = _merge(explicit if explicit is not None else value,
                                   previous.get("confirm" if key == "A" else "cancel", "none"))
                elif explicit is not None:
                    value = explicit
                if explicit is not None and explicit.lower() in _UNBOUND:
                    value = "none"
                try:
                    value = _binding(key, value.split(",")[0] if key in _SINGLE else value)
                except ValueError:
                    value = default
                ini.set("", key, value)
        return ini

    def prepare_controls(self, *, pilot_env=None):
        raw = _bytes(self.controls_path)
        ini = self._document(raw)
        if pilot_env is not None:
            from . import component_store
            from .vodka import _at_least
            selected = component_store.active(self.paths, "vodka")
            separate_pitch = not selected or _at_least(selected.get("version"), "v0.7.0")
            flight = _flight_keys(_Ini(_bytes(self.flight_path)), _values(ini))
            native_fire = _at_least((selected or {}).get("version"), "v0.9.0-rc.4")
            pilot_env["GTA6CLUB_FLIGHT_BINDINGS"] = _pilot_routes(ini, flight, separate_pitch, native_fire=native_fire)
        _commit([(self.controls_path, raw, ini.encode())])
        return self.controls_path

    def clear_pilot_routes(self):
        # F10 may have rewritten other rows while the game was running.
        # Re-read the player file instead of restoring a stale snapshot.
        raw = _bytes(self.controls_path)
        if raw:
            _commit([(self.controls_path, raw, _without_routes(raw).encode())])

    def keyboard(self):
        values = _values(self._document(_bytes(self.controls_path)))
        flight = _flight_keys(_Ini(_bytes(self.flight_path)), values)
        scenes = []
        for sid, (label, rows) in _SCENES.items():
            bindings = []
            if sid == "flight":
                for key, (title, _) in _FLIGHT.items():
                    bindings.append(dict(key=key, label=title, shortLabel=title.partition(" / ")[0], value=flight[key],
                                         inherited=False, supportsAlternates=True, supportsWheel=False))
            for key, title, default, _ in rows:
                fallback = default if key in _SINGLE else _MISSING_BINDINGS.get(key, "none")
                bindings.append({"key": key, "label": title, "shortLabel": title,
                                 "value": _merge(values.get(key.lower(), fallback)), "inherited": False,
                                 "supportsAlternates": key not in _SINGLE})
            scenes.append({"id": sid, "label": label, "bindings": bindings})
        common = {row["key"]: row for row in scenes[0]["bindings"]}
        for sid, title in (("car", "驾驶"), ("work", "工程车"), ("fishing", "钓鱼")):
            labels = _SCENE_KEYS[sid]
            bindings = [dict(common[key], label=text, shortLabel=text, bindingScene="global")
                        for key, text in labels.items()]
            existing = next((s for s in scenes if s["id"] == sid), None)
            if existing:
                existing.update(label=title, bindings=bindings + existing["bindings"])
            else:
                scenes.append({"id": sid, "label": title, "bindings": bindings})
        mouse = []
        for key, (name, field) in _MOUSE_FIELDS.items():
            value = values.get(name.lower(), _MISSING_OPTIONS.get(key, field["default"]))
            if key in ("vehicle_auto_center", "invert_y"):
                value = {"on": "1", "true": "1", "yes": "1", "stock": "1", "off": "0", "false": "0", "no": "0"}.get(value.lower(), value.lower())
            elif key == "prompts":
                value = {"kb": "keys", "keyboard": "keys", "keycaps": "keys", "ps": "playstation", "dualsense": "playstation"}.get(value.lower(), value.lower())
            mouse.append({**field, "key": key, "value": value})
        return {"available": True, "stickLayout": "vodka", "active": "vodka", "profiles": [{"id": "vodka", "name": "VODKA 键鼠"}],
                "scenes": scenes, "mouse": mouse,
                "supportsProfiles": False, "supportsController": False, "supportsGestures": False, "supportsInherit": False,
                "supportsAlternates": True, "supportsWheel": True}

    def save_keys(self, changes):
        if not isinstance(changes, list):
            raise ValueError("键位修改应为列表。")
        raw = _bytes(self.controls_path)
        ini = self._document(raw)
        saved_flight = _bytes(self.flight_path)
        flight = _Ini(saved_flight)
        flight_changed = False
        for row in changes:
            if not isinstance(row, dict):
                raise ValueError("键位条目格式无效。")
            scene, key, value = row.get("scene"), row.get("key"), row.get("value")
            if isinstance(scene, str) and isinstance(key, str) and key in _SCENE_KEYS.get(scene, {}):
                scene = "global"
            if scene == "mouse" and key in _MOUSE_FIELDS:
                name, field = _MOUSE_FIELDS[key]
                if field["type"] == "number":
                    try:
                        num = float(value)
                    except (ValueError, TypeError):
                        num = math.nan
                    if not field["min"] <= num <= field["max"]:
                        raise ValueError("灵敏度超出可用范围。")
                    value = format(num, ".6g")
                elif value not in [o["value"] for o in field["options"]]:
                    raise ValueError("请选择可用的鼠标设置。")
                _set(ini, name, value)
            elif scene == "flight" and isinstance(key, str) and key in _FLIGHT and not row.get("inherit"):
                value = _binding(key, value)
                if value != "none" and any(not held_vk(t) for t in value.split(",")):
                    raise ValueError("飞行操作请选择键盘键或鼠标按钮。")
                flight.set("", key, value)
                flight_changed = True
            elif scene in _SCENES and any(key == action[0] for action in _SCENES[scene][1]) and not row.get("inherit"):
                _set(ini, key, _binding(key, value))
            else:
                raise ValueError("请选择 VODKA 支持的操作。")
        edits = []
        if flight_changed:
            edits.append((self.flight_path, saved_flight, flight.encode()))
        if raw is None or ini.encode() != self._document(raw).encode():
            # Keep the currently running session's extra inputs across live edits.
            if raw:
                ini.lines.extend(line for line in _Ini(raw).lines if line.rstrip().endswith(_TAG))
            edits.append((self.controls_path, raw, ini.encode()))
        _commit(edits)
        return self.keyboard()
