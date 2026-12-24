import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from launcher.library import Library
from launcher.migration import transfer_previous
from launcher.mods import Mods
from launcher.paths import Paths
from launcher.runtime import Runtime
from launcher.settings import Settings


def write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(data)
    return path


def data_json(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def inventory(path):
    return {p.relative_to(path).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in path.rglob("*") if p.is_file()}


class IndependentProfileTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.previous=self.base/"old library"
        self.local_app=self.base/"localapp"
        self.bundle=self.base/"installed app"
        self.paths=Paths.for_user(self.bundle,self.local_app)
        self.game=self.base/"Games"/"Title";self.game.mkdir(parents=True)
        self.data=self.base/"custom game data"
        self.cache=self.base/"old disk"/"cache"
        self.custom=self.base/"custom pipelines"
        self.core=self.previous/"kernels/larp"
        self.cfg=write(self.previous/"hub-config.json",data_json(
            {"game_dir":str(self.game),"cheat_menu_enabled":True,"data_dir":str(self.data),"cache_dir":str(self.cache),
             "account":{"access_token":"DO-NOT-IMPORT"},"client_key":"PRIVATE-KEY","update_manifest_url":"https://example.invalid"}))
        self.controls=write(self.core/"controls.ini", b"MoveUp = W\r\nDriverDuckMode = toggle\r\n[scene.car]\r\nDriverHeadlights = G:tap\r\n")
        self.profile=write(self.previous/"bindings-profiles.json",data_json({"version":1,"active_profile_id":"official","auth":"DO-NOT-IMPORT",
            "profiles":[{"id":"official","source":"official","name":"官方预设","readonly":True,"token":"DO-NOT-IMPORT",
                         "bindings":{"entries":[{"action":"MoveUp","label":"向前","keys":"W"}],"scene_rules":[],"sensitivity":0.135}}]}))
        self.picture=write(self.core/"larp-hub-settings.json",data_json({"console":"series-x","resolution":"3840x2160","frame_rate":"120",
            "frame_generation":"4x","frame_generator":"dlss","reflex":"boost","upscaler":"dlss","unrelated_secret":"DO-NOT-IMPORT"}))
        self.save=write(self.data/"7952987A/saves/User/Profile/v1/0",b"old progress")
        self.shared=write(self.data/"7952987A/settings.ini",
                          ("[picture]\r\nframe_generation=4x\r\n[system]\r\npipeline_cache_dir="+str(self.custom)+"\r\n").encode("utf8"))
        self.ini=write(self.core/"mods/ghst-trainer.ini",b"[trainer]\nmenu_side=right\n")
        self.shader=write(self.cache/"larp/shaders/aa/blob",b"cached shader")
        self.pipeline=write(self.custom/"created-pipelines.bin",b"cached pipeline")
        write(self.bundle/"runtime/Larp/controls.default.ini",self.controls.read_bytes())
        self.guard=patch("launcher.runtime.game_running", return_value=False);self.guard.start();self.addCleanup(self.guard.stop)

    def test_clean_install_can_read_builtin_defaults_without_scanning_or_writing_another_profile(self):
        previous=self.local_app/"GTA6Hub"
        self.local_app.mkdir(exist_ok=True)
        self.previous.rename(previous)
        snapshots=inventory(previous)
        self.assertEqual(self.paths.storage,self.local_app/"GTA6Club/library")
        self.assertIsNone(self.paths.game_dir)
        self.assertFalse(Mods(self.paths).trainer_enabled())
        self.assertIsInstance(Settings(self.paths).graphics()["values"],dict)
        self.assertEqual(Library(self.paths).saves()["count"],0)
        self.assertFalse(self.paths.storage.exists())
        self.assertEqual(snapshots,inventory(previous))
        self.assertFalse(Mods(self.paths).should_load())

    def test_explicit_staged_copy_uses_neutral_names_private_storage_and_preserves_existing_club_backups(self):
        prior=inventory(self.previous),inventory(self.data)
        backup=write(self.paths.backups/'existing.zip',b"old backup")
        result=transfer_previous(self.paths,self.previous)
        self.assertEqual(result["saveFiles"],1);self.assertNotIn("cacheFiles", result)
        self.assertFalse(self.paths.storage.exists())
        self.assertTrue(transfer_previous(self.paths,self.previous,apply=True)["imported"])
        self.assertEqual(self.paths.game_dir,self.game)
        self.assertEqual(json.loads(self.paths.config_json.read_bytes()),{"game_dir":str(self.game),"cheat_menu_enabled":True})
        self.assertEqual(self.paths.settings_json.name,"graphics.json")
        self.assertEqual(Settings(self.paths).graphics()["values"]["resolution"],"3840x2160")
        self.assertEqual(self.paths.controls.read_bytes(),self.controls.read_bytes())
        self.assertEqual(self.paths.mods_dir.joinpath("ghst-trainer.ini").read_bytes(),self.ini.read_bytes())
        self.assertEqual(self.paths.profiles.name,"profiles.json")
        self.assertEqual(json.loads(self.paths.profiles.read_bytes())["profiles"][0]["name"],"默认键鼠")
        self.assertEqual(self.paths.saves.joinpath("User/Profile/v1/0").read_bytes(),self.save.read_bytes())
        self.assertNotIn(str(self.custom).encode(),self.paths.shared_settings.read_bytes())
        self.assertFalse(self.paths.cache_dir.exists())
        self.assertTrue(Mods(self.paths).trainer_enabled())
        self.assertEqual(backup.read_bytes(),b"old backup")
        for p in (self.paths.config_json,self.paths.settings_json,self.paths.profiles):
            self.assertNotIn(b"DO-NOT-IMPORT",p.read_bytes())
        Settings(self.paths).save_graphics({"frame_rate":"60"})
        self.assertEqual(prior,(inventory(self.previous),inventory(self.data)))
        with self.assertRaisesRegex(ValueError,"已有资料"):transfer_previous(self.paths,self.previous,apply=True)

    def test_retired_cache_import_options_are_unavailable(self):
        for option in ("include_cache","cache_only"):
            with self.assertRaises(TypeError):
                transfer_previous(self.paths,self.previous,apply=True,**{option:True})
        self.assertFalse(self.paths.storage.exists())
        self.assertEqual(self.shader.read_bytes(),b"cached shader")

    def test_invalid_existing_file_or_failed_copy_does_not_publish_partial_library(self):
        self.picture.write_bytes(b"bad json")
        with self.assertRaisesRegex(ValueError,"原配置"):transfer_previous(self.paths,self.previous,apply=True)
        self.assertFalse(self.paths.storage.exists())
        self.picture.write_bytes(b'{"frame_rate":"60"}')
        with patch("launcher.migration.shutil.copy2",side_effect=OSError("fixture write failure")):
            with self.assertRaises(OSError):transfer_previous(self.paths,self.previous,apply=True)
        self.assertFalse(self.paths.storage.exists())
        self.assertEqual(self.save.read_bytes(),b"old progress")
        self.assertFalse(list(self.paths.local.glob(".club-import-*")))

    def test_changes_during_import_and_source_overlap_are_rejected(self):
        import shutil
        cp=shutil.copy2
        def change(source,dest):
            v=cp(source,dest)
            if Path(source)==self.save:
                self.save.write_bytes(b"later changed save")
            return v
        with patch("launcher.migration.shutil.copy2",side_effect=change):
            with self.assertRaisesRegex(ValueError,"校验|变化"):transfer_previous(self.paths,self.previous,apply=True)
        self.assertFalse(self.paths.storage.exists())
        cfg=json.loads(self.cfg.read_bytes())
        cfg["data_dir"]=str(self.paths.storage);self.cfg.write_bytes(data_json(cfg))
        with self.assertRaisesRegex(ValueError,"重叠|独立"):transfer_previous(self.paths,self.previous,apply=True)

    def test_active_game_prevents_import(self):
        with patch("launcher.runtime.game_running",return_value=True):
            with self.assertRaisesRegex(ValueError,"游戏"):transfer_previous(self.paths,self.previous,apply=True)
        self.assertFalse(self.paths.storage.exists())

    def test_old_cache_paths_are_ignored_in_explicit_player_migration(self):
        cfg = json.loads(self.cfg.read_bytes())
        cfg["cache_dir"] = "../unrelated"
        self.cfg.write_bytes(data_json(cfg))
        r = transfer_previous(self.paths,self.previous,apply=True)
        self.assertFalse(any("cache" in key.lower() for key in r))
        self.assertFalse(self.paths.cache_dir.exists())
        self.assertEqual((self.paths.saves/"User/Profile/v1/0").read_bytes(),b"old progress")
        self.assertEqual(self.pipeline.read_bytes(),b"cached pipeline")
