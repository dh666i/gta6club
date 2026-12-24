import codecs
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher.paths import Paths, atomic_bytes
from launcher.settings import Settings


PRESET = """# original Hub
sensitivity = 1.000
walk = none
MoveUp = W
LookUp = I
A = Space, Enter
B = C
DriverDuck = C
DriverDuckMode = toggle
[scene.on_foot]
B = Ctrl
[scene.car]
DriverDuck = C:toggle
[scene.menu]
B = C, Backspace
[scene.phone]
RightStickUp = WheelUp
"""


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        work = Path(self.tmp.name)
        self.paths = Paths(work / "hub", work / "bundle", work / "local")
        self.preset = self.paths.bundle / "runtime" / "Larp" / "controls.default.ini"
        atomic_bytes(self.preset, PRESET.encode())
        self.settings = Settings(self.paths)

    def read_bind(self, data, scene, key):
        rows = next(s["bindings"] for s in data["scenes"] if s["id"] == scene)
        return next(row for row in rows if row["key"] == key)

    def test_native_camera_and_effect_controls_round_trip_with_the_f10_menu(self):
        atomic_bytes(self.paths.settings_json, b'{"console":"series-s","frame_generation":"4x"}')
        previous = self.paths.settings_json.read_bytes()
        atomic_bytes(self.paths.shared_settings, b"[picture]\nfov_third_vehicle=95\n[hud]\nfov_third_vehicle=80\n")
        self.assertEqual(self.settings.graphics()["values"]["fov_third_vehicle"], "95")
        edits = {"fov_first_on_foot": "100", "lens_flares": "off", "hdr_peak_nits": "1000"}
        view = self.settings.save_graphics(edits)
        self.assertEqual({key: view["values"][key] for key in edits}, edits)
        ini = self.paths.shared_settings.read_bytes()
        self.paths.shared_settings.write_bytes(ini.replace(b"1000", b"1500"))
        self.assertEqual(self.settings.graphics()["values"]["hdr_peak_nits"], "1500")
        self.assertEqual(self.settings.save_graphics({"fov_first_on_foot":"default"})["values"]["fov_first_on_foot"], "default")
        self.assertEqual(self.paths.settings_json.read_bytes(), previous)
        with self.assertRaises(ValueError):
            self.settings.save_graphics({"fov_third_vehicle":"190"})

    def test_shared_ini_keeps_encoding_comments_and_custom_sections(self):
        before = {"console": "series-s", "resolution": "2560x1440", "custom": 123}
        atomic_bytes(self.paths.settings_json, json.dumps(before).encode())
        source = "[picture]\r\nresolution = 1920x1080 ; retained\r\n[untested]\r\ndesired_fps = 60\r\n"
        atomic_bytes(self.paths.shared_settings, codecs.BOM_UTF16_LE + source.encode("utf-16-le"))
        self.assertEqual(self.settings.graphics()["differences"], ["resolution"])
        self.settings.save_graphics({"resolution": "3440x1440", "frame_rate": "240", "nvapi_cvv": True})
        self.assertEqual(json.loads(self.paths.settings_json.read_bytes())["custom"], 123)
        raw = self.paths.shared_settings.read_bytes()
        self.assertTrue(raw.startswith(codecs.BOM_UTF16_LE))
        self.assertIn("resolution = 3440x1440 ; retained\r\nframe_rate = 240\r\nnvapi_cvv = on\r\n[untested]", raw.decode("utf-16"))
        self.assertTrue(raw.decode("utf-16").endswith("desired_fps = 60\r\n"))

    def test_invalid_graphics_writes_nothing_and_disabling_upscaling_can_be_grouped(self):
        self.settings.save_graphics({"upscaler": "dlss", "frame_generator": "dlss", "frame_generation": "4x"})
        paths = self.paths.settings_json, self.paths.shared_settings
        before = [p.read_bytes() for p in paths]
        for change in ({"upscaler": "off"}, {"frame_generator": "fsr"}, {"frame_rate": "121"}, {"hdr": "false"}):
            with self.assertRaises(ValueError):
                self.settings.save_graphics(change)
        self.assertEqual([p.read_bytes() for p in paths], before)
        self.settings.save_graphics({"upscaler": "off", "frame_generation": "off"})

    def test_views_have_no_side_effects_and_launch_materializes_default_input(self):
        self.assertEqual(self.settings.keyboard()["active"], "official")
        self.assertEqual(self.settings.graphics()["values"]["frame_rate"], "120")
        self.assertFalse(self.paths.hub.exists())
        self.assertEqual(self.settings.ensure_controls(), self.paths.controls)
        content = self.paths.controls.read_bytes()
        for key, value in ((b"left_stick_drag", b"Mouse4, U"), (b"right_stick_drag", b"Mouse5, O")):
            self.assertIn(key + b" = " + value + b"\n", content)
        self.assertEqual(self.preset.read_bytes(), PRESET.encode())
        self.settings.ensure_controls()
        self.assertEqual(self.paths.controls.read_bytes(), content)
        self.assertFalse(self.paths.profiles.exists())

    def test_readonly_preset_forks_and_scene_edits_survive_switching(self):
        self.settings.ensure_controls()
        with self.paths.controls.open("a", encoding="utf8") as f:
            f.write("\n[third_party]\nB = preserved\n")
        edited = self.settings.save_keys([{"scene": "global", "key": "MoveUp", "value": "U, Mouse3"},
                                          {"scene": "menu", "key": "B", "value": "V, Backspace"},
                                          {"scene": "car", "key": "DriverDuck", "value": "Mouse4:hold"}])
        custom = edited["active"]
        self.assertNotEqual(custom, "official")
        self.assertEqual(len(edited["profiles"]), 2)
        self.assertEqual(self.read_bind(edited, "menu", "B")["value"], "V, Backspace")
        self.assertEqual(self.read_bind(edited, "phone", "B")["value"], "V, Backspace")
        self.assertTrue(self.read_bind(edited, "phone", "B")["inherited"])
        native = json.loads(self.paths.profiles.read_bytes())
        self.assertEqual(native["profiles"][0]["bindings"]["entries"][0]["keys"], "W")
        override = self.settings.save_keys([{"scene": "car", "key": "MoveUp", "value": "WheelDown:tap"}])
        self.assertEqual(override["active"], custom)
        self.assertFalse(self.read_bind(override, "car", "MoveUp")["inherited"])
        self.settings.select_profile("official")
        self.assertNotIn("WheelDown:tap", self.paths.controls.read_text())
        self.assertEqual(self.read_bind(self.settings.select_profile(custom), "car", "MoveUp")["value"], "WheelDown:tap")
        table = self.settings.save_keys([{"scene": "car", "key": "MoveUp", "inherit": True}])
        self.assertTrue(self.read_bind(table, "car", "MoveUp")["inherited"])
        self.assertIn("B = preserved", self.paths.controls.read_text())
        self.assertIn("DriverDuckMode = hold", self.paths.controls.read_text())

    def test_copy_uses_live_input_when_existing_hub_profile_is_stale(self):
        self.settings.ensure_controls()
        self.settings.save_keys([{"scene": "global", "key": "MoveUp", "value": "U"}])
        self.settings.select_profile("official")
        text = self.paths.controls.read_text().replace("LookUp = I", "LookUp = J").replace("sensitivity = 1.000", "sensitivity = 1.200")
        atomic_bytes(self.paths.controls, text.encode())
        edited = self.settings.save_keys([{"scene": "menu", "key": "B", "value": "Esc"}])
        self.settings.select_profile("official")
        self.assertIn("LookUp = I", self.paths.controls.read_text())
        self.settings.select_profile(edited["active"])
        self.assertIn("LookUp = J", self.paths.controls.read_text())
        self.assertIn("sensitivity = 1.200", self.paths.controls.read_text())

    def test_input_validation_and_blank_unbind(self):
        self.settings.ensure_controls()
        original = self.paths.controls.read_bytes()
        for value in ("Alt+Tab", "Foo", "W\nRT = none", "U:invalid"):
            with self.assertRaises(ValueError):
                self.settings.save_keys([{"scene": "global", "key": "A", "value": value}])
        self.assertEqual(self.paths.controls.read_bytes(), original)
        data = self.settings.save_keys([{"scene": "global", "key": "A", "value": ""}])
        self.assertEqual(self.read_bind(data, "global", "A")["value"], "none")

    def test_mouse_uses_hub_sensitivity_scale_and_keeps_global_preferences(self):
        initial = self.settings.save_keys([{"scene": "mouse", "key": "invert_y", "value": "1"}])
        self.assertEqual(initial["active"], "official")
        self.assertFalse(self.paths.profiles.exists())
        data = self.settings.save_keys([{"scene": "mouse", "key": "sensitivity", "value": 1.5},
                                        {"scene": "mouse", "key": "walk", "value": "LCtrl"}])
        new_id = data["active"]
        stored = json.loads(self.paths.profiles.read_bytes())["profiles"][-1]["bindings"]
        self.assertAlmostEqual(stored["sensitivity"], .2025)
        self.assertEqual(stored["walk_key"], "LCtrl")
        self.settings.select_profile("official")
        self.assertIn("sensitivity = 1.000", self.paths.controls.read_text())
        data = self.settings.select_profile(new_id)
        self.assertEqual({i["key"]: i["value"] for i in data["mouse"]}["invert_y"], "1")
        self.assertIn("sensitivity = 1.500", self.paths.controls.read_text())
        with self.assertRaises(ValueError):
            self.settings.save_keys([{"scene": "mouse", "key": "ads_sensitivity", "value": 8}])

    def test_corrupt_profiles_and_write_failure_preserve_original_bytes(self):
        self.settings.ensure_controls()
        original = self.paths.controls.read_bytes()
        atomic_bytes(self.paths.profiles, b'{"profiles":[]}')
        with self.assertRaises(ValueError):
            self.settings.save_keys([{"scene": "global", "key": "B", "value": "Z"}])
        self.assertEqual(self.paths.profiles.read_bytes(), b'{"profiles":[]}')
        self.paths.profiles.unlink()
        def deny_profile(path, data):
            if path == self.paths.profiles:
                raise PermissionError()
            atomic_bytes(path, data)
        with patch("launcher.settings.atomic_bytes", side_effect=deny_profile), self.assertRaises(PermissionError):
            self.settings.save_keys([{"scene": "global", "key": "B", "value": "Z"}])
        self.assertEqual(self.paths.controls.read_bytes(), original)
        self.assertFalse(self.paths.profiles.exists())


if __name__ == "__main__":
    unittest.main()

