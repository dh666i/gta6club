import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from launcher import radio_tools as tools, work_input
from launcher.paths import Paths
from launcher.visual_packages import Package


def spec(data):
    return len(data), hashlib.sha256(data).hexdigest()


class RadioToolsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = Paths.for_user(self.root / "bundle", self.root / "player")
        idle = patch.object(tools, "game_running", return_value=False)
        idle.start()
        self.addCleanup(idle.stop)

    def package(self, ident, files, expected):
        archive = self.root / (ident + ".zip")
        with ZipFile(archive, "w") as z:
            for name, content in files.items():
                z.writestr(name, content)
        package = Package("https://example.org/" + archive.name, *spec(archive.read_bytes()), expected)
        change = patch.dict(tools.ARCHIVES, {ident: package})
        change.start()
        self.addCleanup(change.stop)
        return archive

    def test_radio_installs_next_to_host_and_never_removes_local_data(self):
        host = self.paths.bundle / work_input.BUNDLE_FOLDER / work_input.HOST
        host.parent.mkdir(parents=True)
        host.write_bytes(b"fixture host")
        files = {tools.ASI: b"fixture radio", tools.WEB: b"fixture console"}
        expected = {name: spec(data) for name, data in files.items()}
        archive = self.package(tools.RADIO, {"mods/" + k: v for k, v in files.items()}, expected)
        self.assertEqual(tools.identify(archive), tools.RADIO)
        with patch.dict(work_input.DIGESTS, {work_input.HOST: spec(host.read_bytes())[1]}), \
                patch.dict(tools.RADIO_FILES, expected):
            with self.assertRaises(ValueError):
                tools.install(self.paths, tools.RADIO, ("darner", "windows"), source=archive)
            tools.install(self.paths, tools.RADIO, tools.SCOPE, source=archive)
            tools.configure(self.paths, tools.RADIO, True, tools.SCOPE)
            plugin = self.paths.mods_dir / tools.ASI
            self.assertEqual(plugin.read_bytes(), files[tools.ASI])
            self.assertEqual((self.paths.mods_dir / work_input.HOST).read_bytes(), host.read_bytes())
            prefs = self.paths.mods_dir / "NetEaseRadio/config.ini"
            prefs.write_text("player settings")
            with patch.object(tools.subprocess, "Popen") as launch:
                tools.open_tool(self.paths, tools.RADIO, tools.SCOPE)
                self.assertEqual(launch.call_args.args[0], [str(self.paths.mods_dir / tools.WEB)])
            tools.configure(self.paths, tools.RADIO, False, tools.SCOPE)
            self.assertFalse(plugin.exists())
            self.assertEqual(prefs.read_text(), "player settings")
            plugin.write_bytes(b"player version")
            with self.assertRaises(ValueError):
                tools.configure(self.paths, tools.RADIO, True, tools.SCOPE)
            self.assertEqual(plugin.read_bytes(), b"player version")

    def test_subtitle_resources_and_auto_follow_are_separate_from_install(self):
        database = "radio/tracks.sqlite"
        manifest = {"resources": [{"id": "radio", "database": database}]}
        files = {tools.LAUNCHER: b"fixture launcher", "runtime/pythonw.exe": b"", "FishSub.pyw": b"",
                 "_packs.py": b"", "GameSub/resources.json": json.dumps(manifest)}
        archive = self.package(tools.FISH, files, {tools.LAUNCHER: spec(files[tools.LAUNCHER])})
        scope = ("darner", "windows")
        parent = self.root / "subtitles"
        parent.mkdir()
        tools.install(self.paths, tools.FISH, scope, source=archive, parent=parent)
        folder = tools._root(self.paths, tools.FISH)
        self.assertEqual(folder.parent, parent)
        self.assertTrue(tools.item(self.paths, tools.FISH, scope)["installed"])
        with self.assertRaisesRegex(ValueError, "字幕库"):
            tools.configure(self.paths, tools.FISH, True, scope)
        resource = folder / "GameSub" / database
        resource.parent.mkdir()
        resource.write_bytes(b"fixture")
        with patch.object(tools, "_processes", return_value={}), patch.object(tools.subprocess, "Popen") as launch:
            tools.follow_game(self.paths)
            launch.assert_not_called()
            tools.configure(self.paths, tools.FISH, True, scope)
            tools.follow_game(self.paths)
            self.assertEqual(launch.call_args.args[0], [str(folder / tools.LAUNCHER), "--tray"])
            tools.configure(self.paths, tools.FISH, False, scope)
            tools.follow_game(self.paths)
            launch.assert_called_once()
        self.assertEqual(resource.read_bytes(), b"fixture")
        archive.write_bytes(b"damaged")
        with self.assertRaises(ValueError):
            tools.install(self.paths, tools.FISH, scope, source=archive)
        self.assertEqual(resource.read_bytes(), b"fixture")
