from contextlib import nullcontext
import ctypes
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from bridge import Desktop
from launcher import nvidia_heap as nv
from launcher.paths import Paths


DEFAULT = "in no profile, shader heap not set (the driver's 512 MiB), dxcache dir not set"
OWN = ('profile "Larp (shader heap)", matched application "larp.exe" (lookup "D:\\游戏\\larp.exe"), '
       'shader heap 2048 MiB (0x80000000), dxcache dir not set')
SCOPE = dict(engine="larp", variant="nvidia")


def rows(a, b, c):
    return f"global NVIDIA shader disk cache: cap unlimited\nlarp.exe: {a}\nlarp.exe: {b}\ngame_scarlett_master.exe: {c}\n"


class NvidiaHeapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.exe = Path(tmp.name) / "larp.exe"
        self.exe.touch()
        self.paths = Paths.for_user(self.exe.parent, self.exe.parent / "data")

    def test_verified_status_format_and_default(self):
        self.assertEqual(nv._profile(rows(DEFAULT, DEFAULT, DEFAULT)), (512, 512))
        self.assertEqual(nv._profile(rows(OWN, OWN, DEFAULT)), (2048, 512))
        small = OWN.replace("2048 MiB (0x80000000)", "1024 MiB (0x40000000)")
        self.assertEqual(nv._profile(rows(small, small, small)), (1024, 1024))

    def test_foreign_profiles_mismatched_paths_or_unknown_output_are_not_defaults(self):
        for text in ("", rows(DEFAULT, DEFAULT, "could not be read"), rows(OWN, DEFAULT, OWN),
                     rows(OWN, OWN, OWN.replace("Larp (shader heap)", "Another game")),
                     rows(OWN, OWN, OWN) + "the basename lookup did not identify the same profile",
                     rows(OWN, OWN, OWN.replace("2048", "1024"))):
            with self.subTest(text=text), self.assertRaises(ValueError):
                nv._profile(text)

    def test_status_command_only_uses_read_flags(self):
        with patch.object(nv.subprocess, "run", return_value=Mock(returncode=0,stdout=rows(OWN, OWN, OWN).encode())) as run, \
                patch.object(nv.subprocess, "CREATE_NO_WINDOW", 0, create=True):
            self.assertEqual(nv._query(self.exe, self.paths), (2048, 2048))
            self.assertEqual(run.call_args[0][0], [str(self.exe), "nv-profile", "--exe",
                str(self.paths.player_for_engine(*nv.SCOPE) / "bin/larp.exe"), "--exe", "game_scarlett_master.exe"])

    def test_unrecognized_utility_is_not_executed(self):
        with patch.object(nv.store, "active", return_value={"files":{"bin/larp.exe":{"sha256": "f"*64}}}), \
                patch.object(nv.store, "choices", return_value={}), self.assertRaisesRegex(ValueError, "尚未验证"):
            nv._tool_source(self.paths)

    def test_driver_changes_require_live_confirmation_and_matching_readback(self):
        with patch.object(nv, "preferred_card", return_value=dict(name="NVIDIA GeForce RTX 4070 SUPER", vram=12<<30)), \
                patch.object(nv, "_tool", return_value=nullcontext(self.exe)), patch.object(nv, "_query") as read, \
                patch.object(nv, "_write") as write:
            read.return_value = (512, 512)
            self.assertEqual(nv.settings(self.paths), dict(current=512,recommended=2048))
            for invalid in (True, 2048.0, "1024", -1, 512, 4096, None):
                with self.assertRaises(ValueError):
                    nv.settings(self.paths, dict(size=invalid, previous=512))
            with self.assertRaisesRegex(ValueError, "已变化"):
                nv.settings(self.paths, dict(size=2048, previous=1024))
            read.return_value = (2048, 2048)
            self.assertEqual(nv.settings(self.paths, dict(size=2048, previous=512))["current"], 2048)
            write.assert_not_called()
            read.side_effect = [(512,512), (2048,2048), (512,512), (2048,512), (512,512), ValueError()]
            self.assertEqual(nv.settings(self.paths, dict(size=2048, previous=512))["current"], 2048)
            write.assert_called_once_with(self.exe,2048)
            for error in ("不一致","未能读回"):
                with self.assertRaisesRegex(ValueError, error):
                    nv.settings(self.paths, dict(size=2048, previous=512))

    def test_vram_advice_and_other_gpu(self):
        with patch.object(nv, "_tool", return_value=nullcontext(self.exe)), \
                patch.object(nv, "preferred_card") as card, patch.object(nv, "_query", return_value=(512,512)):
            card.return_value = dict(name="NVIDIA GeForce RTX 4060", vram=8<<30)
            self.assertEqual(nv.settings(self.paths)["recommended"],1024)
            card.return_value = dict(name="Radeon", vram=16<<30)
            with self.assertRaises(ValueError):
                nv.settings(self.paths)

    def test_desktop_blocks_wrong_scope_busy_and_running_game(self):
        app = Desktop(self.paths)
        with patch.object(app, "_scope", return_value=("larp","amd")) as scope, \
                patch.object(app.components, "busy", return_value=False) as busy, \
                patch("bridge.game_running", return_value=False) as running, patch.object(nv,"settings") as driver:
            with self.assertRaises(ValueError):
                app.run("shaderHeap", SCOPE)
            scope.return_value = nv.SCOPE
            busy.return_value=True
            with self.assertRaises(ValueError):
                app.run("setShaderHeap", SCOPE)
            busy.return_value=False
            running.return_value=True
            with self.assertRaises(ValueError):
                app.run("setShaderHeap", SCOPE)
            driver.assert_not_called()
            running.return_value=False
            app.run("shaderHeap", SCOPE)
            driver.assert_called_once_with(self.paths)
            driver.reset_mock()
            args = dict(SCOPE, previous=512, size=2048)
            app.run("setShaderHeap", args)
            driver.assert_called_once_with(self.paths,args)
            self.assertFalse(self.paths.settings_json.exists())

    @unittest.skipUnless(os.name=="nt","Windows")
    def test_tampered_executable_is_rejected_before_launch(self):
        with self.assertRaisesRegex(ValueError,"尚未验证"), nv._verified(self.exe):
            self.fail("unexpected verification")

    @unittest.skipUnless(os.name=="nt","Windows")
    def test_windows_request_uses_fixed_flags_and_handles_refusal(self):
        shell, system = Mock(), Mock()
        commands = []
        def simulate(request):
            info = request._obj
            commands.append((info.lpVerb, info.lpParameters, info.lpFile))
            info.hProcess = 42
            return True
        shell.ShellExecuteExW.side_effect = simulate
        system.WaitForSingleObject.return_value = 0
        def refuse(handle,ptr):
            ptr._obj.value = 3
            return True
        system.GetExitCodeProcess.side_effect = refuse
        with patch.object(ctypes, "WinDLL", side_effect=lambda name, **kw: shell if name=="shell32" else system):
            with self.assertRaisesRegex(ValueError,"其他程序"):
                nv._write(self.exe, 2048)
            self.assertEqual(commands,[("runas","nv-profile --mb 2048 --exe game_scarlett_master.exe",str(self.exe))])
            system.CloseHandle.assert_called_once_with(42)
            shell.ShellExecuteExW.side_effect = None
            shell.ShellExecuteExW.return_value = False
            with patch.object(ctypes,"get_last_error", return_value=1223),self.assertRaisesRegex(ValueError, "已取消"):
                nv._write(self.exe, 1024)
            with self.assertRaises(ValueError):
                nv._write(self.exe, "1024 --extra")
