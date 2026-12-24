"""Regression tests for Club plans, hardware targets and player history."""
import base64
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, PropertyMock

from nacl.signing import SigningKey

from bridge import Desktop
from launcher import career, component_sources, play_plans
from launcher.online_updates import Channel
from launcher.paths import Paths, atomic_bytes, read_json, update_json


class StudioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for change in (patch.dict(os.environ, LOCALAPPDATA=tmp.name),
                       patch.object(Paths, "offers_vodka", new_callable=PropertyMock, return_value=True),
                       patch.object(Paths, "selected_larp_variant", new_callable=PropertyMock, return_value="nvidia"),
                       patch("launcher.runtime._processes", return_value={})):
            change.start()
            self.addCleanup(change.stop)

    def player(self, name="first", engine="larp"):
        paths = Paths.for_user(Path(__file__).resolve().parents[1], self.base / name)
        update_json(paths.local / "first-run-v1.json", dict(state="completed", playerReady=True, cacheRevision=3))
        update_json(paths.engine_config, dict(selected="larp" if engine == "vodka" else engine, primary=engine))
        return Desktop(paths)

    def test_graphics_export_includes_preview_and_no_private_sections(self):
        creator, receiver = self.player(), self.player("friend")
        card = dict(name="NVIDIA GeForce RTX 4060 Laptop GPU", vram=7956 * 2**20)
        with patch("launcher.gpu._adapters", return_value=[]), patch.object(creator.health, "hardware", return_value=dict(gpus=[card])):
            name = creator.run("graphicsFilename", {})
        self.assertEqual(name, "RTX 4060 Laptop 8GB 画质配置")
        target = self.base / (name + ".club")
        creator.run("exportPlan", dict(name=name, graphicsOnly=True, variant="nvidia", engine="larp",
                                       path=str(target), changes=dict(tv_compat=True, console="series-s")))
        self.assertEqual(set(play_plans.read_plan(target)), {"name", "format", "engine", "variant", "graphics"})
        self.assertFalse(creator.picture_view()["values"]["tv_compat"])
        imported = receiver.run("importPlan", dict(path=str(target)))
        receiver.run("applyPlan", imported)
        self.assertTrue(receiver.picture_view()["values"]["tv_compat"])

    def test_tuning_reuses_graphics_snapshot_without_scanning_disks(self):
        app = self.player()
        display = dict(width=3840, height=2160, hz=144)
        card = dict(name="NVIDIA RTX 5080", vram=16<<30)
        with patch("launcher.gpu.preferred_card", return_value=card) as adapter, \
                patch("launcher.gpu.primary_display", return_value=display), \
                patch("launcher.health.system_facts") as full_scan:
            advice = career.tune(app, "quality")
            self.assertEqual(advice["hardware"], card["name"])
            self.assertEqual(advice["capacity"], 16384)
            self.assertEqual(advice["changes"].get("resolution", advice["current"]["resolution"]), "3840x2160")
            adapter.assert_called_once()
            full_scan.assert_not_called()

    def test_over_budget_4060_resets_old_menu_overrides_even_when_fps_met(self):
        app = self.player()
        menu = app.paths.shared_settings.with_name("menu_style.ini")
        atomic_bytes(menu, b"stream_budget = 6000\ncard_budget = 8192\nprompts = keys\n")
        app.save_picture(dict(frame_generation="2x", upscaler="dlss", skip_bink=True))
        sample = dict(count=6, metrics=dict(gameFps=61, usedMiB=7020, budgetMiB=6711, peakMiB=7020))
        hardware = dict(gpus=[dict(name="NVIDIA RTX 4060", vram=8 * 2**30)])
        with patch.object(app.performance, "latest", return_value=sample), patch.object(app.health, "hardware", return_value=hardware):
            advice = career.tune(app, "60")
            self.assertIn("系统预算", "".join(advice["reasons"]))
            self.assertEqual(advice["changes"]["frame_generation"], "off")
            plan = app.picture_preset("vram8")
        self.assertEqual(plan["texture_detail"], "2 levels down")
        app.save_picture(plan)
        self.assertEqual(menu.read_bytes(), b"prompts = keys\n")
        values = app.picture_view()["values"]
        self.assertFalse(values["skip_bink"])
        self.assertEqual((values["card_budget_mb"], values["stream_budget_mb"]), ("", ""))

    def test_tuning_needs_consent_before_changing_external_frame_generation(self):
        from launcher import xess_cuda
        app = self.player()
        prefs = xess_cuda.prefs(app.paths)
        update_json(prefs, dict(enabled=True, multiplier="4x"))
        sample = dict(count=4, metrics=dict(gameFps=60, usedMiB=6750, budgetMiB=6500))
        hardware = dict(gpus=[dict(name="NVIDIA RTX 4060", vram=8 * 2**30)])
        with patch.object(app.performance, "latest", return_value=sample), patch.object(app.health, "hardware", return_value=hardware):
            advice = career.tune(app, "60")
            self.assertTrue(advice["disableXess"])
            args = dict(engine="larp", variant="nvidia", goal="60", changes=advice["changes"])
            with self.assertRaises(ValueError):
                app.run("tuneApply", args)
            self.assertTrue(read_json(prefs, {})["enabled"])
            app.run("tuneApply", dict(args, disableXess=True))
            self.assertFalse(read_json(prefs, {})["enabled"])

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_share_between_users_and_partial_apply(self):
        creator = self.player()
        creator.save_picture(dict(resolution="1920x1080", vignette="off"))
        creator.save_keyboard([dict(scene="global", key="MoveUp", value="Y")])
        creator.set_mod("mandy-love", True, refresh=False)
        creator.world_map.set_route(["museum", "pier"])
        sender = creator.run("savePlan", dict(name="城市漫游", parts=list(play_plans.SECTIONS)))
        path = self.base / "导出.club"
        creator.run("exportPlan", dict(id=sender["id"], path=str(path)))
        self.assertNotIn(str(self.base), path.read_text("utf-8"))
        receiver = self.player("second")
        previous = receiver.picture_view()["values"]
        plan = receiver.run("importPlan", dict(path=str(path)))
        self.assertEqual(receiver.run("importPlan", dict(path=str(path))), plan)
        self.assertEqual(len(receiver.plans.list()["saved"]), 1)
        self.assertEqual(receiver.picture_view()["values"], previous)
        receiver.run("applyPlan", dict(id=plan["id"], parts=["route"]))
        self.assertEqual(receiver.world_map.route(), ["museum", "pier"])
        self.assertEqual(receiver.picture_view()["values"], previous)
        self.assertFalse(receiver.plans.active.exists())
        receiver.run("applyPlan", plan)
        self.assertEqual(receiver.picture_view()["values"]["vignette"], "off")
        keys = play_plans._keys(receiver.settings.keyboard())
        self.assertEqual(keys["global", "MoveUp"]["value"], "Y")
        self.assertTrue(play_plans._mods(receiver)["mandy-love"]["enabled"])
        self.assertEqual(receiver.plans.list()["active"]["name"], "城市漫游")

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_failed_apply_reverts_keys_graphics_and_enabled_mod(self):
        app = self.player()
        plan = dict(play_plans.DEFAULTS[0], mods={"mandy-love": True}, layout="club",
                    keyboard=[dict(scene="global", key="MoveUp", value="Y", inherit=False)], route=["missing"])
        row = app.plans.store(play_plans.validate(plan))
        files = (app.paths.controls, app.paths.profiles, app.paths.settings_json, app.paths.shared_settings)
        app.save_picture({"frame_rate": "60"})
        old = [p.read_bytes() if p.exists() else None for p in files]
        with patch.object(app.world_map, "set_route", side_effect=OSError("busy")):
            with self.assertRaisesRegex(OSError, "busy"):
                app.run("applyPlan", row)
        self.assertEqual([p.read_bytes() if p.exists() else None for p in files], old)
        self.assertFalse(play_plans._mods(app)["mandy-love"]["enabled"])
        self.assertFalse(app.plans.active.exists())

    def test_failed_switch_does_not_require_previous_engine_installed(self):
        app = self.player()
        app.paths.engine_config.unlink()
        plan = dict(play_plans.DEFAULTS[0], engine="vodka", variant="nvidia", graphics={"frame_rate": "30"})
        row = app.plans.store(play_plans.validate(plan))
        def select(ident):
            self.assertEqual(ident, "vodka")
            update_json(app.paths.engine_config, {"selected": "larp", "primary": ident})
        with patch.object(app.runtime, "select_engine", side_effect=select), patch.object(
                app, "save_picture", side_effect=ValueError("changed")):
            with self.assertRaisesRegex(ValueError, "changed"):
                app.run("applyPlan", dict(row, engine="larp"))
        self.assertFalse(app.paths.engine_config.exists())
        self.assertEqual(app._scope(), ("larp", "nvidia"))

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_external_change_survives_failed_apply(self):
        app = self.player()
        row = app.plans.store(dict(play_plans.DEFAULTS[0], mods={"mandy-love": True}))
        def concurrent_edit(*args, **kwargs):
            update_json(app.paths.settings_json, {"frame_rate": "30"})
            atomic_bytes(app.paths.shared_settings, b"new")
            raise ValueError("changed")
        with patch.object(app, "set_mod", side_effect=concurrent_edit):
            with self.assertRaisesRegex(ValueError, "应用中断"):
                app.run("applyPlan", row)
        self.assertEqual(app.paths.shared_settings.read_bytes(), b"new")
        self.assertEqual(read_json(app.paths.settings_json, {})["frame_rate"], "30")

    def test_bad_import_busy_and_incompatible_hardware(self):
        app = self.player()
        plan = play_plans.DEFAULTS[0]
        for raw in (b"x" * (play_plans.LIMIT + 1), b'{"name":1,"name":2}', b"[]",
                    *[json.dumps(dict(plan, **changes)).encode() for changes in
                      ({"command": "bad"}, {"graphics": {"bad": "1"}}, {"graphics": {"resolution": True}},
                       {"mods": {"unknown": True}}, {"route": ["a", "a"]}, {"route": ["../file"]})]):
            with self.assertRaises(ValueError):
                play_plans._parse(raw)
        invalid = dict(plan, layout="club", keyboard=[dict(scene="global", key="unknown", value="T", inherit=False)])
        with self.assertRaisesRegex(ValueError, "键位"):
            app.run("applyPlan", app.plans.store(invalid))
        amd = app.plans.store(dict(play_plans.DEFAULTS[-1], route=["museum"]))
        with self.assertRaisesRegex(ValueError, "不匹配"):
            app.run("applyPlan", amd)
        app.run("applyPlan", dict(amd, parts=["route"]))
        with patch.object(app.runtime, "info", return_value={"running": True}):
            with self.assertRaisesRegex(ValueError, "游戏"):
                app.run("applyPlan", app.plans.store(plan))

    def test_native_layout_and_xess_preferences_travel_without_game_files(self):
        with patch("bridge.author_nvidia", return_value=True):
            creator = self.player()
            creator.save_keyboard([dict(scene="global", key="move_up", value="Y")])
            keys = play_plans._keys(creator._keyboard_settings_for(*creator._scope()).keyboard())
            self.assertEqual(keys["global", "move_up"]["value"], "Y")
            extension = {"xess-cuda": dict(enabled=True, profile="stable", multiplier="3x")}
            with patch.object(play_plans, "_mods", return_value=extension):
                saved = creator.plans.save(dict(name="原生", parts=["keyboard", "mods"]))
            shared = self.base / "transfer.club"
            creator.plans.export(saved["id"], shared)
            other = self.player("other")
            imported = other.plans.import_file(shared)
            other_extension = {"xess-cuda": dict(enabled=True, profile="auto", multiplier="2x")}
            with patch.object(play_plans, "_mods", return_value=other_extension), patch.object(
                    other.runtime, "edit_visual_mod") as edit:
                other.run("applyPlan", imported)
            edit.assert_called_once_with("xess-cuda", True, multiplier="3x", profile="stable")
            self.assertEqual(play_plans._keys(other._keyboard_settings_for(*other._scope()).keyboard()), keys)
            with patch("bridge.author_nvidia", return_value=False):
                with self.assertRaisesRegex(ValueError, "布局不同"):
                    other.run("applyPlan", dict(imported, parts=["keyboard"]))

    def test_signed_picks_refresh_keeps_last_valid_download(self):
        app = self.player()
        body = dict(format=play_plans.PICKS_FORMAT, plans=[dict(play_plans.DEFAULTS[0], name="海岸")])
        key = SigningKey.generate()
        signature = base64.b64encode(key.sign(play_plans.canonical(body)).signature).decode("ascii")
        envelope = dict(signed=body, signature=signature)
        url = "https://cnb.cool/chichi-ai/gta6-club/-/releases/latest"
        channel = Channel(url)
        with patch.object(component_sources, "PUBLIC_KEY", key.verify_key.encode().hex()), patch.object(
                play_plans, "sole_cnb", return_value=channel), patch.object(channel, "open") as fetch:
            fetch.return_value = io.BytesIO(json.dumps(envelope).encode())
            self.assertEqual(app.plans.refresh()["featured"][0]["name"], "海岸")
            self.assertTrue(fetch.call_args.args[0].endswith("/download/components/club-picks.json"))
            body["plans"][0]["name"] = "changed"
            fetch.return_value = io.BytesIO(json.dumps(envelope).encode())
            with self.assertRaisesRegex(ValueError, "本地精选"):
                app.plans.refresh()
            self.assertEqual(app.plans.list()["featured"][0]["name"], "海岸")

    def test_all_targets_match_supported_engine_controls(self):
        for engine, gpu in (("larp", "amd"), ("larp", "nvidia"), ("vodka", "nvidia")):
            with patch.object(Paths, "selected_larp_variant", new_callable=PropertyMock, return_value=gpu):
                app = self.player(engine + gpu, engine)
                name = "AMD Radeon RX 6600" if gpu == "amd" else "NVIDIA GeForce RTX 4060"
                for vram in (0, 8, 16):
                    stats = dict(gpus=[dict(name=name, vram=vram * 2**30)], display=dict(width=2560, height=1440, hz=60))
                    with patch.object(app.health, "hardware", return_value=stats):
                        for goal in career.GOALS:
                            with self.subTest(engine=engine, gpu=gpu, memory=vram, goal=goal):
                                advice = career.tune(app, goal)
                                app.save_picture(advice["changes"])
                                if goal == "90":
                                    self.assertEqual(advice["cap"], {"vodka":"60", "larp":"120"}[engine])

    def test_frame_cap_uses_original_frames_and_old_summary(self):
        app = self.player()
        sample = dict(metrics=dict(gameFps=44, presentFps=130, peakMiB=7800, cpuMs=8, gpuMs=16))
        hardware = dict(gpus=[dict(name="NVIDIA RTX 4060", vram=8 * 2**30)])
        with patch.object(app.performance, "latest", return_value=sample), patch.object(app.health, "hardware", return_value=hardware):
            self.assertIn("有效采样不足", "".join(career.tune(app, "60")["reasons"]))
            sample["count"] = 10
            result = career.tune(app, "60")
            self.assertEqual(result["changes"]["texture_detail"], "2 levels down")
            self.assertIn("低于目标", "".join(result["reasons"]))
            with self.assertRaisesRegex(ValueError, "有变化"):
                app.run("tuneApply", dict(engine="larp", variant="nvidia", goal="60", changes={}))

    def test_history_preserves_legacy_time_splits_midnight_and_deduplicates(self):
        app = self.player()
        start = datetime(2026, 12, 10, 23, 50).astimezone()
        record = dict(kind="game", engine="larp", log="game-test.log", started=start.isoformat(),
                      ended=(start + timedelta(minutes=30)).isoformat(), planName="海岸")
        update_json(app.paths.local / "playtime.json", {"seconds": 4000})
        update_json(app.runtime.session_file, record)
        app.runtime._remember_playtime(record)
        app.runtime._remember_playtime(record)
        ledger = app.paths.player / "profile/ViceTrack/progresso.txt"
        atomic_bytes(ledger, b"100 " * 53 + b"90")
        self.assertEqual(career._achievements(app.paths), 53)
        atomic_bytes(ledger, b"100 " * 54)
        places = [dict(id="pier", group="collectibles"), dict(id="museum", group="cards")]
        atomic_bytes(app.world_map.folder / "places-v1.json", json.dumps(places).encode())
        update_json(app.world_map.folder / "progress.json", {"manual": {"museum": True}})
        view = app.run("career", {})
        self.assertEqual(view["time"]["seconds"], 5800)
        self.assertEqual(view["days"], {"2026-12-10": 600, "2026-12-11": 1200})
        self.assertEqual(view["modes"], [("海岸", 1800)])
        self.assertEqual(view["sessions"], 1)
        self.assertEqual(view["achievements"], 55)
        self.assertEqual(view["collection"], {"found": 1, "total": 2})
        log = app.paths.local / "logs/game-recovered.log"
        atomic_bytes(log, b"log")
        os.utime(log, (start.timestamp() + 42,) * 2)
        recovered = dict(kind="game", engine="larp", log=log.name, started=start.astimezone(timezone.utc).isoformat(),
                         status="running", pid=100001)
        update_json(app.runtime.session_file, dict(recovered, ended=None))
        self.assertEqual(app.run("career", {})["time"]["seconds"], 5842)
