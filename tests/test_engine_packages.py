"""Tests for optional, pinned, per-user engine package installation."""
import hashlib
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from launcher.engine_packages import EnginePackages, EngineRelease, _inventory_hash
from launcher.paths import Paths


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def _release(name, version, payload, source, members, exe):
    size, digest = len(payload), hashlib.sha256(payload).hexdigest()
    return EngineRelease(name, version, "https://example.org/" + name, source, size, digest,
                         _inventory_hash(members), exe)


class EnginePackagesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.paths = Paths(base / "library", base / "bundle", base / "user")
        self.archive_files = {
            "bin/larp.exe": b"fixture LARP x64 binary",
            "bin/D3D12/D3D12Core.dll": b"fixture DirectX runtime",
            "bin/fsr/amd_fidelityfx_loader_dx12.dll": b"fixture FidelityFX loader",
        }
        self.amd_members = {"Larp/" + name: data for name, data in self.archive_files.items()}
        self.amd_members["Larp/optional-installer.cmd"] = b"This release helper is never installed."
        self.amd_archive = self.make_archive(self.amd_members)
        self.darner_data = b"fixture standalone Darner x64 binary"
        self.darner_files = {"bin/darner.exe": {
            "bytes": len(self.darner_data), "sha256": hashlib.sha256(self.darner_data).hexdigest()}}
        self.releases = {
            "larp-amd": _release("LARP AMD", "v1.3.0", self.amd_archive, "https://example.org/amd",
                                 {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                                  for name, data in self.archive_files.items()}, "bin/larp.exe"),
            "darner": _release("Darner", "v2026.12.08.01", self.darner_data,
                               "https://example.org/darner", self.darner_files, "bin/darner.exe"),
        }
        self.calls = []
        self.fetch = self.respond
        self.packages = EnginePackages(self.paths, fetch=self.fetch)
        self.patcher = patch("launcher.engine_packages.PACKAGES", self.releases)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.member_patcher = patch("launcher.engine_packages._AMD_FILES", set(self.archive_files))
        self.member_patcher.start()
        self.addCleanup(self.member_patcher.stop)
        self.addCleanup(self.temp.cleanup)

    @staticmethod
    def make_archive(members):
        destination = io.BytesIO()
        with ZipFile(destination, "w") as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        return destination.getvalue()

    def respond(self, release, offset):
        self.calls.append((release, offset))
        if release.exe == "bin/larp.exe":
            payload = self.amd_archive
        else:
            payload = self.darner_data
        if offset:
            headers = {"Content-Range": f"bytes {offset}-{release.size - 1}/{release.size}"}
            return Response(payload[offset:], 206, headers)
        return Response(payload)

    def test_read_only_status_does_not_create_download_directories(self):
        result = self.packages.status("larp-amd")

        self.assertFalse(result["ready"])
        self.assertEqual(result["version"], "v1.3.0")
        self.assertEqual(result["keyboardCompatibility"], "classic")
        self.assertEqual(self.calls, [])
        self.assertFalse(self.paths.local.exists())

    def test_amd_archive_extracts_only_the_versioned_engine_inventory(self):
        result = self.packages.install("larp-amd")
        root = Path(result["path"])

        self.assertTrue(result["ready"])
        self.assertTrue((root / "manifest.json").is_file())
        for name, content in self.archive_files.items():
            self.assertEqual((root / name).read_bytes(), content)
        self.assertFalse((root / "optional-installer.cmd").exists())
        self.assertTrue(self.packages.install("larp-amd")["ready"])
        self.assertEqual(self.calls, [(self.releases["larp-amd"], 0)])

    def test_darner_release_installs_as_a_single_verified_executable(self):
        result = self.packages.install("darner")

        self.assertTrue(result["ready"])
        self.assertEqual(Path(result["executable"]).read_bytes(), self.darner_data)
        self.assertTrue((Path(result["path"]) / "manifest.json").exists())

    def test_invalid_prefix_from_previous_source_gets_one_clean_attempt(self):
        release = self.releases["darner"]
        partial = self.packages.root("darner").parent / (release.sha256 + ".part")
        partial.parent.mkdir(parents=True)
        partial.write_bytes(b"bad prefix")
        ready = self.packages.install("darner")
        self.assertTrue(ready["ready"])
        self.assertEqual(self.calls, [(release, len(b"bad prefix")), (release, 0)])

    def test_short_download_resumes_from_the_verified_partial_offset(self):
        stopped = self.releases["darner"]

        def response(release, offset):
            self.calls.append((release, offset))
            if offset:
                return Response(self.darner_data[offset:], 206,
                                {"Content-Range": f"bytes {offset}-{release.size - 1}/{release.size}"})
            return Response(self.darner_data[:9])

        self.packages.fetch = response
        with self.assertRaisesRegex(ValueError, "下载中断"):
            self.packages.install("darner")

        partial = self.packages.root("darner").parent / (stopped.sha256 + ".part")
        self.assertEqual(partial.read_bytes(), self.darner_data[:9])
        self.assertEqual(self.packages.status("darner")["state"], "error")
        self.packages.install("darner")
        self.assertEqual(self.calls, [(stopped, 0), (stopped, 9)])

    def test_unrecognized_release_and_corrupt_download_are_rejected(self):
        with self.assertRaises(ValueError):
            self.packages.status("unlisted")

        self.packages.fetch = lambda release, offset: Response(b"f" * (release.size + 1))
        with self.assertRaisesRegex(ValueError, "大小与发布记录"):
            self.packages.install("darner")

        self.assertFalse(self.packages.root("darner").exists())

    def test_repair_validates_again_and_preserves_a_user_file_in_the_old_folder(self):
        self.packages.install("darner")
        root = self.packages.root("darner")
        modified = b"modified local engine"
        (root / "bin" / "darner.exe").write_bytes(modified)
        (root / "user-notes.txt").write_text("My notes", encoding="utf8")
        manifest_path = root / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf8"))
        manifest["files"]["bin/darner.exe"] = {"bytes": len(modified), "sha256": hashlib.sha256(modified).hexdigest()}
        manifest_path.write_text(json.dumps(manifest), encoding="utf8")

        self.assertFalse(self.packages.status("darner")["ready"])
        self.assertTrue(self.packages.install("darner")["ready"])
        old = next(root.parent.glob(".repair-*"))
        self.assertEqual((old / "user-notes.txt").read_text(encoding="utf8"), "My notes")
        self.assertFalse((old / "bin" / "darner.exe").exists())

    def test_start_reports_progress_and_concurrent_calls_share_the_job(self):
        downloading, release_response = threading.Event(), threading.Event()

        def delayed(release, offset):
            downloading.set()
            if not release_response.wait(5):
                raise TimeoutError("test fixture timed out")
            return self.respond(release, offset)

        self.packages.fetch = delayed
        try:
            self.packages.start("darner")
            self.assertTrue(downloading.wait(2))
            self.assertEqual(self.packages.start("darner")["state"], "downloading")
            self.assertFalse(self.packages.root("darner").exists())
            self.assertEqual(self.packages.status("larp-amd")["state"], "available")
        finally:
            release_response.set()
        self.assertTrue(self.packages.install("darner")["ready"])
        self.assertEqual(len(self.calls), 1)

    def test_checksum_failure_drops_download_and_clean_retry_recovers(self):
        self.packages.fetch = lambda release, offset: Response(b"x" * release.size)
        with self.assertRaisesRegex(ValueError, "校验"):
            self.packages.install("darner")
        self.assertFalse(any(self.packages.root("darner").parent.glob("*.part")))
        self.assertFalse(self.packages.status("darner")["ready"])
        self.packages.fetch = self.respond
        self.assertTrue(self.packages.install("darner")["ready"])


if __name__ == "__main__":
    unittest.main()
