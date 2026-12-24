from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from launcher.amd_settings import AmdSettings
from launcher.paths import Paths, atomic_bytes


class RadeonPreferencesTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = Paths(root / "library", root / "bundle", root / "local")
        self.amd = AmdSettings(self.paths)
        self.nvidia = b'{"console":"series-s","resolution":"2560x1440","upscaler":"dlss","frame_generation":"4x"}'
        atomic_bytes(self.paths.settings_json, self.nvidia)
        atomic_bytes(self.paths.shared_settings, b"[picture]\nframe_generation=4x\nupscaler=dlss\n")
        atomic_bytes(self.paths.controls, b"[scene.car]\nB=Ctrl:hold\n")

    def row(self, scene, key):
        scenes = self.amd.keyboard()["scenes"]
        return next(row for group in scenes if group["id"] == scene for row in group["bindings"] if row["key"] == key)

    def test_radeon_preview_and_native_fallback_leave_game_saves_and_nvidia_settings_untouched(self):
        save = self.paths.saves / "slot" / "v1" / "0"
        atomic_bytes(save, b"current game")
        values = self.amd.graphics()["values"]
        self.assertEqual((values["console"], values["resolution"]), ("series-s", "2560x1440"))
        self.assertEqual((values["upscaler"], values["frame_generator"], values["frame_generation"]), ("fsr", "fsr", "off"))
        self.assertNotIn("reflex", values)
        self.assertEqual(self.amd.launch_environment(native=True)["LARP_UPSCALER"], "off")
        self.amd.keyboard()
        self.assertFalse(self.amd.title_dir.exists())
        self.assertFalse(self.amd.controls_path.exists())
        self.amd.prepare_graphics()
        self.amd.prepare_controls()
        self.assertEqual(self.paths.settings_json.read_bytes(), self.nvidia)
        self.assertEqual(self.paths.controls.read_bytes(), b"[scene.car]\nB=Ctrl:hold\n")
        self.assertIn(b"frame_generation=4x", self.paths.shared_settings.read_bytes())
        self.assertEqual(save.read_bytes(), b"current game")
        self.assertEqual(Path(self.amd.launch_environment()["LARP_CONTROLS_INI"]), self.amd.controls_path)

    def test_first_launch_materializes_verified_defaults_and_f10_edits_are_reused(self):
        self.amd.prepare_graphics()
        self.assertIn("upscaler = fsr", self.amd.picture_path.read_text())
        self.assertIn("console = series-s", self.amd.menu_path.read_text())
        self.assertNotIn("LARP_UPSCALER", self.amd.launch_environment())
        content = self.amd.picture_path.read_bytes().replace(b"frame_rate = 60", b"frame_rate = 120")
        self.amd.picture_path.write_bytes(content + b"\n; keep a player's comment\n")
        before = self.amd.picture_path.read_bytes()
        self.assertEqual(self.amd.graphics()["values"]["frame_rate"], "120")
        self.amd.prepare_graphics()
        self.assertEqual(self.amd.picture_path.read_bytes(), before)
        self.amd.save_graphics({"resolution": "1920x1080", "card_budget_mb": "6144"})
        self.assertIn(b"; keep a player's comment", self.amd.picture_path.read_bytes())
        self.assertIn("card_budget = 6144", self.amd.menu_path.read_text())

    def test_native_picture_effects_remain_at_default_until_edited_in_club_or_f10(self):
        options = {"hdr": "on", "hdr_paper_white": "203", "hdr_peak_nits": "1000",
                   "vignette": "off", "film_grain": "off", "lens_flares": "on",
                   "fov_third_on_foot": "85", "fov_third_vehicle": "90",
                   "fov_first_on_foot": "100", "fov_first_vehicle": "115"}
        self.assertTrue(all(self.amd.graphics()["values"][key] == "default" for key in options))
        self.amd.prepare_graphics()
        initial = self.amd.picture_path.read_text()
        self.assertTrue(all(f"{key} =" not in initial for key in options))
        self.amd.save_graphics(options)
        as_native = self.amd.picture_path.read_text()
        self.assertTrue(all(f"{key} = {value}" in as_native for key, value in options.items()))
        self.assertFalse(set(self.amd.launch_environment()) & {"LARP_HDR", "LARP_HDR_PAPER_WHITE", "LARP_HDR_MAX_NITS"})
        self.amd.picture_path.write_text(as_native.replace("fov_first_vehicle = 115", "fov_first_vehicle = 120"))
        self.assertEqual(self.amd.graphics()["values"]["fov_first_vehicle"], "120")
        self.amd.save_graphics({"fov_first_vehicle": "default"})
        self.assertIn("fov_first_vehicle = default", self.amd.picture_path.read_text())
        self.assertEqual(self.paths.settings_json.read_bytes(), self.nvidia)

    def test_rejects_nvidia_options_and_invalid_generator_combinations_atomically(self):
        for changes in ({"resolution": "1920x1080", "frame_generator": "dlss"}, {"nvapi_cvv": True},
                        {"frame_generation": "4x"}, {"upscaler": "off", "frame_generation": "2x"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.amd.save_graphics(changes)
        self.assertFalse(self.amd.picture_path.exists())
        self.amd.save_graphics({"frame_generator": "mvfg", "frame_generation": "4x"})
        self.assertEqual(self.amd.graphics()["values"]["frame_generation"], "4x")
        self.assertEqual(self.amd.launch_environment(native=True)["LARP_FRAME_GENERATION"], "off")
        self.assertEqual(self.amd.save_graphics({"frame_generator": "fsr", "frame_generation": "2x"})["values"]["frame_generation"], "2x")
        hardware = {"gpus": [{"name": "AMD Radeon RX 6800", "vram": 16 << 30}], "display": {"width": 2560}}
        preset = self.amd.preset("balanced", hardware)
        self.assertEqual(preset["upscaler"], "fsr")
        self.assertNotIn("reflex", preset)
        self.assertEqual(self.amd.save_graphics(preset)["values"]["frame_generator"], "fsr")

    def test_native_flat_bindings_scene_names_and_mouse_limits_match_the_radeon_schema(self):
        self.assertEqual(self.row("global", "sprint")["value"], "Space")
        self.assertEqual(self.row("flight", "flight_roll_left")["value"], "Num4, J")
        self.amd.save_keys([{"scene": "flight", "key": "flight_pitch_up", "value": "I, Num5"},
                            {"scene": "global", "key": "cancel", "value": "Esc"},
                            {"scene": "car", "key": "handbrake", "value": "LShift"},
                            {"scene": "mouse", "key": "sensitivity", "value": "1.25"}])
        raw = self.amd.controls_path.read_bytes()
        self.assertIn(b"profile = custom", raw)
        self.assertIn(b"flight_pitch_up = I, Num5", raw)
        self.assertNotIn(b"[scene.", raw)
        self.assertIn(b"sensitivity = 1.250", raw)
        self.assertEqual(self.row("global", "cancel")["value"], "Esc")
        for change in ({"scene": "car", "key": "handbrake", "value": "Space, Shift"},
                       {"scene": "global", "key": "sprint", "value": "Space:hold"},
                       {"scene": "global", "key": "cancel", "value": "WheelUp"},
                       {"scene": "global", "key": "sprint", "inherit": True},
                       {"scene": "car", "key": "sprint", "value": "Space"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.amd.save_keys([{"scene": "global", "key": "sprint", "value": "L"}, change])
            self.assertEqual(self.amd.controls_path.read_bytes(), raw)
        self.assertFalse(self.amd.keyboard()["supportsInherit"])
        self.assertEqual(self.paths.controls.read_bytes(), b"[scene.car]\nB=Ctrl:hold\n")

    def test_legacy_aliases_and_later_in_game_edits_are_seen(self):
        self.amd.prepare_controls()
        raw = self.amd.controls_path.read_bytes() + b"; player note\r\nA = Enter\r\n"
        self.amd.controls_path.write_bytes(raw)
        self.assertEqual(self.row("global", "sprint")["value"], "Enter")
        self.amd.save_keys([{"scene": "global", "key": "sprint", "value": "Space, Z"}])
        reread = self.amd.controls_path.read_text()
        self.assertIn("; player note", reread)
        self.assertNotIn("\nA = Enter", reread)
        self.assertEqual(self.row("global", "sprint")["value"], "Space, Z")
        raw = self.amd.controls_path.read_bytes().replace(b"sprint = Space, Z", b"sprint = Mouse4")
        self.amd.controls_path.write_bytes(raw)
        self.assertEqual(self.row("global", "sprint")["value"], "Mouse4")

    def test_editing_a_short_classic_file_retains_the_other_native_defaults(self):
        atomic_bytes(self.amd.controls_path, b"profile = classic\nsensitivity = 2.0\n")
        self.amd.save_keys([{"scene": "global", "key": "cancel", "value": "Esc"}])
        self.assertEqual(self.row("global", "sprint")["value"], "Space")
        self.assertEqual(self.row("flight", "flight_pitch_up")["value"], "S")
        self.assertIn("keyboard_driving = 1", self.amd.controls_path.read_text())
        self.assertIn("sensitivity = 2.0", self.amd.controls_path.read_text())
        atomic_bytes(self.amd.controls_path, b"profile = modern\n")
        self.assertEqual(self.row("global", "sprint")["value"], "Shift")
        # Club now supplies the missing pilot axes even for a short Modern file.
        self.assertEqual(self.row("flight", "flight_pitch_up")["value"], "S")
        self.assertEqual(self.row("flight", "flight_pitch_down")["value"], "W")
        self.assertEqual(self.row("flight", "flight_throttle_up")["value"], "Shift")
        self.assertEqual(self.row("flight", "flight_throttle_down")["value"], "Ctrl")
        self.assertEqual(self.row("flight", "flight_fire")["value"], "Mouse1, Space")
