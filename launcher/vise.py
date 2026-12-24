"""VISE story extensions for the active Windows player."""
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from . import mod_scope
from . import component_store as store, florinida, optional_assets
from .paths import read_json
from .settings import _bytes, _commit

SCOPE = ("larp", "nvidia")
PATROL = "leonida-patrol"
TIGHTS = "fishnet-tights"
MINIGUN = "minigun"
VICENET = "vicenet"
FLAGS = {PATROL: "GTA6CLUB_PATROL", TIGHTS: "GTA6CLUB_TIGHTS", MINIGUN: "GTA6CLUB_MINIGUN"}
IDS = {*FLAGS, VICENET}
BUNDLE = "runtime/Extensions/vise"
SOURCE = "1265a13f6bcd0b7c35e69720611ae0dc0c829d4acc3a8377d0d474993b1795e1"
FILES = {
    "shared.zip": {"bytes": 2817583, "sha256": "e6b83f736a056cdd2720ef807cf68b064a7b8ef865f3476bccaf719ada0bf0b2"},
    "patrol.zip": {"bytes": 3367183, "sha256": "8c1fa841a69dba297bd81a12d001d672353e68e73dba21fc5423c3f855e0e8ff"},
}
LOADER = "xinput1_4.dll"
DOWNLOADS = {"vicenet.zip": {"bytes": 14144073, "sha256": "5f0d75fc2fa146cbe32243070b5c07ec20b3dda28520c64aac9503e3255709bc"}}
PACKAGES = {**FILES, **DOWNLOADS}
EXTRA = {PATROL: ("patrol.zip",), VICENET: ("patrol.zip", "vicenet.zip")}
DETAILS = {
    VICENET: ("ViceNet · AI 路人", "v2.1.20-zh-r1",
              "和路人聊天、发短信。首次进游戏后点「对话设置」。",
              "限单机。可用本地模型，也可选择在线服务。在线服务会接收对话和游戏情境，可能收费。"),
    PATROL: ("Leonida Patrol · 莱奥尼达巡警", "v1.0.0",
             "前往警局按 Alt+U 上下班，Alt+Y 接警，Alt+E 拦车或交谈。",
             "按 Home 选择「莱奥尼达巡警」。首次可在地点菜单传送到警局，执勤后到更衣室查看全部按键。Alt+B 呼叫支援，Alt+X 结束出警。部分对话和电台语音为英文。"),
    TIGHTS: ("VISE · 丝袜与紧身裤", "v0.5.0",
             "露西亚专用。按 Home 选「丝袜与紧身裤」，回车穿上，F7 脱下。",
             "黑色渔网丝袜、维姬渔网长袜（测试）和 9 款紧身裤。长裤可能遮住袜子。请关闭曼迪替换后再换装。"),
    MINIGUN: ("Minigun · 加特林（测试）", "v0.5.0",
              "按 Home 尝试装备。游戏不支持时，可单独开启模拟连发。",
              "能否装备取决于游戏版本。模拟连发沿用游戏内的 Goodwin LMG 6 外观，在菜单中可单独开关。"),
}


def _record(paths):
    return mod_scope.record(paths, paths.local / "mod-library/vise.json")


def selected(paths):
    return set(read_json(_record(paths), {}).get("enabled", [])) & IDS


INVENTORY = {
    "vicenet.zip": "97824929894c4fd1e0a97ee2f47a051dfb87cf1a11d903d2de3634a980c79f81",
    "shared.zip": "f93c1e44eb27e36e2608a5cb83ec12ef8200c8fd4480e809753b2001fc9c01aa",
    "patrol.zip": "aa28a644aff01ce9c51866b69b71a9287aa2bcba14eedc8ccca065b9f68abb79",
}
ASSETS = {"shared.zip": "VISE-v0.5.0-club-r3.zip", "patrol.zip": "Leonida-Patrol-v1.0.0-zh-r2.zip"}
ASSETS["vicenet.zip"] = "ViceNet-v2.1.20-zh-r1.zip"


def _bundle(paths, name, *, install=False, report=None):
    spec = PACKAGES[name]
    package = optional_assets.package(ASSETS[name], spec["bytes"], spec["sha256"])
    return optional_assets.archive_file(paths, BUNDLE + "/" + name, package, install=install, report=report)


def _needed(wanted):
    names = {"shared.zip"} if wanted else set()
    for ident in wanted:
        names.update(EXTRA.get(ident, ()))
    return [name for name in PACKAGES if name in names]


def _ui_runtime(name):
    # ViceNet shares the Luau host and UI kit, never the patrol entry point or data.
    return name == "plugins/vise-luau.asi" or (
        name.startswith("scripts/lib/") and "leonida_" not in name)


def download(paths, ident, report):
    names = _needed({ident})
    missing = [n for n in names if not store.matches(_bundle(paths, n), PACKAGES[n])]
    total = sum(PACKAGES[n]["bytes"] for n in missing)
    finished = 0
    def progress(stage, received, size, source):
        report(stage, finished + received, total, source)
    for name in missing:
        _bundle(paths, name, install=True, report=progress)
        finished += PACKAGES[name]["bytes"]


def items(paths):
    enabled = selected(paths)
    ready = {name: store.matches(_bundle(paths, name), spec) for name, spec in PACKAGES.items()}
    for ident, (name, version, description, guide) in DETAILS.items():
        needed = _needed({ident})
        installed = all(ready[key] for key in needed)
        missing = sum(PACKAGES[key]["bytes"] for key in needed if not ready[key])
        if ident == PATROL and florinida.enabled(paths):
            description = "请先关闭 Florinida FR，再开启莱奥尼达巡警。"
        if ident == TIGHTS:
            from . import protagonist_swap
            if protagonist_swap.enabled(paths):
                description = "曼迪替换已开启。请先关闭它，再用露西亚换装。"
        shortcuts = ["Home", "Alt+U", "Alt+Y", "Alt+E"] if ident == PATROL else ["Home"]
        if ident == VICENET:
            from .extension_keys import vicenet_keys
            shortcuts = list(vicenet_keys(paths)) if ident in enabled else []
            if shortcuts:
                description = f"{shortcuts[0]} 对话，{shortcuts[1]} 短信，{shortcuts[2]} 设置，按住 {shortcuts[3]} 说话。"
            description += "在线服务可能收费。"
        yield dict(id=ident, name=name, version=version, description=description, guide=guide,
                   enabled=ident in enabled, available=True, canToggle=installed or ident in enabled,
                   installed=installed, bundled=installed and all((paths.bundle / BUNDLE / n).is_file() for n in needed),
                   downloadBytes=missing, shortcuts=shortcuts, shortcutLabels=vicenet_keys(paths) if ident == VICENET else {},
                   sharedMenu="vise" if ident in FLAGS else None)


@lru_cache(maxsize=2)
def _unpack(file, digest):
    # The bundled archives are also the allowlist for removable files.
    data = file.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("VISE 资源校验失败，请重新下载。")
    with ZipFile(BytesIO(data)) as archive:
        assets = {}
        for name in archive.namelist():
            if not store.safe_path(name) or name.startswith("scripts/.data/"):
                raise ValueError("VISE 资源路径无效。")
            content = archive.read(name)
            assets[name] = (content, sha256(content).hexdigest())
        return assets


def _check_patrol(paths):
    from .radio_tools import _folders
    if florinida.enabled(paths) or any((folder / florinida.DLL).exists() for folder in _folders(paths)):
        raise ValueError("请先关闭 Florinida FR，再开启莱奥尼达巡警。")


def _retire_vicenet(folder, edits):
    # The ASI regenerates these files on each launch. Do not leave live scripts
    # pointing to a previous session while another Luau mod remains enabled.
    for suffix, marker in (("ui", b"-- Shows ViceNet's notices with the game's own UI"),
                           ("apps", b"-- ViceNet's settings page (its own key,")):
        target = store.safe_location(folder / "scripts" / f"vicenet_{suffix}.luau")
        if not store.ordinary(target) or target.stat().st_size > 50 * 1024:
            continue
        data = target.read_bytes()
        lines = data.splitlines()
        if (len(lines) < 2 or lines[0] != b"-- ViceNet 2.1.20: written by ViceNet.asi at every game start (don't edit)."
                or not lines[1].startswith(marker)):
            continue
        backup = store.safe_location(folder / "ClubBackups" / f"{target.name}.{sha256(data).hexdigest()}.disabled")
        if not backup.exists():
            edits.append((backup, None, data))
        elif not store.ordinary(backup) or backup.read_bytes() != data:
            raise ValueError("备份文件已存在，请先移走。")
        edits.append((target, data, None))


def _apply(paths, wanted):
    record = _record(paths)
    state = read_json(record, {})
    managed = state.get("managed", {})
    folder = mod_scope.home(paths) / "bin"
    packages = _needed(wanted)
    retiring = set(state.get("enabled", [])) > wanted
    if not retiring and PATROL in wanted:
        _check_patrol(paths)
    if wanted and not retiring:
        from .health import identity
        version = identity(paths.game_dir).get("version")
        if version and version != "1.0.2.1":
            raise ValueError("VISE 扩展适配游戏 1.0.2.1，请检查游戏目录或关闭相关扩展。")
    edits = []
    current = {}
    inventory = {}
    for package in PACKAGES:
        required = package in packages
        if not required and package not in state.get("packages", []):
            continue
        # An authenticated file list lets the user turn off a mod offline even after cache cleanup.
        saved = state.get("inventory", {}).get(package, {})
        accepted = {INVENTORY[package]}
        if package == "shared.zip":
            accepted.add("0b9a9a31031fd895d8222c4d5551ec25c5cc93e2017df62a3e5ac8bcc20dec5c")  # offline removal of r1
            accepted.add("99c0011f65c009e8b74268fe5b2dd05fe204e94a01847c79bbdf5135718a8fc2")  # r2
        if package == "patrol.zip":
            accepted.add("f9cf178636267323e4d304ea627a90695906a9564222923562169192257d7b07")
        verified = isinstance(saved, dict) and sha256(store.canonical(saved)).hexdigest() in accepted
        if retiring and verified:
            assets = {name: (None, digest) for name, digest in saved.items()}
        else:
            file = _bundle(paths, package, install=True)
            assets = _unpack(file, PACKAGES[package]["sha256"])
        if required:
            inventory[package] = {name: digest for name, (_, digest) in assets.items()}
        for name, (content, digest) in assets.items():
            previous = managed.get(name)
            required_file = required and (package != "patrol.zip" or PATROL in wanted or _ui_runtime(name))
            if not required_file and not previous:
                continue
            if retiring and required_file:
                if previous:
                    current[name] = previous
                continue
            target = store.safe_location(folder / name)
            if target.exists():
                if name == "scripts/vicenet_fonts/vicenet.ttf" and not previous and store.ordinary(target):
                    continue  # Respect a player's own font.
                if not store.ordinary(target) or not previous or store.hash_file(target) != previous:
                    if required_file:
                        raise ValueError("已有手动安装或修改过的文件，请先移出后再试。" + str(target))
                    continue
                if not required_file or previous != digest:
                    edits.append((target, target.read_bytes(), content if required_file else None))
            elif required_file:
                edits.append((target, None, content))
            if required_file:
                current[name] = digest
    if VICENET not in wanted and VICENET in state.get("enabled", []) and "plugins/ViceNet.asi" in managed:
        _retire_vicenet(folder, edits)
    # Install the shared loader last, retire it first. Settings and patrol saves are outside the inventory.
    edits.sort(key=lambda edit: edit[0].name == LOADER, reverse=not wanted)
    updated = dict(enabled=sorted(wanted), managed=current, packages=packages, inventory=inventory)
    edits.append((record, _bytes(record), store.canonical(updated)))
    _commit(edits)


def set_enabled(paths, ident, enabled):
    from .runtime import _operation, game_running
    if ident not in IDS or type(enabled) is not bool:
        raise ValueError("请选择要开启或关闭的扩展。")
    with _operation(paths.local):
        if mod_scope.current(paths) not in mod_scope.SUPPORTED:
            raise ValueError("请切换到 VODKA 或 NVIDIA 版 LARP。")
        if game_running():
            raise ValueError("请先退出游戏。")
        wanted = selected(paths)
        if enabled:
            from . import story_packs
            if story_packs.uses_vise(story_packs.selected(paths)):
                raise ValueError("请先关闭使用新版 VISE 的玩法。")
            wanted.add(ident)
        else:
            wanted.discard(ident)
        _apply(paths, wanted)


def prepare(paths, scope, env, *, story):
    for key in (*FLAGS.values(), "GTA6CLUB_VISE", "GTA6CLUB_MANDY"):
        env.pop(key, None)
    if scope not in mod_scope.SUPPORTED or scope != mod_scope.current(paths):
        return
    if not story:
        env["VISE_DISABLE_BOOTSTRAP"] = "1"
        return
    wanted = selected(paths)
    if wanted:
        _apply(paths, wanted)
        env["GTA6CLUB_VISE"] = "1"
        from . import protagonist_swap
        if TIGHTS in wanted and protagonist_swap.enabled(paths):
            env["GTA6CLUB_MANDY"] = "1"
        for ident in wanted & FLAGS.keys():
            env[FLAGS[ident]] = "1"


def open_dashboard(paths):
    from http.client import HTTPConnection
    import os
    if VICENET not in selected(paths):
        raise ValueError("请先开启 ViceNet。")
    # No user-provided URL, proxy, dashboard credentials or settings file access.
    for port in range(8080, 8090):
        client = HTTPConnection("127.0.0.1", port, timeout=.25)
        try:
            client.request("GET", "/api/club-version")
            response = client.getresponse()
            if response.status == 200 and response.read(64) == b"ViceNet-Club-2.1.20":
                os.startfile(f"http://127.0.0.1:{port}/#setup")
                return "已打开对话设置。"
        except OSError:
            pass
        finally:
            client.close()
    raise ValueError("请先进入单机游戏，等路人对话加载后再试。")
