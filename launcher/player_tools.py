"""Local players, installation planning and reversible player actions."""
import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from .paths import Paths, atomic_bytes, read_json
from . import component_store


def write(path, data):
    atomic_bytes(path, json.dumps(data, ensure_ascii=False, allow_nan=False).encode())


def players(root):
    file = root.local / "players.json"
    try:
        state = read_json(file, {})
        if not isinstance(state.get("names", {}), dict):
            raise ValueError("档案列表格式无效")
    except ValueError:
        # Keep the original index before reconstructing it from known player directories.
        write_copy = file.with_name("players-" + uuid.uuid4().hex + ".invalid")
        atomic_bytes(write_copy, file.read_bytes())
        names = {}
        folder = root.local / "players"
        if folder.is_dir() and folder.resolve() == root.local.resolve() / "players":
            for child in sorted(folder.iterdir()):
                if (re.fullmatch("[a-f0-9]{32}", child.name) and child.is_dir()
                        and child.resolve() == root.local.resolve() / "players" / child.name
                        and (child / "first-run-v1.json").is_file()):
                    names[child.name] = "恢复的玩家 " + str(len(names) + 1)
        state = dict(names=names, active="default")
        write(file, state)
    names = {"default": "默认玩家"}
    for key, label in state.get("names", {}).items():
        if re.fullmatch("[a-f0-9]{32}", key) and isinstance(label, str):
            names[key] = label[:20]
    active = state.get("active")
    if isinstance(active,str) and active in names and active != "default":
        home = root.local / "players" / active
        if home.is_dir() and home.resolve() == root.local.resolve() / "players" / active:
            return dict(names=names, active=active)
    return dict(names=names, active="default")


def for_player(root, key=None):
    state = players(root)
    key = key or state["active"]
    from .continuity import location
    if key == "default":
        return location(root)
    if key not in state["names"]:
        raise ValueError("请重新选择玩家。")
    home = root.local / "players" / key
    if not home.is_dir():
        raise ValueError("玩家档案不存在。")
    if home.resolve() != root.local.resolve() / "players" / key:
        raise ValueError("玩家目录已改变，请检查目录。")
    return location(Paths(home / "library", root.bundle, home))


def select_player(root, current, key, label):
    state = players(root)
    if key == "new":
        label = str(label or "").strip()
        if not 1 <= len(label) <= 20 or label in state["names"].values() or len(state["names"]) >= 20:
            raise ValueError("请输入不重复的玩家名，最多 20 字，可建 20 个档案。")
        key = uuid.uuid4().hex
        local = root.local / "players" / key
        if local.resolve() != root.local.resolve() / "players" / key:
            raise ValueError("请检查玩家目录。")
        local.mkdir(parents=True, exist_ok=False)
        # Never import a different player's progress. Share only the title location.
        write(local / "first-run-v1.json", dict(state="none", savesOnly=True, playerReady=True))
        if current.game_dir:
            write(local / "library/launcher.json", dict(game_dir=str(current.game_dir)))
        state["names"][key] = label
    if key not in state["names"]:
        raise ValueError("玩家档案不存在。")
    if key != "default":
        home = root.local / "players" / key
        if not home.is_dir() or home.resolve() != root.local.resolve() / "players" / key:
            raise ValueError("玩家目录不存在或已改变，原档案已保留。")
    state["active"] = key
    write(root.local / "players.json", state)
    return state


def required(runtime):
    ids = []
    if not runtime["coreReady"]:
        ids.append(runtime.get("packageId") or "larp")
    if runtime["trainerEnabled"] and not runtime["trainerReady"]:
        ids.append("ghst")
    graphics = list(runtime["missingGraphics"])
    if "dlss" in graphics and ("streamline" in graphics or runtime["engine"] == "vodka"):
        graphics[graphics.index("dlss")] = "streamline"
    return list(dict.fromkeys(ids + graphics))


def storage_plan(paths, sizes):
    # Payload and decompression are both staged in the component store.
    totals = {}
    for directory, label, budget in (
            (component_store.base_dir(paths), "组件与解压", sum(sizes) * 3),
            (paths.runtime_home, "运行目录", sum(sizes) * 2),
            (Path(tempfile.gettempdir()), "临时文件", min(max(sizes, default=0), 64 << 20)),
            (paths.game_dir, "游戏", 0)):
        if not directory:
            continue
        parent = directory
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        drive = parent.resolve().anchor
        try:
            free = shutil.disk_usage(parent).free
        except OSError:
            if not budget:
                continue
            raise ValueError("请检查磁盘是否可用。" + drive)
        row = totals.setdefault(drive, dict(drive=drive, labels=[], need=0, free=free))
        row["labels"].append(label)
        row["need"] += budget
        row["short"] = max(0, row["need"] - free)
    return list(totals.values())


def installation(app, engine):
    app._scope(engine)
    runtime = app.runtime.info()
    if runtime["running"]:
        raise ValueError("游戏已经在运行。")
    if not app.terms()["accepted"]:
        raise ValueError("请先阅读并接受组件许可。")
    rows = []
    for ident in required(runtime):
        offer = app.components.offer(ident)
        if not offer["ready"]:
            if not offer["candidate"]:
                raise ValueError(offer.get("advisory") or offer.get("downloadIssue") or "当前没有适配的组件，请稍后重试。")
            rows.append(offer)
    sizes = [r["candidate"]["size"] for r in rows]
    return dict(items=rows, size=sum(sizes), drives=storage_plan(app.paths, sizes),
                problems=runtime["problems"], ready=runtime["ready"])


def journal(app, args):
    pending = app.paths.local / "installation.json"
    if args.get("clear"):
        pending.unlink(missing_ok=True)
        return {}
    if args.get("engine"):
        engine = app._scope(args["engine"])[0]
        write(pending, dict(engine=engine, ids=required(app.runtime.info())))
    return read_json(pending, {})


def save_context(paths, engine, names):
    try:
        file = paths.local / "active-addons.json"
        state = dict(engine=engine, names=names[:50])
        if read_json(file, {}) != state:
            write(file, state)
    except (OSError, ValueError, TypeError, AttributeError):
        pass


def capture_backup(paths, ident):
    """Optional sidecar. Failure never invalidates a verified save archive."""
    try:
        names = []
        state = read_json(paths.local / "active-addons.json", {})
        if state.get("engine") == paths.selected_engine:
            names = state.get("names", [])[:50]
        write(paths.backups / (ident + ".context.json"), dict(engine=paths.selected_engine, mods=names))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
