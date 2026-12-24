from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from launcher import crash_reports, dlss5, larp_picture as lp, play_plans
from launcher.amd_settings import AmdSettings
from launcher.paths import Paths, atomic_bytes, update_json
from launcher.settings import Settings, _Ini
from launcher.runtime import Runtime

ROOT = Path(__file__).resolve().parents[1]


class Picture14(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = Paths.for_user(self.root / "bundle", self.root / "profile")
        atomic_bytes(self.paths.bundle / "component-defaults.json", (ROOT / "launcher/component-defaults.json").read_bytes())
        self.nv = Settings(self.paths)
        self.amd = AmdSettings(self.paths)
        self.file = self.paths.shared_settings
        self.menu = self.file.with_name("menu_style.ini")
        for name, value in (("launcher.gpu.preferred_larp_variant", "nvidia"), ("launcher.runtime._processes", {})):
            p = patch(name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_versions_and_variants(self):
        for amd in (True, False):
            self.assertTrue(lp.supported(self.paths, amd))
        for tag, enabled in [("v1.3.1", False), ("v1.4", True), ("v1.4-amd-rc.1", True), ("v1.4.1", True)]:
            with patch.object(lp.component_store, "active", return_value=dict(version=tag)):
                self.assertEqual(bool(self.nv.graphics().get("native14")), enabled)
        self.assertNotIn("reflex", self.amd.graphics()["values"])
        self.assertNotIn("antilag2", self.nv.graphics()["values"])

    def test_rc2_controls_follow_the_active_engine_and_survive_downgrade(self):
        self.assertFalse(self.nv.graphics()["values"]["native_16bit"])
        self.assertNotIn("ray_reconstruction", self.amd.graphics()["values"])
        self.nv.save_graphics(dict(upscaler="dlss", ray_reconstruction=True, native_16bit=True))
        self.assertIn(b"ray_reconstruction = on", self.file.read_bytes())
        self.assertNotIn(b"native_16bit", self.file.read_bytes())
        self.assertFalse(self.amd.graphics()["values"]["native_16bit"])
        self.amd.save_graphics(dict(native_16bit=True))
        self.assertTrue(self.amd.graphics()["values"]["native_16bit"])
        self.nv.save_graphics(dict(upscaler="fsr"))
        self.assertFalse(self.nv.graphics()["values"]["ray_reconstruction"])
        with self.assertRaises(ValueError):
            self.nv.save_graphics(dict(ray_reconstruction=True))
        with patch.object(lp, "_version", return_value="v1.4-rc.1"):
            self.assertNotIn("ray_reconstruction", self.nv.graphics()["values"])
            self.assertNotIn("native_16bit", self.nv.graphics()["values"])
        self.assertTrue(self.nv.graphics()["values"]["native_16bit"])

    def test_rc3_reservation_is_opt_in_per_adapter_and_ignored_by_rc2(self):
        game = self.root / "game"
        atomic_bytes(game / "game_scarlett_master.exe", b"test")
        atomic_bytes(game / "MicrosoftGame.config", b"test")
        update_json(self.paths.config_json, {"game_dir": str(game)})
        rt = Runtime(self.paths)
        with patch.object(rt, "_sdk", return_value=game):
            self.assertNotIn("LARP_VRAM_RESERVE", rt.plan()["envOverrides"])
            self.assertFalse(self.nv.graphics()["values"]["vram_reserve"])
            view = self.nv.save_graphics({"vram_reserve": True})
            self.assertFalse(self.amd.graphics()["values"]["vram_reserve"])
            play_plans.validate(dict(format=play_plans.FORMAT, name="小显存", engine="larp",
                                     variant="nvidia", graphics=view["values"]))
            self.assertEqual(rt.plan()["envOverrides"]["LARP_VRAM_RESERVE"], "1")
            for flags in (dict(native=True), dict(compatibility=True), dict(precompile=True)):
                self.assertNotIn("LARP_VRAM_RESERVE", rt.plan(**flags)["envOverrides"])
            with patch.object(lp, "_version", return_value="v1.4-rc.2"):
                self.assertNotIn("vram_reserve", self.nv.graphics()["values"])
                self.assertNotIn("LARP_VRAM_RESERVE", rt.plan()["envOverrides"])
                with self.assertRaises(ValueError):
                    self.nv.save_graphics({"vram_reserve": True})
            self.assertTrue(self.nv.graphics()["values"]["vram_reserve"])
            self.nv.save_graphics({"vram_reserve": False})
            self.amd.save_graphics({"vram_reserve": True})
            self.assertFalse(self.nv.graphics()["values"]["vram_reserve"])
            self.assertTrue(self.amd.graphics()["values"]["vram_reserve"])

    def test_map_compat_is_a_launcher_preference_for_nvidia_only(self):
        self.assertEqual(self.nv.graphics()["values"]["map_compat"], "auto")
        self.assertNotIn("map_compat", self.amd.graphics()["values"])
        for value in ("on", "off", "auto"):
            self.nv.save_graphics({"map_compat": value})
            self.assertEqual(self.nv.graphics()["values"]["map_compat"], value)
        self.assertFalse(self.menu.exists() or self.file.exists())
        with self.assertRaises(ValueError):
            self.nv.save_graphics({"map_compat": True})

    def test_map_pool_obeys_budget_and_existing_higher_settings(self):
        mem = dict(samples=6, vramMiB=7956, usedMiB=5414, budgetMiB=6961, overBudgetCount=0)
        version = "v1.4-rc.1"
        self.assertEqual(lp.map_stream_budget(version, {}, mem), 2865)
        self.assertEqual(lp.map_stream_budget(version, {}, dict(mem, budgetMiB=7500)), 3072)
        self.assertEqual(lp.map_stream_budget(version, {}, dict(mem, usedMiB=6000)), 2593)
        for overrides in (dict(usedMiB=6840), dict(usedMiB=0), dict(samples=2), dict(overBudgetCount=1),
                          dict(vramMiB=6144), dict(vramMiB=12288), dict(budgetMiB="7000")):
            self.assertIsNone(lp.map_stream_budget(version, {}, dict(mem, **overrides)))
        for saved in (dict(card_budget_mb="6144"), dict(stream_budget_mb="4096"), dict(card_budget_mb="bad")):
            self.assertIsNone(lp.map_stream_budget(version, saved, mem))
        for v in ("v1.3.1", "v1.4", "v1.4-rc.2", None):
            self.assertIsNone(lp.map_stream_budget(v, {}, mem))

    def test_all_experiment_tokens_survive_save_and_export(self):
        for adapter in (self.nv, self.amd):
            fields = [f for f in adapter.graphics()["fields"] if f.get("experimental")]
            self.assertEqual(len(fields), 80)
            for i in range(max(len(f["options"]) for f in fields)):
                updates = {f["key"]: f["options"][i % len(f["options"])]["value"] for f in fields}
                view = adapter.save_graphics(updates)
                self.assertEqual({k:view["values"][k] for k in updates}, updates)
                play_plans.validate(dict(format=play_plans.FORMAT, engine="larp", variant=view["variant"],
                                         name="画质", graphics=view["values"]))

    def test_aliases_sections_format_f10_and_no_extra_json(self):
        before = b"\xef\xbb\xbf[picture]\r\nexposure = -0.25 ; note\r\n[untested]\r\nlod_scale = 2\r\n[layer]\r\ncustom = x\r\n"
        atomic_bytes(self.file, before)
        self.assertEqual(self.nv.graphics()["values"]["object_detail_distance"], "2")
        self.nv.save_graphics(dict(object_detail_distance="4", panel_color="forest", perf_overlay="mini",
                                    exposure="+0.25", preload_threads="4", water_quality="medium"))
        after = self.file.read_bytes()
        self.assertTrue(after.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"exposure = +0.25 ; note\r\n", after)
        self.assertIn(b"lod_scale = 4\r\n", after)
        self.assertNotIn(b"object_detail_distance", after)
        values = _Ini(after).values()
        self.assertEqual(values["untested", "water_quality"], "medium")
        self.assertEqual(values["layer", "preload_threads"], "4")
        self.assertEqual(values["layer", "custom"], "x")
        self.assertFalse(self.paths.settings_json.exists())
        self.assertNotIn(b"[", self.menu.read_bytes())
        self.menu.write_bytes(b"panel_color = navy\n")
        self.assertEqual(self.nv.graphics()["values"]["perf_overlay"], "0")
        self.assertEqual(self.nv.graphics()["values"]["panel_color"], "navy")

    def test_startup_respects_native_and_f10_restore_and_high_cap(self):
        update_json(self.paths.settings_json, dict(card_budget_mb="8192", display_mode="borderless", frame_rate="120", other=1))
        atomic_bytes(self.file, b"[picture]\nresolution = 1920x1080\nframe_rate = 120\n")
        atomic_bytes(self.menu, b"panel_color = wine\n")
        lp.Picture(self.paths).save({}, initialize=True)
        self.assertIn(b"frame_rate = default", self.file.read_bytes())
        v = self.nv.graphics()["values"]
        self.assertEqual((v["frame_rate"], v["card_budget_mb"]), ("120", "8192"))
        self.menu.write_bytes(b"panel_color = wine\n")
        self.assertEqual(self.nv.graphics()["values"]["card_budget_mb"], "")
        self.assertEqual(self.nv.graphics()["values"]["display_mode"], "windowed")
        env = lp.Picture(self.paths).environment(dict(LARP_FRAME_RATE="120", LARP_RESOLUTION="1920x1080", LARP_UPSCALER="off"))
        self.assertNotIn("LARP_RESOLUTION",env)
        self.assertEqual(env["LARP_FRAME_RATE"], "120")
        self.assertEqual(env["LARP_UPSCALER"], "off")
        self.nv.save_graphics(dict(frame_rate="60"))
        self.assertNotIn("LARP_FRAME_RATE",lp.Picture(self.paths).environment(dict(LARP_FRAME_RATE="60")))
        atomic_bytes(self.file, b"[picture]\nframe_rate = default\n")
        self.assertEqual(self.nv.graphics()["values"]["frame_rate"], "default")

    def test_amd_isolated_defaults_and_invalid_combinations(self):
        self.nv.save_graphics(dict(frame_generator="dlss", frame_generation="4x", upscaler="dlss"))
        before = self.file.read_bytes()
        self.amd.prepare_graphics()
        self.amd.save_graphics(dict(antilag2="on", frame_rate="40", panel_corner="bottom-right"))
        self.assertEqual(self.amd.graphics()["values"]["upscaler"], "fsr")
        self.assertEqual(self.amd.graphics()["values"]["antilag2"], "on")
        for change in [dict(unknown="x"), dict(exposure="+10"), dict(frame_generator="fsr"),
                       dict(frame_generator="ditto"), dict(upscaler="off"), dict(advisor=1)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.nv.save_graphics(change)
        self.assertEqual(self.file.read_bytes(), before)

    def test_legacy_plan_and_downgrade(self):
        app = Mock(paths=self.paths)
        app.picture_view.return_value = self.nv.graphics()
        plan = dict(engine="larp",variant="nvidia",format=play_plans.FORMAT,name="旧版",
                    graphics=dict(frame_rate="120", perf_overlay=True))
        play_plans.validate(plan)
        changes = play_plans.Plans(app)._changes(plan, {"graphics"})["graphics"]
        self.assertEqual(changes, dict(frame_rate="120", perf_overlay="1"))
        with patch.object(lp, "supported", return_value=False):
            app.picture_view.return_value = self.nv.graphics()
            plan["graphics"] = dict(water_quality="high")
            with self.assertRaisesRegex(ValueError, "1.4"):
                play_plans.Plans(app)._changes(plan, {"graphics"})

    def test_real_launch_plan_with_native_and_original_rendering(self):
        game = self.root / "game"
        for name in ("MicrosoftGame.config", "game_scarlett_master.exe"):
            atomic_bytes(game / name, b"dummy")
        update_json(self.paths.config_json, dict(game_dir=str(game)))
        self.nv.save_graphics(dict(console="series-s", upscaler="dlss", frame_generator="dlss",
            frame_generation="3x", card_budget_mb="5000", language="en", fg_backend="streamline"))
        runtime = Runtime(self.paths)
        with patch.object(runtime, "_sdk", return_value=game):
            plan = runtime.plan()
            for name in ("LARP_FRAME_GENERATION", "LARP_LANGUAGE", "LARP_UPSCALER"):
                self.assertNotIn(name,plan["envOverrides"])
            self.assertNotIn("--console",plan["args"])
            self.assertNotIn("--card-budget",plan["args"])
            native = runtime.plan(native=True)["envOverrides"]
            self.assertEqual(native["LARP_FRAME_GENERATION"],"off")
            self.assertEqual(native["LARP_UPSCALER"],"off")

    def test_dlss5_profiles_keep_user_overrides(self):
        ini = dlss5.root(self.paths) / "ReShade.ini"
        atomic_bytes(ini,b"[INPUT]\nKeyOverlay=117,0,0,0\n[RenoDX.DLSS5]\nNRDetailStability=1\nOther=4\n")
        with patch.object(dlss5.packages,"complete",return_value=True):
            for mode in ("performance", "performance", "standard"):
                dlss5.set_profile(self.paths, mode)
                self.assertEqual(dlss5.profile(self.paths),mode)
            self.assertIn("F6",dlss5.hotkeys(self.paths))
            self.assertIn(b"Other=4",ini.read_bytes())
            self.assertIn(b"NRDetailStability=1",ini.read_bytes())

    def test_hang_recovers_from_matching_legacy_log_and_excludes_resolved_waits(self):
        log = ('WARN Streamline: DLSS Frame Generation is on, but no generated frame was shown\n'
               'WARN larp_gpu::host: card wait: not ended after 10 s what="the relay"\n')
        issue = dict(engine="larp",report="GTA6Club-crash-game-test.zip",
                     failure=dict(exitHex="0xCFFFFFFF",kind="游戏异常退出"))
        atomic_bytes(self.paths.local / "logs/game-test.log", log.encode())
        recovery = crash_reports.previous_hang(self.paths, issue)
        self.assertTrue(recovery["failure"]["cardWait"])
        self.assertTrue(recovery["failure"]["streamlineNoFrames"])
        self.assertIn("card wait:",crash_reports._clean(log))
        self.assertFalse(crash_reports._unresolved_wait(log+'card wait: ended after all what="the relay" ms=15001'))
        self.assertEqual(crash_reports.previous_hang(self.paths,dict(issue,report="../game-test.zip"))["failure"],issue["failure"])

    def test_gpu_preset_preserves_resolution_and_super_resolution_without_a_crash(self):
        from bridge import Desktop
        shell = Desktop(self.paths)
        chosen = shell.picture_preset("gpuSafe", "larp")
        self.assertEqual(chosen, dict(frame_rate="60", frame_generation="off", reflex="off",
                                     fg_backend="ngx", mfg_unlocker=False))
        self.assertFalse(self.file.exists())
        with patch("launcher.gpu.preferred_larp_variant",return_value="amd"), self.assertRaises(ValueError):
            shell.picture_preset("gpuSafe", "larp")

    def test_gpu_recovery_is_limited_to_the_current_failed_session(self):
        from bridge import Desktop
        shell = Desktop(self.paths)
        self.nv.save_graphics(dict(frame_rate="120", resolution="2560x1440", frame_generation="3x",
            frame_generator="dlss", upscaler="dlss", fg_backend="streamline"))
        shell.sessions.state["failure"] = dict(id="a", engine="larp", variant="nvidia", failure=dict(kind="显卡队列等待超时"))
        with patch.object(shell.runtime,"info",return_value=dict(running=False)):
            with self.assertRaises(ValueError):
                shell.apply_gpu_recovery(dict(id="b"),"larp")
            shell.sessions.state["failure"]["failure"] = dict(kind="显卡设备异常", deviceError="0x887A0005")
            with self.assertRaises(ValueError):
                shell.apply_gpu_recovery(dict(id="b"),"larp")
            v=shell.apply_gpu_recovery(dict(id="a"),"larp")["values"]
        self.assertEqual((v["resolution"], v["upscaler"]), ("2560x1440","dlss"))
        self.assertEqual((v["frame_rate"],v["fg_backend"],v["frame_generation"],v["reflex"]),("60","ngx","off","off"))
