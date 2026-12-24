import hashlib
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge import Desktop
from launcher.paths import Paths, atomic_bytes


class PlayerFlowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = Paths.for_user(self.root / "program", self.root / "profile")
        self.app = Desktop(self.paths)

    def tearDown(self):
        # A skipped save import may still be discarding its temporary files.
        worker = self.app.first_run._thread
        if worker is not None:
            worker.join(8)
            self.assertFalse(worker.is_alive())

    def title_folder(self, ident):
        folder = self.root / ident
        folder.mkdir()
        (folder/"game_scarlett_master.exe").write_bytes(b"test file")
        (folder/"MicrosoftGame.Config").write_text(
            '<Game><TitleId>'+ident+'</TitleId><Identity Version="1.0.2.1"/><ExecutableList>'
            '<Executable Name="game_scarlett_master.exe"/></ExecutableList></Game>', encoding="utf-8")
        return folder

    def test_keyboard_overlay_uses_active_extensions_and_their_saved_keys(self):
        active = {"enabled": True, "hotkey": "F2", "actionHotkey": "F1", "firstPersonHotkey": "Scroll Lock"}
        atomic_bytes(self.app.mods.registry, b'{"catalog":{"vicetrack":true}}')
        with patch.object(self.app.worldsmith, "item", return_value=active), \
                patch.object(self.app.mods, "trainer_enabled", return_value=True), \
                patch("bridge.florinida.enabled", return_value=True):
            keys = self.app.keyboard_view(("larp", "nvidia"))["extensionHotkeys"]
            self.assertEqual(keys["F2"], "Worldsmith 菜单")
            self.assertEqual(keys["F8"], "成就记录")
            self.assertEqual(keys["T"], "巡警电台")
            self.assertNotIn("Ctrl+F5", keys)
            self.assertEqual(keys["Scroll Lock"], "Worldsmith 第一人称")
            self.assertEqual(keys["F4"], "GHST 菜单")
            active["enabled"] = False
            atomic_bytes(self.app.mods.registry, b'{"catalog":{"vicetrack":false}}')
            keys = self.app.keyboard_view(("larp", "nvidia"))["extensionHotkeys"]
            self.assertNotIn("F2", keys)
            self.assertNotIn("F8", keys)

    def test_update_check_is_separate_from_install_and_reports_blocking_work(self):
        with patch.object(self.app.updates, "start_check", return_value={"state": "checking"}) as start, \
                patch.object(self.app.updates, "install", return_value={"state": "applying"}) as install, \
                patch("bridge.game_running", return_value=False) as playing, \
                patch.object(self.app.first_run, "status", return_value={"state": "cache", "playerReady": True}), \
                patch.object(self.app.graphics_sdk, "status", return_value={"transfer": {"state": "idle"}}) as sdk, \
                patch.object(self.app.cache_tools, "_busy", return_value=False) as cache:
            self.assertEqual(self.app.run("startUpdateCheck", {}), {"state": "checking"})
            start.assert_called_once_with()
            self.assertEqual(self.app.run("updatePromptBlocker", {}), "")
            install.assert_not_called()

            for mock, active, quiet in [(playing, True, False),
                                        (sdk, {"transfer": {"state": "downloading"}}, {"transfer": {"state": "idle"}}),
                                        (cache, True, False)]:
                mock.return_value = active
                self.assertTrue(self.app.run("updatePromptBlocker", {}))
                with self.assertRaises(ValueError):
                    self.app.run("installUpdate", {"token": "release"})
                mock.return_value = quiet
            self.app._downloads.add("darner")
            self.assertTrue(self.app.run("updatePromptBlocker", {}))
            install.assert_not_called()
            self.app._downloads.clear()
            self.assertEqual(self.app.run("installUpdate", {"token": "release"}), {"state": "applying"})
            install.assert_called_once_with("release")

    def test_selecting_wrong_game_preserves_current_game(self):
        correct = self.title_folder("7952987A")
        wrong = self.title_folder("12345678")
        self.app.choose_game(str(correct)); before=self.paths.config_json.read_bytes()
        with self.assertRaises(ValueError):
            self.app.choose_game(str(wrong))
        self.assertEqual(before, self.paths.config_json.read_bytes())
        self.assertEqual(str(correct), Desktop(self.paths).game()["directory"])

    def test_public_default_window_uses_club_mark_until_player_changes_it(self):
        self.assertEqual(self.app.appearance(),{"icon":"club","motion":"system"})
        with self.assertRaises(ValueError):
            self.app.save_appearance({"icon":"game"})
        self.assertFalse((self.paths.local/"appearance.json").exists())
        good=self.title_folder("7952987A")
        png=b"\x89PNG\r\n\x1a\n"+b"fixture"
        (good/"xbs_logo_480.png").write_bytes(png)
        self.app.choose_game(str(good))
        self.app.save_appearance({"icon":"game","motion":"reduced"})
        self.assertEqual(Desktop(self.paths).appearance(),{"icon":"game","motion":"reduced"})

    def test_immediate_map_choice_only_changes_club_settings_and_keeps_preset(self):
        from launcher import larp_picture
        with patch.object(larp_picture, "supported", return_value=True), \
             patch("launcher.gpu.preferred_larp_variant", return_value="nvidia"):
            self.app.save_picture({"frame_rate":"60", "texture_detail":"full"}, "balanced")
            pic = larp_picture.Picture(self.paths)
            paths = [pic.menu, pic.file, self.app._picture_preference("larp", "nvidia")]
            before = {p:p.read_bytes() if p.exists() else None for p in paths}
            for mode in ("on", "off", "auto"):
                result = self.app.save_graphics_page(dict(changes={"map_compat":mode}, variant="nvidia"), "larp")
                self.assertEqual(result["preference"], "balanced")
                self.assertEqual(result["values"]["map_compat"], mode)
                self.assertEqual(bool(result["framePause"]), mode=="on")
                self.assertEqual(self.app.runtime.info()["mapMode"], mode)
                self.assertEqual(before, {p:p.read_bytes() if p.exists() else None for p in paths})

    def test_graphics_dashboard_and_extension_share_only_active_game_overrides(self):
        from launcher import larp_picture, xess_cuda
        from launcher.paths import update_json
        record = dict(kind="game", status="running", engine="larp", variant="nvidia", mapRecovery=True,
                      gpuRecovery=True, pid=12345, graphics=dict(LARP_FRAME_GENERATION="off", LARP_FRAME_RATE="60"))
        with patch.object(larp_picture, "supported", return_value=True), \
             patch("launcher.gpu.preferred_larp_variant", return_value="nvidia"), \
             patch("launcher.runtime._processes", return_value={12345:"larp.exe"}), \
             patch.object(self.app.runtime, "_session", return_value=record):
            update_json(xess_cuda.prefs(self.paths), dict(enabled=True, multiplier="3x"))
            self.app.save_picture(dict(upscaler="dlss", frame_generation="2x", frame_rate="120", map_compat="off"))
            old = xess_cuda.prefs(self.paths).read_bytes()
            info = self.app.runtime.info()
            page = self.app.run("graphics", {})
            mod = next(m for m in self.app.mods_view(info=info)["items"] if m["id"]=="xess-cuda")
            self.assertEqual(mod["live"], "本局暂停")
            self.assertFalse(info["mapRecovery"])
            self.assertTrue(page["framePause"]["current"])
            self.assertEqual((page["framePause"], mod["framePause"]), (info["framePause"], info["framePause"]))
            self.assertEqual((page["externalMultiplier"], mod["multiplier"]), ("3x","3x"))
            self.assertEqual((page["values"]["frame_generation"], page["values"]["frame_rate"]), ("2x", "120"))
            self.assertEqual(xess_cuda.prefs(self.paths).read_bytes(), old)
            record["status"] = "completed"
            with patch("launcher.runtime._processes", return_value={}):
                self.assertIsNone(self.app.run("graphics", {})["framePause"])
                self.app.save_picture(dict(map_compat="on"))
                waiting = next(m for m in self.app.mods_view()["items"] if m["id"]=="xess-cuda")
                self.assertEqual(waiting["live"], "启动时暂停")

    def test_choices_persist_only_after_explicit_save_and_runtime_availability_is_honored(self):
        with patch.object(self.app.health,"hardware",return_value={
            "gpus":[{"name":"NVIDIA GeForce RTX 5060 Ti","vram":16<<30}],
            "display":{"width":3840}}), patch.object(self.app.graphics_sdk,"status",return_value={"ready":False}), \
                patch.object(self.app.fidelity,"status",return_value={"upscalerReady":True,"frameGenerationReady":True}):
            suggestion=self.app.picture_preset("balanced")
        self.assertEqual(suggestion["upscaler"],"fsr")
        self.assertNotEqual(suggestion["frame_generator"],"dlss")
        self.assertFalse(self.paths.settings_json.is_file())
        self.app.save_picture(suggestion,"balanced")
        self.assertEqual(Desktop(self.paths).picture_view()["preference"],"balanced")
        self.app.save_picture({"resolution":"1920x1080"})
        self.assertIsNone(self.app.picture_view().get("preference"))

    def test_unenhanced_single_file_preview_can_select_native_rendering_offline(self):
        with patch.object(self.app.health,"hardware",return_value={
                "gpus":[{"name":"NVIDIA GeForce RTX 5060 Ti","vram":16<<30}],
                "display":{"width":3840}}), \
                patch.object(self.app.graphics_sdk,"status",return_value={"ready":False}), \
                patch.object(self.app.fidelity,"status",return_value={"upscalerReady":False,"frameGenerationReady":False}):
            suggestion=self.app.picture_preset("quality")
        self.assertEqual(suggestion["upscaler"],"off")
        self.assertEqual(suggestion["frame_generation"],"off")
        self.assertFalse(self.paths.settings_json.exists())

    def test_running_is_gated_by_the_exact_delivered_terms_and_the_player_choice(self):
        with patch.object(self.app.runtime,"launch",return_value={"pid":1}) as launch:
            self.assertFalse(self.app.terms()["available"])
            with self.assertRaises(ValueError): self.app.start_player()
            text=b"terms in this test"; name="example.txt"; rev=hashlib.sha256(text).hexdigest()
            folder=self.paths.bundle/"licenses"
            atomic_bytes(folder/name,text)
            atomic_bytes(folder/"terms.json",json.dumps({"revision":rev,"files":{name:rev}}).encode())
            self.assertFalse(self.app.terms()["accepted"])
            with self.assertRaises(ValueError): self.app.accept_terms("unrelated")
            self.app.accept_terms(rev)
            self.assertTrue(self.app.terms()["accepted"])
            self.assertEqual(self.app.start_player(),{"pid":1})
            (folder/name).write_bytes(b"changed")
            with self.assertRaises(ValueError): self.app.start_player()
            launch.assert_called_once_with()

    def test_retired_kernel_requests_never_start_downloads(self):
        with patch.object(self.app.runtime.packages, "install") as download:
            for engine in ("darner", "kelvaroq"):
                for method in ("selectKernel", "prepareKernel"):
                    self.assertRaises(ValueError, self.app.run, method, {"engine": engine})
            download.assert_not_called()
            self.assertFalse(self.app._downloads)

    def test_busy_kernel_and_stale_edit_are_rejected_before_any_write(self):
        with patch.object(self.app.runtime, "engines", return_value={"selected": "vodka", "busy": True}), \
                patch.object(self.app.runtime.packages, "install") as download:
            with self.assertRaisesRegex(ValueError, "等待"):
                self.app.run("selectKernel", {"engine": "larp"})
            download.assert_not_called()
        for method, args in (("saveGraphics", {"changes": {"console": "series-s"}}),
                             ("saveKeys", {"changes": []}), ("selectProfile", {"id": "official"})):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, "已切换"):
                self.app.run(method, {**args, "engine": "darner"})
        self.assertFalse(self.paths.settings_json.exists())
        self.assertFalse(self.paths.controls.exists())

    def test_downloaded_character_menu_has_a_switch_only_for_supported_engine(self):
        from launcher import protagonist_swap as swap
        for scope in (("larp", "nvidia"), ("larp", "amd"), ("darner", "windows"), ("vodka", "windows")):
            engine, variant = scope
            runtime = dict(engine=engine, variant=variant, engineName=engine, running=False,
                           capabilities={"mods": False, "trainer": False})
            with self.subTest(scope=scope), patch.object(self.app.runtime, "info", return_value=runtime), patch.object(swap, "_ready", return_value=True):
                view = self.app.run("mods", {})
                self.assertNotIn("characterPack", view)
                rows = view["items"] if scope == swap.SCOPE else view["unavailableItems"]
                entry = next(r for r in rows if r["id"] == swap.ID)
                self.assertEqual((entry["name"], entry["installed"], entry["bundled"]), (swap.NAME, True, False))
                self.assertEqual(entry["available"], scope == swap.SCOPE)
                self.assertEqual(entry["canToggle"], scope == swap.SCOPE)
                self.assertFalse(entry["enabled"])

    def test_vodka_dlss_button_acquires_full_streamline_sdk(self):
        atomic_bytes(self.paths.engine_config, b'{"selected":"larp","primary":"vodka"}')
        with patch.object(Paths, "offers_vodka", True), patch.object(self.app, "terms", return_value={"accepted": True}), \
                patch.object(self.app.graphics_sdk, "start", return_value={"transfer":{"state":"downloading"}}) as start:
            result = self.app.run("installGraphicsSdk", {"engine": "vodka"})
            self.assertEqual(result["transfer"]["state"], "downloading")
            start.assert_called_once_with(complete=True, source=None)
            with self.assertRaisesRegex(ValueError, "已切换"):
                self.app.run("installGraphicsSdk", {"engine": "larp"})

    def test_offline_archive_and_existing_folder_both_use_the_async_local_import(self):
        archive = self.root/"offline.zip"
        archive.touch()
        with patch.object(self.app, "terms", return_value={"accepted": True}), \
                patch.object(self.app.graphics_sdk, "start", return_value={"transfer":{"phase":"verifying"}}) as start:
            for field, path in (("path", archive), ("directory", self.root)):
                result = self.app.run("importGraphicsSdk", {field:str(path),"complete":True})
                self.assertEqual(result["transfer"]["phase"], "verifying")
                start.assert_called_with(complete=True, source=str(path))
            with self.assertRaisesRegex(ValueError, "请选择"):
                self.app.run("importGraphicsSdk", {"path":"relative.zip"})

    def test_first_run_protects_save_writes_and_launch_only(self):
        status = {"state":"importing","playerReady":False}
        with patch.object(self.app.first_run, "assert_ready", side_effect=ValueError("正在接续旧进度")), \
                patch.object(self.app.first_run, "status", return_value=status), \
                patch.object(self.app, "terms", return_value={"accepted":True}), \
                patch.object(self.app.runtime, "launch") as play:
            self.assertEqual(self.app.run("legacyImportStatus",{}), status)
            self.assertIn("values",self.app.run("graphics",{}))
            self.assertEqual(self.app.run("saves",{})["files"], [])
            for op, args in (("restore",{}), ("importSave",{}), ("backup",{}), ("launch",{}),
                             ("launchSafe",{}), ("launchNative",{}), ("launchCompatible",{})):
                with self.subTest(op=op), self.assertRaisesRegex(ValueError,"正在接续"):
                    self.app.run(op,args)
            self.assertFalse(self.paths.settings_json.exists())
            self.assertFalse(self.paths.controls.exists())
            self.assertFalse(self.paths.saves.exists())
            play.assert_not_called()

    def test_slow_discovery_does_not_block_component_install_or_preferences(self):
        entered, finish = threading.Event(), threading.Event()

        def hold(_):
            entered.set()
            finish.wait(10)
            return []

        with patch("launcher.first_run._discover", side_effect=hold), \
                patch("bridge.game_running", return_value=False), \
                patch("launcher.component_updates.game_running", return_value=False), \
                patch.object(self.app.components, "_run", return_value=None) as install, \
                patch.object(self.app.components, "status", return_value={"job":{"state":"preparing"}}), \
                patch.object(self.app.runtime, "_engine", return_value={"ready": True}), \
                patch.object(self.app, "kernel_status", return_value={"selected":"larp"}), \
                patch.object(self.app, "save_graphics_page") as graphics, \
                patch.object(self.app, "save_input_page") as keys:
            self.app.first_run.start()
            try:
                self.assertTrue(entered.wait(3))
                title = self.title_folder("7952987A")
                self.assertTrue(self.app.run("chooseGame", {"directory":str(title)})["found"])
                self.app.run("saveGraphics", {"changes":{}})
                self.app.run("saveKeys", {"changes":[]})
                graphics.assert_called_once()
                keys.assert_called_once()
                core = self.app.runtime.package_id("larp") or "larp"
                result = self.app.run("componentAction", {"id":core,"action":"install","token":"fixture"})
                self.assertEqual(result["job"]["state"], "preparing")
                self.app.run("prepareKernel", {"engine":"larp"})
                self.assertEqual(self.app.first_run.status()["state"],"checking")
            finally:
                finish.set()
            self.assertTrue(self.app.run("waitForSaves",{})["playerReady"])
            install.assert_called_once()

    def test_stalled_cache_marker_permits_immediate_install_and_launch(self):
        atomic_bytes(self.app.first_run.record, b'{"state":"cache","playerReady":true,"cacheRevision":2}')
        with patch("launcher.first_run._discover", side_effect=AssertionError("should not scan")), \
                patch("bridge.game_running", return_value=False), \
                patch.object(self.app, "terms", return_value={"accepted":True}), \
                patch.object(self.app.sessions, "launch", return_value={"pid":42}):
            self.assertEqual(self.app.run("home",{})["legacyImport"]["state"],"completed")
            self.app.components._idle()
            self.assertEqual(self.app.run("launch",{})["pid"],42)
            self.assertIsNone(self.app.first_run._thread)

    def test_retired_cache_import_has_no_desktop_or_ui_entry_points(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("ui/app.js", "ui/cache-tools.js", "desktop/Host.cs", "bridge.py"):
            source = (root/name).read_text("utf8")
            for key in ("pickPreviousCache", "rescanLegacyCache", "importCacheFolder",
                        "本地资料正在接续", "选择旧目录", "cacheImportTile"):
                self.assertNotIn(key, source, name)
        for method in ("rescanLegacyCache", "importCacheFolder"):
            with self.assertRaisesRegex(ValueError, "未知操作"):
                self.app.run(method, {"directory":str(self.root)})
        self.assertNotIn("legacyImport", self.app.run("cacheTools", {}))

    def test_normal_home_reports_import_and_retry_starts_another_background_attempt(self):
        status = {"state":"importing","playerReady":False}
        with patch.object(self.app.first_run, "start", return_value=status) as begin, \
                patch.object(self.app.first_run,"status",return_value=status), \
                patch.object(self.app.first_run,"retry",return_value=status) as retry:
            self.assertEqual(self.app.run("home",{})["legacyImport"],status)
            begin.assert_called_once_with()
            self.assertEqual(self.app.run("retryLegacyImport",{}),status)
            retry.assert_called_once_with()

    def test_failed_import_can_continue_with_current_library(self):
        with patch("launcher.first_run._discover", side_effect=OSError("source unavailable")):
            self.app.run("home",{})
            deadline = time.monotonic() + 3
            while self.app.run("legacyImportStatus",{})["state"] != "failed" and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(self.app.run("legacyImportStatus",{})["canRetry"])
        result = self.app.run("skipLegacyImport",{})
        self.assertTrue(result["playerReady"])
        self.assertTrue(result["skippedByUser"])
        self.assertEqual(result["state"], "completed")
        self.assertFalse(self.paths.saves.exists())

    def test_first_home_reuses_real_local_slot_and_keeps_existing_club_settings(self):
        previous = self.paths.local.parent / "GTA6Hub"
        data = self.root / "old game data"
        game = self.title_folder("7952987A")
        slot = Path("fedcba9876543210/default/SARC0000~1234567890abcdef/v1")
        active = data / "7952987A/saves" / slot
        manifest = b"".join(len(value).to_bytes(4, "little") + value
                            for value in (b"SARC0000", b"Save", b"Progress"))
        atomic_bytes(active / "manifest", manifest)
        atomic_bytes(active / "0", b"previous local progress")
        atomic_bytes(previous / "hub-config.json", json.dumps({"game_dir":str(game), "data_dir":str(data),
                                                               "account":{"token":"not player data"}}).encode())
        atomic_bytes(previous/"kernels/larp/larp-hub-settings.json",
                     b'{"console":"series-x","frame_generation":"4x","resolution":"2560x1440"}')
        atomic_bytes(previous/"kernels/larp/controls.ini", b"MoveUp = W\r\nLookUp = I\r\n")
        atomic_bytes(self.paths.settings_json, b'{"console":"series-s"}')
        first = self.app.run("home", {})
        self.assertIn("legacyImport", first)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = self.app.run("legacyImportStatus", {})
            if status["state"] in ("completed", "none", "failed", "paused"):
                break
            time.sleep(.01)
        self.assertEqual(status["state"], "completed", status)
        final = self.app.run("home", {})
        self.assertTrue(final["legacyImport"]["playerReady"])
        self.assertFalse(final["game"]["found"])
        self.assertEqual((self.paths.saves / slot / "0").read_bytes(), b"previous local progress")
        self.assertEqual((active / "0").read_bytes(), b"previous local progress")
        self.assertEqual(len(final["saves"]["slots"]), 1)
        values = final["graphics"]["values"]
        self.assertEqual(values["console"], "series-s")
        self.assertEqual(self.paths.settings_json.read_bytes(), b'{"console":"series-s"}')
        self.assertFalse(self.paths.controls.exists())
        self.assertFalse(self.paths.config_json.exists())

