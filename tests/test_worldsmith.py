import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from launcher import darner, worldsmith
from launcher.paths import Paths, update_json
from launcher.runtime import Runtime


class WorldsmithTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = Paths(root / "library", root / "bundle", root / "profile")
        self.dll = root / "worldsmith.dll"
        self.payload = b"ordinary non-executable test DLL"
        self.dll.write_bytes(self.payload)
        digest = hashlib.sha256(self.payload).hexdigest()
        for target, value in (("launcher.worldsmith.SIZE", len(self.payload)), ("launcher.worldsmith.SHA256", digest),
                              ("launcher.worldsmith.game_running", lambda: False)):
            mocked = patch(target, value)
            mocked.start()
            self.addCleanup(mocked.stop)
        self.mod = worldsmith.Worldsmith(self.paths)
        self.game = root / "game"
        self.game.mkdir()
        (self.game / "game_scarlett_master.exe").write_bytes(b"test only")
        (self.game / "MicrosoftGame.config").write_text("<Game><TitleId>7952987A</TitleId></Game>", encoding="utf-8")
        update_json(self.paths.config_json, {"game_dir": str(self.game), "cheat_menu_enabled": False})

    def test_install_without_ghst_remains_off_until_enabled_and_preserves_user_preferences(self):
        table = self.mod.item("larp", "nvidia")
        self.assertFalse(table["installed"])
        self.assertFalse(self.mod.record.exists())
        self.assertTrue(self.mod.install("larp", "nvidia", self.dll)["installed"])
        self.assertFalse(self.mod.enabled("larp", "nvidia"))
        target = self.paths.player_for_engine("larp", "nvidia") / "mods/worldsmith.dll"
        self.assertFalse(target.exists())
        item = self.mod.set_enabled(True, "larp", "nvidia")
        self.assertEqual((item["language"], item["hotkey"]), ("zh-CN", "F3"))
        self.assertEqual(target.read_bytes(), self.payload)
        self.assertFalse(target.with_name("winmm.dll").exists())
        prefs = self.paths.player / "profile/worldsmith/settings.txt"
        original = b"lang=en\nlang_chosen=1\nkey_open=71\nkey_act=70\nkey_fp=91\n"
        prefs.write_bytes(original)
        self.assertEqual(self.mod.item("larp", "nvidia")["hotkey"], "F2")
        self.mod.prepare("larp", "nvidia")
        self.assertEqual(prefs.read_bytes(), original)
        plan = Runtime(self.paths).plan()
        self.assertEqual(plan["envOverrides"]["LARP_NO_MODS"], "0")
        self.mod.set_enabled(False, "larp", "nvidia")
        self.assertFalse(target.exists())
        self.assertEqual(Runtime(self.paths).plan()["envOverrides"]["LARP_NO_MODS"], "1")
        self.assertTrue(self.mod.package.is_file())
        self.assertEqual(prefs.read_bytes(), original)

    def test_shared_download_private_switches_for_amd_and_darner_with_native_mode(self):
        self.mod.install("larp", "amd", self.dll)
        with patch("launcher.worldsmith._download", side_effect=AssertionError("offline")):
            self.mod.install("darner")
        with patch("launcher.gpu.preferred_larp_variant", return_value="amd"):
            self.assertFalse(self.mod.item("larp")["enabled"])
            self.mod.set_enabled(True, "larp")
            self.assertEqual(Runtime(self.paths).plan()["envOverrides"]["LARP_NO_MODS"], "0")
            self.assertFalse(self.mod.enabled("larp", "nvidia"))
        self.mod.set_enabled(True, "darner")
        package = self.paths.local / "darner-release"
        (package / "bin").mkdir(parents=True)
        (package / "bin/darner.exe").write_bytes(b"test only")
        home = self.paths.player_for_engine("darner")
        with patch("launcher.darner._sdk_paths", return_value=(None, None, None)):
            self.assertIn("DARNER_MODS=1", darner.plan(self.paths, package, {})["args"])
            self.assertIn("DARNER_TRAINER=0", darner.plan(self.paths, package, {})["args"])
        darner.prepare(self.paths, package, {}, native=True)
        self.assertEqual((home / "native/mods/worldsmith.dll").read_bytes(), self.payload)
        self.mod.set_enabled(False, "darner")
        for folder in (home, home / "native"):
            self.assertFalse((folder / "mods/worldsmith.dll").exists())
        self.assertTrue(self.mod.enabled("larp", "amd"))

    def test_fresh_bundled_switch_and_darner_key_plan_need_no_install_or_network(self):
        self.mod.bundled.parent.mkdir(parents=True)
        self.mod.bundled.write_bytes(self.payload)
        with patch("launcher.worldsmith._download", side_effect=AssertionError("offline")):
            row = self.mod.item("larp", "nvidia")
            self.assertTrue(row["bundled"] and row["canToggle"])
            self.assertFalse(row["installed"])
            self.assertTrue(self.mod.set_enabled(True, "larp", "nvidia")["enabled"])
            self.mod.set_enabled(False, "larp", "nvidia")
            self.mod.package.unlink()
            update_json(self.paths.config_json, {"cheat_menu_enabled": True})
            self.assertTrue(self.mod.item("darner")["canApplySharedKeys"])
            self.assertTrue(self.mod.apply_shared_keys("darner")["enabled"])
            self.assertFalse(self.mod.restore_shared_keys("darner")["enabled"])

    def test_old_managed_defaults_migrate_to_real_engine_keys_and_keep_custom_choices(self):
        self.mod.install("larp", "nvidia", self.dll)
        data = self.paths.player / "profile/worldsmith/settings.txt"
        data.parent.mkdir(parents=True)
        old = b"lang=tr\r\nlang_chosen=1\r\nkey_open=77\r\nkey_act=75\r\nkey_fp=74\r\noutfit=keep\r\n"
        data.write_bytes(old)
        update_json(self.mod.record, {"larp-nvidia": True})
        self.mod.prepare("larp", "nvidia")
        active = self.mod.item("larp", "nvidia")
        self.assertEqual((active["hotkey"], active["actionHotkey"], active["firstPersonHotkey"]),
                         ("F3", "F1", "Scroll Lock"))
        saved = data.read_bytes()
        for expected in (b"key_open=72", b"key_act=70", b"key_fp=91", b"outfit=keep", b"lang=tr"):
            self.assertIn(expected + b"\r\n", saved)
        self.assertEqual(data.with_name("settings.before-club-hotkeys.txt").read_bytes(), old)
        self.mod.prepare("larp", "nvidia")
        self.assertEqual(data.read_bytes(), saved)
        # A player uses F3 in a scene after upgrading. Leave that binding alone
        # and choose the remaining key rather than reporting the planned F3.
        self.paths.controls.parent.mkdir(parents=True, exist_ok=True)
        self.paths.controls.write_text("[scene.car]\nDriverHorn = F3\n")
        self.mod.prepare("larp", "nvidia")
        self.assertIn(b"key_open=71", data.read_bytes())
        self.assertIn(b"key_act=70", data.read_bytes())
        self.assertEqual(data.with_name("settings.before-club-hotkeys.txt").read_bytes(), old)

    def test_darner_free_real_configured_function_keys_do_not_edit_ghst(self):
        self.mod.install("darner", source=self.dll)
        update_json(self.paths.config_json, {"cheat_menu_enabled": True})
        root = self.paths.player_for_engine("darner")
        raw = b"[keys]\ngive_weapons=off\nnever_wanted=off\nspawn_prop=off\n[trainer]\nmotion=full\n"
        for folder in (root, root / "native"):
            (folder / "mods").mkdir(parents=True)
            (folder / "mods/ghst-trainer.ini").write_bytes(raw)
        state = self.mod.set_enabled(True, "darner")
        self.assertFalse(state["needsKeyPlan"])
        self.assertEqual({state["hotkey"], state["actionHotkey"]}, {"F11", "F6"})
        self.assertFalse(self.mod.shared_keys.exists())
        for folder in (root, root / "native"):
            self.assertEqual((folder / "mods/ghst-trainer.ini").read_bytes(), raw)

    def test_shared_preset_never_reuses_a_player_bound_numpad_operator(self):
        self.mod.install("darner", source=self.dll)
        update_json(self.paths.config_json, {"cheat_menu_enabled": True})
        home = self.paths.player_for_engine("darner")
        config = home / "profile/worldsmith/settings.txt"
        config.parent.mkdir(parents=True)
        config.write_text("key_fp=6a\nlang=ru\nlang_chosen=1\n", encoding="utf8")
        preview = self.mod.item("darner")
        self.assertTrue(preview["canApplySharedKeys"])
        self.assertNotIn("小键盘 *", [row["to"] for row in preview["sharedKeyChanges"]])
        applied = self.mod.apply_shared_keys("darner")
        self.assertEqual(applied["firstPersonHotkey"], "小键盘 *")
        self.assertIn("key_fp=6a", config.read_text())

    def test_darner_full_keyboard_offers_explicit_reversible_three_action_preset(self):
        self.mod.install("darner", source=self.dll)
        before = self.mod.set_enabled(True, "darner")
        self.assertEqual((before["hotkey"], before["actionHotkey"]), ("F11", "F12"))
        root = self.paths.player_for_engine("darner")
        self.mod.prepare("darner", home=root / "native")
        for home in (root, root / "native"):
            self.assertTrue((home / "mods/worldsmith.dll").is_file())
        primary = root / "mods/ghst-trainer.ini"
        original = b"# personal\r\n[keys]\r\nspawn_vehicle = Ctrl+Q\r\n[trainer]\r\nvehicle = my-car"
        primary.write_bytes(original)
        alternate = root / "native/mods/ghst-trainer.ini"
        update_json(self.paths.config_json, {"cheat_menu_enabled": True})
        state = self.mod.item("darner")
        self.assertTrue(state["needsKeyPlan"] and state["canApplySharedKeys"])
        self.assertFalse(state["enabled"])
        self.assertEqual([(x["from"], x["to"]) for x in state["sharedKeyChanges"]],
                         [("F11", "小键盘 *"), ("F12", "小键盘 -"), ("Shift+F12", "小键盘 +")])
        self.mod.prepare("darner", home=root / "native")
        for home in (root, root / "native"):
            self.assertFalse((home / "mods/worldsmith.dll").exists())
        self.assertEqual(primary.read_bytes(), original)
        self.assertFalse(alternate.exists())
        with self.assertRaisesRegex(ValueError, "两个"):
            self.mod.set_enabled(True, "darner")
        applied = self.mod.apply_shared_keys("darner")
        self.assertTrue(applied["enabled"] and applied["canRestoreSharedKeys"])
        self.assertEqual((applied["hotkey"], applied["actionHotkey"]), ("F11", "F12"))
        for file in (primary, alternate):
            self.assertIn(b"spawn_prop = 0x6A", file.read_bytes())
            self.assertIn(b"inspect = 0x6D", file.read_bytes())
            self.assertIn(b"look = 0x6B", file.read_bytes())
        primary.write_bytes(primary.read_bytes().replace(b"my-car", b"new-car"))
        restored = self.mod.restore_shared_keys("darner")
        self.assertFalse(restored["enabled"] or restored["canRestoreSharedKeys"])
        self.assertFalse(alternate.exists())
        self.assertEqual(primary.read_bytes(), original.replace(b"my-car", b"new-car"))

    def test_rejects_unknown_bytes_conflicts_and_busy_toggle(self):
        self.dll.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "校验"):
            self.mod.install("darner", source=self.dll)
        self.assertFalse(self.mod.package.exists())
        self.dll.write_bytes(self.payload)
        self.mod.install("darner", source=self.dll)
        live = self.paths.player_for_engine("darner") / "mods/worldsmith.dll"
        live.parent.mkdir(parents=True)
        live.write_bytes(b"player copy")
        with self.assertRaisesRegex(ValueError, "同名"):
            self.mod.set_enabled(True, "darner")
        self.assertEqual(live.read_bytes(), b"player copy")
        self.assertFalse(self.mod.enabled("darner"))
        live.unlink()
        with patch("launcher.worldsmith.game_running", return_value=True), self.assertRaisesRegex(ValueError, "退出"):
            self.mod.set_enabled(True, "darner")
        with patch("launcher.worldsmith.update_json", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.mod.set_enabled(True, "darner")
        self.assertFalse(live.exists())
        self.assertFalse(self.mod.enabled("darner"))
