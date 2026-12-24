import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from launcher import ghst_previews as previews
from launcher.mods import Mods
from launcher.paths import Paths, update_json


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        local = Path(tmp.name) / "user" / "GTA6Club"
        self.paths = Paths(local / "library", Path(tmp.name) / "Club", local)
        self.mods = Mods(self.paths)
        self.images = {"vehicles/banshee.jpg": b"\xff\xd8\xffIMG1", "weapons/pistol.png": b"\x89PNG\r\n\x1a\nIMG2"}
        buf = io.BytesIO()
        inventory = hashlib.sha256()
        with ZipFile(buf, "w") as z:
            for name, data in self.images.items():
                z.writestr(previews.FOLDER + "/" + name, data)
                inventory.update(f"{name}\t{len(data)}\t{hashlib.sha256(data).hexdigest()}\n".encode("ascii"))
            z.writestr("other/extra.exe", b"unrelated")
        self.raw = buf.getvalue()
        self.pack = {**previews.RELEASE, "size": len(self.raw), "sha256": hashlib.sha256(self.raw).hexdigest(),
                     "tree": inventory.hexdigest()}
        release = patch.object(previews, "RELEASE", self.pack)
        release.start()
        self.addCleanup(release.stop)
        network = patch("launcher.mods._download", return_value=self.raw)
        self.download = network.start()
        self.addCleanup(network.stop)
        process = patch("launcher.runtime._processes", return_value={})
        process.start()
        self.addCleanup(process.stop)
        dll = b"fixture trainer"
        put(self.mods.root / "bundled-mods/ghst-trainer.dll", dll)
        put(self.mods.root / "manifest.json", json.dumps({"files": {"bundled-mods/ghst-trainer.dll": {
            "bytes": len(dll), "sha256": hashlib.sha256(dll).hexdigest()}}}).encode())
        self.active = self.paths.mods_dir

    def await_result(self, directory=None, expected="ready"):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            result = self.mods.trainer_preview_status(directory)
            if result["state"] == expected:
                return result
            time.sleep(.015)
        self.fail(str(result))

    def test_master_switch_merges_bundled_images_once_and_keeps_manual_images(self):
        put(self.paths.bundle / previews.BUNDLE, self.raw)
        self.assertFalse(self.mods.trainer_enabled())
        self.assertEqual(self.mods.start_trainer_previews()["state"], "off")
        self.assertFalse(self.mods.library.exists())
        target = self.active / previews.FOLDER
        put(target / "vehicles/banshee.jpg", b"user edited")
        put(target / "vehicles/mine.jpg", b"user added")
        (target / "weapons").mkdir()
        put(target / previews.MARKER, self.pack["sha256"].encode())
        self.mods.set_enabled("ghst", True)
        self.await_result()
        self.assertFalse((target / "extra.exe").exists())
        self.assertEqual((target / "weapons/pistol.png").read_bytes(), self.images["weapons/pistol.png"])
        self.mods.set_enabled("ghst", False)
        self.assertEqual(self.mods.trainer_preview_status()["state"], "off")
        self.mods.set_enabled("ghst", True)
        self.mods.prepare()
        self.assertEqual(self.mods.trainer_preview_status()["state"], "ready")
        self.download.assert_not_called()
        self.assertEqual((target / "vehicles/banshee.jpg").read_bytes(), b"user edited")
        self.assertEqual((target / "vehicles/mine.jpg").read_bytes(), b"user added")
        self.assertNotIn("ghst-previews", {r["id"] for r in self.mods.list()["items"]})

    def test_050_parked_directory_and_false_optional_switch_migrate_offline(self):
        put(self.paths.bundle / previews.BUNDLE, self.raw)
        parked = self.active / previews.PARKED
        for name, value in self.images.items():
            put(parked / name, value)
        put(parked / previews.MARKER, self.pack["sha256"].encode())
        put(parked / "vehicles/custom.jpg", b"original")
        update_json(self.mods.registry, {"catalog": {"ghst-previews": False}})
        self.mods.set_enabled("ghst", True)
        self.await_result()
        self.assertFalse(parked.exists())
        self.assertEqual((self.active / previews.FOLDER / "vehicles/custom.jpg").read_bytes(), b"original")
        self.mods.prepare()
        self.download.assert_not_called()

    def test_fresh_profile_prepares_embedded_previews_without_downloading_or_copying_the_zip(self):
        put(self.paths.bundle / "runtime/Extensions/ghst" / self.pack["asset"], self.raw)
        self.mods.set_enabled("ghst", True)
        self.await_result()
        for name, data in self.images.items():
            self.assertEqual((self.active / previews.FOLDER / name).read_bytes(), data)
        self.assertFalse(self.mods._blob(self.pack["sha256"]).exists())
        self.download.assert_not_called()

    def test_verified_previous_images_are_copied_without_network_or_writes_to_source(self):
        old = self.paths.local.parent / "GTA6Hub/kernels/larp/mods" / previews.FOLDER
        for name, data in self.images.items():
            put(old / name, data)
        sentinel = put(old / "extra.bat", b"do not transfer")
        self.mods.set_enabled("ghst", True)
        self.await_result()
        self.assertTrue(sentinel.is_file())
        self.assertFalse((self.active / previews.FOLDER / sentinel.name).exists())
        self.download.assert_not_called()
        for name, data in self.images.items():
            dest = self.active / previews.FOLDER / name
            self.assertEqual(dest.read_bytes(), data)
            self.assertFalse(dest.samefile(old / name))

    def test_damaged_or_missing_bundle_does_not_block_ghst_and_local_retry_recovers(self):
        file = put(self.paths.bundle / previews.BUNDLE, b"invalid file")
        self.mods.set_enabled("ghst", True)
        self.await_result(expected="error")
        self.assertTrue(self.mods.should_load())
        self.assertTrue((self.active / "ghst-trainer.dll").is_file())
        file.unlink()
        self.mods.prepare()
        self.assertEqual(self.mods.trainer_preview_status()["state"], "error")
        put(file, self.raw)
        self.mods.start_trainer_previews(retry=True)
        self.await_result()
        self.download.assert_not_called()

    def test_missing_image_is_refilled_on_reopen_and_an_edited_image_is_kept(self):
        put(self.paths.bundle / previews.BUNDLE, self.raw)
        self.mods.set_enabled("ghst", True)
        self.await_result()
        target = self.active / previews.FOLDER
        custom = put(target / "vehicles/banshee.jpg", b"custom")
        missing = target / "weapons/pistol.png"
        time.sleep(.02)
        missing.unlink()
        self.mods.prepare()
        self.await_result()
        self.assertEqual(custom.read_bytes(), b"custom")
        self.assertEqual(missing.read_bytes(), self.images["weapons/pistol.png"])
        self.download.assert_not_called()

    def test_unavailable_preview_worker_does_not_block_the_trainer(self):
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("threads unavailable")):
            self.mods.set_enabled("ghst", True)
            self.mods.prepare()
        self.assertTrue(self.mods.should_load())
        self.assertEqual(self.mods.trainer_preview_status()["state"], "error")

    def test_status_does_not_open_the_receipt_during_background_repair(self):
        put(self.paths.bundle / previews.BUNDLE, self.raw)
        self.mods.set_enabled("ghst", True)
        self.await_result()
        target = self.active / previews.FOLDER
        put(target / previews.MARKER, b"old")
        entered, finish = threading.Event(), threading.Event()
        write = previews.atomic_bytes

        def pause_before_replace(path, data):
            entered.set()
            finish.wait(3)
            write(path, data)

        with patch.object(previews, "atomic_bytes", side_effect=pause_before_replace):
            self.mods.start_trainer_previews()
            try:
                self.assertTrue(entered.wait(2))
                with patch.object(previews, "_prepared", side_effect=AssertionError("receipt in use")):
                    self.assertEqual(self.mods.trainer_preview_status()["state"], "preparing")
                    self.assertEqual(self.mods.start_trainer_previews()["state"], "preparing")
            finally:
                finish.set()
            self.await_result()
        self.assertEqual((target / previews.MARKER).read_bytes(), previews._receipt(self.pack))

    def test_each_engine_and_native_graphics_fallback_reads_its_own_dll_sibling(self):
        update_json(self.paths.config_json, {"cheat_menu_enabled": True})
        put(self.mods._blob(self.pack["sha256"]), self.raw)
        self.mods.start_trainer_previews()
        self.await_result()
        with patch("launcher.gpu.preferred_larp_variant", return_value="amd"):
            amd = Mods(self.paths)
            amd.prepare_trainer()
            self.await_result(amd.active)
            self.assertNotEqual(amd.active, self.active)
        home = self.paths.player_for_engine("larp", "nvidia")
        native = home / "native/mods"
        self.mods.start_trainer_previews(native)
        self.await_result(native)
        self.download.assert_not_called()
        self.assertTrue((native / previews.FOLDER / "weapons/pistol.png").is_file())

    def test_simultaneous_normal_and_native_starts_do_not_wait_for_a_network_or_launch_lock(self):
        put(self.paths.bundle / previews.BUNDLE, self.raw)
        entered, finish = threading.Event(), threading.Event()
        extract = previews.extract

        def slow(payload, stage):
            entered.set()
            finish.wait(3)
            return extract(payload, stage)

        update_json(self.paths.config_json, {"cheat_menu_enabled": True})
        normal = self.paths.player_for_engine("darner") / "mods"
        fallback = self.paths.player_for_engine("darner") / "native/mods"
        with patch.object(previews, "extract", side_effect=slow) as unpack:
            self.mods.start_trainer_previews(normal)
            try:
                self.assertTrue(entered.wait(2))
                self.mods.start_trainer_previews(normal)
                self.mods.start_trainer_previews(fallback)
                self.assertEqual(self.mods.trainer_preview_status(normal)["state"], "preparing")
            finally:
                finish.set()
            self.await_result(normal)
            self.await_result(fallback)
            self.assertEqual(unpack.call_count, 2)
        self.download.assert_not_called()

    def test_archive_paths_do_not_escape(self):
        payload = self.paths.local / "invalid.zip"
        payload.parent.mkdir(parents=True)
        with ZipFile(payload, "w") as z:
            z.writestr("ghst-previews/vehicles/../../escape.jpg", b"x")
        with self.assertRaisesRegex(ValueError, "路径"):
            previews.extract(payload, self.paths.local)
