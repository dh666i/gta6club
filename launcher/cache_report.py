"""Read cache reuse reported by the selected engine's most recent recorded run."""
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import re
import stat

from .library import _ANSI
from .paths import read_json


_WINDOW = 256 * 1024
_VALUE = re.compile(r"\b([a-z_]+)=(\d{1,16})\b")
_DARNER_SHADERS = re.compile(r"\b(\d{1,12}) shaders in the cache \((\d{1,12}) new, (\d{1,12}) from the cache\)")
_LARP_FIELDS = {
    "loaded_with_blob": "pipelinesLoaded", "skipped_with_blob": "pipelinesSkipped",
    "created_without_blob": "pipelinesNew", "shader_cache_hits": "shaderHits",
    "shader_cache_misses": "shaderNew",
}


def _segments(stream, size):
    bom = stream.read(2)
    encoding = {b"\xff\xfe": "utf-16-le", b"\xfe\xff": "utf-16-be"}.get(bom, "utf-8")
    spans = [(0, size)] if size <= 2 * _WINDOW else [(0, _WINDOW), (size - _WINDOW, size)]
    for start, end in spans:
        if encoding.startswith("utf-16"):
            start -= start % 2
        stream.seek(start)
        lines = stream.read(end - start).decode(encoding, errors="replace").splitlines()
        # Partial boundary lines cannot certify a complete numeric field.
        if start and lines:
            lines.pop(0)
        if end < size and lines:
            lines.pop()
        yield from lines


@lru_cache(maxsize=12)
def _sample(engine, file, file_size, modified_ns, inode):
    readings = {}
    with file.open("rb") as stream:
        for raw in _segments(stream, file_size):
            line = _ANSI.sub("", raw)
            if engine == "darner":
                shaders = _DARNER_SHADERS.search(line)
                if shaders:
                    total, new, cached = map(int, shaders.groups())
                    if new + cached == total:
                        readings.update(shaderHits=cached, shaderNew=new)
                elif "host pipeline library loaded" in line:
                    fields = dict(_VALUE.findall(line))
                    if "bytes" in fields:
                        readings["libraryBytes"] = int(fields["bytes"])
            elif "pipelines: every queued one is made, the title gets its input" in line:
                for key, value in _VALUE.findall(line):
                    if key in _LARP_FIELDS:
                        readings[_LARP_FIELDS[key]] = int(value)
            elif "shaders: from the cache and translated so far" in line:
                fields = dict(_VALUE.findall(line))
                if "hits" in fields and "misses" in fields:
                    readings.update(shaderHits=int(fields["hits"]), shaderNew=int(fields["misses"]))
            elif "pipeline warm manifest: loaded" in line:
                fields = dict(_VALUE.findall(line))
                if "entries" in fields:
                    readings["indexEntries"] = int(fields["entries"])
    return readings


def last_cache_usage(paths, engine, variant):
    pipeline = paths.pipeline_for_engine(engine) if engine == "kelvaroq" else None
    preload = paths.precompile_file(engine, variant, pipeline).name
    logs = paths.local / "logs"
    candidates = []
    for record in ("runtime-session.json", preload):
        try:
            session = read_json(paths.local / record, {})
            default_engine, default_variant = ("larp", "nvidia") if record == "runtime-session.json" else (engine, variant)
            if session.get("engine", default_engine) != engine or session.get("variant", default_variant) != variant:
                continue
            if pipeline and session.get("pipeline") != str(pipeline):
                continue
            name = session.get("log")
            if not isinstance(name, str) or not name:
                continue
            file = logs / Path(name).name
            info = file.lstat()
            if (file.suffix.lower() == ".log" and stat.S_ISREG(info.st_mode) and
                    not getattr(info, "st_file_attributes", 0) & 0x400):
                candidates.append((info.st_mtime_ns, file, info, session.get("kind", "precompile")))
        except (ValueError, OSError):
            continue
    if not candidates:
        return None
    _, file, info, kind = max(candidates, key=lambda row: row[0])
    try:
        readings = _sample(engine, file, info.st_size, info.st_mtime_ns, info.st_ino)
    except OSError:
        return None
    return {"log": file.name, "kind": kind, "modified": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
            **readings}
