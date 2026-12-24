"""Resolve matching Windows assets from author releases and signed Club catalogs."""
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.client import HTTPException
import hashlib
import os
from pathlib import Path
import json
from functools import lru_cache
import re
from urllib.parse import quote, urljoin, urlsplit

from .component_store import HEX, LARP, NAMES, VERSION, canonical
from .components import LARP_RELEASES, LARP_SITE, _larp_assets, _read, _release_key
from .online_updates import Channel, configured_channels, release_base, sole_cnb
from .updates import version_key

PUBLIC_KEY = "01d937510a62f40d0e35d826a071b0c5ff5741654cc5d776f3496cff8427ec66"
CATALOG_TAG = "components"
CATALOG_NAME = "components.json"
# Older clients only know Darner's play command. Keep them on the original signed feed.
CNB_CATALOG = "components-v2.json"
EXTENSION_INDEX = "club-extensions.json"
MIRRORED_EXTENSIONS = {"ghst", "worldsmith", "xess-cuda"}
# These exact files were declined as Gitee release attachments. A subsequent signed
# index served by Gitee confirms a reviewed file is actually available there again.
PENDING_DOWNLOADS = {"worldsmith": {
    "8dea63606326551eade2952a85207ce5a0f52e3eb696d75d4c7fc112829968b7",
    "dcd66d6e644023beee303610eb5ed4cc6d1c9e128e950b3e1ced7465ff53aa55",
}}
REVIEW_MESSAGE = "国内下载待复核。可用版本上架后会出现在组件更新中。"
GITEE_ASSET_LIMIT = 100_000_000
GITEE_PART_SIZE = 64 * 1024 * 1024
REPOS = {"vodka": "skuza-oss/vodka", "larp": "larpcity/larp", "larp-amd": "larpcity/larp", "darner": "TrustNo1/Darner",
         "ghst": "ghstace/ghst-trainer",
         "worldsmith": "WorldSmith/WorldSmithTrainerVI", "teneight": "uknowgreyson23/teneight",
         "streamline": "NVIDIA-RTX/Streamline", "dlss": "NVIDIA/DLSS", "fsr": "GPUOpen-LibrariesAndSDKs/FidelityFX-SDK"}
TAG_FILES = {"dlss": ("lib/Windows_x86_64/rel", ("nvngx_dlss.dll", "nvngx_dlssg.dll")),
             "fsr": ("Kits/FidelityFX/signedbin", ("amd_fidelityfx_loader_dx12.dll", "amd_fidelityfx_upscaler_dx12.dll",
                                                   "amd_fidelityfx_framegeneration_dx12.dll"))}
DLL = {"darner": "darner.exe", "ghst": "ghst-trainer.dll", "worldsmith": "worldsmith.dll"}


def key(ident, version):
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return None
    if ident in ("larp", "larp-amd", "darner"):
        return _release_key(version, ident)
    if ident == "worldsmith":
        m = re.fullmatch(r"v(\d{4})\.(\d{2})\.(\d{2})(?:\.(\d+))?", version)
        return tuple(int(n or 0) for n in m.groups()) if m else None
    if ident == "xess-cuda":
        bugfix = re.fullmatch(r"(v?\d+\.\d+\.\d+)-bugfix(\d+)", version, re.IGNORECASE)
        if bugfix:
            try:
                return (*version_key(bugfix[1]), int(bugfix[2]))
            except ValueError:
                return None
    try:
        return version_key(version)
    except ValueError:
        return None


def release_site(ident):
    if ident in LARP:
        return LARP_SITE
    return ("https://git.gtahub.st/" if ident in ("darner", "worldsmith") else "https://github.com/") + REPOS[ident]


def _asset_name(ident, tag):
    if ident == "vodka":
        return "vodka-win64.zip"
    if ident in LARP:
        return _larp_assets(ident, tag)[0]
    if ident == "teneight":
        return f"TenEight-{tag}.zip"
    if ident == "streamline":
        return f"streamline-sdk-{tag}.zip"
    return DLL.get(ident)


def _official(ident, releases):
    candidates = []
    for release in releases:
        tag = release.get("tag_name")
        if release.get("draft") or key(ident, tag) is None:
            continue
        if ident == "darner" and release.get("prerelease"):
            continue
        if ident in LARP and tag == "v1.4.0-rc.1":
            continue
        assets = _larp_assets(ident, tag) if ident in LARP else (_asset_name(ident, tag),)
        names = {name.casefold() for name in assets}
        for asset in release.get("assets") or []:
            if asset.get("name", "").casefold() not in names:
                continue
            size = asset.get("size")
            digest = str(asset.get("digest") or "").removeprefix("sha256:").lower()
            if ident == "darner" and not HEX.fullmatch(digest):
                m = re.search(r"(?im)^\s*[-*]?\s*\x60?darner\.exe\x60?[,:\s*]+sha-?256[\s:*\x60]+([0-9a-f]{64})\b", release.get("body") or "")
                if not m:
                    m = re.search(r"(?im)^[ \t]*sha-?256 of darner\.exe:[ \t]*([0-9a-f]{64})\b", release.get("body") or "")
                digest = m[1].lower() if m else ""
            if HEX.fullmatch(digest) and type(size) is int and 0 < size <= 512 << 20:
                candidates.append(dict(id=ident, version=tag, asset=asset["name"], size=size, sha256=digest,
                                       channel="official", revision=0, origin="author"))
    return max(candidates, key=lambda r:key(ident, r["version"]), default=None)


def _larp_official(releases, fetch):
    """Forgejo lists files without digests. Fetch one checksum file per selected tag."""
    if not isinstance(releases, list):
        raise ValueError("内核发布列表格式无效。")
    sums = {}
    builds = []
    for ident in ("larp", "larp-amd"):
        valid = [r for r in releases if isinstance(r, dict) and not r.get("draft")
                 and key(ident, r.get("tag_name")) and r["tag_name"] != "v1.4.0-rc.1"]
        for release in sorted(valid, key=lambda r: key(ident, r["tag_name"]), reverse=True):
            tag = release["tag_name"]
            names = _larp_assets(ident, tag)
            assets = {a["name"]: a for a in release.get("assets") or [] if isinstance(a, dict)
                      and isinstance(a.get("name"), str)}
            name = next((n for n in names if n in assets), None)
            if not name:
                continue
            if "SHA256SUMS.txt" not in assets:
                candidate = _official(ident, [release])
            else:
                if tag not in sums:
                    text = fetch(f"{LARP_SITE}/releases/download/{tag}/SHA256SUMS.txt")
                    parsed = {}
                    for line in text.splitlines():
                        m = re.fullmatch(r"([a-fA-F0-9]{64})[ \t]+\*?([A-Za-z0-9._-]+)", line.strip())
                        if m:
                            if m[2] in parsed:
                                raise ValueError("内核校验文件包含重复项。")
                            parsed[m[2]] = m[1].lower()
                    sums[tag] = parsed
                digest = sums[tag].get(name)
                reported = str(assets[name].get("digest") or "").removeprefix("sha256:").lower()
                if not digest or reported and digest != reported:
                    raise ValueError("作者的内核校验信息不一致。")
                candidate = _official(ident, [dict(release, assets=[dict(assets[name], digest=digest)])])
            if not candidate:
                raise ValueError("没有找到可验证的 Windows 内核。")
            builds.append(candidate)
            break
    return builds


def _tagged(ident, tags, fetch):
    valid = [t for t in tags if key(ident, t.get("name")) is not None and re.fullmatch(r"[0-9a-f]{40}", str(t.get("commit", {}).get("sha", "")))]
    if not valid:
        return None
    tag = max(valid, key=lambda t:key(ident, t["name"]))
    ref = tag["commit"]["sha"]
    directory, required = TAG_FILES[ident]
    blobs = fetch(f"https://api.github.com/repos/{REPOS[ident]}/contents/{directory}?ref={ref}")
    files = {b["name"]: {"git": b["sha"], "bytes": b["size"]} for b in blobs if b.get("type") == "file" and b.get("name") in required
             and re.fullmatch(r"[0-9a-f]{40}", str(b.get("sha"))) and type(b.get("size")) is int and 0 < b["size"] <= 150 << 20}
    if set(files) != set(required):
        return None
    return dict(id=ident, version=tag["name"], commit=ref, files=files, size=sum(b["bytes"] for b in files.values()),
                channel="official", revision=0, origin="author")


def publisher_location(channel, name):
    if channel.project is None:
        return channel.resolve(urljoin(channel.address, CATALOG_TAG + "/" + quote(name)))
    host, (owner, repo) = channel.project
    return f"{release_base(host, owner, repo)}/download/{CATALOG_TAG}/{quote(name, safe='')}"


def github_asset_api(channel, record):
    _, (owner, repo) = channel.project
    prefix = f"https://api.github.com/repos/{owner}/{repo}"
    api = Channel(prefix + "/releases/latest")
    release = api.json(prefix + "/releases/tags/" + CATALOG_TAG)
    if release.get("tag_name") == CATALOG_TAG:
        for asset in release.get("assets", []):
            if (asset.get("name") == record["asset"] and asset.get("size") == record["size"]
                    and type(asset.get("id")) is int and asset["id"] > 0
                    and asset.get("digest") in (None, "sha256:" + record["sha256"])):
                return api, prefix + "/releases/assets/" + str(asset["id"])
    raise ValueError("GitHub 附件列表中没有匹配的文件。")


def gitee_parts(name, size):
    if size > GITEE_ASSET_LIMIT:
        for index, offset in enumerate(range(0, size, GITEE_PART_SIZE), 1):
            yield f"{name}.part{index:02d}", offset, min(GITEE_PART_SIZE, size - offset)


def local_folder():
    executable = Path(os.environ.get("GTA6CLUB_ENTRY_EXE", ""))
    return executable.parent / "components" if executable.is_absolute() else None


@lru_cache(maxsize=8)
def _load_local(file, modified, size, ino):
    data = json.loads(file.read_bytes())
    return extension_records(data) if file.name == EXTENSION_INDEX else signed_catalog(data)


def local_catalog():
    from .component_store import ordinary, safe_location
    folder = local_folder()
    if not folder:
        return []
    rows = []
    for name in (CATALOG_NAME, CNB_CATALOG, EXTENSION_INDEX):
        file = folder / name
        if ordinary(file):
            info = file.stat()
            if info.st_size > 512 << 10:
                raise ValueError("本地组件目录中的清单过大。")
            rows.extend(_load_local(safe_location(file), info.st_mtime_ns, info.st_size, info.st_ino))
    return rows


def bundled_extensions(paths):
    rows = []
    for name in (EXTENSION_INDEX, CATALOG_NAME):
        file = paths.bundle / name
        if file.is_file():
            info = file.stat()
            rows.extend(_load_local(file, info.st_mtime_ns, info.st_size, info.st_ino))
    return rows


def publishers(paths):
    return configured_channels(paths.bundle)


def catalog_cache(paths):
    from .component_store import base_dir
    filename = "available-cnb-v3.json" if sole_cnb(paths.bundle) else "available.json"
    return base_dir(paths) / filename


def extension_index_url(channel):
    if channel.project and channel.project[0] in ("gitee", "github"):
        site, (owner, repo) = channel.project
        api = "https://gitee.com/api/v5" if site == "gitee" else "https://api.github.com"
        return f"{api}/repos/{owner}/{repo}/contents/{EXTENSION_INDEX}"
    return publisher_location(channel, EXTENSION_INDEX)


def _extension_catalog(channel):
    data = channel.json(extension_index_url(channel))
    if channel.project and channel.project[0] in ("gitee", "github"):
        if data.get("encoding") != "base64" or data.get("type") != "file":
            raise ValueError("扩展目录格式无效。")
        data = json.loads(base64.b64decode("".join(data["content"].split()), validate=True))
    rows = extension_records(data)
    if channel.project and channel.project[0] == "gitee":
        for row in rows:
            if awaiting_review(row):
                row["giteeAvailable"] = True
    return rows


def awaiting_review(row):
    return row.get("sha256") in PENDING_DOWNLOADS.get(row["id"], ()) and not row.get("giteeAvailable")


def extension_records(data):
    rows = signed_catalog(data)
    if any(r["id"] not in MIRRORED_EXTENSIONS for r in rows):
        raise ValueError("扩展目录含有此渠道不支持的组件。")
    mirrors = data["signed"].get("mirrors", [])
    if not isinstance(mirrors, list) or len(mirrors) > 4:
        raise ValueError("扩展下载地址数量无效。")
    for base in mirrors:
        if not isinstance(base, str) or not base.startswith("https://") or not base.endswith("/") or urlsplit(base).query:
            raise ValueError("扩展镜像地址需要 HTTPS 目录。")
        Channel(base + EXTENSION_INDEX)
    if mirrors:
        for row in rows:
            row["mirrors"] = mirrors
    return rows


# Clients through 0.6.3 reject the entire signed feed for a two-part version.
# Only the verified FULL archives use this alias. The actual three-part tag
# was withdrawn, so it cannot be used for the fallback download.
_SHORT_ARCHIVES = {
    "v1.4.0-rc.1": {
        "larp": "17181fa18cb0397fe26d7822078a945e681cdf602f65ddc22a3d59f1656a8e53",
        "larp-amd": "a227724d3f138e346609ee0232d626884b0eb75c1d921f90021c87fe828c1714",
    },
    "v1.4.0-rc.3": {
        "larp": "19bb7c5153ee4036dc656ac0b593ff17e1de00f6cb865ca38baf6b1c4dd8ba80",
        "larp-amd": "922ec3b6048b0041635766a28f0025abb82ae7fe00148d48b9350359117ea1ef",
    },
    "v1.4.0-rc.2": {
        "larp": "b266771fcb105b33cb9ba7991fe73557fb79d28e9d4ce97e528fdff8c3800e37",
        "larp-amd": "3d5e12e815942e8edc0cfa50e3d06659b2183716614f5dcc9f4027f0a7a693e3",
    },
}


def catalog_record(row):
    ident = row["id"]
    if ident in LARP and row["version"] in _SHORT_ARCHIVES and row.get("origin") == "publisher":
        short = row["version"].replace(".0-rc.", "-rc.")
        if (row.get("channel") == "official" and row.get("sha256") == _SHORT_ARCHIVES[row["version"]][ident]
                and row.get("asset") == _asset_name(ident, short)):
            return dict(row, version=short)
    return row


def signed_catalog(data, public=PUBLIC_KEY):
    from nacl.signing import VerifyKey
    from nacl.exceptions import BadSignatureError
    try:
        body = data["signed"]
        VerifyKey(bytes.fromhex(public)).verify(canonical(body), base64.b64decode(data["signature"], validate=True))
        if body["schema"] != 1 or not isinstance(body["components"], list) or len(body["components"]) > 256:
            raise ValueError
        results = []
        for record in body["components"]:
            if record["id"] in ("vicetrack", "mandy-lucia", "ghst-previews"):
                continue  # Catalogs shared with older Club releases can still include it.
            ident, tag, name, size, digest = (record[k] for k in ("id", "version", "asset", "size", "sha256"))
            channel, revision = record.get("channel", "enhanced"), record.get("revision", 0)
            if (ident not in NAMES or key(ident, tag) is None or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,150}", name)
                    or not HEX.fullmatch(digest) or type(size) is not int or not 0 < size <= 512 << 20
                    or type(revision) is not int or not 0 <= revision <= 99999 or channel not in ("enhanced", "official")):
                raise ValueError
            row = dict(id=ident, version=tag, asset=name, size=size, sha256=digest, channel=channel,
                       revision=revision, origin="publisher")
            # Optional publisher advisories are covered by the same signature as the asset hash.
            for field in ("summary", "hold"):
                if isinstance(record.get(field), str) and record[field].strip():
                    row[field] = record[field].strip()[:240]
            for field in ("conflicts", "requires"):
                if isinstance(record.get(field), list):
                    row[field] = [v for v in record[field][:40] if isinstance(v,str) and v in NAMES and v != ident]
            results.append(catalog_record(row))
        return results
    except (TypeError, KeyError, ValueError, BadSignatureError) as exc:
        raise ValueError("Club 组件清单签名或内容无效。") from exc


def lookup(paths, fetch=_read, on_result=None):
    cnb = sole_cnb(paths.bundle)

    def source(repo):
        ids = [i for i, r in REPOS.items() if r == repo]
        first = ids[0]
        if repo == REPOS["larp"]:
            # A recent release usually contains both Windows builds. Scan further
            # only when the author published separate variants or partial releases.
            recent = fetch(LARP_RELEASES + "5")
            builds = _larp_official(recent, fetch)
            if len(recent) < 5 or len(builds) == 2:
                return builds
            try:
                return _larp_official(fetch(LARP_RELEASES + "30"), fetch) or builds
            except (HTTPException, OSError, ValueError):
                return builds
        if first in TAG_FILES:
            tags = fetch(f"https://api.github.com/repos/{repo}/tags?per_page=50")
            return [_tagged(first, tags, fetch)]
        url = (f"https://git.gtahub.st/api/v1/repos/{repo}/releases?limit=30" if first in ("darner","worldsmith") else
               f"https://api.github.com/repos/{repo}/releases?per_page=50")
        releases = fetch(url)
        return [_official(i, releases) for i in ids]

    records, failed, mirrors = [], {}, []
    def catalog(c, name):
        return signed_catalog(c.json(publisher_location(c, name)))
    mirror_rows = {}
    author_repos = set() if cnb else set(REPOS.values())
    with ThreadPoolExecutor(max_workers=12) as pool:
        tasks = {pool.submit(source, repo): (repo, None) for repo in author_repos}
        for channel in publishers(paths):
            name = CNB_CATALOG if channel.project and channel.project[0] == "cnb" else CATALOG_NAME
            tasks[pool.submit(catalog, channel, name)] = (channel.provider, name)
            tasks[pool.submit(_extension_catalog, channel)] = (channel.provider, EXTENSION_INDEX)
        for future in as_completed(tasks):
            label, publisher = tasks[future]
            try:
                result = [r for r in future.result() if r]
                records.extend(result)
                if publisher and label not in mirrors:
                    mirrors.append(label)
            except (HTTPException, OSError, ValueError, TypeError, LookupError, AttributeError) as exc:
                failed[label + "/" + publisher if publisher else label] = str(exc)[:140]
                result = []
            if on_result and (not publisher or result):
                if publisher:
                    mirror_rows.setdefault(label, []).extend(result)
                on_result(label, list(mirror_rows[label]) if publisher else result)
    return records, failed, mirrors


def author_channel(ident):
    if ident in LARP:
        return Channel(LARP_SITE + "/releases/latest")
    extra = ("lucia.best",) if ident in ("darner","worldsmith") else ("raw.githubusercontent.com",)
    return Channel(release_site(ident) + "/releases/latest", extra=extra)


def fingerprint(record):
    return hashlib.sha256(canonical(record)).hexdigest()

