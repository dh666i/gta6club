"""Opt-in friend room presence, shared objectives and local daily routes."""
import hashlib
from datetime import datetime, timedelta, timezone
import json
import re
import time
import threading
from . import delivery

TAG=b"C6L1"
LOCK=threading.RLock()


def daily(rows, day,counts=None):
    day=day or datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    seed=hashlib.sha256(day.encode()).digest()
    size=(counts or [3,4,5])[seed[0]%len(counts or [3,4,5])]
    ids=sorted({r["id"] for r in rows},key=lambda k:hashlib.sha256(seed+k.encode()).digest())
    picks=ids[:size]
    title=["城市寻访","沿途打卡","周边探索"][seed[1]%3]
    index={row["id"]:row for row in rows}
    if title=="周边探索" and ids:
        first=index[ids[0]]
        if all(type(r.get("x")) in (float,int) and type(r.get("y")) in (float,int) for r in rows):
            picks=sorted(ids,key=lambda k:(index[k]["x"]-first["x"])**2+(index[k]["y"]-first["y"])**2)[:size]
    return dict(day=day,ids=picks,title=title)


def run_daily(app):
    return daily(app.world_map.catalog()["places"],None,delivery.content(app.paths).get("challenges"))


def brief(data):
    name=str(data.get("name","玩家")).strip()[:18]
    return dict(name=name if name and name.isprintable() else "玩家",ready=data.get("ready") is True,
                core=str(data.get("core",""))[:28],playing=data.get("playing") is True,
                protocol=str(data.get("protocol",""))[:14])


def shared(data):
    result={}
    for field in ("route","done","target","markers"):
        rows=data.get(field,[])
        if not isinstance(rows,list) or len(rows)>10 or not all(isinstance(x,str) and re.fullmatch(r"[\w.-]{1,68}",x) for x in rows):
            raise ValueError("请一次分享最多 10 个地图地点。")
        if rows:result[field]=rows
    point=data.get("point")
    if point is not None:
        if not isinstance(point,list) or len(point)!=2 or not all(type(x) in (float,int) and -100000<=x<=100000 for x in point):
            raise ValueError("地图标记超出范围。")
        result["point"]=[round(x,2) for x in point]
    return result


class Lobby:
    """Only connected, authenticated Club peers can exchange these small packets."""
    def __init__(self):
        self.peers={}
        self.local={}
        self.host=False
        self.goal={}
        self.start=0
        self.remote=[]
        self.last=0
        self.links=set()
        self.rtt=None

    def view(self):
        with LOCK:
            now=time.monotonic()
            rows=[self.local]+[v[1] for v in list(self.peers.values()) if now-v[0]<9] if self.host else self.remote
            return dict(host=self.host,rows=rows,me=self.local,shared=self.goal,start=self.start,
                        connected=self.host or now-self.last<9 and self.last>0,rtt=self.rtt)

    def change(self,args):
        with LOCK:
            if "name" in args:
                previous=self.local
                self.local=brief(args)
                if previous.get("core")==self.local["core"] and "ready" not in args:
                    self.local["ready"]=previous.get("ready",False)
            if "ready" in args:self.local["ready"]=bool(args["ready"])
            if "share" in args:
                proposal=shared(args["share"])
                if len(json.dumps(proposal,ensure_ascii=False).encode())>675:
                    raise ValueError("共享内容较长，请缩短路线后重试。")
                if self.host:self.goal=proposal
                else:self.proposal=proposal
            if args.get("start") and self.host:
                view=self.view()
                if not all(x.get("ready") and x.get("core")==self.local.get("core") and
                           x.get("protocol")==self.local.get("protocol") and "未安装" not in x.get("core","") for x in view["rows"]):
                    raise ValueError("请等待大家准备完成，并核对内核版本。")
                self.start+=1
            return self.view()

    def packet(self,peer):
        with LOCK:
            if self.host:
                msg=dict(rows=[brief(r) for r in self.view()["rows"][:8]],start=self.start,shared=self.goal,
                         echo=self.peers.get(peer,(0,{},0))[2])
            else:
                msg=dict(me=self.local,clock=time.monotonic(),share=getattr(self,"proposal",{}))
            raw=json.dumps(msg,ensure_ascii=False,separators=(",",":")).encode()
            if len(raw)>1090:
                if self.host and self.goal:
                    # Keep the roster responsive even for a large shared route.
                    if int(time.monotonic()*10)%3:
                        msg.pop("shared",None)
                    else:
                        msg.pop("rows",None)
                raw=json.dumps(msg,ensure_ascii=False,separators=(",",":")).encode()
            if len(raw)>1090:
                for r in msg.get("rows",[]):r["name"]=r["name"][:6]
                raw=json.dumps(msg,ensure_ascii=False,separators=(",",":")).encode()
            return TAG+raw

    def receive(self,peer,data):
        if len(data)>1150:return
        try:
            msg=json.loads(data[len(TAG):])
            with LOCK:
                now=time.monotonic()
                if self.host:
                    if not msg.get("me"):return
                    member=brief(msg["me"])
                    if msg.get("share"):
                        member["proposal"]=shared(msg["share"])
                    self.peers[peer]=(now,member,float(msg["clock"]))
                else:
                    if "rows" in msg:self.remote=[brief(row) for row in msg["rows"][:8]]
                    if "shared" in msg:self.goal=shared(msg["shared"])
                    self.start=int(msg["start"])
                    self.last=now
                    if 0<now-msg.get("echo",0)<12:self.rtt=round((now-msg["echo"])*1000)
        except (AttributeError,ValueError,KeyError,TypeError,OverflowError,RecursionError):
            pass


def room(app,args):
    lan=app.lan
    with lan.operation:
        if args.get("leave"):
            guest=getattr(lan,"waiting_link",None)
            if guest:guest.close()
            lan.waiting_link=None
            return {}
        link=lan.host_link or getattr(lan,"waiting_link",None) or lan.guest_link
        if args.get("invite") and not lan.host_link:
            from .friend_room import FriendLink
            if getattr(lan,"waiting_link",None):lan.waiting_link.close()
            lan.waiting_link=None
            link=FriendLink()
            try:
                link.wait_address=link.connect(args["invite"])
                link.wait_invite=args["invite"]
                lan.waiting_link=link
            except BaseException:
                link.close()
                raise
        if not link:return {}
        if args.get("code") and getattr(link,"wait_invite","")==str(args["code"]).split("~")[0]:
            link.display_code=args["code"]
        if args.get("name"):
            r=app.runtime.info()
            from .lan import VERSION
            args=dict(args,protocol=VERSION,core=r["engine"]+" "+str(r.get("coreVersion") or "未安装"),playing=r.get("running"))
        result=link.lobby.change(args)
        result["waiting"]=link is getattr(lan,"waiting_link",None)
        if result["waiting"]:result["code"]=getattr(link,"display_code","")
        return result

