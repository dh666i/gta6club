"""XeSS-CUDA through the selected LARP player's external Streamline FG provider."""
import ctypes
from functools import lru_cache
import mmap
import os
import re
from pathlib import Path
import shutil
import tempfile

from . import component_store as store, visual_packages as packages
from .gpu import supports_vodka
from .paths import read_json, update_json
from .settings import _Ini, _bytes, _commit, _json_bytes, _object


ID = "xess-cuda"
VERSION = "0.4.3-bugfix2"
MULTIPLIERS = ("2x", "3x", "4x")
PROFILES = ("auto", "stable", "quality")
_STREAMLINE_SAMPLE = re.compile(r"Streamline frame generation: (\d+) presents .*?, (\d+) frames shown by DLSS-G")
LEGACY_ARCHIVE = "GTA6Club-LARP-RR-r10FIX-XeSS-CUDA.zip"
FILES = {
    "version.dll": (881952, "898190fe1521027cd6b3a2a881a2558a993be7dbf9c94ec90c6128e36f634a56"),
    "dlssg_sm86/backend/sm86_backend.dll": (2794784, "2e73ff16db16cf75bd9aecfdbe918520c112db4595572602bab0be311e472fdb"),
    "dlssg_sm86/kernels/fg_kernels.dll": (19995936, "1b98a185873edefbfac0fbc2874b1da85289b84c963d340f87c7cc5e7eaff7b3"),
    "dlssg_sm86/runtime/nvngx_dlssg.dll": (7506544, "cadee1aa6db3907babdc3285da2aebc4553d92b89c38ba3eae8abd8bba1bea72"),
    "dlssg_sm86/xefg/xefg_kernels.dll": (24363296, "00bf4d9a07ba9e855c9af2cdf76037c55ed14ab42a19e7f78917413ca846e73f"),
    "LICENSE.md": (1065, "7537220f50c6430d953eda8bff01f0817014e604cb3607f3b62c786d070d8570"),
    "THIRD_PARTY_NOTICES.txt": (11299, "4963071aad4988b4b2323a35eb36ae0fbb23faba3d50be03cf0d85313f5206b9"),
}
PACKAGE = packages.Package(
    "https://github.com/sdli1995/dlssg_for_sm86/releases/download/" + VERSION + "/dlssg-release-" + VERSION + "-x64.zip",
    145644848, "032735c063d372d52961ca4583d449fa2f800be74d5d6373da3ee9b574bc0860", FILES, 843079002)


def _working(paths, release):
    folder = paths.local / "components" / ID
    return store.safe_location(folder / "managed" / release["token"] if release else folder / VERSION)


def root(paths):
    return _working(paths, store.active(paths, ID))


def _baseline_bundle(paths):
    size, digest = FILES["version.dll"]
    return store.previous_asset(paths, f"runtime/Extensions/{ID}/{VERSION}/version.dll",
                                {"bytes": size, "sha256": digest}).parent


def baseline_ready(paths):
    return (packages.complete(_working(paths, None), FILES) or packages.complete(_baseline_bundle(paths), FILES)
            or not read_json(prefs(paths), {}).get("removed") and packages.complete(legacy(paths), FILES))


def _selected_files(release):
    if set(release["files"]) != set(FILES):
        raise ValueError("XeSS-CUDA 组件的文件布局与当前启动器不兼容。")
    return {n: (r["bytes"], r["sha256"]) for n, r in release["files"].items()}


def legacy(paths):
    return paths.player / "Larp-RR/r10FIX-20fab0a1ad1c/bin/xess-cuda"


def prefs(paths):
    return store.safe_location(paths.kernel / "xess-cuda.json")


@lru_cache(maxsize=12)
def _loader(exe, size, modified):
    if size:
        with exe.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return all(data.find(s) >= 0 for s in (b"LARP_MFG_UNLOCKER_DLL", b"LARP_STREAMLINE_DIR", b"LARP_FG_BACKEND"))
    return False


def supported(paths, scope):
    if scope != ("larp", "nvidia") or not supports_vodka():
        return False
    selected = store.active(paths, "larp")
    exe = (selected["root"] if selected else store.compatible_larp(paths)) / "bin/larp.exe"
    if not store.ordinary(exe):
        return False
    info = exe.stat()
    return _loader(exe, info.st_size, info.st_mtime_ns)


def _profile(state, version):
    preference = state.get("profile", "auto")
    if preference not in PROFILES:
        preference = "auto"
    reduced = preference == "stable" or (preference == "auto" and state.get("recoveryVersion") == version)
    return preference, reduced


def menu_device_loss(session):
    """Recognise both a frozen menu and a failed Present during the transition."""
    detail = session.get("crashDetail")
    if (not isinstance(detail, dict) or session.get("watchdog")
            or detail.get("deviceReason") not in ("0x887A0005", "0x887A0006", "0x887A0007")):
        return False
    seconds = detail.get("fgOffSeconds")
    if detail.get("fgPresentFailed") is True and type(seconds) in (float, int) and 0 <= seconds <= 15:
        return True
    duration = detail.get("menuStallSeconds")
    count = detail.get("menuSamples")
    return (type(duration) in (float, int) and 60 <= duration <= 86400
            and type(count) is int and count >= 10)


def needs_device_recovery(session, core_version, state):
    """Match an interrupted FG transition or a later device loss in a stalled menu."""
    failure = session.get("crashDetail")
    graphics = session.get("graphics")
    if not isinstance(failure, dict) or not isinstance(graphics, dict):
        return False
    seconds = failure.get("fgOffSeconds")
    immediate = session.get("watchdog") and type(seconds) in (float, int) and 0 <= seconds <= 15
    return bool(session.get("status") == "failed" and session.get("kind") == "game"
                and session.get("engine") == "larp" and session.get("variant") == "nvidia"
                and not any(session.get(k) for k in ("multiplayer", "safe", "compatibility", "gpuRecovery"))
                and session.get("renderer") == ID and (immediate or menu_device_loss(session))
                and failure.get("deviceError") in ("0x887A0005", "0x887A0006", "0x887A0007")
                and core_version and core_version == session.get("coreVersion")
                and state.get("enabled") and state.get("version") and state.get("version") == session.get("xessVersion")
                and state.get("profile") in PROFILES and state.get("profile") == session.get("xessProfile")
                and type(state.get("reduced")) is bool and state.get("reduced") is session.get("xessReduced")
                and state.get("multiplier") in MULTIPLIERS and state.get("multiplier") == graphics.get("LARP_FRAME_GENERATION"))


def map_guard(session, core_version, state):
    """Keep an automatic recovery across launches only for the same local setup."""
    if (not core_version or not state.get("enabled") or not state.get("version")
            or state.get("profile") not in PROFILES or type(state.get("reduced")) is not bool
            or state.get("multiplier") not in MULTIPLIERS):
        return None
    scope = [core_version, state["version"], state["profile"], state["reduced"], state["multiplier"]]
    if menu_device_loss(session) and needs_device_recovery(session, core_version, state):
        memory = session["crashDetail"].get("videoMemory")
        guard = {"scope": scope, "vramMiB": session.get("crashVramMiB")}
        if isinstance(memory, dict):
            guard.update({k: memory.get(k) for k in ("samples", "budgetMiB", "usedMiB", "overBudgetCount")})
        return guard
    guard = session.get("mapGuard")
    if (session.get("mapRecovery") and session.get("gpuRecovery") and not session.get("multiplayer")
            and session.get("kind") == "game" and session.get("engine") == "larp"
            and session.get("variant") == "nvidia" and session.get("coreVersion") == core_version
            and isinstance(guard, dict) and guard.get("scope") == scope):
        return guard


def diagnose(paths, session):
    if (session.get("renderer") != ID or session.get("multiplayer") or session.get("kind") != "game"
            or not session.get("log")):
        return None
    from .library import _ANSI, _PRESENTS
    try:
        log = store.safe_location(paths.local / "logs" / Path(session["log"]).name)
        with log.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - 256 * 1024))
            lines = _ANSI.sub("", stream.read(256 * 1024).decode("utf8", "replace")).splitlines()
    except (ValueError, OSError):
        return None
    issue = None
    enabled = True
    for line in lines:
        # LARP also switches FG off for menus. A late timeout while draining
        # a disabled queue says nothing about the next cycle.
        if "Streamline: DLSS Frame Generation switched" in line and re.search(r"\bcode=0\b", line):
            enabled = "on=false" not in line
            issue = None
        elif "frame generation: off" in line.lower():
            enabled = False
            issue = None
        elif not enabled:
            continue
        elif "Streamline: DLSS Frame Generation is on, but no generated frame was shown" in line:
            issue = "持续未检测到生成帧"
        elif "streamline" in line.lower() and ("Pacer flush has timed out" in line or
                                               "nv.sl.dlss_g.thread.pacer' timed out" in line):
            issue = issue or "帧输出等待超时"
        elif issue:
            rate = _PRESENTS.search(line)
            sample = _STREAMLINE_SAMPLE.search(line)
            if (rate and rate[2] and float(rate[2]) > 0) or (sample and int(sample[2]) > int(sample[1])):
                issue = None
    return issue


def remember_issue(paths, session):
    if (session.get("renderer") != ID or session.get("xessProfile") != "auto"
            or session.get("xessReduced") or not session.get("xessVersion")):
        return
    try:
        problem = diagnose(paths, session)
        if problem and read_json(prefs(paths), {}).get("profile", "auto") == "auto":
            update_json(prefs(paths), {"recoveryVersion": session["xessVersion"], "recoveryReason": problem})
    except (ValueError, OSError):
        # The optional diagnosis must never prevent a launch or cleanup.
        pass


def saved_multiplier(paths, state):
    multiplier = state.get("multiplier") or read_json(paths.settings_json, {}).get("frame_generation")
    return multiplier if multiplier in MULTIPLIERS else "4x"


def item(paths, scope):
    state = read_json(prefs(paths), {})
    enabled = scope == ("larp", "nvidia") and bool(state.get("enabled"))
    available = supported(paths, scope)
    selected = store.active(paths, ID)
    cached = (packages.complete(selected["root"], _selected_files(selected)) if selected else
              packages.complete(_baseline_bundle(paths), FILES))
    installed = cached or (not selected and baseline_ready(paths))
    version = selected["version"] if selected else VERSION
    profile, reduced = _profile(state, version)
    return dict(id=ID, name="XeSS-CUDA 帧生成", version=version,
                profile=profile, reduced=reduced,
                reason=state.get("recoveryReason") if reduced and profile == "auto" else None,
                installed=installed, enabled=enabled, bundled=cached,
                available=available, canToggle=available or enabled,
                multiplier=saved_multiplier(paths, state),
                description="支持 2×、3× 和 4× 帧生成。首次开启时会自动获取缺少的 NVIDIA 图形组件。"
                if available else "需要 NVIDIA RTX、R580 或更新驱动，以及支持外部帧生成的 LARP。")


def install(paths, source=None):
    selected = store.active(paths, ID)
    if selected:
        if source:
            raise ValueError("可在组件更新页导入其他版本的 XeSS-CUDA。")
        files = _selected_files(selected)
        folder = _working(paths, selected)
        missing = []
        for name, spec in files.items():
            dest = store.safe_location(folder / name)
            if packages.matches(dest, spec):
                continue
            if dest.exists():
                raise ValueError("XeSS-CUDA 工作目录已有不同的文件：" + name)
            missing.append(name)
        for name in missing:
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                pending = Path(tmp.name)
            try:
                shutil.copyfile(store.safe_location(selected["root"] / name), pending)
                if not packages.matches(pending, files[name]):
                    raise ValueError("XeSS-CUDA 文件校验失败，请在组件更新页重新安装：" + name)
                os.replace(pending, dest)
            finally:
                pending.unlink(missing_ok=True)
        return
    packages.install(paths, root(paths), (PACKAGE,), source=source, previous=legacy(paths), alternate=LEGACY_ARCHIVE,
                     builtin=_baseline_bundle(paths))


def carry_settings(paths, old, new):
    source = store.safe_location(_working(paths, old) / "dlssg_sm86.ini")
    dest = store.safe_location(_working(paths, new) / "dlssg_sm86.ini")
    if store.ordinary(source) and not dest.exists():
        _commit([(dest, None, source.read_bytes())])


def remove(paths):
    selected = store.active(paths, ID)
    packages.remove(_working(paths, selected), _selected_files(selected) if selected else FILES)
    update_json(prefs(paths), {"enabled": False, "removed": True})


def configure(paths, multiplier, *, profile=None, remember=False):
    if multiplier not in MULTIPLIERS:
        raise ValueError("XeSS-CUDA 支持 2×、3× 和 4×。")
    from .component_sources import key as version_key
    selected = store.active(paths, ID)
    version = selected["version"] if selected else VERSION
    preference = prefs(paths)
    raw = _bytes(preference)
    state = _object(raw, {}, "XeSS-CUDA 设置")
    if profile is not None:
        if profile not in PROFILES:
            raise ValueError("请选择自动、低负载或画质优先。")
        state.update(profile=profile)
        state.pop("recoveryVersion", None)
        state.pop("recoveryReason", None)
    mode, reduced = _profile(state, version)
    release = (version_key(ID, version) or ())[:3]
    # Remove newer options carried over during a rollback.
    xess = {"Mode": None, "FlowResolution": "Middle", "UseHudless": "1"}
    if release >= (0, 4, 3):
        xess["Mode"] = "Performance" if reduced else "Quality"
    if release >= (0, 4, 1):
        xess["UseHudless"] = "Auto"
        if mode == "auto":
            xess["FlowResolution"] = "CoarseAt4K"
    if reduced:
        xess.update(FlowResolution="Coarse", UseHudless="0")
    path = store.safe_location(_working(paths, selected) / "dlssg_sm86.ini")
    old = _bytes(path)
    ini = _Ini(old or b"[General]\r\n[FrameGeneration]\r\n[XeSSFG]\r\n[SuperResolution]\r\n[RayReconstruction]\r\n[Runtime]\r\n")
    for section, fields in (
            ("general", {"Enabled": "1"}), ("framegeneration", {"Engine": "XeSS", "MaxGeneratedFrames": str(int(multiplier[0]) - 1)}),
            ("xessfg", xess), ("superresolution", {"Mode": "Off"}),
            ("rayreconstruction", {"Mode": "Off"}), ("runtime", {"Mode": "Bundled"})):
        for key, value in fields.items():
            ini.set(section, key, value)
    edits = [(path, old, ini.encode())]
    if remember or profile is not None:
        state["multiplier"] = multiplier
        edits.append((preference, raw, _json_bytes(raw, state)))
    _commit(edits)
    return dict(xessProfile=mode, xessReduced=reduced, xessVersion=version)


def environment(paths, state, env):
    if not state["available"] or not state["installed"]:
        raise ValueError("请在游戏扩展中重新安装 XeSS-CUDA，或关闭开关。")
    if not env.get("LARP_STREAMLINE_DIR") or not env.get("LARP_DLSS_PATH"):
        raise ValueError("XeSS-CUDA 需要 DLSS 和 Streamline，请在组件更新中安装。")
    # LARP calls Streamline's DLSS-G interface. The provider selects XeSS in its INI.
    extra = {"LARP_FG_HUDLESS": "0"} if state.get("reduced") else {}
    return dict(**extra, LARP_FG_BACKEND="streamline", LARP_FRAME_GENERATOR="dlss", LARP_UPSCALER="dlss",
                LARP_UPSCALER_SCALE=env.get("LARP_UPSCALER_SCALE") if env.get("LARP_UPSCALER_SCALE") not in (None, "off") else "quality",
                LARP_FRAME_GENERATION=state["multiplier"], LARP_MFG_UNLOCKER="1",
                LARP_MFG_UNLOCKER_DLL=str(root(paths) / "version.dll"),
                LARP_REFLEX="boost" if env.get("LARP_REFLEX") == "boost" else "on")


def check_device():
    try:
        cuda = ctypes.WinDLL(str(Path(os.environ["SystemRoot"]) / "System32/nvcuda.dll"))
        version, count = ctypes.c_int(), ctypes.c_int()
        if (cuda.cuInit(0) or cuda.cuDriverGetVersion(ctypes.byref(version)) or version.value < 13000
                or cuda.cuDeviceGetCount(ctypes.byref(count)) or count.value < 1):
            raise ValueError
    except (OSError, ValueError, AttributeError, KeyError):
        raise ValueError("XeSS-CUDA 需要支持 CUDA 13 的 NVIDIA 显卡驱动（R580 或更新）。") from None
    return "已检测到 CUDA 13 或更新驱动，当前 LARP 支持加载 XeSS-CUDA。"
