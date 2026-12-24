import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from launcher.library import Library
from launcher.paths import Paths
from launcher.transfer import SaveTransfer


class TransferTests(unittest.TestCase):
    def test_launch_checkpoint_is_opt_in_and_deduplicates_unchanged_progress(self):
        with tempfile.TemporaryDirectory() as temp, patch("launcher.library._require_idle"):
            base=Path(temp);paths=Paths(base/"hub",base/"app",base/"local")
            f=paths.saves/"user/slot/v2/0";f.parent.mkdir(parents=True);f.write_bytes(b"progress")
            library=Library(paths)
            with library.launch_guard(checkpoint=True):pass
            self.assertFalse(library.saves()["backups"])
            library.set_auto_backup(True)
            with library.launch_guard():pass
            self.assertFalse(library.saves()["backups"])
            for _ in range(2):
                with library.launch_guard(checkpoint=True):pass
            entries=library.saves()["backups"]
            self.assertEqual([x["kind"] for x in entries],["auto"])
            f.write_bytes(b"new save")
            with library.launch_guard(checkpoint=True):pass
            self.assertEqual(len(library.saves()["backups"]),2)

    def test_portable_copy_validates_contents_and_does_not_restore_without_confirmation(self):
        with tempfile.TemporaryDirectory() as temp, patch("launcher.library._require_idle"):
            base=Path(temp);paths=Paths(base/"hub",base/"app",base/"local")
            slot=paths.saves/"user/slot/v1/0";slot.parent.mkdir(parents=True);slot.write_bytes(b"first")
            library = Library(paths)
            identifier = library.create_backup("第一章", "赛前")["backupId"]
            saved = library.saves()["latest"]
            output=base/"portable";output.mkdir()
            transfer=SaveTransfer(paths)
            file=transfer.export(identifier,output)["file"]
            slot.write_bytes(b"new progress")
            result=transfer.import_zip(file)
            self.assertEqual(len(result["backups"]),2)
            self.assertEqual(slot.read_bytes(),b"new progress")
            imported=next(b["id"] for b in result["backups"] if b["id"]!=identifier)
            entry = next(b for b in result["backups"] if b["id"] == imported)
            self.assertEqual((entry["name"], entry["note"], entry["progressAt"]), ("第一章", "赛前", saved))
            Library(paths).restore_backup(imported)
            self.assertEqual(slot.read_bytes(),b"first")

    def test_export_verifies_data_even_when_zip_crc_is_valid(self):
        with tempfile.TemporaryDirectory() as temp, patch("launcher.library._require_idle"):
            base=Path(temp)
            paths=Paths(base/"hub",base/"app",base/"local")
            slot=paths.saves/"slot"
            slot.parent.mkdir(parents=True)
            slot.write_bytes(b"first")
            key=Library(paths).create_backup()["backupId"]
            path=paths.backups/(key+".zip")
            with zipfile.ZipFile(path) as archive:
                manifest=archive.read("manifest.json")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json",manifest)
                archive.writestr("data/slot",b"other")
            dest=base/"portable"
            dest.mkdir()
            with self.assertRaisesRegex(ValueError, "校验"):
                SaveTransfer(paths).export(key,dest)
            self.assertFalse(list(dest.iterdir()))
            self.assertEqual(slot.read_bytes(), b"first")

    def test_rejects_unrelated_zip_without_writing_game_progress(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);paths=Paths(base/"hub",base/"app",base/"local")
            source=base/"bad.zip"
            with zipfile.ZipFile(source,"w") as z:z.writestr("../invalid",b"x")
            with self.assertRaises(ValueError):SaveTransfer(paths).import_zip(source)
            self.assertFalse(paths.saves.exists())
            self.assertFalse(list(paths.backups.glob("*.zip")))

