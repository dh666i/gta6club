"""Local save snapshots, shader-cache usage and LARP's measured frame rates."""
import hashlib
from functools import lru_cache
import json
import os
import re
import shutil
import stat
import tempfile
import time
import uuid
import zipfile
import zlib
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from .paths import atomic_bytes, read_json, update_json


_ID = re.compile(r"(manual|rollback|auto)-(\d{8}T\d{12}Z)-[a-f0-9]{12}")
_CATEGORIES = {"shaders": "着色器", "pipelines": "图形管线", "images": "游戏映像", "dstorage": "DirectStorage"}
_PIPELINE_FILES = {"created-pipelines.bin", "created-shaders.bin", "static-samplers.txt", "drawn-pipelines.txt", "quad-pipelines.txt"}
_GAME_FPS = re.compile(r"\bhost:\s*(\d+(?:\.\d+)?) fps,\s*[\d.]+ ms/frame", re.I)
_PRESENTS = re.compile(
    r"frame generation:\s*(\d+(?:\.\d+)?) successful swap-chain presents/sec"
    r"(?:,\s*including (\d+(?:\.\d+)?) generated frames/sec)?", re.I,
)
_SHOWN = re.compile(
    r"\blarp_gpu::dlssfg:\s*frame generation shown: (\d{1,6}(?:\.\d+)?) pictures/s "
    r"\((\d{1,9}) generated, (\d{1,9}) the title's, \d+ late and left out\)", re.I)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def frame_rates(line):
    """Only use presented pictures, independent of the requested multiplier."""
    legacy = _PRESENTS.search(line)
    if legacy:
        return float(legacy[1]), float(legacy[2]) if legacy[2] else None
    shown = _SHOWN.search(line)
    if shown:
        # LARP 1.4 gives the combined rate and the two counts in the same
        # sampling window. Late, discarded pictures are outside both counts.
        rate, generated, kept = float(shown[1]), int(shown[2]), int(shown[3])
        if generated + kept:
            return rate, round(rate * generated / (generated + kept), 1)


def _backup_name(value):
    if not isinstance(value, str) or len(value) > 48 or any(not ch.isprintable() for ch in value):
        raise ValueError("备份名称最多 48 个字，请使用单行文本。")
    return value.strip()


def _backup_note(value):
    if not isinstance(value, str) or len(value) > 120 or any(not ch.isprintable() for ch in value):
        raise ValueError("备注限 120 个字，请使用单行文本。")
    return value.strip()


def _backup_metadata(path):
    try:
        values = read_json(path, {})
    except (ValueError, RecursionError):
        return {}, True
    if path.name == "save-options.json" and type(values.get("enabled", False)) is not bool:
        return {}, True
    return values, False


def _save_metadata(path, changes):
    # Only repair invalid JSON when the player makes an edit. Preserve the
    # previous bytes first, even if the repaired file cannot be written.
    _, damaged = _backup_metadata(path)
    if not damaged:
        return update_json(path, changes)
    raw = path.read_bytes()
    previous = path.with_suffix("." + hashlib.sha256(raw).hexdigest()[:12] + ".bak")
    if not previous.exists():
        atomic_bytes(previous, raw)
    if previous.read_bytes() != raw or path.read_bytes() != raw:
        raise ValueError("备份信息发生变化，请刷新后重试。")
    atomic_bytes(path, json.dumps(changes, ensure_ascii=False, indent=2).encode("utf8"))
    return changes


@lru_cache(maxsize=512)
def _progress_time(path, size, modified_ns, inode):
    # Old and new archives both record the original write time of each save file.
    try:
        with zipfile.ZipFile(path) as archive:
            files, _, _ = _inspect_archive(archive)
            return _iso(max(row["mtime"] for row in files.values()) / 1e9)
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, OSError,
            RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
        return None


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def _link(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _tree(root):
    """Keep paths and metadata; the backup writer streams file contents separately."""
    files, dirs = {}, {}
    try:
        info = root.lstat()
    except FileNotFoundError:
        return files, dirs
    if _link(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError("存档位置必须是普通文件夹：" + str(root))
    pending = [root]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                path = Path(entry.path)
                rel = path.relative_to(root).as_posix()
                if not _safe_name(rel):
                    raise ValueError("存档文件名无法写入备份：" + rel)
                st = entry.stat(follow_symlinks=False)
                if _link(st):
                    raise ValueError("存档内有链接，无法完整备份：" + rel)
                if stat.S_ISDIR(st.st_mode):
                    dirs[rel] = st.st_mtime_ns
                    pending.append(path)
                elif stat.S_ISREG(st.st_mode):
                    files[rel] = (st.st_size, st.st_mtime_ns, st.st_ino)
                else:
                    raise ValueError("存档内有无法读取的特殊文件：" + rel)
    return files, dirs


def _stream(source, dest):
    digest = hashlib.sha256()
    size = 0
    for block in iter(lambda: source.read(1024 * 1024), b""):
        if dest is not None:
            dest.write(block)
        digest.update(block)
        size += len(block)
    return size, digest.hexdigest()


def _unchanged(root, snapshot):
    files, dirs = _tree(root)
    # NTFS can defer updating a parent's directory timestamp. File identity,
    # size, write time and the set of subdirectories track save changes.
    return files == snapshot[0] and dirs.keys() == snapshot[1].keys()


@contextmanager
def _operation_lock(local):
    """Serialize across launcher instances; the OS releases this lock on process exit."""
    local.mkdir(parents=True, exist_ok=True)
    with (local / "save-operation.lock").open("a+b") as handle:
        if handle.seek(0, 2) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("另一个存档操作正在进行，请稍候。") from exc
        yield


def _safe_name(name):
    if not isinstance(name, str) or not name or any(c in name for c in '\x00\\:<>"|?*'):
        return False
    return all(part and part not in {".", ".."} and part[-1] not in ". "
               and not PureWindowsPath(part).is_reserved()
               and all(ord(c) >= 32 for c in part) for part in name.split("/"))


def _inspect_archive(zf):
    """Use the same manifest checks for display, export, resume and restore."""
    try:
        infos = zf.infolist()
        members = {i.filename: i for i in infos}
        manifest_info = members.get("manifest.json")
        if (not manifest_info or manifest_info.file_size > 8 * 1024**2
                or manifest_info.compress_type != zipfile.ZIP_STORED or len(members) != len(infos)):
            raise ValueError("存档备份的目录或清单无效。")
        manifest = json.loads(zf.read(manifest_info))
        if manifest["format"] not in {"GTA6Club/saves/1", "LeonidaLauncher/saves/1"}:
            raise ValueError("无法识别此存档备份的格式。")
        files, dirs = manifest["files"], manifest["dirs"]
        if not isinstance(files, dict) or not files or not isinstance(dirs, dict):
            raise ValueError("存档备份的文件列表无效。")
        seen = set()
        for name in list(dirs) + list(files):
            if not _safe_name(name) or name.casefold() in seen:
                raise ValueError("存档备份包含非法或重复的文件名。")
            seen.add(name.casefold())
            parent = name.rpartition("/")[0]
            if parent and parent not in dirs:
                raise ValueError("存档备份的子目录记录不完整。")
        if set(members) != {"manifest.json"} | {"data/" + n for n in files}:
            raise ValueError("备份内容与清单不符。")
        for name, row in files.items():
            info = members["data/" + name]
            mode = (info.external_attr >> 16) & 0xFFFF
            if (not isinstance(row, dict) or stat.S_IFMT(mode) not in {0, stat.S_IFREG}
                    or info.external_attr & 0x400 or info.flag_bits & 1
                    or type(row["size"]) is not int or info.file_size != row["size"]
                    or not re.fullmatch(r"[a-f0-9]{64}", row["sha256"])):
                raise ValueError("存档文件类型、大小或校验值无效：" + name)
        mtimes = {**dirs, **{name: row["mtime"] for name, row in files.items()}}
        if any(type(ns) is not int for ns in mtimes.values()):
            raise ValueError("存档时间记录无效。")
        return files, dirs, mtimes
    except (AttributeError, KeyError, TypeError, UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("存档备份的清单已损坏。") from exc


@lru_cache(maxsize=16)
def _verified_fingerprint(path, size, modified_ns, inode):
    """Recognize an unchanged, verified backup without inflating it at every launch."""
    digest = hashlib.sha256()
    try:
        with zipfile.ZipFile(path) as zf:
            files, _, _ = _inspect_archive(zf)
            for name in sorted(files):
                with zf.open("data/" + name) as stream:
                    if _stream(stream, None) != (files[name]["size"], files[name]["sha256"]):
                        raise ValueError("备份文件校验失败：" + name)
                digest.update(name.encode("utf8") + b"\0")
                digest.update(bytes.fromhex(files[name]["sha256"]))
    except (RuntimeError, EOFError, zipfile.BadZipFile, zlib.error) as exc:
        raise ValueError("无法读取备份内容，请改用其他备份。") from exc
    return digest.hexdigest()


def _restore_data(archive, dest):
    """Only the verified staging directory can become live."""
    with zipfile.ZipFile(archive) as zf:
        files, dirs, mtimes = _inspect_archive(zf)
        needed = sum(row["size"] for row in files.values())
        if shutil.disk_usage(dest.parent).free < needed:
            raise ValueError("磁盘空间不足以解开此备份。")
        dest.mkdir()
        for name in sorted(dirs, key=lambda n: n.count("/")):
            (dest / name).mkdir()
        for name, row in files.items():
            with zf.open("data/" + name) as stream, (dest / name).open("xb") as out:
                if _stream(stream, out) != (row["size"], row["sha256"]):
                    raise ValueError("存档内容校验失败：" + name)
        for name in sorted(mtimes, key=lambda n: n.count("/"), reverse=True):
            os.utime(dest / name, ns=(mtimes[name], mtimes[name]))


def _require_idle(message="请先退出游戏并等待内核任务结束，再操作存档。"):
    from .runtime import game_running
    if game_running():
        raise ValueError(message)


class Library:
    def __init__(self, paths):
        self.paths = paths
        self._cache_stat = None

    def _transaction(self):
        legacy = self.paths.saves.with_name(".leonida-restore-" + self.paths.saves.name)
        return legacy if legacy.exists() else self.paths.saves.with_name(".gta6club-restore-" + self.paths.saves.name)

    def _recover(self, tx):
        if not tx.exists():
            return
        marker = tx / "owner"
        if (_link(tx.lstat()) or not marker.is_file() or _link(marker.lstat())
                or marker.read_bytes() not in {b"GTA6Club/saves/1", b"LeonidaLauncher/saves/1"}):
            raise ValueError("存档还原临时目录被其他文件占用：" + str(tx))
        root, previous, incoming = self.paths.saves, tx / "previous", tx / "incoming"
        if previous.exists():
            if _link(previous.lstat()) or not previous.is_dir():
                raise ValueError("原存档副本的位置已改变，请检查：" + str(previous))
            if not root.exists():
                previous.rename(root)
            elif incoming.exists():
                raise ValueError("存档还原期间游戏目录发生变化，已保留两个副本：" + str(tx))
        shutil.rmtree(tx)

    def _backups(self, labels):
        result = []
        for path in self.paths.backups.glob("*.zip"):
            match = _ID.fullmatch(path.stem)
            if not match:
                continue
            kind, stamp = match.groups()
            try:
                st = path.lstat()
                if _link(st) or not stat.S_ISREG(st.st_mode):
                    continue
                created = datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
            except (FileNotFoundError, ValueError):
                continue
            label = labels.get(path.stem)
            if not isinstance(label, dict):
                label = {}
            name = label.get("name") if isinstance(label.get("name"), str) else ""
            note = label.get("note") if isinstance(label.get("note"), str) else ""
            try:
                context = read_json(path.with_suffix(".context.json"), {})
            except (OSError, ValueError):
                context = {}
            result.append({"context":context, "id": path.stem, "name": name or {"rollback":"还原前备份","auto":"启动前备份","manual":"手动备份"}[kind],
                           "customName": name, "pinned": label.get("pinned") is True,
                           "note": note, "imported": label.get("imported") is True,
                           "progressAt": _progress_time(path, st.st_size, st.st_mtime_ns, st.st_ino),
                           "kind": kind, "created": created.isoformat(), "bytes": st.st_size})
        return sorted(result, key=lambda item: (item["pinned"], item["progressAt"] or "", item["created"]), reverse=True)

    def edit_backup(self, backup_id, *, name=None, pinned=None, note=None):
        if not isinstance(backup_id, str) or not _ID.fullmatch(backup_id):
            raise ValueError("请选择有效的备份。")
        if pinned is not None and type(pinned) is not bool:
            raise ValueError("置顶状态无效。")
        with _operation_lock(self.paths.local):
            archive = self.paths.backups / (backup_id + ".zip")
            if not archive.is_file() or _link(archive.lstat()):
                raise ValueError("找不到这份备份，请刷新列表。")
            file = self.paths.backups / "labels.json"
            item = _backup_metadata(file)[0].get(backup_id)
            label = item.copy() if isinstance(item, dict) else {}
            if name is not None:
                label["name"] = _backup_name(name)
            if note is not None:
                label["note"] = _backup_note(note)
            if pinned is not None:
                label["pinned"] = pinned
            _save_metadata(file, {backup_id: label})
        return self.saves()

    @contextmanager
    def launch_guard(self, checkpoint=False):
        """Hold the same operation lock as save restore until the kernel process exists."""
        with _operation_lock(self.paths.local):
            _require_idle("已有游戏或其他任务正在运行。")
            self._recover(self._transaction())
            if checkpoint:
                self._checkpoint()
            yield

    def set_auto_backup(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("自动备份开关需要布尔值。")
        with _operation_lock(self.paths.local):
            _save_metadata(self.paths.local / "save-options.json", {"enabled":enabled})
        return self.saves()

    def _checkpoint(self, after=False):
        from . import continuity
        settings=self.paths.local / "save-options.json"
        opts, damaged = _backup_metadata(settings)
        if damaged:
            raise ValueError("自动备份设置已损坏，请在「本地存档」重新设置启动前自动备份。")
        if not after and not opts.get("enabled"):return
        root=self.paths.saves
        snapshot=_tree(root)
        if not continuity.healthy(self.paths,snapshot) or not snapshot[0]:return
        digest=hashlib.sha256()
        for name in sorted(snapshot[0]):
            digest.update(name.encode("utf8")+b"\0")
            with (root/name).open("rb") as file:
                contents=hashlib.sha256()
                for block in iter(lambda:file.read(1024*1024),b""):contents.update(block)
            digest.update(contents.digest())
        if not _unchanged(root,snapshot):
            raise ValueError("进度正在写入，请稍后再启动。")
        last=opts.get("lastBackup","")
        if opts.get("fingerprint")==digest.hexdigest() and isinstance(last,str) and _ID.fullmatch(last):
            archive = self.paths.backups / (last + ".zip")
            try:
                st = archive.lstat()
                if (not _link(st) and stat.S_ISREG(st.st_mode)
                        and _verified_fingerprint(archive, st.st_size, st.st_mtime_ns, st.st_ino) == digest.hexdigest()):
                    continuity.checkpoint(self.paths,last,snapshot)
                    return
            except (OSError, ValueError):
                pass
        identifier=self._write_backup(root,snapshot,"auto")
        update_json(settings,{"lastBackup":identifier,"fingerprint":digest.hexdigest()})
        continuity.checkpoint(self.paths,identifier,snapshot)

    def recover_pending(self):
        tx = self._transaction()
        if tx.exists():
            with _operation_lock(self.paths.local):
                _require_idle()
                self._recover(tx)

    def saves(self, *, summary=False):
        root = self.paths.saves
        self.recover_pending()
        files, _ = _tree(root)
        rows, slots = [], {}
        for rel, (size, ns, _) in files.items():
            modified = _iso(ns / 1e9)
            parts = rel.split("/")
            rows.append({"name": parts[-1], "path": rel, "bytes": size, "modified": modified})
            # Each XGameSave container contains version directories (e.g. SARC0000~.../v7/0).
            slot = next((i for i, part in enumerate(parts[:-1]) if re.fullmatch(r"v\d+", part)), None)
            container = "/".join(parts[:slot]) if slot else "/".join(parts[:-1])
            item = slots.setdefault(container, {"id": container, "name": container.rsplit("/", 1)[-1].split("~")[0]
                                               or "本地存档", "count": 0, "bytes": 0, "modified": modified})
            item["count"] += 1
            item["bytes"] += size
            item["modified"] = max(item["modified"], modified)
        result = dict(slots=sorted(slots.values(), key=lambda s: s["modified"], reverse=True),
                      count=len(rows), bytes=sum(f["bytes"] for f in rows),
                      latest=max((f["modified"] for f in rows), default=None))
        if summary:
            return result
        rows.sort(key=lambda r: r["path"])
        labels, label_error = _backup_metadata(self.paths.backups / "labels.json")
        options, auto_error = _backup_metadata(self.paths.local / "save-options.json")
        return dict(result, path=str(root), files=rows, backupPath=str(self.paths.backups),
                    backups=self._backups(labels), labelsDamaged=label_error, autoDamaged=auto_error,
                    autoBackup=options.get("enabled") is True)

    def _write_backup(self, root, snapshot, kind):
        dest = self.paths.backups
        if dest.resolve() == root.resolve() or root.resolve() in dest.resolve().parents:
            raise ValueError("备份目录必须位于存档目录之外。")
        dest.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        backup_id = kind + "-" + stamp + "-" + uuid.uuid4().hex[:12]
        path = dest / (backup_id + ".zip")
        files, dirs = snapshot
        with tempfile.NamedTemporaryFile(dir=dest, suffix=".partial", delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            with zipfile.ZipFile(pending, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as zf:
                manifest_files = {}
                for name, (size, ns, _) in sorted(files.items()):
                    with (root / name).open("rb") as src, zf.open("data/" + name, "w", force_zip64=True) as out:
                        written, sha = _stream(src, out)
                    if written != size:
                        raise ValueError("存档正在写入，请稍后重试。")
                    manifest_files[name] = {"size": written, "mtime": ns, "sha256": sha}
                manifest = {"format": "GTA6Club/saves/1", "files": manifest_files, "dirs": dirs}
                zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False).encode(), zipfile.ZIP_STORED)
            if not _unchanged(root, snapshot):
                raise ValueError("备份期间存档发生了变化，请稍后重试。")
            with zipfile.ZipFile(pending) as check:
                if check.testzip() is not None:
                    raise ValueError("新备份未通过完整性校验。")
            os.replace(pending, path)
            from .player_tools import capture_backup
            capture_backup(self.paths, backup_id)
            return backup_id
        finally:
            pending.unlink(missing_ok=True)

    def create_backup(self, name="", note="", *, if_present=False):
        name = _backup_name(name)
        note = _backup_note(note)
        with _operation_lock(self.paths.local):
            _require_idle()
            self._recover(self._transaction())
            snapshot = _tree(self.paths.saves)
            if not snapshot[0]:
                if if_present:
                    return None
                raise ValueError("当前存档目录内还没有文件。")
            backup_id = self._write_backup(self.paths.saves, snapshot, "manual")
            if name or note:
                try:
                    _save_metadata(self.paths.backups / "labels.json", {backup_id: {"name": name, "note": note}})
                except (OSError, ValueError):
                    (self.paths.backups / (backup_id + ".zip")).unlink()
                    raise
        return {**self.saves(), "backupId": backup_id}

    def restore_preview(self, backup_id):
        if not isinstance(backup_id,str) or not _ID.fullmatch(backup_id):
            raise ValueError("请选择一份备份。")
        archive=self.paths.backups/(backup_id+".zip")
        if not archive.is_file() or _link(archive.lstat()):
            raise ValueError("备份已移动。")
        with _operation_lock(self.paths.local):
            _require_idle()
            files=_tree(self.paths.saves)[0]
            try:
                with tempfile.TemporaryDirectory(dir=self.paths.local) as scratch:
                    incoming=Path(scratch)/"incoming"
                    _restore_data(archive,incoming)
                    other=_tree(incoming)[0]
                    def digest(file):
                        with file.open("rb") as stream:
                            h=hashlib.sha256()
                            for block in iter(lambda:stream.read(1<<20),b""):
                                h.update(block)
                            return h.digest()
                    diff=sorted(n for n in files.keys() & other.keys()
                                if digest(self.paths.saves/n)!=digest(incoming/n))
                    return dict(changed=len(diff),added=len(other.keys()-files.keys()),
                                removed=len(files.keys()-other.keys()),sample=diff[:3])
            except (zipfile.BadZipFile,RuntimeError,EOFError,OverflowError,zlib.error) as exc:
                raise ValueError("备份完整性校验失败。") from exc

    def restore_backup(self, backup_id):
        if not isinstance(backup_id, str) or not _ID.fullmatch(backup_id):
            raise ValueError("请选择列表中的存档备份。")
        archive = self.paths.backups / (backup_id + ".zip")
        if not archive.is_file() or _link(archive.lstat()):
            raise ValueError("所选备份已移动或无法读取。")
        root, tx = self.paths.saves, self._transaction()
        with _operation_lock(self.paths.local):
            _require_idle()
            self._recover(tx)
            root.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".gta6club-stage-", dir=root.parent) as scratch:
                # Mark before publishing the transaction directory, so an interrupted move is recoverable.
                prepared = Path(scratch) / "transaction"
                prepared.mkdir()
                (prepared / "owner").write_bytes(b"GTA6Club/saves/1")
                try:
                    _restore_data(archive, prepared / "incoming")
                except (zipfile.BadZipFile, RuntimeError, EOFError, OverflowError, zlib.error) as exc:
                    raise ValueError("无法校验或还原所选存档备份。") from exc
                snapshot = _tree(root)
                rollback_id = self._write_backup(root, snapshot, "rollback") if snapshot[0] else None
                _require_idle()
                prepared.rename(tx)
                try:
                    if root.exists():
                        root.rename(tx / "previous")
                        if not _unchanged(tx / "previous", snapshot):
                            raise ValueError("存档在还原前发生了变化，已保留当前进度。")
                    (tx / "incoming").rename(root)
                finally:
                    self._recover(tx)
        return {**self.saves(), "restoredId": backup_id, "rollbackId": rollback_id}

    def cache(self, refresh=False):
        root = self.paths.cache_dir
        pipeline = root / "pipelines"
        if hasattr(self.paths, "pipeline_for_engine"):
            pipeline = self.paths.pipeline_for_engine(self.paths.selected_engine, self.paths.selected_larp_variant)
        identity = (root, pipeline)
        now = time.monotonic()
        if not refresh and self._cache_stat and self._cache_stat[0] == identity and now < self._cache_stat[1]:
            return self._cache_stat[2]
        categories = {k: {"id": k, "name": name, "count": 0, "bytes": 0} for k, name in _CATEGORIES.items()}
        # A copied Hub cache can contain an extra engine/cache folder; the
        # runtime only loads this engine's direct shaders and selected pipelines.
        isolated = {"cache", "larp", "larp-amd", "darner", "vodka", "kelvaroq", "victory", ".gta6club-shader-backups", ".gta6club-driver-backups"}
        incomplete = False
        folders = [(root, None)] if root.is_dir() and not _link(root.lstat()) else []
        separate = pipeline != root / "pipelines"
        if separate and pipeline.is_dir() and not _link(pipeline.lstat()):
            folders.append((pipeline, "pipelines"))
        while folders:
            folder, category = folders.pop()
            try:
                with os.scandir(folder) as entries:
                    for entry in entries:
                        name = entry.name.lower()
                        if ((folder in (root, pipeline) and name in isolated)
                                or name.startswith(".club-import-")):
                            continue
                        if separate and folder == pipeline:
                            # A custom pipeline location may also contain the cache
                            # root or unrelated player files. Count engine artifacts once.
                            artifact = (name in _PIPELINE_FILES or name.startswith("blobs-") or
                                        self.paths.selected_engine == "kelvaroq" and name != "precompile-progress.json")
                            if (category == "pipelines") != artifact:
                                continue
                        if separate and category != "pipelines":
                            if (folder == root and name == "pipelines") or Path(entry.path) == pipeline:
                                continue
                        try:
                            st = entry.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        if _link(st):
                            continue
                        ident = category or (entry.name.lower() if stat.S_ISDIR(st.st_mode) else "other")
                        item = categories.setdefault(ident, {"id": ident, "name": entry.name if ident != "other"
                                                              else "其他", "count": 0, "bytes": 0})
                        if stat.S_ISDIR(st.st_mode):
                            folders.append((Path(entry.path), ident))
                        elif stat.S_ISREG(st.st_mode):
                            item["count"] += 1
                            item["bytes"] += st.st_size
            except OSError:
                incomplete = True
        rows = list(categories.values())
        compiled = (categories["shaders"], categories["pipelines"])
        result = {"path": str(root), "pipeline": str(pipeline), "count": sum(r["count"] for r in rows), "bytes": sum(r["bytes"] for r in rows),
                  "compiledCount": sum(r["count"] for r in compiled), "compiledBytes": sum(r["bytes"] for r in compiled),
                  "categories": rows, "incomplete": incomplete}
        self._cache_stat = (identity, now + 15.0, result)
        return result

    def log_page(self, filename, before=None, limit=10):
        """Read preceding log entries without copying a whole session through the UI bridge."""
        if (not isinstance(filename, str) or len(filename) > 220 or
                not re.fullmatch(r"(?:(?:darner|vodka|kelvaroq)-)?game-[\w.-]+\.log", filename, re.I)):
            raise ValueError("请选择 Club 的游玩日志。")
        if type(limit) is not int or not 1 <= limit <= 100 or (before is not None and (type(before) is not int or before < 0)):
            raise ValueError("日志分页参数无效。")
        path = self.paths.local / "logs" / filename
        if not path.is_file() or _link(path.lstat()) or _link(path.parent.lstat()):
            raise ValueError("这份日志已移动，请刷新后再试。")
        with path.open("rb") as stream:
            head = stream.read(3)
            codec = "utf-16-le" if head.startswith(b"\xff\xfe") else "utf-16-be" if head.startswith(b"\xfe\xff") else "utf-8"
            start = 2 if codec.startswith("utf-16") else 3 if head == b"\xef\xbb\xbf" else 0
            unit = 2 if codec.startswith("utf-16") else 1
            size = stream.seek(0, 2)
            end = size if before is None else min(before, size)
            if unit == 2:
                end -= end % 2
            sep = "\n".encode(codec)
            # A byte-offset continuation also bounds malformed multi-megabyte lines.
            width = max(16384, 96 * 1024 // limit)
            scan_start = max(start, end-width*limit)
            scan_start += (scan_start-start) % unit
            stream.seek(scan_start)
            block = stream.read(max(0, end-scan_start))
        entries = []
        pos = len(block)
        while pos > 0 and len(entries) < limit:
            if block[max(0,pos-unit):pos] == sep:
                pos -= unit
            floor = max(0, pos-width)
            first = block.rfind(sep, floor, pos)
            while first >= 0 and first % unit:
                first = block.rfind(sep, floor, first)
            first = first+unit if first >= 0 else floor
            raw = block[first:pos]
            pos = first
            if raw:
                line = _ANSI.sub("", raw.decode(codec, errors="replace")).rstrip("\r")
                if line.strip():
                    entries.append(line)
        if scan_start == start and not block[:pos].decode(codec, errors="replace").strip():
            pos = 0
        cursor = scan_start + pos
        return {"file": filename, "rows": entries, "older": cursor if cursor > start else None}

    def diagnostics(self):
        src = self.paths.local / "logs"
        logs = [p for pattern in ("game-*.log", "darner-game-*.log", "vodka-game-*.log", "kelvaroq-game-*.log") for p in src.glob(pattern) if p.is_file()]
        log = max(logs, key=lambda p: p.stat().st_mtime_ns, default=None)
        engine = {"darner": "Darner", "vodka": "VODKA", "kelvaroq": "Kelvaroq"}.get(log.name.split("-")[0], "LARP") if log else "LARP"
        result = {"logPath": str(log) if log else None, "gameFps": None, "presentFps": None,
                  "generatedFps": None, "updated": None, "backend": None, "tail": []}
        if not log:
            return result
        result["updated"] = _iso(log.stat().st_mtime)
        with log.open("rb") as stream:
            head = stream.read(64 * 1024)
            size = stream.seek(0, 2)
            start = max(len(head), size - 1024 * 1024)
            start += start % 2
            stream.seek(start)
            rest = stream.read(1024 * 1024)
        encoding = "utf-16le" if head.startswith(b"\xff\xfe") else "utf-16be" if head.startswith(b"\xfe\xff") else "utf-8"
        if start <= len(head):
            lines = (head + rest).decode(encoding, errors="replace").splitlines()
        else:
            lines = head.decode(encoding, errors="replace").splitlines() + rest.decode(encoding, errors="replace").splitlines()[1:]
        tail = deque(maxlen=30)
        for line in lines:
            line = _ANSI.sub("", line).strip()
            if not line:
                continue
            tail.append(line[:1000])
            if "Streamline: our swap chain is Streamline" in line:
                result["backend"] = "Streamline"
            base = _GAME_FPS.search(line)
            if base:
                result.update(gameFps=float(base[1]), presentFps=None, generatedFps=None)
            physical = frame_rates(line)
            if physical:
                result.update(backend=engine, presentFps=physical[0], generatedFps=physical[1])
            if "frame generation: off" in line.lower():
                result.update(presentFps=None, generatedFps=None)
        result["tail"] = list(tail)
        return result

