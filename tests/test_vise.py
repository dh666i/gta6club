from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from bridge import Desktop
from launcher import florinida, play_plans, vise
from launcher.paths import Paths, atomic_bytes


@unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/vise/shared.zip").is_file(),
                     "Requires the optional VISE and Patrol test archives")
class ViseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = Paths.for_user(Path(__file__).resolve().parents[1], Path(tmp.name))
        atomic_bytes(self.paths.engine_config, b'{"selected":"larp","larpVariant":"nvidia"}')
        self.folder = self.paths.player_for_engine(*vise.SCOPE) / "bin"
        processes = patch("launcher.runtime._processes", return_value={})
        processes.start()
        self.addCleanup(processes.stop)

    def test_bridge_switches_share_home_preserve_progress_and_repair_files(self):
        app = Desktop(self.paths)
        with patch.object(app.first_run, "assert_ready"):
            for ident in vise.FLAGS:
                view = app.run("setMod", dict(id=ident, enabled=True, engine="larp"))
                item = next(row for row in view["items"] if row["id"] == ident)
                self.assertTrue(item["enabled"] and item["bundled"])
                self.assertIn("Home", item["shortcuts"])
        self.assertEqual(vise.selected(self.paths), set(vise.FLAGS))
        self.assertIn("Alt+U", app.keyboard_view(vise.SCOPE)["extensionHotkeys"])
        save = self.folder / "scripts/.data/leonida_patrol.json"
        atomic_bytes(save, b'{"xp":750}')
        main = self.folder / "scripts/leonida_patrol.luau"
        self.assertIn('bind_key("U", { alt = true })', main.read_text("utf8"))
        self.assertNotIn("Alt+P", main.read_text("utf8"))
        main.unlink()
        env = {}
        vise.prepare(self.paths, vise.SCOPE, env, story=True)
        self.assertTrue(main.is_file())
        self.assertEqual(set(env), {"GTA6CLUB_VISE", *vise.FLAGS.values()})
        vise.set_enabled(self.paths, vise.PATROL, False)
        self.assertFalse(main.exists())
        self.assertFalse((self.folder / "plugins/leonida_native.asi").exists())
        self.assertTrue((self.folder / vise.LOADER).is_file())
        vise.set_enabled(self.paths, vise.TIGHTS, False)
        vise.prepare(self.paths, vise.SCOPE, env, story=True)
        self.assertEqual(set(env), {"GTA6CLUB_VISE", "GTA6CLUB_MINIGUN"})
        vise.set_enabled(self.paths, vise.MINIGUN, False)
        self.assertEqual([p for p in self.folder.rglob("*") if p.is_file()], [save])
        self.assertEqual(save.read_bytes(), b'{"xp":750}')

    def test_slim_shared_download_reuse_and_offline_disable(self):
        from launcher import visual_packages
        root = self.paths.bundle
        paths = Paths.for_user(self.paths.local / "slim", self.paths.local.parent)
        atomic_bytes(paths.bundle / "component-defaults.json", b"[]")
        atomic_bytes(paths.bundle / "release-channel.json", b'{"url":"https://cnb.cool/chichi-ai/gta6-club/-/releases/latest"}')
        app = Desktop(paths)
        def fetch(_, archive, folder, report=None):
            key = next(k for k, v in vise.ASSETS.items() if v == archive.name)
            part = folder / "download.part"
            atomic_bytes(part, (root / vise.BUNDLE / key).read_bytes())
            return part
        with patch.object(visual_packages, "fetch_archive", side_effect=fetch) as network, \
                patch.object(app.components, "_idle"):
            app.prepare_visual_extension(vise.TIGHTS, "larp")
            ready = {r["id"]: r for r in vise.items(paths)}
            self.assertTrue(ready[vise.MINIGUN]["installed"])
            self.assertFalse(ready[vise.TIGHTS]["bundled"])
            self.assertEqual(ready[vise.PATROL]["downloadBytes"], vise.FILES["patrol.zip"]["bytes"])
            app.prepare_visual_extension(vise.PATROL, "larp")
            vise.set_enabled(paths, vise.PATROL, True)
            vise.set_enabled(paths, vise.TIGHTS, True)
            for key in vise.FILES:
                vise._bundle(paths, key).unlink()
            vise.set_enabled(paths, vise.PATROL, False)
            vise.set_enabled(paths, vise.TIGHTS, False)
            self.assertFalse((self.folder / vise.LOADER).exists())
            self.assertEqual(network.call_count, 2)

    def test_launch_isolation(self):
        vise.set_enabled(self.paths, vise.TIGHTS, True)
        env = {"GTA6CLUB_PATROL": "1"}
        vise.prepare(self.paths, vise.SCOPE, env, story=False)
        self.assertEqual(env, {"VISE_DISABLE_BOOTSTRAP": "1"})
        for scope in (("larp", "amd"), ("vodka", "nvidia"), ("darner", "windows"), ("kelvaroq", "windows")):
            env = {"GTA6CLUB_VISE": "1", "GTA6CLUB_MINIGUN": "1"}
            vise.prepare(self.paths, scope, env, story=True)
            self.assertEqual(env, {})
        self.assertEqual(vise.selected(self.paths), {vise.TIGHTS})

    def test_legwear_checks_character_replacement_and_resets_on_next_session(self):
        from launcher import protagonist_swap
        vise.set_enabled(self.paths, vise.TIGHTS, True)
        protagonist_swap.set_enabled(self.paths, True)
        env = {}
        vise.prepare(self.paths, vise.SCOPE, env, story=True)
        self.assertEqual(env["GTA6CLUB_MANDY"], "1")
        self.assertIn("曼迪",next(r for r in vise.items(self.paths) if r["id"]==vise.TIGHTS)["description"])
        protagonist_swap.set_enabled(self.paths, False)
        vise.prepare(self.paths, vise.SCOPE, env, story=True)
        self.assertNotIn("GTA6CLUB_MANDY", env)
        self.assertEqual(env["GTA6CLUB_TIGHTS"],"1")

    def test_legwear_menu_matches_the_shipped_plugin(self):
        bundle = self.paths.bundle / vise.BUNDLE
        with ZipFile(bundle / "source.zip") as source, ZipFile(bundle / "shared.zip") as binaries:
            code = source.read("vise/club.patch").decode()
            binary = binaries.read("plugins/vise-menu.asi")
            for title in ("维姬渔网长袜", "黑色渔网丝袜", "训练裤 · 黑金", "丝袜与紧身裤"):
                self.assertIn(title,code)
                self.assertIn(title.encode(),binary)
            self.assertIn("0x18B3299A", code)
            self.assertIn("0x5D61BA5B", code)
            self.assertIn("GTA6CLUB_MANDY",code)

    def test_manual_files_foreign_loader_and_rollback(self):
        loader = self.folder / vise.LOADER
        atomic_bytes(loader, b"personal")
        with self.assertRaisesRegex(ValueError, vise.LOADER):
            vise.set_enabled(self.paths, vise.MINIGUN, True)
        self.assertEqual(loader.read_bytes(), b"personal")
        loader.unlink()
        with patch("launcher.settings.atomic_bytes", side_effect=lambda path, data:
                   self.fail_write(path, data, loader)), self.assertRaises(OSError):
            vise.set_enabled(self.paths, vise.TIGHTS, True)
        self.assertFalse(any(p.is_file() for p in self.folder.rglob("*")))
        self.assertFalse(vise.selected(self.paths))
        vise.set_enabled(self.paths, vise.TIGHTS, True)
        ini = self.folder / "vise.ini"
        ini.write_bytes(b"manual settings")
        vise.set_enabled(self.paths, vise.TIGHTS, False)
        self.assertEqual(ini.read_bytes(), b"manual settings")
        self.assertFalse(loader.exists())

    @staticmethod
    def fail_write(path, data, loader):
        if path == loader:
            raise OSError("locked")
        atomic_bytes(path, data)

    def test_patrol_exclusivity_and_wrong_build(self):
        florinida.set_enabled(self.paths, True)
        with self.assertRaisesRegex(ValueError, "Florinida"):
            vise.set_enabled(self.paths, vise.PATROL, True)
        florinida.set_enabled(self.paths, False)
        vise.set_enabled(self.paths, vise.PATROL, True)
        with self.assertRaisesRegex(ValueError, "莱奥尼达"):
            florinida.set_enabled(self.paths, True)
        with self.assertRaisesRegex(ValueError, "巡警"):
            play_plans.validate(dict(format=play_plans.FORMAT, name="test", engine="larp", variant="nvidia",
                                     mods={vise.PATROL: True, florinida.ID: True}))
        with patch("launcher.health.identity", return_value={"version": "2.0.0.0"}):
            with self.assertRaisesRegex(ValueError, "1.0.2.1"):
                vise.prepare(self.paths, vise.SCOPE, {}, story=True)
            vise.set_enabled(self.paths, vise.PATROL, False)

    def test_shipped_archives_match_localized_sources(self):
        bundle = self.paths.bundle / vise.BUNDLE
        with ZipFile(bundle / "patrol.zip") as patrol, ZipFile(bundle / "source.zip") as source:
            for name in patrol.namelist():
                self.assertNotIn(".data/", name)
                if name.endswith(".luau") and "leonida_patrol" in name:
                    self.assertEqual(source.read("leonida-patrol/" + name), patrol.read(name))
            self.assertIn("巡警 · 地点", patrol.read("scripts/lib/leonida_patrol_menu.luau").decode())
            self.assertIn("你要去哪儿？", patrol.read("scripts/lib/leonida_patrol_talk.luau").decode())
            self.assertIn('r.license == "Valid"', patrol.read("scripts/lib/leonida_patrol_checks.luau").decode())
            for name in ("scripts/lib/ui_kit_draw.luau", "scripts/lib/ui_kit_atlas.png"):
                self.assertEqual(source.read("vise/" + name), patrol.read(name))
            glyphs = patrol.read("scripts/lib/ui_kit_draw.luau").decode()
            for ch in "商店警员拦截搭档出警":
                self.assertIn(f"[{ord(ch)}] =",glyphs)
            self.assertIn("GTA6CLUB_TIGHTS", source.read("vise/club.patch").decode())

