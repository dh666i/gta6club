"""Derive only measured values from the game's sampling windows."""
from datetime import datetime
from pathlib import Path
import re
import time
from .paths import read_json
from .player_tools import write


# Only retain settings used in comparisons. No paths, command line or player data.
_FIELDS = {
    "resolution":"分辨率", "console":"主机档位", "frame_rate":"帧率上限",
    "upscaler":"超分辨率", "upscaler_mode":"超分辨率质量", "frame_generator":"帧生成方式",
    "frame_generation":"帧生成倍率", "texture_detail":"纹理细节", "card_budget_mb":"显存预算",
    "stream_budget_mb":"资源流送预算", "draw_distance":"绘制距离", "reflex":"Reflex",
    "draw_scale":"物体显示距离", "traffic_density":"车流密度", "crowd_density":"行人密度",
    "sharpener":"锐化方式", "ultrawide":"超宽屏",
    "hdr":"HDR", "display_mode":"显示模式", "motion_blur":"动态模糊",
}


def record_settings(paths, record, snapshot):
    """Best effort, after a successful launch. Never change the launch outcome."""
    if not snapshot or not isinstance(record,dict) or not record.get("log"):
        return
    try:
        file = paths.local / "logs" / Path(record["log"]).name
        values = {k:v for k,v in snapshot.get("graphics",{}).items()
                  if k in _FIELDS and isinstance(v,(bool,int,float,str)) and len(str(v)) < 80}
        if record.get("gpuRecovery"):
            options = record.get("graphics", {})
            values.update(frame_generation="off", reflex="off")
            for key, option in (("upscaler", "LARP_UPSCALER"), ("upscaler_mode", "LARP_UPSCALER_SCALE"),
                                ("texture_detail", "LARP_TEXTURE_DETAIL"), ("frame_rate", "LARP_FRAME_RATE")):
                if option in options:
                    values[key] = options[option]
            if record.get("mapStreamMiB"):
                values["stream_budget_mb"] = str(record["mapStreamMiB"])
            values.pop("frame_generator", None)
        version = record.get("coreVersion") or snapshot.get("version")
        if values and version:
            write(file.with_suffix(".profile.json"), dict(version=version,
                  variant=snapshot.get("variant"), graphics=values))
    except (OSError, ValueError, TypeError, AttributeError):
        pass


def comparable(a, b):
    if a["engine"] != b["engine"] or min(a.get("duration") or 0, b.get("duration") or 0) < 30:
        return False
    now, old = a.get("setup"), b.get("setup")
    if now or old:
        if not now or not old or not now.get("version") or now.get("version") != old.get("version"):
            return False
        if now.get("variant") != old.get("variant"):
            return False
        current, previous = now.get("graphics"), old.get("graphics")
        if not isinstance(current,dict) or not isinstance(previous,dict):
            return False
        if any(current.get(k) != previous.get(k) for k in ("console","resolution")):
            return False
        if current.get("resolution") and current.get("console"):
            def size(sample):
                measured = re.search(r"\b(\d{3,5}x\d{3,5})\b",sample.get("profile") or "", re.I)
                return measured[1].lower() if measured else None
            left,right = size(a),size(b)
            if str(current["resolution"]).lower() in {"auto","native","default","desktop"}:
                return bool(left and left == right)
            return not (left and right and left != right)
    return bool(a["profile"] and a["profile"] == b["profile"])


def analyze_windows(points, metrics):
    # Log reports cover windows, not individual frames. Never interpolate missing intervals.
    active = [p for p in points if p.get("time") is not None and p.get("gameFps")
              and p.get("phase","play") not in ("menu","loading","paused")]
    if not active:
        return
    metrics["phaseKnown"] = all(p.get("phase") for p in active)
    def slow(p):
        return (p.get("p95") or 0) > max(50,(p.get("frameMs") or 0)*2)
    high, overlap, worst = 0, 0, []
    for i,p in enumerate(active):
        if i and p["time"] - active[i-1]["time"] > 12:
            high = 0
        high = high+1 if p.get("budgetMiB",0)>0 and p.get("usedMiB",0)>=p["budgetMiB"]*.94 else 0
        if slow(p):
            overlap += int(high>=3)
            worst.append((p["p95"],p["time"],high>=3))
    metrics["memorySlowWindows"]=overlap
    metrics["stalls"]=[dict(at=datetime.fromtimestamp(t).strftime("%H:%M:%S"),ms=round(ms),pressure=pressure)
                       for ms,t,pressure in sorted(worst,reverse=True)[:3]]
    if active[-1]["time"]-active[0]["time"] < 600 or sum(min(12,p.get("duration") or 0) for p in active)<590:
        return
    def window(rows):
        if sum(min(12,p.get("duration") or 0) for p in rows)<240:
            return None
        def avg(field):
            a=[p[field] for p in rows if p.get(field) is not None]
            return round(sum(a)/len(a),1) if a else None
        return dict(fps=avg("gameFps"),display=avg("presentFps"),frame=avg("frameMs"),
                    peak=max((p.get("usedMiB") or 0 for p in rows),default=0) or None,
                    slow=sum(map(slow,rows)) if any(p.get("p95")!=None for p in rows) else None)
    def segment(samples):
        rows = []
        seconds = 0
        for sample in samples:
            if seconds >= 300:
                break
            rows.append(sample)
            seconds += min(12, sample.get("duration") or 0)
        return window(rows)
    first = segment(active)
    last = segment(reversed(active))
    if first and last:
        metrics["bookends"]=[first,last]
        if first["fps"] and last["fps"] and last["fps"] < first["fps"] * .88:
            metrics["trend"] = "后段原始帧率降低了 %d%%，场景变化也可能影响表现。" % round(100*(1-last["fps"]/first["fps"]))
        elif last["slow"] and last["slow"] >= (first["slow"] or 0) + 3:
            metrics["trend"] = "后段明显卡顿的时段增多。"
        else:
            metrics["trend"] = "首尾两段未见明显的持续降帧。"


def grade(points, metrics, target=None):
    points = [p for p in points if p.get("phase") not in ("menu","loading","paused")]
    recent = points[-3:]
    sampled = [p.get("generatedFps") for p in recent]
    if not sampled or sampled[-1] is None:
        state = "采样中断" if any(p.get("generatedFps") is not None for p in points) else "暂无生成帧记录"
    elif sampled[-1] > 0:
        state = "已检测到生成帧"
    elif len(sampled)==3 and all(v==0 for v in sampled) and any((p.get("generatedFps") or 0)>0 for p in points):
        state = "连续三次未生成帧"
    else:
        state = "当前未记录到生成帧"
    metrics["generationStatus"]=state
    metrics["pressureTrend"]=len(recent)==3 and all(
        p.get("budgetMiB",0)>0 and p.get("usedMiB",0)>=p["budgetMiB"]*.94 for p in recent)
    if len(points)<5 or not metrics.get("gameFps"):
        return
    timed = [p for p in points if p.get("duration")]
    mean = (sum(p["gameFps"]*p["duration"] for p in timed)/sum(p["duration"] for p in timed)
            if timed else sum(p["gameFps"] for p in points)/len(points))
    if not mean:
        return
    metrics["playFps"] = round(mean, 1)
    variation=sum(abs(p["gameFps"]-mean) for p in points)/mean/len(points)
    measured = [p for p in points if p.get("p95") is not None]
    affected = (sum(p["p95"]>max(50,2*(p.get("frameMs") or 0)) for p in measured)/len(measured)
                if measured else metrics.get("slowWindows",0)/max(1,metrics.get("timedWindows",0)))
    metrics["smoothness"]=max(0,round(100-min(65,variation*100)-min(35,affected*70)))
    if re.fullmatch(r"[1-9][0-9]{1,2}",str(target)):
        metrics.update(targetFps=int(target),onTarget=mean>=int(target)*0.97)
    analyze_windows(points,metrics)


def advice(samples):
    if not samples:
        return dict(message="完成一局后，这里会根据本机表现提供建议。")
    first=samples[0]
    rows=[s["metrics"] for s in samples if s["engine"]==first["engine"]]
    high=sum(m.get("pressureTrend") or (m.get("overBudgetCount",0)>=2) for m in rows)
    slow=sum(m.get("smoothness",100)<70 for m in rows)
    preset=None
    msg="近期表现平稳，建议保留当前设置。"
    if high>=2 or rows[0].get("pressureTrend") or rows[0].get("overBudgetCount",0)>=2:
        msg="最近 %d 局有 %d 局显存持续紧张，建议降低纹理细节。"%(len(rows), high)
        if first["engine"].lower()=="larp":
            preset="vram8"
    elif slow>=2:
        msg="近期多次出现波动，建议先降低绘制距离或超分辨率档位。"
        if first["engine"].lower()=="larp":
            preset="performance"
    elif rows[0].get("smoothness") is None:
        msg="采样较少，暂时保留当前设置。"
    result=dict(message=msg,preset=preset,score=rows[0].get("smoothness"))
    matches = [s for s in samples[1:] if comparable(first, s)]
    settings = first.get("setup", {}).get("graphics", {})
    result["analysis"]=rows[0]
    if rows[0].get("memorySlowWindows"):
        result["message"]="有 %d 个卡顿时段同时出现持续显存压力，建议先降低一档纹理细节。"%rows[0]["memorySlowWindows"]
    if (rows[0].get("memorySlowWindows") or rows[0].get("pressureTrend") or high>=2 or rows[0].get("overBudgetCount",0)>=2) and first["engine"].lower() in ("larp","vodka"):
        levels=["full","1 level down","2 levels down"]
        level=settings.get("texture_detail")
        if level in levels[:-1]:
            result["adjustment"]={"texture_detail":levels[levels.index(level)+1]}
            result["previous"]=level
        elif level==levels[-1]:
            result["message"]="纹理细节已在最低档，建议先关闭其他占用显存的程序。"
            result["preset"]=None
    if len(samples)>1 and not matches:
        other = samples[1]
        prior = other.get("setup") or {}
        reason = []
        if first.get("setup",{}).get("version") != prior.get("version"):
            reason.append("内核版本")
        if first.get("profile") != other.get("profile"):
            reason.append("实际显示条件")
        reason += [label for key,label in _FIELDS.items() if settings.get(key)!=prior.get("graphics",{}).get(key)]
        result["reason"] = ("、".join(reason[:5]) + "不同，暂不比较。" if reason else "最近记录的显示条件或时长不足，暂不比较。")
    def changes(s):
        previous = s.get("setup", {}).get("graphics", {})
        return [name for key,name in _FIELDS.items() if key in settings and key in previous
                and settings[key] != previous[key]]
    older = next((s for s in matches if changes(s)), matches[0] if matches else None)
    if older:
        delta=[]
        for key,label in (("gameFps","原始帧"),("peakMiB","显存峰值 MiB")):
            now,old=rows[0].get(key),older["metrics"].get(key)
            if now is not None and old is not None:
                delta.append(label+" %+.1f"%(now-old))
        if delta:
            different = changes(older)
            heading = "与上次同显示配置相比" if first.get("setup") else "旧记录仅匹配显示配置，内核版本未知"
            if different:
                heading = "同内核、同分辨率，调整了"+"、".join(different)
            result["comparison"] = heading+"。"+" · ".join(delta)+"。场景可能不同。"
    return result


def report(app):
    engine=app.runtime.selected_engine
    results=[]
    for source in app.performance._sources()[:12]:
        if source["engine"].lower()!=engine:
            continue
        try:
            sample,_=app.performance._analyze(source,0)
            if sample and sample["count"]>=5:
                try:
                    sample["setup"] = read_json(source["file"].with_suffix(".profile.json"), {})
                except (OSError, ValueError):
                    sample["setup"] = {}
                results.append(sample)
        except (OSError,ValueError):
            continue
        if len(results)>=5:
            break
    return advice(results)


def finished_score(app, pid):
    # Read only the session that just ended. Older/newer logs never stand in for it.
    try:
        session = read_json(app.runtime.session_file, {})
        if (type(pid) is not int or pid <= 0 or session.get("pid") != pid or
                session.get("status") != "completed" or session.get("kind") != "game"
                or not session.get("log") or session.get("multiplayer")):
            return {}
        name = Path(session["log"]).name
        source = next((s for s in app.performance._sources() if s["file"].name == name), None)
        if not source:
            return {}
        sample, _ = app.performance._analyze(source, 0)
        metrics = (sample or {}).get("metrics", {})
        if metrics.get("smoothness") is None:
            return {}
        return dict(score=metrics["smoothness"], fps=round(metrics["gameFps"],1),
                    display=metrics.get("presentFps"), slow=metrics.get("slowWindows"))
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return {}


def marker_file(file):
    return file.with_suffix(".marks.json")


def watch(app,pid,mark=False,details=False):
    session=read_json(app.runtime.session_file,{})
    if not isinstance(pid,int) or pid<=0 or session.get("pid")!=pid or session.get("status")!="running" or not session.get("log"):
        return {}
    paths=app.paths
    log=paths.local/"logs"/Path(session["log"]).name
    result={}
    if mark:
        file=marker_file(log)
        marks=read_json(file,[])
        marks.append(time.time())
        write(file,marks[-40:])
        return {"text":"已标记问题时间 · 可在实测帧率中查看"}
    if details:
        view=app.mods_view()
        rows=[m["name"]+"    "+" / ".join(map(str,m["shortcuts"])) for m in view["items"]
              if m.get("enabled") and m.get("shortcuts")]
        result["text"]="本局快捷键\n"+"\n".join(rows[:18] or ["暂无已开启的菜单"])+"\nCtrl + Alt + B    标记问题"
        return result
    # New scene events are produced by the existing input provider, without polling game memory.
    if log.exists():
        with log.open("rb") as stream:
            stream.seek(max(0,log.stat().st_size-65536))
            text=stream.read(65536).decode("utf-8","ignore")
        states=re.findall(r"Club work input: model=[0-9a-f]+ driver=([01]) equipment=([01]) fishing=([01])",text,re.I)
        if states:
            driver,tool,fish=states[-1]
            scene="fishing" if fish=="1" else "work" if driver==tool=="1" else "plain"
            seen=getattr(app,"_hint_scenes",set())
            if scene!="plain" and (pid,scene) not in seen:
                keys=app.keyboard_view(include_shortcuts=False)
                target=next((s for s in keys["scenes"] if s["id"]==scene),None)
                if target:
                    result["text"]=target["label"]+"\n"+"\n".join(str(b["value"])+"    "+b["label"] for b in target["bindings"] if b.get("value"))
                    seen.add((pid,scene))
                    app._hint_scenes=seen
        if time.monotonic()>=getattr(app,"_check_pressure",0):
            app._check_pressure=time.monotonic()+12
            source=next((s for s in app.performance._sources() if s["file"]==log),None)
            if source:
                sample,_=app.performance._analyze(source,60)
                if sample and sample["metrics"].get("pressureTrend") and getattr(app,"_warned_pid",None)!=pid:
                    app._warned_pid=pid
                    result["text"]="显存持续接近上限\n可在画质与性能中预览显存优化"
    return result


def marked_windows(path,points):
    try:
        marks=read_json(marker_file(path),[])
    except (OSError,ValueError):
        return []
    out=[]
    for stamp in marks[-40:]:
        if type(stamp) not in (int,float) or not 0<stamp<4102444800:
            continue
        nearby=[p for p in points if p.get("time") and abs(p["time"]-stamp)<=30]
        rates=[p["gameFps"] for p in nearby]
        out.append(dict(time=datetime.fromtimestamp(stamp).strftime("%H:%M:%S"),
                        minimum=min(rates) if rates else None, count=len(rates)))
    return out


def key_snapshot(app, record):
    if not record.get("log") or record.get("multiplayer"):return
    try:
        groups=app.keyboard_view(include_shortcuts=False).get("scenes",[])
        rows={s["id"]:{b["key"]:str(b.get("value") or "")[:80] for b in s["bindings"] if b.get("key")}
              for s in groups if s["id"] in ("work","fishing","flight","aircraft","plane")}
        file=app.paths.local/"logs"/Path(record["log"]).name
        write(file.with_suffix(".bindings.json"),rows)
    except (OSError,TypeError,ValueError,KeyError,AttributeError):return


def key_audit(app):
    from . import button_icons,component_store
    import hashlib
    scope=app._scope()
    view=app.keyboard_view(include_shortcuts=False)
    session=read_json(app.runtime.session_file,{})
    before={}
    if session.get("log") and (session.get("engine"), session.get("variant",scope[1]))==scope and not session.get("multiplayer"):
        file=app.paths.local/"logs"/Path(session["log"]).name
        before=read_json(file.with_suffix(".bindings.json"),{})
    state=read_json(button_icons.record_path(app.paths,scope),{})
    message="使用内核提示，无法核对游戏画面。"
    caps = {}
    if state.get("enabled") and state.get("mode") == "native":
        message = "键帽由内核绘制。下表仅核对保存值。"
    if state.get("keys") and state.get("enabled"):
        try:
            generated=button_icons.keycaps(view)
            actual=hashlib.sha256(component_store.canonical(generated)).hexdigest()
            if actual == state["keys"]:
                caps={name.lower():", ".join(generated.get(i,[])) for i,name in button_icons._BUTTONS.items()}
            message="键帽生成记录与当前配置一致。" if actual==state["keys"] else "键帽与当前设置不同，重启游戏后刷新。"
        except (TypeError,ValueError,KeyError):message="缺少可比的键帽记录。"
    result=[]
    for s in view.get("scenes",[]):
        if s["id"] not in ("work","fishing","flight","aircraft","plane"):continue
        old=before.get(s["id"],{})
        for b in s["bindings"]:
            if not b.get("key") or not b.get("label"):continue
            now=str(b.get("value") or "")
            key = b["key"].lower().replace("_","")
            key = {"shootkey":"rt", "aimkey":"lt","cover":"rb"}.get(key,key)
            result.append(dict(scene=s["label"],action=b["label"],before=old.get(b["key"]),
                               current=now,icon=caps.get(key)))
    return dict(rows=result,message=message)
