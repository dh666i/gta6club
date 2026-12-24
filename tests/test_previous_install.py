import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import zipfile

from launcher.paths import Paths
from launcher.previous_install import committed_save_files, discover


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value)
    return path


def title(path):
    put(path / "game_scarlett_master.exe", b"fixture")
    put(path / "MicrosoftGame.config", b'<Game><Identity Version="1.0.2.1" Name="GTA"/><TitleId>7952987A</TitleId>'
                                        b'<ExecutableList><Executable Name="game_scarlett_master.exe"/></ExecutableList></Game>')
    return path


def manifest(*names):
    return b"".join(len(value).to_bytes(4, "little") + value for value in (b"Player", b"Player", *names))


SLOT = "0009000000000001/00000000-0000-0000-0000-00007952987a/Player~333dc56ddffd8ea0"


class PreviousInstallTests(unittest.TestCase):
    def setUp(self):
        self.cleanup_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.cleanup_dir.cleanup)
        self.base = Path(self.cleanup_dir.name)
        self.hub = self.base / "GTA6Hub"
        self.paths = Paths(self.base / "GTA6Club/library", self.base / "app", self.base / "GTA6Club")

    def config(self, **items):
        put(self.hub / "hub-config.json", json.dumps(items).encode())

    def test_custom_hub_game_data_and_newest_complete_generation(self):
        game = title(self.base / "game")
        data = self.base / "original data"
        self.config(game_dir=str(game), data_dir="%LOCALAPPDATA%/original data", cache_dir="cache",
                    active_kernel="larp", account={"token": "private-field-never-exported"})
        saves = data / "7952987A" / "saves"
        for version in ("v1", "v2", "v3"):
            put(saves / SLOT / version / "manifest", manifest(b"body", b"header"))
            put(saves / SLOT / version / "0", b"slot-" + version.encode())
        for version in ("v1", "v2"):
            put(saves / SLOT / version / "1", b"header")
        put(saves / "desktop.ini", b"ignore")
        put(saves / SLOT / "v2" / "desktop.ini", b"ignore")
        put(saves / SLOT / "v4.new" / "0", b"in progress")
        put(saves / SLOT.replace("Player~", "Broken~") / "v9" / "0", b"incomplete container")
        put(saves / SLOT / "v3" / "2", b"an extra blob is not the missing blob 1")
        result = discover(self.paths, environment={})
        self.assertEqual(result["gameDirectory"], str(game))
        self.assertEqual(Path(result["activeSaves"]), saves)
        self.assertEqual(result["saves"][0]["slots"], 1)
        self.assertEqual(result["saves"][0]["files"], 3)
        self.assertEqual(result["saves"][0]["bytes"], len(manifest(b"body", b"header")) + len(b"slot-v2header"))
        self.assertNotIn("private-field", json.dumps(result))
        self.assertFalse(self.paths.local.exists())

    def test_relative_cache_with_valid_last_run_and_nonmatching_build(self):
        self.config(cache_dir="elsewhere", active_kernel="larp")
        kernel = self.hub / "kernels/larp"
        actual = put(kernel / "bin/larp.exe", b"actual NVIDIA executable")
        digest = hashlib.sha256(actual.read_bytes()).hexdigest()
        build = put(kernel / "BUILD.txt", ("Larp v1.3.0-rc.1 (local Windows NVIDIA build)\n"
                                            "Local larp.exe SHA256 " + digest).encode())
        custom = self.base / "precompiled"
        put(custom / "created-pipelines.bin", b"pipeline")
        put(self.hub / "shared/data/7952987A/settings.ini", ("pipeline_cache_dir=" + str(custom)).encode())
        put(kernel / "logs/larp-hub-last-run.log", b"nonempty")
        put(self.hub / "elsewhere/larp/shaders/00" / ("0" * 62), b"shaders")
        (self.hub / "elsewhere/darner/pipelines").mkdir(parents=True)
        cache, = discover(self.paths, environment={})["caches"]
        self.assertEqual(cache["engine"], "larp")
        self.assertEqual(cache["variant"], "nvidia")
        self.assertEqual(cache["version"], "v1.3.0-rc.1")
        self.assertEqual(Path(cache["customPipeline"]), custom)
        self.assertEqual(Path(cache["metadata"]["lastRun"]), kernel / "logs/larp-hub-last-run.log")
        build.write_text(build.read_text().replace(digest, "f" * 64))
        cache, = discover(self.paths, environment={})["caches"]
        self.assertEqual(cache["variant"], "unknown")

    def test_standalone_f1_paths_and_hub_zip_are_distinct(self):
        game = title(self.base / "Games")
        self.config(game_dir=str(game), active_kernel="darner")
        legacy = self.base / "darner"
        new_home = self.base / "Darner data of my own"
        cache = self.base / "shader cache elsewhere"
        put(legacy / "folders.txt", ("DARNER_HOME=" + str(new_home) + "\nDARNER_CACHE_DIR=" + str(cache)).encode())
        put(new_home / "darner-settings.txt", b"DARNER_MENU_FPS=60")
        put(new_home / "launcher/游戏路径.txt", str(game).encode("utf-8-sig"))
        put(cache / "pipelines/known-pipelines.bin", b"native")
        native_data = self.base / "saved progress"
        saves = native_data / "7952987A/saves"
        put(saves / SLOT / "v4/manifest", manifest(b"body"))
        put(saves / SLOT / "v4/0", b"historical")
        put(self.hub / "shared/data/7952987A/saves" / SLOT / "v7/0", b"primary")
        put(self.hub / "shared/data/7952987A/saves" / SLOT / "v7/manifest", manifest(b"main"))
        source = game / "Saves"; source.mkdir()
        with zipfile.ZipFile(source / "backup.zip", "w") as z:
            z.writestr("saves/" + SLOT + "/v1/manifest", manifest(b"source"))
            z.writestr("saves/" + SLOT + "/v1/0", b"zip")
            z.writestr("storage/settings/settings.xml", b"old picture")
        for name, item in (("unrelated", "saves/desktop.ini"), ("traversal", "../outside"),
                           ("unproven", "other/notes.txt")):
            with zipfile.ZipFile(source / (name + ".zip"), "w") as z:
                z.writestr(item, b"invalid")
        result = discover(self.paths, environment={"DARNER_DATA_DIR": str(native_data)})
        self.assertEqual(Path(result["activeSaves"]), self.hub / "shared/data/7952987A/saves")
        self.assertEqual(len(result["saves"]), 2)
        self.assertEqual([Path(x["path"]).name for x in result["backups"]], ["backup.zip"])
        self.assertEqual(result["backups"][0]["files"], 2)
        self.assertEqual(Path(result["caches"][0]["path"]), cache)
        self.assertEqual(result["caches"][0]["gameDirectory"], str(game))

    def test_selective_flat_containers_and_darner_victory_alias(self):
        home = self.base / "darner"
        root = home / "data/7952987A/saves"
        flat = root / "0009000000000001/default/Player"
        put(flat / "Save%20Game%20Data", b"legacy format")
        put(flat / ".display", b"Player")
        put(flat / "desktop.ini", b"not a blob")
        alias = self.base / "victory"
        try:
            alias.symlink_to(home, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            import _winapi
            _winapi.CreateJunction(str(home), str(alias))
        rows = discover(self.paths, environment={})["saves"]
        self.assertEqual([(r["path"], r["slots"], r["files"]) for r in rows], [(str(root), 1, 2)])
        self.config(data_dir="%LOCALAPPDATA%/victory/data", active_kernel="darner")
        result = discover(self.paths, environment={})
        self.assertEqual([(r["origin"], r["path"]) for r in result["saves"]], [("hub", str(root))])

    def test_native_config_reads_paths_section_only_and_ignores_other_titles(self):
        source = self.base / "old" / "custom.toml"
        game = title(source.parent / "native game")
        data = source.parent / "app data"
        cache = source.parent / "compiled # ok"
        put(data / "7952987A/saves" / SLOT / "v1/manifest", manifest(b"progress"))
        put(data / "7952987A/saves" / SLOT / "v1/0", b"body")
        put(cache / "pipelines/known-pipelines.bin", b"compiled")
        put(source, ("""[paths]
game_dir = 'native game'
cache_dir = 'compiled # ok' # comment
data_dir = "app data"
[other]
game_dir = '../outside'
""").encode())
        result = discover(self.paths, environment={"DARNER_CONFIG": str(source)})
        self.assertEqual(Path(result["gameDirectory"]), game)
        self.assertEqual(Path(result["dataRoot"]), data)
        self.assertEqual(Path(result["caches"][0]["path"]), cache)
        self.assertNotIn("other", str(result["settings"]))

    def test_empty_broken_and_self_referencing_roots_are_not_promoted(self):
        self.config(game_dir="fake", data_dir=str(self.paths.storage), cache_dir=str(self.paths.storage))
        put(self.hub / "fake/game_scarlett_master.exe", b"not the title")
        put(self.paths.storage / "7952987A/saves" / SLOT / "v1/0", b"already Club")
        put(self.paths.storage / "7952987A/saves" / SLOT / "v1/manifest", manifest(b"body"))
        put(self.paths.storage / "larp/pipelines/created-pipelines.bin", b"already Club")
        (self.base / "darner/cache/shaders").mkdir(parents=True)
        result = discover(self.paths, environment={})
        self.assertEqual((result["games"], result["saves"], result["caches"], result["backups"]), ([], [], [], []))
        bad = {SLOT + "/v7/manifest": (7, 10), SLOT + "/v7/0": (3, 12)}
        self.assertEqual(committed_save_files(bad, lambda _: b"truncated"), {})


if __name__ == "__main__":
    unittest.main()
