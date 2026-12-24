import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
from types import SimpleNamespace
import unittest
from contextlib import contextmanager, nullcontext
from unittest.mock import patch

from launcher.cache_catalog import import_catalog
from launcher.engine_packages import PACKAGES
from launcher.paths import Paths
from launcher.previous_cache import _adapter_hash, _DARNER_TRANSLATORS, plan_cache


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def document(path, value):
    return put(path, json.dumps(value).encode())


class PreviousCacheTests(unittest.TestCase):
    def test_larp14_short_tags_only_reuse_same_build_and_note_full_recompile(self):
        from launcher.previous_cache import _matches_target_version, _shader_change_note
        for variant, tag in (("amd","v1.4-amd-rc.1"), ("nvidia","v1.4-rc.1")):
            self.assertTrue(_matches_target_version(tag, "v1.4-rc.1"))
            self.assertFalse(_matches_target_version(tag, "v1.4.0-rc.1"))
            self.assertFalse(_matches_target_version(tag, "v1.3.1"))
            self.assertIn("重新编译全部", _shader_change_note("v1.3.1", tag, variant))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.paths = Paths(self.base / "Club" / "library", self.base / "bundle", self.base / "Club")
        self.game = self.base / "game"
        put(self.game / "MicrosoftGame.Config",
            b'<Game><Identity Name="test" Version="1.0.2.1"/><TitleId>7952987A</TitleId>'
            b'<ExecutableList><Executable Name="game_scarlett_master.exe"/></ExecutableList></Game>')
        put(self.game / "game_scarlett_master.exe", b"fixture, not executable")
        document(self.paths.bundle / "runtime/Larp/manifest.json", {"coreVersion": "v1.3.0"})
        self.larp = self.base / "old" / "cache" / "larp"
        self.darner = self.base / "old" / "cache" / "darner"
        self.native = "blobs-windows-v1-" + "1" * 64 + "-" + "2" * 16 + "-plain"
        self.pci = "hardware-10de-2d04-53511462-a1"
        variant = patch("launcher.gpu.preferred_larp_variant", return_value="nvidia")
        variant.start()
        self.addCleanup(variant.stop)
        hardware = patch("launcher.previous_cache._adapter_scopes", return_value=(self.pci, self.native))
        hardware.start()
        self.addCleanup(hardware.stop)

    def recipes(self, folder, engine):
        dxbc = b"DXBC" + b"fixture shader bytes"
        if engine == "larp":
            body = b"\x01\x05" + bytes(8) + b"\0"
            first = put(folder / "created-shaders.bin", b"VICPSHD1" + struct.pack("<I", len(dxbc)) + dxbc)
            second = put(folder / "created-pipelines.bin", b"VICPSOS1" + struct.pack("<I", len(body)) + body)
        else:
            body = bytes(16) + bytes([1, 5]) + b"s" * 32 + b"\0"
            first = put(folder / "known-shaders.bin", b"\x05" + b"s" * 32 + struct.pack("<I", len(dxbc)) + dxbc)
            second = put(folder / "known-pipelines.bin", struct.pack("<I", len(body)) + body)
        return first, second

    def row(self, engine, root, **kwargs):
        row = {"engine": engine, "cacheRoot": str(root), "gameDirectory": str(self.game),
               "variant": "nvidia" if engine == "larp" else "windows", "version": "v1.3.0"}
        row.update(kwargs)
        return row

    def plan(self, *rows):
        result = plan_cache(self.paths, {"caches": list(rows)}, game=self.game)
        return dict(result["files"])

    def shader(self, root):
        return put(root / "shaders/ab" / ("f" * 62), b"VSH1" + struct.pack("<II", 5, 4) + b"DXBC")

    def blob(self, folder):
        return put(folder / "ab" / ("d" * 30), b"VICBLOB1" + struct.pack("<Q", 3) + bytes(16) + b"GPU")

    def test_windows_adapter_hash_vectors(self):
        self.assertEqual(_adapter_hash(b"abc"), "6437b3ac38465133ffb63b75273a8db548c558465d79db03fd359c6cd5bd9d85")

    def test_old_larp_recipes_reusable_and_only_matching_driver_blobs_selected(self):
        custom = self.base / "old-custom-pipelines"
        first, second = self.recipes(custom, "larp")
        shader = self.shader(self.larp)
        blob = self.blob(custom / self.native)
        other = self.blob(custom / self.native.replace("2" * 16, "3" * 16))
        untouched = put(self.larp / "images/larp-image-x.dll", b"untrusted")
        wrong = put(custom / self.native / "bb" / ("c" * 30), b"VICBLOB1" + bytes(40))
        keys = put(custom / "drawn-pipelines.txt", b"0" * 32 + b"\n")
        row = self.row("larp", self.larp, customPipeline=str(custom), version="v1.2.6-rc.1")
        result = self.plan(row)
        self.assertEqual(set(result), {first, second, keys, blob})
        self.assertTrue(all(self.paths.cache_for_engine("larp") in v.parents for v in result.values()))
        self.assertTrue(untouched.exists() and other.exists() and wrong.exists())
        self.assertNotIn(shader, result)
        self.assertFalse(self.paths.cache_base.exists())
        row.update(version="v1.3.0-rc.1")
        self.assertEqual(set(self.plan(row)), {first, second, keys, blob})
        row.update(variant="amd", version="v1.3.0")
        self.assertEqual(set(self.plan(row)), {first, second, keys})

    def test_source_gpu_can_be_read_from_the_actual_larp_run(self):
        first, second = self.recipes(self.larp / "pipelines", "larp")
        shader = self.shader(self.larp)
        version = PACKAGES["larp-amd"].version
        log = put(self.base / "old/last.log", (f'larp build {version} build="{version}"\n'
                  'host device: selected high-performance adapter adapter=Radeon vendor=0x1002\n').encode())
        row = self.row("larp", self.larp, variant="unknown", metadata={"lastRun": str(log)})
        self.assertEqual(set(self.plan(row)), {first, second})
        with patch("launcher.gpu.preferred_larp_variant", return_value="amd"):
            plan = self.plan(row)
        self.assertIn(shader, plan)
        self.assertTrue(all(self.paths.cache_for_engine("larp", "amd") in v.parents for v in plan.values()))

    def test_131_candidates_retranslate_130_but_preserve_driver_blobs_and_title_indexes(self):
        old_pipelines = self.larp / "pipelines"
        recipe = self.recipes(old_pipelines, "larp")
        old_shader = self.shader(self.larp)
        driver_blob = self.blob(old_pipelines / self.native)
        for variant, latest, expected in (("nvidia", "v1.3.1-rc.1", "711"),
                                          ("amd", "v1.3.1-amd-rc.1", "64 通道")):
            with self.subTest(variant=variant), patch("launcher.gpu.preferred_larp_variant", return_value=variant), \
                    patch.dict("launcher.previous_cache.PACKAGES", {"larp-amd": SimpleNamespace(version=latest)}):
                document(self.paths.bundle / "runtime/Larp/manifest.json", {"coreVersion": latest})
                row = self.row("larp", self.larp, variant=variant, version="v1.3.0")
                result = plan_cache(self.paths, {"caches": [row]}, game=self.game)
                selected = dict(result["files"])
                self.assertNotIn(old_shader, selected)
                self.assertTrue(set((*recipe, driver_blob)) <= selected.keys())
                notes = " ".join(result["skipped"])
                self.assertIn(expected, notes)
                self.assertIn("1,110", notes)
                self.assertNotIn("711" if variant == "amd" else "64 通道", notes)
                row["version"] = latest
                self.assertIn(old_shader, self.plan(row))
                row["version"] = "v1.2.6-rc.1"
                older = plan_cache(self.paths, {"caches": [row]}, game=self.game)
                self.assertNotIn("1,110", " ".join(older["skipped"]))

    def test_empty_headers_and_local_records_are_filled_then_reinspection_is_a_noop(self):
        for engine, root in (("larp", self.larp), ("darner", self.darner)):
            old_s, old_p = self.recipes(root / "pipelines", engine)
            row = self.row(engine, root)
            target = self.paths.cache_for_engine(engine) / "pipelines"
            shader = put(target / old_s.name, b"VICPSHD1" if engine == "larp" else b"")
            if engine == "larp":
                extra = b"\x01\x05" + b"X" * 8 + b"\0"
                prefix = b"VICPSOS1" + struct.pack("<I", len(extra)) + extra
            else:
                extra = b"Q"*16 + b"\x01\x05" + b"s"*32 + b"\0"
                prefix = struct.pack("<I", len(extra)) + extra
            pipeline = put(target / old_p.name, prefix)
            state = plan_cache(self.paths, {"caches":[row]}, game=self.game)
            plan, = state["catalogs"]
            changes = import_catalog(plan, nullcontext, lambda: None)
            self.assertEqual(sum(n for _, n, _ in changes), 2)
            self.assertEqual(shader.read_bytes(), old_s.read_bytes())
            self.assertTrue(pipeline.read_bytes().startswith(prefix))
            self.assertTrue(pipeline.read_bytes().endswith(old_p.read_bytes()[8 if engine=="larp" else 0:]))
            before = pipeline.stat().st_mtime_ns
            self.assertEqual(import_catalog(plan, nullcontext, lambda: None), [])
            self.assertEqual(pipeline.stat().st_mtime_ns, before)

    def test_corrupt_or_concurrently_changed_destination_is_never_replaced(self):
        s, p = self.recipes(self.larp / "pipelines", "larp")
        root = self.paths.cache_for_engine("larp") / "pipelines"
        dst = put(root / p.name, b"some incompatible record")
        row = plan_cache(self.paths, {"caches":[self.row("larp",self.larp)]}, game=self.game)["catalogs"][0]
        with self.assertRaises(ValueError):
            import_catalog(row, nullcontext, lambda:None)
        self.assertFalse((root/s.name).exists())
        self.assertEqual(dst.read_bytes(), b"some incompatible record")
        dst.write_bytes(b"VICPSOS1")
        @contextmanager
        def racing():
            dst.write_bytes(b"live kernel updated the file")
            yield
        with self.assertRaises(BlockingIOError):
            import_catalog(row, racing, lambda:None)
        self.assertFalse((root/s.name).exists())
        self.assertEqual(dst.read_bytes(), b"live kernel updated the file")

    def test_nested_copied_cache_can_be_matched_row_or_selected_manually(self):
        original = self.larp / "pipelines"
        self.recipes(original, "larp")
        nested = self.paths.cache_for_engine("larp") / "larp"
        s, p = self.recipes(nested / "pipelines", "larp")
        automatic = plan_cache(self.paths, {"caches":[]}, game=self.game)
        self.assertEqual(automatic["files"], [])
        self.assertTrue(automatic["skipped"])
        manual = plan_cache(self.paths, {"caches":[]}, game=self.game, directory=nested)
        self.assertIn(s, dict(manual["files"]))
        self.assertIn(p, dict(manual["files"]))
        matched = plan_cache(self.paths, {"caches":[self.row("larp",self.larp)]}, game=self.game)
        self.assertEqual(len(matched["files"]), 2)
        self.assertEqual(len(matched["sources"]), 2)

    def test_continues_matching_partial_catalog_but_never_overwrites_or_cross_wires_it(self):
        old_s, old_p = self.recipes(self.larp / "pipelines", "larp")
        row = self.row("larp", self.larp)
        custom = self.base / "current-custom-pipelines"
        put(self.paths.shared_settings, ("[system]\npipeline_cache_dir = " + str(custom)).encode())
        dest_s, dest_p = self.plan(row)[old_s], self.plan(row)[old_p]
        self.assertEqual(dest_s.parent, custom)
        put(dest_s, b"already have different shaders")
        self.assertEqual(self.plan(row), {})
        self.assertFalse(dest_p.exists())
        shutil.copyfile(old_s, dest_s)
        self.assertEqual(self.plan(row), {old_p: dest_p})
        shutil.copyfile(old_p, dest_p)
        self.assertFalse(self.plan(row))
        self.assertNotEqual(dest_p.stat().st_ino, old_p.stat().st_ino)
        dest_p.write_bytes(b"kernel appended user data")
        self.assertTrue(old_p.read_bytes().startswith(b"VICPSOS1"))

    def test_darner_old_translator_keeps_title_recipes_and_skips_finish_marks_native_files(self):
        first, second = self.recipes(self.darner / "pipelines", "darner")
        keys = put(self.darner / "pipelines/early-pipelines.txt", b"1" * 32 + b"\n")
        marker = put(self.darner / "translator.txt", b"an old translator")
        finish = put(self.darner / "shaders/.translated-ok", b"ok\n")
        self.shader(self.darner)
        folder = self.darner / "pipelines/adapters" / self.pci
        stamp = put(folder / "host-pipelines.translator", b"an old translator")
        lib = put(folder / "host-pipelines.bin", b"opaque driver cache")
        done = put(self.darner / "pipelines/warm-done.txt", b"0"*16 + b" " + b"d"*32 + b"\n")
        row = self.row("darner", self.darner)
        self.assertEqual(set(self.plan(row)), {first, second, keys})
        marker.write_text(_DARNER_TRANSLATORS["v2026.12.08.01"])
        stamp.write_bytes(marker.read_bytes())
        result = self.plan(row)
        self.assertIn(lib, result)
        self.assertIn(stamp, result)
        self.assertIn(done, result)
        self.assertNotIn(finish, result)
        for p in result.values():
            self.assertIn(self.paths.cache_for_engine("darner"), p.parents)
        marker.unlink()  # Darner can leave a user-named cache without a root marker.
        self.assertIn(lib, self.plan(row))
        stamp.unlink()
        self.assertNotIn(done, self.plan(row))
        self.assertNotIn(lib, self.plan(row))
        # The selected build changes: validator must reject even though config still has the same folder.
        document(self.darner / "pipelines/.book-meta.json", {"game_exe_blake3": "a" * 64})
        self.assertFalse(self.plan(row))

    def test_wrong_title_source_overlap_and_directory_links_are_excluded(self):
        first, second = self.recipes(self.larp / "pipelines", "larp")
        row = self.row("larp", self.larp)
        other = self.base / "other-game"
        put(other / "game_scarlett_master.exe", b"another build")
        self.assertFalse(self.plan(dict(row, gameDirectory=str(other))))
        self.assertFalse(self.plan(self.row("larp", self.paths.cache_for_engine("larp"))))
        put(self.larp / "shaders/ab" / ("a" * 62), b"not a shader")
        alias = self.larp / "shaders/cd"
        outside = self.base / "elsewhere"
        self.shader(outside)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside / "shaders/ab"), str(alias))
        else:
            alias.symlink_to(outside / "shaders/ab", target_is_directory=True)
        self.assertEqual(set(self.plan(row)), {first, second})
