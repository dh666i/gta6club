from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import asyncio
import base64
import unittest
from unittest.mock import MagicMock, patch, AsyncMock

from launcher import play_review, player_tools, component_store as store, room_setup, friend_room
from launcher.addon_checks import evidence, conflicts
from launcher.component_updates import ComponentUpdates
from launcher.component_sources import signed_catalog
from launcher.first_run import FirstRun
from launcher.paths import Paths, atomic_bytes, update_json, read_json
from launcher.library import Library


class Club070(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.paths=Paths.for_user(Path(temp.name)/"app",Path(temp.name))

    def test_player_keeps_only_game_location(self):
        p=self.paths
        update_json(p.config_json,{"game_dir":str(p.local/"Game"),"cache_dir":str(p.local/"other")})
        atomic_bytes(p.saves/"SARC1"/"0",b"first player")
        atomic_bytes(p.controls,b"MoveUp=P")
        state=player_tools.select_player(p,p,"new","玩家二")
        other=player_tools.for_player(p)
        self.assertEqual(other.game_dir,p.game_dir)
        self.assertNotEqual(other.cache_dir,p.cache_dir)
        self.assertNotEqual(other.mods_dir,p.mods_dir)
        self.assertFalse(other.controls.exists())
        self.assertFalse(other.saves.exists())
        self.assertTrue(FirstRun(other).start()["playerReady"])
        self.assertNotEqual(other.backups,p.backups)
        player_tools.select_player(p,other,"default","")
        self.assertEqual(player_tools.for_player(p),p)
        self.assertIn(state["active"], player_tools.players(p)["names"])
        with self.assertRaises(ValueError):
            player_tools.select_player(p,p,"../invalid","")
        with self.assertRaises(ValueError):
            player_tools.select_player(p,p,"new","玩家二")

    def test_corrupt_index_preserves_player_and_original_file(self):
        p=self.paths
        key=player_tools.select_player(p,p,"new","玩家二")["active"]
        other=player_tools.for_player(p)
        atomic_bytes(other.controls,b"custom")
        atomic_bytes(p.local/"players.json",b"partial")
        self.assertEqual(player_tools.for_player(p),p)
        self.assertEqual(next(p.local.glob("players-*.invalid")).read_bytes(), b"partial")
        self.assertEqual(player_tools.for_player(p,key).controls.read_bytes(),b"custom")
        self.assertEqual(len(player_tools.players(p)["names"]),2)

    def test_plan_deduplicates_graphics(self):
        state=dict(engine="larp",coreReady=False,trainerReady=False,trainerEnabled=True,
                   missingGraphics=["dlss","fsr","streamline","fsr"])
        self.assertEqual(player_tools.required(state),["larp","ghst","streamline","fsr"])
        state.update(coreReady=True,trainerReady=True,missingGraphics=[])
        self.assertEqual(player_tools.required(state),[])

    def test_journal_contains_only_install_requests(self):
        app=MagicMock(paths=self.paths)
        app._scope.return_value=("larp","nvidia")
        app.runtime.info.return_value=dict(engine="larp",coreReady=False,trainerEnabled=False,missingGraphics=[])
        player_tools.journal(app,{"engine":"larp","launch":True})
        self.assertEqual(player_tools.journal(app,{}),dict(engine="larp",ids=["larp"]))
        self.assertEqual(player_tools.journal(app,{"clear":True}),{})

    def test_same_drive_combines_peak_usage(self):
        with patch("launcher.player_tools.shutil.disk_usage",return_value=SimpleNamespace(free=10)):
            rows=player_tools.storage_plan(self.paths,[100,100])
        self.assertEqual(sum(r["need"] for r in rows),1100)
        self.assertGreater(max(r["short"] for r in rows),0)

    def test_saves_record_context(self):
        p=self.paths
        player_tools.write(p.local/"active-addons.json",dict(engine="larp",names=["Menyoo"]))
        atomic_bytes(p.saves/"slot"/"0",b"progress")
        result=Library(p).create_backup("启用曼迪之前")
        self.assertEqual(result["backups"][0]["context"],{"engine":"larp","mods":["Menyoo"]})

    def test_pressure_not_confused_with_lost_measurements(self):
        rows=[dict(gameFps=60,generatedFps=v,usedMiB=95,budgetMiB=100) for v in [60,60,0,0,0]]
        m=dict(gameFps=60)
        play_review.grade(rows,m)
        self.assertTrue(m["pressureTrend"])
        self.assertEqual(m["smoothness"],100)
        self.assertIn("连续",m["generationStatus"])
        rows[-1].update(generatedFps=None,budgetMiB=0)
        play_review.grade(rows,m)
        self.assertEqual("采样中断",m["generationStatus"])
        self.assertFalse(m["pressureTrend"])

    def test_advice_and_compare(self):
        a=dict(engine="LARP",profile="Series S",duration=60,metrics=dict(gameFps=56,overBudgetCount=3,peakMiB=7900))
        b=dict(a,metrics=dict(gameFps=49,peakMiB=8200))
        result=play_review.advice([a,b])
        self.assertEqual(result["preset"],"vram8")
        self.assertIn("+7.0",result["comparison"])
        self.assertNotIn("comparison",play_review.advice([a,dict(b,profile="different")]))

    def test_graphics_comparison_is_local_and_version_specific(self):
        file=self.paths.local/"logs/game-1.log"
        play_review.record_settings(self.paths,dict(log=str(file),coreVersion="1.4"),
                                   dict(variant="nvidia",graphics=dict(console="series-s",resolution="1920x1080",
                                        texture_detail="full",game_dir="private"),keyboard=["secret"]))
        setup=read_json(file.with_suffix(".profile.json"),{})
        self.assertNotIn("private",str(setup))
        self.assertNotIn("secret",str(setup))
        a=dict(engine="LARP",profile="same",duration=60,metrics=dict(gameFps=60),setup=setup)
        b=dict(a,metrics=dict(gameFps=49),setup=dict(setup,graphics=dict(setup["graphics"],texture_detail="low")))
        self.assertIn("纹理细节",play_review.advice([a,b])["comparison"])
        self.assertIn("+11.0",play_review.advice([a,b])["comparison"])
        for mismatch in (dict(version="1.3"),dict(variant="amd"),dict(graphics=dict(setup["graphics"],resolution="4k"))):
            self.assertNotIn("comparison",play_review.advice([a,dict(b,setup={**setup,**mismatch})]))

    def test_marks_are_windowed(self):
        file=self.paths.local/"logs/game-1.log"
        player_tools.write(play_review.marker_file(file),[1000])
        marks=play_review.marked_windows(file,[dict(time=t,gameFps=v) for t,v in [(900,3),(980,30),(1020,15),(1040,9)]])
        self.assertEqual((marks[0]["minimum"],marks[0]["count"]),(15,2))

    def test_mod_detection_requires_affirmative_evidence(self):
        self.assertEqual(evidence("Mod foo.dll loaded","foo.dll"),"已加载")
        self.assertEqual(evidence("Failed to load foo.dll","foo.dll"),"加载失败")
        self.assertEqual(evidence("Mod foo loaded","foo.dll"),"已加载")
        for s in ("Mod xfoo.dll loaded","Mod foo.dll not loaded","Loading foo.dll",
                  "Mod foobar loaded","foo.dll dependency loaded","Mod foo would be loaded"):
            self.assertEqual(evidence(s,"foo.dll"),"暂无记录")

    def test_rules_and_conflicts(self):
        self.assertTrue(conflicts("mandy-love",{"fishnet-tights":"服装"},{},{}))
        self.assertTrue(conflicts("a",{"b":"第二项"},{"a":{"file"},"b":{"file"}},{}))
        self.assertTrue(conflicts("a",{}, {},{"a":{"requires":["ghst"]}}))
        self.assertFalse(conflicts("a",{"b":"第二项"},{},{}))

    def test_signed_advisory_holds_author_duplicate(self):
        from nacl.signing import SigningKey
        key=SigningKey.generate()
        row=dict(id="ghst",version="v0.5.3",asset="mod.zip",sha256="a"*64,size=30,channel="enhanced",hold="兼容性问题")
        body=dict(schema=1,components=[row,dict(row,version="v0.5.2",hold="",summary="稳定版本")])
        signed=dict(signed=body,signature=base64.b64encode(key.sign(store.canonical(body)).signature))
        rows=signed_catalog(signed,bytes(key.verify_key).hex())
        app=ComponentUpdates(self.paths)
        with patch.object(app,"_base_ready",return_value=True):
            offer=app._build_row("ghst","v0.5.3",{},dict(records=rows+[dict(rows[0],origin="author",channel="official")]))
        self.assertEqual(offer["candidate"]["version"],"v0.5.2")
        self.assertEqual(offer["changeNote"],"稳定版本")
        self.assertEqual(offer["versionState"],"update")
        row["hold"]=""
        with self.assertRaises(ValueError):
            signed_catalog(signed,bytes(key.verify_key).hex())

    def test_quick_offer_does_not_wait_for_author(self):
        manager=ComponentUpdates(self.paths)
        row=dict(id="larp",name="LARP",ready=False,candidate=dict(origin="publisher"))
        with patch.object(manager,"_build_row",return_value=row),patch.object(manager,"check") as check, \
             patch("launcher.component_updates.sources.sole_cnb",return_value=True), \
             patch("launcher.component_updates.time.sleep",side_effect=AssertionError("blocked")):
            self.assertEqual(manager.offer("larp"),row)
            check.assert_called_once()

    def test_room_requires_supported_exact_version(self):
        app=MagicMock(paths=self.paths)
        app.runtime.selected_engine="larp"
        app.runtime._engine.return_value=dict(ready=True,version="v1.4")
        invite=friend_room.invitation(b"a"*32,"https://abc.relay.n0.iroh.link",b"b"*16)
        req=dict(invite=invite,kernel="larp",version="v1.4")
        self.assertFalse(room_setup.plan(app,req)["change"])
        app.components.offer.return_value=dict(candidate=None)
        self.assertTrue(room_setup.plan(app,dict(req,version="v0.9"))["reason"])
        with self.assertRaises(ValueError):
            room_setup.plan(app,dict(req,invite="bad"))

    def test_corrupt_room_history_skips_broken_receipt_and_uses_verified_version(self):
        app=MagicMock(paths=self.paths)
        app.runtime.selected_engine="larp"
        app.runtime._engine.return_value=dict(ready=True,version="v1.4")
        invite=friend_room.invitation(b"a"*32,"https://abc.relay.n0.iroh.link",b"b"*16)
        req=dict(invite=invite,kernel="larp",version="v1.5")
        store.save_choices(self.paths,dict(items={"larp":{"previous":"b"*64,"history":["a"*64]}}))
        with patch.object(store,"entry",side_effect=[ValueError("corrupt"),dict(version="v1.5"),dict(version="v1.5")]) as load:
            self.assertEqual(room_setup.plan(app,req)["local"],"a"*64)
        load.assert_called_with(self.paths,"larp","a"*64,verify=True)
        app.components.offer.assert_not_called()

    def test_room_failure_restores_previously_selected_kernel(self):
        app=MagicMock(paths=self.paths)
        app.runtime.info.return_value=dict(running=False)
        app.runtime.selected_engine="larp"
        app.runtime._engine.return_value=dict(ready=True,version="v1.4")
        app.components.start.side_effect=ValueError("offline")
        old="a"*64
        store.save_choices(self.paths,dict(items={"larp":{"active":old}}))
        with patch.object(room_setup,"plan",return_value=dict(change=True,ident="larp",engine="larp",version="v1.5",download="test")):
            with self.assertRaisesRegex(ValueError,"offline"):
                room_setup.join(app,dict(hostCore=dict(kernel="larp"),align=True))
        app.components.select_installed_engine.assert_called_once_with("larp",old)
        self.assertFalse((self.paths.local/"room-restore.json").exists())


class Reconnect(unittest.IsolatedAsyncioTestCase):
    async def test_reuses_same_game_port_after_drop(self):
        link=object.__new__(friend_room.FriendLink)
        port=MagicMock()
        port.receive=AsyncMock(side_effect=[OSError(),asyncio.CancelledError()])
        link._dial=AsyncMock(return_value="connection")
        with patch("asyncio.sleep",new=AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await link._resume(port,("id","relay","invite"))
        self.assertEqual(port.conn,"connection")
        self.assertEqual(port.receive.await_count,2)
        port.transport.close.assert_called_once()
        self.assertFalse(link.reconnecting)
