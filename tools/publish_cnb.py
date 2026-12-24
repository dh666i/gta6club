"""Stage a Club release or its shared component mirror for chichi-ai/gta6-club."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import button_icons, component_sources as sources, component_store, dlss5, play_plans, radio_tools, vodka
from launcher.online_updates import ASSET_NAME, FEED_NAME, Channel
from launcher.single_format import inspect_entry
from tools.make_distribution import file_hash
from tools.publish_extensions import reviewed
from tools.publish_gitee import _NoRedirect
from tools.stage_release import assets, component_assets
from launcher import ghst_previews, lan, optional_assets, vise, story_packs
from launcher.updates import STORY_FILES
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from io import BytesIO
from launcher.paths import atomic_bytes

REPO = os.environ.get("CLUB_CNB_REPO", "chichi-ai/gta6-club")
if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*", REPO):
    raise ValueError("CLUB_CNB_REPO must be owner/repository")
API = "https://api.cnb.cool/" + REPO + "/-/releases"
PUBLIC = "https://cnb.cool/" + REPO + "/-/releases"
INDEXES = (sources.CATALOG_NAME, sources.CNB_CATALOG, sources.EXTENSION_INDEX, play_plans.INDEX, story_packs.INDEX)


def credential():
    if os.environ.get("CNB_TOKEN"):
        return os.environ["CNB_TOKEN"]
    raise ValueError("需要将自己的 CNB 发布令牌放入当前进程的 CNB_TOKEN 环境变量。")


def picks_file(directory):
    path = component_store.safe_location(directory / "components" / play_plans.INDEX)
    if not component_store.ordinary(path) or path.stat().st_size > play_plans.PICKS_LIMIT:
        raise ValueError("请选择已生成精选清单的目录。")
    play_plans.verified_picks(json.loads(path.read_bytes()))
    return {play_plans.INDEX: path}


def pinned_files(folder, *, build=False):
    """Stage deterministic archives only from reviewed distribution inputs."""
    files = {}
    def add(name, digest, data=None):
        path = component_store.safe_location(folder / name)
        if data is not None and hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("组件与发行版校验值不一致 " + name)
        if build and data is not None and not path.exists():
            atomic_bytes(path, data)
        if not component_store.ordinary(path) or file_hash(path) != digest:
            raise ValueError("请先生成并核对 CNB 组件 " + name)
        files[name] = path

    for relative, package in optional_assets.archives().values():
        archive = BytesIO()
        if build:
            with ZipFile(archive, "w") as output:
                for member, (size, digest) in sorted(package.files.items()):
                    source = component_store.safe_location(ROOT / relative / member)
                    if not component_store.matches(source, dict(bytes=size, sha256=digest)):
                        raise ValueError("组件原文件已更改 " + member)
                    output.writestr(ZipInfo(member), source.read_bytes(), ZIP_DEFLATED, 9)
            if len(archive.getvalue()) != package.size:
                raise ValueError("组件大小已更改 " + package.name)
        add(package.name, package.sha256, archive.getvalue() if build else None)

    copies = {path: (name, STORY_FILES[path]) for path, name in optional_assets.SOURCES.items()}
    for key, asset in vise.ASSETS.items():
        if key in vise.DOWNLOADS:
            add(asset, vise.DOWNLOADS[key]["sha256"])
            continue
        copies[vise.BUNDLE + "/" + key] = asset, vise.FILES[key]["sha256"]
    copies[ghst_previews.BUNDLE] = ghst_previews.ASSET, ghst_previews.RELEASE["sha256"]
    copies[lan.PACKAGE.bundled_archive] = lan.PACKAGE.name, lan.PACKAGE.sha256
    copies["runtime/VI-MP/source.zip"] = lan.SOURCE
    for path, (name, digest) in copies.items():
        add(name, digest, component_store.safe_location(ROOT / path).read_bytes() if build else None)
    return files


def component_files(directory):
    files = component_assets(directory, sources.CNB_CATALOG)
    folder = directory / "components"
    files.update(pinned_files(folder))
    _, extensions = reviewed(folder)
    files.update(extensions)
    files[sources.EXTENSION_INDEX] = folder / sources.EXTENSION_INDEX
    from launcher import club_addons
    extras = {p.name: dict(bytes=p.size, sha256=p.sha256) for p in
              (*radio_tools.ARCHIVES.values(), *dlss5.PROVIDERS, *club_addons.PACKAGES.values())}
    from launcher.subtitle_assets import BANKS, SOURCE
    for name, size, digest in [SOURCE] + [part[:3] for bank in BANKS.values() for part in bank["parts"]]:
        extras[name] = dict(bytes=size, sha256=digest)
    from launcher.estate_sources import MIRRORS, SOURCES
    for ident in sorted(MIRRORS):
        item = SOURCES[ident]
        extras[item["asset"]] = item
    from launcher import frame_capture, menyoo
    pm = frame_capture.PKG
    extras[pm.name] = dict(bytes=pm.size, sha256=pm.sha256)
    size, digest = menyoo.ARCHIVES[menyoo.LATEST]
    extras[f"Menyoo-DX12-{menyoo.LATEST}-Windows-x64.zip"] = dict(bytes=size, sha256=digest)
    extras[button_icons.ASSET] = button_icons.ARCHIVE
    extras[vodka.AGILITY_ASSET] = dict(bytes=vodka.AGILITY_X64.size, sha256=vodka.AGILITY_X64.sha256)
    for name, spec in extras.items():
        path = component_store.safe_location(folder / name)
        if not component_store.matches(path, spec):
            raise ValueError("附件未通过校验 " + name)
        files[name] = path
    return files


class Cnb:
    def __init__(self):
        self.http = build_opener(ProxyHandler({}), _NoRedirect())
        self.headers = {"Authorization": "Bearer " + credential(), "Content-Type": "application/json",
                        "Accept": "application/json", "User-Agent": "GTA6Club-Publisher"}

    def request(self, path, method="GET", data=None):
        body = json.dumps(data).encode() if data is not None else None
        request = Request(API + path, data=body, headers=self.headers, method=method)
        try:
            with self.http.open(request, timeout=40) as response:
                return json.loads(response.read() or b"{}")
        except HTTPError as exc:
            exc.close()
            if method == "GET" and path.startswith("/tags/") and exc.code == 404:
                return None
            raise ValueError(f"CNB {method} HTTP {exc.code}") from None

    def upload(self, release_id, name, path, overwrite):
        prefix = "/" + str(release_id)
        spec = self.request(prefix + "/asset-upload-url", "POST",
                            dict(asset_name=name, size=path.stat().st_size, ttl=0, overwrite=overwrite))
        dest = urlsplit(spec["upload_url"])
        confirm = spec["verify_url"]
        if (dest.scheme != "https" or dest.netloc != "asset.cnb.cool"
                or not confirm.startswith(API + prefix + "/asset-upload-confirmation/")):
            raise ValueError("CNB 上传地址无效。")
        # The signed upload URL receives just the file. Only API calls carry credentials.
        with path.open("rb") as stream:
            request = Request(spec["upload_url"], method="PUT", data=stream, headers={
                "Content-Length": str(path.stat().st_size), "Content-Type": "application/octet-stream"})
            with self.http.open(request, timeout=180) as response:
                response.read()
        self.request(confirm[len(API):], "POST")


def matches(remote, path):
    return (remote.get("size") == path.stat().st_size and remote.get("hash_algo") == "sha256"
            and remote.get("hash_value") == file_hash(path))


def check_index(name, path, remote):
    channel = Channel(PUBLIC + "/latest")
    with channel.open(sources.publisher_location(channel, name), "application/json") as stream:
        data = stream.read(512 * 1024 + 1)
    if hashlib.sha256(data).hexdigest() != remote["hash_value"]:
        raise ValueError("远程清单已变动，请重新同步。")
    if name == play_plans.INDEX:
        play_plans.verified_picks(json.loads(data))
        play_plans.verified_picks(json.loads(path.read_bytes()))
        return
    if name == story_packs.INDEX:
        old = story_packs.verify(json.loads(data))
        new = story_packs.verify(json.loads(path.read_bytes()))
        if new["sequence"] <= old["sequence"]:
            raise ValueError("玩法清单序号必须递增。")
        for ident,row in new["packs"].items():
            prev=old["packs"][ident]
            if row["sha256"]!=prev["sha256"] and (row["asset"]==prev["asset"] or
                                                   not story_packs._newer(row["version"],prev["version"])):
                raise ValueError("请更新玩法版本和附件名 "+ident)
        return
    old = sources.signed_catalog(json.loads(data))
    new = sources.signed_catalog(json.loads(path.read_bytes()))
    if any(row not in new for row in old):
        raise ValueError("请在当前 CNB 签名清单上追加组件 " + name)


def sync(service, tag, files, notes=None):
    components = tag == sources.CATALOG_TAG
    release = service.request("/tags/" + quote(tag, safe=""))
    only_picks = components and set(files) == {play_plans.INDEX}
    if (only_picks or story_packs.INDEX in files) and (not release or release["draft"] or not release["prerelease"]):
        raise ValueError("请先发布共享组件频道。")
    if release is None:
        if not notes:
            raise ValueError("CNB 尚无此发行版。")
        title = "GTA 6 Club 可选组件" if components else "GTA 6 Club " + tag
        release = service.request("", "POST", dict(tag_name=tag, name=title, body=notes, target_commitish="main",
                                                   draft=True, prerelease=components, make_latest="false"))
    if release["tag_name"] != tag:
        raise ValueError("CNB 发行标签不匹配。")
    existing = {row["name"]: row for row in release.get("assets") or []}
    todo = []
    for name, path in files.items():
        if name in existing:
            if matches(existing[name], path):
                continue
            if not components or name not in INDEXES or not notes:
                raise ValueError("同名附件校验不一致 " + name)
            check_index(name, path, existing[name])
        todo.append(name)
    if not notes and (todo or release["draft"]):
        raise ValueError("发行版尚未公开或缺少附件 " + ", ".join(todo))
    rid = release["id"]
    for name in sorted(todo, key=lambda n: n in (*INDEXES, FEED_NAME)):
        service.upload(rid, name, files[name], name in existing)
        remote = service.request("/" + str(rid))
        item = next((a for a in remote["assets"] if a["name"] == name), {})
        if not matches(item, files[name]):
            raise ValueError("CNB 上传校验未通过 " + name)
        print("Uploaded", name)
    if notes and not only_picks and (release["draft"] or release["prerelease"] != components or todo):
        service.request("/" + str(rid), "PATCH", dict(draft=False, prerelease=components, body=notes,
                                                        make_latest="false" if components else "true"))
    result = service.request("/" + str(rid))
    if result["draft"] or result["prerelease"] != components:
        raise ValueError("CNB 发行状态与预期不符。")
    print(PUBLIC + "/tag/" + tag, len(files), "verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--components", action="store_true")
    kind.add_argument("--stories", action="store_true", help="Validate and stage the signed story catalog and its archives")
    kind.add_argument("--picks", action="store_true", help="Only stage the verified Club picks index")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage-pinned", action="store_true", help="Build reviewed CNB optional packages locally")
    mode.add_argument("--verify", action="store_true", help="Compare against CNB without uploading")
    mode.add_argument("--publish", action="store_true")
    parser.add_argument("--notes-file", type=Path)
    opts = parser.parse_args()
    if opts.publish and not os.environ.get("CLUB_CNB_REPO"):
        parser.error("请用 CLUB_CNB_REPO 指定你自己的组件仓库。")
    try:
        if opts.stage_pinned:
            files = pinned_files(opts.directory / "components", build=True)
            for name, path in files.items():
                print(name, path.stat().st_size)
            return
        if opts.stories:
            from tools.check_story_catalog import validate_files
            folder=opts.directory / "components"
            index=folder / story_packs.INDEX
            rows=validate_files(folder,json.loads(index.read_bytes()))["packs"]
            files={row["asset"]:folder/row["asset"] for row in rows.values()}
            files[story_packs.INDEX]=index
            tag=sources.CATALOG_TAG
        elif opts.picks or opts.components:
            files = picks_file(opts.directory) if opts.picks else component_files(opts.directory)
            tag = sources.CATALOG_TAG
        else:
            files = assets(opts.directory)
            tag = "v" + inspect_entry(files[ASSET_NAME])["version"]
        print(tag, len(files), "files", sum(p.stat().st_size for p in files.values()), "bytes")
        if opts.publish:
            notes = opts.notes_file.read_text("utf-8-sig").strip() if opts.notes_file else ""
            if opts.picks:
                notes = "迟迟精选"
            if not notes:
                parser.error("请通过 --notes-file 指定发行说明。")
            sync(Cnb(), tag, files, notes)
        elif opts.verify:
            sync(Cnb(), tag, files)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
