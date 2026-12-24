"""Commands used from the launcher tools palette."""
from pathlib import Path
import re
import os
import shutil
import ctypes

from . import (continuity as storage,delivery,component_store as store,addon_checks,play_plans,
               health,insights,activities)
from .paths import read_json,update_json


def available(paths):
    options=[]
    if os.name=="nt":
        for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            disk=letter+":\\"
            if ctypes.windll.kernel32.GetDriveTypeW(disk)==3:
                try:options.append((shutil.disk_usage(disk).free,disk))
                except OSError:pass
    low=next((free for free,name in options if paths.local.anchor.upper()==name),1<<40)<10<<30
    return max(options)[1] if low and options and max(options)[0]>10<<30 else ""


def detect(folder):
    directory=Path(folder)
    if directory.is_file():
        if directory.name.lower()!=health.TITLE:raise ValueError("请拖入游戏目录或游戏主程序。")
        directory=directory.parent
    if not directory.is_absolute() or not directory.is_dir():
        raise ValueError("请拖入本机游戏文件夹。")
    def check(p):
        if not (p/health.TITLE).is_file():return False
        facts=health.identity(p)
        return facts.get("titleId")=="7952987a" and facts.get("exe")
    if check(directory):return [str(directory)]
    from itertools import islice
    return [str(p) for p in islice(directory.iterdir(),500) if p.is_dir() and check(p)]


def catalog(app):
    items=app.mods_view()["items"]
    active={m["id"] for m in items if m.get("enabled")}
    labels={m["id"]:m["name"] for m in items}
    owners={}
    for ident,files in addon_checks.payloads(app).items():
        if ident in labels:
            for rel in files:owners.setdefault(rel,[]).append(labels[ident])
    from . import vise,button_icons,menyoo
    if menyoo.ID in labels:
        record=read_json(menyoo.receipt(app.paths),{})
        for rel in record.get("resources",{}):
            owners.setdefault(("menyooStuff/"+rel).casefold(),[]).append(labels[menyoo.ID])
    inventory=read_json(vise._record(app.paths),{})
    for key in vise.IDS:
        if key in active:
            for package in vise._needed({key}):
                owners.setdefault("VISE/"+package,[]).append(labels[key])
                for file in inventory.get("inventory",{}).get(package,{}):
                    if file in inventory.get("managed",{}):
                        names=owners.setdefault("bin/"+file,[])
                        if labels[key] not in names:names.append(labels[key])
    if "button-icons" in active:
        record=read_json(button_icons.record_path(app.paths,app._scope()),{})
        for name,digest in record.get("owned",{}).items():
            if digest:owners.setdefault("bin/"+name,[]).append(labels["button-icons"])
    for key,v in store.choices(app.paths).get("items",{}).items():
        if key not in store.AVAILABLE:continue
        selected=store.active(app.paths,key)
        if selected:
            for name in selected["files"]:
                owners.setdefault(key+"/"+name,[]).append(store.NAMES[key])
    known={Path(name).name.casefold() for name in owners}
    root=app.paths.mods_dir
    if root.is_dir():
        for folder,dirs,names in os.walk(root):
            dirs[:]=[d for d in dirs if not storage.library._link((Path(folder)/d).lstat())]
            for name in names:
                rel=(Path(folder)/name).relative_to(root).as_posix()
                if rel.casefold() not in owners and ("/" in rel or name.casefold() not in known):
                    owners[rel]=["未登记，保留"]
    rules={}
    for row in app.components._catalog().get("records",[]):
        if row.get("origin")=="publisher" and not row.get("hold"):
            ident=row["id"]
            if row.get("version")==next((m.get("version") for m in items if m["id"]==ident),None):
                rules[ident]=row.get("requires",[])
    for m in items:
        if "requires" in m:rules[m["id"]]=m["requires"]
    for ident,needs in rules.items():
        for dep in needs:
            owners.setdefault("依赖 · "+labels.get(dep,dep),[]).append(labels.get(ident,ident))
    stored=storage.settings(app.paths)
    removable=sorted(set(stored.get("assisted",[])) & active - {d for key in active for d in rules.get(key,[])})
    supported={i:labels[i] for i in labels if i in play_plans.MODS or i.startswith("local-")}
    return dict(owners=owners,items=supported,conflicts={m["id"]:m.get("conflicts",[]) for m in items},
                enabled=sorted(active),rules=rules,unused=removable,groups=stored.get("groups",{}))


def resolved(rules,selected):
    order=[]
    def visit(item,stack):
        if item in stack:raise ValueError("扩展依赖循环，请先检查更新。")
        if item in order:return
        for other in rules.get(item,[]):visit(other,stack+[item])
        order.append(item)
    for ident in selected:visit(ident,[])
    return order


def switch_mods(app,args,preview=False):
    info=catalog(app)
    requested=args["enabled"]
    ordered=resolved(info["rules"],requested)
    if not set(ordered)<=info["items"].keys():raise ValueError("有扩展在此内核不可用，请检查组件。")
    active=set(info["enabled"])&info["items"].keys()
    selected=set(ordered)
    changes=[(k,False) for k in reversed(resolved(info["rules"],sorted(active))) if k not in selected and k in active]
    changes+=[(k,True) for k in ordered if k not in active]
    rows={m["id"]:m for m in app.mods_view()["items"]}
    files=addon_checks.payloads(app)
    labels={k:rows[k]["name"] for k in selected}
    rules={k:dict(conflicts=v) for k,v in info["conflicts"].items()}
    pending=[]
    for key in ordered:
        issues=addon_checks.conflicts(key,labels,files,rules)
        if issues:raise ValueError(labels[key]+" · "+"。".join(issues))
        item=rows[key]
        if key in active:continue
        if item.get("available") is False:
            raise ValueError(labels[key]+" 暂不适用于本机。")
        if key=="vicenet" and not item.get("canToggle"):
            raise ValueError("请先在扩展页面完成 ViceNet 的单独设置。")
        if not (item.get("installed") or item.get("bundled") or key=="button-icons"):
            pending.append(key)
    if preview:
        return dict(download=pending,enable=[k for k,v in changes if v],disable=[k for k,v in changes if not v],
                    names=info["items"],bytes=sum(rows[k].get("downloadBytes") or 0 for k in pending))
    if pending!=args.get("download",[]):
        raise ValueError("下载内容有变化，请重新查看组合。")
    for key in pending:
        if key=="vicenet":
            raise ValueError("请先在扩展页面按引导准备 ViceNet。")
        if key in store.AVAILABLE:
            offer=app.components.offer(key)
            if not offer.get("ready"):
                candidate=offer.get("candidate") or {}
                if candidate.get("origin")!="publisher" or offer.get("fallback"):
                    raise ValueError("请先在组件页确认 "+labels[key]+" 的来源。")
                app.components.start(key,"install",candidate["token"],wait=True)
        else:
            app.prepare_visual_extension(key,app.paths.selected_engine)
    applied=[]
    try:
        for key,value in changes:
            row=next(m for m in app.mods_view()["items"] if m["id"]==key)
            if value and row.get("canToggle") is False:
                raise ValueError("请先下载或检查 "+row["name"])
            app.set_mod(key,value,app.paths.selected_engine,refresh=False)
            applied.append((key,value))
    except Exception as e:
        failed=[]
        for key,value in reversed(applied):
            try:app.set_mod(key,not value,app.paths.selected_engine,refresh=False)
            except Exception:failed.append(key)
        if failed:raise ValueError("部分开关未能恢复，请检查 "+"、".join(failed)) from e
        raise
    update_json(storage.user_options(app.paths),dict(assisted=sorted(selected-set(requested))))
    return True


def preference(paths,args):
    edits={}
    for key in ("after","priority","exit","offline","compact"):
        if type(args.get(key))==bool:edits[key]=args[key]
    if "speed" in args and args["speed"] in (0,1,2,5,10,20,50):edits["speed"]=args["speed"]
    if "mirror" in args:edits["mirror"]=str(storage.clean_destination(paths,args["mirror"])) if args["mirror"] else ""
    if "pins" in args:
        edits["pins"]=sorted({k for k in args["pins"] if k in store.AVAILABLE|play_plans.MODS|{"dlss5-swapper"} or re.fullmatch("local-[a-zA-Z0-9_-]{1,80}",k)})
    if "group" in args:
        name=str(args["group"]).strip()
        if not name or len(name)>28 or name in ("constructor","prototype","__proto__"):raise ValueError("请输入简短的组合名称。")
        groups=storage.settings(paths).get("groups",{})
        if args.get("remove"):groups.pop(name,None)
        else:groups[name]=sorted({k for k in args["enabled"] if k in play_plans.MODS or k.startswith("local-")})
        edits["groups"]=groups
    update_json(storage.user_options(paths),edits)
    return storage.settings(paths)


def run(app,args):
    op=args.get("op")
    paths=app.paths
    if op=="prefs":return dict(**storage.settings(paths),suggest=available(paths))
    if op=="options":return preference(paths,args)
    if op=="storage":return storage.extras(paths)
    if op=="updateImpact":
        if args.get("id")!=app.runtime.package_id(app.runtime.selected_engine):
            return []
        return [m["name"] for m in app.mods_view(catalog=False)["items"] if m.get("enabled")]
    if op=="report":return insights.report(app)
    if op=="keyCards":return insights.keys(app)
    if op=="detect":return detect(args["path"])
    if op=="room":return activities.room(app,args)
    if op=="daily":return activities.run_daily(app)
    if op=="rules":return delivery.content(paths)
    if op=="catalog":return catalog(app)
    if op=="checkCombo":return switch_mods(app,args,True)
    if op=="locks":
        rows=app.components.status()["items"]
        known={v["id"] for v in rows}
        rows+=[m for m in app.mods_view()["items"] if m["id"] in (play_plans.MODS|{"dlss5-swapper"})-known]
        for key in storage.settings(paths).get("pins",[]):
            if key not in {r["id"] for r in rows}:
                rows.append(dict(id=key,name=store.NAMES.get(key,key),version="当前不可用"))
        return rows
    if op=="exportKeys":
        return app.plans._write_export(play_plans.validate(app.plans.capture("我的键鼠",{"keyboard"})),Path(args["path"]))
    if op=="compactKeys":
        from .extension_keys import resolve
        from .runtime import _operation,game_running
        with _operation(paths.local):
            if game_running():raise ValueError("请先退出游戏。")
            changes=resolve(paths,preview=not args.get("apply"),compact=True)
            if args.get("apply"):update_json(storage.user_options(paths),dict(compact=True))
            return changes
    if op=="keyPreview":
        plan=args.get("plan") or play_plans.read_plan(Path(args["path"]))
        if tuple(app._scope())!=(plan["engine"],plan["variant"]):raise ValueError("当前内核与该键位方案不一致。")
        plan=play_plans.validate(plan)
        return dict(changes=app.plans._changes(plan,{"keyboard"})["keyboard"],layout=plan["layout"])
    if op=="load" and not args.get("apply"):return storage.import_profile(app,args)
    app.sessions.check_idle()
    app.first_run.assert_ready()
    reason=app.update_prompt_blocker()
    if reason:raise ValueError(reason)
    if op=="picture":
        plans=delivery.content(paths).get("graphics",[])
        plan=next((p for p in plans if p==args.get("plan")),None)
        if not plan or tuple(app._scope())!=(plan["engine"],plan["variant"]):
            raise ValueError("请刷新或选择适用于本机的画质方案。")
        key=app.plans.store(play_plans.validate(plan))["id"]
        app.plans.apply(dict(id=key,parts=["graphics"]))
        return True
    if op=="branch":return storage.branch(app,args["name"],bool(args.get("create")))
    if op=="move":return storage.relocate(app,args["path"])
    if op=="save":return storage.export_profile(app,args)
    if op=="load":return storage.import_profile(app,args)
    if op=="combo":return switch_mods(app,args)
    if op=="mirror":
        key=storage.settings(paths).get("normal")
        if not key or not re.fullmatch(r"(manual|auto)-\d{8}T\d{12}Z-[0-9a-f]{12}",key):raise ValueError("还没有自动备份。")
        storage.copy_backup(paths,key)
        update_json(storage.user_options(paths),dict(warning=""))
        return True
    if op=="accept":
        snapshot=storage.library._tree(paths.saves)
        if not snapshot[0] or not storage.healthy(paths,snapshot,True):raise ValueError("当前存档不完整。")
        info=app.library.create_backup("确认当前进度")
        storage.checkpoint(paths,info["backupId"],snapshot)
        return True
    raise ValueError("无效的玩家工具。")

