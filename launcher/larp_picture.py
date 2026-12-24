"""LarpCity 1.4 Windows picture options, matched to larp-game/settings.rs (5bbbfdb6)."""
from functools import lru_cache
import re

from . import component_store
from .paths import read_json
from .settings import _Ini, _bytes, _commit, _json_bytes, _object, _select, valid_budget

QUALITY = (("low", "低"), ("medium", "中"), ("high", "高"), ("ultra", "极高"))
SWITCH = (("off", "关闭"), ("on", "开启"))
# The author lists these in [untested]. Preserve the native tokens and never
# change an experimental setting while applying a normal quality preset.
EXPERIMENTS = {
    "光照与反射": (
        ("global_illumination_quality", "全局光照", QUALITY),
        ("lighting_quality", "灯光质量", QUALITY),
        ("mirror_quality", "后视镜反射", QUALITY),
        ("reflection_quality", "环境反射", QUALITY),
        ("alpha_transmission", "薄面透光", QUALITY),
        ("bvh_quality", "光追结构", QUALITY),
        ("directional_screen_space_shadow_quality", "屏幕空间日影", "0 1 2 3"),
        ("lens_flares_screen_res_div_exponent", "光晕分辨率降级", "0 1 2 3 4"),
        ("ssro_sample_count", "屏幕遮蔽采样", "1 2 4 8"),
        ("timecycle_quality", "昼夜光照", QUALITY),
    ),
    "阴影细节": (
        ("directional_shadow_quality", "阳光阴影", QUALITY),
        ("local_shadow_quality", "局部阴影", QUALITY),
        ("rt_directional_shadows", "光追阳光阴影", QUALITY),
        ("rt_local_shadows", "光追局部阴影", QUALITY),
        ("rt_lod_light_shadows", "远灯光追阴影", SWITCH),
        ("rt_dynamic_shadows", "动态光追阴影", SWITCH),
        ("shadow_alpha_shadow_quality", "透明材质阴影", QUALITY),
        ("shadow_alpha_tinted_shadows", "彩色透光阴影", SWITCH),
        ("shadow_grass_shadows", "草地投影", QUALITY),
        ("shadow_long_shadows", "长阴影", SWITCH),
        ("shadow_particle_shadows", "粒子投影", SWITCH),
        ("shadow_soft_shadows", "柔和阴影", QUALITY),
    ),
    "纹理与材质": (
        ("tessellation", "曲面细分", QUALITY),
        ("texture_quality", "纹理质量", QUALITY),
        ("decal_quality", "贴花质量", QUALITY),
        ("decoration_texture_shift", "装饰纹理降级", "0 1 2 3"),
        ("deepsurface_quality", "地表形变", QUALITY),
        ("texture_streaming_quality", "纹理流送质量", QUALITY),
        ("pom_quality", "视差遮蔽", QUALITY),
        ("weapon_texture_limit", "装备纹理上限", QUALITY),
        ("texture_level_bias", "纹理层级偏移", "-2 -1 -0.5 0 0.5 1"),
    ),
    "模型与植被": (
        ("grass_lod", "草地细节距离", "0.25 0.5 0.75 1 1.5 2 4"),
        ("object_detail_distance", "物体细节距离", "0.25 0.5 0.75 1 1.5 2 4"),
        ("small_cull_threshold", "小物体剔除阈值", "0 0.5 1 2 4"),
        ("tree_quality", "树木质量", QUALITY),
        ("tree_tessellation_enabled", "树木曲面细分", SWITCH),
        ("imposter_quality", "远景替代模型", QUALITY),
        ("vehicle_lod_bias", "载具细节偏移", "-1 -0.5 0 0.5 1"),
        ("vehicle_texture_limit", "载具纹理上限", QUALITY),
        ("vehicle_hd_count", "高清载具数量", "0 1 2 3 4 6 8"),
        ("damage_models_enabled", "物体损坏模型", SWITCH),
    ),
    "贴图距离": (
        ("texture_distance_all", "全局纹理距离", "0.25 0.5 0.75 1 1.5 2 4"),
        ("texture_distance_high_mat", "高精材质距离", "0.0625 0.125 0.1875 0.25 0.375 0.5 1"),
        ("texture_distance_medium_mat", "中精材质距离", "0.125 0.25 0.375 0.5 0.75 1 2"),
        ("texture_distance_low_mat", "低精材质距离", "0.25 0.5 0.75 1 1.5 2 4"),
        ("texture_distance_buildings", "建筑纹理距离", "0.25 0.5 0.75 1 1.5 2 4"),
        ("texture_distance_objects", "物体纹理距离", "0.25 0.5 0.75 1 1.5 2 4"),
        ("texture_distance_hd_models", "高清模型距离", "0.25 0.5 0.75 1 1.5 2 4"),
        ("texture_distance_lone_hd", "独立模型距离", "0.25 0.5 0.75 1 1.5 2 4"),
    ),
    "远景与角色": (
        ("texture_distance_distant", "远景纹理距离", "0.5 1 1.5 2 3 4 8"),
        ("texture_distance_far_1", "远景距离Ⅰ", "1 2 3 4 6 8 16"),
        ("texture_distance_far_2", "远景距离Ⅱ", "2 4 6 8 12 16 32"),
        ("texture_distance_far_3", "远景距离Ⅲ", "4 8 12 16 24 32 64"),
        ("texture_distance_far_4", "远景距离Ⅳ", "8 16 24 32 48 64 128"),
        ("subsurface_scatter_quality", "皮肤透光", QUALITY),
        ("fur_display_quality", "毛发显示", QUALITY),
        ("hair_gpu_memory_budget", "毛发显存预算", QUALITY),
        ("hair_simulation_quality", "毛发模拟", QUALITY),
        ("people_texture_limit", "行人纹理上限", QUALITY),
        ("people_props_texture_limit", "行人配饰纹理", QUALITY),
    ),
    "水面与体积光": (
        ("water_quality", "水面质量", QUALITY),
        ("water_lighting_quality", "水面光照", QUALITY),
        ("water_reflection_res_x", "反射宽度", "256 512 1024 2048"),
        ("water_reflection_res_y", "反射高度", "128 256 512 1024"),
        ("water_reflection_ssr", "屏幕空间反射", SWITCH),
        ("water_simulation_quality", "水流模拟", QUALITY),
        ("water_surface_wave_sim_quality", "海浪模拟", QUALITY),
        ("water_tessellation_quality", "水面细分", QUALITY),
        ("volumetrics_quality", "体积效果", QUALITY),
        ("volumetrics_lighting_quality", "体积光照", QUALITY),
        ("volumetrics_raymarch_resolution_unclamped", "全分辨率体积光", SWITCH),
    ),
    "渲染与性能": (
        ("desired_fps", "目标帧率", "30 40 60"),
        ("graphics_quality_preset", "画质预设编号", "0 1 2 3"),
        ("particle_quality", "粒子效果", QUALITY),
        ("async_compute_enabled", "异步计算", SWITCH),
        ("sharpen_intensity", "原生锐化强度", "0 0.25 0.5 0.75 1 1.25 1.5 2"),
        ("transfer_queues_enabled", "传输队列", SWITCH),
        ("world_height_shadow_quality", "高度图阴影", "0 1 2 3"),
        ("map_msaa", "地图多重采样", SWITCH),
        ("vrs_enabled", "可变速率着色", SWITCH),
    ),
}
ALIASES = {
    "lod_scale": "object_detail_distance",
    "tex_lod_scale_global": "texture_distance_all",
    "tex_lod_scale_mat_high": "texture_distance_high_mat",
    "tex_lod_scale_mat_med": "texture_distance_medium_mat",
    "tex_lod_scale_mat_low": "texture_distance_low_mat",
    "tex_lod_scale_buildings": "texture_distance_buildings",
    "tex_lod_scale_objects": "texture_distance_objects",
    "tex_lod_scale_hd": "texture_distance_hd_models",
    "tex_lod_scale_orphan_hd": "texture_distance_lone_hd",
    "tex_lod_scale_lod": "texture_distance_distant",
    "tex_lod_scale_slod1": "texture_distance_far_1",
    "tex_lod_scale_slod2": "texture_distance_far_2",
    "tex_lod_scale_slod3": "texture_distance_far_3",
    "tex_lod_scale_slod4": "texture_distance_far_4",
    "max_tex_upgrades_per_frame": "texture_upgrades_a_frame",
    "decoration_resolution_shift": "decoration_texture_shift",
    "manual_mip_bias": "texture_level_bias",
    "ped_max_texture_quality": "people_texture_limit",
    "ped_prop_max_texture_quality": "people_props_texture_limit",
    "vehicle_max_texture_quality": "vehicle_texture_limit",
    "weapon_max_texture_quality": "weapon_texture_limit",
}
DEFAULT = ("default", "跟随游戏")
LAYER = {"preload_threads", "keep_graphics_pipelines"}
MENU = {"console": "console", "display_mode": "display_mode", "stretch": "stretch", "mfg_unlocker": "mfg_unlocker",
        "card_budget_mb": "card_budget", "stream_budget_mb": "stream_budget",
        "perf_overlay": "perf_overlay", "advisor": "advisor", "fg_backend": "fg_backend",
        "panel_scale": "panel_scale", "panel_corner": "panel_corner", "panel_opacity": "panel_opacity",
        "panel_color": "panel_color", "panel_small_detail": "panel_small_detail"}
CLUB = {"tv_compat", "skip_intro", "skip_bink", "map_compat"}
ENV = {"resolution":"LARP_RESOLUTION", "upscaler":"LARP_UPSCALER", "upscaler_mode":"LARP_UPSCALER_SCALE",
       "frame_generator":"LARP_FRAME_GENERATOR", "frame_generation":"LARP_FRAME_GENERATION",
       "texture_detail":"LARP_TEXTURE_DETAIL", "reflex":"LARP_REFLEX", "hdr":"LARP_HDR",
       "frame_rate":"LARP_FRAME_RATE", "first_person":"LARP_FIRST_PERSON", "nvapi_cvv":"LARP_CVV",
       "display_mode":"LARP_DISPLAY_MODE", "stretch":"LARP_STRETCH", "advisor":"LARP_NO_ADVISOR",
       "perf_overlay":"LARP_PERF_OVERLAY", "language":"LARP_LANGUAGE", "mfg_unlocker":"LARP_MFG_UNLOCKER"}
MODES = {"fsr": ["off", "2x"], "ditto": ["off", "2x"]}
HIGH_CAPS = ("120", "240")


def _version(paths, amd):
    ident = "larp-amd" if amd else "larp"
    active = component_store.active(paths, ident)
    if active is None and component_store.on_demand(paths):
        active = next((r for r in read_json(paths.component_defaults, []) if r.get("id") == ident), None)
    return (active or {}).get("version") or ""


def supported(paths, amd=False):
    tag = _version(paths, amd)
    match = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.\d+)?(?:-amd)?(?:-(?:rc|beta)\.\d+)?", tag)
    return bool(match and tuple(map(int, match.groups())) >= (1, 4))


def map_stream_budget(version, values, memory):
    """Backport the more generous discrete-card pool only when the last run had room.

    LARP v1.4-rc.1 pager.rs assigns max(2400, WDDM budget / 3). Later
    LARP leaves 4 GiB outside the pool. Do not override its new policy.
    """
    if not re.fullmatch(r"v?1\.4(?:\.0)?-rc\.1", version or ""):
        return None
    if any(type(memory.get(k)) is not int for k in ("vramMiB", "budgetMiB", "usedMiB", "samples", "overBudgetCount")):
        return None
    vram, used = memory["vramMiB"], memory["usedMiB"]
    if not 7680 <= vram <= 8448 or memory["samples"] < 3 or memory["overBudgetCount"] or used <= 0:
        return None
    room = min(vram, memory["budgetMiB"])
    card, stream = values.get("card_budget_mb"), values.get("stream_budget_mb")
    if card:
        if not valid_budget("card_budget_mb", card):
            return None
        room = min(room, int(card))
    if stream and not valid_budget("stream_budget_mb", stream):
        return None
    old = int(stream) if stream else max(2400, room // 3)
    # Keep at least 768 MiB free even if the entire extra allowance is used.
    target = min(3072, room - 4096, old + room - used - 768)
    return target if target > max(2400, old) else None


def _choices(items):
    if isinstance(items, str):
        return [(s, s) for s in items.split()]
    return list(items)


def _native(key, label, group, choices, **kw):
    return dict(_select(key, label, group, "default", [DEFAULT, *_choices(choices)]), **kw)


@lru_cache(maxsize=8)
def fields(amd, rc2=False, rc3=False):
    from .settings import _FIELDS, _toggle
    from .amd_settings import _FIELDS as radeon
    rows = {f["key"]: f for f in (radeon if amd else _FIELDS)}
    rows["frame_rate"] = _select("frame_rate", "原始帧率上限", "性能", "60",
                                 [(str(i), f"{i} FPS") for i in (15, 20, 25, 30, 40, 60)] + [DEFAULT])
    rows["resolution"] = dict(rows["resolution"], options=[*rows["resolution"]["options"],
                                                          dict(value="3840x1200", label="3840 × 1200")])
    for key, value, label in (("upscaler", "dittosr", "DittoSR（需另装）"),
                              ("frame_generator", "ditto", "DittoSR（需另装）")):
        rows[key] = dict(rows[key], options=[*rows[key]["options"], dict(value=value, label=label)])
    if amd:
        rows["first_person"] = _native("first_person", "第一人称视角", "游戏", SWITCH)
        rows["antilag2"] = _native("antilag2", "AMD Anti-Lag 2", "帧率", SWITCH)
        for k in ("stretch", "advisor"):
            rows[k] = next(f for f in _FIELDS if f["key"] == k)
    else:
        rows["frame_rate"]["options"].extend(dict(value=n, label=f"{n} FPS（启动参数）") for n in HIGH_CAPS)
        rows["map_compat"] = _select("map_compat", "地图兼容", "游戏", "auto",
                                     [("auto", "自动"), ("on", "开启"), ("off", "关闭")])
        rows["mfg_unlocker"] = _toggle("mfg_unlocker", "多帧生成兼容开关", "帧率", False)
        rows["fg_backend"] = _select("fg_backend", "DLSS 帧生成接口", "帧率", "ngx",
                                    [("ngx", "内核 NGX"), ("streamline", "Streamline")])
        for key in ("resolution", "texture_detail", "upscaler_mode", "reflex"):
            rows[key] = dict(rows[key], options=[*rows[key]["options"], dict(value=DEFAULT[0], label=DEFAULT[1])])
    rows["stretch"] = dict(rows["stretch"], default=False)
    rows["preload_threads"] = _native("preload_threads", "后台编译线程", "显存",
        [("low","低负载"), ("medium","中等"), ("high","高负载"), ("max","最大")] +
        [(str(n), f"{n} 线程") for n in range(1, 33)])
    rows["keep_graphics_pipelines"] = _native("keep_graphics_pipelines", "管线常驻内存", "显存", SWITCH)
    if rc3:
        rows["vram_reserve"] = _toggle("vram_reserve", "小显存预留（实验）", "显存", False)
    if rc2:
        rows["native_16bit"] = _toggle("native_16bit", "16 位着色器（实验）", "显存", False)
        if not amd:
            rows["ray_reconstruction"] = _toggle("ray_reconstruction", "DLSS 光线重建", "显示", False)
    rows["language"] = _select("language", "内核菜单语言", "游戏", "zh-CN", [
        ("zh-CN", "简体中文"), ("zh-TW", "繁體中文"), ("en", "英语"), ("de", "德语"), ("fr", "法语"),
        ("pl", "波兰语"), ("tr", "土耳其语"), ("es", "西班牙语"), ("pt-BR", "葡萄牙语"), ("ru", "俄语"), ("it", "意大利语")])
    rows["perf_overlay"] = _select("perf_overlay", "启动时显示", "性能面板", "0",
                                    [("0", "关闭"), ("mini", "精简面板"), ("1", "完整面板")])
    for key, label, default, opts in (
        ("panel_scale", "面板大小", "100", [(str(s), f"{s}%") for s in range(50, 151, 10)]),
        ("panel_corner", "停靠位置", "top-left", [("top-left","左上"), ("top-right","右上"), ("bottom-left","左下"),
                                                  ("bottom-right","右下"), ("below-status-bars","状态栏下方")]),
        ("panel_opacity", "背景不透明度", "50", [(str(s), f"{s}%") for s in range(0, 101, 25)]),
        ("panel_color", "面板配色", "black", list(zip("black plum graphite navy petrol forest wine violet brown midnight".split(),
                                                       "黑色 梅紫 石墨 藏蓝 蓝绿 墨绿 酒红 紫罗兰 棕色 午夜蓝".split()))),
        ("panel_small_detail", "精简面板详情", "1", [("1","显示"), ("0","隐藏")]),
    ):
        rows[key] = _select(key, label, "性能面板", default, opts)
    for key, label, group, opts in (
        ("upscaler_sharpening", "超分锐化", "显示", [("off","关闭")] + [(f"{n/10:g}",f"{n*10}%") for n in range(1,11)]),
        ("hud_placement", "宽屏雷达位置", "游戏", [("centered","保持居中"), ("screen edges","贴近边缘")]),
        ("hud_scale", "雷达大小", "游戏", "50% 75% 100% 125% 150%"),
        ("exposure", "曝光补偿", "光色", [(s, s+" EV") for s in "-2.0 -1.5 -1.0 -0.75 -0.5 -0.25 0.0 +0.25 +0.5 +0.75 +1.0 +1.5 +2.0".split()]),
        ("gamma", "伽马亮度", "光色", [(str(n),str(n) + ("（默认）" if n==15 else "")) for n in range(31)]),
        ("draw_scale", "绘制距离", "显存", [(f"{i}%",f"{i}%") for i in range(20,151,10)]),
        ("texture_upgrades_a_frame", "每帧纹理升级数", "显存", "1 2 5 10 20 40"),
        ("weather_fix", "天气停滞修复（实验）", "游戏", SWITCH),
        ("scaling_mode", "原生渲染比例", "显示", "1/1 1/2 2/3 3/4 4/5 5/6 7/8 9/10 11/12 14/15 29/30"),
        ("taa", "原生抗锯齿", "显示", [("0","关闭"), ("1","TAA 1"), ("2","TAA 2")]),
        ("motion_blur", "动态模糊", "视角与特效", SWITCH),
        ("motion_blur_limit", "模糊长度上限", "视角与特效", "4 8 12 16 24 32"),
        ("motion_blur_scale", "模糊强度", "视角与特效", "0.25 0.5 0.75 1 1.5 2"),
        ("sync_interval", "垂直同步间隔", "帧率", [(str(n),f"{n} 次刷新") for n in range(1,5)]),
    ):
        rows[key] = _native(key, label, group, opts)
    for group, entries in EXPERIMENTS.items():
        for key, label, opts in entries:
            rows[key] = _native(key, label, group, opts, experimental=True)
    return rows


def _value(field, raw):
    if field["type"] == "bool":
        if type(raw) is bool:
            return raw
        if str(raw).lower() in ("on","1","yes","true","off","0","no","false"):
            return str(raw).lower() in ("on","1","yes","true")
        return None
    if field["key"] == "perf_overlay" and isinstance(raw, bool):
        return "1" if raw else "0"
    if not isinstance(raw, str):
        return None
    if valid_budget(field["key"], raw):
        return raw
    return next((o["value"] for o in field["options"] if o["value"].lower() == raw.lower()), None)


class Picture:
    def __init__(self, paths, amd=False):
        self.paths = paths
        self.amd = amd
        from .components import _release_key
        tag = _version(paths, amd)
        key = _release_key(tag, "larp-amd" if amd else "larp")
        self.fields = fields(amd, bool(key and key >= _release_key("v1.4-rc.2", "larp")),
                             bool(key and key >= _release_key("v1.4-rc.3", "larp")))
        # Launch-only switches belong to the selected adapter and never go into settings.ini.
        self.switch_keys = {k: k + ("_amd" if amd else "") for k in ("native_16bit", "vram_reserve")}
        self.file = (paths.player_for_engine("larp", "amd") / "data/7952987A/settings.ini"
                     if amd else paths.shared_settings)
        self.menu = self.file.with_name("menu_style.ini")
        self.raw, self.menu_raw = _bytes(self.file), _bytes(self.menu)
        self.ini, self.style = _Ini(self.raw), _Ini(self.menu_raw)
        self.json_raw = _bytes(paths.settings_json)
        self.doc = _object(self.json_raw, {}, "画质配置")
        self.actual = {}
        self.values = {}
        self.differences = []
        picture = {ALIASES.get(k.lower(), k.lower()): m[4].strip().strip('"') for _, _, k, m in self.ini.entries()}
        menu = {k: v for (_, k), v in self.style.values().items()}
        for key, field in self.fields.items():
            default = field["default"]
            if amd and key in ("console","resolution"):
                default = {"console":"series-s", "resolution":"1920x1080"}[key]
            prior = self.doc.get(key)
            if amd and (self.raw is not None or key not in ("console","resolution","display_mode","frame_rate","texture_detail")):
                prior = None
            if key in self.switch_keys:
                self.values[key] = self.doc.get(self.switch_keys[key]) is True
                continue
            saved = _value(field, prior)
            raw = menu.get(MENU[key]) if key in MENU else picture.get(key)
            if not amd and key in CLUB:
                raw = None
            actual = _value(field, raw)
            if not amd and key == "frame_rate":
                # The native 1.4 menu stops at 60. Higher limits are accepted
                # only by LARP_FRAME_RATE, not by the INI parser.
                if raw in HIGH_CAPS or raw == "default" and saved in HIGH_CAPS:
                    saved = raw if raw in HIGH_CAPS else saved
                    actual = None
            if raw == "default" and key in ("frame_generation", "nvapi_cvv", "first_person", "hdr") and actual is None:
                actual = field["default"]
            if raw == "default" and actual is None and key in ("frame_generator", "upscaler") and not amd:
                actual = ""
            if actual is not None:
                self.actual[key] = actual
                if saved is not None and actual != saved:
                    self.differences.append(key)
            elif key == "frame_rate" and (raw or prior) in ("120", "240"):
                self.differences.append(key)
            self.values[key] = actual if actual is not None else saved if saved is not None else default
        generator = self.values["frame_generator"]
        if self.values["upscaler"] == "off" or generator in MODES and self.values["frame_generation"] not in MODES[generator]:
            self.values["frame_generation"] = "off"

    def view(self):
        ditto = self.paths.player_for_engine("larp", "amd" if self.amd else "nvidia") / "bin/dittosr"
        return dict(engine="larp", variant="amd" if self.amd else "nvidia", fields=list(self.fields.values()),
                    values=self.values, differences=self.differences, frameGenerationModes=MODES, native14=True,
                    dittoPresent=component_store.ordinary(ditto / "amd_fidelityfx_dx12.dll"))

    def save(self, changes, initialize=False):
        if not isinstance(changes, dict):
            raise ValueError("画质修改应为键值对象。")
        updates = dict(changes)
        for key, v in updates.items():
            field = self.fields.get(key)
            if key == "perf_overlay" and isinstance(v, bool):
                updates[key] = "1" if v else "0"
                continue
            if not field or _value(field, v) != v or (field["type"] == "bool" and type(v) is not bool) or v is None:
                raise ValueError("当前 LARP 不支持此画质选项或取值「" + str(key) + "」。")
        values = {**self.values, **updates}
        if updates.get("ray_reconstruction") and values["upscaler"] != "dlss":
            raise ValueError("打开光线重建前，请先选择 DLSS 超分辨率。")
        if "upscaler" in updates and values["upscaler"] != "dlss" and values.get("ray_reconstruction"):
            updates["ray_reconstruction"] = False
        fg, gen = values["frame_generation"], values["frame_generator"]
        if fg != "off" and values["upscaler"] == "off":
            raise ValueError("启用帧生成需要同时启用超分辨率。")
        if gen in MODES and fg not in MODES[gen]:
            raise ValueError("FSR 和 DittoSR 帧生成仅支持 2×。")
        if initialize:
            # Move startup defaults to LARP's own files once. Do not recreate
            # F10 menu values that were removed when resetting to defaults.
            for key in self.fields:
                if key not in ENV and key not in MENU:
                    continue
                if key in self.actual:
                    if not self.amd and key in MENU and key in self.doc:
                        updates.setdefault(key, values[key])
                    continue
                if key in MENU and key != "console" and values[key] == self.fields[key]["default"]:
                    if self.amd or key not in self.doc:
                        continue
                if values[key] not in ("default", ""):
                    updates.setdefault(key, values[key])
        write_json = False
        for key, value in updates.items():
            field = self.fields[key]
            if key in self.switch_keys:
                self.doc[self.switch_keys[key]] = value
                write_json = True
                continue
            if not self.amd and key == "frame_rate":
                if value in HIGH_CAPS:
                    self.doc[key] = value
                    value = "default"
                    write_json = True
                elif key in self.doc:
                    self.doc.pop(key)
                    write_json = True
            elif not self.amd and key in MENU and key in self.doc:
                # F10 removes the entry at the default. Do not resurrect it
                # from a legacy graphics.json on the next launch.
                self.doc.pop(key)
                write_json = True
            elif not self.amd and key in CLUB:
                self.doc[key] = value
                write_json = True
            if key in MENU:
                text = ("1" if value else "0") if isinstance(value, bool) else value
                self.style.set("", MENU[key], text or None)
            elif key not in CLUB or self.amd:
                section = "layer" if key in LAYER else "untested" if field.get("experimental") else "picture"
                text = ("on" if value else "off") if isinstance(value, bool) else value
                # LARP accepts renamed keys and keys left in an older section.
                # Update all existing occurrences so no stale duplicate wins.
                hits = {(sect,k) for (sect,k) in self.ini.values() if ALIASES.get(k,k)==key}
                for target, name in hits or {(section,key)}:
                    self.ini.set(target, name, text or "default", exact_section=True)
        edits = []
        if write_json:
            edits.append((self.paths.settings_json, self.json_raw, _json_bytes(self.json_raw, self.doc)))
        if set(updates) != {"map_compat"}:
            for path, raw, ini in ((self.file, self.raw, self.ini), (self.menu, self.menu_raw, self.style)):
                if ini.lines or raw is not None:
                    edits.append((path, raw, ini.encode()))
        _commit(edits)
        return Picture(self.paths, self.amd).view()

    def environment(self, env):
        # Environment entries lock F10 controls. Keep them only for settings
        # which haven't been materialised in a native file yet.
        for key, variable in ENV.items():
            if variable in ("LARP_UPSCALER", "LARP_FRAME_GENERATION") and env.get("LARP_UPSCALER") == "off" and not self.values.get("upscaler"):
                continue
            if (key in self.actual and self.actual[key] == self.values[key]) or self.values.get(key) == "default" or (
                    key in MENU and key in self.fields and self.values[key] == self.fields[key]["default"]):
                env.pop(variable, None)
        if "language" not in self.actual:
            env["LARP_LANGUAGE"] = self.values["language"]
        if "perf_overlay" not in self.actual and self.values["perf_overlay"] != "0":
            env["LARP_PERF_OVERLAY"] = self.values["perf_overlay"]
        return env
