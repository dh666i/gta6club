"""Read and edit keyboard, mouse and picture settings for the local player."""

import codecs
import copy
import json
import math
import re
import time
import uuid

from .paths import Paths, atomic_bytes


# These names are persisted in the player's settings. Values in the picture group are also
# understood by the bundled release, including its 120/240 FPS adaptation.
def _select(key, label, group, default, choices):
    return {"key": key, "label": label, "group": group, "default": default, "type": "select",
            "options": [{"value": value, "label": name} for value, name in choices]}


def _toggle(key, label, group, default):
    return {"key": key, "label": label, "group": group, "default": default, "type": "bool"}


# These values are read and written by LARP's F10 picture menu. Its literal
# `default` leaves the game's setting alone, including when later builds change it.
_GAME_DEFAULT = ("default", "跟随游戏")
_FOV_CHOICES = [_GAME_DEFAULT] + [(str(degrees), f"{degrees}°") for degrees in range(80, 121, 5)]
_EFFECT_CHOICES = [_GAME_DEFAULT, ("off", "关闭"), ("on", "开启")]
_LARP_131_PICTURE = [
    _select("fov_third_on_foot", "步行 · 第三人称视角", "视角与特效", "default", _FOV_CHOICES),
    _select("fov_third_vehicle", "载具 · 第三人称视角", "视角与特效", "default", _FOV_CHOICES),
    _select("fov_first_on_foot", "步行 · 第一人称视角", "视角与特效", "default", _FOV_CHOICES),
    _select("fov_first_vehicle", "载具 · 第一人称视角", "视角与特效", "default", _FOV_CHOICES),
    _select("vignette", "画面暗角", "视角与特效", "default", _EFFECT_CHOICES),
    _select("film_grain", "胶片颗粒（实验）", "视角与特效", "default", _EFFECT_CHOICES),
    _select("lens_flares", "镜头光晕（实验）", "视角与特效", "default", _EFFECT_CHOICES),
    _select("hdr_paper_white", "HDR 纸白亮度", "显示", "default", [_GAME_DEFAULT] +
            [(str(nits), f"{nits} 尼特") for nits in (80, 100, 120, 150, 203, 250, 300, 400, 500)]),
    _select("hdr_peak_nits", "HDR 峰值亮度", "显示", "default", [_GAME_DEFAULT] +
            [(str(nits), f"{nits} 尼特") for nits in (400, 600, 800, 1000, 1500, 2000, 4000)]),
]
_NATIVE_PICTURE = {field["key"] for field in _LARP_131_PICTURE}


_FIELDS = [
    _select("console", "主机档位", "显示", "series-x", [("series-x", "Xbox Series X"), ("series-s", "Xbox Series S")]),
    _select("resolution", "输出分辨率", "显示", "2560x1440", [(f"{w}x{h}", f"{w} × {h}") for w, h in
        [(1280, 720), (1664, 936), (1920, 1080), (2560, 1440), (3440, 1440), (3840, 2160), (5120, 1440)]]),
    _select("display_mode", "显示模式", "显示", "windowed", [("windowed", "窗口"), ("borderless", "无边框")]),
    _toggle("stretch", "拉伸到窗口大小", "显示", True),
    _toggle("hdr", "HDR 输出", "显示", False),
    _select("frame_rate", "渲染帧率上限", "性能", "120", [(v, f"{v} FPS") for v in ["30", "40", "60", "120", "240"]]),
    _select("upscaler", "超分辨率", "性能", "", [("", "自动"), ("off", "关闭"), ("dlss", "NVIDIA DLSS"), ("fsr", "AMD FSR")]),
    _select("upscaler_mode", "超分辨率质量", "性能", "quality", [("native", "原生抗锯齿"), ("ultra quality", "超高质量"),
        ("quality", "质量"), ("balanced", "平衡"), ("performance", "性能"), ("ultra performance", "超高性能")]),
    _select("frame_generator", "帧生成方式", "性能", "", [("", "自动"), ("dlss", "NVIDIA DLSS"), ("fsr", "AMD FSR"), ("mvfg", "MVFG")]),
    _select("frame_generation", "帧生成倍率", "性能", "off", [("off", "关闭")] + [(f"{i}x", f"{i}×") for i in range(2, 7)]),
    _select("reflex", "NVIDIA Reflex", "性能", "on", [("off", "关闭"), ("on", "开启"), ("boost", "开启并增强")]),
    _select("texture_detail", "纹理细节", "性能", "full", [("full", "完整"), ("1 level down", "降低一级"), ("2 levels down", "降低两级")]),
    _select("card_budget_mb", "显存预算", "性能", "", [("", "自动")] + [(str(n), f"{n} MB") for n in [4096, 6144, 8192, 10240, 12288, 16384]]),
    _select("stream_budget_mb", "资源流送预算", "性能", "", [("", "自动")] + [(str(n), f"{n} MB") for n in [2000, 3000, 4000, 5000, 6000]]),
    _toggle("perf_overlay", "性能叠加层", "性能", False),
    _toggle("nvapi_cvv", "CPU 可见显存", "性能", False),
    _toggle("first_person", "第一人称视角", "游戏", False),
    _toggle("skip_intro", "跳过开场标识", "游戏", False),
    _toggle("skip_bink", "跳过非循环视频", "游戏", False),
    _toggle("tv_compat", "电视绿屏兼容", "游戏", False),
    _toggle("advisor", "性能建议", "游戏", True),
    *_LARP_131_PICTURE,
]
_FIELD_MAP = {f["key"]: f for f in _FIELDS}
_BUDGET_KEYS = {"card_budget_mb": "card_budget", "stream_budget_mb": "stream_budget"}


def valid_budget(key, value):
    return (key in _BUDGET_KEYS and isinstance(value, str) and re.fullmatch(r"[0-9]{1,7}", value) is not None
            and 1 <= int(value) <= 1048576)


_PICTURE = {"resolution", "frame_rate", "upscaler", "upscaler_mode", "frame_generation", "frame_generator",
            "reflex", "texture_detail", "nvapi_cvv", "first_person"} | _NATIVE_PICTURE
_MOUSE = {
    "sensitivity": {"label": "鼠标灵敏度", "type": "number", "default": "1.000", "min": 0.05, "max": 10, "step": 0.001},
    "ads_sensitivity": {"label": "瞄准灵敏度倍率", "type": "number", "default": "1.00", "min": 0.1, "max": 2, "step": 0.01},
    "invert_y": _select("invert_y", "反转鼠标纵轴", "鼠标", "0", [("0", "关闭"), ("1", "开启")]),
    "keyboard_driving": _select("keyboard_driving", "键盘驾驶", "鼠标", "1", [("1", "开启"), ("0", "关闭")]),
    "vehicle_auto_center": _select("vehicle_auto_center", "载具视角回正", "鼠标", "0", [("0", "关闭"), ("auto", "延时回正"), ("1", "开启")]),
    "walk": {"label": "步行修饰键", "type": "text", "default": "none"},
}

_SCENES = {"global": "通用", "on_foot": "步行", "car": "汽车", "motorcycle": "摩托车", "bicycle": "自行车",
           "flight": "飞行器", "passenger": "乘客", "menu": "菜单", "car_quick_select": "载具快捷菜单", "phone": "手机"}
_HELPERS = {"leftstickup": "左摇杆向上", "leftstickdown": "左摇杆向下", "leftstickleft": "左摇杆向左",
            "leftstickright": "左摇杆向右", "rightstickup": "视角向上", "rightstickdown": "视角向下",
            "rightstickleft": "视角向左", "rightstickright": "视角向右"}
_STICK_DRAGS = {"left_stick_drag": ("Mouse4", "U"), "right_stick_drag": ("Mouse5", "O")}
_CAR_AXES = {"LeftStickUp": "PageUp", "LeftStickDown": "PageDown"}
_STICK_ALIASES = {"mouse4": {"xbutton1", "0x05", "0x5"}, "mouse5": {"xbutton2", "0x06", "0x6"},
                  "u": {"0x55"}, "o": {"0x4f"}, "pageup": {"pgup", "0x21"}, "pagedown": {"pgdn", "0x22"}}
_GLOBAL_LABELS = {
    "left_stick_drag": "按住拖动左摇杆（钓鱼等操作）", "right_stick_drag": "按住拖动右摇杆（钓鱼等操作）",
    "MoveUp": "向前移动 / 油门", "MoveDown": "向后移动 / 刹车", "MoveLeft": "向左移动", "MoveRight": "向右移动",
    "LookUp": "视角向上", "LookDown": "视角向下", "LookLeft": "视角向左", "LookRight": "视角向右",
    "RT": "开火", "LT": "瞄准", "A": "跳跃 / 确认", "B": "躲避 / 返回", "X": "换弹", "Y": "上下车 / 互动",
    "LB": "武器轮盘", "RB": "掩体 / 手刹", "LS": "冲刺", "RS": "向后看", "Menu": "暂停菜单", "View": "地图",
    "DpadUp": "方向上 / 手机", "DpadDown": "方向下", "DpadLeft": "方向左", "DpadRight": "方向右",
    "LS+RS": "专注", "LT+DpadLeft": "切换瞄准肩", "DriverHorn": "鸣笛", "DriverHeadlights": "车灯",
    "DriverDuck": "车内低头", "FlightPitchDown": "压低机头", "FlightPitchUp": "抬高机头",
    "FlightYawLeft": "向左偏航", "FlightYawRight": "向右偏航", "FlightRollLeft": "向左滚转", "FlightRollRight": "向右滚转",
    "FlightThrottleUp": "增加推力", "FlightThrottleDown": "减少推力", "FlightFire": "机载武器", "FlightGear": "起落架",
}
_GLOBAL_ACTIONS = {key.lower() for key in _GLOBAL_LABELS}
_GESTURES = {"tap", "toggle", "hold", "long_press", "double_tap", "tap_hold"}
_NAMED = set("""mouse1 lmb leftmouse mouse2 rmb rightmouse mouse3 mmb mouse4 xbutton1 mouse5 xbutton2 wheelup wheeldown
space spacebar shift lshift left_shift leftshift rshift right_shift rightshift ctrl control lctrl lcontrol left_ctrl leftctrl
rctrl rcontrol right_ctrl rightctrl alt menu lalt lmenu left_alt leftalt ralt rmenu right_alt rightalt tab enter return esc escape
backspace back up arrow_up down arrow_down left arrow_left right arrow_right capslock caps insert ins delete del home end
pageup pgup pagedown pgdn nummultiply numpadmultiply num* numadd numpadadd numplus num+ numsubtract numpadsubtract
numminus num- numdecimal numpaddecimal num. numdivide numpaddivide num/ minus - equals plus = comma period dot . slash /
semicolon lbracket [ rbracket ] backslash grave tilde quote""".split()) | {chr(39), chr(92), chr(96)}
_KEY = re.compile(r"(?:[a-z0-9]|0x[0-9a-f]{1,2}|f(?:[1-9]|1[0-2])|num(?:pad)?[0-9])\Z", re.I)
_PAIR = re.compile(r"^(\s*)([^=;#\[\]\r\n]+?)(\s*=\s*)(.*?)(\s*[;#].*|\s*)$")
_SECTION = re.compile(r"^\s*\[([^\]\r\n]+)\]\s*(?:[;#].*)?$")


def _bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _decode(data):
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        bom = data[:2]
        encoding = "utf-16-le" if bom == codecs.BOM_UTF16_LE else "utf-16-be"
    else:
        bom = codecs.BOM_UTF8 if data.startswith(codecs.BOM_UTF8) else b""
        encoding = "utf-8"
    try:
        return data[len(bom):].decode(encoding), encoding, bom
    except UnicodeError:
        raise ValueError("配置文件编码无法识别，请使用 UTF-8 或带字节序标记的 UTF-16。") from None


class _Ini:
    """Edit individual values while keeping comments, newline style and byte order."""
    def __init__(self, raw):
        text, self.encoding, self.bom = _decode(raw or b"")
        self.newline = "\r\n" if "\r\n" in text or not text else "\n"
        self.lines = text.splitlines(keepends=True)

    def entries(self):
        section = ""
        for i, line in enumerate(self.lines):
            plain = line.rstrip("\r\n")
            header = _SECTION.fullmatch(plain)
            if header:
                section = header[1].strip().lower()
            else:
                pair = _PAIR.fullmatch(plain)
                if pair:
                    yield i, section, pair[2].strip(), pair

    def values(self):
        return {(sec, key.lower()): match[4].strip() for _, sec, key, match in self.entries()}

    def set(self, section, key, value, *, exact_section=False):
        # LARP's shared settings reader accepts keys outside their display section.
        hits = [(i, m) for i, sec, name, m in self.entries()
                if (sec == section or section == "picture" and not exact_section) and name.lower() == key.lower()]
        if value is None:
            for i, _ in reversed(hits):
                del self.lines[i]
            return
        if hits:
            for i, match in hits:
                if match[4].strip() != value:
                    eol = self.lines[i][len(self.lines[i].rstrip("\r\n")):]
                    self.lines[i] = "".join([match[1], match[2], match[3], value, match[5], eol])
            return
        current = ""
        insertion = 0 if not section else None
        for i, line in enumerate(self.lines):
            header = _SECTION.fullmatch(line.rstrip("\r\n"))
            if header:
                current = header[1].strip().lower()
            if current == section:
                insertion = i + 1
        if insertion is None:
            insertion = len(self.lines)
            self._insert(insertion, f"[{section}]")
            insertion += 1
        self._insert(insertion, f"{key} = {value}")

    def _insert(self, i, text):
        if i and not self.lines[i - 1].endswith(("\r", "\n")):
            self.lines[i - 1] += self.newline
        self.lines.insert(i, text + self.newline)

    def encode(self):
        return self.bom + "".join(self.lines).encode(self.encoding)


def _object(raw, default, name):
    if raw is None:
        return default
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError(f"{name} 格式损坏，请先检查原文件。") from None
    if not isinstance(data, dict):
        raise ValueError(f"{name} 应为 JSON 对象。")
    return data


def _json_bytes(raw, data):
    _, encoding, bom = _decode(raw or b"")
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if raw:
        sample, _, _ = _decode(raw)
        if "\r\n" in sample:
            text = text.replace("\n", "\r\n")
        if sample.endswith("\n"):
            text += "\r\n" if "\r\n" in sample else "\n"
    return bom + text.encode(encoding)


def _commit(edits):
    changed = [(p, old, new) for p, old, new in edits if old != new]
    installed = []
    try:
        for path, old, new in changed:
            if _bytes(path) != old:
                raise ValueError("配置刚被其他程序修改，请刷新后重试。")
            if new is None:
                path.unlink(missing_ok=True)
            else:
                atomic_bytes(path, new)
            installed.append((path, old, new))
    except (OSError, ValueError):
        for path, old, new in reversed(installed):
            if _bytes(path) == new:
                if old is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_bytes(path, old)
        raise


def rollback_config_edits(edits):
    """Restore only files whose content still matches this operation's last write."""
    errors = []
    for path, previous, written in reversed(edits):
        try:
            if _bytes(path) != previous:
                _commit([(path, written, previous)])
        except (OSError, ValueError):
            errors.append(path.name)
    return errors


def _normal_keys(value):
    if not isinstance(value, str) or "\n" in value or "\r" in value:
        raise ValueError("按键应为单行文本。")
    value = value.strip()
    if not value or value.casefold() == "none":
        return "none"
    parts = []
    for piece in value.split(","):
        name, colon, gesture = piece.strip().partition(":")
        token = name.strip().lower()
        if token not in _NAMED and not _KEY.fullmatch(token):
            raise ValueError(f"LARP 无法识别按键「{name}」。")
        if colon and gesture.strip().lower() not in _GESTURES:
            raise ValueError(f"LARP 无法识别触发方式「{gesture}」。")
        parts.append(name.strip() + (":" + gesture.strip().lower() if colon else ""))
    return ", ".join(parts)


def _section(scene):
    return "" if scene == "global" else "scene." + scene


def _profile_rows(bindings):
    for entry in bindings.get("entries", []):
        yield "global", entry["action"], entry
    for rule in bindings.get("scene_rules", []):
        yield rule["scene"], rule["target"], rule


def _bind(bindings, entries, scene, key):
    item = entries.get((scene, key))
    if item is None:
        if scene == "global":
            item = {"action": key, "label": _GLOBAL_LABELS.get(key, _HELPERS.get(key.lower(), key))}
            bindings["entries"].append(item)
        else:
            item = {"scene": scene, "target": key}
            bindings.setdefault("scene_rules", []).append(item)
        entries[scene, key] = item
    return item


def _known(key):
    return key in _GLOBAL_LABELS or key.lower() in _HELPERS


def _in_scene(key, scene):
    if key in _STICK_DRAGS:
        return scene == "global"
    if key.startswith("Flight"):
        return scene == "flight"
    if key == "DriverDuck":
        return scene == "car"
    if key.startswith("Driver"):
        return scene in ("car", "bicycle", "motorcycle")
    return key != "LT+DpadLeft" or scene == "on_foot"


def free_stick_keys(candidates, bindings):
    occupied = {part.partition(":")[0].strip().lower() for value in bindings for part in value.split(",")}
    return ", ".join(key for key in candidates
                     if not occupied.intersection({key.lower()} | _STICK_ALIASES[key.lower()])) or "none"


def _upgrade_stick_bindings(profile, ini, stock_file):
    bindings = profile["bindings"]
    entries = {(s, k): row for s, k, row in _profile_rows(bindings)}
    if not entries:
        return
    official = profile["id"] == "official" and profile.get("source") == "official" and profile.get("readonly") is True
    live = ini.values() if ini is not None else {}
    used = {(_section(s), k.lower()): row["keys"] for (s, k), row in entries.items()}
    used.update(live)
    for key, candidates in _STICK_DRAGS.items():
        if ("global", key) not in entries:
            value = live.get(("", key)) if not official else None
            if value is None:
                value = free_stick_keys(candidates, (v for (s, k), v in used.items() if k != key))
            _bind(bindings, entries, "global", key)["keys"] = value
        if ini is not None and ("", key) not in live:
            ini.set("", key, entries["global", key]["keys"])
    # Replace only the old read-only default with both axes explicitly disabled.
    if not official or not all(entries.get(("car", k), {}).get("keys", "").lower() == "none" for k in _CAR_AXES):
        return
    migrate_live = (stock_file and not any(("", k) in live for k in _STICK_DRAGS)
                    and all(live.get(("scene.car", k.lower()), "").lower() == "none" for k in _CAR_AXES))
    for key, candidate in _CAR_AXES.items():
        value = free_stick_keys((candidate,), (v for (s, k), v in used.items() if s in ("", "scene.car") and k != key.lower()))
        entries["car", key]["keys"] = value
        if migrate_live:
            ini.set("scene.car", key, value)


def _action_keys(key, value):
    keys = _normal_keys(value)
    if key in _STICK_DRAGS and any(":" in part or part.strip().lower() in ("wheelup", "wheeldown", "0x0e", "0x0f", "0xe", "0xf")
                                   for part in keys.split(",")):
        raise ValueError("拖动摇杆需要按住键盘键或鼠标按钮。")
    return keys


def _mouse_value(key, value):
    field = _MOUSE[key]
    if field["type"] == "number":
        try:
            n = float(value)
        except (ValueError, TypeError):
            n = math.nan
        if isinstance(value, bool) or not field["min"] <= n <= field["max"]:
            raise ValueError(f"{field['label']} 应在 {field['min']} 到 {field['max']} 之间。")
        return format(n, ".3f" if key == "sensitivity" else ".2f")
    if field["type"] == "select":
        if str(value) not in {o["value"] for o in field["options"]}:
            raise ValueError(f"{field['label']} 的取值不受支持。")
        return str(value)
    keys = _normal_keys(value)
    if ":" in keys:
        raise ValueError("步行修饰键仅支持按住。")
    return keys


class Settings:
    stick_layout = "club"

    def __init__(self, paths: Paths):
        self.paths = paths
        self.menu_path = paths.shared_settings.with_name("menu_style.ini")

    def graphics(self):
        from . import larp_picture
        if larp_picture.supported(self.paths):
            return larp_picture.Picture(self.paths).view()
        data = _object(_bytes(self.paths.settings_json), {}, "画质配置")
        menu = _Ini(_bytes(self.menu_path)).values()
        shared = {name.lower(): m[4].strip() for _, section, name, m in _Ini(_bytes(self.paths.shared_settings)).entries()
                  if name.lower() not in _NATIVE_PICTURE or section == "picture"}
        values, differences = {}, []
        for field in _FIELDS:
            key = field["key"]
            value = shared.get(key) if key in _PICTURE else None
            if key in _NATIVE_PICTURE:
                values[key] = value if value in (o["value"] for o in field["options"]) else field["default"]
                continue
            if value == "default":
                value = ""
            if field["type"] == "bool" and value is not None:
                value = value.lower() in ("on", "true", "1")
            if key in data and value is not None and data[key] != value:
                differences.append(key)
            values[key] = data.get(key, value if value is not None else field["default"])
            if key == "skip_bink" and isinstance(values[key], str):
                values[key] = values[key].lower() in ("1", "on", "true")
            if key in _BUDGET_KEYS and not values[key]:
                fallback = menu.get(("", _BUDGET_KEYS[key]))
                if valid_budget(key, fallback):
                    values[key] = fallback
        return {"values": values, "fields": _FIELDS, "differences": differences}

    def save_graphics(self, changes):
        from . import larp_picture
        if larp_picture.supported(self.paths):
            return larp_picture.Picture(self.paths).save(changes)
        if not isinstance(changes, dict):
            raise ValueError("画质修改应为键值对象。")
        raw = _bytes(self.paths.settings_json)
        doc = _object(raw, {}, "画质配置")
        original_ini = _bytes(self.paths.shared_settings)
        ini = _Ini(original_ini)
        selected = dict(self.graphics()["values"])
        for key, value in changes.items():
            field = _FIELD_MAP.get(key)
            if field is None:
                raise ValueError(f"未知画质设置「{key}」。")
            if field["type"] == "bool":
                if not isinstance(value, bool):
                    raise ValueError(f"{field['label']} 需要开启或关闭。")
            elif value not in [item["value"] for item in field["options"]] and not valid_budget(key, value):
                raise ValueError(f"{field['label']} 的取值不受支持。")
            selected[key] = value
            if key not in _NATIVE_PICTURE:
                doc[key] = value
            if key in _PICTURE:
                text = ("on" if value else "off") if isinstance(value, bool) else value
                ini.set("picture", key, text or "default")
        if changes.keys() & {"upscaler", "frame_generator", "frame_generation"} and selected["frame_generation"] != "off":
            if selected["upscaler"] == "off":
                raise ValueError("启用帧生成需要同时启用超分辨率。")
            if selected["frame_generator"] in ("fsr", "ditto") and selected["frame_generation"] != "2x":
                raise ValueError("当前帧生成方式仅支持 2×。")
        if changes:
            edits = []
            if changes.keys() - _NATIVE_PICTURE:
                edits.append((self.paths.settings_json, raw, _json_bytes(raw, doc)))
            if changes.keys() & _PICTURE:
                edits.append((self.paths.shared_settings, original_ini, ini.encode()))
            # Without a command-line value LARP falls back to the F10 menu.
            # Remove obsolete overrides in the same transaction as the preset.
            automatic = [native for key, native in _BUDGET_KEYS.items() if changes.get(key) == ""]
            if automatic:
                raw_menu = _bytes(self.menu_path)
                if raw_menu is not None:
                    menu = _Ini(raw_menu)
                    for name in automatic:
                        menu.set("", name, None)
                    edits.append((self.menu_path, raw_menu, menu.encode()))
            _commit(edits)
        return self.graphics()

    def _default_ini(self):
        path = self.paths.default_controls
        return _Ini(_bytes(path))

    def _profile_data(self, raw, fallback):
        base = {"entries": [], "scene_rules": [], "driver_duck_mode": "toggle", "walk_key": "", "sensitivity": 0.135}
        for _, sec, key, match in fallback.entries():
            if key in _GLOBAL_LABELS and not sec:
                base["entries"].append({"action": key, "label": _GLOBAL_LABELS[key], "keys": match[4].strip()})
            elif sec.startswith("scene.") and _known(key):
                base["scene_rules"].append({"scene": sec[6:], "target": key, "keys": match[4].strip()})
        official = {"id": "official", "name": "默认键鼠", "source": "official", "readonly": True, "updated_at": "内置", "bindings": base}
        default = {"version": 1, "active_profile_id": "official", "profiles": [official]}
        store = _object(raw, default, "键位方案")
        try:
            profiles = store["profiles"]
            if not isinstance(profiles, list) or not profiles:
                raise ValueError
            ids = set()
            for profile in profiles:
                if not isinstance(profile["id"], str) or profile["id"] in ids or not isinstance(profile["name"], str):
                    raise ValueError
                ids.add(profile["id"])
                bindings = profile["bindings"]
                if not isinstance(bindings, dict) or not isinstance(bindings["entries"], list) or not isinstance(bindings.get("scene_rules", []), list):
                    raise ValueError
                for scene, key, item in _profile_rows(bindings):
                    if not all(isinstance(x, str) for x in [scene, key, item["keys"]]):
                        raise ValueError
            active = next(p for p in profiles if p["id"] == store["active_profile_id"])
        except (KeyError, AttributeError, TypeError, ValueError, StopIteration):
            raise ValueError("键位方案文件结构不完整。请检查个人资料中的 profiles.json。") from None
        return store, active

    def _files(self):
        raw = _bytes(self.paths.profiles)
        source = _bytes(self.paths.controls)
        default = self._default_ini()
        store, active = self._profile_data(raw, default if default.lines else _Ini(source))
        ini = _Ini(source) if source is not None else default
        live = ini.values()
        club_file = any(s.startswith("scene.") for s, _ in live) or ("", "moveup") in live
        club_file = club_file and live.get(("", "profile"), "").lower() not in ("classic", "modern")
        stock = {(sec, k): value for (sec, k), value in default.values().items()
                 if sec.startswith("scene.") or k in _GLOBAL_ACTIONS}
        stock_file = raw is not None or (bool(stock) and all(live.get(k, "").casefold() == v.casefold() for k, v in stock.items()))
        for profile in store["profiles"]:
            _upgrade_stick_bindings(profile, ini if profile is active and source is not None and club_file else None, stock_file)
        if source is None:
            self._apply_profile(ini, active["bindings"])
        return raw, source, store, active, ini

    def keyboard(self):
        _, _, store, active, ini = self._files()
        values = ini.values()
        labels = dict(_GLOBAL_LABELS)
        rows = {scene: {} for scene in _SCENES}
        for scene, key, item in _profile_rows(active["bindings"]):
            if scene not in rows:
                continue
            if scene == "global":
                labels[key] = item.get("label", key)
            rows[scene][key] = values.get((_section(scene), key.lower()), item["keys"])
        # controls.ini is the currently active input, including edits made in the game.
        for _, sec, key, match in ini.entries():
            scene = "global" if not sec else sec[6:] if sec.startswith("scene.") else None
            if scene in rows and _known(key):
                rows[scene][key] = match[4].strip()
        scenes = []
        for scene, keys in rows.items():
            display = dict(keys)
            if scene != "global":
                for key, value in rows["global"].items():
                    if _in_scene(key, scene) and key not in display:
                        display[key] = rows["menu"].get("B", value) if scene == "phone" and key == "B" else value
            if scene == "car":
                for key in _CAR_AXES:
                    display.setdefault(key, "none")
            bindings = [{"key": key, "label": labels.get(key, _HELPERS.get(key.lower(), key)), "value": value,
                         "inherited": key not in keys, **({"supportsGestures": False, "supportsWheel": False}
                         if key in _STICK_DRAGS else {})} for key, value in display.items()]
            scenes.append({"id": scene, "label": _SCENES[scene], "bindings": bindings})
        mouse = [{**field, "key": key, "value": values.get(("", key), field["default"])} for key, field in _MOUSE.items()]
        return {"stickLayout": self.stick_layout, "active": active["id"], "profiles": [{"id": p["id"], "name": p["name"], "readonly": bool(p.get("readonly"))}
                for p in store["profiles"]], "scenes": scenes, "mouse": mouse}

    @staticmethod
    def _apply_profile(ini, bindings, previous=None):
        rows = list(_profile_rows(bindings))
        desired = {(_section(s), k.lower()) for s, k, _ in rows if s in _SCENES}
        previous_keys = {(_section(s), k.lower()) for s, k, _ in _profile_rows(previous or {}) if s in _SCENES}
        for _, sec, key, _ in list(ini.entries()):
            if (sec, key.lower()) not in desired and ((sec, key.lower()) in previous_keys or
                    (sec.startswith("scene.") and sec[6:] in _SCENES and _known(key))):
                ini.set(sec, key, None)
        for scene, key, item in rows:
            if scene in _SCENES and _known(key):
                if key in _STICK_DRAGS and scene != "global":
                    raise ValueError("拖动摇杆只能在通用键位中设置。")
                ini.set(_section(scene), key, _action_keys(key, item["keys"]))
        if "driver_duck_mode" in bindings:
            val = bindings["driver_duck_mode"]
            if val not in ("toggle", "hold"):
                raise ValueError("车内低头的触发方式无效。")
            ini.set("", "DriverDuckMode", val)
        if "walk_key" in bindings:
            ini.set("", "walk", _normal_keys(bindings["walk_key"]))
        if "sensitivity" in bindings:
            val = bindings["sensitivity"]
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not 0 < val <= 10:
                raise ValueError("鼠标灵敏度无效。")
            ini.set("", "sensitivity", f"{val / 0.135:.3f}")

    def ensure_controls(self):
        path = self.paths.controls
        raw, original, store, _, ini = self._files()
        if original is None and not ini.values().get(("", "moveup")):
            raise ValueError("找不到键位方案，请在程序目录中补全默认键位文件。")
        edits = [(path, original, ini.encode())]
        if raw is not None and store != _object(raw, {}, "键位方案"):
            edits.append((self.paths.profiles, raw, _json_bytes(raw, store)))
        _commit(edits)
        return path

    def select_profile(self, profile_id):
        raw, original, store, active, ini = self._files()
        selected = next((p for p in store["profiles"] if p["id"] == profile_id), None)
        if selected is None:
            raise ValueError("找不到所选键位方案。")
        if profile_id != active["id"] or original is None:
            self._apply_profile(ini, selected["bindings"], active["bindings"])
            store["active_profile_id"] = profile_id
            _commit([(self.paths.controls, original, ini.encode()), (self.paths.profiles, raw, _json_bytes(raw, store))])
        return self.keyboard()

    @staticmethod
    def effective_bindings(active, ini):
        """Collect the current file's bindings before saving or sharing an active profile."""
        bindings = copy.deepcopy(active["bindings"])
        entries = {(s, k): item for s, k, item in _profile_rows(bindings)}
        # F10 and text editors may have changed the INI since the launcher last saved its
        # profile. Keep those effective keys when saving a copy or switching back.
        for _, sec, key, match in ini.entries():
            scene = "global" if not sec else sec[6:] if sec.startswith("scene.") else None
            if scene in _SCENES and _known(key):
                _bind(bindings, entries, scene, key)["keys"] = match[4].strip()
        actual = ini.values()
        sensitivity = actual.get(("", "sensitivity"))
        if sensitivity:
            try:
                scale = float(sensitivity) * 0.135
                if math.isfinite(scale) and scale > 0:
                    bindings["sensitivity"] = round(scale, 6)
            except ValueError:
                pass
        if ("", "walk") in actual:
            walk = actual["", "walk"]
            bindings["walk_key"] = "" if walk.lower() == "none" else walk
        if actual.get(("", "driverduckmode")) in ("hold", "toggle"):
            bindings["driver_duck_mode"] = actual["", "driverduckmode"]
        return bindings

    def save_keys(self, changes):
        if not isinstance(changes, list):
            raise ValueError("键位修改应为列表。")
        raw, original, store, active, ini = self._files()
        editable = dict(active)
        bindings = editable["bindings"] = self.effective_bindings(active, ini)
        entries = {(s, k): item for s, k, item in _profile_rows(bindings)}
        modified = False
        controls_only = False
        for item in changes:
            if not isinstance(item, dict):
                raise ValueError("键位条目格式无效。")
            scene, key = item.get("scene"), item.get("key")
            if scene == "mouse" and isinstance(key, str) and key in _MOUSE:
                value = _mouse_value(key, item.get("value"))
                if value == ini.values().get(("", key), _MOUSE[key]["default"]):
                    continue
                ini.set("", key, value)
                if key == "sensitivity":
                    bindings["sensitivity"] = round(float(value) * 0.135, 6)
                    modified = True
                elif key == "walk":
                    bindings["walk_key"] = "" if value == "none" else value
                    modified = True
                else:
                    controls_only = True
                continue
            if not isinstance(scene, str) or scene not in _SCENES or not isinstance(key, str) or not _known(key):
                raise ValueError("场景或动作名称无效。")
            if scene != "global" and not _in_scene(key, scene):
                raise ValueError("所选动作不适用于这个场景。")
            if item.get("inherit") is True:
                if scene == "global":
                    raise ValueError("通用键位没有上级方案。")
                previous = entries.pop((scene, key), None)
                has_override = (_section(scene), key.lower()) in ini.values()
                if previous is not None:
                    bindings["scene_rules"].remove(previous)
                if previous is not None or has_override:
                    ini.set(_section(scene), key, None)
                    modified = True
                continue
            value = _action_keys(key, item.get("value"))
            previous = entries.get((scene, key))
            current_value = ini.values().get((_section(scene), key.lower()))
            if previous and previous["keys"] == value and current_value == value:
                continue
            _bind(bindings, entries, scene, key)["keys"] = value
            ini.set(_section(scene), key, value)
            if scene == "car" and key == "DriverDuck" and value != "none":
                suffixes = {part.split(":")[-1].strip().lower() for part in value.split(",")}
                if suffixes in ({"hold"}, {"toggle"}):
                    bindings["driver_duck_mode"] = next(iter(suffixes))
                    ini.set("", "DriverDuckMode", bindings["driver_duck_mode"])
            modified = True
        if modified:
            if editable.get("readonly"):
                editable.update(id="custom-" + uuid.uuid4().hex, name="自定义 · " + editable["name"], source="custom", readonly=False)
                store["profiles"].append(editable)
            else:
                store["profiles"][store["profiles"].index(active)] = editable
            editable["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            store["active_profile_id"] = editable["id"]
            _commit([(self.paths.controls, original, ini.encode()), (self.paths.profiles, raw, _json_bytes(raw, store))])
        elif controls_only:
            _commit([(self.paths.controls, original, ini.encode())])
        return self.keyboard()

