import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher import darner
from launcher.paths import Paths, update_json


class DarnerTests(unittest.TestCase):
    def setUp(self):
        background = patch("launcher.ghst_previews.start")
        background.start()
        self.addCleanup(background.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.paths = Paths(root / "资料", root / "bundle", root / "local")
        self.package = root / "引擎 1"
        folder = self.package / "bin"
        folder.mkdir(parents=True)
        (folder / "darner.exe").write_bytes(b"test executable")
        self.game = root / "game with spaces"
        self.game.mkdir()
        (self.game / darner.TITLE).write_bytes(b"fixture")
        (self.game / "MicrosoftGame.config").write_text("<Game><TitleId>7952987A</TitleId></Game>")
        update_json(self.paths.config_json, {"game_dir": str(self.game)})
        self.settings = darner.DarnerSettings(self.paths)

    def test_run_release_converts_existing_keys_picture_and_preload_then_rolls_back(self):
        from launcher.component_sources import _official
        release = {"tag_name": "v2026.12.12.03", "assets": [{"name": "darner.exe", "size": 123}],
                   "body": "release\nsha256 of darner.exe: " + "a" * 64}
        manifest = _official("darner", [release])
        self.assertEqual(manifest["sha256"], "a" * 64)
        update_json(self.package / "manifest.json", manifest)
        self.settings.save_keys([dict(scene="global", key="MoveUp", value="Z"),
                                 dict(scene="global", key="A", value="none"),
                                 dict(scene="mouse", key="sensitivity", value="0.003")])
        values = self.settings.save_graphics({"console": "series-s", "resolution": "2560x1440",
                                              "frame_generation": "4x", "frame_generator": "dlss",
                                              "upscaler_mode": "quality", "card_budget_mb": "8192"})["values"]
        original = self.settings.file.read_bytes()
        darner.prepare(self.paths, self.package, values, safe=True)
        with patch("launcher.darner._sdk_paths", return_value=("nvidia", None, None)):
            plan = darner.plan(self.paths, self.package, values)
        title = str(self.game / darner.TITLE)
        self.assertEqual(plan["args"], ["--lang", "zh-CN", "run", title, "--execute", "--console",
                                        "series-s", "--card-budget", "8192"])
        env = plan["envOverrides"]
        self.assertEqual(env["DARNER_FRAME_GENERATION"], "4x")
        self.assertEqual(env["DARNER_RESOLUTION"], "2560x1440")
        self.assertEqual(env["DARNER_DLSS_PATH"], "nvidia")
        keys = darner._values(darner._Ini(Path(env["DARNER_CONTROLS_INI"]).read_bytes()))
        self.assertEqual((keys["profile"], keys["move_up"], keys["sprint"], keys["sensitivity"]),
                         ("darner", "Z", "none", "2"))
        self.assertEqual(keys["keyboard_driving"], "1")
        pre = darner.plan(self.paths, self.package, values, precompile=True)
        self.assertEqual(pre["args"], ["--lang", "zh-CN", "preload", title])
        self.assertEqual(pre["envOverrides"]["DARNER_NO_MODS"], "1")
        native = darner.plan(self.paths, self.package, values, native=True)
        self.assertEqual(native["envOverrides"]["DARNER_FRAME_GENERATION"], "off")
        self.assertEqual(self.settings.file.read_bytes(), original)
        update_json(self.package / "manifest.json", {"version": "v2026.12.08.01"})
        self.assertEqual(darner.plan(self.paths, self.package, values, native=True)["args"][2], "play")

    def test_game_and_preload_share_saves_but_use_separate_caches(self):
        self.paths.saves.mkdir(parents=True)
        progress = self.paths.saves / "saved-game"
        progress.write_bytes(b"existing progress")
        self.paths.controls.parent.mkdir(parents=True)
        self.paths.controls.write_text("A = Space\nMenu = Esc\nLookDown = K\n[scene.car]\nA = X\n")
        sdk = (self.temp.name + "/nvidia", None, None)
        with patch("launcher.darner._sdk_paths", return_value=sdk):
            plan = darner.plan(self.paths, self.package, self.settings.graphics()["values"])
        env = plan["envOverrides"]
        self.assertEqual(Path(env["DARNER_DATA_DIR"]) / "7952987A" / "saves", self.paths.saves)
        self.assertNotEqual(Path(env["DARNER_CACHE_DIR"]), self.paths.cache_for_engine("larp"))
        self.assertEqual(plan["args"][0:4], ["--language", "zh-CN", "play", str(self.game / darner.TITLE)])
        self.assertEqual(Path(plan["exe"]), self.package / "bin" / "darner.exe")
        self.assertEqual(env["DARNER_STREAMLINE_DIR"], sdk[0])
        self.assertTrue(darner.precompile_available(self.paths))
        darner.prepare(self.paths, self.package, {}, precompile=True)
        pre = darner.plan(self.paths, self.package, {}, precompile=True)
        self.assertEqual(pre["args"], ["--language", "zh-CN", "preload", str(self.game)])
        self.assertFalse(self.settings.file.exists())
        self.assertEqual(progress.read_bytes(), b"existing progress")
        self.assertEqual(darner.completion_status(0), "completed")
        self.assertEqual(darner.completion_status(7), "failed")
        self.assertEqual(darner.completion_status(None), "interrupted")
        (self.game / "MicrosoftGame.config").unlink()
        with self.assertRaisesRegex(ValueError, "MicrosoftGame"):
            darner.plan(self.paths, self.package, {})

    def test_launch_seeds_existing_choices_and_accepts_later_f1_edits(self):
        update_json(self.paths.settings_json, {"console": "series-x", "resolution": "2560x1440", "upscaler": "dlss",
                                               "upscaler_mode": "balanced", "frame_generator": "dlss", "frame_generation": "4x"})
        before = self.paths.settings_json.read_bytes()
        darner.prepare(self.paths, self.package, self.settings.graphics()["values"])
        menu = self.settings.file.read_bytes()
        self.assertIn(b"DARNER_MENU_FRAMEGEN = 4", menu)
        self.assertIn(b"DARNER_MENU_SETTINGS_VERSION = 3", menu)
        self.settings.file.write_bytes(menu.replace(b"DARNER_MENU_FPS = 120", b"DARNER_MENU_FPS = 60") + b"CUSTOM=keep\r\n")
        self.assertEqual(self.settings.graphics()["values"]["frame_rate"], "60")
        self.settings.save_graphics({"hdr": True})
        self.assertIn(b"CUSTOM=keep\r\n", self.settings.file.read_bytes())
        self.assertEqual(self.settings.graphics()["values"]["frame_generation"], "4x")
        self.assertEqual(self.paths.settings_json.read_bytes(), before)
        self.assertFalse(self.paths.shared_settings.exists())

    def test_native_play_never_persists_changes_in_the_f1_profile(self):
        self.settings.save_graphics({"frame_generator": "dlss", "frame_generation": "4x"})
        before = self.settings.file.read_bytes()
        normal = self.settings.graphics()["values"]
        darner.prepare(self.paths, self.package, normal, native=True)
        native = darner.plan(self.paths, self.package, normal, native=True)
        native_file = Path(native["envOverrides"]["DARNER_HOME"]) / "darner-settings.txt"
        self.assertNotEqual(native_file, self.settings.file)
        self.assertIn(b"DARNER_MENU_DLSS = off", native_file.read_bytes())
        self.assertIn(b"DARNER_MENU_FRAMEGEN = 0", native_file.read_bytes())
        self.assertEqual(self.settings.file.read_bytes(), before)
        self.assertIn("DARNER_MNK_BINDINGS=" + str(self.settings.bindings), native["args"])

    def test_keyboard_records_only_recognised_darner_actions_and_respects_unbinding(self):
        self.paths.controls.parent.mkdir(parents=True)
        self.paths.controls.write_text("A = Space\nMenu = Esc\nLookDown = K\nFlightGear = G\n"
                                       "[scene.car]\nA = T\n")
        model = self.settings.keyboard()
        self.assertEqual([v["id"] for v in model["scenes"]], ["global"])
        self.settings.save_keys([{"scene": "global", "key": "LookUp", "value": "F5, PageUp"},
                                 {"scene": "global", "key": "View", "value": "none"},
                                 {"scene": "mouse", "key": "sensitivity", "value": "0.003"}])
        text = self.settings.bindings.read_text()
        self.assertIn("A = Space", text)
        self.assertIn("LookUp = 0x74, 0x21", text)
        self.assertNotIn("FlightGear", text)
        self.assertNotIn("View =", text)
        self.assertNotIn("[scene", text)
        self.assertIn("DARNER_MOUSE_SENS = 0.003", self.settings.file.read_text())
        before = self.settings.bindings.read_bytes()
        for invalid in ({"scene": "car", "key": "A", "value": "F"}, {"scene": "global", "key": "X", "value": "Z:hold"}):
            with self.assertRaises(ValueError):
                self.settings.save_keys([invalid])
            self.assertEqual(self.settings.bindings.read_bytes(), before)

    def test_console_resolution_and_scaling_roundtrip(self):
        self.settings.save_graphics({"console": "series-s", "resolution": "3840x2160", "upscaler_mode": "balanced"})
        menu = self.settings.file.read_text()
        self.assertIn("DARNER_MENU_S_RES = 626", menu)
        self.assertIn("DARNER_MENU_S_OUT = 4k", menu)
        with self.assertRaisesRegex(ValueError, "超分辨率"):
            self.settings.save_graphics({"upscaler_mode": "off"})
        with self.assertRaisesRegex(ValueError, "2×"):
            self.settings.save_graphics({"frame_generator": "fsr", "frame_generation": "4x"})
        self.assertEqual(self.settings.file.read_text(), menu)
        self.settings.save_graphics({"console": "series-x"})
        self.assertIn("DARNER_MENU_RES = 4k", self.settings.file.read_text())

    def test_only_verified_ghst_goes_to_the_selected_engine_home(self):
        from launcher.mods import Mods
        mods = Mods(self.paths)
        source = mods.root / "bundled-mods" / "ghst-trainer.dll"
        source.parent.mkdir(parents=True)
        data = b"fixture-ghst"
        digest = hashlib.sha256(data).hexdigest()
        source.write_bytes(data)
        (mods.root / "manifest.json").write_text(json.dumps({"files": {"bundled-mods/ghst-trainer.dll": {"sha256": digest}}}))
        update_json(self.paths.config_json, {"cheat_menu_enabled": True})
        darner.prepare(self.paths, self.package, {})
        active = self.settings.home / "mods" / source.name
        self.assertEqual(active.read_bytes(), data)
        self.assertFalse(self.paths.mods_dir.exists())
        with patch("launcher.darner._sdk_paths", return_value=(None, None, None)):
            self.assertIn("DARNER_MODS=1", darner.plan(self.paths, self.package, {})["args"])
            update_json(self.paths.config_json, {"cheat_menu_enabled": False})
            self.assertIn("DARNER_MODS=0", darner.plan(self.paths, self.package, {})["args"])


if __name__ == "__main__":
    unittest.main()
