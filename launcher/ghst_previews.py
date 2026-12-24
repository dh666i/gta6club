"""Publish GHST's optional images beside the active trainer DLL."""

import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time
from zipfile import BadZipFile, ZipFile

from .paths import atomic_bytes, read_json
from .runtime import _bool


FOLDER = "ghst-previews"
PARKED = ".club-disabled-" + FOLDER
MARKER = ".gta6club-origin"
RELEASE = {
    "asset": "ghst-previews.zip", "version": "v0.5.9", "size": 5863253,
    "sha256": "0e118d756ab8c044e7d08a90345a5239262b3d622b92e243be81e8f12ddb3cf4",
    "tree": "c8486ddf43c4eba0fe90e91e4d50f7381bfcd09cf25c8ec3d18e5ae9b3873c4c",
}
ASSET = "GHST-previews-" + RELEASE["version"] + ".zip"
BUNDLE = "runtime/Extensions/ghst/" + RELEASE["asset"]
_NAME = re.compile(r"[a-z0-9_-]+\.(?:jpg|jpeg|png)\Z", re.ASCII)
_CAP = 8 * 1024 * 1024  # GHST's picture loader accepts images up to 8 MiB.
_CATEGORIES = ("vehicles", "weapons")
_retry_delay = 300
_lock = threading.RLock()
_jobs = {}


def _ordinary(path, directory=False):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    return not getattr(st, "st_file_attributes", 0) & 0x400 and (
        stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))


def _ordinary_tree(path):
    return all(_ordinary(p, directory=True) for p in (path, *path.parents))


def _image(data):
    return data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"))


def _receipt(item):
    # Force one merge for old installs, even if an interrupted update left the
    # right ZIP digest on a directory with missing files.
    return b"bundled:" + item["sha256"].encode("ascii")


def _prepared(path, item):
    marker = path / MARKER
    receipt = _receipt(item)
    if not (_ordinary(path, True) and _ordinary(marker) and marker.stat().st_size == len(receipt)
            and marker.read_bytes() == receipt):
        return False
    written = marker.stat().st_mtime_ns
    for category in _CATEGORIES:
        folder = path / category
        if not _ordinary(folder, True) or folder.stat().st_mtime_ns > written:
            return False
    return True


def extract(payload, stage):
    seen = set()
    total = 0
    with ZipFile(payload) as archive:
        for member in archive.infolist():
            parts = member.filename.replace("\\", "/").lower().split("/")
            if parts[0] == "" or any(p in {"..", "."} for p in parts):
                raise ValueError("预览图包含无效路径。")
            if member.is_dir():
                continue
            if parts[0] == FOLDER:
                parts = parts[1:]
            if len(parts) != 2 or parts[0] not in _CATEGORIES or not _NAME.fullmatch(parts[1]):
                continue
            rel = "/".join(parts)
            total += member.file_size
            if rel in seen or total > 75 * 1024 * 1024 or len(seen) >= 1800 or member.file_size > _CAP:
                raise ValueError("预览图文件数量或大小无效。")
            seen.add(rel)
            data = archive.read(member)
            if not _image(data):
                raise ValueError("预览图资源格式无效。")
            (stage / parts[0]).mkdir(exist_ok=True)
            (stage / rel).write_bytes(data)
    if not seen:
        raise ValueError("图包里找不到 GHST 的预览图。")
    return len(seen)


def _copy_release_tree(source, stage, expected):
    """Reuse a previously extracted official pack only when its image inventory matches."""
    if not _ordinary_tree(source):
        return False
    records = []
    total = 0
    for category in _CATEGORIES:
        directory = source / category
        if not _ordinary(directory, True):
            return False
        (stage / category).mkdir(exist_ok=True)
        for file in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
            name = file.name.lower()
            if not _NAME.fullmatch(name):
                continue
            if not _ordinary(file) or file.stat().st_size > _CAP:
                return False
            with file.open("rb") as stream:
                data = stream.read(_CAP + 1)
            total += len(data)
            if len(data) > _CAP or len(records) >= 1800 or total > 75 * 1024 * 1024 or not _image(data):
                return False
            rel = category + "/" + name
            records.append(f"{rel}\t{len(data)}\t{hashlib.sha256(data).hexdigest()}\n")
            (stage / rel).write_bytes(data)
    return hashlib.sha256("".join(records).encode("ascii")).hexdigest() == expected


def _sources(paths, target):
    hub = paths.local.parent / "GTA6Hub" / "kernels"
    homes = [paths.player_for_engine("larp", "nvidia"), paths.player_for_engine("larp", "amd"),
             paths.player_for_engine("darner"), hub / "larp", hub / "darner"]
    for home in homes:
        folder = home / "mods" / FOLDER
        if folder != target and _ordinary(folder, True):
            yield folder


def _publish(stage, target, item):
    if not _ordinary_tree(target.parent):
        raise ValueError("预览图目录指向其他位置。")
    if not os.path.lexists(target):
        (stage / MARKER).write_bytes(_receipt(item))
        try:
            stage.rename(target)
            return
        except FileExistsError:
            pass
    if not _ordinary(target, True):
        raise ValueError("预览图目录已被其他文件占用。")
    if _prepared(target, item):
        return
    marker = target / MARKER
    if os.path.lexists(marker) and not _ordinary(marker):
        raise ValueError("预览图标记无效，已有资料已保留。")
    # Complete a manually populated directory without replacing any user image.
    for category in _CATEGORIES:
        dest = target / category
        dest.mkdir(exist_ok=True)
        if not _ordinary(dest, True):
            raise ValueError("预览图的分类目录指向其他位置。")
        for image in (stage / category).iterdir():
            final = dest / image.name
            if not os.path.lexists(final):
                try:
                    if os.name == "nt":
                        image.rename(final)
                    else:
                        os.link(image, final)
                except FileExistsError:
                    pass
    atomic_bytes(marker, _receipt(item))


def _prepare(paths, directory, blob, item):
    def enabled():
        return _bool(read_json(paths.config_json, {}).get("cheat_menu_enabled", False))

    if not all(_ordinary(p, True) for p in (directory, *directory.parents) if os.path.lexists(p)):
        raise ValueError("修改器目录指向其他位置。")
    directory.mkdir(parents=True, exist_ok=True)
    if not _ordinary_tree(directory):
        raise ValueError("修改器目录无效。")
    target, parked = directory / FOLDER, directory / PARKED
    if not enabled() or _prepared(target, item):
        return
    if not os.path.lexists(target) and _ordinary(parked, True):
        marker = parked / MARKER
        receipts = (item["sha256"].encode("ascii"), _receipt(item))
        if (_ordinary(marker) and marker.stat().st_size in {len(r) for r in receipts}
                and marker.read_bytes() in receipts):
            parked.rename(target)
            if _prepared(target, item):
                return

    # The bundled ZIP and any verified legacy cache are read-only. Publishing
    # only fills gaps, so two engines can prepare their own directories at once.
    with tempfile.TemporaryDirectory(dir=directory, prefix=".club-previews-") as temp:
        parent = Path(temp)
        for payload in (paths.bundle / BUNDLE, blob):
            if _ordinary_tree(payload.parent) and _verified_blob(payload, item):
                images = parent / "images"
                images.mkdir()
                extract(payload, images)
                if enabled():
                    _publish(images, target, item)
                return
        for source in _sources(paths, target):
            with tempfile.TemporaryDirectory(dir=parent) as attempt:
                stage = Path(attempt) / "images"
                stage.mkdir()
                if _copy_release_tree(source, stage, item["tree"]):
                    if enabled():
                        _publish(stage, target, item)
                    return
        from . import optional_assets
        package = optional_assets.package(ASSET, item["size"], item["sha256"])
        payload = optional_assets.archive_file(paths, BUNDLE, package, install=True)
        images = parent / "images"
        images.mkdir()
        extract(payload, images)
        if enabled():
            _publish(images, target, item)


def _verified_blob(blob, item):
    if not _ordinary(blob) or blob.stat().st_size != item["size"]:
        return False
    return hashlib.sha256(blob.read_bytes()).hexdigest() == item["sha256"]


def status(directory, enabled):
    item = RELEASE
    result = {"version": item["version"], "state": "off", "message": "跟随 GHST"}
    if enabled:
        with _lock:
            job = _jobs.get(directory)
            # Windows cannot replace the receipt while a poll has it open.
            # Serialize the short check with registration, never with extraction.
            if job and job[0] == "preparing":
                return dict(result, state=job[0], message=job[1])
            try:
                if _prepared(directory / FOLDER, item):
                    return dict(result, state="ready", message="预览图已就绪")
            except OSError:
                pass
            if job:
                return dict(result, state=job[0], message=job[1])
        result.update(state="idle", message="启用后自动准备预览图")
    return result


def start(paths, directory, enabled, blob, *, retry=False):
    state = status(directory, enabled)
    if state["state"] in ("off", "ready"):
        return state
    with _lock:
        job = _jobs.get(directory)
        if job and (job[0] == "preparing" or (not retry and job[2] > time.monotonic())):
            return status(directory, enabled)
        _jobs[directory] = ("preparing", "正在准备载具和武器预览图", 0)

        def failed(exc):
            with _lock:
                _jobs[directory] = ("error", "预览图暂未就绪，可继续使用修改器。" + str(exc)[:180],
                                    time.monotonic() + _retry_delay)

        def worker():
            try:
                _prepare(paths, directory, blob, RELEASE)
            except (OSError, ValueError, RuntimeError, BadZipFile, EOFError) as exc:
                failed(exc)
            else:
                with _lock:
                    _jobs.pop(directory, None)

        try:
            threading.Thread(target=worker, name="Club GHST previews", daemon=True).start()
        except (OSError, RuntimeError) as exc:
            failed(exc)
    return status(directory, enabled)
