"""Descriptive measurements. Do not extrapolate across gaps or hardware changes."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import re
import time
from .paths import read_json, update_json
from . import delivery,component_store,button_icons,continuity


def signals(points):
    valid=[]
    for p in points:
        stamp=p.get("time")
        used=p.get("usedMiB",p.get("peakMiB"))
        if stamp is not None and used is not None:
            if isinstance(stamp,str):
                stamp=datetime.fromisoformat(stamp.replace("Z","+00:00")).timestamp()
            valid.append((stamp,used))
    result={}
    if len(valid)>1:
        buckets={}
        for stamp,value in valid:
            buckets[int((stamp-valid[0][0])//300)]=round(value)
        result["growth"]=[dict(minute=(i+1)*5,used=value) for i,value in sorted(buckets.items()) if (i+1)*300<=valid[-1][0]-valid[0][0]]
        result["rising"]=len(buckets)>=4 and valid[-1][1]-valid[0][1]>512 and all(b>a for a,b in zip(list(buckets.values()),list(buckets.values())[1:]))
        result["delta"]=round(valid[-1][1]-valid[0][1])
    pairs=[p for p in points if p.get("gameFps") and p.get("presentFps") and p.get("generatedFps") is not None]
    if pairs:
        total=sum(p["presentFps"] for p in pairs)
        result.update(raw=round(sum(p["gameFps"] for p in pairs)/len(pairs),1),
                      display=round(total/len(pairs),1),multiplier=round(total/sum(p["gameFps"] for p in pairs),2),
                      share=round(100*sum(p["generatedFps"] for p in pairs)/total,1),pairs=len(pairs))
    return result


def comparison(items):
    if not items:return ""
    current=items[0]
    recent=[]
    prior=[]
    for row in items:
        if not row.get("config") or row["config"]!=current.get("config") or row.get("duration",0)<60 or not row.get("fps"):
            continue
        if row["build"]==current["build"] and not prior:recent.append(row["fps"])
        elif row["build"]!=current["build"] and (not prior or row["build"]==older):
            older=row["build"]
            prior.append(row["fps"])
        else:break
    if min(len(recent),len(prior))>=2:
        change=100*(sum(recent)/len(recent)/(sum(prior)/len(prior))-1)
        if change<=-10:
            return "同档设置下，最近 %d 局原始帧平均下降 %.0f%%。对照 %d 局，场景差异也会影响结果。"%(len(recent),-change,len(prior))
    return ""


def snapshot(app):
    p=app.paths
    info=app.runtime.info()
    g=app.picture_view()
    hw=app.health.hardware()
    gpu=next(iter(hw.get("gpus",[])),{})
    disp=hw.get("display") or {}
    return dict(内核=str(info.get("coreVersion","")),显卡=gpu.get("name"),驱动=gpu.get("driver"),
                缓存目录=str(p.cache_dir),显示设备=[disp.get(k) for k in ("width","height","hz")],
                渲染选项={k:g["values"].get(k) for k in ("console","upscaler","frame_generator","hdr","resolution")},
                供电=hw.get("power"))


def remember(app,record):
    try:
        p=app.paths
        context=snapshot(app)
        source=next((s for s in app.performance._sources() if s["file"].name==Path(record.get("log") or "").name),None)
        progress,points=app.performance._analyze(source,0) if source else (None,[])
        state=read_json(p.local/"session-insights.json",{})
        mods=read_json(p.local/"active-addons.json",{}).get("names",[])
        metrics=progress["metrics"] if progress else {}
        config={k:v for k,v in context.items() if k not in ("供电","内核","缓存目录")}
        builds=[context["内核"],sorted(mods)]
        builds.extend(sorted(str(i["id"])+str(i.get("version")) for i in app.mods_view(catalog=False)["items"] if i.get("enabled")))
        row=dict(config=config,build=builds,duration=(progress or {}).get("duration") or 0,
                 fps=metrics.get("gameFps"),metrics=signals(points),mods=mods)
        history=[row]+state.get("history",[])[:19]
        cache=p.pipeline_for_engine(*app._scope())
        marks={file.name:file.stat().st_size for file in cache.glob("*.bin") if file.is_file()}
        update_json(p.local/"session-insights.json",dict(context=context,history=history,cache=marks))
    except Exception:
        # Optional metrics never change the outcome of closing a session.
        pass


def report(app):
    p=app.paths
    recent=read_json(p.local/"session-insights.json",{})
    context=snapshot(app)
    old=recent.get("context",{})
    changed=[k for k in old if k!="供电" and old[k]!=context.get(k)]
    warnings=[]
    if context.get("供电")=="电池供电":warnings.append("当前使用电池，接入电源能减少降频。")
    if "显示设备" in changed:warnings.append("显示模式已改变，请核对分辨率和刷新率。")
    if re.search("UHD|Iris|Integrated|核显",str(context.get("显卡")),re.I):warnings.append("检测到集成显卡，请在 Windows 图形设置中核对游戏使用的显卡。")
    pipeline=p.pipeline_for_engine(*app._scope())
    files=[name for name,size in recent.get("cache",{}).items() if size and Path(name).name==name and
           (not (pipeline/name).is_file() or (pipeline/name).stat().st_size<size)]
    if files:changed.append("缓存文件减少或缩小")
    history=recent.get("history",[])
    last=history[0] if history else {}
    metrics=last.get("metrics",{})
    if not metrics:
        for source in app.performance._sources()[:3]:
            sample,points=app.performance._analyze(source,0)
            if sample:
                metrics=signals(points)
                break
    regression=comparison(history)
    if regression:warnings.append(regression)
    if sum(bool(x["metrics"].get("rising")) for x in history[:4])>=2:
        warnings.append("多局显存持续增长。可核对纹理设置和开启的扩展，暂不能断定存在泄漏。")
    notes=delivery.content(p)
    key=str(context.get("显卡",""))
    if key in notes.get("advice",{}):warnings.append(notes["advice"][key])
    return dict(metrics=metrics,changes=changed,context=context,warnings=warnings,history=history[:5],baseline=bool(old))


def delay(log):
    if not log.is_file():return {}
    with log.open("rb") as stream:
        stream.seek(max(0,log.stat().st_size-32768))
        text=stream.read().decode("utf8","ignore")
    for row in reversed(text.splitlines()[-45:]):
        if re.search("GPU (?:queue )?(?:timeout|wait)|device hung",row,re.I):return dict(hint="日志记录到显卡等待。若一直没有响应，可尝试兼容启动。")
        if re.search(r"(mod|plugin|extension).{1,75}(failed|timeout)",row,re.I):return dict(hint="检测到扩展加载异常。可以使用安全启动排查。")
        if re.search("I/O error|read failed|file read timeout",row,re.I):return dict(hint="读取游戏文件遇到问题，请核对游戏目录和文件完整性。")
        if "shader" in row.lower() and "compil" in row.lower():return dict(hint="正在编译着色器。请保留缓存，首次准备可能需要几分钟。")
    return {}


def keys(app):
    view=app.keyboard_view()
    pad=button_icons.pad_bindings(view)
    fp=hashlib.sha256(component_store.canonical(button_icons.keycaps(view))).hexdigest()
    state=read_json(button_icons.record_path(app.paths,app._scope()),{})
    issue="未开启自定义图标"
    if state.get("enabled"):
        if state.get("mode")=="native":issue="沿用内核原生提示"
        elif state.get("keys")!=fp or state.get("artRevision")!=button_icons.ART_REVISION:
            issue="图标与当前键位不同，请在下次启动后重新核对。"
        else:
            issue="已记录的图标与当前基础键位一致"
            for name,sha in state.get("owned",{}).items():
                if sha and name=="larp-button-icons.art" and not any(
                    candidate.is_file() and continuity.digest(candidate)==sha for candidate in
                    [app.runtime.exe.parent/name,app.paths.runtime_home/name,app.paths.runtime_home/"bin"/name]):
                    issue="未找到匹配的图标文件，请检查图标扩展。"
    return dict(pad=pad,status=issue,scenes=view["scenes"],hotkeys=view.get("extensionHotkeys",{}),
                native=view.get("stickLayout")=="native",aliases=button_icons._NATIVE)

