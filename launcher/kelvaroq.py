"""Club's Chinese settings adapter for the unmodified Kelvaroq Windows engine."""
import json
import threading
from pathlib import Path

from .compile_progress import _reading
from .darner import _BINDINGS, _binding
from .health import preset as hardware_preset
from .kelvaroq_package import ENGINE
from .paths import read_json
from .settings import Settings, _FIELD_MAP, _Ini, _bytes, _commit, _json_bytes, _object, _select

_LOCK = threading.RLock()
_RENDERERS = [("dlss", "NVIDIA DLSS"), ("fsr", "AMD FSR"), ("xess", "Intel XeSS")]
_FIELDS = [
    _FIELD_MAP["console"],
    _select("resolution", "输出分辨率", "显示", "1920x1080", [
        (size, size.replace("x", " × ")) for size in ("1280x720", "1664x936", "1920x1080", "2560x1440", "3840x2160")]),
    _select("upscaler", "超分辨率", "显示", "off", [("off", "关闭"), *_RENDERERS]),
    _select("upscaler_mode", "超分辨率质量", "显示", "quality", [
        ("quality", "质量"), ("balanced", "平衡"), ("performance", "性能"),
        ("ultra performance", "超高性能"), ("dlaa", "原生抗锯齿")]),
    _select("upscaler_sharpening", "锐化强度", "显示", "off", [("off", "关闭")] + [
        (f"{n / 10:g}", f"{n * 10}%") for n in range(1, 11)]),
    _select("frame_rate", "帧率上限", "帧率", "60", [(str(n), f"{n} FPS") for n in (20, 30, 40, 60, 120)]
            + [("unlocked", "不限")]),
    _select("frame_generator", "帧生成方式", "帧率", "dlss", _RENDERERS),
    _select("frame_generation", "帧生成倍率", "帧率", "off", [("off", "关闭")] + [
        (f"{n}x", f"{n}×") for n in (2, 3, 4, 5, 6, 8)] + [("dynamic", "动态")]),
    *[_FIELD_MAP[k] for k in ("reflex", "perf_overlay", "texture_detail", "card_budget_mb", "stream_budget_mb")],
    *[_select(name, label, "游戏", "100%", [(f"{i}%", f"{i}%") for i in range(start, 101, 10)])
      for name, label, start in (("draw_distance", "视距", 50), ("crowd_density", "人群密度", 20),
                                 ("traffic_density", "车流密度", 20))],
]
_OPTIONS = {field["key"]: [o["value"] for o in field.get("options", [])] for field in _FIELDS}
_CLUB_ONLY = {"perf_overlay", "card_budget_mb", "stream_budget_mb"}
_ALIASES = {"frame_rate": "frame_rate_cap", "frame_generation": "frame_generation_multiplier",
            "upscaler_mode": "dlss_mode", "upscaler_sharpening": "sharpen"}
_MOUSE = {"keyboard_driving": ("KEY_DRIVING", "W / S 驾驶时控制油门和刹车", "1"),
          "invert_y": ("MOUSE_INVERT_Y", "反转鼠标纵轴", "0")}


def _allowed(k, v):
    return isinstance(v, bool) if k == "perf_overlay" else k in _OPTIONS and v in _OPTIONS[k]


def _normalize(values):
    if values["frame_generation"] != "off" and values["reflex"] == "off":
        values["reflex"] = "on"
    if values["frame_generator"] == "fsr" and values["frame_generation"] != "off":
        values["frame_generation"] = "2x"
    return values


def _keys(value):
    try:
        result = _binding(value)
    except ValueError as exc:
        raise ValueError("Kelvaroq 无法识别所选按键。") from exc
    if result.count(",") > 1:
        raise ValueError("每个动作最多可绑定两个按键。")
    return result


class KelvaroqSettings:
    stick_layout = "kelvaroq"

    def __init__(self, paths):
        self.paths = paths
        self.home = paths.player_for_engine("kelvaroq")
        self.file = self.home / "club-picture.json"
        self.native_picture = self.home / "graphics.json"
        self.bindings = self.home / "overlay.toml"
        self.mouse_file = self.home / "club-mouse.json"

    def _values(self, raw, document):
        values = {f["key"]: f["default"] for f in _FIELDS}
        if raw is None and not document:
            saved = Settings(self.paths).graphics()["values"]
            if self.paths.selected_larp_variant == "amd":
                values["frame_generator"] = "fsr"
        else:
            saved = _object(raw, {}, self.file.name)
        values.update({k: v for k, v in saved.items() if _allowed(k, v)})
        for key in values.keys() - _CLUB_ONLY:
            value = document.get(key, document.get(_ALIASES.get(key)))
            if _allowed(key, value):
                values[key] = value
        return _normalize(values)

    def graphics(self):
        with _LOCK:
            values = self._values(_bytes(self.file), read_json(self.native_picture, {}))
        return dict(engine="kelvaroq", fields=_FIELDS, values=values,
                    differences=[], externalGraphicsComponents=False)

    def save_graphics(self, changes):
        if not isinstance(changes, dict) or not all(_allowed(k, v) for k, v in changes.items()):
            raise ValueError("所选画质选项不适用于 Kelvaroq。")
        with _LOCK:
            raw = _bytes(self.file)
            native = _bytes(self.native_picture)
            doc = _object(native, {}, self.native_picture.name)
            if native is not None and (doc.get("format") != "kelvaroq-graphics" or doc.get("version") != 1):
                raise ValueError("当前内核的画质格式已变化，请先在 F10 中调整。")
            values = self._values(raw, doc)
            original = values.copy()
            values.update(changes)
            _normalize(values)
            # Keep newer F10 settings and existing aliases when only one field is edited.
            if native is None:
                doc.update(format="kelvaroq-graphics", version=1)
            for key, value in values.items():
                if key in _CLUB_ONLY or (native is not None and key not in changes and value == original[key]):
                    continue
                alias = _ALIASES.get(key)
                if alias in doc:
                    doc[alias] = value
                if alias not in doc or key in doc:
                    doc[key] = value
            options = {key: values[key] for key in sorted(_CLUB_ONLY)}
            _commit([(self.file, raw, _json_bytes(raw, options)),
                     (self.native_picture, native, _json_bytes(native, doc))])
        return self.graphics()

    def preset(self, name, hardware):
        return {k: v for k, v in hardware_preset(name, hardware).items() if _allowed(k, v)}

    def _bindings(self, raw):
        ini = _Ini(raw)
        if raw is None:
            source = _Ini(_bytes(self.paths.controls if self.paths.controls.exists() else self.paths.default_controls))
            saved = source.values()
            for key, (_, default) in _BINDINGS.items():
                try:
                    value = _keys(saved.get(("", key.lower()), default))
                except ValueError:
                    value = default
                ini.set("keys", key, json.dumps(value))
            ini.set("prompts", "style", '"keyboard"')
        return ini

    def keyboard(self):
        values = self._bindings(_bytes(self.bindings)).values()
        mouse_options = read_json(self.mouse_file, {})
        bindings = []
        for key, (label, default) in _BINDINGS.items():
            value = values.get(("keys", key.lower()), default).strip('"')
            bindings.append(dict(key=key, label=label, shortLabel=label.split(" / ")[0],
                                 value=value or "none", inherited=False))
        mouse = []
        for key, (_, label, default) in _MOUSE.items():
            field = _select(key, label, "鼠标", default, [("0", "关闭"), ("1", "开启")])
            value = mouse_options.get(key, values.get(("club", key), default))
            mouse.append(dict(field, value=value if value in ("0", "1") else default))
        return dict(engine="kelvaroq", stickLayout=self.stick_layout, active="kelvaroq",
                    profiles=[dict(id="kelvaroq", name="Kelvaroq 键鼠", readonly=False)],
                    scenes=[dict(id="global", label="通用", bindings=bindings)], mouse=mouse,
                    supportsAlternates=True, supportsGestures=False, supportsProfiles=False, supportsInherit=False)

    def save_keys(self, changes):
        if not isinstance(changes, list):
            raise ValueError("请逐项修改键位。")
        with _LOCK:
            raw = _bytes(self.bindings)
            ini = self._bindings(raw)
            mouse_raw = _bytes(self.mouse_file)
            mouse = _object(mouse_raw, {}, self.mouse_file.name)
            for change in changes:
                if not isinstance(change, dict) or change.get("inherit") or not isinstance(change.get("key"), str):
                    raise ValueError("Kelvaroq 的键位修改无效。")
                scene, key, value = change.get("scene"), change["key"], change.get("value")
                if scene == "global" and key in _BINDINGS:
                    ini.set("keys", key, json.dumps(_keys(value)))
                elif scene == "mouse" and key in _MOUSE and str(value) in ("0", "1"):
                    mouse[key] = str(value)
                else:
                    raise ValueError("Kelvaroq 使用通用键位，请重新选择动作。")
            edits = [(self.bindings, raw, ini.encode())]
            if mouse:
                edits.append((self.mouse_file, mouse_raw, _json_bytes(mouse_raw, mouse)))
            _commit(edits)
        return self.keyboard()

    def prepare(self):
        with _LOCK:
            if not self.native_picture.exists():
                self.save_graphics({})
            if not self.bindings.exists():
                self.save_keys([])
        for name in ("profile", "roaming", "logs"):
            (self.home / name).mkdir(exist_ok=True, parents=True)


def plan(paths, root, *, native=False, precompile=False):
    settings = KelvaroqSettings(paths)
    home = settings.home
    values = settings.graphics()["values"]
    cache = paths.cache_for_engine("kelvaroq")
    console = values["console"]
    manifest = root / "native/manifest" / ("pipelines-" + console + ".kvm")
    env = {"KELVAROQ_GAME_DIR": str(paths.game_dir), "KELVAROQ_CACHE_DIR": str(cache),
           "KELVAROQ_DATA_DIR": str(home / "data"), "KELVAROQ_LOG_DIR": str(home / "logs"),
           "KELVAROQ_SETTINGS": str(settings.bindings), "KELVAROQ_GRAPHICS_FILE": str(settings.native_picture),
           "KELVAROQ_SHADER_REPLACE": str(root / "native/shader-replace"),
           "APPDATA": str(home / "roaming"), "LOCALAPPDATA": str(home / "profile")}
    if manifest.is_file():
        env["KELVAROQ_PIPELINE_MANIFEST"] = str(manifest)
    args = ["precompile" if precompile else "play", "--console", console]
    if precompile:
        args.extend(["--cache", str(cache), "--background"])
    else:
        for option, flag in (("card_budget_mb", "--card-budget"), ("stream_budget_mb", "--stream-budget")):
            if values[option]:
                args.extend([flag, values[option]])
        args.extend(["--", str(paths.game_dir / "game_scarlett_master.exe")])
        if native:
            env.update(KELVAROQ_UPSCALER="off", KELVAROQ_FRAME_GENERATION="off", KELVAROQ_REFLEX="off")
        env.update(KELVAROQ_MOUSE="1", KELVAROQ_PERF_OVERLAY=str(int(values["perf_overlay"])))
        for field in settings.keyboard()["mouse"]:
            env["KELVAROQ_" + _MOUSE[field["key"]][0]] = field["value"]
    return dict(exe=str(root / ENGINE), args=args, cwd=str(home), envOverrides=env, log=str(paths.local / "logs"),
                graphics=values)


def progress(folder, pid):
    try:
        data = read_json(Path(folder) / "precompile-progress.json", {})
        if not isinstance(data, dict) or data.get("pid") != pid or not pid:
            return None
        done, total, failed = (data.get(k, 0) for k in ("done", "total", "failed"))
        if any(type(n) is not int or n < 0 for n in (done, total, failed)) or done > total:
            return None
        return dict(_reading("正在编译渲染管线", "条管线", done, total), failed=failed,
                    empty=data.get("phase") == "done" and total == 0, finished=data.get("phase") == "done")
    except (ValueError, OSError):
        return None
