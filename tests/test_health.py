import hashlib
import json
import struct
import tempfile
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from launcher.health import Health, integrity, preset, scan_games
from launcher.paths import Paths


class CheckTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.game=root/"library"/"title"
        self.game.mkdir(parents=True)
        self.paths=Paths(root/"config",root/"app",root/"local")
        self.paths.config_json.parent.mkdir(parents=True)
        self.paths.config_json.write_text(json.dumps({"game_dir":str(self.game),"client_key":"private-fixture","account":{"token":"fixture-token"}}))
        self.manifest=self.game/"MicrosoftGame.Config"
        self.manifest.write_text('<Game><TitleId>7952987A</TitleId><Identity Version="1.0.2.1"/><ExecutableList><Executable Name="game_scarlett_master.exe"/></ExecutableList></Game>')
        self.title=bytearray(90);self.title[:2]=b"MZ";struct.pack_into("<I",self.title,60,64);self.title[64:70]=b"PE\0\0\x64\x86"
        (self.game/"game_scarlett_master.exe").write_bytes(self.title)
        (self.game/"x.rpf").write_bytes(b"9FPR"+"abcd".encode())
        ttdb=self.game/"data/ttdb/graphics/ttdb_graphics.ttpf";ttdb.parent.mkdir(parents=True);ttdb.write_bytes(b"idx")
        self.refs=patch.multiple("launcher.health",ARCHIVES={"x.rpf":8},TITLE_SIZE=len(self.title),TITLE_SHA256=hashlib.sha256(self.title).hexdigest(),TTDB_SIZE=3)
        self.refs.start();self.addCleanup(self.refs.stop)

    def test_checks_real_format_and_reports_per_file_failures(self):
        ok=integrity(self.game)
        self.assertTrue(ok["referenceMatch"])
        self.assertEqual((ok["passed"],ok["total"]),(4,4))
        (self.game/"x.rpf").write_bytes(b"XXXXabcd")
        self.title[-1]=23
        (self.game/"game_scarlett_master.exe").write_bytes(self.title)
        results={r["name"]:r for r in integrity(self.game)["rows"]}
        self.assertFalse(results["x.rpf"]["ok"])
        self.assertIn("SHA-256",results["game_scarlett_master.exe"]["result"])
        (self.game/"x.rpf").unlink()
        self.assertEqual(next(r for r in integrity(self.game)["rows"] if r["name"]=="x.rpf")["result"],"缺少文件")

    def test_new_build_does_not_apply_an_old_size_or_identity_reference(self):
        self.manifest.write_text(self.manifest.read_text().replace("1.0.2.1","1.1.0.0"))
        (self.game/"x.rpf").write_bytes(b"9FPRother-data")
        report=integrity(self.game)
        self.assertFalse(report["referenceMatch"])
        self.assertIsNone(next(r for r in report["rows"] if r["name"]=="x.rpf")["expected"])
        self.assertTrue(report["warnings"])

    def test_malformed_manifest_and_no_game(self):
        self.manifest.write_bytes(b"[not xml]")
        self.assertFalse(integrity(self.game)["rows"][0]["ok"])
        self.assertEqual(integrity(None)["total"],0)

    def test_duplicate_candidate_and_reversible_graphics_dll(self):
        f=self.game/"x.rpf"
        f.rename(self.game/"x (1).rpf")
        bad=next(row for row in integrity(self.game)["rows"] if row["name"]=="x.rpf")
        self.assertEqual(bad["duplicates"],["x (1).rpf"])
        dll=self.game/"d3d12.dll";dll.write_bytes(b"user mod")
        check=Health(self.paths)
        with patch("launcher.library._require_idle"):
            self.assertTrue(check.graphics_dll(False)["graphicsDll"]["parked"])
            self.assertFalse(dll.exists())
            dll.write_bytes(b"new mod")
            with self.assertRaises(ValueError):check.graphics_dll(True)
            self.assertEqual(dll.read_bytes(),b"new mod")
            dll.unlink()
            self.assertTrue(check.graphics_dll(True)["graphicsDll"]["active"])
            self.assertEqual(dll.read_bytes(),b"user mod")

    def test_recommendation_uses_actual_vram_and_does_not_apply(self):
        before=self.paths.config_json.read_bytes()
        hardware={"gpus":[{"name":"NVIDIA GeForce RTX 5060 Ti","vram":16<<30}],"display":{"width":3840}}
        settings=preset("performance",hardware)
        self.assertEqual(settings["frame_generation"],"3x")
        self.assertEqual(preset("quality",hardware)["resolution"],"3840x2160")
        self.assertEqual(before,self.paths.config_json.read_bytes())
        with self.assertRaises(ValueError):preset("balanced",{"gpus":[]})

    def test_tuning_and_export_follow_windows_graphics_preference(self):
        from launcher import gpu
        def adapter(name, capacity):
            return (None, SimpleNamespace(Description=name, DedicatedVideoMemory=capacity))
        cards = [adapter("Virtual Display", 24<<30), adapter("Integrated Graphics", 512<<20),
                 adapter("AMD Radeon RX 7600", 8<<30), adapter("NVIDIA RTX 4090", 24<<30)]
        health = Health(self.paths)
        display = dict(width=3840, height=2160, hz=120)
        with patch.object(gpu, "os", SimpleNamespace(name="nt")), patch.object(gpu, "_adapters", return_value=cards), \
                patch.object(gpu, "primary_display", return_value=display), patch("launcher.health.system_facts") as scan:
            fast = health.hardware(graphics_only=True)
            self.assertEqual(fast["display"], display)
            self.assertEqual(preset("quality", fast)["resolution"], "1920x1080")
            self.assertEqual(preset("quality", fast)["upscaler"], "fsr")
            self.assertEqual(gpu.graphics_filename(health.hardware), "RX 7600 8GB 画质配置")
            scan.assert_not_called()
            scan.return_value = {"cpu": "sample", "gpus": []}
            self.assertEqual(health.hardware()["cpu"], "sample")
            scan.assert_called_once()

    def test_unavailable_card_uses_cached_facts_and_accounts_for_folder_changes(self):
        health = Health(self.paths)
        with patch("launcher.gpu.preferred_card", return_value=None), \
                patch("launcher.health.system_facts", return_value={"gpus": []}) as scan:
            self.assertEqual(health.hardware(graphics_only=True), {"gpus": []})
            health.hardware()
            self.assertEqual(scan.call_count, 1)
            health.hardware(refresh=True)
            self.paths.config_json.write_text(json.dumps({"game_dir": str(self.game.parent)}))
            health.hardware()
            self.assertEqual(scan.call_count, 3)

    def test_full_hardware_queries_share_one_scan_and_do_not_block_tuning(self):
        health = Health(self.paths)
        card = dict(name="NVIDIA RTX 4060", vram=8<<30)
        started, release = threading.Event(), threading.Event()
        def blocking(paths):
            started.set()
            self.assertTrue(release.wait(5))
            return {"cpu": "sample"}
        with patch("launcher.gpu.preferred_card", return_value=card), \
                patch("launcher.gpu.primary_display", return_value=None), \
                patch("launcher.health.system_facts", side_effect=blocking) as scan, ThreadPoolExecutor(3) as pool:
            first = pool.submit(health.hardware)
            try:
                self.assertTrue(started.wait(3))
                second = pool.submit(health.hardware)
                fast = pool.submit(health.hardware, graphics_only=True)
                self.assertEqual(fast.result(timeout=2)["gpus"], [card])
            finally:
                release.set()
            self.assertEqual(first.result(), second.result())
            scan.assert_called_once()

    def test_driver_advisor_is_not_a_device_loss(self):
        log = dict(tail=["[advisor] NVIDIA 着色器堆仍为默认 512 MiB（可能导致 0x887A0005 设备丢失崩溃）。"],
                   updated=None, logPath="game-advisor.log")
        with patch("launcher.health.Library.diagnostics", return_value=log):
            self.assertFalse(Health(self.paths).diagnose()["findings"])
            log["tail"].append("larp: host GPU failure: host GPU device removed: 0x887A0005")
            self.assertEqual(Health(self.paths).diagnose()["findings"][0]["title"], "显卡停止响应")

    def test_diagnosis_keeps_crash_message_on_the_matching_log_only(self):
        health = Health(self.paths)
        log = dict(tail=["unhandled exception 0xc0000005"], updated=None, logPath="game-a.log")
        session = dict(log="game-a.log", crashMessage="游戏因访问冲突退出。", crashDetail=dict(kind="访问冲突"))
        with patch("launcher.health.Library.diagnostics", return_value=log), \
                patch("launcher.health.read_json", return_value=session):
            self.assertEqual(health.diagnose()["findings"], [dict(title="访问冲突", detail=session["crashMessage"])])
            log["logPath"] = "game-b.log"
            self.assertEqual(health.diagnose()["findings"][0]["title"], "游戏异常退出")

    def test_report_omits_private_configuration_and_log_content(self):
        health=Health(self.paths)
        with patch.object(health,"hardware",return_value={"cpu":"sample"}), patch.object(health,"diagnose",return_value={"findings":[],"logPath":"/some/user/path/run.log"}):
            dest=Path(health.report()["path"])
        with zipfile.ZipFile(dest) as z:
            self.assertEqual(z.namelist(),["diagnostics.json"])
            data=z.read("diagnostics.json").decode()
            self.assertNotIn("private-fixture",data);self.assertNotIn("fixture-token",data)
            self.assertNotIn("some/user/path",data);self.assertNotIn(str(self.game),data)
            self.assertEqual(json.loads(data)["files"]["passed"],4)

