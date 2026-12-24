import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher.cachetools import CacheTools, _MARK, _copy_one
from launcher.paths import Paths, read_json

GROUP = "blobs-windows-v1-" + "a" * 64 + "-" + "b" * 16 + "-plain"
GROUP2 = "blobs-windows-v1-" + "1" * 64 + "-" + "2" * 16 + "-pix"


class CacheToolsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = Paths(root / "hub", root / "bundle", root / "local")
        self.mgr = CacheTools(self.paths)
        self.old = self.paths.hub / "cache"
        self.target = root / "elsewhere"
        self.pipeline = self.paths.cache_dir / "pipelines"
        self.write(self.pipeline / GROUP / "driver.blob", b"host native binary fixture")
        self.write(self.pipeline / "created-pipelines.bin", b"title index")
        self.write(self.paths.cache_dir / "shaders/shader.dxil", b"translated shader")
        self.write(self.old / "darner/untouched", b"also used by Hub")
        self.write(self.paths.hub_json, b'{"cache_dir":"","other":42}')
        self.write(self.paths.shared_settings, b"[picture]\r\nframe_rate = 120\r\n")

    def tearDown(self):
        if self.mgr._thread:
            self.mgr._thread.join(timeout=3)
            self.assertFalse(self.mgr._thread.is_alive())

    @staticmethod
    def write(p, data):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def wait(self, expected):
        self.mgr._thread.join(timeout=6)
        self.assertFalse(self.mgr._thread.is_alive())
        status=self.mgr.status()["migration"]
        self.assertEqual(status["state"],expected,status)
        return status

    def test_queries_never_modify_originals_and_isolation_is_limited_to_driver_groups(self):
        bogus = self.write(self.pipeline / "blobs-windows-v1-other/not-driver", b"not owned")
        self.write(self.pipeline / GROUP2 / "pix.dat", b"PIX")
        info = self.mgr.status()
        self.assertEqual(info["driverGroups"],2)
        self.assertFalse(self.mgr.state_dir.exists())
        view = self.mgr.clean_driver()
        self.assertEqual(view["driverGroups"],0)
        self.assertEqual(view["backups"][0]["groups"],2)
        self.assertFalse((self.pipeline / GROUP).exists())
        self.assertEqual(bogus.read_bytes(),b"not owned")
        self.assertEqual((self.pipeline/"created-pipelines.bin").read_bytes(),b"title index")
        self.assertEqual((self.paths.cache_dir/"shaders/shader.dxil").read_bytes(),b"translated shader")
        self.assertEqual((self.old/"darner/untouched").read_bytes(),b"also used by Hub")
        back=self.mgr.restore_driver(view["backups"][0]["id"])
        self.assertEqual(back["driverGroups"],2)
        self.assertEqual(back["backups"],[])
        self.assertEqual((self.pipeline/GROUP/"driver.blob").read_bytes(),b"host native binary fixture")

    def test_clear_compiled_targets_active_shards_and_custom_pipeline_only(self):
        custom = self.target / "自定义管线"
        self.paths.shared_settings.write_text("pipeline_cache_dir = " + str(custom), encoding="utf8")
        root = self.paths.cache_dir
        remove = [
            self.write(root / "shaders/7c" / ("f" * 62), b"a"),
            self.write(custom / "created-pipelines.bin", b"bc"),
            self.write(custom / GROUP / "0b" / ("c" * 30), b"def"),
            self.write(custom / GROUP / "warm-manifest-v1.bin", b"gh"),
        ]
        keep = [
            self.write(root / "shaders/7c/readme.txt", b"mine"),
            self.write(root / "images/game.dll", b"image"),
            self.write(root / ".gta6club-shader-backups/id/7c" / ("f" * 62), b"backup"),
            self.write(self.old / "darner/pipelines/known-shaders.bin", b"other"),
            self.write(self.paths.saves / "slot", b"save"),
            self.write(custom / "myfile.bin", b"custom"),
            self.pipeline / "created-pipelines.bin",
        ]
        snapshot = {p: p.read_bytes() for p in keep}
        plan = self.mgr.clear_compiled()
        self.assertEqual((plan["files"], plan["bytes"], plan["pipeline"]), (4, 8, str(custom)))
        self.assertTrue(all(p.is_file() for p in remove))
        remove[0].write_bytes(b"updated")
        with self.assertRaisesRegex(ValueError, "重新确认"):
            self.mgr.clear_compiled(plan["proof"])
        self.assertTrue(all(p.is_file() for p in remove))
        result = self.mgr.clear_compiled(self.mgr.clear_compiled()["proof"])
        self.assertEqual(result, dict(removed=4, released=14, skipped=0))
        self.assertFalse(any(p.exists() for p in remove))
        self.assertFalse((custom / GROUP).exists())
        self.assertEqual({p: p.read_bytes() for p in keep}, snapshot)
        self.assertEqual(self.mgr.clear_compiled()["files"], 0)

    def test_clear_rechecks_running_game_engine_and_migration(self):
        from launcher.cachetools import _job_lock
        plan = self.mgr.clear_compiled()
        with patch("launcher.runtime.game_running", return_value=True), self.assertRaisesRegex(ValueError, "运行"):
            self.mgr.clear_compiled(plan["proof"])
        with _job_lock(self.mgr.task_lock, True), self.assertRaises(BlockingIOError):
            self.mgr.clear_compiled(plan["proof"])
        self.write(self.paths.engine_config, b'{"selected":"larp","primary":"vodka"}')
        with patch.object(Paths, "offers_vodka", True), self.assertRaisesRegex(ValueError, "重新确认"):
            self.mgr.clear_compiled(plan["proof"])
        self.assertTrue((self.pipeline / "created-pipelines.bin").is_file())

    def test_newly_generated_driver_cache_is_not_overwritten(self):
        entry=self.mgr.clean_driver()["backups"][0]
        self.write(self.pipeline/GROUP/"new",b"fresh")
        with self.assertRaisesRegex(ValueError,"新"):
            self.mgr.restore_driver(entry["id"])
        self.assertEqual((self.pipeline/GROUP/"new").read_bytes(),b"fresh")
        self.assertRaises(ValueError,self.mgr.restore_driver,"../foreign")
        self.assertEqual(len(self.mgr.status()["backups"]),1)

    def test_partial_quarantine_rolls_back_every_group(self):
        self.write(self.pipeline/GROUP2/"pix",b"extra")
        old_rename=Path.rename
        ordered=sorted([GROUP,GROUP2])
        def rename(p,d):
            if p == self.pipeline/ordered[-1]:
                raise PermissionError("locked fixture")
            return old_rename(p,d)
        with patch.object(Path,"rename",rename):
            self.assertRaises(PermissionError,self.mgr.clean_driver)
        self.assertEqual(self.mgr.status()["driverGroups"],2)
        self.assertFalse(self.mgr.status()["backups"])

    def test_can_choose_before_first_compile_and_release_back_to_default(self):
        shutil.rmtree(self.old)
        self.target.mkdir()
        self.write(self.target/"other.txt", b"keep")
        proposal = self.mgr.preview(self.target)
        dest = self.target/"GTA6Club-Cache"
        self.assertEqual(proposal["path"], str(dest))
        self.assertFalse(proposal["canRelease"])
        self.mgr.migrate(dest)
        self.wait("completed")
        for engine in ("larp", "vodka", "darner"):
            self.assertEqual(self.paths.cache_for_engine(engine), dest/engine)
        self.assertEqual(self.paths.cache_for_engine("larp", "amd"), dest/"larp-amd")
        self.write(dest/"larp/pipelines/created-pipelines.bin", b"cache")
        self.mgr.migrate(self.old, release=True)
        job = self.wait("completed")
        self.assertEqual(job["releasedBytes"], 5)
        self.assertEqual(list(dest.iterdir()), [])
        self.assertEqual((self.pipeline/"created-pipelines.bin").read_bytes(), b"cache")
        self.assertEqual((self.target/"other.txt").read_bytes(), b"keep")

    def test_release_keeps_backups_other_files_and_configured_pipeline(self):
        custom = self.pipeline
        self.paths.shared_settings.write_text(f"pipeline_cache_dir = {custom}", encoding="utf8")
        other = self.write(self.old/"readme.txt", b"unrelated")
        self.mgr.migrate(self.target, release=True)
        job = self.wait("completed")
        self.assertEqual(job["releasedBytes"], len(b"translated shader"))
        self.assertEqual(other.read_bytes(), b"unrelated")
        self.assertEqual((custom/"created-pipelines.bin").read_bytes(), b"title index")
        self.assertTrue((self.target/"larp/shaders/shader.dxil").is_file())
        self.assertRaises(ValueError, self.mgr.migrate, self.old, expected=str(self.old))

    def test_release_is_never_started_before_config_commit(self):
        with patch("launcher.cachetools.update_json", side_effect=OSError("busy")):
            self.mgr.migrate(self.target, release=True)
            self.wait("failed")
        self.assertTrue((self.pipeline/"created-pipelines.bin").exists())
        self.assertEqual(self.paths.cache_base, self.old)

    def test_migrate_preserves_both_hub_kernels_and_original_and_verifies_every_byte(self):
        oldsettings=self.paths.shared_settings.read_bytes()
        self.mgr.migrate(str(self.target))
        j=self.wait("completed")
        self.assertEqual(j["verifiedBytes"],j["totalBytes"])
        self.assertEqual(j["copiedBytes"],j["totalBytes"])
        cfg=read_json(self.paths.hub_json,{})
        self.assertEqual(cfg,{"cache_dir":str(self.target),"other":42})
        self.assertEqual(self.paths.cache_dir,self.target/"larp")
        self.assertEqual((self.target/"darner/untouched").read_bytes(),(self.old/"darner/untouched").read_bytes())
        self.assertEqual((self.target/"larp/pipelines/created-pipelines.bin").read_bytes(),b"title index")
        self.assertTrue((self.pipeline/GROUP/"driver.blob").is_file())
        self.assertEqual(self.paths.shared_settings.read_bytes(),oldsettings)
        # Existing equal destinations are verified before changing back; no deletion required.
        self.mgr.migrate(str(self.old));self.wait("completed")
        self.assertEqual(self.paths.cache_dir,self.old/"larp")

    def test_modified_existing_destination_and_changed_source_never_switch(self):
        shutil.copytree(self.old,self.target)
        destfile=self.target/"larp/shaders/shader.dxil"
        destfile.write_bytes(b"X"*len(b"translated shader"))
        self.mgr.migrate(str(self.target))
        self.wait("failed")
        self.assertEqual(read_json(self.paths.hub_json,{})["cache_dir"],"")
        self.assertEqual(destfile.read_bytes(),b"X"*len(b"translated shader"))
        def write_during_copy(a,b,progress):
            result=_copy_one(a,b,progress)
            self.write(self.old/"new-file",b"new")
            return result
        second=self.target.with_name("second")
        with patch("launcher.cachetools._copy_one",side_effect=write_during_copy):
            self.mgr.migrate(str(second));self.wait("failed")
        self.assertFalse(second.exists())
        self.assertEqual(list(second.parent.glob(".gta6club-cache-*")),[])
        self.assertTrue((self.old/"new-file").exists())

    def test_cancellation_holds_shared_game_start_guard(self):
        entered,release=threading.Event(),threading.Event()
        def delayed(a,b,progress):
            entered.set();release.wait(timeout=4)
            return _copy_one(a,b,progress)
        from launcher.library import Library
        with patch("launcher.cachetools._copy_one",side_effect=delayed):
            self.mgr.migrate(str(self.target))
            self.assertTrue(entered.wait(timeout=3))
            try:
                with self.assertRaises(ValueError):
                    with Library(self.paths).launch_guard():
                        pass
                self.assertRaises(ValueError,self.mgr.migrate,str(self.target.with_name("third")))
                self.mgr.cancel()
            finally:release.set()
            self.wait("cancelled")
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.target.parent.glob(".gta6club-cache-*")))
        self.assertEqual(self.paths.cache_dir,self.old/"larp")

    def test_interrupted_job_cleans_only_marked_staging_and_retries(self):
        ident="1"*32
        self.mgr.state_dir.mkdir(parents=True)
        job={"id":ident,"source":str(self.old),"target":str(self.target),"state":"copying"}
        self.mgr.record.write_text(json.dumps(job),encoding="utf8")
        stage=self.target.parent/(".gta6club-cache-"+ident)
        self.write(stage/"owner",_MARK); self.write(stage/"payload/partial",b"half")
        unrelated=self.write(self.target.parent/".gta6club-cache-foreign/user-file",b"keep")
        self.assertEqual(self.mgr.status()["migration"]["state"],"interrupted")
        self.assertFalse(stage.exists())
        self.assertTrue(unrelated.exists())
        self.assertEqual(self.paths.cache_dir,self.old/"larp")
        self.mgr.migrate(str(self.target));self.wait("completed")

    def test_active_game_protected_overlap_special_and_custom_pipeline_preserved(self):
        self.assertRaises(ValueError,self.mgr.migrate,str(self.old/"inside"))
        self.assertRaises(ValueError,self.mgr.migrate,str(self.old.parent))
        self.assertRaises(ValueError,self.mgr.migrate,str(self.paths.data_dir/"new"))
        with patch("launcher.cachetools.game_running",return_value=True):
            self.assertRaisesRegex(ValueError,"游戏",self.mgr.migrate,str(self.target))
        with patch("launcher.runtime.game_running",return_value=True):
            self.assertRaisesRegex(ValueError,"已",self.mgr.clean_driver)
        custom=self.old.parent.parent/"custom-pipelines"
        self.write(custom/GROUP/"own",b"own")
        ini=f"[untested]\npipeline_cache_dir = {custom}\n".encode()
        self.paths.shared_settings.write_bytes(ini)
        status=self.mgr.status()
        self.assertTrue(status["customPipeline"]);self.assertEqual(status["pipeline"],str(custom))
        self.assertRaises(ValueError,self.mgr.migrate,str(custom/"nested"))
        out=self.mgr.clean_driver()
        self.assertTrue((self.pipeline/GROUP/"driver.blob").is_file())
        self.assertFalse((custom/GROUP).exists())
        self.mgr.migrate(str(self.target));self.wait("completed")
        self.assertEqual(self.mgr.status()["pipeline"],str(custom))
        self.mgr.restore_driver(out["backups"][0]["id"])
        self.assertEqual((custom/GROUP/"own").read_bytes(),b"own")
        self.assertEqual(self.paths.shared_settings.read_bytes(),ini)

    def test_directory_link_is_not_followed(self):
        private=self.old.parent.parent/"outside"
        file=self.write(private/"personal",b"sensitive")
        target=self.old/"larp/through"
        try:
            target.symlink_to(private,target_is_directory=True)
        except OSError:
            if __import__("os").name!="nt":self.skipTest("Directory links not available")
            r=subprocess.run(["cmd","/d","/c","mklink","/J",str(target),str(private)],capture_output=True)
            if r.returncode:self.skipTest("Directory junction creation unavailable")
        try:
            self.mgr.migrate(str(self.target));self.wait("failed")
            self.assertFalse(self.target.exists())
            self.assertEqual(file.read_bytes(),b"sensitive")
        finally:
            if target.is_symlink():target.unlink()
            else:target.rmdir()

    def test_purge_requires_precise_inventory_and_only_releases_this_group(self):
        first = self.mgr.clean_driver()["backups"][0]
        isolated = self.mgr.preview_purge(first["id"])
        quarantined = Path(isolated["path"])
        self.assertEqual(isolated["files"],1)
        self.assertEqual(isolated["bytes"],len(b"host native binary fixture"))
        with self.assertRaises(ValueError):
            self.mgr.purge_driver(first["id"], "wrong proof")
        self.write(quarantined/"new-file",b"unexpected")
        with self.assertRaisesRegex(ValueError,"新文件"):
            self.mgr.purge_driver(first["id"],isolated["proof"])
        self.assertTrue((quarantined/GROUP/"driver.blob").is_file())
        (quarantined/"new-file").unlink()
        self.write(self.pipeline/GROUP/"new",b"newly built")
        self.assertEqual(self.mgr.purge_driver(first["id"],isolated["proof"])["backups"],[])
        self.assertFalse(quarantined.exists())
        self.assertEqual((self.pipeline/GROUP/"new").read_bytes(),b"newly built")
        self.assertTrue((self.pipeline/"created-pipelines.bin").is_file())

    def test_partial_purge_is_resumable_and_replaced_file_refuses_proof(self):
        self.write(self.pipeline/GROUP/"second",b"a different blob")
        row = self.mgr.clean_driver()["backups"][0]
        detail = self.mgr.preview_purge(row["id"])
        original = Path.unlink
        hits = []
        def fail_after_one(p,*a,**kw):
            if p.parent.name==GROUP:
                hits.append(p)
                if len(hits)==2:
                    raise PermissionError("test lock")
            return original(p,*a,**kw)
        with patch.object(Path,"unlink",fail_after_one):
            self.assertRaises(PermissionError,self.mgr.purge_driver,row["id"],detail["proof"])
        self.assertEqual(self.mgr.status()["backups"][0]["state"],"purging")
        retry=self.mgr.preview_purge(row["id"])
        self.assertEqual(retry["files"],1)
        self.assertNotEqual(retry["proof"],detail["proof"])
        self.assertRaises(ValueError,self.mgr.purge_driver,row["id"],detail["proof"])
        self.mgr.purge_driver(row["id"],retry["proof"])
        self.assertFalse(Path(detail["path"]).exists())

    def test_shader_rebuild_moves_only_known_hash_shards_and_restores_original(self):
        shaders=self.paths.cache_dir/"shaders"
        original=self.write(shaders/"ab"/("0"*62),b"translation")
        mixed=self.write(shaders/"cd"/"personal-note",b"user")
        known=self.write(shaders/"cd"/("1"*62),b"kept in mixed shard")
        self.write(shaders/"temp"/"payload",b"unrelated")
        ini=self.paths.shared_settings.read_bytes()
        view=self.mgr.clean_shaders()
        reserve=view["backups"][0]
        self.assertEqual(reserve["kind"],"shaders")
        self.assertEqual(reserve["groups"],1)
        self.assertFalse(original.exists())
        for path in [mixed,known,shaders/"temp/payload",self.pipeline/"created-pipelines.bin",self.pipeline/GROUP/"driver.blob"]:
            self.assertTrue(path.is_file())
        self.assertEqual(self.paths.shared_settings.read_bytes(),ini)
        self.mgr.restore_driver(reserve["id"])
        self.assertEqual(original.read_bytes(),b"translation")
        row=self.mgr.clean_shaders()["backups"][0]
        purge=self.mgr.preview_purge(row["id"])
        self.assertEqual(purge["kind"],"shaders")
        self.mgr.purge_driver(row["id"],purge["proof"])
        self.assertTrue(mixed.is_file())

