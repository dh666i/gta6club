"""Versioned story packages. Only the built-in layouts may choose destinations."""
from . import mod_scope, estate_packs as estates
ESTATES = estates.DETAILS
from . import component_store as store, component_sources as sources, optional_assets, radio_tools, work_input
from .story_assets import PACKS as ORIGINAL, LEGACY_087, LEGACY_088
from .story_extra_assets import EXTRA_PACKS
PACKS={**ORIGINAL,**EXTRA_PACKS}
PET_082={'asset': 'Club-companion-pets-1.0.4.zip', 'bytes': 265175, 'inventory': '5ba4b87f95908969e41198c4148d57ef12bd2a6ba74a7c18e06761d622045d4a', 'sha256': '4c3032f79075b34923f4ca92932c32af8fb54f532d1d9e718369aef152766468', 'version': '1.0.4'}
CATALOG_FLOOR=6
from .paths import read_json,atomic_bytes
from .settings import _commit,_bytes
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile
import base64,re,threading

DETAILS={
 "street-scene":("Street Scene · 街头约赛","停车鸣笛挑战对手，在手机查看车聚。声望随剧情存档保存。"),
 "help-me":("Help Me! · 电话救援","用游戏手机的 911 呼叫救护车、消防、警察和拖车。"),
 "vice-jobs":("ViceJobs · 多职业兼职","驾驶救护车、出租车或直升机接单，支持贵宾接送。"),
 "taxi-leonida":("Taxi Leonida · 出租车生涯","开出租车载客，连续完成订单可拿额外小费。"),
 "pool-plus":("Pool+ · 俯视台球","瞄球时切换俯视镜头，也可以挑战九球。"),
 "garage-lens":("Garage Lens · 购车预览","在手机车行选中车辆查看实车图片。测试版。"),
 "club-gps":("地图导航","进入单机后，在 Club 互动地图选地点并点「游戏导航」。任务中暂停。"),
 "patrol-next":("Leonida Patrol · 新版巡警","警局附近按 Alt+U 上班，Alt+Y 接警，Alt+E 拦车。部分内容为英文。"),
 "vicenet-next":("ViceNET · 新版 AI 路人","按 F3 对话，按住 N 说话。内含中文语音识别，需先配置对话模型。在线模型会收到游戏情境，可能收费。"),
}
EXTRA={
 "emote-wheel":("Emote Wheel · 全民尬舞","按住 Z，用 1–8 选舞步，松开开始，X 停止。Club 版使用游戏自带舞步。"),
 "web-shooters":("Web Shooters · 蛛丝发射器","Alt+J 开关，朝建筑按住左键摆荡，松开飞出。Alt+K 切换镜头。Club 版使用简化蛛丝。"),
 "web-powers":("Web Powers · 蛛丝超能力","同时开启蛛丝发射器。Alt+J 装备，Alt+N 切换能力，右键瞄准后左键使用。"),
 "companion-pets":("Companion Pets · 宠物伙伴","Alt+O 打开宠物菜单，小键盘 0 召回或遣散，1–9 发指令。"),
 "fight-club":("Club 拳赛 · 街头对决","自由活动时步行到空地，按 Alt+H 开始一对一徒手挑战，再按一次退出。"),
 "vice-wars":("Vice Wars · 帮派争霸","按 Delete 打开帮派菜单，招募成员，争夺街区。"),
 "sorry-officer":("Sorry Officer · 交警执法","驾驶时注意限速和红灯，遇到巡警示意请靠边停车。"),
}
DETAILS.update(EXTRA)
DETAILS.update(ESTATES)
SHORTCUTS={"patrol-next":["Alt+U","Alt+Y","Alt+E"],"pool-plus":["B"],"emote-wheel":["Z","X"],
           "web-shooters":["Alt+J","Alt+K"],"web-powers":["Alt+N"],"companion-pets":["Alt+O","Num0"],
           "fight-club":["Alt+H"],"vice-wars":["Delete"]}
DEPS={k:[] if k in ("vice-jobs","companion-pets") else ["vise-core"] for k in DETAILS}
SHORTCUTS.update({"homestead": ["H"], "rent-mod": ["Shift+F3"]})
DEPS.update(estates.DEPS)
DEPS["patrol-next"].append("vise-menu")
DEPS["web-powers"].append("web-shooters")
CONFLICTS=({"street-scene","vice-jobs"},{"taxi-leonida","vice-jobs"},{"street-scene","taxi-leonida"},
           {"patrol-next","help-me"},{"patrol-next","leonida-patrol"},{"vicenet-next","vicenet"},
           {"that-rv-life","leonida-undead"},{"vice-jobs","leonida-undead"},{"patrol-next","florinida-fr"})
INDEX="club-story-v2.json"
SCOPE=("larp","nvidia")
_lock=threading.RLock()


def verify(data,public=sources.PUBLIC_KEY,*,legacy=False):
    from nacl.signing import VerifyKey
    from nacl.exceptions import BadSignatureError
    try:
        body=data["signed"]
        VerifyKey(bytes.fromhex(public)).verify(store.canonical(body),base64.b64decode(data["signature"],validate=True))
        if body["schema"]!=1 or type(body["sequence"])!=int or body["sequence"]<1:raise ValueError
        if set(body["packs"])!=set(PACKS) and not (legacy and set(body["packs"])==set(ORIGINAL)):raise ValueError
        for k,row in body["packs"].items():
            if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}",row["version"]):raise ValueError
            if not re.fullmatch(r"Club-[a-z0-9.-]{1,100}\.zip",row["asset"]):raise ValueError
            for field in ("inventory","sha256"):
                if not re.fullmatch("[a-f0-9]{64}",row[field]):raise ValueError
            if type(row["bytes"])!=int or not 0<row["bytes"]<=256<<20:raise ValueError
            if row.get("scope","larp-nvidia")!="larp-nvidia":raise ValueError
            for key in ("requires","conflicts"):
                values=row.get(key,[])
                if not isinstance(values,list) or any(v not in PACKS or v==k for v in values):raise ValueError
            if row.get("hold") and not isinstance(row["hold"],str):raise ValueError
        return body
    except (BadSignatureError,TypeError,ValueError,KeyError,AttributeError) as exc:
        raise ValueError("玩法清单未通过校验。") from exc


def cache(paths):
    return store.safe_location(paths.local/"components"/INDEX)


def current(paths):
    try:
        data = read_json(cache(paths), {})
        if data:
            body=verify(data)
            if body["sequence"]>=CATALOG_FLOOR:return dict(body, packs={**body["packs"], **estates.PACKS})
        return dict(sequence=0, packs={**PACKS, **estates.PACKS})
    except (OSError, ValueError):
        return dict(sequence=0, packs={**PACKS, **estates.PACKS})


def check(paths):
    for channel in sources.publishers(paths):
        if channel.provider.lower()!="cnb":continue
        data=channel.json(sources.publisher_location(channel,INDEX))
        body=verify(data)
        with _lock:
            if body["sequence"]>=CATALOG_FLOOR and body["sequence"]>current(paths)["sequence"]:atomic_bytes(cache(paths),store.canonical(data))
        return


def record(paths):
    return mod_scope.record(paths, paths.local/"mod-library"/"story-v1.json")


def selected(paths):
    return set(read_json(record(paths),{}).get("enabled",[])) & DETAILS.keys()


def owned_mod_files(paths):
    """Avoid showing managed native files a second time under manual mods."""
    state=read_json(record(paths),{})
    managed=state.get("managed",{})
    if not managed:return {}
    table=_installed_table(state)
    if not state.get("catalog") and state.get("versions",{}).get("companion-pets")=="1.0.4":
        table={**table,"companion-pets":PET_082}
    files={}
    for k,inventory in state.get("inventory",{}).items():
        if k not in table or sha256(store.canonical(inventory)).hexdigest()!=table[k]["inventory"]:
            continue
        for name,digest in inventory.items():
            if name.startswith("jobs/") and name.lower().endswith((".dll",".asi")) and managed.get(name)==digest:
                files[_target(paths,name)]=digest
    return files


def resolve(ids,table):
    table={**estates.PACKS, **table}
    result=[]
    def add(k,stack):
        if k in stack:raise ValueError("组件依赖形成循环。")
        if k in result:return
        row=table[k]
        if row.get("hold"):raise ValueError(str(row["hold"])[:160])
        for key in DEPS.get(k,[])+row.get("requires",[]):add(key,stack|{k})
        result.append(k)
    for k in sorted(ids):
        add(k,set())
    for group in CONFLICTS:
        if len(group.intersection(result))>1:
            names = [DETAILS.get(n,(n,))[0].split(" · ")[-1] for n in sorted(group.intersection(result))]
            raise ValueError("、".join(names)+"会同时响应，请先关闭其中一个。")
    if any(set(table[k].get("conflicts",[])).intersection(result) for k in result):
        raise ValueError("扩展版本不兼容，请单独开启。")
    return result


def archive(paths,k,row,install=False,report=None):
    if k in estates.SOURCES:
        return estates.archive(paths, k, install, report)
    pkg=optional_assets.package(row["asset"],row["bytes"],row["sha256"])
    return optional_assets.archive_file(paths,"runtime/Extensions/story/"+row["asset"],pkg,install=install,report=report)


def _receipt(paths):
    return store.safe_location(paths.local/"mod-library"/"story-downloads.json")


def _remember(paths,table,keys):
    with _lock:
        receipts=read_json(_receipt(paths),{})
        if not isinstance(receipts,dict):receipts={}
        receipts.update({k:table[k]["version"] for k in keys})
        atomic_bytes(_receipt(paths),store.canonical(receipts))


def update(paths,ident):
    if ident not in DETAILS:raise ValueError("请选择玩法。")
    if ident in selected(paths):
        change(paths,ident,True,upgrade=True)
    else:
        download(paths,ident)


def _newer(now,old):
    def order(value):
        match=re.fullmatch(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:-(rc|beta)\.(\d{1,5}))?",value) if isinstance(value,str) else None
        if match:
            return (*map(int,match.groups()[:3]),{None:2,"rc":1,"beta":0}[match[4]],int(match[5] or 0))
    a,b=order(now),order(old)
    return bool(a and b and a>b)


def download(paths,ident,report=None):
    if ident not in DETAILS:raise ValueError("请选择玩法。")
    table=current(paths)["packs"]
    needed=resolve({ident},table)
    missing = [k for k in needed if not store.matches(archive(paths,k,table[k]),table[k])]
    total = sum(table[k]["bytes"] for k in missing)
    done = 0
    for k in missing:
        def progress(phase, received, size, provider):
            report(phase, done + received, total, provider)
        archive(paths,k,table[k],True,progress if report else None)
        done += table[k]["bytes"]
    _remember(paths,table,needed)


def bindings(key,version=None):
    if key=="companion-pets" and version=="1.0.4":return ["F6","Num0"]
    return SHORTCUTS.get(key,[])


def active_bindings(paths):
    state=read_json(record(paths),{})
    return {key:bindings(key,state.get("versions",{}).get(key)) for key in state.get("enabled",[]) if key in DETAILS}


def items(paths):
    state=read_json(record(paths),{})
    table=current(paths)["packs"]
    active=selected(paths)
    receipts=read_json(_receipt(paths),{})
    if not isinstance(receipts,dict):receipts={}
    ready={}
    for k,v in table.items():
        try:
            ready[k]=store.matches(archive(paths,k,v),v)
        except OSError:
            # A cache file can move or be locked mid-scan. Installation always verifies it again.
            ready[k]=False
    for key,(name,hint) in DETAILS.items():
        try:
            needed=resolve({key},table)
        except ValueError as e:
            if key not in active:continue
            hint=str(e)
            needed=[key]
        missing=sum(table[n]["bytes"] for n in needed if not ready[n])
        enabled=key in active
        versions=state.get("versions",{}) if enabled else receipts
        previous=versions.get(key)
        if key == "homestead" and missing:
            hint += " 由作者站点下载。"
        if not enabled and ready[key]:previous=None
        upgrade=bool(enabled or previous or ready[key]) and any(
            (enabled or not ready[n]) and _newer(table[n]["version"],versions.get(n)) for n in needed)
        if not enabled and not upgrade:previous=None
        if key=="companion-pets" and previous=="1.0.4":
            hint="当前按 F6 打开宠物菜单，更新后改用 Alt+O，避免与释放鼠标冲突。"
        hotkey = None
        if key == "vice-jobs" and enabled:
            from .extension_keys import jobs_key
            hotkey = jobs_key(paths)
            hint = f"{hotkey} 打开职业菜单。"+hint
        def label(v):
            return "v0.7.4.2" if key == "vice-jobs" and v == "0.7.42" else "v"+v
        yield dict(id=key,name=name,description=hint,guide=hint,hotkey=hotkey,available=True,version=label(previous or table[key]["version"]),
                   enabled=enabled,installed=enabled or upgrade or not missing,canToggle=True,pinnedDownload=True,downloadBytes=missing,
                   storyPack=True,canRevert=enabled and "rollback" in state,update=upgrade,latest=label(table[key]["version"]),
                   shortcuts=bindings(key,previous or table[key]["version"]))


def read_files(path,row):
    if not store.matches(path,row):raise ValueError("玩法包不完整，请重新下载。")
    result={}
    with ZipFile(path) as z:
        if len(z.infolist())>3500 or sum(i.file_size for i in z.infolist())>320<<20:raise ValueError("玩法包过大。")
        seen=set()
        for i in z.infolist():
            n=i.filename
            if not store.safe_path(n) or n.lower() in seen:raise ValueError("玩法包路径异常。")
            result[n]=z.read(i)
            seen.add(n.lower())
    if sha256(store.canonical({n:sha256(b).hexdigest() for n,b in result.items()})).hexdigest()!=row["inventory"]:
        raise ValueError("玩法文件清单不匹配。")
    return result


def _target(paths,n):
    if not store.safe_path(n):raise ValueError("玩法记录路径异常。")
    if n.startswith("jobs/"):
        return store.safe_location(radio_tools._target(paths)/n[5:])
    return store.safe_location(mod_scope.home(paths)/"bin"/n)


def uses_vise(keys):
    return any("vise-core" in DEPS.get(k,()) for k in keys)


def _recorded_table(data):
    signed = verify(data,legacy=True)["packs"] if data else {}
    return {**PACKS, **signed, **estates.PACKS}


def _installed_table(state):
    """Recognize previous built-in inventories even when the user never fetched a catalog."""
    table = _recorded_table(state.get("catalog"))
    for key, row in (*LEGACY_087.items(), *LEGACY_088.items()):
        if key not in estates.PACKS and state.get("catalog"):
            continue
        known = state.get("inventory", {}).get(key)
        if known and sha256(store.canonical(known)).hexdigest() == row["inventory"]:
            table[key] = row
    return table


def apply(paths,wanted,*,upgrade=False,rollback=False):
    from . import vise,club_addons,florinida
    file=record(paths)
    old=_bytes(file)
    state=read_json(file,{})
    previous=set(state.get("enabled",[]))
    if wanted-previous and paths.selected_engine=="vodka":
        from .health import identity
        if paths.game_dir:
            version=identity(paths.game_dir).get("version")
            if version and version!="1.0.2.1":
                raise ValueError("此玩法适用于游戏 1.0.2.1，请先核对游戏版本。")
    if not wanted<=DETAILS.keys():raise ValueError("未知玩法。")
    if "web-powers" in wanted and "web-shooters" not in wanted:
        raise ValueError("请先关闭蛛丝超能力，再关闭蛛丝发射器。")
    if uses_vise(wanted-previous) and vise.selected(paths):
        raise ValueError("请先关闭旧版巡警、换装、加特林和 AI 路人，再开启新版 VISE 玩法。")
    if estates.HOST_USERS.intersection(wanted-previous) and club_addons.enabled(paths):
        raise ValueError("请先关闭丧尸生存。")
    if estates.HOST_USERS.intersection(wanted-previous):
        # A second copy in another loader directory would make load order ambiguous.
        hosts = [folder for folder in radio_tools._folders(paths)
                 if store.ordinary(store.safe_location(folder/work_input.HOST))]
        if len(hosts)>1:
            raise ValueError("检测到多份 ViceHook，请先移出重复安装的运行库。")
    if "patrol-next" in wanted-previous and florinida.enabled(paths):raise ValueError("请先关闭 Florinida FR。")
    active=state.get("catalog")
    previous_table=_installed_table(state)
    if not active and state.get("versions",{}).get("companion-pets")=="1.0.4":
        previous_table={**previous_table,"companion-pets":PET_082}
    target = active
    if rollback:
        target = state.get("rollback")
    elif upgrade or not previous or wanted-previous:
        target = read_json(cache(paths), {}) if current(paths)["sequence"] >= CATALOG_FLOOR else {}
    table=previous_table if wanted<previous and not (rollback or upgrade) else _recorded_table(target)
    keys=resolve(wanted,table)
    prev=state.get("managed",{})
    inventory={}
    payload={}
    # Changing a different switch should not re-extract 80 MB of artwork.
    # Only reuse a pinned inventory already accounted for by the previous transaction.
    for k in keys:
        row=table[k]
        # Keep original artwork when an unchanged registry is already installed.
        if (k in estates.PACKS and k in previous and k in LEGACY_087
                and previous_table[k] == LEGACY_087[k] and previous_table[k]["version"] == row["version"]):
            inventory[k]=state["inventory"][k]
            continue
        frozen=state.get("inventory",{}).get(k,{})
        reuse = wanted<previous or (k in estates.PACKS and k not in wanted-previous
                                   and k != "rv-runtime" and frozen and all(prev.get(n)==v for n,v in frozen.items()))
        if reuse and not upgrade and not rollback and sha256(store.canonical(frozen)).hexdigest()==row["inventory"]:
            inventory[k]=frozen
            continue
        if k in estates.PACKS and row != estates.PACKS[k]:
            raise ValueError("旧版资料不完整，请先更新该扩展。")
        path=archive(paths,k,row,True)
        assets=estates.unpack(k,path) if k in estates.PACKS else read_files(path,row)
        inventory[k]={n:sha256(data).hexdigest() for n,data in assets.items()}
        for n,data in assets.items():
            if n in payload and payload[n]!=data:raise ValueError("扩展文件冲突。"+n)
            payload[n]=data
    allowed={}
    for k,files in state.get("inventory",{}).items():
        if k not in previous_table or sha256(store.canonical(files)).hexdigest()!=previous_table[k]["inventory"]:
            raise ValueError("本地玩法记录校验失败，请保留原文件。")
        allowed.update(files)
    wanted_files={}
    for files in inventory.values():
        for n,digest in files.items():
            if wanted_files.setdefault(n,digest)!=digest:
                raise ValueError("扩展文件冲突。"+n)
    managed={}
    edits=[]
    bases = {}
    for n in sorted(set(prev)|set(wanted_files)):
        if n.startswith(("notice/","defaults/")):continue
        if n in prev and (n not in allowed or prev[n]!=allowed[n]):raise ValueError("原文件记录不匹配。")
        required=n in wanted_files
        if n in prev and required and n not in payload:
            managed[n]=prev[n]
            continue
        if not store.safe_path(n):raise ValueError("玩法记录路径异常。")
        mods=n.startswith("jobs/")
        if mods not in bases:
            bases[mods]=radio_tools._target(paths) if mods else mod_scope.home(paths)/"bin"
        path=store.safe_location(bases[mods]/(n[5:] if mods else n))
        if path.exists() and not store.ordinary(path):raise ValueError("目标位置不可写。")
        before=_bytes(path)
        digest=sha256(before).hexdigest() if before is not None else None
        mutable = n in ("jobs/scripts/rv-safehouse/rv_config.txt","jobs/scripts/rv-safehouse/rv_defaults.json","vise.ini","jobs/companion-pets.ini","jobs/breeds.json") or (n.lower().endswith((".ini",".json"))
                                      and n.startswith(("plugins/","scripts/")))
        if digest is not None and digest!=prev.get(n):
            if n=="jobs/ViceHook.dll" and digest==work_input.DIGESTS[work_input.HOST]:
                if required:
                    state["restoreHost"]=True
                else:continue
            elif mutable:continue
            elif not required:continue
            else:raise ValueError("检测到手动安装或已修改的文件，已保留。"+n)
        after=payload.get(n)
        if required:managed[n]=wanted_files[n]
        elif n=="jobs/ViceHook.dll" and (state.get("restoreHost") or "vice-wars" in wanted or radio_tools.radio_active(paths) or florinida.enabled(paths)):
            after=(paths.bundle/work_input.BUNDLE_FOLDER/work_input.HOST).read_bytes()
            if sha256(after).hexdigest()!=work_input.DIGESTS[work_input.HOST]:raise ValueError("原组件校验失败。")
        if before!=after:edits.append((path,before,after))
    if "vice-wars" in wanted-previous and "jobs/ViceHook.dll" not in wanted_files and "jobs/ViceHook.dll" not in prev:
        edits.extend(work_input.host_edits(paths, radio_tools._target(paths)))
    if "defaults/taxi.json" in payload:
        user=_target(paths,"scripts/.data/taxi-leonida-service.json")
        if not user.exists():edits.append((user,None,payload["defaults/taxi.json"]))
    edits.sort(key=lambda e:e[0].name=="xinput1_4.dll",reverse=not wanted)
    revised=dict(enabled=sorted(wanted),managed=managed,inventory=inventory,catalog=target,
                 restoreHost=state.get("restoreHost",False) and bool(estates.HOST_USERS.intersection(wanted)),
                 versions={k:table[k]["version"] for k in keys})
    if (upgrade or rollback) and previous and active!=target and active:
        revised["rollback"]=active
    elif "rollback" in state and previous==wanted:revised["rollback"]=state["rollback"]
    upgraded = {k for k in wanted & previous & estates.DETAILS.keys()
                if previous_table[k]["version"] != table[k]["version"]}
    revised["estateBackups"] = estates.backup(paths, state, wanted-previous, upgraded)
    edits.append((file,old,store.canonical(revised)))
    _commit(edits)


def change(paths,ident,enabled,*,upgrade=False,rollback=False):
    from .runtime import _operation,game_running
    if ident not in DETAILS or type(enabled)!=bool:raise ValueError("请选择玩法。")
    with _operation(paths.local),_lock:
        if game_running() or mod_scope.current(paths) not in mod_scope.SUPPORTED:
            raise ValueError("请退出游戏后在 VODKA 或 NVIDIA 版 LARP 中设置。")
        wanted=selected(paths)
        if rollback and "rollback" not in read_json(record(paths),{}):raise ValueError("没有可恢复的玩法版本。")
        if enabled and ident=="web-powers":wanted.add("web-shooters")
        if enabled:wanted.add(ident)
        else:wanted.discard(ident)
        apply(paths,wanted,upgrade=upgrade,rollback=rollback)
