"""Frames measured in local play sessions and user-saved comparisons."""
import hashlib
import json
import math
import re
from collections import deque
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from .library import _ANSI, frame_rates
from .paths import atomic_bytes, read_json

_WINDOWS = (30, 60, 300, 0)
_NUMBER = r"(\d+(?:\.\d+)?)"
_GAME = re.compile(r"\b(?:larp|darner|victory|kelvaroq)_gpu::host:\s*" + _NUMBER + r" fps,\s*" + _NUMBER + r" ms/frame", re.I)
_INTERVAL = re.compile(r"times between presents over (\d+) frames:.*?\b95th percentile " + _NUMBER, re.I)
_CPU = re.compile(_NUMBER + r"(?: ms)? preparing:", re.I)
_GPU = re.compile(_NUMBER + r"(?: ms)? on the GPU", re.I)
_BUSY = re.compile(r"the card about " + _NUMBER + "% busy", re.I)
_BUDGET = re.compile(r"the card's own in use (\d{1,9}) MB of a budget of (\d{1,9}) MB", re.I)
_TIME = re.compile(r"^\s*(\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d))")
_FRAMEGEN = re.compile(r"^dlss[ \t]+frame generation by ([\w-]{1,24}) at the start,[^\r\n(]{0,120}"
                       r"\(([2-6])x(?:; asked ([2-6])x)?\)", re.I | re.M)
_RESOLUTION = re.compile(r"\b(?:LARP_RESOLUTION|resolution)[ =]+(\d{3,5}x\d{3,5})\b", re.I)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        return None
    try:
        return value if math.isfinite(value) and value >= 0 else None
    except OverflowError:
        return None


def _match_number(regex, line):
    m = regex.search(line)
    return _number(float(m[1])) if m else None


def _stamp(value):
    try:
        return datetime.fromtimestamp(value, timezone.utc).isoformat(timespec="seconds") if value is not None else None
    except (TypeError, OSError, ValueError, OverflowError):
        return None


def _time(line):
    m = _TIME.match(line)
    if m:
        try:
            return datetime.fromisoformat(m[1].replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError):
            pass
    return None


def _clean(line):
    return _ANSI.sub("", line).strip()


def _identity(item):
    packed = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(packed).hexdigest()[:24]


def _record(values):
    return {**values, "id": _identity(values)}


def dlss_adjustment(text):
    """Only report a change that the engine explicitly made on startup."""
    match = _FRAMEGEN.search(text, 0, 128 * 1024)
    if match and match[1].lower() == "dlss" and match[3] and match[3] != match[2]:
        return {"requested": int(match[3]), "applied": int(match[2])}


def _header(lines):
    console = resolution = framegen = None
    for line in lines:
        if line.startswith("console "):
            match = re.search(r"\bSeries [SX]\b", line, re.I)
            if match:
                console = match[0]
        if line.startswith("settings ") and "menu:" not in line:
            match = _RESOLUTION.search(line)
            if match:
                resolution = match[1]
        if line.startswith("dlss "):
            match = _FRAMEGEN.search(line)
            if match:
                framegen = f"{match[1]} {match[2]}×"
                if match[3] and match[3] != match[2]:
                    framegen += f"（设置 {match[3]}×）"
    return " · ".join(v for v in (console, resolution, framegen) if v)


def _reverse_lines(stream, end, encoding):
    # Assemble complete lines before decoding. A large verbose log only needs the
    # suffix containing the requested interval for the interactive monitor.
    seek = end
    carry = b""
    utf16 = encoding.startswith("utf-16")
    sep = "\n".encode(encoding)
    while seek:
        start = max(0, seek - 256 * 1024)
        if utf16:
            start -= start % 2
        stream.seek(start)
        block = stream.read(seek - start) + carry
        if utf16:
            # A raw byte split can find a false LF across two UTF-16 code units.
            match = [m.start() for m in re.finditer(re.escape(sep), block) if m.start() % 2 == 0]
            last = len(block)
            for at in reversed(match):
                yield block[at + 2:last]
                last = at
            carry = block[:last]
        else:
            first, *rest = block.split(b"\n")
            yield from reversed(rest)
            carry = first
        seek = start
    if carry:
        yield carry


@lru_cache(maxsize=24)
def _log_rows(path, size, modified_ns, inode, seconds):
    """Return reports in chronological order and keep counters paired with their source report."""
    with path.open("rb") as stream:
        start = stream.read(128 * 1024)
        encoding = "utf-16-le" if start.startswith(b"\xff\xfe") else "utf-16-be" if start.startswith(b"\xfe\xff") else "utf-8"
        profile = _header(_clean(l).lstrip("\ufeff") for l in start.decode(encoding, "replace").splitlines())
        tokens = [s.encode(encoding) for s in ("phase=", "game_state=", " fps,", "times between presents over ",
                                               "successful swap-chain presents/sec", "frame generation shown:",
                                               "of a budget of ")]
        events = deque()
        last = None
        for raw in _reverse_lines(stream, size, encoding):
            if not any(token in raw for token in tokens):
                continue
            line = _clean(raw.decode(encoding, "replace")).lstrip("\ufeff")
            events.appendleft(line)
            if not seconds or not _GAME.search(line):
                continue
            now = _time(line)
            if now is not None:
                if last is None:
                    last = now
                elif now < last - seconds:
                    break

    points = []
    interval = None
    phase = None
    for line in events:
        match = re.search(r"\b(?:phase|game_state)=(menu|loading|paused|play|playing|gameplay)\b", line, re.I)
        if match:
            phase = match[1].lower()
        now = _time(line)
        timing = _INTERVAL.search(line)
        if timing:
            interval = int(timing[1]), _number(float(timing[2])), now
            continue
        game = _GAME.search(line)
        if game:
            fps, ms = _number(float(game[1])), _number(float(game[2]))
            if fps is None or ms is None:
                interval = None
                continue
            count = p95 = None
            if interval and (now is None or interval[2] is None or 0 <= now - interval[2] <= 2):
                count, p95 = interval[:2]
            interval = None
            # The title meter reports an interval count with each headline on LARP.
            # Older Darner logs often have no count. Time between adjacent reports
            # is then usable when it is close enough to the meter's 5 s cadence.
            previous = points[-1]["time"] if points else None
            duration = count / fps if count and fps else None
            if duration is None and previous is not None and now is not None and 0 < now - previous <= 12:
                duration = now - previous
            busy = _match_number(_BUSY, line)
            points.append({"time": now, "phase": phase, "duration": duration, "frames": count, "gameFps": fps, "frameMs": ms,
                           "cpuMs": _match_number(_CPU, line), "gpuMs": _match_number(_GPU, line),
                           "gpuBusy": busy if busy is not None and busy <= 100 else None,
                           "p95": p95, "presentFps": None, "generatedFps": None})
            continue
        if not points:
            continue
        point = points[-1]
        # RC2 emits an independent five-second display sample, often 2-3 s
        # after the host sample. Keep the shorter window for inline counters.
        window = 5 if "frame generation shown:" in line else 2
        if now is not None and point["time"] is not None and not 0 <= now - point["time"] <= window:
            continue
        physical = frame_rates(line)
        if physical:
            point["presentFps"], point["generatedFps"] = map(_number, physical)
        for used, budget in budget_samples(line):
            point.update(usedMiB=used, budgetMiB=budget)
    if seconds and points:
        end = points[-1]["time"]
        if end is not None:
            cut = end - seconds
            points = [p for p in points if p["time"] is not None and cut < p["time"] <= end]
            # The first interval can straddle the selected time boundary; retain
            # its rate and weight only the portion actually in the selection.
            for p in points:
                duration = p["duration"]
                if duration and duration > p["time"] - cut:
                    fraction = (p["time"] - cut) / duration
                    p["duration"] *= fraction
                    if p["frames"]:
                        p["frames"] *= fraction
        else:
            points = points[-1:]
    return points, profile


def _mean(points, field, weight=None):
    total = samples = 0.0
    for p in points:
        n = p.get(field)
        if n is None:
            continue
        w = (p.get(weight) if weight else 1.0)
        if w is None or w <= 0:
            continue
        total += w * n
        samples += w
    return round(total / samples, 2) if samples else None


def memory_pressure(measured):
    if not measured:
        return {}
    measured = [(used, budget) for used, budget in measured
                if isinstance(used, int) and isinstance(budget, int) and used >= 0 and budget > 0]
    if not measured:
        return {}
    # Use the budget from the same sample as the usage. Windows can change
    # a process's budget while the game is running.
    used, budget = max(measured, key=lambda pair: pair[0] / pair[1])
    peak_used, peak_budget = max(measured, key=lambda pair: pair[0])
    return dict(usedMiB=used, budgetMiB=budget, peakMiB=peak_used,
                peakBudgetMiB=peak_budget, peakRatio=round(used / budget, 4),
                overBudgetCount=sum(used > budget for used, budget in measured))


def budget_samples(text):
    return [(int(m[1]), int(m[2])) for m in _BUDGET.finditer(text) if int(m[2]) > 0]


def _metrics(points):
    # Title FPS and GPU busy are time-weighted. CPU/GPU milliseconds and frame
    # time are per frame. Presented/generated counters have their own windows.
    rows = []
    for p in points:
        frames = p["frames"]
        if not frames and p["duration"] is not None:
            frames = p["gameFps"] * p["duration"]
        rows.append(dict(p, weightFrames=frames))
    result = {}
    for key, weight in (("gameFps", "duration"), ("gpuBusy", "duration"), ("frameMs", "weightFrames"),
                        ("cpuMs", "weightFrames"), ("gpuMs", "weightFrames"), ("presentFps", None),
                        ("generatedFps", None)):
        avg = _mean(rows, key, weight)
        result[key] = _mean(rows, key) if avg is None else avg
    p95 = [p["p95"] for p in points if p["p95"] is not None]
    result["worstWindowP95Ms"] = max(p95) if p95 else None
    result.update(memory_pressure([(p["usedMiB"], p["budgetMiB"]) for p in points if p.get("budgetMiB")]))
    # The meter reports percentiles, not individual hitches. Count affected sampling windows.
    if p95:
        result["slowWindows"] = sum(p["p95"] > max(50, p["frameMs"] * 2) for p in points if p["p95"] is not None)
        result["timedWindows"] = len(p95)
    return result


def _trend(points):
    # Reduce long runs in chronological buckets. Mark missing measurements, even
    # inside a bucket; a successful feature creation is not a presentation.
    step = max(1, math.ceil(len(points) / 200))
    trend = []
    for start in range(0, len(points), step):
        group = points[start:start + step]
        series = {}
        for key in ("gameFps", "presentFps", "generatedFps"):
            series[key] = _mean(group, key, "duration" if key == "gameFps" and len(group) > 1 else None)
            if key != "gameFps" and any(p[key] is None for p in group):
                series[key] = None
        if series["gameFps"] is None:
            series["gameFps"] = _mean(group, "gameFps")
        # Preserve brief stalls and the high-water mark even for downsampled charts.
        used = [p["usedMiB"] for p in group if p.get("usedMiB") is not None]
        slow = sum(p.get("p95") is not None and p["p95"] > max(50, (p.get("frameMs") or 0) * 2)
                   for p in group)
        trend.append({"time": _stamp(group[-1]["time"]), "slowWindows": slow,
                      "peakMiB": max(used, default=None), **series})
    return trend


def dedicated_memory(pid):
    """Sample Windows' per-process dedicated GPU bytes, across all adapters."""
    import ctypes as ct
    if not hasattr(ct, "windll"):
        return None

    class CounterValue(ct.Structure):
        _fields_ = [("status", ct.c_ulong), ("bytes", ct.c_longlong)]

    class Item(ct.Structure):
        _fields_ = [("instance", ct.c_wchar_p), ("value", CounterValue)]

    pdh = ct.windll.pdh
    query, counter = ct.c_void_p(), ct.c_void_p()
    if pdh.PdhOpenQueryW(None, 0, ct.byref(query)):
        return None
    try:
        path = r"\GPU Process Memory(*)\Dedicated Usage"
        if pdh.PdhAddEnglishCounterW(query, path, 0, ct.byref(counter)) or pdh.PdhCollectQueryData(query):
            return None
        size, count = ct.c_ulong(), ct.c_ulong()
        pdh.PdhGetFormattedCounterArrayW(counter, 0x400, ct.byref(size), ct.byref(count), None)
        if not 0 < size.value < 16 * 1024**2:
            return None
        buf = ct.create_string_buffer(size.value)
        if pdh.PdhGetFormattedCounterArrayW(counter, 0x400, ct.byref(size), ct.byref(count), buf):
            return None
        items = (Item * count.value).from_buffer(buf)
        values = [i.value.bytes for i in items if i.instance and i.instance.startswith(f"pid_{pid}_")
                  and i.value.status in (0, 1) and i.value.bytes >= 0]
        return round(sum(values) / 1024**2, 1) if values else None
    finally:
        pdh.PdhCloseQuery(query)


class Performance:
    def __init__(self, paths):
        self.paths = paths
        self.archive = paths.local / "performance-history"

    def _sources(self):
        def entry(p):
            try:
                if not p.is_file() or p.is_symlink():
                    return None
                attrs = p.stat()
                if getattr(attrs, "st_file_attributes", 0) & 0x400:
                    return None
            except OSError:
                return None
            kernel = p.name.split("-")[0]
            prefix = "club-" + kernel + "-" if kernel in ("darner", "vodka", "kelvaroq") else "club-"
            key = prefix + hashlib.sha256(p.name.encode()).hexdigest()[:18]
            label = datetime.fromtimestamp(attrs.st_mtime).strftime("%Y/%m/%d %H:%M")
            engine = {"darner": "Darner", "vodka": "VODKA", "kelvaroq": "Kelvaroq"}.get(kernel, "LARP")
            return {"id":key, "kind":"log", "engine":engine, "label":label, "updated":_stamp(attrs.st_mtime), "file":p}

        folder = self.paths.local / "logs"
        sources = [entry(p) for pattern in ("game-*.log", "darner-game-*.log", "vodka-game-*.log", "kelvaroq-game-*.log") for p in folder.glob(pattern)]
        return sorted((s for s in sources if s), key=lambda s: (s["updated"] or "", s["id"]), reverse=True)

    def _history(self):
        history = []
        problems = []
        for path in self.archive.glob("*.json"):
            if not re.fullmatch(r"[a-f0-9]{24}", path.stem):
                continue
            try:
                item = json.loads(path.read_bytes())
                if (not isinstance(item, dict) or item.get("id") != path.stem or not isinstance(item.get("kind"),str)
                        or not isinstance(item.get("metrics"), dict) or item.get("end") is not None and not isinstance(item["end"], str)
                        or _identity({k:v for k,v in item.items() if k!="id"}) != path.stem):
                    raise ValueError
                # Keep summaries created in older Club versions without re-reading their source.
                history.append({**item, "origin":"已保存的游戏记录",
                                "kind":"log" if item["kind"]=="log" else "summary"})
            except (OSError, ValueError, UnicodeError):
                problems.append("有一份已保存的记录无法读取。")
        return sorted(history, key=lambda r: r.get("end") or "", reverse=True), list(dict.fromkeys(problems))

    @staticmethod
    def _selection(sources, source, seconds):
        if type(seconds) is not int or seconds not in _WINDOWS:
            raise ValueError("请选择最近 30 秒、60 秒、5 分钟或整场游戏。")
        if source is not None:
            pick = next((s for s in sources if s["id"] == source), None)
            if not pick:
                raise ValueError("所选日志已移动，请刷新性能记录。")
            return pick
        return sources[0] if sources else None

    def _analyze(self, pick, seconds):
        if not pick:
            return None, []
        path = pick["file"]
        stat = path.stat()
        points, profile = _log_rows(path, stat.st_size, stat.st_mtime_ns, stat.st_ino, seconds)
        if not points:
            return None, []
        first, last = points[0], points[-1]
        durations = [p["duration"] for p in points if p["duration"] is not None]
        span = sum(durations) if durations else None
        if span is None and first["time"] is not None and last["time"] is not None and last["time"] > first["time"]:
            span = last["time"] - first["time"]
        end = _stamp(last["time"]) or pick["updated"]
        started = first["time"] - (first["duration"] or 0) if first["time"] is not None else None
        metrics = _metrics(points)
        from .play_review import grade, marked_windows
        try:
            target = read_json(path.with_suffix(".profile.json"),{}).get("graphics",{}).get("frame_rate")
        except (OSError,ValueError,AttributeError):
            target=None
        grade(points,metrics,target)
        metrics["marks"] = marked_windows(path,points)
        try:
            peak = _number(read_json(path.with_suffix(".memory.json"), {}).get("peakMiB"))
        except (OSError, ValueError):
            peak = None
        if peak is not None and peak > metrics.get("peakMiB", 0):
            metrics["peakMiB"] = peak
            # The process monitor does not know the budget at this instant.
            metrics.pop("peakBudgetMiB", None)
        record = _record({"kind": "log", "origin": pick["label"], "engine": pick["engine"],
                          "profile": profile, "start": _stamp(started), "end": end, "duration": round(span, 2) if span is not None else None,
                          "count": len(points), "physicalCount": sum(p["presentFps"] is not None for p in points),
                          "generatedCount": sum(p["generatedFps"] is not None for p in points),
                          "metrics": metrics})
        return record, _trend(points)

    def latest(self, engine, seconds=60):
        """Recent measured frames for this engine, including saved summaries of rotated logs."""
        history, _ = self._history()
        latest = next((row for row in history if row.get("kind") == "log" and str(row.get("engine") or "").casefold() == engine
                       and _number(row["metrics"].get("gameFps")) is not None), None)
        for source in self._sources():
            if source["engine"].lower() != engine:
                continue
            # Copying an older log can give it a new file timestamp. Compare the
            # actual sample times until even the next file predates our sample.
            if latest and source["updated"] and source["updated"] < (latest.get("end") or ""):
                break
            try:
                sample, _ = self._analyze(source, seconds)
            except (OSError, ValueError, UnicodeError):
                continue
            if sample and (latest is None or (sample["end"] or "") >= (latest.get("end") or "")):
                latest = sample
        return latest

    def overview(self, source=None, seconds=60):
        sources = self._sources()
        history, warnings = self._history()
        if source is not None and all(s["id"] != source for s in sources):
            source = None
            warnings.append("原数据来源已移动，列表已刷新。")
        pick = self._selection(sources, source, seconds)
        try:
            summary, points = self._analyze(pick, seconds)
        except (OSError, ValueError, UnicodeError) as exc:
            summary, points = None, []
            warnings.append(str(exc))
        return {"sources": [{k: v for k, v in s.items() if k != "file"} for s in sources], "source": pick["id"] if pick else None,
                "seconds": seconds, "sample": summary, "points": points,
                "history": sorted(history, key=lambda r: r.get("end") or "", reverse=True),
                "saved": bool(summary and (self.archive / (summary["id"] + ".json")).is_file()),
                "warnings": list(dict.fromkeys(warnings))}

    def capture(self, source, seconds=60):
        sources = self._sources()
        pick = self._selection(sources, source, seconds)
        summary, _ = self._analyze(pick, seconds)
        if summary is None:
            raise ValueError("当前区间还没有性能采样。")
        dest = self.archive / (summary["id"] + ".json")
        if not dest.exists():
            atomic_bytes(dest, (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode())
        return self.overview(pick["id"], seconds)

