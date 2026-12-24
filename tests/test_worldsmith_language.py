import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from launcher.worldsmith_language import ensure_worldsmith_language, worldsmith_preferences


class WorldsmithLanguageTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.data = self.root / "profile" / "worldsmith"
        self.legacy = self.root / "mods" / "worldsmith"
        self.file = self.data / "settings.txt"
        clean = patch.dict(os.environ, {"WORLDSMITH_DATA_DIR": ""})
        clean.start()
        self.addCleanup(clean.stop)

    def test_new_install_seeds_translated_menu_and_observes_later_game_choice(self):
        self.assertEqual(worldsmith_preferences(self.data), {"language": "auto", "hotkey": "F8", "actionHotkey": "F6", "firstPersonHotkey": "F5"})
        self.assertFalse(self.data.exists())
        self.assertEqual(ensure_worldsmith_language(self.data)["language"], "zh-CN")
        self.assertEqual(self.file.read_bytes(), b"lang=zh-CN\nlang_chosen=1\n")
        saved = b"lang=en\r\nlang_chosen=1\r\nkey_open=7a\r\nkey_act=75\r\n"
        self.file.write_bytes(saved)
        stamp = self.file.stat().st_mtime_ns
        self.assertEqual(ensure_worldsmith_language(self.data), {"language": "en", "hotkey": "F11", "actionHotkey": "F6", "firstPersonHotkey": "F5"})
        self.assertEqual(self.file.read_bytes(), saved)
        self.assertEqual(self.file.stat().st_mtime_ns, stamp)

    def test_native_defaults_seed_without_changing_unrelated_settings(self):
        self.data.mkdir(parents=True)
        kept = "key_open=007B\r\nkey_act=75\r\nplayer_label=我的车\r\n".encode()
        self.file.write_bytes(b"lang=en\r\n" + kept + b"lang_chosen=0\r\nlang=ru")
        self.assertEqual(ensure_worldsmith_language(self.data), {"language": "zh-CN", "hotkey": "F12", "actionHotkey": "F6", "firstPersonHotkey": "F5"})
        self.assertEqual(self.file.read_bytes(), kept + b"lang=zh-CN\r\nlang_chosen=1\r\n")
        self.file.write_bytes(b"lang=pt-BR\nkey_open=72\nkey_act=72\n")
        self.assertEqual(ensure_worldsmith_language(self.data), {"language": "pt-BR", "hotkey": "F8", "actionHotkey": "F6", "firstPersonHotkey": "F5"})
        self.assertNotIn(b"lang_chosen", self.file.read_bytes())

    def test_preserves_legacy_migration_even_without_a_legacy_settings_file(self):
        self.legacy.mkdir(parents=True)
        (self.legacy / "favorite-cars.txt").write_bytes(b"player data")
        info = ensure_worldsmith_language(self.data, legacy_dir=self.legacy)
        self.assertEqual(info["language"], "zh-CN")
        self.assertFalse(self.data.exists())
        self.assertTrue((self.legacy / "settings.txt").is_file())
        self.assertEqual((self.legacy / "favorite-cars.txt").read_bytes(), b"player data")
        self.data.mkdir(parents=True)
        self.file.write_bytes(b"lang=tr\nlang_chosen=1\n")
        self.assertEqual(worldsmith_preferences(self.data, legacy_dir=self.legacy)["language"], "tr")

    def test_native_override_and_dev_directory_follow_loader_priority(self):
        override = self.root / "custom"
        self.legacy.parent.mkdir()
        with patch.dict(os.environ, {"WORLDSMITH_DATA_DIR": str(override)}):
            ensure_worldsmith_language(self.data, legacy_dir=self.legacy)
            self.assertTrue((override / "settings.txt").is_file())
            (self.legacy.parent / "worldsmith.dev").touch()
            (self.legacy.parent / "settings.txt").write_bytes(b"lang=ru\nkey_open=71\nkey_act=76\n")
            self.assertEqual(worldsmith_preferences(self.data, legacy_dir=self.legacy),
                             {"language": "ru", "hotkey": "F2", "actionHotkey": "F7", "firstPersonHotkey": "F5"})
        self.assertFalse(self.data.exists())

    def test_rejects_unsafe_directory_link_and_preserves_unreadable_settings(self):
        self.data.mkdir(parents=True)
        self.file.write_bytes(b"\xff\xfe")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            ensure_worldsmith_language(self.data)
        self.assertEqual(self.file.read_bytes(), b"\xff\xfe")
        with self.assertRaises(ValueError):
            ensure_worldsmith_language(Path('relative'))
        link = self.root / "link"
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(self.data), str(link))
        else:
            link.symlink_to(self.data, target_is_directory=True)
        try:
            with self.assertRaises(ValueError):
                ensure_worldsmith_language(link)
            self.assertEqual(self.file.read_bytes(), b"\xff\xfe")
        finally:
            if os.name == 'nt':
                link.rmdir()
            else:
                link.unlink()


if __name__ == '__main__':
    unittest.main()
