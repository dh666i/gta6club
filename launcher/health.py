"""Local package, hardware and crash checks. All reference sizes are for game build 1.0.2.1."""
import csv
import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from . import gpu
from .library import Library
from .paths import read_json

ARCHIVES = {
    "anim.rpf": 4407626384, "appdata0.rpf": 8880, "audio.rpf": 28543454672,
    "common.rpf": 6642192, "data.rpf": 481544304, "levels.rpf": 76155065056,
    "movies.rpf": 8832481776, "navmeshes.rpf": 6707512496, "packs.rpf": 4798213264,
    "script.rpf": 4358960, "shaders.rpf": 411695600, "textures.rpf": 192585024,
    "pack/core_bvh4/core_bvh4.rpf": 8297921520, "pack/core_licenses/core_licenses_data.rpf": 13536,
    "pack/core_restofworld/core_restofworld.rpf": 1295760752,
    "pack/core_restofworld001/core_restofworld001.rpf": 791984,
    "pack/shared_minigame000/shared_minigame000.rpf": 810581008,
    "pack/shared_minigame000_bvh4/shared_minigame000_bvh4.rpf": 61987040,
    "pack/story000/story000.rpf": 20022508672, "pack/story000/story000_script.rpf": 78023728,
    "pack/story000_bvh4/story000_bvh4.rpf": 5632,
    "pack/story000_restofworld/story000_restofworld.rpf": 198354992,
}
TITLE = "game_scarlett_master.exe"
TITLE_SIZE = 120181760
TITLE_SHA256 = "e95020b2fa4a721db3df59fdecf75621730ac559d8835252f6c3b658d5a08993"
TTDB = "data/ttdb/graphics/ttdb_graphics.ttpf"
TTDB_SIZE = 34411776
GIB = 1024**3


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _disk(folder):
    if not folder:
        return None
    folder = Path(folder)
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    try:
        usage = shutil.disk_usage(folder)
        return {"root": folder.anchor or str(folder), "free": usage.free, "total": usage.total}
    except OSError:
        return None


def _sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _check_file(root, name, expected=None, kind=None):
    row = {"name":name,"expected":expected,"bytes":None,"ok":False,"result":"缺少文件"}
    try:
        with (root/name).open("rb") as f:
            row["bytes"] = os.fstat(f.fileno()).st_size
            if not row["bytes"]:
                row["result"] = "空文件"
            elif expected is not None and row["bytes"] != expected:
                row["result"] = "大小不符"
            elif kind == "rpf" and f.read(4) != b"9FPR":
                row["result"] = "RPF9 文件头不符"
            elif kind == "title":
                head = f.read(64)
                if len(head) < 64 or head[:2] != b"MZ":
                    row["result"] = "EXE 文件头不符"
                else:
                    f.seek(struct.unpack_from("<I", head, 60)[0])
                    if f.read(6) != b"PE\x00\x00\x64\x86":
                        row["result"] = "与 Windows x64 可执行文件不符"
                    elif expected is not None and _sha(root/name) != TITLE_SHA256:
                        row["result"] = "主程序 SHA-256 不符"
                    else:
                        row.update(ok=True,result="SHA-256 一致" if expected is not None else "可执行文件头正常")
            else:
                row.update(ok=True,result="文件头与大小正常" if kind=="rpf" and expected is not None else
                           "RPF9 文件头正常" if kind=="rpf" else "大小一致" if expected is not None else "可读取")
    except FileNotFoundError:
        file = root/name
        try:
            duplicated = re.compile(re.escape(file.stem) + r"\s*\(\d+\)" + re.escape(file.suffix), re.I)
            found = sorted(p.name for p in file.parent.iterdir()
                           if duplicated.fullmatch(p.name) and p.is_file())
            if found:
                row["result"] = "发现疑似重名文件：" + found[0]
                row["duplicates"] = found
        except OSError:
            pass
    except (OSError, OverflowError, ValueError):
        row["result"] = "无法读取"
    return row


def identity(root):
    if not root:
        return {}
    cfg = root / "MicrosoftGame.Config"
    try:
        if cfg.stat().st_size>2*1024*1024: return {}
        parsed = ET.fromstring(cfg.read_bytes())
        ident = parsed.find("Identity")
        if ident is None: return {}
        title_id=(parsed.findtext("TitleId") or "").strip().lower().removeprefix("0x")
        return {"version":ident.get("Version",""),"titleId":title_id,
                "name":ident.get("Name",""),"exe":any(e.get("Name","").lower()==TITLE for e in parsed.findall(".//Executable"))}
    except (OSError, ValueError, ET.ParseError):
        return {}


def integrity(root):
    facts = identity(root)
    target = facts.get("version") == "1.0.2.1" and facts.get("titleId") == "7952987a"
    rows=[]
    if root:
        expected_game = facts.get("titleId")=="7952987a" and facts.get("exe")
        rows=[{"name":"MicrosoftGame.Config","ok":bool(expected_game),"result":("游戏清单正常" if expected_game else "未识别到 GTA VI 的游戏清单")}]
        rows.append(_check_file(root,TITLE,TITLE_SIZE if target else None,"title"))
        rows.extend(_check_file(root,k,n if target else None,"rpf") for k,n in ARCHIVES.items())
        rows.append(_check_file(root,TTDB,TTDB_SIZE if target else None))
    warnings=[]
    if not root: warnings.append("请先选择你安装游戏的文件夹。")
    if root and facts and not target: warnings.append("此游戏版本支持文件结构检查。完整的大小和内容比对适用于 1.0.2.1。")
    disk=_disk(root)
    if disk and disk["free"] < 10*GIB: warnings.append("游戏所在磁盘剩余空间不足 10 GB。")
    if root and any(t in str(root).lower() for t in ("onedrive","dropbox","icloud")):
        warnings.append("游戏位于同步目录。在线占位文件可能尚未下载到本机。")
    return {"path":str(root or ""),"version":facts.get("version"),"referenceMatch":target,"checkedAt":_now(),
            "passed":sum(1 for r in rows if r["ok"]),"total":len(rows),"rows":rows,"warnings":warnings,"disk":disk}


def scan_games(paths):
    roots=[]
    if paths.game_dir:
        roots.append(paths.game_dir)
        # Avoid traversing the entire drive just because the title is at its root.
        parent = paths.game_dir.parent
        if parent != Path(parent.anchor): roots.append(parent)
    if os.name=="nt":
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            drive=Path(letter+":/")
            if ctypes.windll.kernel32.GetDriveTypeW(str(drive))==3:
                if paths.game_dir and paths.game_dir.drive and paths.game_dir.name:
                    # Drive swaps are common. Check the exact relative path before walking common roots.
                    roots.append(drive / paths.game_dir.relative_to(paths.game_dir.anchor))
                    roots.append(drive / paths.game_dir.name)
                roots.extend(drive/t for t in ("Games","XboxGames","SteamLibrary/steamapps/common","Program Files (x86)/Steam/steamapps/common"))
    seen=set(); matches=[];todo=deque((p,0) for p in roots)
    while todo and len(seen)<3000:
        folder,level=todo.popleft()
        key=os.path.normcase(str(folder.absolute()))
        if key in seen: continue
        seen.add(key)
        try:
            if not folder.is_dir() or folder.is_symlink() or getattr(folder.lstat(),"st_file_attributes",0)&0x400:continue
            if (folder/TITLE).is_file() and identity(folder).get("titleId")=="7952987a":
                matches.append(str(folder));continue
            if level<3:todo.extend((sub,level+1) for sub in folder.iterdir() if sub.is_dir())
        except OSError:
            continue
    return {"directories":matches,"scanned":len(seen)}


def _command(command, timeout=8):
    try:
        p=subprocess.run(command,capture_output=True,timeout=timeout,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if p.returncode==0:return p.stdout.decode("utf-8-sig",errors="replace").strip()
    except (OSError,subprocess.TimeoutExpired):
        pass
    return ""


def _reg(path,name):
    if os.name!="nt":return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,path,0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key,name)[0]
    except OSError:
        return None


def _memory():
    class Memory(ctypes.Structure):
        _fields_=[("length",ctypes.c_uint32),("load",ctypes.c_uint32)]+[(n,ctypes.c_uint64) for n in ("total","avail","commit","availCommit","virtual","availVirtual","reserved")]
    m=Memory();m.length=ctypes.sizeof(m)
    if os.name=="nt" and ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return {"total":m.total,"available":m.avail,"commitLimit":m.commit}
    return {}


def _power():
    class Power(ctypes.Structure):
        _fields_=[("ac",ctypes.c_ubyte),("battery",ctypes.c_ubyte),("percent",ctypes.c_ubyte),("flags",ctypes.c_ubyte),("seconds",ctypes.c_uint32),("full",ctypes.c_uint32)]
    x=Power()
    if os.name=="nt" and ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(x)):
        return {0:"电池供电",1:"已接入电源"}.get(x.ac,"系统未报告")
    return None


def open_system_panel(name):
    windir=Path(os.environ.get("SystemRoot","C:/Windows"))/"System32"
    if name=="graphics":
        os.startfile("ms-settings:display-advancedgraphics")
    elif name=="memory":
        subprocess.Popen([str(windir/"SystemPropertiesPerformance.exe")],cwd=windir)
    elif name=="nvidia":
        classic=Path(os.environ.get("ProgramFiles","C:/Program Files"))/"NVIDIA Corporation/Control Panel Client/nvcplui.exe"
        if classic.is_file():
            subprocess.Popen([str(classic)],cwd=classic.parent)
        else:
            # The Control Panel installed with a DCH driver is a Microsoft Store app.
            subprocess.Popen([str(windir.parent/"explorer.exe"),
                              r"shell:AppsFolder\NVIDIACorp.NVIDIAControlPanel_56jybvy8sckqj!NVIDIACorp.NVIDIAControlPanel"],cwd=windir)
    else:
        raise ValueError("未知系统设置入口。")
    return True


def system_facts(paths):
    windir=Path(os.environ.get("SystemRoot","C:/Windows"))/"System32"
    cfg=_reg(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber")
    vers=_reg(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion","DisplayVersion")
    vcpp=_reg(r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64","Version")
    hags=_reg(r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers","HwSchMode")
    info={"os":("Windows "+("11" if int(cfg or 0)>=22000 else "10")+" "+str(vers or "")+" · "+cfg) if cfg else None,
          "cpu":_reg(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0","ProcessorNameString"),"threads":os.cpu_count(),
          "cores":None,"memory":_memory(),"gpus":[],"display":None,"vcpp":vcpp,"hags":{1:"已关闭",2:"已开启"}.get(hags,"跟随系统"),
          "power":_power(),"gameDisk":_disk(paths.game_dir),"cacheDisk":_disk(paths.cache_dir),"media":None}
    if os.name!="nt":return info
    drive = paths.game_dir.drive.rstrip(":").upper() if paths.game_dir else ""
    # Only inspect the volume containing the game. A first-run setup has none.
    media_query = ""
    if re.fullmatch("[A-Z]", drive):
        media_query = (f"$partition=Get-Partition -DriveLetter {drive} -ErrorAction SilentlyContinue;"
                       "if($partition){$m=[string](Get-PhysicalDisk -ErrorAction SilentlyContinue|"
                       "Where-Object {$_.DeviceId -eq $partition.DiskNumber}|Select-Object -First 1).MediaType};")
    query=("$ErrorActionPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
           "$c=Get-CimInstance Win32_Processor;$d=Get-CimInstance Win32_VideoController;"
           "$m=$null;" + media_query +
           "[pscustomobject]@{cores=($c|Measure-Object -Sum NumberOfCores).Sum;gpus=@($d|Select-Object Name,DriverVersion,AdapterRAM,CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate);media=$m}|ConvertTo-Json -Depth 4 -Compress")
    ps=windir/"WindowsPowerShell/v1.0/powershell.exe"
    try:det=json.loads(_command([str(ps),"-NoProfile","-NonInteractive","-Command",query],12) or "{}")
    except ValueError:det={}
    info["cores"]=int(det.get("cores") or 0) or None
    info["media"]=det.get("media") or None
    nvidia={}
    output=_command([str(windir/"nvidia-smi.exe"),"--query-gpu=name,driver_version,memory.total","--format=csv,noheader,nounits"],4)
    for row in csv.reader(output.splitlines()):
        if len(row)==3 and row[2].strip().isdigit():
            nvidia[row[0].strip().casefold()]={"name":row[0].strip(),"driver":row[1].strip(),"vram":int(row[2].strip())*1024**2}
    for g in det.get("gpus") or []:
        name=g.get("Name") or ""
        match=nvidia.pop(name.casefold(),None)
        # AdapterRAM is a 32-bit WMI field and truncates on larger cards.
        mem=g.get("AdapterRAM")
        info["gpus"].append(match or {"name":name,"driver":g.get("DriverVersion"),"vram":mem if mem and 0<mem<0xff000000 else None})
        if g.get("CurrentHorizontalResolution") and g.get("CurrentVerticalResolution"):
            info["display"]={"width":g["CurrentHorizontalResolution"],"height":g["CurrentVerticalResolution"],"hz":g.get("CurrentRefreshRate")}
    info["gpus"].extend(nvidia.values())
    card = gpu.preferred_card()
    if card:
        # WMI truncates VRAM on many AMD cards. Preserve the driver when DXGI has the size.
        match = next((g for g in info["gpus"] if g["name"].strip().casefold() == card["name"].casefold()), None)
        if match is None:
            info["gpus"].insert(0, dict(card, preferred=True))
        else:
            match.update(preferred=True, vram=card["vram"])
    info["display"] = gpu.primary_display() or info["display"]
    return info


def preset(name, hardware):
    if name == "vram8":
        return dict(console="series-s", resolution="1920x1080", frame_rate="60",
                    upscaler="dlss", upscaler_mode="balanced", frame_generation="off",
                    texture_detail="1 level down", card_budget_mb="", stream_budget_mb="", skip_bink=False)
    if name not in {"balanced","performance","quality"}:raise ValueError("未知的画质方案。")
    cards=[g for g in hardware.get("gpus",[]) if g.get("vram") and "virtual" not in g["name"].casefold()]
    gpu=max(cards,key=lambda g:g["vram"]) if cards else None
    if not gpu:raise ValueError("无法确定独立显卡的显存，请使用手动画质设置。")
    # Driver-reserved memory can make a nominal 16 GiB device report about 15.93 GiB.
    gb=round(gpu["vram"]/GIB)
    nvidia="nvidia" in gpu["name"].lower()
    scale={"performance":"performance","balanced":"balanced","quality":"quality"}[name]
    base={"console":"series-x" if gb>=12 and name!="performance" else "series-s",
          "resolution":"2560x1440" if gb>=12 and name!="performance" else "1920x1080",
          "frame_rate":"60","texture_detail":"full" if gb>=12 else "1 level down",
          "upscaler":"dlss" if nvidia else "fsr","upscaler_mode":scale,
          "frame_generator":"dlss" if nvidia else "fsr","frame_generation":"off","reflex":"on" if nvidia else "off"}
    model=gpu["name"].upper()
    if name=="quality" and gb>=16 and (hardware.get("display") or {}).get("width",0)>=3840:base["resolution"]="3840x2160"
    if nvidia and re.search(r"RTX\s*(?:40|50)\d{2}",model):
        base["frame_generation"]="2x" if name!="performance" or "RTX 50" not in model else "3x"
    return base


class Health:
    def __init__(self, paths):
        self.paths=paths
        self._hardware=None
        self._hardware_time=0
        self._hardware_revision=0
        self._hardware_lock=threading.Lock()
        self._hardware_paths=None
        self._last_check = None

    def hardware(self, refresh=False, *, graphics_only=False):
        if graphics_only:
            card = gpu.preferred_card()
            if card:
                return {"gpus": [card], "display": gpu.primary_display()}
        revision = self._hardware_revision
        with self._hardware_lock:
            folders = self.paths.game_dir, self.paths.cache_dir
            if (not self._hardware or self._hardware_paths != folders or
                    time.monotonic() - self._hardware_time > 60 or
                    (refresh and revision == self._hardware_revision)):
                self._hardware = system_facts(self.paths)
                self._hardware_paths = folders
                self._hardware_time = time.monotonic()
                self._hardware_revision += 1
            return self._hardware

    def dashboard_check(self):
        # Reuse a recent check during navigation. A manual verification always re-reads files.
        last = self._last_check
        if last and last[0] == self.paths.game_dir and time.monotonic() - last[1] < 60:
            return last[2]
        return self.game()

    def game(self):
        folder=self.paths.game_dir
        result=integrity(folder)
        result["graphicsDll"]=None
        if folder:
            dll=folder/"d3d12.dll"
            parked=folder/"d3d12.dll.gta6club-disabled"
            if dll.is_file() or parked.is_file():
                result["graphicsDll"]={"path":str(dll),"active":dll.is_file(),"parked":parked.is_file()}
        self._last_check = (folder, time.monotonic(), result)
        return result

    def graphics_dll(self, restore):
        folder=self.paths.game_dir
        if not folder or identity(folder).get("titleId")!="7952987a":
            raise ValueError("请先选择可识别的 GTA VI 游戏目录。")
        dll=folder/"d3d12.dll"
        parked=folder/"d3d12.dll.gta6club-disabled"
        source,dest=(parked,dll) if restore else (dll,parked)
        with Library(self.paths).launch_guard():
            if dest.exists() or dest.is_symlink() or source.is_symlink() or not source.is_file():
                raise ValueError("文件位置已经改变或目标已存在，请重新校验。")
            st=source.lstat()
            if not stat.S_ISREG(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
                raise ValueError("此图形组件不是普通文件。")
            # Keep the bytes in their original directory; Windows rename refuses an occupied name.
            source.rename(dest)
        return self.game()

    def diagnose(self):
        from .crash_reports import device_events, previous_session
        log=Library(self.paths).diagnostics()
        tail=device_events("\n".join(log.get("tail",[])))
        sigs=[
            (r"DXGI_ERROR_DEVICE_(?:REMOVED|HUNG|RESET)|0x887a000[567]","显卡停止响应","先降低一级分辨率再试。如果仍会闪退，请检查显卡驱动。"),
            (r"out of (?:video )?memory|E_OUTOFMEMORY|0x8007000e","内存或显存不足","关闭暂时不用的程序，调低游戏里的纹理细节后再试。"),
            (r"panicked at|fatal error|unhandled exception","游戏异常退出","如果刚更改过画面或扩展，请恢复上一次能正常运行的设置。"),
            (r"access is denied|permission denied|os error 5\b","无法访问文件","请检查存档或缓存文件夹能否写入，并关闭正在使用这些文件的其他程序。"),
        ]
        findings = [{"title": name, "detail": detail} for pattern, name, detail in sigs if re.search(pattern, tail, re.I)]
        session = read_json(self.paths.local / "runtime-session.json", {})
        same_run = log["logPath"] and session.get("log") == log["logPath"]
        if same_run:
            session = previous_session(self.paths, session)
        failure = session["crashDetail"] if isinstance(session.get("crashDetail"), dict) else {}
        if same_run and session.get("watchdog") and not failure.get("deviceError"):
            findings = [row for row in findings if row["title"] != "游戏异常退出"]
            detail = session.get("crashMessage") or "游戏长时间无响应，已自动退出。可在「运行日志」中查看崩溃记录。"
            findings.insert(0, {"title": "游戏长时间无响应", "detail": detail})
        elif same_run and session.get("crashMessage"):
            kind = failure.get("kind") or "游戏异常退出"
            titles = {"显卡设备异常": "显卡停止响应", "显存或内存不足": "内存或显存不足"}
            title = titles.get(kind, kind)
            findings = [row for row in findings if row["title"] not in {title, "游戏异常退出"}]
            findings.insert(0, {"title": title, "detail": session["crashMessage"]})
        return {"logPath": log["logPath"], "updated": log["updated"], "findings": findings}

    def report(self):
        data={"created":_now(),"hardware":self.hardware(),"files":self.game(),"diagnosis":self.diagnose()}
        # Include diagnostic fields explicitly, keeping configuration and raw gameplay logs private.
        data["files"]["path"]=bool(data["files"]["path"])
        if data["files"].get("graphicsDll"):
            data["files"]["graphicsDll"].pop("path",None)
        data["diagnosis"]["logPath"]=Path(data["diagnosis"]["logPath"]).name if data["diagnosis"]["logPath"] else None
        folder=self.paths.local/"reports";folder.mkdir(parents=True,exist_ok=True)
        target=folder/("GTA6Club-diagnostics-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".zip")
        try:
            with zipfile.ZipFile(target,"x",zipfile.ZIP_DEFLATED) as z:z.writestr("diagnostics.json",json.dumps(data,ensure_ascii=False,indent=2).encode("utf8"))
        except Exception:
            target.unlink(missing_ok=True);raise
        return {"name":target.name,"path":str(target)}

