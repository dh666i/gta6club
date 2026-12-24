from concurrent.futures import ThreadPoolExecutor
from ipaddress import IPv4Interface
from pathlib import Path
import shutil
import socket
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from launcher import lan, lan_rooms
from launcher.paths import Paths, update_json
from launcher.runtime import Runtime


LOCAL = IPv4Interface("192.168.8.12/24")
PEER = ("192.168.8.18", 7788)


def reply(nonce, name="朋友的房间", players=1, capacity=8, spawn=False, tail=b"\0", version=2):
    encoded = name.encode("utf-8")
    return (b"VM\x0d" + struct.pack("<QHB", nonce, version, len(encoded)) + encoded
            + bytes((players, capacity, int(spawn))) + (bytes(16) if spawn else b"") + tail)


class Rooms(unittest.TestCase):
    def test_public_invite_requires_a_global_unicast_address_and_fixed_port(self):
        self.assertEqual(lan_rooms.public_endpoint("1.1.1.1:7788"), ("1.1.1.1", 7788))
        for bad in ("127.0.0.1", "10.0.0.1", "192.168.8.18", "100.64.2.11", "224.0.0.1",
                    "1.1.1.1:20", "1.1.1.1:", "localhost", "0.0.0.0", "::1", "169.254.3.1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lan_rooms.public_endpoint(bad)
        with self.assertRaises(ValueError):
            lan_rooms.endpoint("1.1.1.1:7788", [LOCAL])

    def test_address_accepts_on_link_ipv4_and_optional_port(self):
        self.assertEqual(lan_rooms.endpoint(" 192.168.8.18 ", [LOCAL]), PEER)
        self.assertEqual(lan_rooms.endpoint("192.168.8.18:9010", [LOCAL]), (PEER[0], 9010))
        for bad in ("192.168.8.18:", "192.168.8.18:0", "192.168.8.18:65536", "192.168.8.255",
                    "192.168.9.18", "example.org", "0.0.0.0", "https://192.168.8.18"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lan_rooms.endpoint(bad, [LOCAL])

    def test_version_nonce_bounds_old_and_new_info(self):
        parse = lambda data: lan_rooms.parse_reply(data, 45, PEER)
        self.assertEqual(parse(reply(45, spawn=True, tail=b"\1")), {
            "name": "朋友的房间", "address": "192.168.8.18:7788", "players": 1, "capacity": 8, "locked": True})
        self.assertFalse(parse(reply(45, tail=b""))["locked"])
        for bad in (reply(55), reply(45, version=3), reply(45, players=9), reply(45, capacity=0),
                    reply(45, spawn=True)[:-4], reply(45)[:12], b"", b"xx" + reply(45)[2:]):
            self.assertIsNone(parse(bad))

    def test_udp_duplicate_replies_stay_one_room_and_expire(self):
        adapter = IPv4Interface("127.0.0.1/32")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
            server.bind(("127.0.0.1", 0))
            port = server.getsockname()[1]
            server.settimeout(2)
            def respond():
                data, peer = server.recvfrom(32)
                nonce, = struct.unpack("<Q", data[3:])
                for n in (nonce + 1, nonce, nonce):
                    server.sendto(reply(n), peer)
            with patch.object(lan_rooms, "PORT", port), ThreadPoolExecutor(1) as pool:
                done = pool.submit(respond)
                rooms = lan_rooms.discover([adapter], timeout=.18)
                done.result()
                self.assertEqual(len(rooms), 1)
                self.assertEqual(rooms[0]["address"], f"127.0.0.1:{port}")
                self.assertEqual(lan_rooms.discover([adapter], timeout=.06), [])


class LocalRoom(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.paths = Paths(root / "library", root / "bundle", root / "local")
        self.lan = lan.Lan(self.paths)
        self.addCleanup(self.lan.close)
        self.room = {"name": "好友房间", "address": "192.168.8.12:7788", "players": 0, "capacity": 8, "locked": False}

    def test_only_one_host_and_stale_disband_does_not_close_replacement(self):
        child = Mock()
        child.poll.return_value = None
        def spawn(argv, **opts):
            opts["stdout"].write(b"server on 192.168.8.12:7788 (protocol 2)")
            opts["stdout"].flush()
            return child
        def create():
            try:
                return self.lan.create("好友房间", "玩家")
            except ValueError as error:
                return str(error)
        with patch.object(lan_rooms, "interfaces", return_value=[LOCAL]), patch.object(self.lan, "_prepare"), \
                patch.object(lan, "_room_job", return_value=None), \
                patch.object(lan.subprocess, "Popen", side_effect=spawn) as start, \
                patch.object(lan_rooms, "discover", return_value=[self.room]), ThreadPoolExecutor(2) as pool:
            first, second = pool.submit(create), pool.submit(create)
            results = [first.result(), second.result()]
            hosted, = [r for r in results if isinstance(r, dict)]
            self.assertTrue(any(isinstance(r, str) and "已经" in r for r in results))
            self.assertIn("解散", self.lan.blocker())
            with self.assertRaises(ValueError):
                self.lan.disband("another-room")
            child.terminate.assert_not_called()
            self.lan.disband(hosted["id"])
            child.terminate.assert_called_once()
            self.assertEqual(self.lan.blocker(), "")
            self.assertIsNotNone(self.lan.create("好友房间", "玩家"))
            child.poll.return_value = 3
            self.assertIsNone(self.lan.status()["room"])
            self.assertIn("退出", self.lan.status()["issue"])
            self.assertEqual(start.call_count, 2)

    def test_private_direct_room_verifies_lock_and_discards_temporary_config(self):
        child = Mock()
        child.poll.return_value = None
        files, configs = [], []
        def spawn(args, **options):
            path = Path(args[args.index("--cfg") + 1])
            files.append(path)
            configs.append(path.read_text())
            options["stdout"].write(b"server on 192.168.8.12:7788 (protocol 2)")
            options["stdout"].flush()
            return child
        with patch.object(lan_rooms, "interfaces", return_value=[LOCAL]), patch.object(self.lan, "_prepare"), \
                patch.object(lan, "_room_job", return_value=None), \
                patch.object(lan.subprocess, "Popen", side_effect=spawn) as start, \
                patch.object(lan_rooms, "discover", return_value=[self.room]):
            with self.assertRaisesRegex(ValueError, "密码"):
                self.lan.create("好友房间", "玩家", public_address="1.1.1.1")
            child.terminate.assert_called_once()
            self.room["locked"] = True
            result = self.lan.create("好友房间", "玩家", public_address="1.1.1.1")
            self.assertEqual(result["publicAddress"], "1.1.1.1:7788")
            code = result["roomCode"]
            self.assertIn('set sv_master 0', configs[-1])
            self.assertIn('set sv_password "' + code + '"', configs[-1])
            self.assertNotIn(code, str(start.call_args.args[0]))
            self.assertNotIn(code.encode(), self.lan.prefs.read_bytes())
            self.assertFalse(any(p.exists() for p in files))
            self.lan.disband(result["id"])

    def test_direct_join_never_accepts_a_room_that_no_longer_needs_a_password(self):
        with patch.object(self.lan, "_prepare") as prepare, patch.object(lan_rooms, "direct_room", return_value=self.room):
            with self.assertRaisesRegex(ValueError, "密码"):
                self.lan.prepare_join("1.1.1.1", "好友", "test", direct=True)
            prepare.assert_not_called()

    def test_bad_room_stops_before_component_setup_and_rechecks_after_setup(self):
        with patch.object(self.lan, "_prepare") as install, patch.object(lan_rooms, "lookup") as lookup:
            for fields, message in [({"players":8}, "已满"), ({"locked":True}, "密码")]:
                lookup.return_value = dict(self.room, **fields)
                with self.assertRaisesRegex(ValueError, message):
                    self.lan.prepare_join(self.room["address"], "玩家")
            install.assert_not_called()
            lookup.side_effect = [self.room, dict(self.room, name="刚更换的房间")]
            with self.assertRaisesRegex(ValueError, "变了"):
                self.lan.prepare_join(self.room["address"], "玩家")
            self.assertFalse(self.lan.prefs.exists())

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/VI-MP/windows-x64.zip").is_file(),
                         "Requires the optional runtime/VI-MP/windows-x64.zip fixture")
    def test_embedded_release_prepares_and_repairs_offline(self):
        archive = self.paths.bundle / lan.PACKAGE.bundled_archive
        archive.parent.mkdir(parents=True)
        shipped = Path(__file__).resolve().parents[1] / lan.PACKAGE.bundled_archive
        shutil.copyfile(shipped, archive)
        with patch.object(lan.visual_packages, "fetch_archive", side_effect=AssertionError("unexpected download")):
            self.assertFalse(self.lan.status()["installed"])
            self.lan._prepare()
            self.assertTrue(self.lan.status()["installed"])
            server = self.lan.folder / "vimp-server.exe"
            stamp = server.stat().st_mtime_ns
            manifest = self.lan.folder / "client.sha256"
            manifest.unlink()
            self.assertFalse(self.lan.status()["installed"])
            self.lan._prepare()
            self.assertTrue(manifest.is_file())
            (self.lan.folder / "vimp.asi").write_bytes(b"interrupted")
            self.lan._prepare()
            self.assertEqual(server.stat().st_mtime_ns, stamp)
            self.assertTrue(self.lan.status()["installed"])
            archive.unlink()
            self.lan._prepare()  # A verified installation from an earlier build is also usable.

    def test_damaged_embedded_release_reports_error_without_downloading(self):
        archive = self.paths.bundle / lan.PACKAGE.bundled_archive
        archive.parent.mkdir(parents=True)
        archive.write_bytes(b"incomplete")
        with patch.object(lan.visual_packages, "fetch_archive", side_effect=AssertionError("unexpected download")):
            with self.assertRaisesRegex(ValueError, "内置组件"):
                self.lan._prepare()
        self.assertEqual(self.lan.status()["transfer"], {})
        self.assertFalse(self.lan.status()["installed"])
        self.assertIsNone(self.lan.process)

    def test_launch_forwards_controls_and_console_and_only_seeds_profile(self):
        paths = self.paths
        game = paths.bundle / "my game"
        update_json(paths.config_json, {"game_dir": str(game)})
        source = paths.shared_settings.parent
        source.mkdir(parents=True)
        (source / "settings.ini").write_bytes(b"picture")
        for name in ("Player~aaa", "SARC0000~bbb"):
            data = paths.saves / "0001/id" / name / "v1/0"
            data.parent.mkdir(parents=True)
            data.write_bytes(name.encode())
        plugin = lan.LanPlay(self.lan.folder, self.room["address"], self.room["name"], "玩家", "secret")
        game_log = paths.local / "logs/game-1.log"
        for engine in ("larp", "vodka"):
            with self.subTest(engine=engine):
                exe = paths.local / engine / "bin" / (engine + ".exe")
                plan = {"exe":str(exe), "args":["run",str(game / "game_scarlett_master.exe"),"--execute",
                        "--console","series-s","--stream-budget","4096","--","-skipToIIS"]}
                env = {"LARP_DATA_DIR":str(source.parent), "LARP_CONTROLS_INI":"club.ini", "LARP_NO_MODS":"1",
                       "LARP_CACHE_DIR":"cache", "VIMP_SERVER":"old"}
                command = plugin.command(paths, plan, env, game_log, (engine, "nvidia"))
                self.assertNotIn("secret", command)
                self.assertEqual(command[-7:], ["s","--no-skip-intro","--","--stream-budget","4096","--","-skipToIIS"])
                self.assertIn("--freeroam", command)
                self.assertIn("--wait", command)
                self.assertEqual(command[command.index("--game")+1], str(game / "game_scarlett_master.exe"))
                self.assertEqual(env["LARP_CONTROLS_INI"], "club.ini")
                self.assertEqual(env["LARP_CACHE_DIR"], "cache")
                self.assertEqual(env["LARP_NO_MODS"], "0")
                if engine == "larp":
                    self.assertIn("LARP_RESOLUTION=", command)
                    self.assertIn("LARP_UPSCALER=", command)
                self.assertNotIn("VIMP_SERVER", env)
                self.assertEqual(env["VIMP_PASSWORD"], "secret")
                seed = Path(command[command.index("--data")+1])
                self.assertEqual([f.read_bytes() for f in seed.rglob("0")], [b"Player~aaa"])
                self.assertEqual((exe.parent.parent / "vimp/玩家/data/7952987A/settings.ini").read_bytes(), b"picture")
        self.assertEqual((paths.saves / "0001/id/SARC0000~bbb/v1/0").read_bytes(), b"SARC0000~bbb")

    def test_wrapper_reserves_launch_slot_only_for_original_pid_and_creation_time(self):
        rt = Runtime(self.paths)
        update_json(rt.session_file, {"pid": 123, "status":"running", "kind":"game", "startedTicks":29,
                                     "multiplayer":{"address":self.room["address"]}})
        with patch("launcher.runtime._processes", return_value={123:"vimp.exe"}), \
                patch("launcher.runtime._started_ticks", side_effect=[29, 42]):
            self.assertEqual(rt._session({})["status"], "running")
            self.assertEqual(rt._session({})["status"], "ended")
