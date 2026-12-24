"""Install the matching, data-only subtitle sets without calling an external downloader."""
from pathlib import Path
import shutil
import tempfile
from zipfile import ZipFile, BadZipFile
from . import component_store as store, visual_packages as packages
from .paths import atomic_bytes, read_json
from .subtitle_assets import BANKS


def _present(root, bank):
    for name, (size, _) in bank["files"].items():
        path = store.safe_location(root / name)
        if not store.ordinary(path) or path.stat().st_size != size:
            return False
    return True


def missing(folder):
    root = folder / "GameSub"
    return [key for key, bank in BANKS.items() if not _present(root, bank)]


def size(keys):
    return sum(entry[1] for key in keys for entry in BANKS[key]["parts"])


def _unpack(archive, entries, stage, bank):
    with ZipFile(archive) as z:
        if z.namelist() != [n for n, _, _ in entries]:
            raise ValueError("字幕分包的内容不匹配，请重试。")
        for name, offset, length in entries:
            if (not store.safe_path(name) or name not in bank["files"]
                    or offset + length > bank["files"][name][0]
                    or z.getinfo(name).file_size != length):
                raise ValueError("字幕文件不完整，请重新下载。")
            out = store.safe_location(stage / name)
            out.parent.mkdir(exist_ok=True, parents=True)
            with out.open("ab" if offset else "xb") as f, z.open(name) as src:
                if f.tell() != offset:
                    raise ValueError("字幕分包顺序错误，请重试。")
                shutil.copyfileobj(src, f, 1 << 20)


def _commit(root, stage, bank):
    # Never replace a custom file. A retired bank is kept for manual recovery.
    stale = []
    todo = []
    for name, expected in bank["files"].items():
        if not packages.matches(stage / name, expected):
            raise ValueError("字幕文件校验失败，请重试。")
        target = store.safe_location(root / name)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if not store.ordinary(target):
                raise ValueError("字幕目录包含异常文件，已保留原文件。")
            if packages.matches(target, expected):
                continue
            stale.append((name, target))
        todo.append((stage / name, target))
    saved, added = [], []
    try:
        if stale:
            old = Path(tempfile.mkdtemp(prefix="backup-", dir=root))
            for name, dest in stale:
                backup = old / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                dest.rename(backup)
                saved.append((backup, dest))
        for source, dest in todo:
            source.rename(dest)
            added.append((source, dest))
    except OSError:
        for source, dest in reversed(added):
            dest.rename(source)
        for previous, dest in reversed(saved):
            previous.rename(dest)
        raise


def install(paths, folder, report=None, *, initial=0):
    root = store.safe_location(folder / "GameSub")
    cache = store.safe_location(folder.parent / ".downloads")
    doc = read_json(store.safe_location(root / "resources.json"), {})
    rows = doc.get("resources", []) if isinstance(doc, dict) else []
    known = {r.get("id"):r.get("revision") for r in rows if isinstance(r,dict)}
    if any(known.get(key) != bank["revision"] for key, bank in BANKS.items()):
        raise ValueError("当前字幕库版本不同，已保留原文件。请在 FishSub 中检查。")
    wanted = missing(folder)
    total = initial + size(wanted)
    done = initial
    for key in wanted:
        bank = BANKS[key]
        parts = bank["parts"]
        required = sum(v[0] for v in bank["files"].values()) + (64 << 20)
        for _, count, checksum, _ in parts:
            local = store.safe_location(cache / (checksum + ".part"))
            required += count - min(count, local.stat().st_size if store.ordinary(local) else 0)
        if shutil.disk_usage(root).free < required:
            raise ValueError(f"字幕所在磁盘空间不足，请预留 {required / (1<<30):.1f} GB 后重试。")
        completed = []
        with tempfile.TemporaryDirectory(prefix=".club-subs-", dir=root) as tmp:
            stage = Path(tmp)
            for name, count, checksum, entries in parts:
                def progress(phase, received, _size, provider):
                    if report:
                        report(phase, done + received, total, provider)
                spec = packages.Package(name, count, checksum, {})
                part = packages.fetch_archive(paths, spec, cache, report=progress)
                if not packages.matches(part, (count, checksum)):
                    raise ValueError("字幕分包不完整，点击重试可继续。")
                try:
                    _unpack(part, entries, stage, bank)
                except BadZipFile as exc:
                    raise ValueError("字幕分包损坏，请重新下载。") from exc
                done += count
                completed.append(part)
                if report:
                    report("downloading", done, total, "CNB")
            _commit(root, stage, bank)
        available = [r for r in rows if isinstance(r,dict) and r.get("id") in BANKS
                     and _present(root, BANKS[r["id"]])]
        atomic_bytes(store.safe_location(root / "resources.available.json"),
                     store.canonical(dict(doc, resources=available)))
        for part in completed:
            part.unlink(missing_ok=True)
    if report:
        report("applying", total, total, "CNB")
