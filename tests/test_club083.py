"""Verify VODKA add-on routing and cross-engine isolation without starting a game."""
from pathlib import Path
import re
import tempfile
from unittest import TestCase
from unittest.mock import patch,PropertyMock
from launcher import story_packs as packs, component_store as store, vise, radio_tools, club_addons
from launcher import extension_keys, florinida, protagonist_swap as swap, menyoo, world_map, mod_scope
from launcher.paths import Paths,atomic_bytes
from bridge import Desktop


class VodkaAddons(TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.paths=Paths.for_user(Path.cwd(),Path(temp.name))
        for fixture in (patch.object(Paths,"offers_vodka",new_callable=PropertyMock,return_value=True),
                        patch("launcher.gpu.preferred_larp_variant",return_value="nvidia"),
                        patch("launcher.runtime._processes",return_value={}),
                        patch("bridge.Desktop._prepare_detected_gpu_runtime")):
            fixture.start()
            self.addCleanup(fixture.stop)
        self.select("vodka")
        self.app=Desktop(self.paths)
        self.home=self.paths.player_for_engine("vodka")

    def select(self,engine):
        atomic_bytes(self.paths.engine_config,store.canonical(dict(selected="larp",primary=engine)))
        self.assertEqual(engine,self.paths.selected_engine)

    def test_controls_and_disabled_graphics(self):
        for gpu in ("amd","nvidia"):
            with patch("launcher.gpu.preferred_larp_variant",return_value=gpu):
                data=self.app.mods_view()
                ids={m["id"] for m in data["items"] if m.get("available",True)}
                common={*packs.DETAILS,*vise.IDS,radio_tools.RADIO,club_addons.UNDEAD,
                        florinida.ID,menyoo.ID,swap.ID,"button-icons","ghst"}
                self.assertFalse(common-ids,common-ids)
                self.assertNotIn("xess-cuda",ids)
                self.assertEqual(club_addons.SWAPPER in ids,gpu=="nvidia")
                self.assertIn("xess-cuda",{m["id"] for m in data["unavailableItems"]})
                self.assertTrue(data["capabilities"]["mods"])

    def test_target_and_user_settings(self):
        p=self.paths
        def records():
            return [packs.record(p),vise._record(p),radio_tools._record(p,radio_tools.RADIO),
                    club_addons.receipt(p),menyoo.receipt(p),extension_keys._file(p),florinida._record(p),swap.preference(p)]
        vodka=records()
        shared=packs.cache(p),packs._receipt(p),menyoo._cache(p,menyoo.LATEST)
        self.assertEqual(packs._target(p,"scripts/main.luau"),self.home/"bin/scripts/main.luau")
        self.assertEqual(packs._target(p,"jobs/TurfWar.asi"),self.home/"mods/TurfWar.asi")
        self.assertEqual(menyoo._mods(p),self.home/"mods")
        self.assertEqual(swap._folder(p),self.home/"bin/mods")
        self.select("larp")
        self.assertTrue(set(vodka).isdisjoint(records()))
        self.assertEqual(shared,(packs.cache(p),packs._receipt(p),menyoo._cache(p,menyoo.LATEST)))
        self.assertEqual(packs.record(p),p.local/"mod-library/story-v1.json")
        self.assertNotIn(self.home,radio_tools._target(p).parents)

    def test_existing_host_and_larp_profile_are_separate(self):
        p=self.paths
        atomic_bytes(self.home/"bin/mods/ViceHook.dll",b"existing")
        atomic_bytes(p.player/"profile/larp/mods/ViceHook.dll",b"other")
        self.assertEqual(packs._target(p,"jobs/TurfWar.asi"),self.home/"bin/mods/TurfWar.asi")
        self.assertEqual(2,len(radio_tools._folders(p)))
        self.select("larp")
        self.assertEqual(radio_tools._target(p),p.player/"profile/larp/mods")

    def test_bootstrap_and_stale_actions(self):
        p=self.paths
        for engine in ("vodka","larp"):
            self.select(engine)
            for story in (False,True):
                env={"GTA6CLUB_MINIGUN":"1","GTA6CLUB_VISE":"1"}
                vise.prepare(p,(engine,"nvidia"),env,story=story)
                self.assertEqual(env,{} if story else {"VISE_DISABLE_BOOTSTRAP":"1"})
        with self.assertRaises(ValueError):
            self.app.run("setMod",dict(id="web-powers",engine="vodka",enabled=True))
        with self.assertRaises(ValueError):
            self.app.run("storyRollback",dict(id="web-powers",engine="vodka"))

    def test_gps_accepts_current_vodka_session_only(self):
        p=self.paths
        app=world_map.WorldMap(p)
        app._rows=[dict(id="spot",x=5,y=7)]
        script=packs._target(p,"scripts/club_gps.luau")
        original=b"-- ClubGPS v1\n"
        atomic_bytes(script,original)
        def reply(_):
            token=re.search(rb"ClubGPS ([a-f0-9]{12}) busy",script.read_bytes())[1]
            atomic_bytes(self.home/"bin/vise.log",b"ClubGPS "+token+b" ok")
        with patch.object(packs,"selected",return_value={"club-gps"}),patch("time.sleep",reply):
            for engine,safe,multi in (("larp",False,False),("vodka",True,False),("vodka",False,True),("vodka",False,False)):
                atomic_bytes(p.local/"runtime-session.json",store.canonical(dict(status="running",kind="game",
                              engine=engine,variant="nvidia",safe=safe,multiplayer=multi)))
                if engine=="vodka" and not safe and not multi:self.assertIn("message",app.navigate("spot"))
                else:
                    with self.assertRaises(ValueError):app.navigate("spot")
                self.assertEqual(script.read_bytes(),original)

    def test_previous_hotkey_and_current_hotkey(self):
        self.assertEqual(packs.bindings("companion-pets","1.0.4")[0],"F6")
        self.assertEqual(packs.bindings("companion-pets","1.0.5")[0],"Alt+O")
        self.assertTrue(mod_scope.current(self.paths) in mod_scope.SUPPORTED)
        self.assertNotIn(("larp","amd"),mod_scope.SUPPORTED)
