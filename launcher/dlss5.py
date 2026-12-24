"""RenoDX neural rendering loaded through LARP's regular ASI mod directory."""
from pathlib import Path

from . import component_store as store, visual_packages as packages
from .gpu import supports_dlss_nr
from .paths import read_json
from .settings import _Ini, _bytes, _commit, _object


ID = "dlss5"
VERSION = "10.8.0"
LOADER = "GTA6Club-ReShade.asi"
RELEASE = "https://github.com/RankFTW/rhi-repo/releases/download/"
PROVIDERS = (
    packages.Package("https://reshade.me/downloads/ReShade_Setup_6.9.1_Addon.exe", 4426008,
                     "bbc176d567b1c4f68b91f1362fb24f3f607104a494f431d99427c2d819551f5a",
                     {"ReShade64.dll": (5757440, "df86e94e6ed75c8cc19866a33064ca6467e6122f8bcdb595f8d234241540852b")}),
    packages.Package(RELEASE + "renodx-dlss5-10.8.0/renodx-dlss5_10.8.0.zip", 2635198,
                     "faba7814fa90b6b21786c98a45732dbe80f01fa36745c46324472e14ac0f440d",
                     {"renodx-dlss5.addon64": (7991808, "79871879324053d49931a9f8c1865fcb83e8146df4a56b146d7a8a14cc7e70fe")}, 682440609),
    packages.Package(RELEASE + "dlssnr-310.9.16-nvidia/nvngx_dlssnr_310.9.16-nvidia.zip", 184678049,
                     "5277355f0578d36f2a25413d8c7ff4c6f9966cea5bad714305f23b20173e09f6",
                     {"nvngx_dlssnr.dll": (266424944, "2bc19bc09a7b89dd44f73e2ac0108fcc586e2154bdd0830f242f4f040e28789f")}, 755589985),
)
PREVIOUS_LOADER = (5592064, '0cee63f9c9f13f3ac909c5b4903f4dbb4b719a7ab3b4f13b0deaf83c814b94f7')
FILES = {name: spec for package in PROVIDERS for name, spec in package.files.items()}
PROFILES = {
    "performance": {"NRHookPoint": "1", "NRPasses": "1", "NRDetailStability": "2"},
    "standard": {"NRHookPoint": "0", "NRPasses": "1"},
}


def profile(paths):
    config = _Ini(_bytes(store.safe_location(root(paths) / "ReShade.ini"))).values()
    if not config:
        return "standard"
    for name, settings in PROFILES.items():
        if all(config.get(("renodx.dlss5", key.lower())) == value for key, value in settings.items()):
            return name
    return "custom"


def set_profile(paths, name):
    if not isinstance(name, str) or name not in PROFILES:
        raise ValueError("请选择有效的 DLSS 5 模式。")
    if not packages.complete(root(paths), FILES):
        raise ValueError("请先安装 DLSS 5。")
    path = store.safe_location(root(paths) / "ReShade.ini")
    raw = _bytes(path)
    ini = _Ini(raw if raw else b"[INPUT]\r\n[RenoDX.DLSS5]\r\n")
    record = prefs(paths)
    previous = _bytes(record)
    state = _object(previous, {}, "DLSS 5 设置")
    detail = ini.values().get(("renodx.dlss5", "nrdetailstability"))
    backup = "detailBeforePerformance"
    if name == "performance" and (backup not in state or detail != "2"):
        state[backup] = detail
    elif name == "standard" and backup in state:
        old = state.pop(backup)
        if detail == "2" and (old is None or isinstance(old, str) and old.isdecimal()):
            ini.set("renodx.dlss5", "NRDetailStability", old)
    for key, value in PROFILES[name].items():
        ini.set("renodx.dlss5", key, value)
    _commit([(path, raw, ini.encode()), (record, previous, store.canonical(state))])


def root(paths):
    return store.safe_location(paths.local / "components" / ID / VERSION)


def prefs(paths):
    return store.safe_location(paths.kernel / "dlss5.json")


def item(paths, scope):
    available = scope == ("larp", "nvidia") and supports_dlss_nr()
    enabled = scope == ("larp", "nvidia") and bool(read_json(prefs(paths), {}).get("enabled"))
    ready = packages.complete(root(paths), FILES)
    upgrade = available and not ready and packages.matches(root(paths) / "ReShade64.dll", PREVIOUS_LOADER)
    return dict(id=ID, name="DLSS 5 神经渲染", version="RenoDX " + VERSION, installed=ready, update=upgrade,
                pinnedDownload=True, latest="ReShade 6.9.1",
                bundled=packages.complete(packages.bundled(paths, ID, VERSION), FILES),
                available=available, canToggle=available or enabled, enabled=enabled, downloadBytes=sum(p.size for p in PROVIDERS),
                profile=profile(paths), shortcutLabels=hotkeys(paths),
                description="用神经渲染增强光照与材质，会占用显存。可在中文设置里选择低负载模式。"
                if available else "此版模型需要 NVIDIA RTX 50 系列、615.00 或更新驱动，以及 NVIDIA 版 LARP。")


def install(paths, source=None, *, report=None):
    bundled = packages.bundled(paths, ID, VERSION)
    relative = bundled.relative_to(paths.bundle)
    previous = next((base / relative for base in store.previous_bundles(paths)
                     if store.ordinary(base / relative, directory=True)), None)
    packages.install(paths, root(paths), PROVIDERS, source=source, builtin=bundled, previous=previous, report=report)


def environment(paths, state, env):
    if not state["available"] or not state["installed"]:
        raise ValueError("DLSS 5 组件缺失或显卡不支持，请在游戏扩展中检查或关闭开关。")
    if not env.get("LARP_DLSS_PATH"):
        raise ValueError("DLSS 5 需要 DLSS 超分，请在组件更新中安装 NVIDIA DLSS。")
    result = dict(RESHADE_BASE_PATH_OVERRIDE=str(root(paths)), LARP_UPSCALER="dlss", LARP_NO_MODS="0")
    if env.get("LARP_UPSCALER_SCALE") in (None, "", "off"):
        result["LARP_UPSCALER_SCALE"] = "quality"
    return result


def deploy(paths, bin_dir, active, *, preference=None):
    # ReShade supports .asi directly. Its private base directory holds both the addon
    # and its signed model. Community keycaps keep their normal dxgi.dll entry point.
    record = prefs(paths)
    old = _bytes(record)
    state = read_json(record, {})
    target = store.safe_location(Path(bin_dir) / "mods" / LOADER)
    owned = bool(state.get("deployed"))
    if not active and not owned and preference is None:
        return
    before = _bytes(target)
    if before is not None and (active or owned) and (not owned or not any(packages.matches(target, spec) for spec in (FILES["ReShade64.dll"], PREVIOUS_LOADER))):
        raise ValueError("同名 ReShade 加载器已被其他程序使用，请检查 " + str(target))
    edits = []
    if active:
        base = root(paths)
        if not packages.complete(base, FILES):
            raise ValueError("DLSS 5 文件不完整，请在扩展页重新安装。")
        for name in ("dxgi.dll", "button-icons-chain.dll"):
            proxy = store.safe_location(Path(bin_dir) / name)
            if store.ordinary(proxy) and proxy.stat().st_size < 32 << 20 and b"ReShadeVersion\0" in proxy.read_bytes():
                raise ValueError("此 LARP 已有一套 ReShade，请先从原安装位置移除以避免重复加载。")
        ini_file = store.safe_location(base / "ReShade.ini")
        raw = _bytes(ini_file)
        ini = _Ini(raw or b"[INPUT]\r\n[RenoDX.DLSS5]\r\n")
        values = ini.values()
        for section, key, value in (("input", "KeyOverlay", "36,1,0,0"), ("renodx.dlss5", "NRToggleKey", "19"),
                                    ("renodx.dlss5", "NRScreenshotKey", "124"), ("renodx.dlss5", "NRPasses", "1"),
                                    ("renodx.dlss5", "NRHookPoint", "0"), ("renodx.dlss5", "EnableHooks", "1"),
                                    ("renodx.dlss5", "NeuralUplift", "1")):
            if (section, key.lower()) not in values or key == "NeuralUplift":
                ini.set(section, key, value)
        edits.append((ini_file, raw, ini.encode()))
        if before is None or packages.matches(target, PREVIOUS_LOADER):
            edits.append((target, before, (base / "ReShade64.dll").read_bytes()))
    elif owned and before is not None:
        edits.append((target, before, None))
    state["deployed"] = active
    if preference is not None:
        state["enabled"] = preference
    edits.append((record, old, store.canonical(state)))
    _commit(edits)


def hotkeys(paths):
    ini = _Ini(_bytes(root(paths) / "ReShade.ini")).values()
    def key(value):
        if value == 36:
            return "Home"
        if value == 19:
            return "Pause"
        if 112 <= value <= 135:
            return "F" + str(value - 111)
        if 48 <= value <= 57 or 65 <= value <= 90:
            return chr(value)
        return ("VK " + hex(value)) if 0 < value <= 255 else ""
    result = {}
    try:
        vk, ctrl, shift, alt = map(int, ini.get(("input", "keyoverlay"), "36,1,0,0").split(","))
        if key(vk):
            result["".join(k for k, n in (("Ctrl+", ctrl), ("Shift+", shift), ("Alt+", alt)) if n) + key(vk)] = "DLSS 5 设置"
        toggle = key(int(ini.get(("renodx.dlss5", "nrtogglekey"), "19")))
        if toggle:
            result[toggle] = "切换神经渲染"
    except ValueError:
        pass
    return result
