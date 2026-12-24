"""Isolated tests for daily use, local data portability, updates and co-op."""
import unittest
from unittest.mock import patch
from pathlib import Path
from types import SimpleNamespace
import tempfile, json,zipfile
from launcher import (continuity,delivery,library,insights,player_tools,player_center,activities,component_sources,play_plans)
from launcher.paths import Paths,update_json,read_json,atomic_bytes
from launcher.transfer import SaveTransfer
from launcher.world_map import WorldMap
from tools.make_content import sign
from tools.club_reports import analyze
from nacl.signing import SigningKey

class Center(unittest.TestCase):
    def setUp(self):
        area=tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root=Path(area.name)
        self.paths=p=Paths.for_user(self.root/"program",self.root/"Old")
        self.slot=p.saves/"SARC0000~test/v7/0"
        atomic_bytes(self.slot,b"slot1")
        self.app=SimpleNamespace(paths=p,player_root=p,library=library.Library(p),transfer=SaveTransfer(p),world_map=WorldMap(p))
        idle=patch("launcher.library._require_idle")
        idle.start()
        self.addCleanup(idle.stop)

    def test_migration_reopens_and_preserves(self):
        dest=self.root/"storage"
        dest.mkdir()
        atomic_bytes(self.paths.cache_base/"larp/test.bin",b"cache")
        atomic_bytes(self.paths.local/"mod-library/test",b"mod")
        app=self.app
        app.library.create_backup("之前")
        continuity.relocate(app,dest)
        new=player_tools.for_player(self.paths)
        self.assertEqual((new.saves/"SARC0000~test/v7/0").read_bytes(),b"slot1")
        self.assertEqual((new.cache_base/"larp/test.bin").read_bytes(),b"cache")
        self.assertEqual((new.local/"mod-library/test").read_bytes(),b"mod")
        self.assertEqual(len(list(new.backups.glob("*.zip"))),1)
        self.assertEqual(self.slot.read_bytes(),b"slot1")

    def test_migration_failure(self):
        with self.assertRaises(ValueError):
            continuity.relocate(self.app,self.paths.saves)
        self.assertEqual(player_tools.for_player(self.paths),self.paths)

    def test_backup_and_mirror(self):
        disk=self.root/"second"
        disk.mkdir()
        player_center.preference(self.paths,dict(mirror=str(disk),after=True))
        continuity.after_exit(self.app)
        continuity.after_exit(self.app)
        self.assertEqual(len(list(disk.glob("*.zip"))),1)
        self.slot.write_bytes(b"slot2")
        continuity.after_exit(self.app)
        self.assertEqual(len(list(disk.glob("*.zip"))),2)
        self.assertEqual(len(list(self.paths.backups.glob("*.zip"))),2)
        self.slot.write_bytes(b"")
        continuity.after_exit(self.app)
        self.assertIn("空",continuity.extras(self.paths)["warning"])
        self.assertEqual(len(list(disk.glob("*.zip"))),2)
        self.slot.write_bytes(b"slot3")
        disk.rename(self.root/"moved")
        continuity.after_exit(self.app)
        self.assertIn("副本",continuity.extras(self.paths)["warning"])
        self.assertEqual(len(list(self.paths.backups.glob("*.zip"))),3)

    def test_slot_count(self):
        second=self.paths.saves/"slot/v7/0"
        atomic_bytes(second,b"valid")
        player_center.preference(self.paths,dict(after=True))
        continuity.after_exit(self.app)
        second.unlink()
        continuity.after_exit(self.app)
        self.assertIn("数量减少",continuity.extras(self.paths)["warning"])

    def test_branch(self):
        continuity.branch(self.app,"另一条线",True)
        self.slot.write_bytes(b"new")
        continuity.branch(self.app,"主线",False)
        self.assertEqual(self.slot.read_bytes(),b"slot1")
        continuity.branch(self.app,"另一条线",False)
        self.assertEqual(self.slot.read_bytes(),b"new")

    def test_move_restore(self):
        p=self.paths
        update_json(p.local/"interactive-map/progress.json",{"manual":{"p1":True}})
        app=self.app
        out=self.root/"my.clubmove"
        args=dict(path=str(out),parts=["map","saves","career"],folders={"p1":"自驾"})
        continuity.export_profile(app,args)
        self.slot.write_bytes(b"other")
        preview=continuity.import_profile(app,args)
        self.assertEqual(preview["parts"],["career","map","saves"])
        self.assertEqual(self.slot.read_bytes(),b"other")
        loaded=continuity.import_profile(app,dict(args,apply=True))
        self.assertEqual(self.slot.read_bytes(),b"slot1")
        self.assertEqual(loaded["folders"],{"p1":"自驾"})

    def test_splitting(self):
        file=self.root/"test.clubpack"
        file.write_bytes(b"abc"*778)
        files=delivery.split_pack(file,1024)
        owner=SimpleNamespace()
        merged=delivery.reassemble(owner,files[1])
        self.assertEqual(merged.read_bytes(),file.read_bytes())
        owner._joined.cleanup()
        Path(files[2]).write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"第 2 卷"):
            delivery.reassemble(owner,files[0])
        owner._joined.cleanup()

    def test_incremental(self):
        old=self.root/"old.bin"
        new=self.root/"new"
        patch=self.root/"Club.delta"
        new_bytes=b"123"*30000+b"updated"
        old.write_bytes(b"123"*30000+b"original")
        new.write_bytes(new_bytes)
        delta=delivery.delta(old,new,patch)
        item=dict(sha256=continuity.digest(new),size=len(new_bytes),delta=delta,url=str(new))
        self.assertLess(delta["size"],len(new_bytes))
        from launcher.online_updates import OnlineUpdates
        owner=SimpleNamespace(entry=old,_source="local",_copy_download=OnlineUpdates._copy_download)
        self.assertTrue(delivery.try_patch(owner,item,self.root/"result"))
        patch.write_bytes(b"damaged")
        self.assertFalse(delivery.try_patch(owner,item,self.root/"failed"))
        OnlineUpdates._download(owner,item,self.root/"fallback")
        self.assertEqual((self.root/"fallback").read_bytes(),new_bytes)

    def test_catalog(self):
        key=SigningKey.generate()
        p=self.paths
        with patch.object(component_sources,"PUBLIC_KEY",key.verify_key.encode().hex()):
            for n in (1,2,1):
                delivery.accept(p,sign(dict(schema=1,revision=n,challenges=[5]),key))
            self.assertEqual(delivery.content(p)["revision"],2)
            (p.local/delivery.RULES).write_text("invalid")
            self.assertEqual(delivery.content(p)["revision"],1)
            fake=sign(dict(schema=1,revision=3),key)
            fake["signed"]["revision"]=5
            with self.assertRaises(ValueError):delivery.accept(p,fake)
            with self.assertRaises(ValueError):delivery.accept(p,sign(dict(schema=1,revision=3,script=""),key))

    def test_addons(self):
        self.assertEqual(player_center.resolved({"a":["b","c"],"b":["c"]},["a"]),["c","b","a"])
        with self.assertRaises(ValueError):player_center.resolved({"a":["b"],"b":["a"]},["a"])
        player_center.preference(self.paths,dict(group="主线",enabled=["ghst"],pins=["larp","ghst"]))
        self.assertEqual(continuity.settings(self.paths)["groups"]["主线"],["ghst"])

    def test_signals(self):
        pts=[dict(time=300*i,peakMiB=5000+300*i,gameFps=40,generatedFps=80,presentFps=120) for i in range(5)]
        pts[-1]["generatedFps"]=None
        r=insights.signals(pts)
        self.assertTrue(r["rising"])
        self.assertEqual((r["pairs"],r["share"],r["multiplier"]),(4,66.7,3))
        self.assertFalse(insights.signals([dict(time=None,gameFps=90)]))
        name="2026-12-15T17:30:30+00:00"
        self.assertEqual(insights.signals([dict(time=name,peakMiB=1000),dict(time=name,peakMiB=1004)])["delta"],4)

    def test_regression(self):
        rows=[dict(fps=x,duration=240,config={"resolution":"a"},build="new" if x<50 else "old") for x in (38,40,59,60)]
        self.assertIn("下降",insights.comparison(rows))
        rows[0]["config"]={"resolution":"b"}
        self.assertFalse(insights.comparison(rows))

    def test_daily(self):
        rows=[dict(id=str(i)) for i in range(100)]
        self.assertEqual(activities.daily(rows,"today"),activities.daily(rows[::-1],"today"))
        self.assertNotEqual(activities.daily(rows,"today"),activities.daily(rows,"tomorrow"))

    def test_lobby(self):
        host=activities.Lobby()
        host.host=True
        guest=activities.Lobby()
        host.change(dict(name="主持",core="LARP",ready=True))
        guest.change(dict(name="来宾",core="LARP",ready=False))
        host.receive("a",guest.packet("b"))
        with self.assertRaises(ValueError):host.change(dict(start=True))
        guest.change(dict(ready=True,share=dict(route=["p2"])))
        host.receive("a",guest.packet("b"))
        self.assertEqual(host.view()["rows"][1]["proposal"],{"route":["p2"]})
        host.change(dict(start=True,share=dict(route=["p2"],target=["p2"],done=["p1"],markers=["p2"])))
        guest.receive("b",host.packet("a"))
        self.assertEqual(guest.view()["start"],1)
        self.assertTrue(guest.view()["connected"])
        self.assertEqual(guest.view()["shared"]["done"],["p1"])

    def test_batch(self):
        f=self.root/"test.zip"
        with zipfile.ZipFile(f,"w") as z:
            z.writestr("game.log","GPU wait")
            z.writestr("summary.json",json.dumps({"club":"0.7.0","engine":"larp","coreVersion":"1.4.0"}))
        groups,dups,bad=analyze([f,f,self.root/"notafile.zip"])
        self.assertEqual((sum(groups.values()),dups,bad),(1,1,1))


    def test_preference_merge(self):
        from launcher.mods import merge_preferences as merge
        data=merge(".json", b'{"hotkey":1,"size":1}', b'{"hotkey":2,"size":1}', b'{"hotkey":3,"size":2,"new":true}')
        self.assertEqual(json.loads(data),dict(hotkey=2,size=2,new=True))
        self.assertEqual(merge(".json",b'{"v":1}',b'{"v":2}',b'{"v":{}}'),b'{"v":2}')
        self.assertEqual(merge(".ini",b'[keys]\nf=4',b'[keys]\nf=3',b'[keys]\nf=5\ng=1').strip(),b'[keys]\nf=3\ng=1')
        self.assertEqual(merge(".ini",b'',b'malformed',b''),b'malformed')

    def test_restore_bad_map_rejected_before_changes(self):
        args=dict(path=str(self.root/"p.clubmove"),parts=["saves","map"])
        continuity.export_profile(self.app,args)
        path=Path(args["path"])
        with zipfile.ZipFile(path) as z:
            raw=json.loads(z.read("club.json"))
            data=z.read("saves.zip")
        raw["entries"]["map"]["route"]=["abc","abc"]
        with zipfile.ZipFile(path,"w") as z:
            z.writestr("club.json",json.dumps(raw))
            z.writestr("saves.zip",data)
        self.slot.write_bytes(b"saved")
        with self.assertRaises(ValueError):continuity.import_profile(self.app,dict(args,apply=True))
        self.assertEqual(self.slot.read_bytes(),b"saved")

    def test_no_empty_progress_replacement(self):
        asset=self.paths.saves/"item/settings"
        atomic_bytes(asset,b"ok")
        player_center.preference(self.paths,dict(after=True))
        continuity.after_exit(self.app)
        key=continuity.settings(self.paths)["normal"]
        asset.write_bytes(b"")
        continuity.after_exit(self.app)
        self.assertEqual(continuity.settings(self.paths)["normal"],key)
        self.assertIn("空",continuity.settings(self.paths)["warning"])

    def test_signed_compatibility_rules(self):
        key=SigningKey.generate()
        with patch.object(component_sources,"PUBLIC_KEY",key.verify_key.encode().hex()):
            data=dict(schema=1,revision=1,compatibility={"ghst":{"requires":["worldsmith"]}},graphics=play_plans.DEFAULTS[:1])
            delivery.accept(self.paths,sign(data,key))
            self.assertEqual(delivery.content(self.paths),data)
            with self.assertRaises(ValueError):
                delivery.accept(self.paths,sign(dict(data,revision=2,compatibility={"ghst":{"requires":["no-such-mod"]}}),key))

    def test_combo_download_before_activation_and_rollback(self):
        app=self.app
        app.paths=SimpleNamespace(selected_engine="larp",local=self.paths.local)
        info=dict(items={"ghst":"GHST","menyoo":"Menyoo"},enabled=[],rules={"ghst":["menyoo"]},conflicts={})
        events=[]
        app.mods_view=lambda:dict(items=[dict(id=k,name=k,installed=k=="ghst") for k in info["items"]])
        app.prepare_visual_extension=lambda k,e:events.append((k,"download"))
        def enable(k,on,e,refresh):
            events.append((k,on))
            if k=="ghst":raise ValueError("测试回退")
        app.set_mod=enable
        with patch.object(player_center,"catalog",return_value=info),patch("launcher.addon_checks.payloads",return_value={}):
            args=dict(enabled=["ghst"])
            preview=player_center.switch_mods(app,args,True)
            self.assertEqual(preview["download"],["menyoo"])
            with self.assertRaises(ValueError):player_center.switch_mods(app,args)
            self.assertFalse(events)
            with self.assertRaisesRegex(ValueError,"测试回退"):
                player_center.switch_mods(app,dict(args,download=preview["download"]))
            self.assertEqual(events,[("menyoo","download"),("menyoo",True),("ghst",True),("menyoo",False)])


    def test_incoming_folder_file_and_parent(self):
        folder=self.root/"Games"/"Title"
        exe=folder/"game_scarlett_master.exe"
        atomic_bytes(exe,b"test")
        self.assertEqual(player_center.detect(folder),[])
        atomic_bytes(folder/"MicrosoftGame.Config",b'<Game><TitleId>7952987A</TitleId><Identity Version="1.0.2.1"/><ExecutableList><Executable Name="game_scarlett_master.exe"/></ExecutableList></Game>')
        for path in (exe,folder,folder.parent):
            self.assertEqual(player_center.detect(path),[str(folder)])

    def test_adaptive_limit(self):
        owner=SimpleNamespace(paths=self.paths)
        update_json(self.paths.local/"runtime-session.json",dict(status="running"))
        player_center.preference(self.paths,dict(priority=True,speed=20))
        with patch("launcher.delivery.sustained_load",return_value=True),patch("launcher.delivery.time.sleep"):
            delivery.throttle(owner,5<<20)
            self.assertEqual(owner._bandwidth[2],2)
            update_json(self.paths.local/"runtime-session.json",dict(status="completed"))
            owner._bandwidth=None
            delivery.throttle(owner,10<<20)
            self.assertEqual(owner._bandwidth[2],20)

    def test_share_point_and_version_boundary(self):
        host=activities.Lobby()
        guest=activities.Lobby()
        host.host=True
        host.change(dict(name="房主",core="test",protocol="1",ready=True,share=dict(point=[220.234,19])))
        guest.change(dict(name="玩家",core="test",protocol="2",ready=True))
        host.receive("peer",guest.packet("host"))
        guest.receive("host",host.packet("peer"))
        self.assertEqual(guest.view()["shared"],dict(point=[220.23,19]))
        with self.assertRaises(ValueError):host.change(dict(start=True))
        with self.assertRaises(ValueError):activities.shared(dict(point=[0,float("nan")]))


    def test_offline_pack_respects_locks(self):
        from launcher.offline_pack import OfflinePacks
        player_center.preference(self.paths,dict(pins=["ghst"]))
        pack=SimpleNamespace(paths=self.paths)
        self.assertIn("已锁定",OfflinePacks._reason(pack,"ghst"))

