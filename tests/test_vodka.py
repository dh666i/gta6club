import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from launcher import gpu, play_plans, vodka
from launcher import work_input
from launcher.paths import Paths, atomic_bytes, read_json, update_json
from launcher.vodka import VodkaSettings
from launcher.vodka_controls import VodkaControls


class VodkaTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        base = Path(work.name)
        self.paths = Paths.for_user(base / "app", base / "user")
        self.controls = VodkaControls(self.paths)
        self.settings = VodkaSettings(self.paths)

    def test_rtx_default_and_existing_player_choice(self):
        atomic_bytes(self.paths.bundle / "component-defaults.json", b'[{"id":"vodka"}]')
        cases = [(0x10DE, "NVIDIA GeForce RTX 3070", "larp"), (0x10DE, "NVIDIA GeForce GTX 1650", "larp"),
                 (0x1002, "AMD Radeon", "larp"), (0x8086, "Intel Arc", "larp"), (0, "", "larp")]
        self.addCleanup(gpu.supports_vodka.cache_clear)
        for vendor, label, primary in cases:
            with self.subTest(gpu=label), patch.object(gpu, "_adapters", return_value=[
                    (None, SimpleNamespace(Description=label, VendorId=vendor))] if vendor else []):
                gpu.supports_vodka.cache_clear()
                self.assertEqual(self.paths.selected_engine, primary)
        with patch.object(gpu, "supports_vodka", return_value=True):
            update_json(self.paths.engine_config, {"selected": "darner"})
            self.assertEqual(self.paths.selected_engine, "larp")
            update_json(self.paths.engine_config, {"selected": "larp"})
            self.assertEqual(self.paths.selected_engine, "larp")
            update_json(self.paths.engine_config, {"primary": "vodka"})
            self.assertEqual(self.paths.selected_engine, "vodka")
            update_json(self.paths.engine_config, {"primary": "larp"})
            self.assertEqual(self.paths.selected_engine, "larp")

    def test_picture_migration_f10_numeric_and_independent_launch_settings(self):
        original = b'{"upscaler":"","frame_rate":"120","frame_generator":"dlss","frame_generation":"4x"}'
        atomic_bytes(self.paths.settings_json, original)
        self.settings.prepare_graphics()
        picture = self.settings.graphics()["values"]
        self.assertEqual([picture[k] for k in ("frame_rate", "upscaler", "frame_generation")], ["60", "dlss", "4x"])
        native = b"frame_rate=40.0\nupscaler=2\nupscaler_mode=0.5\nhdr=1.000\nunknown=keep # F10\n"
        atomic_bytes(self.settings.native_picture, native)
        result = self.settings.save_graphics({"card_budget_mb": "8192"})["values"]
        self.assertEqual(self.settings.native_picture.read_bytes(), native)
        self.assertEqual([result[k] for k in ("frame_rate", "upscaler", "upscaler_mode", "hdr")], ["40", "fsr", "performance", True])
        self.assertNotIn("frame_rate", read_json(self.settings.picture, {}))
        self.settings.save_graphics({"frame_rate": "30"})
        self.assertIn(b"frame_rate=30\n", self.settings.native_picture.read_bytes())
        self.assertIn(b"unknown=keep # F10", self.settings.native_picture.read_bytes())
        for changes in ({"frame_rate": "120"}, {"upscaler": "off", "frame_generation": "2x"},
                        {"frame_generator": "fsr", "frame_generation": "3x"}, {"console": "series-s", "upscaler_mode": "native"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.settings.save_graphics(changes)
        self.assertEqual(self.paths.settings_json.read_bytes(), original)

    def test_migrate_global_triggers_axes_and_native_auxiliary_keys(self):
        original = b"RT = Mouse1\nLT = Mouse2\nMoveUp = T, Up\nA = Z\nRS = none\nLookLeft = J\nLookUp = NumAdd\n"
        legacy = b"profile = custom\nkeyboard_driving = 0\ncover = P\nshoot_key = X\naim_key = Z\nsprint = Space\nconfirm = Enter\n"
        atomic_bytes(self.paths.controls, original)
        old = self.paths.kernel / "larp-nvidia/controls.ini"
        atomic_bytes(old, legacy)
        atomic_bytes(old.with_name("club-work-vehicle"), b"on")
        raw = self.controls.prepare_controls().read_text()
        for row in ("RT = Mouse1, X", "LT = Mouse2, Z", "MoveUp = T, Up", "A = Z, Enter", "RS = none", "RB = P",
                    "LookUp = 0x6B", "LookLeft = J", "Prompts = keys", "KeyboardDriving = 1"):
            self.assertIn(row, raw)
        self.assertEqual(self.paths.controls.read_bytes(), original)
        self.assertEqual(old.read_bytes(), legacy)

    def test_radeon_minimum_and_adapter_order(self):
        self.addCleanup(gpu.supports_vodka.cache_clear)
        for model, mib, expected in (("AMD Radeon RX 6600 XT", 8140, True), ("Radeon RX 9070 XT", 16384, True),
                                     ("AMD Radeon RX 7900 XTX", 24576, True), ("Radeon RX 6500 XT", 4096, False),
                                     ("Radeon RX 5700 XT", 8192, False), ("Radeon 780M", 8192, False)):
            desc = SimpleNamespace(VendorId=0x1002, Description=model, DedicatedVideoMemory=mib << 20)
            with self.subTest(model=model), patch.object(gpu, "_adapters", return_value=[(None, desc)]):
                gpu.supports_vodka.cache_clear()
                self.assertEqual(gpu.supports_vodka(), expected)
        self.assertFalse(vodka.supports_radeon("v0.7.0"))
        self.assertTrue(vodka.supports_radeon("v0.8.1"))

    def test_current_f10_numeric_controls_preserve_comments_and_unknowns(self):
        raw = (b"\xef\xbb\xbf[picture]\r\nframe_rate=120.0\r\npanel_position=3\r\npanel_scale=1.25\r\n"
               b"menu_scale=0.85 ; on screen\r\noverlay_opacity=0.55\r\nupscaler_sharpener=2\r\n"
               b"upscaler_sharpening=1.000\r\nperf_alerts=2\r\nother=keep\r\n")
        atomic_bytes(self.settings.native_picture, raw)
        atomic_bytes(self.settings.picture, b'{"console":"series-x","custom":"keep"}')
        with patch.object(self.settings, "modern", return_value=True):
            expected = dict(frame_rate="120", panel_position="bottom-right", panel_scale="125%", menu_scale="85%",
                            overlay_opacity="55%", upscaler_sharpener="nis", upscaler_sharpening="1", perf_alerts="always")
            values = self.settings.graphics()["values"]
            self.assertEqual({k: values[k] for k in expected}, expected)
            self.settings.save_graphics(dict(menu_scale="115%", resolution="auto"))
            self.assertEqual(self.settings.native_picture.read_bytes(), raw.replace(b"0.85", b"115%"))
            self.assertEqual(read_json(self.settings.picture, {})["custom"], "keep")
            for changes in (dict(menu_scale="120%"), dict(frame_rate="240"), dict(overlay_opacity="35%"),
                            dict(upscaler="fsr", upscaler_sharpener="cas"), dict(resolution="auto; bad")):
                with self.assertRaises(ValueError):
                    self.settings.save_graphics(changes)
            self.settings.save_graphics(dict(upscaler="dlss", upscaler_sharpener="cas"))
            self.settings.save_graphics(dict(upscaler="fsr"))
            self.assertIn(b"upscaler_sharpener=rcas", self.settings.native_picture.read_bytes())

    def test_rollback_leaves_modern_launch_and_menu_preferences_intact(self):
        installed = {"version": "v0.8.1"}
        with patch("launcher.vodka.store.active", side_effect=lambda p, k: installed if k == "vodka" else None):
            changes = dict(frame_rate="120", panel_position="top-right", resolution="auto", upscaler_sharpener="nis")
            self.settings.save_graphics(changes)
            before = self.settings.native_picture.read_bytes()
            installed["version"] = "v0.7.7"
            old = self.settings.save_graphics({"skip_intro": True})["values"]
            self.assertNotIn("panel_position", old)
            self.assertNotEqual(old["resolution"], "auto")
            self.assertEqual(old["frame_rate"], "60")
            self.assertEqual(before, self.settings.native_picture.read_bytes())
            installed["version"] = "v0.8.1"
            new = self.settings.graphics()["values"]
            self.assertEqual({k: new[k] for k in changes}, changes)
            self.assertTrue(new["skip_intro"])

    def test_modern_effects_and_density_round_trip_without_rewriting_unrelated_f10_settings(self):
        raw = (b"[picture]\r\nfirst_person_fov=97.0\r\nupscaler_mode=auto\r\nmotion_blur=0\r\n"
               b"depth_of_field=on\r\ntraffic_density=0.65\r\ndraw_scale=1.25\r\n"
               b"crowd_density=40% ; custom\r\naim_vignette=1.0\r\nunknown=keep\r\n")
        atomic_bytes(self.settings.native_picture, raw)
        atomic_bytes(self.settings.picture, b'{"console":"series-s"}')
        with patch.object(self.settings, "modern", return_value=True):
            expected = dict(first_person_fov="97", upscaler_mode="auto", motion_blur="off",
                            depth_of_field="on", traffic_density="65%", draw_scale="125%",
                            crowd_density="40%", aim_vignette="on", heat_haze="default")
            actual = self.settings.graphics()["values"]
            self.assertEqual({k: actual[k] for k in expected}, expected)
            self.settings.save_graphics(dict(crowd_density="0%"))
            self.assertEqual(self.settings.native_picture.read_bytes(), raw.replace(b"40%", b"0%"))
            edits = dict(first_person_fov="120", heat_haze="off", aim_vignette="default", traffic_density="150%")
            result = self.settings.save_graphics(edits)["values"]
            self.assertEqual({k: result[k] for k in edits}, edits)
            for change in (dict(first_person_fov="121"), dict(draw_scale="0%"), dict(crowd_density="80%")):
                with self.assertRaises(ValueError):
                    self.settings.save_graphics(change)
        with patch.object(self.settings, "modern", return_value=False):
            legacy = self.settings.graphics()["values"]
            self.assertTrue(set(edits).isdisjoint(legacy))
            with self.assertRaises(ValueError):
                self.settings.save_graphics(dict(traffic_density="100%"))

    def test_modern_untouched_options_remain_under_core_control(self):
        with patch.object(self.settings, "modern", return_value=True):
            self.settings.save_graphics(dict(first_person=True, traffic_density="85%"))
            raw = self.settings.native_picture.read_bytes()
            saved = dict((key, entry[4].strip()) for _, _, key, entry in vodka._Ini(raw).entries())
            self.assertEqual(saved["traffic_density"], "85%")
            self.assertNotIn("crowd_density", saved)
            self.assertNotIn("heat_haze", saved)
            self.assertNotIn("overlay_opacity", saved)

    def test_090_picture_controls_follow_f10_and_hide_on_previous_candidates(self):
        installed = {"version": "v0.9.0"}
        with patch("launcher.vodka.store.active", side_effect=lambda p, k: installed if k == "vodka" else None):
            defaults = self.settings.graphics()["values"]
            self.assertEqual(defaults["texture_sharpness"], "sharp")
            self.assertTrue(defaults["anisotropic_filtering"])
            self.assertFalse(defaults["full_reflections"])
            self.settings.prepare_graphics()
            self.assertNotIn(b"texture_sharpness", self.settings.native_picture.read_bytes())
            raw = b"[picture]\ntexture_sharpness=1\nanisotropic_filtering=0\nfull_reflections=1\npanel_key=f3\n"
            atomic_bytes(self.settings.native_picture, raw)
            opts = self.settings.graphics()["values"]
            self.assertEqual(opts["texture_sharpness"], "soft")
            self.assertFalse(opts["anisotropic_filtering"])
            self.assertTrue(opts["full_reflections"])
            edits = dict(texture_sharpness="off", anisotropic_filtering=True, full_reflections=False)
            values = self.settings.save_graphics(edits)["values"]
            self.assertEqual({key: values[key] for key in edits}, edits)
            play_plans.validate(dict(format=play_plans.FORMAT, name="正式版", engine="vodka",
                                     variant="nvidia", graphics=values))
            installed["version"] = "v0.9.0-rc.4"
            self.assertTrue(set(edits).isdisjoint(self.settings.save_graphics(dict(frame_rate="40"))["values"]))
            with self.assertRaises(ValueError):
                self.settings.save_graphics(edits)
            installed["version"] = "v0.9.0"
            after = self.settings.graphics()["values"]
            self.assertEqual({key: after[key] for key in edits}, edits)
            self.assertIn(b"panel_key=f3", self.settings.native_picture.read_bytes())

    def test_vodka_09_f10_values_and_resolution_survive_stable_downgrade(self):
        installed = {"version": "v0.9.0-rc.4"}
        with patch("launcher.vodka.store.active", side_effect=lambda p, k: installed if k == "vodka" else None):
            self.settings.save_graphics({})
            raw = b"[picture]\nframe_pacing=0\ncolor_filter=25.0\nrain_fix=1\npanel_key=f3\n"
            atomic_bytes(self.settings.native_picture, raw)
            view = self.settings.graphics()
            self.assertFalse(view["values"]["frame_pacing"])
            self.assertEqual(view["values"]["color_filter"], "25%")
            self.assertEqual(view["values"]["rain_fix"], "on")
            choices = next(f["options"] for f in view["fields"] if f["key"] == "resolution")
            self.assertEqual(len({o["value"] for o in choices}), 25)
            saved = self.settings.save_graphics(dict(resolution="5120x2160", color_filter="75%",
                                                     frame_pacing=True, rain_fix="default"))["values"]
            self.assertEqual(saved["color_filter"], "75%")
            self.assertTrue(saved["frame_pacing"])
            self.assertEqual(saved["rain_fix"], "default")
            self.assertIn(b"panel_key=f3", self.settings.native_picture.read_bytes())
            play_plans.validate(dict(format=play_plans.FORMAT, name="RC", engine="vodka", variant="nvidia",
                                     graphics=saved))
            installed["version"] = "v0.8.1"
            stable = self.settings.save_graphics(dict(frame_rate="40"))["values"]
            self.assertNotIn("frame_pacing", stable)
            self.assertNotIn("color_filter", stable)
            self.assertNotIn("rain_fix", stable)
            self.assertNotEqual(stable["resolution"], "5120x2160")
            with self.assertRaises(ValueError):
                self.settings.save_graphics({"frame_pacing": False})
            installed["version"] = "v0.9.0"
            self.assertEqual(self.settings.graphics()["values"], dict(
                saved, frame_rate="40", texture_sharpness="sharp", anisotropic_filtering=True,
                full_reflections=False))

    def test_auto_size_defers_to_display_and_fixed_sizes_take_precedence(self):
        for w, h in [(3840, 1600), (5120, 2160), (5120, 1440), (2560, 1600), (7680, 4320)]:
            screen = dict(width=w, height=h)
            self.assertEqual(vodka._display_env("auto", "series-s", screen), {"LARP_ULTRAWIDE": "1"})
            fixed = vodka._display_env("3440x1440", "series-x", screen)
            self.assertEqual(fixed, {"LARP_RESOLUTION": "3440x1440", "LARP_ULTRAWIDE": "0"})
        self.assertEqual(vodka._display_env("auto", "series-s", None)["LARP_RESOLUTION"], "1920x1080")
        invalid = dict(width=8000, height=360)
        self.assertEqual(vodka._display_env("auto", "series-x", invalid)["LARP_RESOLUTION"], "3840x2160")

    def test_radeon_plan_respects_nvidia_profile_without_sending_dlss(self):
        update_json(self.paths.config_json, {"game_dir": str(self.paths.local / "game")})
        atomic_bytes(self.settings.picture, b'{"console":"series-s","resolution":"auto"}')
        original = b"upscaler=dlss\nframe_generator=1\nframe_generation=4x\nreflex=boost\nupscaler_sharpener=cas\n"
        atomic_bytes(self.settings.native_picture, original)
        rt = SimpleNamespace(paths=self.paths, bin=self.paths.bundle, exe=self.paths.bundle / "vodka.exe",
                             _fsr_libraries=lambda: (self.paths.bundle, self.paths.bundle))
        with patch.object(Paths, "selected_larp_variant", "amd"), patch.object(VodkaSettings, "modern", return_value=True), \
                patch.object(gpu, "primary_display", return_value=dict(width=5120, height=1440)):
            current = VodkaSettings(self.paths).graphics()
            self.assertNotIn("reflex", current["values"])
            self.assertEqual(current["values"]["frame_generation"], "off")
            play_plans.validate(dict(format=play_plans.FORMAT, engine="vodka", variant="amd",
                                     name="AMD", graphics=current["values"]))
            env = vodka.plan(rt, native=False, precompile=False)["envOverrides"]
            self.assertNotIn("LARP_RESOLUTION", env)
            self.assertNotIn("LARP_DLSS_PATH", env)
            self.assertEqual([env["LARP_" + k] for k in ("UPSCALER", "FRAME_GENERATOR", "FRAME_GENERATION", "REFLEX")],
                             ["fsr", "fsr", "off", "off"])
            args = vodka.plan(rt, native=False, precompile=True)["args"]
            self.assertEqual(args[-3:], ["--console", "series-s", "--pipelines"])
            self.assertEqual(original, self.settings.native_picture.read_bytes())

    def test_f10_partial_file_keeps_keys_and_migrates_work_mode_to_normal(self):
        raw = b"# F10\n[a]\nRB=Q\n[b]\nrb=Mouse5\nright_stick_mouse=RAlt\nkeyboard_driving=0 # old mode\nEnabled=0\n"
        atomic_bytes(self.controls.controls_path, raw)
        def bindings(view):
            return {b["key"]: b["value"] for scene in view["scenes"] for b in scene["bindings"]}
        view = self.controls.keyboard()
        self.assertNotIn("keyboard_driving", {r["key"] for r in view["mouse"]})
        self.assertEqual(self.controls.controls_path.read_bytes(), raw)
        expected = raw.replace(b"driving=0", b"driving=1").replace(b"Enabled=0", b"Enabled=1")
        self.assertEqual(self.controls.prepare_controls().read_bytes(), expected)
        self.assertEqual(self.controls.prepare_controls().read_bytes(), expected)
        self.assertEqual(bindings(view)["RB"], "Q, Mouse5")
        self.assertEqual(bindings(view)["RightStickMouse"], "RAlt")
        self.assertEqual(bindings(view)["Focus"], "CapsLock")
        self.assertEqual(bindings(view)["MoveUp"], "none")
        self.assertEqual(next(f["value"] for f in view["mouse"] if f["key"] == "sensitivity"), "0.045")
        view = self.controls.save_keys([dict(scene="global", key="RB", value="F"),
                                        dict(scene="global", key="LookUp", value="NumpadAdd")])
        self.assertEqual(bindings(view)["RB"], "F")
        self.assertEqual(bindings(view)["LookUp"], "0x6B")
        contents = self.controls.controls_path.read_bytes()
        self.assertIn(b"[b]", contents)
        self.assertIn(b"right_stick_mouse=RAlt", contents)
        self.assertNotIn(b"Mouse5", contents)
        with self.assertRaises(ValueError):
            self.controls.save_keys([dict(scene="global", key="RightStickMouse", value="Alt, Shift")])
        self.assertEqual(self.controls.controls_path.read_bytes(), contents)

    def test_adapter_uses_existing_script_host_and_installs_atomically(self):
        src = Path(__file__).resolve().parents[1] / work_input.BUNDLE_FOLDER
        for name in work_input.DIGESTS:
            atomic_bytes(self.paths.bundle / work_input.BUNDLE_FOLDER / name, (src / name).read_bytes())
        home = self.paths.player_for_engine("vodka")
        other = home / "bin/mods"
        player_host = (src / work_input.HOST).read_bytes() + b"player-owned host"
        atomic_bytes(other / work_input.HOST, player_host)
        work_input.prepare(self.paths)
        self.assertEqual((other / work_input.HOST).read_bytes(), player_host)
        self.assertEqual((other / work_input.PLUGIN).read_bytes(), (src / work_input.PLUGIN).read_bytes())
        self.assertFalse((home / "mods" / work_input.HOST).exists())
        (other / work_input.HOST).unlink()
        (other / work_input.PLUGIN).unlink()
        atomic_bytes(self.paths.bundle / work_input.BUNDLE_FOLDER / work_input.PLUGIN, b"damaged")
        with self.assertRaisesRegex(ValueError, "校验"):
            work_input.prepare(self.paths)
        self.assertFalse((home / "mods" / work_input.HOST).exists())

    def test_driving_work_and_fishing_edit_the_actual_shared_bindings(self):
        view = self.controls.save_keys([dict(scene="work", key="MoveUp", value="T, Up"),
                                        dict(scene="fishing", key="LookRight", value="Num6")])
        rows = {s["id"]: {r["key"]: r for r in s["bindings"]} for s in view["scenes"]}
        for scope in ("global", "car", "work"):
            self.assertEqual(rows[scope]["MoveUp"]["value"], "T, Up")
        for scope in ("global", "fishing", "work"):
            self.assertEqual(rows[scope]["LookRight"]["value"], "Num6")
        self.assertEqual(rows["work"]["MoveUp"]["bindingScene"], "global")
        self.assertNotIn("bindingScene", rows["car"]["Handbrake"])
        self.assertEqual(self.controls.controls_path.read_text().count("MoveUp ="), 1)

    def test_moving_script_host_relocates_only_club_adapter(self):
        src = Path(__file__).resolve().parents[1] / work_input.BUNDLE_FOLDER
        for name in work_input.DIGESTS:
            atomic_bytes(self.paths.bundle / work_input.BUNDLE_FOLDER / name, (src / name).read_bytes())
        home = self.paths.player_for_engine("vodka")
        work_input.prepare(self.paths)
        other = home / "bin/mods"
        other.mkdir(parents=True)
        (home / "mods" / work_input.HOST).rename(other / work_input.HOST)
        atomic_bytes(home / "mods/player.asi", b"player")
        work_input.prepare(self.paths)
        self.assertTrue((other / work_input.PLUGIN).is_file())
        self.assertFalse((home / "mods" / work_input.PLUGIN).exists())
        self.assertEqual((home / "mods/player.asi").read_bytes(), b"player")
