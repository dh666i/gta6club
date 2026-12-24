import json
import os
from pathlib import Path
import tempfile
import unittest

from launcher.cache_report import _WINDOW, last_cache_usage
from launcher.paths import Paths


class CacheReportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = Paths(root / "library", root / "bundle", root / "local")
        self.logs = self.paths.local / "logs"
        self.logs.mkdir(parents=True)

    def record(self, text, engine="larp", variant="nvidia", *, precompile=False, encoding="utf-8"):
        log = self.logs / f"{engine}-{'translate' if precompile else 'game'}-session.log"
        log.write_bytes(text.encode(encoding))
        name = "runtime-session.json"
        if precompile:
            name = "last-precompile" + ("-darner" if engine == "darner" else "-larp-amd" if variant == "amd" else "") + ".json"
        (self.paths.local / name).write_text(json.dumps({"engine":engine, "variant":variant,
            "kind":"precompile" if precompile else "game", "log":str(log)}), encoding="utf-8")
        return log

    def test_larp_separates_skipped_and_loaded_and_does_not_count_manifest_twice(self):
        self.record("INFO pipeline warm manifest: loaded, pipelines with a blob on disk are passed over undescribed entries=74000\n"
                    "INFO pipelines: every queued one is made, the title gets its input "
                    "made=83942 loaded_with_blob=5276 skipped_with_blob=78665 created_without_blob=1 "
                    "manifest_skipped=78662 shader_cache_hits=5367 shader_cache_misses=2\n", encoding="utf-16")
        report = last_cache_usage(self.paths, "larp", "nvidia")
        self.assertEqual((report["pipelinesLoaded"], report["pipelinesSkipped"], report["pipelinesNew"]), (5276,78665,1))
        self.assertEqual((report["shaderHits"], report["shaderNew"], report["indexEntries"]), (5367,2,74000))
        self.assertIsNone(last_cache_usage(self.paths, "larp", "amd"))
        self.assertIsNone(last_cache_usage(self.paths, "darner", "windows"))

    def test_darner_uses_warm_up_summary_not_running_counter_and_reports_zero(self):
        self.record("0 shaders in the cache, file 1 of 1 (0 s)\n"
                    "host pipeline library loaded bytes=1030927396 mapped=true\n"
                    "1 shaders in the cache (0 new, 1 from the cache), 0 do not translate, 0 s\n",
                    "darner", "windows", precompile=True)
        report = last_cache_usage(self.paths, "darner", "windows")
        self.assertEqual((report["libraryBytes"], report["shaderHits"], report["shaderNew"]), (1030927396,1,0))
        self.assertEqual(report["kind"], "precompile")
        self.record("0 shaders in the cache, file 1 of 1 (0 s)\n", "darner", "windows", precompile=True)
        self.assertNotIn("shaderNew", last_cache_usage(self.paths, "darner", "windows"))

    def test_latest_log_has_its_own_counts_and_large_logs_use_bounded_head_and_tail(self):
        old = self.record("INFO shaders: from the cache and translated so far hits=12 misses=3", precompile=True)
        os.utime(old, (1,1))
        self.record("INFO pipeline warm manifest: loaded, pipelines with a blob on disk are passed over undescribed entries=500\n"+
                    ("a" * _WINDOW) + "\nINFO shaders: from the cache and translated so far hits=777 misses=111\n"+
                    ("b" * _WINDOW) + "\nWARN some last event\n")
        report = last_cache_usage(self.paths, "larp", "nvidia")
        self.assertEqual(report["indexEntries"],500)
        self.assertNotIn("shaderHits",report)
        self.assertEqual(report["kind"], "game")
