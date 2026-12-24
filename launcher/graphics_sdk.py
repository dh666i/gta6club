"""Install optional NVIDIA libraries from their supplier into this Windows user's profile."""
import hashlib
from http.client import HTTPException
import os
import stat
import tempfile
import threading
import time
import uuid
import zlib
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError, URLError
from zipfile import BadZipFile, ZipFile

from .fidelityfx import _install_lock, _ordinary
from . import graphics_sources
from . import __version__
from .component_mirrors import ReleaseAsset, release_assets
from .online_updates import sole_cnb

VERSION = "310.9.16"
STREAMLINE = "2.14.16"
SOURCE = "https://github.com/NVIDIA/DLSS/tree/v310.9.16/lib/Windows_x86_64/rel"
RAW = "https://raw.githubusercontent.com/NVIDIA/DLSS/v310.9.16/lib/Windows_x86_64/rel/"
STREAMLINE_SOURCE = "https://github.com/NVIDIA-RTX/Streamline/releases/tag/v2.14.16"
_ARCHIVE_SIZE = graphics_sources.ARCHIVE_SIZE
_ARCHIVE_SHA256 = graphics_sources.ARCHIVE_SHA256
# Offsets and deflated lengths in this exact NVIDIA archive's bin/x64 release directory.
# The independently pinned uncompressed size and SHA-256 below authenticate each member.
_RANGES = {
    "nvngx_dlss.dll": (2278997, 31123363), "nvngx_dlssg.dll": (54977042, 3740014),
    "sl.common.dll": (58724780, 390611), "sl.dlss_g.dll": (59659917, 291415),
    "sl.dlss.dll": (59951381, 194963), "sl.interposer.dll": (60146399, 284521),
    "sl.pcl.dll": (61120315, 167273), "sl.reflex.dll": (61287639, 180986),
}
NGX = {
    "nvngx_dlss.dll": (58956912, "d00b5b0ab29c3ca101b70c3a5ecb3a01b7ef33766a3383a28a18623083e6123e"),
    "nvngx_dlssg.dll": (7506544, "8d59d49b36410dd6b62fef2503a5871d347415bd85d943fa0848563a95dd50c7"),
}
SL = {
    "sl.common.dll": (843904, "38eea3b4209afc455636ea372b5933d65fcc13becec6c84d101dcfc4d8648f75"),
    "sl.dlss.dll": (422016, "18871eea87c90345da97d8109faa81ea7d5840e8d99b51b55b0e46cfa177f84e"),
    "sl.dlss_g.dll": (637056, "3ed9538df724993bea8a050195a6a78b9c8c8a566d5b05ade477aab3c390e90f"),
    "sl.interposer.dll": (652928, "b1d7395aebd7b9722841d64dcf7433680020b6a8e421f851c16d5ba0c2182edf"),
    "sl.pcl.dll": (360064, "5698c38e722318681f215c9fe68e45b9bedd51378acc699d8eee26e961e57770"),
    "sl.reflex.dll": (388736, "443577e869352436ff7ec8f4d9c90418d3e95368436ce219261e0f4f07a38122"),
}


@lru_cache(maxsize=48)
def _hash(path, size, mtime, ident):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid(folder, specs):
    for name, (size, sha) in specs.items():
        path = folder / name
        try:
            st = path.lstat()
            if (not stat.S_ISREG(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400
                    or st.st_size != size or _hash(path, size, st.st_mtime_ns, st.st_ino) != sha):
                return False
        except OSError:
            return False
    return True


def _receive(stream, path, spec, progress=None):
    limit, expected = spec
    total = 0
    digest = hashlib.sha256()
    with path.open("xb") as target:
        while True:
            chunk = stream.read(min(1024 * 1024, limit + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise ValueError("组件大小与发布记录不符。")
            digest.update(chunk)
            target.write(chunk)
            if progress:
                progress(total)
    if total != limit or digest.hexdigest() != expected:
        raise ValueError("NVIDIA 组件未通过文件校验，请检查下载或所选版本。")


def _request_archive(start=None, end=None):
    return graphics_sources.publisher(start, end)


def _inflate(stream, dest, compressed_size, spec, progress):
    size, expected = spec
    inflater = zlib.decompressobj(-zlib.MAX_WBITS)
    digest = hashlib.sha256()
    remaining = compressed_size
    total = 0
    with dest.open("xb") as target:
        while remaining:
            data = stream.read(min(256 * 1024, remaining))
            if not data:
                raise ValueError("NVIDIA 组件的下载意外中断，请重试。")
            remaining -= len(data)
            progress(compressed_size - remaining)
            expanded = inflater.decompress(data, size - total + 1)
            total += len(expanded)
            if total > size or inflater.unused_data or inflater.unconsumed_tail:
                raise ValueError("NVIDIA 压缩数据与发布记录不符。")
            target.write(expanded)
            digest.update(expanded)
    if not inflater.eof or stream.read(1) or total != size or digest.hexdigest() != expected:
        raise ValueError("NVIDIA 组件未通过文件校验，请重新下载。")


def _streamline_files(fetch, stage, missing, specs, update, ranges=None, archive_size=None, allow_full=True):
    ranges = _RANGES if ranges is None else ranges
    archive_size = _ARCHIVE_SIZE if archive_size is None else archive_size
    transfer_size = sum(ranges[n][1] for n in missing)
    transferred = 0
    update(0, transfer_size)
    names = iter(missing)
    for name in names:
        start, length = ranges[name]
        end = start + length - 1
        try:
            response = fetch(start, end)
        except HTTPError as error:
            if error.code != 416 or not allow_full:
                raise
            error.close()
            response = fetch(None, None)
        with response as stream:
            if stream.status == 206:
                if stream.headers.get("Content-Range") != f"bytes {start}-{end}/{archive_size}":
                    raise ValueError("NVIDIA 发布源返回的分段位置无效，请重新下载。")
                _inflate(stream, stage / name, length, specs[name], lambda count: update(transferred + count, transfer_size))
                transferred += length
            elif stream.status == 200:
                if not allow_full:
                    raise ValueError("此线路仅支持分段下载。")
                # Some proxies only serve whole assets. Consume this response once, then extract the named libraries.
                archive = stage.parent / "streamline.zip"
                archive.unlink(missing_ok=True)
                _receive(stream, archive, (archive_size, _ARCHIVE_SHA256), lambda count: update(count, archive_size))
                with ZipFile(archive) as verified_zip:
                    for filename in (name, *names):
                        with verified_zip.open("bin/x64/" + filename) as member:
                            _receive(member, stage / filename, specs[filename])
                return
            else:
                raise ValueError("NVIDIA 发布源暂时无法下载，请重试。")


class _Superseded(Exception):
    """The player chose an offline source while this worker was downloading."""


class GraphicsSDK:
    def __init__(self, paths, fetch=None, fetch_archive=None):
        self.paths = paths
        self.root = paths.local / "components" / "nvidia" / VERSION
        from .component_store import compatible_larp
        self.shipped = compatible_larp(paths) / "bin" / "dlss"
        player = getattr(paths, "player", paths.local / "library" / "player")
        self.player = player
        self.darner = player / "Darner" / "nvidia-sdk" / "Streamline" / "bin" / "x64"
        self.fetch = fetch
        self.fetch_archive = fetch_archive
        self._lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._token = None
        self._choice = None
        self._transfer = dict(state="idle", phase="idle", source="", receivedBytes=0, totalBytes=0, error="", complete=False)

    @contextmanager
    def _write_lock(self):
        with self._lock:
            for folder in (self.paths.local, self.paths.local / "components", self.root.parent):
                folder.mkdir(parents=folder == self.paths.local, exist_ok=True)
                if not _ordinary(folder, directory=True):
                    raise ValueError("NVIDIA 组件安装目录无效。")
            with _install_lock(self.root.parent, "另一窗口正在安装 NVIDIA 图形组件，请稍后重试。"):
                yield

    def transfer_status(self):
        with self._state_lock:
            return self._transfer.copy()

    def status(self):
        return self._selected(self.baseline_status(), self._managed_folders())

    def _required_plugins(self):
        # LarpCity uses NGX directly for super-resolution. Its five Streamline
        # plugins handle frame generation only. VODKA needs the full SDK.
        from .component_store import active
        if getattr(self.paths, "selected_engine", None) == "larp":
            engine = active(self.paths, "larp")
            if engine and engine.get("files"):
                required = {n: spec for n, spec in SL.items() if n != "sl.dlss.dll"}
                if ("bin/dlss/sl.dlss.dll" not in engine["files"]
                        and all("bin/dlss/" + n in engine["files"] for n in required)
                        and _valid(engine["root"] / "bin/dlss", required)):
                    return required
        return SL

    def baseline_status(self):
        complete = None
        ready = None
        sources = self._managed_folders()
        required = self._required_plugins()
        for folder in sources:
            if _valid(folder, NGX):
                if ready is None:
                    ready = folder
                if _valid(folder, required):
                    complete = folder
                    break
        if complete:
            missing = 0
        else:
            missing = sum(_RANGES[name][1] for name, spec in {**NGX, **required}.items()
                          if not any(_valid(folder, {name: spec}) for folder in sources))
        return self._describe(complete or ready or self.root, ready is not None, complete is not None, missing)

    def _selected(self, result, sources):
        from . import component_store as store
        import shutil
        dlss = store.active(self.paths, "dlss")
        streamline = store.active(self.paths, "streamline")
        if not dlss and not streamline:
            return result
        components = {}
        required = self._required_plugins()
        for names, release in ((NGX, dlss or streamline), (SL if streamline else required, streamline)):
            if release:
                group = {n: (release["root"]/n, release["files"][n]) for n in names}
                if not all(store.matches(p, spec) for p,spec in group.values()):
                    raise ValueError("图形组件校验失败，请在组件更新页回退。")
                components.update(group)
            else:
                folder = next((p for p in sources if _valid(p, names)), None)
                if folder:
                    components.update({n:(folder/n, {"bytes": size, "sha256": sha}) for n,(size,sha) in names.items()})
        ngx = all(n in components for n in NGX)
        full = ngx and all(n in components for n in required)
        origins = {p.parent for p,_ in components.values()}
        if len(origins) == 1:
            root = origins.pop()
        else:
            key = hashlib.sha256(store.canonical({n:s for n,(_,s) in components.items()})).hexdigest()
            parent = store.safe_location(store.base_dir(self.paths) / "graphics")
            parent.mkdir(parents=True, exist_ok=True)
            root = parent / key
            if not root.exists():
                with tempfile.TemporaryDirectory(dir=parent) as tmp:
                    stage = Path(tmp)/"x64"
                    stage.mkdir()
                    for name, (source, expected) in components.items():
                        shutil.copyfile(source, stage/name)
                        if not store.matches(stage/name, expected):
                            raise ValueError("图形组件在准备过程中发生变化。")
                    try:
                        stage.rename(root)
                    except OSError:
                        if not root.is_dir():
                            raise
            if not all(store.matches(root/n, spec) for n,(_,spec) in components.items()):
                raise ValueError("图形组件组合校验失败。")
        result.update(path=str(root), ready=ngx, streamlineReady=full,
                      streamlineDownloadBytes=0 if full else result["streamlineDownloadBytes"])
        if dlss:
            result["version"] = dlss["version"]
        elif streamline:
            from .components import _four_part_version
            result["version"] = _four_part_version(root / "nvngx_dlss.dll") or "随 Streamline 提供"
        if streamline:
            result["streamlineVersion"] = streamline["version"]
        return result

    def _describe(self, folder, ready, complete, missing):
        with self._state_lock:
            transfer = self._transfer.copy()
        return {"ready": ready, "streamlineReady": complete, "path": str(folder),
                "version": VERSION, "sourceUrl": SOURCE, "streamlineUrl": STREAMLINE_SOURCE,
                "streamlineVersion": STREAMLINE, "streamlineDownloadBytes": missing, "streamlineArchiveBytes": _ARCHIVE_SIZE,
                "downloadBytes": sum(n for n, _ in NGX.values()), "transfer": transfer}

    def _managed_folders(self):
        from .component_store import active, previous_bundles, safe_location
        folders = [self.root, self.shipped, self.darner]
        current = self.paths.bundle / "runtime/Larp/bin/dlss"
        if current != self.shipped:
            folders.append(current)
        engine = active(self.paths, "larp")
        if engine:
            folders.append(engine["root"] / "bin/dlss")
        entry = os.environ.get("GTA6CLUB_ENTRY_EXE", "")
        if entry and Path(entry).is_absolute():
            folders.append(Path(entry).parent / "ClubGraphics/NVIDIA/bin/x64")
        # Earlier single-file builds also shipped the graphics DLLs without a LARP executable.
        for previous in previous_bundles(self.paths):
            folder = previous / "runtime/Larp/bin/dlss"
            if folder not in folders and _ordinary(folder, directory=True):
                try:
                    folders.append(safe_location(folder))
                except ValueError:
                    continue
        return folders

    def _sibling_archives(self, complete):
        entry = Path(os.environ.get("GTA6CLUB_ENTRY_EXE", ""))
        if not entry.is_absolute():
            return
        names = [f"GTA6Club-v{__version__}-NVIDIA-offline.zip", f"streamline-sdk-v{STREAMLINE}.zip"]
        if not complete:
            names.append(f"DLSS-{VERSION}.zip")
        for name in names:
            candidate = entry.parent / name
            if _ordinary(candidate):
                yield candidate

    def _install_sibling(self, temp, complete, token):
        from .graphics_offline import stage_offline
        required = {**NGX, **SL} if complete else NGX
        for archive in self._sibling_archives(complete):
            self._report(token, phase="importing", source=archive.name)
            with tempfile.TemporaryDirectory(prefix="offline-", dir=temp) as scratch:
                stage = Path(scratch) / "x64"
                stage.mkdir()
                try:
                    stage_offline(archive, stage, complete=complete)
                    if not _valid(stage, required):
                        continue
                except (OSError, ValueError, BadZipFile, KeyError, RuntimeError, EOFError, zlib.error):
                    continue
                self._report(token, phase="installing")
                installed = {name: spec for name, spec in {**NGX, **SL}.items() if (stage / name).is_file()}
                return self._commit(stage, installed)
        return None

    def _local_sources(self):
        yield from ((p, "已安装的图形组件") for p in self._managed_folders())
        # Only check the current game's known SDK directories and sibling installations in this profile.
        appdata = self.paths.local.parent
        hub = appdata / "GTA6Hub" / "kernels"
        for folder in (self.player / "Larp/bin/dlss", hub / "darner/nvidia-sdk/Streamline/bin/x64",
                       hub / "larp/bin/dlss", appdata / "darner/nvidia-sdk/Streamline/bin/x64",
                       appdata / "victory/nvidia-sdk/Streamline/bin/x64"):
            if folder.is_dir():
                yield folder, "本机已有的运行库"
        game = getattr(self.paths, "game_dir", None)
        if game and game.is_dir():
            for suffix in ("", "bin", "bin/x64", "bin/dlss", "dlss", "nvidia-sdk/Streamline/bin/x64"):
                folder = game / suffix
                if folder.is_dir():
                    yield folder, "游戏目录"

    def _report(self, token, **changes):
        if token is None:
            return
        with self._state_lock:
            if token is not self._token:
                raise _Superseded()
            self._transfer.update(changes)

    def start(self, complete=False, source=None):
        """Start or observe a transfer. An explicit offline choice can replace an active download."""
        choice = (bool(complete), str(source) if source is not None else None)
        with self._state_lock:
            if self._transfer["state"] == "downloading" and (self._choice == choice or source is None and self._choice[0] >= choice[0]):
                return self.status()
            self._choice = choice
            token = self._token = object()
            self._transfer = dict(state="downloading", phase="importing" if source else "searching", source="本机组件" if source else "本机",
                                  receivedBytes=0, totalBytes=0, error="", complete=choice[0])
            threading.Thread(target=self._worker, args=(token, *choice), name="NVIDIA-components", daemon=True).start()
        return self.status()

    def _worker(self, token, complete, source):
        try:
            if source:
                self._report(token, source=Path(source).name, phase="importing")
                self.import_from(source, complete=complete)
            else:
                self._install(complete, token)
            self._report(token, state="ready", phase="ready", error="")
        except _Superseded:
            pass
        except Exception as error:
            with self._state_lock:
                if token is self._token:
                    self._transfer.update(state="error", phase="error", error=str(error) or "组件获取失败，请重试。")

    def _routes(self, complete):
        if self.fetch_archive is not None or self.fetch is not None:
            if not complete and self.fetch is not None:
                yield "NVIDIA 发布源", None
            else:
                yield "NVIDIA 发布源", self.fetch_archive or _request_archive
            return
        for asset in release_assets(self.paths, f"streamline-v{STREAMLINE}-windows-x64.zip", sites=("cnb",)):
            yield asset.provider, asset
        if sole_cnb(self.paths.bundle):
            return
        yield "NVIDIA 中国 CDN", graphics_sources.china
        filename = f"GTA6Club-v{__version__}-NVIDIA-offline.zip"
        for asset in release_assets(self.paths, filename, sites=("gitee", "github")):
            yield asset.provider, asset
        yield "发布镜像 · gh-proxy.com", graphics_sources.mirror
        yield "发布镜像 · ghproxy.net", graphics_sources.alternate_mirror
        yield "NVIDIA GitHub 发布源", _request_archive
        if not complete:
            yield "NVIDIA 原始文件", None

    def _publisher_bundle(self, asset, stage, names, specs, progress):
        from .graphics_offline import stage_offline
        # The published ZIP includes the launcher and the supplier's notices.
        # Only the individually pinned libraries can enter the player's SDK folder.
        with tempfile.TemporaryDirectory(prefix="release-", dir=stage.parent) as temp:
            archive = Path(temp) / "components.zip"
            verified = Path(temp) / "verified"
            verified.mkdir()
            asset.download(archive, progress)
            stage_offline(archive, verified, complete=True)
            if not _valid(verified, specs):
                raise ValueError("发行版中的 NVIDIA 组件与此版本不匹配。")
            for name in names:
                os.replace(verified / name, stage / name)

    def _download_missing(self, stage, missing, specs, complete, token):
        errors = []
        for label, fetch in self._routes(complete):
            todo = [n for n in missing if not _valid(stage, {n: specs[n]})]
            if not todo:
                return
            for name in todo:
                (stage / name).unlink(missing_ok=True)
            self._report(token, phase="downloading", source=label, receivedBytes=0, totalBytes=0)
            started = last_progress = time.monotonic()

            def progress(n, total):
                nonlocal last_progress
                now = time.monotonic()
                if now - last_progress > 25 or now - started > 300:
                    raise TimeoutError("当前下载线路响应慢，正在切换。")
                last_progress = now
                self._report(token, receivedBytes=n, totalBytes=total)
            try:
                if isinstance(fetch, ReleaseAsset):
                    self._publisher_bundle(fetch, stage, todo, specs, progress)
                elif fetch is graphics_sources.china:
                    available = [n for n in todo if n in graphics_sources.CHINA_RANGES]
                    _streamline_files(fetch, stage, available, specs, progress, graphics_sources.CHINA_RANGES,
                                      graphics_sources.CHINA_SIZE, allow_full=False)
                    if len(available) != len(todo):
                        continue
                elif fetch:
                    _streamline_files(fetch, stage, todo, specs, progress)
                else:
                    total = sum(specs[n][0] for n in todo)
                    done = 0
                    for name in todo:
                        progress(done, total)
                        with (self.fetch(name) if self.fetch else graphics_sources._open_url(RAW + name)) as stream:
                            _receive(stream, stage / name, specs[name], lambda n: progress(done + n, total))
                        done += specs[name][0]
                return
            except (HTTPException, HTTPError, URLError, OSError, ValueError, zlib.error, BadZipFile, KeyError) as error:
                if isinstance(error, HTTPError):
                    detail = f"HTTP {error.code}"
                elif isinstance(error, (URLError, OSError, HTTPException)):
                    detail = "连接超时或中断"
                elif isinstance(error, (zlib.error, BadZipFile, KeyError)):
                    detail = "文件内容不符"
                else:
                    detail = str(error)[:70]
                errors.append(f"{label}（{detail}）")
        if not errors and sole_cnb(self.paths.bundle):
            raise ValueError("NVIDIA 图形组件下载失败，请稍后重试。")
        raise ValueError("获取失败，请稍后重试。" + "；".join(errors))

    def _install(self, complete, token=None):
        with self._write_lock():
            self._report(token, phase="searching", source="本机", receivedBytes=0, totalBytes=0)
            current = self.status()
            if current["streamlineReady" if complete else "ready"]:
                self._report(token, phase="ready", source="已安装的图形组件")
                return current
            specs = {**NGX, **SL} if complete else NGX
            with tempfile.TemporaryDirectory(prefix=".streamline-", dir=self.root.parent) as tmp:
                offline = self._install_sibling(tmp, complete, token)
                if offline:
                    return offline
                stage = Path(tmp) / "x64"
                stage.mkdir()
                missing = []
                sources = list(self._local_sources())
                for name, expected in specs.items():
                    for folder, origin in sources:
                        if _valid(folder, {name: expected}):
                            self._report(token, phase="verifying", source=origin)
                            try:
                                with (folder / name).open("rb") as stream:
                                    _receive(stream, stage / name, expected)
                                break
                            except (OSError, ValueError):
                                (stage / name).unlink(missing_ok=True)
                    else:
                        missing.append(name)
                if missing:
                    self._download_missing(stage, missing, specs, complete, token)
                self._report(token, phase="verifying")
                if not _valid(stage, specs):
                    raise ValueError("NVIDIA 帧生成组件未通过完整性校验。")
                self._report(token, phase="installing")
                return self._commit(stage, specs)

    def install_streamline(self):
        return self._install(True)

    def _commit(self, stage, specs):
        old = None
        if self.root.exists() or self.root.is_symlink():
            if not _ordinary(self.root, directory=True):
                raise ValueError("NVIDIA 组件安装目录无效。")
            for name, expected in {**NGX, **SL}.items():
                if name not in specs and _valid(self.root, {name: expected}):
                    with (self.root / name).open("rb") as stream:
                        _receive(stream, stage / name, expected)
            old = self.root.parent / (".previous-" + uuid.uuid4().hex)
            self.root.rename(old)
        try:
            stage.rename(self.root)
        except OSError:
            if old is not None and not self.root.exists():
                old.rename(self.root)
            raise
        if old is not None:
            for name in (*NGX, *SL):
                if _ordinary(old / name):
                    try:
                        (old / name).unlink()
                    except OSError:
                        pass
            try:
                old.rmdir()
            except OSError:
                pass  # Preserve unrelated files in the superseded SDK directory.
        return self.status()

    def install(self):
        return self._install(False)

    def import_from(self, folder, complete=False):
        source = Path(folder)
        if not source.is_absolute():
            raise ValueError("请选择 NVIDIA 组件包或组件所在的文件夹。")
        if source.is_file() or source.is_dir() and not any((source / name).is_file() for name in (*NGX, *SL)):
            from .graphics_offline import import_offline
            return import_offline(self, source, complete=complete)
        if not source.is_dir():
            raise ValueError("未找到所选 NVIDIA 组件。")
        with self._write_lock():
            if source.resolve() == self.root.resolve() and _valid(self.root, NGX) and (not complete or _valid(self.root, SL)):
                return self.status()
            core = _valid(source, NGX)
            extra = _valid(source, SL)
            if complete and not extra:
                raise ValueError("请提供完整的 NVIDIA Streamline x64 组件。")
            if not core and not (extra and self.status()["ready"]):
                raise ValueError("请选择含有匹配版本的 DLSS 文件夹，或在安装 DLSS 后选择 Streamline 发布包的 x64 文件夹。")
            if any((source/n).is_file() for n in SL) and not extra:
                raise ValueError("Streamline 文件不完整，或与此版本不兼容。")
            specs = {}
            if core:
                specs.update(NGX)
            elif extra and not _valid(self.root, NGX):
                core_folder = Path(self.status()["path"])
                specs.update(NGX)
            if extra:
                specs.update(SL)
            self.root.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".dlss-",dir=self.root.parent) as tmp:
                stage = Path(tmp) / "x64"
                stage.mkdir()
                for n, expected in specs.items():
                    origin = core_folder if n in NGX and not core else source
                    with (origin/n).open("rb") as inp:
                        _receive(inp, stage/n, expected)
                return self._commit(stage, specs)

