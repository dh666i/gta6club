"""Use harmless desktop fixtures to exercise the same Windows double-click entry as the release."""

import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import zipfile

from launcher.single_format import CATALOG, MAGIC, TRAILER, inspect_entry
from launcher import __version__
from tools import make_single as build

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.4.0"


class SingleFormatTests(unittest.TestCase):
    def test_all_visible_release_versions_match_the_backend(self):
        host = (ROOT/"desktop/Host.cs").read_text("utf-8")
        for field in ("AssemblyVersion", "AssemblyFileVersion"):
            self.assertIn(field+'("'+__version__+'.0")', host)
        self.assertIn('assemblyIdentity version="'+__version__+'.0"', (ROOT/"desktop/app.manifest").read_text("utf-8"))
        self.assertIn('id="version">v'+__version__+'<', (ROOT/"ui/index.html").read_text("utf-8"))
        notes = (ROOT/"ui/release-notes.js").read_text("utf-8")
        versions = re.findall(r'version:\s*"(v[0-9.]+)"', notes)
        self.assertEqual(versions[0], "v"+__version__)
        self.assertEqual(len(set(versions)), len(versions))

    def test_on_demand_extensions_are_excluded_from_the_offline_payload(self):
        from launcher import component_sources as sources
        snapshot = json.loads((ROOT / "launcher" / sources.EXTENSION_INDEX).read_bytes())
        rows = sources.extension_records(snapshot)
        self.assertTrue(sources.MIRRORED_EXTENSIONS - sources.PENDING_DOWNLOADS.keys() <= {r["id"] for r in rows})
        self.assertFalse(any(sources.awaiting_review(r) for r in rows))
        self.assertTrue(all(n.startswith("licenses/") for n in build.EXTENSION_NOTICES))

    def test_inventory_is_deterministic_and_ambiguous_names_are_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "payload.zip"
            build.write_payload(path, VERSION, {"ui/index.html": b"hi", "main.bin": b"x"})
            first = path.read_bytes()
            build.write_payload(path, VERSION, {"main.bin": b"x", "ui/index.html": b"hi"})
            self.assertEqual(path.read_bytes(), first)
            for name in ("../other.save", "C:/Users/Name/file", "/other", "ui\\x.js", "ui/NUL.txt",
                         "ui/file:stream", "ui/dir.", "desktop/COM1", "../player/config.json", "ui/.editor"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    build.write_payload(path, VERSION, {name: b"test"})
            for rows in ({"a": b"", "A": b""}, {"a": b"", "a/b": b""}, {CATALOG: b""}):
                with self.assertRaises(ValueError):
                    build.write_payload(path, VERSION, rows)
            with self.assertRaises(ValueError):
                build._web_url("http://untrusted.example/releases.json")
            self.assertEqual(build._web_url("http://127.0.0.1:8765/release.json"),
                             "http://127.0.0.1:8765/release.json")

    def test_trailer_digest_version_and_signed_image_layout(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            zip_path = base / "payload.zip"
            build.write_payload(zip_path, VERSION, {"a": b"fixture"})
            data = zip_path.read_bytes()
            digest = hashlib.sha256(data).digest()
            stub = bytearray(512)
            stub[:2] = b"MZ"; struct.pack_into("<I", stub, 60, 96)
            stub[96:100] = b"PE\0\0"; struct.pack_into("<H", stub, 116, 240)
            opt = 120
            struct.pack_into("<H", stub, opt, 0x20B)
            struct.pack_into("<I", stub, opt + 108, 16)
            footer = TRAILER.pack(MAGIC, len(data), digest)
            aligned = (len(stub) + len(data) + len(footer) + 7) & ~7
            certificate_bytes = bytes(72_000)
            struct.pack_into("<II", stub, opt + 112 + 32, aligned, len(certificate_bytes))
            exe = base / "Club.exe"
            exe.write_bytes((stub + data + footer).ljust(aligned, b"\0") + certificate_bytes)
            info = inspect_entry(exe)
            self.assertEqual((info["offset"], info["size"], info["sha256"], info["version"]),
                             (512, len(data), digest.hex(), VERSION))
            image = bytearray(exe.read_bytes())
            image[512 + 35] ^= 1
            exe.write_bytes(image)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                inspect_entry(exe)
            for truncated in (stub, bytes(stub) + data + footer[:-3], b"MZnot-a-release"):
                exe.write_bytes(truncated)
                with self.assertRaises(ValueError):
                    inspect_entry(exe)


@unittest.skipUnless(os.name == "nt" and
    (Path(os.environ.get("WINDIR", r"C:\Windows"))/"Microsoft.NET/Framework64/v4.0.30319/csc.exe").is_file(),
    "Windows .NET Framework compiler required for the single-file GUI fixture")
class StandaloneStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiled = tempfile.TemporaryDirectory(prefix="club-entry-fixture-")
        cls.addClassCleanup(cls.compiled.cleanup)
        cls.build_dir = Path(cls.compiled.name)
        shell_source = cls.build_dir / "HostFixture.cs"
        shell_source.write_text('''using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
class HostFixture {
    static void Main() {
        string root=Environment.GetEnvironmentVariable("LOCALAPPDATA");
        string id=Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture);
        string[] lines={Environment.GetEnvironmentVariable("GTA6CLUB_ENTRY_EXE"),
            Environment.CurrentDirectory,Environment.GetEnvironmentVariable("GTA6CLUB_DISTRIBUTION"),
            Environment.GetEnvironmentVariable("GTA6CLUB_UPDATE_ACK") ?? "",
            File.ReadAllText(Path.Combine(Environment.CurrentDirectory,"ui","index.html"))};
        string target=Path.Combine(root,"fixture-"+id+".txt");
        File.WriteAllLines(target+".part",lines,new UTF8Encoding(false));
        File.Move(target+".part",target);
        int hold=150;int.TryParse(Environment.GetEnvironmentVariable("FIXTURE_HOLD_MS") ?? "150",out hold);
        Thread.Sleep(hold);
    }
}''', encoding="ascii")
        shell = cls.build_dir / "HostFixture.exe"
        csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/out:"+str(shell),
                        str(shell_source)], check=True)
        payload = cls.build_dir / "fixture.zip"
        build.write_payload(payload, VERSION, {"GTA 6 Club.exe": shell, "desktop/backend.exe": b"placeholder",
                                               "ui/index.html": b"clean fixture", "licenses/plain.txt": b"notice"})
        digest = hashlib.sha256(payload.read_bytes()).hexdigest()
        stub = build.compile_entry(ROOT, cls.build_dir, VERSION, digest)
        cls.fixture = cls.build_dir / "entry.exe"
        build.join_entry(stub, payload, cls.fixture)
        cls.key = VERSION + "-" + digest[:16]

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="club-single-run-")
        self.addCleanup(scratch.cleanup)
        self.temp = Path(scratch.name).resolve()
        self.profile = self.temp / "separate LOCALAPPDATA"
        self.profile.mkdir()
        self.launch_dir = self.temp / "一个文件 One EXE"
        self.launch_dir.mkdir()
        self.entry = self.launch_dir / "GTA 6 Club.exe"
        shutil.copyfile(self.fixture, self.entry)
        self.cache = self.profile / "GTA6Club" / "app" / self.key
        self.env = {**os.environ, "LOCALAPPDATA": str(self.profile)}
        self.env.pop("GTA6CLUB_UPDATE_ACK", None)
        self.env.pop("GTA6CLUB_UPDATE_TARGET", None)

    def run_entry(self, count=1, location=None):
        path = location or self.entry
        prior = set(self.profile.glob("fixture-*.txt"))
        jobs = [subprocess.Popen([str(path)], cwd=str(self.temp), env=self.env) for _ in range(count)]
        try:
            for job in jobs:
                self.assertEqual(job.wait(timeout=16),0)
        finally:
            for job in jobs:
                if job.poll() is None:
                    job.kill()
                    job.wait(timeout=4)
        limit = time.monotonic()+10
        while time.monotonic()<limit:
            markers = set(self.profile.glob("fixture-*.txt"))-prior
            if len(markers)==count: break
            time.sleep(.04)
        self.assertEqual(len(markers),count)
        # Let the harmless fixture leave so the next repair can rename its cached image.
        time.sleep(.24)
        return [(f, f.read_text(encoding="utf-8").splitlines()) for f in markers]

    def test_true_single_file_fresh_user_repeated_launch_moved_entry_and_handshake(self):
        self.assertEqual(len(list(self.launch_dir.iterdir())),1)
        self.assertFalse(self.cache.exists())
        token = "1a" * 16
        self.env.update(GTA6CLUB_UPDATE_ACK=token, GTA6CLUB_UPDATE_TARGET=hashlib.sha256(self.entry.read_bytes()).hexdigest())
        marker, result = self.run_entry()[0]
        self.assertEqual(result, [str(self.entry),str(self.cache),"single",token,"clean fixture"])
        self.assertEqual(len(list(self.launch_dir.iterdir())),1)
        ack_path = self.profile / "GTA6Club/exe-updater" / (token+".child.json")
        process = json.loads(ack_path.read_bytes())
        self.assertEqual(process["pid"],int(marker.stem.split("-")[-1]))
        self.assertGreater(process["startedTicks"],0)
        mtime = (self.cache/"GTA 6 Club.exe").stat().st_mtime_ns
        elsewhere = self.temp / "名字可以自己改.exe"
        shutil.move(self.entry,elsewhere)
        result = self.run_entry(location=elsewhere)[0][1]
        self.assertEqual(result[0],str(elsewhere))
        self.assertEqual((self.cache/"GTA 6 Club.exe").stat().st_mtime_ns, mtime)

    def test_parallel_launch_and_same_size_modified_or_missing_files_repaired(self):
        result = self.run_entry(2)
        self.assertEqual({x[1][1] for x in result},{str(self.cache)})
        expected = b"clean fixture"
        altered = self.cache / "ui/index.html"
        mtime = altered.stat().st_mtime
        altered.write_bytes(b"x"*len(expected))
        os.utime(altered,(mtime,mtime))
        (self.cache/"licenses/plain.txt").unlink()
        (self.cache/"unknown-owner-file.txt").write_bytes(b"mine")
        player = self.profile / "GTA6Club/library/config.json"
        player.parent.mkdir()
        player.write_bytes(b"player data")
        self.run_entry()
        self.assertEqual(altered.read_bytes(),expected)
        self.assertEqual((self.cache/"licenses/plain.txt").read_bytes(),b"notice")
        backups = [d for d in self.cache.parent.glob(".replaced-*") if d.is_dir()]
        self.assertEqual(len(backups),1)
        self.assertEqual((backups[0]/"unknown-owner-file.txt").read_bytes(),b"mine")
        self.assertEqual(player.read_bytes(), b"player data")

    def test_nested_junction_is_quarantined_without_touching_its_target(self):
        self.run_entry()
        outside = self.temp/"outside"
        outside.mkdir()
        (outside/"must-remain").write_bytes(b"original")
        # A junction can be created by an ordinary user on local NTFS volumes.
        kernel = self.cache/"rogue-dir"
        job = subprocess.run(["powershell.exe","-NoProfile","-Command",
                              "New-Item -ItemType Junction -Path $env:TEST_JUNCTION -Target $env:TEST_TARGET | Out-Null"],
                             env={**self.env,"TEST_JUNCTION":str(kernel),"TEST_TARGET":str(outside)},capture_output=True)
        if job.returncode or not kernel.is_dir():
            self.skipTest("directory junction could not be created on the fixture volume")
        self.run_entry()
        self.assertEqual((outside/"must-remain").read_bytes(),b"original")
        self.assertFalse((self.cache/"rogue-dir").exists())

    def test_locked_corrupted_generation_can_be_repaired_while_an_old_caller_is_alive(self):
        self.env["FIXTURE_HOLD_MS"]="2800"
        self.run_entry()
        self.env.pop("FIXTURE_HOLD_MS")
        (self.cache/"ui/index.html").write_bytes(b"altered bytes")
        result=self.run_entry()[0][1]
        self.assertEqual(result[-1],"clean fixture")
        selected = Path(result[1])
        repeat=self.run_entry()[0][1]
        self.assertEqual(Path(repeat[1]),selected)
        self.assertEqual((selected/"ui/index.html").read_bytes(),b"clean fixture")
        # The original Windows fixture still owns an image handle; let it exit normally.
        time.sleep(2.4)

