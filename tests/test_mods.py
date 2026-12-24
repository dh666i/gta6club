import hashlib
import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

from launcher import mods
from launcher.mods import Mods
from launcher.paths import Paths
from launcher.runtime import Runtime


def pe(content=b""):
    data = bytearray(512)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 128)
    data[128:132] = b"PE\0\0"
    struct.pack_into("<HH", data, 132, 0x8664, 1)
    struct.pack_into("<HHH", data, 148, 240, 0x2022, 0x20B)
    return bytes(data) + content


def write(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    return path


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ModsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = Paths(root / "hub", root / "club", root / "local")
        background = patch("launcher.ghst_previews.start")
        background.start()
        self.addCleanup(background.stop)
        self.mod = Mods(self.paths)
        self.rt = Runtime(self.paths)
        self.ghst = pe(b"ghst")
        self.bundled = write(self.mod.root / "bundled-mods/ghst-trainer.dll", self.ghst)
        files = {"bundled-mods/ghst-trainer.dll": {"sha256": sha(self.ghst), "bytes": len(self.ghst)}}
        write(self.mod.root / "manifest.json", json.dumps({"files": files}).encode())
        write(self.paths.hub_json, b'{"cheat_menu_enabled":true,"keep":72}')
        proc = patch("launcher.runtime._processes", return_value={})
        self.processes = proc.start()
        self.addCleanup(proc.stop)
        self.local_file = write(root / "downloads/Example.asi", pe(b"plugin"))
        self.item = {"id":"test", "name":"Test", "version":"v1", "kind":"fixture",
                     "asset":"test.dll", "file":"test.dll", "size":len(pe(b"cat")), "sha256":sha(pe(b"cat"))}
        catalog = patch.dict(mods._CATALOG, {"test": self.item})
        catalog.start()
        self.addCleanup(catalog.stop)

    def rows(self):
        return {r["id"]: r for r in self.mod.list()["items"]}

    def vice_releases(self):
        official, localized = pe(b"official-en-pt"), pe(b"club-zh")
        item = mods._CATALOG["vicetrack"]
        write(self.paths.bundle / item["bundled"], localized)
        for replacement in (patch.object(mods, "_VICE_UPSTREAM", sha(official)),
                            patch.dict(item, {"size": len(localized), "sha256": sha(localized)})):
            replacement.start()
            self.addCleanup(replacement.stop)
        return official, localized

    def test_vicetrack_fresh_and_disabled_english_install_use_bundled_chinese_offline(self):
        official, localized = self.vice_releases()
        live = self.mod.active / "vicetrack.dll"
        self.assertTrue(self.rows()["vicetrack"]["installed"])
        self.assertTrue(self.rows()["vicetrack"]["bundled"])
        self.assertFalse(self.rows()["vicetrack"]["canInstall"])
        self.assertTrue(self.rows()["vicetrack"]["canToggle"])
        with patch("launcher.mods._download", side_effect=AssertionError("must work offline")):
            self.assertFalse(live.exists())
            self.assertEqual(self.rows()["vicetrack"]["language"], "zh-CN")
            self.mod.set_enabled("vicetrack", True)
            self.assertEqual(live.read_bytes(), localized)
            self.mod.set_enabled("vicetrack", False)
            self.assertFalse(self.mod._blob(sha(localized)).exists())
            write(self.mod._blob(sha(official)), official)
            self.assertTrue(self.rows()["vicetrack"]["installed"])
            self.mod.prepare()
            self.assertFalse(live.exists())
            self.mod.set_enabled("vicetrack", True)
            self.assertEqual(live.read_bytes(), localized)

    def test_enabled_english_vicetrack_upgrades_with_progress_and_registry_intact(self):
        official, localized = self.vice_releases()
        prior = write(self.mod._blob(sha(official)), official)
        live = write(self.mod.active / "vicetrack.dll", official)
        profile = self.paths.runtime_profile / "ViceTrack"
        progress = write(profile / "progresso.txt", b"existing progress")
        art = write(profile / "imagens/13.jpg", b"player's custom art")
        language = write(profile / "idioma.txt", b"en")
        registry = write(self.mod.registry, b'{"catalog":{"vicetrack":true},"local":{}}')
        kept = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (prior, progress, art, language, registry)}
        self.assertEqual(self.rows()["vicetrack"]["language"], "en")
        self.mod.prepare()
        self.assertEqual(live.read_bytes(), localized)
        changed = live.stat().st_mtime_ns
        self.mod.prepare()
        self.assertEqual(changed, live.stat().st_mtime_ns)
        self.assertTrue(self.rows()["vicetrack"]["enabled"])
        for p, original in kept.items():
            self.assertEqual((p.read_bytes(), p.stat().st_mtime_ns), original)

    def test_manual_vicetrack_upgrades_in_its_loader_directory_and_keeps_foreign_files(self):
        official, localized = self.vice_releases()
        manual = write(self.paths.runtime_profile / "larp/mods/vicetrack.dll", official)
        self.assertTrue(self.rows()["vicetrack"]["enabled"])
        self.assertFalse(any(k.startswith("manual-") for k in self.rows()))
        self.mod.prepare()
        self.assertEqual(manual.read_bytes(), localized)
        self.assertFalse((self.mod.active / "vicetrack.dll").exists())
        self.mod.set_enabled("vicetrack", False)
        self.assertFalse(manual.exists())
        self.mod.set_enabled("vicetrack", True)
        file = self.mod.active / "vicetrack.dll"
        file.write_bytes(b"independent build")
        self.assertFalse(self.rows()["vicetrack"]["canToggle"])
        self.assertTrue(any(k.startswith("manual-") for k in self.rows()))
        with self.assertRaisesRegex(ValueError, "同名"):
            self.mod.prepare()
        self.assertEqual(file.read_bytes(), b"independent build")

    def test_import_known_original_offers_chinese_without_changing_the_input_file(self):
        official, localized = self.vice_releases()
        incoming = write(self.local_file.parent / "ViceTrack.dll", official)
        self.mod.import_file(incoming)
        self.assertEqual(incoming.read_bytes(), official)
        self.assertFalse(self.mod._blob(sha(localized)).exists())
        self.assertFalse(self.rows()["vicetrack"]["enabled"])

    def test_older_engine_and_cached_r1_cannot_override_the_current_exe(self):
        _, sharp = self.vice_releases()
        prior = pe(b"older Chinese component")
        live = write(self.mod.active / "vicetrack.dll", prior)
        progress = write(self.paths.runtime_profile / "ViceTrack/progresso.txt", b"7=35")
        with patch.object(mods, "_VICE_ZH_R1", sha(prior)):
            runtime = self.mod.root
            manifest = json.loads((runtime / "manifest.json").read_bytes())
            for relative in ("bin/larp.exe", "bin/D3D12/D3D12Core.dll"):
                engine_file = write(runtime / relative, b"older engine")
                manifest["files"][relative] = {"bytes": engine_file.stat().st_size, "sha256": sha(engine_file.read_bytes())}
            write(runtime / "manifest.json", json.dumps(manifest).encode())
            previous = self.paths.local / "app/0.5.2-0123456789abcdef/runtime/Larp"
            shutil.copytree(runtime, previous)
            write(previous / "bundled-mods/vicetrack.dll", prior)
            write(self.paths.bundle / "component-defaults.json", b"[]")
            self.mod = Mods(self.paths)
            self.assertEqual(self.mod.root, previous)
            write(self.mod._blob(sha(prior)), prior)
            self.mod.prepare()
            self.assertEqual(live.read_bytes(), sharp)
            self.assertTrue(self.rows()["vicetrack"]["enabled"])
            (self.paths.bundle / mods.VICETRACK["bundled"]).write_bytes(b"damaged")
            self.assertFalse(self.rows()["vicetrack"]["canInstall"])
            with self.assertRaisesRegex(ValueError, "内置"):
                self.mod.set_enabled("vicetrack", True)
            self.assertEqual(live.read_bytes(), sharp)
            self.assertEqual(progress.read_bytes(), b"7=35")
            self.mod.set_enabled("vicetrack", False)
            self.mod.prepare()
            self.assertFalse(live.exists())

    def test_listing_is_readonly_and_public_catalog_defaults_off(self):
        rows = self.rows()
        self.assertTrue(rows["ghst"]["enabled"])
        self.assertTrue(rows["ghst"]["installed"])
        self.assertFalse(rows["vicetrack"]["enabled"])
        self.assertNotIn("ghst-previews", rows)
        self.assertEqual(rows["ghst"]["previews"]["state"], "idle")
        self.assertFalse(self.paths.local.exists())
        self.assertFalse(self.mod.active.exists())

    def test_local_plugin_can_update_while_enabled_and_revert_offline(self):
        row = next(r for r in self.mod.import_file(self.local_file)["items"] if r["id"].startswith("local-"))
        first = self.local_file.read_bytes()
        self.mod.set_enabled(row["id"], True)
        write(self.local_file, pe(b"new plugin"))
        self.mod.import_file(self.local_file, expected=row["id"])
        target = self.mod.active / self.local_file.name
        self.assertEqual(target.read_bytes(), self.local_file.read_bytes())
        self.assertTrue(self.mod.local_update_items()[0]["rollback"])
        self.mod.rollback_local(row["id"])
        self.assertTrue(self.rows()[row["id"]]["enabled"])
        self.assertEqual(target.read_bytes(), first)

    def test_local_plugin_survives_independent_ghst_toggle_and_original_ini(self):
        ini = write(self.mod.active / "ghst-trainer.ini", b"user customization")
        local = next(r for r in self.mod.import_file(self.local_file)["items"] if r["id"].startswith("local-"))
        self.assertFalse(local["enabled"])
        self.assertTrue(local["installed"])
        self.mod.set_enabled(local["id"], True)
        self.mod.set_enabled("ghst", False)
        self.assertTrue(self.mod.should_load())
        self.mod.prepare()
        self.assertFalse((self.mod.active / "ghst-trainer.dll").exists())
        self.assertEqual((self.mod.active / self.local_file.name).read_bytes(), self.local_file.read_bytes())
        self.assertEqual(ini.read_bytes(), b"user customization")
        self.assertEqual(json.loads(self.paths.hub_json.read_bytes())["keep"], 72)
        self.mod.set_enabled("ghst", True)
        self.mod.set_enabled(local["id"], False)
        self.assertEqual((self.mod.active / "ghst-trainer.dll").read_bytes(), self.ghst)
        self.assertFalse((self.mod.active / "Example.asi").exists())

    def test_original_hub_edits_are_enforced_on_launch_and_wrong_trainer_is_archived(self):
        self.mod.prepare()
        live = self.mod.active / "ghst-trainer.dll"
        live.write_bytes(b"old custom dll")
        self.paths.hub_json.write_text('{"cheat_menu_enabled":false}', encoding="utf8")
        self.mod.prepare()
        self.assertFalse(live.exists())
        stored = list((self.mod.library/"conflicts").iterdir())
        self.assertEqual([p.read_bytes() for p in stored], [b"old custom dll"])
        self.assertFalse(self.mod.should_load())
        self.paths.hub_json.write_text('{"cheat_menu_enabled":true}', encoding="utf8")
        self.mod.prepare()
        self.assertEqual(live.read_bytes(), self.ghst)

    def test_published_asset_digest_and_disabled_download_then_activation(self):
        with patch("launcher.mods._download", return_value=pe(b"cat")) as download:
            self.mod.install("test")
        download.assert_called_once()
        self.assertTrue(self.rows()["test"]["installed"])
        self.assertFalse(self.rows()["test"]["enabled"])
        self.assertFalse((self.mod.active/"test.dll").exists())
        self.mod.set_enabled("test", True)
        self.assertEqual((self.mod.active/"test.dll").read_bytes(), pe(b"cat"))
        self.mod.set_enabled("test", False)
        self.assertFalse((self.mod.active/"test.dll").exists())
        self.mod._blob(self.item["sha256"]).write_bytes(b"altered")
        with self.assertRaisesRegex(ValueError, "更改"):
            self.mod.set_enabled("test", True)
        self.assertFalse((self.mod.active/"test.dll").exists())

    def test_invalid_import_conflict_and_busy_state_do_not_clobber(self):
        with self.assertRaisesRegex(ValueError, "x64"):
            self.mod.import_file(write(self.local_file.parent/"bad.dll", b"text"))
        other = write(self.mod.active / self.local_file.name, b"unmanaged")
        with self.assertRaisesRegex(ValueError, "同名"):
            self.mod.import_file(self.local_file)
        self.assertEqual(other.read_bytes(), b"unmanaged")
        self.processes.return_value = {19:"larp.exe"}
        with self.assertRaisesRegex(ValueError, "退出"):
            self.mod.set_enabled("ghst", False)
        self.assertTrue(self.mod.trainer_enabled())

    def test_teneight_suite_requires_its_own_workflow(self):
        external = write(self.local_file.parent / "TenEight.Patrol.asi", pe(b"fixture"))
        with self.assertRaisesRegex(ValueError, "警察巡逻"):
            self.mod.import_file(external)
        self.assertFalse(self.mod.registry.exists())
        self.assertFalse((self.mod.active / external.name).exists())

    def test_extra_loader_locations_are_listed_and_disabled_duplicate_is_reported(self):
        copy = write(self.paths.runtime_profile/"larp/mods/ghst-trainer.dll", self.ghst)
        self.mod.set_enabled("ghst", False)
        self.assertFalse(self.mod.should_load())
        self.mod.prepare()
        manual = write(self.paths.runtime_home/"bin/mods/manual.asi", pe())
        self.assertTrue(self.mod.should_load())
        with self.assertRaisesRegex(ValueError, "另一个"):
            self.mod.prepare()
        self.assertTrue(manual.exists())
        self.assertTrue(copy.exists())
        rows = self.rows()
        self.assertTrue(any(r["name"]=="manual.asi" and not r["canToggle"] for r in rows.values()))

    def test_legacy_root_without_bundled_inventory_restores_after_toggle(self):
        live = write(self.mod.active / "ghst-trainer.dll", self.ghst)
        self.bundled.unlink()
        files = {"mods/ghst-trainer.dll": {"sha256":sha(self.ghst), "bytes":len(self.ghst)}}
        (self.mod.root / "manifest.json").write_text(json.dumps({"files":files}), encoding="utf8")
        self.mod.set_enabled("ghst",False)
        self.assertFalse(live.exists())
        self.assertTrue(self.mod.trainer_ready())
        self.mod.set_enabled("ghst",True)
        self.assertEqual(live.read_bytes(), self.ghst)

