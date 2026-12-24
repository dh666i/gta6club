"""Reversible changes to the player's cache location and native Windows driver blobs."""
import hashlib
import json
import os
import re
import shutil
import stat
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .library import Library, _CATEGORIES, _PIPELINE_FILES
from .paths import atomic_bytes, read_json, update_json
from .runtime import _pipeline_dir, game_running

_BLOB = re.compile(r"blobs-windows-v1-[a-f0-9]{64}-[a-f0-9]{16}-(?:plain|pix)", re.I)
_SHARD = re.compile(r"[0-9a-f]{2}")
_SHADER = re.compile(r"[0-9a-f]{62}")
_BLOB_FILE = re.compile(r"[0-9a-f]{30}")
_ID = re.compile(r"[a-f0-9]{32}")
_MARK = b"GTA6Club cache maintenance v1\n"
_MOVE_STATES = {"queued", "scanning", "copying", "verifying", "switching"}
_MB = 1024 * 1024


def _json(path, value):
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _linked(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _regular_path(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("请选择绝对目录。")
    for part in (*reversed(path.parents), path):
        try:
            st = part.lstat()
        except FileNotFoundError:
            break
        if _linked(st):
            raise ValueError("缓存操作不接受符号链接、目录联接或重解析点：" + str(part))
    return path


def _ignore_maintenance(snapshot, root, containers):
    dirs, files = snapshot
    held={p.relative_to(root).as_posix() for p in containers if root in p.parents}
    def managed(name):
        return (any(name==base or name.startswith(base+"/") for base in held)
                or "/" not in name and re.fullmatch(r"\.gta6club-cache-[0-9a-f]{32}\.json",name))
    return {n for n in dirs if not managed(n)}, {n:s for n,s in files.items() if not managed(n)}


def _overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def _inventory(root, stop=lambda: None, file_ids=False):
    """Identify every regular file and directory without traversing reparse points."""
    _regular_path(root)
    if not root.is_dir():
        raise ValueError("缓存目录不存在：" + str(root))
    pending = [root]
    dirs, files = [], {}
    while pending:
        stop()
        current = pending.pop()
        with os.scandir(current) as entries:
            for entry in entries:
                stop()
                rel = Path(entry.path).relative_to(root).as_posix()
                st = entry.stat(follow_symlinks=False)
                if _linked(st):
                    raise ValueError("缓存含有链接或重解析点：" + rel)
                if stat.S_ISDIR(st.st_mode):
                    dirs.append(rel)
                    pending.append(Path(entry.path))
                elif stat.S_ISREG(st.st_mode):
                    if file_ids and not st.st_ino:
                        # Windows DirEntry shortcuts can report file index zero.
                        # Use the actual NTFS identity for cleanup manifests.
                        st = Path(entry.path).lstat()
                    files[rel] = (st.st_size, st.st_mtime_ns, st.st_ino)
                else:
                    raise ValueError("缓存中存在特殊文件：" + rel)
    return set(dirs), files


def _cache_file(name):
    parts = name.lower().split("/")
    if parts[0] in ("larp", "larp-amd", "darner", "vodka", "kelvaroq"):
        parts = parts[1:]
    if len(parts) > 1:
        return parts[0] in _CATEGORIES
    return bool(parts and parts[0] in _PIPELINE_FILES | {"known-pipelines.bin", "known-shaders.bin", "translator.txt"})


def _release_originals(source, target, files, protected):
    # A successful switch must survive partial cleanup. Never recurse-delete
    # a player's directory or follow a link substituted during the transfer.
    released = skipped = 0
    emptied = set()
    for name, signature in files.items():
        if not _cache_file(name) or any(p in (source / name).parents for p in protected):
            skipped += 1
            continue
        try:
            old, new = _regular_path(source / name), _regular_path(target / name)
            before = old.lstat()
            if (not stat.S_ISREG(before.st_mode) or not new.is_file() or
                    (before.st_size, before.st_mtime_ns) != signature[:2] or
                    _hash_file(old, lambda _: None) != _hash_file(new, lambda _: None)):
                skipped += 1
                continue
            after = _regular_path(old).lstat()
            if (before.st_ino, before.st_mtime_ns, before.st_size) != (after.st_ino, after.st_mtime_ns, after.st_size):
                skipped += 1
                continue
            old.unlink()
            released += signature[0]
            for directory in old.parents:
                if directory == source:
                    break
                emptied.add(directory)
        except (ValueError, OSError):
            skipped += 1
    # Remove only newly emptied cache subfolders. Leaving an empty engine
    # skeleton would prevent moving back into the default directory later.
    for directory in sorted(emptied, key=lambda p: len(p.parts), reverse=True):
        try:
            _regular_path(directory).rmdir()
        except (OSError, ValueError):
            pass
    return released, skipped


def _copy_one(source, dest, progress):
    digest = hashlib.sha256()
    with source.open("rb") as inp, dest.open("xb") as out:
        for chunk in iter(lambda: inp.read(_MB), b""):
            out.write(chunk)
            digest.update(chunk)
            progress(len(chunk))
    shutil.copystat(source, dest, follow_symlinks=False)
    return digest.digest()


def _hash_file(path, progress):
    digest = hashlib.sha256()
    with path.open("rb") as inp:
        for chunk in iter(lambda: inp.read(_MB), b""):
            digest.update(chunk)
            progress(len(chunk))
    return digest.digest()


@contextmanager
def _job_lock(path, create):
    if not create and not path.exists():
        yield
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b" if create else "r+b") as f:
        if f.seek(0, 2) == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BlockingIOError("缓存迁移任务正在运行。") from exc
        yield


class _Cancelled(Exception):
    pass


class CacheTools:
    def __init__(self, paths):
        self.paths = paths
        self.state_dir = paths.local / "cache-maintenance"
        self.record = self.state_dir / "migration.json"
        self.task_lock = self.state_dir / "migration.lock"
        self._thread = None
        self._cancel = threading.Event()
        self._mutex = threading.RLock()

    def _source(self):
        cfg = read_json(self.paths.config_json, {}).get("cache_dir")
        return _regular_path(self.paths.cache_base), cfg

    def _driver_dirs(self, pipeline):
        _regular_path(pipeline)
        if not pipeline.is_dir():
            return []
        found = []
        for p in pipeline.iterdir():
            if _BLOB.fullmatch(p.name):
                _regular_path(p)
                if not p.is_dir():
                    raise ValueError("驱动缓存名称被普通文件占用：" + p.name)
                found.append(p.name)
        return sorted(found)

    def _bin(self, record):
        ident = record["id"]
        if not _ID.fullmatch(ident) or not isinstance(record.get("pipeline"), str):
            raise ValueError("驱动缓存隔离记录无效。")
        pipeline = _regular_path(Path(record["pipeline"]))
        folder = ".gta6club-shader-backups" if record.get("kind") == "shaders" else ".gta6club-driver-backups"
        return pipeline, pipeline.parent / folder / ident

    def _bin_files(self):
        return self.state_dir.glob("driver-*.json")

    def _driver_records(self):
        rows = []
        for p in self._bin_files():
            record = read_json(p, {})
            if not _ID.fullmatch(record.get("id", "")) or p.name != "driver-" + record["id"] + ".json":
                raise ValueError("驱动缓存备份索引无效。")
            if record.get("kind","driver") not in {"driver","shaders"}:
                raise ValueError("缓存备份类型无效。")
            naming = _SHARD if record.get("kind") == "shaders" else _BLOB
            names = record.get("names")
            if (not isinstance(names,list) or not names or any(not isinstance(n,str) or not naming.fullmatch(n) for n in names)
                    or len(set(names)) != len(names)):
                raise ValueError("驱动缓存备份目录无效。")
            self._bin(record)
            rows.append(record)
        return rows

    def _rollback_driver(self, rec, restore):
        pipeline, bin_dir = self._bin(rec)
        _regular_path(bin_dir)
        if not bin_dir.exists() and not restore:
            if all((pipeline / n).is_dir() for n in rec["names"]):
                return
        if not (bin_dir / "owner").is_file() or (bin_dir / "owner").read_bytes() != _MARK:
            raise ValueError("驱动缓存隔离目录标记无效。")
        for name in reversed(rec["names"]):
            old, new = (pipeline / name, bin_dir / name) if restore else (bin_dir / name, pipeline / name)
            for p in (old, new):
                _regular_path(p)
            if old.exists() and new.exists():
                raise ValueError("有新的同名驱动缓存，请保留并另行处理：" + str(old))
            if old.exists():
                old.rename(new)
            elif not new.exists():
                raise ValueError("有一份驱动缓存已移动：" + name)

    def _repair_drivers(self):
        for rec in self._driver_records():
            if rec["state"] not in {"separating", "restoring"}:
                continue
            restoring = rec["state"] == "restoring"
            self._rollback_driver(rec, restoring)
            rec["state"] = "quarantined" if restoring else "restored"
            _json(self.state_dir / ("driver-" + rec["id"] + ".json"), rec)

    @staticmethod
    def _shards(root, validate):
        _regular_path(root)
        if not root.is_dir():
            return []
        names = []
        for path in root.iterdir():
            if not _SHARD.fullmatch(path.name):
                continue
            _regular_path(path)
            if not path.is_dir():
                continue
            if validate:
                # Upstream ContentCache uses the first 2 hex digits of the
                # BLAKE3 key for the shard and the remaining 62 as filename.
                # Keep a whole mixed-content shard in place.
                with os.scandir(path) as entries:
                    if not all(_SHADER.fullmatch(e.name) and e.is_file(follow_symlinks=False) for e in entries):
                        continue
                if next(path.iterdir(),None) is None:
                    continue
            names.append(path.name)
        return sorted(names)

    def clean_driver(self):
        return self._isolate("driver")

    def clean_shaders(self):
        return self._isolate("shaders")

    @staticmethod
    def _compiled_files(root, naming):
        if not _regular_path(root).is_dir():
            return
        for shard in sorted(root.iterdir()):
            if not _SHARD.fullmatch(shard.name) or not _regular_path(shard).is_dir():
                continue
            with os.scandir(shard) as entries:
                for entry in sorted(entries, key=lambda e: e.name):
                    if naming.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                        yield Path(entry.path)

    def _clear_plan(self):
        engine = self.paths.selected_engine
        root = _regular_path(self.paths.cache_dir)
        pipeline = _regular_path(_pipeline_dir(self.paths))
        protected = (self.paths.saves, self.paths.data_dir, self.paths.game_dir,
                     self.paths.backups, self.paths.bundle)
        for directory in (root, pipeline):
            if directory == directory.parent or any(p and _overlap(directory, p) for p in protected):
                raise ValueError("缓存目录与游戏、启动器或存档重叠，请先检查缓存位置。")
            if any(part.casefold() in (".gta6club-shader-backups", ".gta6club-driver-backups")
                   for part in directory.parts):
                raise ValueError("当前缓存目录指向备份，请先检查缓存位置。")
        for other, variant in (("larp", "nvidia"), ("larp", "amd"), ("darner", None), ("vodka", None), ("kelvaroq", None)):
            other_root = self.paths.cache_for_engine(other, variant)
            if other_root != root and (other_root == pipeline or other_root in pipeline.parents and other_root not in root.parents):
                raise ValueError("管线目录指向其他内核的缓存，请先检查缓存位置。")
        journals = _PIPELINE_FILES if engine == "larp" else {
            "known-pipelines.bin", "known-shaders.bin", "static-samplers.txt", "early-pipelines.txt", "slow-pipelines.txt"}
        targets = [pipeline / n for n in sorted(journals) if (pipeline / n).is_file()]
        targets.extend(self._compiled_files(root / "shaders", _SHADER))
        for group in self._driver_dirs(pipeline):
            manifest = pipeline / group / "warm-manifest-v1.bin"
            if manifest.is_file():
                targets.append(manifest)
            targets.extend(self._compiled_files(pipeline / group, _BLOB_FILE))
        digest = hashlib.sha256()
        digest.update(str((engine, root, pipeline)).encode("utf8"))
        files = {}
        size = 0
        for path in targets:
            info = path.lstat()
            if _linked(info) or not stat.S_ISREG(info.st_mode):
                raise ValueError("缓存中包含链接或特殊文件，请先核对。")
            mark = info.st_size, info.st_mtime_ns, info.st_ino
            digest.update(str((path, mark)).encode("utf8"))
            files[path] = mark
            if info.st_nlink <= 1:
                size += info.st_size
        return files, dict(files=len(files), bytes=size, path=str(root), pipeline=str(pipeline),
                           engine=engine, proof=digest.hexdigest())

    def clear_compiled(self, proof=None):
        """Two calls: preview and then revalidate the same files under both locks."""
        with Library(self.paths).launch_guard(), _job_lock(self.task_lock, True):
            self._repair_drivers()
            files, detail = self._clear_plan()
            if proof is None:
                return detail
            if not isinstance(proof, str) or proof != detail["proof"]:
                raise ValueError("编译缓存刚有变化，请重新确认清理范围。")
            removed = released = 0
            current = None
            emptied = set()
            for path, mark in files.items():
                try:
                    if current != path.parent:
                        current = _regular_path(path.parent)
                    info = path.lstat()
                    if (_linked(info) or not stat.S_ISREG(info.st_mode)
                            or (info.st_size, info.st_mtime_ns, info.st_ino) != mark):
                        continue
                    path.unlink()
                    removed += 1
                    if _BLOB_FILE.fullmatch(path.name) or _SHADER.fullmatch(path.name):
                        emptied.add(path.parent)
                        if _BLOB.fullmatch(path.parent.parent.name):
                            emptied.add(path.parent.parent)
                    elif path.name == "warm-manifest-v1.bin":
                        emptied.add(path.parent)
                    if info.st_nlink <= 1:
                        released += info.st_size
                except (OSError, ValueError):
                    continue
            for directory in sorted(emptied, key=lambda p: len(p.parts), reverse=True):
                try:
                    _regular_path(directory).rmdir()
                except (OSError, ValueError):
                    pass
            return dict(removed=removed, released=released, skipped=len(files) - removed)

    def _isolate(self, kind):
        with Library(self.paths).launch_guard():
            engine = self.paths.selected_engine
            if engine in ("darner", "vodka", "kelvaroq"):
                name = "VODKA" if engine == "vodka" else engine.capitalize()
                raise ValueError(f"请使用 {name} 的预编译功能。")
            self._repair_drivers()
            pipeline = _regular_path(self.paths.cache_dir / "shaders" if kind=="shaders" else _pipeline_dir(self.paths))
            names = self._shards(pipeline, True) if kind=="shaders" else self._driver_dirs(pipeline)
            if not names:
                raise ValueError("当前目录中没有可识别、可隔离的该类缓存。")
            size = 0
            contents = {}
            for name in names:
                dirs, files = _inventory(pipeline / name, file_ids=True)
                for directory in dirs:
                    contents[name+"/"+directory] = None
                contents[name] = None
                for rel, mark in files.items():
                    contents[name+"/"+rel] = list(mark)
                size += sum(f[0] for f in files.values())
            rec = {"id": uuid.uuid4().hex, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "state": "separating", "pipeline": str(pipeline), "names": names, "bytes": size, "kind":kind}
            _, bin_dir = self._bin(rec)
            _regular_path(bin_dir)
            bin_dir.mkdir(parents=True)
            atomic_bytes(bin_dir / "owner", _MARK)
            _json(self.state_dir / (rec["id"]+".contents.json"), contents)
            index = self.state_dir / ("driver-" + rec["id"] + ".json")
            _json(index, rec)
            try:
                for name in names:
                    (pipeline / name).rename(bin_dir / name)
                rec["state"] = "quarantined"
                _json(index, rec)
            except BaseException:
                self._rollback_driver(rec, False)
                rec["state"] = "restored"
                _json(index, rec)
                raise
        return self.status()

    def restore_driver(self, ident):
        if not isinstance(ident, str) or not _ID.fullmatch(ident):
            raise ValueError("请选择现有的驱动缓存备份。")
        with Library(self.paths).launch_guard():
            self._repair_drivers()
            entries = {r["id"]: r for r in self._driver_records()}
            rec = entries.get(ident)
            if not rec or rec["state"] != "quarantined":
                raise ValueError("所选驱动缓存已还原或不存在。")
            origin, bin_dir = self._bin(rec)
            pipeline = _regular_path(self.paths.cache_dir/"shaders" if rec.get("kind")=="shaders" else _pipeline_dir(self.paths))
            _regular_path(bin_dir)
            if not (bin_dir / "owner").is_file() or (bin_dir / "owner").read_bytes() != _MARK:
                raise ValueError("所选隔离目录的标记无效。")
            # The original root was retained after migration. Only restore this
            # group when that same pipeline folder is active again.
            if pipeline != origin:
                raise ValueError("当前目录与这份备份的来源不同，请先切回原缓存目录。")
            for n in rec["names"]:
                if (pipeline/n).exists():
                    raise ValueError("内核已生成同名缓存，请先隔离新缓存再还原旧版本。")
                _inventory(bin_dir / n)
            index = self.state_dir / ("driver-" + ident + ".json")
            rec["state"] = "restoring"
            _json(index, rec)
            try:
                for n in rec["names"]:
                    (bin_dir / n).rename(pipeline / n)
                rec["state"] = "restored"
                _json(index, rec)
            except BaseException:
                self._rollback_driver(rec, True)
                rec["state"] = "quarantined"
                _json(index, rec)
                raise
        return self.status()

    def _purge_view(self, ident):
        if not isinstance(ident,str) or not _ID.fullmatch(ident):
            raise ValueError("所选缓存备份无效。")
        rec = next((r for r in self._driver_records() if r["id"]==ident),None)
        if not rec or rec["state"] not in {"quarantined","purging"}:
            raise ValueError("该缓存备份已移除或还原。")
        _, folder = self._bin(rec)
        _regular_path(folder)
        if not (folder/"owner").is_file() or (folder/"owner").read_bytes()!=_MARK:
            raise ValueError("隔离目录的标记无效。")
        owned = read_json(self.state_dir/(ident+".contents.json"),None)
        if not isinstance(owned,dict):
            raise ValueError("此备份缺少逐文件归属清单，仅可还原。")
        dirs, files = _inventory(folder, file_ids=True)
        files.pop("owner",None)
        marks = {name:None for name in dirs}
        marks.update({n:list(f) for n,f in files.items()})
        allowed=set(rec["names"])
        if (not all(n.split("/",1)[0] in allowed and n in owned and owned[n]==mark for n,mark in marks.items())
                or rec["state"]=="quarantined" and set(marks)!=set(owned)):
            raise ValueError("缓存备份包含新文件或已发生变化，已阻止永久删除。")
        proof = hashlib.sha256(json.dumps([ident,marks],sort_keys=True,separators=(",",":")).encode()).hexdigest()
        detail={"id":ident,"path":str(folder),"kind":rec.get("kind","driver"),"groups":len(rec["names"]),
                "files":len(files),"bytes":sum(st[0] for st in files.values()),"proof":proof}
        return rec, folder, dirs, files, detail

    def preview_purge(self, ident):
        with Library(self.paths).launch_guard():
            return self._purge_view(ident)[-1]

    def purge_driver(self, ident, proof):
        with Library(self.paths).launch_guard():
            rec, folder, dirs, files, detail = self._purge_view(ident)
            if not isinstance(proof,str) or proof!=detail["proof"]:
                raise ValueError("备份的内容已变化。请重新预览并确认。")
            record = self.state_dir / ("driver-"+ident+".json")
            rec["state"] = "purging"
            _json(record,rec)
            # Unlink only explicitly inventoried files; rmdir fails closed if
            # another writer introduces a new file after the final preflight.
            for rel, original in files.items():
                path = _regular_path(folder / rel)
                st = path.lstat()
                if (st.st_size,st.st_mtime_ns,st.st_ino)!=original or not stat.S_ISREG(st.st_mode):
                    raise ValueError("备份文件已变化，已停止删除。")
                path.unlink()
            for rel in sorted(dirs,key=lambda n:n.count("/"),reverse=True):
                _regular_path(folder/rel).rmdir()
            rec["state"] = "purged"
            _json(record,rec)
            (folder/"owner").unlink()
            folder.rmdir()
            (self.state_dir/(ident+".contents.json")).unlink(missing_ok=True)
        return self.status()

    def _read_job(self):
        job = read_json(self.record, {})
        if not job:
            return {"state":"idle"}
        return job

    @staticmethod
    def _artifacts(job):
        if not isinstance(job.get("id"), str) or not _ID.fullmatch(job["id"]):
            raise ValueError("缓存迁移任务记录无效。")
        target = _regular_path(Path(job["target"]))
        folder = target.parent / (".gta6club-cache-" + job["id"])
        return folder, folder / "payload", target / (".gta6club-cache-" + job["id"] + ".json")

    def _recover_move(self, job):
        if job["state"] not in _MOVE_STATES:
            return job
        folder, payload, ready = self._artifacts(job)
        _regular_path(folder)
        source, _ = self._source()
        dest = Path(job["target"])
        if (folder / "owner").is_file() and (folder / "owner").read_bytes() == _MARK:
            # Never remove a path supplied by a manifest: only this job's
            # unique sibling with the owner marker can be incomplete scratch.
            _inventory(folder)
            shutil.rmtree(folder)
        installed = ready.is_file() and ready.read_bytes() == job["id"].encode("ascii")
        if source == dest and dest.is_dir():
            job.update(state="completed", detail="缓存目录已切换。")
            if installed:
                ready.unlink(missing_ok=True)
        elif installed:
            job.update(state="interrupted", detail="完整副本已保留在目标目录。再次选择该位置可校验并完成切换。")
        else:
            job.update(state="interrupted", detail="上次迁移中断，原目录继续使用。可重新选择目录。")
        _json(self.record, job)
        return job

    def _set(self, job, **updates):
        job.update(updates)
        _json(self.record, job)

    def _busy(self):
        if self._thread and self._thread.is_alive():
            return True
        if not self.task_lock.exists():
            return False
        try:
            with _job_lock(self.task_lock, False):
                return False
        except BlockingIOError:
            return True

    def status(self):
        with self._mutex:
            job = self._read_job()
            if job["state"] in _MOVE_STATES and not self._busy():
                try:
                    with _job_lock(self.task_lock, False):
                        job = self._recover_move(self._read_job())
                except BlockingIOError:
                    pass
        source, _ = self._source()
        pipeline = _regular_path(_pipeline_dir(self.paths))
        entries = self._driver_records()
        rebuild = self.paths.selected_engine == "larp"
        from .health import _disk
        return {"disk": _disk(source), "defaultRoot": str(self.paths.storage / "cache"),
                "source": str(source), "pipeline": str(pipeline), "customPipeline": self.paths.selected_engine != "kelvaroq" and pipeline != self.paths.cache_dir / "pipelines",
                "canRebuild": rebuild,
                "driverGroups": len(self._driver_dirs(pipeline)) if rebuild else 0,
                "shaderGroups": len(self._shards(self.paths.cache_dir/"shaders",False)) if rebuild else 0,
                "quarantinePending": any(r["state"] in {"restoring", "separating"} for r in entries),
                "backups": [{"id":r["id"],"created":r["created"],"bytes":r["bytes"],"groups":len(r["names"]),
                             "path":r["pipeline"],"kind":r.get("kind","driver"),"state":r["state"],
                             "purgeable":(self.state_dir/(r["id"]+".contents.json")).is_file(),
                             "current":Path(r["pipeline"]) == (self.paths.cache_dir/"shaders" if r.get("kind")=="shaders" else pipeline)}
                            for r in sorted(entries,key=lambda x:x["created"],reverse=True) if r["state"] in ("quarantined","purging")],
                "migration": job, "running": self._busy(), "gameRunning": game_running()}

    def preview(self, directory):
        from .health import _disk
        if not directory:
            raise ValueError("请选择目标缓存目录。")
        dest = _regular_path(Path(directory))
        source, _ = self._source()
        default = self.paths.storage / "cache"
        if dest == source:
            raise ValueError("该目录已在使用。")
        # Picking a disk or a populated folder creates a dedicated cache inside.
        known = ("larp", "larp-amd", "darner", "vodka", "kelvaroq", "pipelines", "shaders", "dstorage")
        if dest != default and (dest == dest.parent or (dest.is_dir() and next(dest.iterdir(), None)
                and not any((dest / name).is_dir() for name in known))):
            dest = _regular_path(dest / "GTA6Club-Cache")
        disk = _disk(dest)
        if not disk:
            raise ValueError("无法读取目标磁盘，请检查磁盘连接。")
        return {"path": str(dest), "source": str(source), "free": disk["free"],
                "canRelease": source.is_dir() and next(source.iterdir(), None) is not None}

    def migrate(self, directory, *, release=False, expected=None):
        if not isinstance(directory, (str, os.PathLike)):
            raise ValueError("请选择目标缓存目录。")
        dest = _regular_path(Path(directory))
        source, config = self._source()
        if expected is not None and expected != str(source):
            raise ValueError("缓存路径已变更，请重新选择。")
        if source.exists() and not source.is_dir():
            raise ValueError("原缓存路径被文件占用。")
        if source == dest:
            raise ValueError("该目录已在使用。")
        if dest == Path(dest.anchor) or dest.is_file():
            raise ValueError("请选择一项缓存文件夹。")
        resolved_dest = dest.resolve()
        canonical_source = source.resolve()
        if _overlap(canonical_source, resolved_dest):
            raise ValueError("新缓存目录必须独立于原缓存目录。")
        original_user = (self.paths.bundle, self.paths.local, self.paths.data_dir, self.paths.storage, self.paths.game_dir)
        if (canonical_source == Path(canonical_source.anchor)
                or any(p and (p.resolve()==canonical_source or canonical_source in p.resolve().parents)
                       for p in original_user)):
            raise ValueError("当前缓存位置与程序、用户配置或存档目录重叠，请先检查已选择的位置。")
        active_pipeline = _pipeline_dir(self.paths)
        if (any(p and _overlap(p.resolve(), resolved_dest) for p in original_user)
                and resolved_dest != (self.paths.storage / "cache").resolve()):
            raise ValueError("请选择独立于程序、配置、游戏与存档的目标目录。")
        if active_pipeline != self.paths.cache_dir / "pipelines" and _overlap(active_pipeline.resolve(), resolved_dest):
            raise ValueError("目标目录与自定义管线位置重叠。")
        if not dest.parent.is_dir():
            raise ValueError("目标目录的上一级必须存在。")
        if dest.is_dir() and next(dest.iterdir(),None):
            # A previous completed migration or a retained complete copy can
            # be selected again. Its bytes are compared; nothing is overwritten.
            recognized = any((dest/n).is_dir() for n in ("larp", "larp-amd", "darner", "vodka", "kelvaroq", "pipelines", "shaders", "dstorage"))
            if not recognized:
                raise ValueError("目标目录已有其他文件，请使用空目录。")
        if game_running():
            raise ValueError("请先退出游戏再迁移缓存。")
        with self._mutex:
            if self._busy():
                raise ValueError("已有缓存迁移正在进行。")
            job = {"id":uuid.uuid4().hex, "state":"queued", "source":str(source), "target":str(dest),
                   "engine":self.paths.selected_engine,
                   "configured":config, "release":release is True, "files":0, "totalBytes":0, "copiedBytes":0, "verifiedBytes":0,
                   "created":datetime.now(timezone.utc).isoformat(timespec="seconds"), "detail":"等待迁移"}
            self._cancel.clear()
            self._thread = threading.Thread(target=self._move_worker,args=(job,),daemon=True,name="club-cache-copy")
            self._thread.start()
        # The worker persists state after acquiring the OS lock. Avoid racing
        # with a stale previous status on the initiating button press.
        result=self.status()
        if result["running"] and result["migration"].get("id") != job["id"]:
            result["migration"] = dict(job)
        return result

    def cancel(self):
        with self._mutex:
            if not self._thread or not self._thread.is_alive():
                raise ValueError("本窗口没有正在运行的迁移。")
            self._cancel.set()
        return self.status()

    def _move_worker(self, job):
        try:
            with _job_lock(self.task_lock, True):
                try:
                    self._recover_move(self._read_job())
                    with Library(self.paths).launch_guard():
                        self._execute_move(job)
                except _Cancelled:
                    self._set(job,state="cancelled",detail="已取消，原缓存继续使用。")
                except (ValueError,OSError) as exc:
                    self._set(job,state="failed",detail=str(exc))
        except BlockingIOError:
            return

    def _execute_move(self, job):
        source, target = Path(job["source"]), Path(job["target"])
        stage, payload, ready = self._artifacts(job)
        if job.get("engine", self.paths.selected_engine) != self.paths.selected_engine:
            raise ValueError("已切换游戏内核，请重新选择要迁移的缓存目录。")
        if self._source() != (source, job["configured"]):
            raise ValueError("缓存位置已在其他窗口中改变，请重新选择。")
        last = time.monotonic()
        def checkpoint():
            nonlocal last
            if self._cancel.is_set():
                raise _Cancelled
            if time.monotonic()-last >= .4:
                if game_running():
                    raise ValueError("检测到外部游戏进程，已停止迁移。")
                _json(self.record,job)
                last = time.monotonic()
        def copied(count):
            job["copiedBytes"] += count
            checkpoint()
        def verified(count):
            job["verifiedBytes"] += count
            checkpoint()

        self._set(job,state="scanning",detail="扫描原缓存")
        source_snapshot = _inventory(source, checkpoint) if source.exists() else (set(), {})
        # Quarantined groups belong to their original physical location and
        # restore index; leave them there, even when the old root is retained.
        containers = [self._bin(row)[1].parent for row in self._driver_records()]
        dirs, files = _ignore_maintenance(source_snapshot, source, containers)
        job["totalBytes"]=sum(s[0] for s in files.values())
        job["files"]=len(files)
        existing=target.is_dir() and next(target.iterdir(),None) is not None
        if not existing and shutil.disk_usage(target.parent).free < job["totalBytes"]:
            raise ValueError("目标磁盘可用空间不足。")
        owned=False
        try:
            if existing:
                self._set(job,state="verifying",detail="校验现有目标目录")
                initial_target = _inventory(target,checkpoint)
                target_dirs,target_files=_ignore_maintenance(initial_target, target, containers)
                if dirs != target_dirs or set(files) != set(target_files):
                    raise ValueError("目标目录已包含不同缓存，请选用空目录。")
                work=target
            else:
                stage.mkdir()
                owned=True
                atomic_bytes(stage/"owner",_MARK)
                payload.mkdir()
                for name in sorted(dirs,key=lambda n:n.count("/")):
                    (payload/name).mkdir()
                work=payload
            self._set(job,state="verifying" if existing else "copying",detail="校验相同副本" if existing else "复制并校验缓存")
            for name,(length,_,_) in files.items():
                checkpoint()
                if existing:
                    expected=_hash_file(source / name,copied)
                else:
                    expected=_copy_one(source / name,work / name,copied)
                if (work/name).stat().st_size != length or _hash_file(work/name,verified)!=expected:
                    raise ValueError("缓存文件校验失败：" + name)
            current = _inventory(source, checkpoint) if source.exists() else (set(), {})
            if current != source_snapshot:
                raise ValueError("迁移期间原缓存已改变，请重试。")
            if existing and _inventory(target,checkpoint) != initial_target:
                raise ValueError("校验期间目标缓存已改变，原目录继续使用。")
            if self._source() != (source, job["configured"]) or game_running():
                raise ValueError("运行状态或缓存位置发生改变，已保留原目录。")
            checkpoint()
            self._set(job,state="switching",detail="切换缓存路径")
            if not existing:
                atomic_bytes(payload/ready.name,job["id"].encode("ascii"))
                if target.exists():
                    target.rmdir()  # Succeeds only for the user's empty destination.
                payload.rename(target)
            settings = {"cache_dir": str(target)}
            layout = self.paths.direct_cache_name(source)
            if layout == "larp":
                settings["direct_larp_cache"] = str(target)
            if layout in ("darner", "larp-amd", "vodka", "kelvaroq") or target.name.lower() in ("darner", "larp", "larp-amd", "vodka", "kelvaroq"):
                settings["cache_layout"] = {"path": str(target), "engine": layout or "collection"}
            elif read_json(self.paths.config_json, {}).get("cache_layout"):
                settings["cache_layout"] = None
            update_json(self.paths.config_json,settings)
            detail = "已设置新目录，下次编译将在这里保存。"
            if files:
                detail = "缓存已校验，原目录已保留。"
            if files and job.get("release"):
                # This runs with both the game launch guard and the migration lock held.
                self._set(job, detail="正在核对并清理原位置的编译缓存")
                protected = [self.paths.pipeline_for_engine("larp", v) for v in ("nvidia", "amd")]
                released, skipped = _release_originals(source, target, files, protected)
                job.update(releasedBytes=released, retainedFiles=skipped)
                detail = "已切换目录并清理原缓存。"
                if skipped:
                    detail = f"已切换目录，原位置保留了 {skipped} 个其他、已改变或正在使用的文件。"
            self._set(job, state="completed", detail=detail)
            if not existing:
                try:
                    ready.unlink(missing_ok=True)
                except OSError:
                    # The configuration change is already committed. This
                    # optional ownership marker is ignored by future checks.
                    pass
        finally:
            if owned and stage.exists() and (stage/"owner").is_file() and (stage/"owner").read_bytes()==_MARK:
                _inventory(stage)
                shutil.rmtree(stage)

