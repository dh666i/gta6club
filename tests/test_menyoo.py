import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from launcher import button_icons, menyoo, visual_packages
from launcher.paths import Paths, atomic_bytes
from launcher.settings import _Ini


class MenyooTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.paths = Paths.for_user(base / "app", base / "user")
        self.mods = self.paths.player_for_engine(*menyoo.SCOPE) / "mods"
        self.stuff = self.mods / "menyooStuff"
        self.archives = {}
        archives, trainers = {}, {}
        for tag in menyoo.ARCHIVES:
            archive = base / ("Menyoo-" + tag + ".zip")
            prefix = "Menyoo-DX12-" + tag + "-Windows-x64/"
            core = (tag + " trainer").encode()
            with ZipFile(archive, "w") as z:
                for name, data in {"bins/trainer/dxgi.dll": core, "dxgi.dll": b"combined build",
                                   "LICENSE": b"author", "menyooStuff/menyooConfig.ini": b"[settings]\nopen_key=118\n",
                                   "menyooStuff/languages/zh-CN.json": tag.encode(),
                                   "menyooStuff/Cards/demo.png": tag.encode(), "Install-Menyoo.cmd": b"unused"}.items():
                    z.writestr(prefix + name, data)
            self.archives[tag] = archive
            archives[tag] = archive.stat().st_size, hashlib.sha256(archive.read_bytes()).hexdigest()
            trainers[tag] = hashlib.sha256(core).hexdigest()
        for name, value in (("ARCHIVES", archives), ("TRAINER", trainers)):
            mock = patch.object(menyoo, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        offline = patch.object(visual_packages, "fetch_archive", side_effect=AssertionError("unexpected network"))
        offline.start()
        self.addCleanup(offline.stop)

    def test_upgrade_and_repair_keep_user_settings_and_only_update_owned_assets(self):
        menyoo.configure(self.paths, True, source=self.archives["v3.7.2"])
        ini = self.stuff / "menyooConfig.ini"
        settings = _Ini(ini.read_bytes())
        self.assertEqual(settings.values()["ui", "language"], "zh-CN")
        self.assertEqual(menyoo.item(self.paths)["hotkey"], "Insert")
        settings.set("settings", "open_key", "35")
        atomic_bytes(ini, settings.encode())
        custom = self.stuff / "Cards/demo.png"
        atomic_bytes(custom, b"custom portrait")
        atomic_bytes(self.stuff / "Maps/personal.xml", b"scene")
        menyoo.configure(self.paths, False)
        self.assertFalse((self.mods / menyoo.DLL).exists())
        self.assertTrue(menyoo.item(self.paths)["update"])
        self.paths.bundle.mkdir(parents=True)
        adjacent = self.paths.bundle / menyoo._cache(self.paths, menyoo.LATEST).name
        adjacent.write_bytes(self.archives[menyoo.LATEST].read_bytes())
        with patch.dict("os.environ", {"GTA6CLUB_ENTRY_EXE": str(self.paths.bundle / "Club.exe")}):
            menyoo.configure(self.paths, True, latest=True)
        self.assertEqual(menyoo.item(self.paths)["hotkey"], "End")
        self.assertEqual(ini.read_bytes(), settings.encode())
        self.assertEqual(custom.read_bytes(), b"custom portrait")
        self.assertEqual((self.stuff / "languages/zh-CN.json").read_text(), menyoo.LATEST)
        self.assertFalse((self.mods / "dxgi.dll").exists())
        self.assertFalse((self.mods / "Install-Menyoo.cmd").exists())
        (self.mods / menyoo.DLL).unlink()
        menyoo.prepare(self.paths)
        self.assertEqual((self.mods / menyoo.DLL).read_bytes(), (menyoo.LATEST + " trainer").encode())
        self.assertEqual((self.stuff / "Maps/personal.xml").read_bytes(), b"scene")

    def test_cnb_recognizes_adjacent_update_without_overwriting_hotkey(self):
        self.paths.bundle.mkdir(parents=True)
        entry = self.paths.bundle / "Club.exe"
        with patch.object(menyoo, "sole_cnb", return_value=True), patch.dict("os.environ", {"GTA6CLUB_ENTRY_EXE": str(entry)}):
            menyoo.configure(self.paths, True, source=self.archives["v4.0.0"])
            self.assertTrue(menyoo.item(self.paths)["getOriginal"])
            adjacent = entry.parent / menyoo._cache(self.paths, menyoo.LATEST).name
            adjacent.write_bytes(self.archives[menyoo.LATEST].read_bytes())
            self.assertTrue(menyoo.item(self.paths)["update"])
            menyoo.configure(self.paths, True, latest=True)
            item = menyoo.item(self.paths)
            self.assertEqual(item["version"], menyoo.LATEST)
            self.assertFalse(item["getOriginal"] or item["update"])
            self.assertEqual(item["hotkey"], "Insert")

    def test_batch_upgrade_preserves_enabled_and_disabled_menu(self):
        self.paths.bundle.mkdir(parents=True)
        entry = self.paths.bundle / "Club.exe"
        with patch.object(menyoo, "sole_cnb", return_value=True), patch.dict("os.environ", {"GTA6CLUB_ENTRY_EXE": str(entry)}):
            adjacent = entry.parent / menyoo._cache(self.paths, menyoo.LATEST).name
            adjacent.write_bytes(self.archives[menyoo.LATEST].read_bytes())
            for enabled in (False, True):
                menyoo.configure(self.paths, True, source=self.archives["v4.0.0"])
                if not enabled:
                    menyoo.configure(self.paths, False)
                menyoo.update_installed(self.paths)
                item = menyoo.item(self.paths)
                self.assertEqual(item["version"], menyoo.LATEST)
                self.assertEqual(item["enabled"], enabled)
                self.assertEqual((self.mods / menyoo.DLL).exists(), enabled)

    def test_refuses_manual_install_and_protects_modified_dll(self):
        manual = self.mods.parent / "bin/mods/menyoo.dll"
        atomic_bytes(manual, b"user")
        with self.assertRaisesRegex(ValueError, "另一份"):
            menyoo.configure(self.paths, True, source=self.archives[menyoo.LATEST])
        self.assertEqual(manual.read_bytes(), b"user")
        manual.unlink()
        with self.assertRaisesRegex(ValueError, "原版"):
            wrong = self.archives[menyoo.LATEST].with_name("wrong.zip")
            wrong.write_bytes(b"invalid archive")
            menyoo.configure(self.paths, True, source=wrong)
        menyoo.configure(self.paths, True, source=self.archives[menyoo.LATEST])
        changed = self.mods / menyoo.DLL
        atomic_bytes(changed, b"changed")
        with self.assertRaisesRegex(ValueError, "修改"):
            menyoo.configure(self.paths, False)
        self.assertEqual(changed.read_bytes(), b"changed")

    def test_native_keycaps_and_packaged_graphics_need_no_download(self):
        with patch.object(button_icons, "files", side_effect=AssertionError("unexpected provider")):
            for scope in (menyoo.SCOPE, ("vodka", "nvidia")):
                initial=button_icons.item(self.paths,scope)
                self.assertFalse(initial["installed"] or initial["bundled"])
                button_icons.select(self.paths, scope, self.mods, {}, True)
                self.assertEqual(button_icons.prompt_mode(self.paths, scope), "keys")
                button_icons.select(self.paths, scope, self.mods, {}, False)
                self.assertIsNone(button_icons.prompt_mode(self.paths, scope))
                self.assertTrue(button_icons.item(self.paths, scope)["bundled"])
        contents = b"verified"
        files = {"model.dll": (len(contents), hashlib.sha256(contents).hexdigest())}
        origin = visual_packages.bundled(self.paths, "test", "1.0")
        atomic_bytes(origin / "model.dll", contents)
        dest = self.paths.local / "components/test/1.0"
        package = visual_packages.Package("https://example.com/test.zip", 12, "", files)
        visual_packages.install(self.paths, dest, [package], builtin=origin)
        self.assertTrue(visual_packages.complete(dest, files))
