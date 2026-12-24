"""On-demand Chinese map data, local player telemetry and collectible progress."""
import ctypes
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.client import HTTPException
import json
import math
import mmap
from pathlib import Path
import re
import struct
import threading
from urllib.request import Request, urlopen

from . import mod_scope
from .component_store import ordinary, safe_location
from .paths import atomic_bytes, read_json, update_json


_SITES = ("https://gta6map.top/", "https://clown262.github.io/gta6-map-cn/")
_NETWORK = ThreadPoolExecutor(max_workers=8, thread_name_prefix="map")
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
_KINDS = {
    "flamingo": "cocaine-flamingo", "meteorite": "meteorite", "magazine": "magazine",
    "watch": "luxury-watch", "mural": "mural", "streetart": "ahol-street-art",
    "bookswap": "book-swap", "loot": "yellow-loot-box", "vehicle": "standout-vehicle",
    "easteregg": "easter-egg", "stunt": "stunt-jump", "safe": "safe", "bridge": "under-the-bridge",
    "basejump": "base-jump", "card": "cards", "waink": "waink",
}


def _asset(site, name, variable):
    url = site + "assets/data/" + name + "_cn.js"
    with urlopen(Request(url, headers={"User-Agent": "GTA6Club-Map"}), timeout=10) as response:
        if not response.geturl().startswith(_SITES):
            raise ValueError("地图服务器地址无效。")
        raw = response.read(5_000_001)
    # The feed wraps a JSON value in a JS assignment. Never execute the script.
    left, _, right = raw.decode("utf-8-sig").partition("=")
    if len(raw) > 5_000_000 or left.strip() != "window.G6_" + variable:
        raise ValueError("地图数据格式已变更。")
    return json.loads(right.strip().removesuffix(";"))


def _text(value, length):
    if not isinstance(value, str) or not value or len(value) > length:
        raise ValueError("地点资料不完整。")
    return value


def _catalog(schema, markers):
    counties = {c["id"]: _text(c["name"], 50) for c in schema["counties"]}
    types = {c["id"]: (_text(c["name"], 70), _text(c["group"], 60)) for c in schema["categories"]}
    if not isinstance(markers, list) or not 1 <= len(markers) <= 25000:
        raise ValueError("地点目录无效。")
    rows = []
    ids = set()
    for m in markers:
        ident, category = m["id"], m["c"]
        x, y = float(m["x"]), float(m["y"])
        if (not _ID.fullmatch(ident) or ident in ids or not _ID.fullmatch(category)
                or not (-16384 < x < 16384 and -16384 < y < 16384)):
            raise ValueError("地点编号或坐标无效。")
        ids.add(ident)
        label, group = types[category]
        rows.append(dict(id=ident, name=_text(m["n"], 150), x=x, y=y, category=category,
                         label=label, group=group, area=counties[m["co"]], extra=bool(m.get("ult")),
                         note=_text(m["d"], 1500) if m.get("d") else "",
                         alias=_text(m["ne"], 200) if m.get("ne") else ""))
    return rows


def _download():
    # Race complete, validated pairs. A context-managed pool here would join the slow requests.
    parts = {site: {} for site in _SITES}
    jobs = {_NETWORK.submit(_asset, site, name, name.upper()): (site, name)
            for site in _SITES for name in ("schema", "markers")}
    try:
        for job in as_completed(jobs):
            site, name = jobs[job]
            if site not in parts:
                continue
            try:
                parts[site][name] = job.result()
                if len(parts[site]) == 2:
                    return _catalog(**parts[site])
            except (HTTPException, OSError, TypeError, ValueError, KeyError, RecursionError, OverflowError):
                del parts[site]
                if not parts:
                    break
    finally:
        for job in jobs:
            job.cancel()
    raise ValueError("暂时连不上两个中文地图源，请检查网络后重试。")


def position(paths):
    # MapFeed.h publishes only a heartbeat, sequence, x/y and sample time.
    try:
        session = read_json(paths.local / "runtime-session.json", {})
        pid = session.get("pid")
        if (not session.get("mapFeed") or session.get("status") != "running" or session.get("kind") != "game"
                or session.get("multiplayer") or session.get("safe") or type(pid) is not int or pid <= 0):
            return None
        with mmap.mmap(-1, 20, tagname=fr"Local\GTA6Club.Map.v1.{pid}") as channel:
            now = ctypes.windll.kernel32.GetTickCount() & 0xffffffff
            struct.pack_into("<I", channel, 0, now)
            sequence, x, y, stamp = struct.unpack_from("<IffI", channel, 4)
            if sequence & 1 or not stamp or struct.unpack_from("<I", channel, 4)[0] != sequence:
                return None
            if ((now - stamp) & 0xffffffff) <= 1600 and -16384 < x < 16384 and -16384 < y < 16384:
                return [round(x, 2), round(y, 2)]
    except (OSError, ValueError, AttributeError, TypeError, OverflowError):
        pass
    return None


def _matches(rows, locations):
    # Open GTA 6 Map uses a 1024-unit square with a top-left origin. Reject
    # ambiguous neighbours in either direction instead of guessing from names.
    cells = {}
    for row in rows:
        category = row["category"]
        if category.startswith("card-"):
            category = "cards"
        elif category.startswith("waink-"):
            category = "waink"
        key = (category, math.floor(row["x"] / 12), math.floor(row["y"] / 12))
        cells.setdefault(key, []).append(row)
    pairs = {}
    for point in locations:
        category = _KINDS.get(point["kind"])
        if not category:
            continue
        x, y = float(point["x"]) * 32 - 16384, 16384 - float(point["y"]) * 32
        cx, cy = math.floor(x / 12), math.floor(y / 12)
        near = [r["id"] for i in range(cx-1, cx+2) for j in range(cy-1, cy+2)
                for r in cells.get((category, i, j), ()) if math.hypot(r["x"]-x, r["y"]-y) <= 12]
        if len(near) == 1:
            pairs.setdefault(near[0], []).append(point["id"])
    return {ids[0]: target for target, ids in pairs.items() if len(ids) == 1}


def _source(path, limit):
    if not ordinary(safe_location(path)) or path.stat().st_size > limit:
        raise ValueError("请先用 GTAVIMap Native 打开一次地图，再选择它旁边的 progress.json。")
    with path.open("rb") as stream:
        return json.loads(stream.read(limit + 1))


def phone(ident=None):
    from qrcodegen import QrCode
    if ident and not _ID.fullmatch(ident):
        raise ValueError("地点编号无效。")
    url = _SITES[0] + ("?focus=" + ident if ident else "")
    code = QrCode.encode_text(url, QrCode.Ecc.MEDIUM)
    size = code.get_size()
    return {"url": url, "rows": ["".join("1" if code.get_module(x, y) else "0" for x in range(size))
                                  for y in range(size)]}


def validate_route(points):
    if (not isinstance(points, list) or len(points) > 80
            or not all(isinstance(p, str) and _ID.fullmatch(p) for p in points)
            or len(set(points)) != len(points)):
        raise ValueError("一条路线最多可包含 80 个不同地点。")
    return points


class WorldMap:
    def __init__(self, paths):
        self.paths = paths
        self.folder = paths.local / "interactive-map"
        self._catalog_lock = threading.Lock()
        self._lock = threading.RLock()
        self._rows = None
        self._gps_lock = threading.Lock()
        self._index_stamp = self._progress_stamp = None
        self._found = set()

    @property
    def route_file(self):
        return self.folder / "route.json"

    def route(self):
        return validate_route(read_json(self.route_file, []))

    def set_route(self, points, previous=None):
        with self._lock:
            if previous is not None and self.route() != previous:
                raise ValueError("路线已在另一窗口更改，请刷新后重试。")
            validate_route(points)
            if self._rows and not set(points).issubset({p["id"] for p in self._rows}):
                raise ValueError("路线包含未知地点，请更新地图目录。")
            atomic_bytes(safe_location(self.route_file), json.dumps(points).encode())
            return points

    def navigate(self,ident):
        if not self._gps_lock.acquire(False):
            raise ValueError("正在等待上次导航确认。")
        try:
            return self._navigate(ident)
        finally:
            self._gps_lock.release()

    def _navigate(self,ident):
        from . import story_packs as vise
        paths=self.paths
        session=read_json(paths.local/"runtime-session.json",{})
        if not isinstance(ident,str) or not self._rows:
            raise ValueError("请先在地图选择地点。")
        point=next((p for p in self._rows if p["id"]==ident),None)
        if not point or not all(-16384<float(point[c])<16384 for c in "xy"):
            raise ValueError("地点坐标不可用。")
        if "club-gps" not in vise.selected(paths):
            raise ValueError("请先在扩展中开启「地图导航」，然后进入单机游戏。")
        if (session.get("status")!="running" or session.get("kind")!="game" or session.get("multiplayer")
                or (session.get("engine"),session.get("variant"))!=mod_scope.current(paths)
                or session.get("safe") or mod_scope.current(paths) not in mod_scope.SUPPORTED):
            raise ValueError("请在当前内核的单机自由探索模式使用游戏导航。")
        from secrets import token_hex
        code=token_hex(6)
        # Only finite coordinates from the local catalog enter this fixed, one-shot Luau file.
        script="""local sent = false
vise.on_tick(function()
    if sent then return end
    sent = true
    if not vise.native.available() or vise.story.is_mission_active() ~= false then
        vise.log("ClubGPS %s busy")
        return
    end
    local ok = pcall(vise.native.call, "HUD::_SET_NEW_WAYPOINT_AT_COORD", "f32,f32,f32,i32->", %.5f, %.5f, 0, 0)
    vise.log("ClubGPS %s " .. (ok and "ok" or "failed"))
end)
"""%(code,point["x"],point["y"],code)
        directory=safe_location(mod_scope.home(paths)/"bin")
        file=safe_location(directory/"scripts/club_gps.luau")
        if not file.is_file() or not file.read_bytes().startswith(b"-- ClubGPS v1"):
            raise ValueError("地图导航文件已变化，请关闭后重新开启扩展。")
        from time import sleep
        from . import component_store
        log=component_store.safe_location(directory/"vise.log")
        original=b"-- ClubGPS v1\n"
        raw=original+script.encode()
        if file.read_bytes()!=original:
            raise ValueError("上次导航请求尚未结束。")
        try:
            atomic_bytes(file,raw)
            for _ in range(20):
                sleep(.12)
                if not log.is_file():continue
                with log.open("rb") as stream:
                    stream.seek(max(0,log.stat().st_size-16384))
                    reply=stream.read().decode("utf-8","ignore")
                marker="ClubGPS "+code+" "
                if marker+"busy" in reply:raise ValueError("任务进行中，已保留任务路线。")
                if marker+"ok" in reply:return {"message":"导航请求已送至游戏。"}
                if marker+"failed" in reply:break
            raise ValueError("没有收到游戏确认，仍可在地图中手动查看位置。")
        finally:
            if file.is_file() and file.read_bytes()==raw:atomic_bytes(file,original)

    def catalog(self, refresh=False):
        with self._catalog_lock:
            cache = safe_location(self.folder / "places-v1.json")
            if self._rows is None and not refresh:
                try:
                    saved = read_json(cache, [])
                    if saved and all(isinstance(r, dict) and _ID.fullmatch(r["id"]) and r["name"]
                                     and math.isfinite(r["x"]) and math.isfinite(r["y"]) for r in saved):
                        self._rows = saved
                except (ValueError, KeyError, OSError, TypeError):
                    pass
            if self._rows is None or refresh:
                rows = _download()
                atomic_bytes(cache, json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode())
                with self._lock:
                    self._rows = rows
                    self._index_stamp = None
            return {"places": self._rows, "state": self.status()}

    def _sync(self, path):
        if path.name.lower() != "progress.json" or not self._rows:
            raise ValueError("请在加载地图后选择 GTAVIMap 的 progress.json。")
        dataset = safe_location(path.parent / "cache/data/open_gta6/data/locations.json")
        if not ordinary(dataset):
            dataset = safe_location(path.parent / "cache/open_gta6/data/locations.json")
        index_stamp = (dataset, dataset.stat().st_mtime_ns, dataset.stat().st_size)
        if self._index_stamp != index_stamp:
            self._index = _matches(self._rows, _source(dataset, 12_000_000))
            self._index_stamp = index_stamp
            self._progress_stamp = None
        stamp = (path, path.stat().st_mtime_ns, path.stat().st_size)
        if self._progress_stamp != stamp:
            collected = _source(path, 2_000_000)["collected"]
            if not isinstance(collected, list) or not all(isinstance(k, str) for k in collected):
                raise ValueError("无法识别这个收集记录。")
            self._found = {self._index[key] for key in collected if key in self._index}
            self._progress_stamp = stamp

    def status(self, *, link=None, mark=None, value=None):
        with self._lock:
            prefs = safe_location(self.folder / "progress.json")
            state = read_json(prefs, {})
            changes = {}
            if mark is not None:
                if type(value) is not bool or not self._rows or not any(row["id"] == mark for row in self._rows):
                    raise ValueError("请重新选择地点。")
                overrides = state.get("manual", {})
                overrides[mark] = value
                changes["manual"] = overrides
            path = state.get("source") if link is None else link
            warning = ""
            if path:
                try:
                    self._sync(safe_location(Path(path)))
                    changes["synced"] = sorted(self._found)
                except (KeyError, ValueError, OSError, TypeError, OverflowError, RecursionError):
                    if link is not None:
                        raise ValueError("请选 GTAVIMap 旁边的 progress.json，并保留它的 cache 地图目录。") from None
                    warning = "暂时读不到 GTAVIMap，已保留上次进度。"
            if link is not None:
                changes["source"] = path
                if not path:
                    changes["synced"] = []
            if changes:
                state = update_json(prefs, changes)
            manual = state.get("manual", {})
            synced = set(state.get("synced", []))
            done = (synced - manual.keys()) | {k for k, checked in manual.items() if checked}
            return dict(done=sorted(done), linked=bool(path), synced=len(synced), warning=warning, route=self.route())
