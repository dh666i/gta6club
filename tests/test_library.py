import hashlib
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from launcher.library import Library


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = SimpleNamespace(local=base/"local", backups=base/"local"/"backups",
                                     kernel=base/"hub"/"kernels"/"larp", cache_dir=base/"custom-cache",
                                     saves=base/"custom-data"/"7952987A"/"saves")
        self.lib = Library(self.paths)
        idle = patch("launcher.library._require_idle")
        self.guard = idle.start()
        self.addCleanup(idle.stop)

    def put(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_full_snapshot_restore_rollback_and_empty_directories(self):
        root = self.paths.saves
        file = self.put(root/"player"/"title"/"SARC0002~abc"/"v7"/"0", b"original")
        self.put(file.parent/"manifest", b"v7")
        (root/"empty-slot").mkdir()
        first = self.lib.create_backup()
        self.assertEqual((first["count"], first["bytes"]), (2, 10))
        self.assertEqual(first["slots"][0]["name"], "SARC0002")
        original_mtime = file.stat().st_mtime_ns
        file.write_bytes(b"new save")
        extra = self.put(root/"new-slot"/"2", b"extra")
        restored = self.lib.restore_backup(first["backupId"])
        self.assertEqual(file.read_bytes(), b"original")
        self.assertEqual(file.stat().st_mtime_ns, original_mtime)
        self.assertTrue((root/"empty-slot").is_dir())
        self.assertFalse(extra.exists())
        self.assertEqual({x["kind"] for x in restored["backups"]}, {"manual", "rollback"})
        self.lib.restore_backup(restored["rollbackId"])
        self.assertEqual(file.read_bytes(), b"new save")
        self.assertEqual(extra.read_bytes(), b"extra")

    def test_missing_saves_can_be_restored(self):
        root = self.paths.saves
        self.assertEqual(self.lib.saves()["count"], 0)
        self.assertFalse(self.paths.local.exists())
        item = self.put(root/"slot"/"0", b"x")
        first = self.lib.create_backup()
        root.rename(root.with_name("old-saves"))
        result = self.lib.restore_backup(first["backupId"])
        self.assertIsNone(result["rollbackId"])
        self.assertEqual(item.read_bytes(), b"x")

    def test_backup_names_and_pins_survive_restart_without_rewriting_old_archives(self):
        save = self.put(self.paths.saves / "slot/0", b"first")
        old = self.lib.create_backup()["backupId"]
        archive = self.paths.backups / (old + ".zip")
        digest = hashlib.sha256(archive.read_bytes()).digest()
        save.write_bytes(b"later")
        recent = self.lib.create_backup("任务结束")["backupId"]
        self.assertEqual([r["name"] for r in self.lib.saves()["backups"]], ["任务结束", "手动备份"])
        self.lib.edit_backup(old, name=" 钓鱼任务前 ", pinned=True)
        loaded = Library(self.paths).saves()["backups"]
        self.assertEqual([(r["name"],r["pinned"]) for r in loaded], [("钓鱼任务前",True),("任务结束",False)])
        with self.assertRaises(ValueError):
            self.lib.edit_backup(old, name="a"*49)
        self.assertEqual(hashlib.sha256(archive.read_bytes()).digest(), digest)
        ordered = self.lib.edit_backup(old, pinned=False, name="")["backups"]
        self.assertEqual([r["id"] for r in ordered], [recent,old])
        self.assertEqual(ordered[1]["name"], "手动备份")
        self.lib.restore_backup(old)
        self.assertEqual(save.read_bytes(), b"first")

    def test_home_summary_does_not_read_labels_or_open_old_archives(self):
        self.put(self.paths.saves/"SARC0001~user/v1/0", b"keep")
        self.lib.create_backup("任务前")
        with patch("launcher.library._backup_metadata", side_effect=AssertionError), \
                patch("launcher.library._progress_time", side_effect=AssertionError):
            value = self.lib.saves(summary=True)
        self.assertEqual([s["name"] for s in value["slots"]], ["SARC0001"])
        self.assertNotIn("backups", value)

    def test_damaged_metadata_preserves_original_until_explicit_repair(self):
        self.put(self.paths.saves/"slot", b"keep")
        old = self.lib.create_backup()["backupId"]
        labels = self.put(self.paths.backups/"labels.json", b'{"bad":')
        options = self.put(self.paths.local/"save-options.json", b'{"enabled":"false"}')
        view = self.lib.saves()
        self.assertTrue(view["labelsDamaged"])
        self.assertTrue(view["autoDamaged"])
        self.assertFalse(view["autoBackup"])
        self.assertEqual(view["backups"][0]["name"], "手动备份")
        with self.assertRaisesRegex(ValueError, "自动备份"):
            with self.lib.launch_guard(checkpoint=True):
                self.fail("failed settings must not silently disable backups")
        self.assertFalse(list(self.paths.local.rglob("*.bak")))
        self.lib.edit_backup(old, name="保留进度")
        self.lib.set_auto_backup(False)
        self.assertEqual(next(labels.parent.glob("labels.*.bak")).read_bytes(), b'{"bad":')
        self.assertEqual(next(options.parent.glob("save-options.*.bak")).read_bytes(), b'{"enabled":"false"}')
        view = self.lib.saves()
        self.assertEqual(view["backups"][0]["name"], "保留进度")
        self.assertFalse(view["autoDamaged"] or view["labelsDamaged"] or view["autoBackup"])

    def test_empty_manifest_cannot_replace_progress(self):
        slot = self.put(self.paths.saves/"slot", b"keep")
        ident = self.lib.create_backup()["backupId"]
        with zipfile.ZipFile(self.paths.backups/(ident+".zip"), "w") as archive:
            archive.writestr("manifest.json", json.dumps({"format":"GTA6Club/saves/1","dirs":{},"files":{}}))
        self.assertIsNone(self.lib.saves()["backups"][0]["progressAt"])
        with self.assertRaises(ValueError):
            self.lib.restore_backup(ident)
        self.assertEqual(slot.read_bytes(), b"keep")
        self.assertEqual(len(self.lib.saves()["backups"]), 1)

    def test_checkpoint_replaces_a_missing_damaged_or_swapped_copy(self):
        slot = self.put(self.paths.saves/"slot", b"old")
        other = self.lib.create_backup()["backupId"]
        other_data = (self.paths.backups/(other+".zip")).read_bytes()
        slot.write_bytes(b"latest")
        self.lib.set_auto_backup(True)

        def checkpoint():
            with self.lib.launch_guard(checkpoint=True):
                pass
            ident = json.loads((self.paths.local/"save-options.json").read_bytes())["lastBackup"]
            return self.paths.backups/(ident+".zip")

        current = checkpoint()
        self.assertEqual(checkpoint(), current)
        for replacement in (other_data, b"bad zip", None):
            if replacement is None:
                current.unlink()
            else:
                current.write_bytes(replacement)
            new = checkpoint()
            self.assertNotEqual(new, current)
            with zipfile.ZipFile(new) as archive:
                self.assertEqual(archive.read("data/slot"), b"latest")
            self.assertEqual(checkpoint(), new)
            current = new

    def test_logs_page_through_utf8_and_utf16_file_history(self):
        logs = self.paths.local / "logs"
        rows = [f"hello {i} 中文" for i in range(1243)]
        for codec, bom in (("utf-8", b""), ("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")):
            for ending in ("", "\r\n"):
                with self.subTest(codec=codec, ending=bool(ending)):
                    filename = "darner-game-test.log"
                    self.put(logs/filename, bom + ("\r\n".join(rows)+ending).encode(codec))
                    page = self.lib.log_page(filename, limit=13)
                    lines = list(page["rows"])
                    while page["older"] is not None:
                        next_page = self.lib.log_page(filename, page["older"], 13)
                        self.assertLess(next_page["older"] or 0, page["older"])
                        lines.extend(next_page["rows"])
                        page = next_page
                    self.assertEqual(lines, list(reversed(rows)))

    def test_logs_page_restricts_input_and_large_single_line(self):
        filename = "game-huge.log"
        self.put(self.paths.local/"logs"/filename, b"a"*1_000_000+b"\nlast\n")
        for name in ("../game-huge.log", "../logs/game-huge.log", "secrets.txt", "D:\\game-huge.log"):
            with self.assertRaises(ValueError):
                self.lib.log_page(name)
        for cursor, limit in ((True,5),(-1,5),(None,101)):
            with self.assertRaises(ValueError):
                self.lib.log_page(filename, cursor, limit)
        result = self.lib.log_page(filename, limit=2)
        self.assertEqual(result["rows"][0], "last")
        self.assertLess(len(result["rows"][1]), 100000)
        self.assertGreater(result["older"], 0)

    def test_busy_process_guard_prevents_mutations(self):
        root = self.paths.saves
        item = self.put(root/"0", b"first")
        identifier = self.lib.create_backup()["backupId"]
        item.write_bytes(b"keep")
        self.guard.side_effect = ValueError("游戏仍在运行")
        with self.assertRaises(ValueError):
            self.lib.restore_backup(identifier)
        with self.assertRaises(ValueError):
            self.lib.create_backup()
        self.assertEqual(item.read_bytes(), b"keep")
        self.assertEqual(len(self.lib.saves()["backups"]), 1)

    def test_corrupt_or_unsafe_archive_never_replaces_current_progress(self):
        root = self.paths.saves
        data = self.put(root/"current", b"keep")
        backup = self.lib.create_backup()["backupId"]
        archive = self.paths.backups/(backup+".zip")
        for name, mode, digest in [("../out", 0, None), (r"C:\bad", 0, None), ("CON.txt", 0, None),
                                    ("normal", 0o120777, None), ("file", 0, "0"*64)]:
            with self.subTest(name=name):
                row = {"size": 3, "sha256": digest or hashlib.sha256(b"bad").hexdigest(), "mtime": 10}
                manifest = {"format":"LeonidaLauncher/saves/1", "dirs":{}, "files":{name:row}}
                with zipfile.ZipFile(archive,"w") as z:
                    z.writestr("manifest.json", json.dumps(manifest))
                    info = zipfile.ZipInfo("data/"+name)
                    info.create_system = 3
                    info.external_attr = mode << 16
                    z.writestr(info, b"bad")
                with self.assertRaises(ValueError):
                    self.lib.restore_backup(backup)
                self.assertEqual(data.read_bytes(), b"keep")
                self.assertFalse((root.parent/"out").exists())
                self.assertEqual(len(self.lib.saves()["backups"]), 1)
        with self.assertRaises(ValueError):
            self.lib.restore_backup("../"+backup)

    def test_interrupted_folder_swap_restores_previous_before_next_read(self):
        root = self.paths.saves
        item = self.put(root/"slot"/"0", b"original")
        tx = self.lib._transaction()
        tx.mkdir()
        (tx/"owner").write_bytes(b"LeonidaLauncher/saves/1")
        self.put(tx/"incoming"/"slot"/"0", b"new")
        root.rename(tx/"previous")
        view = self.lib.saves()
        self.assertEqual(view["count"], 1)
        self.assertEqual(item.read_bytes(), b"original")
        self.assertFalse(tx.exists())

    def test_failed_swap_rolls_back_and_cleans_staging(self):
        root = self.paths.saves
        file = self.put(root/"0", b"old")
        identifier = self.lib.create_backup()["backupId"]
        file.write_bytes(b"new")
        rename = Path.rename
        def fail_install(path, target):
            if path.name == "incoming" and target == root:
                raise PermissionError("fixture busy")
            return rename(path, target)
        with patch.object(Path, "rename", fail_install):
            with self.assertRaises(PermissionError):
                self.lib.restore_backup(identifier)
        self.assertEqual(file.read_bytes(), b"new")
        self.assertFalse(self.lib._transaction().exists())

    def test_backup_changed_during_copy_is_never_published(self):
        from launcher.library import _stream
        file = self.put(self.paths.saves / "0", b"start")

        def copy_then_save(source, dest):
            result = _stream(source, dest)
            self.put(self.paths.saves / "another-slot", b"new state")
            return result

        with patch("launcher.library._stream", copy_then_save):
            with self.assertRaisesRegex(ValueError, "存档发生了变化"):
                self.lib.create_backup()
        self.assertEqual(file.read_bytes(), b"start")
        self.assertEqual(list(self.paths.backups.iterdir()), [])

    def test_cache_follows_original_root_and_lists_each_category(self):
        self.put(self.paths.cache_dir/"shaders"/"nested"/"a", b"abc")
        self.put(self.paths.cache_dir/"images"/"b", b"1234")
        self.put(self.paths.cache_dir/"README", b"10")
        view = self.lib.cache()
        self.assertEqual(view["path"], str(self.paths.cache_dir))
        self.assertEqual((view["count"], view["bytes"]), (3, 9))
        self.assertEqual((view["compiledCount"], view["compiledBytes"]), (1, 3))
        by_id = {x["id"]:x for x in view["categories"]}
        self.assertEqual(by_id["shaders"]["bytes"], 3)
        self.assertEqual(by_id["pipelines"]["count"], 0)
        self.assertFalse(view["incomplete"])

    def test_real_fps_only_and_use_latest_game_log(self):
        local = self.paths.local/"logs"
        log = self.put(self.paths.local/"logs"/"game-previous.log",
                       b"INFO larp_gpu::host: 24.5 fps, 40.8 ms/frame\n"
                       b"INFO DLSS frame generation: on, generated_each=3\n")
        old = self.lib.diagnostics()
        self.assertEqual(old["gameFps"], 24.5)
        self.assertIsNone(old["presentFps"])
        self.assertIsNone(old["generatedFps"])
        stream = self.put(local/"game-20260101-001.log",
                          b"INFO larp_gpu::host: 29.1 fps, 34.3 ms/frame\n"
                          b"INFO frame generation: 100.4 successful swap-chain presents/sec, "
                          b"including 71.3 generated frames/sec in the last sample\n")
        self.put(local/"translate-newer.log",b"INFO host: 3000 fps, 0 ms/frame")
        os.utime(log, (100,100))
        result = self.lib.diagnostics()
        self.assertEqual(result["logPath"], str(stream))
        self.assertEqual((result["gameFps"],result["presentFps"],result["generatedFps"]),(29.1,100.4,71.3))
        with stream.open("ab") as out:
            out.write(b"INFO frame generation: off; the title's frames are presented as they are\n"
                      b"INFO larp_gpu::host: 27.0 fps, 37.1 ms/frame\n")
        current = self.lib.diagnostics()
        self.assertEqual(current["gameFps"], 27)
        self.assertIsNone(current["presentFps"])
        self.assertIsNone(current["generatedFps"])

    def test_rc2_frame_counts_exclude_late_and_unmeasured_pictures(self):
        header = "INFO larp_gpu::host: 18.5 fps, 54.2 ms/frame\n"
        sample = ("INFO larp_gpu::dlssfg: frame generation shown: 37.2 pictures/s "
                  "(93 generated, 93 the title's, 4 late and left out); between shown pictures\n")
        log = self.put(self.paths.local/"logs"/"game-sample.log", (header + sample).encode())
        current = self.lib.diagnostics()
        self.assertEqual((current["gameFps"], current["presentFps"], current["generatedFps"]), (18.5, 37.2, 18.6))
        for change in (sample.replace("93", "0"), sample[:70], sample + "DLSS frame generation: off\n"):
            log.write_text(header + change)
            self.assertIsNone(self.lib.diagnostics()["presentFps"])

    def test_zero_generation_is_measured_and_compiler_logs_ignored(self):
        self.put(self.paths.local/"logs"/"translate-abcdef.log",b"INFO host: 123.0 fps, 12.2 ms/frame")
        self.assertIsNone(self.lib.diagnostics()["logPath"])
        self.put(self.paths.local/"logs"/"game-sample.log",
                 "INFO frame generation: 20.0 successful swap-chain presents/sec, including 0.0 generated frames/sec".encode("utf-16"))
        res = self.lib.diagnostics()
        self.assertEqual(res["presentFps"], 20)
        self.assertEqual(res["generatedFps"], 0)

if __name__ == "__main__":
    unittest.main()

