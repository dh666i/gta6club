"""Picture settings and native flat controls for the Windows Radeon LARP build."""

from .health import preset as hardware_preset
from .paths import read_json
from .larp_controls import NativeLarpControls, _entries
from .settings import _FIELD_MAP, _Ini, _LARP_131_PICTURE, _bytes, _commit, _select


# Native fields from crates/larp-game/src/settings.rs and larp-hle/src/settings/extra.rs.
_PICTURE = {
    "resolution": "LARP_RESOLUTION", "frame_rate": "LARP_FRAME_RATE",
    "upscaler": "LARP_UPSCALER", "upscaler_mode": "LARP_UPSCALER_SCALE",
    "frame_generation": "LARP_FRAME_GENERATION", "frame_generator": "LARP_FRAME_GENERATOR",
    "texture_detail": "LARP_TEXTURE_DETAIL",
}
_MENU = {
    "console": "console", "display_mode": "display_mode",
    "card_budget_mb": "card_budget", "stream_budget_mb": "stream_budget",
}
_FRAME_MODES = {"fsr": ["off", "2x"], "mvfg": ["off", "2x", "3x", "4x", "5x", "6x"]}
_FIELDS = [
    _FIELD_MAP["console"], _FIELD_MAP["resolution"], _FIELD_MAP["display_mode"], _FIELD_MAP["frame_rate"],
    _select("upscaler", "超分辨率", "性能", "fsr", [("off", "关闭"), ("fsr", "AMD FSR")]),
    _FIELD_MAP["upscaler_mode"],
    _select("frame_generator", "帧生成方式", "性能", "fsr", [("fsr", "AMD FSR"), ("mvfg", "内核帧生成（MVFG）")]),
    _FIELD_MAP["frame_generation"], _FIELD_MAP["texture_detail"], _FIELD_MAP["card_budget_mb"],
    _FIELD_MAP["stream_budget_mb"],
    _select("tv_compat", "电视绿屏兼容", "游戏", "off", [("off", "关闭"), ("on", "开启")]),
    _select("hdr", "HDR10 输出", "显示", "default", [("default", "跟随游戏"), ("on", "开启"), ("off", "关闭")]),
    *_LARP_131_PICTURE,
]
_TITLE_DEFAULT = {"resolution", "frame_rate", "upscaler_mode", "texture_detail"}
_FIELDS = [
    {**field, "options": [*field["options"], {"value": "default", "label": "跟随游戏"}]}
    if field["key"] in _TITLE_DEFAULT else field for field in _FIELDS
]
_OPTIONS = {field["key"]: {o["value"] for o in field["options"]} for field in _FIELDS}

class AmdSettings(NativeLarpControls):
    def __init__(self, paths):
        super().__init__(paths, "amd")
        self.title_dir = paths.player_for_engine("larp", "amd") / "data" / "7952987A"
        self.picture_path = self.title_dir / "settings.ini"
        self.menu_path = self.title_dir / "menu_style.ini"

    def _picture_values(self, picture, menu):
        # Carry over compatible display choices once. DLSS, Reflex and NVIDIA
        # frame generation must never seed a Radeon profile.
        prior = read_json(self.paths.settings_json, {}) if not self.picture_path.is_file() else {}
        defaults = {field["key"]: field["default"] for field in _FIELDS}
        defaults.update(console="series-s", resolution="1920x1080", frame_rate="60")
        for key in ("console", "resolution", "display_mode", "frame_rate", "texture_detail"):
            if isinstance(prior.get(key), str) and prior[key] in _OPTIONS[key]:
                defaults[key] = prior[key]
        for key in defaults:
            value = menu.get(_MENU[key]) if key in _MENU else picture.get(key)
            if isinstance(value, str) and value.lower() in _OPTIONS[key]:
                defaults[key] = value.lower()
        if defaults["frame_generation"] not in _FRAME_MODES[defaults["frame_generator"]] or defaults["upscaler"] == "off":
            defaults["frame_generation"] = "off"
        return defaults

    def graphics(self):
        from . import larp_picture
        if larp_picture.supported(self.paths, True):
            return larp_picture.Picture(self.paths, True).view()
        picture = _entries(_Ini(_bytes(self.picture_path)))
        menu = _entries(_Ini(_bytes(self.menu_path)))
        return {"engine": "larp", "variant": "amd", "fields": _FIELDS, "values": self._picture_values(picture, menu),
                "differences": [], "frameGenerationModes": _FRAME_MODES}

    def _write_picture(self, changes, initialize):
        from . import larp_picture
        if larp_picture.supported(self.paths, True):
            return larp_picture.Picture(self.paths, True).save(changes, initialize)
        if not isinstance(changes, dict):
            raise ValueError("画质修改应为键值对象。")
        picture_raw, menu_raw = _bytes(self.picture_path), _bytes(self.menu_path)
        picture_ini, menu_ini = _Ini(picture_raw), _Ini(menu_raw)
        picture, menu = _entries(picture_ini), _entries(menu_ini)
        values = self._picture_values(picture, menu)
        for key, value in changes.items():
            if key not in _OPTIONS or not isinstance(value, str) or value not in _OPTIONS[key]:
                raise ValueError(f"AMD 版不支持这个画质选项或取值「{key}」。")
        values.update(changes)
        if values["frame_generation"] not in _FRAME_MODES[values["frame_generator"]]:
            raise ValueError("AMD FSR 帧生成可选关闭或 2×。更高倍率需要使用内核帧生成。")
        if values["upscaler"] == "off" and values["frame_generation"] != "off":
            raise ValueError("启用帧生成需要同时启用超分辨率。")
        for key, value in values.items():
            target, section, name, seen = (menu_ini, "", _MENU[key], menu) if key in _MENU else (picture_ini, "picture", key, picture)
            if key in changes or ((initialize or picture_raw is None) and name not in seen and value != "default"):
                if value or name in seen:
                    target.set(section, name, value or None)
        _commit([(self.picture_path, picture_raw, picture_ini.encode()), (self.menu_path, menu_raw, menu_ini.encode())])

    def save_graphics(self, changes):
        if changes:
            self._write_picture(changes, False)
        elif not isinstance(changes, dict):
            raise ValueError("画质修改应为键值对象。")
        return self.graphics()

    def prepare_graphics(self):
        self._write_picture({}, True)

    def preset(self, name, hardware):
        recommended = hardware_preset(name, hardware)
        result = {key: value for key, value in recommended.items() if key in _OPTIONS and value in _OPTIONS[key]}
        result.update(upscaler="fsr", frame_generator="fsr", frame_generation="off")
        return result

    def launch_environment(self, native=False):
        # The native settings file is also edited by F10. An environment override
        # would lock that menu row. Override only missing or unsupported values or
        # when the player explicitly chooses original rendering for this launch.
        actual = _entries(_Ini(_bytes(self.picture_path)))
        values = self.graphics()["values"]
        env = {"LARP_CONTROLS_INI": str(self.controls_path), "LARP_CONTROLS": "auto", "LARP_PROMPTS": "auto"}
        for key, variable in _PICTURE.items():
            value = values[key]
            if value != "default" and actual.get(key, "").lower() != value:
                env[variable] = value
        if native:
            env.update(LARP_UPSCALER="off", LARP_FRAME_GENERATION="off")
        return env
