"""Keep a bounded, shareable report for each abnormal game exit."""
from datetime import datetime, timezone
from functools import lru_cache
import io
import json
from pathlib import Path
import re
import zlib
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from . import __version__, component_store as store
from .paths import atomic_bytes

_PATTERN = re.compile(r"GTA6Club-crash-[\w-]{1,90}\.zip")
_REPORT_LIMITS = {"summary.json": 128 << 10, "game.log": 4 << 20, "kernel.log": 2 << 20,
                  "frame-generation.log": 256 << 10}
_VERSION = re.compile(r"v?[0-9]{1,4}(?:\.[0-9]{1,6}){1,3}(?:-[a-zA-Z0-9.-]{1,32})?")
_BUILD = re.compile(r"\b(?:larp|vodka) build\s+(" + _VERSION.pattern + r")\b", re.I)
_ANSI = re.compile(r"\x1b\[[\d;]*[a-zA-Z]")
_STALL = re.compile(r"stall: no frame begun for (\d{1,6}) s", re.I)
_CARD_WAIT = re.compile(r'card wait: (not ended after 10 s|still not ended[^\r\n]{0,90}?|ended after all)[^\r\n]{0,90}?\bwhat="([^"\r\n]{1,68})"', re.I)
_NO_MFG = re.compile(r"Streamline: DLSS Frame Generation is on, but no generated frame was shown", re.I)
_WATCHDOG = re.compile(r"30-second watchdog ended", re.I)
_WATCHDOG_SITE = re.compile(r"unhandled exception\s+0xc0000005\b.{1,100}\blarp-image-[\da-f]+\.dll\+0x(?:2215c35|23cf683)\b", re.I)
_EXCEPTION = re.compile(r"unhandled exception\s+(0x[0-9a-f]{8})\b", re.I)
_CRASH_SITE = re.compile(r"([A-Za-z0-9_.-]{1,160}\.(?:dll|exe))\s*\+\s*(?:0x)?([0-9a-f]{1,16})\b", re.I)
_DEVICE_LOST = re.compile(r"DXGI_ERROR_DEVICE_(?:REMOVED|HUNG|RESET)|\b0x887a000[567]\b", re.I)
# The advisor quotes a possible HRESULT on an otherwise healthy startup.
# The TDR explainer also quotes codes which the driver did NOT return.
_DEVICE_ADVICE = re.compile(r"^(?:[ \t]*\[advisor\]|[^\r\n]{0,100}\blarp_gpu::(?:nvheap|tdr):)[^\r\n]*", re.I | re.M)
_HEAP_READ = re.compile(r"^nvidia[ \t]+shader heap: (\d{1,5}) MiB,", re.I | re.M)
_HEAP_REMOVAL = re.compile(
    r"\blarp_gpu::nvheap: device removal with NVIDIA's shader heap at (?:the driver's default )?"
    r"(\d{1,4}) MiB: a known cause of 0x887a0005\b([^\r\n]{0,600})", re.I)
_HEAP_SET = re.compile(r"^settings[ \t]+menu: shader heap (1024|2048) MiB set by larp nv-profile\b", re.I | re.M)
_MEMORY_ERROR = re.compile(r"out of (?:video )?memory|E_OUTOFMEMORY|\b0x8007000e\b", re.I)
_ADAPTER = re.compile(r"\badapter=([\w .()/-]{1,100}?) vendor=0x[\da-f]+ (?:is_intel=(?:true|false) )?vram_mb=(\d{2,6})\b", re.I)
_FG_SWITCH = re.compile(r"Streamline: DLSS Frame Generation switched on=(true|false)\b.*?\bcode=0\b", re.I)
_FG_PRESENT_LOST = re.compile(r"larp_gpu::slfg:\s+Streamline: DLSS Frame Generation: a present failed "
                              r"hresult=(0x887a000[567])\b", re.I)
_DEVICE_CODES = {"DXGI_ERROR_DEVICE_REMOVED":"0x887A0005", "DXGI_ERROR_DEVICE_HUNG":"0x887A0006",
                 "DXGI_ERROR_DEVICE_RESET":"0x887A0007"}
_RENDERING = re.compile(r"larp_gpu::host:\s*(\d{1,6}(?:\.\d+)?) fps,")
_DRAW_COUNT = re.compile(r"\b(\d{1,8}) draws/frame; dropped per frame: 0 without a host pipeline \(0 being made\)")
_GPU_REMOVED = re.compile(r"(?:larp_gpu::host:\s*|^larp: host GPU failure: )host GPU device removed\b", re.I)
_POOL_REFUSALS = re.compile(r"streamed memory: (\d{1,18}) refusals? of .{1,100}?for the title's budget\b", re.I)
_MAP_STATE = re.compile(r"larp_hle::mapmouse:\s*(?:mouse and keyboard: the )?world map is (open|closed)\b", re.I)
_DEVICE_CONTEXT = re.compile(r"larp_gpu::|streamline|hresult|dxgi_error_device_|GetDeviceRemovedReason", re.I)
_GPU = re.compile(r"^gpu\s+([\w .()/-]{1,100}) \(vendor 0x[\da-f]+, device 0x[\da-f]+\), driver ([\d.]+)", re.I | re.M)
_MOD = re.compile(r"^Mod ([\w .-]{1,70}) loaded\b", re.M)
_FAILURE = re.compile(r"unhandled exception|panicked at|fatal error|DXGI_ERROR_DEVICE_(?:REMOVED|HUNG|RESET)", re.I)
_PRIVATE = re.compile(r"backtracebreakpad|password|passwd|token|authorization|cookie|user.?name|secret|"
                      r"session.?id|sharedid|xuid|room.?name|player.?name|chat|(?:https?|wss?)://|@|"
                      r"(?:\d{1,3}\.){3}\d{1,3}\b", re.I)
_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/home/|/Users/)[^\r\n]*")
_TRACE = re.compile(r"^\s*(?:#\d+|thread \d+|known cause:|(?:larp|darner|vodka|kelvaroq):|what helps:|"
                    r"Mod [\w .-]+ (?:loaded|failed|:)|(?:rax|r8|rip|rsp)\b)|"
                    r"watchdog|no frame begun|card wait:|(?:wait|held) .{0,45}(?:thread|ms)|"
                    r"bink movie|fps,|card memory|the card's own in use|device removed|graphics card|driver version|adapter[ =]|"
                    r"larp_gpu::pager:.*?streamed memory:|larp_gpu::sessionwatch: session watch|"
                    r"frame generation|presentCommon|pacer|reflex:|(?:larp|vodka) build|out of (?:video )?memory|"
                    r"0x887a000[567]\b|device-removed data|GetDeviceRemovedReason|DRED\b|breadcrumbs|page fault VA|shader heap|"
                    r"(?:ERROR|FATAL|PANIC|exception|crash|DXGI_ERROR)\b", re.I)
_OPTIONS = ("FRAME_GENERATION", "FRAME_GENERATOR", "FG_BACKEND", "REFLEX", "MFG_UNLOCKER", "UPSCALER",
            "UPSCALER_SCALE", "RESOLUTION", "FRAME_RATE", "TEXTURE_DETAIL", "SKIP_BINK", "SKIP_INTRO",
            "NO_MODS", "STACKS_AT_KILL", "DISPLAY_MODE", "CONTROLS", "ALIAS_SHARE", "CVV",
            "D3D12_DRED", "BYTE_VIEWS")


def graphics(env):
    return {k: str(v)[:64] for k, v in env.items()
            if k.partition("_")[0] in ("DARNER", "LARP", "KELVAROQ") and k.partition("_")[2] in _OPTIONS
            and re.fullmatch(r"[\w .+-]+", str(v))}


def _tail(path, size=1024 * 1024, *, header=0):
    try:
        if not store.ordinary(store.safe_location(path)):
            return ""
        with path.open("rb") as stream:
            bom = stream.read(2)
            offset = max(0, stream.seek(0, 2) - size)
            offset -= offset % 2
            stream.seek(0)
            prefix = stream.read(min(header, offset))
            stream.seek(offset)
            data = stream.read(size + 2)
        encoding = {b"\xff\xfe": "utf-16le", b"\xfe\xff": "utf-16be"}.get(bom, "utf8")
        if prefix:
            sep = "\n".encode(encoding)
            if len(prefix) != offset:
                prefix = prefix.rpartition(sep)[0] + sep
                data = data.partition(sep)[2]
            data = prefix + data
        return _ANSI.sub("", data.decode(encoding, errors="replace"))
    except (ValueError, OSError):
        return ""


def _clean(text):
    rows = []
    for line in text.splitlines():
        line = line[:1100]
        mod = _MOD.match(line)
        if _PRIVATE.search(line):
            continue
        if "larp_hle::mapmouse:" in line:
            # Map coordinates, markers and input details do not belong in a shared ZIP.
            state = _MAP_STATE.search(line)
            if state:
                stamp = _event_time(line)
                rows.append((stamp.isoformat() + " " if stamp else "") + state[0])
        elif mod:
            rows.append(mod[0])
        elif _TRACE.search(line):
            rows.append(_PATH.sub("<路径>", line))
    return "\n".join(rows)


def _engine_log(paths, record):
    pid = record.get("pid")
    if type(pid) is not int or record.get("multiplayer"):
        return ""
    if record.get("engine") == "kelvaroq":
        log = paths.player_for_engine("kelvaroq") / "logs/engine.log"
        if log.is_file() and _in_session(record, log.stat().st_mtime):
            text = _tail(log)
            if record.get("status") == "failed" or _FAILURE.search(text) or "crash report:" in text:
                return _clean(text)
        return ""
    directory = paths.data_dir
    if record.get("engine") == "vodka" or record.get("variant") == "amd":
        directory = paths.player_for_engine(record["engine"], record["variant"]) / "data"
    text = _tail(directory / "7952987A/crashes.log")
    for part in reversed(re.split(r"(?m)^unix time ", text)[1:]):
        match = re.match(r"(\d+), process (\d+)\b", part)
        if match and int(match[2]) == pid and _in_session(record, int(match[1])):
            return _clean(part)
    return ""


def _in_session(record, timestamp):
    start = datetime.fromisoformat(record["started"]).timestamp()
    end = datetime.fromisoformat(record["ended"]).timestamp() if record.get("ended") else datetime.now().timestamp()
    return start - 2 <= timestamp <= end + 3


def _watchdog_exit(text):
    if _WATCHDOG.search(text):
        return True
    # Old builds may omit the reason. An offset alone is ambiguous across
    # releases, so require a recent stall before the final matching exception.
    last = next(reversed(list(_EXCEPTION.finditer(text))), None)
    if not last or not _WATCHDOG_SITE.match(text, last.start()):
        return False
    return bool(_STALL.search(text, max(0, last.start() - 8192), last.start()))


def _unresolved_wait(text):
    pending = set()
    for status, queue in _CARD_WAIT.findall(text):
        if status.lower() == "ended after all":
            pending.discard(queue)
        else:
            pending.add(queue)
    return bool(pending)


def _event_time(line):
    try:
        value = datetime.fromisoformat(line[:35].partition(" ")[0].replace("Z", "+00:00"))
        return value if value.tzinfo else None
    except (ValueError, OverflowError):
        return None


def device_events(text):
    """Leave event order intact while excluding explanatory HRESULTs."""
    return _DEVICE_ADVICE.sub("", text)


def shader_heap_target(vram_mib):
    """LARP nvheap.rs uses physical capacity, not the fluctuating Windows budget."""
    return 2048 if vram_mib >= 11000 else 1024


def _heap_evidence(text):
    """LARP 1.4 nvheap.rs reports the effective profile at device removal."""
    tail = text[-524288:]
    notice = next(reversed(list(_HEAP_REMOVAL.finditer(tail))), None)
    if not notice or any(float(frame[1]) > 0 for frame in _RENDERING.finditer(tail, notice.end())):
        return {}
    size = int(notice[1])
    read = _HEAP_READ.search(text)
    if not 0 < size < 1024 or (read and int(read[1]) != size):
        return {}
    adapter = _ADAPTER.search(text)
    if adapter and "vendor=0x10de " not in adapter[0].lower():
        return {}
    detail = {"shaderHeapMiB": size}
    applied = next(reversed(list(_HEAP_SET.finditer(text, 0, len(text) - len(tail) + notice.start()))), None)
    if applied:
        detail["shaderHeapPendingMiB"] = int(applied[1])
    elif "of other programs" in notice[2] or "by its full path" in notice[2]:
        detail["shaderHeapRestricted"] = True
    else:
        detail["shaderHeapTargetMiB"] = shader_heap_target(int(adapter[2]) if adapter else 0)
    return detail


def _heap_advice(failure):
    message = f"游戏与显卡的连接中断。NVIDIA 着色器堆只有 {failure['shaderHeapMiB']} MiB，可能与本次闪退有关。"
    if failure.get("shaderHeapPendingMiB"):
        return message + f"本局已改为 {failure['shaderHeapPendingMiB']} MiB，重开游戏后生效。"
    if failure.get("shaderHeapRestricted"):
        return message + "当前驱动配置无法在游戏内单独修改。请保留崩溃包，避免更改其他程序的设置。"
    return (message + f"可在 Club「画质与性能 → 显存」中调到 {failure['shaderHeapTargetMiB']} MiB，"
            "确认 Windows 提示后再启动游戏。旧版 Club 可在游戏内按 F10，打开「内存」调整并重启游戏。")


def _device_stall(text, end):
    """Find an unrecovered device error BEFORE a stall, not the later dump's exit code."""
    stalls = list(_STALL.finditer(text, 0, end))
    if not stalls:
        return {}
    last = stalls[-1]
    # A thread dump can be hundreds of KiB. Bound the search at the stall itself.
    start = max(0, last.start()-32768, stalls[-2].end() if len(stalls)>1 else 0)
    stamp = text.rfind("\n", start, last.start()) + 1
    stall_time = _event_time(text[stamp:last.start()])
    off = lost = None
    code = None
    for line in text[start:last.start()].splitlines():
        change = _FG_SWITCH.search(line)
        if change and not code:
            off = _event_time(line) if change[1].lower() == "false" else None
        frame = _RENDERING.search(line)
        if code and frame and float(frame[1]) > 0:
            lost = code = None
            off = None
        match = _DEVICE_LOST.search(line)
        if not match or line.lstrip().startswith("#") or not _DEVICE_CONTEXT.search(line):
            continue
        if not code:
            error = match[0].upper()
            code = _DEVICE_CODES.get(error, error.replace("0X", "0x"))
            lost = _event_time(line)
    if not code or any(float(frame[1]) > 0 for frame in _RENDERING.finditer(text, last.end(), end)):
        return {}
    if lost and stall_time and not 0 <= (stall_time-lost).total_seconds() <= int(last[1])+10:
        return {}
    result = {"deviceError":code}
    if lost and off and stall_time:
        delta = (lost-off).total_seconds()
        if 0 <= delta <= 15:
            result["fgOffSeconds"] = round(delta, 1)
    return result


def _terminal_device_loss(text, exit_hex):
    """The device can be lost while the menu is still presenting, without a watchdog."""
    if exit_hex is not None and exit_hex not in _DEVICE_CODES.values():
        return {}
    # A successful present after an error, a new FG transition or a gap in
    # the trace invalidates the preceding sequence. Do not time an idle menu
    # on its own, or count a thread-dump address as an HRESULT.
    enabled = False
    off = first = last = away = lost = present = None
    draws = count = 0
    reason = error = None
    fatal = False
    for line in text[-524288:].splitlines():
        if line.lstrip().startswith("#"):
            continue
        line = line[:1400]
        switch = _FG_SWITCH.search(line)
        if switch:
            off = _event_time(line) if enabled and switch[1].lower() == "false" else None
            enabled = switch[1].lower() == "true"
            first = last = away = present = None
        frame = _RENDERING.search(line)
        if frame and float(frame[1]) > 0:
            if error or reason:
                off = lost = error = reason = present = None
                fatal = False
            if not off:
                continue
            now = _event_time(line)
            draw = _DRAW_COUNT.search(line)
            if not draw or not now or now < off or not int(draw[1]):
                first = last = away = None
                continue
            if not last or int(draw[1]) != draws or not 0 < (now - last).total_seconds() <= 12:
                first, draws, count, away = now, int(draw[1]), 0, None
            last, count = now, count + 1
            continue
        if first and "larp_gpu::sessionwatch:" in line and "no second of it in the world" in line:
            away = _event_time(line)
        if _MAP_STATE.search(line) and "world map is closed" in line.lower():
            off = None
        match = _DEVICE_LOST.search(line)
        if not match or not (_DEVICE_CONTEXT.search(line) or _GPU_REMOVED.search(line)):
            continue
        code = match[0].upper()
        code = _DEVICE_CODES.get(code, code.replace("0X", "0x"))
        if not error:
            error, lost = code, _event_time(line)
        if not present and code == error and _FG_PRESENT_LOST.search(line):
            present = _event_time(line)
        if _GPU_REMOVED.search(line):
            reason = code
            fatal |= line.lower().startswith("larp: host gpu failure:")
    if not reason or not (exit_hex or fatal):
        return {}
    result = dict(deviceError=exit_hex or error, deviceReason=reason)
    if (off and first and last and away and lost and first <= away <= lost and count >= 10
            and 0 <= (first - off).total_seconds() <= 20 and 0 <= (lost - last).total_seconds() <= 15
            and (last - first).total_seconds() >= 60):
        result.update(menuStallSeconds=round((last - first).total_seconds(), 1), menuSamples=count,
                      menuDraws=draws, menuToDeviceSeconds=round((lost - off).total_seconds(), 1))
    # The fast exit never reaches a minute of sessionwatch or the watchdog.
    # Require a fresh on -> off transition, a rendered sample, a matching
    # failed Streamline Present and the terminal host device loss together.
    elif (off and last and lost and present and (not exit_hex or exit_hex == error)
          and off <= last <= lost <= present
          and 0 <= (lost - off).total_seconds() <= 15 and (lost - last).total_seconds() <= 8
          and (present - lost).total_seconds() <= 2):
        result.update(fgPresentFailed=True, fgOffSeconds=round((lost - off).total_seconds(), 1))
    return result


def _failure_detail(text, record, pressure, watchdog):
    raw = text
    text = device_events(text)
    # Earlier first-chance exceptions can have unrelated addresses.
    exception = next(reversed(list(_EXCEPTION.finditer(text))), None)
    site = None
    if exception:
        line = text[exception.end():exception.end()+300].partition("\n")[0]
        site = _CRASH_SITE.search(line)
    if not site:
        first_frame = re.search(r"(?m)^[ \t]*#0\s+(.+)$", text[exception.end():] if exception else text)
        site = _CRASH_SITE.search(first_frame[1][:300]) if first_frame else None
    if site and _PRIVATE.search(site[1]):
        site = None
    exit_hex = f"0x{record['exitCode'] & 0xffffffff:08X}" if type(record.get("exitCode")) is int else None
    code = exception[1].upper() if exception else None
    if not code and exit_hex == "0xC0000005":
        code = exit_hex.upper()
    card_wait = _unresolved_wait(text)
    device = (_device_stall(text, exception.start() if exception else len(text)) if watchdog
              else _terminal_device_loss(text, exit_hex))
    if device:
        kind = "显卡设备异常"
        if (record.get("engine") == "larp" and record.get("variant") == "nvidia"
                and device.get("deviceReason") == device.get("deviceError") == "0x887A0005"
                and not (device.get("menuStallSeconds") or device.get("fgPresentFailed"))):
            device.update(_heap_evidence(raw))
    elif code == "0XC0000005":
        kind = "访问冲突"
    elif _DEVICE_LOST.search(text) or _DEVICE_LOST.fullmatch(exit_hex or ""):
        kind = "显卡设备异常"
    elif _MEMORY_ERROR.search(text) or _MEMORY_ERROR.fullmatch(exit_hex or ""):
        kind = "显存或内存不足"
    elif watchdog:
        kind = "游戏主循环停顿"
    elif card_wait:
        kind = "显卡队列等待超时"
    elif exit_hex == "0xCFFFFFFF":
        kind = "游戏窗口无响应"
    else:
        kind = "游戏异常退出"
    detail = dict(kind=kind, exception=code, module=site[1] if site else None,
                  offset=hex(int(site[2], 16)) if site else None, exitHex=exit_hex, **device)
    if card_wait:
        detail["cardWait"] = True
    if _NO_MFG.search(text):
        detail["streamlineNoFrames"] = True
    refusals = [int(value) for value in _POOL_REFUSALS.findall(text[-262144:])]
    if refusals:
        detail["streamRefusals"] = refusals[-1]
    if pressure:
        detail["videoMemory"] = pressure
    return {key: value for key, value in detail.items() if value is not None}


def _frame_log(paths, record):
    if record.get("renderer") != "xess-cuda" or record.get("multiplayer"):
        return ""
    from .xess_cuda import root
    rows = []
    for line in _tail(root(paths) / "dlssg_sm86/logs/dlssg_sm86.log").splitlines():
        match = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.\d+\s+pid (\d+)\s+.*?(\{.*\})$", line)
        if not match or int(match[2]) != record.get("pid"):
            continue
        try:
            if not _in_session(record, datetime.fromisoformat(match[1]).timestamp()):
                continue
            event = json.loads(match[3])
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") in ("xefg_reset", "fg_gate_crash", "fg_gate_error"):
            safe = {k: event[k] for k in ("event", "code", "name", "reasons", "multi_frame_count")
                    if k in event and re.fullmatch(r'[\w., "\[\]-]{1,180}', str(json.dumps(event[k])))}
            rows.append(match[1] + " " + json.dumps(safe))
    return "\n".join(rows[-80:])


def _reports(paths):
    folder = store.safe_location(paths.local / "reports/crashes")
    return sorted((file for file in folder.glob("GTA6Club-crash-*.zip")
                   if _PATTERN.fullmatch(file.name) and store.ordinary(file)),
                  key=lambda f: f.stat().st_mtime_ns, reverse=True)


def latest(paths):
    try:
        reports = _reports(paths)
    except (OSError, ValueError):
        return None
    return reports[0] if reports else None


def capture(paths, record):
    """Best effort. A full disk or a missing component must not lose the exit code."""
    if record.get("kind") != "game" or record.get("status") not in ("failed", "ended", "completed"):
        return False
    try:
        return _capture(paths, record)
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return False


def _capture(paths, record):
    log = Path(record["log"]).name
    if not re.fullmatch(r"(?:darner-|vodka-|kelvaroq-)?game-[\w-]{1,70}\.log", log):
        return False
    logs = paths.local / "logs"
    text = _tail(logs / log, header=128 * 1024)
    if record.get("multiplayer"):
        text += "\n" + _tail(logs / ("lan-client-" + log))
    status = record.get("status")
    if status == "completed" and not _watchdog_exit(text):
        return False
    if status == "ended" and not record.get("ended") and store.ordinary(logs / log):
        record["ended"] = datetime.fromtimestamp((logs / log).stat().st_mtime, timezone.utc).isoformat()
    if status == "ended" and not (_DEVICE_LOST.search(device_events(text)) or
                                  any(pattern.search(text) for pattern in (_FAILURE, _WATCHDOG, _MEMORY_ERROR))):
        if not _STALL.search(text[-2500:]) and not _unresolved_wait(text) and not _engine_log(paths, record):
            return False
    record["status"] = "failed"
    extra = {}
    for name, reader in (("kernel.log", _engine_log), ("frame-generation.log", _frame_log)):
        try:
            result = reader(paths, record)
            if result:
                extra[name] = result
        except (OSError, ValueError, KeyError, TypeError):
            continue
    summary = _analyze(record, text, extra.get("kernel.log", ""))
    try:
        from .play_review import marked_windows
        marks = marked_windows(logs / log,[])
        if marks:
            summary["playerMarks"] = [m["time"] for m in marks]
    except (ValueError, OSError):
        pass
    summary.update(club=__version__, lan=bool(record.get("multiplayer")))
    if record.get("configurationChanges"):
        summary["configurationChanges"] = record["configurationChanges"]
    summary["loadedMods"] = list(dict.fromkeys(name for name in _MOD.findall(text) if not _PRIVATE.search(name)))
    if type(summary.get("exitCode")) is int:
        summary["exitHex"] = f"0x{summary['exitCode'] & 0xffffffff:08X}"
    folder = store.safe_location(paths.local / "reports/crashes")
    target = store.safe_location(folder / ("GTA6Club-crash-" + Path(log).stem + ".zip"))
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("summary.json", json.dumps(summary, ensure_ascii=False, indent=2).encode("utf8"))
        archive.writestr("game.log", _clean(text).encode("utf8"))
        for name, content in extra.items():
            archive.writestr(name, content.encode("utf8"))
    atomic_bytes(target, buffer.getvalue())
    record.update(crashReport=target.name, watchdog=summary["watchdog"], crashMessage=summary["diagnosis"],
                  crashGpu=summary.get("gpu"), crashVramMiB=summary.get("vramMiB"),
                  stallSeconds=summary["stallSeconds"], crashDetail=summary["failure"],
                  videoMemory=summary["failure"].get("videoMemory"))
    if not record.get("coreVersion") and summary.get("coreVersion"):
        record["coreVersion"] = summary["coreVersion"]
    try:
        for old in _reports(paths)[10:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
    return True


def _analyze(record, text, kernel):
    """Use the same evidence and wording for a live exit and a shared report."""
    evidence = text + "\n" + kernel
    stalled = _STALL.findall(evidence)
    watchdog = _watchdog_exit(evidence)
    from .performance import budget_samples, dlss_adjustment, memory_pressure
    recent = budget_samples(text)[-6:]
    pressure = memory_pressure(recent)
    if pressure:
        pressure["samples"] = len(recent)
    over = pressure.get("overBudgetCount", 0)
    skipped_loop = bool(re.search(r"Bink movie .*?looping=true skip=true|Bink movies are skipped mode=All\b", text, re.I))
    failure = _failure_detail(evidence, record, pressure, watchdog)
    adjustment = dlss_adjustment(text)
    if adjustment:
        failure["dlssStartup"] = adjustment
    if failure.get("shaderHeapMiB"):
        message = _heap_advice(failure)
    elif failure.get("deviceError"):
        if failure.get("menuStallSeconds"):
            message = (f"地图或菜单画面疑似停滞约 {failure['menuStallSeconds']:.0f} 秒，"
                       "期间仍有帧输出，随后显卡停止响应。")
        elif failure.get("fgPresentFailed"):
            message = "本局使用过帧生成。切换画面时显卡停止响应，帧生成组件也报告画面提交失败。"
        elif watchdog:
            message = "显卡停止响应，游戏随后因长时间停帧退出。"
        else:
            message = "显卡停止响应，游戏随后退出。"
        if "fgOffSeconds" in failure:
            message += f"出错前 {failure['fgOffSeconds']:g} 秒，游戏关闭了帧生成。"
        if record.get("engine") == "larp" and record.get("variant") == "nvidia":
            if record.get("mapRecovery") is True:
                message += "本局已按地图兼容参数启动，请保留本次崩溃包用于进一步排查。"
            elif failure.get("menuStallSeconds") or failure.get("fgPresentFailed"):
                message += "可在「画质与性能」的「游戏」页调整地图兼容。"
            else:
                message += "可尝试应用「显卡兼容」设置后重开游戏。"
    elif watchdog:
        message = "游戏长时间无响应，被内核自动结束。"
        if stalled:
            message += f"日志记录到连续 {int(stalled[-1])} 秒没有新画面。"
        message += "请保留编译缓存，再启动一次。"
    elif failure.get("kind") == "访问冲突":
        message = "游戏因访问冲突退出。"
    elif failure.get("kind") == "显卡设备异常":
        message = "游戏与显卡设备的通信异常，随后退出。"
    elif failure.get("kind") == "显存或内存不足":
        message = "可用内存或显存不足，请关闭闲置程序并降低纹理细节。"
    elif failure["kind"] == "显卡队列等待超时":
        message = "内核等待显卡超过 10 秒，直到退出也未记录到恢复。"
    elif failure["kind"] == "游戏窗口无响应":
        message = "退出码提示游戏窗口可能已停止响应。"
    else:
        message = "游戏异常退出。现有记录不足以判断原因，请导出反馈。"
    if record.get("engine") == "kelvaroq":
        message = {1: "Kelvaroq 启动失败，请查看运行日志。",
                   2: "当前硬件或系统环境未通过 Kelvaroq 的启动检查。",
                   3: "Kelvaroq 报告游戏崩溃。", 4: "Kelvaroq 与显卡的连接中断。",
                   5: "Kelvaroq 检测到游戏停止响应。", 6: "内存或显存不足，请降低纹理细节和分辨率。"}.get(record.get("exitCode"), message)
    if failure.get("streamRefusals"):
        message += f"最近一次统计有 {failure['streamRefusals']} 次资源加载申请超出流送预算。"
    if failure.get("streamlineNoFrames"):
        message += "本局还出现过 Streamline 开启后未显示生成帧的警告。"
    if failure["kind"] in ("显卡队列等待超时", "游戏窗口无响应") and record.get("engine") == "larp":
        message += "建议将原始帧率上限设为 60，并关闭帧生成。"
    if over >= 2:
        message += "退出前多次超出显存预算，建议降低纹理细节。"
    if skipped_loop:
        message += "本局跳过了视频，遇到绿屏或剧情卡住时请关闭「跳过视频」。"
    if len(recent)>=3 and all(u >= b*.94 for u,b in recent[-3:] if b>0) and all(b>0 for _,b in recent[-3:]) and over<2:
        message += "最后三次显存采样均已达到预算的 94%，可尝试降低纹理细节。"
    summary = {key: record[key] for key in (
        "engine", "variant", "coreVersion", "started", "ended", "exitCode", "pid", "safe", "compatibility",
        "renderer", "xessProfile", "xessVersion", "xessReduced", "neuralRendering", "graphics", "gpuRecovery",
        "mapMode", "mapRecovery", "mapStreamMiB") if key in record}
    summary.update(watchdog=watchdog, stallSeconds=int(stalled[-1]) if stalled else None,
                   diagnosis=message, skippedLoopVideo=skipped_loop)
    if not summary.get("coreVersion"):
        build = _BUILD.search(text)
        if build:
            summary["coreVersion"] = build[1]
    if pressure:
        summary["videoMemory"] = dict(pressure, overBudget=over)
    summary["failure"] = failure
    if record.get("configurationChanges"):
        summary["configurationChanges"] = record["configurationChanges"]
    gpu = _GPU.search(text)
    adapter = _ADAPTER.search(text)
    if adapter and not _PRIVATE.search(adapter[1]):
        summary.update(gpu=adapter[1], vramMiB=int(adapter[2]))
    if gpu and not _PRIVATE.search(gpu[1]):
        summary.update(gpu=gpu[1], driver=gpu[2])
    return summary


@lru_cache(maxsize=4)
def _local_device_summary(file, modified_ns, size, exit_code):
    """Cache the bounded read between dashboard refreshes. Only trust log evidence."""
    if file.suffix == ".zip":
        try:
            entries = _report_entries(file)
        except (ValueError, OSError, RuntimeError, BadZipFile, EOFError, OverflowError, zlib.error):
            return None
        text, kernel = entries["game.log"], entries.get("kernel.log", "")
    else:
        text, kernel = _tail(file, header=128 * 1024), ""
    result = _analyze(dict(engine="larp", variant="nvidia", exitCode=exit_code), text, kernel)
    if result["failure"].get("deviceError"):
        return result


def _prior_device_loss(paths, report, exit_code=None):
    # 0.6.6 recorded the watchdog's deliberate AV. Match the local report by
    # basename only. An imported ZIP never changes the player's next launch.
    if not isinstance(report, str) or not re.fullmatch(r"GTA6Club-crash-game-[\w-]{1,70}\.zip", report):
        return None
    name = report[len("GTA6Club-crash-"):-4] + ".log"
    for file in (paths.local / "reports/crashes" / report, paths.local / "logs" / name):
        try:
            if store.ordinary(store.safe_location(file)):
                info = file.stat()
                result = _local_device_summary(file, info.st_mtime_ns, info.st_size, exit_code)
                if result:
                    return result
        except (OSError, ValueError):
            continue


def _legacy_device_exit(detail, exit_code=None):
    if type(exit_code) is int:
        return exit_code if f"0x{exit_code & 0xffffffff:08X}" in _DEVICE_CODES.values() else None
    code = detail.get("exitHex")
    return int(code, 16) if code in _DEVICE_CODES.values() else None


def last_card_memory(paths, session, version):
    """Use the same session's captured samples if the live log has already rotated."""
    if (not version or session.get("coreVersion") != version or session.get("kind") != "game"
            or session.get("engine") != "larp" or session.get("variant") != "nvidia"
            or session.get("multiplayer")):
        return {}
    detail = session.get("crashDetail")
    memory = detail.get("videoMemory") if isinstance(detail, dict) else None
    if session.get("status") == "failed" and isinstance(memory, dict) and session.get("crashVramMiB"):
        return dict(memory, vramMiB=session["crashVramMiB"])
    name = Path(str(session.get("log") or "")).name
    if not re.fullmatch(r"game-[\w-]{1,70}\.log", name):
        return {}
    from .performance import budget_samples, memory_pressure
    text = _tail(paths.local / "logs" / name, header=128 * 1024)
    adapter = _ADAPTER.search(text)
    recent = budget_samples(text)[-6:]
    if adapter and recent:
        return dict(memory_pressure(recent), vramMiB=int(adapter[2]), samples=len(recent))
    return {}


def _needs_device_review(watchdog, device_exit, detail):
    if watchdog:
        return not detail.get("deviceError")
    # 0.7.2 already stored a valid deviceError for short exits, but did
    # not correlate the failed Present with the FG switch. Replay that log.
    return bool(device_exit and not _specific_loss(detail))


def _specific_loss(detail):
    return detail.get("menuStallSeconds") or detail.get("fgPresentFailed") or detail.get("shaderHeapMiB")


def previous_session(paths, session):
    detail = session["crashDetail"] if isinstance(session.get("crashDetail"), dict) else {}
    device_exit = _legacy_device_exit(detail, session.get("exitCode"))
    if (session.get("status") != "failed" or session.get("kind") != "game"
            or session.get("engine") != "larp" or session.get("variant") != "nvidia"
            or not _needs_device_review(session.get("watchdog"), device_exit, detail)):
        return session
    report = session.get("crashReport")
    if session.get("log") and report != "GTA6Club-crash-" + Path(str(session["log"])).stem + ".zip":
        return session
    summary = _prior_device_loss(paths, report, device_exit)
    if not summary or (detail.get("deviceError") and not _specific_loss(summary["failure"])):
        return session
    return dict(session, crashDetail={**detail, **summary["failure"]}, crashMessage=summary["diagnosis"],
                crashVramMiB=summary.get("vramMiB") or session.get("crashVramMiB"))


def previous_hang(paths, issue):
    """Re-evaluate older device and card-wait failures from matching local records only."""
    failure = issue["failure"] if isinstance(issue.get("failure"), dict) else {}
    report = issue.get("report")
    device_exit = _legacy_device_exit(failure)
    if (issue.get("engine") == "larp" and issue.get("variant") == "nvidia"
            and _needs_device_review(issue.get("watchdog"), device_exit, failure)):
        summary = _prior_device_loss(paths, report, device_exit)
        if summary and (not failure.get("deviceError") or _specific_loss(summary["failure"])):
            return dict(issue, reason=summary["diagnosis"], failure={**failure, **summary["failure"]},
                        vramMiB=summary.get("vramMiB") or issue.get("vramMiB"))
    if (issue.get("engine") != "larp" or failure.get("exitHex") != "0xCFFFFFFF"
            or failure.get("kind") != "游戏异常退出" or not isinstance(report, str)
            or not re.fullmatch(r"GTA6Club-crash-game-[\w-]{1,70}\.zip", report)):
        return issue
    name = report[len("GTA6Club-crash-"):-4] + ".log"
    log = _tail(paths.local / "logs" / name, header=128 * 1024)
    summary = _analyze({"engine":"larp", "exitCode":0xCFFFFFFF}, log, "")
    return dict(issue, reason=summary["diagnosis"], failure={**failure, **summary["failure"]})


def _report_entries(path):
    """Read only Club's known entries in memory. No extraction or metadata paths."""
    with path.open("rb") as stream:
        if stream.seek(0, 2) > 8 << 20:
            raise ValueError
        with ZipFile(stream) as archive:
            entries = {}
            for item in archive.infolist():
                name = item.filename
                limit = _REPORT_LIMITS.get(name)
                if (not limit or name in entries or name != item.orig_filename or item.file_size > limit
                        or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or item.flag_bits & 1):
                    raise ValueError
                with archive.open(item) as data:
                    chunk = data.read(limit + 1)
                if len(chunk) != item.file_size or len(chunk) > limit:
                    raise ValueError
                entries[name] = _ANSI.sub("", chunk.decode("utf-8-sig"))
            if not {"summary.json", "game.log"}.issubset(entries):
                raise ValueError
            return entries


def inspect_archive(source):
    """Analyze an external report without creating a session or touching the player profile."""
    try:
        path = Path(source)
        if not path.is_absolute() or path.suffix.lower() != ".zip" or not store.ordinary(store.safe_location(path)):
            raise ValueError
        entries = _report_entries(path)
        meta = json.loads(entries["summary.json"])
        if (not isinstance(meta, dict) or meta.get("engine") not in ("larp", "vodka", "darner", "kelvaroq")
                or not isinstance(meta.get("club"), str) or not _VERSION.fullmatch(meta["club"])):
            raise ValueError
    except (ValueError, TypeError, RuntimeError, BadZipFile, EOFError, OverflowError, zlib.error):
        raise ValueError("无法识别这份崩溃包。请选择 Club 在「运行日志」中生成的原始 ZIP。") from None
    except OSError:
        raise ValueError("无法读取崩溃包。请检查文件是否仍在本机并可正常打开。") from None
    # Older versions use different diagnoses. Never display the archive's own
    # explanation, paths, settings, or extension list as part of our report.
    record = {"engine": meta["engine"]}
    if meta.get("variant") in ("nvidia", "amd"):
        record["variant"] = meta["variant"]
    if isinstance(meta.get("coreVersion"), str) and _VERSION.fullmatch(meta["coreVersion"]):
        record["coreVersion"] = meta["coreVersion"]
    if type(meta.get("exitCode")) is int and -0x80000000 <= meta["exitCode"] <= 0xffffffff:
        record["exitCode"] = meta["exitCode"]
    if (record["engine"] == "larp" and record.get("variant") == "nvidia"
            and meta.get("mapMode") in ("auto", "on", "off") and type(meta.get("mapRecovery")) is bool):
        record.update(mapMode=meta["mapMode"], mapRecovery=meta["mapRecovery"])
    summary = _analyze(record, entries["game.log"], entries.get("kernel.log", ""))
    result = {key: summary[key] for key in ("engine", "variant", "failure", "watchdog", "stallSeconds",
                                            "videoMemory", "vramMiB", "mapMode", "mapRecovery") if key in summary}
    result.update(club=meta["club"].lstrip("v"), version=summary.get("coreVersion"), reason=summary["diagnosis"])
    gpu = summary.get("gpu") or meta.get("gpu")
    if isinstance(gpu, str) and re.fullmatch(r"[\w .()-]{1,100}", gpu) and not _PRIVATE.search(gpu):
        result["gpu"] = gpu
    if "vramMiB" not in result and type(meta.get("vramMiB")) is int and 0 < meta["vramMiB"] < 1000000:
        result["vramMiB"] = meta["vramMiB"]
    return result
