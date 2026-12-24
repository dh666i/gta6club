"""Build the optional story packs from reviewed upstream releases."""
from pathlib import Path
from io import BytesIO
from hashlib import sha256
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import sys,json,re
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from launcher.component_store import canonical, safe_path

def make(w,out):
    out.mkdir(parents=True,exist_ok=True)
    specs={}
    def package(key,version,files):
        name="Club-"+key+"-"+version+".zip"
        dest=out/name
        assert len(files)==len(set(f.lower() for f in files))
        with ZipFile(dest,"w") as z:
            for n,b in sorted(files.items()):
                if not safe_path(n):raise ValueError(n)
                z.writestr(ZipInfo(n),b,compress_type=ZIP_DEFLATED)
        inventory={n:sha256(b).hexdigest() for n,b in files.items()}
        specs[key]=dict(version=version,asset=name,bytes=dest.stat().st_size,sha256=sha256(dest.read_bytes()).hexdigest(),
                        inventory=sha256(canonical(inventory)).hexdigest())
    def read(key,pattern,strip=False):
        with ZipFile(next((w/key).glob(pattern))) as z:
            return {(n.split("/",1)[1] if strip else n):z.read(n) for n in z.namelist() if not n.endswith("/")}
    def notice(key,files):
        return {"notice/"+key+"/"+n:b for n,b in files.items() if n.startswith(("licenses/","LICENSE","NOTICE","THIRD-PARTY","README"))}
    core=read("vise","VISE-*windows*.zip",True)
    shared={n:b for n,b in core.items() if n in ("vise_core.dll","vise.ini","xinput1_4.dll","plugins/vise-luau.asi") or n.startswith(("profiles/","scripts/lib/"))}
    shared.update(notice("vise",core))
    package("vise-core","0.9.1",shared)
    street=read("street","VISE-*.zip",True)
    package("street-scene","1.3.0",{**notice("street",street),**{n:b for n,b in street.items() if n.startswith("scripts/")}})
    for key,pat,ident,v in [("taxi","Taxi-*.zip","taxi-leonida","1.8.0"),("help","Help*.zip","help-me","1.1.0")]:
        entries=read(key,pat)
        files={("notice/"+key+"/" if n.startswith(("LICENSE","README","VISE-LICENSE")) else "scripts/")+n:b
               for n,b in entries.items() if not n.startswith(".data/")}
        if key=="taxi":
            script = "scripts/taxi-leonida-service.luau"
            files[script] = files[script].replace(b'local LANGUAGE_OVERRIDE="auto"', b'local LANGUAGE_OVERRIDE="zh-CN"')
            files["defaults/taxi.json"]=entries[".data/taxi-leonida-service.json"]
        package(ident,v,files)
    for key,pat,ident,v in [("pool","Pool*.zip","pool-plus","3.0.0"),("garage","Garage*manual*.zip","garage-lens","0.5.2")]:
        entries=read(key,pat)
        package(ident,v,{**notice(key,entries),**{n:b for n,b in entries.items() if n.startswith(("scripts/","plugins/"))}})
    package("club-gps","1.0.0",{"scripts/club_gps.luau":b"-- ClubGPS v1\n"})
    menu={n:b for n,b in core.items() if n=="plugins/vise-menu.asi" or n.startswith("plugins/locales/")}
    package("vise-menu","0.9.1",menu)
    patrol=w/"patrol/src"
    files={p.relative_to(patrol).as_posix():p.read_bytes() for base in ["scripts","plugins"] for p in (patrol/base).rglob("*") if p.is_file()}
    for n in ["plugins/leonida_native.asi","plugins/leonida_rs.asi","scripts/leonida_patrol.luau"]:
        assert n in files and len(files[n])>1024,n
    translations=json.loads((root/"tools/patrol_zh.json").read_text("utf8"))
    for n,data in files.items():
        if n.endswith(".luau"):
            text=data.decode("utf-8-sig").replace("Alt+P","Alt+U").replace("Alt+R","Alt+E")
            if isinstance(translations,dict):
                def trans(m):
                    t=translations.get(m[1])
                    if isinstance(t,str) and re.findall(r"%[.0-9]*[sdf]",m[1])==re.findall(r"%[.0-9]*[sdf]",t):
                        return json.dumps(t,ensure_ascii=False)
                    return m[0]
                text=re.sub(r'"([^"\\\n]+)"',trans,text)
            files[n]=text.encode()
    for name in ["LICENSE","README.md","mods.json"]:
        files["notice/patrol/"+name]=(patrol/name).read_bytes()
    package("patrol-next","1.1.9",files)
    vice=read("vice","ViceNet*.zip",True)
    package("vicenet-next","2.1.47",{**notice("vicenet",vice),**{n[4:]:b for n,b in vice.items() if n.startswith("bin/plugins/")}})
    installer=read("jobs","ViceJobs-*.zip",True)
    # Windows globs are case insensitive. The installer and the script bundle
    # differ only in letter case. Install only the reviewed nested game files.
    with ZipFile(BytesIO(installer["vicejobs-0.7.2.zip"])) as z:
        jobs = {n:z.read(n) for n in z.namelist() if not n.endswith("/")}
    if any(not n.startswith("scripts/vicejobs/") or not safe_path(n) for n in jobs):
        raise ValueError("职业包目录不正确。")
    jobs["scripts/vicejobs/main.lua"] = jobs["scripts/vicejobs/main.lua"].replace(
            b'  lang = "auto",', b'  lang = "zh-CN",', 1)
    if "scripts/vicejobs/lang_zh-CN.txt" not in jobs:
        raise ValueError("缺少多职业中文资源。")
    hook=read("","ViceHook-*-windows-x64.zip")
    files={"jobs/"+n:b for n,b in jobs.items()}
    files.update({"jobs/"+n[4:]:b for n,b in hook.items() if n in ["bin/ViceHook.dll","bin/ViceMenu.asi","bin/ViceLua.asi"]})
    files["jobs/ViceJobsBank.asi"]=installer["ViceJobsBank.asi"]
    files.update(notice("vicehook",hook))
    files.update(notice("vicejobs",installer))
    package("vice-jobs","0.7.2",files)
    (root/"launcher/story_assets.py").write_text("# Generated by tools/make_story_packs.py\nPACKS = "+repr(specs)+"\n",encoding="utf8")
    print([(k,v["bytes"]) for k,v in specs.items()])
    return specs
if __name__=="__main__":
    make(Path(sys.argv[1]),Path(sys.argv[2]))
