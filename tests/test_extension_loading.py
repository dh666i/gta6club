"""Regression coverage for interrupted Game Extensions page loads."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bridge import Desktop, _response_line
from launcher import story_packs
from launcher.paths import Paths, atomic_bytes


class ExtensionLoadingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.app = Desktop(Paths.for_user(root / "program", root / "profile"))
        for target, result in (("launcher.runtime._processes", {}), ("bridge.Mods.start_trainer_previews", None)):
            stub = patch(target, return_value=result)
            stub.start()
            self.addCleanup(stub.stop)

    def test_display_metadata_cannot_suppress_entire_list_or_change_receipt(self):
        ident = "local-" + "a" * 20
        local = dict(name=None, file="Demo.asi", sha256="c"*64, size=float("nan"),
                     version=float("inf"), description="demo\ud800text", enabled=False)
        data = json.dumps({"local": {ident: local}}).encode()
        file = self.app.mods.registry
        atomic_bytes(file, data)
        for _ in range(2):
            view = self.app.run("mods", {})
            reply = json.loads(_response_line({"id": 74, "ok": True, "result": view}))
            self.assertTrue(reply["ok"])
            rows = {m["id"]: m for m in reply["result"]["items"]}
            self.assertIn("ghst", rows)
            row = rows[ident]
            self.assertEqual(row["name"], "Demo.asi")
            self.assertEqual(row["description"], "demo\ufffdtext")
            self.assertIsNone(row["bytes"])
            self.assertFalse(row["enabled"])
            self.assertFalse(row["canToggle"])
            self.assertEqual(file.read_bytes(), data)
            json.dumps(self.app.mods.local_update_items(), allow_nan=False).encode("utf-8")

    def test_corrupt_file_identity_still_rejected_without_changes(self):
        data = json.dumps({"local": {"local-" + "a"*20: {"file":"../bad.dll", "sha256":"bad"}}}).encode()
        atomic_bytes(self.app.mods.registry, data)
        with self.assertRaises(ValueError):
            self.app.run("mods", {})
        self.assertEqual(self.app.mods.registry.read_bytes(), data)

    def test_encoding_failure_is_one_error_reply_for_original_request(self):
        for dirty in [float("inf"), float("nan"), "\ud800", {(0, 1): False}]:
            with patch("sys.stderr"):
                raw = _response_line(dict(id=42, ok=True, result=dirty))
            self.assertEqual(raw.count(b"\n"), 1)
            reply = json.loads(raw)
            self.assertEqual(reply["id"], 42)
            self.assertFalse(reply["ok"])
            self.assertTrue(reply["error"])
        self.assertTrue(json.loads(_response_line(dict(id=43, ok=True, result="好")))["ok"])

    def test_page_uses_one_catalog_and_skips_unrelated_libraries(self):
        manager = self.app.components
        with patch.object(manager, "libraries", side_effect=AssertionError("unrelated scan")), \
             patch.object(manager, "_catalog", wraps=manager._catalog) as catalog:
            view = self.app.run("mods", {})
        catalog.assert_called_once()
        self.assertIn("ghst", {m["id"] for m in view["items"]})

    def test_locked_archive_does_not_prevent_other_items_loading(self):
        original = story_packs.archive
        def locked(paths, key, row):
            if key == "garage-lens":
                raise PermissionError("locked")
            return original(paths, key, row)
        with patch.object(story_packs, "archive", side_effect=locked):
            rows = {m["id"]:m for m in story_packs.items(self.app.paths)}
        self.assertIn("street-scene", rows)
        self.assertFalse(rows["garage-lens"]["installed"])
