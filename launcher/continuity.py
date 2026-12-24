"""Player-owned data. Never replace a profile until the new copy verifies."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid
import zipfile

from .paths import Paths, read_json, update_json, atomic_bytes
from .player_tools import write
from . import library, component_store, play_plans


def digest(file):
    h = hashlib.sha256()
    with file.open("rb") as stream:
        for part in iter(lambda:stream.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def user_options(paths):
    return paths.local / "player-options.json"


def settings(paths):
    return read_json(user_options(paths), {})


def clean_destination(paths, directory):
    root = Path(directory)
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("请选择可用的本地目录。")
    root = root.resolve()
    for source in [paths.local,paths.saves,paths.cache_base,paths.game_dir,paths.bundle]:
        if source and (source.resolve() == root or source.resolve() in root.parents):
            raise ValueError("请选择游戏、程序和当前资料夹以外的目录。")
    return root


def extras(paths):
    prefs = settings(paths)
    selection = read_json(paths.local/"story-branches.json",{})
    return dict(folder=str(paths.local), after=prefs.get("after",False), mirror=prefs.get("mirror",""),
                warning=prefs.get("warning",""), last=prefs.get("normal",""),
                branches=selection.get("names",{}), current=selection.get("active","主线"))


def copy_backup(paths, identifier):
    other = settings(paths).get("mirror")
    if not other:
        return
    parent = clean_destination(paths,other)
    source = paths.backups/(identifier+".zip")
    dest = parent/("Club-"+identifier+".zip")
    if dest.exists() and digest(source)==digest(dest):
        return
    if dest.exists():
        raise ValueError("同名副本已存在，请检查备份盘。")
    temp = dest.with_suffix("."+uuid.uuid4().hex+".partial")
    try:
        shutil.copyfile(source,temp)
        if digest(temp)!=digest(source):
            raise ValueError("第二份备份校验失败，本机副本已保留。")
        temp.rename(dest)
    finally:
        temp.unlink(missing_ok=True)


def healthy(paths,snapshot,accept=False):
    files = snapshot[0]
    refs = read_json(user_options(paths),{})
    reason=""
    if not files and refs.get("normal"):
        reason="当前存档为空"
    elif any(not v[0] and re.search(r"/v\d+/0$",k) for k,v in files.items()):
        reason="存在空的进度文件"
    elif any(k in files and not files[k][0] for k in refs.get("nonempty",[])) and not accept:
        reason="原有存档文件变为空文件"
    elif refs.get("slots",0)>len(slots(files)) and not accept:
        reason="存档槽数量减少"
    elif refs.get("layout") and files and not slots(files):
        reason="未找到上次的存档结构"
    if reason:
        update_json(user_options(paths),{"warning":reason+"，已保留上次正常备份。请先检查存档。"})
        return False
    return True


def slots(files):
    return {f.split("/")[0] for f in files if re.search(r"/v\d+/0$", f)}


def checkpoint(paths,identifier,snapshot):
    count=len(slots(snapshot[0]))
    update_json(user_options(paths),dict(slots=count,layout=bool(count),normal=identifier,warning="",nonempty=[k for k,v in snapshot[0].items() if v[0]]))
    try:
        copy_backup(paths,identifier)
    except (ValueError,OSError):
        update_json(user_options(paths),dict(warning="本地备份已完成，第二份副本未写入。请检查备份盘后重试。"))


def after_exit(app):
    try:
        if settings(app.paths).get("after"):
            with library._operation_lock(app.paths.local):
                library._require_idle()
                app.library._checkpoint(after=True)
    except (ValueError,OSError,RuntimeError) as e:
        try:
            update_json(user_options(app.paths),dict(warning="退游备份未完成。"+str(e)[:90]))
        except (ValueError,OSError):
            pass


def branch(app, name, create):
    file=app.paths.local/"story-branches.json"
    state=read_json(file,{})
    names=state.setdefault("names",{})
    active=state.get("active","主线")
    if (not isinstance(name,str) or not name.strip() or len(name)>20 or not name.isprintable()
            or name==active or create==(name in names) or name in ("__proto__","constructor","prototype")):
        raise ValueError("分支名称重复或无效，请重新选择。")
    if not healthy(app.paths,library._tree(app.paths.saves)):
        raise ValueError("当前进度异常，请先在存档保护中确认。")
    source=app.library.create_backup("切换前 · "+active)["backupId"]
    names[active]=source
    write(file,state)
    if create:
        names[name]=source
    else:
        app.library.restore_backup(names[name])
    state["active"]=name
    write(file,state)
    checkpoint(app.paths,names[name],library._tree(app.paths.saves))
    return extras(app.paths)


class UnavailableStorage(ValueError):
    pass


def location(root):
    rec=read_json(root.local/"club-storage.json",{})
    if not rec:
        return root
    folder=Path(rec["path"])
    if (not folder.is_absolute() or not re.fullmatch("ClubData-[a-f0-9]{16}",folder.name)
            or not (folder/".club-data").is_file() or (folder/".club-data").read_text("ascii")!=folder.name):
        raise UnavailableStorage("暂时无法读取 Club 资料。请接回原磁盘后重试。\n"+str(folder))
    return Paths(folder/"library",root.bundle,folder)


def copy_set(folder):
    if not folder.exists():
        return {}
    if library._link(folder.lstat()):
        raise ValueError("目录包含外部链接，请先检查。")
    files={}
    def fail(e): raise e
    for root,dirs,names in os.walk(folder,onerror=fail):
        for name in dirs+names:
            path=Path(root)/name
            info=path.lstat()
            if library._link(info):
                raise ValueError("请先检查目录链接。"+str(path))
            if name not in dirs:
                files[path.relative_to(folder)]=(info.st_size,info.st_mtime_ns)
    return files


def relocate(app, parent):
    old=app.paths
    parent=clean_destination(old,parent)
    home=parent/("ClubData-"+uuid.uuid4().hex[:16])
    sources={name:old.local/name for name in ("library","backups","components","mod-library","career",
        "interactive-map","logs","reports","plans","offline-packages","extensions","performance-history","lan")}
    for name,source in (("library/cache",old.cache_base),("library/data",old.data_dir),
                        ("components/versions",component_store.base_dir(old))):
        if source.resolve()!=(old.local/name).resolve():
            if source.resolve() in home.parents or source==Path(source.anchor):
                raise ValueError("请检查自定义缓存和组件盘的位置。")
            if not source.is_dir():
                raise ValueError("原资料目录不可用，请先连接资料盘。"+str(source))
            sources[name]=source
    listing={dest:copy_set(src) for dest,src in sources.items()}
    needed=sum(v[0] for files in listing.values() for v in files.values())
    if shutil.disk_usage(parent).free<needed+64*1024**2:
        raise ValueError("所选磁盘空间不足，预计需要 %.2f GB。"%(needed/1024**3))
    home.mkdir()
    for name,src in sources.items():
        for rel in listing[name]:
            if any((Path(name)/rel).is_relative_to(other) for other in sources if other!=name and Path(other).is_relative_to(name)):
                continue
            target=home/name/rel
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src/rel,target)
            if digest(src/rel)!=digest(target):
                raise ValueError("资料校验未通过，仍使用原目录。")
    for src in old.local.glob("*.json"):
        if src.name in ("players.json","club-storage.json","component-disk.json","runtime-session.json"):
            continue
        if src.is_file() and not library._link(src.lstat()):
            atomic_bytes(home/src.name,src.read_bytes())
    for name,src in sources.items():
        if copy_set(src)!=listing[name]:
            raise ValueError("复制期间原文件有变化，仍使用原目录。")
    updated=Paths(home/"library",old.bundle,home)
    if old.game_dir:update_json(updated.config_json,dict(game_dir=str(old.game_dir)))
    update_json(updated.config_json,dict(cache_dir=str(updated.storage/"cache"),data_dir=str(updated.storage/"data"),
               cache_layout=dict(path=str(updated.storage/"cache"),engine=old.direct_cache_name(old.cache_base) or "collection")))
    (home/".club-data").write_text(home.name,"ascii")
    index=app.player_root
    state=read_json(index.local/"players.json",{})
    if state.get("active","default")!="default":
        index=Paths(None,index.bundle,index.local/"players"/state["active"])
    write(index.local/"club-storage.json",dict(path=str(home),previous=str(old.local)))
    return str(home)


def sections(args):
    selected=args.get("parts")
    if not isinstance(selected,list) or not selected or not set(selected)<=set("saves graphics keyboard mods map career".split()):
        raise ValueError("请勾选要迁移的内容。")
    return set(selected)


def export_profile(app,args):
    chosen=sections(args)
    dest=Path(args["path"])
    if not dest.is_absolute() or dest.suffix.lower()!=".clubmove":
        raise ValueError("请选择 .clubmove 文件。")
    entries={}
    plans=chosen & set(("graphics","keyboard","mods"))
    if plans:
        entries["profile"]=play_plans.validate(app.plans.capture("换机配置",plans))
    if "mods" in chosen:
        prefs=settings(app.paths)
        entries["extensionPreferences"]=dict(compact=bool(prefs.get("compact")),
            groups={k:sorted(set(v)&play_plans.MODS) for k,v in prefs.get("groups",{}).items()})
    if "map" in chosen:
        entries["map"]=dict(folders=args.get("folders",{}),route=app.world_map.route(),done=app.world_map.status()["done"])
    if "career" in chosen:
        entries["career"]=[read_json(x,{}) for x in (app.paths.local/"career").glob("*.json") if re.fullmatch("[0-9a-f]{24}",x.stem)]
    with tempfile.TemporaryDirectory(dir=dest.parent) as d:
        temp=Path(d)/"move.zip"
        with zipfile.ZipFile(temp,"w",allowZip64=True) as z:
            if "saves" in chosen:
                key=app.library.create_backup("换机之前")["backupId"]
                saved=app.paths.backups/(key+".zip")
                entries["saves"]=digest(saved)
                z.write(saved,"saves.zip")
            z.writestr("club.json",json.dumps(dict(version=1,parts=sorted(chosen),entries=entries),ensure_ascii=False))
        os.replace(temp,dest)
    return str(dest)


def import_profile(app,args):
    path=Path(args["path"])
    if path.suffix.lower()!=".clubmove" or not path.is_file():
        raise ValueError("请选择换机包。")
    with zipfile.ZipFile(path) as z:
        if z.getinfo("club.json").file_size>12<<20:
            raise ValueError("换机清单过大。")
        raw=json.loads(z.read("club.json"))
        if raw["version"]!=1:
            raise ValueError("换机包版本不兼容。")
        offered=sections(raw)
        if not args.get("apply"):
            return dict(parts=sorted(offered),path=str(path))
        chosen=sections(args)&offered
        data=raw["entries"]
        if not chosen:raise ValueError("请选择包内的内容。")
        parts=chosen&{"graphics","mods","keyboard"}
        if parts:
            plan=play_plans.validate(data["profile"])
            if not parts.issubset(plan):
                raise ValueError("换机包缺少选中的配置。")
        if "mods" in chosen:
            prefs=data.get("extensionPreferences",{})
            groups=prefs.get("groups",{})
            if not isinstance(groups,dict) or any(not k.strip() or len(k)>28 or not k.isprintable()
                    or k in ("constructor","prototype","__proto__") or not isinstance(ids,list)
                    or not set(ids)<=play_plans.MODS for k,ids in groups.items()):
                raise ValueError("扩展组合格式无效。")
        if "map" in chosen:
            from .world_map import validate_route
            m=data["map"]
            route=validate_route(m["route"])
            catalog=getattr(app.world_map,"_rows",None)
            if catalog and not set(route).issubset({row["id"] for row in catalog}):
                raise ValueError("地图中存在未知地点，请先更新地点库。")
            if not isinstance(m["folders"],dict) or not isinstance(m["done"],list):
                raise ValueError("地图进度无效。")
        if "career" in chosen:
            for row in data["career"]:
                if (not re.fullmatch(r"[a-f0-9]{24}",row["id"]) or not 0<row["seconds"]<=31536000
                        or not {"mode","engine"}.issubset(row)):
                    raise ValueError("生涯记录无效。")
                datetime.fromisoformat(row["start"])
        outputs=[]
        if "saves" in chosen:
            if z.getinfo("saves.zip").file_size>2<<30:
                raise ValueError("存档超过 2 GB。")
            with tempfile.TemporaryDirectory() as d:
                temp=Path(d)/"saves.zip"
                with z.open("saves.zip") as f,temp.open("wb") as out:
                    shutil.copyfileobj(f,out)
                if digest(temp)!=data["saves"]:
                    raise ValueError("存档校验失败。")
                key=app.transfer.import_zip(temp)["backupId"]
                app.library.restore_backup(key)
                checkpoint(app.paths,key,library._tree(app.paths.saves))
                outputs.append("存档已恢复")
        if "career" in chosen:
            for row in data["career"]:
                target=app.paths.local/"career"/(row["id"]+".json")
                if not target.exists():
                    write(target,{k:str(row[k])[:60] if k!="seconds" else int(row[k]) for k in ("id","start","seconds","mode","engine")})
            outputs.append("生涯记录已合并")
        folders=None
        if "map" in chosen:
            m=data["map"]
            folders={k:str(v)[:24] for k,v in m["folders"].items() if re.fullmatch(r"[\w.-]{1,100}",k)}
            app.world_map.set_route(m["route"])
            done={key:True for key in m["done"] if isinstance(key,str) and re.fullmatch(r"[\w.-]{1,100}",key)}
            path=app.world_map.folder/"progress.json"
            old=read_json(path,{}).get("manual",{})
            update_json(path,{"manual":dict(old,**done)})
            outputs.append("地图记录已合并")
        if "mods" in chosen and prefs:
            existing=settings(app.paths).get("groups",{})
            update_json(user_options(app.paths),dict(groups={**groups,**existing},compact=prefs.get("compact") is True))
        if parts:
            name=app.plans.store(plan)["id"]
            for part in sorted(parts):
                try:
                    if tuple(app._scope())!=(plan["engine"],plan["variant"]):
                        raise ValueError("内核或显卡不匹配")
                    app.plans.apply(dict(id=name,parts=[part]))
                    outputs.append({"graphics":"画质","keyboard":"键鼠","mods":"扩展开关"}[part]+"已恢复")
                except (ValueError,OSError,RuntimeError) as e:
                    outputs.append("设置已保存为方案，暂未应用。"+str(e))
        return dict(folders=folders,messages=outputs)

