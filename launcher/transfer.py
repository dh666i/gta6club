"""Small, portable archives for complete local save trees."""
from datetime import datetime, timezone
from pathlib import Path

import json
from .library import (Library, _backup_name, _backup_note, _operation_lock, _restore_data,
                      _save_metadata, _tree, _verified_fingerprint)
import shutil
import tempfile
import uuid
import zipfile
import zlib


class SaveTransfer:
    def __init__(self, paths):
        self.paths = paths
        self.library = Library(paths)

    def export(self, backup_id, directory):
        backups = {r["id"]:r for r in self.library.saves()["backups"]}
        if backup_id not in backups:
            raise ValueError("请选择一份已有的本地存档备份。")
        if not backups[backup_id]["progressAt"]:
            raise ValueError("无法读取此备份的存档清单，请选择其他备份。")
        folder = Path(directory)
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError("请选择可写的导出目录。")
        for managed in (self.paths.saves, self.paths.cache_dir, self.paths.backups):
            if folder.resolve() == managed.resolve() or managed.resolve() in folder.resolve().parents:
                raise ValueError("请将导出文件保存到存档、缓存和备份目录以外的位置。")
        source = self.paths.backups / (backup_id + ".zip")
        name = "GTA6Club-save-" + backup_id + ".zip"
        dest = folder / name
        if dest.exists():
            dest = folder / ("GTA6Club-save-" + backup_id + "-" + uuid.uuid4().hex[:6] + ".zip")
        with tempfile.NamedTemporaryFile(prefix=".gta6club-save-",dir=folder,delete=False) as handle:
            tmp=Path(handle.name)
        try:
            shutil.copyfile(source, tmp)
            st = tmp.stat()
            _verified_fingerprint(tmp, st.st_size, st.st_mtime_ns, st.st_ino)
            # ZIP comments travel with exports without changing the verified file tree.
            item = backups[backup_id]
            with zipfile.ZipFile(tmp, "a") as archive:
                archive.comment = json.dumps({"club": 1, "name": item["customName"], "note": item["note"]},
                                             ensure_ascii=False).encode("utf8")
            # rename on Windows fails if the target already exists.
            if dest.exists():raise ValueError("同名文件已存在，请重试。")
            tmp.rename(dest)
        finally:
            tmp.unlink(missing_ok=True)
        return {"file":str(dest),"name":dest.name}

    def import_zip(self, filename):
        source=Path(filename)
        if not source.is_absolute() or source.suffix.lower()!=".zip" or not source.is_file():
            raise ValueError("请选择 GTA 6 Club 存档备份 ZIP。")
        if source.stat().st_size>2*1024**3:
            raise ValueError("存档备份超过 2 GiB，无法导入。")
        folder=self.paths.backups;folder.mkdir(parents=True,exist_ok=True)
        with _operation_lock(self.paths.local), tempfile.TemporaryDirectory(prefix=".import-",dir=folder) as stage:
            copied=Path(stage)/"import.zip";shutil.copyfile(source,copied)
            try:
                with zipfile.ZipFile(copied) as archive:
                    label = {"imported": True}
                    try:
                        meta = json.loads(archive.comment)
                        if isinstance(meta, dict) and meta.get("club") == 1:
                            label.update(name=_backup_name(meta["name"]), note=_backup_note(meta["note"]))
                    except (ValueError, KeyError, RecursionError):
                        pass
                    if not label.get("name"):
                        label["name"] = "导入备份" if source.stem.startswith("GTA6Club-save-") else source.stem[:48]
                    sizes=[i.file_size for i in archive.infolist()]
                    if len(sizes)>10000 or sum(sizes)>4*1024**3:
                        raise ValueError("备份文件数量或展开容量超出限制。")
                target=Path(stage)/"verified"
                _restore_data(copied,target)
                if not _tree(target)[0]:raise ValueError("存档包为空。")
            except (zipfile.BadZipFile, EOFError, OSError, OverflowError, RuntimeError, zlib.error) as e:
                raise ValueError("存档包内容无法校验。") from e
            key="manual-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+"-"+uuid.uuid4().hex[:12]
            copied.rename(folder/(key+".zip"))
            try:
                _save_metadata(folder / "labels.json", {key: label})
            except (OSError, ValueError):
                (folder / (key + ".zip")).unlink(missing_ok=True)
                raise
        return {**self.library.saves(), "backupId": key}

