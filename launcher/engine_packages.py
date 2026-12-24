"""Install the optional Windows engines into versioned, per-user component folders."""
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
from dataclasses import dataclass, replace
from functools import lru_cache
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import uuid
from zipfile import BadZipFile, ZipFile

from .fidelityfx import _install_lock, _ordinary
from .paths import read_json
from .component_mirrors import release_assets
from .online_updates import sole_cnb


@dataclass(frozen=True)
class EngineRelease:
    name: str
    version: str
    url: str
    source_url: str
    size: int
    sha256: str
    inventory_sha256: str
    exe: str
    asset: str = ""


_AMD = "https://git.larpcity.xyz/larpcity/larp/releases"
_DARNER = "https://git.gtahub.st/TrustNo1/Darner/releases"
PACKAGES = {
    "larp-amd": EngineRelease(
        "LARP · AMD", "v1.3.1-amd-rc.1",
        _AMD + "/download/v1.3.1-amd-rc.1/larp-v1.3.1-amd-rc.1-windows-amd-FULL.zip",
        _AMD + "/tag/v1.3.1-amd-rc.1", 133506589,
        "73964bbbb6c3ff51ddeb1cdb353b21134c966549645f53e1a86f76254a1b6683",
        "e098f5c47855a7e22cd7ec5186728fc4173d8c8c6edf9e95560d691c17c68654", "bin/larp.exe"),
    "darner": EngineRelease(
        "Darner", "v2026.12.08.01", _DARNER + "/download/v2026.12.08.01/darner.exe",
        _DARNER + "/tag/v2026.12.08.01", 31400960,
        "8af09ac299e4fe8caacf60412d71be3bdf0c466f5cd5feb7322bdd54771e25c3",
        "030bddd69c38c7852b599e3854334b8e6e9ea6a772d71e436e15aca8b5838ead", "bin/darner.exe"),
}
_AMD_CLUB = replace(
    PACKAGES["larp-amd"], asset="larp-v1.3.1-amd-rc.1-club-x64.zip", size=74185128,
    sha256="9126078bd963ccb64dc9533f4b31ca083976d68f2199a0ccd32413f95797f549",
    inventory_sha256="d65107f58c6412fce89c4a0e0480948ba2b0a873ec5b5a99b075002724cc24c0")
_AMD_FILES = {
    "bin/larp.exe", "bin/msvcp140.dll", "bin/vcruntime140.dll", "bin/vcruntime140_1.dll",
    "bin/D3D12/D3D12Core.dll", "BUILD.txt", "README.txt", "LICENSE.txt", "controls.example.ini",
    "bin/fsr/amd_fidelityfx_loader_dx12.dll", "bin/fsr/amd_fidelityfx_upscaler_dx12.dll",
    "bin/fsr/amd_fidelityfx_framegeneration_dx12.dll",
}
_AMD_SHADER = re.compile(r"bin/shader-replace/(?:heap-[0-9]+/)?[0-9a-f]{16}\.(?:compute|pixel)\.(?:dxil|interface|views)")
_MIB = 1024 * 1024
_WORKING = {"waiting", "downloading", "installing"}


def _release(ident):
    if not isinstance(ident, str) or ident not in PACKAGES:
        raise ValueError("请选择列表中的可选内核。")
    return PACKAGES[ident]


def _request(release, offset):
    headers = {"User-Agent": "GTA6Club-engine-installer", "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    stream = urlopen(Request(release.url, headers=headers), timeout=45)
    if urlsplit(stream.geturl()).scheme != "https":
        stream.close()
        raise ValueError("内核下载地址需要使用 HTTPS。")
    return stream


def _inventory_hash(files):
    canonical = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf8")
    return hashlib.sha256(canonical).hexdigest()


@lru_cache(maxsize=1024)
def _file_hash(path, size, mtime_ns, ctime_ns, ino):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(_MIB), b""):
            digest.update(block)
    return digest.hexdigest()


def _verified(path, size, sha256):
    if not _ordinary(path):
        return False
    info = path.stat()
    return info.st_size == size and _file_hash(path, size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino) == sha256


def _manifest(release, files):
    platform = "windows-x86_64-amd" if release.exe == "bin/larp.exe" else "windows-x86_64"
    value = {"coreVersion": release.version, "platform": platform, "sourceUrl": release.source_url,
             "packageSha256": release.sha256, "files": files}
    if release.asset:
        value["releaseAsset"] = release.asset
    else:
        value["downloadUrl"] = release.url
    return value


def _installed(root, release):
    try:
        manifest = root / "manifest.json"
        if not _ordinary(root, directory=True) or not _ordinary(manifest) or manifest.stat().st_size > _MIB:
            return False
        value = read_json(manifest, {})
        if (release == PACKAGES["larp-amd"] and release.version == _AMD_CLUB.version
                and value.get("packageSha256") == _AMD_CLUB.sha256):
            release = _AMD_CLUB
        files = value.get("files")
        if not isinstance(files, dict) or _inventory_hash(files) != release.inventory_sha256 or value != _manifest(release, files):
            return False
        # FindFirstFile supplies each file's size and timestamps. Walk each directory once when the UI polls.
        groups = {}
        for relative_name, item in files.items():
            relative = Path(relative_name)
            groups.setdefault(relative.parent, {})[relative.name] = item
        directories = {ancestor for folder in groups for ancestor in (folder, *folder.parents)}
        if not all(_ordinary(root / folder, directory=True) for folder in directories):
            return False
        for folder, expected in groups.items():
            with os.scandir(root / folder) as entries:
                for entry in entries:
                    item = expected.pop(entry.name, None)
                    if item is None:
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if (not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                            or info.st_size != item["bytes"] or
                            _file_hash(Path(entry.path), info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino) != item["sha256"]):
                        return False
            if expected:
                return False
        return True
    except (OSError, ValueError, RecursionError):
        return False


def _download(release, target, fetch, progress):
    if target.exists() or target.is_symlink():
        if not _ordinary(target):
            raise ValueError("临时下载路径无效。")
        if _verified(target, release.size, release.sha256):
            return
        if target.stat().st_size >= release.size:
            target.unlink()
    offset = target.stat().st_size if target.is_file() else 0
    try:
        response = fetch(release, offset)
    except HTTPError as error:
        if not offset or error.code != 416:
            raise
        error.close()
        target.unlink()
        offset = 0
        response = fetch(release, 0)
    with response as stream:
        code = getattr(stream, "status", 200)
        if code == 206:
            if stream.headers.get("Content-Range") != f"bytes {offset}-{release.size-1}/{release.size}":
                raise ValueError("发布源返回的续传位置无效，请重试。")
        elif code == 200:
            offset = 0
        else:
            raise ValueError("发布源未返回内核文件，请稍后重试。")
        count = offset
        progress(count)
        with target.open("ab" if offset else "wb") as output:
            while True:
                block = stream.read(min(_MIB, release.size + 1 - count))
                if not block:
                    break
                if count + len(block) > release.size:
                    raise ValueError("内核大小与发布记录不符。")
                output.write(block)
                count += len(block)
                progress(count)
    if count != release.size:
        raise ValueError("下载中断。再次下载时会尝试续传。")
    if not _verified(target, release.size, release.sha256):
        target.unlink()
        if offset:
            # The prefix may be from a previous, faulty mirror. Give the
            # responding source one complete attempt with no inherited bytes.
            return _download(release, target, fetch, progress)
        raise ValueError("下载的内核未通过校验，请重新下载。")


def _unpack_amd(payload, stage):
    files = {}
    with ZipFile(payload) as archive:
        for item in archive.infolist():
            if not item.filename.startswith("Larp/") or item.is_dir():
                continue
            name = item.filename[len("Larp/"):]
            if name not in _AMD_FILES and not _AMD_SHADER.fullmatch(name):
                continue
            if (name in files or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG)
                    or item.file_size > 64 * _MIB):
                raise ValueError("内核压缩包的文件清单无效。")
            dest = stage / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, dest.open("xb") as target:
                digest = hashlib.sha256()
                for block in iter(lambda: source.read(_MIB), b""):
                    target.write(block)
                    digest.update(block)
            files[name] = {"bytes": item.file_size, "sha256": digest.hexdigest()}
    return files


def _install_payload(payload, stage, release):
    stage.mkdir()
    if release.exe == "bin/larp.exe":
        files = _unpack_amd(payload, stage)
    else:
        dest = stage / release.exe
        dest.parent.mkdir()
        shutil.copyfile(payload, dest)
        files = {release.exe: {"bytes": release.size, "sha256": release.sha256}}
    if _inventory_hash(files) != release.inventory_sha256:
        raise ValueError("解包后的文件与该版本发布清单不符。")
    (stage / "manifest.json").write_text(json.dumps(_manifest(release, files), indent=2), encoding="utf8")
    if not _installed(stage, release):
        raise ValueError("内核文件未通过安装校验。")


def _publish(stage, root):
    previous = None
    if root.exists() or root.is_symlink():
        if not _ordinary(root, directory=True):
            raise ValueError("已安装内核的路径无效。")
        previous = root.parent / (".repair-" + uuid.uuid4().hex)
        root.rename(previous)
    try:
        stage.rename(root)
    except OSError:
        if previous is not None and not root.exists():
            previous.rename(root)
        raise
    # Old versions have their own directories. This copy is only replaced during repair.
    if previous is not None:
        # The damaged installation may contain user-added files. Leave those in the repair copy.
        managed_files = (*read_json(root / "manifest.json", {})["files"], "manifest.json")
        for name in managed_files:
            dest = previous / name
            if _ordinary(dest) and all(_ordinary(p, directory=True) for p in dest.parents if previous in p.parents):
                try:
                    dest.unlink()
                except OSError:
                    pass
        directories = {previous / Path(name).parent for name in managed_files}
        for folder in sorted(directories, key=lambda path: len(path.parts), reverse=True):
            while folder != previous.parent:
                if not all(_ordinary(p, directory=True) for p in (folder, *folder.parents)
                           if p == previous or previous in p.parents):
                    break
                try:
                    folder.rmdir()
                except OSError:
                    break
                folder = folder.parent


class EnginePackages:
    def __init__(self, paths, fetch=None):
        self.paths = paths
        self.base = paths.local / "components" / "engines"
        self.fetch = fetch or _request
        self._lock = threading.RLock()
        self._jobs = {}

    def root(self, ident):
        release = _release(ident)
        return self.base / ident / release.version

    def executable(self, ident):
        return self.root(ident) / _release(ident).exe

    def transfer_status(self):
        with self._lock:
            return [dict(id=ident, state={"installing": "applying", "ready": "done"}.get(job["state"], job["state"]),
                         received=job["received"], size=job.get("size", _release(ident).size),
                         source=job.get("provider", ""), message=job.get("error", ""))
                    for ident, job in self._jobs.items()]

    def status(self, ident):
        release = _release(ident)
        root = self.root(ident)
        with self._lock:
            job = self._jobs.get(ident, {})
            state, received, error = job.get("state", "available"), job.get("received", 0), job.get("error", "")
            size, provider = job.get("size", release.size), job.get("provider", "")
        ready = state not in _WORKING and _installed(root, release)
        if ready:
            state, received, error = "ready", size, ""
        elif state == "ready":
            state, received = "available", 0
        return {"id": ident, "name": release.name, "version": release.version, "ready": ready, "state": state,
                "receivedBytes": received, "downloadBytes": size, "error": error,
                "sourceUrl": release.source_url, "provider": provider,
                "path": str(root), "executable": str(root / release.exe),
                "keyboardCompatibility": "classic" if ident == "larp-amd" else "darner"}

    def _set(self, ident, state, received=None, error=""):
        with self._lock:
            job = self._jobs[ident]
            job.update(state=state, error=error)
            if received is not None:
                job["received"] = received

    def _prepare(self, parent):
        for folder in (self.paths.local, self.base.parent, self.base, parent):
            folder.mkdir(parents=folder == self.paths.local, exist_ok=True)
            if not _ordinary(folder, directory=True):
                raise ValueError("内核安装目录无效。")

    def _sources(self, ident, release):
        if self.fetch is _request:
            name = f"darner-{release.version}.exe"
            published = release
            if ident == "larp-amd":
                published = _AMD_CLUB
                name = published.asset
            cnb_name = f"darner-{release.version}-upstream.exe" if ident == "darner" else name
            for route in release_assets(self.paths, name, size=published.size, cnb_filename=cnb_name):
                yield published, route.provider, lambda _, offset: route.open(offset)
            if sole_cnb(self.paths.bundle):
                raise ValueError("内核下载失败，请稍后重试。")
        yield release, "作者发布源", self.fetch

    def _obtain(self, ident, release, root):
        for package, provider, fetch in self._sources(ident, release):
            with self._lock:
                self._jobs[ident].update(provider=provider, size=package.size)
            self._set(ident, "downloading", 0)
            payload = root.parent / (package.sha256 + ".part")
            try:
                _download(package, payload, fetch, lambda n: self._set(ident, "downloading", n))
            except (HTTPException, OSError, ValueError):
                if fetch is self.fetch:
                    raise
                continue
            self._set(ident, "installing", package.size)
            with tempfile.TemporaryDirectory(prefix=".extract-", dir=root.parent) as tmp:
                stage = Path(tmp) / "engine"
                _install_payload(payload, stage, package)
                _publish(stage, root)
            payload.unlink(missing_ok=True)
            return

    def _run(self, ident, event):
        release = _release(ident)
        root = self.root(ident)
        try:
            self._prepare(root.parent)
            with _install_lock(root.parent, "另一窗口正在安装此内核，请稍后重试。"):
                if not _installed(root, release):
                    self._obtain(ident, release, root)
            self._set(ident, "ready")
        except (HTTPException, URLError, TimeoutError, ConnectionError) as exc:
            self._set(ident, "error", error="暂时无法连接内核发布源，可重试下载。" + (f"（HTTP {exc.code}）" if isinstance(exc, HTTPError) else ""))
        except (OSError, ValueError, BadZipFile) as exc:
            self._set(ident, "error", error=str(exc))
        finally:
            with self._lock:
                event.set()

    def _begin(self, ident):
        if self.status(ident)["ready"]:
            return None
        with self._lock:
            job = self._jobs.get(ident)
            if job and not job["event"].is_set():
                return job["event"]
            event = threading.Event()
            self._jobs[ident] = {"state": "waiting", "received": 0, "event": event}
            threading.Thread(target=self._run, args=(ident, event), name="install-" + ident, daemon=True).start()
            return event

    def start(self, ident):
        self._begin(ident)
        return self.status(ident)

    def install(self, ident):
        event = self._begin(ident)
        if event:
            event.wait()
        result = self.status(ident)
        if not result["ready"]:
            raise ValueError(result["error"] or "内核安装中断，请重试。")
        return result
