from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from launcher import character_pack as old, component_store as store, florinida, mod_archives, protagonist_swap as swap
from launcher.component_updates import ComponentUpdates
from launcher.mods import Mods
from launcher.offline_pack import FORMAT, _asset, _index
from launcher.paths import Paths, atomic_bytes

ROOT = Path(__file__).resolve().parents[1]


class CharacterPackTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.paths = Paths.for_user(ROOT, self.work)
        atomic_bytes(self.paths.engine_config, store.canonical({"selected": "larp", "larpVariant": "nvidia"}))
        self.live = self.paths.player_for_engine(*swap.SCOPE) / "mods"
        self.current = self.paths.player_for_engine(*swap.SCOPE) / "bin/mods"
        for name in ("launcher.gpu.preferred_larp_variant", "launcher.runtime._processes"):
            mocked = patch(name, return_value="nvidia" if name.endswith("variant") else {})
            mocked.start()
            self.addCleanup(mocked.stop)

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_switch_and_launch_prepare_preserve_game_edited_ini(self):
        self.assertFalse(swap.enabled(self.paths))
        swap.set_enabled(self.paths, True)
        self.assertTrue(Mods(self.paths).should_load())
        self.assertTrue(store.matches(self.current / swap.DLL, swap.FILES[swap.DLL]))
        self.assertTrue(store.matches(self.current / swap.INI, swap.FILES[swap.INI]))
        self.assertIn("lucia = mandy", (self.current / swap.INI).read_text())
        mine = "lucia = mandy\nwardrobe = off\n"
        (self.current / swap.INI).write_text(mine)
        (self.current / swap.DLL).unlink()
        swap.prepare(self.paths)
        self.assertTrue((self.current / swap.DLL).exists())
        self.assertFalse(any(r["name"] == swap.DLL for r in Mods(self.paths).list()["items"]))
        self.assertTrue(swap.item(self.paths, swap.SCOPE)["enabled"])
        swap.set_enabled(self.paths, False)
        swap.prepare(self.paths)
        self.assertFalse((self.current / swap.DLL).exists())
        self.assertFalse(Mods(self.paths).should_load())
        swap.set_enabled(self.paths, True)
        self.assertEqual((self.current / swap.INI).read_text(), mine)

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_mandy_is_one_way_and_migrates_old_club_defaults_without_network(self):
        ini = self.current / swap.INI
        swap.set_enabled(self.paths, True)
        self.assertEqual(ini.read_bytes(), swap.DEFAULT)
        settings = dict(line.split(" = ") for line in ini.read_text().splitlines())
        self.assertEqual(settings, dict(mod="on", lucia="mandy", jason="jason", wardrobe="off",
                                        lucia_clothes="off", swap_places="off"))
        ini.write_bytes(b"mod = on\r\nlucia = mandy\r\njason = jason\r\nwardrobe = on\r\n")
        self.assertTrue(store.matches(ini,swap.OLD_DEFAULT_INI))
        with patch.object(swap.optional_assets, "folder", side_effect=AssertionError):
            swap.prepare(self.paths)
        self.assertEqual(ini.read_bytes(), swap.DEFAULT)

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_game_written_mandy_defaults_keep_flags_backup_and_custom_looks(self):
        ini = self.current / swap.INI
        swap.set_enabled(self.paths, True)
        defaults = (b"; The Protagonist Swap mod, Mandy-only build (no menu).\r\nmod = on\r\nlucia = mandy\r\n"
                    b"lucia_look = 0\r\nwardrobe = on\r\nlucia_clothes = on\r\njason = jason\r\n"
                    b"swap_places = on\r\nlucia_was_swapped = yes\r\njason_was_swapped = no\r\n")
        custom = defaults.replace(b"look = 0",b"look = 3")
        ini.write_bytes(custom)
        swap.prepare(self.paths)
        self.assertEqual(ini.read_bytes(), custom)
        ini.write_bytes(defaults)
        swap.prepare(self.paths)
        self.assertEqual((self.current / (swap.INI+".pre-064")).read_bytes(), defaults)
        self.assertIn("lucia_was_swapped = yes", ini.read_text())
        self.assertIn("swap_places = off", ini.read_text())
        self.assertIn("lucia_clothes = off", ini.read_text())
        ini.write_bytes(defaults)
        swap.prepare(self.paths)
        self.assertEqual(ini.read_bytes(),defaults)

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_disable_keeps_restore_for_saved_mandy_outfits_until_confirmed(self):
        swap.set_enabled(self.paths, True)
        ini = self.current / swap.INI
        before = swap.DEFAULT + b"lucia_look = 4\r\nlucia_was_swapped = yes\r\njason_was_swapped = no\r\n"
        ini.write_bytes(before)
        save = self.paths.saves / "SARC0001/v7/0"
        atomic_bytes(save, b"player")
        swap.set_enabled(self.paths, False)
        swap.prepare(self.paths)
        self.assertEqual(ini.read_bytes(), before.replace(b"mod = on", b"mod = off"))
        self.assertFalse(swap.enabled(self.paths))
        self.assertTrue(swap.item(self.paths, swap.SCOPE)["restoring"])
        self.assertTrue(Mods(self.paths).should_load())
        self.assertFalse(any(i["name"] == swap.DLL for i in Mods(self.paths).list()["items"]))
        self.assertEqual((self.current / (swap.INI + ".pre-restore")).read_bytes(), before)
        swap.set_enabled(self.paths, False, restore=False)
        swap.prepare(self.paths)
        self.assertFalse((self.current / swap.DLL).exists())
        self.assertFalse(Mods(self.paths).should_load())
        self.assertFalse(swap.recovering(self.paths))
        swap.set_enabled(self.paths, True)
        self.assertEqual(ini.read_bytes(), before)
        self.assertEqual(save.read_bytes(), b"player")

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_pre065_disabled_user_rejoins_in_restore_only_without_reactivating_swap(self):
        swap.save_preference(self.paths, False)
        ini = self.current / swap.INI
        atomic_bytes(ini, swap.DEFAULT + b"lucia_was_swapped = yes\r\n")
        self.assertFalse((self.current / swap.DLL).exists())
        self.assertTrue(swap.recovering(self.paths))
        swap.prepare(self.paths)
        self.assertTrue(store.matches(self.current / swap.DLL, swap.FILES[swap.DLL]))
        self.assertIn(b"mod = off", ini.read_bytes())
        self.assertFalse(swap.enabled(self.paths))

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_manual_repair_works_without_flags_and_does_not_replace_another_mod(self):
        from bridge import Desktop
        app = Desktop(self.paths)
        with patch.object(app.first_run, "assert_ready"):
            view = app.run("restoreLucia", dict(engine="larp", active=True))
            self.assertTrue(next(m for m in view["items"] if m["id"] == swap.ID)["restoring"])
            ini = (self.current / swap.INI).read_bytes()
            self.assertIn(b"mod = off", ini)
            self.assertIn(b"lucia_was_swapped = yes", ini)
            app.run("restoreLucia", dict(engine="larp", active=False))
            other = self.current / swap.DLL
            other.write_bytes(b"unrelated")
            with self.assertRaises(ValueError):
                app.run("restoreLucia", dict(engine="larp", active=True))
            self.assertFalse(swap.recovering(self.paths))
            self.assertEqual(other.read_bytes(), b"unrelated")

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_menu_upgrade_only_retires_reviewed_dll_and_uses_separate_settings(self):
        old_dll = swap.old_menu(self.paths)
        atomic_bytes(old_dll, b"player")
        atomic_bytes(self.live / swap.INI, b"lucia = other")
        ComponentUpdates(self.paths)
        self.assertEqual(old_dll.read_bytes(), b"player")
        self.assertFalse(swap.item(self.paths, swap.SCOPE)["canToggle"])
        atomic_bytes(old_dll, b"old")
        with patch.dict(swap.OLD_FILE, bytes=3, sha256=sha256(b"old").hexdigest()):
            ComponentUpdates(self.paths)
            self.assertFalse(old_dll.exists())
            self.assertTrue(swap.enabled(self.paths))
            swap.prepare(self.paths)
        self.assertIn("lucia = mandy", (self.current / swap.INI).read_text())
        self.assertEqual((self.live / swap.INI).read_bytes(), b"lucia = other")
        self.assertEqual({p.name for p in self.current.iterdir()}, {swap.DLL, swap.INI})

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/florinida/Florinida FR.dll").is_file(),
                         "Requires the optional runtime/Extensions/florinida/Florinida FR.dll fixture")
    def test_patrol_switch_reuses_host_and_keeps_player_bindings(self):
        from bridge import Desktop
        shell = Desktop(self.paths)
        with patch.object(shell.first_run, "assert_ready"):
            view = shell.run("setMod", dict(id=florinida.ID, engine="larp", enabled=True))
            self.assertIsNone(view["tenEight"])
            self.assertTrue(next(m for m in view["items"] if m["id"] == florinida.ID)["enabled"])
            self.assertFalse(any(m["name"] == florinida.DLL for m in view["items"]))
            for name, spec in florinida.FILES.items():
                self.assertTrue(store.matches(self.live / name, spec))
            self.assertTrue(shell.mods.should_load())
            settings = self.live / "Florinida FR.ini"
            settings.write_bytes(b"custom hotkeys")
            (self.live / florinida.HUD).unlink()
            florinida.prepare(self.paths)
            self.assertTrue((self.live / florinida.HUD).is_file())
            shell.run("setMod", dict(id=florinida.ID, engine="larp", enabled=False))
            self.assertTrue((self.live / "ViceHook.dll").is_file())
            self.assertEqual(settings.read_bytes(), b"custom hotkeys")
            self.assertFalse((self.live / florinida.DLL).exists())
            self.assertFalse((self.live / florinida.HUD).exists())
            self.assertFalse(shell.mods.should_load())

    def test_conflicts_and_interrupted_first_install_leave_user_files(self):
        atomic_bytes(self.live / "Mandy.asi", b"manual")
        self.assertFalse(swap.item(self.paths, swap.SCOPE)["canToggle"])
        with self.assertRaisesRegex(ValueError, "Mandy.asi"):
            swap.set_enabled(self.paths, True)
        self.assertFalse(swap.preference(self.paths).exists())
        (self.live / "Mandy.asi").unlink()
        atomic_bytes(self.live / swap.INI, b"original settings")
        with patch.object(swap, "_apply", side_effect=OSError("locked")), self.assertRaises(OSError):
            swap.set_enabled(self.paths, True)
        self.assertFalse(swap.preference(self.paths).exists())
        atomic_bytes(self.live / swap.DLL, b"other version")
        with self.assertRaisesRegex(ValueError, swap.DLL):
            swap.set_enabled(self.paths, True)
        swap.set_enabled(self.paths, False)
        self.assertEqual((self.live / swap.INI).read_bytes(), b"original settings")
        self.assertEqual((self.live / swap.DLL).read_bytes(), b"other version")

    def legacy(self, enabled=True, pending=None):
        self.binary = {name: name.encode() for name in old._PLUGIN_FILES}
        specs = {("mods/" + name).lower(): (len(data), sha256(data).hexdigest()) for name, data in self.binary.items()}
        mocked = patch.dict(old._MEMBERS, specs)
        mocked.start()
        self.addCleanup(mocked.stop)
        owned = {}
        for name, data in self.binary.items():
            file = self.live / name
            atomic_bytes(file, data)
            if name != "ViceHook.dll":
                info = file.stat()
                owned[name] = [info.st_dev, info.st_ino]
        self.legacy_state = dict(enabled=enabled, pending=pending, version="test", owned=owned, folders=["everyone-is-mandy"])
        atomic_bytes(old.legacy_record(self.paths), store.canonical(self.legacy_state))

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/Extensions/mandy-love/mandy-love.dll").is_file(),
                         "Requires the optional runtime/Extensions/mandy-love/mandy-love.dll fixture")
    def test_startup_retires_only_owned_files_and_carries_enablement(self):
        self.legacy()
        state = {"items": {old.LEGACY_ID: {"active": "base"}, "ghst": {"active": "base"}}}
        store.save_choices(self.paths, state)
        ComponentUpdates(self.paths)
        self.assertTrue(swap.enabled(self.paths))
        self.assertFalse(old.legacy_record(self.paths).exists())
        self.assertEqual(store.choices(self.paths), {"items": {"ghst": {"active": "base"}}})
        self.assertEqual((self.live / "ViceHook.dll").read_bytes(), self.binary["ViceHook.dll"])
        self.assertFalse(any((self.live / name).exists() for name in old.CONFLICT_FILES))
        swap.prepare(self.paths)
        self.assertTrue(store.matches(self.current / swap.DLL, swap.FILES[swap.DLL]))

    def test_pending_release_switch_recognizes_dll_published_before_interruption(self):
        self.legacy()
        name = "Mandy.asi"
        data = b"downloaded replacement"
        file = self.live / name
        atomic_bytes(file, data)
        info = file.stat()
        self.legacy_state["replacing"] = {name: [info.st_dev, info.st_ino]}
        atomic_bytes(old.legacy_record(self.paths), store.canonical(self.legacy_state))
        selected = {"id": old.LEGACY_ID, "files": {"mods/" + name: {"bytes":len(data), "sha256":sha256(data).hexdigest()}}}
        token = sha256(store.canonical(selected)).hexdigest()
        atomic_bytes(store.base_dir(self.paths) / old.LEGACY_ID / token / "manifest.json", store.canonical(selected))
        store.save_choices(self.paths, {"pending":{"id":old.LEGACY_ID, "old":"base", "new":token}})
        ComponentUpdates(self.paths)
        self.assertFalse(file.exists())
        self.assertFalse(store.choices(self.paths).get("pending"))
        self.assertTrue(swap.enabled(self.paths))

    def test_modified_old_file_and_in_progress_disable(self):
        self.legacy(pending="disable")
        file = self.live / "Mandy.asi"
        file.write_bytes(b"player edited")
        ComponentUpdates(self.paths)
        self.assertEqual(file.read_bytes(), b"player edited")
        self.assertFalse(swap.enabled(self.paths))
        self.assertIn(str(file), swap.item(self.paths, swap.SCOPE)["description"])

    def test_legacy_migration_waits_until_game_exit(self):
        from bridge import Desktop
        self.legacy(pending="enable", enabled=False)
        with patch("launcher.component_updates.game_running", return_value=True):
            shell = Desktop(self.paths)
        self.assertTrue(old.legacy_record(self.paths).exists())
        shell.mods_view()
        self.assertFalse(old.legacy_record(self.paths).exists())
        self.assertTrue(swap.enabled(self.paths))

    def test_retired_plugin_in_old_offline_pack_preserves_other_components(self):
        rows = [dict(id=ident, version="v1", bytes=1, sha256=sha256(b"x").hexdigest()) for ident in (old.LEGACY_ID, "ghst")]
        for subset in (rows, rows[:1]):
            with ZipFile(self.work / "legacy.clubpack", "w") as archive:
                archive.writestr("manifest.json", json.dumps(dict(format=FORMAT, items=subset)))
                for row in subset:
                    archive.writestr(_asset(row["id"]), b"x")
            with ZipFile(self.work / "legacy.clubpack") as archive:
                if len(subset) == 1:
                    with self.assertRaisesRegex(ValueError, "已下架"):
                        _index(archive)
                else:
                    self.assertEqual(set(_index(archive)[0]), {"ghst"})
        with self.assertRaisesRegex(ValueError, "游戏扩展"):
            mod_archives.check_character_plugins({"wrap/mods/Mandy.asi": None})

