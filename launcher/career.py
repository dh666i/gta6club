"""Player history kept separately from the game's saves and log rotation."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

from .component_store import ordinary
from .performance import _number
from .paths import atomic_bytes, read_json

GOALS = {"quality": "极致画质", "60": "稳定 60 FPS", "90": "流畅 90 FPS",
         "120": "高刷 120 FPS", "light": "低配置救星"}


def _entry(paths, session):
    if session.get("kind") != "game" or not session.get("log"):
        return None
    try:
        log = paths.local / "logs" / Path(session["log"]).name
        start = datetime.fromisoformat(session["started"])
        if session.get("ended"):
            end = datetime.fromisoformat(session["ended"])
        elif session.get("status") == "running":
            end = datetime.now(timezone.utc)
        else:
            end = datetime.fromtimestamp(log.stat().st_mtime, timezone.utc)
        duration = int((end - start).total_seconds())
        if duration <= 0 or duration > 365 * 86400:
            return None
        mode = {"larp": "LARP", "darner": "Darner", "vodka": "VODKA", "kelvaroq": "Kelvaroq"}.get(session.get("engine"), "单机")
        if session.get("multiplayer"):
            mode = "局域网联机"
        elif session.get("safe"):
            mode = "安全启动"
        elif session.get("compatibility"):
            mode = "兼容启动"
        elif session.get("planName"):
            mode = str(session["planName"])[:48]
        return {"id": hashlib.sha256(log.name.encode()).hexdigest()[:24], "start": session["started"],
                "seconds": duration, "mode": mode, "engine": session.get("engine", "larp")}
    except (OSError, TypeError, ValueError, KeyError):
        return None


def remember(paths, session):
    row = _entry(paths, session)
    if row:
        target = paths.local / "career" / (row["id"] + ".json")
        if not target.exists():
            atomic_bytes(target, json.dumps(row, ensure_ascii=False).encode())


def _achievements(paths):
    # ViceTrack stores 54 percentages. The F8 platinum badge is derived from all 54.
    roots = [paths.player / "profile", paths.local.parent]
    roots.extend(paths.player / name / "profile" for name in ("Vodka", "Larp", "Larp-AMD", "Darner"))
    progress = [0] * 54
    found = False
    for root in roots:
        ledger = root / "ViceTrack" / "progresso.txt"
        try:
            if not ordinary(ledger) or ledger.stat().st_size > 4096:
                continue
            for i, raw in enumerate(ledger.read_bytes().split()[:54]):
                if raw.isdigit() and len(raw) <= 3 and int(raw) <= 100:
                    progress[i] = max(progress[i], int(raw))
                    found = True
        except OSError:
            continue
    unlocked = progress.count(100)
    return unlocked + int(unlocked == 54) if found else None


def _map_stats(world):
    try:
        places = read_json(world.folder / "places-v1.json", [])
        ids = {p["id"] for p in places if p["group"] in ("collectibles", "cards") and not p.get("extra")}
        return {"found": len(ids.intersection(world.status()["done"])), "total": len(ids)}
    except (KeyError, TypeError, ValueError, OSError):
        return {"found": 0, "total": 0}


def overview(app):
    runtime = app.runtime
    session = runtime.info().get("session") or {}
    entries = {}
    for path in (app.paths.local / "career").glob("*.json"):
        try:
            row = read_json(path, {})
            if (row.get("id") == path.stem and type(row.get("seconds")) is int
                    and 0 < row["seconds"] <= 365 * 86400 and isinstance(row.get("mode"), str)):
                datetime.fromisoformat(row["start"])
                entries[row["id"]] = row
        except (ValueError, TypeError, KeyError, OSError):
            continue
    live = _entry(app.paths, session)
    if live:
        entries[live["id"]] = live
    days, modes = Counter(), Counter()
    for row in entries.values():
        modes[row["mode"]] += row["seconds"]
        instant = datetime.fromisoformat(row["start"]).timestamp()
        remaining = row["seconds"]
        while remaining:
            day = datetime.fromtimestamp(instant).date()
            midnight = datetime.combine(day + timedelta(days=1), datetime.min.time()).timestamp()
            part = min(remaining, max(1, int(midnight - instant)))
            days[day.isoformat()] += part
            instant += part
            remaining -= part
    history, _ = app.performance._history()
    measured = {r.get("end"): r for r in history if r.get("end") and r["metrics"].get("gameFps") is not None}
    # Include old logs for which no per-session diary was recorded by older versions.
    for source in app.performance._sources()[:20]:
        try:
            record, _ = app.performance._analyze(source, 60)
        except (OSError, ValueError, UnicodeError):
            continue
        if record and record.get("end"):
            measured[record["end"]] = record
    trend = [{"end": r["end"], "engine": r.get("engine"), **r["metrics"]}
             for _, r in sorted(measured.items(), reverse=True)[:16]]
    return {"time": runtime.playtime(session), "days": dict(days), "modes": modes.most_common(5),
            "achievements": _achievements(app.paths), "collection": _map_stats(app.world_map),
            "trend": trend, "sessions": len(entries)}


def tune(app, goal):
    view = app.picture_view()
    engine = view["engine"]
    saved = read_json(app.paths.local / "performance-target.json", {})
    goal = goal or saved.get(engine, "60")
    if goal not in GOALS:
        raise ValueError("请选择画面目标。")
    hardware = app.health.hardware(graphics_only=True)
    display = hardware.get("display") or {}
    gpu = max((g for g in hardware.get("gpus", []) if "virtual" not in g.get("name", "").lower()),
              key=lambda g: g.get("vram") or 0, default={})
    capacity = (gpu.get("vram") or 0) / 1024**2
    sample = app.performance.latest(engine, seconds=0)
    metrics = (sample or {}).get("metrics", {})
    base = _number(metrics.get("gameFps"))
    peak = _number(metrics.get("peakMiB"))
    used = _number(metrics.get("usedMiB"))
    budget = _number(metrics.get("budgetMiB"))
    near_budget = bool(budget and used and used >= .95 * budget)
    memory_pressure = near_budget or bool(capacity and peak and peak >= .90 * capacity)
    limit = int(goal) if goal.isdigit() else (40 if goal == "light" else 60)
    reasons = []
    if not capacity:
        reasons.append("显存容量未知，先用保守设置。")
        mode = "stable"
    elif goal == "light" or capacity < 5900:
        mode = "performance"
    elif goal == "quality":
        mode = "quality"
    else:
        mode = "performance" if limit > 60 and capacity < 12000 else "balanced"
    plan = app.picture_preset(mode, engine, hardware=hardware)
    current = view["values"]
    choices = {field["key"]: [v["value"] for v in field.get("options", [])] for field in view["fields"]}
    caps = sorted(int(v) for v in choices.get("frame_rate", []) if v.isdigit() and int(v) <= 240)
    if caps:
        cap = next((n for n in caps if n >= limit), caps[-1])
        plan["frame_rate"] = str(cap)
        if cap != limit:
            reasons.append(f"该内核无 {limit} 档，采用 {cap} FPS 上限。")
    if goal == "light":
        plan.update(resolution="1280x720" if "1280x720" in choices.get("resolution", []) else "1920x1080",
                    console="series-s", frame_generation="off")
    elif goal == "60":
        plan["frame_generation"] = "off"
    width = display.get("width") or 0
    height = display.get("height") or 0
    if width and height:
        screens = [v for v in choices.get("resolution", []) if re.fullmatch(r"\d+x\d+", v)
                   and int(v.split("x")[0]) <= width and int(v.split("x")[1]) <= height]
        if screens and plan.get("resolution") not in screens:
            plan["resolution"] = max(screens, key=lambda r: int(r.split("x")[0]) * int(r.split("x")[1]))
    if memory_pressure or goal == "light":
        plan.update(texture_detail="low" if engine == "darner" else "2 levels down", card_budget_mb="", stream_budget_mb="")
        if near_budget:
            reasons.append(f"显存占用 {used / 1024:.1f} GB，系统预算 {budget / 1024:.1f} GB，建议降低纹理并恢复自动预算。")
        elif memory_pressure:
            reasons.append(f"显存峰值占 {peak/capacity:.0%}，建议降低纹理细节。")
        if memory_pressure and engine == "larp":
            plan.update(console="series-s", frame_generation="off")
            if plan.get("resolution") in ("2560x1440", "3440x1440", "3840x2160", "5120x1440"):
                plan["resolution"] = "1920x1080"
    if base is not None and (_number(sample.get("count")) or 0) >= 3:
        if base < limit * .9 and goal not in ("quality", "light"):
            if (_number(metrics.get("cpuMs")) or 0) > (_number(metrics.get("gpuMs")) or 0) > 0:
                plan["console"] = "series-s"
                reasons.append("CPU 准备耗时高于 GPU 耗时，优先调整主机档位。")
            else:
                if plan.get("upscaler_mode") != "off":
                    plan["upscaler_mode"] = "performance"
                plan["console"] = "series-s"
                if base < limit * .65 and plan.get("resolution") in ("2560x1440", "3840x2160"):
                    plan["resolution"] = "1920x1080"
                reasons.append(f"原始 {base:.1f} FPS 低于目标，优先减轻渲染负载。")
        elif goal.isdigit() and base >= limit and not memory_pressure:
            # Preserve a proven working configuration instead of forcing a generic hardware preset.
            plan = {"frame_rate": plan["frame_rate"]} if caps else {}
            reasons.append("最近实测已达到目标，沿用现有画质。")
    else:
        reasons.append("有效采样不足，先按显卡和显示器推荐。")
    if goal in ("90", "120") and (display.get("hz") or 0) and display["hz"] < limit:
        reasons.append(f"当前屏幕刷新率为 {display['hz']} Hz。")
    if plan.get("console") == "series-s" and engine in ("darner", "vodka"):
        if plan.get("upscaler_mode", current.get("upscaler_mode")) == "native":
            plan["upscaler_mode"] = "quality"
        if engine == "darner" and plan.get("upscaler_mode") == "off":
            plan["resolution"] = "1920x1080"
    disable_xess = bool(view.get("externalGeneration") and (memory_pressure or goal == "light"))
    if disable_xess:
        reasons.append("建议同时关闭 XeSS-CUDA 帧生成，减少显存占用。")
    elif view.get("externalGeneration"):
        reasons.append("XeSS-CUDA 已开启，游戏中的帧生成倍率由扩展控制。")
    changes = {k: v for k, v in plan.items() if v in choices.get(k, []) and v != current.get(k)}
    if not changes and base is not None and base < limit * .9:
        reasons.append("当前已使用建议档位，可在画质页进一步降低分辨率。")
    if not reasons:
        reasons.append("已按本机可用的画面档位、显示器和图形组件匹配。")
    return dict(engine=engine, variant=view["variant"], target=goal, goals=GOALS, hardware=gpu.get("name"),
                capacity=capacity, sample=sample, reasons=reasons, changes=changes, fields=view["fields"],
                current=current, disableXess=disable_xess, cap=changes.get("frame_rate", current.get("frame_rate")))
