import json
import os
import tempfile
import unittest
from pathlib import Path

from launcher.paths import Paths
from launcher.performance import Performance, _record


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.paths = Paths(root / "config", root / "app", root / "Club")
        self.view = Performance(self.paths)
        self.log = self.paths.local / "logs/game-20261208-100000-1234abcd.log"
        self.log.parent.mkdir(parents=True)

    @staticmethod
    def block(seconds, fps, frames, p95, presented=None, generated=None, busy=80):
        t = f"2026-12-08T10:{seconds // 60:02d}:{seconds % 60:02d}.123456Z "
        interval = (f"{t} INFO larp_gpu::host: times between presents over {frames} frames: "
                    f"shortest 3.0 ms, median 16.6, 95th percentile {p95}, 99th 32.0, longest 50.0\n")
        base = (f"{t} INFO larp_gpu::host: {fps:.1f} fps, {1000/fps:.1f} ms/frame "
                f"(2.0 ms preparing: copies 0.0 ms 0.0 MB; 8.0 ms on the GPU; 0.0 ms copying back 0.0 MB), "
                f"1000 draws/frame; the card about {busy}% busy\n")
        physical = "" if presented is None else f"{t} INFO larp_gpu::host: frame generation: {presented} successful swap-chain presents/sec"
        if physical:
            if generated is not None:
                physical += f", including {generated} generated frames/sec in the last sample"
            physical += "\n"
        return interval + base + physical

    def write_log(self, text, encoding="utf-8"):
        self.log.write_bytes(text.encode(encoding))

    def test_rc2_actual_multiplier_and_independent_display_windows(self):
        header = "dlss           frame generation by DLSS at the start, 1 generated to each frame (2x; asked 4x)\n"
        shown = ("2026-12-08T10:00:08.123456Z INFO larp_gpu::dlssfg: frame generation shown: "
                 "37.2 pictures/s (93 generated, 93 the title's, 9 late and left out); between shown pictures\n")
        for encoding in ("utf-8", "utf-16"):
            self.write_log(header + self.block(5, 18.5, 93, 55) + shown + self.block(10, 25, 125, 45)
                           + shown.replace(":08.", ":19."), encoding)
            sample = self.view.overview()["sample"]
            self.assertEqual(sample["profile"], "DLSS 2×（设置 4×）")
            self.assertEqual((sample["physicalCount"], sample["generatedCount"]), (1, 1))
            self.assertEqual(sample["metrics"]["presentFps"], 37.2)
            self.assertEqual(sample["metrics"]["generatedFps"], 18.6)

    def test_budget_pairs_and_partial_generation_follow_the_frame_report(self):
        def report(second, used, budget, shown, extra):
            return (self.block(second, 30, 150, 34, shown, extra) +
                    f"2026-12-08T10:00:{second:02d}.123457Z INFO larp_gpu::host: "
                    f"the card's own in use {used} MB of a budget of {budget} MB\n")
        self.write_log(report(5, 7100, 7500, 60, 30) + report(10, 7020, 6711, 30, 0) +
                       report(15, 6200, 6600, None, None) + report(20, 6000, 0, 60, 30))
        result = self.view.latest("larp", seconds=0)
        m = result["metrics"]
        self.assertEqual((m["usedMiB"], m["budgetMiB"], m["peakMiB"]), (7020, 6711, 7100))
        self.assertEqual((result["generatedCount"], m["generatedFps"], m["presentFps"]), (3, 20, 50))

    def test_memory_peak_tracks_the_selected_log_and_survives_capture(self):
        self.write_log(self.block(5, 60, 300, 22, 110, 55))
        memory = self.log.with_suffix(".memory.json")
        memory.write_text('{"peakMiB":6144.5}')
        view = self.view.overview()
        self.assertEqual(view["sample"]["metrics"]["peakMiB"], 6144.5)
        captured = self.view.capture(view["source"])
        self.assertEqual(captured["history"][0]["metrics"]["peakMiB"], 6144.5)
        memory.write_text("invalid")
        self.assertNotIn("peakMiB", self.view.overview()["sample"]["metrics"])

    def test_weighted_title_and_measured_output_averages_are_independent(self):
        self.write_log("console        Xbox Series S\nsettings       frame_rate=120, resolution=2560x1440\n"
                       "dlss           frame generation by DLSS at the start, 3 generated to each frame (4x)\n"
                       + self.block(5,60,300,22,110,55,busy=70)
                       + self.block(15,30,300,46,75,40,busy=100)
                       + self.block(20,60,300,30,busy=70))
        view = self.view.overview()
        sample = view["sample"]
        self.assertEqual((sample["count"],sample["physicalCount"],sample["generatedCount"]), (3,2,2))
        self.assertEqual(sample["metrics"]["gameFps"], 45)
        self.assertAlmostEqual(sample["metrics"]["gpuBusy"], 85)
        self.assertEqual(sample["metrics"]["presentFps"], 92.5)
        self.assertEqual(sample["metrics"]["generatedFps"], 47.5)
        self.assertEqual(sample["metrics"]["worstWindowP95Ms"], 46)
        self.assertEqual(sample["generatedCount"],2)
        self.assertIsNone(view["points"][-1]["generatedFps"])
        self.assertEqual(sample["profile"], "Series S · 2560x1440 · DLSS 4×")
        self.assertEqual(sample["duration"], 20)

    def test_explicit_zero_and_missing_counter_are_distinct(self):
        self.write_log(self.block(5,40,200,36,40,0)+self.block(10,40,200,32,42))
        sample = self.view.overview()["sample"]
        self.assertEqual(sample["generatedCount"], 1)
        self.assertEqual(sample["metrics"]["generatedFps"], 0)
        self.write_log("menu: frame_generation=4x\n" + self.block(19,20,100,55))
        sample = self.view.overview()["sample"]
        self.assertEqual(sample["physicalCount"], 0)
        self.assertIsNone(sample["metrics"]["presentFps"])
        self.assertIsNone(sample["metrics"]["generatedFps"])

    def test_select_window_clips_boundary_and_does_not_use_old_sources(self):
        self.write_log(self.block(5,5,25,250)+self.block(22,60,300,32)+self.block(43,30,150,50)
                       +self.block(48,40,200,30)+self.block(53,50,250,29))
        view = self.view.overview(None,30)
        self.assertEqual(view["sample"]["count"],3)
        self.assertEqual(view["sample"]["metrics"]["gameFps"],40)
        self.assertEqual(view["sample"]["duration"],15)
        self.write_log(self.block(20,60,600,22)+self.block(29,30,270,42)+self.block(47,10,180,112))
        view = self.view.overview(None,30)
        self.assertEqual(view["sample"]["duration"],30)
        self.assertEqual(view["sample"]["metrics"]["gameFps"],21)
        self.assertRaises(ValueError,self.view.overview,None,1)

    def test_utf16_ansi_and_incomplete_final_line(self):
        text = "\033[2m" + self.block(20,42,210,24,100,58).replace("\n", "\r\n").rstrip() + "\033[0m"
        for encoding in ("utf-8-sig","utf-16","utf-16-be"):
            raw = text.encode(encoding)
            if encoding=="utf-16-be":
                raw = b"\xfe\xff" + raw
            self.log.write_bytes(raw)
            result = self.view.overview()
            self.assertEqual(result["sample"]["metrics"]["generatedFps"],58,encoding)
            self.assertEqual(result["sample"]["metrics"]["gameFps"],42,encoding)

    def test_club_uses_only_game_logs_and_blocks_source_path_injection(self):
        folder=self.paths.local/"logs"
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("game-20261208-030000-aabbddee.log", "translate-20261208-a.log", "desktop-errors.txt"):
            (folder/name).write_text(self.block(5,60,300,32),encoding="utf8")
        result=self.view.overview()
        self.assertEqual(len(result["sources"]),1)
        self.assertEqual(result["sample"]["engine"],"LARP")
        self.assertRaises(ValueError,self.view.capture,"../../outside")
        self.assertTrue(self.view.overview("moved")["warnings"])

    def test_only_club_sessions_are_read_and_saved_records_work_without_log(self):
        other=self.paths.local.parent/"other-launcher"
        other.mkdir()
        (other/"fps-benchmark.json").write_text('{"avg_fps":88}')
        (other/"unrelated.log").write_text(self.block(5,60,300,26))
        self.assertFalse(self.view.overview()["sources"])
        self.write_log(self.block(5,60,300,26))
        first=self.view.overview()
        self.assertEqual(len(first["sources"]),1)
        self.assertFalse(first["saved"])
        self.view.capture(first["source"]);self.view.capture(first["source"])
        self.log.unlink()
        updated=self.view.overview()
        self.assertFalse(updated["sample"])
        self.assertEqual(len(updated["history"]),1)
        self.assertEqual(updated["history"][0]["metrics"]["gameFps"],60)

    def test_existing_summaries_remain_available_without_exposing_old_source(self):
        self.view.archive.mkdir(parents=True)
        rec=_record({"kind":"legacy","origin":"private name", "end":None, "metrics":{"gameFps":43.4}})
        record_file=self.view.archive/(rec["id"]+".json")
        record_file.write_bytes(json.dumps(rec).encode())
        before=record_file.read_bytes()
        result=self.view.overview()
        self.assertEqual(result["history"][0]["id"],rec["id"])
        self.assertEqual(result["history"][0]["kind"],"summary")
        self.assertNotIn("private name",json.dumps(result))
        self.assertEqual(record_file.read_bytes(),before)

    def test_legacy_darner_log_format_preserves_unknown_utilisation_and_frametimes(self):
        root=self.paths.local/"logs"
        text=("2026-12-08T08:00:10.000000Z INFO darner_gpu::host: 25.5 fps, 39.2 ms/frame "
              "(9.8 preparing: copies 3.1 ms 13.1 MB; 7.8 on the GPU; 4.0 copying back 0.7 MB)\n")
        (root/"darner-game-20261208-080010-abcd.log").write_text(text,encoding="utf8")
        record=self.view.overview()["sample"]
        self.assertEqual(record["engine"],"Darner")
        self.assertEqual(record["metrics"]["cpuMs"],9.8)
        self.assertEqual(record["metrics"]["gpuMs"],7.8)
        self.assertIsNone(record["metrics"]["gpuBusy"])
        self.assertIsNone(record["duration"])

    def test_corrupt_archive_does_not_hide_healthy_samples(self):
        self.write_log(self.block(5,60,300,25))
        self.view.archive.mkdir(parents=True)
        (self.view.archive/("a"*24+".json")).write_text('{"id":1}')
        view=self.view.overview()
        self.assertEqual(view["sample"]["metrics"]["gameFps"],60)
        self.assertEqual(len(view["warnings"]),1)
        self.assertRaises(ValueError,self.view.capture,"missing")

    def test_boundaries_across_many_blocks_do_not_duplicate_full_session_samples(self):
        filler=("#"*1024+"\r\n")*385
        self.write_log(self.block(5,10,50,90)+filler+self.block(10,35,175,44)+filler+self.block(15,45,225,40))
        all_points=self.view.overview(None,0)
        self.assertEqual(all_points["sample"]["count"],3)
        self.assertEqual(all_points["sample"]["metrics"]["gameFps"],30)
        self.assertEqual([p["gameFps"] for p in all_points["points"]],[10,35,45])

    def test_empty_log_does_not_fabricate_samples(self):
        self.write_log("DLSS available, frame_generation=4x")
        self.assertIsNone(self.view.overview()["sample"])
        self.assertRaises(ValueError,self.view.capture,None)
        self.assertFalse(self.view.archive.exists())

    def test_latest_for_graphics_skips_empty_sessions_and_other_engines(self):
        self.write_log(self.block(5, 40, 200, 30, 115, 75))
        empty = self.log.with_name("game-newer.log")
        empty.write_text("settings frame_generation=4x")
        newer = self.log.stat().st_mtime + 5
        os.utime(empty, (newer, newer))
        darner = self.log.with_name("darner-game-session.log")
        darner.write_text(self.block(9, 60, 300, 18))
        self.assertEqual(self.view.latest("larp")["metrics"]["presentFps"], 115)
        self.assertIsNone(self.view.latest("darner")["metrics"]["presentFps"])
        self.assertIsNone(self.view.latest("vodka"))
        source = next(s["id"] for s in self.view._sources() if s["file"] == self.log)
        saved = self.view.capture(source)["sample"]
        self.log.unlink()
        self.assertEqual(self.view.latest("larp")["id"], saved["id"])

    def test_copying_an_old_log_does_not_replace_the_latest_measurement(self):
        from datetime import datetime, timezone
        self.write_log(self.block(50, 46, 230, 29, 120, 74))
        copied = self.log.with_name("game-earlier.log")
        copied.write_text(self.block(5, 24, 120, 51), encoding="utf8")
        written = datetime(2026, 12, 8, 10, 1, tzinfo=timezone.utc).timestamp()
        os.utime(self.log, (written, written))
        os.utime(copied, (written + 20, written + 20))
        self.assertEqual(self.view.latest("larp")["metrics"]["gameFps"], 46)

