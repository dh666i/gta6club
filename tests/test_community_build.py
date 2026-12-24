"""The source build must be able to use an independently populated cache."""
import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import prepare_build as build


def record(data, **extra):
    return dict(size=len(data), sha256=hashlib.sha256(data).hexdigest(), **extra)


class CommunityBuildTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.package = self.root / "cache" / "example.zip"
        self.package.parent.mkdir()
        with ZipFile(self.package, "w") as archive:
            archive.writestr("member", b"expected")
            archive.writestr("extra", b"not listed")
        self.entry = record(b"expected", member="member")
        self.dest = self.root / "src" / "tools" / "test.dat"
        self.assets = {self.package.name: record(self.package.read_bytes(), files={"tools/test.dat": self.entry})}

    def restore(self):
        with patch.object(build, "ROOT", self.root / "src"), patch.object(build, "build_opener") as network:
            build.prepare(self.package.parent, offline=True, assets=self.assets)
            network.assert_not_called()

    def test_only_selected_members_are_installed(self):
        self.restore()
        self.assertEqual(self.dest.read_bytes(), b"expected")
        self.assertFalse(list(self.root.rglob("extra")))

    def test_preserve_local_edits(self):
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(b"my local version")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.restore()
        self.assertEqual(self.dest.read_bytes(), b"my local version")

    def test_refuse_damaged_package_offline(self):
        self.package.write_bytes(b"corrupt")
        with self.assertRaises(FileNotFoundError):
            self.restore()
        self.assertFalse(self.dest.exists())

    def test_member_hash_is_checked_before_installation(self):
        self.entry["sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.restore()
        self.assertFalse(self.dest.exists())

    def test_short_or_long_response_leaves_old_cache_intact(self):
        previous = self.package.read_bytes()
        for body in (b"x", b"xxxx"):
            with self.assertRaisesRegex(ValueError, "length"):
                build.write_stream(BytesIO(body), self.package, record(b"xx"))
            self.assertEqual(self.package.read_bytes(), previous)

    def test_output_paths_are_relative(self):
        for path in ("../outside", "test/../outside", "/abs", r"..\bad", "D:/absolute", "name:stream"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                build.inside(self.root, path)

    def test_allow_only_configured_https_hosts(self):
        for url in ("http://cnb.cool/path", "https://example.org/", "https://cnb.cool@example.org/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                build.checked_url(url)
