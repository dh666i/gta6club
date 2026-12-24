"""Darner's documented Windows play, preload, F1 settings and keyboard interfaces."""
import hashlib
import math
import re
import threading
from pathlib import Path

from .components import _release_key
from .paths import read_json
from .graphics_sdk import GraphicsSDK
from .fidelityfx import FidelityFX
from .health import preset as hardware_preset
from .keycodes import EXTENDED as _VK
from .mods import Mods
from .settings import Settings, _Ini, _bytes, _commit, _select, _toggle


CAPABILITIES = {
    "keyboard": True, "customBindings": True, "customPrompts": True,
    "scenes": False, "profiles": False, "mods": False,
    "ghst": True, "ghstExperimental": True, "precompile": True, "frameGeneration": True,
}
TITLE = "game_scarlett_master.exe"
_LOCK = threading.RLock()
_MENU = "darner-settings.txt"
_DLSS = {"off": "off", "native": "dlaa", "quality": "quality", "balanced": "balanced",
         "performance": "performance", "ultra performance": "ultraperformance"}
_S_HEIGHT = {"quality": "720", "balanced": "626", "performance": "540", "ultra performance": "360"}
_X_RES = {"1920x1080": "1080to1440", "2560x1440": "1440", "3840x2160": "4k"}
_S_RES = {"1920x1080": "", "2560x1440": "1440", "3840x2160": "4k"}
_FG = {"off": "0", **{f"{n}x": str(n) for n in range(2, 7)}}
_DISPLAY_MODE = {"windowed": "0", "borderless": "1", "stretch": "stretch"}
_BOUNDS = [("", "自动")] + [(str(n), f"{n} MB") for n in (4096, 6144, 8192, 10240, 12288, 16384)]
_FIELDS = [
    _select("console", "主机档位", "显示", "series-x", [("series-x", "Series X"), ("series-s", "Series S")]),
    _select("resolution", "画面尺寸", "显示", "2560x1440", [
        ("1920x1080", "1080p（Series X 输出 1440p）"), ("2560x1440", "2560 × 1440"), ("3840x2160", "3840 × 2160")]),
    _select("display_mode", "窗口模式", "显示", "windowed", [
        ("windowed", "窗口"), ("borderless", "无边框全屏"), ("stretch", "全屏拉伸")]),
    _toggle("hdr", "HDR", "显示", False),
    _select("upscaler_mode", "超分辨率质量", "显示", "quality", [
        ("off", "关闭"), ("native", "原生抗锯齿（Series X）"), ("quality", "质量"), ("balanced", "平衡"),
        ("performance", "性能"), ("ultra performance", "超高性能")]),
    _select("frame_rate", "帧率上限", "帧率", "120", [
        (str(n), f"{n} FPS") for n in (30, 40, 60, 90, 120, 144, 165, 240)] + [("1000", "不限")]),
    _select("frame_generator", "帧生成方式", "帧率", "auto", [
        ("auto", "自动"), ("dlss", "NVIDIA DLSS"), ("fsr", "AMD FSR 3"), ("fsr4", "AMD FSR 4（实验）")]),
    _select("frame_generation", "帧生成倍率", "帧率", "off", [
        (k, "关闭" if k == "off" else k.replace("x", "×")) for k in _FG]),
    _select("reflex", "NVIDIA Reflex", "帧率", "off", [("off", "关闭"), ("on", "开启"), ("boost", "开启并增强")]),
    _toggle("perf_overlay", "显示帧率", "帧率", True),
    _select("card_budget_mb", "显存预算", "显存", "", _BOUNDS),
    _select("stream_budget_mb", "资源流送预算", "显存", "", [("", "自动")] + [
        (str(n), f"{n} MB") for n in (1500, 2000, 2500, 3000, 4000, 5000, 6000)]),
    _select("texture_detail", "纹理细节", "显存", "high", [
        ("", "内核默认"), ("high", "高"), ("medium", "中"), ("half", "半分辨率"), ("low", "低")]),
]
_BY_KEY = {f["key"]: f for f in _FIELDS}
_MENU_KEYS = {
    "console": ("DARNER_MENU_CONSOLE", None), "display_mode": ("DARNER_FULLSCREEN", _DISPLAY_MODE),
    "upscaler_mode": ("DARNER_MENU_DLSS", _DLSS), "frame_rate": ("DARNER_MENU_FPS", None),
    "frame_generator": ("DARNER_MENU_FG_TYPE", None), "frame_generation": ("DARNER_MENU_FRAMEGEN", _FG),
    "reflex": ("DARNER_REFLEX", None), "card_budget_mb": ("DARNER_VRAM_BUDGET_MB", None),
    "stream_budget_mb": ("DARNER_STREAM_BUDGET_MB", None), "texture_detail": ("DARNER_TEXTURE_QUALITY", None),
    "hdr": ("DARNER_HDR", {False: "", True: "1"}), "perf_overlay": ("DARNER_FPS_LINE", {False: "0", True: "1"}),
}

# Darner's BINDINGS_ONLY path emits the named Xbox controls. Keeping the targets
# used with the same game save preserves its chosen in-game controller layout.
_BINDINGS = {
    "MoveUp": ("向前移动 / 油门", "W"), "MoveDown": ("后退 / 刹车", "S"),
    "MoveLeft": ("向左移动", "A"), "MoveRight": ("向右移动", "D"),
    "LookUp": ("视角向上", "I"), "LookDown": ("视角向下", "K"),
    "LookLeft": ("视角向左", "J"), "LookRight": ("视角向右", "L"),
    "RT": ("射击", "Mouse1"), "LT": ("瞄准", "Mouse2"), "X": ("换弹", "R"),
    "A": ("跳跃 / 确认", "Space, Enter"), "B": ("躲避 / 返回", "Ctrl, Backspace"),
    "LS": ("冲刺", "Shift"), "Y": ("互动 / 上下车", "F"),
    "LB": ("武器轮盘", "Tab"), "RB": ("掩体", "Q"), "RS": ("向后看", "Mouse3"),
    "Menu": ("暂停 / 退出菜单", "Esc"), "View": ("视角 / 地图", "V"),
    "DpadUp": ("方向上 / 手机", "Up"), "DpadDown": ("方向下", "Down"),
    "DpadLeft": ("方向左", "Left"), "DpadRight": ("方向右", "Right"),
}
_STANDARD = {k.lower(): k for k in ("Mouse1", "Mouse2", "Mouse3", "Mouse4", "Mouse5", "WheelUp", "WheelDown",
    "Backspace", "Tab", "Enter", "Shift", "Ctrl", "Alt", "LShift", "RShift", "LCtrl", "RCtrl", "LAlt", "RAlt",
    "Esc", "Space", "Left", "Up", "Right", "Down")}
_MOUSE = {"sensitivity": ("DARNER_MOUSE_SENS", "鼠标灵敏度", "0.0015"),
          "invert_y": ("DARNER_MOUSE_INVERT_Y", "反转鼠标纵轴", "0"),
          "keyboard_driving": ("DARNER_KEYBOARD_DRIVING", "键盘驾驶", "1"),
          "vehicle_auto_center": ("DARNER_VEHICLE_AUTO_CENTER", "载具视角回正", "0")}


def _values(ini):
    return {name.lower(): match[4].strip().strip('"\'') for _, _, name, match in ini.entries()}


def _set_flat(ini, key, value):
    # Darner's F1 bindings ignore [section] headers and read all rows. Put a new
    # value back in the original sections instead of leaving stale duplicates.
    sections = {section for _, section, name, _ in ini.entries() if name.lower() == key.lower()}
    for section in sections or {""}:
        ini.set(section, key, value)


def _option(key, value):
    field = _BY_KEY[key]
    if field["type"] == "bool":
        return isinstance(value, bool)
    return isinstance(value, str) and any(option["value"] == value for option in field["options"])


def _saved_value(value, table, fallback):
    if table is None:
        return value
    return next((key for key, item in table.items() if item == value), fallback)


def _binding(text):
    if not isinstance(text, str) or len(text) > 192 or "\n" in text or "\r" in text:
        raise ValueError("Darner 的键位必须是单行按键名称。")
    if text.strip().lower() in ("", "none"):
        return ""
    tokens = []
    for item in text.split(","):
        name = item.strip().lower()
        if name in _STANDARD:
            key = _STANDARD[name]
        elif re.fullmatch(r"[a-z0-9]", name):
            key = name.upper()
        elif name in _VK:
            key = f"0x{_VK[name]:02X}"
        elif re.fullmatch(r"0x[0-9a-f]{1,2}", name) and 0 < int(name, 16) < 255:
            key = f"0x{int(name, 16):02X}"
        else:
            raise ValueError(f"Darner 无法识别按键「{item.strip()}」。")
        if key not in tokens:
            tokens.append(key)
    return ", ".join(tokens)


class DarnerSettings:
    stick_layout = "darner"

    def __init__(self, paths):
        self.paths = paths
        self.home = paths.player_for_engine("darner")
        self.file = self.home / _MENU
        self.bindings = self.home / "bindings.ini"

    def _initial_graphics(self):
        values = {f["key"]: f["default"] for f in _FIELDS}
        # Import compatible choices on the first Club Darner run only.
        if self.paths.settings_json.is_file() or self.paths.shared_settings.is_file():
            previous = Settings(self.paths).graphics()["values"]
            values.update({k: previous[k] for k in _BY_KEY if k in previous and _option(k, previous[k])})
            values["texture_detail"] = {"full": "high", "1 level down": "medium", "2 levels down": "low"}.get(
                previous.get("texture_detail"), "high")
            if previous.get("upscaler") == "off":
                values.update(upscaler_mode="off", frame_generation="off")
            if previous.get("upscaler") == "fsr":
                values["frame_generator"] = "fsr4"
        if values["console"] == "series-s":
            if values["upscaler_mode"] == "native":
                values["upscaler_mode"] = "quality"
            if values["upscaler_mode"] == "off" and values["frame_generator"] != "fsr4":
                values["resolution"] = "1920x1080"
        return values

    def _read_graphics(self, raw):
        if raw is None:
            return self._initial_graphics()
        settings = _values(_Ini(raw))
        result = {f["key"]: f["default"] for f in _FIELDS}
        # An existing home may have a partial file written by F1. Under its
        # saved rows Darner uses PLAY_DEFAULTS and the play CLI's FPS default.
        result.update(upscaler_mode="native", frame_rate="1000", reflex="boost")
        for name, (key, table) in _MENU_KEYS.items():
            value = settings.get(key.lower())
            if value is not None:
                if name == "reflex" and not value:
                    value = "off"
                if name == "display_mode" and not value:
                    value = "0"
                result[name] = _saved_value(value, table, result[name])
        is_s = result["console"] == "series-s"
        key = "darner_menu_s_out" if is_s else "darner_menu_res"
        result["resolution"] = _saved_value(settings.get(key, "" if is_s else "1080to1440"),
                                             _S_RES if is_s else _X_RES, result["resolution"])
        if is_s and result["upscaler_mode"] != "off":
            result["upscaler_mode"] = _saved_value(settings.get("darner_menu_s_res"), _S_HEIGHT, result["upscaler_mode"])
            if result["upscaler_mode"] == "native":
                result["upscaler_mode"] = "quality"
        return result

    def graphics(self):
        return {"engine": "darner", "fields": _FIELDS, "values": self._read_graphics(_bytes(self.file)),
                "differences": [], "externalGraphicsComponents": True}

    def _menu_edits(self, raw, changes, *, native=False):
        ini = _Ini(raw)
        selected = self._read_graphics(raw)
        selected.update(changes)
        # Both Series S scene resolution and its scaling quality describe the
        # same native menu row. Matched writes make F1 agree at the next start.
        writing = selected if raw is None else changes
        for name in writing:
            if name == "resolution":
                continue
            key, table = _MENU_KEYS[name]
            value = selected[name]
            _set_flat(ini, key, table[value] if table is not None else value)
        is_s = selected["console"] == "series-s"
        if raw is None or {"console", "resolution"} & changes.keys():
            table, key = (_S_RES, "DARNER_MENU_S_OUT") if is_s else (_X_RES, "DARNER_MENU_RES")
            _set_flat(ini, key, table[selected["resolution"]])
        quality = selected["upscaler_mode"]
        if is_s and quality in _S_HEIGHT and (raw is None or {"console", "upscaler_mode"} & changes.keys()):
            _set_flat(ini, "DARNER_MENU_S_RES", _S_HEIGHT[quality])
        if raw is None or changes:
            _set_flat(ini, "DARNER_MENU_PRESET", "custom")
            # User-selected rows use Darner's current F1 schema. Keep a newer
            # schema marker if this profile has already been opened elsewhere.
            version = _values(ini).get("darner_menu_settings_version", "")
            if not version.isdecimal() or int(version) < 3:
                _set_flat(ini, "DARNER_MENU_SETTINGS_VERSION", "3")
        if raw is None:
            # Seed native input defaults once. In-game changes remain authoritative.
            for key, value in (("DARNER_MNK", "1"), ("DARNER_CONTROLS", "keyboard"), ("DARNER_BINDINGS_ONLY", "1"),
                               ("DARNER_KEYBOARD_DRIVING", "1"), ("DARNER_MENU_AUTO_OFFERED", "1")):
                _set_flat(ini, key, value)
        if native:
            _set_flat(ini, "DARNER_MENU_DLSS", "off")
            _set_flat(ini, "DARNER_MENU_FRAMEGEN", "0")
            _set_flat(ini, "DARNER_MENU_FG_TYPE", "dlss")
            _set_flat(ini, "DARNER_REFLEX", "off")
        return ini

    def save_graphics(self, changes):
        if not isinstance(changes, dict) or any(k not in _BY_KEY or not _option(k, v) for k, v in changes.items()):
            raise ValueError("所选画质设置不适用于 Darner。")
        with _LOCK:
            raw = _bytes(self.file)
            selected = self._read_graphics(raw)
            selected.update(changes)
            relevant = {"frame_generation", "frame_generator", "upscaler_mode", "console", "resolution"} & changes.keys()
            if relevant:
                if selected["console"] == "series-s" and selected["upscaler_mode"] == "native":
                    raise ValueError("Darner 的 Series S 档位请使用质量、平衡、性能或原画。")
                if selected["frame_generator"] != "fsr4" and selected["upscaler_mode"] == "off":
                    if selected["frame_generation"] != "off":
                        raise ValueError("Darner 启用帧生成时，请先选择超分辨率质量。")
                    if selected["console"] == "series-s" and selected["resolution"] != "1920x1080":
                        raise ValueError("Darner 的 Series S 输出 1440p 或 4K 需要启用超分辨率。")
                if selected["frame_generator"] == "fsr" and selected["frame_generation"] != "off":
                    if selected["frame_generation"] != "2x" or selected["upscaler_mode"] == "native":
                        raise ValueError("Darner 的 FSR 3 仅支持 2× 并需要启用 DLSS 超分辨率。")
            if changes:
                _commit([(self.file, raw, self._menu_edits(raw, changes).encode())])
            return self.graphics()

    def preset(self, name, hardware):
        base = hardware_preset(name, hardware)
        items = {k: v for k, v in base.items() if k in _BY_KEY and _option(k, v)}
        items["texture_detail"] = {"full": "high", "1 level down": "medium", "2 levels down": "low"}.get(
            base["texture_detail"], "high")
        if base["upscaler"] == "fsr":
            family = any(re.search(r"\b(?:RX\s*[679]\d{3}(?:XT|XTX|GRE|M)?|80\d{2}S|8\d{2}M)\b",
                                   gpu.get("name", ""), re.I)
                         for gpu in hardware.get("gpus", []))
            items.update(frame_generator="fsr4" if family else "auto", frame_generation="off")
            if not family:
                items.update(upscaler_mode="off", resolution="1920x1080" if items["console"] == "series-s" else items["resolution"])
        return items

    def _binding_document(self, raw):
        if raw is not None:
            ini = _Ini(raw)
            # The author's pristine Dec 8 bindings file documents Look* but
            # binds none of them. The comment distinguishes later manual unbinds.
            normalized = "\n".join(line.rstrip("\r\n") for line in ini.lines).strip().encode("utf-8")
            if hashlib.sha256(normalized).hexdigest() == "5edafc70ad9b56fc75dd48d90c2b9941e6e7a029ea8473eff86ab4f252a9a308":
                ini._insert(len(ini.lines), "# GTA 6 Club keyboard stick directions")
                for key in ("LookUp", "LookDown", "LookLeft", "LookRight"):
                    _set_flat(ini, key, _BINDINGS[key][1])
            return ini
        ini = _Ini(None)
        # Darner rejects the entire file if even one LARP-specific action is
        # present. Seed only the pad targets its native parser accepts.
        source = _Ini(_bytes(self.paths.controls if self.paths.controls.is_file() else self.paths.default_controls))
        old = source.values()
        for key, (_, default) in _BINDINGS.items():
            value = old.get(("", key.lower()))
            if value is not None:
                try:
                    # A physical key with an engine-specific gesture can only
                    # be inherited if native Darner can express the gesture.
                    default = _binding(value)
                except ValueError:
                    pass
            if default:
                _set_flat(ini, key, default)
        return ini

    def keyboard(self):
        entries = _values(self._binding_document(_bytes(self.bindings)))
        rows = [{"key": key, "label": label, "shortLabel": label.split(" / ")[0],
                 "value": entries.get(key.lower(), "") or "none", "inherited": False}
                for key, (label, _) in _BINDINGS.items()]
        menu = _values(_Ini(_bytes(self.file)))
        mouse = []
        for key, (var, label, default) in _MOUSE.items():
            field = ({"type": "number", "min": 0.00005, "max": 0.05, "step": 0.00005}
                     if key == "sensitivity" else _select(key, label, "鼠标", default, [("0", "关闭"), ("1", "开启")]))
            mouse.append(dict(field, key=key, label=label, value=menu.get(var.lower(), default) or default))
        return {"engine": "darner", "stickLayout": self.stick_layout, "active": "darner", "profiles": [{"id": "darner", "name": "Darner 键鼠", "readonly": False}],
                "scenes": [{"id": "global", "label": "通用", "bindings": rows}], "mouse": mouse,
                "supportsAlternates": True, "supportsGestures": False, "supportsProfiles": False, "supportsInherit": False}

    def save_keys(self, changes):
        if not isinstance(changes, list):
            raise ValueError("Darner 的按键修改需要逐项保存。")
        with _LOCK:
            raw, old_menu = _bytes(self.bindings), _bytes(self.file)
            ini = self._binding_document(raw)
            menu = self._menu_edits(old_menu, {})
            for item in changes:
                if not isinstance(item, dict):
                    raise ValueError("Darner 的按键无效。")
                key, scene, value = item.get("key"), item.get("scene"), item.get("value")
                if scene == "global" and isinstance(key, str) and key in _BINDINGS and not item.get("inherit"):
                    _set_flat(ini, key, _binding(value) or None)
                elif scene == "mouse" and isinstance(key, str) and key in _MOUSE:
                    if key == "sensitivity":
                        try:
                            n = float(value)
                        except (ValueError, TypeError):
                            n = math.nan
                        if isinstance(value, bool) or not 0.00005 <= n <= 0.05:
                            raise ValueError("Darner 鼠标灵敏度应在 0.00005 到 0.05 之间。")
                        value = format(n, ".7g")
                    elif str(value) not in ("0", "1"):
                        raise ValueError("请选择开启或关闭。")
                    _set_flat(menu, _MOUSE[key][0], str(value))
                else:
                    raise ValueError("Darner 使用通用键位，所选动作或场景无效。")
            if changes:
                _commit([(self.bindings, raw, ini.encode()), (self.file, old_menu, menu.encode())])
            return self.keyboard()


def precompile_available(paths):
    game = paths.game_dir
    return bool(game and (game / TITLE).is_file() and (game / "MicrosoftGame.config").is_file())


def completion_status(code):
    if code is None:
        return "interrupted"
    return "completed" if code == 0 else "failed"


def _sdk_paths(paths):
    from .fidelityfx import FILES, FRAME_GENERATOR, LOADER, UPSCALER, _valid
    home = paths.player_for_engine("darner")
    nvidia = GraphicsSDK(paths).status()
    dlss = Path(nvidia["path"]) if nvidia.get("streamlineReady") else None
    amd = FidelityFX(paths)
    local = home / "amd-fidelityfx"
    fsr = amd.locate((LOADER, UPSCALER)) or (
        local if all(_valid(local / name, FILES[name]) for name in (LOADER, UPSCALER)) else None)
    framegen = amd.locate((LOADER, FRAME_GENERATOR)) or (
        local if all(_valid(local / name, FILES[name]) for name in (LOADER, FRAME_GENERATOR)) else None)
    return dlss, fsr, framegen


def graphics_runtime(paths):
    dlss, fsr, framegen = _sdk_paths(paths)
    return {"dlssAvailable": bool(dlss), "fsrAvailable": bool(fsr), "fsrFrameGenerationAvailable": bool(framegen)}


def _native_home(paths, native):
    home = paths.player_for_engine("darner")
    return home / "native" if native else home


def uses_run(package):
    # Darner switched from play/--set to run/--execute on December 10.
    release = read_json(Path(package) / "manifest.json", {})
    version = release.get("version") or release.get("coreVersion")
    return (_release_key(version, "darner") or ()) >= (2026, 12, 10, 1)


def _controls_edit(settings, keys, menu):
    target = settings.home / "club-controls.ini"
    previous = _bytes(target)
    controls = _Ini(previous)
    bindings = _values(_Ini(keys))
    options = _values(_Ini(menu))
    _set_flat(controls, "profile", "darner")
    # F1 writes canonical names. Update them directly so they never override a later Club edit.
    actions = {"A": "sprint", "B": "reload", "X": "jump", "Y": "enter_vehicle",
               "LB": "weapon_wheel", "RB": "cover", "LS": "crouch", "RS": "look_behind",
               "LT": "aim_key", "RT": "shoot_key"}
    for key in _BINDINGS:
        action = actions.get(key, re.sub(r"(?<!^)([A-Z])", r"_\1", key).lower())
        _set_flat(controls, action, bindings.get(key.lower()) or "none")
    for key, (var, _, default) in _MOUSE.items():
        value = options.get(var.lower()) or default
        if key == "sensitivity":
            try:
                sens = float(value)
            except ValueError:
                sens = 0.0015
            value = format(sens / 0.0015, ".7g") if 0.00005 <= sens <= 0.05 else "1"
        _set_flat(controls, key, value)
    return target, previous, controls.encode()


def _run_options(paths, graphics, native, env, args):
    values = {field["key"]: field["default"] for field in _FIELDS}
    values.update({k: v for k, v in graphics.items() if k in _BY_KEY and _option(k, v)})
    args.extend(["--execute", "--console", values["console"]])
    for key, flag in (("stream_budget_mb", "--stream-budget"), ("card_budget_mb", "--card-budget")):
        if values[key]:
            args.extend([flag, values[key]])
    env.update(DARNER_CONTROLS="mnk", DARNER_BINDINGS_ONLY="1", DARNER_PROMPTS="keys",
               DARNER_RESOLUTION=values["resolution"], DARNER_FRAME_RATE=values["frame_rate"],
               DARNER_HDR=str(int(values["hdr"])), DARNER_FPS_LINE=str(int(values["perf_overlay"])),
               DARNER_REFLEX="off" if native else values["reflex"])
    if values["display_mode"] == "stretch":
        env["DARNER_FULLSCREEN"] = "stretch"
    else:
        env["DARNER_DISPLAY_MODE"] = values["display_mode"]
    if values["texture_detail"]:
        env["DARNER_TEXTURE_DETAIL"] = {"high": "0", "medium": "1", "half": "1", "low": "2"}[values["texture_detail"]]
    if native or values["upscaler_mode"] == "off":
        env.update(DARNER_UPSCALER="off", DARNER_FRAME_GENERATION="off")
        return
    backend = values["frame_generator"]
    env.update(DARNER_UPSCALER="fsr" if backend == "fsr4" else "dlss",
               DARNER_UPSCALER_SCALE=values["upscaler_mode"], DARNER_FRAME_GENERATION=values["frame_generation"])
    if backend != "auto":
        env["DARNER_FRAME_GENERATOR"] = "fsr" if backend == "fsr4" else backend
    dlss, fsr, fg = _sdk_paths(paths)
    if dlss:
        env.update(DARNER_DLSS_PATH=str(dlss), DARNER_STREAMLINE_DIR=str(dlss))
    amd = fsr if backend == "fsr4" else fg
    if amd:
        env["DARNER_FSR_PATH"] = str(amd)


def plan(paths, package, graphics, *, precompile=False, native=False):
    game = paths.game_dir
    if not precompile_available(paths):
        raise ValueError("请选择包含 game_scarlett_master.exe 和 MicrosoftGame.config 的游戏目录。")
    home = _native_home(paths, native)
    settings = DarnerSettings(paths)
    cache = paths.cache_for_engine("darner")
    pipeline = paths.pipeline_for_engine("darner")
    env = {"DARNER_HOME": str(home), "DARNER_GAME_DIR": str(game), "DARNER_CACHE_DIR": str(cache),
           "DARNER_DATA_DIR": str(paths.data_dir), "DARNER_LANGUAGE": "zh-CN",
           "DARNER_PIPELINE_CACHE_DIR": str(pipeline),
           "LOCALAPPDATA": str(paths.player_for_engine("darner") / "profile")}
    exe = Path(package) / "bin/darner.exe"
    modern = uses_run(package)
    args = ["--lang" if modern else "--language", "zh-CN"]
    if not precompile:
        from .worldsmith import Worldsmith
        trainer = Mods(paths).trainer_enabled()
        load_mods = trainer or Worldsmith(paths).enabled("darner")
    if modern:
        exe = home / "bin/darner.exe"
        env.update(DARNER_DATA_DIR=str(home / "data"), DARNER_UPDATE_CHECK="0",
                   DARNER_CONTROLS_INI=str(settings.home / "club-controls.ini"))
        args.extend(["preload" if precompile else "run", str(game / TITLE)])
        if precompile:
            env["DARNER_NO_MODS"] = "1"
        else:
            _run_options(paths, graphics, native, env, args)
            env["DARNER_TRAINER"] = "1" if trainer else "0"
            env["DARNER_NO_MODS"] = "0" if load_mods else "1"
    elif precompile:
        # With a complete title, preload translates shaders and warms known
        # pipelines; the native default reuses recorded pipelines when present.
        args.extend(["preload", str(game)])
    else:
        args.extend(["play", str(game / TITLE), "--set", "DARNER_UPDATE_CHECK=0",
                     "--set", "DARNER_MNK_BINDINGS=" + str(settings.bindings),
                     "--set", "DARNER_PIPELINE_CACHE_DIR=" + str(pipeline)])
        args.extend(["--set", "DARNER_MODS=" + ("1" if load_mods else "0"),
                     "--set", "DARNER_TRAINER=" + ("1" if trainer else "0")])
        if not native:
            dlss, fsr, fg = _sdk_paths(paths)
            if dlss:
                env["DARNER_STREAMLINE_DIR"] = str(dlss)
            backend = graphics.get("frame_generator", "auto")
            use_fsr = fsr if backend == "fsr4" else fg
            if use_fsr:
                env["DARNER_FIDELITYFX_DIR"] = str(use_fsr)
    return {"exe": str(exe), "args": args, "cwd": str(home),
            "envOverrides": env, "log": str(paths.local / "logs")}


def _prepare_trainer(paths, home):
    mods = Mods(paths)
    mods._toggle_trainer(mods.trainer_enabled(), home / "mods")


def prepare(paths, package, graphics, *, precompile=False, native=False, safe=False):
    # EnginePackages verifies the selected immutable release before Runtime
    # enters here; all generated files are written outside that release.
    if not (Path(package) / "bin" / "darner.exe").is_file():
        raise ValueError("请先安装 Darner 内核。")
    settings = DarnerSettings(paths)
    home = _native_home(paths, native)
    for folder in (home, settings.home / "profile", paths.data_dir, paths.cache_for_engine("darner")):
        folder.mkdir(parents=True, exist_ok=True)
    if precompile:
        return
    with _LOCK:
        raw = _bytes(settings.file)
        keys = _bytes(settings.bindings)
        edits = []
        if raw is None:
            raw_menu = settings._menu_edits(None, {}).encode()
            edits.append((settings.file, None, raw_menu))
        else:
            raw_menu = raw
        bindings = settings._binding_document(keys).encode()
        edits.append((settings.bindings, keys, bindings))
        if uses_run(package):
            edits.append(_controls_edit(settings, bindings, raw_menu))
        elif native:
            # A saved F1 choice outranks --dlss/--framegen. An independent
            # native profile provides a one-run fallback without losing 4×.
            native_file = home / _MENU
            native_settings = settings._menu_edits(raw_menu, {}, native=True)
            _set_flat(native_settings, "DARNER_MENU_PRESET", "custom")
            edits.append((native_file, _bytes(native_file), native_settings.encode()))
        _commit(edits)
        if safe:
            return
        _prepare_trainer(paths, home)
        from .worldsmith import Worldsmith
        Worldsmith(paths).prepare("darner", home=home)
        Mods(paths).start_trainer_previews(home / "mods")
