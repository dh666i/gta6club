import hashlib
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch
import warnings
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from launcher import graphics_offline as offline
from launcher import graphics_sdk as nvidia
from launcher.paths import Paths
from tools import make_graphics_offline


class OfflineNvidiaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = Paths(self.root / "library", self.root / "app", self.root / "profile")
        self.net = Mock(side_effect=AssertionError("offline import used a network request"))
        self.sdk = nvidia.GraphicsSDK(self.paths, fetch=self.net, fetch_archive=self.net)
        self.data = {name: ("x64 release " + name).encode() for name in {**nvidia.NGX, **nvidia.SL}}
        for name in ("NGX", "SL"):
            files = {k: (len(self.data[k]), hashlib.sha256(self.data[k]).hexdigest()) for k in getattr(nvidia, name)}
            change = patch.object(nvidia, name, files)
            change.start()
            self.addCleanup(change.stop)

    def make_zip(self, files):
        dest = self.root / "NVIDIA local.ZIP"
        with warnings.catch_warnings(), ZipFile(dest, "w", compression=ZIP_DEFLATED) as z:
            warnings.simplefilter("ignore", UserWarning)
            for path, data in files:
                z.writestr(path, data)
        return dest

    def entries(self, prefix="bin/x64/", names=None):
        return [(prefix + name, self.data[name]) for name in (self.data if names is None else names)]

    def test_official_zip_offline_import_ignores_debug_copies_and_unrelated_members(self):
        other = [("bin/x64/development/sl.common.dll", b"developer dll"),
                 ("bin/x64/someone-else.dll", b"not needed"), ("README.md", b"readme")]
        result = offline.import_offline(self.sdk, self.make_zip(self.entries() + other), complete=True)
        self.assertTrue(result["ready"] and result["streamlineReady"])
        self.assertEqual({p.name for p in self.sdk.root.iterdir()}, set(self.data))
        self.assertFalse(self.net.called)
        self.assertFalse(self.paths.storage.exists())

    def test_dll_directory_sdk_root_and_whole_club_distribution_are_supported(self):
        for i, layout in enumerate(("bin/x64", offline.SIDECAR, "")):
            folder = self.root / f"choice-{i}"
            direct = folder / layout
            direct.mkdir(parents=True)
            for key, data in self.data.items():
                (direct / key).write_bytes(data)
            self.assertEqual(offline.resolve_offline_directory(folder, True), direct)
            self.assertTrue(offline.import_offline(self.sdk, folder, True)["streamlineReady"])
        complete = self.make_zip([("GTA 6 Club.exe", b"launcher is not imported")] + self.entries(offline.SIDECAR + "/"))
        self.assertTrue(offline.import_offline(self.sdk, complete, True)["streamlineReady"])
        self.assertFalse((self.sdk.root / "GTA 6 Club.exe").exists())
        self.assertFalse(self.net.called)

    def test_partial_wrong_version_and_damaged_zips_preserve_an_installed_sdk(self):
        all_files = self.entries()
        offline.import_offline(self.sdk, self.make_zip(all_files), True)
        good = {p.name: p.read_bytes() for p in self.sdk.root.iterdir()}
        bad_name, good_bytes = all_files[-1]
        cases = [all_files[:-1], all_files[:-1] + [(bad_name, b"!" * len(good_bytes))], self.entries(names=nvidia.NGX)]
        for bad in cases:
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                offline.import_offline(self.sdk, self.make_zip(bad), True)
        damaged = self.make_zip(all_files)
        damaged.write_bytes(damaged.read_bytes()[:-18])
        with self.assertRaises(ValueError):
            offline.import_offline(self.sdk, damaged, True)
        self.assertEqual({p.name: p.read_bytes() for p in self.sdk.root.iterdir()}, good)
        self.assertFalse(self.net.called)

    def test_an_official_dlss_package_alone_satisfies_larp(self):
        source = self.make_zip(self.entries("DLSS-310.9.16/lib/Windows_x86_64/rel/", nvidia.NGX))
        result = offline.import_offline(self.sdk, source)
        self.assertTrue(result["ready"])
        self.assertFalse(result["streamlineReady"])
        self.assertFalse(self.net.called)

    def test_ambiguous_paths_links_and_traversal_never_publish_files(self):
        files = self.entries()
        key = next(iter(self.data))
        link = ZipInfo("bin/x64/" + key)
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        sheet = [(p, b) for p, b in files if p != "bin/x64/" + key] + [(link, b"../../other")]
        bad_archives = [files + [files[0]], files + [("..//" + key, b"outside")],
                        files + [("C:/files/" + key, b"absolute")], files + self.entries(offline.SIDECAR + "/"), sheet]
        for contents in bad_archives:
            with self.subTest(files=len(contents)), self.assertRaises(ValueError):
                offline.import_offline(self.sdk, self.make_zip(contents), True)
            self.assertFalse(self.sdk.root.exists())
        self.assertFalse(self.net.called)

    def test_complete_offline_package_reproduces_the_same_exe_with_notices_and_source_link(self):
        source = self.make_zip(self.entries())
        entry = self.root / "Club.exe"
        entry.write_bytes(b"Club EXE fixture")
        link = "https://github.com/dh666i/gta6-club/releases/download/v8.0.0/GTA6Club-v8.0.0-source.zip"
        with patch.object(make_graphics_offline, "inspect_entry", return_value={"version": "8.0.0"}), \
             patch.object(make_graphics_offline, "verify_release_file") as verify, \
             patch.object(make_graphics_offline, "_source_notice", return_value=(link, "f" * 64)):
            out = make_graphics_offline.build(entry, source, self.root / "release/Club.zip")
            expected = out.read_bytes()
            with ZipFile(out) as z:
                self.assertEqual(z.read("GTA 6 Club.exe"), entry.read_bytes())
                self.assertIn(link, z.read("使用说明.txt").decode("utf-8-sig"))
                for name, digest in make_graphics_offline._NOTICE_HASHES.items():
                    self.assertEqual(hashlib.sha256(z.read("ClubGraphics/NVIDIA/licenses/" + name)).hexdigest(), digest)
            make_graphics_offline.build(entry, source, out)
            self.assertEqual(out.read_bytes(), expected)
            with ZipFile(source, "a") as z:
                z.writestr("other/bin/x64/" + next(iter(self.data)), b"ambiguous")
            with self.assertRaises(ValueError):
                make_graphics_offline.build(entry, source, out)
            self.assertEqual(out.read_bytes(), expected)
            verify.assert_called_with(entry.resolve(), "8.0.0")
