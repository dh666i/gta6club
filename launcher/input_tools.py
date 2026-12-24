"""Portable key profiles and controller options for GTA 6 Club."""
import copy
import ctypes
from ctypes import wintypes
import json
import math
import os
import time
import uuid

from .settings import (Settings, _GLOBAL_LABELS, _MOUSE, _SCENES, _Ini, _bytes, _commit, _decode,
                       _json_bytes, _known, _mouse_value, _normal_keys, _profile_rows)


# These are the actual menu_style.ini keys and documented environment variables.
# Club's keyboard-first defaults apply until the user or the kernel saves a choice.
_OPTIONS = (
    ("controls", "输入模式", "mnk", "LARP_CONTROLS", (("mnk","键盘与鼠标"),("auto","自动识别"),("pad","手柄"))),
    ("prompts", "游戏内图标", "keys", "LARP_PROMPTS", (("keys","键鼠"),("auto","自动识别"),("xbox","Xbox"),("playstation","PlayStation"))),
    ("ds_triggers", "自适应扳机", "auto", "LARP_DS_TRIGGERS", (("auto","自动"),("1","开启"),("0","关闭"))),
    ("ds_trigger_strength", "扳机强度", "strong", "LARP_DS_TRIGGER_STRENGTH", (("strong","强"),("medium","中"),("weak","弱"),("off","关闭"))),
    ("ds_haptics", "USB 触觉反馈", "auto", "LARP_DS_HAPTICS", (("auto","自动"),("1","开启"),("0","关闭"))),
    ("haptics_gain", "震动强度", "8", "LARP_HAPTICS_GAIN_DB", tuple((str(n),str(n)+" dB") for n in (0,4,6,8,10,12,14))),
    ("ds_lightbar", "灯条", "dynamic", "LARP_DS_LIGHTBAR", (("dynamic","随游戏"),("off","关闭"),("blue","蓝"),("red","红"),
                                                           ("amber","琥珀"),("magenta","玫红"),("white","白"))),
    ("ds_touchpad", "触摸板", "auto", "LARP_DS_TOUCHPAD", (("auto","地图与游戏手势"),("map","仅地图手势"),
                                                        ("split","左右分区按压"),("0","关闭"))),
)
_CHOICES = {k: {value for value, label in opts} for k, label, default, env, opts in _OPTIONS}
_SHARE = "GTA6Club.keyboard/1"


def _menu_file(paths):
    return paths.shared_settings.with_name("menu_style.ini")


def _values(ini):
    return {key.lower(): match[4].strip().lower() for _, _, key, match in ini.entries()}


def input_environment(paths):
    values = _values(_Ini(_bytes(_menu_file(paths))))
    result = {}
    for key, label, default, env, opts in _OPTIONS:
        if key in ("controls","prompts"):
            result[env] = values.get(key) if values.get(key) in _CHOICES[key] else default
        elif values.get(key) in _CHOICES[key]:
            result[env] = values[key]
    return result


def _xinput_slots():
    if os.name != "nt":
        return None
    for library in ("xinput1_4", "xinput9_1_0"):
        try:
            dll = ctypes.WinDLL(library, use_last_error=True)
            break
        except OSError:
            continue
    else:
        return None
    class Gamepad(ctypes.Structure):
        _fields_ = [("buttons", wintypes.WORD), ("left_trigger", ctypes.c_ubyte), ("right_trigger", ctypes.c_ubyte),
                    ("left_x", ctypes.c_short), ("left_y", ctypes.c_short), ("right_x", ctypes.c_short),
                    ("right_y", ctypes.c_short)]
    class State(ctypes.Structure):
        _fields_ = [("packet",wintypes.DWORD),("gamepad",Gamepad)]
    read = dll.XInputGetState
    read.argtypes = (wintypes.DWORD, ctypes.POINTER(State))
    read.restype = wintypes.DWORD
    return [i+1 for i in range(4) if read(i,ctypes.byref(State())) == 0]


def _name(value):
    if not isinstance(value,str) or not value.strip() or len(value.strip())>80 or any(ord(ch)<32 for ch in value):
        raise ValueError("请为方案填写 1 至 80 个字符的名称。")
    return value.strip()


def _bindings_ini(bindings):
    # The portable bindings format and runtime controls format use distinct sensitivity units.
    lines=["# GTA 6 Club 键位方案", "Sensitivity = "+str(bindings.get("sensitivity",0.135))]
    walk=bindings.get("walk_key","")
    if walk:lines.append("WalkKey = "+walk)
    for r in bindings["entries"]:
        lines.append(r["action"]+" = "+r["keys"])
    lines.append("DriverDuckMode = "+bindings.get("driver_duck_mode","toggle"))
    groups={}
    for r in bindings.get("scene_rules",[]):
        groups.setdefault(r["scene"],[]).append(r["target"]+" = "+r["keys"])
    for scene,rows in groups.items():
        lines+=["","[scene."+scene+"]",*rows]
    return "\r\n".join(lines)+"\r\n"


def _import(code):
    if not isinstance(code,str) or not code.strip() or len(code)>256*1024:
        raise ValueError("请粘贴完整的键位方案。每份方案最多 256 KB。")
    text=code.lstrip("\ufeff").strip()
    extras={}
    try:
        if text.startswith("{"):
            data=json.loads(text)
            if isinstance(data,dict) and data.get("format")==_SHARE:
                profile=data.get("profile",{})
                mouse=profile.get("mouse",{}) if isinstance(profile,dict) else {}
                if not isinstance(mouse,dict):
                    raise ValueError("方案的鼠标设置无效。")
                extras={key:_mouse_value(key,str(value)) for key,value in mouse.items() if key in _MOUSE}
        else:
            doc=_Ini(text.encode("utf-8"))
            binds={"entries":[],"scene_rules":[]}
            is_larp=("", "keyboard_driving") in doc.values()
            for _,sec,key,match in doc.entries():
                value=match[4].strip()
                if _known(key) and (sec=="" or (sec.startswith("scene.") and sec[6:] in _SCENES)):
                    if sec:binds["scene_rules"].append({"scene":sec[6:],"target":key,"keys":value})
                    else:binds["entries"].append({"action":key,"label":_GLOBAL_LABELS.get(key,key),"keys":value})
                elif not sec and key.lower()=="sensitivity" and not is_larp:
                    binds["sensitivity"]=float(value)
                elif not sec and key.lower()=="walkkey":
                    binds["walk_key"]=_normal_keys(value)
                elif not sec and key.lower() in _MOUSE:
                    extras[key.lower()]=_mouse_value(key.lower(),value)
                elif not sec and key.lower()=="driverduckmode":
                    binds["driver_duck_mode"]=value.lower()
            if "sensitivity" in extras:
                binds["sensitivity"]=round(float(extras["sensitivity"])*0.135,6)
            if "walk" in extras:
                binds["walk_key"]="" if extras["walk"].lower()=="none" else extras["walk"]
            data={"name":"导入的键位方案","bindings":binds}
    except (ValueError, RecursionError):
        raise ValueError("无法读取这份方案。请复制完整的方案内容后再试。") from None
    if not isinstance(data,dict) or data.get("format",_SHARE)!=_SHARE:
        raise ValueError("不支持此键位方案格式。")
    obj=data.get("profile",data)
    if not isinstance(obj,dict) or not isinstance(obj.get("bindings"),dict):
        raise ValueError("单个方案需要包含 bindings 配置。")
    bindings=copy.deepcopy(obj["bindings"])
    rows,rules=bindings.get("entries"),bindings.get("scene_rules",[])
    if not isinstance(rows,list) or not rows or not isinstance(rules,list) or len(rows)+len(rules)>1000:
        raise ValueError("方案的全局按键或场景规则无效。")
    seen=set()
    try:
        for scene,key,row in _profile_rows(bindings):
            if (not isinstance(row,dict) or not isinstance(key,str) or not key or len(key)>80
                    or not isinstance(scene,str) or not scene or len(scene)>60
                    or not key.isascii() or not scene.isascii()
                    or any(not(c.isalnum() or c in "_+-") for c in key+scene) or (scene,key) in seen):
                raise ValueError("方案包含重复或无效的动作。")
            seen.add((scene,key))
            row["keys"]=_normal_keys(row.get("keys"))
            if scene=="global" and ("label" not in row or not isinstance(row["label"],str)):
                row["label"]=key
    except (KeyError,TypeError,AttributeError):
        raise ValueError("方案包含无效的按键条目。") from None
    val=bindings.get("sensitivity",0.135)
    if isinstance(val,bool) or not isinstance(val,(float,int)) or not math.isfinite(val) or not 0<val<=10:
        raise ValueError("方案灵敏度无效。")
    if bindings.get("driver_duck_mode","toggle") not in ("toggle","hold"):
        raise ValueError("车内低头模式无效。")
    _normal_keys(bindings.get("walk_key",""))
    return _name(obj.get("name","导入的键位方案")),bindings,extras


class InputTools:
    def __init__(self,paths):
        self.paths=paths
        self.settings=Settings(paths)

    def status(self):
        raw=_bytes(_menu_file(self.paths));values=_values(_Ini(raw))
        fields=[]
        for key,label,default,env,choices in _OPTIONS:
            value=values.get(key,default)
            fields.append({"key":key,"label":label,"value":value,
                           "options":[{"value":v,"label":l} for v,l in choices]})
        _,_,store,active,_=self.settings._files()
        return {"fields":fields,"slots":_xinput_slots(),"active":active["id"],
                "profiles":[{"id":v["id"],"name":v["name"],"readonly":bool(v.get("readonly"))}
                            for v in store["profiles"]]}

    def save_options(self,changes):
        if not isinstance(changes,dict) or any(k not in _CHOICES for k in changes):
            raise ValueError("未知的控制器设置。")
        path=_menu_file(self.paths);old=_bytes(path);ini=_Ini(old)
        for key,val in changes.items():
            if not isinstance(val,str) or val not in _CHOICES[key]:
                raise ValueError("控制器设置的取值不受本版本内核支持。")
            # Preserve the location and spelling of existing values, including
            # files placed into sections by the user. Unscoped keys also work in LARP.
            locations=[sec for _,sec,k,_ in ini.entries() if k.lower()==key]
            for section in dict.fromkeys(locations or [""]):
                ini.set(section,key,val)
        if changes:
            _commit([(path,old,ini.encode())])
        return self.status()

    def profiles_action(self,params):
        if not isinstance(params,dict):
            raise ValueError("键位方案操作无效。")
        method=params.get("action")
        raw,controls,store,active,ini=self.settings._files()
        previous_bindings=copy.deepcopy(active["bindings"])
        profile=next((p for p in store["profiles"] if p["id"]==params.get("id",active["id"])),None)
        if profile is None:
            raise ValueError("选中的键位方案已不存在，请刷新。")
        use_ini = profile is active
        extras={}
        if method in ("export","clone"):
            bindings=self.settings.effective_bindings(profile,ini) if use_ini else copy.deepcopy(profile["bindings"])
            if method=="export":
                text=ini if use_ini else self.settings._default_ini()
                self.settings._apply_profile(text,bindings)
                controls=text.values()
                mouse={key:controls[("",key)] for key in _MOUSE if ("",key) in controls}
                obj={"format":_SHARE,"profile":{"name":profile["name"],"bindings":bindings,"mouse":mouse}}
                return {"name":profile["name"],"code":json.dumps(obj,ensure_ascii=False,indent=2),
                        "text":_bindings_ini(bindings), "larpText":_decode(text.encode())[0]}
        official=next((p for p in store["profiles"] if p["id"]=="official"),None)
        new=profile
        apply=False
        if method in ("clone","import"):
            if method=="import":
                suggested,bindings,extras=_import(params.get("code"))
            else:
                suggested=profile["name"]+" 副本"
            new={"id":"custom-"+uuid.uuid4().hex,"source":"custom","readonly":False,
                 "name":_name(params.get("name") or suggested), "bindings":bindings}
            store["profiles"].append(new);apply=True
        elif method=="rename":
            if profile.get("readonly") or profile is official:
                raise ValueError("请先复制默认方案，再给你的副本命名。")
            profile["name"]=_name(params.get("name"))
        elif method=="delete":
            if profile.get("readonly") or profile is official:
                raise ValueError("默认方案需要保留。请选择你自己建立的方案。")
            if len(store["profiles"])==1:
                raise ValueError("至少需要保留一个键位方案。")
            store["profiles"].remove(profile)
            if use_ini:
                new=official or store["profiles"][0];apply=True
        elif method=="reset":
            if profile.get("readonly") or profile is official:
                raise ValueError("请选择需要重置的自定义方案。")
            if official is None:
                raise ValueError("找不到默认键位方案。")
            profile["bindings"]=copy.deepcopy(official["bindings"])
            apply=use_ini
        else:
            raise ValueError("未知的键位方案操作。")
        if method in ("clone","import","rename","reset"):
            new["updated_at"]=time.strftime("%Y-%m-%d %H:%M:%S")
        edits=[]
        if apply:
            self.settings._apply_profile(ini,new["bindings"],previous_bindings)
            for key,val in extras.items():
                ini.set("",key,val)
            store["active_profile_id"]=new["id"]
            edits.append((self.paths.controls,controls,ini.encode()))
        edits.append((self.paths.profiles,raw,_json_bytes(raw,store)))
        _commit(edits)
        return self.settings.keyboard()
