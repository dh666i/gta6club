"""Per-application NVIDIA shader heap. Never run an installed mod folder as admin."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as wt
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

from . import component_store as store
from .crash_reports import shader_heap_target
from .gpu import preferred_card
from .runtime import TITLE_EXE

SCOPE = ("larp", "nvidia")
SIZES = (1024, 2048)
_UNKNOWN = "未能读取 NVIDIA 着色器堆。请检查显卡驱动后重试。"
_BLOCKED = "驱动为该程序指定了其他配置。为避免影响其他程序，Club 未做修改。"
_UNVERIFIED = "尚未验证此版本的驱动设置工具。可在游戏内按 F10，打开「内存」调整。"
_OWN = 'profile "Larp (shader heap)", matched application "'
_VALUE = re.compile(r", shader heap (?:(not set \(the driver's 512 MiB\))|(\d{1,4}) MiB \(0x([0-9a-fA-F]{8})\)),")


def _profile(text):
    """The first larp.exe is the isolated utility, the second is Club's actual launch path."""
    lines = text.splitlines()
    if any("the basename lookup did not identify the same profile" in line for line in lines):
        raise ValueError(_BLOCKED)
    rows = [s for s in lines if s.lower().startswith(("larp.exe: ", TITLE_EXE + ": "))]
    if [s.partition(":")[0].lower() for s in rows] != ["larp.exe", "larp.exe", TITLE_EXE]:
        raise ValueError(_UNKNOWN)
    values = []
    for row in rows:
        body = row.partition(": ")[2]
        if body.startswith("profile ") and not body.startswith(_OWN):
            raise ValueError(_BLOCKED)
        if not body.startswith(("in no profile, ", _OWN)):
            raise ValueError(_UNKNOWN)
        value = _VALUE.search(body)
        if not value:
            raise ValueError(_UNKNOWN)
        if value[1]:
            values.append(512)
        elif int(value[2]) > 0 and int(value[3], 16) == int(value[2]) << 20:
            values.append(int(value[2]))
        else:
            raise ValueError(_UNKNOWN)
    if values[0] != values[1]:
        raise ValueError(_BLOCKED)
    return values[1], values[2]


def _tool_source(paths):
    active = store.active(paths, "larp")
    if not active:
        raise ValueError("请先安装 NVIDIA 版 LARP。")
    # A later engine may still use the same profile. An older verified copy
    # can configure both executable names without executing the newer build.
    def candidates():
        yield active
        for key in reversed(store.choices(paths).get("items", {}).get("larp", {}).get("history", [])):
            if key not in (store.BASE, active.get("token")):
                try:
                    yield store.entry(paths, "larp", key)
                except (OSError, ValueError):
                    continue

    for item in candidates():
        entry = item["files"].get("bin/larp.exe", {})
        if entry.get("sha256") in store.NV_PROFILE_ENGINES:
            source = store.safe_location(item["root"] / "bin/larp.exe")
            if store.matches(source, entry):
                return source
            if item is active:
                raise ValueError("LARP 文件校验失败，请重新安装内核。")
    raise ValueError(_UNVERIFIED)


@contextmanager
def _tool(paths):
    # No game files, DLLs, plug-ins or user.env beside the helper. The
    # approved digest comes from Club itself, never from a local manifest.
    source = _tool_source(paths)
    with tempfile.TemporaryDirectory(prefix="ClubNvidia-") as folder:
        root = store.safe_location(Path(folder))
        exe = root / "larp.exe"
        if str(root).startswith("\\\\") or source.stat().st_size > 64 << 20:
            raise ValueError(_UNVERIFIED)
        with source.open("rb") as original, exe.open("xb") as target:
            for block in iter(lambda: original.read(1 << 20), b""):
                target.write(block)
        with _verified(exe):
            yield exe


@contextmanager
def _verified(exe):
    """Hold the checked file open without write or delete sharing through UAC."""
    import msvcrt
    dll = ctypes.WinDLL("kernel32", use_last_error=True)
    create = dll.CreateFileW
    create.argtypes = (wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE)
    create.restype = wt.HANDLE
    handle = create(str(exe), 0x80000000, 1, None, 3, 0x80, None)
    if handle == wt.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    with os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
        if digest.hexdigest() not in store.NV_PROFILE_ENGINES or list(exe.parent.iterdir()) != [exe]:
            raise ValueError(_UNVERIFIED)
        yield


def _query(exe, paths):
    player = paths.player_for_engine(*SCOPE) / "bin/larp.exe"
    game = paths.game_dir
    # On RC1 through RC3 omitting write flags is the read-only status command.
    command = [str(exe), "nv-profile", "--exe", str(player), "--exe",
               str(game / TITLE_EXE) if game else TITLE_EXE]
    try:
        result = subprocess.run(command, cwd=exe.parent, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=12,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(_UNKNOWN) from None
    if result.returncode:
        raise ValueError(_UNKNOWN)
    return _profile(result.stdout.decode("utf-8", "replace"))


class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("fMask", wt.ULONG), ("hwnd", wt.HWND),
        ("lpVerb", wt.LPCWSTR), ("lpFile", wt.LPCWSTR), ("lpParameters", wt.LPCWSTR),
        ("lpDirectory", wt.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wt.HINSTANCE),
        ("lpIDList", wt.LPVOID), ("lpClass", wt.LPCWSTR), ("hkeyClass", wt.HKEY),
        ("dwHotKey", wt.DWORD), ("hIcon", wt.HANDLE), ("hProcess", wt.HANDLE),
    ]


def _write(exe, size):
    if type(size) is not int or size not in SIZES:
        raise ValueError("着色器堆仅支持 1024 或 2048 MiB。")
    # Fixed arguments match LARP's own F10 menu. No global settings, profile
    # removal, cache changes or permission to modify another app's profile.
    launch = ctypes.WinDLL("shell32", use_last_error=True).ShellExecuteExW
    launch.argtypes, launch.restype = [ctypes.POINTER(_ShellExecuteInfo)], wt.BOOL
    info = _ShellExecuteInfo(cbSize=ctypes.sizeof(_ShellExecuteInfo), fMask=0x40 | 0x100,
                             lpVerb="runas", lpFile=str(exe), lpDirectory=str(exe.parent),
                             lpParameters=f"nv-profile --mb {size} --exe {TITLE_EXE}", nShow=0)
    if not launch(ctypes.byref(info)) or not info.hProcess:
        if ctypes.get_last_error() == 1223:
            raise ValueError("已取消 Windows 授权，设置未更改。")
        raise ValueError("未能打开 NVIDIA 设置，请稍后重试。")
    system = ctypes.WinDLL("kernel32", use_last_error=True)
    system.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    system.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    system.CloseHandle.argtypes = [wt.HANDLE]
    try:
        code = wt.DWORD()
        if (system.WaitForSingleObject(info.hProcess, 120000) != 0
                or not system.GetExitCodeProcess(info.hProcess, ctypes.byref(code))):
            raise ValueError("尚未确认设置结果，请稍后重新读取。")
        if code.value == 3:
            raise ValueError(_BLOCKED)
        if code.value:
            raise ValueError("驱动未能保存设置。请检查 NVIDIA 驱动后重试。")
    finally:
        system.CloseHandle(info.hProcess)


def settings(paths, change=None):
    """Read on demand. A write always checks the live profile before and after."""
    card = preferred_card()
    if not card or not re.search(r"\b(?:NVIDIA|GeForce|RTX)\b", card["name"], re.I):
        raise ValueError("此设置需要使用 NVIDIA 显卡。")
    target = shader_heap_target(card["vram"] >> 20)
    if change is not None:
        size = change.get("size")
        if type(size) is not int or size not in SIZES or type(change.get("previous")) is not int:
            raise ValueError("请选择 1024 或 2048 MiB。")
    with _tool(paths) as exe:
        current, title = _query(exe, paths)
        if change is not None and current != size:
            if current != change["previous"]:
                raise ValueError("驱动设置已变化，请重新确认。")
            if list(exe.parent.iterdir()) != [exe]:
                raise ValueError(_UNVERIFIED)
            _write(exe, size)
            try:
                current, title = _query(exe, paths)
            except ValueError:
                raise ValueError("已请求更改，但未能读回驱动配置。请重新读取。") from None
            if (current, title) != (size, size):
                raise ValueError("驱动返回的设置与所选值不一致，请重新读取。")
    return dict(current=current, recommended=target)
