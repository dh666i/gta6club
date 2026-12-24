"""Pinned, opt-in single-player extensions. No archive chooses its install root."""
import os
from hashlib import sha256
from http.client import HTTPException
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

from . import component_store as store, optional_assets
from .estate_sources import SOURCES, MIRRORS
from .estate_inventory import INVENTORY
from .story_assets import PACKS as BASE

DETAILS = {
    "real-garages": ("Real Garages VI · 私人车库", "在手机「阳光车库」注册公司，购买车位、码头和机场，雇司机送车。"),
    "homestead": ("Homestead · 豪宅生活", "自由活动时暂停游戏，按 H 选购住宅。回家后按 H 装修，也能养宠物。开启大型收藏后，停用前请将车辆降至 38 辆以内。"),
    "rent-mod": ("Rent Mod · 地产大亨", "在手机「房产」查看商铺，到店门口购买，每天收租。Shift+F3 打开地产编辑器。"),
    "leonida-registry": ("Leonida Registry · 游艇与飞机", "打开手机的飞机、船艇或游艇应用。超级游艇固定停泊，同一载具请只登记一次。"),
    "that-rv-life": ("That RV Life · 房车生活", "去地图上的湖区房车行买车，靠近房车按 E 装修。首次使用若无法付款，请重启游戏。"),
}
DEPS = {
    "real-garages": ["vise-core"],
    "leonida-registry": ["vise-core", "phone-kit"],
    "rent-mod": ["vise-core"],
    "homestead": [],
    "that-rv-life": ["rv-runtime"],
}
# Same verified archive as ViceJobs. Extract only the runtime, never the job scripts.
RAW = {**SOURCES, "rv-runtime": BASE["vice-jobs"]}
PACKS = {k: dict(v, inventory=INVENTORY[k]) for k, v in RAW.items()}
HOST_USERS = {"that-rv-life", "vice-jobs"}
PHONE_FILES = {"plugins/phone-kit.asi", "plugins/PhoneKit/phone-kit-host.exe",
               "scripts/phone_kit_runtime.luau", "scripts/phone_kit/sdk/phone-kit.css",
               "scripts/phone_kit/sdk/phone-kit.js"}
HOST_FILES = {"jobs/ViceHook.dll", "jobs/ViceLua.asi"}
GITHUB = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}


def _destination(key, name):
    if key == "rv-runtime":
        return name if name in HOST_FILES else None
    if key == "homestead":
        if name == "homestead.dll" or name.startswith("Homestead/"):
            return "jobs/" + name
    elif key == "that-rv-life":
        prefix = "That-RV-Life-v0.9.0/mods/"
        if name.startswith(prefix):
            member = name[len(prefix):]
            if member == "RVSafehouseMoney.asi" or member.startswith("scripts/rv-safehouse/"):
                return "jobs/" + member
    elif key == "phone-kit":
        member = name.removeprefix("dazacode.phone-kit/")
        if member in PHONE_FILES or member.startswith("scripts/phone_kit/sdk/shadcn-vi/"):
            return member
    elif key == "leonida-registry":
        if name.startswith("scripts/") and name not in PHONE_FILES:
            return name
    elif key == "real-garages":
        if name.startswith("scripts/phone_kit/"):
            return None
        if name.startswith(("scripts/", "plugins/rgvi-phone/")) or name in (
                "plugins/rgvi-loadout.asi", "plugins/rgvi-jammer.asi", "plugins/rgvi-phone.asi", "plugins/real-garages-vi.ini"):
            return name
    elif key == "rent-mod" and name.startswith("scripts/"):
        return name
    return None


def contents(key, path):
    from .estate_zh import translate
    if not store.matches(path, RAW[key]):
        raise ValueError("原包校验失败，请重新下载。")
    files, seen = {}, set()
    with ZipFile(path) as src:
        if len(src.infolist()) > (4000 if key == "homestead" else 1600) or sum(m.file_size for m in src.infolist()) > 128 << 20:
            raise ValueError("扩展文件数量或大小异常。")
        for member in src.infolist():
            if member.is_dir():
                continue
            target = _destination(key, member.filename)
            if not target:
                continue
            if not store.safe_path(target) or target.casefold() in seen:
                raise ValueError("扩展内有不安全的文件名。")
            seen.add(target.casefold())
            files[target] = src.read(member)
    return translate(key, files)


def inventory(files):
    return sha256(store.canonical({k: sha256(v).hexdigest() for k, v in files.items()})).hexdigest()


def unpack(key, path):
    files = contents(key, path)
    if inventory(files) != INVENTORY[key]:
        raise ValueError("扩展内容与当前版本不符，已保留原文件。")
    return files


class _Redirect(HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if dest.scheme != "https" or dest.netloc not in self.hosts:
            raise ValueError("扩展下载跳转到了未知站点。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _author(row, part, report):
    from .fidelityfx import _download
    original = row["url"]
    if urlsplit(original).hostname == "github.com":
        urls = ["https://gh-proxy.com/" + original, "https://ghproxy.net/" + original, original]
        hosts = GITHUB | {"gh-proxy.com", "ghproxy.net"}
    else:
        urls = [original]
        hosts = {"git.gtahub.st", "lucia.st"}
    opener = build_opener(_Redirect(hosts))

    def fetch(link, offset):
        headers = {"User-Agent": "GTA6Club", "Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        return opener.open(Request(link, headers=headers), timeout=12)

    for url in urls:
        try:
            _download(fetch, url, part, (row["bytes"], row["sha256"]),
                      (lambda n, size: report("downloading", n, size, "自动选择")) if report else None)
            if store.matches(part, row):
                return
        except (HTTPException, OSError, ValueError):
            continue
    raise ValueError("暂时无法取得完整的扩展包，请稍后重试。其他扩展仍可正常安装。")


def archive(paths, key, install, report):
    from .fidelityfx import _install_lock
    from .component_mirrors import release_assets, retry_pinned
    from .fidelityfx import _download
    row = SOURCES[key]
    pkg = optional_assets.package(row["asset"], row["bytes"], row["sha256"])
    path = optional_assets.archive_file(paths, "runtime/Extensions/story/" + row["asset"], pkg)
    if not install or store.matches(path, row):
        return path
    folder = path.parent
    folder.mkdir(parents=True, exist_ok=True)
    with _install_lock(folder, "该扩展正在下载，请稍候。"):
        if store.matches(path, row):
            return path
        part = store.safe_location(folder / (row["sha256"] + ".part"))
        if key in MIRRORS and not store.matches(part, row):
            for mirror in retry_pinned(release_assets, paths, row["asset"], size=row["bytes"], sites=("cnb",)):
                try:
                    def progress(n, size):
                        if report:
                            report("downloading", n, size, mirror.provider)
                    _download(lambda _, offset: mirror.open(offset), mirror.url, part,
                              (row["bytes"], row["sha256"]), progress)
                    if store.matches(part, row):
                        break
                except (OSError, HTTPException, ValueError):
                    continue
        if not store.matches(part, row):
            if key in MIRRORS:
                raise ValueError("下载未完成，请检查网络后重试。已有文件会保留。")
            _author(row, part, report)
        if not store.matches(part, row):
            raise ValueError("扩展下载不完整。")
        os.replace(part, path)
    return path


def backup(paths, state, new, upgrades=()):
    """The marker is committed with the installation. No mark for an empty save tree."""
    from .library import Library
    saved = dict(state.get("estateBackups", {}))
    pending = ((new & DETAILS.keys()) - saved.keys()) | (set(upgrades) & {"real-garages", "homestead"})
    if pending:
        name = DETAILS[sorted(pending)[0]][0].split(" · ")[1] if len(pending) == 1 else "资产扩展"
        result = Library(paths).create_backup(("升级" if upgrades else "开启") + name + "前", "自动备份 · " + paths.selected_engine.upper(),
                                              if_present=True)
        if result:
            saved.update(dict.fromkeys(pending, result["backupId"]))
    return saved
