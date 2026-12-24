"""Install pinned community graphics files from local archives or their publishers."""
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import os
from pathlib import Path
import shutil
import tempfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from . import component_store as store
from .component_mirrors import release_assets, retry_pinned
from .online_updates import sole_cnb
from .fidelityfx import _PublisherStream, _download


@dataclass(frozen=True)
class Package:
    url: str
    size: int
    sha256: str
    files: dict  # Payload-relative name -> (uncompressed size, SHA-256).
    github_asset: int = 0
    bundled_archive: str = ""

    @property
    def name(self):
        return self.url.rsplit("/", 1)[-1]


def matches(file, spec):
    return store.matches(store.safe_location(file), {"bytes": spec[0], "sha256": spec[1]})


def complete(folder, files):
    if files and not folder.is_dir():
        return False
    return all(matches(folder / name, spec) for name, spec in files.items())


def bundled(paths, ident, version):
    return store.safe_location(paths.bundle / "runtime/Extensions" / ident / version)


def _extract(archive, files, stage):
    found = set()
    with ZipFile(archive) as z:
        members = z.infolist()
        if len(members) > 6000:
            raise ValueError("扩展包文件数量超出限制。")
        for name, (size, digest) in files.items():
            choices = [m for m in members if ("/" + m.filename).lower().endswith("/" + name.lower()) and m.file_size == size]
            if not choices:
                continue
            if len(choices) != 1 or choices[0].flag_bits & 1:
                raise ValueError("扩展包包含重复或加密文件：" + name)
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            checksum = hashlib.sha256()
            with z.open(choices[0]) as src, target.open("wb") as dst:
                for block in iter(lambda: src.read(1 << 20), b""):
                    dst.write(block)
                    checksum.update(block)
            if target.stat().st_size != size or checksum.hexdigest() != digest:
                raise ValueError("扩展文件校验失败：" + name)
            found.add(name)
    return found


def _request(url, byte_range):
    headers = {"Range": byte_range, "Accept-Encoding": "identity", "Accept": "application/octet-stream", "User-Agent": "GTA6Club-Graphics"}
    stream = urlopen(Request(url, headers=headers), timeout=25)
    final = urlsplit(stream.geturl())
    if final.scheme != "https" or final.hostname not in {
            "github.com", "api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
            "gh-proxy.com", "reshade.me"}:
        stream.close()
        raise ValueError("扩展下载跳转到了未知来源。")
    return stream


def fetch_archive(paths, package, folder, *, author_only=False, report=None):
    part = store.safe_location(folder / (package.sha256 + ".part"))
    folder.mkdir(parents=True, exist_ok=True)
    if not matches(part, (package.size, package.sha256)):
        for mirror in (() if author_only else retry_pinned(release_assets, paths, package.name, size=package.size, limit=package.size)):
            try:
                def fetch_mirror(_, offset):
                    return mirror.open(offset)
                def progress(received, total):
                    if report:
                        report("downloading", received, total, mirror.provider)
                _download(fetch_mirror, mirror.url, part, (package.size, package.sha256), progress)
                return part
            except (HTTPException, OSError, ValueError):
                continue
        if sole_cnb(paths.bundle) or not package.url.startswith("https://"):
            raise ValueError("暂时无法下载，请稍后重试。")
        def fetch(url, offset):
            return _PublisherStream(url, offset, size=package.size, request=_request, chunk_size=4 << 20)
        urls = [package.url]
        if package.github_asset:
            repo = urlsplit(package.url).path.split("/releases/")[0]
            urls.append(f"https://api.github.com/repos{repo}/releases/assets/{package.github_asset}")
            if not author_only:
                urls.append("https://gh-proxy.com/" + package.url)
        for url in urls:
            try:
                if report:
                    label = urlsplit(url).hostname
                    _download(fetch, url, part, (package.size, package.sha256), lambda n,s:report("downloading", n, s, label))
                else:
                    _download(fetch, url, part, (package.size, package.sha256))
                return part
            except (HTTPException, OSError, ValueError) as error:
                last_error = error
        raise ValueError("未能取得 " + package.name + "。可重试续传，或将原发行包放在 Club EXE 旁。") from last_error
    return part


def install(paths, folder, packages, *, source=None, previous=None, alternate=None, builtin=None, report=None):
    files = {name: spec for p in packages for name, spec in p.files.items()}
    if not source and complete(folder, files):
        return
    store.safe_location(folder).mkdir(parents=True, exist_ok=True)
    entry = os.environ.get("GTA6CLUB_ENTRY_EXE")
    siblings = [Path(entry).parent] if entry else [paths.bundle]
    if entry and Path(entry).is_absolute():
        siblings.append(Path(entry).parent / "components")
    downloaded = []
    with tempfile.TemporaryDirectory(dir=folder.parent) as temporary:
        stage = Path(temporary)
        missing = {name for name, spec in files.items() if not matches(folder / name, spec)}
        try:
            if source:
                source = Path(source)
                if not source.is_absolute() or not store.ordinary(source) or source.stat().st_size > 512 << 20:
                    raise ValueError("请选择完整的扩展发行包。")
                supplied = _extract(source, files, stage)
                if not supplied:
                    raise ValueError("所选文件与此扩展的发行版本不匹配。")
                siblings.insert(0, source.parent)
                missing -= supplied
            for local in (builtin, previous):
                if local is None:
                    continue
                for name in tuple(missing):
                    if matches(local / name, files[name]):
                        dest = stage / name
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(local / name, dest)
                        missing.remove(name)
            for package in packages:
                needed = {n: package.files[n] for n in package.files if n in missing}
                if not needed:
                    continue
                if package.bundled_archive:
                    archive = store.previous_asset(paths, package.bundled_archive, dict(bytes=package.size, sha256=package.sha256))
                    if not matches(archive, (package.size, package.sha256)) and sole_cnb(paths.bundle):
                        archive = fetch_archive(paths, package, folder.parent / ".downloads", report=report)
                        downloaded.append(archive)
                    if not matches(archive, (package.size, package.sha256)):
                        raise ValueError("内置组件缺失或校验失败，请重新打开 GTA 6 Club，或重新获取完整启动器。")
                else:
                    names = [package.name] + ([alternate] if alternate else [])
                    archive = next((parent / n for parent in siblings for n in names if store.ordinary(parent / n)), None)
                    if archive is None:
                        archive = fetch_archive(paths, package, folder.parent / ".downloads", **({"report": report} if report else {}))
                        downloaded.append(archive)
                if report:
                    report("verifying", package.size, package.size, package.name)
                if _extract(archive, needed, stage) != set(needed):
                    raise ValueError("扩展包缺少必要文件，请重新选择：" + archive.name)
            # Commit only verified payloads. A retry can reuse every completed file.
            for name, spec in files.items():
                staged = stage / name
                if staged.is_file():
                    if not matches(staged, spec):
                        raise ValueError("扩展文件在准备时发生变化：" + name)
                    dest = store.safe_location(folder / name)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(staged, dest)
        except (BadZipFile, EOFError) as e:
            raise ValueError("扩展压缩包不完整，请重新下载。") from e
    for part in downloaded:
        part.unlink(missing_ok=True)


def remove(folder, files):
    owned = [store.safe_location(folder / name) for name in files]
    for file, spec in zip(owned, files.values()):
        if file.exists() and not matches(file, spec):
            raise ValueError("扩展文件已被其他程序修改：" + file.name)
    for file in owned:
        file.unlink(missing_ok=True)
