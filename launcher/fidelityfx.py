"""Fetch the optional DirectX FSR components from AMD's pinned SDK release."""
import hashlib
from http.client import HTTPException
import os
import re
import shutil
import stat
import tempfile
import threading
import uuid
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from .paths import read_json
from .component_mirrors import release_assets
from .online_updates import sole_cnb

VERSION = "2.4.0"
RELEASE_ASSET = f"GTA6Club-FidelityFX-{VERSION}-x64.zip"
RELEASE_SIZE = 54468116
RELEASE_SHA256 = "931e4ce045af456749128d6086d045f663a7bc7b59b32366256470207f0752aa"
COMMIT = "7539ae8b6568ad29ed78a753404351daf3b5cca7"
SOURCE = "https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/releases/tag/v2.4.0"
RAW = "https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/" + COMMIT + "/Kits/FidelityFX/signedbin/"

LOADER = "amd_fidelityfx_loader_dx12.dll"
UPSCALER = "amd_fidelityfx_upscaler_dx12.dll"
FRAME_GENERATOR = "amd_fidelityfx_framegeneration_dx12.dll"
FILES = {
    LOADER: (39184, "e2191d3c0828be45eb8affd4e3ec0378f2293adc345b772a7170edcf3b021ecb"),
    UPSCALER: (57664272, "aad4fccccb29084a655f9a4f9f613bd22c8c03fb4a0f8840148cc6543b4ccace"),
    FRAME_GENERATOR: (29679376, "e6843252f58b0341a0d80f6a20bc0d840643ee95bc48c22cac08745344577bb6"),
}
CHUNK = 1024 * 1024
RANGE_WORKERS = 4


def _ordinary(path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (not (getattr(info, "st_file_attributes", 0) & 0x400)
            and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)))


def _hash(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(CHUNK), b""):
            checksum.update(block)
    return checksum.hexdigest()


@lru_cache(maxsize=48)
def _cached_hash(path, size, changed, ident):
    return _hash(path)


def _valid(path, expected):
    if not _ordinary(path):
        return False
    info = path.stat()
    size, digest = expected
    return info.st_size == size and _cached_hash(path, info.st_size, info.st_mtime_ns, info.st_ino) == digest


@contextmanager
def _install_lock(parent, message="另一窗口正在安装 AMD 图形组件。"):
    """Keep two launchers from appending to the same partial download."""
    with (parent / ".install.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise ValueError(message) from error
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError(message) from error
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _request(name, byte_range=None):
    headers = {"User-Agent": "GTA6Club-Graphics", "Accept-Encoding": "identity"}
    if byte_range:
        headers["Range"] = byte_range
    return urlopen(Request(RAW + name, headers=headers), timeout=45)


def _fetch(name, offset):
    if offset:
        return _request(name, f"bytes={offset}-")
    return _request(name)


class _PublisherStream:
    """Serve large signed DLLs through small concurrent publisher ranges in file order.

    Keeping one ordered byte stream lets the staging file itself record progress.
    Servers that return a whole file to the first range request still work.
    """
    def __init__(self, name, offset, *, size=None, request=None, chunk_size=None):
        self.name = name
        self.size = FILES[name][0] if size is None else size
        self.request = request or _request
        self.chunk_size = CHUNK if chunk_size is None else chunk_size
        self.offset = offset
        self.stored = b""
        self.stack = ExitStack()

    def __enter__(self):
        try:
            start = self.offset
            end = min(start+self.chunk_size, self.size)-1
            first = self.stack.enter_context(self.request(self.name, f"bytes={start}-{end}"))
            if first.status == 200:
                self.status, self.headers, self.direct = 200, first.headers, first
                return self
            self.stored = self._read_part(first, start, end)
            self.direct = None
            self.status = 206
            self.headers = {"Content-Range": f"bytes {start}-{self.size-1}/{self.size}"}
            self.next_offset = end+1
            self.deliver = end+1
            self.pool = self.stack.enter_context(ThreadPoolExecutor(max_workers=RANGE_WORKERS))
            self.pending = {}
            self._fill()
            return self
        except BaseException:
            self.stack.close()
            raise

    def __exit__(self, *exc):
        for future in getattr(self, "pending", {}).values():
            future.cancel()
        self.stack.close()

    def _read_part(self, response, start, end):
        if response.status != 206 or response.headers.get("Content-Range") != f"bytes {start}-{end}/{self.size}":
            raise ValueError("发布源返回的分段位置不正确，请重试。")
        length = end-start+1
        part = response.read(length+1)
        if len(part) != length:
            raise OSError("组件的分段未接收完整。")
        return part

    def _part(self, start, end):
        with self.request(self.name, f"bytes={start}-{end}") as response:
            return self._read_part(response, start, end)

    def _fill(self):
        while self.next_offset < self.size and len(self.pending) < RANGE_WORKERS:
            start = self.next_offset
            end = min(start+self.chunk_size,self.size)-1
            self.pending[start] = self.pool.submit(self._part, start, end)
            self.next_offset = end+1

    def read(self, limit):
        if self.direct is not None:
            return self.direct.read(limit)
        if not self.stored and self.deliver < self.size:
            self.stored = self.pending.pop(self.deliver).result()
            self.deliver += len(self.stored)
            self._fill()
        data, self.stored = self.stored[:limit], self.stored[limit:]
        return data


def _vendor_download(name, offset):
    if FILES[name][0] <= CHUNK:
        return _fetch(name, offset)
    return _PublisherStream(name, offset)


def _download(fetch, name, target, expected, progress=None):
    size, digest = expected
    if target.exists() or target.is_symlink():
        if not _ordinary(target):
            raise ValueError("组件暂存文件夹含有无效文件。")
        if _valid(target, expected):
            return
    offset = target.stat().st_size if target.exists() else 0
    if offset >= size:
        target.unlink()
        offset = 0
    try:
        response = fetch(name, offset)
    except HTTPError as exc:
        if not offset or exc.code != 416:
            raise
        target.unlink()
        offset = 0
        response = fetch(name, 0)
    with response as stream:
        status = getattr(stream, "status", 200)
        if status == 206:
            m = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", stream.headers.get("Content-Range", ""))
            if not m or tuple(map(int, m.groups())) != (offset, size-1, size):
                target.unlink(missing_ok=True)
                raise ValueError("发布源返回的断点位置不正确，请重试。")
        elif status == 200:
            offset = 0  # Some proxies ignore Range and return the entire DLL.
        else:
            raise ValueError("图形组件暂时无法下载，请重试。")
        with target.open("ab" if offset else "wb") as output:
            count = offset
            while True:
                block = stream.read(min(CHUNK, size - count + 1))
                if not block:
                    break
                if count + len(block) > size:
                    raise ValueError("组件大小与发布记录不符。")
                output.write(block)
                count += len(block)
                if progress:
                    progress(count, size)
            output.flush()
            os.fsync(output.fileno())
    if count < size:
        raise ValueError("下载未完成。再次点击安装会继续下载。")
    if _hash(target) != digest:
        target.unlink()
        raise ValueError("组件校验未通过，请重试。")


class FidelityFX:
    def __init__(self, paths, fetch=None):
        self.paths = paths
        self.parent = paths.local / "components" / "amd"
        self.root = self.parent / VERSION
        self.partials = self.parent / (VERSION + ".partial")
        from .component_store import compatible_larp
        self.shipped = compatible_larp(paths) / "bin" / "fsr"
        self.fetch = fetch or _vendor_download
        self._lock = threading.Lock()

    def locate(self, required=None, *, baseline=False):
        required = tuple(FILES) if required is None else tuple(required)
        if not required or any(name not in FILES for name in required):
            return None
        from .component_store import active, matches
        selected = None if baseline else active(self.paths, "fsr")
        if selected:
            if all(matches(selected["root"]/name, selected["files"][name]) for name in required):
                return selected["root"]
            return None
        if _ordinary(self.root, directory=True) and all(_valid(self.root/name, FILES[name]) for name in required):
            return self.root
        for ident in ("larp", "larp-amd"):
            engine = active(self.paths, ident)
            if engine:
                folder = engine["root"] / "bin/fsr"
                if all(_valid(folder / name, FILES[name]) for name in required):
                    return folder
        # Preserve the offline release and test fixture manifests. Only files actually
        # shipped in this build are accepted from its possibly read-only directory.
        manifest = read_json(self.shipped.parent.parent / "manifest.json", {})
        records = manifest.get("files", {})
        for name in required:
            record = records.get("bin/fsr/" + name)
            if not isinstance(record, dict) or not _valid(self.shipped/name, (record.get("bytes"), record.get("sha256"))):
                return None
        return self.shipped

    def status(self):
        from .component_store import active
        selected = active(self.paths, "fsr") or {}
        full = self.locate()
        upscaler = full or self.locate((LOADER, UPSCALER))
        framegen = full or self.locate((LOADER, FRAME_GENERATOR))
        pending = 0
        if _ordinary(self.partials, directory=True):
            for name, (size, _) in FILES.items():
                file = self.partials/name
                try:
                    if _ordinary(file):
                        pending += min(size, file.stat().st_size)
                except FileNotFoundError:
                    pass
        return {"ready":full is not None, "upscalerReady":upscaler is not None,
                "frameGenerationReady":framegen is not None,
                "path":str(full or upscaler or framegen or self.root),
                "version":selected.get("version", VERSION), "sourceUrl":SOURCE, "downloadBytes":sum(size for size, _ in FILES.values()),
                "partialBytes":pending}

    def _prepare(self):
        for directory in (self.paths.local, self.parent.parent, self.parent):
            if directory.exists() or directory.is_symlink():
                if _ordinary(directory, directory=True):
                    continue
                raise ValueError("组件目录不是普通文件夹。")
            directory.mkdir(parents=directory == self.paths.local, exist_ok=True)

    def _publish(self, staging):
        if not all(_valid(staging/name, expected) for name, expected in FILES.items()):
            raise ValueError("AMD 组件不完整，已保留当前安装。")
        previous = None
        if self.root.exists() or self.root.is_symlink():
            if not _ordinary(self.root, directory=True):
                raise ValueError("已安装组件的目录无效。")
            previous = self.parent / ("old-" + uuid.uuid4().hex)
            self.root.rename(previous)
        try:
            staging.rename(self.root)
        except BaseException:
            if previous is not None and not self.root.exists():
                previous.rename(self.root)
            raise
        if previous is not None:
            # Preserve unfamiliar files, including anything a user added to a prior install.
            for filename in FILES:
                old = previous / filename
                if _ordinary(old):
                    try:
                        old.unlink()
                    except OSError:
                        pass
            try:
                previous.rmdir()
            except OSError:
                pass
        return self.status()

    def _from_release(self):
        for asset in release_assets(self.paths, RELEASE_ASSET, size=RELEASE_SIZE):
            with tempfile.TemporaryDirectory(prefix="fsr-release-", dir=self.parent) as temp:
                stage = Path(temp) / "fsr"
                stage.mkdir()
                payload = Path(temp) / "release.zip"
                try:
                    asset.download(payload, sha256=RELEASE_SHA256)
                    with ZipFile(payload) as archive:
                        members = archive.infolist()
                        if len(members) > 32:
                            raise ValueError("AMD 组件包的文件清单无效。")
                        for name, (length, _) in FILES.items():
                            matches = [i for i in members if i.filename == name]
                            if (len(matches) != 1 or matches[0].file_size != length
                                    or matches[0].flag_bits & 1
                                    or stat.S_IFMT(matches[0].external_attr >> 16) not in (0, stat.S_IFREG)):
                                raise ValueError("AMD 组件包与当前版本不匹配。")
                            with archive.open(matches[0]) as reader, (stage / name).open("xb") as writer:
                                shutil.copyfileobj(reader, writer, CHUNK)
                    if not all(_valid(stage / name, spec) for name, spec in FILES.items()):
                        raise ValueError("AMD 组件未通过校验。")
                except (HTTPException, OSError, ValueError, BadZipFile, EOFError, RuntimeError, zlib.error):
                    continue
                return self._publish(stage)
        return None

    def install(self):
        if self.locate() is not None:
            return self.status()
        with self._lock:
            self._prepare()
            with _install_lock(self.parent):
                if self.locate() is not None:
                    return self.status()
                if self.fetch is _vendor_download:
                    mirrored = self._from_release()
                    if mirrored is not None:
                        return mirrored
                    if sole_cnb(self.paths.bundle):
                        raise ValueError("AMD 图形组件下载失败，请稍后重试。")
                self.partials.mkdir(exist_ok=True)
                if not _ordinary(self.partials, directory=True):
                    raise ValueError("组件暂存目录无效。")
                # Publish only our three exact files, never extra DLLs from a staging directory.
                if any(p.name not in FILES for p in self.partials.iterdir()):
                    raise ValueError("组件暂存目录含有额外文件。")
                try:
                    with ThreadPoolExecutor(max_workers=3) as pool:
                        jobs = [pool.submit(_download, self.fetch, name, self.partials/name, record)
                                for name, record in FILES.items()]
                        for job in jobs:
                            job.result()
                except (OSError, URLError, TimeoutError) as error:
                    raise ValueError("暂时无法连接 AMD 发布源；已下载的部分会保留。") from error
                return self._publish(self.partials)

    def import_from(self, folder):
        source = Path(folder)
        if not source.is_absolute() or not _ordinary(source, directory=True):
            raise ValueError("请选择包含 AMD FSR 组件的文件夹。")
        if not all(_valid(source/name, expected) for name, expected in FILES.items()):
            raise ValueError("所选文件夹缺少与当前播放器匹配的 AMD 图形组件。")
        if self.locate() is not None:
            return self.status()
        with self._lock:
            self._prepare()
            with _install_lock(self.parent):
                if self.locate() is not None:
                    return self.status()
                # A fresh local source must be checked again after copying.
                with tempfile.TemporaryDirectory(prefix="import-", dir=self.parent) as tmp:
                    stage = Path(tmp) / "fsr"
                    stage.mkdir()
                    for name in FILES:
                        shutil.copyfile(source/name, stage/name)
                    return self._publish(stage)

