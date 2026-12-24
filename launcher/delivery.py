"""Optional, data-only Club releases. Always verify complete bytes before committing."""
import base64
import hashlib
import json
import os
import struct
import tempfile
import time
from pathlib import Path
from . import component_sources as sources
from .component_store import canonical
from .continuity import digest,settings
from .paths import atomic_bytes,read_json

RULES="club-content-v1.json"
MAX=512*1024
def verified(envelope,key=None):
    from nacl.signing import VerifyKey
    from nacl.exceptions import BadSignatureError
    try:
        data=envelope["signed"]
        raw=canonical(data)
        VerifyKey(bytes.fromhex(key or sources.PUBLIC_KEY)).verify(raw,base64.b64decode(envelope["signature"],validate=True))
        if len(raw)>MAX or data.get("schema")!=1 or type(data.get("revision"))!=int or data["revision"]<1:
            raise ValueError
        if set(data)-{"schema","revision","lessons","challenges","advice","notes","bindings","issues","compatibility","graphics"}:
            raise ValueError
        for group in ("lessons","advice","notes","issues"):
            rows=data.get(group,{})
            if not isinstance(rows,dict) or any(not isinstance(v,str) or len(v)>320 for v in rows.values()):
                raise ValueError
        challenges=data.get("challenges",[])
        if not isinstance(challenges,list) or any(type(n)!=int or not 2<=n<=10 for n in challenges):
            raise ValueError
        from .play_plans import validate
        from .play_plans import MODS
        rules=data.get("compatibility",{})
        if not isinstance(rules,dict) or set(rules)-MODS:raise ValueError
        for k,rule in rules.items():
            if not isinstance(rule,dict) or set(rule)-{"conflicts","requires"}:raise ValueError
            for ids in rule.values():
                if not isinstance(ids,list) or set(ids)-MODS or k in ids:raise ValueError
        for plan in data.get("graphics",[]):
            if set(validate(plan))!={"name","engine","variant","format","graphics"}:raise ValueError
        for plan in data.get("bindings",[]):
            if set(validate(plan))!={"name","engine","variant","format","layout","keyboard"}:
                raise ValueError
        return data
    except (KeyError,TypeError,ValueError,BadSignatureError,AttributeError,RecursionError) as exc:
        raise ValueError("内容校验未通过，继续使用原有数据。") from exc


def content(paths):
    for suffix in ("",".previous"):
        try:
            file=paths.local/(RULES+suffix)
            if file.is_file() and file.stat().st_size<=MAX*2:
                return verified(read_json(file,{}))
        except (ValueError,OSError):
            pass
    return {}


def accept(paths,envelope):
    new=verified(envelope)
    if new["revision"]<=content(paths).get("revision",0):
        return
    path=paths.local/RULES
    if path.is_file():
        try:
            last=read_json(path,{})
            verified(last)
            atomic_bytes(path.with_suffix(".json.previous"),canonical(last))
        except ValueError:
            pass
    atomic_bytes(path,canonical(envelope))


def refresh(paths):
    try:
        for channel in sources.publishers(paths):
            if channel.provider=="CNB":
                accept(paths,channel.json(sources.publisher_location(channel,RULES)))
                return
    except Exception:
        # Optional content cannot prevent offline play.
        return


def sustained_load(owner,now,received):
    """Observe our own transfer rate, or sustained high disk use if counters are available."""
    before=getattr(owner,"_load_sample",None)
    owner._load_sample=now,received
    fast=bool(before and now>before[0] and (received-before[1])/(now-before[0])>=4*1048576)
    if os.name!="nt":return fast
    try:
        import ctypes
        pdh=ctypes.windll.pdh
        metric=getattr(owner,"_disk_metric",None)
        if metric is None:
            h,c=ctypes.c_void_p(),ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None,0,ctypes.byref(h)):return fast
            if pdh.PdhAddEnglishCounterW(h,r"\PhysicalDisk(_Total)\% Disk Time",0,ctypes.byref(c)):
                pdh.PdhCloseQuery(h)
                return fast
            owner._disk_metric=metric=(h,c)
        if pdh.PdhCollectQueryData(metric[0]):return fast
        class Reading(ctypes.Structure):
            _fields_=[("status",ctypes.c_ulong),("percent",ctypes.c_double)]
        reading=Reading()
        if not pdh.PdhGetFormattedCounterValue(metric[1],0x200,None,ctypes.byref(reading)) and reading.status in (0,1):
            return fast or reading.percent>=75
    except (OSError,AttributeError,ValueError):
        pass
    return fast


def close_counter(owner):
    if getattr(owner,"_disk_metric",None):
        import ctypes
        ctypes.windll.pdh.PdhCloseQuery(owner._disk_metric[0])
        owner._disk_metric=None
    owner._load_sample=None


def throttle(owner,received):
    now=time.monotonic()
    old=getattr(owner,"_bandwidth",None)
    if old is None or received<old[1] or now-old[3]>1:
        pref=settings(owner.paths)
        limit=pref.get("speed",0)
        if pref.get("priority",True) and read_json(owner.paths.local/"runtime-session.json",{}).get("status")=="running":
            if sustained_load(owner,now,received):
                owner._slow_until=now+5
            if getattr(owner,"_slow_until",0)>now:limit=min(2,limit or 2)
        else:close_counter(owner)
        old=(now,0 if not old or received<old[1] else old[1],limit,now)
    t,count,rate,at=old
    if rate and received>count:
        delay=(received-count)/(max(.5,rate)*1048576)-(now-t)
        if delay>0:
            time.sleep(min(delay,30))
    owner._bandwidth=(time.monotonic(),received,rate,at)


def split_pack(path,part_size):
    path=Path(path)
    if not 1<=part_size<=2<<30 or path.stat().st_size>3<<30:
        raise ValueError("分卷大小无效。")
    if path.stat().st_size>part_size*512:
        raise ValueError("分卷数量过多，请选择更大的单卷大小。")
    if path.stat().st_size<=part_size:
        return []
    names=[]
    meta=path.with_suffix(".clubparts")
    if meta.exists():
        raise ValueError("已存在同名分卷，请换一个文件名。")
    try:
        with path.open("rb") as src:
            while src.tell()<path.stat().st_size:
                out=meta.with_suffix(".clubpart%03d"%(len(names)+1))
                with out.open("xb") as f:
                    names.append(out)
                    remain=part_size
                    while remain:
                        chunk=src.read(min(1<<20,remain))
                        if not chunk:break
                        f.write(chunk)
                        remain-=len(chunk)
        atomic_bytes(meta,canonical(dict(format=1,sha256=digest(path),parts=[digest(p) for p in names])))
    except BaseException:
        for p in names:p.unlink(missing_ok=True)
        raise
    return [str(meta)]+[str(p) for p in names]


def reassemble(owner,meta):
    meta=Path(meta)
    if meta.suffix.lower().startswith(".clubpart"):
        meta=meta.with_suffix(".clubparts")
    if meta.stat().st_size>65536:raise ValueError("分卷清单过大。")
    info=read_json(meta,{})
    if info.get("format")!=1 or not 2<=len(info.get("parts",[]))<=512:
        raise ValueError("分卷清单损坏。")
    owner._joined=tempfile.TemporaryDirectory(prefix="club-import-")
    path=Path(owner._joined.name)/"joined.clubpack"
    with path.open("xb") as f:
        for i,expected in enumerate(info["parts"],1):
            src=meta.with_suffix(".clubpart%03d"%i)
            if not src.is_file() or f.tell()+src.stat().st_size>3<<30 or digest(src)!=expected:
                raise ValueError("第 %d 卷缺失或不完整，请重新获取。"%i)
            with src.open("rb") as source:
                for part in iter(lambda:source.read(1<<20),b""): f.write(part)
    if digest(path)!=info["sha256"]:raise ValueError("分卷合并校验失败。")
    return path


def delta(source,target,output,step=8192):
    old=Path(source).read_bytes()
    seen={old[i:i+step]:i for i in range(0,len(old),step)}
    # Find matching blocks even when a section of the embedded archive has moved.
    anchors={block[:24]:pos for block,pos in seen.items() if len(block)>=24}
    data=Path(target).read_bytes()
    i=literal=0
    with Path(output).open("wb") as dest:
        dest.write(b"ClubPatch1")
        def add(end):
            if end>literal:
                dest.write(struct.pack("<II",0xffffffff,end-literal)+data[literal:end])
        while i<len(data):
            pos=anchors.get(data[i:i+24])
            if pos is None or data[i:i+step]!=old[pos:pos+step]:
                i+=1
                continue
            add(i)
            length=min(step,len(data)-i)
            while i+length+step<=len(data) and data[i+length:i+length+step]==old[pos+length:pos+length+step]:
                length+=step
            dest.write(struct.pack("<II",pos,length))
            i+=length
            literal=i
        add(len(data))
    return dict(base=digest(Path(source)),sha256=digest(Path(output)),size=Path(output).stat().st_size)


def rebuild(old,patch,out,item):
    with old.open("rb") as base,patch.open("rb") as src,out.open("xb") as dest:
        if src.read(10)!=b"ClubPatch1":raise ValueError
        count=0
        while dest.tell()<item["size"]:
            count+=1
            pos,length=struct.unpack("<II",src.read(8))
            if not length or length+dest.tell()>item["size"] or count>100000:raise ValueError
            buf=src
            if pos!=0xffffffff:
                base.seek(pos)
                buf=base
            while length:
                data=buf.read(min(length,1<<20))
                if not data:raise ValueError
                dest.write(data)
                length-=len(data)
        if src.read(1):raise ValueError
    if digest(out)!=item["sha256"]:raise ValueError


def try_patch(owner,item,dest):
    spec=item.get("delta")
    if not spec or not owner.entry:return False
    patch=dest.with_suffix(".clubdelta")
    tmp=dest.with_suffix(".rebuilt")
    try:
        if digest(owner.entry)!=spec["base"] or spec["size"]>=item["size"]:return False
        if owner._source=="local":
            with (Path(item["url"]).parent/"Club.delta").open("rb") as f:owner._copy_download(f,spec,patch)
        else:
            from urllib.parse import urljoin
            channel,url=owner._routes[0]
            with channel.open(urljoin(url,"Club.delta"),"application/octet-stream") as f:owner._copy_download(f,spec,patch)
        rebuild(owner.entry,patch,tmp,item)
        os.replace(tmp,dest)
        return True
    except Exception:
        return False
    finally:
        for file in (patch,tmp):
            file.unlink(missing_ok=True)

