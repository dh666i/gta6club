"""VODKA release dependencies, picture options and native command line."""
from pathlib import Path
import hashlib
import shutil
from types import SimpleNamespace
from urllib.request import Request, urlopen
from zipfile import ZipFile

from . import component_store as store
from .engine_packages import _download
from .online_updates import sole_cnb
from .paths import read_json
from .settings import Settings, _FIELDS, _Ini, _bytes, _commit, _json_bytes, _select, _toggle
from .updates import version_key


def _at_least(version, minimum):
    try:
        return version_key(version) >= version_key(minimum)
    except ValueError:
        return False


def supports_radeon(version):
    return _at_least(version, "v0.7.7")


AGILITY_DLL = {"bytes": 4874024, "sha256": "70a6d47d335b4a15180544c01a35b84474522a369dc582d85fe057313a3aeaa0"}
AGILITY_PACKAGE = SimpleNamespace(size=35006223, sha256="70489669c2bbeaf318b62d72b0ac3e753d521387bfc848c9763791c4e920bfcc")
AGILITY_URL = "https://api.nuget.org/v3-flatcontainer/microsoft.direct3d.d3d12/1.620.2/microsoft.direct3d.d3d12.1.620.2.nupkg"
AGILITY_ASSET = "Direct3D-1.620.2-x64.zip"
AGILITY_X64 = SimpleNamespace(size=2045410, sha256="839daba35aa9b10535ffed3087c381ded7c4a1e808882ae38b1d9ccd330e06b2")
_SDK_FILES = {
    "build/native/bin/x64/D3D12Core.dll": AGILITY_DLL["sha256"],
    "LICENSE.txt": "c30b054818f141f016901bbb6260069bed3bdb0ee30bbad52f389258ec1a50af",
    "LICENSE-CODE.txt": "903df5512f7d02609fed0c780a9b704f5a3eeb6e4d84ebe42a29845c81899a3c",
}


def _local_agility(paths, dest):
    roots = [store.compatible_larp(paths), paths.player_for_engine("larp", "nvidia")]
    for ident in ("vodka", "larp"):
        installed = store.active(paths, ident)
        if installed:
            roots.append(installed["root"])
    for root in roots:
        source = root / "bin/D3D12/D3D12Core.dll"
        if not store.matches(source, AGILITY_DLL):
            continue
        notices = {}
        for name, bundled in (("LICENSE.txt", "Direct3D-1.620.2.txt"), ("LICENSE-CODE.txt", "Direct3D-1.620.2-CODE.txt")):
            for path in (source.parent / name, paths.bundle / "licenses" / bundled):
                if store.ordinary(path):
                    data = path.read_bytes().rstrip(b"\r\n")
                    for ending in (b"\r\n", b"\n", b""):
                        if hashlib.sha256(data + ending).hexdigest() == _SDK_FILES[name]:
                            notices[name] = data + ending
                            break
                if name in notices:
                    break
        if len(notices) == 2:
            shutil.copyfile(source, dest)
            if store.matches(dest, AGILITY_DLL):
                for name, data in notices.items():
                    (dest.parent / name).write_bytes(data)
                return True
            dest.unlink()
    return False


def ensure_agility(paths, stage):
    dest = stage / "bin/D3D12/D3D12Core.dll"
    if dest.is_file():  # A newer, digest-verified author package may bundle its own SDK.
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    if paths and _local_agility(paths, dest):
        return
    package = stage.parent / "agility.nupkg"
    cnb = sole_cnb(paths.bundle) if paths else None
    def fetch(spec, offset):
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        if cnb:
            from .component_sources import publisher_location
            return cnb.open(publisher_location(cnb, AGILITY_ASSET), "application/octet-stream", headers=headers)
        return urlopen(Request(AGILITY_URL, headers=headers), timeout=30)
    _download(AGILITY_X64 if cnb else AGILITY_PACKAGE, package, fetch, lambda _: None)
    with ZipFile(package) as archive:
        for name, digest in _SDK_FILES.items():
            data = archive.read(name)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Direct3D 12 Agility 文件校验失败：" + name)
            (dest.parent / Path(name).name).write_bytes(data)


_OPTIONS = {
    "console": None, "resolution": {"1280x720", "1664x936", "1920x1080", "2560x1440", "3840x2160"},
    "display_mode": None, "hdr": None, "frame_rate": {"30", "40", "60"},
    "upscaler": {"dlss", "fsr", "off"}, "upscaler_mode": None, "frame_generator": {"dlss", "fsr"},
    "frame_generation": {"off", "2x", "3x", "4x"}, "reflex": None, "texture_detail": None,
    "card_budget_mb": None, "stream_budget_mb": None, "perf_overlay": None, "first_person": None, "skip_intro": None,
}
FIELDS = []
for _field in _FIELDS:
    if _field["key"] in _OPTIONS:
        field = dict(_field)
        allowed = _OPTIONS[field["key"]]
        if allowed:
            field["options"] = [opt for opt in field["options"] if opt["value"] in allowed]
        FIELDS.append(field)
_SIZES = ((1280, 720), (1280, 800), (1664, 936), (1680, 1050), (1920, 1080), (1920, 1200),
          (2560, 1440), (2560, 1600), (3440, 1440), (3840, 2160), (3840, 2400))
_SIZES_09 = tuple(sorted((*_SIZES, (1280, 960), (1440, 900), (1440, 1080), (1600, 900), (1600, 1200),
                          (2160, 1440), (2560, 1080), (2880, 1800), (2880, 1920), (3840, 1080),
                          (3840, 1600), (5120, 1440), (5120, 2160))))
_POSITION = (("top-left", "左上角"), ("top-right", "右上角"), ("bottom-left", "左下角"), ("bottom-right", "右下角"))
_DENSITY = (0, 10, 25, 40, 50, 65, 75, 85, 100, 125, 150)
_DRAW = (20, 30, 40, 50, 60, 70, 80, 90, 100, 125, 150)
_EFFECTS = {"motion_blur": "动态模糊", "depth_of_field": "景深", "vignette": "画面暗角",
            "aim_vignette": "瞄准与高速移动暗角", "dark_edges": "屏幕边缘压暗", "heat_haze": "热浪扭曲"}
_PERCENT_KEYS = {"panel_scale", "menu_scale", "overlay_opacity", "crowd_density", "traffic_density", "draw_scale"}


def _percent(key, label, default, values, group="性能面板"):
    return _select(key, label, group, f"{default}%", [(f"{n}%", f"{n}%") for n in values])


def fields(modern, amd, *, expanded=False, stable09=False):
    """Keep older installations on the settings understood by their own F10 menu."""
    result = {f["key"]: f for f in FIELDS}
    if modern:
        result["frame_rate"] = _select("frame_rate", "渲染帧率上限", "性能", "60",
                                        [(str(n), f"{n} FPS") for n in (20, 30, 40, 60, 120)])
        result["resolution"] = _select("resolution", "输出分辨率", "显示", "2560x1440",
                                      [("auto", "自动适配屏幕")] + [(f"{w}x{h}", f"{w} × {h}") for w, h in (_SIZES_09 if expanded else _SIZES)])
        mode = result["upscaler_mode"]
        result["upscaler_mode"] = dict(mode, default="auto", options=[
            {"value": "auto", "label": "跟随画质档位"}, *mode["options"]])
        result["first_person_fov"] = _select("first_person_fov", "第一人称视野", "游戏", "default",
                                              [("default", "跟随游戏")] + [(str(i), f"{i}°") for i in range(70, 121)])
        for key, label in _EFFECTS.items():
            result[key] = _select(key, label, "视角与特效", "default",
                                  [("default", "跟随游戏"), ("off", "关闭"), ("on", "开启")])
        result["draw_scale"] = _percent("draw_scale", "物体显示距离", 100, _DRAW, "游戏")
        result["crowd_density"] = _percent("crowd_density", "行人密度", 100, _DENSITY, "游戏")
        result["traffic_density"] = _percent("traffic_density", "车流密度", 100, _DENSITY, "游戏")
        result["upscaler_sharpening"] = _select("upscaler_sharpening", "锐化强度", "显示", "0.2",
                                              [("off", "关闭")] + [(f"{i / 10:g}", f"{i * 10}%") for i in range(1, 11)])
        filters = [("rcas", "RCAS"), ("nis", "NIS")]
        if not amd:
            filters.append(("cas", "CAS（仅 DLSS）"))
        result["upscaler_sharpener"] = _select("upscaler_sharpener", "锐化方式", "显示", "rcas", filters)
        result["panel_position"] = _select("panel_position", "F9 面板位置", "性能面板", "top-left", _POSITION)
        result["panel_scale"] = _percent("panel_scale", "F9 面板大小", 100, (75, 100, 125, 150, 200))
        result["menu_scale"] = _percent("menu_scale", "F10 菜单大小", 100, range(75, 116, 5))
        result["overlay_opacity"] = _percent("overlay_opacity", "菜单与面板不透明度", 80, range(40, 101, 5))
        result["perf_alerts"] = _select("perf_alerts", "性能提醒", "性能面板", "auto",
                                       [("auto", "遇到瓶颈时"), ("always", "始终显示"), ("off", "关闭")])
        result["perf_overlay"] = _toggle("perf_overlay", "启动时显示 F9 面板", "性能面板", False)
        if expanded:
            result["frame_pacing"] = _toggle("frame_pacing", "平滑帧间隔", "性能", True)
            result["color_filter"] = _percent("color_filter", "减弱画面偏黄", 0, (0, 25, 50, 75, 100), "视角与特效")
            result["rain_fix"] = _select("rain_fix", "降雨修复", "视角与特效", "default",
                                         [("default", "跟随内核"), ("on", "开启"), ("off", "关闭")])
            if stable09:
                result["texture_sharpness"] = _select("texture_sharpness", "超分纹理清晰度", "显示", "sharp",
                                                       [("sharp", "清晰"), ("soft", "柔和"), ("off", "关闭")])
                result["anisotropic_filtering"] = _toggle("anisotropic_filtering", "16× 各向异性过滤", "显示", True)
                result["full_reflections"] = _toggle("full_reflections", "高精度反射", "视角与特效", False)
            # Newer builds let F10 rebind the panel key. Avoid a stale F9 label.
            result["panel_position"] = dict(result["panel_position"], label="性能面板位置")
            result["panel_scale"] = dict(result["panel_scale"], label="性能面板大小")
            result["perf_overlay"] = dict(result["perf_overlay"], label="启动时显示性能面板")
    if amd:
        result.pop("reflex")
        result["upscaler"] = _select("upscaler", "超分辨率", "性能", "fsr", [("off", "关闭"), ("fsr", "AMD FSR")])
        result["frame_generator"] = _select("frame_generator", "帧生成方式", "性能", "fsr", [("fsr", "AMD FSR")])
        result["frame_generation"] = _select("frame_generation", "帧生成倍率", "性能", "off", [("off", "关闭"), ("2x", "2×")])
    return list(result.values())


def _display_env(resolution, console, display):
    """VODKA auto mode can take the desktop size directly, including non-listed sizes."""
    if resolution == "auto":
        width, height = (display or {}).get("width", 0), (display or {}).get("height", 0)
        if 640 <= width <= 7680 and 360 <= height <= 4320:
            return {"LARP_ULTRAWIDE": "1"}
        resolution = "3840x2160" if console == "series-x" else "1920x1080"
    # A fixed 16:10 or 3440x1440 size activates the built-in aspect handling
    # without enabling the user's independent uw-options.ini overrides.
    return {"LARP_RESOLUTION": resolution, "LARP_ULTRAWIDE": "0"}


_FALLBACK = {"frame_rate": "60", "frame_generator": "dlss", "upscaler": "dlss"}
_LAUNCH = {"console", "resolution", "card_budget_mb", "stream_budget_mb", "perf_overlay", "skip_intro"}
_NATIVE_NUMBERS = {
    "display_mode": ("windowed", "borderless"), "upscaler": ("off", "dlss", "fsr"),
    "frame_generator": (None, "dlss", "fsr"), "frame_generation": ("off", "2x", "3x", "4x"),
    "reflex": ("off", "on", "boost"), "texture_detail": ("full", "1 level down", "2 levels down"),
    "upscaler_sharpener": ("rcas", "cas", "nis"), "panel_position": tuple(k for k, _ in _POSITION),
    "perf_alerts": ("off", "auto", "always"),
    "texture_sharpness": ("sharp", "soft", "off"),
}
_SCALES = (("native", 1), ("ultra quality", .77), ("quality", 2/3), ("balanced", .58),
           ("performance", .5), ("ultra performance", 1/3))


def _from_native(field, value):
    if field["type"] == "bool":
        if value in ("on", "off"):
            return value == "on"
    elif any(o["value"] == value for o in field["options"]):
        return value
    try:
        number = float(value)
    except ValueError:
        return None
    key = field["key"]
    if field["type"] == "bool":
        return next((flag for flag in (False, True) if abs(number - int(flag)) < .0001), None)
    if key == "upscaler_mode":
        return next((mode for mode, n in _SCALES if abs(number - n) < .0001), None)
    if key in ("frame_rate", "first_person_fov"):
        return next((o["value"] for o in field["options"] if o["value"].isdigit() and float(o["value"]) == number), None)
    if key in _EFFECTS or key == "rain_fix":
        return next((s for i, s in enumerate(("off", "on")) if abs(number - i) < .0001), None)
    if key == "color_filter":
        # The F10 numeric form is on a 0..100 scale, not a normalized fraction.
        return next((o["value"] for o in field["options"] if int(o["value"][:-1]) == number), None)
    if key in _PERCENT_KEYS:
        return next((o["value"] for o in field["options"] if abs(int(o["value"][:-1]) / 100 - number) < .0001), None)
    if key == "upscaler_sharpening":
        return next((o["value"] for o in field["options"]
                     if abs((0 if o["value"] == "off" else float(o["value"])) - number) < .0001), None)
    return next((item for n, item in enumerate(_NATIVE_NUMBERS.get(key, ())) if abs(number - n) < .0001), None)


def _compatible(source, available, amd):
    result = {}
    for field in available:
        key = field["key"]
        value = source.get(key, field["default"])
        if field["type"] == "select" and value not in [o["value"] for o in field["options"]]:
            value = field["default"] if amd and key in ("upscaler", "frame_generator") else _FALLBACK.get(key, field["default"])
            if not amd and key == "frame_generation" and source.get(key) in ("5x", "6x"):
                value = "4x"
        result[key] = value
    if result.get("upscaler_sharpener") == "cas" and result["upscaler"] != "dlss":
        result["upscaler_sharpener"] = "rcas"
    if result["upscaler"] == "off":
        result["frame_generation"] = "off"
    elif result["frame_generator"] == "fsr" and result["frame_generation"] != "off":
        result["frame_generation"] = "2x"
    if result["console"] == "series-s" and result["upscaler_mode"] == "native":
        result["upscaler_mode"] = "quality"
    return result


class VodkaSettings:
    def __init__(self, paths):
        self.paths = paths
        self.amd = paths.selected_larp_variant == "amd"
        self.picture = paths.kernel / "vodka/graphics.json"
        self.native_picture = paths.player_for_engine("vodka") / "data/7952987A/settings.ini"

    def modern(self):
        selected = store.active(self.paths, "vodka")
        return _at_least((selected or {}).get("version"), "v0.8.0")

    def expanded(self):
        selected = store.active(self.paths, "vodka")
        return _at_least((selected or {}).get("version"), "v0.9.0-rc.4")

    def _native_values(self, available):
        native = {field["key"]: field for field in available if field["key"] not in _LAUNCH}
        overrides = {}
        for _, _, key, entry in _Ini(_bytes(self.native_picture)).entries():
            key = key.lower()
            if key not in native:
                continue
            literal = entry[4].strip().lower()
            if literal == "default":
                overrides.pop(key, None)
                continue
            value = _from_native(native[key], literal)
            if value is not None:
                overrides[key] = value
        return overrides

    def graphics(self):
        version = (store.active(self.paths, "vodka") or {}).get("version")
        available = fields(self.modern(), self.amd, expanded=self.expanded(),
                           stable09=_at_least(version, "v0.9.0"))
        saved = read_json(self.picture, None)
        if saved is None:
            if self.amd:
                from .amd_settings import AmdSettings
                saved = dict(AmdSettings(self.paths).graphics()["values"], frame_generation="off",
                             upscaler="fsr", frame_generator="fsr", perf_overlay=False)
            else:
                saved = Settings(self.paths).graphics()["values"]
            saved = {k: v for k, v in saved.items() if k in _OPTIONS and (k != "perf_overlay" or type(v) is bool)}
        values = dict(saved)
        values.update(self._native_values(available))
        return {"values": _compatible(values, available, self.amd), "fields": available,
                "differences": [], "externalGraphicsComponents": True}

    def save_graphics(self, changes):
        if not isinstance(changes, dict):
            raise ValueError("画质修改应为键值对象。")
        current = self.graphics()
        values = current["values"]
        for key, value in changes.items():
            field = next((f for f in current["fields"] if f["key"] == key), None)
            if not field or (field["type"] == "bool" and type(value) is not bool) or (
                    field["type"] == "select" and value not in [o["value"] for o in field["options"]]):
                raise ValueError("VODKA 不支持该画质设置：" + str(key))
            values[key] = value
        if values.get("upscaler_sharpener") == "cas" and values["upscaler"] != "dlss":
            if "upscaler_sharpener" in changes:
                raise ValueError("CAS 锐化需要 DLSS，请改用 RCAS 或 NIS。")
            changes = dict(changes, upscaler_sharpener="rcas")
            values["upscaler_sharpener"] = "rcas"
        if values["upscaler"] == "off" and values["frame_generation"] != "off":
            raise ValueError("开启帧生成需要同时启用 DLSS 或 FSR 超分辨率。")
        if values["frame_generator"] == "fsr" and values["frame_generation"] not in ("off", "2x"):
            raise ValueError("FSR 帧生成支持 2×。")
        if values["console"] == "series-s" and values["upscaler_mode"] == "native":
            raise ValueError("原生抗锯齿需要 Series X 档位。")
        native_raw, launch_raw = _bytes(self.native_picture), _bytes(self.picture)
        document = _Ini(native_raw)
        present = {n.lower() for _, _, n, _ in document.entries()}
        for key, value in values.items():
            if key not in changes and key not in _OPTIONS:
                # Leave new F10 settings at the core's defaults until edited.
                continue
            if key not in _LAUNCH and (key in changes or native_raw is None or launch_raw is None and key not in present):
                literal = ("on" if value else "off") if type(value) is bool else value
                document.set("picture", key, literal)
        launch = read_json(self.picture, {})
        launch.update({k: values[k] for k in values if k in _LAUNCH and (k in changes or k not in launch)})
        _commit([(self.native_picture, native_raw, document.encode()), (self.picture, launch_raw, _json_bytes(launch_raw, launch))])
        return self.graphics()

    def prepare_graphics(self):
        if not (self.picture.is_file() and self.native_picture.is_file()):
            self.save_graphics({})

    def preset(self, name, hardware):
        from .health import preset
        prefs = preset(name, hardware)
        current = self.graphics()
        values = _compatible({**current["values"], **prefs}, current["fields"], self.amd)
        if current["values"].get("upscaler_sharpener") == "cas" and values["upscaler"] != "dlss":
            prefs["upscaler_sharpener"] = "rcas"
        return {key: values[key] for key in prefs if key in values}


def plan(runtime, *, native, precompile):
    from .graphics_sdk import SL
    from .runtime import TITLE_EXE, _cache_log_filter
    from .vodka_controls import VodkaControls
    from .work_input import log_filter
    paths = runtime.paths
    home = paths.player_for_engine("vodka")
    settings = VodkaSettings(paths)
    graphics = settings.graphics()["values"]
    modern = settings.modern()
    env = {"LARP_CACHE_DIR": str(paths.cache_dir), "LARP_GAME_DIR": str(paths.game_dir),
           "LARP_DATA_DIR": str(home / "data"), "LOCALAPPDATA": str(home / "profile"),
           "LARP_SHADER_REPLACE": str(runtime.bin / "shader-replace"), "LARP_LOG": _cache_log_filter("larp"),
           "LARP_MNK_BINDINGS": str(VodkaControls(paths).controls_path), "LARP_MODS_DIR": str(home / "mods")}
    if precompile:
        args = ["prepare-shaders", str(paths.game_dir)]
        if modern:
            args.extend(["--console", graphics["console"]])
        args.append("--pipelines")
        env["LARP_NO_MODS"] = "1"
    else:
        args = ["run", str(paths.game_dir / TITLE_EXE), "--execute", "--console", graphics["console"]]
        for key, flag in (("stream_budget_mb", "--stream-budget"), ("card_budget_mb", "--card-budget")):
            if graphics[key]:
                args.extend([flag, graphics[key]])
        if graphics["skip_intro"]:
            args.extend(["--", "-skipToIIS"])
        if modern:
            from .gpu import primary_display
            display = primary_display() if graphics["resolution"] == "auto" else None
            env.update(_display_env(graphics["resolution"], graphics["console"], display))
        else:
            env["LARP_RESOLUTION"] = graphics["resolution"]
        env["LARP_PERF_OVERLAY"] = "1" if graphics["perf_overlay"] else "0"
        if settings.amd:
            # Never persistently change borrowed RTX settings to run on Radeon.
            saved = settings._native_values(fields(modern, amd=False))
            if saved.get("upscaler") == "dlss":
                env["LARP_UPSCALER"] = "fsr"
            if saved.get("frame_generator") == "dlss":
                env["LARP_FRAME_GENERATOR"] = "fsr"
            if saved.get("frame_generation") in ("3x", "4x"):
                env["LARP_FRAME_GENERATION"] = "off"
            if saved.get("upscaler_sharpener") == "cas":
                env["LARP_SHARPENER"] = "rcas"
            env["LARP_REFLEX"] = "off"
        if native:
            env.update(LARP_UPSCALER="off", LARP_FRAME_GENERATION="off", LARP_REFLEX="off")
        env.update(LARP_NO_MODS="0", LARP_MNK="1", LARP_LOG=log_filter(env["LARP_LOG"]))
        dlss = streamline = None
        if not settings.amd:
            dlss = runtime._sdk("dlss", ("nvngx_dlss.dll", "nvngx_dlssg.dll"))
            streamline = runtime._sdk("dlss", SL)
        fsr, fsr_fg = runtime._fsr_libraries()
        for key, folder in (("LARP_DLSS_PATH", dlss), ("LARP_STREAMLINE_DIR", streamline), ("LARP_FSR_PATH", fsr or fsr_fg)):
            if folder:
                env[key] = str(folder)
    return {"exe": str(runtime.exe), "args": args, "cwd": str(home), "envOverrides": env,
            "graphics": graphics, "log": str(paths.local / "logs")}
