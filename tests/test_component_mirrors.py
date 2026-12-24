import hashlib
import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from launcher import __version__, engine_packages, fidelityfx
from launcher.component_mirrors import ReleaseAsset, release_assets
from launcher.paths import Paths


class Response(io.BytesIO):
    def __init__(self, data, status=200, **headers):
        super().__init__(data)
        self.status = status
        self.headers = headers


class Publisher:
    def __init__(self, name, data):
        self.project = (name, ("player", "launcher"))
        self.provider = name
        self.data = data
        self.requests = []

    def open(self, url, accept, *, headers, timeout):
        self.requests.append((url, headers, timeout))
        if headers.get("Range") == "bytes=0-3":
            return Response(self.data[:4], 206, **{"Content-Range": f"bytes 0-3/{len(self.data)}"})
        return Response(self.data)


def packed(files):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def record(data):
    return len(data), hashlib.sha256(data).hexdigest()


class ComponentMirrorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.paths = Paths(base / "library", base / "program", base / "profile")

    def asset(self, name, data):
        channel = Publisher(name, data)
        return ReleaseAsset(channel, f"https://{name}.com/player/launcher/file", len(data))

    def test_fast_available_attachment_is_usable_before_other_site_answers(self):
        unblock = threading.Event()
        payload = b"PK\x03\x04component"
        slow, fast = Publisher("github", payload), Publisher("gitee", payload)
        original = slow.open
        def delayed(*args, **kw):
            unblock.wait(4)
            return original(*args, **kw)
        slow.open = delayed
        self.addCleanup(unblock.set)
        with patch("launcher.component_mirrors.configured_channels", return_value=[slow, fast]):
            candidates = release_assets(self.paths, "sample.zip", size=len(payload))
            first = next(candidates)
            self.assertEqual(first.provider, "gitee")
            self.assertEqual(fast.requests[0][0],
                             f"https://gitee.com/player/launcher/releases/download/v{__version__}/sample.zip")
            self.assertEqual(fast.requests[0][1]["Range"], "bytes=0-3")
            self.assertFalse(unblock.is_set())
            unblock.set()
            self.assertEqual(next(candidates).provider, "github")

    def test_html_or_wrong_size_response_does_not_advertise_a_component(self):
        channels = [Publisher("gitee", b"<html>login"), Publisher("github", b"PK\x03\x04wrong-size")]
        with patch("launcher.component_mirrors.configured_channels", return_value=channels):
            self.assertFalse(list(release_assets(self.paths, "sample.zip", size=11)))

    def test_cnb_probes_shared_components_and_keeps_versioned_fallback(self):
        data = b"MZ-test"
        cnb, gitee = Publisher("cnb", data), Publisher("gitee", data)
        with patch("launcher.component_mirrors.configured_channels", return_value=[gitee, cnb]):
            assets = list(release_assets(self.paths, "darner.exe", size=len(data), cnb_filename="darner-upstream.exe"))
        self.assertEqual([a.provider for a in assets], ["cnb", "gitee"])
        self.assertEqual(assets[0].url, "https://cnb.cool/player/launcher/-/releases/download/components/darner-upstream.exe")
        self.assertTrue(assets[1].url.endswith(f"/v{__version__}/darner.exe"))

    def test_cnb_timeout_does_not_block_a_healthy_mirror(self):
        data = b"MZ-test"
        cnb, gitee = Publisher("cnb", data), Publisher("gitee", data)
        unblock = threading.Event()
        self.addCleanup(unblock.set)
        original = cnb.open
        def delayed(*args, **kwargs):
            unblock.wait(4)
            return original(*args, **kwargs)
        cnb.open = delayed
        with patch("launcher.component_mirrors.configured_channels", return_value=[cnb, gitee]), \
                patch("launcher.component_mirrors._CNB_GRACE", 0.03):
            candidates = release_assets(self.paths, "test.exe")
            self.assertEqual(next(candidates).provider, "gitee")
            unblock.set()
            self.assertEqual(next(candidates).provider, "cnb")

    def test_damaged_mirror_is_ignored_before_downloading_the_valid_darner(self):
        data = b"MZdarner sample"
        size, digest = record(data)
        manifest = {"bin/darner.exe": {"bytes": size, "sha256": digest}}
        original = engine_packages.PACKAGES["darner"]
        engine = engine_packages.replace(original, size=size, sha256=digest,
                                         inventory_sha256=engine_packages._inventory_hash(manifest))
        sdk = engine_packages.EnginePackages(self.paths)
        bad = self.asset("gitee", b"MZ" + b"?" * (size - 2))
        good = self.asset("github", data)
        with patch.dict(engine_packages.PACKAGES, {"darner": engine}), \
                patch.object(engine_packages, "release_assets", return_value=[bad, good]) as probe:
            result = sdk.install("darner")
            self.assertTrue(result["ready"], result)
            self.assertEqual(result["provider"], "github")
            self.assertEqual(Path(result["executable"]).read_bytes(), data)
            self.assertTrue(sdk.install("darner")["ready"])
            probe.assert_called_once()

    def test_fsr_validates_an_archive_and_each_library_before_publishing(self):
        files = {name: name.encode() for name in fidelityfx.FILES}
        good = packed({**files, "unwanted.dll": b"unrelated"})
        bad = bytearray(good)
        bad[40] ^= 1
        spec = {name: record(data) for name, data in files.items()}
        releases = [self.asset("github", bytes(bad)), self.asset("gitee", good)]
        with patch.object(fidelityfx, "FILES", spec), \
                patch.object(fidelityfx, "RELEASE_SHA256", record(good)[1]), \
                patch.object(fidelityfx, "release_assets", return_value=releases) as probe:
            sdk = fidelityfx.FidelityFX(self.paths)
            self.assertTrue(sdk.install()["ready"])
            self.assertEqual({p.name for p in sdk.root.iterdir()}, set(files))
            self.assertTrue(sdk.install()["ready"])
            probe.assert_called_once()


if __name__ == "__main__":
    unittest.main()
