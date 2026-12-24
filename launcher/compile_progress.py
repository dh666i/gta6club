"""Read the engine's latest warm-up report from a session's redirected output."""

import os
from pathlib import Path
import re

from .library import _ANSI


_TAIL_BYTES = 128 * 1024
_INT = r"([0-9]{1,15})"
_FILES = re.compile(r"^\d+ shaders in the cache, file " + _INT + " of " + _INT + r" \(")
_BUILD_TOTAL = re.compile(r"^\d+ pipelines known, .*?\b" + _INT + " to make(?:,|$)")
_LIBRARY_TOTAL = re.compile(r"^(?:host pipeline library: making |into the pipeline library: )" + _INT + r" pipelines\b")
_PIPELINES = re.compile(r"^" + _INT + " of " + _INT + r"( in the library, | in the pipeline library in |, )\d+(?:\.\d+)? s\b")
_STORED = re.compile(r"^host pipeline library: " + _INT + " of " + _INT + r" stored and marked,")
_LARP_MAKING = re.compile(r"without a host pipeline \(" + _INT + r" being made\)")
_DARNER_PROGRESS = re.compile(r"^(translating shaders|making pipelines): " + _INT + " of " + _INT + r", \d+(?:\.\d+)? s\b")
_DARNER_MAKING = re.compile(r"dropped \d+ draws or dispatches \(" + _INT + r" being made\)")
_NO_WORK = "当前没有待编译管线"
_BATCH_READY = "当前批次的管线已就绪"


def _reading(phase, unit="", done=None, total=None):
    if done is not None and (total is None or total <= 0 or done > total):
        done = total = None
    return {"phase": phase, "completed": done, "total": total, "unit": unit,
            "percent": done * 100 // total if total else None}


def _active_count(match):
    if match:
        active = int(match[1])
        return _reading(f"正在编译 {active} 条渲染管线" if active else _NO_WORK)
    return None


def _darner(line):
    # These are the stdout reports consumed by Darner's own preload_ui::note.
    match = _DARNER_PROGRESS.match(line)
    if match:
        phase, unit = (("正在预编译着色器", "个着色器") if match[1] == "translating shaders"
                       else ("正在编译渲染管线", "条管线"))
        return _reading(phase, unit, int(match[2]), int(match[3]))
    match = _FILES.match(line)
    if match:
        return _reading("正在准备着色器文件", "个文件", int(match[1]), int(match[2]))
    match = _BUILD_TOTAL.match(line)
    if match:
        return _reading("正在编译渲染管线", "条管线", 0, int(match[1]))
    match = _LIBRARY_TOTAL.match(line)
    if match:
        return _reading("正在构建管线库", "条管线", 0, int(match[1]))
    match = _PIPELINES.match(line)
    if match:
        phase = {", ": "正在编译渲染管线", " in the library, ": "正在构建管线库",
                 " in the pipeline library in ": "已保存管线库"}[match[3]]
        return _reading(phase, "条管线", int(match[1]), int(match[2]))
    match = _STORED.match(line)
    if match:
        return _reading("已保存管线库", "条管线", int(match[1]), int(match[2]))
    if line.startswith("opening the pipeline library"):
        return _reading("正在打开管线库")
    if line.startswith("saving the pipeline library"):
        return _reading("正在保存管线库")
    if line.startswith("Pipeline warm-up:"):
        return _reading("正在读取待编译管线")
    return _active_count(_DARNER_MAKING.search(line))


def _vodka(line):
    match = re.match(r"^PROGRESS (\d+)/(\d+)\b|^programs (\d+) translated of (\d+)\b", line)
    if match:
        done, total = (int(n) for n in match.groups() if n is not None)
        return _reading("正在预编译着色器", "个着色器", done, total)
    return _darner(line) or _larp(line)


def _larp(line):
    # LARP's made/of counters are sent to its in-game overlay. Its ordinary log
    # reports queue state, and the remaining simultaneous builds, without a total.
    if "pipelines: preload done, leaving" in line:
        pending = re.search(r"\bblobs_not_written=" + _INT + r"\b", line)
        if pending and int(pending[1]):
            return _reading("预编译已结束，部分缓存尚未写入")
        return _reading("预编译已结束")
    if "pipelines: every queued one is made, the title gets its input" in line:
        return _reading(_BATCH_READY)
    if "pipelines: those of the title's creations in earlier runs are queued" in line:
        return _reading("已读取上次游玩的管线，正在准备")
    if "host pipeline workers: started" in line:
        return _reading("正在启动管线编译")
    return _active_count(_LARP_MAKING.search(line))


def sample_progress(engine, path, kind="precompile"):
    """Return a per-phase sample or None when this file contains no measured activity."""
    parse = {"larp": _larp, "darner": _darner, "vodka": _vodka}.get(engine)
    if not parse or not path or kind not in ("precompile", "game"):
        return None
    try:
        with Path(path).open("rb") as stream:
            bom = stream.read(2)
            encoding = {b"\xff\xfe": "utf-16-le", b"\xfe\xff": "utf-16-be"}.get(bom, "utf-8-sig")
            size = stream.seek(0, os.SEEK_END)
            start = max(0, size - _TAIL_BYTES)
            if encoding.startswith("utf-16"):
                start -= start % 2
            stream.seek(start)
            lines = stream.read(size - start).decode(encoding, errors="replace").splitlines()
    except OSError:
        return None
    if start and lines:
        # The first line may have been clipped, including its timestamps or counts.
        del lines[0]
    for line in reversed(lines):
        reading = parse(_ANSI.sub("", line).strip("\ufeff \t"))
        if reading is not None:
            # A running game's ordinary FPS samples supersede the earlier startup
            # report. Do not leave its warm-up card displayed throughout play.
            if kind == "game" and reading["phase"] in (_NO_WORK, _BATCH_READY):
                return None
            return reading
    return None
