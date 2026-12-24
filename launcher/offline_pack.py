"""Portable component releases. Pack contents never come from live player folders without a receipt."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED

from . import component_store as store, component_sources as sources
from . import button_icons, club_addons, dlss5, menyoo, visual_packages
from .component_deploy import _source
from .component_payloads import larp_file, safe_members, unpack
from .component_updates import _base_versions, _local_record, recover_component_switch
from .fidelityfx import _install_lock
from .paths import read_json, update_json
from .runtime import _operation

FORMAT = "GTA6Club/components/1"
STRICT = {"vodka", "xess-cuda"}
VISUAL = {"menyoo": menyoo.NAME, "dlss5": "RenoDX DLSS 5 · 光照与材质增强", "button-icons": "游戏内键鼠高清图标"}
VISUAL.update(club_addons.NAMES)
NAMES = {k: v for k, v in {**store.NAMES, **VISUAL}.items() if k not in store.RETIRED}
# Older Club builds discarded the original ZIP after authenticating the author release.
VODKA_INVENTORIES = {"v0.5.5": "c240aac3605c9fc3b7dad0591bfefd6a021cceece224267721791add483b3136"}
SINGLE = {**sources.DLL, "teneight": "teneight.zip"}
SINGLE.update(menyoo="menyoo.zip", **{"button-icons": button_icons.ASSET})
BLOCK = 1 << 20


def _original(paths, ident, token):
    return store.safe_location(store.base_dir(paths) / "archives" / ident / (token + ".zip"))


def keep_original(paths, ident, token, payload, record):
    file = _original(paths, ident, token)
    spec = {"bytes": record["size"], "sha256": record["sha256"]}
    if store.matches(file, spec):
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        shutil.copyfile(payload, pending)
        if not store.matches(pending, spec):
            raise ValueError("原始发行包校验失败。")
        os.replace(pending, file)
    finally:
        pending.unlink(missing_ok=True)


def _known_inventory(ident, version, files):
    if ident == "vodka":
        return VODKA_INVENTORIES.get(version) == sha256(store.canonical(files)).hexdigest()
    from .xess_cuda import FILES, VERSION
    return version.lstrip("v") == VERSION and files == {
        n: {"bytes": b, "sha256": h} for n, (b, h) in FILES.items()}


def _inventory(paths, ident, bases):
    if ident in club_addons.PACKAGES:
        root = club_addons.root(paths, ident)
        return club_addons.VERSIONS[ident], {n: (root / n, {"bytes": b, "sha256": h})
                                              for n, (b, h) in club_addons.PACKAGES[ident].files.items()}
    if ident == "menyoo":
        version = menyoo.item(paths)["version"]
        b, h = menyoo.ARCHIVES[version]
        return version, {"menyoo.zip": (menyoo._cache(paths, version), {"bytes": b, "sha256": h})}
    if ident == "button-icons":
        name = button_icons.ASSET
        file = paths.local / "components/button-icons" / button_icons.TAG / name
        return button_icons.TAG, {name: (file, button_icons.ARCHIVE)}
    if ident == "dlss5":
        root = dlss5.root(paths)
        if not visual_packages.complete(root, dlss5.FILES):
            root = visual_packages.bundled(paths, ident, dlss5.VERSION)
        return dlss5.VERSION, {n: (root / n, {"bytes": b, "sha256": h}) for n,(b,h) in dlss5.FILES.items()}
    selected = store.active(paths, ident)
    if selected:
        root, files = selected["root"], selected["files"]
        return selected["version"], {n: (root / n, spec) for n, spec in files.items()}
    version = bases.get(ident)
    if not version:
        return None, {}
    if ident in store.ENGINES:
        from .engine_packages import EnginePackages
        root = store.compatible_larp(paths) if ident == "larp" else EnginePackages(paths).root(ident)
        files = read_json(root / "manifest.json", {}).get("files", {})
        if ident in store.LARP:
            files = {n: spec for n, spec in files.items() if larp_file(ident, n)}
            if "bin/larp.exe" not in files or "bin/D3D12/D3D12Core.dll" not in files or "BUILD.txt" not in files:
                return None, {}
        return version, {n: (root / n, spec) for n, spec in files.items()}
    if ident in ("dlss", "streamline", "fsr", "xess-cuda"):
        from . import fidelityfx, graphics_sdk, xess_cuda
        if ident in ("dlss", "streamline"):
            status = graphics_sdk.GraphicsSDK(paths).baseline_status()
            root = Path(status["path"])
            specs = graphics_sdk.NGX if ident == "dlss" else {**graphics_sdk.NGX, **graphics_sdk.SL}
        elif ident == "fsr":
            root, specs = fidelityfx.FidelityFX(paths).locate(baseline=True), fidelityfx.FILES
        else:
            specs = xess_cuda.FILES
            root = next((p for p in (xess_cuda._working(paths, None), xess_cuda._baseline_bundle(paths),
                         xess_cuda.legacy(paths)) if xess_cuda.packages.complete(p, specs)), None)
        return version, {n: (root / n, {"bytes": b, "sha256": h}) for n, (b, h) in specs.items()} if root else {}
    name = SINGLE[ident]
    return version, {name: _source(paths, ident, None, name)}


def _verify(files):
    return bool(files) and all(store.safe_path(n) and "bytes" in spec and store.matches(store.safe_location(p), spec)
                               for n, (p, spec) in files.items())


def _selection(ids, allowed):
    if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i in allowed for i in ids)
            or len(set(ids)) != len(ids)):
        raise ValueError("请勾选需要的组件。")
    return ids


def _asset(ident):
    return "components/" + ident + "/" + SINGLE.get(ident, ident + ".zip")


def _copy_checked(source, dest, spec):
    digest, size = sha256(), 0
    for block in iter(lambda: source.read(BLOCK), b""):
        size += len(block)
        if size > spec["bytes"]:
            raise ValueError("组件大小与清单不一致。")
        digest.update(block)
        dest.write(block)
    if size != spec["bytes"] or digest.hexdigest() != spec["sha256"]:
        raise ValueError("组件文件校验失败，请重新取得完整的离线包。")


def _payload(paths, ident, version, files, work):
    if ident == "larp":
        selected = store.active(paths, ident)
        if selected and selected["channel"] == "enhanced":
            original = _original(paths, ident, selected["token"])
            if store.ordinary(original):
                return original
    if ident in STRICT:
        selected = store.active(paths, ident)
        if selected and not _known_inventory(ident, version, selected["files"]):
            original = _original(paths, ident, selected["token"])
            if not store.ordinary(original):
                raise ValueError("该版本缺少原始发行包，请在组件更新中重新导入原包后分享。")
            return original
    if ident in SINGLE:
        return files[("bin/" if ident == "darner" else "") + SINGLE[ident]][0]
    dest = work / (ident + ".zip")
    with ZipFile(dest, "w", ZIP_DEFLATED, compresslevel=2) as archive:
        for name, (file, spec) in sorted(files.items()):
            relative = "Larp/" + name if ident in store.LARP else name.removeprefix("bin/") if ident == "vodka" else name
            with file.open("rb") as source, archive.open(relative, "w") as stream:
                _copy_checked(source, stream, spec)
    return dest


def _index(archive):
    members = dict(safe_members(archive, count=2 * (len(NAMES) + len(store.RETIRED) + 1) + 8, limit=3 << 30, file_limit=512 << 20))
    entry = members.get("manifest.json")
    if not entry or entry.file_size > 32 << 10:
        raise ValueError("没有找到有效的 Club 离线组件清单。")
    doc = json.loads(archive.read(entry))
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or not isinstance(doc.get("items"), list):
        raise ValueError("这不是支持的 Club 离线组件包。")
    rows, expected = {}, {"manifest.json"}
    for row in doc["items"]:
        if not isinstance(row, dict):
            raise ValueError("组件记录格式无效。")
        ident = row.get("id")
        if (not isinstance(ident, str) or (ident not in NAMES and ident not in store.RETIRED and ident not in ("mandy-lucia", "ghst-previews")) or ident in rows or
                not isinstance(row.get("version"), str) or not store.VERSION.fullmatch(row["version"]) or
                not isinstance(row.get("sha256"), str) or not store.HEX.fullmatch(row["sha256"]) or
                type(row.get("bytes")) is not int or row["bytes"] <= 0):
            raise ValueError("组件记录无效或重复。")
        member = members.get(_asset(ident))
        if not member or member.file_size != row["bytes"]:
            raise ValueError("离线包文件大小与组件清单不符。")
        rows[ident] = row
        expected.add(member.filename)
    if "vodka" in rows:
        from .vodka import _SDK_FILES
        expected.update("sdk/" + Path(n).name for n in _SDK_FILES if "sdk/" + Path(n).name in members)
    if not rows or set(members) != expected:
        raise ValueError("离线包包含未声明的文件或缺少组件。")
    for ident in store.RETIRED:
        rows.pop(ident, None)
    if not rows:
        raise ValueError("此离线包只包含已停止支持的内核或扩展。")
    rows.pop("mandy-lucia", None)
    if rows.pop("ghst-previews", None) and not rows:
        raise ValueError("开启 GHST 后会自动准备预览图。")
    if not rows:
        raise ValueError("此离线包仅包含已下架的旧角色插件。请在游戏扩展中下载露西亚 → 曼迪。")
    return rows, sha256(store.canonical(doc)).hexdigest()


def _visual_files(ident, version, payload, folder):
    if ident == "dlss5" or ident in club_addons.PACKAGES:
        files = dlss5.FILES if ident == "dlss5" else club_addons.PACKAGES[ident].files
        if version != club_addons.VERSIONS.get(ident, dlss5.VERSION):
            raise ValueError("该扩展版本需要新版 Club。")
        stage = folder / "content"
        stage.mkdir()
        with ZipFile(payload) as archive:
            members = dict(safe_members(archive))
            if members.keys() != files.keys():
                raise ValueError("扩展文件清单不符。")
            for name, (b, h) in files.items():
                (stage / name).parent.mkdir(parents=True, exist_ok=True)
                with archive.open(members[name]) as src, (stage / name).open("xb") as dest:
                    _copy_checked(src, dest, {"bytes": b, "sha256": h})
        return stage
    if ident == "menyoo":
        if version not in menyoo.ARCHIVES or not visual_packages.matches(payload, menyoo.ARCHIVES[version]):
            raise ValueError("Menyoo 原版发行包校验失败。")
    elif version != button_icons.TAG or not store.matches(payload, button_icons.ARCHIVE):
        raise ValueError("键鼠高清图标发行包校验失败。")
    return payload


def _install_visual(paths, ident, version, content):
    if ident == "dlss5" or ident in club_addons.PACKAGES:
        root = dlss5.root(paths) if ident == "dlss5" else club_addons.root(paths, ident)
        files = dlss5.FILES if ident == "dlss5" else club_addons.PACKAGES[ident].files
        root.mkdir(parents=True, exist_ok=True)
        changed = []
        try:
            for name, spec in files.items():
                dest = store.safe_location(root / name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                if visual_packages.matches(dest, spec):
                    continue
                previous = None
                if dest.exists():
                    if not store.ordinary(dest):
                        raise ValueError("组件位置被占用：" + name)
                    previous = content / (name + ".previous")
                    os.replace(dest, previous)
                changed.append((dest, previous))
                os.replace(content / name, dest)
        except (OSError, ValueError):
            for dest, previous in reversed(changed):
                if previous is None:
                    dest.unlink(missing_ok=True)
                else:
                    os.replace(previous, dest)
            raise
    else:
        if ident == "menyoo":
            state = read_json(menyoo.receipt(paths), {})
            if state.get("enabled") and state.get("version") != version:
                menyoo.configure(paths, True, source=content)
                return
        dest = (menyoo._cache(paths, version) if ident == "menyoo" else
                store.safe_location(paths.local / "components/button-icons" / version / button_icons.ASSET))
        if not store.ordinary(dest) or store.hash_file(dest) != store.hash_file(content):
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(content, dest)
        if ident == "menyoo" and not state.get("enabled") and state.get("version") != version:
            update_json(menyoo.receipt(paths), {"version": version, "enabled": False})


class OfflinePacks:
    def __init__(self, manager):
        self.manager = manager
        self.paths = manager.paths
        self.preview = None

    def available(self):
        bases, rows = _base_versions(self.paths), []
        for ident, name in NAMES.items():
            try:
                version, files = _inventory(self.paths, ident, bases)
                if version and _verify(files):
                    reason = ""
                    current = store.active(self.paths, ident) if ident in STRICT else None
                    if ident in STRICT and current and not _known_inventory(ident, version, current["files"]):
                        if not store.ordinary(_original(self.paths, ident, current["token"])):
                            reason = "此版本需要先在组件更新中导入原始发行包。"
                    rows.append(dict(id=ident, name=name, version=version, bytes=sum(s["bytes"] for _, s in files.values()), reason=reason))
            except (ValueError, OSError, KeyError):
                continue
        return rows

    def export(self, filename, ids):
        ids = _selection(ids, NAMES)
        target = store.safe_location(Path(filename))
        if not target.is_absolute() or target.suffix.lower() != ".clubpack" or not target.parent.is_dir():
            raise ValueError("请选择 .clubpack 文件的保存位置。")
        if any(target.is_relative_to(p.resolve()) for p in (self.paths.local, self.paths.saves, self.paths.cache_dir)):
            raise ValueError("请选择玩家资料目录以外的分享位置。")
        bases, rows = _base_versions(self.paths), []
        with tempfile.TemporaryDirectory(prefix=".club-share-", dir=target.parent) as tmp:
            work = Path(tmp)
            output = work / "result.clubpack"
            with ZipFile(output, "w") as archive:
                for ident in ids:
                    version, files = _inventory(self.paths, ident, bases)
                    if not version or not _verify(files):
                        raise ValueError(NAMES[ident] + " 文件不完整，请刷新组件列表。")
                    payload = _payload(self.paths, ident, version, files, work)
                    spec = dict(bytes=payload.stat().st_size, sha256=store.hash_file(payload))
                    if ident in SINGLE:
                        key = ("bin/" if ident == "darner" else "") + SINGLE[ident]
                        source_spec = files[key][1]
                        if spec != {k: source_spec[k] for k in spec}:
                            raise ValueError("组件在导出时发生变化，请重试。")
                    archive.write(payload, _asset(ident), ZIP_DEFLATED if ident in sources.DLL else ZIP_STORED)
                    if ident == "vodka" and payload.parent != work:
                        from .vodka import _SDK_FILES
                        with ZipFile(payload) as author:
                            if "D3D12/D3D12Core.dll" not in author.namelist():
                                for source in _SDK_FILES:
                                    name = Path(source).name
                                    archive.write(files["bin/D3D12/" + name][0], "sdk/" + name, ZIP_DEFLATED)
                    rows.append(dict(id=ident, version=version, **spec))
                archive.writestr("manifest.json", store.canonical(dict(format=FORMAT, items=rows)))
            with ZipFile(output) as check:
                _index(check)
                for row in rows:
                    with check.open(_asset(row["id"])) as src, open(os.devnull, "wb") as sink:
                        _copy_checked(src, sink, row)
            os.replace(output, target)
        return dict(name=target.name, bytes=target.stat().st_size, count=len(rows))

    def _reason(self, ident, version=None):
        from .continuity import settings
        if ident in settings(self.paths).get("pins",[]):return "已锁定当前版本，请先在玩家工具中解锁"
        variant = self.paths.selected_larp_variant
        if ident in store.LARP and ident != ("larp-amd" if variant == "amd" else "larp"):
            return "与本机显卡对应的 LARP 版本不同"
        if ident == "vodka" and not self.paths.offers_vodka:
            return "需要 NVIDIA RTX 或 Radeon RX 6000 系列及更新显卡，显存至少 8 GB"
        if ident == "vodka" and variant == "amd" and version:
            from .vodka import supports_radeon
            if not supports_radeon(version):
                return "AMD 显卡需要 VODKA 0.7.7 或更新版本"
        if variant == "amd" and ident in ("dlss", "streamline", "xess-cuda", "dlss5", *club_addons.PACKAGES):
            return "此组件需要 NVIDIA 显卡"
        return ""

    def inspect(self, filename):
        if Path(filename).suffix.lower().startswith(".clubpart"):
            from .delivery import reassemble
            filename=reassemble(self,filename)
        path = store.safe_location(Path(filename))
        if not path.is_absolute() or path.suffix.lower() != ".clubpack" or not store.ordinary(path) or path.stat().st_size > 3 << 30:
            raise ValueError("请选择完整的 .clubpack 文件。")
        try:
            with ZipFile(path) as archive:
                rows, ticket = _index(archive)
        except (BadZipFile, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("离线包损坏或清单无法读取。") from exc
        self.preview = path, ticket
        return dict(ticket=ticket, name=path.name, items=[dict(id=i, name=NAMES[i], version=r["version"],
                    bytes=r["bytes"], reason=self._reason(i,r["version"])) for i,r in rows.items()])

    def install(self, ticket, ids):
        if not self.preview or self.preview[1] != ticket:
            raise ValueError("请重新打开离线包，确认后再安装。")
        manager, path = self.manager, self.preview[0]
        manager._idle()
        manager.base.mkdir(parents=True, exist_ok=True)
        with _install_lock(manager.base, "另一窗口正在更新组件，请稍后重试。"), tempfile.TemporaryDirectory(dir=manager.base) as tmp:
            work = Path(tmp)
            records = manager._catalog()["records"]
            staged, finished = [], []
            try:
                with ZipFile(store.safe_location(path)) as archive:
                    rows, current = _index(archive)
                    if ticket != current:
                        raise ValueError("预览后的离线包已更换，请重新确认。")
                    for ident in _selection(ids, rows):
                        reason = self._reason(ident, rows[ident]["version"])
                        if reason:
                            raise ValueError(NAMES[ident] + "：" + reason)
                        row, folder = rows[ident], work / ident
                        folder.mkdir()
                        payload = folder / Path(_asset(ident)).name
                        with archive.open(_asset(ident)) as source, payload.open("xb") as dest:
                            _copy_checked(source, dest, row)
                        if ident in VISUAL:
                            content = _visual_files(ident, row["version"], payload, folder)
                            staged.append((ident, None, content, row, payload, None))
                            continue
                        known = next((r for r in records if r["id"] == ident and r.get("sha256") == row["sha256"]
                                      and r["size"] == row["bytes"]), None)
                        if known or ident not in STRICT:
                            record, _ = _local_record(ident, payload, records)
                        else:
                            record = dict(id=ident, version=row["version"], channel="local", origin="local", revision=0)
                        if record["version"].startswith("local-") and not known:
                            record["version"] = row["version"]
                        # An exported AMD runtime keeps the platform tag in BUILD.txt
                        # (v1.4-amd-rc.3) and the shared release tag in its receipt.
                        # _local_record already checked the platform and tag syntax.
                        if (ident == "larp-amd" and not known and "-amd" in record["version"]
                                and record["version"].replace("-amd", "", 1) == row["version"]):
                            record["version"] = row["version"]
                        if record["version"] != row["version"]:
                            raise ValueError(store.NAMES[ident] + " 的版本与发行文件不一致。")
                        sdk = folder / "sdk"
                        if ident == "vodka":
                            from .vodka import _SDK_FILES
                            sdk.mkdir()
                            for rel, digest in _SDK_FILES.items():
                                name = Path(rel).name
                                if "sdk/" + name in archive.namelist():
                                    if archive.getinfo("sdk/" + name).file_size > 16 << 20:
                                        raise ValueError("Direct3D 12 文件过大。")
                                    with archive.open("sdk/" + name) as src, (sdk / name).open("xb") as out:
                                        _copy_checked(src, out, dict(bytes=archive.getinfo("sdk/" + name).file_size, sha256=digest))
                        content = folder / "content"
                        token = unpack(ident, record, payload, content, paths=self.paths, offline_sdk=sdk)
                        manifest = read_json(content / "manifest.json", {})
                        if not known and ident in ("larp", "ghst"):
                            base = read_json(self.paths.bundle / "runtime/Larp/manifest.json", {})
                            name = "bin/larp.exe" if ident == "larp" else sources.DLL["ghst"]
                            files = base.get("files", {})
                            expected = ({n:s for n,s in files.items() if larp_file("larp", n)} if ident == "larp" else
                                        {name: files.get("bundled-mods/" + name)})
                            if expected == manifest["files"]:
                                manifest["channel"] = "enhanced"
                                raw = store.canonical(manifest)
                                (content / "manifest.json").write_bytes(raw)
                                token = sha256(raw).hexdigest()
                        if ident in STRICT and not known and not _known_inventory(ident, record["version"], manifest["files"]):
                            raise ValueError(store.NAMES[ident] + " 与本机已知发行校验值不符，请更新组件清单。")
                        staged.append((ident, token, content, manifest, payload, known))
            except (BadZipFile, KeyError, IndexError, EOFError, UnicodeError) as exc:
                raise ValueError("组件包损坏或文件布局不符，请重新取得离线包。") from exc
            for ident, token, content, manifest, payload, known in staged:
                try:
                    if ident in VISUAL:
                        with _operation(self.paths.local):
                            manager._idle()
                            _install_visual(self.paths, ident, manifest["version"], content)
                        finished.append(NAMES[ident])
                        continue
                    manager.publish_staged(ident, token, content)
                    if known and (ident in STRICT or ident == "larp" and known["channel"] == "enhanced"):
                        keep_original(self.paths, ident, token, payload, known)
                    with _operation(self.paths.local):
                        manager._idle()
                        if ident == "teneight":
                            from .runtime import _processes
                            if _processes({"teneight.exe"}):
                                raise ValueError("请先退出 TenEight。")
                        state = store.choices(self.paths)
                        if state.get("pending"):
                            recover_component_switch(self.paths, state)
                            state = store.choices(self.paths)
                        current = store.active(self.paths, ident)
                        if current and current["files"] == manifest["files"] and current["version"] == manifest["version"]:
                            try:
                                store.entry(self.paths, ident, current["token"], verify=True)
                            except (OSError, ValueError):
                                pass
                            else:
                                finished.append(NAMES[ident])
                                continue
                        manager._switch(state, ident, current["token"] if current else store.BASE, token)
                    finished.append(NAMES[ident])
                except (ValueError, OSError) as exc:
                    prefix = "已安装 " + "、".join(finished) + "。" if finished else ""
                    raise ValueError(prefix + NAMES[ident] + " 未完成：" + str(exc)) from exc
        return {"installed": finished}
