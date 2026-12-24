import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from launcher import component_store as store
from launcher.cachetools import CacheTools, _job_lock
from launcher.library import Library
from launcher.paths import Paths, read_json
from launcher.runtime import Runtime, TITLE_EXE, _pipeline_dir


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class RoutingTests(unittest.TestCase):
    def setUp(self):
        background = patch("launcher.ghst_previews.start")
        background.start()
        self.addCleanup(background.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = Paths(base / "library", base / "bundle", base / "user")
        self.rt = Runtime(self.paths)
        self.game = base / "game"
        write(self.game / TITLE_EXE, b"unplayable fixture")
        write(self.game / "MicrosoftGame.config", b"<Game><TitleId>7952987A</TitleId></Game>")
        write(self.paths.config_json, json.dumps({"game_dir": str(self.game), "untouched": 5}).encode())
        write(self.paths.settings_json, b'{"frame_generation":"4x","upscaler":"dlss","frame_generator":"dlss"}')
        write(self.paths.shared_settings, b"[picture]\nframe_generation = 4x\n")
        write(self.paths.saves / "slot", b"existing progress")
        self.old_picture = self.paths.shared_settings.read_bytes()
        self.gpu = patch("launcher.gpu.preferred_larp_variant", return_value="nvidia").start()
        self.addCleanup(patch.stopall)
        self.processes = patch("launcher.runtime._processes", return_value={}).start()
        self.make_larp(self.rt.root, "NVIDIA-fixture", b"nvidia")
        self.make_larp(self.rt.packages.root("larp-amd"), "AMD-fixture", b"amd")
        write(self.rt.packages.executable("darner"), b"unplayable Darner")
        self.available = {"larp-amd", "darner"}
        def package_status(package):
            return {"id": package, "version": package + "-fixture", "ready": package in self.available,
                    "state": "ready" if package in self.available else "available", "path": str(self.rt.packages.root(package)),
                    "executable": str(self.rt.packages.executable(package)), "downloadBytes": 100, "receivedBytes": 100}
        self.status = patch.object(self.rt.packages, "status", side_effect=package_status).start()

    @staticmethod
    def make_larp(root, version, prefix):
        files = {}
        for name in ("bin/larp.exe", "bin/D3D12/D3D12Core.dll", "bin/fsr/amd_fidelityfx_loader_dx12.dll",
                     "bin/fsr/amd_fidelityfx_upscaler_dx12.dll", "bin/fsr/amd_fidelityfx_framegeneration_dx12.dll"):
            data = prefix + name.encode()
            write(root / name, data)
            files[name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        write(root / "manifest.json", json.dumps({"coreVersion": version, "files": files}).encode())

    def test_retired_selections_fall_back_without_overwriting_local_data(self):
        for previous in ({"selected":"darner"}, {"selected":"larp", "primary":"kelvaroq"},
                         {"selected":"kelvaroq"}, {"selected":"darner", "primary":"vodka"}):
            with self.subTest(previous=previous):
                write(self.paths.engine_config, json.dumps(previous).encode())
                self.assertEqual(self.rt.engines()["selected"], "larp")
                self.assertEqual([i["id"] for i in self.rt.engines()["items"]], ["larp"])
                for retired in ("darner", "kelvaroq"):
                    self.assertRaises(ValueError, self.rt.select_engine, retired)
                self.assertEqual(read_json(self.paths.engine_config, {}), previous)
                self.assertEqual((self.paths.saves / "slot").read_bytes(), b"existing progress")
                self.assertEqual(self.paths.shared_settings.read_bytes(), self.old_picture)

    def test_failed_switch_does_not_change_the_persisted_engine(self):
        with patch.object(Paths, "offers_vodka", True):
            self.assertEqual([i["id"] for i in self.rt.engines()["items"]], ["larp", "vodka"])
            self.assertRaises(ValueError, self.rt.select_engine, "vodka")
        self.assertFalse(self.paths.engine_config.exists())


    def test_other_kernel_or_cache_migration_holds_selection(self):
        self.processes.return_value = {32: "larp.exe"}
        self.assertTrue(self.rt.engines()["busy"])
        with self.assertRaisesRegex(ValueError, "运行"):
            self.rt.select_engine("larp")
        self.processes.return_value = {}
        with _job_lock(CacheTools(self.paths).task_lock, True):
            self.assertTrue(self.rt.engines()["busy"])
            with self.assertRaisesRegex(ValueError, "缓存"):
                self.rt.select_engine("larp")
        self.assertEqual(self.rt.selected_engine, "larp")

    def run_probe(self, start, executable):
        """Run Python in place of a game engine, retaining the real transport."""
        original = subprocess.Popen
        def probe(args, **kwargs):
            self.assertEqual(Path(args[0]), executable)
            code = "import os,json,sys;print(json.dumps([sys.argv[1:],{k:v for k,v in os.environ.items() if k.startswith(('DARNER_','LARP_','KELVAROQ_','GTA6CLUB_INPUT_','GTA6CLUB_FISHING_','GTA6CLUB_WORK_','GTA6CLUB_FLIGHT_'))}]))"
            return original([sys.executable, "-c", code, *args[1:]], **kwargs)
        with patch("launcher.runtime.subprocess.Popen", side_effect=probe), patch.dict(
                os.environ, {"DARNER_UNWANTED":"bad", "LARP_UNWANTED":"bad", "GTA6CLUB_FISHING_KEYS":"inherited",
                             "GTA6CLUB_FLIGHT_BINDINGS":"inherited"}):
            job = start()
            for _ in range(200):
                result = read_json(self.rt.session_file, {})
                if result.get("status") != "running":
                    break
                time.sleep(.02)
            self.assertEqual(result["status"], "completed", result)
        argv, env = json.loads(Path(job["log"]).read_bytes())
        self.assertNotIn("DARNER_UNWANTED", env)
        self.assertNotIn("LARP_UNWANTED", env)
        return job, argv, env

    def test_safe_launch_only_disables_plugins_for_that_session(self):
        write(self.paths.default_controls, b"MoveUp = W\nMoveDown = S\n")
        job, _, env = self.run_probe(self.rt.launch_safe, self.rt.exe)
        self.assertTrue(job["safe"])
        self.assertEqual(env["LARP_NO_MODS"], "1")
        self.assertNotIn("GTA6CLUB_WORK_HELPER", env)
        self.assertEqual(env["LARP_FRAME_GENERATION"], "off")
        self.assertEqual(self.paths.shared_settings.read_bytes(), self.old_picture)
        self.assertEqual((self.paths.saves / "slot").read_bytes(), b"existing progress")

    def test_playtime_counts_a_game_once_and_skips_precompilation(self):
        session = dict(kind="game", log="game-a.log", started="2026-12-10T18:00:00+00:00",
                       ended="2026-12-10T18:10:30+00:00", status="completed")
        self.rt._remember_playtime(session)
        self.rt._remember_playtime(session)
        self.rt._remember_playtime(dict(session, kind="precompile", log="translate.log"))
        self.assertEqual(self.rt.playtime({})["seconds"], 630)
        self.assertEqual(self.rt.playtime(dict(session, log="game-b.log"))["seconds"], 1260)

    def test_vodka_precompile_play_native_and_switch_back_share_only_player_data(self):
        from launcher.vodka import VodkaSettings
        from launcher.vodka_controls import VodkaControls
        from launcher import work_input
        for name in work_input.DIGESTS:
            rel = Path(work_input.BUNDLE_FOLDER, name)
            write(self.paths.bundle / rel, (Path(__file__).resolve().parents[1] / rel).read_bytes())
        write(self.paths.bundle / "component-defaults.json", b'[{"id":"vodka"}]')
        self.enter_rtx = patch("launcher.gpu.supports_vodka", return_value=True)
        self.enter_rtx.start()
        self.addCleanup(self.enter_rtx.stop)
        self.assertEqual(self.rt.selected_engine, "larp")
        self.assertFalse(self.rt._engine("vodka")["ready"])
        payload = {"bin/vodka.exe": b"fixture", "bin/D3D12/D3D12Core.dll": b"runtime",
                   "bin/shader-replace/fixture.dxil": b"shader"}
        files = {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for name, data in payload.items()}
        manifest = store.canonical(dict(id="vodka", version="v0.4.15", channel="official", files=files))
        token = hashlib.sha256(manifest).hexdigest()
        root = store.base_dir(self.paths) / "vodka" / token
        for name, data in payload.items():
            write(root / name, data)
        write(root / "manifest.json", manifest)
        store.save_choices(self.paths, {"items": {"vodka": {"active": token}}})
        self.rt.select_engine("vodka")
        exe = self.paths.player_for_engine("vodka") / "bin/vodka.exe"
        job, argv, env = self.run_probe(self.rt.precompile, exe)
        self.assertEqual(argv, ["prepare-shaders", str(self.game), "--pipelines"])
        self.assertEqual(env["LARP_NO_MODS"], "1")
        self.assertNotIn("GTA6CLUB_INPUT_LOG", env)
        self.assertNotIn("GTA6CLUB_FISHING_KEYS", env)
        self.assertNotIn("GTA6CLUB_FLIGHT_BINDINGS", env)
        self.assertFalse((self.paths.mods_dir / work_input.PLUGIN).exists())
        self.assertTrue(Path(job["log"]).name.startswith("vodka-translate-"))
        self.assertEqual(self.rt.info()["precompile"]["status"], "completed")
        graph = VodkaSettings(self.paths)
        graph.save_graphics({"upscaler": "off", "frame_generation": "off", "console": "series-s", "skip_intro": True})
        job, argv, env = self.run_probe(self.rt.launch, exe)
        self.assertEqual(argv, ["run", str(self.game / TITLE_EXE), "--execute", "--console", "series-s", "--", "-skipToIIS"])
        self.assertTrue(Path(job["log"]).name.startswith("vodka-game-"))
        self.assertEqual(read_json(self.rt.session_file, {})["graphics"]["LARP_FRAME_GENERATION"], "off")
        self.assertNotIn("LARP_FRAME_GENERATION", env)
        self.assertEqual(Path(env["LARP_SHADER_REPLACE"]), root / "bin/shader-replace")
        self.assertEqual(Path(env["LARP_CACHE_DIR"]), self.paths.cache_for_engine("vodka"))
        self.assertNotEqual(Path(env["LARP_CACHE_DIR"]), self.paths.cache_for_engine("larp"))
        self.assertTrue(Path(env["LARP_MNK_BINDINGS"]).samefile(VodkaControls(self.paths).controls_path))
        self.assertEqual((env["LARP_MNK"], env["LARP_NO_MODS"]), ("1", "0"))
        self.assertEqual(env["GTA6CLUB_INPUT_LOG"], job["log"])
        self.assertEqual(work_input.fishing_keys(VodkaControls(self.paths).keyboard()), env["GTA6CLUB_FISHING_KEYS"])
        work = work_input.work_bindings(VodkaControls(self.paths).keyboard())
        self.assertEqual(env["GTA6CLUB_WORK_BINDINGS"], work_input.work_groups(work))
        self.assertEqual(env["GTA6CLUB_WORK_KEYS"], work_input.hint(work))
        self.assertTrue(env["GTA6CLUB_FLIGHT_BINDINGS"].startswith("57/53/A0A1/A2A3/0120/"))
        self.assertNotIn(b"# GTA6Club pilot", Path(env["LARP_MNK_BINDINGS"]).read_bytes())
        self.assertTrue(Path(env["GTA6CLUB_WORK_HELPER"]).is_file())
        self.assertTrue((Path(env["LARP_MODS_DIR"]) / work_input.PLUGIN).is_file())
        self.assertTrue((Path(env["LARP_MODS_DIR"]) / work_input.HOST).is_file())
        data = Path(env["LARP_DATA_DIR"]) / "7952987A"
        self.assertTrue((data / "saves").samefile(self.paths.saves))
        self.assertTrue((data / "storage").samefile(self.paths.saves.parent / "storage"))
        self.assertTrue((data / "settings.ini").samefile(graph.native_picture))
        graph.save_graphics({"upscaler": "dlss", "frame_generation": "4x"})
        before = graph.native_picture.read_bytes()
        _, _, env = self.run_probe(self.rt.launch_native, exe)
        self.assertEqual([env["LARP_"+key] for key in ("UPSCALER", "FRAME_GENERATION", "REFLEX")], ["off"]*3)
        native_graphics = read_json(self.rt.session_file, {})["graphics"]
        self.assertEqual(native_graphics["LARP_FRAME_GENERATION"], "off")
        self.assertEqual(native_graphics["LARP_UPSCALER"], "off")
        self.assertEqual(graph.native_picture.read_bytes(), before)
        _, _, safe = self.run_probe(self.rt.launch_safe, exe)
        self.assertEqual(safe["LARP_NO_MODS"], "1")
        self.assertNotIn("GTA6CLUB_WORK_HELPER", safe)
        self.assertNotIn("GTA6CLUB_FLIGHT_BINDINGS", safe)
        self.assertEqual(graph.native_picture.read_bytes(), before)
        self.rt.select_engine("larp")
        self.assertEqual(Runtime(self.paths).selected_engine, "larp")
        self.assertEqual(self.rt.info()["precompile"]["status"], "idle")
        self.assertEqual(self.paths.shared_settings.read_bytes(), self.old_picture)
        self.assertEqual((self.paths.saves / "slot").read_bytes(), b"existing progress")

    def test_amd_uses_native_settings_and_shares_only_persistent_game_data(self):
        self.gpu.return_value = "amd"
        self.assertEqual(self.rt.package_id("larp"), "larp-amd")
        self.assertTrue(self.rt.info()["fsrAvailable"])
        verified_exe = self.rt.packages.executable("larp-amd").read_bytes()
        home = self.paths.player_for_engine("larp", "amd")
        _, argv, env = self.run_probe(self.rt.launch, home / "bin" / "larp.exe")
        self.assertNotIn("--console", argv)
        self.assertFalse(any(k.startswith("DARNER_") for k in env))
        self.assertNotIn("LARP_FRAME_GENERATION", env)
        self.assertNotIn("LARP_DLSS_PATH", env)
        self.assertEqual(self.rt.exe.read_bytes(), verified_exe)
        self.assertEqual(Path(env["LARP_CACHE_DIR"]), self.paths.cache_for_engine("larp", "amd"))
        self.assertNotEqual(Path(env["LARP_CACHE_DIR"]), self.paths.cache_for_engine("larp", "nvidia"))
        self.assertEqual(Path(env["LARP_FSR_PATH"]), self.rt.packages.root("larp-amd") / "bin" / "fsr")
        title = Path(env["LARP_DATA_DIR"]) / "7952987A"
        self.assertTrue((title / "saves").samefile(self.paths.saves))
        self.assertTrue((title / "storage").samefile(self.paths.saves.parent / "storage"))
        self.assertFalse((title / "settings.ini").samefile(self.paths.shared_settings))
        self.assertEqual(self.paths.shared_settings.read_bytes(), self.old_picture)
        self.assertEqual((self.paths.saves / "slot").read_bytes(), b"existing progress")
        self.assertNotEqual(Path(env["LARP_CONTROLS_INI"]), self.paths.controls)

    def test_amd_uses_verified_external_fsr_if_kernel_copy_is_incomplete(self):
        self.gpu.return_value = "amd"
        external = self.paths.local / "fsr"
        native = self.rt.root / "bin" / "fsr"
        with patch("launcher.fidelityfx.FidelityFX.locate", return_value=external) as resolve:
            self.assertEqual(self.rt._fsr_libraries(), (native, native))
            resolve.assert_not_called()
            (native / "amd_fidelityfx_framegeneration_dx12.dll").unlink()
            self.assertEqual(self.rt._fsr_libraries(), (external, external))
            resolve.assert_called_once()
            resolve.return_value = None
            self.assertEqual(self.rt._fsr_libraries(), (native, None))

    def test_amd_stages_only_the_enabled_bundled_trainer(self):
        data = b"bundled trainer fixture"
        rel = "mods/ghst-trainer.dll"
        nvidia_root = self.rt.root
        manifest = read_json(nvidia_root / "manifest.json", {})
        manifest["files"][rel] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        write(nvidia_root / rel, data)
        write(nvidia_root / "manifest.json", json.dumps(manifest).encode())
        write(self.paths.config_json, json.dumps({"game_dir": str(self.game), "cheat_menu_enabled": True}).encode())
        source = self.paths.runtime_home / "mods" / "other.dll"
        write(source, b"user's other NVIDIA mod")
        self.gpu.return_value = "amd"
        info = self.rt.info()
        self.assertTrue(info["capabilities"]["ghstExperimental"])
        self.assertFalse(info["capabilities"]["mods"])
        self.assertTrue(info["trainerEnabled"])
        _, _, env = self.run_probe(self.rt.launch, self.rt.exe)
        self.assertEqual(env["LARP_NO_MODS"], "0")
        self.assertEqual([p.name for p in self.paths.mods_dir.iterdir()], ["ghst-trainer.dll"])
        self.assertEqual((self.paths.mods_dir / "ghst-trainer.dll").read_bytes(), data)
        self.assertEqual(source.read_bytes(), b"user's other NVIDIA mod")
        self.rt.set_trainer(False)
        self.assertEqual(self.rt.plan()["envOverrides"]["LARP_NO_MODS"], "1")
        self.assertFalse((self.paths.mods_dir / "ghst-trainer.dll").exists())

    def test_legacy_cache_root_ignores_other_engines_and_their_pipeline_overrides(self):
        base = self.paths.local / "unusual-old-path"
        write(base / "shaders" / "dxil", b"NVIDIA")
        write(base / "darner" / "other", b"Darner assets")
        write(base / "larp-amd" / "shaders" / "third", b"AMD")
        write(self.paths.config_json, json.dumps({"cache_dir": str(base), "game_dir": str(self.game)}).encode())
        self.assertEqual(self.paths.cache_dir, base)
        self.assertEqual(Library(self.paths).cache()["bytes"], len(b"NVIDIA"))
        custom = base / "original-pipelines"
        self.paths.shared_settings.write_text("pipeline_cache_dir = " + str(custom), encoding="utf8")
        self.assertEqual(_pipeline_dir(self.paths), custom)
        write(self.paths.engine_config, b'{"selected":"darner"}')
        self.assertEqual(_pipeline_dir(self.paths), custom)
        self.assertEqual((base / "darner/other").read_bytes(), b"Darner assets")
        self.assertEqual(self.paths.saves, self.paths.data_dir / "7952987A" / "saves")

    def test_cache_size_uses_only_active_root_and_pipeline_for_play_and_preload(self):
        root = self.paths.cache_dir
        write(root / "shaders/09/translated", b"shader")
        write(root / "larp/pipelines/created-pipelines.bin", b"copied one level too deep")
        write(root / "cache/darner/pipelines/known-pipelines.bin", b"another engine")
        write(root / ".gta6club-driver-backups/old/removed.bin", b"quarantined")
        write(root / "pipelines/created-pipelines.bin", b"inactive")
        second = self.paths.runtime_home / "custom pipeline"
        write(second / "created-pipelines.bin", b"recipe")
        write(second / "blobs-group/aa/blob", b"blob")
        write(second / "my-file.txt", b"personal notes")
        write(self.paths.shared_settings, ('pipeline_cache_dir=default\n[layer]\n'
                                         'pipeline_cache_dir="custom pipeline" ; in use\n').encode("utf-16"))
        for precompile in (False, True):
            plan = self.rt.plan(precompile=precompile)
            self.assertEqual(plan["envOverrides"]["LARP_CACHE_DIR"], str(root))
            self.assertEqual(plan["cwd"], str(self.paths.runtime_home))
            self.assertEqual(self.rt.info()["precompile"]["path"], str(second))
            self.assertTrue(self.rt.info()["precompile"]["available"])
        library = Library(self.paths)
        view = library.cache()
        self.assertEqual(view["pipeline"], str(second))
        self.assertEqual((view["count"], view["bytes"]), (3, 16))
        write(second / "created-shaders.bin", b"another")
        self.assertEqual(library.cache(refresh=True)["bytes"], 23)

    def test_amd_private_pipeline_setting_and_darner_direct_root(self):
        base = self.paths.local / "copied render cache"
        write(base / "translator.txt", b"darner translator")
        write(base / "pipelines/known-pipelines.bin", b"darner")
        write(self.paths.config_json, json.dumps({"cache_dir": str(base), "game_dir": str(self.game)}).encode())
        with patch("launcher.gpu.preferred_larp_variant", return_value="amd"):
            home = self.paths.player_for_engine("larp", "amd")
            custom = home / "amd pipes"
            write(home / "data/7952987A/settings.ini", b"pipeline_cache_dir=amd pipes\n")
            write(custom / "created-pipelines.bin", b"AMD")
            self.assertEqual(self.rt.info()["precompile"]["path"], str(custom))
            self.assertEqual(Library(self.paths).cache()["bytes"], 3)
            self.assertEqual(self.rt.plan()["envOverrides"]["LARP_CACHE_DIR"], str(base / "larp-amd"))
            write(self.paths.engine_config, b'{"selected":"darner"}')
            self.assertEqual(self.paths.cache_dir, base / "larp-amd")
            self.assertEqual((base / "pipelines/known-pipelines.bin").read_bytes(), b"darner")

    def test_parent_logging_filters_keep_pipeline_counters_without_verbose_global_logs(self):
        with patch.dict(os.environ, {"RUST_LOG":"warn"}):
            rule = self.rt.plan()["envOverrides"]["LARP_LOG"]
            self.assertTrue(rule.startswith("warn,"))
            self.assertIn("larp_gpu::pipeline::make=info", rule)
        with patch.dict(os.environ, {"LARP_LOG": "debug"}):
            self.assertEqual(self.rt.plan()["envOverrides"]["LARP_LOG"], "debug")
