"""NetEase Radio for LARP and FishSub's standalone subtitle launcher."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from . import mod_scope, subtitle_banks
from . import component_store as store, visual_packages as packages, work_input
from .paths import read_json, update_json
from .runtime import _operation, _processes, game_running
from .settings import _bytes, _commit

RADIO = "netease-radio"
FISH = "fishsub"
VERSIONS = {RADIO: "v0.1.0", FISH: "v1.8.1"}
NAMES = {RADIO: "网易云电台", FISH: "FishSub"}
SCOPE = ("larp", "nvidia")
ASI = "NetEaseRadio.asi"
WEB = "NetEaseRadio/NetEaseRadioWeb.exe"
LAUNCHER = "FishSub启动器.exe"
OLD_ASI = (2074112, "49089cd5183fc8e4e9a63899683c3c0666646977ed27a7970e332712bb85e6b3")
RADIO_FILES = {
    ASI: (697856, "23e50ed54208d99e23267a2ebaad5ded15d3293d23242e43f517d5afc3449bfa"),
    WEB: (1988608, "f1363eb663eeed5229be7f2931e804c24c05067b44ee3cd17f9ad5474392c408"),
}
ARCHIVES = {
    RADIO: packages.Package(
        "NetEaseRadio-v0.1.0-ClubKeys.zip",
        969767, "1d73b170439b3d8ee3171eabd9d6b5d9c54571bbfbfb6177bec792968db9614a",
        {**RADIO_FILES,
         "LICENSE": (1069, "3c07c54dce1dfa464820236ea8c9082fb49195ea0251372d89cfa8687fa7c30e"),
         "THIRD_PARTY_NOTICES.md": (1490, "a32e5e76bcee9b7cfbd124fd4dd42beb1bb38bfee77cad9bdeb92759d148e8ef")},
        github_asset=0),
    FISH: packages.Package(
        "https://github.com/yiiyaahaa/fishsub/releases/download/v1.8.1/FishSub-v1.8.1-win64.zip",
        117231305, "f944a5abfc1c7e7bda638e9c863b27ae2d79447c8d1154505574799c5112663b",
        {LAUNCHER: (193024, "fac5c1d91e668c6cb55ab590be28b5fb07c58851f0eae5706322e4594695d77c")},
        github_asset=0),
}
HOTKEYS = {RADIO: {"F5": "网易云电台", "Alt+P": "播放或暂停", "Alt+←": "上一首", "Alt+→": "下一首"},
           FISH: {"Ctrl+F1": "字幕布局", "Ctrl+F2": "字幕设置"}}


def _record(paths, ident):
    path = paths.kernel / (ident + ".json")
    return mod_scope.record(paths, path) if ident == RADIO else store.safe_location(path)


def _root(paths, ident, parent=None):
    base = paths.local / "extensions"
    if ident == FISH:
        folder = parent or read_json(_record(paths, FISH), {}).get("parent")
        if folder:
            base = Path(folder)
            if not base.is_absolute() or ".." in base.parts:
                raise ValueError("请为 FishSub 选择有效的安装目录。")
    return store.safe_location(base / (ident + "-" + VERSIONS[ident]))


def _fish_ready(folder):
    return (packages.complete(folder, ARCHIVES[FISH].files) and
            all(store.ordinary(folder / name) for name in
                ("runtime/pythonw.exe", "FishSub.pyw", "_packs.py", "GameSub/resources.json")))


def _packs(folder):
    root = folder / "GameSub"
    result = []
    labels = {"radio": "电台", "police_unified": "警情", "music": "歌词", "npc": "路人"}
    try:
        resources = read_json(root / "resources.json", {}).get("resources", [])
    except (OSError, ValueError):
        return []
    for row in resources if isinstance(resources, list) else []:
        if not isinstance(row, dict) or row.get("id") not in labels:
            continue
        files = [row.get(key) for key in ("database", "index", "track_index", "templates",
                                         "spectral_templates", "config", "police_metadata") if row.get(key)]
        if files and all(isinstance(f, str) and store.safe_path(f) and store.ordinary(root / f)
                         and (root / f).stat().st_size for f in files):
            result.append(labels[row["id"]])
    return result


def _folders(paths):
    if paths.selected_engine == "vodka":
        home = paths.player_for_engine("vodka")
        return (home / "mods", home / "bin/mods")
    home = paths.player_for_engine("larp", "nvidia")
    return (home / "mods", home / "bin/mods", paths.player / "profile/larp/mods")


def _target(paths):
    folders = _folders(paths)
    return next((p for p in folders if store.ordinary(store.safe_location(p / work_input.HOST))), folders[0])


def _enabled(paths, ident):
    return read_json(_record(paths, ident), {}).get("enabled") is True


def radio_active(paths):
    return mod_scope.current(paths) in mod_scope.SUPPORTED and _enabled(paths, RADIO)


def _radio_keys(paths):
    from .extension_keys import radio_key
    return {radio_key(paths) if k == "F5" else k: v for k, v in HOTKEYS[RADIO].items()}


def hotkeys(paths):
    keys = {}
    if radio_active(paths):
        keys.update(_radio_keys(paths))
    if _enabled(paths, FISH):
        keys.update(HOTKEYS[FISH])
    return keys


def item(paths, ident, scope):
    available = ident == FISH or scope in mod_scope.SUPPORTED
    folder = _root(paths, ident)
    enabled = available and _enabled(paths, ident)
    row = dict(id=ident, name=NAMES[ident], version=VERSIONS[ident], enabled=enabled,
               available=available, canToggle=available, downloadBytes=ARCHIVES[ident].size,
               shortcuts=list(HOTKEYS[ident]), shortcutLabels=HOTKEYS[ident])
    if ident == RADIO:
        installed = packages.complete(folder, RADIO_FILES)
        legacy = not installed and packages.matches(folder / ASI, OLD_ASI)
        labels = _radio_keys(paths)
        row.update(shortcuts=list(labels), shortcutLabels=labels, update=legacy)
        description = "扫码登录网易云，播放自己的歌单。上车后关闭游戏原电台。"
        if legacy:
            description = "更新后，电台菜单会自动避开游戏按键。"
        if not available:
            description = "网易云歌单需要支持 ViceHook 的 VODKA 或 NVIDIA 版 LARP。"
        return dict(row, installed=installed, description=description, sharedF5=available and legacy)
    installed = _fish_ready(folder)
    packs = _packs(folder) if installed else []
    previous = folder.with_name(FISH + "-v1.7.9.5")
    old = _packs(previous) if not installed and previous.is_dir() else []
    detail = ("已找到旧版" + "、".join(old) + "。升级时复用匹配的字幕库，保留旧版。" if old else
              "附带电台、歌词、路人和警情中文字幕。安装时可选磁盘。")
    if installed:
        detail = ("已检测到" + "、".join(packs) + "库。Ctrl+F1 调布局，Ctrl+F2 打开设置。"
                  if packs else "点击「补齐字幕」后即可开启随游戏启动。")
    try:
        missing = subtitle_banks.missing(folder) if installed else list(subtitle_banks.BANKS)
    except (OSError, ValueError):
        missing = list(subtitle_banks.BANKS)
    row["downloadBytes"] = (0 if installed else ARCHIVES[FISH].size) + subtitle_banks.size(missing)
    return dict(row, installed=installed, packs=packs, needsSubtitles=installed and bool(missing), description=detail)


def identify(path):
    if path.suffix.lower() == ".zip":
        for ident, spec in ARCHIVES.items():
            if packages.matches(path, (spec.size, spec.sha256)):
                return ident
    return None


def _reusable_banks(old, fresh):
    # The new release decides which files are data. Never reuse scripts or executables.
    previous = read_json(store.safe_location(old / "GameSub/resources.json"), {}).get("resources", [])
    approved = read_json(fresh / "GameSub/resources.json", {}).get("resources", [])
    versions = {r.get("id"): r.get("revision") for r in previous if isinstance(r, dict)}
    for row in approved:
        if not row.get("revision") or versions.get(row["id"]) != row["revision"]:
            continue
        groups = {key: row[key] for key in ("database", "index", "track_index", "templates",
                 "spectral_templates", "config", "police_metadata", "conversations") if row.get(key)}
        groups.update(row.get("subtitles") or {})
        items = []
        for name in set(groups.values()):
            if not store.safe_path(name) or Path(name).suffix.lower() not in {
                    ".sqlite", ".json", ".dat", ".idx", ".bin", ".db", ".npz", ".npy", ".csv"}:
                break
            dest = store.safe_location(fresh / "GameSub" / name)
            if dest.exists():
                continue
            source = store.safe_location(old / "GameSub" / name)
            if not store.ordinary(source) or source.stat().st_size == 0:
                break
            items.append((source, dest))
        else:
            if items:
                yield items


def _reuse_banks(previous, stage):
    if previous is None:
        return
    try:
        groups = list(_reusable_banks(previous, stage))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return
    for group in groups:
        created = []
        try:
            if sum(src.stat().st_size for src, _ in group) + (64 << 20) > shutil.disk_usage(stage).free:
                continue
            for src, dest in group:
                if dest.exists():
                    continue
                stat = src.stat()
                dest.parent.mkdir(parents=True, exist_ok=True)
                with src.open("rb") as inp, dest.open("xb") as out:
                    created.append(dest)
                    shutil.copyfileobj(inp, out, 1024 * 1024)
                if src.stat().st_mtime_ns != stat.st_mtime_ns or dest.stat().st_size != stat.st_size:
                    raise OSError("字幕库正在写入")
        except OSError:
            for dest in created:
                dest.unlink(missing_ok=True)


def _install_fish(folder, archive, previous=None):
    if _fish_ready(folder):
        return
    if folder.exists() and next(folder.iterdir(), None):
        raise ValueError("该 FishSub 文件夹已有其他文件。请另选位置，保留原来的字幕库和设置。")
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        stage = Path(tmp) / "FishSub"
        # Hash the same open file used for extraction, including offline ZIPs.
        with archive.open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
            if digest.hexdigest() != ARCHIVES[FISH].sha256:
                raise ValueError("FishSub 发行包校验失败。")
            with ZipFile(stream) as package:
                if not all(store.safe_path(info.filename.rstrip("/")) for info in package.infolist()):
                    raise ValueError("字幕发行包包含无效路径。")
                package.extractall(stage)
        if not _fish_ready(stage):
            raise ValueError("FishSub 缺少运行文件，请重新下载。")
        _reuse_banks(previous, stage)
        if folder.exists():
            folder.rmdir()
        stage.rename(folder)


def _get_banks(paths, folder, report, initial=0):
    if game_running() or _processes({LAUNCHER.lower()}):
        raise ValueError("请先退出游戏和 FishSub 再补齐字幕。")
    subtitle_banks.install(paths, folder, report, initial=initial)


def install(paths, ident, scope, *, source=None, parent=None, report=None):
    if ident == RADIO and scope not in mod_scope.SUPPORTED:
        raise ValueError("请切换至 VODKA 或 NVIDIA 版 LARP 后安装网易云电台。")
    folder = _root(paths, ident, parent)
    if ident == FISH and parent and not folder.parent.is_dir():
        raise ValueError("所选的安装位置不可用。")
    folder.parent.mkdir(parents=True, exist_ok=True)
    spec = ARCHIVES[ident]
    include_banks = ident == FISH and source is None
    app_report = report
    if include_banks:
        if _fish_ready(folder):
            _get_banks(paths, folder, report)
            update_json(_record(paths, FISH), {"parent": str(folder.parent)})
            return
        if report:
            total = spec.size + subtitle_banks.size(subtitle_banks.BANKS)
            def app_report(phase, received, _size, provider):
                report(phase, received, total, provider)
    entry = os.environ.get("GTA6CLUB_ENTRY_EXE")
    sibling = (Path(entry).parent if entry else paths.bundle) / spec.name
    if not source and not sibling.is_file():
        sibling = sibling.parent / "components" / spec.name
    archive = Path(source) if source else sibling
    downloaded = False
    if not source and not packages.matches(archive, (spec.size, spec.sha256)):
        archive = packages.fetch_archive(paths, spec, folder.parent / ".downloads", report=app_report)
        downloaded = True
    if report:
        app_report("verifying", spec.size, spec.size, spec.name)
    if not packages.matches(archive, (spec.size, spec.sha256)):
        raise ValueError("安装包不匹配，请重新下载。")
    if report:
        app_report("applying", spec.size, spec.size, spec.name)
    with _operation(paths.local):
        if game_running():
            raise ValueError("请退出游戏并等待编译结束后安装扩展。")
        if ident == FISH:
            previous = _root(paths, FISH).with_name(FISH + "-v1.7.9.5")
            _install_fish(folder, archive, previous)
            update_json(_record(paths, FISH), {"parent": str(folder.parent)})
        else:
            packages.install(paths, folder, [spec], source=archive)
            if radio_active(paths):
                _configure_radio(paths, True)
                from .extension_keys import resolve
                resolve(paths, RADIO)
    if downloaded:
        archive.unlink(missing_ok=True)
    if include_banks:
        _get_banks(paths, folder, report, initial=spec.size)


def _configure_radio(paths, enabled):
    record = _record(paths, RADIO)
    current = read_json(record, {})
    target = _target(paths)
    folder = _root(paths, RADIO)
    files = RADIO_FILES
    if enabled and current.get("enabled") and packages.matches(folder / ASI, OLD_ASI):
        files = {**files, ASI: OLD_ASI}
    if enabled and not packages.complete(folder, files):
        raise ValueError("请先下载网易云电台。")
    edits = []
    for directory in _folders(paths):
        live = store.safe_location(directory / ASI)
        if not live.exists():
            continue
        owned = current.get("enabled") and current.get("directory") == str(directory)
        if not owned or not (packages.matches(live, RADIO_FILES[ASI]) or packages.matches(live, OLD_ASI)):
            raise ValueError("已存在手动安装或修改过的网易云电台，请先检查：" + str(live))
        if not enabled:
            edits.append((live, _bytes(live), None))
        elif directory != target:
            raise ValueError("ViceHook 位置已变化，请先关闭电台，再重新开启。")
    if enabled:
        edits.extend(work_input.host_edits(paths, target))
        for name in (WEB, ASI):
            dest = store.safe_location(target / name)
            if name == ASI and dest.exists() and not packages.matches(dest, files[name]) and packages.matches(dest, OLD_ASI):
                edits.append((dest, _bytes(dest), (folder / name).read_bytes()))
                continue
            if dest.exists() and not packages.matches(dest, files[name]):
                raise ValueError("已有其他版本的电台文件，请先检查：" + str(dest))
            if not dest.exists():
                edits.append((dest, None, (folder / name).read_bytes()))
    # Login, settings and music cache are owned exclusively by NetEase Radio.
    state = dict(enabled=enabled, directory=str(target))
    edits.append((record, _bytes(record), store.canonical(state)))
    _commit(edits)


def prepare_radio(paths):
    if radio_active(paths):
        _configure_radio(paths, True)


def configure(paths, ident, enabled, scope):
    if type(enabled) is not bool:
        raise ValueError("请选择开启或关闭。")
    with _operation(paths.local):
        if game_running():
            raise ValueError("请退出游戏后调整扩展。")
        if ident == RADIO:
            if scope not in mod_scope.SUPPORTED:
                raise ValueError("请切换至 VODKA 或 NVIDIA 版 LARP 后调整网易云电台。")
            _configure_radio(paths, enabled)
        else:
            if enabled:
                folder = _root(paths, FISH)
                if not _fish_ready(folder) or not _packs(folder):
                    raise ValueError("请先点击「补齐字幕」下载字幕库。")
            update_json(_record(paths, FISH), {"enabled": enabled})


def open_tool(paths, ident, scope, *, tray=False):
    if ident == RADIO:
        if scope not in mod_scope.SUPPORTED or not _enabled(paths, RADIO):
            raise ValueError("请先开启网易云电台。")
        if game_running():
            raise ValueError(f"游戏内请按 {next(iter(_radio_keys(paths)))} 打开扫码控制台。")
        folder = _target(paths)
        if not packages.matches(folder / WEB, RADIO_FILES[WEB]):
            raise ValueError("请重新开启网易云电台以恢复控制台。")
        exe = folder / WEB
    elif ident == FISH:
        folder = _root(paths, FISH)
        if not _fish_ready(folder):
            raise ValueError("请先安装完整的 FishSub。")
        if _processes({LAUNCHER.lower()}):
            if tray:
                return ""
            return "FishSub 已在运行，按 Ctrl+F2 打开设置。"
        exe = folder / LAUNCHER
    else:
        raise ValueError("未识别的电台工具。")
    subprocess.Popen([str(exe)] + (["--tray"] if tray else []), cwd=str(exe.parent),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return "请使用网易云音乐 App 扫码，登录后关闭控制台再进游戏。" if ident == RADIO else "已打开 FishSub。"


def follow_game(paths):
    if _enabled(paths, FISH):
        folder = _root(paths, FISH)
        if not _fish_ready(folder) or not _packs(folder):
            return "FishSub 缺少字幕库或运行文件，请到游戏扩展中检查。"
        return open_tool(paths, FISH, None, tray=True)
    return ""
