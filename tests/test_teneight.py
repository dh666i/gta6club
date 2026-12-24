"""Verified external TenEight release detection and reversible documented TOML changes."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from launcher import teneight
from launcher.paths import Paths, update_json
from launcher.teneight import TenEight, is_external_plugin


class TenEightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = Paths.for_user(base / "program", base / "profile")
        self.game = base / "game"
        self.folder = self.game / "mods/ten_eight"
        self.folder.mkdir(parents=True)
        self.mod = TenEight(self.paths)
        update_json(self.paths.config_json, {"game_dir": str(self.game)})
        # Exercise legacy file recovery independently of the current engine picker.
        legacy = patch.object(Paths, "selected_engine", "darner")
        legacy.start()
        self.addCleanup(legacy.stop)
        self.files = {}
        for name in teneight._FILES:
            raw = b"test data only: " + name.encode("ascii")
            (self.folder / name).write_bytes(raw)
            self.files[name] = len(raw), hashlib.sha256(raw).hexdigest()
            if name.endswith(".asi"):
                mod = name.split(".")[1]
                actions = teneight._ACTIONS.get(mod, ())
                rows = ["# player profile"]
                for section in ("keys", "mod"):
                    rows.append("[" + section + "]")
                    rows.extend(key + " = '" + value + "'    # original" for sec, key, value, _ in actions if sec == section)
                (self.folder / name.replace(".asi", ".toml")).write_bytes(("\r\n".join(rows) + "\r\n").encode())
        (self.folder / "VERSION.txt").write_text("TenEight v0.4.0\n", encoding="utf8")
        files = patch.object(teneight, "_FILES", self.files)
        files.start()
        self.addCleanup(files.stop)
        processes = patch.object(teneight, "_processes", return_value={})
        self.processes = processes.start()
        self.addCleanup(processes.stop)

    def test_identifies_known_release_without_running_any_external_program(self):
        with patch("os.startfile", create=True) as start:
            row = self.mod.item("darner")
            self.assertEqual((row["installedVersion"], row["compatibility"]), ("v0.4.0", "external"))
            self.assertFalse(row["canToggle"] or row["canInstall"])
            self.assertEqual(self.mod.item("larp")["compatibility"], "unverified")
            self.assertEqual(self.mod.associate(self.game)["associatedPath"], str(self.folder))
            start.assert_not_called()
            self.mod.open_folder()
            start.assert_called_with(str(self.folder))
            self.mod.open_release()
            start.assert_called_with(teneight.RELEASE_URL)
        (self.folder / "TenEight.Duty.asi").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.mod.associate(self.folder)
        self.assertFalse(self.mod.item("darner")["installed"])

    def test_unknown_install_version_view_only_and_unverified_folder_not_saved(self):
        (self.folder / "VERSION.txt").write_text("TenEight v0.4.1\n", encoding="utf8")
        row = self.mod.associate(self.folder)
        self.assertTrue(row["installed"])
        self.assertEqual(row["installedVersion"], "v0.4.1")
        self.assertFalse(self.mod.detail("darner")["keys"]["canApply"])
        with self.assertRaises(ValueError):
            self.mod.apply_camera_safe_keys()
        previous = self.mod.registry.read_bytes()
        with self.assertRaises(ValueError):
            self.mod.associate(self.folder / "TenEight.exe")
        self.assertEqual(previous, self.mod.registry.read_bytes())

    def test_bundled_patrol_switch_stages_reversibly_without_opening_tools(self):
        game = self.game.with_name("fresh-game")
        game.mkdir()
        (game / "game_scarlett_master.exe").touch()
        update_json(self.paths.config_json, {"game_dir": str(game)})
        archive = self.paths.bundle / teneight.BUNDLE
        archive.parent.mkdir(parents=True)
        with ZipFile(archive, "w") as zipped:
            for file in self.folder.iterdir():
                zipped.write(file, "ten_eight/" + file.name)
        spec = (archive.stat().st_size, hashlib.sha256(archive.read_bytes()).hexdigest())
        with patch.object(teneight, "BUNDLE_SPEC", spec), patch("os.startfile", create=True) as start:
            self.assertTrue(self.mod.item("darner")["canToggle"])
            with self.assertRaisesRegex(ValueError, "Darner"):
                self.mod.set_enabled(True, "larp")
            live = game / "mods/ten_eight"
            self.assertFalse(live.exists())
            item = self.mod.set_enabled(True, "darner")
            self.assertTrue(item["enabled"])
            self.assertEqual(Path(item["associatedPath"]), live)
            custom = live / "TenEight.Patrol.toml"
            data = custom.read_bytes() + b"\r\n# personal setting\r\n"
            custom.write_bytes(data)
            archive.unlink()  # A later launcher can omit the original ZIP.
            current = self.mod.item("darner")
            self.assertFalse(current["bundled"])
            self.assertTrue(current["enabled"] and current["canToggle"])
            disabled = self.mod.set_enabled(False, "darner")
            self.assertFalse(disabled["enabled"])
            self.assertTrue(disabled["ready"] and disabled["canToggle"])
            self.assertFalse(live.exists())
            self.assertTrue(TenEight(self.paths).set_enabled(True, "darner")["enabled"])
            self.assertEqual(custom.read_bytes(), data)
            self.assertFalse(self.paths.mods_dir.exists())
            self.mod.set_enabled(False, "darner")
            self.mod.associate(self.folder, "darner")
            external = {file: file.read_bytes() for file in self.folder.iterdir()}
            self.assertFalse(self.mod.set_enabled(False, "darner")["enabled"])
            self.assertEqual(external, {file: file.read_bytes() for file in self.folder.iterdir()})
            start.assert_not_called()

    def test_key_plan_preserves_existing_choices_and_player_bytes(self):
        cfg = self.folder / "TenEight.Patrol.toml"
        cfg.write_bytes(cfg.read_bytes().replace(b"'Shift+K'", b"'Shift+Z'"))
        backup = self.folder / "TenEight.Backup.toml"
        backup.write_bytes(backup.read_bytes().replace(b"call_backup = 'B'", b"call_backup = 'Num4'"))
        data = self.paths.player_for_engine("darner") / "bindings.ini"
        data.parent.mkdir(parents=True)
        data.write_text("LookUp=I\nLookLeft=J\nLookRight=L\nLookDown=K\nRT=Numpad8\n", encoding="utf8")
        original = {p: p.read_bytes() for p in self.folder.glob("*.toml")}
        changes = self.mod.detail("darner")["keys"]["changes"]
        self.assertEqual(len(changes), 10)  # 9 camera bindings, plus F10 for duty.
        self.assertFalse(any(c["to"].endswith(("Numpad8", "Numpad4")) for c in changes))
        self.assertTrue(self.mod.apply_camera_safe_keys()["keys"]["canRestore"])
        self.assertIn(b"'Shift+Z'", cfg.read_bytes())
        self.assertTrue(self.mod.restore_keys()["keys"]["canApply"])
        self.assertEqual(original, {p: p.read_bytes() for p in self.folder.glob("*.toml")})

    def test_association_automatically_remaps_only_stock_conflicts_and_remembers_restore(self):
        settings = self.paths.player_for_engine("darner")
        (settings / "mods").mkdir(parents=True)
        (settings / "bindings.ini").write_text("LookUp=I\nLookLeft=J\nLookDown=K\nLookRight=L\nView=M\n")
        (settings / "mods/ghst-trainer.ini").write_text("[keys]\ninspect=Ctrl+Num8\n")
        (settings / "profile/worldsmith").mkdir(parents=True)
        (settings / "profile/worldsmith/settings.txt").write_text("key_fp=64\n")
        original = {p: p.read_bytes() for p in self.folder.glob("*.toml")}
        self.mod.detail("darner")  # Merely finding mods/ten_eight must not change it.
        self.assertEqual(original, {p: p.read_bytes() for p in original})
        self.mod.associate(self.folder, "darner")
        keys = self.mod.detail("darner")["keys"]
        changes = {row["from"]:row["to"] for row in keys["changes"]}
        self.assertTrue(keys["canRestore"])
        self.assertIn("F10", changes)
        self.assertIn("Ctrl+M", changes)
        self.assertNotIn("Numpad8", changes.values())
        self.assertNotIn("Numpad4", changes.values())
        self.assertIn("Numpad", (self.folder / "TenEight.Duty.toml").read_text())
        self.mod.restore_keys()
        TenEight(self.paths).ensure_associated_keys("darner")
        self.assertEqual(original, {p: p.read_bytes() for p in original})

    def test_earlier_registered_directory_receives_new_plan_only_when_idle(self):
        update_json(self.mod.registry, {"directory":str(self.folder)})
        duty = self.folder / "TenEight.Duty.toml"
        self.processes.return_value = {421: "teneight.exe"}
        self.mod.ensure_associated_keys("darner")
        self.assertIn("'F10'", duty.read_text())
        self.processes.return_value = {}
        self.mod.ensure_associated_keys("larp")
        self.assertIn("'F10'", duty.read_text())
        self.mod.ensure_associated_keys("darner")
        self.assertNotIn("'F10'", duty.read_text())
        self.assertTrue(self.mod.detail("darner")["keys"]["canRestore"])

    def test_old_ijkl_backup_is_extended_and_restores_the_original_layout(self):
        saved = {p: p.read_bytes() for p in self.folder.glob("*.toml")}
        classic = {name: [a for a in actions if a[2].split("+")[-1] in {"I","J","K","L"}]
                   for name, actions in teneight._ACTIONS.items()}
        with patch.object(teneight, "_ACTIONS", {key: rows for key, rows in classic.items() if rows}):
            self.mod.apply_camera_safe_keys()
        self.mod.registry.write_text(json.dumps({"directory":str(self.folder)}))
        self.assertIn("F10", (self.folder/"TenEight.Duty.toml").read_text())
        current = TenEight(self.paths)
        current.ensure_associated_keys("darner")
        self.assertNotIn("F10", (self.folder/"TenEight.Duty.toml").read_text())
        self.assertTrue(current.detail("darner")["keys"]["canRestore"])
        current.restore_keys()
        self.assertEqual(saved, {p: p.read_bytes() for p in saved})

    def test_interrupted_upgrade_of_older_backup_can_retry_and_restore(self):
        saved = {p: p.read_bytes() for p in self.folder.glob("*.toml")}
        bindings = self.paths.player_for_engine("darner") / "bindings.ini"
        bindings.parent.mkdir(parents=True)
        bindings.write_text("LookLeft=J\nRT=G\nLookDown=K\nLookUp=I\nLookRight=L\n")
        earlier = {name: [a for a in actions if a[2].split("+")[-1] in {"I", "J", "K", "L"}]
                   for name, actions in teneight._ACTIONS.items()}
        with patch.object(teneight, "_ACTIONS", {key: rows for key, rows in earlier.items() if rows}):
            self.mod.apply_camera_safe_keys()
        self.mod.registry.write_text(json.dumps({"directory": str(self.folder)}))
        with patch.object(teneight, "_commit", side_effect=OSError("disk busy")):
            self.mod.ensure_associated_keys("darner")
        after_restart = TenEight(self.paths)
        after_restart.ensure_associated_keys("darner")
        self.assertTrue(after_restart.detail("darner")["keys"]["canRestore"])
        after_restart.restore_keys()
        self.assertEqual(saved, {p: p.read_bytes() for p in saved})

    def test_gates_edits_and_preserves_post_apply_changes(self):
        self.processes.return_value = {1212: "teneight.exe"}
        self.assertFalse(self.mod.detail("darner")["keys"]["canApply"])
        with self.assertRaisesRegex(ValueError, "退出"):
            self.mod.apply_camera_safe_keys()
        self.processes.return_value = {}
        with patch.object(Paths, "selected_engine", "larp"), self.assertRaisesRegex(ValueError, "Darner"):
            self.mod.apply_camera_safe_keys()
        self.mod.apply_camera_safe_keys()
        cfg = self.folder / "TenEight.IdCheck.toml"
        saved = cfg.read_bytes() + b"\n# changed by user"
        cfg.write_bytes(saved)
        with self.assertRaisesRegex(ValueError, "修改"):
            self.mod.restore_keys()
        self.assertEqual(cfg.read_bytes(), saved)
        self.assertFalse(self.mod.detail("darner")["keys"]["canRestore"])

    def test_malformed_known_fields_are_not_overwritten(self):
        cfg = self.folder / "TenEight.IdCheck.toml"
        raw = cfg.read_bytes().replace(b"ask_for_id = 'I'", b"ask_for_id = invalid")
        cfg.write_bytes(raw)
        self.assertFalse(self.mod.detail("darner")["keys"]["canApply"])
        with self.assertRaisesRegex(ValueError, "格式"):
            self.mod.apply_camera_safe_keys()
        self.assertEqual(raw, cfg.read_bytes())
        self.assertFalse(self.mod._backup(self.folder).exists())

    def test_interrupted_reversion_recovers_only_remaining_files(self):
        cfg = self.folder / "TenEight.Patrol.toml"
        initial = {p: p.read_bytes() for p in self.folder.glob("*.toml")}
        self.mod.apply_camera_safe_keys()
        cfg.write_bytes(initial[cfg])
        self.assertTrue(self.mod.restore_keys()["keys"]["canApply"])
        self.assertEqual(initial, {p: p.read_bytes() for p in initial})

    def test_external_modules_not_confused_with_ordinary_imports(self):
        self.assertTrue(is_external_plugin("TenEight.Patrol.asi"))
        digest = next(iter(teneight._ASI_DIGESTS))
        self.assertTrue(is_external_plugin("renamed.dll", digest))
        self.assertFalse(is_external_plugin("ordinary.asi", "f" * 64))
        self.assertFalse(is_external_plugin("ordinary.ini", digest))

