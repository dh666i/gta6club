"""Repair two native append-only pipeline journals without discarding Club's records."""
import hashlib
import os
from pathlib import Path
import struct


def _header(engine, shader):
    if engine == "darner":
        return b""
    return b"VICPSHD1" if shader else b"VICPSOS1"


def _read_record(stream, engine, shader):
    header_size = 37 if engine == "darner" and shader else 4
    header = stream.read(header_size)
    if not header:
        return None
    if len(header) != header_size:
        raise ValueError("缓存记录的长度字段不完整。")
    size = struct.unpack_from("<I", header, header_size - 4)[0]
    if size > 64 * 1024 * 1024:
        raise ValueError("缓存记录超过此格式的预期范围。")
    body = stream.read(size)
    if len(body) != size:
        raise ValueError("缓存记录仍未写完。")
    if shader:
        if not body.startswith(b"DXBC") or (engine == "darner" and header[0] >= 8):
            raise ValueError("缓存中的着色器容器无效。")
        key = header[1:33] if engine == "darner" else hashlib.sha256(body).digest()
    else:
        start = 16 if engine == "darner" else 0
        stride = 33 if engine == "darner" else 9
        if len(body) < start + 2:
            raise ValueError("管线记录的长度不完整。")
        end = start + 1 + body[start] * stride
        if end >= len(body) or any(body[i] >= 8 for i in range(start + 1, end, stride)):
            raise ValueError("管线记录的着色器阶段无效。")
        if engine == "larp" and body[end]:
            at = end + 1
            while at < len(body):
                if len(body) - at < 8:
                    raise ValueError("管线状态的子项不完整。")
                length = struct.unpack_from("<I", body, at + 4)[0]
                at += 8 + length
            if at != len(body):
                raise ValueError("管线状态的子项不完整。")
        key = body[:16] if engine == "darner" else hashlib.sha256(body).digest()
    return key, header, body


def _journal(path, engine, shader):
    tag = _header(engine, shader)
    with path.open("rb") as stream:
        first = stream.read(len(tag))
        # A fresh file with no records is valid, with or without LARP's header.
        if first != tag and first:
            raise ValueError("已有的管线文件不符合当前内核格式，已保留。")
        while True:
            record = _read_record(stream, engine, shader)
            if record is None:
                return
            yield record


def _prefix(prefix, full):
    if prefix.stat().st_size > full.stat().st_size:
        return False
    with prefix.open("rb") as left, full.open("rb") as right:
        for block in iter(lambda: left.read(1 << 20), b""):
            if right.read(len(block)) != block:
                return False
    return True


def stage_catalog(source, target, stage, engine, shader):
    """Preserve all complete target records and append only new, complete source records.

    Shader references resolve by content hash in both engines. Darner PSOs
    carry their own key. Keep the target's definition on matching identities.
    """
    # Media may hold hundreds of MiB per journal. An already imported book
    # normally only grows: don't rewrite it merely to rediscover its old prefix.
    if target.is_file() and _prefix(source, target):
        return 0, 0
    keys = set()
    found = added = written = 0
    with stage.open("xb") as out:
        out.write(_header(engine, shader))
        if target.is_file():
            for key, header, body in _journal(target, engine, shader):
                keys.add(key)
                out.write(header)
                out.write(body)
        for key, header, body in _journal(source, engine, shader):
            found += 1
            if key not in keys:
                keys.add(key)
                out.write(header)
                out.write(body)
                added += 1
                written += len(header) + len(body)
        if not found:
            raise ValueError("源目录缺少完整的管线记录。")
        if added:
            out.flush()
            os.fsync(out.fileno())
    return added, written


def import_catalog(row, guard, idle):
    """Stage both journals before publication, then install shaders before their recipes.

    Each swap is atomic and is a superset of the previous journal. If the
    process exits after the shader swap, the old PSOs still resolve; rescanning
    completes the second file. Never replace a journal changed while staging.
    """
    from .migration import _absolute, _signature

    engine = row["engine"]
    files = [(Path(src), Path(dst)) for src, dst in row["files"]]
    stages, changed = [], []
    try:
        for index, (src, dst) in enumerate(files):
            idle()
            _absolute(src)
            _absolute(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            stage = _absolute(dst.with_name(".club-catalog-" + dst.name + ".partial"))
            if stage.exists():
                _signature(stage)
                stage.unlink()
            stages.append(stage)
            source_sig = _signature(src)
            target_sig = _signature(dst) if os.path.lexists(dst) else None
            records, size = stage_catalog(src, dst, stage, engine, shader=index == 0)
            changed.append((source_sig, target_sig, records, size))
        with guard():
            for (src, dst), (old_src, old_dst, _, _) in zip(files, changed):
                _absolute(src)
                _absolute(dst)
                if _signature(src) != old_src or (_signature(dst) if os.path.lexists(dst) else None) != old_dst:
                    raise BlockingIOError("内核正在更新管线记录，可在退出游戏后重新检测。")
            for (_, dst), stage, (_, _, records, _) in zip(files, stages, changed):
                if records:
                    os.replace(stage, dst)
        return [(dst, records, size) for (_, dst), (_, _, records, size) in zip(files, changed) if records]
    finally:
        for stage in stages:
            stage.unlink(missing_ok=True)
