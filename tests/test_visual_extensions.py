import hashlib
import io
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from bridge import Desktop
from launcher import button_icons as icons, component_store as store, dlss5, visual_packages, work_input, xess_cuda as cuda
from launcher.paths import Paths, atomic_bytes, read_json, update_json
from launcher.runtime import Runtime, TITLE_EXE


class VisualExtensionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = Paths.for_user(base / "app", base / "user")
        self.bin = self.paths.player_for_engine("larp", "nvidia") / "bin"
        self.scope = ("larp", "nvidia")
        self.view = {"stickLayout": "native", "scenes": [{"id":"global", "bindings":[
            dict(key="sprint",value="Space"), dict(key="move_up",value="W"),
            dict(key="move_down",value="S"), dict(key="cover",value="Q"), dict(key="menu",value="Esc"),
            dict(key="shoot_key",value="X"), dict(key="right_stick_drag",value="R, Mouse5")]}]}

    def test_dlss5_uses_previous_model_and_downloads_only_missing_files_once(self):
        def package(name, data):
            spec = (len(data), hashlib.sha256(data).hexdigest())
            return visual_packages.Package("https://example.org/" + name + ".zip", 0, "", {name: spec})

        model = package("nvngx_dlssnr.dll", b"old model")
        plugin = package("renodx-dlss5.addon64", b"downloaded plugin")
        atomic_bytes(self.paths.bundle / "component-defaults.json", b"[]")
        previous = self.paths.local / "app/0.5.6-0123456789abcdef/runtime/Extensions/dlss5" / dlss5.VERSION
        atomic_bytes(previous / "nvngx_dlssnr.dll", b"old model")
        download = self.paths.local / "plugin.zip"
        with ZipFile(download, "w") as archive:
            archive.writestr("renodx-dlss5.addon64", b"downloaded plugin")
        with patch.object(dlss5, "PROVIDERS", (model, plugin)), patch.object(visual_packages, "fetch_archive", return_value=download) as fetch:
            dlss5.install(self.paths)
            dlss5.install(self.paths)
        self.assertEqual([call.args[1] for call in fetch.call_args_list], [plugin])
        self.assertTrue(visual_packages.complete(dlss5.root(self.paths), {**model.files, **plugin.files}))

    def test_icons_regenerate_only_after_changes_and_restore_original_files(self):
        atomic_bytes(self.bin / "dxgi.dll", b"previous artwork")
        provider = self.paths.bundle / "art"
        atomic_bytes(provider / "button-icons-dxgi.dll", b"verified provider")
        with patch.object(icons, "files", return_value=provider), patch.object(icons, "render", side_effect=lambda _, caps:store.canonical(caps)) as render:
            def apply():
                icons.apply(self.paths, self.scope, self.bin, self.view, True)
            apply()
            apply()
            self.assertEqual(render.call_count, 1)
            art = self.bin / "larp-button-icons.art"
            caps = read_json(art, {})
            self.assertEqual(len(caps), 38)
            self.assertEqual([caps[k] for k in ("30", "21", "22", "23", "24", "38", "37")],
                             [["Space"], ["I"], ["K"], ["J"], ["L"], ["Esc"], ["Mouse1"]])
            record = icons.record_path(self.paths, self.scope)
            legacy = read_json(record, {})
            del legacy["artRevision"]
            atomic_bytes(record, store.canonical(legacy))
            apply()
            apply()
            self.assertEqual(render.call_count, 2)
            self.assertEqual(read_json(record, {})["artRevision"], icons.ART_REVISION)
            self.view["scenes"][0]["bindings"][0]["value"] = "Num8"
            before = art.read_bytes()
            apply()
            self.assertNotEqual(before, art.read_bytes())
            self.assertEqual(read_json(art, {})["30"], ["Num8"])
            managed = art.read_bytes()
            atomic_bytes(art,b"outside edit")
            with self.assertRaisesRegex(ValueError,"其他程序"):
                icons.apply(self.paths,self.scope,self.bin,{},False)
            atomic_bytes(art, managed)
            icons.apply(self.paths, self.scope, self.bin, {}, False)
            self.assertEqual([f.name for f in self.bin.iterdir()], ["dxgi.dll"])
            self.assertEqual((self.bin / "dxgi.dll").read_bytes(), b"previous artwork")

    def test_larger_prompt_shapes_fit_the_native_pack_and_keep_long_labels_distinct(self):
        provider = self.paths.storage.parent / "art"
        provider.mkdir(parents=True)
        with ZipFile(provider / "kenney-input-prompts.zip", "w"):
            pass
        caps = {n:[] for n in icons.keycaps(self.view)}
        caps.update({16:["LEFT_SHIFT"], 17:["W","A","S","D"], 18:["W","S"], 21:["I"], 22:["J"],
                     25:["RShift"], 30:["Space"], 36:["Num8"], 38:["Esc"], 39:["ScrollLock"]})
        data = icons.render(provider, caps)
        stream = io.BytesIO(data)
        self.assertEqual(stream.read(12), b"GTAICN03" + struct.pack("<I",38))
        glyphs = {}
        for _ in range(38):
            ident, count = struct.unpack("<2H", stream.read(4))
            self.assertNotIn(ident, glyphs)
            self.assertEqual(count, 2)
            glyphs[ident] = []
            for _ in range(count):
                _, size = struct.unpack("<4sI", stream.read(8))
                self.assertLessEqual(size, 4096)
                rects = list(struct.iter_unpack("<4H", stream.read(size * 8)))
                self.assertTrue(all(0 <= l < r <= 1280 and 0 <= t < b <= 1280 for l,t,r,b in rects))
                glyphs[ident].append(rects)
        self.assertFalse(stream.read())
        self.assertEqual(set(glyphs), set(caps))
        self.assertEqual(glyphs[4], [[], []])
        self.assertTrue(all(glyphs[key][1] for key in caps if caps[key]))
        self.assertNotEqual(glyphs[16], glyphs[25])
        self.assertNotEqual(glyphs[17], glyphs[18])
        self.assertNotEqual(glyphs[21], glyphs[22])
        for n in (21, 30, 38):
            rects = glyphs[n][0]
            self.assertGreaterEqual(max(r for _,_,r,_ in rects) - min(l for l,_,_,_ in rects), 1000)
            self.assertTrue(any(coord % 20 for rect in rects for coord in rect))
        self.assertEqual(icons._label("0x41"), "A")
        self.assertEqual(icons._label("XButton2"), "Mouse5")
        self.assertEqual(icons._label("0x0E"), "WheelUp")

    def test_standard_launch_both_plugins_keep_player_bindings_and_cache(self):
        runtime = Runtime(self.paths)
        atomic_bytes(self.paths.bundle / TITLE_EXE, b"fixture")
        atomic_bytes(self.paths.bundle / "MicrosoftGame.config", b"fixture")
        update_json(self.paths.config_json, {"game_dir":str(self.paths.bundle)})
        update_json(self.paths.settings_json, {"upscaler":"off","frame_generation":"off","console":"series-s"})
        state = dict(available=True, installed=True, enabled=True, multiplier="4x")
        with patch.object(runtime, "_sdk", return_value=self.bin), patch.object(cuda, "item", return_value=state), \
             patch.object(dlss5, "item", return_value=state), patch("launcher.gpu.preferred_larp_variant", return_value="nvidia"):
            normal = runtime.plan()
            update_json(cuda.prefs(self.paths), {"enabled":True})
            update_json(dlss5.prefs(self.paths), {"enabled":True})
            plan = runtime.plan()
            env = plan["envOverrides"]
            self.assertEqual((plan["exe"], plan["cwd"], plan["args"]), (normal["exe"], normal["cwd"], normal["args"]))
            for name in ("LARP_DATA_DIR", "LARP_CACHE_DIR", "LARP_CONTROLS_INI", "LOCALAPPDATA"):
                self.assertEqual(env[name], normal["envOverrides"][name])
            self.assertEqual((env["LARP_FG_BACKEND"],env["LARP_FRAME_GENERATION"],env["LARP_UPSCALER"]),("streamline","4x","dlss"))
            self.assertEqual(env["LARP_MFG_UNLOCKER_DLL"], str(cuda.root(self.paths) / "version.dll"))
            self.assertEqual(env["RESHADE_BASE_PATH_OVERRIDE"], str(dlss5.root(self.paths)))
            for other in (runtime.plan(native=True), runtime.plan(precompile=True)):
                self.assertNotIn("RESHADE_BASE_PATH_OVERRIDE", other["envOverrides"])
                self.assertNotIn("LARP_MFG_UNLOCKER_DLL", other["envOverrides"])
            update_json(cuda.prefs(self.paths), {"enabled":False})
            self.assertNotIn("LARP_MFG_UNLOCKER_DLL",runtime.plan()["envOverrides"])
            self.assertIn("RESHADE_BASE_PATH_OVERRIDE",runtime.plan()["envOverrides"])
            update_json(dlss5.prefs(self.paths), {"enabled":False})
            self.assertEqual(runtime.plan(), normal)

    def test_cuda_configuration_passes_generated_frame_count_to_provider(self):
        target = cuda.root(self.paths) / "dlssg_sm86.ini"
        atomic_bytes(target, b"[Other]\r\nExisting=1\r\n")
        for multiplier in cuda.MULTIPLIERS:
            cuda.configure(self.paths, multiplier)
            values = cuda._Ini(target.read_bytes()).values()
            self.assertEqual(values["framegeneration","maxgeneratedframes"], str(int(multiplier[0])-1))
            self.assertEqual(values["framegeneration","engine"], "XeSS")
            self.assertEqual(values["other","existing"], "1")
        with self.assertRaises(ValueError):
            cuda.configure(self.paths, "6x")

    def test_cuda_ignores_short_hitches_menu_drains_and_unrelated_sessions(self):
        log = self.paths.local / "logs/game-test.log"
        session = dict(kind="game", renderer=cuda.ID, log=str(log))
        timeout = b"streamline: Worker thread 'nv.sl.dlss_g.thread.pacer' timed out\n"
        atomic_bytes(log, b"streamline: Frame rate over 100.00ms, reseting frame timer\n"
                          b"streamline: CPU pacer is skipping the frame because of timeout.\n"
                          b"frame generation: 60 successful swap-chain presents/sec, including 0 generated frames/sec\n"
                          b"Streamline: DLSS Frame Generation switched on=false times=1 code=0\n" + timeout)
        self.assertIsNone(cuda.diagnose(self.paths, session))
        atomic_bytes(log, timeout)
        self.assertEqual(cuda.diagnose(self.paths, session), "帧输出等待超时")
        for override in (dict(renderer="dlss"), dict(kind="precompile"), dict(multiplayer={"name":"LAN"})):
            self.assertIsNone(cuda.diagnose(self.paths, dict(session, **override)))

    def test_cuda_clears_warning_after_output_or_a_successful_switch(self):
        log = self.paths.local / "logs/game-test.log"
        session = dict(kind="game", renderer=cuda.ID, log=str(log))
        issue = b"Streamline: DLSS Frame Generation is on, but no generated frame was shown: presents=600\n"
        atomic_bytes(log, issue + b"Streamline: DLSS Frame Generation switched on=true code=10\n")
        self.assertEqual(cuda.diagnose(self.paths, session), "持续未检测到生成帧")
        for line in (b"frame generation: 95.1 successful swap-chain presents/sec, including 66 generated frames/sec",
                     b"Streamline frame generation: 103 presents (1.00 per title frame), 103 tagged, 0 without inputs, 412 frames shown by DLSS-G",
                     b"Streamline: DLSS Frame Generation switched on=true times=4 \x1b[3mcode\x1b[0m=0"):
            atomic_bytes(log, issue + line)
            self.assertIsNone(cuda.diagnose(self.paths, session))

    def test_cuda_auto_recovers_only_the_affected_release_and_keeps_the_multiplier(self):
        log = self.paths.local / "logs/game-test.log"
        atomic_bytes(log, b"streamline: Pacer flush has timed out\n")
        session = dict(kind="game", renderer=cuda.ID, log=str(log), **cuda.configure(self.paths, "4x", remember=True))
        ini = cuda.root(self.paths) / "dlssg_sm86.ini"
        self.assertEqual(cuda._Ini(ini.read_bytes()).values()["xessfg", "flowresolution"], "CoarseAt4K")
        cuda.remember_issue(self.paths, session)
        self.assertTrue(cuda.configure(self.paths, "4x")["xessReduced"])
        values = cuda._Ini(ini.read_bytes()).values()
        self.assertEqual(values["xessfg", "mode"], "Performance")
        self.assertEqual(values["xessfg", "flowresolution"], "Coarse")
        self.assertEqual(values["xessfg", "usehudless"], "0")
        self.assertEqual(values["framegeneration", "maxgeneratedframes"], "3")
        state = read_json(cuda.prefs(self.paths), {})
        self.assertEqual(state["multiplier"], "4x")
        self.assertFalse(cuda._profile(state, "0.4.4")[1])
        options = cuda.environment(self.paths, dict(installed=True, available=True, multiplier="4x", reduced=True),
                                   dict(LARP_STREAMLINE_DIR="sl", LARP_DLSS_PATH="dlss"))
        self.assertEqual(options["LARP_FG_HUDLESS"], "0")
        self.assertEqual(options["LARP_FRAME_GENERATION"], "4x")
        self.assertFalse(cuda.configure(self.paths, "4x", profile="auto")["xessReduced"])

    def test_cuda_manual_choice_wins_and_old_providers_avoid_new_ini_options(self):
        log = self.paths.local / "logs/game-test.log"
        atomic_bytes(log, b"streamline: Pacer flush has timed out\n")
        session = dict(kind="game", renderer=cuda.ID, log=str(log), **cuda.configure(self.paths, "3x", profile="quality"))
        cuda.remember_issue(self.paths, session)
        self.assertNotIn("recoveryVersion", read_json(cuda.prefs(self.paths), {}))
        ini = cuda.root(self.paths) / "dlssg_sm86.ini"
        self.assertEqual(cuda._Ini(ini.read_bytes()).values()["xessfg", "flowresolution"], "Middle")
        for version, flow, hud in (("0.4.0", "Middle", "1"), ("0.4.1", "CoarseAt4K", "Auto")):
            with patch.object(cuda, "VERSION", version):
                target = cuda.root(self.paths) / "dlssg_sm86.ini"
                atomic_bytes(target, ini.read_bytes())
                cuda.configure(self.paths, "3x", profile="auto")
                values = cuda._Ini(target.read_bytes()).values()
                self.assertNotIn(("xessfg", "mode"), values)
                self.assertEqual(values["xessfg", "flowresolution"], flow)
                self.assertEqual(values["xessfg", "usehudless"], hud)
                cuda.configure(self.paths, "3x", profile="stable")
                self.assertNotIn(("xessfg", "mode"), cuda._Ini(target.read_bytes()).values())

    def test_dlss5_and_keyboard_proxy_are_independent_in_both_orders(self):
        spec = (3, hashlib.sha256(b"dll").hexdigest())
        payload = dlss5.root(self.paths)
        atomic_bytes(payload / "ReShade64.dll", b"dll")
        atomic_bytes(self.bin / "dxgi.dll", b"another provider")
        art = self.paths.bundle / "art"
        atomic_bytes(art / "button-icons-dxgi.dll", b"keyboard proxy")
        loader = self.bin / "mods" / dlss5.LOADER
        def nr(on):
            dlss5.deploy(self.paths, self.bin, on, preference=on)
        def keys(on):
            icons.apply(self.paths, self.scope, self.bin, self.view, on)
        with patch.object(dlss5, "FILES", {"ReShade64.dll":spec}), patch.object(icons, "files", return_value=art), \
             patch.object(icons, "render", return_value=b"caps"):
            keys(True)
            nr(True)
            self.assertEqual(loader.read_bytes(), b"dll")
            keys(False)
            self.assertEqual(loader.read_bytes(), b"dll")
            nr(False)
            nr(True)
            keys(True)
            dlss5.deploy(self.paths, self.bin, False)  # Native/precompile temporarily detaches.
            self.assertTrue(read_json(dlss5.prefs(self.paths), {})["enabled"])
            self.assertFalse(loader.exists())
            dlss5.deploy(self.paths, self.bin, True)
            nr(False)
            self.assertEqual((self.bin / "dxgi.dll").read_bytes(), b"keyboard proxy")
            keys(False)
            self.assertEqual((self.bin / "dxgi.dll").read_bytes(), b"another provider")
            self.assertEqual(set(dlss5.hotkeys(self.paths)), {"Ctrl+Home","Pause"})
            atomic_bytes(loader, b"third-party")
            with self.assertRaisesRegex(ValueError, "同名"):
                nr(True)
            self.assertEqual(loader.read_bytes(), b"third-party")

    def test_incomplete_and_corrupt_offline_packs_cannot_be_activated(self):
        dest = self.paths.local / "pkg"
        other = self.paths.bundle / "addon.zip"
        other.parent.mkdir(parents=True)
        specs = {n:(len(n),hashlib.sha256(n.encode()).hexdigest()) for n in ["a.dll","b.dll"]}
        package = visual_packages.Package("https://example.com/addon.zip", 1, "", specs)
        for second in (None, b"wrong"):
            with ZipFile(other, "w") as z:
                z.writestr("a.dll", b"a.dll")
                if second is not None:
                    z.writestr("b.dll", second)
            with self.assertRaises(ValueError):
                visual_packages.install(self.paths,dest,[package],source=other)
            self.assertFalse((dest / "a.dll").exists())

    def test_home_hotkeys_and_vehicle_help_follow_the_engine_and_live_keys(self):
        keys = {"extensionHotkeys":{"F4":"GHST 菜单", "T":"巡警电台"}}
        def shortcuts(engine, ready):
            return [r["key"] for r in Desktop.home_hotkeys(engine, keys, {"trainerReady":ready})]
        self.assertEqual(shortcuts("larp", True), ["F9","F10","F4","T"])
        self.assertNotIn("F4",shortcuts("vodka", False))
        self.assertIn("F6",shortcuts("vodka", True))
        work_input.scene_views(self.view)
        scenes = {s["id"]:s["bindings"] for s in self.view["scenes"]}
        self.assertEqual([r["value"] for r in scenes["work"][:3]], ["W","S","Q"])
        self.assertEqual(scenes["fishing"][0]["bindingScene"],"global")
