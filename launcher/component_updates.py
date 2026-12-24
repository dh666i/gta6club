"""Discover, install and roll back player-selected component releases."""
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from zipfile import BadZipFile, ZipFile

from . import component_sources as sources, component_store as store
from .component_deploy import synchronize
from .component_payloads import unpack
from .engine_packages import EnginePackages, PACKAGES, _download
from .fidelityfx import _install_lock, _PublisherStream
from .paths import atomic_bytes, read_json
from .runtime import _operation, game_running
from . import kelvaroq_package

INTERVAL = 6 * 3600
AUTHOR_REPOS = frozenset(sources.REPOS.values())


def _missing_catalogs(errors):
    main = any(label.endswith(("/" + sources.CNB_CATALOG, "/" + sources.CATALOG_NAME)) for label in errors)
    extensions = any(label.endswith("/" + sources.EXTENSION_INDEX) for label in errors)
    return main, extensions


def _catalog_warning(errors):
    main, extensions = _missing_catalogs(errors)
    if not main and not extensions:
        return ""
    name = "组件" if main and extensions else "内核和图形组件" if main else "扩展"
    return f"{name}清单未能刷新，暂用本地记录。请稍后重试。"


def _base_ready(paths, ident):
    if ident in ("vodka", "kelvaroq"):
        return False
    if ident == "larp":
        root = store.compatible_larp(paths)
        files = read_json(root / "manifest.json", {}).get("files", {})
        return all(n in files and store.matches(root / n, files[n])
                   for n in ("bin/larp.exe", "bin/D3D12/D3D12Core.dll"))
    if ident in PACKAGES:
        return EnginePackages(paths).status(ident)["ready"]
    if ident in ("dlss","streamline"):
        from .graphics_sdk import GraphicsSDK
        return GraphicsSDK(paths).baseline_status()["ready" if ident == "dlss" else "streamlineReady"]
    if ident == "fsr":
        from .fidelityfx import FidelityFX
        return FidelityFX(paths).locate(baseline=True) is not None
    if ident == "xess-cuda":
        from . import xess_cuda
        return xess_cuda.baseline_ready(paths)
    from .component_deploy import _source
    from .component_sources import DLL
    name = "teneight.zip" if ident == "teneight" else DLL[ident]
    try:
        file, spec = _source(paths, ident, None, name)
        return store.matches(file, spec)
    except (ValueError, OSError):
        return False


def _switch_sources(paths, ident, previous, new):
    target = store.entry(paths, ident, new, verify=True) if new != store.BASE else None
    # These components take effect through the selected directory on the next launch.
    if ident in store.ENGINES or ident in ("dlss", "fsr", "streamline"):
        return None, target
    old = store.entry(paths, ident, previous) if previous != store.BASE else None
    return old, target


def _undo_switch(paths, state):
    pending = state["pending"]
    ident, previous, new = pending["id"], pending["old"], pending["new"]
    old, target = _switch_sources(paths, ident, previous, new)
    synchronize(paths, ident, old, target, undo=True)
    del state["pending"]
    store.save_choices(paths, state)


def _finish_switch(paths, state, releases=None):
    pending = state["pending"]
    if pending.get("undo"):
        _undo_switch(paths, state)
        return
    ident, previous, new = pending["id"], pending["old"], pending["new"]
    try:
        old, target = releases or _switch_sources(paths, ident, previous, new)
        completed = dict(state)
        if previous != new:
            synchronize(paths, ident, old, target)
            row = state.get("items", {}).get(ident, {})
            had_base = pending.get("hadBase", row.get("hadBase", True))
            selected = dict(row, active=new, previous=previous if previous != store.BASE or had_base else None,
                            hadBase=had_base, history=list(dict.fromkeys([*row.get("history", []), previous, new])))
            completed["items"] = {**state.get("items", {}), ident: selected}
        del completed["pending"]
        store.save_choices(paths, completed)
    except Exception:
        # Record the direction before undoing any live edits, so a second interruption
        # resumes the rollback with the original selection and history.
        state["pending"] = dict(id=ident, old=new, new=previous, undo=True)
        store.save_choices(paths, state)
        _undo_switch(paths, state)
        raise


def recover_component_switch(paths, state):
    """Reconcile the durable selection while the caller owns the runtime operation lock."""
    pending = state.get("pending")
    vice = state.get("items", {}).get("vicetrack", {})
    if pending and not isinstance(pending, dict):
        raise ValueError("组件切换记录格式无效，请将 selection.json 提供给启动器作者。")
    ident = pending.get("id") if pending else None
    if ident == "ghst-previews" or "ghst-previews" in state.get("items", {}):
        # Old installs and rollbacks may both be waiting on a missing archive.
        # Images now merge from the bundle. Retire only this receipt, never the live files.
        state.get("items", {}).pop("ghst-previews", None)
        if ident == "ghst-previews":
            del state["pending"]
            pending = ident = None
        try:
            store.save_choices(paths, state)
        except OSError:
            # A read-only receipt can be cleaned up on the next launch.
            pass
    from .character_pack import LEGACY_ID, legacy_record, retire
    from .protagonist_swap import old_menu, retire_menu
    if old_menu(paths).exists() and not game_running():
        retire_menu(paths)
    if ident == LEGACY_ID or LEGACY_ID in state.get("items", {}) or legacy_record(paths).exists():
        if game_running():
            raise ValueError("当前任务结束后，Club 会移除旧角色插件。")
        retire(paths, state)
        pending = state.get("pending")
        ident = pending.get("id") if pending else None
    if "active" in vice or ident == "vicetrack":
        # Keep the receipts used to recognize legacy achievement DLLs. mods.json owns enablement.
        tokens = [*vice.get("history", []), vice.get("active"), vice.get("previous")]
        if ident == "vicetrack":
            tokens.extend((pending.get("old"), pending.get("new")))
            del state["pending"]
            pending = None
        history = list(dict.fromkeys(t for t in tokens if isinstance(t, str) and store.HEX.fullmatch(t)))
        if history:
            state.setdefault("items", {})["vicetrack"] = {"history": history}
        else:
            state.get("items", {}).pop("vicetrack", None)
        store.save_choices(paths, state)
    if not pending:
        return
    if not isinstance(ident, str) or ident not in store.NAMES or not all(
            isinstance(t, str) and (t == store.BASE or store.HEX.fullmatch(t)) for t in (pending.get("old"), pending.get("new"))):
        raise ValueError("组件切换记录不完整，请将 selection.json 提供给启动器作者。")
    name = store.NAMES[ident]
    if game_running():
        raise ValueError(f"退出游戏后，再尝试恢复{name}。")
    if ident == "teneight":
        from .runtime import _processes
        if _processes({"teneight.exe"}):
            raise ValueError("请关闭 TenEight 巡逻工具后重试。")
    committed = state.get("items", {}).get(ident, {}).get("active", store.BASE)
    expected = pending["new"] if pending.get("undo") else pending["old"]
    if committed != expected:
        raise ValueError(f"{name} 的已选版本与切换记录不一致，请将 selection.json 提供给启动器作者。")
    if not pending.get("undo") and "hadBase" not in pending and committed == store.BASE and store.on_demand(paths):
        pending["hadBase"] = _base_ready(paths, ident)
    try:
        _finish_switch(paths, state)
    except (OSError, ValueError, BadZipFile) as exc:
        # A failed forward switch may already have restored the last committed version.
        if store.choices(paths).get("pending"):
            raise ValueError(f"{name} 恢复未完成。{exc}") from exc


@dataclass
class Download:
    size: int
    sha256: str


def _base_versions(paths):
    from . import fidelityfx, graphics_sdk, teneight, worldsmith, xess_cuda
    manifest = read_json(store.compatible_larp(paths) / "manifest.json", {})
    trainer = read_json(store.trainer_root(paths) / "manifest.json", {})
    return {"vodka": None, "kelvaroq": None, "larp": manifest.get("coreVersion"), "larp-amd": PACKAGES["larp-amd"].version, "darner": PACKAGES["darner"].version,
            "ghst": trainer.get("trainerVersion"),
            "worldsmith": worldsmith.VERSION, "teneight": teneight.VERSION,
            "xess-cuda": xess_cuda.VERSION, "dlss": "v"+graphics_sdk.VERSION,
            "fsr": "v"+fidelityfx.VERSION, "streamline": "v"+graphics_sdk.STREAMLINE}


def _download_gitee_parts(channel, record, target, report, *, release_url=None):
    expected = {"bytes":record["size"], "sha256":record["sha256"]}
    store.safe_location(target)
    if store.matches(target, expected):
        report(record["size"], channel.provider)
        return
    if target.exists() and not store.ordinary(target):
        raise ValueError("组件临时文件路径无效。")
    with target.open("r+b" if target.exists() else "w+b") as out:
        received = out.seek(0, os.SEEK_END)
        if received >= record["size"]:
            received = 0
        for name, offset, length in sources.gitee_parts(record["asset"], record["size"]):
            if received >= offset + length:
                continue
            out.seek(offset)
            out.truncate()
            url = channel.resolve(name, release_url) if release_url else sources.publisher_location(channel, name)
            with channel.open(url, "application/octet-stream", timeout=25) as stream:
                remaining = length
                while remaining:
                    block = stream.read(min(1 << 20, remaining))
                    if not block:
                        raise ValueError("镜像分卷下载中断。")
                    out.write(block)
                    remaining -= len(block)
                    report(offset + length - remaining, channel.provider)
                if stream.read(1):
                    raise ValueError("镜像分卷长度不符。")
    if not store.matches(target, expected):
        target.unlink()
        if received:
            return _download_gitee_parts(channel, record, target, report, release_url=release_url)
        raise ValueError("合并后的文件 SHA-256 校验失败。")


def _route_payload(record, paths, partial, report, preferred):
    if sources.awaiting_review(record):
        raise ValueError(sources.REVIEW_MESSAGE)
    ident = record["id"]
    cnb = sources.sole_cnb(paths.bundle)
    if cnb and (record["origin"] != "publisher" or "files" in record):
        raise ValueError("请刷新组件列表后重试。")
    if "files" in record:
        channel = sources.author_channel(ident)
        directory, names = sources.TAG_FILES[ident]
        target = partial / ("raw-" + sources.fingerprint(record))
        target.mkdir(exist_ok=True)
        arrived = 0
        for name in names:
            spec = record["files"][name]
            def verified(file):
                if not store.ordinary(file) or file.stat().st_size != spec["bytes"]:
                    return False
                h = hashlib.sha1(f"blob {spec['bytes']}\0".encode())
                with file.open("rb") as inp:
                    for chunk in iter(lambda: inp.read(1 << 20), b""):
                        h.update(chunk)
                return h.hexdigest() == spec["git"]
            file = target / name
            if not verified(file):
                url = f"https://raw.githubusercontent.com/{sources.REPOS[ident]}/{record['commit']}/{directory}/{name}"
                with channel.open(url, "application/octet-stream", timeout=25) as inp, file.open("wb") as out:
                    count = 0
                    while count <= spec["bytes"]:
                        buf = inp.read(min(1 << 20, spec["bytes"] + 1 - count))
                        if not buf:
                            break
                        count += len(buf)
                        out.write(buf)
                        report(arrived+count, "作者发布源")
                if not verified(file):
                    file.unlink(missing_ok=True)
                    raise ValueError("作者仓库的文件校验失败：" + name)
            arrived += spec["bytes"]
            report(arrived, "作者发布源")
        return target
    label = record["asset"]
    offline = sources.local_folder()
    if record["origin"] == "publisher" and offline:
        asset = store.safe_location(offline/label)
        if store.matches(asset, {"bytes":record["size"], "sha256":record["sha256"]}):
            report(record["size"], "本机组件包")
            return asset
    spec = Download(record["size"], record["sha256"])
    target = partial / (spec.sha256 + ".part")
    routes = []
    if record["origin"] == "publisher":
        channels = sorted(sources.publishers(paths), key=lambda c:(
            c.provider != "CNB",
            ident in sources.MIRRORED_EXTENSIONS and c.provider != "Gitee",
            preferred.index(c.provider) if c.provider in preferred else 50))
        routes.extend((c.provider, c, sources.publisher_location(c, label)) for c in channels)
        if not cnb and ident in sources.MIRRORED_EXTENSIONS and record.get("mirrors"):
            cdns = [sources.Channel(base + sources.EXTENSION_INDEX) for base in record["mirrors"]]
            position = next((i for i, (name, _, _) in enumerate(routes) if name not in ("CNB", "Gitee")), len(routes))
            routes[position:position] = [(c.provider, c, c.resolve(label)) for c in cdns]
    original = None
    if not cnb:
        authored = [*read_json(sources.catalog_cache(paths), {}).get("records", []),
                    *read_json(paths.component_defaults, [])]
        original = record if record["origin"] == "author" else next((r for r in authored if r["origin"] == "author"
            and r["id"] == ident and r.get("sha256") == spec.sha256 and r["version"] == record["version"]), None)
    if original:
        c = sources.author_channel(ident)
        label = original["asset"]
        url = f"{sources.release_site(ident)}/releases/download/{record['version']}/{label}"
        routes.append(("作者发布源", c, url))
    errors = []
    for title, channel, url in routes:
        resolved = url
        def open_range(address, byte_range):
            nonlocal resolved
            headers = {"Range": byte_range, "Accept-Encoding": "identity"} if byte_range else {}
            stream = channel.open(resolved, "application/octet-stream", headers=headers,
                                  timeout=10 if channel.provider == "CNB" else 25)
            if hasattr(stream, "geturl"):
                resolved = channel.permit(stream.geturl())
            return stream

        def fetch(_, offset):
            if (ident in ("dlss", "streamline", "xess-cuda", "worldsmith")
                    and channel.project and channel.project[0] == "github"):
                return _PublisherStream(url, offset, size=spec.size, request=open_range)
            return open_range(url, f"bytes={offset}-" if offset else None)
        try:
            if channel.project and channel.project[0] == "gitee" and record["origin"] == "publisher" and spec.size > sources.GITEE_ASSET_LIMIT:
                _download_gitee_parts(channel, record, target, report)
                return target
            _download(spec, target, fetch, lambda count:report(count, title))
            return target
        except (HTTPException, OSError, ValueError) as exc:
            errors.append(str(exc))
            if title == "GitHub" and record["origin"] == "publisher" and channel.project:
                try:
                    api, fallback_url = sources.github_asset_api(channel, record)
                    routes.append(("GitHub 备用入口", api, fallback_url))
                except (HTTPException, OSError, ValueError) as api_error:
                    errors.append(str(api_error))
    raise ValueError("组件下载失败，请稍后重试。") from ValueError(" ".join(errors))


def _local_record(ident, path, catalog, *, paths=None):
    from .component_sources import DLL
    if not isinstance(path, (Path, str)) or not path:
        raise ValueError("请选择组件的本地发行文件。")
    path = store.safe_location(Path(path))
    if not path.is_absolute() or not store.ordinary(path) or not 0 < path.stat().st_size <= 512 << 20:
        raise ValueError("请选择有效的本机组件发行文件。")
    suffixes = {Path(DLL[ident]).suffix.lower()} if ident in DLL else {".zip"}
    if ident == "kelvaroq":
        suffixes.add(".exe")
    if path.suffix.lower() not in suffixes:
        raise ValueError("所选文件与该组件的发行格式不同。")
    if ident == "kelvaroq" and path.name.casefold() in ("kelvaroq.exe", "kelvaroq-engine.exe"):
        root = path.parent if path.name.casefold() == "kelvaroq.exe" else path.parent.parent
        if (path.name.casefold() == "kelvaroq-engine.exe" and not (root / kelvaroq_package.BUILD).is_file()
                and paths and kelvaroq_package.can_complete(paths)):
            return dict(id=ident, version="v0.3.1-test.37", origin="local", channel="local", revision=0,
                        sha256=store.hash_file(path), size=path.stat().st_size, replacement=path), kelvaroq_package.resources(paths)
        return kelvaroq_package.directory_record(root), root
    digest = store.hash_file(path)
    for r in catalog:
        if r["id"] == ident and r.get("sha256") == digest and r["size"] == path.stat().st_size:
            return dict(r), path
    if ident in DLL and path.name.casefold() != DLL[ident]:
        raise ValueError("请选择作者提供的 " + DLL[ident])
    if ident in ("vodka", "xess-cuda"):
        raise ValueError("所选 " + store.NAMES[ident] + " 压缩包与已知发行校验值不符。请先检查组件更新，再导入发行包。")
    version = "local-" + digest[:10]
    if ident == "kelvaroq":
        version = kelvaroq_package.package_version(path)
    if ident in ("larp", "larp-amd", "teneight"):
        name = "ten_eight/VERSION.txt" if ident == "teneight" else "Larp/BUILD.txt"
        with ZipFile(path) as archive:
            item = archive.getinfo(name)
            if item.file_size > 128 << 10:
                raise ValueError("发行包版本说明无效。")
            line = archive.read(item).decode("utf-8-sig").splitlines()[0]
        m = re.search(r"\bv[0-9]+(?:\.[a-zA-Z0-9-]+)+", line)
        if not m or sources.key(ident, m[0]) is None or ident.startswith("larp") and (
                ("amd" if ident == "larp-amd" else "nvidia") not in line.casefold()):
            raise ValueError("所选发行包的版本或显卡与此组件不符。")
        version = m[0]
    return dict(id=ident, version=version, size=path.stat().st_size, sha256=digest, origin="local", revision=0,
                channel="local", asset=path.name), path


class ComponentUpdates:
    def __init__(self, paths, *, guard=None):
        self.paths = paths
        self.base = store.base_dir(paths)
        self.cache = sources.catalog_cache(paths)
        self.guard = guard
        self.lock = threading.RLock()
        self.job = {}
        self.changed = threading.Condition(self.lock)
        self.history = []
        self.attempt = 0
        self._sample = (time.monotonic(), 0)
        self.checking = False
        self.probing = {}
        self.check_error = ""
        self.recover()

    def _catalog(self):
        cache = dict(read_json(self.cache, {}))
        seeds = read_json(self.paths.component_defaults, [])
        try:
            local = sources.local_catalog()
        except (OSError, ValueError):
            local = []
        with self.lock:
            probing = self.probing.copy()
        # When a signed artifact is unchanged, prefer the latest online release notes
        # and compatibility rules over an older copy packaged next to the EXE.
        records = [*(r for rows in probing.values() for r in rows), *cache.get("records", []),
                   *local, *sources.bundled_extensions(self.paths), *seeds]
        if sources.sole_cnb(self.paths.bundle):
            records = [r for r in records if r["origin"] == "publisher"]
        cache["records"] = [sources.catalog_record(r) for r in records if r["id"] in store.AVAILABLE
                            and not sources.awaiting_review(r) and r["origin"] != "installed"]
        cache["mirrors"] = list(dict.fromkeys([*(p for p in probing if p not in AUTHOR_REPOS), *cache.get("mirrors", [])]))
        return cache

    def download_issue(self, ident, records=None):
        if ident in sources.PENDING_DOWNLOADS and store.on_demand(self.paths):
            if records is None:
                records = self._catalog()["records"]
            if not any(r["id"] == ident for r in records):
                return sources.REVIEW_MESSAGE
        return None

    def identify_local_extension(self, path):
        size = path.stat().st_size
        for record in self._catalog()["records"]:
            if (record["id"] in sources.MIRRORED_EXTENSIONS | {"teneight"} and record.get("sha256")
                    and record.get("size") == size and store.hash_file(path) == record["sha256"]):
                return record["id"]
        return None

    def _idle(self):
        if game_running():
            raise ValueError("请先退出游戏再切换组件。")
        if self.guard:
            self.guard()

    def _build_row(self, ident, base, state, cache):
        saved = state.get("items", {}).get(ident, {})
        token = saved.get("active", store.BASE)
        current = store.entry(self.paths, ident, token) if token != store.BASE else {}
        version = current.get("version") or base
        localized = ident in store.LOCALIZED
        mode = state.get("mode", "enhanced") if localized else "official"
        if localized and sources.sole_cnb(self.paths.bundle):
            mode = "enhanced"
        records = [r for r in cache.get("records", []) if r["id"] == ident]
        # Compare every verified engine build by version. Old channel preferences
        # are intentionally ignored, without rewriting the player's selection.
        if ident in store.LARP or ident == "vodka":
            records = [r for r in records if sources.key(ident, r["version"]) is not None]
        radeon = ident == "vodka" and self.paths.selected_larp_variant == "amd"
        if radeon:
            from .vodka import supports_radeon
            records = [r for r in records if supports_radeon(r["version"])]
        if sources.sole_cnb(self.paths.bundle):
            records = [r for r in records if r.get("origin") == "publisher"]
        held = {r["version"]:r["hold"] for r in records if r.get("origin") == "publisher" and r.get("hold")}
        records = [r for r in records if r["version"] not in held]
        order = lambda r:(sources.key(ident, r["version"]), r["revision"], r["origin"] == "publisher")
        official = self._official_release(ident, records, order)
        candidate = official if mode == "official" else max((r for r in records if r["channel"] == mode), key=order, default=None)
        default_channel = "enhanced" if localized or ident == "larp" else "official"
        channel = current.get("channel", default_channel)
        installed = sources.key(ident, version)
        if ident in store.LARP and version in ("v1.4.0-rc.1", "v1.4.0-amd-rc.1"):
            # entry() has already identified genuine short-tag binaries installed by older clients.
            installed = None
        ready = self._base_ready(ident) if not current else self._managed_ready(ident, current)
        if radeon and ready:
            ready = supports_radeon(version)
        if ready and mode == "enhanced" and current.get("channel") == "official":
            if not candidate or installed is not None and sources.key(ident, candidate["version"]) < installed:
                candidate = official or None
        fallback = bool(not ready and not candidate and official and mode == "enhanced" and store.on_demand(self.paths))
        if fallback:
            candidate = official
        errors = cache.get("errors", {})
        source_issue = errors.get(sources.REPOS.get(ident))
        if candidate and candidate["origin"] == "publisher":
            source_issue = None
        release = candidate or official
        main_down, extensions_down = _missing_catalogs(errors)
        if release and release["origin"] == "publisher" and (
                extensions_down if ident in sources.MIRRORED_EXTENSIONS else main_down):
            # A matching response from the LARP author still confirms this version.
            corroborated = (ident in store.LARP and sources.REPOS[ident] not in errors and
                            any(r["origin"] == "author" and r["version"] == release["version"]
                                and r["sha256"] == release["sha256"] for r in records))
            if not corroborated:
                source_issue = "在线版本未核实"
        version_state = "unchecked"
        # Old launchers could import the RC2 ZIP but skipped its rt-counts
        # directory. Offer repair only for those exact builds and inventories.
        repair = (ident in store.LARP and version == "v1.4-rc.2" and ready and current and candidate
                  and candidate["version"] == version and candidate.get("sha256") == sources._SHORT_ARCHIVES["v1.4.0-rc.2"][ident]
                  and current["files"].get("bin/larp.exe", {}).get("sha256") == store._SHORT_ENGINES["v1.4.0-rc.2"][ident]
                  and not any(n.startswith("bin/shader-replace/rt-counts/") for n in current["files"]))
        if candidate and not ready:
            version_state = "install"
        elif candidate and installed is None:
            version_state = "replace"
        elif ready and installed is not None and release:
            level = sources.key(ident, release["version"])
            if repair:
                version_state = "replace"
            elif version in held and candidate:
                version_state = "update"
            elif level < installed:
                version_state = "ahead"
            elif level > installed:
                version_state = "update" if candidate else "authorNewer"
            elif candidate and {channel, candidate["channel"]} == {"enhanced", "official"}:
                version_state = "switch"
            else:
                # Mirror revisions choose a download, but do not change the player's version.
                version_state = "current"
        if version_state in ("current", "ahead"):
            candidate = None
        from .continuity import settings
        pinned=ready and ident in settings(self.paths).get("pins",[])
        if pinned:
            candidate=None
            version_state="current"
        old = saved.get("previous")
        if radeon and old and old != store.BASE:
            try:
                if not supports_radeon(store.entry(self.paths, ident, old)["version"]):
                    old = None
            except (OSError, ValueError, KeyError):
                old = None
        default_ready = saved.get("hadBase", True) and (self._base_ready(ident) if current else ready)
        if old == store.BASE and not default_ready and (store.on_demand(self.paths) or ident == "kelvaroq"):
            old = None
        return {"id": ident, "pinned":pinned,"name": store.NAMES[ident], "version": version, "ready": ready, "fallback": fallback,
                "needsEngine": ident == "kelvaroq" and not ready and kelvaroq_package.can_complete(self.paths),
                "downloadIssue": None if ready else self.download_issue(ident, records),
                "channel": channel, "official": official["version"] if official else None, "rollback": old is not None,
                "restore": bool(current) and default_ready, "rollbackToBase": old == store.BASE, "baseVersion": base,
                "advisory": held.get(version) or next(iter(held.values()), ""),
                "repairFiles": bool(repair and candidate),
                "changeNote": "旧版安装时漏了部分文件，可补齐并保留设置。" if repair and candidate else (candidate or {}).get("summary",""),
                "sourceIssue": source_issue, "versionState": version_state,
                "enhanced": localized, "candidate": ({k:candidate[k] for k in ("version","size","channel","revision")}
                    | {"token": sources.fingerprint(candidate), "origin":candidate["origin"]}) if candidate else None}

    @staticmethod
    def _official_release(ident, records, order):
        official = [r for r in records if r["channel"] == "official" or r["origin"] == "installed"]
        if ident in store.LARP or ident == "vodka":
            # Prefer a mirror for the same bytes. A repack or a stale digest
            # must not displace the author's full release at the same version.
            author = {}
            for r in official:
                if r["origin"] == "author":
                    author.setdefault(r["version"], (r["sha256"], r["size"]))
            official = [r for r in official if (r["version"] not in author
                        or author[r["version"]] == (r["sha256"], r["size"]))]
        return max(official, key=order, default=None)

    def libraries(self):
        from .components import _four_part_version
        from .runtime import Runtime
        runtime = Runtime(self.paths)
        selected = runtime.selected_engine
        folder = runtime.root / "native" if selected == "kelvaroq" else Path(runtime._engine("vodka" if selected == "vodka" else "larp")["path"]) / "bin"
        return [{"name":name, "version":_four_part_version(file)} for name, file in (
            ("Direct3D 12 Agility", folder / "D3D12/D3D12Core.dll"),
            ("Microsoft WebView2 SDK", self.paths.bundle / "desktop/Microsoft.Web.WebView2.Core.dll"))]

    @staticmethod
    def _managed_ready(ident, release):
        if ident == "kelvaroq":
            required = kelvaroq_package.REQUIRED
        elif ident in store.LARP or ident == "vodka":
            exe = "vodka" if ident == "vodka" else "larp"
            required = [f"bin/{exe}.exe", "bin/D3D12/D3D12Core.dll"]
        else:
            required = release["files"]
        return all(store.matches(release["root"]/n, release["files"][n]) for n in required)

    def _base_ready(self, ident):
        return _base_ready(self.paths, ident)

    def extension_catalog(self, identifiers):
        """Skip the unrelated engine, graphics SDK and library probes on this page."""
        cache = self._catalog()
        state = store.choices(self.paths)
        ids = set(identifiers) & store.AVAILABLE
        if self.paths.selected_larp_variant == "amd":
            ids.discard("xess-cuda")
        return ({key: self._build_row(key, version, state, cache)
                 for key, version in _base_versions(self.paths).items() if key in ids}, cache["records"])

    def status(self):
        with self.lock:
            result = dict(checking=self.checking, checkError=self.check_error, job=self.job.copy())
            cache = self._catalog()
        if not result["checking"] and not result["checkError"]:
            result["checkError"] = _catalog_warning(cache.get("errors", {}))
        state = store.choices(self.paths)
        if result["job"].get("recovery") and not state.get("pending"):
            result["job"] = {}
        variant = self.paths.selected_larp_variant
        hidden = {"larp", "dlss", "streamline", "xess-cuda"} if variant == "amd" else {"larp-amd"}
        rows = [self._build_row(i, v, state, cache) for i,v in _base_versions(self.paths).items()
                if i in store.AVAILABLE and i not in hidden and (i != "vodka" or self.paths.offers_vodka)]
        if self.paths.selected_engine == "larp" and variant == "nvidia":
            from .mods import Mods
            rows.extend(Mods(self.paths).local_update_items())
        return dict(result, items=rows, mode=state.get("mode", "enhanced"), checkedAt=cache.get("time"),
                    mirrors=cache.get("mirrors", []), libraries=self.libraries())

    def check(self, manual=False):
        with self.lock:
            cache = read_json(self.cache, {})
            age = time.time() - cache.get("time", 0)
            failed_sources = bool(cache.get("errors"))
            if not self.checking and (manual or not 0 <= age < (900 if failed_sources else INTERVAL)):
                self.checking = True
                self.check_error = ""
                threading.Thread(target=self._check, daemon=True, name="Component catalog").start()
        return self.status()

    def _check(self):
        def found_source(label, rows):
            with self.lock:
                self.probing[label] = rows
        try:
            records, errors, mirrors = sources.lookup(self.paths, on_result=found_source)
            before = read_json(self.cache, {})
            main_down, extensions_down = _missing_catalogs(errors)
            seen = {sources.fingerprint(r) for r in records}
            for old in before.get("records", []):
                if old["id"] not in store.NAMES or sources.fingerprint(old) in seen:
                    continue
                # CNB serves two independent signed indexes. A successful extension
                # lookup must not evict the last working engine/graphics catalog.
                missing = extensions_down if old["id"] in sources.MIRRORED_EXTENSIONS else main_down
                if ((old["origin"] == "publisher" and (not mirrors or missing))
                        or old["origin"] == "author" and sources.REPOS.get(old["id"]) in errors):
                    records.append(old)
                    seen.add(sources.fingerprint(old))
            if sources.sole_cnb(self.paths.bundle):
                try:
                    from . import story_packs
                    story_packs.check(self.paths)
                except (OSError,HTTPException,ValueError,TypeError,KeyError):
                    pass  # An absent optional index keeps the last verified set.
            cache = dict(time=time.time(), records=records, mirrors=mirrors, errors=errors)
            atomic_bytes(store.safe_location(self.cache), store.canonical(cache))
        except Exception as exc:
            self.check_error = str(exc)
        finally:
            with self.lock:
                self.probing.clear()
                self.checking = False

    def offer(self, ident):
        if ident not in store.AVAILABLE:
            raise ValueError("请选择有效的组件。")
        state, cache = store.choices(self.paths), self._catalog()
        base = _base_versions(self.paths)[ident]
        row = self._build_row(ident, base, state, cache)
        cnb = sources.sole_cnb(self.paths.bundle)
        larp = not cnb and (ident in store.LARP or ident == "vodka")
        if row["ready"]:
            return row
        if not larp and (row["candidate"] or {}).get("origin") == "publisher":
            # Return the verified local offer immediately and refresh stale CNB data in the background.
            if cnb and ident in store.LARP and time.time()-cache.get("time",0)>6*3600:
                self.check()
            return row
        self.check()
        until = time.monotonic() + (10 if larp else 4)
        while time.monotonic() < until:
            with self.lock:
                arrived = sources.REPOS.get(ident) in self.probing if larp else any(k not in AUTHOR_REPOS for k in self.probing)
                if cnb:
                    arrived = any(r["id"] == ident and r.get("origin") == "publisher" and not r.get("hold")
                                  for rows in self.probing.values() for r in rows)
                if not self.checking or arrived:
                    break
            time.sleep(.12)
        return self._build_row(ident, base, store.choices(self.paths), self._catalog())

    def set_mode(self, mode):
        if mode not in ("enhanced", "official"):
            raise ValueError("请选择支持的组件来源。")
        with self.lock:
            if self.busy():
                raise ValueError("组件操作完成后可更换更新来源。")
            with _operation(self.paths.local):
                state = store.choices(self.paths)
                state["mode"] = mode
                store.save_choices(self.paths, state)
        return self.status()

    def busy(self):
        return self.job.get("state") in ("waiting", "downloading", "verifying", "applying")

    def begin_job(self, ident, action):
        with self.changed:
            if self.job.get("state") in ("done", "error", "needsEngine"):
                self.history = [self.job.copy(), *self.history[:7]]
            self.attempt += 1
            self.job = dict(id=ident, action=action, attempt=self.attempt, state="waiting",
                            received=0, size=0, message="", source="", paused=False, speed=0)
            self._sample = (time.monotonic(), 0)

    def transfer_status(self):
        with self.lock:
            return {"current": self.job.copy(), "history": list(self.history)}

    def pause(self, attempt, paused):
        with self.changed:
            if (type(paused) is not bool or self.job.get("attempt") != attempt
                    or self.job.get("state") != "downloading"):
                raise ValueError("任务状态已变化，请刷新下载列表。")
            self.job.update(paused=paused, speed=0)
            self._sample = (time.monotonic(), self.job["received"])
            self.changed.notify_all()
            return self.job.copy()

    def _progress(self, **kwargs):
        if kwargs.get("state") in ("done","error","verifying","needsEngine"):
            from .delivery import close_counter
            close_counter(self)
        if kwargs.get("received") and kwargs.get("state") in (None,"downloading"):
            from .delivery import throttle
            throttle(self,kwargs["received"])
        with self.changed:
            if self.job.get("state") == "downloading" and kwargs.get("state") != "error":
                self.changed.wait_for(lambda: not self.job.get("paused"))
            if kwargs.get("source", self.job.get("source")) != self.job.get("source"):
                self._sample = (time.monotonic(), kwargs.get("received", 0))
                self.job["speed"] = 0
            self.job.update(kwargs)
            if self.job.get("state") != "downloading":
                self.job.update(paused=False, speed=0)
                return
            now = time.monotonic()
            start, received = self._sample
            self.job.setdefault("received", 0)
            if now - start >= 0.45 or self.job["received"] < received:
                rate = max(0, (self.job["received"] - received) / (now - start))
                self.job["speed"] = round(rate)
                self._sample = (now, self.job["received"])

    def publish_staged(self, ident, token, content):
        parent = store.safe_location(self.base / ident)
        parent.mkdir(parents=True, exist_ok=True)
        if not (parent / token).exists():
            content.rename(parent / token)
            return
        try:
            store.entry(self.paths, ident, token, verify=True)
        except (OSError, ValueError):
            from .engine_packages import _publish
            with _operation(self.paths.local):
                self._idle()
                _publish(content, parent / token)

    def start(self, ident, action, token=None, path=None, allow_official=False, *, wait=False):
        if ident not in store.AVAILABLE or action not in ("install", "import", "rollback", "restore"):
            raise ValueError("未知的组件操作。")
        if ident == ("larp" if self.paths.selected_larp_variant == "amd" else "larp-amd"):
            raise ValueError("请选择本机显卡对应的 LARP。")
        if ident == "vodka" and not self.paths.offers_vodka:
            raise ValueError("VODKA 需要 NVIDIA RTX 或 Radeon RX 6000 系列及更新显卡，显存至少 8 GB。")
        with self.lock:
            if self.busy():
                raise ValueError("请等待正在进行的组件操作结束。")
            self._idle()
            from .continuity import settings
            if ident in settings(self.paths).get("pins",[]):
                raise ValueError("版本已锁定，请先解除锁定。")
            self.begin_job(ident, action)
            if not wait:
                threading.Thread(target=self._run, args=(ident,action,token,path,allow_official), daemon=True, name="Install "+ident).start()
        if wait:
            error = self._run(ident, action, token, path, allow_official)
            if error:
                raise ValueError(error)
        return self.status()

    def _run(self, ident, action, token, path, allow_official=False):
        try:
            parent = store.safe_location(self.base / ident)
            parent.mkdir(parents=True, exist_ok=True)
            with _install_lock(self.base, "另一窗口正在更新组件，请稍后重试。"):
                state = store.choices(self.paths)
                pending = state.get("pending")
                # A matching import can repair the immutable package the recovery needs.
                if pending and not (isinstance(pending, dict) and pending.get("id") == ident and action in ("import", "install")):
                    with _operation(self.paths.local):
                        recover_component_switch(self.paths, store.choices(self.paths))
                        state = store.choices(self.paths)
                old = state.get("items", {}).get(ident, {})
                previous = old.get("active", store.BASE)
                install_root = None
                if action in ("rollback","restore"):
                    new = store.BASE if action == "restore" else old.get("previous")
                    if new == store.BASE and (store.on_demand(self.paths) or ident == "kelvaroq") and (not old.get("hadBase", True) or not self._base_ready(ident)):
                        raise ValueError("本机还没有可恢复的默认版本。")
                    if new is None:
                        raise ValueError("没有可回退的组件。")
                else:
                    cache = self._catalog()
                    if action == "install":
                        record = next((r for r in cache.get("records",[]) if sources.fingerprint(r) == token and r["id"] == ident), None)
                        row = self._build_row(ident, _base_versions(self.paths)[ident], state, cache)
                        if row["fallback"] and not allow_official:
                            raise ValueError("请先确认使用作者版。")
                        # A new author release can arrive after the player selected a signed first-install package.
                        # Never accept a recalled version, nor change an already installed version without confirmation.
                        pinned = (not row["ready"] and ident in store.LARP and record
                                  and record["origin"]=="publisher" and sources.sole_cnb(self.paths.bundle)
                                  and not any(r.get("hold") and r["id"]==ident and r["version"]==record["version"]
                                              for r in cache["records"])
                                  and not any(r["origin"]=="author" and r["id"]==ident and r["version"]==record["version"]
                                              and (r["sha256"],r["size"])!=(record["sha256"],record["size"])
                                              for r in cache["records"]))
                        if not pinned and (not record or not row["candidate"] or row["candidate"]["token"] != token):
                            raise ValueError("可用版本已经变化，请刷新后确认。")
                        if record["origin"] == "installed":
                            payload = Path(record["directory"])
                        else:
                            self._progress(state="downloading", size=record["size"])
                            payload = _route_payload(record, self.paths, parent, lambda n, label:self._progress(received=n, source=label),
                                                     cache.get("mirrors", []))
                    else:
                        record, payload = _local_record(ident, path, cache.get("records", []), paths=self.paths)
                    self._progress(state="verifying", size=record["size"], received=record["size"])
                    with tempfile.TemporaryDirectory(prefix=".stage-", dir=parent) as directory:
                        work = Path(directory)
                        if record["origin"] == "installed":
                            install_root = str(payload)
                        elif action == "import" and not record.get("replacement"):
                            copy = work / "payload"
                            shutil.copyfile(payload, copy)
                            if store.hash_file(copy) != record["sha256"]:
                                raise ValueError("选择后的文件发生变化，请重新导入。")
                            payload = copy
                        if ident == "kelvaroq" and record["sha256"] == kelvaroq_package.LOCALIZED_37:
                            kelvaroq_package.save_resources(self.paths, payload, work / "resources")
                            self._progress(state="needsEngine", message=kelvaroq_package.MISSING_ENGINE)
                            return
                        new = unpack(ident, record, payload, work / "content", paths=self.paths)
                        self.publish_staged(ident, new, work / "content")
                        if (ident in ("vodka", "xess-cuda") or ident == "larp" and record["channel"] == "enhanced") and record.get("sha256"):
                            from .offline_pack import keep_original
                            keep_original(self.paths, ident, new, payload, record)
                    if action == "install" and payload.is_file() and payload.parent == parent:
                        payload.unlink(missing_ok=True)
                    elif action == "install" and "files" in record:
                        shutil.rmtree(payload)
                self._progress(state="applying")
                with _operation(self.paths.local):
                    self._idle()
                    if ident == "teneight":
                        from .runtime import _processes
                        if _processes({"teneight.exe"}):
                            raise ValueError("退出 TenEight 后即可切换巡逻版本。")
                    state = store.choices(self.paths)
                    if state.get("pending"):
                        recover_component_switch(self.paths, state)
                        state = store.choices(self.paths)
                    current = state.get("items", {}).get(ident, {}).get("active", store.BASE)
                    if current != previous and current != new:
                        raise ValueError("当前组件已在另一窗口切换，请重新确认。")
                    self._switch(state, ident, current, new, install_root)
                    if ident == "kelvaroq" and new != store.BASE:
                        try:
                            kelvaroq_package.discard_completed_resources(self.paths)
                        except (OSError, ValueError):
                            # The immutable installation is committed. Keep changed or busy files.
                            pass
            self._progress(state="done", message="组件已就绪")
        except Exception as exc:
            message = str(exc) or "组件操作失败，可重试。"
            self._progress(state="error", message=message)
            return message

    def select_installed_engine(self, ident, token):
        """Select an exact local runtime from the player's own install history."""
        if ident not in store.ENGINES or ident in store.RETIRED:
            raise ValueError("未知的运行内核。")
        with self.lock, _install_lock(self.base, "请等待其他组件操作完成。"), _operation(self.paths.local):
            if self.busy() or game_running():
                raise ValueError("请先退出游戏并等待组件准备完成。")
            state = store.choices(self.paths)
            if state.get("pending"):
                raise ValueError("组件切换尚未完成，稍后重试。")
            row = state.get("items", {}).get(ident, {})
            current = row.get("active", store.BASE)
            if current == token:
                return
            if not token or token not in [row.get("previous"), *row.get("history", [])]:
                raise ValueError("本机没有保留这个内核版本，请在组件更新中下载。")
            if token == store.BASE:
                if not row.get("hadBase", True) or not self._base_ready(ident):
                    raise ValueError("本机没有保留原来的内置内核。")
            # _switch_sources verifies the complete target before switching.
            self._switch(state, ident, current, token)

    def _switch(self, state, ident, previous, new, install_root=None):
        if install_root:
            row = state.setdefault("items", {}).setdefault(ident, {})
            row["installRoot"] = install_root
        if previous == new:
            if install_root:
                store.save_choices(self.paths, state)
            return
        releases = _switch_sources(self.paths, ident, previous, new)
        if ident == "vodka" and self.paths.selected_larp_variant == "amd" and releases[1]:
            from .vodka import supports_radeon
            if not supports_radeon(releases[1]["version"]):
                raise ValueError("这个 VODKA 版本尚未适配 AMD 显卡，请使用 0.7.7 或更新版本。")
        row = state.get("items", {}).get(ident, {})
        had_base = row.get("hadBase", True)
        if previous == store.BASE and (store.on_demand(self.paths) or ident == "kelvaroq"):
            had_base = self._base_ready(ident)
        state["pending"] = dict(id=ident, old=previous, new=new, hadBase=had_base)
        store.save_choices(self.paths, state)
        _finish_switch(self.paths, state, releases)

    def recover(self):
        state = store.choices(self.paths)
        from .character_pack import LEGACY_ID, legacy_record
        from .protagonist_swap import old_menu
        items = state.get("items", {})
        if (not state.get("pending") and "active" not in items.get("vicetrack", {})
                and "ghst-previews" not in items and LEGACY_ID not in items and not legacy_record(self.paths).exists()
                and not old_menu(self.paths).exists()):
            return
        try:
            with _operation(self.paths.local):
                state = store.choices(self.paths)
                recover_component_switch(self.paths, state)
        except (OSError, ValueError) as exc:
            pending = state.get("pending")
            self.job = dict(id=pending.get("id") if isinstance(pending, dict) else None,
                            state="error", recovery=True, message=str(exc))

