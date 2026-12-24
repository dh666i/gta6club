"""Manage Mandy Love in the active player’s second native mod directory."""
from . import mod_scope
from . import component_store as store, optional_assets
from .character_pack import CONFLICT_FILES
from .paths import atomic_bytes, read_json
from .settings import _Ini, _bytes, _commit

ID = "mandy-love"
NAME = "Mandy Love · 露西亚 → 曼迪"
SCOPE = ("larp", "nvidia")
DLL = ID + ".dll"
INI = "protagonist-swap.ini"
BUNDLE = "runtime/Extensions/" + ID
PREVIOUS_DLL = {'bytes': 418304, 'sha256': 'ed0164c52fc10518962826d80373efece5bb34ef9209c1fbce1aa1353aae3d1b'}
FILES = {
    DLL: {"bytes": 441344, "sha256": "ed24a01af5e1a43d14161ec2141cf4734a1bf652f364a4f6724f87a2b89c784a"},
    INI: {"bytes": 96, "sha256": "548caf7b07be9dd0d2110c6713b28e8a04a9939d002ec6f40711819926b354d5"},
}
DEFAULT = b'mod = on\r\nlucia = mandy\r\njason = jason\r\nwardrobe = off\r\nlucia_clothes = off\r\nswap_places = off\r\n'
OLD_DEFAULT_INI = {"bytes": 55, "sha256": "cace7bb1ac82e93ce38d57f2bebccee278733a123ca257a4a87f6e5ae0ee297c"}
SOURCE = "3b31182cf34d6c415b7f6a8508f2f4b6ea060822807a65451fe1dc831ebe4275"
OLD_DLL = "protagonist-swap.dll"
OLD_FILE = {"bytes": 1471999, "sha256": "b85c61778989c48779db5c99215c8fdee91a7eac61351ad6bfc2424b6d3d05c8"}
RESERVED = {DLL, OLD_DLL, "mandy-love.asi"}


def old_menu(paths):
    return paths.player_for_engine(*SCOPE) / "mods" / OLD_DLL


def retire_menu(paths):
    # Keep the previous menu's settings in mods/. The replacement reads
    # the same INI filename, so it lives in bin/mods/ with its own defaults.
    old = store.safe_location(old_menu(paths))
    if store.matches(old, OLD_FILE):
        if not preference(paths,legacy=True).exists():
            previous = read_json(paths.local / "mod-library/protagonist-swap.json", {})
            save_preference(paths, previous.get("enabled", True) is True,legacy=True)
        old.unlink()


def preference(paths, *, legacy=False):
    path=paths.local / "mod-library" / (ID + ".json")
    return store.safe_location(path) if legacy else mod_scope.record(paths,path)


def save_preference(paths, enabled, *, legacy=False):
    atomic_bytes(preference(paths,legacy=legacy), store.canonical({"enabled": enabled}))


def _folder(paths):
    return mod_scope.home(paths) / "bin/mods"


def _owned(path):
    return store.matches(path, FILES[DLL]) or store.matches(path, PREVIOUS_DLL)


def enabled(paths):
    pref = read_json(preference(paths), {})
    if "enabled" in pref:
        return pref["enabled"] is True
    return _owned(store.safe_location(_folder(paths) / DLL))


def _used_mandy(paths):
    ini = store.safe_location(_folder(paths) / INI)
    if not store.ordinary(ini):
        return False
    flags = _Ini(_bytes(ini)).values()
    return flags.get(("", "lucia_was_swapped"), "").lower() in ("yes", "on", "1")


def recovering(paths):
    pref = read_json(preference(paths), {})
    if pref.get("enabled") is not False:
        return False
    # Older Club versions deleted the DLL immediately, even if an outfit from
    # a Mandy save still required the mod's documented restore pass.
    if "restore" in pref:
        return pref["restore"] is True
    return _used_mandy(paths)


def loading(paths):
    return enabled(paths) or recovering(paths)


def _ready(paths):
    folder = optional_assets.folder(paths, ID)
    return all(store.matches(store.safe_location(folder / name), spec) for name, spec in FILES.items())


def _conflict(paths):
    main = _folder(paths)
    folders=(main,mod_scope.home(paths)/"mods")
    if paths.selected_engine=="larp":folders+=(paths.player / "profile/larp/mods",)
    for folder in folders:
        # Empty profiles have none of these directories. Validate each parent once.
        if not store.safe_location(folder).is_dir():
            continue
        for name in (*CONFLICT_FILES, *RESERVED):
            path = folder / name
            if path.parent != folder:
                store.safe_location(path.parent)
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            store.safe_location(path)
            if path.exists() and (path != main / DLL or not _owned(path)):
                return "请先移走冲突插件：" + str(path)
    return ""


def item(paths, scope):
    available = scope in mod_scope.SUPPORTED
    ready = _ready(paths)
    selected = available and enabled(paths)
    restore = available and recovering(paths)
    issue = _conflict(paths) if available else ""
    description = "露西亚使用曼迪的外观和原配服装，保留露西亚原声。"
    if not available:
        description = "适用于 VODKA 或 NVIDIA 版 LARP。"
    elif issue:
        description = issue
    elif restore:
        description = "已关闭替换，暂时保留原貌修复。进游戏存读档后再结束修复。"
    old = paths.local / "components/pinned/57a6781b260a37c9157d1bb710553beecd0350583367237f50e5f16d87cc81b8"
    upgrade = available and not ready and (selected or restore or store.matches(store.safe_location(old / DLL), PREVIOUS_DLL))
    return dict(id=ID, name=NAME, version="93e38b7" if upgrade else "7b5c5c3",
                update=upgrade, latest="7b5c5c3", bundled=ready and optional_assets.folder(paths, ID) == paths.bundle / BUNDLE,
                restoring=restore, canRestore=available and not selected and not issue and (ready or restore),
                installed=ready, available=available, downloadBytes=optional_assets.archives()[ID][1].size,
                enabled=selected, canToggle=available and (selected or ready and not issue),
                description=description, guide="仅替换露西亚，杰森和剧情中的曼迪保持原样。同场时可能出现两位曼迪。避免同时开启 Menyoo 的外观模式。")


def _apply(paths, wanted, restore=False):
    folder = _folder(paths)
    dll = store.safe_location(folder / DLL)
    edits = []
    if not wanted and not restore:
        if _owned(dll):
            edits.append((dll, dll.read_bytes(), None))
        _commit(edits)
        return
    issue = _conflict(paths)
    if issue:
        raise ValueError(issue)
    ini = store.safe_location(folder / INI)
    if ini.exists() and not store.ordinary(ini):
        raise ValueError("角色配置的位置已被占用：" + str(ini))
    old = _bytes(ini)
    if restore:
        # The author repairs incomplete outfits on load only with the plugin
        # present, mod=off and the original protagonist marked as swapped.
        config = _Ini(old or DEFAULT)
        if config.encoding != "utf-8":
            raise ValueError("请将角色配置转存为 UTF-8 后再修复。")
        config.set("", "mod", "off")
        config.set("", "lucia_was_swapped", "yes")
        if old and not store.matches(ini, FILES[INI]):
            backup = store.safe_location(folder / (INI + ".pre-restore"))
            if not backup.exists():
                edits.append((backup, None, old))
        edits.append((ini, old, config.encode()))
    elif old is None or store.matches(ini, OLD_DEFAULT_INI):
        edits.append((ini, old, DEFAULT))
    elif _Ini(old).values().get(("", "mod"), "").lower() in ("off", "0"):
        config = _Ini(old)
        config.set("", "mod", "on")
        edits.append((ini, old, config.encode()))
    elif old.startswith(b"; The Protagonist Swap mod, Mandy-only build") and b"lucia_was_swapped =" in old:
        # Mandy Love expands the supplied INI on first use. Keep its bookkeeping.
        values = dict(line.split(b" = ", 1) for line in old.splitlines() if not line.startswith(b";") and b" = " in line)
        if all(values.get(k) == v for k,v in ((b"mod", b"on"), (b"lucia", b"mandy"), (b"lucia_look", b"0"),
                                               (b"wardrobe", b"on"), (b"lucia_clothes", b"on"), (b"swap_places", b"on"))):
            from re import sub
            updated = sub(rb"(?m)^(wardrobe|lucia_clothes|swap_places) = on(?=\r?$)", rb"\1 = off", old)
            backup = store.safe_location(folder / (INI + ".pre-064"))
            if not backup.exists():
                edits.append((backup, None, old))
                edits.append((ini, old, updated))
    if not dll.exists() or (store.matches(dll, PREVIOUS_DLL) and _ready(paths)):
        source = optional_assets.folder(paths, ID, install=True)
        if not store.matches(store.safe_location(source / DLL), FILES[DLL]):
            raise ValueError("角色扩展文件校验失败，请重新下载。")
        edits.append((dll, _bytes(dll), (source / DLL).read_bytes()))
    _commit(edits)


def prepare(paths):
    # The runtime owns the operation lock. A stored preference is also the recovery intent.
    if paths.selected_engine=="larp":retire_menu(paths)
    if preference(paths).is_file() or enabled(paths):
        _apply(paths, enabled(paths), recovering(paths))


def set_enabled(paths, wanted, *, restore=None):
    if type(wanted) is not bool:
        raise ValueError("请选择开启或关闭角色替换。")
    from .component_updates import recover_component_switch
    from .runtime import _operation, game_running
    with _operation(paths.local):
        if mod_scope.current(paths) not in mod_scope.SUPPORTED:
            raise ValueError("请先切换到 VODKA 或 NVIDIA 版 LARP。")
        if game_running():
            raise ValueError("请先退出游戏。")
        recover_component_switch(paths, store.choices(paths))
        pref = preference(paths)
        previous = _bytes(pref)
        if restore is not None and (type(restore) is not bool or wanted or enabled(paths)):
            raise ValueError("请先关闭角色替换。")
        if restore is False and not recovering(paths):
            raise ValueError("当前没有待完成的原貌修复。")
        if restore is None:
            restore = not wanted and (recovering(paths) or enabled(paths) and _used_mandy(paths))
        if wanted and _conflict(paths):
            raise ValueError(item(paths, mod_scope.current(paths))["description"])
        atomic_bytes(pref, store.canonical({"enabled": wanted, "restore": restore}))
        try:
            _apply(paths, wanted, restore)
        except (OSError, ValueError):
            _commit([(pref, _bytes(pref), previous)])
            raise
