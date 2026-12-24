"""Session recovery must work even if the window or the game exits unexpectedly."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, PropertyMock

from bridge import Desktop
from launcher import xess_cuda
from launcher.paths import Paths, update_json, read_json, atomic_bytes


class PlaySessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for context in (patch.dict(os.environ, LOCALAPPDATA=folder.name),
                        patch.object(Paths, "selected_larp_variant", new_callable=PropertyMock, return_value="nvidia"),
                        patch("launcher.runtime._processes", return_value={}),
                        patch("launcher.play_sessions._processes", return_value={})):
            context.start()
            self.addCleanup(context.stop)
        self.paths = Paths.for_user(Path(__file__).resolve().parents[1], folder.name)
        update_json(self.paths.local / "first-run-v1.json", dict(state="completed", playerReady=True, cacheRevision=3))
        self.app = Desktop(self.paths)
        self.app.save_picture({"frame_rate":"60"})

    def start(self):
        def player():
            engine, variant = self.app._scope()
            self.job = dict(kind="game", engine=engine, variant=variant, status="running", pid=99999,
                            sessionTag=self.app.runtime.session_tag, log="game-isolated.log")
            update_json(self.app.runtime.session_file, self.job)
            return self.job
        with patch.object(self.app, "terms", return_value={"accepted":True}), \
             patch.object(self.app.runtime, "launch", side_effect=player), \
             patch("bridge.radio_tools.follow_game", return_value=None):
            return self.app.run("launch", {})

    def end(self, status="completed"):
        self.job["status"] = status
        update_json(self.app.runtime.session_file, self.job)
        self.app.runtime.session_finished(self.job)
        self.assertFalse(self.app.sessions.error)

    def restore(self, key="all"):
        return self.app.run("restoreSession", {"id": self.app.sessions.overview()["crash"], "key": key})

    def test_whole_session_score_is_bound_to_completed_game(self):
        self.start()
        log=self.paths.local/"logs"/self.job["log"]
        line="2026-12-08T10:00:{:02d}Z INFO larp_gpu::host: 60.0 fps, 16.7 ms/frame\n"
        atomic_bytes(log,"".join(line.format(i) for i in range(5,50,5)).encode())
        params={"pid":self.job["pid"]}
        self.assertEqual(self.app.run("finishedScore", params),{})
        self.end()
        self.assertEqual(self.app.run("finishedScore", params)["score"],100)
        self.assertEqual(self.app.run("finishedScore", {"pid":1}),{})
        atomic_bytes(log,line.format(5).encode())
        self.assertEqual(self.app.run("finishedScore", params),{})

    def record_crash(self):
        if not (self.paths.bundle / "runtime/Larp/bundled-mods/vicetrack.dll").is_file():
            self.skipTest("Requires the optional ViceTrack test DLL")
        self.start()
        self.end()
        self.app.save_picture({"frame_rate": "120"})
        self.app.set_mod("vicetrack", True, refresh=False)
        self.start()
        self.end("failed")

    def test_gpu_recovery_does_not_mark_the_crashing_settings_as_stable(self):
        self.record_crash()
        stable = self.app.sessions.state["stable"]
        self.start()
        self.job.update(gpuRecovery=True, compatibility=True)
        with patch("launcher.insights.remember") as remember:
            self.end()
            remember.assert_not_called()
        self.assertEqual(self.app.sessions.state["stable"], stable)
        self.assertNotIn("failure", self.app.sessions.state)

    def test_restore_one_setting_persists_without_launching(self):
        self.record_crash()
        self.assertEqual(self.app.picture_view()["values"]["frame_rate"], "120")
        with patch.object(self.app.runtime, "launch") as launch:
            status = self.restore("graphics/frame_rate")
            launch.assert_not_called()
        self.assertEqual(status["restored"], ["graphics/frame_rate"])
        self.assertTrue(status["canRestore"])
        self.app = Desktop(self.paths)
        self.assertEqual(self.app.sessions.overview()["restored"], ["graphics/frame_rate"])
        self.assertEqual(self.app.picture_view()["values"]["frame_rate"], "60")
        self.assertTrue(self.app.sessions.capture()["mods"]["vicetrack"])
        self.restore("mod/vicetrack")
        self.assertFalse(self.app.sessions.capture()["mods"]["vicetrack"])
        self.start()
        self.end()
        self.assertFalse(self.app.sessions.overview()["crash"])

    def test_failed_keyboard_save_rolls_back_input_options(self):
        menu = self.paths.shared_settings.with_name("menu_style.ini")
        before = b"[options]\nprompts=keys\n; keep player comment\n"
        atomic_bytes(menu, before)
        args = dict(engine="larp", variant="nvidia", stickLayout="club", options={"prompts":"xbox"},
                    changes=[dict(scene="global", key="MoveUp", value="NonexistentButton")])
        with self.assertRaises(ValueError):
            self.app.run("saveKeys", args)
        self.assertEqual(menu.read_bytes(), before)
        with self.assertRaises(ValueError):
            self.app.run("saveKeys", dict(args, changes=[], variant="amd"))
        self.assertEqual(menu.read_bytes(), before)
        self.app.run("saveKeys", dict(args, changes=[]))
        self.assertIn(b"xbox", menu.read_bytes())

    def test_vram_recovery_requires_same_session_and_explicit_xess_consent(self):
        prefs = xess_cuda.prefs(self.paths)
        update_json(prefs, dict(enabled=True,multiplier="3x"))
        self.app.save_picture({"resolution":"2560x1440", "texture_detail":"1 level down", "skip_bink": True})
        with self.assertRaises(ValueError):
            self.app.run("applyVram8", dict(engine="larp"))
        issue = dict(id="current", engine="larp", variant="nvidia", videoMemory=dict(overBudgetCount=3))
        self.app.sessions.state["failure"] = issue
        args = dict(id="current", engine="larp", disableXess=True)
        for invalid in (dict(id="old"),dict(engine="vodka"),dict(disableXess=False)):
            with self.assertRaises(ValueError):
                self.app.run("applyVram8", dict(args, **invalid))
        with patch.object(self.app.runtime,"info",return_value={"running":True}), self.assertRaises(ValueError):
            self.app.run("applyVram8",args)
        self.assertTrue(read_json(prefs, {})["enabled"])
        self.assertEqual(self.app.picture_view()["values"]["resolution"], "2560x1440")
        result = self.app.run("applyVram8", args)
        self.assertEqual(result["disabled"], ["xess-cuda"])
        values = result["graphics"]["values"]
        self.assertEqual((values["resolution"],values["texture_detail"]), ("1920x1080", "2 levels down"))
        self.assertFalse(values["skip_bink"])
        self.assertFalse(read_json(prefs, {})["enabled"])

    def test_failed_graphics_save_keeps_previous_picture_and_xess(self):
        prefs = xess_cuda.prefs(self.paths)
        update_json(prefs, dict(enabled=True,multiplier="4x"))
        picture = self.app.picture_view()["values"]
        before = prefs.read_bytes()
        args = dict(engine="larp",variant="nvidia",preference="vram8",disableXess=True,changes={"frame_rate":"120"})
        with patch.object(self.app, "picture_view", side_effect=OSError("disk unavailable")), self.assertRaises(OSError):
            self.app.run("saveGraphics", args)
        self.assertEqual(prefs.read_bytes(),before)
        self.assertEqual(self.app.picture_view()["values"],picture)

    def test_amd_recovery_leaves_nvidia_picture_and_cuda_preference_untouched(self):
        nvidia = self.paths.settings_json.read_bytes()
        prefs = xess_cuda.prefs(self.paths)
        update_json(prefs,dict(enabled=True))
        self.app.sessions.state["failure"] = dict(id="radeon", engine="larp", variant="amd", videoMemory=dict(overBudgetCount=1))
        with self.assertRaises(ValueError):
            self.app.run("applyVram8", dict(engine="larp", id="radeon"))
        with patch.object(Paths, "selected_larp_variant", "amd"), patch.object(self.app.health,"hardware",return_value={}):
            result = self.app.run("applyVram8", dict(engine="larp", id="radeon"))
        values = result["graphics"]["values"]
        self.assertEqual((values["upscaler"],values["frame_generation"],values["texture_detail"]), ("fsr","off","2 levels down"))
        self.assertEqual(self.paths.settings_json.read_bytes(),nvidia)
        self.assertTrue(read_json(prefs,{})["enabled"])

    def test_restore_all_preserves_saves_and_route(self):
        self.record_crash()
        atomic_bytes(self.paths.saves / "slot", b"keep")
        self.app.world_map.set_route(["dock"])
        status = self.restore()
        self.assertFalse(status["crash"])
        self.assertEqual(self.app.picture_view()["values"]["frame_rate"], "60")
        self.assertFalse(self.app.sessions.capture()["mods"]["vicetrack"])
        self.assertEqual((self.paths.saves / "slot").read_bytes(), b"keep")
        self.assertEqual(self.app.world_map.route(), ["dock"])

    def test_restore_requires_clean_session_and_current_failure(self):
        self.start()
        self.end("failed")
        stale = self.app.sessions.overview()
        self.assertFalse(stale["canRestore"])
        with self.assertRaises(ValueError):
            self.restore()
        self.record_crash()
        with self.assertRaises(ValueError):
            self.app.run("restoreSession", {"id": stale["crash"], "key": "all"})
        with self.assertRaises(ValueError):
            self.restore("graphics/resolution")
        self.assertEqual(self.app.picture_view()["values"]["frame_rate"], "120")

    def test_reopen_after_exit_and_ignore_late_notification(self):
        self.start()
        self.end()
        self.app.save_picture({"frame_rate": "120"})
        old = self.start()
        update_json(self.app.runtime.session_file, {"status": "failed", "crashReport": "fixture.zip"})
        self.app = Desktop(self.paths)
        self.assertTrue(self.app.sessions.overview()["canRestore"])
        self.assertEqual(self.app.picture_view()["values"]["frame_rate"], "120")
        self.start()
        self.app.sessions.finish(dict(old, status="completed"))
        self.assertTrue(self.app.sessions.overview()["pending"])
        with self.assertRaises(ValueError):
            self.restore()
        self.end()
        self.assertFalse(self.app.sessions.overview()["crash"])

    def test_keyboard_change_stays_until_explicit_restore(self):
        self.start()
        self.end()
        layout = self.app.settings.stick_layout
        self.app.save_keyboard([dict(scene="global", key="MoveUp", value="Y")], "larp", "nvidia", layout)
        self.start()
        self.end("failed")
        self.assertIn("keyboard", [row["key"] for row in self.app.sessions.overview()["changes"]])
        self.restore("keyboard")
        self.assertEqual(self.app.sessions.capture()["keyboard"], self.app.sessions.state["stable"]["keyboard"])

    @patch.object(Paths, "offers_vodka", True)
    def test_engine_switch_persists_until_explicit_restore(self):
        select = self.app.runtime._engine
        with patch.object(self.app.runtime, "_engine", side_effect=lambda key: dict(select(key), ready=True)):
            self.start()
            self.end()
            self.app.runtime.select_engine("vodka")
            self.start()
            self.end("failed")
            self.assertEqual(self.app._scope(), ("vodka", "nvidia"))
            self.restore("engine")
            self.assertEqual(self.app._scope(), ("larp", "nvidia"))

    def test_restore_failure_undoes_partial_writes(self):
        self.record_crash()
        original = self.paths.settings_json.read_bytes()
        with patch.object(self.app, "set_mod", side_effect=ValueError("busy")):
            with self.assertRaisesRegex(ValueError, "busy"):
                self.restore()
        self.assertFalse(self.app.sessions.overview()["pending"])
        self.assertEqual(self.paths.settings_json.read_bytes(), original)
        self.assertTrue(self.app.sessions.capture()["mods"]["vicetrack"])
        self.restore()
        self.assertEqual(self.app.picture_view()["values"]["frame_rate"], "60")

    def test_reopen_after_interrupted_restore_keeps_external_edits(self):
        self.record_crash()
        with patch.object(self.app, "set_mod", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.restore()
        self.assertTrue(self.app.sessions.overview()["pending"])
        update_json(self.paths.settings_json, {"unrelated": 123})
        ini = self.paths.shared_settings
        atomic_bytes(ini, ini.read_bytes() + b"\r\n[audio]\r\nmusic = 17\r\n")
        self.app = Desktop(self.paths)
        self.assertFalse(self.app.sessions.overview()["pending"])
        self.assertEqual(self.app.picture_view()["values"]["frame_rate"], "120")
        self.assertEqual(read_json(self.paths.settings_json, {})["unrelated"], 123)
        self.assertIn(b"music = 17", ini.read_bytes())
        self.assertTrue(self.app.sessions.overview()["canRestore"])

    def test_failed_launch_does_not_leave_a_pending_session(self):
        with patch.object(self.app.runtime, "launch", side_effect=ValueError("interrupted")):
            with self.assertRaisesRegex(ValueError, "interrupted"):
                self.app.sessions.launch()
        self.assertNotIn("pending", read_json(self.app.sessions.path, {}))

    def test_optional_diagnostics_failure_does_not_block_play(self):
        with patch.object(self.app.sessions, "capture", side_effect=ValueError("extension unavailable")):
            self.start()
            self.end()
        self.assertFalse(self.app.sessions.overview()["pending"])

    def test_progress_is_only_from_the_launched_game(self):
        self.start()
        update_json(self.app.runtime.session_file, {"engine": "vodka"})
        atomic_bytes(self.paths.local / "logs" / self.job["log"], b"PROGRESS 17/100\n")
        state = self.app.run("launchProgress", {"pid": self.job["pid"]})
        self.assertEqual((state["percent"], state["completed"], state["total"]), (17, 17, 100))
        self.assertTrue(self.app.run("launchProgress", {"pid": 9898})["ended"])
        self.end()
        self.assertTrue(self.app.run("launchProgress", {"pid": self.job["pid"]})["ended"])
