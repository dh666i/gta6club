"""Local Windows application releases. LARP, user mods and game data live outside this file set."""

import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath

from . import __version__
from .paths import LAN_ARCHIVE, Paths, atomic_bytes, read_json
from . import florinida, protagonist_swap, vise
from .work_input import BUNDLE_FOLDER as INPUT_FOLDER, DIGESTS as INPUT_DIGESTS

PRODUCT = "GTA 6 Club"
FORMAT = "gta6club.application/1"
APP = "GTA 6 Club.exe"
MANIFEST = "release.json"
WORK = ".gta6club-update"
MARK = b"GTA 6 Club application update v1\n"
PLATFORM = "windows-x64"
MAX_FILES = 2500
MAX_TOTAL = 512 * 1024 * 1024
MAX_FILE = 160 * 1024 * 1024
MAX_MANIFEST = 1024 * 1024
REQUIRED = frozenset({
    APP, APP + ".config", "desktop/backend.exe", "desktop/WebView2Loader.dll",
    "desktop/Microsoft.Web.WebView2.Core.dll", "desktop/Microsoft.Web.WebView2.WinForms.dll",
    "desktop/WebView2.LICENSE.txt", "ui/index.html", "ui/app.js", "ui/style.css",
    "ui/assets/brand.png", "ui/assets/launcher.ico",
})
_UI_EXTENSIONS = {".html", ".js", ".css", ".woff", ".woff2", ".ttf", ".png", ".webp", ".jpg",
                  ".jpeg", ".ico", ".json", ".txt", ".svg"}
_INPUT_FILES = {INPUT_FOLDER + "/" + name for name in INPUT_DIGESTS}
STORY_FILES = {}
for _plugin in (protagonist_swap, florinida, vise):
    STORY_FILES.update({_plugin.BUNDLE + "/" + name: spec["sha256"] for name, spec in _plugin.FILES.items()})
    STORY_FILES[_plugin.BUNDLE + "/source.zip"] = _plugin.SOURCE
_SEMVER = re.compile(r"(?:v)?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
                     r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
                     r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?", re.ASCII)
_HASH = re.compile(r"[a-f0-9]{64}")


def version_key(value):
    match = _SEMVER.fullmatch(value) if isinstance(value, str) and len(value) <= 100 else None
    if not match:
        raise ValueError("版本号格式无效。")
    pre = []
    for item in (match[4] or "").split("."):
        if not item:
            continue
        if item.isdecimal() and item.startswith("0") and len(item) > 1:
            raise ValueError("预发布版本号格式无效。")
        pre.append((0, int(item)) if item.isdecimal() else (1, item))
    return (int(match[1]), int(match[2]), int(match[3]), not bool(pre), tuple(pre))


def _display(value):
    version_key(value)
    return "v" + value.lstrip("v")


def _linked(path):
    attrs = path.lstat()
    return stat.S_ISLNK(attrs.st_mode) or bool(getattr(attrs, "st_file_attributes", 0) & 0x400)


def managed(name):
    if not isinstance(name, str) or not name or len(name) > 220 or "\\" in name:
        return False
    for part in name.split("/"):
        if (part in {"", ".", ".."} or part.startswith(".") or part.endswith((" ", "."))
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part) or PureWindowsPath(part).is_reserved()):
            return False
    return (name in REQUIRED or name in _INPUT_FILES or name in STORY_FILES or name == LAN_ARCHIVE
            or (name.startswith("ui/") and Path(name).suffix.lower() in _UI_EXTENSIONS)
            or (name.startswith("licenses/") and len(name.split("/")) == 2
                and Path(name).suffix.lower() in {".txt", ".md", ".json"}))


def _path(root, name):
    if not managed(name):
        raise ValueError("更新包含启动器管理范围以外的路径。")
    path = root
    for part in name.split("/"):
        path = path / part
        if (path.exists() or path.is_symlink()) and _linked(path):
            raise ValueError("更新路径中存在链接：" + name)
    return path


def _hash_stream(source, output=None):
    digest = hashlib.sha256()
    size = 0
    while True:
        chunk = source.read(1024 * 1024)
        if not chunk:
            break
        size += len(chunk)
        digest.update(chunk)
        if output is not None:
            output.write(chunk)
    return {"size": size, "sha256": digest.hexdigest()}


def _record(file):
    try:
        with file.open("rb") as handle:
            return _hash_stream(handle)
    except FileNotFoundError:
        return None


def _write_json(target, value):
    atomic_bytes(target, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _records(files, required=True):
    if not isinstance(files, dict) or not 0 < len(files) <= MAX_FILES:
        raise ValueError("更新包的文件列表无效。")
    if required and not REQUIRED.issubset(files):
        raise ValueError("更新包缺少启动器必需文件。")
    total = 0
    seen = set()
    for name, row in files.items():
        if (not managed(name) or not isinstance(row, dict) or type(row.get("size")) is not int
                or not 0 <= row["size"] <= MAX_FILE or not isinstance(row.get("sha256"), str)
                or not _HASH.fullmatch(row["sha256"]) or name.casefold() in seen):
            raise ValueError("更新包中含有无效文件记录。")
        seen.add(name.casefold())
        total += row["size"]
    if total > MAX_TOTAL:
        raise ValueError("更新包超出启动器组件的大小限制。")
    return files


def _json_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("更新清单的字段重复。")
        result[name] = value
    return result


def _scan_zip(archive, payload=None, manifest_only=False):
    """Validate the entire archive before offering installation or staging bytes."""
    try:
        with zipfile.ZipFile(archive) as z:
            items = z.infolist()
            names = {i.filename: i for i in items}
            if len(items) > MAX_FILES + 1 or len(items) != len(names) or MANIFEST not in names:
                raise ValueError("无效的 GTA 6 Club 更新包。")
            info = names[MANIFEST]
            if info.file_size > MAX_MANIFEST or info.flag_bits & 1:
                raise ValueError("更新清单过大或已加密。")
            raw = z.read(info)
            manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_object)
            if (not isinstance(manifest, dict) or manifest.get("product") != PRODUCT
                    or manifest.get("format") != FORMAT or manifest.get("platform") != PLATFORM):
                raise ValueError("请选择 GTA 6 Club Windows x64 的启动器更新包。")
            _display(manifest.get("version"))
            files = _records(manifest.get("files"))
            if set(names) != {MANIFEST} | {"app/" + name for name in files}:
                raise ValueError("更新包内容与清单不符。")
            for name, metadata in files.items():
                info = names["app/" + name]
                mode = stat.S_IFMT(info.external_attr >> 16)
                if (mode not in (0, stat.S_IFREG) or info.flag_bits & 1 or info.file_size != metadata["size"]
                        or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError("更新包包含无效的文件：" + name)
                if manifest_only:
                    continue
                with z.open(info) as source:
                    if payload is None:
                        actual = _hash_stream(source)
                    else:
                        target = _path(payload, name)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with target.open("xb") as output:
                            actual = _hash_stream(source, output)
                if actual != metadata:
                    raise ValueError("文件校验失败：" + name)
            return manifest, hashlib.sha256(raw).hexdigest()
    except (zipfile.BadZipFile, UnicodeError, json.JSONDecodeError, RuntimeError, NotImplementedError,
            zlib.error, EOFError) as exc:
        raise ValueError("更新包无法读取或校验失败。") from exc


def _native_version(path):
    """Product and file version embedded by the release build in the Windows launcher."""
    from ctypes import wintypes as w
    dll = ctypes.WinDLL("version", use_last_error=True)
    dll.GetFileVersionInfoSizeW.argtypes = [w.LPCWSTR, ctypes.POINTER(w.DWORD)]
    dll.GetFileVersionInfoW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p]
    dll.VerQueryValueW.argtypes = [ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(w.UINT)]
    size = dll.GetFileVersionInfoSizeW(str(path), None)
    if not size or size > 1024 * 1024:
        raise ValueError("程序缺少 Windows 版本资源。")
    buf = ctypes.create_string_buffer(size)
    if not dll.GetFileVersionInfoW(str(path), 0, size, buf):
        raise ValueError("无法读取程序的 Windows 版本。")
    out, length = ctypes.c_void_p(), w.UINT()
    if not dll.VerQueryValueW(buf, "\\", ctypes.byref(out), ctypes.byref(length)) or length.value < 24:
        raise ValueError("Windows 版本资源无效。")
    words = ctypes.cast(out, ctypes.POINTER(w.DWORD))
    if words[0] != 0xFEEF04BD:
        raise ValueError("Windows 版本资源签名无效。")
    return (words[2] >> 16, words[2] & 0xffff, words[3] >> 16)


def make_package(bundle, archive, version):
    """Build a release of the desktop application from its finished output files."""
    value = _display(version)
    bundle, archive = Path(bundle).resolve(), Path(archive).resolve()
    files = {name: _path(bundle, name) for name in REQUIRED}
    assets = [*(bundle / "ui").rglob("*"), *(bundle / "licenses").glob("*"),
              *(bundle / name for name in _INPUT_FILES | STORY_FILES.keys()), bundle / LAN_ARCHIVE]
    for asset in assets:
        if asset.is_file():
            name = asset.relative_to(bundle).as_posix()
            if managed(name):
                files[name] = _path(bundle, name)
    if os.name == "nt" and _native_version(files[APP]) != version_key(value)[:3]:
        raise ValueError("发行版本号与 GTA 6 Club.exe 的文件版本不一致，请先重新编译。")
    manifest = {"format": FORMAT, "product": PRODUCT, "version": value, "platform": PLATFORM, "files": {}}
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(archive.parent), delete=False) as temp:
        pending = Path(temp.name)
    try:
        with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for name, source in sorted(files.items()):
                with source.open("rb") as handle, z.open("app/" + name, "w") as target:
                    manifest["files"][name] = _hash_stream(handle, target)
            _records(manifest["files"])
            z.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        _scan_zip(pending)
        os.replace(str(pending), str(archive))
    finally:
        pending.unlink(missing_ok=True)
    return archive


def _copy_checked(source, dest, expected):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(dest.parent), delete=False) as staged:
        temp = Path(staged.name)
        try:
            with source.open("rb") as inp:
                actual = _hash_stream(inp, staged)
            if actual != expected:
                raise ValueError("文件在更新期间发生变化：" + str(source.name))
            staged.flush()
            os.fsync(staged.fileno())
        except BaseException:
            staged.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(str(temp), str(dest))
    finally:
        temp.unlink(missing_ok=True)


class _AlreadyUpdating(ValueError):
    pass


@contextmanager
def _updater_lock(local, wait=False):
    lock_dir = local / "updater"
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / "apply.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if not handle.tell():
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise _AlreadyUpdating("已有更新任务在运行。") from exc
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError as exc:
                raise _AlreadyUpdating("已有更新任务在运行。") from exc
            yield


def _owned(folder):
    if (_linked(folder) or not folder.is_dir() or (folder / "owner").is_symlink()
            or not (folder / "owner").is_file() or (folder / "owner").read_bytes() != MARK):
        raise ValueError("更新工作目录已被占用，请检查 " + str(folder))


def _remove_work(folder):
    _owned(folder)
    shutil.rmtree(folder)


def _wait_list():
    if not getattr(sys, "frozen", False):
        return []
    from .runtime import _started_ticks
    host = os.environ.get("GTA6CLUB_HOST_PID", "")
    ids = {os.getpid(), os.getppid()}
    if host.isdecimal():
        ids.add(int(host))
    return [{"pid": pid, "start": _started_ticks(pid)} for pid in ids if pid > 0]


def _wait_for_exit(entries):
    if os.name != "nt" or not entries:
        return
    from ctypes import wintypes as w
    from .runtime import _started_ticks
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    deadline = time.monotonic() + 65
    for proc in entries:
        pid = proc["pid"]
        if type(pid) is not int or pid <= 0:
            raise ValueError("无效的进程记录。")
        handle = kernel.OpenProcess(0x100000, False, pid)
        if not handle:
            # Invalid PID is normal for an instance that has already exited.
            if ctypes.get_last_error() == 87:
                continue
            raise OSError("无法等待旧启动器进程退出。")
        try:
            if proc.get("start") is not None and _started_ticks(pid) != proc["start"]:
                continue
            left = max(0, int((deadline - time.monotonic()) * 1000))
            if kernel.WaitForSingleObject(handle, left) != 0:
                raise ValueError("旧启动器尚未退出，请关闭原窗口后重新打开。")
        finally:
            kernel.CloseHandle(handle)


def _launch_process(exe, cwd, *args):
    return subprocess.Popen([str(exe), *args], cwd=str(cwd), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                            env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Updates:
    def __init__(self, paths, current=__version__, start_helper=None):
        self.paths = paths
        self.current = _display(current)
        self.start_helper = start_helper or _launch_process
        self._lock = threading.RLock()
        self._candidate = None
        self._checked = False
        self._warnings = []

    def _result(self, state=None):
        relation = None
        if self._candidate:
            key, cur = version_key(self._candidate["version"]), version_key(self.current)
            relation = "available" if key > cur else ("older" if key < cur else "current")
        try:
            result = read_json(self.paths.local / "updater" / "last-result.json", None)
        except (OSError, ValueError):
            result = None  # An optional report must not block the next update.
        if not isinstance(result, dict) or result.get("bundle") != str(self.paths.bundle.resolve()):
            result = None
        elif result:
            result = {k: result.get(k) for k in ("ok", "message", "version")}
        return {"currentVersion": self.current,
                "directory": str(self.paths.local / "updates"),
                "directories": [str(self.paths.local / "updates"), str(self.paths.bundle / "releases")],
                "state": state or relation or ("empty" if self._checked else "unchecked"),
                "candidate": None if not self._candidate else dict(self._candidate),
                "warnings": list(self._warnings), "lastResult": result}

    def status(self):
        with self._lock:
            return self._result("applying" if (self.paths.bundle / WORK / "pending.json").is_file() else None)

    def _select(self, archive):
        if not isinstance(archive, (str, os.PathLike)):
            raise ValueError("请选择本地发布 ZIP。")
        path = Path(archive).resolve()
        if not path.is_file() or path.suffix.lower() != ".zip":
            raise ValueError("请选择存在的本地 ZIP 文件。")
        manifest, token = _scan_zip(path)
        self._candidate = {"version": _display(manifest["version"]), "name": path.name, "size": path.stat().st_size,
                           "token": token, "path": str(path)}
        self._checked = True
        return self._result()

    def inspect(self, path):
        with self._lock:
            self._candidate = None
            self._warnings = []
            return self._select(path)

    def check(self):
        with self._lock:
            self._candidate = None
            self._checked = True
            self._warnings = []
            found = []
            for folder in (self.paths.local / "updates", self.paths.bundle / "releases"):
                for path in folder.glob("*.zip"):
                    if not path.is_file():
                        continue
                    try:
                        manifest, _ = _scan_zip(path, manifest_only=True)
                        found.append((version_key(manifest["version"]), str(path)))
                    except (ValueError, OSError) as exc:
                        self._warnings.append(f"{path.name}：{exc}")
            for _, name in sorted(found, reverse=True):
                try:
                    return self._select(name)
                except (ValueError, OSError) as exc:
                    self._warnings.append(f"{Path(name).name}：{exc}")
            return self._result()

    def install(self, token):
        with self._lock, _updater_lock(self.paths.local):
            candidate = self._candidate
            if not candidate or candidate["token"] != token:
                raise ValueError("请先重新选择并校验更新包。")
            if version_key(candidate["version"]) <= version_key(self.current):
                raise ValueError("只能安装高于当前版本的启动器更新。")
            # Never stop a running game. The UI and the watcher can exit on their own.
            from .runtime import game_running
            if game_running():
                raise ValueError("请退出游戏，等当前任务完成后再更新。")
            root = self.paths.bundle.resolve()
            work = root / WORK
            # An interruption while merely preparing a ZIP never touches installed files.
            # Reclaim those private, marked directories under the same cross-process lock.
            for abandoned in root.glob(".gta6club-prepare-*"):
                try:
                    _remove_work(abandoned)
                except (ValueError, OSError):
                    continue
            if work.exists():
                _owned(work)
                if (work / "pending.json").exists():
                    raise ValueError("已有待完成的更新，请重新打开启动器以完成处理。")
                _remove_work(work)
            helper_dir = self.paths.local / "updater"
            helper = helper_dir / "GTA6ClubUpdater.exe"
            old_backend = _path(root, "desktop/backend.exe")
            backend_record = _record(old_backend)
            if not backend_record:
                raise ValueError("找不到本地启动器更新程序。")
            if _record(helper) != backend_record:
                _copy_checked(old_backend, helper, backend_record)
            # Stage on the application's own volume. A prepared directory is published in one rename.
            temp = Path(tempfile.mkdtemp(prefix=".gta6club-prepare-", dir=str(root)))
            try:
                (temp / "owner").write_bytes(MARK)
                manifest, verified = _scan_zip(candidate["path"], temp / "payload")
                if token != verified or version_key(manifest["version"]) <= version_key(self.current):
                    raise ValueError("更新包已改变，请重新校验。")
                if os.name == "nt" and _native_version(temp / "payload" / APP) != version_key(manifest["version"])[:3]:
                    raise ValueError("包内启动器的 Windows 文件版本与更新清单不一致。")
                before = {}
                after = manifest["files"]
                for name, new in after.items():
                    dest = _path(root, name)
                    old = _record(dest)
                    if old != new:
                        before[name] = old
                        if old is not None:
                            _copy_checked(dest, _path(temp / "backup", name), old)
                job = {"format": FORMAT, "bundle": str(root), "version": manifest["version"],
                       "before": before, "after": after, "phase": "ready", "wait": _wait_list()}
                _write_json(temp / "pending.json", job)
                temp.rename(work)
                try:
                    self.start_helper(helper, root, "--apply-club-update")
                except BaseException:
                    _remove_work(work)
                    raise
            finally:
                if temp.exists():
                    _remove_work(temp)
            return self._result("applying")


def _apply_files(root, work, job):
    # Verify all staged and installed bytes before the first mutation, including unchanged components.
    for name, new in job["after"].items():
        target = _path(root, name)
        if _record(_path(work / "payload", name)) != new:
            raise ValueError("暂存文件已损坏：" + name)
        if _record(target) != job["before"].get(name, new):
            raise ValueError("文件在校验后被其他程序更改：" + name)
    job["phase"] = "applying"
    _write_json(work / "pending.json", job)
    for name in job["before"]:
        _copy_checked(_path(work / "payload", name), _path(root, name), job["after"][name])


def _rollback(root, work, job):
    job["phase"] = "rollback"
    _write_json(work / "pending.json", job)
    for name, old in reversed(list(job["before"].items())):
        target = _path(root, name)
        actual = _record(target)
        if actual == old:
            continue
        if actual != job["after"][name]:
            raise ValueError("回滚时发现此文件已被其他程序更改：" + name)
        if old is None:
            target.unlink()
        else:
            _copy_checked(_path(work / "backup", name), target, old)


def apply_pending(paths, restart=None):
    """Called by the copied, detached helper; restart is injected for the isolated tests."""
    root = paths.bundle.resolve()
    work = root / WORK
    pending = work / "pending.json"
    with _updater_lock(paths.local, wait=True):
        if not pending.is_file():
            return False
        _owned(work)
        job = read_json(pending, {})
        if job.get("format") != FORMAT or job.get("bundle") != str(root):
            raise ValueError("无法识别待处理的更新。")
        _display(job["version"])
        changes = job.get("before")
        if not isinstance(changes, dict) or not changes.keys() <= _records(job["after"]).keys():
            raise ValueError("更新事务包含无效的文件清单。")
        if changes and any(v is not None for v in changes.values()):
            _records({k: v for k, v in changes.items() if v is not None}, required=False)
        if job.get("phase") not in ("ready", "applying", "rollback"):
            raise ValueError("更新事务状态无效。")
        _wait_for_exit(job.get("wait", []))
        last_path = paths.local / "updater" / "last-result.json"
        result = {"bundle": str(root), "version": _display(job["version"]), "ok": False}
        try:
            if job["phase"] != "ready":
                raise ValueError("检测到上次更新中断。")
            _apply_files(root, work, job)
            pending.unlink()  # The new desktop may now pass its startup recovery gate.
            if restart:
                restart(root / APP, root)
            result.update(ok=True, message="启动器已更新到 " + result["version"] + "。")
        except (OSError, ValueError) as exc:
            if job["phase"] != "ready":
                _rollback(root, work, job)
            pending.unlink(missing_ok=True)
            result["message"] = "未能更新，已保留原版本。 " + str(exc)
            if restart:
                try:
                    restart(root / APP, root)
                except OSError:
                    result["message"] += " 请手动打开 GTA 6 Club。"
        _write_json(last_path, result)
        _remove_work(work)
        return result["ok"]


def helper_main():
    local = Path(os.environ["LOCALAPPDATA"])
    paths = Paths.for_user(Path.cwd(), local)
    try:
        return 0 if apply_pending(paths, _launch_process) else 1
    except _AlreadyUpdating:
        # Another detached helper owns the pending job.
        return 0
    except (OSError, ValueError, KeyError) as exc:
        # Keep the journal if rollback itself was interrupted or a file is locked.
        message = "更新尚未完成，请关闭占用程序后重新打开 GTA 6 Club。\n\n" + str(exc)
        if os.name == "nt":
            ctypes.WinDLL("user32").MessageBoxW(None, message, PRODUCT, 0x10)
        return 2

