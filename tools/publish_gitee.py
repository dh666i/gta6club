"""Publish a verified Club release to an existing Gitee repository. Default is a local dry run."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import component_sources, component_store
from launcher.online_updates import Channel
from launcher.single_format import inspect_entry
from tools.make_distribution import file_hash
from tools.stage_release import assets, component_assets


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Gitee:
    def __init__(self, repo, token):
        if not re.fullmatch(r"[\w-][\w.-]*/[\w-][\w.-]*", repo, re.ASCII):
            raise ValueError("Gitee 仓库名称应为 owner/repo。")
        if not token:
            raise ValueError("Gitee 发布 API 需要本地设置 GITEE_TOKEN。也可以使用已登录的网页上传。")
        self.base = "https://gitee.com/api/v5/repos/" + repo
        self.token = token
        self.http = build_opener(_NoRedirect())
        self.repo = repo

    def _json(self, request, missing_ok=False):
        try:
            with self.http.open(request, timeout=120) as resp:
                raw = resp.read(2 * 1024 * 1024 + 1)
        except HTTPError as exc:
            if missing_ok and exc.code == 404:
                return None
            if exc.code == 403 and b"malicious file detected and rejected" in exc.read(4096).lower():
                raise ValueError("Gitee 文件扫描拒收了该附件，需平台复核。") from None
            raise ValueError(f"Gitee 公共发行接口返回 HTTP {exc.code}。") from None
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("Gitee 的接口响应过大。")
        return json.loads(raw)

    def request(self, path="", method="GET", data=None, missing_ok=False):
        headers = {"User-Agent": "GTA6Club-Release", "Accept": "application/json",
                   "Authorization": "token " + self.token}
        payload = None
        if data is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(dict(data, access_token=self.token), ensure_ascii=False).encode("utf-8")
        return self._json(Request(self.base + path, method=method, data=payload, headers=headers), missing_ok)

    def attachments(self, release_id):
        files = {}
        page = 1
        while True:
            rows = self.request(f"/releases/{int(release_id)}/attach_files?per_page=100&page={page}")
            if not isinstance(rows, list):
                raise ValueError("Gitee 附件列表无效。")
            for row in rows:
                if row["name"] in files:
                    raise ValueError("Gitee 返回了重复的附件名称。")
                files[row["name"]] = row
            if len(rows) < 100:
                return files
            page += 1

    def upload(self, release_id, name, path):
        boundary = "GTA6Club-" + uuid.uuid4().hex
        # Gitee specifies multipart/form-data for attach_files. The token never
        # appears in the URL, CLI, release description or redirected requests.
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"access_token\"\r\n\r\n"
                + self.token + "\r\n" + f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                f"filename=\"{name}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode("utf-8")
        payload = body + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        return self._json(Request(self.base + f"/releases/{int(release_id)}/attach_files",
                                  method="POST", data=payload, headers={
                                      "Content-Type":"multipart/form-data; boundary=" + boundary,
                                      "Accept":"application/json", "User-Agent":"GTA6Club-Release"}))

    def matches(self, tag, name, path, remote):
        canonical = f"https://gitee.com/{self.repo}/releases/download/{tag}/{quote(name)}"
        link = remote.get("browser_download_url", "")
        if (remote.get("size") != path.stat().st_size or urlsplit(link).path.casefold() != urlsplit(canonical).path.casefold()
                or urlsplit(link).hostname != "gitee.com"):
            return False
        digest = hashlib.sha256()
        total = 0
        # Anonymous verification follows the same canonical URL and redirect
        # allowlist as the end-user updater. Private credentials never reach the CDN.
        channel = Channel(self.base + "/releases/latest")
        with channel.open(canonical, "application/octet-stream") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                total += len(block)
                if total > path.stat().st_size:
                    return False
                digest.update(block)
        return total == path.stat().st_size and digest.hexdigest() == file_hash(path)


def component_files(directory, work, omit=(), keyfile=None):
    files = component_assets(directory)
    if omit:
        from nacl.signing import SigningKey
        catalog = component_sources.CATALOG_NAME
        body = json.loads(files[catalog].read_bytes())["signed"]
        records = body["components"]
        if set(omit) - {r["id"] for r in records}:
            raise ValueError("所选组件不在本次发行清单中。")
        published = [r for r in records if r["id"] not in omit]
        body = dict(body, components=published)
        signature = SigningKey(keyfile.read_bytes()).sign(component_store.canonical(body)).signature
        manifest = dict(signed=body, signature=base64.b64encode(signature).decode("ascii"))
        component_sources.signed_catalog(manifest)
        (work / catalog).write_bytes(component_store.canonical(manifest))
        files = {r["asset"]:files[r["asset"]] for r in published}
        files[catalog] = work / catalog
    return split_assets(files, work)


def split_assets(files, work):
    result = {}
    for name, path in files.items():
        parts = list(component_sources.gitee_parts(name, path.stat().st_size))
        if not parts:
            result[name] = path
            continue
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for part_name, _, length in parts:
                dest = work / part_name
                with dest.open("xb") as out:
                    remaining = length
                    while remaining:
                        block = source.read(min(1 << 20, remaining))
                        if not block:
                            raise ValueError("镜像文件在分卷时发生变化：" + name)
                        digest.update(block)
                        out.write(block)
                        remaining -= len(block)
                result[part_name] = dest
            if source.read(1) or digest.hexdigest() != file_hash(path):
                raise ValueError("分卷内容校验失败：" + name)
    return result


def publish(service, tag, files, body):
    components = tag == component_sources.CATALOG_TAG
    if any(p.stat().st_size > component_sources.GITEE_ASSET_LIMIT for p in files.values()):
        raise ValueError("镜像附件超过单文件大小限制。")
    release = service.request("/releases/tags/" + quote(tag, safe=""), missing_ok=True)
    title = "GTA 6 Club 可选组件" if components else "GTA 6 Club " + tag
    if release is None:
        repo = service.request()
        if repo.get("private") or not repo.get("default_branch"):
            raise ValueError("请选择已初始化的公开发行仓库。")
        release = service.request("/releases", "POST", {
            "tag_name":tag, "name":title, "body":body, "target_commitish":repo["default_branch"], "prerelease":True})
    if release.get("tag_name") != tag:
        raise ValueError("Gitee 返回的发行标签与本地程序不一致。")
    existing = service.attachments(release["id"])
    for name, path in files.items():
        remote = existing.get(name)
        if remote and not service.matches(tag, name, path, remote):
            raise ValueError("同名线上附件与本地内容不同，请核对后使用新版本或处理冲突：" + name)
    # Keep release.json last, so a client can validate and follow it as soon as it appears.
    for name in sorted(files, key=lambda n: n in ("release.json", component_sources.CATALOG_NAME)):
        if name in existing:
            continue
        remote = service.upload(release["id"], name, files[name])
        if not service.matches(tag, name, files[name], remote):
            raise ValueError("Gitee 上传后的匿名下载校验失败：" + name)
    if release.get("prerelease") and not components:
        service.request(f"/releases/{release['id']}", "PATCH", {"tag_name":tag, "name":title,
                        "body":body, "prerelease":False})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--repo", required=True, metavar="OWNER/REPO")
    parser.add_argument("--publish", action="store_true", help="Upload and publish the stable release on Gitee")
    parser.add_argument("--components", action="store_true", help="Prepare and upload the separate components tag")
    parser.add_argument("--omit-component", action="append", default=[], choices=sorted(component_store.NAMES),
                        help="Sign the Gitee catalog with records for just the files available on this mirror")
    parser.add_argument("--key", type=Path, default=Path.home()/".gta6club-publisher/components-ed25519.key")
    parser.add_argument("--notes-file", type=Path, help="UTF-8 release notes (required to publish)")
    options = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="club-gitee-release-") as work:
            if options.omit_component and not options.components:
                raise ValueError("--omit-component 仅适用于组件清单。")
            if options.components:
                files = component_files(options.directory, Path(work), options.omit_component, options.key)
                tag = component_sources.CATALOG_TAG
            else:
                files = assets(options.directory)
                tag = "v" + inspect_entry(files["GTA6Club.exe"])["version"]
                entry_name = "GTA6Club.exe"
                entry = files.pop(entry_name)
                files.update(split_assets({entry_name: entry}, Path(work)))
            for name, path in files.items():
                print(name, path.stat().st_size, file_hash(path))
            if options.publish:
                if not options.notes_file:
                    raise ValueError("发布时需要通过 --notes-file 提供发行说明。")
                body = options.notes_file.read_text(encoding="utf-8-sig").strip()
                if not body:
                    raise ValueError("发行说明为空。")
                publish(Gitee(options.repo, os.environ.get("GITEE_TOKEN")), tag, files, body)
                print(f"https://gitee.com/{options.repo}/releases/tag/{tag}")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
