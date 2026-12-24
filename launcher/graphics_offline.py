"""Read only pinned NVIDIA x64 release libraries from an offline directory or ZIP."""

from collections import defaultdict
from pathlib import Path, PurePosixPath
import stat
import tempfile
from zipfile import BadZipFile, ZipFile

from . import graphics_sdk as nvidia
from .fidelityfx import _ordinary


# Exact layouts of the Club offline distribution, Streamline SDK and DLSS SDK.
SIDECAR = "ClubGraphics/NVIDIA/bin/x64"
_LAYOUTS = (SIDECAR, "Streamline/bin/x64", "bin/x64", "lib/Windows_x86_64/rel", "")
_ZIP_LAYOUTS = {layout.lower() for layout in _LAYOUTS}


def _dlls():
    return {**nvidia.NGX, **nvidia.SL}


def _names_in_group(names, complete):
    ngx, plugins = set(nvidia.NGX), set(nvidia.SL)
    available = set(names)
    if not available or (available & ngx and not ngx <= available) or (available & plugins and not plugins <= available):
        raise ValueError("NVIDIA 组件不齐全，请选择同一版本的 x64 正式发行包。")
    if complete and not (ngx | plugins) <= available:
        raise ValueError("Darner 和完整帧生成需要完整的 NVIDIA Streamline x64 发行包。")
    return available


def _release_folder(root, layout):
    folder = root
    for part in PurePosixPath(layout).parts:
        folder = folder / part
        if not _ordinary(folder, directory=True):
            return None
    return folder


def resolve_offline_directory(source, complete=False):
    source = Path(source)
    if not source.is_absolute() or not _ordinary(source, directory=True):
        raise ValueError("请选择 NVIDIA 官方发布目录、Club 离线包目录或 ZIP 文件。")
    for layout in _LAYOUTS:
        folder = _release_folder(source, layout)
        if folder is None:
            continue
        names = [name for name in _dlls() if (folder / name).exists() or (folder / name).is_symlink()]
        if names:
            _names_in_group(names, complete)
            return folder
    raise ValueError("所选目录中未找到对应的 NVIDIA x64 正式版文件。")


def _release_group(archive, complete):
    specs = _dlls()
    groups = defaultdict(dict)
    for item in archive.infolist():
        name = item.filename
        if item.is_dir():
            continue
        folder, _, leaf = name.rpartition("/")
        leaf = leaf.lower()
        if leaf not in specs:
            continue
        # Never extract untrusted member paths. The optional top-level prefix is
        # for a vendor's source ZIP (e.g. DLSS-310.9.16/lib/Windows_x86_64/rel).
        parts = folder.split("/") if folder else []
        if name.startswith(("/", "\\")) or "\\" in name or any(p in ("", ".", "..") or ":" in p for p in parts):
            raise ValueError("NVIDIA 压缩包包含无效的组件路径。")
        stripped = "/".join(parts[1:]) if parts else ""
        if folder.lower() not in _ZIP_LAYOUTS and (not stripped or stripped.lower() not in _ZIP_LAYOUTS):
            continue
        group = groups[folder.lower()]
        if leaf in group:
            raise ValueError("NVIDIA 压缩包中的同一组件名称出现了多次。")
        group[leaf] = item
    if len(groups) != 1:
        raise ValueError("请选择只包含一套 NVIDIA x64 正式组件的发行包。")
    found = next(iter(groups.values()))
    _names_in_group(found, complete)
    return found


def stage_offline(source, stage, complete=False):
    """Write a validated subset into the caller's empty staging directory."""
    source = Path(source)
    stage = Path(stage)
    specs = _dlls()
    if not source.is_absolute():
        raise ValueError("请选择本机的组件文件夹或 ZIP 文件。")
    if _ordinary(source, directory=True):
        folder = resolve_offline_directory(source, complete)
        for name, expected in specs.items():
            path = folder / name
            if not path.exists() and not path.is_symlink():
                continue
            if not _ordinary(path):
                raise ValueError("NVIDIA 组件必须是普通文件。")
            with path.open("rb") as stream:
                nvidia._receive(stream, stage / name, expected)
        return
    if not _ordinary(source) or source.suffix.lower() != ".zip":
        raise ValueError("请选择本机的组件文件夹或 ZIP 文件。")
    if source.stat().st_size > 1024 * 1024 * 1024:
        raise ValueError("NVIDIA 组件包过大，请选择官方 Windows x64 发布包。")
    try:
        with ZipFile(source) as archive:
            if len(archive.infolist()) > 12000:
                raise ValueError("NVIDIA 组件包的文件数超过预期。")
            members = _release_group(archive, complete)
            for name, item in members.items():
                kind = stat.S_IFMT(item.external_attr >> 16)
                if item.flag_bits & 1 or kind not in (0, stat.S_IFREG) or item.file_size != specs[name][0]:
                    raise ValueError("NVIDIA 压缩包中的组件文件格式或大小不符。")
                with archive.open(item) as stream:
                    nvidia._receive(stream, stage / name, specs[name])
    except (BadZipFile, RuntimeError, EOFError) as error:
        raise ValueError("NVIDIA 压缩包已损坏或无法读取。") from error


def import_offline(sdk, path, complete=False):
    """Import a local archive or supported directory without a network request."""
    with tempfile.TemporaryDirectory(prefix="gta6club-nvidia-import-") as tmp:
        stage = Path(tmp)
        stage_offline(path, stage, complete)
        return sdk.import_from(stage, complete=complete)
