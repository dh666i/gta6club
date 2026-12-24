import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from launcher.graphics_sdk import GraphicsSDK
from launcher.paths import Paths
from tools import make_distribution as distribution


def record(data):
    return len(data), hashlib.sha256(data).hexdigest()


class PublicGraphicsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.paths = Paths(self.base/"profile", self.base/"program", self.base/"user")
        self.files = {"nvngx_dlss.dll":b"model","nvngx_dlssg.dll":b"generation","sl.common.dll":b"helper"}
        self.core = {k:record(v) for k,v in self.files.items() if k.startswith("nvngx")}
        self.streamline = {"sl.common.dll":record(self.files["sl.common.dll"])}
        for key, data in (("NGX",self.core),("SL",self.streamline)):
            mock=patch("launcher.graphics_sdk."+key, data)
            mock.start()
            self.addCleanup(mock.stop)

    def test_checked_download_stays_in_profile_and_retry_is_idempotent(self):
        calls = []
        def fetch(n):
            calls.append(n)
            return io.BytesIO(self.files[n])
        sdk = GraphicsSDK(self.paths,fetch)
        self.assertFalse(sdk.status()["ready"])
        self.assertFalse(sdk.root.parent.exists())
        self.assertTrue(sdk.install()["ready"])
        self.assertEqual(set(calls), set(self.core))
        self.assertTrue(sdk.install()["ready"])
        self.assertEqual(len(calls),len(self.core))
        self.assertFalse((self.paths.bundle/"runtime").exists())
        extra=self.base/"sl";extra.mkdir()
        (extra/"sl.common.dll").write_bytes(self.files["sl.common.dll"])
        self.assertTrue(sdk.import_from(extra)["streamlineReady"])

    def test_tampered_file_never_completes_the_component_set(self):
        sdk=GraphicsSDK(self.paths,lambda n:io.BytesIO(self.files[n]+b"X" if n.endswith("g.dll") else self.files[n]))
        with self.assertRaises(ValueError):
            sdk.install()
        self.assertFalse(sdk.status()["ready"])
        self.assertFalse(sdk.root.exists())

    def test_import_copies_only_verified_libraries(self):
        folder=self.base/"imports";folder.mkdir()
        for k,v in self.files.items():(folder/k).write_bytes(v)
        (folder/"user-config.json").write_bytes(b"personal")
        sdk=GraphicsSDK(self.paths)
        self.assertTrue(sdk.import_from(folder)["streamlineReady"])
        self.assertEqual(set(p.name for p in sdk.root.iterdir()),set(self.files))
        (folder/"sl.common.dll").write_bytes(b"other version")
        with self.assertRaises(ValueError):
            sdk.import_from(folder)
        self.assertTrue(sdk.status()["streamlineReady"])


class DistributionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.r=self.root/"runtime/Larp"
        self.r.mkdir(parents=True)
        self.keep=distribution.STATIC_RUNTIME | {"bin/shader-replace/nvidia-od/heap-2097152/0123456789abcdef.compute.dxil"}
        self.forbid={"bin/dlss/nvngx_dlss.dll","mods/user.dll","mods/ghst-trainer.ini","bin/vcruntime140.dll",
                     "bin/shader-replace/user-session.log","saves/file","backups/personal.zip","bin/larp123.exe",
                     "bin/shader-replace/unrecognized/1123456789abcdef.compute.dxil"}
        for name in self.keep | self.forbid:
            p=self.r/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(name.encode())
        info={"coreVersion":"v1","trainerVersion":"v2","coreCommit":"a","trainerCommit":"b","platform":"win",
              "userData":"SECRET","files":{n:{"bytes":len(n),"sha256":record(n.encode())[1]} for n in self.keep|self.forbid}}
        (self.r/"manifest.json").write_text(json.dumps(info))

    def test_full_bundle_excludes_undeclared_and_even_manifest_listed_private_files(self):
        result,meta=distribution.selected_runtime(self.r)
        self.assertEqual({n.removeprefix("runtime/Larp/") for n in result},self.keep)
        self.assertEqual(set(json.loads(meta)["files"]),self.keep)
        self.assertNotIn(b"SECRET",meta)

    def test_altered_public_runtime_aborts_packaging(self):
        (self.r/"bin/larp.exe").write_bytes(b"incomplete")
        with self.assertRaisesRegex(ValueError,"different content"):
            distribution.selected_runtime(self.r)

    def test_private_local_path_cannot_enter_archive(self):
        for path in ("../profile/settings.json","/tmp/output","C:/Users/Owner","bin\\..\\save"):
            with self.assertRaises((OSError,ValueError)):
                distribution.checked_path(self.r,path)
        bad=self.root/"no-source.zip"
        with zipfile.ZipFile(bad,"w") as z:z.writestr("LARP.patch","x")
        with self.assertRaisesRegex(ValueError,"incomplete"):
            distribution.public_sources(bad)

