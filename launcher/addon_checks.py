"""Explain actual loading evidence separately from requested settings."""
from pathlib import Path
import re
from . import mod_scope
from . import story_packs, vise, florinida, protagonist_swap, menyoo, mods, component_store
from .player_tools import save_context

FILES = {"real-garages": "rgvi-loadout.asi", "homestead": "homestead.dll",
         "leonida-registry": "leonida_registry.luau", "rent-mod": "rent_mod.luau",
         "that-rv-life": "RVSafehouseMoney.asi", "ghst": mods._GHST, menyoo.ID: menyoo.DLL, protagonist_swap.ID: protagonist_swap.DLL,
         florinida.ID: florinida.DLL, "worldsmith":"worldsmith.dll","leonida-undead":"ZombieMode.asi"}
PAIRS = [{"that-rv-life", "leonida-undead"}, {vise.PATROL, florinida.ID}, {protagonist_swap.ID, vise.TIGHTS}, {"xess-cuda", "dlss5"}]


def tail(paths, session):
    if session.get("status") != "running" or not session.get("log"):
        return ""
    log = paths.local / "logs" / Path(session["log"]).name
    try:
        with log.open("rb") as stream:
            start = stream.read(512*1024)
            if len(start) == 512*1024:
                stream.seek(max(stream.tell(), log.stat().st_size - 256*1024))
                start += b"\n" + stream.read(256*1024)
        return start.decode("utf-16" if start.startswith(b"\xff\xfe") else "utf-8", "ignore")
    except OSError:
        return ""


def evidence(text, name):
    if not name:
        return "暂无记录"
    pattern = re.compile(r"(?<![\w.-])"+re.escape(name)+r"(?![\w.-])", re.I)
    status = "暂无记录"
    for line in text.splitlines():
        # Some builds log only the exact basename, for example "Mod GHST loaded".
        if not pattern.search(line):
            if not re.fullmatch(r"\s*Mod\s+" + re.escape(Path(name).stem) +
                                r"\s+(?:loaded|unloaded|failed to load)[.!]?\s*", line, re.I):
                continue
        if re.search(r"failed to load|load failed|cannot load|could not load|initialization failed|\bunloaded\b|加载失败", line, re.I):
            status = "加载失败"
        elif re.search(r"\b(loaded|initialized|successfully loaded)\b|加载成功",line,re.I) and not re.search(
                r"\b(not|never|failed|error|disabled|skip|skipped|unless|would|may|if|dependencies|dependency)\b",line,re.I):
            status = "已加载"
    return status


def payloads(app):
    files = {k: {f.casefold()} for k,f in FILES.items()}
    if app._scope() == ("larp","nvidia"):
        for k,row in app.mods._optional(app.mods._state()).items():
            if row.get("file"):
                files[k] = {name.casefold() for name in mods._local_files(row)}
    return files


def conflicts(ident, active, files, rules):
    issues = []
    for other,label in active.items():
        if ident == other:
            continue
        overlap = files.get(ident,set()) & files.get(other,set())
        if overlap:
            issues.append("与"+label+"使用同一文件 "+sorted(overlap)[0])
        elif {ident,other} in PAIRS or other in rules.get(ident,{}).get("conflicts",[]) or ident in rules.get(other,{}).get("conflicts",[]):
            issues.append("请先关闭 "+label)
    for need in rules.get(ident,{}).get("requires",[]):
        if need not in active:
            issues.append("需要先开启 "+component_store.NAMES.get(need,need))
    return issues


def annotate(app, view, info, components, records=None):
    active = {m["id"]:m["name"] for m in view["items"] if m.get("enabled")}
    files = payloads(app)
    session = info.get("session") or {}
    folders = (app.paths.mods_dir,)
    if app._scope() in mod_scope.SUPPORTED:
        from . import radio_tools
        folders += radio_tools._folders(app.paths)
    log = tail(app.paths,session)
    rules = {}
    if records is None:
        records = app.components._catalog().get("records",[])
    for row in records:
        key = row["id"]
        if row.get("origin") == "publisher" and row["version"] == components.get(key,{}).get("version"):
            if key not in rules or row.get("revision",0) > rules[key].get("revision",0):
                rules[key] = row
    from .delivery import content
    for key,entry in content(app.paths).get("compatibility",{}).items():
        rules[key]={**rules.get(key,{}),**entry}
    for mod in view["items"]:
        k = mod["id"]
        mod["requires"]=rules.get(k,{}).get("requires",[])
        mod["conflicts"]=rules.get(k,{}).get("conflicts",[])
        mod["issues"] = conflicts(k,active,files,rules)
        mod["changeNote"] = components.get(k,{}).get("changeNote")
        if k in active:
            name = FILES.get(k) or next((f for f in files.get(k,[]) if f.endswith((".dll",".asi"))),"")
            mod["live"] = evidence(log,name) if info["running"] else "等待启动"
            if k == "xess-cuda" and mod.get("framePause"):
                mod["live"] = "本局暂停" if mod["framePause"]["current"] else "启动时暂停"
            if info["running"] and k in (*vise.IDS, *story_packs.DETAILS, "leonida-undead"):
                if session.get("multiplayer"):
                    mod["live"] = "联机暂停"
                elif session.get("safe"):
                    mod["live"] = "安全模式暂停"
        elif k in (protagonist_swap.ID,"ghst",florinida.ID,menyoo.ID,"worldsmith","leonida-undead"):
            if k==protagonist_swap.ID and app._scope() in mod_scope.SUPPORTED and protagonist_swap.recovering(app.paths):
                mod["residue"] = "保留原貌修复，存读档后确认"
            elif any((folder / FILES[k]).is_file() for folder in folders):
                mod["residue"] = "仍有同名文件，请检查手动安装项"
    save_context(app.paths, view["engine"], list(active.values()))


def before_toggle(app,ident,expected):
    view = app.mods_view()
    item = next((m for m in view["items"] if m["id"]==ident),None)
    if not item or item.get("enabled"):
        return
    if view.get("running"):
        raise ValueError("请先退出游戏。")
    if item.get("issues"):
        raise ValueError("。".join(item["issues"]))
    if ident in (protagonist_swap.ID,vise.TIGHTS):
        app.first_run.assert_ready()
        if app.library.saves(summary=True).get("count"):
            app.library.create_backup("启用"+("曼迪替换" if ident==protagonist_swap.ID else "角色换装")+"之前",
                                      "自动恢复点 · "+expected.upper())


def switch_preview(app,target):
    selected=app._scope()[0]
    if target not in app.paths.available_engines:
        raise ValueError("该内核不适用于本机。")
    current = app.mods_view()
    caps = app.runtime._engine(target)["capabilities"]
    pause,check=[],[]
    for mod in current["items"]:
        if not mod.get("enabled"):
            continue
        if mod["id"]=="ghst" and caps.get("trainer"):
            continue
        if (mod["id"] in {*story_packs.DETAILS,*vise.IDS,protagonist_swap.ID,florinida.ID,menyoo.ID,"leonida-undead","netease-radio"}
                and (target,app.paths.selected_larp_variant) in mod_scope.SUPPORTED):
            check.append(mod["name"])
        elif not caps.get("mods") or mod["id"] in {*story_packs.DETAILS,*vise.IDS,protagonist_swap.ID,florinida.ID,menyoo.ID,"leonida-undead","netease-radio","xess-cuda","dlss5-swapper"}:
            pause.append(mod["name"])
        else:
            check.append(mod["name"])
    return dict(changed=target!=selected, pause=pause,check=check)
