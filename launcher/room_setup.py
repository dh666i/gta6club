"""Room setup uses only local known components, never URLs supplied by an invite."""
import re
from . import component_store as store
from .friend_room import parse_invite
from .paths import read_json
from .player_tools import installation,write


def plan(app,request):
    parse_invite(request.get("invite"))
    engine=request.get("kernel")
    version=request.get("version")
    if engine not in ("larp","vodka") or engine not in app.paths.available_engines:
        return dict(reason="这台电脑暂不支持房主的内核，请让房主选择 LARP。")
    if not isinstance(version,str) or not re.fullmatch(r"[a-zA-Z0-9.+_-]{1,60}",version):
        return dict(reason="邀请中缺少内核版本，请让房主重新复制。")
    target=app.runtime._engine(engine)
    ident=target.get("packageId") or "larp"
    change=engine!=app.runtime.selected_engine
    item=store.choices(app.paths).get("items",{}).get(ident,{})
    result=dict(change=change,engine=engine,ident=ident,version=version)
    if not target["ready"] or target.get("version")!=version:
        if any(r["id"]==ident and r["version"]==version and r.get("hold")
               for r in app.components._catalog()["records"]):
            return dict(reason="房主的内核版本已暂停推荐，请让房主更新后重新邀请。")
        for token in [item.get("previous"),*item.get("history",[])]:
            if not token or token == store.BASE:
                continue
            try:
                if store.entry(app.paths, ident, token).get("version") != version:
                    continue
                store.entry(app.paths, ident, token, verify=True)
            except (OSError, ValueError, TypeError, KeyError):
                continue
            result.update(change=True,local=token)
            break
        else:
            offer=app.components.offer(ident)
            candidate=offer.get("candidate") or {}
            if candidate.get("version")!=version or offer.get("fallback"):
                return dict(reason="当前无法取得房主的内核版本，请双方更新内核后重试。")
            result.update(change=True,download=candidate["token"])
    result.update(message="使用 "+engine.upper()+" "+version+"。联机期间暂停 VISE 和丧尸模式，离开游戏后恢复原内核选择。手动安装的扩展请自行核对。")
    return result


def restore(app):
    file=app.paths.local/"room-restore.json"
    old=read_json(file,{})
    if not old:
        return
    if old.get("token"):
        app.components.select_installed_engine(old["ident"],old["token"])
    if old["engine"]!=app.runtime.selected_engine:
        if app.runtime._engine(old["engine"])["ready"]:
            app.runtime.select_engine(old["engine"])
        elif old["engine"] in app.paths.available_engines:
            from .paths import update_json
            update_json(app.paths.engine_config,dict(selected="larp",primary=old["engine"]))
    file.unlink(missing_ok=True)


def join(app,args):
    host=args.get("hostCore")
    if not host:
        return app.start_player(expected=args.get("engine"),lan_args=args)
    if not app.terms()["accepted"] or app.runtime.info()["running"]:
        raise ValueError("请确认组件使用许可并退出当前游戏。")
    app._scope(args.get("engine"))
    restore(app)
    spec=plan(app,dict(host,invite=args.get("invite")))
    if spec.get("reason"):
        raise ValueError(spec["reason"])
    if not spec["change"]:
        return app.start_player(expected=spec["engine"],lan_args=args)
    if not args.get("align"):
        raise ValueError("房间配置已变化，请重新确认。")
    ident,engine=spec["ident"],spec["engine"]
    item=store.choices(app.paths).get("items",{}).get(ident,{})
    previous=item.get("active",store.BASE) if app.runtime._engine(engine)["ready"] else None
    write(app.paths.local/"room-restore.json",dict(engine=app.runtime.selected_engine,ident=ident,token=previous))
    try:
        if spec.get("local"):
            app.components.select_installed_engine(ident,spec["local"])
        if spec.get("download"):
            app.components.start(ident,"install",spec["download"],wait=True)
        if engine!=app.runtime.selected_engine:
            app.runtime.select_engine(engine)
        if app.runtime._engine(engine)["version"]!=spec["version"]:
            raise ValueError("内核与邀请版本不一致，请重新确认。")
        needs=installation(app,engine)
        if any(d["short"] for d in needs["drives"]):
            raise ValueError("磁盘空间不足，请清理后重新加入。")
        for row in needs["items"]:
            if row["fallback"]:
                raise ValueError("请先确认可选组件版本。")
            app.components.start(row["id"],"install",row["candidate"]["token"],wait=True)
        return app.start_player(expected=engine,lan_args=args)
    except BaseException:
        restore(app)
        raise
