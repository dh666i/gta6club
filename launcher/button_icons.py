"""Generate the community prompt pack from the active Club keyboard mapping."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZipFile

from . import component_store as store
from .component_mirrors import release_assets
from .online_updates import sole_cnb
from .keycodes import held_vk
from .paths import atomic_bytes, read_json
from .settings import _bytes, _commit


TAG = "v0.8.11"
ART_REVISION = 2
_RENDERER = Path(__file__).resolve().parents[1] / "desktop/keycaps/ClubPromptArt.dll"
ASSET = "GTA-VI-Controller-Icons-v0.8.11-Windows-x64.zip"
ARCHIVE = {"bytes": 4398405, "sha256": "1940c962394049ecb85ee4cd7a93441e8bb074bd4a9d94f40cf64127f6fd2598"}
SOURCE = "https://github.com/thyaguster/gta-vi-controller-icons-mod/releases"
MEMBERS = {
    "payload/button-icons-dxgi.dll": "1ecebf381617e5c21540527b9835945b0931934f6159b9eaff41658dfbc7e9f1",
    "assets/kenney-input-prompts.zip": "0e1bb71f55b2604b6a6f954ce11441c68aefa61f758c332c4d6f3bb690f51b79",
}
_BUTTONS = {4:"DpadUp", 5:"DpadDown", 6:"DpadLeft", 7:"DpadRight", 12:"MoveUp", 13:"MoveDown",
            14:"MoveLeft", 15:"MoveRight", 16:"LS", 21:"LookUp", 22:"LookDown", 23:"LookLeft", 24:"LookRight",
            25:"RS", 30:"A", 31:"B", 32:"X", 33:"Y", 34:"LB", 35:"LT", 36:"RB", 37:"RT", 38:"Menu", 39:"View"}
_NATIVE = dict(LS="crouch", RS="look_behind", A="sprint", B="reload", X="jump", Y="enter_vehicle", LB="weapon_wheel",
               LT="aim_key", RB="cover", RT="shoot_key", Menu="menu", View="view")
_GROUPS = {8:(4,5,6,7), 9:(4,5,6,7), 10:(4,5), 11:(6,7), 17:(12,14,13,15), 18:(12,13),
           19:(14,15), 20:(12,14,13,15), 26:(21,23,22,24), 27:(21,22), 28:(23,24), 29:(21,23,22,24),
           58:(12,14,13,15), 59:(21,23,22,24)}
_RENDER = """
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing,System.IO.Compression.FileSystem
[void][Reflection.Assembly]::LoadFrom($env:CLUB_ART_LIBRARY)
$icons=[Collections.Generic.Dictionary[int,string[]]]::new()
$map=Get-Content -LiteralPath $env:CLUB_ART_INPUT -Raw -Encoding UTF8 | ConvertFrom-Json
foreach($row in $map.PSObject.Properties){ $icons.Add([int]$row.Name,[string[]]$row.Value) }
[IO.File]::WriteAllBytes($env:CLUB_ART_OUTPUT,[ClubPromptArt]::Generate($icons,$env:CLUB_ART_IMAGES))
"""

_LABELS = {
    1:"Mouse1", 2:"Mouse2", 4:"Mouse3", 5:"Mouse4", 6:"Mouse5",
    8:"Bksp", 9:"Tab", 13:"Enter", 16:"Shift", 17:"Ctrl", 18:"Alt", 19:"Pause", 20:"Caps",
    27:"Esc", 32:"Space", 33:"PgUp", 34:"PgDn", 35:"End", 36:"Home",
    37:"←", 38:"↑", 39:"→", 40:"↓", 44:"PrtSc", 45:"Ins", 46:"Del",
    106:"Num*", 107:"Num+", 109:"Num−", 110:"Num.", 111:"Num/", 144:"NumLk", 145:"ScrLk",
    160:"LShift", 161:"RShift", 162:"LCtrl", 163:"RCtrl", 164:"LAlt", 165:"RAlt",
    186:";", 187:"=", 188:",", 189:"−", 190:".", 191:"/", 192:"`", 219:"[", 220:"\\", 221:"]", 222:"'",
    **{n:chr(n) for n in (*range(48, 58), *range(65, 91))},
    **{96+n:f"Num{n}" for n in range(10)}, **{111+n:f"F{n}" for n in range(1,25)},
}


def _label(token):
    lower = token.casefold()
    if lower in ("wheelup", "0xe", "0x0e"):
        return "WheelUp"
    if lower in ("wheeldown", "0xf", "0x0f"):
        return "WheelDown"
    return _LABELS.get(held_vk(token), token)


def pad_bindings(view):
    rows = {}
    for scene in ("global", "on_foot"):
        section = next((s for s in view["scenes"] if s["id"] == scene), {})
        rows.update({r["key"].lower().replace("_", ""): r["value"] for r in section.get("bindings", [])})
    native = view.get("stickLayout") == "native"
    result = {}
    for key in _BUTTONS.values():
        action = _NATIVE.get(key, key) if native else key
        value = rows.get(action.lower().replace("_", ""), "")
        if native and not value and key.startswith("Look"):
            value = {"LookUp":"I", "LookDown":"K", "LookLeft":"J", "LookRight":"L"}[key]
        if native and key in ("LT", "RT"):
            value = ("Mouse1" if key == "RT" else "Mouse2") + ", " + value
        result[key] = value
    return result


def keycaps(view):
    values = pad_bindings(view)
    caps = {}
    for ident, key in _BUTTONS.items():
        value = values[key]
        tokens = [k.split(":")[0].strip() for k in value.split(",")]
        caps[ident] = [k for k in tokens if k.lower() not in ("none","off","unbound","")][:1]
    for ident, parts in _GROUPS.items():
        caps[ident] = list(dict.fromkeys(k for part in parts for k in caps[part]))
    return caps


def files(paths, source=None):
    if source and not store.matches(Path(source), ARCHIVE):
        raise ValueError("请选择作者的 v0.8.11 Windows x64 ZIP。")
    folder = store.safe_location(paths.local / "components/button-icons" / TAG)
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / ASSET
    if not source:
        entry = os.environ.get("GTA6CLUB_ENTRY_EXE")
        sibling = Path(entry).with_name(ASSET) if entry else None
        if sibling and store.matches(sibling, ARCHIVE):
            source = sibling
    if not store.matches(archive, ARCHIVE):
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            download = Path(temp) / ASSET
            if source:
                shutil.copyfile(source, download)
            else:
                for asset in release_assets(paths, ASSET, size=ARCHIVE["bytes"]):
                    try:
                        asset.download(download, sha256=ARCHIVE["sha256"])
                        break
                    except (ValueError, OSError):
                        continue
                if not store.matches(download, ARCHIVE) and not sole_cnb(paths.bundle):
                    for url in (SOURCE + "/download/" + TAG + "/" + ASSET,
                                "https://api.github.com/repos/thyaguster/gta-vi-controller-icons-mod/releases/assets/858557952?club=icons"):
                        try:
                            req = Request(url, headers={"Accept":"application/octet-stream","User-Agent":"GTA6Club"})
                            with urlopen(req, timeout=18) as stream:
                                download.write_bytes(stream.read(ARCHIVE["bytes"] + 1))
                            if store.matches(download, ARCHIVE):
                                break
                        except OSError:
                            continue
            if not store.matches(download, ARCHIVE):
                raise ValueError("键帽下载未完成，可在扩展页导入作者的 Windows x64 ZIP。")
            os.replace(download, archive)
    with ZipFile(archive) as package:
        for member, digest in MEMBERS.items():
            target = store.safe_location(folder / Path(member).name)
            if not store.ordinary(target) or store.hash_file(target) != digest:
                data = package.read(ASSET[:-4] + "/" + member)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("键帽组件校验失败。")
                atomic_bytes(target, data)
    return folder


def render(folder, caps):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        labels = {n:list(dict.fromkeys(_label(k) for k in keys)) for n,keys in caps.items()}
        (root / "keys.json").write_text(json.dumps(labels, ensure_ascii=False), encoding="utf8")
        env = dict(os.environ, CLUB_ART_LIBRARY=str(_RENDERER),
                   CLUB_ART_IMAGES=str(folder / "kenney-input-prompts.zip"),
                   CLUB_ART_INPUT=str(root / "keys.json"), CLUB_ART_OUTPUT=str(root / "icons.art"))
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", _RENDER],
                                env=env, capture_output=True, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise ValueError("键鼠图标生成失败，请检查启动器和键帽包是否完整。")
        data = (root / "icons.art").read_bytes()
        if data[:12] != b"GTAICN03\x26\0\0\0":
            raise ValueError("键帽资源缺少 38 个按键图案。")
        return data


def record_path(paths, scope):
    return store.safe_location(paths.kernel / ("button-icons-" + "-".join(scope) + ".json"))


def item(paths, scope):
    available = scope[0] in ("larp", "vodka")
    installed = store.matches(paths.local / "components/button-icons" / TAG / ASSET, ARCHIVE)
    state = read_json(record_path(paths, scope), {})
    community = bool(state.get("owned") or installed and state.get("mode") != "native")
    return dict(id="button-icons", name="游戏内键鼠图标", version=TAG if community or not state.get("enabled") else "内核键帽",
                installed=installed, downloadBytes=ARCHIVE["bytes"], bundled=bool(state.get("mode")=="native" and not installed), enabled=bool(state.get("enabled")) and available,
                available=available, canToggle=available,
                description="用大号高对比键帽显示当前键位，改键后下次启动刷新。" if community
                else "沿用当前内核的键帽，改键后下次启动刷新。" if state.get("mode")=="native" else "下载后可切换到大号高清键帽，改键后下次启动刷新。")


def prompt_mode(paths, scope):
    state = read_json(record_path(paths, scope), {})
    return ("keys" if state.get("mode") == "native" else "xbox") if state.get("enabled") else None


def select(paths, scope, directory, view, enabled, source=None):
    if scope[0] not in ("larp", "vodka"):
        raise ValueError("游戏内键鼠图标适用于 LARP 和 VODKA。")
    record = record_path(paths, scope)
    old = _bytes(record)
    state = json.loads(old) if old else {}
    cache = paths.local / "components/button-icons" / TAG / ASSET
    entry = os.environ.get("GTA6CLUB_ENTRY_EXE")
    if source or state.get("owned") or ((state.get("mode") != "native" or enabled) and
            (store.matches(cache, ARCHIVE) or entry and store.matches(Path(entry).with_name(ASSET), ARCHIVE))):
        apply(paths, scope, directory, view, enabled, source)
        return
    _commit([(record, old, store.canonical({"mode": "native", "enabled": enabled}))])


def apply(paths, scope, directory, view, enabled, source=None):
    if scope[0] not in ("larp", "vodka"):
        raise ValueError("游戏内键鼠图标适用于 LARP 和 VODKA。")
    record = record_path(paths, scope)
    old = _bytes(record)
    state = json.loads(old) if old else {}
    if state.get("mode") == "native":
        state = {}
    if not enabled and not state.get("enabled"):
        return
    directory = store.safe_location(Path(directory))
    proxy, config, art, chain = [store.safe_location(directory / n) for n in
                                 ("dxgi.dll","larp-button-icons.ini","larp-button-icons.art","button-icons-chain.dll")]
    current = {f: _bytes(f) for f in (proxy, config, art, chain)}
    def digest(data):
        return hashlib.sha256(data).hexdigest() if data is not None else None
    if state.get("enabled"):
        if any(digest(v) != state["owned"].get(f.name) for f,v in current.items()):
            raise ValueError("已有键帽文件被其他程序修改，请还原该文件后重试。")
    elif current[chain] is not None or current[config] is not None or current[art] is not None:
        raise ValueError("这个内核已有手动安装的键帽，请先用原安装器还原。")
    if enabled:
        caps = keycaps(view)
        keyhash = digest(store.canonical(caps))
        if state.get("enabled") and state.get("keys") == keyhash and state.get("artRevision") == ART_REVISION:
            return
        folder = files(paths, source)
        original = current[chain] if state.get("enabled") else current[proxy]
        changed = {chain:original, proxy:(folder / "button-icons-dxgi.dll").read_bytes(),
                   config:b"style=Pack\r\npack=keyboard-icons\r\n", art:render(folder, caps)}
        after = {"enabled":True,"keys":keyhash,"artRevision":ART_REVISION,"owned":{f.name:digest(v) for f,v in changed.items()}}
    else:
        changed = {proxy:current[chain], chain:None, config:None, art:None}
        after = {"enabled":False}
    # Keep the existing proxy available through every reversible install and restore.
    _commit([(p,current[p],data) for p,data in changed.items()]+[(record,old,store.canonical(after))])
