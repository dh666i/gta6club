"""Regression tests for the optional single-player estate extensions."""
import os
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, PropertyMock
from zipfile import ZipFile

from launcher import component_store as store, estate_packs as estates, story_packs as packs
from launcher import estate_zh, radio_tools, work_input, addon_checks
from launcher.library import Library
from launcher.paths import Paths, atomic_bytes

ROOT = Path(__file__).resolve().parents[1]


class EstateTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = Paths.for_user(ROOT, self.root / "profile")
        for item in (patch.object(Paths, "offers_vodka", new_callable=PropertyMock, return_value=True),
                     patch("launcher.gpu.preferred_larp_variant", return_value="nvidia"),
                     patch("launcher.runtime._processes", return_value={}),
                     patch.dict(os.environ, GTA6CLUB_ENTRY_EXE=str(self.root / "Club.exe"))):
            item.start()
            self.addCleanup(item.stop)
        atomic_bytes(self.paths.engine_config, store.canonical({"selected":"larp"}))

    def test_catalog_keeps_existing_channel(self):
        self.assertEqual(set(estates.DETAILS), {"real-garages","leonida-registry","homestead","rent-mod","that-rv-life"})
        self.assertFalse(set(estates.PACKS) & packs.PACKS.keys())
        self.assertEqual(set(estates.INVENTORY), set(estates.PACKS))
        for engine in ("larp", "vodka"):
            atomic_bytes(self.paths.engine_config,store.canonical(dict(selected="larp",primary=engine)))
            rows = {r["id"]:r for r in packs.items(self.paths)}
            for key in estates.DETAILS:
                self.assertTrue(rows[key]["available"])
                self.assertTrue(rows[key]["pinnedDownload"])
                self.assertFalse(rows[key]["enabled"])
                self.assertGreater(rows[key]["downloadBytes"],0)
        self.assertTrue(packs._newer("0.2.0-rc.25","0.2.0-rc.9"))
        self.assertTrue(packs._newer("0.2.0","0.2.0-rc.25"))
        self.assertFalse(packs._newer("0.2.0-rc.25","0.2.0"))
        self.assertFalse(packs._newer("0.2.0-rc.25","0.2.0-rc.25"))

    def test_sharing_and_scope(self):
        keys = packs.resolve(set(estates.DETAILS), packs.PACKS)
        self.assertEqual(keys.count("phone-kit"),1)
        self.assertEqual(keys.count("vise-core"),1)
        self.assertNotIn("vice-jobs",keys)
        self.assertNotIn("vise-menu",keys)
        self.assertEqual(packs.resolve({"homestead"},packs.PACKS),["homestead"])
        self.assertEqual(packs.resolve({"that-rv-life"},packs.PACKS),["rv-runtime","that-rv-life"])
        self.assertFalse(packs.uses_vise({"homestead","that-rv-life"}))
        self.assertTrue(packs.uses_vise({"rent-mod"}))
        self.assertEqual(estates.MIRRORS, {"real-garages","that-rv-life","phone-kit","leonida-registry"})
        for file in estates.PHONE_FILES:
            self.assertIsNone(estates._destination("leonida-registry",file))
            self.assertEqual(estates._destination("phone-kit","dazacode.phone-kit/"+file),file)
        self.assertIsNone(estates._destination("rv-runtime","jobs/scripts/vicejobs/main.lua"))
        self.assertIsNone(estates._destination("rv-runtime","jobs/ViceMenu.asi"))
        self.assertIsNone(estates._destination("that-rv-life","That-RV-Life-v0.9.0/source/plugin.zip"))
        self.assertEqual(estates._destination("homestead","homestead.dll"),"jobs/homestead.dll")

    def test_real_backup_once_and_empty_saves(self):
        p = self.paths
        self.assertEqual(estates.backup(p,{},{"homestead"}),{})
        save = p.saves/"slot.sav"
        atomic_bytes(save,b"prior")
        saved = estates.backup(p,{},{"homestead"})
        self.assertEqual(saved,estates.backup(p,{"estateBackups":saved},{"homestead"}))
        self.assertEqual(len(list(p.backups.glob("*.zip"))),1)
        atomic_bytes(save,b"played")
        rollback = Library(p).restore_backup(saved["homestead"])["rollbackId"]
        self.assertEqual(save.read_bytes(),b"prior")
        with ZipFile(p.backups/(rollback+".zip")) as z:
            self.assertIn(b"played",[z.read(n) for n in z.namelist()])

    def test_failed_backup_cannot_enable(self):
        p=self.paths
        with patch.object(packs,"archive",return_value=self.root/"test.zip"), \
             patch.object(estates,"unpack",return_value={"jobs/homestead.dll":b"test"}), \
             patch.object(Library,"create_backup",side_effect=OSError("full")):
            with self.assertRaises(OSError):
                packs.change(p,"homestead",True)
        self.assertFalse(packs.record(p).exists())
        self.assertFalse((radio_tools._target(p)/"homestead.dll").exists())

    def test_native_conflicts_preserve_player_files(self):
        p=self.paths
        self.assertTrue(addon_checks.conflicts("leonida-undead",{"that-rv-life":"房车生活"},{},{}))
        with patch("launcher.club_addons.enabled",return_value=True):
            with self.assertRaisesRegex(ValueError,"丧尸生存"):
                packs.change(p,"that-rv-life",True)
        with patch("launcher.vise.selected",return_value={"old"}):
            with self.assertRaisesRegex(ValueError,"VISE"):
                packs.change(p,"real-garages",True)
        for folder in radio_tools._folders(p)[:2]:
            atomic_bytes(folder/work_input.HOST,b"manual")
        with self.assertRaisesRegex(ValueError,"多份"):
            packs.change(p,"that-rv-life",True)
        for folder in radio_tools._folders(p)[:2]:
            self.assertEqual((folder/work_input.HOST).read_bytes(),b"manual")

    def test_download_is_verified_and_author_urls_are_fixed(self):
        p=self.root/"bad.zip"
        p.write_bytes(b"not a package")
        with self.assertRaisesRegex(ValueError,"校验"):
            estates.unpack("real-garages",p)
        for url in ("http://lucia.st/file", "https://unexpected.invalid/file"):
            with self.assertRaises(ValueError):
                estates._Redirect({"lucia.st"}).redirect_request(None,None,302,"",{},url)
        self.assertEqual(packs.bindings("rent-mod"),["Shift+F3"])
        self.assertEqual(packs.bindings("homestead"),["H"])

    def test_preserve_english_fallback_and_keys(self):
        from launcher.estate_atlas import CHARS, PNG
        self.assertTrue(PNG.startswith(b"\x89PNG"))
        self.assertTrue({c for phrase in estate_zh.RENT.values() for c in phrase if ord(c)>127}<=set(CHARS))
        sample = 'g.phone.app_add, "rentmod", "Properties"\\nif vise.input.just_pressed("F8") then -- Shift+F8\\nend'
        with self.assertRaisesRegex(ValueError,"版本"):
            estate_zh._rent("unexpected")
        result=estate_zh._rent(sample)
        self.assertIn('just_pressed("F3")',result)
        self.assertIn('Shift+F3',result)
        self.assertIn('"rentmod", "房产"',result)
        self.assertNotIn("F8",result)
