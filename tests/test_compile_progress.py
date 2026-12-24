import tempfile
import unittest
from pathlib import Path

from launcher.compile_progress import sample_progress


class CompileProgressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "session.log"

    def read(self, content, engine="darner", kind="precompile", encoding="utf-8"):
        self.path.write_bytes(content.encode(encoding))
        return sample_progress(engine, self.path, kind)

    def test_darner_run_preload_reports_both_phases(self):
        lines = "translating shaders: 50 of 100, 1 s\n"
        self.assertEqual(self.read(lines)["percent"], 50)
        latest = self.read(lines + "making pipelines: 4 of 16, 2 s\n")
        self.assertEqual((latest["percent"], latest["unit"]), (25, "条管线"))

    def test_darner_tracks_each_stage_against_its_own_total(self):
        samples = (
            ("25000 shaders in the cache, file 812 of 2410 (33 %, 41 % of bytes), 173 s",
             "正在准备着色器文件", 812, 2410),
            ("83559 pipelines known, 83559 to warm; 62500 to make, 10 processes",
             "正在编译渲染管线", 0, 62500),
            ("3000 of 62500, 95 s", "正在编译渲染管线", 3000, 62500),
            ("into the pipeline library: 5595 pipelines (loading and slow ones), 8 threads",
             "正在构建管线库", 0, 5595),
            ("1000 of 5595 in the library, 12 s", "正在构建管线库", 1000, 5595),
            ("5595 of 5595 in the pipeline library in 212 s", "已保存管线库", 5595, 5595),
        )
        transcript = ""
        for line, phase, done, total in samples:
            with self.subTest(phase=phase, done=done):
                transcript += line + "\r\n"
                reading = self.read(transcript + "unrelated message\n")
                self.assertEqual((reading["phase"], reading["completed"], reading["total"], reading["percent"]),
                                 (phase, done, total, done * 100 // total))
        saving = self.read(transcript + "saving the pipeline library\n")
        self.assertIsNone(saving["percent"])
        self.assertEqual(saving["phase"], "正在保存管线库")

    def test_unavailable_incoherent_or_unrelated_counts_do_not_invent_a_percentage(self):
        self.assertIsNone(sample_progress("larp", self.path))
        self.assertIsNone(self.read("worker threads 8/16; current 76%\n"))
        self.assertIsNone(self.read("2 of 0 in the library, 4 s")["percent"])
        self.assertIsNone(self.read("5 of 2 in the library, 4 s")["completed"])

    def test_live_queue_size_is_not_a_completion_fraction(self):
        for engine, info in (("larp", "without a host pipeline (2 being made)"),
                             ("darner", "dropped 3 draws or dispatches (2 being made)")):
            with self.subTest(engine=engine):
                active = self.read(info, engine=engine, kind="game")
                self.assertIn("2 条", active["phase"])
                self.assertIsNone(active["percent"])
                self.assertIsNone(self.read(info + "\n" + info.replace("(2 ", "(0 "), engine, "game"))

    def test_recent_larp_preload_result_reports_unsaved_cache(self):
        start = "INFO larp_gpu::pipeline::make: host pipeline workers: started\n"
        end = "INFO larp_gpu::pipeline::make: pipelines: preload done, leaving made=275 "
        reading = self.read(start + end + "\x1b[3mblobs_not_written\x1b[0m=3\n", "larp")
        self.assertIn("部分缓存尚未写入", reading["phase"])
        self.assertIsNone(reading["percent"])
        self.assertEqual(self.read(start + end + "blobs_not_written=0\n", "larp")["phase"], "预编译已结束")

    def test_scan_is_bounded_and_supports_existing_utf16_logs(self):
        progress = "125 of 500, 2 s"
        self.assertIsNone(self.read(progress + "\n" + "noise\n" * 30000))
        reading = self.read("noise\n" * 30000 + progress, encoding="utf-16")
        self.assertEqual((reading["completed"], reading["percent"]), (125, 25))
