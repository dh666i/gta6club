"""Pinned optional downloads. The manager is a desktop app, Undead is story-only."""
import hashlib
from pathlib import Path
import subprocess

from . import mod_scope
from . import undead_files, addon_files, component_store as store, dlss5, radio_tools, visual_packages as packages, work_input
from .paths import read_json
from .settings import _bytes, _commit, _Ini

SCOPE = ("larp", "nvidia")
SWAPPER, UNDEAD = "dlss5-swapper", "leonida-undead"
VERSIONS = {SWAPPER: "v2.2.9-zh", UNDEAD: "v1.5.0-zh-r1"}
NAMES = {SWAPPER: "DLSS5 Swapper 简体中文版", UNDEAD: "Leonida Undead · 丧尸生存"}
PACKAGES = {
    SWAPPER: packages.Package(
        "DLSS5-Swapper-2.2.9-Chinese-portable.zip",
        310455042, "da5f175e6871516a598311f89f20a45e0f2c4e04290612a643782211b24ba5b0", addon_files.SWAPPER),
    UNDEAD: packages.Package(
        "LeonidaUndead-v1.5.0-zh-r1.zip", 53730742,
        "f60790833d9970d9aa72f1862853c922a14ba6db9c1743b32dc3e8dad4dbd7b1", undead_files.FILES),
}
APP = "DLSS 5 Swapper.exe"
ASI = "ZombieMode.asi"
INI = "ZombieMode.ini"
HOST = work_input.HOST
HOST_HASH = undead_files.FILES["mods/" + HOST][1]


_COOP={}


def set_coop(paths,address):
    if address:_COOP[str(paths.local)]=address
    else:_COOP.pop(str(paths.local),None)


def coop_env(paths,env,story):
    env.pop("GTA6CLUB_COOP",None)
    if story and enabled(paths) and str(paths.local) in _COOP:
        env["GTA6CLUB_COOP"]=_COOP[str(paths.local)]


def root(paths, ident):
    return store.safe_location(paths.local / "components" / ident / VERSIONS[ident])


def receipt(paths):
    return mod_scope.record(paths, paths.kernel / "leonida-undead.json")


def enabled(paths):
    return read_json(receipt(paths), {}).get("enabled") is True


def identify(path):
    return next((k for k, pkg in PACKAGES.items() if packages.matches(path, (pkg.size, pkg.sha256))), None)


def install(paths, ident, scope, *, source=None, report=None):
    if scope not in mod_scope.SUPPORTED or (ident==SWAPPER and scope[1]!="nvidia"):
        raise ValueError("此扩展尚未适配当前内核。")
    if source and identify(Path(source)) != ident:
        raise ValueError("请选择 " + NAMES[ident] + " " + VERSIONS[ident] + " 的安装包。")
    packages.install(paths, root(paths, ident), (PACKAGES[ident],), source=source, report=report)


def legacy_active(paths):
    state = read_json(dlss5.prefs(paths), {})
    return bool(state.get("enabled") or state.get("deployed"))


def item(paths, ident):
    base = root(paths, ident)
    pkg = PACKAGES[ident]
    # Full inventory is checked on use, not on every page refresh.
    required = (APP, "resources/app.asar") if ident == SWAPPER else ("mods/" + ASI, "mods/" + HOST, "mods/" + INI)
    ready = all(packages.matches(base / n, pkg.files[n]) for n in required)
    active = ident == UNDEAD and enabled(paths)
    previous = "v2.2.7-zh" if ident == SWAPPER else "v1.4.0-zh-r1"
    marker, expected = (("resources/app.asar", (2883968, "63d6959e64f10c1d9ca5028e8e88b0ec1adf73df4f10273c12b903bcd2100213"))
                        if ident == SWAPPER else ("mods/"+ASI, undead_files.PREVIOUS["mods/"+ASI]))
    upgrade = not ready and (active or packages.matches(base.parent / previous / marker, expected))
    info = dict(id=ident, name=NAMES[ident], version=previous if upgrade else VERSIONS[ident],
                update=upgrade, latest=VERSIONS[ident], pinnedDownload=True, installed=ready,
                enabled=active, available=True, canToggle=ident == UNDEAD, downloadBytes=pkg.size)
    if ident == SWAPPER:
        info.update(legacyActive=paths.selected_engine=="larp" and legacy_active(paths),
                    description="用独立中文工具管理 DLSS 5。首次打开会添加 "+paths.selected_engine.upper()+" 目录。")
    else:
        from .extension_keys import undead_key
        key = undead_key(paths) if active else None
        info.update(hotkey=key, description=(f"按 {key} 打开生存菜单。" if key else "在单机中抵御丧尸，挑战生存波次。")
                    + "支持四人合作。普通联机时自动暂停。")
    return info


def open_swapper(paths, scope, *, replace=False):
    from .runtime import game_running
    if scope not in (SCOPE, ("vodka","nvidia")) or scope!=mod_scope.current(paths) or game_running():
        raise ValueError("请先退出游戏并选择支持 DLSS 的内核。")
    folder = root(paths, SWAPPER)
    if not packages.complete(folder, addon_files.SWAPPER):
        raise ValueError("Swapper 文件不完整，请重新下载。")
    legacy=scope==SCOPE and legacy_active(paths)
    if legacy and replace is not True:
        raise ValueError("请确认停用旧版 DLSS 5 再打开 Swapper。")
    user = store.safe_location(folder.parent / ("user-vodka" if scope[0]=="vodka" else "user"))
    library = store.safe_location(user / "library.json")
    target = store.safe_location(mod_scope.home(paths) / "bin")
    if not library.exists():
        data = dict(folders=[], excludedRoots=[], manual=[str(target)], posters={}, hidden=[], scans={}, lang="zh")
        _commit([(library, None, store.canonical(data))])
    if legacy:
        dlss5.deploy(paths, target, False, preference=False)
    subprocess.Popen([str(folder / APP), "--user-data-dir=" + str(user)], cwd=folder)
    return True


def _digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _payload(paths, name):
    data = store.safe_location(root(paths, UNDEAD) / name).read_bytes()
    if _digest(data) != undead_files.FILES[name][1]:
        raise ValueError("丧尸生存文件不完整，请重新下载。")
    return data


def configure(paths, active, *, story=True):
    """Change only Club-owned payloads. A parked mod keeps its settings and resources."""
    if type(active) is not bool:
        raise ValueError("请指定丧尸模式开关。")
    record = receipt(paths)
    raw = _bytes(record)
    state = read_json(record, {})
    deployed = bool(state.get("deployed"))
    wanted = active and story
    if not wanted and not deployed:
        if bool(state.get("enabled")) != active:
            _commit([(record, raw, store.canonical(dict(state, enabled=active)))])
        return
    folder = radio_tools._target(paths)
    folders = radio_tools._folders(paths)
    if deployed and state.get("folder") != folders.index(folder):
        folder = next((p for i, p in enumerate(folders) if i == state.get("folder")), None)
        if folder is None or wanted:
            raise ValueError("ViceHook 位置已变化，请先关闭丧尸生存后重新开启。")
    host, plugin = (store.safe_location(folder / n) for n in (HOST, ASI))
    old_host, old_plugin = _bytes(host), _bytes(plugin)
    previous=(undead_files.PREVIOUS, addon_files.UNDEAD)
    prior=next((table for table in previous if _digest(old_plugin)==table["mods/"+ASI][1]), None)
    legacy=deployed and prior is not None
    legacy_host=prior["mods/"+HOST][1] if legacy else None
    if legacy and wanted and not packages.complete(root(paths,UNDEAD),undead_files.FILES):
        return  # Preserve the working installation until the new pack is prepared.
    if old_plugin is not None and not legacy and (not deployed or _digest(old_plugin) != undead_files.FILES["mods/" + ASI][1]):
        raise ValueError("发现其他版本的 ZombieMode.asi，已保留原文件，请先移出后再试。")
    edits = []
    if wanted:
        if any(store.safe_location(other / ASI).exists() for other in folders if other != folder):
            raise ValueError("另一模组目录已安装 ZombieMode，请先移出重复版本。")
        digest = _digest(old_host)
        if digest not in (None, HOST_HASH, work_input.DIGESTS[HOST]) and not (legacy and digest==legacy_host):
            raise ValueError("已有第三方 ViceHook，未覆盖。请移出后再开启丧尸生存。")
        if not deployed:
            state["original"] = digest
        if digest != HOST_HASH:
            edits.append((host, old_host, _payload(paths, "mods/" + HOST)))
        for name, spec in undead_files.FILES.items():
            if not name.startswith("mods/ZombieMode/"):
                continue
            path = store.safe_location(folder / name[5:])
            if path.exists():
                if packages.matches(path, spec):
                    continue
                if any(name in table and packages.matches(path, table[name]) for table in previous):
                    edits.append((path,_bytes(path),_payload(paths,name)))
                    continue
                if name.endswith("/zones.txt"):
                    continue
                raise ValueError("丧尸生存资源已被修改，未覆盖：" + path.name)
            edits.append((path, None, _payload(paths, name)))
        config = store.safe_location(folder / INI)
        if not config.exists():
            ini = _Ini(_payload(paths, "mods/" + INI))
            ini.set("game", "real_models", "0")
            edits.append((config, None, ini.encode()))
        if old_plugin is None or legacy:
            edits.append((plugin, old_plugin, _payload(paths, "mods/" + ASI)))
        state["folder"] = folders.index(folder)
    else:
        edits.append((plugin, old_plugin, None))
        if (_digest(old_host) == HOST_HASH or legacy and _digest(old_host)==legacy_host) and state.get("original") != HOST_HASH:
            restore = None
            if state.get("original") or any(p.name.casefold() != ASI.casefold() for p in folder.glob("*.asi")):
                restore = store.safe_location(paths.bundle / work_input.BUNDLE_FOLDER / HOST).read_bytes()
                if _digest(restore) != work_input.DIGESTS[HOST]:
                    raise ValueError("Club 自带的 ViceHook 校验失败，未改动现有文件。")
            edits.append((host, old_host, restore))
    state.update(enabled=active, deployed=wanted)
    edits.append((record, raw, store.canonical(state)))
    _commit(edits)
