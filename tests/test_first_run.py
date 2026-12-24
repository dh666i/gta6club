import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from contextlib import ExitStack

from launcher.first_run import FirstRun
from launcher.library import Library
from launcher.paths import Paths
from launcher.previous_install import discover


def put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def slot(root, index=0, body=b"progress", version=1):
    name = "SARC%04d" % index
    target = root / ("0000000000000001/default/" + name + "~0000000000000001/v" + str(version))
    put(target / "manifest", b"".join(len(x).to_bytes(4, "little") + x
                                      for x in (name.encode(), b"Save", b"Progress")))
    return put(target / "0", body).relative_to(root)


class FirstRunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.local = self.base / "local"
        self.paths = Paths.for_user(self.base / "program", self.local)
        self.hub = self.local / "GTA6Hub"
        self.old = self.hub / "shared/data/7952987A/saves"
        self.record = self.paths.local / "first-run-v1.json"
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("launcher.runtime.game_running", return_value=False))
        stack.enter_context(patch("launcher.first_run.game_running", return_value=False))
        stack.enter_context(patch.dict(os.environ, {k:"" for k in os.environ
                              if k.startswith(("LARP_", "VICTORY_", "DARNER_"))}))

    def finish(self, job):
        if job._thread:
            job._thread.join(6)
            self.assertFalse(job._thread.is_alive())
        return job.status()

    def run_once(self):
        job = FirstRun(self.paths)
        job.start()
        return self.finish(job)

    def test_hub_progress_only_no_full_discovery_or_cache_io(self):
        put(self.hub / "hub-config.json", b'{"game_dir":"old-game","cache_dir":"slow-cache","active_kernel":"larp"}')
        put(self.hub / "kernels/larp/controls.ini", b"MoveUp = K")
        put(self.hub / "kernels/larp/larp-hub-settings.json", b'{"console":"series-x"}')
        put(self.hub / "old-game/Saves/previous.zip", b"historical")
        put(self.hub / "slow-cache/larp/pipelines/created-pipelines.bin", b"shader")
        put(self.old.parent / "settings.ini", b"pipeline_cache_dir=slow-cache")
        rel = slot(self.old)
        put(self.old / rel.parent / "drop.dll", b"unrelated")
        put(self.paths.settings_json, b'{"console":"series-s"}')
        put(self.paths.controls, b"")
        with ExitStack() as stack:
            for name in ("_kernel", "_backups", "_game", "_cache", "_present", "_components", "_pipeline_setting",
                         "_tree", "_binary_hash", "_has_shaders"):
                stack.enter_context(patch("launcher.previous_install."+name, side_effect=AssertionError(name)))
            for name in ("launcher.previous_cache.plan_cache", "launcher.migration.merge_player_settings",
                         "launcher.migration.import_previous_backups", "launcher.cache_catalog.import_catalog"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            state = self.run_once()
        self.assertEqual(state["state"], "completed", state)
        self.assertEqual(state["importedFiles"], 2)
        self.assertEqual((self.paths.saves/rel).read_bytes(), b"progress")
        self.assertEqual((self.old/rel).read_bytes(), b"progress")
        self.assertFalse((self.paths.saves/rel.parent/"drop.dll").exists())
        self.assertEqual(self.paths.settings_json.read_bytes(), b'{"console":"series-s"}')
        self.assertEqual(self.paths.controls.read_bytes(), b"")
        for path in (self.paths.config_json, self.paths.shared_settings, self.paths.cache_base, self.paths.backups):
            self.assertFalse(path.exists(),path)
        self.assertNotIn("cache", self.record.read_text("utf8").lower())

    def test_empty_first_use_is_final_even_on_later_launch(self):
        self.assertEqual(self.run_once()["state"], "none")
        self.assertFalse(self.paths.storage.exists())
        with patch("launcher.first_run._discover", side_effect=AssertionError("repeated scan")):
            job = FirstRun(self.paths)
            job.assert_ready()
            self.assertIsNone(job._thread)
            self.assertTrue(job.start()["playerReady"])

    def test_established_club_profile_without_marker_never_reimports(self):
        slot(self.old, 1)
        old_slot = slot(self.paths.saves, 0, b"current")
        base = self.paths.local / "components" / "versions"
        with patch("launcher.first_run._discover", side_effect=AssertionError("existing profile")):
            for ident in ("larp", "larp-amd", "vodka"):
                token = "a" * 64
                put(base / "selection.json", json.dumps({"items": {ident: {"active": token}}}).encode())
                put(base / ident / token / "bin" / ("vodka.exe" if ident=="vodka" else "larp.exe"), b"example")
                job = FirstRun(self.paths)
                self.assertTrue(job.start()["playerReady"])
                self.assertIsNone(job._thread)
            self.assertFalse(self.record.exists())
            self.assertEqual((self.paths.saves/old_slot).read_bytes(), b"current")
            self.assertEqual(len(Library(self.paths).saves()["slots"]), 1)

    def test_source_priority_and_no_overwrite_with_interrupted_slots(self):
        other = self.local/"darner/data/7952987A/saves"
        current = slot(self.paths.saves,0,b"my progress",3)
        older = slot(self.old,0,b"old")
        same = slot(self.old,1,b"hub")
        slot(other,1,b"native")
        new = slot(other,2,b"native only")
        partial = slot(self.old,1,b"unfinished",2)
        (self.old/partial.parent/"manifest").unlink()
        extra = slot(self.local/"CNF-Larp-AMD/data/7952987A/saves",3,b"amd")
        self.assertEqual(self.run_once()["state"], "completed")
        for rel,expected in [(current,b"my progress"),(same,b"hub"),(new,b"native only"),(extra,b"amd")]:
            self.assertEqual((self.paths.saves/rel).read_bytes(),expected)
        for missing in (older,partial):
            self.assertFalse((self.paths.saves/missing).exists())
        self.assertEqual(len(Library(self.paths).saves()["slots"]),4)

    def test_data_paths_only_in_toml_hub_and_environment(self):
        put(self.hub/"hub-config.json", b'{"data_dir":"%LOCALAPPDATA%/profile","game_dir":"DO_NOT_TOUCH"}')
        put(self.local/"darner/darner.toml",
            b"[paths]\ngame_dir='DO_NOT_TOUCH'\ncache_dir='DO_NOT_TOUCH'\ndata_dir='progress'\n")
        locations=[self.local/name/"7952987A/saves" for name in ("profile","darner/progress","external")]
        for i,path in enumerate(locations):
            slot(path,i)
        from launcher.previous_install import _configured
        with patch("launcher.previous_install._configured", wraps=_configured) as called:
            items = discover(self.paths, environment={"LARP_DATA_DIR":str(self.local/"external")},saves_only=True)
            self.assertNotIn("DO_NOT_TOUCH", str(called.call_args_list))
        self.assertEqual([Path(row["path"]) for row in items["saves"]],locations)
        self.assertFalse(any(items[k] for k in ("settings","games","caches","backups","components","kernels")))

    def test_skip_invalid_source_alias(self):
        put(self.hub/"hub-config.json", json.dumps({"data_dir":str(self.paths.data_dir)}).encode())
        rel = slot(self.paths.saves)
        self.assertEqual(self.run_once()["state"], "none")
        self.assertEqual((self.paths.saves/rel).read_bytes(),b"progress")

    def test_legacy_cache_and_completed_markers_never_schedule_again(self):
        cache = put(self.paths.storage/"cache/larp/pipelines/still-here",b"current cache")
        rel = slot(self.paths.saves)
        states = [dict(state="cache",playerReady=True,playerImported=True,cacheRevision=2),
                  dict(state="cache"),dict(state="failed",cacheOnly=True),
                  dict(state="failed",playerReady=True,message="磁盘空间不足"),
                  dict(state="paused",playerImported=True),dict(state="completed",cacheRevision=1),
                  dict(state="completed",skippedByUser=True),dict(state="none")]
        with patch("launcher.first_run._discover",side_effect=AssertionError("rescanned")):
            for marker in states:
                with self.subTest(marker=marker):
                    put(self.record,json.dumps(dict(marker,cacheReview={"bytesCopied":22})).encode())
                    job=FirstRun(self.paths)
                    state=job.start()
                    self.assertIsNone(job._thread)
                    self.assertTrue(state["playerReady"])
                    self.assertEqual(state["skippedByUser"],marker.get("skippedByUser",False))
                    self.assertNotIn("cacheReview",state)
                    self.assertFalse(state["canRetry"])
                    job.assert_ready()
                    self.assertEqual(cache.read_bytes(),b"current cache")
                    self.assertEqual((self.paths.saves/rel).read_bytes(),b"progress")

    def test_unfinished_save_phase_and_invalid_state_are_recoverable(self):
        for i,old in enumerate((b'{"state":"importing"}',b'{"state":"checking"}',
                                b'{"state":"failed","playerReady":false}',b'{"state":"paused"}', b'{"damaged"', b'[]')):
            with self.subTest(old=old):
                put(self.record,old)
                rel=slot(self.old,i)
                self.assertEqual(self.run_once()["state"],"completed")
                self.assertEqual((self.paths.saves/rel).read_bytes(),b"progress")

    def test_game_active_pause_then_retry(self):
        rel=slot(self.old)
        job=FirstRun(self.paths)
        with patch("launcher.first_run.game_running",return_value=True):
            job.start()
            self.assertEqual(self.finish(job)["state"], "paused")
        self.assertFalse((self.paths.saves/rel).exists())
        job.retry()
        self.assertEqual(self.finish(job)["state"],"completed")
        self.assertEqual((self.paths.saves/rel).read_bytes(),b"progress")

    def test_failed_copy_can_skip_and_keeps_original(self):
        rel=slot(self.old)
        job=FirstRun(self.paths)
        with patch("launcher.migration.shutil.copy2",side_effect=OSError("disk full")):
            job.start()
            self.assertEqual(self.finish(job)["state"],"failed")
        self.assertTrue(job.skip()["playerReady"])
        job.assert_ready()
        self.assertTrue(FirstRun(self.paths).start()["skippedByUser"])
        self.assertFalse((self.paths.saves/rel).exists())
        self.assertEqual((self.old/rel).read_bytes(),b"progress")

    def test_other_window_waits_only_for_real_save_job(self):
        rel=slot(self.old)
        gate,release=threading.Event(), threading.Event()
        job,reader=FirstRun(self.paths),FirstRun(self.paths)
        def hold(paths):
            gate.set()
            release.wait(6)
            return [{"path":str(self.old)}]
        with patch("launcher.first_run._discover",side_effect=hold) as find:
            job.start()
            try:
                self.assertTrue(gate.wait(3))
                reader.start()
                self.assertFalse(self.finish(reader)["playerReady"])
                with self.assertRaises(ValueError):
                    reader.skip()
            finally:
                release.set()
            self.assertTrue(self.finish(job)["playerReady"])
            reader.assert_ready()
            find.assert_called_once()
        self.assertEqual((self.paths.saves/rel).read_bytes(),b"progress")

    def test_slow_copy_is_skippable_without_late_publication_or_launch_lock(self):
        gate,release=threading.Event(),threading.Event()
        rel=slot(self.old)
        job=FirstRun(self.paths)
        original=shutil.copy2
        def hold(*args):
            gate.set()
            release.wait(6)
            return original(*args)
        with patch("launcher.migration.shutil.copy2",side_effect=hold):
            job.start()
            try:
                self.assertTrue(gate.wait(3))
                start=time.monotonic()
                self.assertEqual(job.wait_for_saves(.05)["state"],"importing")
                self.assertLess(time.monotonic()-start,1)
                with Library(self.paths).launch_guard():
                    self.assertTrue(job.skip()["skippedByUser"])
                    job.assert_ready()
            finally:
                release.set()
            self.assertTrue(self.finish(job)["skippedByUser"])
        self.assertFalse((self.paths.saves/rel).exists())
        self.assertEqual((self.old/rel).read_bytes(),b"progress")
        self.assertFalse(self.paths.saves.exists())
        self.assertFalse(list(self.paths.saves.parent.glob(".club-save-import-*")))

    def test_game_started_while_copying_does_not_publish(self):
        rel = slot(self.old)
        with patch("launcher.runtime.game_running",return_value=True):
            self.assertEqual(self.run_once()["state"],"failed")
        self.assertFalse((self.paths.saves/rel).exists())
        self.assertEqual((self.old/rel).read_bytes(),b"progress")

    def test_source_changes_during_copy_rejects_entire_slot(self):
        rel=slot(self.old)
        original=shutil.copy2
        def changing(source,dest):
            original(source,dest)
            source.write_bytes(b"new version")
        with patch("launcher.migration.shutil.copy2",side_effect=changing):
            self.assertEqual(self.run_once()["state"],"failed")
        self.assertFalse((self.paths.saves/rel).exists())
        self.assertFalse((self.paths.saves/rel.parent/"manifest").exists())

    def test_too_many_files_never_publish(self):
        slot(self.old)
        with patch("launcher.previous_install._MAX_SAVE_ITEMS",1):
            self.assertEqual(self.run_once()["state"],"failed")
        self.assertFalse(self.paths.saves.exists())
