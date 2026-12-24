"""Prepare Club's vehicle input adapter for the active keyboard profile."""
import hashlib
from functools import lru_cache
import mmap

from . import component_store as store
from .keycodes import held_vk
from .settings import _bytes, _commit, _json_bytes, _object


HOST = "ViceHook.dll"
PLUGIN = "ClubWorkInput.asi"
HELPER = "ClubWorkKeys.exe"
BUNDLE_FOLDER = "desktop/work-input"
DIGESTS = {
    HOST: "a3baf57ebe495979ee49126096110a0f1bd1db4a056108f329834700ab0981c3",
    PLUGIN: "5fceeef6a31ab4b9bec8cb6bde8c8e379598edaaabdd8c4d0dbfac28b734347a",
    HELPER: "052b4f90bcf9e55e42fb32f4d90a3a5a86309d13d59180c02d4609f9d04dd90c",
}
_RELEASE_PLUGIN = DIGESTS[PLUGIN]
try:
    from ._native_hashes import ADAPTER, KEYS
except ModuleNotFoundError as exc:
    if exc.name != __package__ + "._native_hashes":
        raise
else:
    DIGESTS.update({PLUGIN: ADAPTER, HELPER: KEYS})
_SHIPPED_PLUGINS = {DIGESTS[PLUGIN], _RELEASE_PLUGIN, "16bb46a708bdc8906f8ed4c78a30e4726843edd2ca0924760ebcf69c3a7ecdda",
                    "c819259a34e1db81a2cb13659c67e9d5c91bfa8b110ef2b3ce2919fb7508eff8", "6355ddd37230a10eae9695e9785dd8c6a4598e59ec9097a09e188eb8a45a0b07",
                    "4724502cd705a39544dc89c72dd285fe5c58836f82f4d2c4882f0cc8ff77e2ff"}
_LOG_TARGET = "larp_hle::modules::gameinput::mnk"
_API = {b"scriptRegister", b"scriptUnregister", b"scriptWait", b"nativeExists", b"nativeInit",
        b"nativePush64", b"nativeCall", b"getGameVersion", b"showNotification"}


def bundled(paths):
    return all(store.ordinary(paths.bundle / BUNDLE_FOLDER / name) for name in DIGESTS)


@lru_cache(maxsize=16)
def _supported_larp(exe, size, stamp):
    if not size:
        return False
    with exe.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as image:
        return all(image.find(marker) >= 0 for marker in (b"force on-foot mode toggled (F5)", b"mouse & keyboard config ready"))


def supports_larp(paths, variant):
    if not bundled(paths):
        return False
    package = "larp-amd" if variant == "amd" else "larp"
    active = store.active(paths, package)
    if active:
        root = active["root"]
    elif variant == "amd":
        from .engine_packages import EnginePackages
        root = EnginePackages(paths).root(package)
    else:
        root = store.compatible_larp(paths)
    exe = root / "bin/larp.exe"
    if not store.ordinary(exe):
        return False
    info = exe.stat()
    return _supported_larp(exe, info.st_size, info.st_mtime_ns)


def work_bindings(view):
    from .button_icons import pad_bindings
    pad = pad_bindings(view)
    if view["stickLayout"] == "native":
        # In LARP a mouse-button trigger replaces its hard mouse fallback.
        # A keyboard trigger and the default mouse button both work.
        for axis in ("RT", "LT"):
            default, _, configured = pad[axis].partition(",")
            configured = configured.strip()
            if held_vk(configured) in (1, 2, 4, 5, 6):
                pad[axis] = configured
            elif held_vk(configured) is None:
                pad[axis] = default
    return {name: pad[name] for name in ("MoveUp", "MoveDown", "RT", "LT", "RB")}


def hint(bindings):
    def first(name):
        value = bindings[name].split(",")[0].strip()
        vk = held_vk(value)
        return {1: "鼠标左键", 2: "鼠标右键", 4: "鼠标中键", None: "未绑定"}.get(vk, value)
    return (f"油门 {first('MoveUp')}　刹车 / 倒车 {first('MoveDown')}　"
            f"抬臂 {first('RT')}　降臂 {first('LT')}　绳索 {first('RB')}")


def key_groups(values):
    groups = []
    for value in values:
        codes = (held_vk(key) for key in value.split(","))
        groups.append("".join(f"{vk:02X}" for vk in dict.fromkeys(codes) if vk is not None))
    return "/".join(groups)


def work_groups(bindings):
    return physical_groups(bindings[k] for k in ("MoveUp", "MoveDown", "RT", "LT"))


def physical_groups(values):
    # Low-level keyboard messages distinguish the left/right modifier keys.
    encoded = key_groups(values)
    sides = {"10": "A0A1", "11": "A2A3", "12": "A4A5"}
    return "/".join("".join(sides.get(group[i:i + 2], group[i:i + 2]) for i in range(0, len(group), 2))
                    for group in encoded.split("/"))


def suppress_larp_mouse_lift(view):
    """LARP restores its hard left trigger button when flight_fire is cleared."""
    if view.get("stickLayout") != "native":
        return False
    claimed = {held_vk(t) for scene in view["scenes"] if scene["id"] == "flight"
               for row in scene["bindings"] for t in row["value"].split(",")}
    return 1 not in claimed and any(held_vk(t) == 1 for t in work_bindings(view)["RT"].split(","))


def fishing_keys(view):
    """Pass the same effective stick bindings used for the in-game keyboard prompts."""
    from .button_icons import pad_bindings
    pad = pad_bindings(view)
    return key_groups(pad[stick + direction] for stick in ("Move", "Look") for direction in ("Up", "Down", "Left", "Right"))


def scene_views(view):
    classic = view["stickLayout"] == "native"
    common = {s["id"]: {r["key"]: r for r in s["bindings"]} for s in view["scenes"]}
    movement = "global" if classic else "on_foot"
    actions = [("油门","move_up","MoveUp"), ("刹车 / 倒车","move_down","MoveDown"),
               ("控制绳索","cover","RB"), ("抬起支臂","shoot_key","RT"), ("放下支臂","aim_key","LT")]
    directions = [("右摇杆向上","LookUp"), ("右摇杆向下","LookDown"), ("右摇杆向左","LookLeft"), ("右摇杆向右","LookRight")]
    def row(scene, key, label):
        binding = common.get(scene, {}).get(key)
        return dict(binding, bindingScene=scene, label=label, shortLabel=label) if binding else None
    work = [row(movement, native if classic else enhanced, label) for label, native, enhanced in actions]
    if classic:
        effective = work_bindings(view)
        for binding, (_, _, axis) in zip(work, actions):
            if binding and axis in ("RT", "LT"):
                binding["value"] = effective[axis]
    fishing = [row("global", "left_stick_drag", "按住拖动左摇杆"), row("global", "right_stick_drag", "按住拖动右摇杆")]
    if classic:
        fishing.append(row("global", "right_stick_mouse", "按住用鼠标转动右摇杆"))
    else:
        directional = [row(movement, key, label) for label, key in directions]
        fishing.extend(directional)
        work.extend(directional)
    for direction, label in (("Up", "上"), ("Down", "下"), ("Left", "左"), ("Right", "右")):
        key = "move_" + direction.lower() if classic else "Move" + direction
        fishing.append(row(movement, key, "鱼竿向" + label))
    for scene, title, bindings in (("work","工程车",work), ("fishing","钓鱼",fishing)):
        view["scenes"].append({"id": scene, "label": title, "bindings": [r for r in bindings if r]})


def log_filter(base, engine="vodka"):
    target = _LOG_TARGET if engine == "vodka" else "larp_hle::modules::gameinput::mouse"
    directives = [s for s in base.split(",") if s.partition("=")[0].strip() != target]
    original = next((s.partition("=")[2].strip() for s in reversed(base.split(","))
                     if s.partition("=")[0].strip() == target), "")
    levels = original or base.strip()
    directives.append(target + "=" + (levels if levels in ("trace", "debug") else "info"))
    return ",".join(directives)


def _compatible_host(path):
    import ctypes
    from ctypes import wintypes
    # DONT_RESOLVE_DLL_REFERENCES maps the export table without executing the
    # plugin or loading its dependencies. All game launches target Windows x64.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LoadLibraryExW.argtypes = (wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD)
    kernel.LoadLibraryExW.restype = wintypes.HMODULE
    kernel.GetProcAddress.argtypes = (wintypes.HMODULE, ctypes.c_char_p)
    kernel.GetProcAddress.restype = ctypes.c_void_p
    kernel.FreeLibrary.argtypes = (wintypes.HMODULE,)
    module = kernel.LoadLibraryExW(str(path), None, 1)
    if not module:
        return False
    try:
        return all(kernel.GetProcAddress(module, name) for name in _API)
    finally:
        kernel.FreeLibrary(module)


def host_edits(paths, target):
    """Share the existing script host across LARP extensions."""
    host = store.safe_location(target / HOST)
    if not host.exists():
        source = store.safe_location(paths.bundle / BUNDLE_FOLDER / HOST)
        if not store.ordinary(source) or store.hash_file(source) != DIGESTS[HOST]:
            raise ValueError("缺少扩展所需的 ViceHook，请重新打开完整的 Club。")
        return [(host, None, source.read_bytes())]
    if not store.ordinary(host) or (store.hash_file(host) != DIGESTS[HOST] and not _compatible_host(host)):
        raise ValueError("当前 ViceHook 与扩展不兼容，请检查已有版本。")
    return []


def prepare(paths, engine="vodka", variant=None, rr_home=None):
    home = rr_home if rr_home is not None else paths.player_for_engine(engine, variant)
    folders = [home / "mods", home / "bin/mods"]
    if engine == "larp" and rr_home is None:
        folders.append(paths.runtime_profile / "larp/mods")
    # VODKA skips duplicate DLL names. ViceHook loads ASIs from its own
    # directory, including when a player already has a newer SDK there.
    hosts = [store.safe_location(folder / HOST) for folder in folders]
    target = next((file.parent for file in hosts if store.ordinary(file)), folders[0])
    profile = "larp-rr" if rr_home is not None else "vodka" if engine == "vodka" else "larp-" + variant
    record = store.safe_location(paths.kernel / profile / "work-input.json")
    raw = _bytes(record)
    previous = _object(raw, {}, "工程车键鼠组件记录")
    owned = {}
    edits = []
    for name, digest in DIGESTS.items():
        if name == HELPER:
            if store.hash_file(paths.bundle / BUNDLE_FOLDER / name) != digest:
                raise ValueError("启动器作业车键鼠组件校验失败，请重新打开完整的 Club 单文件版本。")
            continue
        dest = store.safe_location(target / name)
        old = _bytes(dest)
        if old is not None:
            installed = hashlib.sha256(old).hexdigest()
            if installed == digest:
                owned[name] = digest
                continue
            if installed != previous.get(name) and not (name == PLUGIN and installed in _SHIPPED_PLUGINS):
                if name == HOST:
                    if _compatible_host(dest):
                        continue
                    raise ValueError("现有 ViceHook 缺少工程车键鼠所需接口，请升级该文件：" + str(dest))
                raise ValueError("已有其他版本的 Club 键鼠适配器，请先检查文件：" + str(dest))
        source = store.safe_location(paths.bundle / BUNDLE_FOLDER / name)
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("启动器键鼠组件校验失败，请重新打开完整的 Club 单文件版本。")
        edits.append((dest, old, data))
        owned[name] = digest
    if owned != previous:
        edits.append((record, raw, _json_bytes(raw, owned)))
    _commit(edits)
    for folder in folders:
        if folder != target:
            stale = store.safe_location(folder / PLUGIN)
            if store.ordinary(stale) and store.hash_file(stale) in _SHIPPED_PLUGINS | {previous.get(PLUGIN)}:
                stale.unlink()
