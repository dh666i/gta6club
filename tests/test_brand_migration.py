import tempfile
import unittest
from pathlib import Path

from launcher.paths import club_data


class RenameTests(unittest.TestCase):
    def test_profile_lookup_never_copies_legacy_backups_or_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            old = base / "LeonidaLauncher"
            new = base / "GTA6Club"
            for root in (old, new):
                (root / "backups").mkdir(parents=True)
            (old / "backups" / "progress.zip").write_bytes(b"old backup")
            (old / "trainer-sync.json").write_text("previous", encoding="utf-8")
            (new / "trainer-sync.json").write_text("current", encoding="utf-8")
            (old / "WebView2").mkdir()
            (old / "WebView2" / "cache").write_bytes(b"unneeded")
            self.assertEqual(club_data(base), new)
            self.assertFalse((new / "backups/progress.zip").exists())
            self.assertEqual((old / "backups/progress.zip").read_bytes(), b"old backup")
            self.assertFalse((new / ".imported-v1").exists())
            self.assertEqual((new / "trainer-sync.json").read_text(), "current")
            self.assertFalse((new / "WebView2").exists())
            (new / "backups/progress.zip").write_bytes(b"current backup")
            club_data(base)
            self.assertEqual((new / "backups/progress.zip").read_bytes(), b"current backup")

