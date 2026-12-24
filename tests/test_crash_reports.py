import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZIP_DEFLATED

from launcher import __version__, crash_reports
from launcher.crash_reports import _WATCHDOG, _failure_detail, _watchdog_exit, capture, inspect_archive, latest
from launcher.paths import Paths, atomic_bytes
from launcher.performance import memory_pressure

FG_OFF = ('2026-12-15T10:26:02.805000Z INFO larp_gpu::slfg: Streamline: DLSS Frame Generation '
          'switched on=false times=1 code=0 result="ok"\n')
DEVICE_LOST = '2026-12-15T10:26:09.709711Z WARN larp_gpu::host: no upload buffer error=GPU (0x887A0005)\n'
STALL = '2026-12-15T10:26:29.894419Z WARN larp_gpu::stall: stall: no frame begun for 20 s\n'
WATCHDOG = ('larp: unhandled exception 0xc0000005 at larp-image-b99f876b74d4a77f.dll+0x23cf683\n'
            "known cause: the title's 30-second watchdog ended the run\n")
GPU_EXIT = "larp: host GPU failure: host GPU device removed after 4 submissions; device removed: (0x887A0006)\n"
FG_ON = FG_OFF.replace("10:26:02", "10:25:50").replace("false", "true")
MENU_FRAME = ("2026-12-15T10:26:09.310000Z INFO larp_gpu::host: 60.0 fps, 16.7 ms/frame, 605 draws/frame; "
              "dropped per frame: 0 without a host pipeline (0 being made)\n")
PRESENT_FAILED = ("2026-12-15T10:26:09.733345Z WARN larp_gpu::slfg: Streamline: DLSS Frame Generation: "
                  "a present failed hresult=0x887a0005\n")
FAST_EXIT = FG_ON + FG_OFF + MENU_FRAME + DEVICE_LOST + PRESENT_FAILED + GPU_EXIT
HEAP_START = ("nvidia         shader heap: 512 MiB, the driver's default\n"
              "[advisor] NVIDIA 着色器堆仍为默认 512 MiB（可能导致 0x887A0005 设备丢失崩溃）。\n"
              "INFO larp_gpu::host: adapter=NVIDIA GeForce RTX 4070 SUPER vendor=0x10de is_intel=false vram_mb=11999\n"
              "dlss           frame generation by DLSS at the start, 1 generated to each frame (2x; asked 4x)\n")
HEAP_NOTE = ("ERROR larp_gpu::nvheap: device removal with NVIDIA's shader heap at the driver's default 512 MiB: "
             "a known cause of 0x887A0005 minutes into play; ")
HEAP_LOSS = (HEAP_NOTE + "<路径>\nERROR larp_gpu::tdr: device removal with a reason a GPU timeout does not leave "
             "(that is 0x887A0006 or 0x887A0007) reason=0x887A0005 delay=60\n" + GPU_EXIT.replace("0006", "0005"))


def waiting_menu():
    """A synthetic 30 fps menu, with no watchdog and no app-specific draw count."""
    rows = [FG_OFF.replace("10:26:02", "10:25:50").replace("false", "true"), FG_OFF]
    for n in range(16):
        stamp = f"2026-12-15T10:{26+n//12:02d}:{(n*5+4)%60:02d}Z"
        rows.append(stamp + " INFO larp_gpu::host: 30.0 fps, 33.3 ms/frame, 771 draws/frame; "
                    "dropped per frame: 0 without a host pipeline (0 being made)\n")
        if n == 13:
            rows.append(stamp + " INFO larp_gpu::sessionwatch: session watch: no second of it in the world\n")
    rows.append(DEVICE_LOST.replace("10:26:09", "10:27:22"))
    return "".join(rows)


class CrashReportTests(unittest.TestCase):
    def test_larp_heap_advice_uses_card_capacity_and_real_device_reason(self):
        for vram, target in ((11999, 2048), (11000, 2048), (10999, 1024), (7956, 1024)):
            text = HEAP_START.replace("11999", str(vram)) + "the card's own in use 7972 MB of a budget of 10429 MB\n" + HEAP_LOSS
            result = crash_reports._analyze(dict(engine="larp", variant="nvidia"), crash_reports._clean(text), "")
            detail = result["failure"]
            self.assertEqual(detail["deviceReason"], "0x887A0005")
            self.assertEqual(detail["deviceError"], "0x887A0005")
            self.assertEqual(detail["shaderHeapMiB"], 512)
            self.assertEqual(detail["shaderHeapTargetMiB"], target)
            self.assertEqual(detail["dlssStartup"], {"requested":4, "applied":2})
            self.assertIn(f"{target} MiB", result["diagnosis"])
            self.assertIn("F10", result["diagnosis"])
            self.assertNotRegex(result["diagnosis"], "地图|显卡兼容|TdrDelay")

    def test_no_heap_fix_on_startup_advice_other_errors_or_other_engines(self):
        record = dict(engine="larp", variant="nvidia")
        self.assertEqual(_failure_detail(HEAP_START, record, {}, False)["kind"], "游戏异常退出")
        self.assertEqual(_failure_detail(HEAP_START + "E_OUTOFMEMORY", record, {}, False)["kind"], "显存或内存不足")
        for text, data in ((HEAP_START + GPU_EXIT, record), (HEAP_START + HEAP_LOSS.replace("0005)", "0006)"), record),
                           (HEAP_START + HEAP_LOSS, dict(record, variant="amd")),
                           (HEAP_START + HEAP_LOSS, dict(record, engine="vodka")),
                           (HEAP_START + HEAP_LOSS, dict(record, exitCode=0)),
                           (HEAP_START.replace("512", "2048") + HEAP_LOSS, record),
                           (HEAP_START + HEAP_NOTE + "\n" + MENU_FRAME + HEAP_LOSS.splitlines()[-1], record)):
            with self.subTest(text=text, data=data):
                self.assertNotIn("shaderHeapMiB", _failure_detail(text, data, {}, False))

    def test_heap_already_set_or_shared_profile_does_not_offer_a_second_change(self):
        for extra, suffix, key in (("settings       menu: shader heap 2048 MiB set by larp nv-profile\n",
                                    "<路径>", "shaderHeapPendingMiB"),
                                   ("", "larp's executable is in the NVIDIA profile of other programs", "shaderHeapRestricted"),
                                   ("", "the driver matches larp's executable by its full path", "shaderHeapRestricted")):
            result = crash_reports._analyze(dict(engine="larp", variant="nvidia", exitCode=-2005270523),
                                            HEAP_START + extra + HEAP_LOSS.replace("<路径>", suffix), "")
            self.assertTrue(result["failure"][key])
            self.assertNotIn("shaderHeapTargetMiB", result["failure"])
            self.assertNotIn("F10", result["diagnosis"])

    def test_fast_present_loss_without_stall_or_watchdog(self):
        for code in (0x887A0005, -2005270523, None):
            report = crash_reports._analyze(dict(engine="larp", variant="nvidia", exitCode=code),
                                            crash_reports._clean(FAST_EXIT), "")
            self.assertFalse(report["watchdog"])
            detail = report["failure"]
            self.assertEqual((detail["deviceError"], detail["deviceReason"]), ("0x887A0005", "0x887A0006"))
            self.assertTrue(detail["fgPresentFailed"])
            self.assertEqual(detail["fgOffSeconds"], 6.9)
            self.assertNotIn("menuStallSeconds", detail)
            self.assertIn("地图兼容", report["diagnosis"])

    def test_fast_present_loss_requires_a_complete_recent_transition(self):
        for removed in (FG_ON, FG_OFF, MENU_FRAME, PRESENT_FAILED, GPU_EXIT):
            self.assertNotIn("fgPresentFailed", _failure_detail(FAST_EXIT.replace(removed, ""), {}, {}, False))
        for text in (FAST_EXIT.replace("code=0", "code=1"), FAST_EXIT.replace("10:26:02", "10:25:52"),
                     FAST_EXIT.replace("10:26:09.310", "10:26:00.310"), FAST_EXIT + MENU_FRAME,
                     FAST_EXIT.replace("10:26:09.733", "10:26:12.733"),
                     FAST_EXIT.replace("0x887a0005", "0x887a0007"),
                     FAST_EXIT.replace(MENU_FRAME, MENU_FRAME + FG_ON),
                     FAST_EXIT.replace(DEVICE_LOST, DEVICE_LOST + MENU_FRAME),
                     FAST_EXIT.replace("605 draws", "0 draws"),
                     FAST_EXIT.replace(PRESENT_FAILED, "#0 " + PRESENT_FAILED),
                     FAST_EXIT.replace(DEVICE_LOST, "larp_hle::mapmouse: world map is closed\n" + DEVICE_LOST)):
            with self.subTest(log=text):
                self.assertNotIn("fgPresentFailed", _failure_detail(text, {"exitCode":0x887A0005}, {}, False))
        for code in (0, 1, 0x887A0007, 0xC0000005):
            self.assertNotIn("fgPresentFailed", _failure_detail(FAST_EXIT, {"exitCode":code}, {}, False))

    def test_direct_device_exit_during_long_rendering_menu(self):
        for code in (0x887A0005, -2005270523, None):
            report = crash_reports._analyze(dict(engine="larp", variant="nvidia", exitCode=code),
                                            crash_reports._clean(waiting_menu()), GPU_EXIT)
            detail = report["failure"]
            self.assertFalse(report["watchdog"])
            self.assertEqual((detail["deviceError"], detail["deviceReason"]), ("0x887A0005", "0x887A0006"))
            self.assertEqual((detail["menuStallSeconds"], detail["menuSamples"], detail["menuDraws"]), (75,16,771))
            self.assertEqual(detail["menuToDeviceSeconds"], 79.9)
            self.assertNotIn("fgOffSeconds", detail)
            self.assertNotIn("停帧", report["diagnosis"])
            self.assertIn("地图", report["diagnosis"])

    def test_menu_detection_rejects_idle_recovered_and_incomplete_runs(self):
        normal = waiting_menu() + GPU_EXIT
        late = "2026-12-15T10:27:19Z INFO larp_gpu::host: 30.0 fps,"
        for text in (waiting_menu(), normal.replace("on=true", "on=false"), normal.replace("code=0", "code=1"),
                     normal.replace("no second of it in the world", "in the world 28 fps"),
                     normal.replace(late, late + " 1 draws/frame\n"),
                     normal.replace("10:27:19Z", "10:27:02Z"), normal.replace("10:27:22", "10:29:22"),
                     normal.replace("0 being made", "1 being made"), normal + late,
                     normal.replace("10:27:19Z", "10:27:19Z INFO larp_hle::mapmouse: world map is closed\n" + late),
                     normal.replace("larp: host GPU failure:", "#0 larp: host GPU failure:")):
            failure = _failure_detail(text, {"exitCode":0x887A0005}, {}, False)
            self.assertNotIn("menuStallSeconds", failure)
        for code in (0, 1, 0xC0000005):
            self.assertNotIn("deviceError", _failure_detail(normal, {"exitCode":code}, {}, False))

    def test_pool_diagnostics_keep_counts_but_never_map_coordinates(self):
        text = ("2026-01-01T12:11:00Z INFO larp_hle::mapmouse: mouse and keyboard: the world map is open x=111 y=222\n"
                "INFO larp_hle::mapmouse: map zoomed at the cursor x=333 y=444\n"
                "INFO larp_gpu::pager: streamed memory: the title's pool budget lowered from 3977 MB to 2400 MB\n"
                "INFO larp_gpu::pager: streamed memory: 384213 refusals of 123.1 MB in all for the title's budget\n"
                "INFO larp_gpu::pager: streamed memory: secret=private\n")
        clean = crash_reports._clean(text)
        self.assertIn("world map is open", clean)
        self.assertIn("2400 MB", clean)
        self.assertNotIn("x=", clean)
        self.assertNotIn("private", clean)
        failure = _failure_detail(clean, {}, {}, False)
        self.assertEqual(failure["streamRefusals"], 384213)
        self.assertNotIn("deviceError", failure)

    def test_device_loss_precedes_watchdog_even_with_long_thread_dump(self):
        log = (FG_OFF + "larp_gpu::host: 16.5 fps, 60 ms/frame\n" + DEVICE_LOST +
               "larp_gpu::host: 0.0 fps, waiting\n" + STALL + "  #0 thread.dll+0x123\n" * 3000 + WATCHDOG)
        for text in (log, crash_reports._clean(log)):
            result = crash_reports._analyze(dict(engine="larp", variant="nvidia", exitCode=-1073741819), text, "")
            failure = result["failure"]
            self.assertTrue(result["watchdog"])
            self.assertEqual((failure["kind"], failure["deviceError"], failure["fgOffSeconds"]),
                             ("显卡设备异常", "0x887A0005", 6.9))
            self.assertEqual((failure["exception"], failure["offset"]), ("0XC0000005", "0x23cf683"))
            self.assertNotIn("编译缓存", result["diagnosis"])

    def test_ignore_stale_unrelated_or_recovered_gpu_errors(self):
        frame = "larp_gpu::host: 24.0 fps, 41.7 ms/frame\n"
        for text in (STALL, "#0 example.dll+0x887A0005\n" + STALL, DEVICE_LOST + frame + STALL,
                     DEVICE_LOST + STALL + frame, DEVICE_LOST.replace("10:26:", "10:22:") + STALL,
                     STALL + DEVICE_LOST):
            with self.subTest(text=text):
                detail = _failure_detail(FG_OFF + text + WATCHDOG, {}, {}, True)
                self.assertNotIn("deviceError", detail)
                self.assertEqual(detail["kind"], "访问冲突")

    def test_device_error_does_not_always_follow_a_recent_successful_fg_switch(self):
        for switch in ("", FG_OFF + FG_OFF.replace("false", "true"), FG_OFF.replace("code=0", "code=1"),
                       FG_OFF.replace("10:26:", "10:25:"), FG_OFF.partition(" ")[2]):
            text = switch + DEVICE_LOST.replace("0x887A0005", "DXGI_ERROR_DEVICE_RESET") + STALL + WATCHDOG
            detail = _failure_detail(text, {}, {}, True)
            self.assertEqual(detail["deviceError"], "0x887A0007")
            self.assertNotIn("fgOffSeconds", detail)

    def test_budget_can_drop_after_peak_usage(self):
        result = memory_pressure([(7500, 7900), (6550, 6100), (0, 0), (None, 1)])
        self.assertEqual((result["peakMiB"], result["peakBudgetMiB"]), (7500, 7900))
        self.assertEqual((result["usedMiB"], result["budgetMiB"]), (6550, 6100))
        self.assertEqual(result["overBudgetCount"], 1)

    def test_signed_exit_and_last_exception_do_not_mix_sites(self):
        detail = _failure_detail("", {"exitCode": -1073741819}, {}, False)
        self.assertEqual((detail["kind"],detail["exitHex"]), ("访问冲突","0xC0000005"))
        detail = _failure_detail("unhandled exception 0xC0000005 at first.dll+0x123\n"
                                 "unhandled exception 0x887a0006\n  #0 GPU.dll + 00aF\n", {}, {}, False)
        self.assertEqual((detail["kind"],detail["module"],detail["offset"]), ("显卡设备异常","GPU.dll","0xaf"))

    def test_same_offset_in_an_unrelated_module_does_not_imply_watchdog(self):
        self.assertIsNone(_WATCHDOG.search("unhandled exception 0xc0000005 at other.dll+0x2215c35"))
        self.assertIsNone(_WATCHDOG.search("stall: no frame begun for 20 s"))
        self.assertIsNotNone(_WATCHDOG.search("known cause: 30-second watchdog ended"))

    def test_old_watchdog_site_needs_a_stall_in_the_same_failure(self):
        stall = "stall: no frame begun for 20 s\n"
        site = "unhandled exception 0xc0000005 at larp-image-b99f876b74d4a77f.dll+0x2215c35\n"
        self.assertTrue(_watchdog_exit("known cause: 30-second watchdog ended"))
        self.assertTrue(_watchdog_exit(stall + site))
        self.assertFalse(_watchdog_exit(site))
        self.assertFalse(_watchdog_exit(site + stall))
        self.assertFalse(_watchdog_exit(stall + site + "unhandled exception 0x887a0005"))
        self.assertFalse(_watchdog_exit(stall + ("progress\n" * 1000) + site))
        self.assertFalse(_watchdog_exit(stall + site.replace("0xc0000005", "0x887a0005")))

    def test_memory_pressure_keeps_peak_budget_and_over_budget_count(self):
        result = memory_pressure([(6200, 6673), (6970, 6742), (7020, 6711), (0, 0)])
        self.assertEqual(result["peakMiB"], 7020)
        self.assertEqual(result["peakBudgetMiB"], 6711)
        self.assertEqual(result["overBudgetCount"], 2)
        self.assertGreater(result["peakRatio"], 1)

    def test_access_violation_records_module_and_memory_pressure(self):
        detail = _failure_detail(
            "stall: no frame begun for 20 s\n"
            "unhandled exception 0xc0000005 at larp-image-b99f876b74d4a77f.dll+0x2215c35\n",
            {"exitCode": 3221225477},
            {"peakMiB": 7020, "peakBudgetMiB": 6711, "overBudgetCount": 2},
            True,
        )
        self.assertEqual(detail["kind"], "访问冲突")
        self.assertEqual(detail["exception"], "0XC0000005")
        self.assertEqual(detail["module"], "larp-image-b99f876b74d4a77f.dll")
        self.assertEqual(detail["offset"], "0x2215c35")
        self.assertEqual(detail["videoMemory"]["overBudgetCount"], 2)


class CrashArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.report = self.root / "玩家的报告 (2).ZIP"
        self.meta = {"engine": "larp", "variant": "nvidia", "club": "0.5.9", "exitCode": -1073741819}

    def write(self, meta, game="", **extra):
        with ZipFile(self.report, "w", ZIP_DEFLATED) as archive:
            archive.writestr("summary.json", json.dumps(meta))
            archive.writestr("game.log", game)
            for name, text in extra.items():
                archive.writestr(name, text)

    def test_074_shader_heap_replay_is_local_only_and_ignores_supplied_diagnosis(self):
        paths = Paths.for_user(self.root, self.root / "profile")
        name = "GTA6Club-crash-game-heap.zip"
        meta = dict(self.meta, club="0.7.4", exitCode=0x887A0005, diagnosis="advice from zip")
        detail = dict(kind="显卡设备异常", exitHex="0x887A0005", deviceError="0x887A0005", deviceReason="0x887A0005")
        session = dict(meta, status="failed", kind="game", log="game-heap.log", crashReport=name, crashDetail=detail)
        self.write(meta, HEAP_START + HEAP_LOSS)
        original = self.report.read_bytes()
        analysis = inspect_archive(self.report)
        self.assertIn("2048 MiB", analysis["reason"])
        self.assertNotIn(meta["diagnosis"], analysis["reason"])
        self.assertIs(crash_reports.previous_session(paths, session), session)
        self.assertEqual(self.report.read_bytes(), original)
        self.assertFalse(paths.local.exists())
        atomic_bytes(paths.local / "reports/crashes" / name, original)
        updated = crash_reports.previous_session(paths, session)
        self.assertEqual(updated["crashDetail"], analysis["failure"])
        self.assertIs(crash_reports.previous_session(paths, updated), updated)
        issue = crash_reports.previous_hang(paths, dict(meta, report=name, failure=detail))
        self.assertEqual(issue["reason"], analysis["reason"])
        self.assertEqual(issue["failure"], analysis["failure"])

    def test_startup_advisor_alone_does_not_create_a_crash_report(self):
        paths = Paths.for_user(self.root, self.root / "profile")
        atomic_bytes(paths.local / "logs/game-advisor.log", HEAP_START.encode())
        session = dict(kind="game", status="ended", engine="larp", variant="nvidia", log="game-advisor.log")
        self.assertFalse(capture(paths, session))
        self.assertEqual(session["status"], "ended")
        self.assertIsNone(latest(paths))

    def test_reconsider_072_device_error_only_from_its_own_local_evidence(self):
        paths = Paths.for_user(self.root, self.root / "profile")
        name = "GTA6Club-crash-game-fast.zip"
        meta = dict(self.meta, club="0.7.2", exitCode=0x887A0005)
        detail = dict(kind="显卡设备异常", exitHex="0x887A0005", deviceError="0x887A0005", deviceReason="0x887A0006")
        session = dict(meta, kind="game", status="failed", watchdog=False, crashDetail=detail,
                       log="game-fast.log", crashReport=name)
        self.write(meta, FAST_EXIT)
        self.assertTrue(inspect_archive(self.report)["failure"]["fgPresentFailed"])
        self.assertIs(crash_reports.previous_session(paths, session), session)
        local = paths.local / "reports/crashes" / name
        atomic_bytes(local, self.report.read_bytes())
        for change in (dict(log="game-unrelated.log"), dict(exitCode=0), dict(status="completed"), dict(variant="amd")):
            other = dict(session, **change)
            self.assertIs(crash_reports.previous_session(paths, other), other)
        new = crash_reports.previous_session(paths, session)
        self.assertTrue(new["crashDetail"]["fgPresentFailed"])
        self.assertIs(crash_reports.previous_session(paths, new), new)
        self.assertEqual(self.report.read_bytes(), local.read_bytes())
        self.assertNotIn("fgPresentFailed", detail)
        issue = dict(meta, report=name, failure=detail, watchdog=False)
        self.assertEqual(crash_reports.previous_hang(paths, issue)["failure"], new["crashDetail"])
        atomic_bytes(local, b"not a zip")
        atomic_bytes(paths.local / "logs/game-fast.log", FAST_EXIT.encode())
        self.assertEqual(crash_reports.previous_session(paths, session)["crashDetail"], new["crashDetail"])
        atomic_bytes(paths.local / "logs/game-fast.log", (DEVICE_LOST + GPU_EXIT).encode())
        self.assertIs(crash_reports.previous_session(paths, session), session)
        self.assertIs(crash_reports.previous_hang(paths, issue), issue)

    def test_report_separates_map_choice_from_launch_and_ignores_arbitrary_values(self):
        meta = dict(self.meta, exitCode=0x887A0005, mapMode="on", mapRecovery=True)
        self.write(meta, DEVICE_LOST + GPU_EXIT)
        analysis = inspect_archive(self.report)
        self.assertEqual((analysis["mapMode"], analysis["mapRecovery"]), ("on", True))
        self.assertIn("已按地图兼容参数启动", analysis["reason"])
        for data in (dict(mapMode="private path"), dict(mapRecovery="on"), dict(variant="amd")):
            self.write(dict(meta, **data), DEVICE_LOST + GPU_EXIT)
            report = inspect_archive(self.report)
            self.assertNotIn("mapMode", report)
            self.assertNotIn("mapRecovery", report)

    def test_old_local_report_is_rechecked_only_for_the_matching_session(self):
        paths = Paths.for_user(self.root, self.root / "profile")
        name = "GTA6Club-crash-game-123-test.zip"
        game = ("adapter=RTX 4060 vendor=0x10de is_intel=false vram_mb=7956\n" +
                FG_OFF + DEVICE_LOST + STALL + WATCHDOG)
        self.write(dict(self.meta, club="0.6.6"), game)
        detail = {"kind":"访问冲突", "exitHex":"0xC0000005"}
        legacy = dict(self.meta, kind="game", status="failed", watchdog=True, crashReport=name,
                      log="game-123-test.log", crashDetail=detail)
        self.assertEqual(inspect_archive(self.report)["failure"]["deviceError"], "0x887A0005")
        self.assertIs(crash_reports.previous_session(paths, legacy), legacy)
        local = paths.local / "reports/crashes" / name
        atomic_bytes(local, self.report.read_bytes())
        for change in (dict(log="game-other.log"), dict(status="completed"),
                       dict(variant="amd"), dict(crashReport="../" + name)):
            other = dict(legacy, **change)
            self.assertIs(crash_reports.previous_session(paths, other), other)
        restored = crash_reports.previous_session(paths, legacy)
        self.assertEqual(restored["crashVramMiB"], 7956)
        self.assertEqual(restored["crashDetail"]["fgOffSeconds"], 6.9)
        self.assertEqual(restored["crashDetail"]["exitHex"], "0xC0000005")
        issue = dict(self.meta, report=name, watchdog=True, failure=detail)
        self.assertEqual(crash_reports.previous_hang(paths, issue)["failure"], restored["crashDetail"])
        self.assertEqual(legacy["crashDetail"]["kind"], "访问冲突")
        self.assertEqual(local.read_bytes(), self.report.read_bytes())
        local.write_bytes(b"corrupt")
        atomic_bytes(paths.local / "logs" / legacy["log"], game.encode())
        self.assertEqual(crash_reports.previous_session(paths, legacy)["crashDetail"], restored["crashDetail"])

    def test_signed_direct_exit_replayed_from_matched_zip_or_raw_log_only(self):
        paths = Paths.for_user(self.root, self.root / "profile")
        name = "GTA6Club-crash-game-sample.zip"
        game = "adapter=RTX 4060 vendor=0x10de is_intel=false vram_mb=7956\n" + waiting_menu()
        meta = dict(self.meta, club="0.7.1", exitCode=-2005270523)
        self.write(meta, game, **{"kernel.log": GPU_EXIT})
        original = self.report.read_bytes()
        detail = dict(kind="显卡设备异常", exitHex="0x887A0005")
        legacy = dict(meta, status="failed", watchdog=False, kind="game", log="game-sample.log",
                      crashReport=name, crashDetail=detail)
        self.assertEqual(inspect_archive(self.report)["failure"]["menuStallSeconds"], 75.0)
        self.assertIs(crash_reports.previous_session(paths, legacy), legacy)
        local = paths.local / "reports/crashes" / name
        atomic_bytes(local, original)
        for change in (dict(status="completed"), dict(log="game-other.log"), dict(exitCode=0),
                       dict(variant="amd"), dict(crashReport="../" + name)):
            other = dict(legacy, **change)
            self.assertIs(crash_reports.previous_session(paths, other), other)
        restored = crash_reports.previous_session(paths, legacy)
        self.assertEqual(restored["crashDetail"]["menuSamples"], 16)
        self.assertEqual(restored["crashVramMiB"], 7956)
        issue = dict(meta, report=name, watchdog=False, failure=detail)
        self.assertEqual(crash_reports.previous_hang(paths, issue)["failure"], restored["crashDetail"])
        self.assertEqual(original, local.read_bytes())
        self.assertEqual(original, self.report.read_bytes())
        atomic_bytes(local, b"broken zip")
        atomic_bytes(paths.local / "logs/game-sample.log", (game + GPU_EXIT).encode())
        self.assertEqual(crash_reports.previous_session(paths, legacy)["crashDetail"], restored["crashDetail"])

    def test_reanalyze_legacy_report_without_using_local_state_or_including_private_fields(self):
        text = ("INFO larp build v1.3.1\nadapter=NVIDIA RTX 4060 Laptop GPU vendor=0x10de vram_mb=7956\n"
                "stall: no frame begun for 20 s\nunhandled exception 0xc0000005 at APP.dll+0x3f\n"
                "ERROR C:\\Users\\player\\x\n" +
                "the card's own in use 7020 MB of a budget of 6711 MB\n" * 10)
        self.write(dict(self.meta, diagnosis="archive comment", loadedMods=["private extension"],
                        log="never-read.log", configurationChanges=[{"label": "private label"}]),
                   text, **{"kernel.log": "known cause: 30-second watchdog ended\n"})
        original = self.report.read_bytes()
        data = inspect_archive(str(self.report))
        self.assertEqual((data["club"], data["version"], data["vramMiB"]), ("0.5.9", "v1.3.1", 7956))
        self.assertTrue(data["watchdog"])
        self.assertIn("20 秒", data["reason"])
        self.assertEqual(data["failure"]["module"], "APP.dll")
        self.assertEqual(data["videoMemory"]["overBudgetCount"], 6)
        self.assertNotRegex(json.dumps(data), "player|archive comment|private|never-read")
        self.assertEqual(list(self.root.iterdir()), [self.report])
        self.assertEqual(self.report.read_bytes(), original)

    def test_local_capture_and_reopened_report_agree(self):
        paths = Paths.for_user(self.root, self.root / "profile")
        log = paths.local / "logs/game-1.log"
        atomic_bytes(log, ("vodka build v2.0.1-rc.4\nadapter=NVIDIA RTX 4070 vendor=0x10de vram_mb=12288\n"
                           "the card's own in use 8300 MB of a budget of 8200 MB\n"
                           "larp: unhandled exception 0xc0000005 at test.dll+0x4\n").encode())
        record = dict(engine="vodka", variant="nvidia", log=str(log), kind="game", status="failed", exitCode=-1073741819)
        self.assertTrue(capture(paths, record))
        data = inspect_archive(latest(paths))
        self.assertEqual((data["club"], data["version"]), (__version__, "v2.0.1-rc.4"))
        self.assertEqual((data["reason"], data["failure"]), (record["crashMessage"], record["crashDetail"]))
        self.assertEqual(data["videoMemory"]["budgetMiB"], 8200)
        self.assertEqual(data["gpu"], record["crashGpu"])

    def test_report_ignores_unverified_free_text_and_unrelated_filenames(self):
        self.write(dict(self.meta, gpu="C:/Users/name", coreVersion="test", watchdog=True, stallSeconds=500,
                        variant=["amd"], exitCode="1", failure={"kind": "fake"}, videoMemory={"overBudget": 5}),
                   "unhandled exception 0xc0000005 at token.dll+0x2215c35")
        data = inspect_archive(self.report)
        self.assertNotRegex(json.dumps(data), "Users|test|fake|token|overBudget|amd")
        self.assertFalse(data["watchdog"])
        self.assertIsNone(data["stallSeconds"])

    def test_corrupt_wrong_type_oversized_and_duplicate_reports_do_not_open(self):
        self.report.write_bytes(b"broken zip")
        with self.assertRaisesRegex(ValueError, "崩溃包"):
            inspect_archive(self.report)
        for meta in (None, "anything", {}, dict(self.meta, club="abc"), dict(self.meta, engine=7)):
            self.write(meta)
            with self.assertRaisesRegex(ValueError, "崩溃包"):
                inspect_archive(self.report)
        for extra in ({"../escaped.txt": "test"}, {"kernel.log": "x" * ((2 << 20) + 1)}):
            self.write(self.meta, **extra)
            with self.assertRaisesRegex(ValueError, "崩溃包"):
                inspect_archive(self.report)
        self.write(self.meta)
        with self.assertWarns(UserWarning), ZipFile(self.report, "a") as archive:
            archive.writestr("game.log", "duplicate")
        with self.assertRaisesRegex(ValueError, "崩溃包"):
            inspect_archive(self.report)
        self.assertEqual(list(self.root.iterdir()), [self.report])


if __name__ == "__main__":
    unittest.main()
