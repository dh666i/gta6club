"""Data-only .club plans. All settings are applied through the desktop's existing engine adapters."""
import base64
import hashlib
import json
from pathlib import Path

from . import component_sources, vise, xess_cuda
from .component_store import canonical, ordinary, safe_location
from .online_updates import sole_cnb
from .paths import atomic_bytes, read_json, track_config_edits, update_json
from .settings import rollback_config_edits, valid_budget
from .world_map import validate_route

FORMAT = "gta6club.plan/1"
INDEX = "club-picks.json"
PICKS_FORMAT = "gta6club.picks/1"
PICKS_LIMIT = 512 * 1024
LIMIT = 192 * 1024
SECTIONS = ("graphics", "keyboard", "mods", "route")
ENGINES = {"larp": ("nvidia", "amd"), "vodka": ("nvidia", "amd")}
import re
from . import story_packs
MODS = {*story_packs.DETAILS, *vise.IDS, "ghst", "button-icons", "florinida", "mandy-love", "vicetrack", "netease-radio",
        "fishsub", "menyoo", "worldsmith", "teneight", "dlss5", "xess-cuda", "leonida-undead"}
DEFAULTS = [
    dict(format=FORMAT, name="夜景漫游", engine="larp", variant="nvidia",
         graphics=dict(film_grain="off", lens_flares="on", vignette="off", fov_third_vehicle="100")),
    dict(format=FORMAT, name="都市巡警", engine="larp", variant="nvidia",
         mods={"florinida": True, "vicetrack": True}, graphics=dict(fov_third_on_foot="95")),
    dict(format=FORMAT, name="剧情优先", engine="larp", variant="nvidia",
         graphics=dict(skip_bink=False, frame_generation="off", reflex="off", frame_rate="60")),
    dict(format=FORMAT, name="轻量画质", engine="larp", variant="amd",
         graphics=dict(console="series-s", resolution="1920x1080", upscaler="fsr",
                       upscaler_mode="balanced", frame_rate="60", frame_generation="off")),
]


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable() and bool(value.strip())


def _graphics_fields(engine, variant):
    from . import amd_settings, settings, vodka
    if engine == "vodka":
        return vodka.fields(modern=True, amd=variant == "amd", expanded=True, stable09=True)
    from .larp_picture import fields
    base = amd_settings._FIELDS if variant == "amd" else settings._FIELDS
    result = dict(fields(variant == "amd", rc2=True, rc3=True))
    for f in base:
        if f["key"] == "frame_rate":
            result["frame_rate"] = dict(f, options=f["options"] + result["frame_rate"]["options"])
    return list(result.values())


def validate(plan):
    bad = ValueError("方案格式或内容无效，请选择 Club 导出的 .club 文件。")
    if (not isinstance(plan, dict) or plan.get("format") != FORMAT or not _text(plan.get("name"), 48)
            or not _text(plan.get("engine"), 15) or plan.get("variant") not in ENGINES.get(plan["engine"], ())
            or set(plan) - {"format", "name", "engine", "variant", "layout", "xess", "versions", *SECTIONS}
            or not any(k in plan for k in SECTIONS)):
        raise bad
    graphics = plan.get("graphics", {})
    if not isinstance(graphics, dict) or ("graphics" in plan and not graphics):
        raise bad
    fields = {f["key"]: f for f in _graphics_fields(plan["engine"], plan["variant"])}
    for key, value in graphics.items():
        field = fields.get(key)
        if plan["engine"] == "larp" and (valid_budget(key, value) or key == "perf_overlay" and type(value) is bool):
            continue
        if field is None or (field["type"] == "bool" and type(value) is not bool) or (
                field["type"] == "select" and value not in [o["value"] for o in field["options"]]):
            raise ValueError("方案中含有当前版本不支持的画质选项。")
    if ("layout" in plan) != ("keyboard" in plan):
        raise bad
    if "keyboard" in plan:
        keys = plan["keyboard"]
        if not _text(plan.get("layout"), 40) or not isinstance(keys, list) or not 0 < len(keys) <= 600:
            raise bad
        seen = set()
        for row in keys:
            if (not isinstance(row, dict) or set(row) != {"scene", "key", "value", "inherit"}
                    or not _text(row["scene"], 48) or not _text(row["key"], 100)
                    or not _text(row["value"], 256) or type(row["inherit"]) is not bool):
                raise bad
            key = row["scene"], row["key"]
            if key in seen:
                raise bad
            seen.add(key)
    mods = plan.get("mods", {})
    if not isinstance(mods, dict) or mods.keys() - MODS or any(type(v) is not bool for v in mods.values()):
        raise bad
    versions=plan.get("versions",{})
    if not isinstance(versions,dict) or any(k!="engine" and not mods.get(k) or
            not isinstance(v,str) or not re.fullmatch(r"[A-Za-z0-9_.+-]{1,48}",v) for k,v in versions.items()):
        raise bad
    enabled={k for k,v in mods.items() if v}
    if any(g<=enabled for g in story_packs.CONFLICTS):
        raise ValueError("分享的玩法含互斥扩展。")
    if mods.get(vise.PATROL) and mods.get("florinida"):
        raise ValueError("一个方案只能开启一个巡警扩展。")
    if "xess" in plan:
        data = plan["xess"]
        if (not mods.get("xess-cuda") or not isinstance(data, dict) or set(data) != {"profile", "multiplier"}
                or data["profile"] not in xess_cuda.PROFILES or data["multiplier"] not in xess_cuda.MULTIPLIERS):
            raise bad
    if "route" in plan and not validate_route(plan["route"]):
        raise bad
    if len(canonical(plan)) > LIMIT:
        raise bad
    return plan


def _parse(raw):
    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError("方案中存在重复字段。")
        return dict(items)

    if len(raw) > LIMIT:
        raise ValueError("方案文件超过 192 KB。")
    try:
        return validate(json.loads(raw, object_pairs_hook=unique))
    except (RecursionError, TypeError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("无法读取这个 .club 文件。") from exc


def read_plan(path):
    path = Path(path)
    if not ordinary(path) or path.suffix.lower() != ".club" or path.stat().st_size > LIMIT:
        raise ValueError("请选择 192 KB 以内的 .club 文件。")
    with path.open("rb") as stream:
        return _parse(stream.read(LIMIT + 1))


def verified_picks(data):
    from nacl.signing import VerifyKey
    from nacl.exceptions import BadSignatureError
    try:
        body = data["signed"]
        key = VerifyKey(bytes.fromhex(component_sources.PUBLIC_KEY))
        key.verify(canonical(body), base64.b64decode(data["signature"], validate=True))
        rows = body["plans"]
        if body["format"] != PICKS_FORMAT or not isinstance(rows, list) or not 1 <= len(rows) <= 32:
            raise ValueError
        if len({plan_id(validate(p)) for p in rows}) != len(rows):
            raise ValueError
        return list(rows)
    except (KeyError, TypeError, ValueError, RecursionError, BadSignatureError) as exc:
        raise ValueError("精选清单校验失败。") from exc


def plan_id(plan):
    return hashlib.sha256(canonical(plan)).hexdigest()[:24]


def _keys(view):
    rows = {}
    for group in [*view["scenes"], {"id": "mouse", "bindings": view.get("mouse", [])}]:
        for item in group["bindings"]:
            scene = item.get("bindingScene", group["id"])
            if item.get("readonly") or item.get("disabled"):
                continue
            rows[scene, item["key"]] = dict(scene=scene, key=item["key"], value=str(item["value"] or "none"),
                                            inherit=bool(item.get("inherited")))
    return rows


def _mods(app, local=False):
    view = app.mods_view(catalog=False) if local else app.mods_view()
    items = [*view["items"], view.get("tenEight")]
    return {m["id"]: m for m in items if m and m.get("available") is not False
            and (m["id"] in MODS or local and m["id"].startswith("local-"))}


def _sections(wanted, available):
    if not isinstance(wanted, list) or not wanted or not all(k in SECTIONS and k in available for k in wanted):
        raise ValueError("请至少选择一项方案内容。")
    return set(wanted)


class Plans:
    def __init__(self, app):
        self.app = app
        self.root = app.paths.local / "plans"
        self.picks = self.root / INDEX
        self.active = self.root / "active.json"

    def _saved(self):
        rows = []
        for path in self.root.glob("*.club"):
            try:
                if ordinary(path) and path.stat().st_size <= LIMIT:
                    plan = _parse(path.read_bytes())
                    if plan_id(plan) == path.stem:
                        rows.append((path.stat().st_mtime_ns, plan))
            except (ValueError, OSError):
                continue
        return [row for _, row in sorted(rows, key=lambda item: item[0], reverse=True)]

    def _featured(self):
        try:
            if ordinary(self.picks) and self.picks.stat().st_size <= PICKS_LIMIT:
                return verified_picks(read_json(self.picks, {}))
        except (ValueError, OSError):
            pass
        return list(DEFAULTS)

    def _find(self, ident):
        for plan in self._saved() + self._featured():
            if plan_id(plan) == ident:
                return plan
        raise ValueError("找不到该方案，请刷新。")

    def refresh(self):
        channel = sole_cnb(self.app.paths.bundle)
        if not channel:
            raise ValueError("暂时无法获取精选内容。")
        address = component_sources.publisher_location(channel, INDEX)
        try:
            with channel.open(address, "application/json", timeout=10) as response:
                raw = response.read(PICKS_LIMIT + 1)
            if len(raw) > PICKS_LIMIT:
                raise ValueError("清单过大。")
            verified_picks(json.loads(raw))
        except (OSError, ValueError, RecursionError) as exc:
            raise ValueError("暂时无法更新，仍可使用本地精选。") from exc
        atomic_bytes(self.picks, raw)
        return self.list()

    @staticmethod
    def summary(plan):
        return dict(id=plan_id(plan), name=plan["name"], engine=plan["engine"], variant=plan["variant"],
                    parts=[k for k in SECTIONS if k in plan],
                    enabled=[k for k, v in plan.get("mods", {}).items() if v],
                    disabled=[k for k, v in plan.get("mods", {}).items() if not v],
                    settings=plan.get("graphics", {}), keys=len(plan.get("keyboard", [])),
                    versions=plan.get("versions",{}), route=len(plan.get("route", [])), xess=plan.get("xess"))

    def list(self):
        engine, variant = self.app._scope()
        picks = self._featured()
        picks.sort(key=lambda p: (p["engine"], p["variant"]) != (engine, variant))
        return dict(saved=[self.summary(p) for p in self._saved()], featured=[self.summary(p) for p in picks],
                    active=read_json(self.active, {}), engine=engine, variant=variant,
                    points=len(self.app.world_map.route()))

    def save(self, args):
        self.app._scope(args.get("engine"))
        sections = _sections(args.get("parts"), SECTIONS)
        return self.store(validate(self.capture(args.get("name"), sections)))

    def capture(self, name, sections, *, local=False):
        engine, variant = self.app._scope()
        plan = dict(format=FORMAT, engine=engine, variant=variant, name=name)
        if "graphics" in sections:
            view = self.app.picture_view()
            # Recovery choices belong to this machine, not the recipient of a shared plan.
            plan["graphics"] = {f["key"]: view["values"][f["key"]] for f in view["fields"]
                                if local or f["key"] != "map_compat"}
        if "keyboard" in sections:
            view = self.app._keyboard_settings_for(engine, variant).keyboard()
            plan.update(layout=view["stickLayout"], keyboard=list(_keys(view).values()))
        if "mods" in sections:
            mods = _mods(self.app, local)
            plan["mods"] = {k: bool(v.get("enabled")) for k, v in mods.items()}
            if not local:
                versions={k:m.get("version") for k,m in mods.items() if m.get("enabled")}
                versions["engine"]=self.app.runtime._engine(engine).get("version")
                plan["versions"]={k:v for k,v in versions.items() if isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_.+-]{1,48}",v)}
            if local:
                from .player_tools import save_context
                save_context(self.app.paths, engine, [v.get("name",k) for k,v in mods.items() if v.get("enabled")])
            if plan["mods"].get("xess-cuda"):
                plan["xess"] = {k: mods["xess-cuda"][k] for k in ("profile", "multiplier")}
        if "route" in sections:
            plan["route"] = self.app.world_map.route()
            if not plan["route"]:
                raise ValueError("请先在互动地图中添加路线地点。")
        return plan

    def store(self, plan):
        path = safe_location(self.root / (plan_id(plan) + ".club"))
        atomic_bytes(path, canonical(plan))
        return self.summary(plan)

    def import_file(self, path):
        return self.store(read_plan(path))

    def export(self, ident, path):
        return self._write_export(self._find(ident), path)

    def export_graphics(self, args):
        engine, variant = self.app._scope(args.get("engine"))
        if variant != args.get("variant"):
            raise ValueError("显卡版本已切换，请刷新画质页面。")
        plan = self.capture(args["name"], ("graphics",))
        # Include the visible edits without committing them to this player's settings.
        plan["graphics"].update(args.get("changes", {}))
        plan["graphics"].pop("map_compat", None)
        return self._write_export(validate(plan), args["path"])

    def _write_export(self, plan, path):
        path = Path(path)
        if path.suffix.lower() != ".club" or self.root.resolve() in path.resolve().parents:
            raise ValueError("请选择方案库以外的位置，保存为 .club 文件。")
        atomic_bytes(path, canonical(plan))
        return path.name

    def remove(self, ident):
        plan = self._find(ident)
        path = safe_location(self.root / (plan_id(plan) + ".club"))
        path.unlink()
        if read_json(self.active, {}).get("id") == ident:
            self.active.unlink(missing_ok=True)
        return self.list()

    def _changes(self, plan, sections, *, local=False):
        app = self.app
        changes = {"graphics": {}, "keyboard": [], "mods": {}}
        if "graphics" in sections:
            view = app.picture_view()
            current = view["values"]
            proposed = dict(plan["graphics"])
            if plan["engine"] == "vodka":
                options = {f["key"]: {opt["value"] for opt in f.get("options", [])} for f in view["fields"]}
                if any(k not in options or options[k] and v not in options[k] for k, v in proposed.items()):
                    raise ValueError("这份画质配置需要新版 VODKA，请先更新内核。")
            if plan["engine"] == "larp":
                if "vram_reserve" not in current and proposed.pop("vram_reserve", False):
                    raise ValueError("使用显存预留需要 LARP 1.4-rc.3 或更新版本。")
                for name in ("ray_reconstruction", "native_16bit"):
                    if name not in current and name in proposed:
                        if proposed.pop(name):
                            raise ValueError("这份配置需要 LARP 1.4-rc.2 或更新版本。")
                if proposed.get("ray_reconstruction") and proposed.get("upscaler", current.get("upscaler")) != "dlss":
                    proposed["ray_reconstruction"] = False
            if not local:
                proposed.pop("map_compat", None)
            if view.get("native14"):
                if isinstance(proposed.get("perf_overlay"), bool):
                    proposed["perf_overlay"] = "1" if proposed["perf_overlay"] else "0"
                if view.get("variant") == "amd" and proposed.get("frame_rate") in ("120", "240"):
                    proposed["frame_rate"] = "60"
            elif plan["engine"] == "larp":
                if "perf_overlay" in proposed and proposed["perf_overlay"] in ("0", "1", "mini"):
                    proposed["perf_overlay"] = proposed["perf_overlay"] != "0"
                proposed = {k: v for k, v in proposed.items() if k in current or v != "default"}
                if proposed.keys() - current.keys():
                    raise ValueError("这份方案使用了新版画质设置，请先更新 LARP 至 1.4。")
            changes["graphics"] = {k: v for k, v in proposed.items() if v != current.get(k)}
        if "keyboard" in sections:
            view = app._keyboard_settings_for(*app._scope()).keyboard()
            if view["stickLayout"] != plan["layout"]:
                raise ValueError("键鼠布局不同，可取消勾选键鼠映射后应用其余设置。")
            existing = _keys(view)
            for row in plan["keyboard"]:
                known = existing.get((row["scene"], row["key"]))
                if not known:
                    raise ValueError("本机内核缺少键位 " + row["key"] + "，请取消键鼠项或更新内核。")
                if row != known and not (row["inherit"] and known["inherit"]):
                    changes["keyboard"].append(row)
        if "mods" in sections:
            items = _mods(app, local)
            if not local:
                for k,v in plan.get("versions",{}).items():
                    present=app.runtime._engine(plan["engine"]).get("version") if k=="engine" else items.get(k,{}).get("version")
                    if v!=present:
                        raise ValueError("版本与分享者不同，请先核对 "+("内核" if k=="engine" else items.get(k,{}).get("name",k))+" "+v+"，或取消扩展项。")
            planned=dict(plan["mods"])
            if planned.get("web-powers"):planned["web-shooters"]=True
            for ident, on in planned.items():
                item = items.get(ident, {})
                if on == bool(item.get("enabled")):
                    continue
                if on and not local and ident in story_packs.DETAILS and item and not item.get("installed"):
                    story_packs.download(app.paths,ident)
                    item["installed"]=True
                if not item or item.get("canToggle") is False or (on and not any(
                        item.get(k) for k in ("installed", "bundled", "ready"))):
                    raise ValueError(f"请在「游戏扩展」先准备 {ident}，或取消扩展项。")
                changes["mods"][ident] = on
            if plan.get("xess"):
                changes["oldXess"] = {k: items["xess-cuda"][k] for k in ("profile", "multiplier")}
        return changes

    def apply(self, args):
        plan = self._find(args.get("id"))
        sections = _sections(args.get("parts"), plan)
        app, paths = self.app, self.app.paths
        old = app._scope(args.get("engine"))
        if app.runtime.info()["running"] or app.update_prompt_blocker():
            raise ValueError("请等待游戏、下载或编译结束后再应用方案。")
        target = (plan["engine"], plan["variant"]) if sections != {"route"} else old
        if target[1] != paths.selected_larp_variant:
            raise ValueError("此方案的显卡版本与本机不匹配，可单独导入地图路线。")
        edits, toggled = [], []
        try:
            if old != target:
                with track_config_edits(edits):
                    app.runtime.select_engine(target[0])
            app._scope(target[0])
            changes = self._changes(plan, sections)
            with track_config_edits(edits):
                if changes["graphics"]:
                    app.save_picture(changes["graphics"], expected_engine=target[0])
                if changes["keyboard"]:
                    app.save_keyboard(changes["keyboard"], *target, plan["layout"])
            for ident, enabled in sorted(changes["mods"].items(), key=lambda item: (item[1],item[0]==("web-powers" if item[1] else "web-shooters"))):
                app.set_mod(ident, enabled, target[0], refresh=False)
                toggled.append((ident, enabled))
            with track_config_edits(edits):
                if "route" in sections:
                    app.world_map.set_route(plan["route"])
                if sections != {"route"}:
                    update_json(self.active, dict(id=plan_id(plan), name=plan["name"], engine=target[0]))
            if "oldXess" in changes and ("xess-cuda" in changes["mods"] or plan["xess"] != changes["oldXess"]):
                data = plan["xess"]
                app.runtime.edit_visual_mod("xess-cuda", True, multiplier=data["multiplier"], profile=data["profile"])
        except Exception as failure:
            errors = []
            for ident, enabled in reversed(toggled):
                try:
                    app.set_mod(ident, not enabled, target[0], refresh=False)
                except Exception:
                    errors.append(ident)
            # Undo the exact bytes written by the adapters, even if the previous engine is unavailable.
            errors.extend(rollback_config_edits(edits))
            if errors:
                raise ValueError("应用中断，请核对 " + "、".join(errors)) from failure
            raise
        return self.summary(plan)
