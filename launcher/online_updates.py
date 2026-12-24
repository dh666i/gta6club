"""Check a publisher channel and replace the verified single-file entry point."""
import ctypes
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path, PureWindowsPath
import posixpath
import queue
import re
import secrets
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import __version__
from .paths import atomic_bytes, read_json
from .single_format import inspect_entry
from .updates import (PRODUCT, PLATFORM, _display, _json_object, _linked, _native_version,
                      _updater_lock, _wait_for_exit, _wait_list, version_key)

FORMAT = "gta6club.single-release/1"
ENTRY_NAME = "GTA 6 Club.exe"
FEED_NAME = "release.json"
MAX_EXE = 512 * 1024 * 1024
MAX_FEED = 512 * 1024
HASH = re.compile(r"[0-9a-f]{64}", re.ASCII)
TOKEN = re.compile(r"[0-9a-f]{32}", re.ASCII)
GITEE = re.compile(r"/api/v5/repos/([\w.-]+)/([\w.-]+)/releases/latest/?", re.ASCII)
GITHUB = re.compile(r"/repos/([\w.-]+)/([\w.-]+)/releases/latest/?", re.ASCII)
ASSET_NAME = "GTA6Club.exe"
# Hosts are checked concurrently. A release-index request normally entails
# two GETs, so allow both to finish within a single bounded check.
METADATA_TIMEOUT = 5
CHECK_DEADLINE = 25
MIRROR_GRACE = 4
DOWNLOAD_TIMEOUT = 10
SLOW_TRANSFER_WINDOW = 15
MIN_MIRROR_RATE = 32 * 1024
_NETWORK_ERRORS = (OSError, HTTPException, ValueError, RuntimeError)


def _hash(file):
    digest = hashlib.sha256()
    with Path(file).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_json(path, value):
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _ordinary(file):
    try:
        return stat.S_ISREG(file.lstat().st_mode) and not _linked(file)
    except FileNotFoundError:
        return False


def _plain_json(raw):
    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_json_object)
    except (ValueError, UnicodeError) as exc:
        raise ValueError("发布清单不是有效的 JSON。") from exc
    if not isinstance(obj, dict):
        raise ValueError("发布清单结构无效。")
    return obj


def _safe_filename(name, suffix):
    return (isinstance(name, str) and 0 < len(name) <= 180
            and Path(name).suffix.lower() == suffix and not PureWindowsPath(name).is_reserved()
            and not name.startswith(".") and not name.endswith((" ", "."))
            and not any(ord(c)<32 or c in '\\/:*?"<>|' for c in name))


def _origin(url):
    if not isinstance(url, str) or len(url)>4096 or any(ord(c)<32 or c=="\\" for c in url):
        raise ValueError("更新源地址无效。")
    try:
        p=urlsplit(url)
        if not p.hostname or p.username or p.password or p.fragment or not p.scheme in ("https", "http"):
            raise ValueError
        if p.scheme=="http" and p.hostname not in {"localhost","127.0.0.1","::1"}:
            raise ValueError
        return (p.scheme,p.hostname.casefold(),p.port or (443 if p.scheme=="https" else 80))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("更新地址须使用 HTTPS；本机测试可使用回环地址。") from exc


def _publisher_path(url):
    path=unquote(urlsplit(url).path)
    if (not path.startswith("/") or "\\" in path or "%" in path or any(ord(c)<32 for c in path)
            or posixpath.normpath(path)!=path or any(part in {".",".."} for part in path.split("/"))):
        raise ValueError("发布附件路径无效。")
    return path


def release_base(site, owner, repo):
    if site == "cnb":
        return f"https://cnb.cool/{owner}/{repo}/-/releases"
    return f"https://{site}.com/{owner}/{repo}/releases"


class Channel:
    """Limit metadata, payload downloads and every redirect to the publisher's origins."""
    def __init__(self, address, extra=()):
        self.address=address
        base=_origin(address)
        self.provider={"api.github.com":"GitHub", "github.com":"GitHub", "gitee.com":"Gitee",
                       "cnb.cool":"CNB"}.get(base[1],base[1])
        self.allowed={base}
        self.project=None
        segments=_publisher_path(address).strip("/").split("/")
        if base==("https","api.github.com",443):
            api=GITHUB.fullmatch(urlsplit(address).path)
            if api:self.project=("github",tuple(v.casefold() for v in api.groups()))
        elif base==("https","github.com",443) and len(segments)>=3:
            self.project=("github",tuple(v.casefold() for v in segments[:2]))
        elif base==("https","gitee.com",443):
            api=GITEE.fullmatch(urlsplit(address).path)
            if api:self.project=("gitee",tuple(v.casefold() for v in api.groups()))
            elif len(segments)>=3:self.project=("gitee",tuple(v.casefold() for v in segments[:2]))
        elif base == ("https", "cnb.cool", 443):
            if segments[2:4] != ["-", "releases"]:
                raise ValueError("更新地址无效。")
            self.project = ("cnb", tuple(segments[:2]))
            self.allowed.add(("https", "asset.cnb.cool", 443))
        if base==("https","gitee.com",443):
            self.allowed.update(("https",name,443) for name in ("foruda.gitee.com","raw.giteeusercontent.com"))
        if base in {("https","api.github.com",443),("https","github.com",443)}:
            self.allowed.update(("https",name,443) for name in
                                ("github.com","release-assets.githubusercontent.com","objects.githubusercontent.com",
                                 "github-releases.githubusercontent.com"))
        if not isinstance(extra,(list,tuple)) or len(extra)>20:
            raise ValueError("发布渠道的允许域名无效。")
        for host in extra:
            if not isinstance(host,str) or not re.fullmatch(r"[a-zA-Z0-9.-]+",host) or host.startswith("."):
                raise ValueError("发布渠道的允许域名无效。")
            self.allowed.add(("https",host.lower(),443))

    def permit(self,url):
        origin=_origin(url)
        if origin not in self.allowed:
            raise ValueError("服务器将更新指向未获发行者授权的地址。")
        if self.project and origin[1] in {"github.com","gitee.com"}:
            path=urlsplit(url).path
            if path=="/login" or path.startswith(("/login/","/users/sign_in")):
                raise ValueError("此发布需要登录。公开发行附件后即可检查更新。")
        # Source hosting platforms have many independent publishers on the same
        # HTTPS host. Redirects to another repository are never part of this feed.
        if self.project and origin[1] == "cnb.cool":
            path = _publisher_path(url)
            if not path.startswith(_publisher_path(release_base("cnb", *self.project[1])) + "/"):
                raise ValueError("附件指向不同的仓库或发行路径。")
        if self.project and origin[1] in {"api.github.com","github.com","gitee.com","raw.giteeusercontent.com"}:
            parts=_publisher_path(url).casefold().strip("/").split("/")
            if origin[1]=="api.github.com" and parts[:1]==["repos"]:parts=parts[1:]
            if origin[1]=="gitee.com" and parts[:3]==["api","v5","repos"]:parts=parts[3:]
            if tuple(parts[:2])!=self.project[1]:
                raise ValueError("发布附件指向不同的仓库。")
        return url

    def open(self, url, accept, *, headers=None, timeout=None, on_redirect=None):
        permit=self.permit
        class SamePublisher(HTTPRedirectHandler):
            def redirect_request(self,req,fp,code,msg,headers,newurl):
                destination = permit(urljoin(req.full_url,newurl))
                if on_redirect is not None:
                    on_redirect(destination)
                return super().redirect_request(req,fp,code,msg,headers,destination)
        request_headers = {"User-Agent":"GTA6Club/SingleUpdater","Accept":accept,"Cache-Control":"no-cache"}
        if headers:
            request_headers.update(headers)
        if timeout is None:
            timeout = METADATA_TIMEOUT if accept.startswith("application/json") else DOWNLOAD_TIMEOUT
        try:
            return build_opener(SamePublisher()).open(Request(permit(url),headers=request_headers),timeout=timeout)
        except HTTPError as exc:
            exc.close()
            if exc.code==404 and (GITEE.fullmatch(urlsplit(url).path) or GITHUB.fullmatch(urlsplit(url).path)):
                raise ValueError("尚未找到公开发行版，请稍后再试。") from exc
            raise ValueError("更新服务返回 HTTP " + str(exc.code) + "。") from exc
        except (URLError, OSError) as exc:
            raise ValueError("无法连接更新服务，请检查网络后重试。") from exc

    def json(self, url, **options):
        with self.open(url,"application/json, */*", **options) as response:
            raw=response.read(MAX_FEED+1)
        if len(raw)>MAX_FEED:
            raise ValueError("发布清单超出大小限制。")
        return _plain_json(raw)

    def resolve(self,asset,base=None):
        if not isinstance(asset,str) or not asset:
            raise ValueError("发布清单缺少下载地址。")
        return self.permit(urljoin(base or self.address,asset))

    def _github_latest_asset(self, owner, repo):
        # The anonymous GitHub REST quota can be exhausted for a shared IP. The
        # public latest/download endpoint redirects through the actual release
        # tag before issuing a temporary URL on GitHub's asset CDN.
        base = f"https://github.com/{owner}/{repo}/releases"
        path_prefix = f"/{owner}/{repo}/releases/download/"
        canonical = None
        tag = None

        def remember_release(url):
            nonlocal canonical, tag
            if _origin(url) != ("https", "github.com", 443):
                return
            path = _publisher_path(url)
            if path.casefold().startswith(path_prefix.casefold()) and path.endswith("/" + FEED_NAME):
                value = path[len(path_prefix):-(len(FEED_NAME) + 1)]
                version_key(value)
                tag = value
                canonical = f"{base}/download/{quote(value, safe='')}/{FEED_NAME}"

        obj = self.json(base + "/latest/download/" + FEED_NAME, on_redirect=remember_release)
        return self._tagged_feed(obj, canonical, tag)

    def _tagged_feed(self, obj, canonical, tag):
        checked = _manifest(obj)
        if canonical is None or checked["version"] != _display(tag):
            raise ValueError("发布清单的版本与发行标签不一致。")
        url = self.resolve(checked["url"], canonical)
        if unquote(url) not in {unquote(self.resolve(name, canonical)) for name in (ASSET_NAME, ENTRY_NAME)}:
            raise ValueError("发布清单没有指向本次发行的启动器。")
        checked["url"] = url
        if checked["source"]:
            source = self.resolve(checked["source"]["url"], canonical)
            if not source.startswith(canonical.rsplit("/", 1)[0] + "/") or not _safe_filename(unquote(urlsplit(source).path.rsplit("/", 1)[-1]), ".zip"):
                raise ValueError("源码附件与发行版本不一致。")
            checked["source"] = dict(checked["source"], url=source)
        return checked

    def _gitee_latest_asset(self, owner, repo):
        return self._web_latest_asset(release_base("gitee", owner, repo))

    def _web_latest_asset(self, base):
        # Both CNB and Gitee expose the stable tag via a public redirect.
        # Resolve relative names against that tag, never against a signed CDN URL.
        with self.open(base + "/latest", "text/html", timeout=METADATA_TIMEOUT) as page:
            final = self.permit(page.geturl())
        prefix = _publisher_path(base) + "/tag/"
        path = _publisher_path(final)
        if _origin(final) != _origin(base) or not path.casefold().startswith(prefix.casefold()):
            raise ValueError(self.provider + " 尚未提供公开稳定版。")
        tag = path[len(prefix):]
        if not version_key(tag)[3]:
            raise ValueError(self.provider + " 暂无可用稳定版。")
        canonical = f"{base}/download/{quote(tag, safe='')}/{FEED_NAME}"
        return self._tagged_feed(self.json(canonical), canonical, tag)

    def read(self):
        origin=_origin(self.address)
        if self.project and self.project[0] == "cnb":
            return self._web_latest_asset(release_base("cnb", *self.project[1]))
        api=None
        if origin==("https","gitee.com",443):
            api=GITEE.fullmatch(urlsplit(self.address).path)
        elif origin==("https","api.github.com",443):
            api=GITHUB.fullmatch(urlsplit(self.address).path)
        try:
            obj=self.json(self.address)
        except _NETWORK_ERRORS as exc:
            cause = exc.__cause__ or exc
            if not api or not (isinstance(cause, OSError) and (not isinstance(cause, HTTPError) or cause.code in (403, 429))):
                raise
            if self.project[0] == "gitee":
                return self._gitee_latest_asset(*api.groups())
            return self._github_latest_asset(*api.groups())
        endpoint=self.address
        if api:
            if obj.get("prerelease") or obj.get("draft") or not isinstance(obj.get("assets"),list):
                raise ValueError("当前渠道没有可用的稳定发行版。")
            owner,repo=api.groups()
            tag=obj.get("tag_name","")
            version_key(tag)
            files={}
            for entry in obj["assets"]:
                if not isinstance(entry,dict):
                    continue
                name=entry.get("name")
                is_part = (self.provider == "Gitee" and isinstance(name, str) and
                           re.fullmatch(re.escape(ASSET_NAME) + r"\.part\d{2}", name, re.ASCII))
                if name in (FEED_NAME,ASSET_NAME,ENTRY_NAME) or is_part:
                    address=self.permit(entry.get("browser_download_url"))
                    actual=unquote(urlsplit(address).path).casefold()
                    path=f"/{owner}/{repo}/releases/download/{tag}/{name}".casefold()
                    asset_host="github.com" if origin[1]=="api.github.com" else "gitee.com"
                    if _origin(address)!=("https",asset_host,443) or actual!=path or name in files:
                        raise ValueError("发行附件的位置与当前版本不符。")
                    files[name]=address
            binary=files.get(ASSET_NAME) or files.get(ENTRY_NAME)
            if FEED_NAME not in files:
                raise ValueError("此发行版缺少 release.json。")
            endpoint=files[FEED_NAME]
            manifest=self.json(endpoint)
            checked=_manifest(manifest)
            actual=self.resolve(checked["url"],endpoint)
            if not binary and self.provider == "Gitee":
                from .component_sources import gitee_parts
                parts = list(gitee_parts(ASSET_NAME, checked["size"]))
                if parts and all(name in files for name, _, _ in parts):
                    binary = self.resolve(ASSET_NAME, endpoint)
            if not binary:
                raise ValueError("此发行版的单文件程序附件不完整。")
            if checked["version"]!=_display(tag) or unquote(actual)!=unquote(binary):
                raise ValueError("发行标签或附件与发布清单不一致。")
        else:
            checked=_manifest(obj)
        checked["url"]=self.resolve(checked["url"],endpoint)
        if checked["source"]:
            checked["source"]=dict(checked["source"],url=self.resolve(checked["source"]["url"],endpoint))
        return checked


def configured_channels(bundle):
    """Read the publisher-approved mirrors of this build, including old one-URL builds."""
    path = Path(bundle) / "release-channel.json"
    if not path.is_file():
        return []
    config = read_json(path, {})
    entries = config.get("channels", [config])
    if not isinstance(entries, list) or not 1 <= len(entries) <= 8:
        raise ValueError("发行版的更新源配置无效。")
    channels = []
    seen = set()
    for row in entries:
        if not isinstance(row, dict):
            raise ValueError("发行版的更新源条目无效。")
        route = Channel(row.get("url"), row.get("allowedHosts", []))
        if route.address not in seen:
            seen.add(route.address)
            channels.append(route)
    return channels


def sole_cnb(bundle):
    channels = configured_channels(bundle)
    if len(channels) == 1 and channels[0].project and channels[0].project[0] == "cnb":
        return channels[0]
    return None


def _latest_from_channels(channels):
    results = queue.Queue()

    def probe(channel):
        try:
            data = channel.read()
        except _NETWORK_ERRORS as exc:
            results.put((channel, None, str(exc)))
        else:
            results.put((channel, data, None))

    deadline = time.monotonic() + CHECK_DEADLINE
    for channel in channels:
        threading.Thread(target=probe, args=(channel,), name="Club release " + channel.provider, daemon=True).start()
    available, errors = [], []
    for _ in channels:
        try:
            channel, data, error = results.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            errors.append("更新源响应超时")
            break
        if error is not None:
            errors.append(channel.provider + " " + error)
        else:
            available.append((channel, data))
            if len(available) == 1:
                deadline = min(deadline, time.monotonic() + MIRROR_GRACE)
    if not available:
        raise ValueError("暂时无法检查更新，请检查网络后重试。") from ValueError("　".join(errors))
    newest = max(version_key(data["version"]) for _, data in available)
    matches = [(channel, data) for channel, data in available if version_key(data["version"]) == newest]
    hashes = {(data["size"], data["sha256"]) for _, data in matches}
    if len(hashes) != 1:
        raise ValueError("发布源中的同版本程序校验值不一致，请稍后重新检查更新。")
    # Prefer CNB for identical bytes. Preserve response order for the fallbacks.
    return sorted(matches, key=lambda pair: pair[0].provider != "CNB")


def _manifest(value):
    if value.get("format")!=FORMAT or value.get("product")!=PRODUCT or value.get("platform")!=PLATFORM:
        raise ValueError("发布清单的产品或平台与 GTA 6 Club Windows x64 不一致。")
    v=_display(value.get("version"))
    item=value.get("asset")
    if not isinstance(item,dict):
        raise ValueError("发布清单缺少单文件程序。")
    if type(item.get("size"))!=int or not 0<item["size"]<=MAX_EXE or not HASH.fullmatch(str(item.get("sha256",""))):
        raise ValueError("发布清单的文件大小或 SHA-256 无效。")
    url=item.get("url")
    if not isinstance(url,str) or not url:
        raise ValueError("发布清单未指定程序文件。")
    source=value.get("source")
    if source is not None and (not isinstance(source,dict) or not isinstance(source.get("url"),str)
                               or not HASH.fullmatch(str(source.get("sha256",""))) or type(source.get("size"))!=int
                               or not 0<source["size"]<=MAX_EXE):
        raise ValueError("随附的源代码记录无效。")
    result={"version":v,"url":url,"size":item["size"],"sha256":item["sha256"],"source":source}
    delta=value.get("delta")
    if (isinstance(delta,dict) and type(delta.get("size")) is int and 0<delta["size"]<item["size"]
            and all(HASH.fullmatch(str(delta.get(key,""))) for key in ("base","sha256"))):
        result["delta"]=delta
    return result


def _windows_product(file):
    from ctypes import wintypes as w
    dll=ctypes.WinDLL("version",use_last_error=True)
    dll.GetFileVersionInfoSizeW.argtypes=[w.LPCWSTR,ctypes.POINTER(w.DWORD)]
    dll.GetFileVersionInfoW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ctypes.c_void_p]
    dll.VerQueryValueW.argtypes=[ctypes.c_void_p,w.LPCWSTR,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(w.UINT)]
    size=dll.GetFileVersionInfoSizeW(str(file),None)
    if not 0<size<=1024*1024:
        return ""
    buf=ctypes.create_string_buffer(size)
    if not dll.GetFileVersionInfoW(str(file),0,size,buf):
        return ""
    value,length=ctypes.c_void_p(),w.UINT()
    if dll.VerQueryValueW(buf,r"\VarFileInfo\Translation",ctypes.byref(value),ctypes.byref(length)):
        data=ctypes.string_at(value,length.value)
        for i in range(0,len(data)-3,4):
            lang,code=struct.unpack_from("<HH",data,i)
            key=f"\\StringFileInfo\\{lang:04x}{code:04x}\\ProductName"
            if dll.VerQueryValueW(buf,key,ctypes.byref(value),ctypes.byref(length)) and length.value:
                return ctypes.wstring_at(value).rstrip("\x00")
    return ""


def verify_release_file(file,version):
    if not _ordinary(file):
        raise ValueError("单文件程序不是普通文件。")
    overlay=inspect_entry(file,verify=True)
    if _display(overlay["version"])!=_display(version):
        raise ValueError("程序内嵌版本与发布清单不一致。")
    with file.open("rb") as stream:
        stream.seek(60)
        pe=struct.unpack("<I",stream.read(4))[0]
        stream.seek(pe)
        if stream.read(6)!=b"PE\0\0\x64\x86":
            raise ValueError("程序不是 Windows x64 单文件。")
    if os.name=="nt" and (_native_version(file)!=version_key(version)[:3] or _windows_product(file)!=PRODUCT):
        raise ValueError("Windows 程序标识或文件版本与发行版本不一致。")


def _record(path):
    if not _ordinary(path):return None
    return {"sha256":_hash(path),"size":path.stat().st_size}


def _copy_verified(source,destination,expected):
    with tempfile.NamedTemporaryFile(dir=str(destination.parent),prefix=".gta6club-",suffix=".tmp",delete=False) as handle:
        temp=Path(handle.name)
    try:
        shutil.copyfile(source,temp)
        if _record(temp)!=expected:raise ValueError("暂存程序校验失败。")
        os.replace(temp,destination)
    finally:
        temp.unlink(missing_ok=True)


def _ensure_dir(path):
    if path.is_symlink() or (path.exists() and (_linked(path) or not path.is_dir())):
        raise ValueError("更新目录被链接或其他文件占用。")
    path.mkdir(exist_ok=True,parents=True)


def _state_path(local):
    return local/"exe-updater"/"job.json"


def _result_path(local):
    return local/"exe-updater"/"last-result.json"


def _job_paths(local, nonce):
    if not isinstance(nonce,str) or not TOKEN.fullmatch(nonce):
        raise ValueError("更新事务无效。")
    root=local/"exe-updater"
    return root/nonce/"next.exe",root/nonce/"previous.exe",root/(nonce+".ack.json"),root/(nonce+".child.json")


def _spawn(exe,cwd,args=(),env=None):
    process = subprocess.Popen([str(exe),*args],cwd=str(cwd),env=env,stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,
                               creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    threading.Thread(target=process.wait, name="club-update-child", daemon=True).start()


def _actual_pending(local,entry):
    path=_state_path(local)
    if not path.is_file():return None
    job=read_json(path,{})
    if job.get("entry")!=str(entry):
        # Windows may start an 8.3 path using its long spelling. Acknowledge only the
        # same on-disk file, including for jobs created by older launcher versions.
        saved = job.get("entry")
        if not isinstance(saved, str) or not Path(saved).is_absolute():
            return None
        try:
            if not entry.samefile(saved):
                return None
        except OSError:
            return None
    _job_paths(local,job.get("nonce"))
    return job


def _acknowledged(ack_file,job):
    try:
        data=read_json(ack_file,{}) if _ordinary(ack_file) else {}
    except (ValueError,OSError):
        return False
    return data.get("nonce")==job["nonce"] and data.get("sha256")==job["after"]["sha256"]


def _close_child(file):
    if os.name!="nt" or not _ordinary(file):return
    from ctypes import wintypes as w
    from .runtime import _started_ticks
    child=read_json(file,{})
    pid=child.get("pid");ticks=child.get("startedTicks")
    if not isinstance(pid,int) or not isinstance(ticks,int) or _started_ticks(pid)!=ticks:return
    user=ctypes.WinDLL("user32",use_last_error=True)
    user.GetWindowThreadProcessId.argtypes=(w.HWND,ctypes.POINTER(w.DWORD))
    user.PostMessageW.argtypes=(w.HWND,w.UINT,w.WPARAM,w.LPARAM)
    callback=ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
    user.EnumWindows.argtypes=(callback,w.LPARAM)
    @callback
    def visit(hwnd,_):
        owner=w.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value==pid:user.PostMessageW(hwnd,0x0010,0,0)
        return True
    user.EnumWindows(visit,0)
    deadline=time.monotonic()+4
    while time.monotonic()<deadline and _started_ticks(pid)==ticks:
        time.sleep(.1)


def _finish(local,job,ok,message):
    _atomic_json(_result_path(local),{"ok":ok,"version":job["version"],"message":message})
    _state_path(local).unlink(missing_ok=True)
    nxt,backup,ack,child=_job_paths(local,job["nonce"])
    for file in (nxt,backup,ack,child):file.unlink(missing_ok=True)
    try:nxt.parent.rmdir()
    except OSError:pass


def apply_single(local,entry,nonce,*,launch=_spawn,wait=_wait_for_exit,timeout=55):
    """Run outside the cached app. Only replace the clicked EXE, never overwrite the app cache."""
    lock_root=local/"exe-updater"
    with _updater_lock(lock_root,wait=True):
        job=_actual_pending(local,entry)
        if not job or job.get("nonce")!=nonce:return False
        nxt,backup,ack,child=_job_paths(local,nonce)
        if _linked(entry.parent) or not _ordinary(entry):
            raise ValueError("启动器位置已改变，自动更新已停止。")
        current=_record(entry)
        if current not in (job["before"],job["after"]):
            raise ValueError("启动器文件在更新期间发生变化，已保留该文件。")
        if _acknowledged(ack,job) and current==job["after"]:
            _finish(local,job,True,"新版已就绪。")
            return True
        try:
            wait(job.get("wait",[]))
            current=_record(entry)
            if current not in (job["before"],job["after"]):raise ValueError("目标程序在等待期间发生变化。")
            if current==job["before"]:
                verify_release_file(nxt,job["version"])
                _copy_verified(nxt,entry,job["after"])
            env=dict(os.environ, GTA6CLUB_UPDATE_ACK=nonce, GTA6CLUB_UPDATE_TARGET=job["after"]["sha256"],
                     PYINSTALLER_RESET_ENVIRONMENT="1")
            launch(entry,entry.parent,(),env)
            deadline=time.monotonic()+timeout
            while time.monotonic()<deadline:
                if _acknowledged(ack,job):
                    _finish(local,job,True,"已更新并重新打开 GTA 6 Club。")
                    return True
                time.sleep(.15)
            raise ValueError("新版未能就绪。")
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            current=_record(entry)
            if current==job["after"]:
                _close_child(child)
                _copy_verified(backup,entry,job["before"])
            elif current!=job["before"]:
                raise ValueError("启动器文件已发生变化，保留文件和备份供恢复。") from exc
            msg="更新未完成，已保留原版本。"+str(exc)
            _finish(local,job,False,msg[:280])
            # No new process should be started while still waiting for the old running instance.
            try:
                clean={k:v for k,v in os.environ.items() if k not in ("GTA6CLUB_UPDATE_ACK","GTA6CLUB_UPDATE_TARGET")}
                launch(entry,entry.parent,(),dict(clean,PYINSTALLER_RESET_ENVIRONMENT="1"))
            except OSError:pass
            return False


class OnlineUpdates:
    def __init__(self,paths,current=__version__,entry=None,*,helper_start=None):
        self.paths=paths
        self.current=_display(current)
        supplied=entry if entry is not None else os.environ.get("GTA6CLUB_ENTRY_EXE")
        self.entry=Path(supplied).absolute() if supplied else None
        self.helper_start=helper_start or _spawn
        self._lock=threading.RLock()
        self._state="unchecked"
        self._source="none"
        self._provider=""
        self._routes=[]
        self._candidate=None
        self._message=""
        self._checked=False
        self._checking=None

    def _local_feed(self):
        if self.entry:
            for feed in (self.entry.parent/"updates"/FEED_NAME,self.entry.parent/FEED_NAME):
                if _ordinary(feed) and not _linked(feed.parent):return feed
        return None

    def _result(self):
        last=read_json(_result_path(self.paths.local),{})
        entry=self.entry
        last=last if isinstance(last,dict) and isinstance(last.get("ok"),bool) else None
        public=None
        if self._candidate:
            public={k:self._candidate[k] for k in ("version","size","sha256","token")}
            public["name"]=ENTRY_NAME
        configured=(self.paths.bundle/"release-channel.json").is_file()
        return {"currentVersion":self.current,"state":self._state,"source":self._source,"provider":self._provider,
                "configured":configured,"canInstall":bool(entry),"candidate":public,"message":self._message,
                "checked":self._checked,"sourceUrl":self._source_url(),"lastResult":last}

    def _source_url(self):
        if self._candidate and self._candidate["source"]:
            return self._candidate["source"]["url"]
        sub=read_json(self.paths.bundle/"licenses/source-access.json",{})
        return sub.get("url") if isinstance(sub,dict) else None

    def status(self):
        with self._lock:
            if self._state=="applying" and not _state_path(self.paths.local).exists():
                self._state="unchecked";self._candidate=None;self._message=""
            if self.entry:
                job=_actual_pending(self.paths.local,self.entry)
                if (job and job.get("before") and job.get("after") and self._state!="applying"
                        and version_key(job["version"]) > version_key(self.current)):
                    self._state="available"
                    self._candidate={"version":job["version"],"size":job["after"]["size"],
                                     "sha256":job["after"]["sha256"],"source":None,"token":job["nonce"]}
                    self._message="上次更新尚未完成，可继续更新。"
                    return self._result()
            if self._state=="unchecked":
                if (self.paths.bundle/"release-channel.json").is_file():
                    self._source="online"
                elif self._local_feed():
                    self._source="local"
                else:
                    self._state="unconfigured";self._message="当前版本暂不支持在线更新。"
            return self._result()

    def _read_local(self,feed):
        with feed.open("rb") as f:raw=f.read(MAX_FEED+1)
        if len(raw)>MAX_FEED:raise ValueError("本地发行清单超出大小限制。")
        data=_manifest(_plain_json(raw))
        # Local prepublication test only: only adjacent, named release files may be read.
        for row,suffix in [(data,".exe"),(data.get("source"),".zip")]:
            if not row:continue
            uri=row["url"]
            plain=unquote(uri)
            if not _safe_filename(plain,suffix):raise ValueError("本地发行清单须引用同目录的发行文件。")
            row["url"]=str(feed.parent/plain)
        return data

    def _begin_check(self):
        with self._lock:
            if self._checking is not None:
                return self._checking
            if self._state=="applying" or self.entry and _actual_pending(self.paths.local,self.entry):
                return None
            done = threading.Event()
            self._checking = done
            self._state = "checking"
            self._message = "正在检查更新。"
            self._provider = ""
            try:
                threading.Thread(target=self._check_worker, args=(done,), name="Club update check", daemon=True).start()
            except RuntimeError:
                self._checking = None
                self._state = "error"
                self._message = "暂时无法开始更新检查，请重试。"
                done.set()
            return done

    def start_check(self):
        self._begin_check()
        return self.status()

    def check(self):
        done = self._begin_check()
        if done is not None:
            done.wait()
        return self.status()

    def _read_release(self):
        channels = configured_channels(self.paths.bundle)
        if channels:
            matches = _latest_from_channels(channels)
            channel, release = matches[0]
            routes = [(ch, data["url"]) for ch, data in matches]
            return release, routes, "online", channel.provider
        local = self._local_feed()
        if local:
            return self._read_local(local), [], "local", ""
        return None, [], "none", ""

    def _check_worker(self, done):
        routes, release = [], None
        source, provider = "none", ""
        state, message = "unconfigured", "当前版本暂不支持在线更新。"
        try:
            release, routes, source, provider = self._read_release()
            if release:
                version = version_key(release["version"])
                current = version_key(self.current)
                state = "available" if version > current else ("current" if version == current else "ahead")
                message = {"available":"新版本已发布。","current":"已是最新版本。",
                           "ahead":"当前版本已领先公开版。"}[state]
        except _NETWORK_ERRORS as exc:
            state, message = "error", str(exc)
            if (self.paths.bundle / "release-channel.json").is_file():
                source = "online"
            elif self._local_feed():
                source = "local"
        with self._lock:
            if release:
                previous = self._candidate
                if previous and all(previous[k] == release[k] for k in ("version","size","sha256")):
                    release["token"] = previous["token"]
                else:
                    release["token"] = secrets.token_hex(16)
            self._checked = True
            self._source, self._provider = source, provider
            self._candidate, self._routes = release, routes
            self._state, self._message = state, message
            self._checking = None
            done.set()

    def acknowledge(self):
        folder = self.paths.local/"exe-updater"
        if self.entry and os.environ.get("GTA6CLUB_DISTRIBUTION")=="single":
            try:
                token = folder/("boot-"+self.current.lstrip("v")+".count")
                if _ordinary(token) and not _linked(folder):
                    token.unlink()
            except OSError:
                pass
        nonce=os.environ.get("GTA6CLUB_UPDATE_ACK","")
        target=os.environ.get("GTA6CLUB_UPDATE_TARGET","")
        if not self.entry or not TOKEN.fullmatch(nonce) or not HASH.fullmatch(target):
            return False
        job=_actual_pending(self.paths.local,self.entry)
        if not job or job["nonce"]!=nonce or job["version"]!=self.current or job["after"]["sha256"]!=target:
            return False
        _,_,ack,_=_job_paths(self.paths.local,nonce)
        if not _ordinary(ack):
            if _record(self.entry)!=job["after"]:
                return False
            # Retain exactly one verified recovery copy beyond the initial update handshake.
            try:
                backup=_job_paths(self.paths.local,nonce)[1]
                _ensure_dir(folder)
                if _record(backup)==job["before"]:
                    _copy_verified(backup,folder/"last-good.exe",job["before"])
                    atomic_bytes(folder/"last-good.txt",(self.current.lstrip("v")+"\n"+target+"\n"+job["before"]["sha256"]).encode("ascii"))
            except (OSError,ValueError):
                pass
            _atomic_json(ack,{"nonce":nonce,"sha256":target})
        return True

    def _helper(self,job):
        helper=self.paths.local/"exe-updater"/"GTA6ClubUpdater.exe"
        binary=self.paths.bundle/"desktop"/"backend.exe"
        expected=_record(binary)
        if not expected:raise ValueError("缺少本地更新服务，请重新打开启动器。")
        if _record(helper)!=expected:_copy_verified(binary,helper,expected)
        env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT="1")
        self.helper_start(helper,helper.parent,("--apply-exe-update",str(self.entry),job["nonce"]),env)

    @staticmethod
    def _copy_download(stream, item, dest, *, has_alternate=False):
        with dest.open("xb") as output:
            actual=0;checksum=hashlib.sha256()
            read = getattr(stream, "read1", stream.read)
            window = time.monotonic()
            window_bytes = 0
            while actual<item["size"]:
                # read1 returns data from a single socket read, allowing the
                # downloader to notice a trickle even before a full block arrives.
                data=read(min(1<<20,item["size"]-actual))
                if not data:break
                actual+=len(data);checksum.update(data);output.write(data)
                if has_alternate:
                    elapsed = time.monotonic() - window
                    if elapsed >= SLOW_TRANSFER_WINDOW:
                        if actual < item["size"] and (actual - window_bytes) / elapsed < MIN_MIRROR_RATE:
                            raise TimeoutError("此线路下载过慢，正在切换。")
                        window = time.monotonic()
                        window_bytes = actual
            if actual!=item["size"] or stream.read(1) or checksum.hexdigest()!=item["sha256"]:
                raise ValueError("更新文件损坏或与发布清单不符，原程序未受影响。")
            output.flush();os.fsync(output.fileno())

    def _download(self,item,dest):
        if item.get("delta"):
            from .delivery import try_patch
            if try_patch(self,item,dest):
                return
        if self._source == "local":
            path=Path(item["url"])
            if not _ordinary(path):raise ValueError("找不到本地发行文件。")
            with path.open("rb") as stream:
                self._copy_download(stream, item, dest)
            return
        errors = []
        for index, (channel, url) in enumerate(self._routes):
            try:
                from .component_sources import GITEE_ASSET_LIMIT
                if channel.provider == "Gitee" and item["size"] > GITEE_ASSET_LIMIT and url.endswith("/" + ASSET_NAME):
                    from .component_updates import _download_gitee_parts
                    _download_gitee_parts(channel, dict(item, asset=ASSET_NAME), dest, lambda *_: None, release_url=url)
                else:
                    with channel.open(url, "application/octet-stream") as stream:
                        self._copy_download(stream, item, dest, has_alternate=index + 1 < len(self._routes))
            except _NETWORK_ERRORS as exc:
                dest.unlink(missing_ok=True)
                errors.append(channel.provider + " " + str(exc))
                continue
            self._provider = channel.provider
            return
        detail = "　".join(errors)
        if "SHA-256" in detail or "校验失败" in detail or "更新文件损坏" in detail:
            raise ValueError("更新包损坏（SHA-256 校验失败），已保留原版本。请重新下载。") from ValueError(detail)
        raise ValueError("更新未完成，原版本已保留。请稍后重试。") from ValueError(detail)

    def install(self,token):
        with self._lock, _updater_lock(self.paths.local/"exe-updater"):
            item=self._candidate
            if self._state!="available" or not item or token!=item["token"]:
                raise ValueError("请先检查更新，并选择可用的新版。")
            if not self.entry or not self.entry.is_absolute():
                raise ValueError("请使用单文件版本进行自动更新。")
            from .runtime import game_running
            if game_running():raise ValueError("请先退出游戏，再更新启动器。")
            root=self.paths.local/"exe-updater";_ensure_dir(root)
            jobfile=_state_path(self.paths.local)
            if jobfile.exists():
                pending=_actual_pending(self.paths.local,self.entry)
                if not pending:raise ValueError("另一份单文件程序还有待完成的更新。")
                if _record(self.entry) not in (pending["before"],pending["after"]):
                    raise ValueError("入口文件已经变化，无法继续此更新。")
                pending["wait"]=_wait_list()
                _atomic_json(jobfile,pending)
                self._helper(pending);self._state="applying";return self._result()
            verify_release_file(self.entry,self.current)
            # Check for a writable original path before closing a working launcher.
            with tempfile.NamedTemporaryFile(dir=str(self.entry.parent),prefix=".club-write-test-"):pass
            nonce=secrets.token_hex(16)
            after={k:item[k] for k in ("sha256","size")}
            nxt,backup,_,_=_job_paths(self.paths.local,nonce)
            nxt.parent.mkdir()
            try:
                self._download(item,nxt)
                verify_release_file(nxt,item["version"])
                before=_record(self.entry)
                _copy_verified(self.entry,backup,before)
                job={"format":FORMAT,"entry":str(self.entry),"nonce":nonce,"before":before,"after":after,
                     "version":item["version"],"wait":_wait_list()}
                _atomic_json(jobfile,job)
                try:self._helper(job)
                except BaseException:
                    jobfile.unlink(missing_ok=True);raise
            except BaseException:
                if not jobfile.exists():
                    for file in (nxt,backup):file.unlink(missing_ok=True)
                    try:nxt.parent.rmdir()
                    except OSError:pass
                raise
            self._state="applying";self._message="新版本已准备，正在重新启动。"
            return self._result()


def helper_main(args):
    if len(args)!=2 or not Path(args[0]).is_absolute() or not TOKEN.fullmatch(args[1]):return 2
    local=Path(os.environ["LOCALAPPDATA"])/"GTA6Club"
    try:
        return 0 if apply_single(local,Path(args[0]),args[1]) else 1
    except (OSError,ValueError,RuntimeError) as exc:
        try:_atomic_json(_result_path(local),{"ok":False,"message":"更新未完成："+str(exc)[:220]})
        except OSError:pass
        return 2

