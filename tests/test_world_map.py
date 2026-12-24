import ctypes
import json
import mmap
import os
from pathlib import Path
import struct
import tempfile
import threading
import unittest
from unittest.mock import patch

from launcher import world_map
from launcher.paths import Paths, atomic_bytes, update_json


class WorldMapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = Paths.for_user(base / "app", base / "profile")
        self.atlas = world_map.WorldMap(self.paths)
        self.rows = [dict(id="a", x=32, y=-32, category="meteorite", name="陨石"),
                     dict(id="b", x=64, y=-32, category="meteorite", name="陨石")]
        self.progress = base / "GTAVIMap" / "progress.json"
        self.data = self.progress.parent / "cache/data/open_gta6/data/locations.json"
        self.locations = [dict(id="meteorite-001", kind="meteorite", x=513, y=513)]

    def test_cached_catalog_survives_failed_refresh_and_reopen(self):
        with patch.object(world_map, "_download", return_value=self.rows):
            self.atlas.catalog()
        self.atlas.status(mark="a", value=True)
        with patch.object(world_map, "_download", side_effect=ValueError("offline")):
            with self.assertRaises(ValueError):
                self.atlas.catalog(refresh=True)
            reopened = world_map.WorldMap(self.paths).catalog()
        self.assertEqual(reopened["places"], self.rows)
        self.assertEqual(reopened["state"]["done"], ["a"])

    def test_first_complete_valid_source_does_not_wait_for_slow_peer(self):
        release = threading.Event()
        slow_started = threading.Event()
        def asset(site, name, _variable):
            if site == world_map._SITES[0]:
                slow_started.set()
                release.wait(4)
                raise OSError("offline")
            self.assertTrue(slow_started.wait(2))
            if name == "schema":
                return dict(counties=[dict(id=1,name="郡")], categories=[dict(id="safe",name="保险箱",group="all")])
            return [dict(id="test",c="safe",co=1,x=1,y=2,n="位置")]
        try:
            with patch.object(world_map, "_asset", side_effect=asset):
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=1) as pool:
                    try:
                        places = pool.submit(world_map._download).result(timeout=2)
                    finally:
                        release.set()
            self.assertEqual([p["name"] for p in places], ["位置"])
        finally:
            release.set()

    def test_never_mix_schema_and_markers_across_broken_sources(self):
        def asset(site, name, _variable):
            if site == world_map._SITES[0] and name == "schema":
                return dict(counties=[dict(id=1,name="城")], categories=[dict(id="safe",name="保险箱",group="all")])
            if site == world_map._SITES[1] and name == "markers":
                return [dict(id="test",c="safe",co=1,x=1,y=2,n="位置")]
            raise OSError("unavailable")
        with patch.object(world_map,"_asset",side_effect=asset), self.assertRaisesRegex(ValueError,"地图源"):
            world_map._download()

    def test_sync_only_unambiguous_matches_and_keep_local_overrides(self):
        self.atlas._rows = self.rows
        atomic_bytes(self.data, json.dumps(self.locations).encode())
        update_json(self.progress, {"collected": ["meteorite-001", "other"]})
        result = self.atlas.status(link=str(self.progress))
        self.assertEqual(result["done"], ["a"])
        self.atlas.status(mark="b", value=True)
        update_json(self.progress, {"collected": []})
        self.assertEqual(self.atlas.status()["done"], ["b"])
        before = self.progress.read_bytes()
        self.progress.unlink()
        self.assertTrue(self.atlas.status()["warning"])
        atomic_bytes(self.progress, before)
        self.assertEqual(self.atlas.status(link="")["done"], ["b"])
        self.assertEqual(self.progress.read_bytes(), before)
        self.assertFalse(world_map._matches(self.rows + [dict(self.rows[0], id="other")], self.locations))
        self.assertFalse(world_map._matches(self.rows, self.locations * 2))

    def test_phone_only_accepts_a_marker_identifier(self):
        code = world_map.phone("gb_standout-vehicle-090")
        self.assertEqual(code["url"], "https://gta6map.top/?focus=gb_standout-vehicle-090")
        self.assertGreater(len(code["rows"]), 20)
        with self.assertRaises(ValueError):
            world_map.phone("id&me=12,23")

    @unittest.skipUnless(os.name == "nt", "Windows map feed")
    def test_session_heartbeat_rejects_stale_or_partial_position(self):
        pid = os.getpid()
        session = self.paths.local / "runtime-session.json"
        update_json(session, dict(pid=pid, mapFeed=True, status="running", kind="game"))
        with mmap.mmap(-1, 20, tagname=fr"Local\GTA6Club.Map.v1.{pid}") as channel:
            now = ctypes.windll.kernel32.GetTickCount() & 0xffffffff
            struct.pack_into("<IIffI", channel, 0, 0, 2, -1.5, 7.25, now)
            self.assertEqual(world_map.position(self.paths), [-1.5, 7.25])
            self.assertNotEqual(channel[:4], bytes(4))
            struct.pack_into("<I", channel, 4, 3)
            self.assertIsNone(world_map.position(self.paths))
            struct.pack_into("<IIffI", channel, 0, 0, 4, -1.5, 7.25, (now-3000) & 0xffffffff)
            self.assertIsNone(world_map.position(self.paths))
            update_json(session, {"multiplayer": {"name": "test"}})
            channel[:4] = bytes(4)
            self.assertIsNone(world_map.position(self.paths))
            self.assertEqual(channel[:4], bytes(4))
