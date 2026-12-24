"""Launch the bundled player with a writable, per-user runtime and game library."""

import ctypes
from ctypes import wintypes
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import threading
import time
import uuid

from . import mod_scope
from .engine_packages import EnginePackages
from .larp_controls import NativeLarpControls, author_nvidia
from .compile_progress import sample_progress
from .paths import Paths, atomic_bytes, read_json, update_json
from . import button_icons, crash_reports, dlss5, florinida, menyoo, vise, work_input, xess_cuda

TRAINER = "v0.5.3"
TITLE_EXE = "game_scarlett_master.exe"
_CORE_NAMES = {"larp.exe", "larp123.exe", "darner.exe", "victory.exe", "vodka.exe", "kelvaroq-engine.exe"}
# This build uses the v1.3.1 Windows shaders and SDK. Only the per-user
# launch copy is selected here. The component store retains the author's files.
FPS_PLAYER = "runtime/Larp/club/v1.3.1/larp.exe"
FPS_ORIGINAL = "8e0461e4868939d031b71e47aa9490d1a5b1c22535f41941280db9664ea2da96"
FPS_BUILD = {"bytes": 18826240, "sha256": "108a7323846c04483bcc7db0a080c3e9e778bc2553576eb90406043d491e080d"}
_GRAPHICS_ENV = {
    "resolution": "LARP_RESOLUTION", "frame_rate": "LARP_FRAME_RATE",
    "upscaler": "LARP_UPSCALER", "upscaler_mode": "LARP_UPSCALER_SCALE",
    "frame_generation": "LARP_FRAME_GENERATION", "frame_generator": "LARP_FRAME_GENERATOR",
    "reflex": "LARP_REFLEX", "texture_detail": "LARP_TEXTURE_DETAIL",
    "display_mode": "LARP_DISPLAY_MODE",
}
_SWITCHES = {
    "nvapi_cvv": "LARP_CVV", "first_person": "LARP_FIRST_PERSON",
    "stretch": "LARP_STRETCH", "hdr": "LARP_HDR",
    "skip_intro": "LARP_SKIP_INTRO", "perf_overlay": "LARP_PERF_OVERLAY",
    "mfg_unlocker": "LARP_MFG_UNLOCKER", "amd_glass_prepass": "LARP_AMD_GLASS_PREPASS",
    "fsr_auto_exposure": "LARP_FSR_AUTO_EXPOSURE",
}


def _pause_frame_generation(env, *, recovery=False):
    """Keep compatibility settings in the child environment, never in F10 or mod preferences."""
    env.update(LARP_FRAME_GENERATION="off", LARP_REFLEX="off", LARP_MFG_UNLOCKER="0",
               LARP_FG_BACKEND="ngx")
    for key in ("LARP_MFG_UNLOCKER_DLL", "LARP_FRAME_GENERATOR", "LARP_FG_HUDLESS", "LARP_STREAMLINE_DIR"):
        env.pop(key, None)
    if recovery:
        env.update(LARP_BYTE_VIEWS="0", LARP_D3D12_DRED="1")


def _map_limits(values):
    limits = {}
    if values.get("texture_detail") not in ("1 level down", "2 levels down"):
        limits["texture_detail"] = "1 level down"
    if values.get("frame_rate") not in ("15", "20", "25", "30", "40", "60"):
        limits["frame_rate"] = "60"
    return limits


def _frame_pause(values, session, busy, map_recovery, gpu_recovery):
    """Separate overrides on the running process from the next normal launch."""
    if busy:
        if (session.get("status") != "running" or session.get("kind") != "game"
                or session.get("engine") != "larp" or session.get("variant") != "nvidia"
                or session.get("multiplayer") or session.get("safe")):
            return None
        actual = session.get("graphics") or {}
        if not isinstance(actual, dict) or actual.get("LARP_FRAME_GENERATION") != "off":
            return None
        map_recovery = session.get("mapRecovery")
        gpu_recovery = session.get("gpuRecovery") or session.get("compatibility")
    if not (map_recovery or gpu_recovery):
        return None
    limits = {}
    if map_recovery:
        if busy:
            for key in ("frame_rate", "texture_detail"):
                value = actual.get(_GRAPHICS_ENV[key])
                if value and value != values.get(key):
                    limits[key] = value
        else:
            limits = _map_limits(values)
    return dict(current=busy, reason="map" if map_recovery else "gpu", limits=limits)


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _save_json(path, value):
    data = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    # A Windows status poll can briefly hold the old session file open during replacement.
    for delay in (0.01, 0.03, 0.08, None):
        try:
            atomic_bytes(path, data)
            return
        except PermissionError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=512)
def _file_hash(filename, size, stamp):
    digest = hashlib.sha256()
    with open(filename, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _processes(names=None):
    names = _CORE_NAMES if names is None else names
    if os.name != "nt":
        return {}
    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
        ]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    api.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for func in (api.Process32FirstW, api.Process32NextW):
        func.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
        func.restype = wintypes.BOOL
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    snap = api.CreateToolhelp32Snapshot(2, 0)
    if snap == ctypes.c_void_p(-1).value:
        raise OSError("Windows 进程列表暂时不可用。")
    result = {}
    try:
        item = ProcessEntry()
        item.dwSize = ctypes.sizeof(item)
        more = api.Process32FirstW(snap, ctypes.byref(item))
        while more:
            name = item.szExeFile.lower()
            if name in names:
                result[item.th32ProcessID] = name
            more = api.Process32NextW(snap, ctypes.byref(item))
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES
            raise OSError("读取 Windows 进程列表失败。")
    finally:
        api.CloseHandle(snap)
    return result


def game_running():
    return bool(_processes())


def _started_ticks(pid):
    if os.name != "nt" or not pid:
        return None
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    api.OpenProcess.restype = wintypes.HANDLE
    api.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = api.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        fields = [wintypes.FILETIME() for _ in range(4)]
        if api.GetProcessTimes(handle, *(ctypes.byref(f) for f in fields)):
            return (fields[0].dwHighDateTime << 32) | fields[0].dwLowDateTime
    finally:
        api.CloseHandle(handle)
    return None


@contextmanager
def _operation(local):
    """Serialize start, preload and process bookkeeping across launcher instances."""
    local.mkdir(parents=True, exist_ok=True)
    with (local / "runtime.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            except OSError as exc:
                raise OSError("另一个启动器正在更新运行状态，请稍后重试。") from exc
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _bool(value):
    return value is True or str(value).strip().lower() in {"1", "true", "yes", "on"}


def _pipeline_dir(paths):
    return paths.pipeline_for_engine(paths.selected_engine, paths.selected_larp_variant)


def _cache_log_filter(engine):
    # Developer shells can export RUST_LOG=warn. Keep that preference for other
    # modules while retaining the engine's cache hit/miss, preload and FPS lines.
    prefix = engine.upper() + "_LOG"
    base = os.environ.get(prefix) or os.environ.get("RUST_LOG") or ""
    if not base.strip() or base.strip().lower() in {"info", "debug", "trace"}:
        return base.strip() or "info"
    directives = {part.partition("=")[0].strip() for part in base.split(",")}
    targets = (engine + "_gpu::pipeline::make", engine + "_gpu::pipeline::blobs",
               engine + "_gpu::pipeline::manifest", engine + "_gpu::host")
    if engine == "larp":
        targets += ("larp_gpu::pager", "larp_gpu::sessionwatch", "larp_gpu::slfg", "larp_hle::mapmouse")
    return ",".join([base, *(target + "=info" for target in targets if target not in directives)])


def _shared_directory(target, alias):
    """Let the AMD runtime use the canonical save tree while isolating settings.ini."""
    target.mkdir(parents=True, exist_ok=True)
    target_info = target.lstat()
    if (not stat.S_ISDIR(target_info.st_mode) or target.is_symlink()
            or getattr(target_info, "st_file_attributes", 0) & 0x400):
        raise ValueError("共享存档位置必须为普通文件夹：" + str(target))
    try:
        existing = alias.lstat()
    except FileNotFoundError:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target.resolve()), str(alias))
        else:
            alias.symlink_to(target.resolve(), target_is_directory=True)
    else:
        is_link = alias.is_symlink() or getattr(existing, "st_reparse_tag", 0) == 0xA0000003
        if not is_link or not alias.is_dir() or not alias.samefile(target):
            raise ValueError("内核存档位置与共享目录不一致，请检查：" + str(alias))


from . import component_store


class Runtime:
    def __init__(self, paths: Paths):
        self.paths = paths
        self.packages = EnginePackages(paths)
        self.session_file = paths.local / "runtime-session.json"
        self._lock = threading.RLock()
        self.launch_phase = ""
        self.session_tag = None
        self.session_finished = None
        self.session_diagnostics = None

    def recover_crash(self):
        # Club may have closed before the game. Match the last session before
        # another launch can rotate its log or replace the process record.
        try:
            previous = read_json(self.session_file, {})
            if (previous.get("kind") != "game" or previous.get("crashReport")
                    or previous.get("status") not in ("failed", "running", "ended")):
                return
            with _operation(self.paths.local):
                record = self._session(_processes())
                if record.get("status") in ("failed", "ended") and not record.get("crashReport"):
                    if crash_reports.capture(self.paths, record):
                        _save_json(self.session_file, record)
        except (OSError, ValueError):
            pass

    @property
    def selected_engine(self):
        return self.paths.selected_engine

    def package_id(self, engine):
        if engine in ("darner", "vodka", "kelvaroq"):
            return engine
        if engine != "larp":
            raise ValueError("请选择可用内核。")
        return "larp-amd" if self.paths.selected_larp_variant == "amd" else None

    @property
    def root(self):
        package = self.package_id(self.selected_engine)
        selected = component_store.active(self.paths, package or "larp")
        if selected:
            return selected["root"]
        if package in ("vodka", "kelvaroq"):
            return component_store.base_dir(self.paths) / package
        return self.packages.root(package) if package else component_store.compatible_larp(self.paths)

    @property
    def bin(self):
        return self.root / "bin"

    @property
    def exe(self):
        if self.selected_engine == "kelvaroq":
            from .kelvaroq_package import ENGINE
            return self.root / ENGINE
        if self.selected_engine == "darner":
            return self.root / "bin/darner.exe"
        if self.selected_engine == "vodka":
            return self.paths.player_for_engine("vodka") / "bin/vodka.exe"
        return self.paths.player_for_engine("larp", self.paths.selected_larp_variant) / "bin" / "larp.exe"

    def _engine(self, engine):
        package = self.package_id(engine)
        selected = component_store.active(self.paths, package or "larp")
        if selected:
            variant = "windows" if engine in ("darner", "kelvaroq") else self.paths.selected_larp_variant
            names = [f"bin/{engine}.exe"]
            if engine == "kelvaroq":
                from .kelvaroq_package import REQUIRED
                names = REQUIRED
            elif engine != "darner":
                names.append("bin/D3D12/D3D12Core.dll")
            root = selected["root"]
            ready = all(self._valid(selected, name, root) for name in names)
            row = dict(version=selected["version"], path=str(root), executable=str(root / names[0]), ready=ready,
                       state="ready" if ready else "error", error="" if ready else "已选内核校验失败，请在组件更新页回退。",
                       receivedBytes=0, downloadBytes=0)
        elif engine == "kelvaroq":
            from .kelvaroq_package import ENGINE
            root = component_store.base_dir(self.paths) / engine
            variant = "windows"
            row = dict(version=None, path=str(root), executable=str(root / ENGINE), ready=False,
                       state="missing", error="", receivedBytes=0, downloadBytes=0)
        elif engine == "vodka":
            root = component_store.base_dir(self.paths) / "vodka"
            variant = self.paths.selected_larp_variant
            row = dict(version=None, path=str(root), executable=str(root / "bin/vodka.exe"), ready=False,
                       state="missing", error="请在首页安装 VODKA 内核。", receivedBytes=0, downloadBytes=0)
        elif package:
            row = self.packages.status(package)
            variant = "windows" if engine == "darner" else "amd"
        else:
            root = component_store.compatible_larp(self.paths)
            manifest = read_json(root / "manifest.json", {})
            ready = all(self._valid(manifest, name, root)
                        for name in ("bin/larp.exe", "bin/D3D12/D3D12Core.dll"))
            row = {"version": manifest.get("coreVersion"), "ready": ready, "state": "ready" if ready else "missing",
                   "error": "" if ready else "请在首页准备 LARP 内核。",
                   "path": str(root), "executable": str(root / "bin" / "larp.exe")}
            variant = "nvidia"
        capabilities = {"keyboard": True, "customBindings": True, "sceneOverrides": variant == "nvidia",
                        "customPrompts": variant == "nvidia", "mods": variant == "nvidia",
                        "trainer": engine == "larp", "precompile": True, "dlss": variant == "nvidia",
                        "fsr": True, "scenes": variant == "nvidia", "profiles": variant == "nvidia",
                        "ghst": engine == "larp", "ghstExperimental": variant == "amd", "frameGeneration": True}
        if engine == "kelvaroq":
            capabilities.update(customPrompts=True, dlss=self.paths.selected_larp_variant == "nvidia")
        if engine == "darner":
            from . import darner
            capabilities.update(darner.CAPABILITIES)
            capabilities["trainer"] = capabilities["ghst"]
            capabilities["dlss"] = self.paths.selected_larp_variant == "nvidia"
        if engine == "vodka":
            capabilities.update(customPrompts=True, sceneOverrides=False, scenes=False, profiles=False, ghst=True, trainer=True, mods=True)
            if variant == "amd":
                from .vodka import supports_radeon
                if selected and not supports_radeon(selected["version"]):
                    row.update(ready=False, state="missing", error="请更新 VODKA 后再使用 AMD 显卡。")
        elif selected and variant == "nvidia" and selected["channel"] != "enhanced":
            capabilities.update(customPrompts=False, sceneOverrides=False, scenes=False, profiles=False)
        total = row.get("downloadBytes", 0)
        return {**row, "id": engine, "name": {"larp": "LARP", "vodka": "VODKA", "darner": "Darner", "kelvaroq": "Kelvaroq"}[engine],
                "variant": variant, "packageId": package, "bundled": package is None and not selected and not component_store.on_demand(self.paths),
                "message": row.get("error") or "", "capabilities": capabilities,
                "progress": round(100 * row.get("receivedBytes", 0) / total) if total else 0}

    def engines(self):
        from .cachetools import CacheTools
        selected = self.selected_engine
        items = [self._engine(engine) for engine in self.paths.available_engines]
        active = next(i for i in items if i["id"] == selected)
        return {"selected": selected, "activeLabel": active["name"], "variant": active["variant"],
                "items": items, "busy": game_running() or CacheTools(self.paths)._busy()}

    def select_engine(self, engine):
        from .cachetools import CacheTools
        from .library import Library
        if engine not in self.paths.available_engines:
            if engine == "vodka":
                raise ValueError("当前显卡不支持 VODKA，请使用 LARP。")
            raise ValueError("请选择支持的运行内核。")
        with self._lock, _operation(self.paths.local), Library(self.paths).launch_guard():
            if CacheTools(self.paths)._busy():
                raise ValueError("请等待编译缓存迁移结束后再切换内核。")
            target = self._engine(engine)
            if not target["ready"]:
                raise ValueError(target["message"] or (target["name"] + " 需要先下载并校验。"))
            update_json(self.paths.engine_config, {"selected": "larp", "primary": engine})
        return self.engines()

    def keyboard_settings(self, engine, variant):
        if engine == "kelvaroq":
            from .kelvaroq import KelvaroqSettings
            return KelvaroqSettings(self.paths)
        if engine == "vodka":
            from .vodka_controls import VodkaControls
            return VodkaControls(self.paths)
        if engine == "larp" and (variant == "amd" or author_nvidia(self.paths)):
            return NativeLarpControls(self.paths, variant)
        from .settings import Settings
        return Settings(self.paths)

    def icon_enabled(self, scope):
        return scope[0] in ("larp", "vodka") and bool(read_json(button_icons.record_path(self.paths, scope), {}).get("enabled"))

    def edit_visual_mod(self, ident, enabled, source=None, multiplier=None, latest=False, profile=None):
        from .graphics_sdk import GraphicsSDK, NGX, SL
        from .library import Library
        with self._lock, _operation(self.paths.local), Library(self.paths).launch_guard():
            scope = self.selected_engine, self.paths.selected_larp_variant
            if type(enabled) is not bool:
                raise ValueError("扩展开关无效。")
            if ident == menyoo.ID:
                if scope not in mod_scope.SUPPORTED:
                    raise ValueError("Menyoo 单机扩展适用于 VODKA 或 NVIDIA 版 LARP。")
                menyoo.configure(self.paths, enabled, source=source, latest=latest)
                return
            if ident == "button-icons":
                view = self.keyboard_settings(*scope).keyboard() if enabled else {}
                button_icons.select(self.paths, scope, self.paths.player_for_engine(*scope) / "bin", view, enabled, source)
                return
            provider = {xess_cuda.ID: xess_cuda, dlss5.ID: dlss5}.get(ident)
            if provider is None or scope != ("larp", "nvidia"):
                raise ValueError("请先选择 NVIDIA 版 LARP。")
            state = provider.item(self.paths, scope)
            if enabled and not state["available"]:
                raise ValueError(state["description"])
            if multiplier is not None or profile is not None:
                if multiplier is None:
                    multiplier = state.get("multiplier")
                if provider is not xess_cuda or multiplier not in xess_cuda.MULTIPLIERS or not state["enabled"]:
                    raise ValueError("请先启用 XeSS-CUDA，并选择 2×、3× 或 4×。")
                xess_cuda.install(self.paths)
                xess_cuda.configure(self.paths, multiplier, profile=profile, remember=True)
                return
            if enabled:
                if provider is xess_cuda:
                    xess_cuda.check_device()
                provider.install(self.paths, source)
                if provider is xess_cuda and not self._sdk("dlss", SL):
                    GraphicsSDK(self.paths).install_streamline()
                if not self._sdk("dlss", NGX):
                    GraphicsSDK(self.paths).install()
            if provider is dlss5:
                dlss5.deploy(self.paths, self.exe.parent, enabled, preference=enabled)
            else:
                if enabled:
                    xess_cuda.configure(self.paths, state["multiplier"])
                update_json(xess_cuda.prefs(self.paths), {"enabled": enabled, "removed": False})

    def dlss5_profile(self, profile):
        from .library import Library
        with self._lock, _operation(self.paths.local), Library(self.paths).launch_guard():
            if (self.selected_engine, self.paths.selected_larp_variant) != ("larp", "nvidia"):
                raise ValueError("请切换到 NVIDIA 版 LARP。")
            if game_running():
                raise ValueError("请先退出游戏，再调整 DLSS 5。")
            dlss5.set_profile(self.paths, profile)

    def remove_visual_mod(self, ident):
        from .library import Library
        from . import visual_packages
        with self._lock, _operation(self.paths.local), Library(self.paths).launch_guard():
            if (self.selected_engine, self.paths.selected_larp_variant) != ("larp", "nvidia"):
                raise ValueError("请切换到 NVIDIA 版 LARP。")
            if ident == dlss5.ID:
                dlss5.deploy(self.paths, self.exe.parent, False, preference=False)
                visual_packages.remove(dlss5.root(self.paths), dlss5.FILES)
            elif ident == xess_cuda.ID:
                xess_cuda.remove(self.paths)
            else:
                raise ValueError("未知图形扩展。")

    def _valid(self, manifest, rel, root=None):
        item = manifest.get("files", {}).get(rel, {})
        p = (root if root is not None else self.root) / rel
        try:
            stat = p.stat()
            return stat.st_size == item["bytes"] and _file_hash(
                os.fspath(p), stat.st_size, stat.st_mtime_ns
            ) == item["sha256"]
        except (FileNotFoundError, KeyError, TypeError):
            return False

    def _sdk(self, subdir, required):
        folder = self.bin / subdir
        if subdir == "dlss" and (component_store.active(self.paths, "dlss") or component_store.active(self.paths, "streamline")):
            from .graphics_sdk import GraphicsSDK
            sdk = GraphicsSDK(self.paths).status()
            if sdk["streamlineReady" if any(n.startswith("sl.") for n in required) else "ready"]:
                return Path(sdk["path"])
        manifest = read_json(self.root / "manifest.json", {})
        if all(self._valid(manifest, f"bin/{subdir}/{name}") for name in required):
            return folder
        if subdir == "dlss":
            from .graphics_sdk import GraphicsSDK
            installed = GraphicsSDK(self.paths).status()
            key = "streamlineReady" if any(name.startswith("sl.") for name in required) else "ready"
            if installed[key]:
                return Path(installed["path"])
        return None

    def _fsr_libraries(self):
        from .fidelityfx import FidelityFX, FRAME_GENERATOR, LOADER, UPSCALER
        if component_store.active(self.paths, "fsr"):
            provider = FidelityFX(self.paths)
            return provider.locate((LOADER, UPSCALER)), provider.locate((LOADER, FRAME_GENERATOR))
        if self.package_id(self.selected_engine) == "larp-amd":
            # Never mix an upscaler and a frame generator from separate folders.
            native = self._sdk("fsr", (LOADER, UPSCALER, FRAME_GENERATOR))
            if native:
                return native, native
            installed = FidelityFX(self.paths).locate()
            if installed:
                return installed, installed
            return self._sdk("fsr", (LOADER, UPSCALER)), self._sdk("fsr", (LOADER, FRAME_GENERATOR))
        provider = FidelityFX(self.paths)
        return (provider.locate((LOADER, UPSCALER)) or self._sdk("fsr", (LOADER, UPSCALER)),
                provider.locate((LOADER, FRAME_GENERATOR)) or self._sdk("fsr", (LOADER, FRAME_GENERATOR)))

    def _prepare_shared_data(self, home):
        title = home / "data" / "7952987A"
        for directory in (home, title.parent, title):
            directory.mkdir(exist_ok=True, parents=True)
            info = directory.lstat()
            if directory.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("内核资料夹含有意外的目录联接：" + str(directory))
        for name in ("saves", "storage"):
            _shared_directory(self.paths.shared_settings.parent / name, title / name)

    def _prepare_player(self, executable=None):
        # LARP loads its mod DLLs and the Direct3D Agility SDK relative to its
        # executable. Keep its small boot files in the profile; larger read-only
        # graphics libraries and shader replacements are addressed in-place.
        manifest = read_json(self.root / "manifest.json", {})
        files = manifest.get("files", {})
        executable = executable or self.exe
        required = ["bin/" + executable.name]
        if executable.name != "darner.exe":
            required.append("bin/D3D12/D3D12Core.dll")
        required.extend(n for n in ("bin/msvcp140.dll", "bin/vcruntime140.dll", "bin/vcruntime140_1.dll")
                        if n in files)
        for name in required:
            if not self._valid(manifest, name):
                raise ValueError("内核文件不完整，请在组件更新页重新安装或回退。")
            dest = component_store.safe_location(executable.parent.parent / name)
            expected = files[name]
            source = self.root / name
            if (name == "bin/larp.exe" and manifest.get("id") == "larp"
                    and manifest.get("version") == "v1.3.1" and expected["sha256"] == FPS_ORIGINAL
                    and self.selected_engine == "larp" and self.paths.selected_larp_variant == "nvidia"):
                if component_store.matches(dest, FPS_BUILD):
                    continue
                player = self.paths.bundle / FPS_PLAYER
                if not player.is_file() and component_store.on_demand(self.paths):
                    from . import optional_assets
                    self.launch_phase = "正在准备 LARP 帧率统计组件"
                    try:
                        player = optional_assets.folder(self.paths, "fps", install=True) / "larp.exe"
                    except (OSError, ValueError):
                        # Users with an offline engine can still play with the author's player.
                        player = None
                    finally:
                        self.launch_phase = "正在准备键位、画面和扩展"
                if player and player.is_file():
                    source, expected = player, FPS_BUILD
            if dest.is_file():
                stat = dest.stat()
                if (stat.st_size == expected["bytes"] and
                        _file_hash(str(dest), stat.st_size, stat.st_mtime_ns) == expected["sha256"]):
                    continue
            data = source.read_bytes()
            if _digest(data) != expected["sha256"]:
                raise ValueError("运行文件在准备过程中发生变化，请重新打开启动器。")
            atomic_bytes(dest, data)

    def playtime(self, session):
        try:
            history = read_json(self.paths.local / "playtime.json", {})
        except (OSError, ValueError):
            history = {}
        seconds = history.get("seconds", 0)
        if type(seconds) is not int or seconds < 0:
            seconds = 0
        recent = history.get("recent")
        if session.get("kind") == "game" and session.get("log") and session["log"] != history.get("lastLog"):
            started = session.get("started")
            try:
                if session.get("status") == "running":
                    end = datetime.now(timezone.utc)
                elif session.get("ended"):
                    end = datetime.fromisoformat(session["ended"])
                else:
                    # Club may have been closed before the player. Never count time after the last log write.
                    log = self.paths.local / "logs" / Path(session["log"]).name
                    end = datetime.fromtimestamp(log.stat().st_mtime, timezone.utc)
                elapsed = (end - datetime.fromisoformat(started)).total_seconds()
                seconds += max(0, int(elapsed))
                recent = started
            except (ValueError, OSError, TypeError):
                pass
        return {"seconds": seconds, "recent": recent}

    def _remember_playtime(self, session):
        if session.get("kind") == "game" and session.get("log"):
            stats = self.playtime(session)
            try:
                _save_json(self.paths.local / "playtime.json", dict(stats, lastLog=session["log"]))
                from .career import remember
                remember(self.paths, session)
            except (OSError, ValueError):
                # A failed statistics write must not block a game or save operation.
                pass

    @staticmethod
    def _measure_memory(proc, log, stopped):
        from .performance import dedicated_memory
        peak = -1
        while not stopped.wait(5):
            try:
                current = dedicated_memory(proc.pid)
                if current is not None and current > peak and not stopped.is_set():
                    peak = current
                    _save_json(log.with_suffix(".memory.json"), {"peakMiB": peak})
            except (OSError, ValueError, AttributeError):
                return

    def _session(self, processes):
        session = read_json(self.session_file, {})
        if session.get("status") != "running":
            return crash_reports.previous_session(self.paths, session)
        pid = session.get("pid")
        if session.get("multiplayer") and pid not in processes:
            processes = _processes({"vimp.exe"})
        if pid in processes:
            start = _started_ticks(pid)
            if not session.get("startedTicks") or start is None or session["startedTicks"] == start:
                return session
        return dict(session, status=self._end_status(session, None))

    def player_activity(self):
        processes = _processes()
        session = self._session(processes)
        return {"busy": bool(processes) or session.get("status") == "running",
                "session": session if session.get("multiplayer") else None}

    def _end_status(self, session, returncode):
        if session.get("kind") != "precompile":
            return "ended" if returncode is None else ("completed" if returncode == 0 else "failed")
        if session.get("engine") == "kelvaroq":
            from .kelvaroq import progress
            if returncode is None:
                return "interrupted"
            if returncode:
                return "failed"
            sample = progress(session.get("pipeline") or self.paths.pipeline_for_engine("kelvaroq"), session.get("pid"))
            if sample and sample["empty"]:
                return "empty"
            if sample and sample["finished"] and not sample["failed"] and sample["percent"] == 100:
                return "completed"
            return "partial"
        if session.get("engine") in ("darner", "vodka"):
            from .darner import completion_status
            return completion_status(returncode)
        log = self._log_tail(session)
        if returncode not in (None, 0) or "preload done, leaving" not in log:
            return "interrupted" if returncode is None else "failed"
        # Tracing can leave ANSI attributes around field names even with a redirected console.
        plain = re.sub(r"\x1b\[[0-9;]*m", "", log)
        return "completed" if "blobs_not_written=0" in plain else "partial"

    def _log_tail(self, session):
        name = Path(session.get("log", "")).name
        if not name:
            return ""
        try:
            with (self.paths.local / "logs" / name).open("rb") as f:
                f.seek(max(0, f.seek(0, os.SEEK_END) - 16384))
                return f.read().decode("utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def info(self, *, safe=False, compatibility=False, multiplayer=False):
        from .mods import Mods
        mods = Mods(self.paths)
        engine = self.selected_engine
        active = self._engine(engine)
        variant = active["variant"]
        capabilities = active["capabilities"]
        ready_core = active["ready"]
        ready_trainer = mods.trainer_ready()
        enabled = capabilities["trainer"] and mods.trainer_enabled()
        processes = _processes()
        session = self._session(processes)
        busy = bool(processes) or session.get("status") == "running"
        activity = session.get("kind") if session.get("status") == "running" else ("external" if busy else "idle")
        problems = []
        if not ready_core:
            problems.append(active["message"] or (active["name"] + " 内核需要先下载并校验。"))
        if enabled and not ready_trainer and not safe:
            problems.append("GHST 已开启，请在「游戏扩展」安装修改器或关闭开关。")
        game = self.paths.game_dir
        if not game or not (game / TITLE_EXE).is_file():
            problems.append("请选择包含 game_scarlett_master.exe 的游戏目录。")
        # LARP obtains the title ID for save paths from the Xbox package manifest.
        elif not (game / "MicrosoftGame.config").is_file():
            problems.append("游戏目录缺少 MicrosoftGame.config，无法确定本地存档标识。")
        dlss = fsr = fsr_fg = None
        ready_native = not problems and not busy
        missing = []
        gpu_recovery = False
        map_recovery = False
        map_mode = None
        guard = None
        if engine in ("larp", "vodka"):
            if engine == "vodka":
                from .vodka import VodkaSettings
                graph = VodkaSettings(self.paths).graphics()["values"]
                if variant == "nvidia":
                    dlss = self._sdk("dlss", ("nvngx_dlss.dll", "nvngx_dlssg.dll"))
            elif variant == "amd":
                from .amd_settings import AmdSettings
                graph = AmdSettings(self.paths).graphics()["values"]
            else:
                from .settings import Settings
                graph = Settings(self.paths).graphics()["values"]
                can_recover = not (busy or safe or multiplayer or compatibility)
                map_mode = graph.get("map_compat", "auto")
                map_recovery = can_recover and map_mode == "on"
                gpu_recovery = map_recovery
                dlss = self._sdk("dlss", ("nvngx_dlss.dll", "nvngx_dlssg.dll"))
                scope = (engine, variant)
                for provider in (xess_cuda, dlss5):
                    if not read_json(provider.prefs(self.paths), {}).get("enabled"):
                        continue
                    if (compatibility or map_recovery) and provider is xess_cuda:
                        graph = dict(graph, upscaler="dlss")
                        continue
                    state = provider.item(self.paths, scope)
                    if provider is xess_cuda and can_recover:
                        if map_mode == "auto":
                            guard = xess_cuda.map_guard(session, active["version"], state)
                            map_recovery = bool(guard)
                        gpu_recovery = map_recovery or (
                            session.get("watchdog") is True
                            and xess_cuda.needs_device_recovery(session, active["version"], state))
                        if gpu_recovery:
                            graph = dict(graph, upscaler="dlss")
                            continue
                    if not state["available"] or not state["installed"]:
                        problems.append(state["name"] + " 无法加载，请在游戏扩展中修复或关闭。")
                        missing.append(provider.ID)
                    graph = dict(graph, upscaler="dlss")
                    if provider is xess_cuda:
                        from .graphics_sdk import SL
                        graph.update(frame_generator="dlss", frame_generation=state["multiplier"])
                        if not self._sdk("dlss", SL):
                            missing.append("streamline")
                            problems.append("XeSS-CUDA 需要 NVIDIA Streamline，请在组件更新中安装。")
            fsr, fsr_fg = self._fsr_libraries()
            fg = not (compatibility or gpu_recovery) and graph.get("frame_generation") not in (None, "", "off")
            auto_missing = engine == "larp" and variant == "nvidia" and fg and not fsr and not graph.get("upscaler")
            if not dlss and (auto_missing or graph.get("upscaler") == "dlss" or fg and graph.get("frame_generator") == "dlss"):
                missing.append("dlss")
                problems.append("当前设置需要 NVIDIA DLSS。可安装图形增强，或本次使用原画启动。")
            if (engine == "vodka" or graph.get("fg_backend") == "streamline") and fg and graph.get("frame_generator") in ("dlss", ""):
                from .graphics_sdk import SL
                if "streamline" not in missing and not self._sdk("dlss", SL):
                    missing.append("streamline")
                    problems.append("当前 DLSS 帧生成接口需要 NVIDIA Streamline，可在组件更新页安装。")
            if (not fsr and graph.get("upscaler") == "fsr") or (not fsr_fg and fg and graph.get("frame_generator") == "fsr"):
                missing.append("fsr")
                problems.append("当前设置需要 AMD FSR。可安装图形增强，或本次使用原画启动。")
        pipelines = _pipeline_dir(self.paths)
        current = (session.get("engine", "larp"), session.get("variant", "nvidia")) == (engine, variant)
        if engine == "kelvaroq" and session.get("pipeline") and session["pipeline"] != str(pipelines):
            current = False
        preload = session if current and session.get("kind") == "precompile" else {}
        if not preload:
            preload = read_json(self.paths.precompile_file(engine, variant, pipelines), {})
        if engine == "kelvaroq" and (preload.get("pipeline") != str(pipelines) or preload.get("coreVersion") != active["version"]):
            preload = {}
        detail = None
        if current and session.get("status") == "running" and session.get("log"):
            log = self.paths.local / "logs" / Path(session["log"]).name
            if engine == "kelvaroq" and activity == "precompile":
                from .kelvaroq import progress
                detail = progress(session.get("pipeline") or pipelines, session["pid"])
            else:
                detail = sample_progress(engine, log, kind=session.get("kind", "game"))
        can_precompile = engine in ("darner", "vodka", "kelvaroq") or (pipelines / "created-pipelines.bin").is_file()
        graphics_runtime = {"dlssAvailable": dlss is not None, "fsrAvailable": fsr is not None,
                            "fsrFrameGenerationAvailable": fsr_fg is not None}
        if engine == "larp" and variant == "nvidia":
            graphics_runtime["framePause"] = _frame_pause(graph, session, busy, map_recovery, gpu_recovery)
        if engine == "kelvaroq" and ready_core:
            libraries = self.root / "native"
            graphics_runtime.update(dlssAvailable=(libraries / "streamline/nvngx_dlss.dll").is_file(),
                                    fsrAvailable=(libraries / "fsr/amd_fidelityfx_upscaler_dx12.dll").is_file(),
                                    fsrFrameGenerationAvailable=(libraries / "fsr/amd_fidelityfx_framegeneration_dx12.dll").is_file(),
                                    xessAvailable=(libraries / "xess/libxess.dll").is_file())
        if engine == "darner":
            from . import darner
            graphics_runtime = darner.graphics_runtime(self.paths)
            graph = darner.DarnerSettings(self.paths).graphics()["values"]
            backend = graph.get("frame_generator")
            needs_fg = graph.get("frame_generation") not in (None, "", "off")
            if backend == "fsr4":
                if graph.get("upscaler_mode") != "off" and not graphics_runtime["fsrAvailable"]:
                    missing.append("fsr")
            elif graph.get("upscaler_mode") != "off" and not graphics_runtime["dlssAvailable"]:
                missing.append("dlss")
            if needs_fg and backend in ("fsr", "fsr4") and not graphics_runtime["fsrFrameGenerationAvailable"]:
                if "fsr" not in missing:
                    missing.append("fsr")
            if needs_fg and backend == "dlss" and not graphics_runtime["dlssAvailable"] and "dlss" not in missing:
                missing.append("dlss")
        notice = "Darner 会在首次使用所选画质时提示获取图形组件。" if engine == "darner" and missing else ""
        return {
            "engine": engine, "engineName": active["name"], "variant": variant, "capabilities": capabilities,
            "packageId": active["packageId"], "needDownload": (bool(active["packageId"]) or component_store.on_demand(self.paths)) and not ready_core,
            "coreVersion": active["version"], "trainerVersion": (component_store.active(self.paths, "ghst") or {}).get("version", TRAINER), "coreReady": ready_core,
            "trainerReady": ready_trainer, "trainerEnabled": enabled,
            "running": busy, "ready": not problems and not busy, "activity": activity,
            "gpuRecovery": gpu_recovery, "mapRecovery": map_recovery, "mapMode": map_mode, "mapGuard": guard,
            "xessIssue": xess_cuda.diagnose(self.paths, session) if current and activity == "game" else None,
            "problems": problems, "session": session, "missingGraphics": missing, "graphicsNotice": notice,
            "nativeReady": ready_native,
            **graphics_runtime,
            "precompile": {"available": ready_native and can_precompile,
                           "detail": detail, "phase": detail.get("phase") if detail else None,
                           "progress": detail.get("percent") if detail else None,
                           "running": activity == "precompile", "status": preload.get("status", "idle"),
                           "log": preload.get("log"), "path": str(pipelines)},
        }

    def _nvidia_settings(self, graphics, native):
        from .input_tools import input_environment
        from .mods import Mods
        from .worldsmith import Worldsmith
        controls = self.paths.controls if self.paths.controls.is_file() else self.paths.default_controls
        if author_nvidia(self.paths):
            controls = NativeLarpControls(self.paths, "nvidia").controls_path
        env = {
            "LARP_DATA_DIR": str(self.paths.data_dir), "LARP_CONTROLS_INI": str(controls),
            "LOCALAPPDATA": str(self.paths.runtime_profile),
            "LARP_NO_MODS": "0" if Mods(self.paths).should_load() or Worldsmith(self.paths).enabled("larp", "nvidia") else "1",
        }
        env.update(input_environment(self.paths))
        for key, var in _GRAPHICS_ENV.items():
            value = graphics.get(key)
            if value is not None and str(value).strip():
                env[var] = str(value)
        for key, var in _SWITCHES.items():
            if key in graphics:
                env[var] = "1" if _bool(graphics[key]) else "0"
        if "skip_bink" in graphics:
            # Looping movies drive the phone UI. Pinning them to their final
            # frame can stall the title's movie update when the phone opens.
            env["LARP_SKIP_BINK"] = "1" if _bool(graphics["skip_bink"]) else "0"
        if "advisor" in graphics:
            env["LARP_NO_ADVISOR"] = "0" if _bool(graphics["advisor"]) else "1"
        dlss = self._sdk("dlss", ("nvngx_dlss.dll", "nvngx_dlssg.dll"))
        if graphics.get("ray_reconstruction") and not native and graphics.get("upscaler") == "dlss":
            manifest = read_json(self.root / "manifest.json", {})
            if all(self._valid(manifest, "bin/dlss/" + n) for n in ("nvngx_dlss.dll", "nvngx_dlssg.dll", "nvngx_dlssd.dll")):
                dlss = self.bin / "dlss"
        if dlss:
            env["LARP_DLSS_PATH"] = str(dlss)
        streamline = self._sdk("dlss", ("sl.interposer.dll", "sl.common.dll", "sl.dlss_g.dll", "sl.pcl.dll", "sl.reflex.dll"))
        if streamline:
            env["LARP_STREAMLINE_DIR"] = str(streamline)
        fsr, fsr_fg = self._fsr_libraries()
        if fsr or fsr_fg:
            env["LARP_FSR_PATH"] = str(fsr or fsr_fg)
        # Do not leave the default upscaler hook enabled on the offline release
        # when no compatible graphics libraries are installed.
        automatic = graphics.get("upscaler") in (None, "", "auto", "default")
        if native or (automatic and not dlss and not fsr):
            env["LARP_UPSCALER"] = "off"
            env["LARP_FRAME_GENERATION"] = "off"
        if native:
            env["LARP_REFLEX"] = "off"
            env["LARP_FG_BACKEND"] = "ngx"
            env["LARP_MFG_UNLOCKER"] = "0"
            env.pop("LARP_FRAME_GENERATOR", None)
        return env

    def plan(self, native=False, precompile=False, compatibility=False, *, map_recovery=None):
        game = self.paths.game_dir
        if not game or not (game / TITLE_EXE).is_file():
            raise ValueError("请选择包含 game_scarlett_master.exe 的游戏目录。")
        if not (game / "MicrosoftGame.config").is_file():
            raise ValueError("游戏目录缺少 MicrosoftGame.config。")
        if self.selected_engine == "kelvaroq":
            from . import kelvaroq
            return kelvaroq.plan(self.paths, self.root, native=native, precompile=precompile)
        if self.selected_engine == "vodka":
            from . import vodka
            result = vodka.plan(self, native=native, precompile=precompile)
            prompts = button_icons.prompt_mode(self.paths, ("vodka", self.paths.selected_larp_variant))
            if not precompile and prompts:
                result["envOverrides"]["LARP_PROMPTS"] = prompts
            return result
        if self.selected_engine == "darner":
            from . import darner
            graphics = darner.DarnerSettings(self.paths).graphics()["values"]
            plan = darner.plan(self.paths, self.root, graphics, precompile=precompile, native=native)
            plan["envOverrides"]["DARNER_LOG"] = _cache_log_filter("darner")
            return plan
        home = self.exe.parent.parent
        from . import larp_picture
        amd = self.paths.selected_larp_variant == "amd"
        picture = larp_picture.Picture(self.paths, amd) if larp_picture.supported(self.paths, amd) else None
        if self.paths.selected_larp_variant == "amd":
            from .amd_settings import AmdSettings
            from .mods import Mods
            from .worldsmith import Worldsmith
            settings = AmdSettings(self.paths)
            graphics = picture.values if picture else settings.graphics()["values"]
            env = dict(settings.launch_environment(native=native))
            env.update(LARP_DATA_DIR=str(home / "data"), LOCALAPPDATA=str(self.paths.runtime_profile),
                       LARP_NO_MODS="0" if Mods(self.paths).trainer_enabled() or Worldsmith(self.paths).enabled("larp", "amd") else "1")
            fsr, fsr_fg = self._fsr_libraries()
            if fsr or fsr_fg:
                env["LARP_FSR_PATH"] = str(fsr or fsr_fg)
        else:
            from .settings import Settings
            graphics = read_json(self.paths.settings_json, {})
            graphics.update(picture.values if picture else Settings(self.paths).graphics()["values"])
            env = self._nvidia_settings(graphics, native)
            if picture:
                picture.environment(env)
                if native:
                    env.update(LARP_UPSCALER="off", LARP_FRAME_GENERATION="off", LARP_REFLEX="off")
            if not native and not precompile:
                for provider in (xess_cuda, dlss5):
                    if read_json(provider.prefs(self.paths), {}).get("enabled"):
                        if picture:
                            for key in ("upscaler_mode", "reflex"):
                                if graphics.get(key) not in ("default", "", None):
                                    env.setdefault(_GRAPHICS_ENV[key], graphics[key])
                        if compatibility and provider is xess_cuda:
                            env["LARP_UPSCALER"] = "dlss"
                            if env.get("LARP_UPSCALER_SCALE") in (None, "", "off"):
                                env["LARP_UPSCALER_SCALE"] = "quality"
                            continue
                        state = provider.item(self.paths, ("larp", "nvidia"))
                        env.update(provider.environment(self.paths, state, env))
        env.update(LARP_GAME_DIR=str(game), LARP_CACHE_DIR=str(self.paths.cache_dir),
                   LARP_LOG=_cache_log_filter("larp"),
                   LARP_SHADER_REPLACE=str(self.bin / "shader-replace"))
        if picture and picture.values.get("vram_reserve") and not (native or compatibility or precompile):
            env["LARP_VRAM_RESERVE"] = "1"
        if picture and picture.values.get("native_16bit") and not (native or compatibility):
            env["LARP_SHADER_OPT"] = "1151"
        if not picture or "language" not in picture.actual:
            env["LARP_LANGUAGE"] = "zh-CN"
        if not precompile:
            env["LARP_STACKS_AT_KILL"] = "1"
            if graphics.get("tv_compat") in (True, "on"):
                env.update(LARP_ALIAS_SHARE="0", LARP_SKIP_BINK="0")
            if compatibility or native:
                env["LARP_SKIP_BINK"] = "0"
            if compatibility:
                _pause_frame_generation(env)
        if not precompile and work_input.supports_larp(self.paths, self.paths.selected_larp_variant) and env.get("LARP_CONTROLS") != "pad":
            env.update(LARP_NO_MODS="0", LARP_LOG=work_input.log_filter(env["LARP_LOG"], "larp"))
        prompts = button_icons.prompt_mode(self.paths, ("larp", self.paths.selected_larp_variant))
        if not precompile and prompts:
            env["LARP_PROMPTS"] = prompts
        if precompile:
            env.update(LARP_PRELOAD="1", LARP_NO_MODS="1")
        args = ["run", str(game / TITLE_EXE), "--execute"]
        console = graphics.get("console")
        if not amd and console in ("series-x", "series-s") and not (picture and "console" in picture.actual):
            args.extend(["--console", console])
        # The stock AMD build reads all three entries from its own menu_style.ini;
        # supplying their command-line counterparts would lock the F10 controls.
        budgets = () if self.paths.selected_larp_variant == "amd" else (
            ("card_budget_mb", "--card-budget"), ("stream_budget_mb", "--stream-budget"))
        stream = None
        if map_recovery and compatibility and not (amd or native or precompile):
            # Override only the child process, including values normally read
            # from F10. Never increase detail or a player's lower frame cap.
            for key, value in _map_limits(graphics).items():
                env[_GRAPHICS_ENV[key]] = value
            stream = larp_picture.map_stream_budget(map_recovery["version"], graphics, map_recovery["memory"])
        for key, option in budgets:
            if stream and key == "stream_budget_mb":
                args.extend([option, str(stream)])
                continue
            if picture and key in picture.actual:
                continue
            value = graphics.get(key)
            if value not in (None, ""):
                if not str(value).isdecimal() or not 1 <= int(value) <= 1048576:
                    raise ValueError("显存与流式缓存预算须为 1 至 1048576 的整数，或留空。")
                args.extend([option, str(int(value))])
        return {"exe": str(self.exe), "args": args, "cwd": str(home),
                "envOverrides": env, "log": str(self.paths.local / "logs")}

    def set_trainer(self, enabled):
        from .mods import Mods
        Mods(self.paths).set_enabled("ghst", enabled)
        return self.info()

    def launch(self):
        return self._start("game")

    def launch_lan(self, play):
        return self._start("game", multiplayer=play)

    def launch_native(self):
        return self._start("game", native=True)

    def precompile(self):
        return self._start("precompile")

    def launch_safe(self):
        return self._start("game", native=True, safe=True)

    def launch_compatible(self):
        return self._start("game", compatibility=True)

    def _start(self, kind, native=False, multiplayer=None, safe=False, compatibility=False):
        from .component_updates import recover_component_switch
        from .library import Library
        from .mods import Mods
        from .settings import Settings
        self.launch_phase = "正在检查文件和存档"
        pilot_env = {}
        with self._lock, _operation(self.paths.local), Library(self.paths).launch_guard(checkpoint=kind=="game" and not multiplayer):
            recover_component_switch(self.paths, component_store.choices(self.paths))
            status = self.info(safe=safe, compatibility=compatibility, multiplayer=bool(multiplayer))
            if status["running"]:
                raise ValueError("已有游戏或其他任务正在运行。")
            if status["problems"] and not ((native or kind == "precompile") and status["nativeReady"]):
                raise ValueError(" ".join(status["problems"]))
            if kind == "precompile" and not status["precompile"]["available"]:
                raise ValueError("暂时没有已记录的渲染管线。运行游戏并正常退出后即可预编译。")
            engine, variant = status["engine"], status["variant"]
            if compatibility and (engine, variant) != ("larp", "nvidia"):
                raise ValueError("兼容启动适用于 NVIDIA 版 LARP。")
            selected = component_store.active(self.paths, self.package_id(engine) or "larp")
            if selected:
                component_store.entry(self.paths, selected["id"], selected["token"], verify=True)
            precompile = kind == "precompile"
            self.launch_phase = "正在准备键位、画面和扩展"
            scope = engine, variant
            from . import extension_keys
            if scope in mod_scope.SUPPORTED:
                from . import club_addons
                story = not (precompile or safe or multiplayer)
                if club_addons.enabled(self.paths):
                    club_addons.configure(self.paths, True, story=story)
            if engine == "kelvaroq":
                from .kelvaroq import KelvaroqSettings
                settings = KelvaroqSettings(self.paths)
                settings.prepare()
                if not precompile:
                    self._prepare_shared_data(settings.home)
            elif engine == "darner":
                from . import darner
                settings = darner.DarnerSettings(self.paths).graphics()["values"]
                if darner.uses_run(self.root):
                    home = darner._native_home(self.paths, native)
                    self._prepare_player(home / "bin/darner.exe")
                    self._prepare_shared_data(home)
                darner.prepare(self.paths, self.root, settings, precompile=precompile, native=native, safe=safe)
            else:
                self._prepare_player()
                if engine == "vodka":
                    from .vodka import VodkaSettings
                    from .vodka_controls import VodkaControls
                    self._prepare_shared_data(self.paths.runtime_home)
                    if not precompile:
                        settings = VodkaSettings(self.paths)
                        settings.prepare_graphics()
                        VodkaControls(self.paths).prepare_controls(pilot_env=None if safe else pilot_env)
                        if not safe:
                            Mods(self.paths).prepare()
                            work_input.prepare(self.paths)
                elif variant == "amd":
                    from .amd_settings import AmdSettings
                    self._prepare_shared_data(self.exe.parent.parent)
                    settings = AmdSettings(self.paths)
                    settings.prepare_graphics()
                    settings.prepare_controls()
                    if not precompile and not safe:
                        Mods(self.paths).prepare_trainer()
                elif not precompile:
                    from . import larp_picture
                    if larp_picture.supported(self.paths):
                        larp_picture.Picture(self.paths).save({}, initialize=True)
                    if selected and selected["channel"] != "enhanced":
                        NativeLarpControls(self.paths, "nvidia").prepare_controls()
                    else:
                        Settings(self.paths).ensure_controls()
                    if not safe:
                        Mods(self.paths).prepare()
                if not precompile and not safe:
                    from .worldsmith import Worldsmith
                    Worldsmith(self.paths).prepare(engine, variant)
                    if scope in mod_scope.SUPPORTED:
                        menyoo.prepare(self.paths)
                        if not multiplayer:
                            extension_keys.resolve(self.paths)
                    if engine == "larp":
                        if work_input.supports_larp(self.paths, variant):
                            work_input.prepare(self.paths, engine, variant)
                    if button_icons.prompt_mode(self.paths, scope) == "xbox":
                        button_icons.apply(self.paths, scope, self.exe.parent, self.keyboard_settings(*scope).keyboard(), True)
            previous = status.get("session") or {}
            if previous.get("status") == "ended":
                # The launcher was closed while the previous game was still running.
                xess_cuda.remember_issue(self.paths, previous)
            # A watchdog recovery lasts one run. Both direct device-loss
            # patterns keep the map guard for the same graphics setup.
            gpu_recovery = bool(kind == "game" and not (native or safe or multiplayer)
                                and status.get("gpuRecovery"))
            recovery = None
            if gpu_recovery and status.get("mapRecovery"):
                version = status.get("coreVersion")
                measured = crash_reports.last_card_memory(self.paths, previous, version)
                recovery = dict(version=version, memory=measured or status.get("mapGuard") or {})
            plan = self.plan(native=native, precompile=precompile, compatibility=compatibility or gpu_recovery,
                             map_recovery=recovery)
            failure = previous.get("crashDetail")
            device_recovery = gpu_recovery or (compatibility and isinstance(failure, dict) and failure.get("deviceError"))
            if safe and engine == "darner":
                plan["envOverrides"].update(DARNER_NO_MODS="1", DARNER_TRAINER="0")
                plan["args"] = ["DARNER_MODS=0" if a.startswith("DARNER_MODS=") else
                                "DARNER_TRAINER=0" if a.startswith("DARNER_TRAINER=") else a for a in plan["args"]]
            elif safe and engine != "kelvaroq":
                empty = self.paths.local / "safe-mode" / "mods"
                empty.mkdir(parents=True, exist_ok=True)
                plan["envOverrides"].update(LARP_NO_MODS="1", LARP_MODS_DIR=str(empty), LARP_PROMPTS="keys")
            self._remember_playtime(previous)
            xess_info = None
            if scope == ("larp", "nvidia"):
                options = plan["envOverrides"]
                if "LARP_MFG_UNLOCKER_DLL" in options:
                    xess_cuda.install(self.paths)
                    xess_info = xess_cuda.configure(self.paths, options["LARP_FRAME_GENERATION"])
                dlss5.deploy(self.paths, self.exe.parent, "RESHADE_BASE_PATH_OVERRIDE" in options)
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("LARP_", "DARNER_", "KELVAROQ_"))}
            env.update(plan["envOverrides"])
            extension_keys.prepare_env(self.paths, env, scope in mod_scope.SUPPORTED and not (precompile or safe or multiplayer))
            env.pop("GTA6CLUB_COOP",None)
            if scope in mod_scope.SUPPORTED:
                from . import club_addons
                club_addons.coop_env(self.paths,env,not (precompile or safe or multiplayer))
            vise.prepare(self.paths, scope, env, story=not (precompile or safe or multiplayer))
            if not precompile and not safe and not multiplayer and scope in mod_scope.SUPPORTED and florinida.enabled(self.paths):
                env["FLORINIDA_ZH"] = "1"
            for folder in (Path(env.get("LARP_CACHE_DIR", self.paths.cache_dir)), self.paths.data_dir):
                folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            name = "translate" if kind == "precompile" else "game"
            if engine in ("darner", "vodka", "kelvaroq"):
                name = engine + "-" + name
            log = self.paths.local / "logs" / f"{name}-{stamp}-{uuid.uuid4().hex[:8]}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            env.pop("GTA6CLUB_INPUT_LOG", None)
            env.pop("GTA6CLUB_MAP", None)
            env.pop("GTA6CLUB_WORK_KEYS", None)
            env.pop("GTA6CLUB_WORK_BINDINGS", None)
            env.pop("GTA6CLUB_FLIGHT_BINDINGS", None)
            env.pop("GTA6CLUB_WORK_HELPER", None)
            env.pop("GTA6CLUB_FISHING_KEYS", None)
            env.pop("GTA6CLUB_RR_INPUT", None)
            env.pop("GTA6CLUB_WORK_VEHICLE_ACTIVE", None)
            if not precompile and not safe and (engine == "vodka" or engine == "larp" and work_input.supports_larp(self.paths, variant)
                                   and env.get("LARP_CONTROLS") != "pad"):
                env["GTA6CLUB_INPUT_LOG"] = str(log)
                if not multiplayer:
                    env["GTA6CLUB_MAP"] = "1"
                keys = self.keyboard_settings(engine, variant).keyboard()
                env["GTA6CLUB_FISHING_KEYS"] = work_input.fishing_keys(keys)
                bindings = work_input.work_bindings(keys)
                env.update(pilot_env)
                if engine == "larp" and work_input.suppress_larp_mouse_lift(keys):
                    env["GTA6CLUB_FLIGHT_BINDINGS"] = "/////01/"
                env["GTA6CLUB_WORK_BINDINGS"] = work_input.work_groups(bindings)
                env["GTA6CLUB_WORK_HELPER"] = str(self.paths.bundle / work_input.BUNDLE_FOLDER / work_input.HELPER)
                prompts = next((r["value"] for r in keys["mouse"] if r["key"] == "prompts"), "keys")
                keyboard_prompts = self.icon_enabled(scope) or env.get("LARP_PROMPTS", prompts) in ("auto", "keys")
                env["GTA6CLUB_WORK_KEYS"] = work_input.hint(bindings) if keyboard_prompts else "off"
            command = [plan["exe"]] + plan["args"]
            self.launch_phase = "正在启动游戏进程"
            output_log = log
            if multiplayer:
                command = multiplayer.command(self.paths, plan, env, log, scope)
                output_log = log.with_name("lan-client-" + log.stem + ".log")
            if compatibility or gpu_recovery:
                # Extensions also prepare the environment. Apply the final values at handoff.
                _pause_frame_generation(env, recovery=device_recovery)
            with output_log.open("xb") as output:
                proc = subprocess.Popen(command, cwd=plan["cwd"], env=env,
                                        stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            record = {"pid": proc.pid, "engine": engine, "variant": variant, "kind": kind,
                      "status": "running", "started": _stamp(),
                      "startedTicks": _started_ticks(proc.pid), "log": str(log)}
            if engine == "kelvaroq":
                record["pipeline"] = status["precompile"]["path"]
                record["coreVersion"] = status["coreVersion"]
            if safe:
                record["safe"] = True
            if gpu_recovery:
                record["gpuRecovery"] = True
            if kind == "game" and status.get("mapMode") in ("auto", "on", "off"):
                record.update(mapMode=status["mapMode"], mapRecovery=bool(recovery))
            if recovery:
                if status.get("mapGuard"):
                    record["mapGuard"] = status["mapGuard"]
                if "--stream-budget" in plan["args"]:
                    record["mapStreamMiB"] = int(plan["args"][plan["args"].index("--stream-budget") + 1])
            if compatibility or gpu_recovery:
                record["compatibility"] = True
            if multiplayer:
                record.update(multiplayer={"address": multiplayer.address, "name": multiplayer.room_name},
                              clientLog=str(output_log))
            if env.get("GTA6CLUB_MAP"):
                record["mapFeed"] = True
            if xess_info:
                record.update(renderer=xess_cuda.ID, **xess_info)
            if "RESHADE_BASE_PATH_OVERRIDE" in plan["envOverrides"]:
                record["neuralRendering"] = True
            if not precompile:
                if self.session_tag:
                    record["sessionTag"] = self.session_tag
                if self.session_diagnostics:
                    record["configurationChanges"] = self.session_diagnostics
                diagnostics = dict(env)
                if engine == "vodka":
                    # F10 writes settings.ini. Launch overrides (including native
                    # mode) still take precedence in the session snapshot.
                    for key, variable in _GRAPHICS_ENV.items():
                        if key in plan["graphics"]:
                            diagnostics.setdefault(variable, plan["graphics"][key])
                if engine == "larp":
                    from . import larp_picture
                    if larp_picture.supported(self.paths, variant == "amd"):
                        try:
                            snapshot = larp_picture.Picture(self.paths, variant == "amd").values
                            for key, variable in {**larp_picture.ENV, "fg_backend":"LARP_FG_BACKEND"}.items():
                                if key in snapshot and snapshot[key] not in ("default", ""):
                                    value = snapshot[key]
                                    diagnostics.setdefault(variable, int(value) if type(value) is bool else value)
                        except (OSError, ValueError):
                            pass
                    if compatibility or gpu_recovery:
                        diagnostics.pop("LARP_FRAME_GENERATOR", None)
                record.update(coreVersion=status.get("coreVersion"), graphics=crash_reports.graphics(diagnostics))
                if engine == "kelvaroq":
                    record["graphics"].update(crash_reports.graphics(
                        {"KELVAROQ_" + k.upper(): v for k, v in plan["graphics"].items()} | plan["envOverrides"]))
                try:
                    active = read_json(self.paths.local / "plans/active.json", {})
                    if active.get("engine") == engine:
                        record["planName"] = active.get("name")
                except (OSError, ValueError):
                    pass
            try:
                _save_json(self.session_file, record)
                if kind == "precompile":
                    _save_json(self.paths.precompile_file(engine, variant, record.get("pipeline")), record)
            finally:
                # The process already exists even if the local disk filled up.
                threading.Thread(target=self._wait, args=(proc, record, getattr(multiplayer, "on_exit", None)),
                                 name=engine + "-session", daemon=True).start()
            return dict(record)

    def _wait(self, proc, record, on_exit=None):
        stopped = threading.Event()
        if record["kind"] == "game" and not record.get("multiplayer"):
            threading.Thread(target=self._measure_memory, args=(proc, Path(record["log"]), stopped),
                             daemon=True, name="club-gpu-memory").start()
        try:
            code = proc.wait()
        finally:
            stopped.set()
            if on_exit:
                on_exit()
        record = dict(record, status=self._end_status(record, code), exitCode=code, ended=_stamp())
        try:
            self._record_exit(record, code)
        finally:
            if record.get("multiplayer") and getattr(self,"room_finished",None):
                self.room_finished()
            if record.get("sessionTag") and self.session_finished:
                self.session_finished(record)

    def _record_exit(self, record, code):
        with self._lock, _operation(self.paths.local):
            current = read_json(self.session_file, {})
            if current.get("log") != record["log"]:
                return
            if record.get("engine") == "vodka" and record["kind"] == "game" and not record.get("safe"):
                from .vodka_controls import VodkaControls
                try:
                    VodkaControls(self.paths).clear_pilot_routes()
                except (OSError, ValueError):
                    # A concurrent edit wins. The next launch filters stale routes.
                    pass
            if code and record.get("multiplayer"):
                detail = self._log_tail({"log": record["clientLog"]}).lower()
                if "foreign" in detail or "another mod" in detail or "another version" in detail:
                    issue = "联机组件与内核目录内的其他插件冲突，请在游戏扩展中检查已安装的插件。"
                elif "older" in detail and "holds" in detail:
                    issue = "上一次游戏仍在使用联机组件，请退出游戏后重试。"
                else:
                    issue = "联机客户端已退出（代码 %s），请打开日志文件夹查看这次的启动记录。" % code
                record["issue"] = issue
            if record["kind"] == "game":
                crash_reports.capture(self.paths, record)
            self._remember_playtime(record)
            xess_cuda.remember_issue(self.paths, record)
            _save_json(self.session_file, record)
            if record["kind"] == "precompile":
                _save_json(self.paths.precompile_file(record["engine"], record["variant"], record.get("pipeline")), record)

