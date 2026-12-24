"""A public Club package obtains Darner's matching x64 NVIDIA libraries on first use."""
import hashlib
import io
import os
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from launcher import graphics_sdk as sdk_module
from launcher.paths import Paths


class Response(io.BytesIO):
    def __init__(self, data, status=200, content_range=""):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Range": content_range}


class StreamlineTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.paths = Paths(base / "data", base / "app", base / "profile")
        self.contents = {n: ("test-" + n).encode("ascii") * 31 for n in (*sdk_module.NGX, *sdk_module.SL)}
        self.all_specs = {n: (len(b), hashlib.sha256(b).hexdigest()) for n, b in self.contents.items()}
        out = io.BytesIO()
        with ZipFile(out, "w", compression=ZIP_DEFLATED) as archive:
            for name, data in self.contents.items():
                archive.writestr("bin/x64/" + name, data)
            archive.writestr("bin/x64/development/sl.interposer.dll", b"unrelated debug library")
        self.archive = out.getvalue()
        self.ranges = {}
        with ZipFile(out) as archive:
            for name in self.contents:
                item = archive.getinfo("bin/x64/" + name)
                name_len, extra = struct.unpack_from("<HH", self.archive, item.header_offset + 26)
                self.ranges[name] = (item.header_offset + 30 + name_len + extra, item.compress_size)
        for constant, value in {
            "NGX": {n: self.all_specs[n] for n in sdk_module.NGX}, "SL": {n: self.all_specs[n] for n in sdk_module.SL},
            "_RANGES": self.ranges, "_ARCHIVE_SIZE": len(self.archive),
            "_ARCHIVE_SHA256": hashlib.sha256(self.archive).hexdigest(),
        }.items():
            mock = patch.object(sdk_module, constant, value)
            mock.start()
            self.addCleanup(mock.stop)
        self.requests = []
        self.sdk = sdk_module.GraphicsSDK(self.paths, fetch_archive=self.response)

    def response(self, start, end):
        self.requests.append((start, end))
        return Response(self.archive[start:end + 1], 206, f"bytes {start}-{end}/{len(self.archive)}")

    def test_only_verified_larp_can_supply_the_five_frame_generation_plugins(self):
        from unittest.mock import PropertyMock
        root = self.paths.local / "rc2"
        folder = root / "bin/dlss"
        folder.mkdir(parents=True)
        files = {}
        for name, raw in self.contents.items():
            if name != "sl.dlss.dll":
                (folder / name).write_bytes(raw)
                files["bin/dlss/" + name] = dict(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        with patch("launcher.component_store.active", side_effect=lambda _, k: dict(root=root, files=files) if k=="larp" else None):
            self.assertTrue(self.sdk.status()["streamlineReady"])
            with patch.object(Paths, "selected_engine", new_callable=PropertyMock, return_value="vodka"):
                self.assertFalse(self.sdk.status()["streamlineReady"])
            (folder / "sl.reflex.dll").write_bytes(b"damaged")
            self.assertFalse(self.sdk.status()["streamlineReady"])

    def wait(self, sdk):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = sdk.status()
            if result["transfer"]["state"] != "downloading":
                return result
            time.sleep(.015)
        self.fail("graphics transfer did not finish")

    def test_downloads_checked_release_ranges_and_reuses_matching_ngx(self):
        self.sdk.root.mkdir(parents=True)
        for name in sdk_module.NGX:
            (self.sdk.root / name).write_bytes(self.contents[name])
        expected = sum(self.ranges[name][1] for name in sdk_module.SL)
        self.assertEqual(self.sdk.status()["streamlineDownloadBytes"], expected)
        self.assertFalse(self.sdk.status()["streamlineReady"])
        result = self.sdk.install_streamline()

        self.assertTrue(result["ready"] and result["streamlineReady"])
        self.assertEqual(result["streamlineDownloadBytes"], 0)
        self.assertEqual(sum(end - start + 1 for start, end in self.requests), expected)
        self.assertEqual(set(p.name for p in self.sdk.root.iterdir()), set(self.all_specs))
        self.sdk.fetch_archive = lambda *_: self.fail("A complete SDK does not need the network")
        self.assertTrue(self.sdk.install_streamline()["streamlineReady"])

    def test_uses_a_single_verified_whole_archive_if_the_server_ignores_range(self):
        def whole(start, end):
            self.requests.append((start, end))
            return Response(self.archive)
        self.sdk.fetch_archive = whole
        result = self.sdk.install_streamline()

        self.assertTrue(result["streamlineReady"])
        self.assertEqual(len(self.requests), 1)
        for name, data in self.contents.items():
            self.assertEqual((self.sdk.root / name).read_bytes(), data)

    def test_bad_range_or_full_archive_never_overwrites_an_existing_ngx_install(self):
        self.sdk.root.mkdir(parents=True)
        for name in sdk_module.NGX:
            (self.sdk.root / name).write_bytes(self.contents[name])
        self.sdk.fetch_archive = lambda a, b: Response(self.archive[a:b + 1], 206, "bytes 0-1/2")
        with self.assertRaisesRegex(ValueError, "分段"):
            self.sdk.install_streamline()
        self.sdk.fetch_archive = lambda a, b: Response(self.archive[:-1] + bytes([self.archive[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, "校验"):
            self.sdk.install_streamline()
        self.assertTrue(self.sdk.status()["ready"])
        self.assertFalse(self.sdk.status()["streamlineReady"])
        self.assertEqual(set(p.name for p in self.sdk.root.iterdir()), set(sdk_module.NGX))

    def test_uses_verified_darner_sdk_and_prefers_a_complete_folder(self):
        self.sdk.root.mkdir(parents=True)
        self.sdk.darner.mkdir(parents=True)
        for name, data in self.contents.items():
            (self.sdk.darner / name).write_bytes(data)
            if name in sdk_module.NGX:
                (self.sdk.root / name).write_bytes(data)
        result = self.sdk.status()
        self.assertTrue(result["streamlineReady"])
        self.assertEqual(Path(result["path"]), self.sdk.darner)
        self.assertTrue(self.sdk.install_streamline()["streamlineReady"])
        self.assertFalse(self.requests)

    def test_china_and_independent_mirror_supply_all_files_without_github(self):
        sdk = sdk_module.GraphicsSDK(self.paths)
        core_names = {k: self.ranges[k] for k in sdk_module.NGX}
        seen = []

        def mirror(a, b):
            seen.append((a, b))
            return self.response(a, b)

        with patch.object(sdk_module.graphics_sources, "china", self.response), \
             patch.object(sdk_module.graphics_sources, "CHINA_RANGES", core_names), \
             patch.object(sdk_module.graphics_sources, "CHINA_SIZE", len(self.archive)), \
             patch.object(sdk_module.graphics_sources, "mirror", mirror), \
             patch.object(sdk_module.graphics_sources, "publisher", side_effect=AssertionError("GitHub unavailable")):
            sdk.start(True)
            result = self.wait(sdk)

        self.assertTrue(result["streamlineReady"])
        self.assertEqual(result["transfer"]["state"], "ready")
        self.assertEqual(len(seen), len(sdk_module.SL))
        self.assertEqual(len(self.requests), len(self.all_specs))

    def test_sha_failure_switches_source_and_reuses_verified_members(self):
        sdk = sdk_module.GraphicsSDK(self.paths)
        calls = []
        first = next(iter(sdk_module.NGX))

        def partially_working(a, b):
            if a == self.ranges[first][0]:
                return self.response(a, b)
            return Response(b"bad compressed member", 206, f"bytes {a}-{b}/{len(self.archive)}")

        def mirror(a, b):
            calls.append((a,b))
            return self.response(a,b)

        with patch.object(sdk, "_routes", return_value=[("线路 A", partially_working), ("线路 B", mirror)]):
            result = sdk.install_streamline()
        self.assertTrue(result["streamlineReady"])
        self.assertTrue(all(start != self.ranges[first][0] for start, end in calls))

    def test_exact_hub_and_game_files_are_copied_read_only(self):
        sdk = sdk_module.GraphicsSDK(self.paths, fetch_archive=lambda a,b: self.fail("unnecessary network request"))
        hub = self.paths.local.parent / "GTA6Hub/kernels/darner/nvidia-sdk/Streamline/bin/x64"
        hub.mkdir(parents=True)
        for name,data in self.contents.items():
            (hub/name).write_bytes(data)
        source_stat = (hub/"sl.common.dll").stat()
        result = sdk.install_streamline()
        self.assertEqual(Path(result["path"]), sdk.root)
        self.assertEqual((hub/"sl.common.dll").stat().st_mtime_ns, source_stat.st_mtime_ns)
        self.assertTrue(result["streamlineReady"])

    def test_reuses_prior_single_file_sdk_and_fetches_only_damaged_members(self):
        self.paths.bundle.mkdir(parents=True)
        (self.paths.bundle / "component-defaults.json").write_text("[]")
        old = self.paths.local / "app/0.5.6-0123456789abcdef/runtime/Larp/bin/dlss"
        old.mkdir(parents=True)
        for name, data in self.contents.items():
            (old / name).write_bytes(data)
        self.assertEqual(Path(self.sdk.install_streamline()["path"]), old)
        self.assertEqual(self.requests, [])

        name = "sl.dlss.dll"
        (old / name).write_bytes(b"incomplete")
        state = self.sdk.baseline_status()
        self.assertTrue(state["ready"])
        self.assertFalse(state["streamlineReady"])
        start, size = self.ranges[name]
        self.assertEqual(state["streamlineDownloadBytes"], size)
        self.assertEqual(Path(self.sdk.install_streamline()["path"]), self.sdk.root)
        self.assertEqual(self.requests, [(start, start + size - 1)])
        self.assertEqual((old / name).read_bytes(), b"incomplete")

    def test_async_import_takes_over_a_download_and_reports_the_new_result(self):
        entered, proceed = threading.Event(), threading.Event()
        source = self.paths.local.parent / "offline"
        source.mkdir()
        for n,data in self.contents.items():
            (source/n).write_bytes(data)

        def delayed(a,b):
            entered.set()
            proceed.wait(5)
            return self.response(a,b)

        sdk = sdk_module.GraphicsSDK(self.paths, fetch_archive=delayed)
        sdk.start(True)
        try:
            self.assertTrue(entered.wait(2))
            current = sdk.start(True, source)
            self.assertEqual(current["transfer"]["phase"], "importing")
        finally:
            proceed.set()
        result = self.wait(sdk)
        self.assertTrue(result["streamlineReady"])
        self.assertEqual(result["transfer"]["source"], source.name)

    def test_standard_release_reuses_its_shipped_dll_and_only_contacts_nvidia_china(self):
        name = "sl.dlss.dll"
        self.sdk.shipped.mkdir(parents=True)
        (self.sdk.shipped / name).write_bytes(self.contents[name])
        sdk = sdk_module.GraphicsSDK(self.paths)
        ranges = {k:v for k,v in self.ranges.items() if k != name}
        def prohibited(*_):
            self.fail("Unexpected fallback from the standard bundle")
        with patch.object(sdk_module.graphics_sources, "china", self.response), \
             patch.object(sdk_module.graphics_sources, "CHINA_RANGES", ranges), \
             patch.object(sdk_module.graphics_sources, "CHINA_SIZE", len(self.archive)), \
             patch.object(sdk_module.graphics_sources, "mirror", prohibited), \
             patch.object(sdk_module.graphics_sources, "publisher", prohibited):
            sdk.start(True)
            result = self.wait(sdk)
        self.assertTrue(result["streamlineReady"])
        self.assertEqual(len(self.requests), 7)
        self.assertEqual(result["transfer"]["source"], "NVIDIA 中国 CDN")

    def test_failed_directory_publication_restores_the_previous_libraries(self):
        root = self.sdk.root
        root.mkdir(parents=True)
        for n in sdk_module.NGX:
            (root/n).write_bytes(self.contents[n])
        backup = root / "personal.txt"
        backup.write_text("keep", encoding="utf8")
        original = Path.rename
        def interrupted(path, dest):
            if path.name == "x64" and Path(dest) == root:
                raise PermissionError("destination in use")
            return original(path, dest)
        with patch.object(Path, "rename", interrupted), self.assertRaises(PermissionError):
            self.sdk.install_streamline()
        self.assertEqual(backup.read_text(encoding="utf8"), "keep")
        self.assertTrue(self.sdk.status()["ready"])
        self.assertFalse(self.sdk.status()["streamlineReady"])

    def test_automatically_uses_matching_sibling_offline_archive_without_applying_its_exe(self):
        entry = self.paths.storage.parent / "downloads" / "Club.exe"
        entry.parent.mkdir()
        entry.write_bytes(b"existing launcher")
        archive = entry.parent / f"GTA6Club-v{sdk_module.__version__}-NVIDIA-offline.zip"
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("GTA 6 Club.exe", b"unrelated entry")
            for name, data in self.contents.items():
                bundle.writestr("ClubGraphics/NVIDIA/bin/x64/" + name, data)
        with patch.dict(os.environ, {"GTA6CLUB_ENTRY_EXE": str(entry)}):
            self.sdk.start(True)
            ready = self.wait(self.sdk)
        self.assertTrue(ready["streamlineReady"])
        self.assertEqual(ready["transfer"]["source"], archive.name)
        self.assertEqual(entry.read_bytes(), b"existing launcher")
        self.assertEqual({p.name for p in self.sdk.root.iterdir()}, set(self.contents))
        self.assertFalse(self.requests)

    def test_bad_sibling_archive_falls_back_to_next_method_ignoring_other_zip_names(self):
        entry = self.paths.storage.parent / "Club.exe"
        archive = entry.parent / f"GTA6Club-v{sdk_module.__version__}-NVIDIA-offline.zip"
        archive.write_bytes(b"not a zip")
        (entry.parent / "unknown.zip").write_bytes(self.archive)
        with patch.dict(os.environ, {"GTA6CLUB_ENTRY_EXE": str(entry)}):
            ready = self.sdk.install_streamline()
        self.assertTrue(ready["streamlineReady"])
        self.assertEqual(len(self.requests), len(self.contents))
        self.assertEqual(archive.read_bytes(), b"not a zip")


if __name__ == "__main__":
    unittest.main()
