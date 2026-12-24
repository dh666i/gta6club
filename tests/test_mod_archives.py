import io
import os
from pathlib import Path
import stat
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo
import zlib

from bridge import Desktop
from launcher import settings
from launcher.paths import Paths
from test_mods import pe


def zip_bytes(files):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, payload in files:
            archive.writestr(name, payload)
    return stream.getvalue()


def stored_rar(name, data):
    # A single stored RAR4 entry, so the Windows reader is exercised without a separate archiver.
    def block(kind, flags, payload):
        body = struct.pack("<BHH", kind, flags, 7 + len(payload)) + payload
        return struct.pack("<H", zlib.crc32(body) & 0xffff) + body
    entry = struct.pack("<IIBIIBBHI", len(data), len(data), 2, zlib.crc32(data), 0, 20, 0x30, len(name), 32)
    return b"Rar!\x1a\x07\x00" + block(0x73, 0, bytes(6)) + block(0x74, 0x8000, entry + name) + data + block(0x7b, 0, b"")


class LocalArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = Desktop(Paths.for_user(self.root / "app", self.root / "user"))
        self.mods = self.app.mods
        self.path = self.root / "download.zip"
        for mock in (patch("launcher.runtime._processes", return_value={}),
                     patch.object(self.app.runtime, "info", return_value={"capabilities":{"mods": True}})):
            mock.start()
            self.addCleanup(mock.stop)

    def package(self, asset=b"one", code=b"addon", more=()):
        payload = [("Pack/Windows/mods/MyAddOn.asi", pe(code)), ("Pack/Windows/mods/helper.dll", pe()),
                   ("Pack/Windows/mods/config.ini", b"defaults"), ("Pack/Windows/mods/assets/art.png", asset),
                   ("readme.txt", b"docs"), *more]
        self.path.write_bytes(zip_bytes(payload))

    def test_full_package_import_update_rollback_and_player_files(self):
        self.package()
        self.app.import_mod(self.path, None)
        rows = self.mods.local_update_items()
        self.assertEqual(len(rows), 1)
        ident = rows[0]["id"]
        self.assertFalse(self.mods.active.exists())
        self.mods.set_enabled(ident, True)
        self.assertEqual((self.mods.active / "helper.dll").read_bytes(), pe())
        self.assertFalse(any(r["id"].startswith("manual-") for r in self.mods.list()["items"]))
        settings_file = self.mods.active / "config.ini"
        settings_file.write_bytes(b"player")
        asset = self.mods.active / "assets/art.png"
        self.package(asset=b"two")
        self.mods.import_file(self.path, expected=ident)
        self.assertEqual(asset.read_bytes(), b"two")
        self.mods.rollback_local(ident)
        self.assertEqual(asset.read_bytes(), b"one")
        self.mods.set_enabled(ident, False)
        self.assertFalse(asset.exists())
        self.assertFalse((self.mods.active / "helper.dll").exists())
        self.assertEqual(settings_file.read_bytes(), b"player")
        self.mods.prepare()
        self.assertEqual(settings_file.read_bytes(), b"player")

    def test_preexisting_identical_asset_remains_player_owned(self):
        self.package()
        self.app.import_mod(self.path, None)
        ident = self.mods.local_update_items()[0]["id"]
        asset = self.mods.active / "assets/art.png"
        asset.parent.mkdir(parents=True)
        asset.write_bytes(b"one")
        self.mods.set_enabled(ident, True)
        self.package(asset=b"two")
        self.mods.import_file(self.path, expected=ident)
        self.mods.set_enabled(ident, False)
        self.assertEqual(asset.read_bytes(), b"one")

    def test_failure_mid_install_rolls_back_files_and_switch(self):
        self.package()
        self.app.import_mod(self.path, None)
        ident = self.mods.local_update_items()[0]["id"]
        before = self.mods.registry.read_bytes()
        write = settings.atomic_bytes

        def fail(path, data):
            if path == self.mods.active / "helper.dll":
                raise OSError("locked")
            write(path, data)
        with patch.object(settings, "atomic_bytes", fail), self.assertRaises(OSError):
            self.mods.set_enabled(ident, True)
        self.assertFalse((self.mods.active / "MyAddOn.asi").exists())
        self.assertEqual(self.mods.registry.read_bytes(), before)

    def test_wrapped_author_zip_and_win64_plugins(self):
        self.path.write_bytes(zip_bytes([("Downloads/author.zip", zip_bytes([("win32/demo.dll", b"x86"),
                    ("x64/demo.dll", pe()), ("x64/demo.ini", b"keys")])), ("README.md", b"docs")]))
        self.app.import_mod(self.path, None)
        ident = self.mods.local_update_items()[0]["id"]
        self.mods.set_enabled(ident, True)
        self.assertEqual((self.mods.active / "demo.dll").read_bytes(), pe())
        self.assertEqual((self.mods.active / "demo.ini").read_bytes(), b"keys")

    def test_legacy_chinese_zip_keeps_resource_names(self):
        raw = zip_bytes([("demo.asi", pe()), ("ABCD/settings.ini", b"keys")])
        self.path.write_bytes(raw.replace(b"ABCD/settings.ini", "配置/settings.ini".encode("gbk")))
        result = self.app.import_mod(self.path, None)
        self.mods.set_enabled(result["importedId"], True)
        self.assertEqual((self.mods.active / "配置/settings.ini").read_bytes(), b"keys")

    def test_invalid_or_unsupported_archive_does_not_register_a_partial_mod(self):
        link = ZipInfo("extra.ini")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for extra in [("../escape.dll", pe()), ("Demo.asi", pe()), ("file.lnk", b"unknown"),
                      ("helper.dll", b"x86"), (link, b"target"), ("demo.asi/logo.png", b"overlap")]:
            with self.subTest(extra=extra[0]):
                self.path.write_bytes(zip_bytes([("demo.asi", pe()), extra]))
                with self.assertRaises(ValueError):
                    self.app.import_mod(self.path, None)
                self.assertFalse(self.mods.registry.exists())
        self.path.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "压缩包"):
            self.app.import_mod(self.path, None)

    @unittest.skipUnless(os.name == "nt", "Windows archive formats")
    def test_real_rar_and_7z_are_read_without_a_bundled_archiver(self):
        tar = Path(os.environ["SystemRoot"]) / "System32/tar.exe"
        if not tar.is_file():
            self.skipTest("Windows tar is missing")
        rar = self.root / "plugin.rar"
        rar.write_bytes(stored_rar(b"nested/demo.asi", pe()))
        self.app.import_mod(rar, None)
        self.assertEqual(self.mods.local_update_items()[0]["name"], "demo")
        seven = self.root / "plugin.7z"
        (self.root / "other.dll").write_bytes(pe())
        subprocess.run([str(tar), "-acf", str(seven), "-C", str(self.root), "other.dll"], check=True)
        self.app.import_mod(seven, None)
        self.assertEqual({r["name"] for r in self.mods.local_update_items()}, {"demo", "other"})
