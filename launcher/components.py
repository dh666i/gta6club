"""Inspect official component releases for the channels used by GTA 6 Club."""
import ctypes
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
import gzip
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import zlib
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .fidelityfx import FidelityFX, LOADER
from .graphics_sdk import GraphicsSDK
from .mods import Mods
from .paths import atomic_bytes, read_json
from .runtime import Runtime
from .updates import version_key


_LARP = "larpcity/larp"
LARP_SITE = "https://git.larpcity.xyz/" + _LARP
LARP_RELEASES = "https://git.larpcity.xyz/api/v1/repos/" + _LARP + "/releases?limit="
_DARNER = "TrustNo1/Darner"
_DARNER_API = "https://git.gtahub.st/api/v1/repos/TrustNo1/Darner/releases?limit=20"
_GHST = "ghstace/ghst-trainer"
_API = "https://api.github.com/repos/"
_COMPONENTS = (
    ("larp", "LARP", "Windows NVIDIA · 含候选版", _LARP),
    ("darner", "Darner", "Windows x64", _DARNER),
    ("ghst", "GHST 中文修改器", "上游源码标签", _GHST),
)
# LARP uses suffixed tags for dedicated AMD/Linux/experimental channels.
_TAG = re.compile(r"v\d+\.\d+\.\d+(?:-(?:rc|alpha|beta)\.\d+)?", re.ASCII)
_LARP_TAG = re.compile(r"(v\d+\.\d+(?:\.\d+)?)(-amd)?(-(?:rc|alpha|beta)\.\d+)?", re.ASCII)
_DARNER_TAG = re.compile(r"v(\d{4})\.(\d{2})\.(\d{2})\.(\d+)", re.ASCII)
_SHA = re.compile(r"[a-fA-F0-9]{40}", re.ASCII)
_LIBRARIES = (
    ("WebView2 SDK", "desktop/Microsoft.Web.WebView2.Core.dll"),
    ("Direct3D 12 Agility", "bin/D3D12/D3D12Core.dll"),
    ("NVIDIA DLSS", "bin/dlss/nvngx_dlss.dll"),
    ("NVIDIA DLSS 帧生成", "bin/dlss/nvngx_dlssg.dll"),
    ("NVIDIA Streamline", "bin/dlss/sl.common.dll"),
    ("AMD FSR 超分辨率", "bin/fsr/amd_fidelityfx_upscaler_dx12.dll"),
    ("AMD FSR 帧生成", "bin/fsr/amd_fidelityfx_framegeneration_dx12.dll"),
)


def _tag(v):
    if not isinstance(v, str) or not _TAG.fullmatch(v):
        return None
    try:
        return version_key(v)
    except ValueError:
        return None


def _release_key(tag, channel):
    if not isinstance(tag, str) or len(tag) > 100:
        return None
    if channel in ("larp", "larp-amd"):
        match = _LARP_TAG.fullmatch(tag)
        if not match or match[2] and channel != "larp-amd":
            return None
        # Only pad the comparison key. Release URLs must use the author's exact tag.
        base = match[1] + (".0" if match[1].count(".") == 1 else "")
        return _tag(base + (match[3] or ""))
    if channel == "darner":
        match = _DARNER_TAG.fullmatch(tag)
        return tuple(map(int, match.groups())) if match else None
    return _tag(tag)


def _larp_assets(ident, tag, kind="FULL"):
    if ident == "larp":
        return (f"larp-{tag}-windows-{kind}.zip", f"larp-{tag}-windows-nvidia-{kind}.zip")
    # Unified AMD releases have used both vX.Y-amd-rc.N and vX.Y-rc.N-amd.
    base, sep, suffix = tag.partition("-")
    versions = (tag,) if "-amd" in tag else (base + "-amd" + sep + suffix,)
    if sep and "-amd" not in tag:
        versions += (tag + "-amd",)
    return tuple(f"larp-{v}-windows-amd-{kind}.zip" for v in versions)


def _project_url(repo):
    if repo == _LARP:
        return LARP_SITE
    host = "https://git.gtahub.st/" if repo == _DARNER else "https://github.com/"
    return host + repo


def _read(url):
    if url.startswith(LARP_SITE + "/releases/download/") or url.startswith(LARP_RELEASES):
        from .online_updates import Channel
        sums = url.endswith("/SHA256SUMS.txt")
        limit = 65536 if sums else 4 << 20
        with Channel(url).open(url, "*/*" if sums else "application/json", timeout=9) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("作者发布信息过大。")
        return data.decode("utf-8-sig") if sums else json.loads(data)
    request = Request(url, headers={"User-Agent": "GTA6Club-component-check",
                                    "Accept": "application/json", "Cache-Control": "no-cache",
                                    "Accept-Encoding": "gzip"})
    limit = 4 * 1024 * 1024
    try:
        with urlopen(request, timeout=9) as response:
            if response.headers.get("Content-Encoding", "").lower() == "gzip":
                with gzip.GzipFile(fileobj=response) as payload:
                    data = payload.read(limit + 1)
            else:
                data = response.read(limit + 1)
    except HTTPError as exc:
        raise ValueError("作者的发布源返回 HTTP " + str(exc.code)) from exc
    except (HTTPException, URLError, OSError, EOFError, zlib.error) as exc:
        raise ValueError("暂时无法连接作者的发布源") from exc
    if len(data) > limit:
        raise ValueError("版本列表过大")
    return json.loads(data)


def _row(repo, tag, date=None, tagged=None):
    return {"version": tag, "publishedAt": date, "taggedAt": tagged,
            "sourceUrl": _project_url(repo) + ("/releases/tag/" if date else "/tree/") + quote(tag, safe="")}


def _releases(data, ident, repo):
    if not isinstance(data, list):
        return []
    matches = []
    for item in data:
        if not isinstance(item, dict) or item.get("draft"):
            continue
        tag = item.get("tag_name")
        if _release_key(tag, ident) is None:
            continue
        assets = item.get("assets")
        if not isinstance(assets, list):
            continue
        names = {a["name"].lower() for a in assets
                 if isinstance(a, dict) and isinstance(a.get("name"), str)}
        if ident in ("larp", "larp-amd"):
            if tag == "v1.4.0-rc.1":  # Withdrawn by the author.
                continue
            valid = any(name.lower() in names for kind in ("FULL", "UPDATE")
                        for name in _larp_assets(ident, tag, kind))
        elif ident == "darner":
            valid = "darner.exe" in names and not item.get("prerelease")
        elif ident == "ghst":
            valid = "ghst-trainer.dll" in names
        else:
            continue
        if valid:
            matches.append(dict(_row(repo, tag, item.get("published_at")), stable=not item.get("prerelease")))
    return sorted(matches, key=lambda a: _release_key(a["version"], ident), reverse=True)


def _channel_key(item):
    return "larp-amd" if item["id"] == "larp" and item.get("variant") == "amd" else item["id"]


def _four_part_version(path):
    if os.name != "nt" or not path.is_file():
        return None
    st = path.stat()
    return _win_file_version(str(path), st.st_size, st.st_mtime_ns)


@lru_cache(maxsize=32)
def _win_file_version(path, size, mtime):
    from ctypes import wintypes as w
    api = ctypes.WinDLL("version", use_last_error=True)
    api.GetFileVersionInfoSizeW.argtypes = (w.LPCWSTR, ctypes.POINTER(w.DWORD))
    api.GetFileVersionInfoSizeW.restype = w.DWORD
    api.GetFileVersionInfoW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p)
    api.GetFileVersionInfoW.restype = w.BOOL
    api.VerQueryValueW.argtypes = (ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(w.UINT))
    api.VerQueryValueW.restype = w.BOOL

    dummy = w.DWORD()
    length = api.GetFileVersionInfoSizeW(path, ctypes.byref(dummy))
    if not length:
        return None
    data = ctypes.create_string_buffer(length)
    ptr, count = ctypes.c_void_p(), w.UINT()
    if not api.GetFileVersionInfoW(path, 0, length, data):
        return None
    if not api.VerQueryValueW(data, "\\", ctypes.byref(ptr), ctypes.byref(count)) or count.value < 16:
        return None
    nums = ctypes.cast(ptr, ctypes.POINTER(w.DWORD))
    if nums[0] != 0xFEEF04BD:
        return None
    hi, lo = nums[2], nums[3]
    return ".".join(map(str, (hi >> 16, hi & 0xffff, lo >> 16, lo & 0xffff)))


class Components:
    def __init__(self, paths, fetch=_read, runtime=None):
        self.paths = paths
        self.fetch = fetch
        self.runtime = runtime
        self.cache = paths.local / "component-versions.json"

    def _local(self, selection=None):
        manifest = read_json(self.paths.bundle / "runtime" / "Larp" / "manifest.json", {})
        if selection is None:
            if self.runtime is None:
                self.runtime = Runtime(self.paths)
            selection = self.runtime.engines()
        engines = {item["id"]: item for item in selection["items"]}
        mods = {i["id"]: i for i in Mods(self.paths).list()["items"]}
        installed = {}
        for ident, label, channel, repo in _COMPONENTS:
            engine = engines.get(ident)
            if engine is not None:
                version, ready = engine.get("version"), engine["ready"]
                if ident == "larp":
                    channel = f"Windows {engine['variant'].upper()} · 含候选版"
            else:
                item = mods.get(ident, {})
                version = manifest.get("trainerVersion") if ident == "ghst" else item.get("version")
                ready = item.get("installed") or item.get("bundled", False)
            installed[ident] = {"id": ident, "name": label, "channel": channel, "ready": bool(ready),
                                "installedVersion": version if ready else None,
                                "sourceUrl": _project_url(repo) + "/releases"}
            if engine is not None:
                installed[ident].update(active=ident == selection["selected"], variant=engine["variant"],
                                        path=str(engine["path"]) if ready and engine.get("path") else None)
        return manifest, installed

    def _result(self, local, lookup):
        records = lookup.get("results", {})
        items = []
        for ident, label, channel, repo in _COMPONENTS:
            if ident not in local:
                continue
            row = dict(local[ident])
            channel_key = _channel_key(row)
            upstream = records.get(channel_key, {}) if isinstance(records, dict) else {}
            if not isinstance(upstream, dict):
                upstream = {}
            latest = upstream.get("version")
            level = _release_key(latest, channel_key)
            installed = _release_key(row["installedVersion"], channel_key)
            row.update(latestVersion=latest if level is not None else None,
                       publishedAt=upstream.get("publishedAt"), taggedAt=upstream.get("taggedAt"),
                       stableVersion=upstream.get("stableVersion"), message=upstream.get("message", ""),
                       lastVerifiedAt=upstream.get("lastVerifiedAt"), stale=bool(upstream.get("stale")))
            if level is not None:
                row["sourceUrl"] = _row(repo, latest, row["publishedAt"])["sourceUrl"]
            if not upstream or not lookup.get("checkedAt"):
                state = "unchecked"
            elif level is None or upstream.get("unverified"):
                state = "unknown"
            elif not row["ready"]:
                state = "notInstalled"
            elif installed is None:
                state = "unknown"
            elif level > installed:
                state = "update"
            elif level < installed:
                state = "ahead"
            else:
                state = "current"
            row["status"] = state
            items.append(row)
        gpu = GraphicsSDK(self.paths).status()
        fsr = FidelityFX(self.paths)
        root = Path(local.get("larp", {}).get("path") or self.paths.bundle / "runtime/Larp")
        libraries = []
        for name, rel in _LIBRARIES:
            file = (self.paths.bundle if rel.startswith("desktop/") else root) / rel
            if rel.startswith("bin/dlss/") and gpu["ready"]:
                file = Path(gpu["path"]) / file.name
            elif rel.startswith("bin/fsr/") and not file.is_file():
                directory = fsr.locate((LOADER, file.name))
                if directory is not None:
                    file = directory / file.name
            libraries.append({"name": name, "version": _four_part_version(file)})
        return {"checkedAt": lookup.get("checkedAt"), "items": items, "libraries": libraries}

    def _lookup(self):
        try:
            return read_json(self.cache, {})
        except (OSError, ValueError):
            return {}

    def installed(self, selection=None):
        """Read local manifests and the last completed online check without network I/O."""
        _, local = self._local(selection)
        return self._result(local, self._lookup())

    def check(self):
        manifest, local = self._local()
        components = [entry for entry in _COMPONENTS if entry[0] in local]
        urls = {repo: _DARNER_API if repo == _DARNER else _API + repo + "/releases?per_page=50"
                for _, _, _, repo in components}
        if _LARP in urls:
            urls[_LARP] = LARP_RELEASES + "12"
        if "ghst" in local:
            urls["tags"] = _API + _GHST + "/tags?per_page=50"
        trainer_tag = manifest.get("trainerVersion")
        if "ghst" in local and _tag(trainer_tag) is not None:
            urls["trainerCommit"] = _API + _GHST + "/commits/" + trainer_tag + "?club=component-version"
        remote, errors = {}, {}
        with ThreadPoolExecutor(max_workers=len(urls)) as pool:
            future = {source: pool.submit(self.fetch, url) for source, url in urls.items()}
            for source, job in future.items():
                try:
                    value = job.result()
                    if not isinstance(value, dict if source == "trainerCommit" else list):
                        raise ValueError("版本列表格式无效")
                    remote[source] = value
                except (ValueError, OSError) as exc:
                    errors[source] = str(exc)
        previous = self._lookup()
        old = previous.get("results", {})
        results = dict(old) if isinstance(old, dict) else {}
        results.pop("vicetrack", None)
        results.pop("ghst-previews", None)
        checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for ident, label, channel, repo in components:
            channel_key = _channel_key(local[ident])
            releases = _releases(remote.get(repo), channel_key, repo)
            stable = next((r["version"] for r in releases if r["stable"]), None)
            candidates = list(releases)
            if ident == "ghst":
                for entry in remote.get("tags", []):
                    if (isinstance(entry, dict) and _tag(entry.get("name")) is not None
                            and isinstance(entry.get("commit"), dict)
                            and _SHA.fullmatch(str(entry["commit"].get("sha", "")))):
                        candidates.append(_row(repo, entry["name"]))
                explicit = remote.get("trainerCommit", {})
                if explicit and explicit.get("sha") == manifest.get("trainerCommit"):
                    commit_date = explicit.get("commit", {}).get("committer", {}).get("date")
                    candidates.append(_row(repo, trainer_tag, tagged=commit_date))
            if candidates:
                # Prefer a release date over a tag-only record for the same version.
                winner = max(candidates, key=lambda r: (_release_key(r["version"], channel_key),
                                                        bool(r["publishedAt"]), bool(r["taggedAt"])))
                record = dict(winner, stableVersion=stable, lastVerifiedAt=checked_at)
                if ident == "ghst" and not (repo in remote or "tags" in remote):
                    record.update(unverified=True, message="已识别本地源码标签，暂未读到上游版本列表。")
            else:
                issue = errors.get(repo) or (errors.get("tags") if ident == "ghst" else None)
                record = {"message": issue or "作者当前的发布列表中没有匹配本平台的安装包。"}
            if repo not in remote and (ident != "ghst" or "tags" not in remote):
                cached = results.get(channel_key)
                if isinstance(cached, dict) and _release_key(cached.get("version"), channel_key) is not None:
                    record = dict(cached, unverified=True, stale=True,
                                  lastVerifiedAt=cached.get("lastVerifiedAt") or previous.get("checkedAt"),
                                  message="本次未能读取作者的发布源，显示上次查到的版本。")
            results[channel_key] = record
        lookup = {"checkedAt": checked_at, "results": results}
        atomic_bytes(self.cache, (json.dumps(lookup, ensure_ascii=False, indent=2) + "\n").encode("utf8"))
        return self._result(local, lookup)

