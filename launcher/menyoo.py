"""Install the DX12 trainer in the active player directory."""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from . import mod_scope
from . import component_store as store, visual_packages
from .keycodes import held_vk
from .online_updates import sole_cnb
from .paths import read_json
from .settings import _Ini, _bytes, _commit


ID = "menyoo"
NAME = "Menyoo · 游戏内修改菜单"
LATEST = "v4.3.2"
DLL = "MenyooDX12.dll"
SCOPE = ("larp", "nvidia")
REPO = "https://github.com/joeplenty/menyoo-dx12/releases/download/"
ARCHIVES = {
    LATEST: (92781884, "620e80f544ad0fcfaa282d35f8e83b953d7e61d698a405ad602a62ecbeba3722"),
    "v4.1.4": (84658343, "545e20fbac63e3c0222a1db46da85b1229e5190299649c39d3969e7fa1ea4dcf"),
    "v4.0.0": (85708757, "2c3596bf05a28f4e34869c36f3ec963685bb05d7e1b4a86749cf28f6472b9a79"),
    "v3.7.2": (85252156, "0e1c502e5b933beddeeab082fb8b77c426865df096ac80f6a2369d52ee219aa5"),
}
TRAINER = {
    LATEST: "cd62b47c3f780329649fc045089af793b22b687ebe02bd535e86f60348b6cc45",
    "v4.1.4": "00029cede4eda4b716af39073936bf6cb24f68d7a1695a4f44ec6a1bd801a413",
    "v4.0.0": "0c8407d88020c81b6837a8f13777eccb4d8653c401c48d328cac3ed0e13c646f",
    "v3.7.2": "14a96aa05072dc3b4f631b3ae88c211ca0bea67c7d1ddc474a6e8d6983898df6",
}
PROXIES = {*TRAINER.values(), "13706f0597dbbbd827d9123cc4d0f064dc5e7ba08900173549a7b69bb87d8a97",
           "1beb9545d293f8eb7d9524bd62a12510b51d0ba66e9a4eb60ce98822ea8205bd",
           "439e5dc0658ee0bd481b721d13272cd1461e392065496a759e70d4232a3f27a6",
           "e5fc47c27d7cf437fbcad595ba2f541d039d798a6ccdfa517ba2aee3482178b8",
           "986ee41889c1b54bbc63c7e5f7758d4448f364538e34d3b1957487d455be710f",
           "8079c6603abc010c898db02c02a2909c7d56e2a0701b21789ff55fe26d71afa5"}


def open_release():
    os.startfile(REPO + LATEST + f"/Menyoo-DX12-{LATEST}-Windows-x64.zip")
    return True


def receipt(paths):
    return mod_scope.record(paths, paths.kernel / "menyoo.json")


def _mods(paths):
    return store.safe_location(mod_scope.home(paths) / "mods")


def _cache(paths, version):
    return store.safe_location(paths.local / "components" / ID / version / f"Menyoo-DX12-{version}-Windows-x64.zip")


def _archive(paths, version, source=None, *, report=None):
    target = _cache(paths, version)
    spec = ARCHIVES[version]
    if visual_packages.matches(target, spec):
        return target
    origin = os.environ.get("GTA6CLUB_ENTRY_EXE")
    adjacent = (Path(origin).parent if origin else paths.bundle) / target.name
    if not source and visual_packages.matches(adjacent.parent/"components"/target.name,spec):
        source=adjacent.parent/"components"/target.name
    if not source and visual_packages.matches(adjacent, spec):
        source = adjacent
    target.parent.mkdir(parents=True, exist_ok=True)
    if not source:
        package = visual_packages.Package(REPO + version + "/" + target.name, *spec, {}, 872550492 if version == "v4.1.4" else 0)
        part = visual_packages.fetch_archive(paths, package, target.parent, author_only=not sole_cnb(paths.bundle), **({"report":report} if report else {}))
        if report:
            report("verifying", spec[0], spec[0], target.name)
        os.replace(part, target)
    else:
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            staged = Path(tmp) / target.name
            shutil.copyfile(source, staged)
            if not visual_packages.matches(staged, spec):
                raise ValueError("Menyoo 原版 ZIP 校验失败。")
            os.replace(staged, target)
    return target


def _hotkey(raw):
    choice = _Ini(raw).values().get(("settings", "open_key"), "Insert")
    try:
        vk = int(choice, 0)
    except ValueError:
        return "Insert" if choice.upper() in ("INS", "INSERT") else choice.upper()
    from .extension_keys import label
    return label(vk)


def _default_key(paths):
    from .worldsmith_language import _occupied_controls
    assigned = _occupied_controls(paths, *mod_scope.current(paths))
    config = store.safe_location(paths.kernel / "larp-nvidia/controls.ini")
    for value in _Ini(_bytes(config)).values().values() if paths.selected_engine == "larp" else ():
        assigned.update(held_vk(k.strip().partition(":")[0]) for k in value.split(","))
    from .extension_keys import _MENU_KEYS
    for key in (45, 35, 33, 34, *_MENU_KEYS):
        if key not in assigned:
            return str(key)
    raise ValueError("没有空闲的菜单键，请在键鼠映射里留一个键给 Menyoo。")


def item(paths):
    state = read_json(receipt(paths), {})
    version = state.get("version") or LATEST
    if version not in ARCHIVES:
        raise ValueError("Menyoo 的版本记录无效。")
    installed = visual_packages.matches(_cache(paths, version), ARCHIVES[version])
    local_only = bool(sole_cnb(paths.bundle)) and version != LATEST
    latest_ready = False
    if sole_cnb(paths.bundle):
        entry = os.environ.get("GTA6CLUB_ENTRY_EXE")
        folder = Path(entry).parent if entry else paths.bundle
        if visual_packages.matches(folder/"components"/_cache(paths,version).name,ARCHIVES[version]):
            installed=True
        installed = installed or visual_packages.matches(folder / _cache(paths, version).name, ARCHIVES[version])
        if version != LATEST:
            latest = _cache(paths, LATEST)
            latest_ready = (visual_packages.matches(folder/"components"/latest.name, ARCHIVES[LATEST]) or visual_packages.matches(latest, ARCHIVES[LATEST])
                            or visual_packages.matches(folder / latest.name, ARCHIVES[LATEST]))
    enabled = bool(state.get("enabled"))
    ini = store.safe_location(_mods(paths) / "menyooStuff/menyooConfig.ini")
    key = _hotkey(_bytes(ini)) if enabled else None
    return dict(id=ID, name=NAME, version=version, installed=installed,
                enabled=enabled, available=True, canToggle=True, update=version != LATEST,
                latest=LATEST, getOriginal=local_only and not latest_ready,
                localOnly=False, downloadBytes=ARCHIVES[LATEST][0],
                hotkey=key, description=(key + " 打开单机菜单，可生成载具和布置场景。" if key else
                ("生成载具、调整角色和布置场景。原包已就绪，可离线开启。" if installed else
                 f"可升级至 {LATEST}，保留原有按键设置。" if local_only else
                 "生成载具、调整角色和布置场景。")))


def _check_layout(paths, state, target):
    mods = target.parent
    home = mods.parent
    folders = (mods, home / "bin/mods", home, home / "bin")
    if paths.selected_engine == "larp":
        folders += (paths.runtime_profile / "larp/mods",)
    for folder in folders:
        for name in ("menyoo.dll", DLL, "dxgi.dll", "button-icons-chain.dll"):
            file = store.safe_location(folder / name)
            if not file.exists():
                continue
            if file == target and state.get("enabled") and store.ordinary(file) and store.hash_file(file) == TRAINER.get(state.get("version")):
                continue
            if name in ("menyoo.dll", DLL) or store.ordinary(file) and store.hash_file(file) in PROXIES:
                raise ValueError("发现另一份 Menyoo，请先从原安装位置移出修改器：" + str(file))
        if folder != mods and (folder / "menyooStuff/menyooConfig.ini").exists():
            raise ValueError("已有手动安装的 Menyoo 配置，请先整理原安装目录：" + str(folder))


def _install(paths, archive, version, state, target, old_record, *, activate=True):
    from .component_payloads import safe_members
    prefix = f"Menyoo-DX12-{version}-Windows-x64/"
    root = target.parent / "menyooStuff"
    owned = {}
    edits = []
    with ZipFile(archive) as z:
        members = dict(safe_members(z, count=1250, limit=160 << 20))
        core = z.read(members[prefix + "bins/trainer/dxgi.dll"])
        if hashlib.sha256(core).hexdigest() != TRAINER[version]:
            raise ValueError("Menyoo 单机组件校验失败。")
        for name, info in members.items():
            if not name.startswith(prefix + "menyooStuff/"):
                continue
            rel = name[len(prefix + "menyooStuff/"):]
            file = store.safe_location(root / rel)
            old = _bytes(file)
            if rel == "menyooConfig.ini":
                ini = _Ini(old if old is not None else z.read(info))
                if old is None or ("settings", "open_key") not in ini.values():
                    ini.set("settings", "open_key", _default_key(paths))
                if ("ui", "language") not in ini.values():
                    ini.set("ui", "language", "zh-CN")
                edits.append((file, old, ini.encode()))
                continue
            data = z.read(info)
            digest = hashlib.sha256(data).hexdigest()
            if old is None or old == data or hashlib.sha256(old).hexdigest() == state.get("resources", {}).get(rel):
                owned[rel] = digest
                if old != data:
                    edits.append((file, old, data))
        notice = store.safe_location(root / "Menyoo-LICENSE.txt")
        if not notice.exists():
            edits.append((notice, None, z.read(members[prefix + "LICENSE"])))
    before = _bytes(target)
    if before is not None and (not state.get("enabled") or hashlib.sha256(before).hexdigest() != TRAINER.get(state.get("version"))):
        raise ValueError("Menyoo 文件在准备期间发生变化，请检查原文件。")
    if activate:
        edits.append((target, before, core))
    edits.append((receipt(paths), old_record, store.canonical(dict(enabled=activate, version=version, resources=owned))))
    _commit(edits)


def update_installed(paths):
    """Upgrade a disabled installation without enabling the menu."""
    old = _bytes(receipt(paths))
    state = read_json(receipt(paths), {})
    if not item(paths)["update"]:
        raise ValueError("Menyoo 已是当前版本。")
    target = store.safe_location(_mods(paths) / DLL)
    _check_layout(paths, state, target)
    _install(paths, _archive(paths, LATEST), LATEST, state, target, old, activate=bool(state.get("enabled")))


def configure(paths, enabled, *, source=None, latest=False):
    old_record = _bytes(receipt(paths))
    state = read_json(receipt(paths), {})
    target = store.safe_location(_mods(paths) / DLL)
    version = LATEST if latest else state.get("version", LATEST)
    if version not in ARCHIVES:
        raise ValueError("Menyoo 的版本记录无效。")
    if not enabled:
        if state.get("enabled"):
            old = _bytes(target)
            if old is not None and hashlib.sha256(old).hexdigest() != TRAINER[version]:
                raise ValueError("Menyoo 文件已被其他程序修改，请先检查：" + str(target))
            _commit([(target, old, None), (receipt(paths), old_record, store.canonical(dict(state, enabled=False)))])
        return
    _check_layout(paths, state, target)
    if source:
        source = Path(source)
        if not source.is_absolute() or source.suffix.lower() != ".zip":
            raise ValueError("请选择 Menyoo 作者发行的 Windows x64 ZIP。")
        version = next((v for v, spec in ARCHIVES.items() if visual_packages.matches(source, spec)), None)
        if version is None:
            raise ValueError(f"请选择 Menyoo {LATEST}、v4.0.0 或 v3.7.2 的原版 Windows x64 ZIP。")
    _install(paths, _archive(paths, version, source), version, state, target, old_record)


def prepare(paths):
    state = read_json(receipt(paths), {})
    if not state.get("enabled"):
        return
    target = store.safe_location(_mods(paths) / DLL)
    version = state.get("version")
    if version not in ARCHIVES:
        raise ValueError("Menyoo 的版本记录无效。")
    _check_layout(paths, state, target)
    if not target.is_file() or not (target.parent / "menyooStuff/languages/zh-CN.json").is_file():
        if not visual_packages.matches(_cache(paths, version), ARCHIVES[version]):
            raise ValueError("Menyoo 文件不完整，请在游戏扩展中重新下载。")
        configure(paths, True)
