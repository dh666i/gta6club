import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from launcher.paths import Paths
from launcher.runtime import Runtime, TITLE_EXE, _pipeline_dir


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(obj).encode("utf-8"))


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        background = patch("launcher.ghst_previews.start")
        background.start()
        self.addCleanup(background.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.paths = Paths(base / "old hub", base / "new launcher", base / "local")
        self.rt = Runtime(self.paths)
        self.game = base / "game path with spaces"
        self.game.mkdir()
        (self.game / TITLE_EXE).write_bytes(b"GAME FIXTURE ONLY")
        (self.game / "MicrosoftGame.config").write_text(
            "<Game><TitleId>7952987A</TitleId></Game>", encoding="utf-8")
        write_json(self.paths.hub_json, {"game_dir": str(self.game), "cache_dir": str(base / "custom-cache"),
                   "data_dir": str(base / "shared data"), "cheat_menu_enabled": True, "other": 13})
        write_json(self.paths.settings_json, {"resolution": "3440x1440", "frame_rate": "120",
                   "console": "series-s", "frame_generation": "4x", "frame_generator": "dlss",
                   "upscaler": "dlss", "upscaler_mode": "balanced", "reflex": "boost", "skip_bink": False,
                   "stream_budget_mb": "4096", "card_budget_mb": "12288", "advisor": True})
        files = {}
        for rel in ["bin/larp.exe", "bin/D3D12/D3D12Core.dll", "mods/ghst-trainer.dll", "controls.default.ini",
                    "bin/dlss/nvngx_dlss.dll", "bin/dlss/nvngx_dlssg.dll",
                    "bin/fsr/amd_fidelityfx_loader_dx12.dll", "bin/fsr/amd_fidelityfx_upscaler_dx12.dll"]:
            data = b"fixture: " + rel.encode()
            p = self.rt.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            files[rel] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        write_json(self.rt.root / "manifest.json", {"files": files})
        self.paths.controls.write_text("LookUp = I\n", encoding="utf-8")
        self._process_patch = patch("launcher.runtime._processes", return_value={})
        self.processes = self._process_patch.start()
        self.addCleanup(self._process_patch.stop)

    def test_plan_uses_original_config_and_explicit_runtime_without_writing(self):
        self.paths.shared_settings.parent.mkdir(parents=True)
        self.paths.shared_settings.write_text("[picture]\nresolution = 1280x720\n", encoding="utf-8")
        settings_before = self.paths.shared_settings.read_bytes()
        p = self.rt.plan()
        self.assertEqual(p["exe"], str(self.paths.runtime_home / "bin/larp.exe"))
        self.assertEqual(p["cwd"], str(self.paths.runtime_home))
        self.assertEqual(p["args"], ["run", str(self.game / TITLE_EXE), "--execute", "--console", "series-s",
                                    "--card-budget", "12288", "--stream-budget", "4096"])
        env = p["envOverrides"]
        self.assertEqual((env["LARP_CONTROLS_INI"], env["LARP_DATA_DIR"], env["LARP_CACHE_DIR"]),
                         tuple(map(str, (self.paths.controls, self.paths.data_dir, self.paths.cache_dir))))
        self.assertEqual((env["LARP_PROMPTS"], env["LARP_UPSCALER_SCALE"], env["LARP_FRAME_GENERATION"],
                          env["LARP_FRAME_RATE"], env["LARP_RESOLUTION"]),
                         ("keys", "balanced", "4x", "120", "3440x1440"))
        self.assertTrue(self.rt.info()["ready"])
        self.assertEqual(self.paths.shared_settings.read_bytes(), settings_before)
        self.assertFalse(self.paths.local.exists())

    def test_tv_compat_preserves_movies_and_returns_to_automatic_pool(self):
        from launcher.settings import Settings
        settings = Settings(self.paths)
        settings.save_graphics(dict(tv_compat=True, skip_bink=True))
        env = self.rt.plan()["envOverrides"]
        self.assertEqual((env["LARP_ALIAS_SHARE"], env["LARP_SKIP_BINK"]), ("0", "0"))
        settings.save_graphics(dict(tv_compat=False))
        env = self.rt.plan()["envOverrides"]
        self.assertNotIn("LARP_ALIAS_SHARE", env)
        self.assertEqual(env["LARP_SKIP_BINK"], "1")

    def test_fps_player_is_limited_to_matching_author_build(self):
        from launcher.runtime import FPS_PLAYER
        source = self.rt.root / "bin/larp.exe"
        original = source.read_bytes()
        manifest = self.rt.root / "manifest.json"
        value = dict(json.loads(manifest.read_bytes()), id="larp", version="v1.3.1")
        write_json(manifest, value)
        player = self.paths.bundle / FPS_PLAYER
        player.parent.mkdir(parents=True)
        player.write_bytes(b"test player")
        digest = hashlib.sha256(player.read_bytes()).hexdigest()
        with patch("launcher.runtime.FPS_ORIGINAL", hashlib.sha256(original).hexdigest()), \
                patch("launcher.runtime.FPS_BUILD", dict(sha256=digest, bytes=player.stat().st_size)):
            self.rt._prepare_player()
            self.assertEqual(self.rt.exe.read_bytes(), player.read_bytes())
            self.assertEqual(original, source.read_bytes())
            write_json(manifest, dict(value, version="v1.3.2"))
            self.rt._prepare_player()
            self.assertEqual(self.rt.exe.read_bytes(), original)
            write_json(manifest, value)
            player.write_bytes(b"incomplete")
            with self.assertRaises(ValueError):
                self.rt._prepare_player()
            self.assertEqual(self.rt.exe.read_bytes(), original)

    def test_phone_video_keeps_loops_and_compatible_launch_skips_frame_provider_once(self):
        from launcher import xess_cuda
        from launcher.paths import update_json
        update_json(self.paths.settings_json, {"skip_bink": True})
        normal = self.rt.plan()["envOverrides"]
        self.assertEqual(normal["LARP_SKIP_BINK"], "1")
        self.assertEqual(normal["LARP_STACKS_AT_KILL"], "1")
        self.assertEqual(normal["LARP_FRAME_GENERATION"], "4x")
        write_json(xess_cuda.prefs(self.paths), {"enabled": True, "multiplier": "4x"})
        originals = {p: p.read_bytes() for p in (self.paths.settings_json, xess_cuda.prefs(self.paths))}
        with patch.object(xess_cuda, "environment", side_effect=AssertionError), \
             patch("launcher.runtime.subprocess.Popen") as start, patch("launcher.runtime.threading.Thread"):
            start.return_value.pid = 9999999
            record = self.rt.launch_compatible()
        env = start.call_args.kwargs["env"]
        self.assertTrue(record["compatibility"])
        self.assertEqual(env["LARP_SKIP_BINK"], "0")
        self.assertNotIn("LARP_MFG_UNLOCKER_DLL", env)
        self.assertEqual((env["LARP_FRAME_GENERATION"], env["LARP_REFLEX"]), ("off", "off"))
        self.assertEqual((env["LARP_UPSCALER"], env["LARP_UPSCALER_SCALE"]), ("dlss", "balanced"))
        self.assertEqual(originals, {p: p.read_bytes() for p in originals})

    def gpu_failure(self):
        state = dict(name="XeSS-CUDA", version="0.4.3-bugfix2", enabled=True, available=True,
                     installed=True, multiplier="3x", profile="quality", reduced=False)
        session = dict(kind="game", status="failed", engine="larp", variant="nvidia", coreVersion="v1.4-rc.1",
                       renderer="xess-cuda", xessVersion=state["version"], xessProfile="quality", xessReduced=False,
                       graphics={"LARP_FRAME_GENERATION":"3x"}, log="game-test.log", watchdog=True,
                       crashDetail=dict(kind="显卡设备异常", deviceError="0x887A0005", fgOffSeconds=6.9))
        return session, state

    def test_map_recovery_excludes_unrelated_failures_and_changed_setups(self):
        from launcher.xess_cuda import needs_device_recovery
        session, state = self.gpu_failure()
        version = session["coreVersion"]
        self.assertTrue(needs_device_recovery(session, version, state))
        self.assertFalse(needs_device_recovery(session, "v1.4", state))
        for key, value in (("status", "completed"), ("engine", "vodka"), ("variant", "amd"),
                           ("multiplayer", {"room":"test"}), ("renderer", "other"), ("compatibility", True),
                           ("watchdog", False), ("graphics", None), ("crashDetail", "bad"),
                           ("crashDetail", {"kind":"访问冲突"}), ("gpuRecovery", True)):
            self.assertFalse(needs_device_recovery({**session, key:value}, version, state), key)
        for key,value in (("enabled", False), ("version","other"), ("profile","auto"),
                          ("multiplier","4x"), ("reduced",True)):
            self.assertFalse(needs_device_recovery(session,version,{**state, key:value}), key)
        for key in ("version", "profile", "multiplier", "reduced"):
            self.assertFalse(needs_device_recovery(session,version,{k:v for k,v in state.items() if k != key}))
        for seconds in (True, -1, 15.1, float("nan"), "6.9", None):
            detail = dict(session["crashDetail"], fgOffSeconds=seconds)
            self.assertFalse(needs_device_recovery(dict(session,crashDetail=detail),version,state))

    def test_map_recovery_uses_native_14_quality_and_only_skips_xess_once(self):
        from launcher import larp_picture, xess_cuda, play_review
        from launcher.paths import update_json
        from launcher.graphics_sdk import SL
        session, state = self.gpu_failure()
        write_json(self.rt.session_file, session)
        update_json(self.rt.root / "manifest.json", {"coreVersion":session["coreVersion"]})
        write_json(xess_cuda.prefs(self.paths), {"enabled":True,"multiplier":"3x","profile":"quality"})
        with patch.object(larp_picture, "supported", return_value=True), \
             patch.object(xess_cuda, "item", return_value=state), \
             patch.object(xess_cuda, "install", side_effect=AssertionError), \
             patch.object(xess_cuda, "configure", side_effect=AssertionError), \
             patch.object(xess_cuda, "environment", side_effect=AssertionError), \
             patch("launcher.runtime.subprocess.Popen") as start, patch("launcher.runtime.threading.Thread"):
            start.return_value.pid = 9999999
            larp_picture.Picture(self.paths).save(dict(resolution="2560x1440", upscaler="dlss",
                upscaler_mode="balanced", frame_generator="dlss", frame_generation="3x", reflex="boost"), initialize=True)
            files = (self.paths.settings_json, self.paths.shared_settings, xess_cuda.prefs(self.paths))
            originals = {p:p.read_bytes() for p in files}
            self.assertTrue(self.rt.info()["gpuRecovery"])
            self.assertNotIn("streamline", self.rt.info()["missingGraphics"])
            self.assertIn("streamline", self.rt.info(multiplayer=True)["missingGraphics"])
            self.assertFalse(self.rt.info(multiplayer=True)["gpuRecovery"])
            manifest = self.rt.root / "manifest.json"
            sdk_files = json.loads(manifest.read_bytes())["files"]
            for name in SL:
                rel = "bin/dlss/" + name
                data = b"fixture"
                (self.rt.root / rel).write_bytes(data)
                sdk_files[rel] = {"bytes":len(data), "sha256":hashlib.sha256(data).hexdigest()}
            update_json(manifest, {"files":sdk_files})
            self.assertNotIn("streamline", self.rt.info(multiplayer=True)["missingGraphics"])
            record = self.rt.launch()
            self.assertTrue(record["gpuRecovery"] and record["compatibility"])
            self.assertNotIn("renderer", record)
            env = start.call_args.kwargs["env"]
            self.assertEqual((env["LARP_UPSCALER"], env["LARP_UPSCALER_SCALE"]), ("dlss", "balanced"))
            self.assertEqual((env["LARP_FRAME_GENERATION"], env["LARP_REFLEX"]), ("off", "off"))
            self.assertEqual((env["LARP_FG_BACKEND"], env["LARP_MFG_UNLOCKER"]), ("ngx", "0"))
            self.assertEqual((env["LARP_BYTE_VIEWS"], env["LARP_D3D12_DRED"]), ("0", "1"))
            for key in ("LARP_STREAMLINE_DIR", "LARP_MFG_UNLOCKER_DLL"):
                self.assertNotIn(key, env)
            self.assertEqual(record["graphics"]["LARP_RESOLUTION"], "2560x1440")
            self.assertEqual(record["graphics"]["LARP_D3D12_DRED"], "1")
            self.assertEqual(originals, {p:p.read_bytes() for p in files})
            play_review.record_settings(self.paths, record, {"graphics":dict(frame_generation="3x",reflex="boost")})
            used = json.loads(Path(record["log"]).with_suffix(".profile.json").read_bytes())["graphics"]
            self.assertEqual((used["frame_generation"], used["reflex"], used["upscaler_mode"]), ("off","off","balanced"))
            write_json(self.rt.session_file, dict(record, status="completed"))
            self.assertFalse(self.rt.info()["gpuRecovery"])
        with patch.object(larp_picture, "supported", return_value=True), patch.object(xess_cuda, "item", return_value=state):
            normal = self.rt.plan()["envOverrides"]
        self.assertEqual(normal["LARP_FRAME_GENERATION"], "3x")
        self.assertIn("LARP_MFG_UNLOCKER_DLL", normal)
        self.assertNotIn("LARP_BYTE_VIEWS", normal)
        self.assertNotIn("LARP_D3D12_DRED", normal)

    def test_frame_pause_uses_this_launch_instead_of_the_next_map_preference(self):
        from launcher.runtime import _frame_pause
        values = dict(frame_rate="120", texture_detail="full", frame_generation="3x", map_compat="off")
        graphics = dict(LARP_FRAME_GENERATION="off", LARP_FRAME_RATE="60", LARP_TEXTURE_DETAIL="1 level down")
        current = dict(kind="game", status="running", engine="larp", variant="nvidia", mapRecovery=True,
                       gpuRecovery=True, graphics=graphics)
        paused = _frame_pause(values, current, True, False, False)
        self.assertEqual(paused, dict(reason="map", current=True, limits=dict(frame_rate="60", texture_detail="1 level down")))
        self.assertIsNone(_frame_pause(values, current, False, False, False))
        self.assertEqual(_frame_pause(values, {}, False, True, True), dict(paused, current=False))
        self.assertEqual(_frame_pause(values, {}, False, False, True), dict(current=False, reason="gpu", limits={}))
        values.update(map_compat="on", texture_detail="2 levels down", frame_rate="30")
        self.assertEqual(_frame_pause(values, {}, False, True, True)["limits"], {})
        for override in (dict(status="completed"), dict(kind="precompile"), dict(variant="amd"), dict(engine="vodka"),
                         dict(safe=True), dict(multiplayer=True), dict(graphics={"LARP_FRAME_GENERATION":"3x"}),
                         dict(graphics={}), dict(mapRecovery=False, gpuRecovery=False)):
            self.assertIsNone(_frame_pause(values, dict(current, **override), True, True, True))
        self.assertEqual(values["frame_generation"], "3x")

    def test_quick_present_loss_auto_recovery_survives_late_env_changes(self):
        from launcher import larp_picture, xess_cuda
        from launcher.paths import update_json
        session, state = self.gpu_failure()
        memory = dict(samples=6, usedMiB=5696, budgetMiB=6702, overBudgetCount=0)
        detail = dict(deviceError="0x887A0005", deviceReason="0x887A0006", fgOffSeconds=6.5,
                      fgPresentFailed=True, videoMemory=memory)
        session.update(watchdog=False, crashDetail=detail, crashVramMiB=7956)
        write_json(self.rt.session_file, session)
        update_json(self.rt.root/"manifest.json", {"coreVersion": session["coreVersion"]})
        write_json(xess_cuda.prefs(self.paths), {"enabled":True, "multiplier":"3x", "profile":"quality"})
        for change in (dict(deviceReason=None), dict(deviceError=None), dict(fgPresentFailed=False),
                       dict(fgOffSeconds=True), dict(fgOffSeconds=-1), dict(fgOffSeconds=16)):
            self.assertFalse(xess_cuda.map_guard(dict(session, crashDetail=dict(detail, **change)),
                                                session["coreVersion"], state))

        def late_options(paths, scope, env, **kw):
            env.update(LARP_FRAME_GENERATION="3x", LARP_REFLEX="boost", LARP_MFG_UNLOCKER="1",
                       LARP_MFG_UNLOCKER_DLL="example.dll", LARP_FRAME_GENERATOR="dlss",
                       LARP_FG_HUDLESS="1", LARP_STREAMLINE_DIR="sl", LARP_FG_BACKEND="streamline",
                       LARP_D3D12_DRED="0", LARP_BYTE_VIEWS="1")

        with patch.object(larp_picture, "supported", return_value=True), patch.object(xess_cuda, "item", return_value=state), \
             patch.object(xess_cuda, "install", side_effect=AssertionError), patch("launcher.runtime.vise.prepare", side_effect=late_options), \
             patch("launcher.runtime.subprocess.Popen") as start, patch("launcher.runtime.threading.Thread"):
            start.return_value.pid = 9999999
            pic = larp_picture.Picture(self.paths)
            pic.save(dict(frame_rate="60", texture_detail="full", resolution="2560x1440", upscaler="dlss",
                          upscaler_mode="balanced", frame_generation="3x", frame_generator="dlss", reflex="boost",
                          stream_budget_mb="", card_budget_mb=""), initialize=True)
            self.assertEqual(self.rt.info()["mapMode"], "auto")
            files = (self.paths.settings_json, pic.file, pic.menu, xess_cuda.prefs(self.paths))
            saved = {p:p.read_bytes() for p in files}
            for _ in range(2):
                self.assertTrue(self.rt.info()["mapRecovery"])
                self.assertEqual(self.rt.info()["framePause"], dict(reason="map", current=False,
                                 limits=dict(texture_detail="1 level down")))
                record = self.rt.launch()
                env = start.call_args.kwargs["env"]
                self.assertEqual((record["mapMode"], record["mapRecovery"], record["mapStreamMiB"]), ("auto", True, 2606))
                self.assertNotIn("renderer", record)
                for key in ("LARP_MFG_UNLOCKER_DLL", "LARP_FRAME_GENERATOR", "LARP_FG_HUDLESS", "LARP_STREAMLINE_DIR"):
                    self.assertNotIn(key, env)
                    self.assertNotIn(key, record["graphics"])
                for k, v in dict(LARP_FRAME_GENERATION="off", LARP_REFLEX="off", LARP_MFG_UNLOCKER="0",
                                 LARP_FG_BACKEND="ngx", LARP_BYTE_VIEWS="0", LARP_D3D12_DRED="1",
                                 LARP_TEXTURE_DETAIL="1 level down").items():
                    self.assertEqual((env[k], record["graphics"][k]), (v, v))
                # The resolution stays editable via the native menu.
                self.assertEqual(record["graphics"]["LARP_RESOLUTION"], "2560x1440")
                self.assertNotIn("LARP_RESOLUTION", env)
                write_json(self.rt.session_file, dict(record, status="completed"))
            self.assertEqual(saved, {p:p.read_bytes() for p in files})
            larp_picture.Picture(self.paths).save({"map_compat":"off"})
            self.assertFalse(self.rt.info()["gpuRecovery"])
            self.assertEqual(self.rt.info()["mapMode"], "off")

    def test_long_menu_hang_persists_only_for_same_unchanged_setup(self):
        from launcher import larp_picture, xess_cuda, play_review
        from launcher.paths import update_json
        session, state = self.gpu_failure()
        memory = dict(samples=6, usedMiB=5414, budgetMiB=6961, overBudgetCount=0)
        session.update(watchdog=False, crashVramMiB=7956, crashDetail=dict(deviceError="0x887A0005",
                       deviceReason="0x887A0006", menuStallSeconds=176.7, menuSamples=36, videoMemory=memory))
        write_json(self.rt.session_file, session)
        update_json(self.rt.root/"manifest.json", {"coreVersion":session["coreVersion"]})
        write_json(xess_cuda.prefs(self.paths), {"enabled":True, "multiplier":"3x", "profile":"quality"})
        with patch.object(larp_picture, "supported", return_value=True), patch.object(xess_cuda, "item", return_value=state), \
             patch.object(xess_cuda, "environment", side_effect=AssertionError), \
             patch.object(xess_cuda, "install", side_effect=AssertionError), \
             patch("launcher.runtime.subprocess.Popen") as start, patch("launcher.runtime.threading.Thread"):
            start.return_value.pid = 9999999
            pic = larp_picture.Picture(self.paths)
            view = pic.save(dict(frame_rate="60", texture_detail="full", upscaler="dlss", upscaler_mode="balanced",
                            resolution="1920x1080", card_budget_mb="", stream_budget_mb="",frame_generator="dlss",
                            frame_generation="3x", reflex="boost"), initialize=True)
            files = (self.paths.settings_json, pic.file, pic.menu, xess_cuda.prefs(self.paths))
            old = {p: p.read_bytes() for p in files}
            for args in (dict(safe=True), dict(compatibility=True), dict(multiplayer=True)):
                self.assertFalse(self.rt.info(**args)["mapRecovery"])
            for _ in range(2):
                self.assertTrue(self.rt.info()["mapRecovery"])
                self.assertNotIn("streamline", self.rt.info()["missingGraphics"])
                record = self.rt.launch()
                options, command = start.call_args.kwargs["env"], start.call_args.args[0]
                self.assertTrue(record["mapRecovery"] and record["gpuRecovery"] and record["compatibility"])
                self.assertNotIn("renderer", record)
                self.assertNotIn("LARP_FRAME_GENERATOR", record["graphics"])
                for key in ("LARP_STREAMLINE_DIR", "LARP_MFG_UNLOCKER_DLL", "LARP_FRAME_GENERATOR"):
                    self.assertNotIn(key, options)
                self.assertEqual(command.count("--stream-budget"), 1)
                self.assertEqual(command[command.index("--stream-budget")+1], "2865")
                self.assertEqual(record["mapStreamMiB"], 2865)
                self.assertEqual((options["LARP_TEXTURE_DETAIL"], options["LARP_FRAME_GENERATION"],
                                  options["LARP_FG_BACKEND"], options["LARP_UPSCALER_SCALE"]),
                                 ("1 level down", "off", "ngx", "balanced"))
                play_review.record_settings(self.paths, record, dict(graphics=view["values"]))
                used = json.loads(Path(record["log"]).with_suffix(".profile.json").read_bytes())["graphics"]
                self.assertEqual((used["stream_budget_mb"], used["texture_detail"]), ("2865", "1 level down"))
                write_json(self.rt.session_file, dict(record, status="completed"))
            self.assertEqual(old, {p:p.read_bytes() for p in files})
            for change in (dict(multiplier="4x"), dict(profile="auto"), dict(version="1.0"), dict(reduced=True)):
                with patch.dict(state, change):
                    self.assertFalse(self.rt.info()["gpuRecovery"])
            larp_picture.Picture(self.paths).save({"map_compat":"off"})
            self.assertFalse(self.rt.info()["gpuRecovery"])
            larp_picture.Picture(self.paths).save({"map_compat":"auto"})
            update_json(self.rt.root/"manifest.json", {"coreVersion":"v1.4"})
            self.assertFalse(self.rt.info()["gpuRecovery"])

    def test_force_map_mode_without_xess_does_not_raise_low_settings_or_replace_larger_pool(self):
        from launcher import larp_picture
        from launcher.paths import update_json
        update_json(self.rt.root/"manifest.json", {"coreVersion":"v1.4-rc.1"})
        with patch.object(larp_picture, "supported", return_value=True), \
             patch("launcher.runtime.subprocess.Popen") as start, patch("launcher.runtime.threading.Thread"):
            start.return_value.pid = 9999999
            pic = larp_picture.Picture(self.paths)
            self.assertFalse(self.rt.info()["mapRecovery"])
            pic.save(dict(map_compat="on", frame_rate="30", texture_detail="2 levels down", stream_budget_mb="4096"),
                     initialize=True)
            self.assertTrue(self.rt.info()["mapRecovery"])
            r = self.rt.launch()
            self.assertNotIn("mapGuard", r)
            self.assertEqual((r["mapMode"], r["mapRecovery"]), ("on", True))
            self.assertNotIn("--stream-budget", start.call_args.args[0])
            self.assertEqual((r["graphics"]["LARP_TEXTURE_DETAIL"],r["graphics"]["LARP_FRAME_RATE"]),
                             ("2 levels down","30"))
            self.assertEqual(r["graphics"]["LARP_FRAME_GENERATION"], "off")
            self.assertEqual(larp_picture.Picture(self.paths).values["stream_budget_mb"], "4096")
            write_json(self.rt.session_file, dict(r, status="completed"))
            larp_picture.Picture(self.paths).save({"map_compat":"auto"})
            self.assertFalse(self.rt.info()["gpuRecovery"])
            normal = self.rt.launch()
            self.assertEqual((normal["mapMode"], normal["mapRecovery"]), ("auto", False))

    def test_crash_recovery_joins_matching_run_and_skips_private_fields(self):
        from zipfile import ZipFile
        from launcher import crash_reports
        from launcher.paths import atomic_bytes
        log = self.paths.local / "logs/game-20261212-234639-test.log"
        atomic_bytes(log, (b"Mod ViceHook loaded (C:\\Users\\user123\\ViceHook.dll).\n"
                           b"gpu   NVIDIA RTX 4060 (vendor 0x10de, device 0x28e0), driver 32.0.16.2147\n"
                           b"ERROR token=secret\nERROR address=192.168.1.100\nERROR path=C:\\Users\\user123\\mods\n"
                           b"stall: no frame begun for 20 s\nlarp: unhandled exception 0xc0000005\n"))
        atomic_bytes(self.paths.data_dir / "7952987A/crashes.log",
                     b"unix time 1797090945, process 77\n  known cause: 30-second watchdog ended\n  #0  APP.dll\n"
                     b"unix time 1797090945, process 99\n  #0  OTHER.dll\n")
        os.utime(log, (1797090946, 1797090946))
        record = dict(status="running", kind="game", engine="larp", variant="nvidia", pid=77,
                      log=str(log), started="2026-12-12T15:46:39+00:00")
        write_json(self.rt.session_file, record)
        self.rt.recover_crash()
        report = crash_reports.latest(self.paths)
        self.assertEqual(json.loads(self.rt.session_file.read_bytes())["crashReport"], report.name)
        from launcher.health import Health
        self.assertEqual(Health(self.paths).diagnose()["findings"][0]["title"], "游戏长时间无响应")
        with ZipFile(report) as bundle:
            details = json.loads(bundle.read("summary.json"))
            self.assertEqual((details["watchdog"], details["stallSeconds"]), (True, 20))
            self.assertEqual(details["driver"], "32.0.16.2147")
            self.assertEqual(details["loadedMods"], ["ViceHook"])
            self.assertIn(b"APP.dll", bundle.read("kernel.log"))
            self.assertNotIn(b"OTHER.dll", bundle.read("kernel.log"))
            self.assertNotRegex(bundle.read("game.log"), rb"user123|secret|192\.168")
        self.assertFalse(crash_reports.capture(self.paths, dict(record, status="completed", exitCode=0)))
        self.assertFalse(crash_reports.capture(self.paths, dict(record, kind="precompile", status="failed")))

    def test_trainer_toggle_preserves_other_hub_values_and_honors_disabled_plugin(self):
        (self.rt.root / "mods/ghst-trainer.dll").write_bytes(b"changed")
        self.assertFalse(self.rt.info()["ready"])
        self.assertTrue(self.rt.set_trainer(False)["ready"])
        self.assertEqual(self.rt.plan()["envOverrides"]["LARP_NO_MODS"], "1")
        self.assertEqual(json.loads(self.paths.hub_json.read_bytes())["other"], 13)
        with self.assertRaises(ValueError):
            self.rt.set_trainer("false")

    def test_problems_block_execution_and_unsafe_budget_is_not_interpolated(self):
        with patch("launcher.runtime.subprocess.Popen") as start:
            self.processes.return_value = {17: "darner.exe"}
            with self.assertRaisesRegex(ValueError, "运行"):
                self.rt.launch()
            self.processes.return_value = {}
            write_json(self.paths.settings_json, {"card_budget_mb": "2 --execute"})
            with self.assertRaisesRegex(ValueError, "预算"):
                self.rt.plan()
            (self.game / "MicrosoftGame.config").unlink()
            with self.assertRaisesRegex(ValueError, "MicrosoftGame"):
                self.rt.launch()
            start.assert_not_called()

    def test_explicit_dlss_requires_shipped_or_verified_local_files(self):
        (self.rt.bin/"dlss/nvngx_dlss.dll").unlink()
        self.assertFalse(self.rt.info()["ready"])
        self.assertIn("NVIDIA DLSS"," ".join(self.rt.info()["problems"]))
        ready={"path":str(self.paths.local/"components/nvidia/fixture"),"ready":True,"streamlineReady":False}
        with patch("launcher.graphics_sdk.GraphicsSDK.status",return_value=ready):
            state=self.rt.info()
            self.assertTrue(state["ready"])
            self.assertEqual(self.rt.plan()["envOverrides"]["LARP_DLSS_PATH"],ready["path"])
            self.assertNotIn("LARP_STREAMLINE_DIR",self.rt.plan()["envOverrides"])
        write_json(self.paths.settings_json,{"upscaler":"fsr","frame_generation":"off"})
        self.assertTrue(self.rt.info()["ready"])

    def test_player_preparation_leaves_distribution_and_user_plugin_settings_separate(self):
        from launcher.mods import Mods
        before = {p.relative_to(self.rt.root):p.read_bytes() for p in self.rt.root.rglob("*") if p.is_file()}
        self.assertFalse(self.paths.mods_dir.exists())
        self.rt._prepare_player()
        self.paths.mods_dir.mkdir(parents=True, exist_ok=True)
        ini = self.paths.mods_dir / "ghst-trainer.ini"
        ini.write_bytes(b"user options")
        Mods(self.paths).prepare()
        self.assertEqual(self.rt.exe.read_bytes(), (self.rt.root/"bin/larp.exe").read_bytes())
        self.assertEqual(self.rt.plan()["envOverrides"]["LOCALAPPDATA"], str(self.paths.runtime_profile))
        self.assertEqual((self.paths.mods_dir/"ghst-trainer.dll").read_bytes(), before[Path("mods/ghst-trainer.dll")])
        self.assertEqual(ini.read_bytes(), b"user options")
        self.assertEqual(before, {p.relative_to(self.rt.root):p.read_bytes() for p in self.rt.root.rglob("*") if p.is_file()})

    def test_precompile_requires_real_pipeline_recipe_and_honors_custom_location(self):
        with patch("launcher.runtime.subprocess.Popen") as start:
            with self.assertRaisesRegex(ValueError, "渲染管线"):
                self.rt.precompile()
            start.assert_not_called()
        override = self.paths.local / "other pipeline cache"
        override.mkdir(parents=True)
        (override / "created-pipelines.bin").write_bytes(b"fixture")
        self.paths.shared_settings.parent.mkdir(parents=True)
        self.paths.shared_settings.write_text('[system]\npipeline_cache_dir = "' + str(override) + '"\n', encoding="utf-8")
        self.assertEqual(_pipeline_dir(self.paths), override)
        self.assertTrue(self.rt.info()["precompile"]["available"])

    def test_launch_waits_for_a_save_operation_to_finish(self):
        from launcher.library import _operation_lock
        with _operation_lock(self.paths.local), patch("launcher.runtime.subprocess.Popen") as start:
            with self.assertRaises((ValueError, OSError)):
                self.rt.launch()
            start.assert_not_called()

    def test_cuda_relaunch_after_club_was_closed_during_a_stall(self):
        from launcher import xess_cuda as cuda
        from launcher.paths import atomic_bytes
        log = self.paths.local / "logs/game-previous.log"
        atomic_bytes(log, b"Streamline: DLSS Frame Generation is on, but no generated frame was shown\n")
        write_json(cuda.prefs(self.paths), {"enabled": True, "multiplier": "4x"})
        write_json(self.rt.session_file, dict(status="running", kind="game", engine="larp", pid=991,
                   renderer=cuda.ID, log=str(log), xessVersion=cuda.VERSION, xessProfile="auto"))
        with patch.object(self.rt, "_sdk", return_value=self.rt.bin), patch.object(cuda, "supported", return_value=True), \
             patch.object(cuda, "baseline_ready", return_value=True), patch.object(cuda, "install"), \
             patch("launcher.runtime.subprocess.Popen") as start, patch("launcher.runtime.threading.Thread"):
            start.return_value.pid = 9999999
            job = self.rt.launch()
        self.assertEqual(job["renderer"], cuda.ID)
        self.assertTrue(job["xessReduced"])
        env = start.call_args.kwargs["env"]
        self.assertEqual(env["LARP_FRAME_GENERATION"], "4x")
        self.assertEqual(env["LARP_FG_HUDLESS"], "0")

    def test_launch_retires_a_stuck_preview_rollback_before_starting_the_player(self):
        from launcher import component_store as store
        store.save_choices(self.paths, {"pending": {"id": "ghst-previews", "old": "a" * 64,
                                                     "new": store.BASE, "undo": True}})
        with patch("launcher.runtime.subprocess.Popen") as spawn, patch("launcher.runtime.threading.Thread"):
            spawn.return_value.pid = 9999999
            self.assertEqual(self.rt.launch()["kind"], "game")
            spawn.assert_called_once()
        self.assertNotIn("pending", store.choices(self.paths))
        self.assertTrue((self.paths.mods_dir / "ghst-trainer.dll").is_file())

    def test_exit_thread_captures_crash_and_leaves_settings_until_restore(self):
        from bridge import Desktop
        from zipfile import ZipFile
        app = Desktop(self.paths)
        write_json(self.paths.local / "first-run-v1.json", dict(state="completed", playerReady=True, cacheRevision=3))
        real_popen = subprocess.Popen

        def probe(args, **kwargs):
            self.assertEqual(Path(args[0]), app.runtime.exe)
            expected = "60" if exit_code else "120"
            self.assertEqual(app.picture_view()["values"]["frame_rate"], expected)
            return real_popen([sys.executable, "-c", "raise SystemExit(%d)" % exit_code], **kwargs)

        with patch.object(app, "terms", return_value={"accepted": True}), \
             patch("bridge.radio_tools.follow_game", return_value=None), \
             patch("launcher.runtime.subprocess.Popen", side_effect=probe):
            for exit_code in (0, 1):
                if exit_code:
                    app.save_picture({"frame_rate": "60"})
                app.run("launch", {})
                for _ in range(250):
                    status = app.run("sessionStatus", {})
                    if not status["pending"]:
                        break
                    time.sleep(.02)
                self.assertFalse(status["pending"], status)
        self.assertEqual(app.picture_view()["values"]["frame_rate"], "60")
        self.assertIn("graphics/frame_rate", [row["key"] for row in status["changes"]])
        log = status["crashDetail"]["report"]
        with ZipFile(self.paths.local / "reports" / "crashes" / log) as archive:
            summary = json.loads(archive.read("summary.json"))
            self.assertIn("graphics/frame_rate", summary["configurationChanges"]["fields"])
        app.run("restoreSession", {"id": status["crash"], "key": "graphics/frame_rate"})
        self.assertEqual(app.picture_view()["values"]["frame_rate"], "120")

    def test_session_write_retries_a_transient_windows_sharing_error(self):
        from launcher.runtime import _save_json
        denied = PermissionError("in use")
        denied.winerror = 5
        original = os.replace
        def replace(source, target):
            if blocked:
                blocked.pop()
                raise denied
            original(source, target)
        blocked = [True]
        with patch("launcher.paths.os.replace", side_effect=replace):
            _save_json(self.rt.session_file, {"status": "completed"})
        self.assertEqual(json.loads(self.rt.session_file.read_bytes()), {"status": "completed"})

    def test_real_subprocess_transport_only_runs_an_isolated_console_fixture(self):
        real_popen = subprocess.Popen
        fake = self.paths.bundle / "probe.py"
        fake.write_text("import json,os,sys\n"
                        "print(json.dumps([sys.argv[1:],os.environ.get('LARP_NO_MODS'),os.environ.get('LARP_PRELOAD'),"
                        "os.environ.get('LARP_UNWANTED'),os.getcwd()]))\n"
                        "if os.environ.get('LARP_PRELOAD')=='1':print('pipelines: preload done, leaving blobs_not_written=0')\n",
                        encoding="utf-8")

        def run_probe(args, **kwargs):
            self.assertEqual(Path(args[0]), self.rt.exe)
            return real_popen([sys.executable, str(fake)] + args[1:], **kwargs)

        (self.paths.cache_dir / "pipelines").mkdir(parents=True)
        (self.paths.cache_dir / "pipelines/created-pipelines.bin").write_bytes(b"recipe")
        with patch("launcher.runtime.subprocess.Popen", side_effect=run_probe), patch.dict(
                os.environ, {"LARP_UNWANTED": "do not pass"}):
            for kind, start in [("game", self.rt.launch), ("precompile", self.rt.precompile)]:
                job = start()
                self.assertEqual(job["kind"], kind)
                for _ in range(300):
                    state = json.loads(self.rt.session_file.read_bytes())
                    if state["status"] != "running":
                        break
                    time.sleep(0.02)
                self.assertEqual(state["status"], "completed", state)
                self.assertEqual(state["exitCode"], 0)
                argv, no_mods, preload, unwanted, cwd = json.loads(Path(job["log"]).read_text().splitlines()[0])
                self.assertEqual(argv, self.rt.plan()["args"])
                self.assertEqual(Path(cwd), self.paths.runtime_home)
                self.assertIsNone(unwanted)
                self.assertEqual((no_mods, preload), ("1", "1") if kind == "precompile" else ("0", None))
                if kind == "precompile":
                    self.assertTrue(Path(job["log"]).name.startswith("translate-"))
        self.assertEqual(self.rt.info()["precompile"]["status"], "completed")

