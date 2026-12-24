"""v0.8 desktop, data-only and isolated filesystem regression tests."""
from copy import deepcopy
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import base64
import hashlib
import json
import re

from nacl.signing import SigningKey
from launcher import component_store as store, play_review as review, story_packs as packs
from launcher import radio_tools, frame_capture, play_plans, friend_room, world_map, club_addons
from launcher.paths import Paths, atomic_bytes


class PlayerReviewTests(TestCase):
    def test_locked_and_unlocked(self):
        for fps in (30, 40, 60, 120):
            stats = dict(gameFps=fps)
            points = [dict(gameFps=fps, time=t*5, duration=5) for t in range(10)]
            review.grade(points, stats, str(fps))
            self.assertEqual(stats["smoothness"], 100)
            self.assertTrue(stats["onTarget"])
            stats = dict(gameFps=fps)
            review.grade(points, stats)
            self.assertNotIn("onTarget", stats)

    def test_unlike_displays(self):
        for mode in ("auto","native","desktop"):
            a = dict(engine="larp",duration=360,profile="1920x1080",setup=dict(
                version="1",variant="nvidia",graphics=dict(resolution=mode,console="series-s")))
            self.assertTrue(review.comparable(a,deepcopy(a)))
            self.assertFalse(review.comparable(a,dict(a,profile="5120x1440")))
            self.assertFalse(review.comparable(a,dict(a,profile="")))

    def test_frame_windows_are_observed_and_skip_pauses(self):
        stats = dict(gameFps=48)
        points = [dict(gameFps=(60 if t<60 else 36), time=t*5, duration=5,
                       phase="menu" if 60<=t<70 else "play", frameMs=20,
                       budgetMiB=8000, usedMiB=7800, p95=120 if t in (64,127) else 21)
                  for t in range(130)]
        review.grade(points, stats, "60")
        self.assertEqual([s["fps"] for s in stats["bookends"]],[60,36])
        self.assertIn("40%",stats["trend"])
        self.assertEqual(stats["memorySlowWindows"],1)
        self.assertFalse(stats["onTarget"])
        advice = review.advice([dict(metrics=stats, engine="larp",setup=dict(graphics=dict(texture_detail="full")))])
        self.assertEqual(advice["adjustment"],dict(texture_detail="1 level down"))

    def test_frame_types_are_not_guessed_from_fps(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"sample.csv"
            for val,expected in [("Application","无法确认插帧"), ("AMD AFMF","检测到生成帧")]:
                path.write_text("ProcessID,SwapChainAddress,FrameTime,FrameType\n"+
                                ("1,0,20,"+val+"\n")*150+"2,0,5,Generated\n"*200,encoding="utf8")
                info=frame_capture.analyze(path,1)
                self.assertEqual(info["average"],50)
                self.assertEqual(info["frames"],expected)


class PackTests(TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.paths=Paths.for_user(Path.cwd(),Path(root.name))
        atomic_bytes(self.paths.engine_config,b'{"selected":"larp","larpVariant":"nvidia"}')

    def test_signature_and_compatibility(self):
        key=SigningKey.generate()
        body=dict(schema=1,sequence=1,packs=deepcopy(packs.PACKS))
        def signed():
            return dict(signed=body,signature=base64.b64encode(key.sign(store.canonical(body)).signature).decode())
        pub=key.verify_key.encode().hex()
        data=signed()
        self.assertEqual(packs.verify(data,pub), body)
        body['sequence']=2
        with self.assertRaises(ValueError):
            packs.verify(data,pub)
        body["packs"]["club-gps"]["scope"]="anything"
        with self.assertRaises(ValueError):
            packs.verify(signed(),pub)

    def test_dependencies_conflicts_and_cycle(self):
        keys=packs.resolve({"patrol-next","club-gps"},packs.PACKS)
        self.assertEqual(keys.count("vise-core"),1)
        self.assertLess(keys.index("vise-menu"),keys.index("patrol-next"))
        for pair in (("vice-jobs","street-scene"),("help-me","patrol-next"),("vice-jobs","taxi-leonida")):
            with self.assertRaises(ValueError):
                packs.resolve(set(pair),packs.PACKS)
        table=deepcopy(packs.PACKS)
        table["vise-core"]["requires"]=["club-gps"]
        with self.assertRaises(ValueError):
            packs.resolve({"club-gps"},table)

    def test_story_menu_and_custom_data(self):
        table=deepcopy(packs.PACKS)
        def payload(key,files):
            path=self.paths.local/(key+".zip")
            with ZipFile(path,"w") as z:
                for n,v in files.items():
                    z.writestr(n,v)
            table[key].update(bytes=path.stat().st_size,sha256=store.hash_file(path),
                inventory=hashlib.sha256(store.canonical({n:hashlib.sha256(v).hexdigest() for n,v in files.items()})).hexdigest())
        payload("vise-core",{"vise.ini":b"watch","plugins/runner.asi":b"runner"})
        payload("club-gps",{"scripts/club_gps.luau":b"-- ClubGPS v1\n"})
        def local(paths,key,*args,**kwargs):
            return self.paths.local/(key+".zip")
        with patch.object(packs,"PACKS",table),patch.object(packs,"archive",local):
            packs.apply(self.paths,{"club-gps"})
            ini=packs._target(self.paths,"vise.ini")
            ini.write_bytes(b"custom")
            packs.apply(self.paths,set())
            self.assertEqual(ini.read_bytes(),b"custom")
            self.assertFalse(packs._target(self.paths,"plugins/runner.asi").exists())
            packs.apply(self.paths,{"club-gps"})
            self.assertEqual(ini.read_bytes(),b"custom")

    def test_migrate_only_matching_banks(self):
        old=self.paths.local/"old"
        stage=self.paths.local/"new"
        for d in (old,stage):
            atomic_bytes(d/"GameSub/resources.json",store.canonical(dict(resources=[
                dict(id="radio",revision="r1",database="radio/tracks.sqlite"),
                dict(id="music",revision=d.name,database="music/db.sqlite")])))
        atomic_bytes(old/"GameSub/radio/tracks.sqlite",b"music")
        atomic_bytes(old/"GameSub/music/db.sqlite",b"incompatible")
        atomic_bytes(old/"GameSub/radio/test.py",b"unrelated")
        radio_tools._reuse_banks(old,stage)
        self.assertEqual((stage/"GameSub/radio/tracks.sqlite").read_bytes(),b"music")
        self.assertFalse((stage/"GameSub/music/db.sqlite").exists())
        self.assertFalse((stage/"GameSub/radio/test.py").exists())

    def test_gps_ack_and_mission_guard(self):
        app=world_map.WorldMap(self.paths)
        app._rows=[dict(id="spot",x=1,y=-2)]
        atomic_bytes(self.paths.local/"runtime-session.json",store.canonical(
            dict(status="running",kind="game",engine="larp",variant="nvidia")))
        script=packs._target(self.paths,"scripts/club_gps.luau")
        start=b"-- ClubGPS v1\n"
        atomic_bytes(script,start)
        def reply(_):
            code=re.search(rb"ClubGPS ([a-f0-9]{12}) busy",script.read_bytes())[1]
            atomic_bytes(script.parents[1]/"vise.log", b"ClubGPS "+code+result)
        with patch.object(packs,"selected",return_value={"club-gps"}),patch("time.sleep",reply):
            result=b" busy"
            with self.assertRaisesRegex(ValueError,"任务"):
                app.navigate("spot")
            self.assertEqual(script.read_bytes(),start)
            result=b" ok"
            self.assertIn("message",app.navigate("spot"))
            self.assertEqual(script.read_bytes(),start)

    def test_coop_never_inherits_join_state(self):
        env={"GTA6CLUB_COOP":"stale"}
        club_addons.set_coop(self.paths,"host")
        self.addCleanup(club_addons.set_coop,self.paths,None)
        with patch.object(club_addons,"enabled",return_value=True):
            club_addons.coop_env(self.paths,env,False)
            self.assertNotIn("GTA6CLUB_COOP",env)
            club_addons.coop_env(self.paths,env,True)
            self.assertEqual(env["GTA6CLUB_COOP"],"host")
        port=friend_room.GamePort(None, True, True)
        self.assertEqual(port.peer,("127.0.0.1",27420))
        self.assertEqual(port.magic,b"LUND")

    def test_jobs_preserve_free_key_and_avoid_trainer(self):
        from launcher import extension_keys as keys
        file=keys._jobs_ini(self.paths)
        with patch.object(keys, "_occupied_controls",return_value=set()):
            keys.resolve(self.paths,"vice-jobs",preview=True)
            self.assertFalse(file.exists())
            changes=keys.resolve(self.paths,"vice-jobs")
            self.assertTrue(any("多职业菜单" in s for s in changes))
            self.assertNotEqual(keys.jobs_key(self.paths),"F4")
            self.assertIn(b"zh-CN",file.read_bytes())
            custom=b"[keys]\r\nopen=F12\r\n[menu]\r\nlanguage=auto\r\n"
            atomic_bytes(file,custom)
            keys.resolve(self.paths,"vice-jobs")
            self.assertEqual(file.read_bytes(),custom)
            self.assertEqual(keys.jobs_key(self.paths),"F12")

    def test_plan_versions_only_for_enabled_components(self):
        plan=dict(format=play_plans.FORMAT,name="街赛",engine="larp",variant="nvidia",
                  mods={"street-scene":True},versions={"street-scene":"v1.3.0","engine":"v1.3.1"})
        play_plans.validate(plan)
        for value in ("https://example.test/", "C:/Users/player", "../"):
            with self.assertRaises(ValueError):
                play_plans.validate(dict(plan,versions={"engine":value}))
        with self.assertRaises(ValueError):
            play_plans.validate(dict(plan,mods={"street-scene":True,"vice-jobs":True}))
