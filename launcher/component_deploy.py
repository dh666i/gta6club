"""Synchronize managed live extension files while keeping player-owned settings and files."""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile

from . import component_store as store
from .paths import atomic_bytes, read_json
from .component_payloads import safe_members


def _source(paths, ident, release, name):
    if release:
        return release["root"] / name, release["files"][name]
    from . import worldsmith, teneight
    if ident == "ghst":
        root = store.trainer_root(paths)
        inventory = read_json(root / "manifest.json", {}).get("files", {})
        for prefix in ("bundled-mods/", "mods/"):
            if prefix + name in inventory:
                spec = inventory[prefix + name]
                cached = paths.local / "mod-library/packages" / (spec["sha256"] + ".blob")
                shipped = (store.previous_asset(paths, "runtime/Larp/" + prefix + name, spec)
                           if "bytes" in spec else root / (prefix + name))
                for file in (shipped, root / (prefix + name), cached, *(home / "mods" / name for home in homes(paths))):
                    if store.ordinary(file):
                        info = {"bytes": file.stat().st_size, **spec}
                        if store.matches(store.safe_location(file), info):
                            return file, info
                return root / (prefix + name), spec
        raise ValueError("找不到本机 GHST 版本记录。")
    if ident == "worldsmith":
        file, spec = paths.bundle / "runtime/Extensions/worldsmith" / name, (worldsmith.SIZE, worldsmith.SHA256)
    elif ident == "teneight":
        file, spec = paths.bundle / teneight.BUNDLE, teneight.BUNDLE_SPEC
    else:
        raise ValueError("未知组件：" + ident)
    if not file.is_file() and paths.bundle in file.parents:
        file = store.previous_asset(paths, file.relative_to(paths.bundle), {"bytes":spec[0], "sha256":spec[1]})
    if not file.is_file() and ident == "worldsmith":
        file = paths.local / "mod-library/packages" / (spec[1] + ".blob")
    return file, {"bytes": spec[0], "sha256": spec[1]}


def homes(paths):
    darner = paths.player_for_engine("darner")
    return (paths.player_for_engine("larp", "nvidia"), paths.player_for_engine("larp", "amd"),
            paths.player_for_engine("vodka"), darner, darner / "native")


def switch_plugins(paths, ident, old, new, undo=False):
    from .mods import _GHST
    name = {"worldsmith": "worldsmith.dll", "ghst": _GHST}[ident]
    targets = [(home / "mods" / name, name) for home in homes(paths)]
    edits = []
    for target, name in targets:
        store.safe_location(target)
        if not os.path.lexists(target):
            continue
        source, desired = _source(paths, ident, new, name)
        if store.matches(target, desired):
            continue
        _, before = _source(paths, ident, old, name)
        known = store.matches(target, before)
        if not known:
            if undo:
                continue
            raise ValueError("发现自行安装或修改的同名文件，请先核对：" + str(target))
        if not store.matches(store.safe_location(source), desired):
            raise ValueError("目标版本的组件文件缺失或损坏：" + name)
        edits.append((target, source))
    for target, source in edits:
        atomic_bytes(target, source.read_bytes())


def switch_patrol(paths, old, new):
    from .teneight import TenEight, _PARKED, _OWNER
    patrol = TenEight(paths)
    target = patrol._target()
    if not target:
        return
    old_file, old_spec = _source(paths, "teneight", old, "teneight.zip")
    new_file, new_spec = _source(paths, "teneight", new, "teneight.zip")
    for folder in (target, target.with_name(_PARKED)):
        backup = folder.with_name(folder.name + ".club-updating")
        store.safe_location(folder)
        store.safe_location(backup)
        if backup.exists() and not folder.exists():
            backup.rename(folder)
        marker = folder / _OWNER
        if not store.ordinary(marker) or marker.stat().st_size != 64:
            if folder == target and folder.exists() and read_json(patrol.registry, {}).get("enabled"):
                raise ValueError("巡逻正在使用外部安装。请先在作者工具中更新，或切回 Club 管理的目录。")
            continue
        if marker.read_bytes() == new_spec["sha256"].encode():
            if backup.exists() and store.ordinary(backup / _OWNER) and (backup / _OWNER).read_bytes() == old_spec["sha256"].encode():
                shutil.rmtree(backup)
            continue
        if marker.read_bytes() != old_spec["sha256"].encode() or backup.exists():
            raise ValueError("巡逻目录的版本或备份与记录不同，请先核对。")
        if not store.matches(old_file, old_spec) or not store.matches(new_file, new_spec):
            raise ValueError("需要完整的新旧巡逻发行包才能保留玩家资料。")
        with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".club-patrol-") as temp:
            stage = Path(temp) / "ten_eight"
            with ZipFile(new_file) as after, ZipFile(old_file) as before:
                for name, item in safe_members(after):
                    if name.startswith("ten_eight/"):
                        dst = stage / name[len("ten_eight/"):]
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        with after.open(item) as inp, dst.open("xb") as out:
                            shutil.copyfileobj(inp, out, 1 << 20)
                previous = dict(safe_members(before))
                for live in folder.rglob("*"):
                    store.safe_location(live)
                    rel = live.relative_to(folder)
                    if live.is_dir():
                        (stage / rel).mkdir(exist_ok=True, parents=True)
                        continue
                    if rel.as_posix() == _OWNER:
                        continue
                    original = previous.get("ten_eight/" + rel.as_posix())
                    if original and original.file_size == live.stat().st_size and store.hash_file(live) == hashlib.sha256(before.read(original)).hexdigest():
                        continue
                    if live.suffix.casefold() in (".asi", ".exe", ".dll") and (stage / rel).exists():
                        raise ValueError("巡逻目录中有自行修改的程序：" + str(rel))
                    (stage / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(live, stage / rel)
            (stage / _OWNER).write_text(new_spec["sha256"], encoding="ascii")
            folder.rename(backup)
            try:
                stage.rename(folder)
            except OSError:
                backup.rename(folder)
                raise
            shutil.rmtree(backup)


def synchronize(paths, ident, old, new, undo=False):
    if ident == "xess-cuda":
        from .xess_cuda import carry_settings
        carry_settings(paths, old, new)
    elif ident in ("worldsmith", "ghst"):
        switch_plugins(paths, ident, old, new, undo=undo)
    elif ident == "teneight":
        switch_patrol(paths, old, new)
