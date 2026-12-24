"""Verify optional extension assets and publish their signed index, independently of Club."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from http.client import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from launcher import component_sources as sources, component_store as store
from launcher.component_payloads import unpack
from launcher.online_updates import Channel
from launcher.fidelityfx import _PublisherStream
from tools.publish_gitee import Gitee, publish


def site_index(data, files, omitted, keyfile):
    if not omitted:
        return data, files
    from nacl.signing import SigningKey
    body = json.loads(data)["signed"]
    if set(omitted) - {row["id"] for row in body["components"]}:
        raise ValueError("所选扩展不在本次签名目录中。")
    rows = [row for row in body["components"] if row["id"] not in omitted]
    if not rows:
        raise ValueError("请至少保留一个可下载的扩展。")
    key = SigningKey(keyfile.read_bytes())
    if key.verify_key.encode().hex() != sources.PUBLIC_KEY:
        raise ValueError("签名密钥与启动器公钥不匹配。")
    body = dict(body, components=rows)
    signature = key.sign(store.canonical(body)).signature
    envelope = dict(signed=body, signature=base64.b64encode(signature).decode("ascii"))
    sources.extension_records(envelope)
    return store.canonical(envelope), {row["asset"]:files[row["asset"]] for row in rows}


def reviewed(directory):
    index = store.safe_location(directory / sources.EXTENSION_INDEX)
    data = index.read_bytes()
    rows = sources.extension_records(json.loads(data))
    if not rows:
        raise ValueError("独立扩展目录为空。")
    files = {}
    with tempfile.TemporaryDirectory() as temp:
        for i, row in enumerate(rows):
            name = row["asset"]
            asset = store.safe_location(directory / name)
            if not store.matches(asset, {"bytes": row["size"], "sha256": row["sha256"]}):
                raise ValueError("扩展内容与签名目录不符：" + name)
            unpack(row["id"], row, asset, Path(temp) / str(i))
            files[name] = asset
    return data, files


def check_previous(old, data):
    if not old:
        return
    if old.get("type") != "file" or old.get("encoding") != "base64":
        raise ValueError("远程目录文件结构无效。")
    raw = base64.b64decode("".join(old["content"].split()), validate=True)
    previous = sources.extension_records(json.loads(raw))
    current = sources.extension_records(json.loads(data))
    def identity(row):
        return row["id"], row["version"], row["channel"], row["revision"], row["asset"], row["size"], row["sha256"]
    if not {identity(r) for r in previous} <= {identity(r) for r in current}:
        raise ValueError("请基于远程签名目录追加版本，已有文件和版本须保留。")
    return raw


def gh(*args, data=None, missing_ok=False):
    result = subprocess.run(["gh", *args], input=data, capture_output=True, timeout=240)
    if result.returncode:
        error = result.stderr.decode("utf-8", errors="replace")
        if missing_ok and "(HTTP 404)" in error:
            return None
        raise ValueError("GitHub 发布失败：" + error[:400].strip())
    return result.stdout


def verify_asset(channel, name, path, url=None):
    target = url or sources.publisher_location(channel, name)
    size = path.stat().st_size
    def request(address, bounds):
        nonlocal target
        stream = channel.open(target, "application/octet-stream", timeout=30,
                              headers={"Range": bounds, "Accept-Encoding":"identity"})
        target = channel.permit(stream.geturl())
        return stream
    stream = _PublisherStream(target, 0, size=size, request=request, chunk_size=1 << 20)
    count, digest = 0, hashlib.sha256()
    with stream as response:
        for block in iter(lambda: response.read(1 << 20), b""):
            count += len(block)
            if count > size:
                break
            digest.update(block)
    if count != size or digest.hexdigest() != store.hash_file(path):
        raise ValueError("公开下载哈希不匹配：" + name)


def gitee_token():
    token = os.environ.get("GITEE_TOKEN")
    if token:
        return token
    raise ValueError("Set GITEE_TOKEN if you intend to publish to Gitee.")


def publish_index(site, repo, data, files):
    if not re.fullmatch(r"[\w-][\w.-]*/[\w-][\w.-]*", repo, re.ASCII):
        raise ValueError("需要 owner/repo 格式的公开仓库。")
    path = "/contents/" + sources.EXTENSION_INDEX
    if site == "gitee":
        service = Gitee(repo, gitee_token())
        project = service.request()
        old = service.request(path, missing_ok=True)
        channel = Channel(service.base + "/releases/latest")
    else:
        prefix = "repos/" + repo
        project = json.loads(gh("api", prefix))
        response = gh("api", prefix + path, missing_ok=True)
        old = json.loads(response) if response else None
        channel = Channel("https://api.github.com/" + prefix + "/releases/latest")
    if project.get("private") or project.get("public") is False or not project.get("default_branch"):
        raise ValueError("请选择已初始化的公开组件仓库。")
    previous = check_previous(old, data)
    for base in json.loads(data)["signed"].get("mirrors", []):
        cdn = Channel(base + sources.EXTENSION_INDEX)
        for name, local in files.items():
            verify_asset(cdn, name, local, cdn.resolve(name))
    if site == "gitee":
        publish(service, sources.CATALOG_TAG, files, "GTA 6 Club 按需下载的单机扩展。")
    else:
        release = json.loads(gh("api", prefix + "/releases/tags/" + sources.CATALOG_TAG))
        existing = {item["name"]: item for item in release["assets"]}
        for name, local in files.items():
            if name not in existing:
                gh("release", "upload", sources.CATALOG_TAG, str(local), "--repo", repo)
                print("GitHub uploaded", name, flush=True)
        for name, local in files.items():
            try:
                verify_asset(channel, name, local)
            except (HTTPException, OSError, ValueError):
                record = {"asset": name, "size": local.stat().st_size, "sha256": store.hash_file(local)}
                api, url = sources.github_asset_api(channel, record)
                verify_asset(api, name, local, url)
            print("GitHub verified", name, flush=True)
    if previous != data:
        body = dict(message="更新 Club 可选扩展目录", branch=project["default_branch"],
                    content=base64.b64encode(data).decode("ascii"))
        if old:
            body["sha"] = old["sha"]
        if site == "gitee":
            service.request(path, "PUT" if old else "POST", body)
        else:
            gh("api", "--method", "PUT", prefix + path, "--input", "-", data=store.canonical(body))
    published = sources._extension_catalog(channel)
    if [{k:v for k,v in r.items() if k != "giteeAvailable"} for r in published] != sources.extension_records(json.loads(data)):
        raise ValueError("公开目录尚未返回本次签名内容，请稍后复核。")
    print(site, "verified", len(files), "assets and", sources.EXTENSION_INDEX)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--gitee", metavar="OWNER/REPO")
    p.add_argument("--github", metavar="OWNER/REPO")
    p.add_argument("--publish", action="store_true", help="Upload missing files and update the remote index")
    p.add_argument("--omit-component", action="append", default=[], choices=sorted(sources.MIRRORED_EXTENSIONS),
                   help="Sign a site index covering just the available components")
    p.add_argument("--key", type=Path, default=Path.home()/".gta6club-publisher/components-ed25519.key")
    args = p.parse_args()
    try:
        data, files = reviewed(args.directory.resolve())
        data, files = site_index(data, files, args.omit_component, args.key)
        for name, file in files.items():
            print(name, file.stat().st_size, store.hash_file(file), flush=True)
        if args.publish:
            if not args.gitee and not args.github:
                p.error("请选择至少一个发布渠道。")
            for site, repo in (("gitee", args.gitee), ("github", args.github)):
                if repo:
                    publish_index(site, repo, data, files)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        p.exit(1, str(exc) + "\n")
