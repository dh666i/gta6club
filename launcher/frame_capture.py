"""Short, opt-in PresentMon captures. No elevation, no upload, no persistent traces."""
from . import component_store as store, visual_packages as packages
from .paths import read_json
from pathlib import Path
import csv, math, subprocess, tempfile, threading

EXE="PresentMon-2.6.1-x64.exe"
HASH="809c339627136cb618b1c702a330045614d90bed42a9a4c74f0d817d8142845a"
PKG=packages.Package("Club-PresentMon-2.6.1.zip",439190,"8eb50bb825e0ead5ebcb12227994c85343f96eb77655820f2cffa39a965d2db0",{EXE:(980320,HASH)})
lock=threading.Lock()


def analyze(file,pid):
    if file.stat().st_size>64<<20:
        raise ValueError("逐帧记录过大。")
    streams={}
    with file.open(encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            if row.get("ProcessID")!=str(pid):continue
            try:ms=float(row.get("FrameTime") or row.get("MsBetweenPresents"))
            except (TypeError,ValueError):continue
            if not math.isfinite(ms) or ms<=0:continue
            chain=row.get("SwapChainAddress")
            streams.setdefault(chain,[]).append((ms,(row.get("FrameType") or "").lower()))
    rows=max(streams.values(),key=len,default=[])
    if len(rows)<100:raise ValueError("游戏采样不足，请在进入游戏画面后再试。")
    times=[r[0] for r in rows]
    worst=sorted(times,reverse=True)[:math.ceil(len(rows)/100)]
    stalls=sum(t>50 and (i==0 or times[i-1]<=50) for i,t in enumerate(times))
    generated=any(any(key in t for key in ("generated","interpolated","amd afmf","nvidia dlss","intel xess")) for _,t in rows)
    return dict(average=round(1000*len(times)/sum(times),1),low=round(1000*len(worst)/sum(worst),1),
                count=len(times),hitches=stalls,frames="检测到生成帧" if generated else "无法确认插帧")


def capture(app):
    from .runtime import _processes
    def running():
        s=read_json(app.runtime.session_file,{})
        pid=s.get("pid")
        if (s.get("kind")!="game" or s.get("status")!="running" or type(pid)!=int or pid<=0
                or pid not in _processes()):
            raise ValueError("请先启动游戏并进入游玩画面。")
        return pid
    if not lock.acquire(False):raise ValueError("已有采集任务。")
    try:
        pid=running()
        folder=store.safe_location(app.paths.local/"components"/"presentmon"/"2.6.1")
        packages.install(app.paths,folder,[PKG])
        if not packages.complete(folder,PKG.files) or running()!=pid:
            raise ValueError("游戏或采集组件已变化，请重新开始。")
        with tempfile.TemporaryDirectory() as temp:
            file=Path(temp)/"frames.csv"
            args=[str(folder/EXE),"--process_id",str(pid),"--output_file",str(file),"--track_frame_type",
                  "--no_console_stats","--timed","60","--terminate_after_timed","--session_name","ClubFrames"+str(pid)]
            try:
                proc=subprocess.run(args,cwd=temp,timeout=78,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                                    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            except (OSError,subprocess.TimeoutExpired) as exc:
                raise ValueError("无法完成逐帧采集，仍可导入 CSV。") from exc
            if proc.returncode or not file.is_file() or running()!=pid:
                raise ValueError("采集未完成，请检查游戏状态和系统采集权限。")
            return analyze(file,pid)
    finally:
        lock.release()
