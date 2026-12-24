import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from launcher.paths import Paths
from launcher.updates import APP, MANIFEST, REQUIRED, WORK, Updates, apply_pending, make_package, version_key


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture_bytes(version, name):
    if name == APP + ".config":
        return b'<?xml version="1.0"?><configuration><!--' + version.encode() + b'--></configuration>'
    return (version + " " + name).encode()


def create_exe(folder, version):
    path = folder / (version + ".exe")
    if os.name == "nt":
        source = folder / (version + ".cs")
        source.write_text('using System.IO;\n[assembly:System.Reflection.AssemblyFileVersion("' + version + '.0")]\n'
                          'class Fixture { static void Main() { File.WriteAllText("fixture-restarted.txt", "'
                          + version + '"); } }', encoding="utf-8")
        compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(compiler), "/nologo", "/target:winexe", "/out:" + str(path), str(source)],
                       check=True, capture_output=True)
    else:
        path.write_bytes(("release " + version).encode())
    return path


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiled = tempfile.TemporaryDirectory()
        cls.executables = {v: create_exe(Path(cls.compiled.name), v) for v in ("0.1.0", "0.1.1")}

    @classmethod
    def tearDownClass(cls):
        cls.compiled.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        directory = Path(self.tmp.name).resolve()
        self.paths = Paths(directory / "user hub", directory / "GTA 6 Club", directory / "app state")
        self.root = self.paths.bundle
        self.next = directory / "next build"
        for base, version in ((self.root, "0.1.0"), (self.next, "0.1.1")):
            for name in REQUIRED:
                f = base / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(fixture_bytes(version, name))
            shutil.copyfile(self.executables[version], base / APP)
        self.zip = directory / "build 0.1.1.zip"
        make_package(self.next, self.zip, "0.1.1")
        self.spawns = []
        self.u = Updates(self.paths, current="0.1.0", start_helper=lambda *args: self.spawns.append(args))
        self.guard = patch("launcher.runtime.game_running", return_value=False)
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def install(self):
        candidate = self.u.inspect(self.zip)
        self.assertEqual(candidate["state"], "available")
        return self.u.install(candidate["candidate"]["token"])

    def assert_state(self, expected):
        for name in REQUIRED:
            self.assertEqual((self.root / name).read_bytes(), (expected / name).read_bytes() if expected != self.root
                             else (self.executables["0.1.0"].read_bytes() if name == APP else fixture_bytes("0.1.0", name)),
                             name)

    def test_semver_and_offline_scan(self):
        self.assertLess(version_key("v1.0.0-rc.2"), version_key("1.0.0-rc.11"))
        self.assertLess(version_key("0.1.1-rc.3"), version_key("0.1.1"))
        self.assertEqual(version_key("0.1.0+local"), version_key("v0.1.0"))
        with self.assertRaises(ValueError):
            version_key("0.1.0-01")
        self.assertEqual(self.u.status()["state"], "unchecked")
        self.assertEqual(self.u.check()["state"], "empty")
        releases = self.root / "releases"
        releases.mkdir()
        make_package(self.root, releases / "current.zip", "v0.1.0")
        (releases / "damaged.zip").write_bytes(b"corrupted")
        current = self.u.check()
        self.assertEqual(current["state"], "current")
        self.assertTrue(current["warnings"])
        with self.assertRaises(ValueError):
            self.u.install(current["candidate"]["token"])
        inbox = self.paths.local / "updates"
        inbox.mkdir()
        shutil.copyfile(self.zip, inbox / "next.zip")
        newer = self.u.check()
        self.assertEqual(newer["candidate"]["version"], "v0.1.1")
        old = Updates(self.paths, current="0.2.0")
        older = old.inspect(self.zip)
        self.assertEqual(older["state"], "older")
        with self.assertRaises(ValueError):
            old.install(older["candidate"]["token"])
        self.assertFalse((self.root / WORK).exists())

    def test_real_file_replacement_and_relaunch_preserve_personal_data(self):
        sentinels = [self.root / "runtime/Larp/mods/third-party.ini", self.root / "runtime/Larp/bin/larp.exe",
                     self.paths.hub / "hub-config.json", self.paths.local / "backups/save.zip",
                     self.root / "ui/assets/my-personal.png"]
        for path in sentinels:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"keep")
        old_bytes = (self.root / APP).read_bytes()
        result = self.install()
        self.assertEqual(result["state"], "applying")
        self.assertEqual((self.root / APP).read_bytes(), old_bytes)
        self.assertEqual(len(self.spawns), 1)
        self.assertEqual(self.spawns[0][2], "--apply-club-update")
        self.assertEqual(Path(self.spawns[0][0]).read_bytes(), (self.root / "desktop/backend.exe").read_bytes())
        def restart(exe, cwd):
            self.assertEqual(exe, self.root / APP)
            self.assertEqual(cwd, self.root)
            # Execute only the independently compiled miniature fixture.
            if os.name == "nt":
                subprocess.run([str(exe)], check=True, cwd=str(cwd), timeout=10)
        self.assertTrue(apply_pending(self.paths, restart))
        self.assert_state(self.next)
        if os.name == "nt":
            self.assertEqual((self.root / "fixture-restarted.txt").read_text(), "0.1.1")
        self.assertTrue(all(f.read_bytes() == b"keep" for f in sentinels))
        self.assertTrue(self.u.status()["lastResult"]["ok"])
        self.assertFalse((self.root / WORK).exists())

    def test_tampered_incomplete_or_wrong_product_never_stages(self):
        for variant in ("hash", "missing", "outside", "link", "wrong-product", "traversal"):
            path = self.zip.with_name(variant + ".zip")
            with zipfile.ZipFile(self.zip) as src, zipfile.ZipFile(path, "w") as out:
                manifest = json.loads(src.read(MANIFEST))
                for item in src.infolist():
                    if item.filename == MANIFEST:
                        continue
                    content = src.read(item)
                    if item.filename == "app/ui/app.js":
                        if variant == "hash":
                            content = bytes(b ^ 7 for b in content)
                        if variant == "missing":
                            continue
                        if variant == "link":
                            item.create_system = 3
                            item.external_attr = (stat.S_IFLNK | 0o777) << 16
                    out.writestr(item, content)
                if variant in {"outside", "traversal"}:
                    name = "runtime/Larp/mods/user.ini" if variant == "outside" else "ui/../secrets.txt"
                    manifest["files"][name] = {"size":1, "sha256":sha(b"x")}
                    out.writestr("app/" + name, b"x")
                if variant == "wrong-product":
                    manifest["product"] = "Other product"
                out.writestr(MANIFEST, json.dumps(manifest))
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                self.u.inspect(path)
            self.assertFalse((self.root / WORK).exists())
        selected = self.u.inspect(self.zip)
        self.zip.write_bytes(b"file changed after inspection")
        with self.assertRaises(ValueError):
            self.u.install(selected["candidate"]["token"])
        self.assertFalse((self.root / WORK).exists())
        self.assert_state(self.root)

    def test_real_windows_file_lock_rolls_back_and_retry_succeeds(self):
        self.install()
        protected = self.root / "ui/style.css"
        if os.name == "nt":
            with protected.open("rb"):
                self.assertFalse(apply_pending(self.paths))
        else:
            from launcher import updates
            copy = updates._copy_checked
            def busy(source, dest, expect):
                if dest == protected and "payload" in source.parts:
                    raise PermissionError("fixture lock")
                return copy(source, dest, expect)
            with patch.object(updates, "_copy_checked", side_effect=busy):
                self.assertFalse(apply_pending(self.paths))
        self.assert_state(self.root)
        self.assertFalse(self.u.status()["lastResult"]["ok"])
        self.install()
        self.assertTrue(apply_pending(self.paths))
        self.assert_state(self.next)

    def test_interrupted_apply_is_recovered_on_next_start(self):
        self.install()
        pending = self.root / WORK / "pending.json"
        job = json.loads(pending.read_bytes())
        job["phase"] = "applying"
        pending.write_text(json.dumps(job), encoding="utf-8")
        shutil.copyfile(self.next / APP, self.root / APP)
        self.assertFalse(apply_pending(self.paths))
        self.assert_state(self.root)
        self.assertFalse(pending.exists())

    def test_interrupted_rollback_resumes_without_overwriting_a_user_change(self):
        self.install()
        pending = self.root / WORK / "pending.json"
        job = json.loads(pending.read_bytes())
        job["phase"] = "applying"
        pending.write_text(json.dumps(job), encoding="utf-8")
        target = self.root / "ui/app.js"
        before = target.read_bytes()
        target.write_bytes(b"modified outside updater")
        with self.assertRaises(ValueError):
            apply_pending(self.paths)
        self.assertEqual(target.read_bytes(), b"modified outside updater")
        self.assertTrue(pending.exists())
        target.write_bytes(before)
        self.assertFalse(apply_pending(self.paths))
        self.assert_state(self.root)

    def test_failure_to_start_new_app_restores_old_version(self):
        self.install()
        versions = []
        def restart(exe, base):
            versions.append(exe.read_bytes())
            if len(versions) == 1:
                raise OSError("fixture cannot start selected binary")
        self.assertFalse(apply_pending(self.paths, restart))
        self.assertEqual(versions, [self.executables["0.1.1"].read_bytes(), self.executables["0.1.0"].read_bytes()])
        self.assert_state(self.root)

    def test_install_refuses_a_changed_package_or_running_game(self):
        token = self.u.inspect(self.zip)["candidate"]["token"]
        with self.assertRaises(ValueError):
            self.u.install("invalid")
        with patch("launcher.runtime.game_running", return_value=True), self.assertRaises(ValueError):
            self.u.install(token)
        self.assertFalse((self.root/WORK).exists())

    def test_existing_unrelated_work_directory_is_preserved(self):
        tx = self.root / WORK
        tx.mkdir()
        (tx / "personal").write_bytes(b"my file")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual((tx/"personal").read_bytes(), b"my file")


if __name__ == "__main__":
    unittest.main()

