"""Build reviewed Club extensions from local, unmodified upstream sources. Never runs an installer."""
import argparse, json, re, shutil, sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from launcher.component_store import canonical, safe_path
from launcher.story_assets import PACKS as BASE
SRC=ROOT/"tools/club_extras"


def substitute(txt,old,new):
    if old not in txt:raise ValueError("Unexpected template: "+old[:70])
    return txt.replace(old,new)


def wheel(src):
    dances=[
        ("拉丁摇摆","latin@low@male_a@average@idles@idle_med","idle_d"),
        ("拉丁踏步","latin@low@male_a@average@idles@idle_med","idle_e"),
        ("拉丁律动","latin@low@male_a@average@idles@idle_med","idle_f"),
        ("摇滚","rock@sexy@high@male_a@average@react_look@active_look","active_look_front"),
        ("街舞","hiphop@sexy@med@female_a@average@react_look@active_look","active_look_front"),
        ("电音","techno@low@female_a@average@react_look@active_look","active_look_front"),
        ("举手蹦迪","techno@handsinair@max@female_a@average@react_look@active_look","active_look_front"),
        ("慢摇","rock@sexy@low@male_a@average@react_look@active_look","active_look_front")]
    entries=[f'    {{slot={i}, name="{name}", caps="{name}", id="club{i}", dict="ambient@scenarios@stand@dance@{d}", '
             f'clips={{loop="{clip}"}}, ms={{loop=5000}}, music={{}}}},' for i,(name,d,clip) in enumerate(dances)]
    src=src[:src.index("local SHEET = 8")]+(SRC/"wheel_hud.luau").read_text(encoding="utf8")
    src=substitute(src,"--EMOTES--","\n".join(entries))
    src=substitute(src,'require("emotewheel_data")','{}')
    src=substitute(src,'vise.on_unload(function() endEmote', 'vise.on_unload(function() if W.open then call("MISC::SET_TIME_SCALE", "f32->", 1.0) end; endEmote')
    # Keep the D-pad left gesture free for the Web Powers wheel.
    src=substitute(src,'Open = "DPAD_LEFT"','Open = "NONE"')
    return src


def swing(src):
    src=src[:src.index("-- ---- sounds:")]+"""local S={}
local function sound() end
local function quiet() end
local function swingSound() end

"""+src[src.index("-- ---- animation ----"):]
    src=substitute(src,"--CARRIER--","prop_am_orn_clown_01b")
    src=substitute(src,"--FAN--","nil")
    src=substitute(src,'local obj = { phase = "wait"','local obj = { phase = "failed"')
    src=substitute(src,'local function firing()', '''local powersAim=false
pcall(vise.events.on, "webpowers.aim", function(on) powersAim=on==true end)
local function firing()
    if powersAim and W.mode~="swing" then return false end''')
    src=substitute(src,'end\n\n-- ---- web line for the HUD ----','''    pcall(vise.events.emit, "webswing.state", W.on)
end
pcall(vise.events.on, "webpowers.hello", function() pcall(vise.events.emit, "webswing.state", W.on) end)
pcall(vise.events.on, "webpowers.toggle", function() toggle() end)

-- ---- web line for the HUD ----''')
    for f,k in [("F8","J"),("F9","K")]:
        src=substitute(src,'vise.input.just_pressed("'+f+'")','(vise.input.is_key_down(0x12) and vise.input.just_pressed("'+k+'"))')
        src=src.replace(" "+f+" "," Alt+"+k+" ")
    return src


def powers(src):
    src=src[:src.index("local function sound(files, vol)")]+"local function sound() end\n"+src[src.index("local fxPack = false"):]
    src=substitute(src,'local pieces = { phase = "wait"','local pieces = { phase = "failed"')
    src=substitute(src,'vise.input.just_pressed("B")','(vise.input.is_key_down(0x12) and vise.input.just_pressed("N"))')
    src=src[:src.index("local FONT = ")]+ "local function font(px) return nil end\n"+src[src.index("local function text(x, y, s, px,"):]
    for a,b in {"WEB SHOT":"蛛丝射击","WEBS THEM TO THE SPOT":"将目标固定在原地","WEB PULL":"蛛丝拉拽",
                "HOLD R2 TO REEL IT IN":"按住左键拉近","GRAB & THROW":"抓取投掷","R2 AGAIN TO THROW":"再按左键投掷",
                "WEB LINK":"蛛丝连接","TETHER IT, THEN TIE IT":"依次选中两个目标","POWERS":"蛛丝能力",
                "IN HAND":"已装备","HOLD TO PULL TOGETHER":"按住拉近目标"}.items():
        src=src.replace('"'+a+'"','"'+b+'"')
    return src


def officer(src):
    for a,b in {"Driving a stolen car":"驾驶被盗车辆","PULL OVER":"请靠边停车",
          "This car is reported stolen. Pull over, stop, and do as the officer says.":"这辆车被报失，请靠边停车并配合检查。",
          "Police want you to stop. Pull over and wait.":"警察要求你靠边停车，请在原地等待。","WARNING":"警告",
          ". No fine this time.":"。本次免罚。","TICKET $":"罚单 $","Running a red light":"闯红灯",
          "Speeding: ":"超速 ","FREE TO GO":"可以离开","The officer lost you. You're free to go.":"警察跟丢了，你可以离开了。",
          "The police car never got to you. You're free to go.":"警车没有赶到，你可以离开了。",
          "GET OUT OF THE CAR":"请下车","Slowly. Leave the car and wait by it.":"慢慢下车，在车旁等候。"}.items():
        src=src.replace('"'+a+'"','"'+b+'"')
    return src.replace(' .. " in a " .. say_speed(worst_limit) .. " zone"', ' .. "，限速 " .. say_speed(worst_limit)')


def build(work,output,base):
    output.mkdir(parents=True,exist_ok=True)
    meta=json.loads((work/"meta.json").read_bytes())
    desc={}
    def read(ident):
        record=meta[ident]["assets"][0]
        path=work/record["name"]
        if "sha256:"+sha256(path.read_bytes()).hexdigest()!=record["digest"]:raise ValueError(path)
        return path

    def pack(k,version,files):
        if k!="fight-club":
            item=meta[k]
            origin="https://github.com/"+item["repo"]+" "+item["tag"]
            files["notice/"+k+"/origin.txt"]=(origin+"\n").encode()
            if k not in ("vice-wars","companion-pets"):
                files["notice/"+k+"/GPL-3.0.txt"]=gpl
                for n in list(files):
                    if n.endswith(".luau"):
                        files[n]=(f"-- Source: {origin}\n-- GPL-3.0. Club v0.8.2 adaptation, 2026-12. See enclosed notices.\n".encode()
                                  +files[n].removeprefix(b"\xef\xbb\xbf"))
        asset=f"Club-{k}-{version}.zip"
        target=output/asset
        with ZipFile(target,"w") as z:
            for n,b in sorted(files.items()):
                if not safe_path(n):raise ValueError(n)
                z.writestr(ZipInfo(n),b,compress_type=ZIP_DEFLATED)
        desc[k]=dict(asset=asset,version=version,bytes=target.stat().st_size,sha256=sha256(target.read_bytes()).hexdigest(),
                     inventory=sha256(canonical({n:sha256(b).hexdigest() for n,b in files.items()})).hexdigest())
        print(k,version,desc[k]["bytes"])

    def text(name):return (work/name).read_text(encoding="utf-8-sig")
    with ZipFile(read("web-powers")) as z:
        gpl=z.read("web_powers/LICENSE.txt")
        files={"scripts/web_powers.luau":powers(z.read("web_powers.luau").decode("utf-8-sig")).encode(),
               "scripts/web_powers_menu.luau":z.read("web_powers_menu.luau")}
        files.update({"notice/"+n:b for n in z.namelist() if n.endswith((".txt",".md",".patch")) for b in [z.read(n)]})
        pack("web-powers","1.1.0",files)
    for k,fn,src,dest in [("web-shooters",swing,"swing.in","web_swing.luau"),("emote-wheel",wheel,"wheel.in","emote_wheel.luau")]:
        pack(k,meta[k]["tag"],{"scripts/"+dest:fn(text(src)).encode()})
    pack("sorry-officer","1.3.1",{"scripts/sorryofficer.luau":officer(text(read("sorry-officer").name)).encode()})
    pack("fight-club","1.0.0",{"scripts/club_ring.luau":(SRC/"club_ring.luau").read_bytes()})
    for k,paths in [
        ("vice-wars",["mods/TurfWar.asi","mods/TurfWar/logo.png"]),
        ("companion-pets",["companion-pets.dll","companion-pets.ini","breeds.json"])]:
        with ZipFile(read(k)) as z:
            files={"jobs/"+n.removeprefix("mods/"):z.read(n) for n in paths}
            files.update({f"notice/{k}/"+n:z.read(n) for n in z.namelist() if n.startswith(("LICENSE","NOTICE","README"))})
        pack(k,meta[k]["tag"].removeprefix("v"),files)
    for row in BASE.values():
        name=row["asset"]
        if sha256((base/name).read_bytes()).hexdigest()!=row["sha256"]:raise ValueError(name)
        shutil.copyfile(base/name,output/name)
    (ROOT/"launcher/story_extra_assets.py").write_text("# Generated by tools/make_club_extras.py\nEXTRA_PACKS = "+json.dumps(
        desc,indent=4,sort_keys=True)+"\n",encoding="utf8")
    (work/"review.json").write_bytes(canonical(dict(schema=1,sequence=3,packs={**BASE,**desc})))

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("work",type=Path)
    cli.add_argument("--base",type=Path,default=ROOT/"releases/v0.8.0/components")
    cli.add_argument("--output",type=Path)
    opts=cli.parse_args()
    build(opts.work,opts.output or opts.work/"components",opts.base)
