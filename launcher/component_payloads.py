"""Install only the files consumed by each supported component."""
import hashlib
from pathlib import Path
import re
import shutil
import stat
from zipfile import ZipFile

from . import component_store as store
from .component_sources import DLL, TAG_FILES
from .engine_packages import _AMD_FILES
from .graphics_sdk import NGX, SL


_SHADER = re.compile(r"bin/shader-replace/(?:(?:nvidia-od|intel|rt-counts)/)?(?:heap-[0-9]+/)?[0-9a-f]{16}\.(?:compute|pixel|vertex|mesh|geometry|hull|domain|amplification)\.(?:dxil|interface|views)")


_LARP_NOTICES = {"THIRD-PARTY.txt", "bin/D3D12/LICENSE-Microsoft-Agility-SDK.txt",
                 "bin/fsr/LICENSE-AMD-FSR-SDK.md", "bin/fsr/THIRD-PARTY-NOTICE-AMD-FSR-SDK.md",
                 "bin/sdl/LICENSE-SDL.txt", "bin/sdl/README-SDL3.txt"}
_NVIDIA_FILES = {"bin/dlss/" + n for n in (*NGX, *SL, "nvngx_dlssd.dll", "LICENSE-NVIDIA-RTX-SDKs.txt",
                 "LICENSE-Streamline-MIT.txt", "LICENSE-NVIDIA-Reflex-SDK.txt", "README-Streamline.txt")}


def larp_file(ident, name):
    return (name in _AMD_FILES or name in _LARP_NOTICES or name == "bin/sdl/SDL3.dll"
            or _SHADER.fullmatch(name) or ident == "larp" and name in _NVIDIA_FILES)


def safe_members(archive, *, count=6000, limit=900 << 20, file_limit=256 << 20, normalize=None):
    seen, total = set(), 0
    if len(archive.infolist()) > count:
        raise ValueError("组件压缩包内的文件过多。")
    for item in archive.infolist():
        name = normalize(item) if normalize else item.filename.rstrip("/")
        if normalize and not name and item.is_dir() and item.filename in ("./", "."):
            continue
        if (not store.safe_path(name) or name.casefold() in seen or item.flag_bits & 1 or item.external_attr & 0x400
                or stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR)):
            raise ValueError("组件压缩包包含不安全或重复的路径。")
        seen.add(name.casefold())
        total += item.file_size
        if total > limit or item.file_size > file_limit:
            raise ValueError("解包大小超过组件限制。")
        if not item.is_dir():
            yield name, item


def _copy(archive, item, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(item) as source, target.open("xb") as output:
        shutil.copyfileobj(source, output, 1 << 20)


def _native(path, dll):
    import struct
    with path.open("rb") as source:
        head = source.read(64)
        if len(head) == 64 and head[:2] == b"MZ":
            offset, = struct.unpack_from("<I", head, 60)
            if 64 <= offset <= 1 << 20:
                source.seek(offset)
                hdr = source.read(26)
                if len(hdr) == 26 and hdr[:6] == b"PE\0\0\x64\x86" and hdr[24:26] == b"\x0b\x02":
                    flags, = struct.unpack_from("<H", hdr, 22)
                    if bool(flags & 0x2000) == dll:
                        return
    raise ValueError("组件没有有效的 Windows x64 文件：" + path.name)


def validate_patrol(archive, tag):
    from .teneight import _FILES
    entries = dict(safe_members(archive))
    if not all("ten_eight/" + name in entries for name in (*_FILES, "VERSION.txt")):
        raise ValueError("巡逻包缺少作者的完整目录。")
    marker = entries["ten_eight/VERSION.txt"]
    if marker.file_size > 192 or archive.read(marker).decode("utf-8-sig").strip().lower() != "teneight " + tag.lower():
        raise ValueError("巡逻包版本与发布标签不一致。")


def unpack(ident, record, payload, stage, *, paths=None, offline_sdk=None):
    if ident not in store.NAMES:
        raise ValueError("此组件已下架或不受支持。")
    stage.mkdir()
    required = []
    extra = {}
    if ident == "kelvaroq" and payload.is_dir():
        from .kelvaroq_package import extract_runtime
        extra = extract_runtime(payload, None, record, stage, replacement=record.get("replacement"))
    elif ident in DLL:
        name = ("bin/" if ident == "darner" else "") + DLL[ident]
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(payload, dest)
        _native(dest, ident != "darner")
    elif ident == "teneight":
        with ZipFile(payload) as archive:
            validate_patrol(archive, record["version"])
        shutil.copyfile(payload, stage / "teneight.zip")
    elif ident in TAG_FILES and payload.is_dir():
        required = list(TAG_FILES[ident][1])
        for name in required:
            shutil.copyfile(payload / name, stage / name)
    else:
        with ZipFile(payload) as archive:
            members = dict(safe_members(archive))
            if ident == "kelvaroq":
                from .kelvaroq_package import extract_runtime
                extra = extract_runtime(archive, members, record, stage)
            elif ident == "vodka":
                from .vodka import ensure_agility, supports_radeon
                required = ["bin/vodka.exe", "bin/D3D12/D3D12Core.dll"]
                if "vodka.exe" not in members or not any(n.startswith("shader-replace/") and n.endswith(".dxil") for n in members):
                    raise ValueError("VODKA 发行包缺少内核或替换着色器。")
                for name, item in members.items():
                    if name == "vodka.exe" or name.startswith(("shader-replace/", "D3D12/")):
                        _copy(archive, item, stage / "bin" / name)
                    elif name in ("LICENSE", "README.md", "CHANGELOG.md") or name.startswith("licenses/"):
                        _copy(archive, item, stage / name)
                if offline_sdk is not None and not (stage / required[1]).is_file():
                    from .vodka import _SDK_FILES
                    for relative, digest in _SDK_FILES.items():
                        name = Path(relative).name
                        file = offline_sdk / name
                        if not store.ordinary(file) or store.hash_file(file) != digest:
                            raise ValueError("离线包缺少通过校验的 Direct3D 12 文件：" + name)
                        target = stage / "bin/D3D12" / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(file, target)
                ensure_agility(paths, stage)
                platform = "windows-x86_64" if supports_radeon(record["version"]) else "windows-x86_64-nvidia"
                extra.update(coreVersion=record["version"], platform=platform)
            elif ident in ("larp", "larp-amd"):
                required = ["bin/larp.exe", "bin/D3D12/D3D12Core.dll"]
                for name, item in members.items():
                    rel = name.removeprefix("Larp/")
                    if name == rel:
                        continue
                    # RC2 separates Streamline. Club and offline kits keep the signed
                    # runtimes together so VODKA can also reuse the verified files.
                    if ident == "larp" and rel.startswith("bin/streamline/"):
                        leaf = rel[len("bin/streamline/"):]
                        target = "bin/dlss/" + leaf
                        if (leaf not in SL and not leaf.endswith(".txt")) or "Larp/" + target in members:
                            continue
                        rel = target
                    if larp_file(ident, rel):
                        _copy(archive, item, stage / rel)
                        if rel.startswith("bin/dlss/sl.") or rel == "bin/sdl/SDL3.dll":
                            _native(stage / rel, True)
                extra.update(coreVersion=record["version"], platform="windows-x86_64" + ("-amd" if ident == "larp-amd" else ""))
            elif ident == "xess-cuda":
                from .xess_cuda import FILES
                if members.keys() != FILES.keys():
                    raise ValueError("XeSS-CUDA 与已支持的文件布局不符。")
                for name, member in members.items():
                    _copy(archive, member, stage / name)
                    if name.endswith(".dll"):
                        _native(stage / name, True)
            elif ident in ("dlss", "fsr", "streamline"):
                required = list((*SL, *NGX) if ident == "streamline" else TAG_FILES[ident][1])
                for name in required:
                    for prefix in ("bin/x64/", "lib/Windows_x86_64/rel/", "Kits/FidelityFX/signedbin/", ""):
                        if prefix + name in members:
                            _copy(archive, members[prefix + name], stage / name)
                            break
    for name in required:
        file = stage / name
        if not file.is_file():
            raise ValueError("组件包缺少 " + name)
        _native(file, file.suffix.casefold() == ".dll")
    inventory = {p.relative_to(stage).as_posix(): {"bytes": p.stat().st_size, "sha256": store.hash_file(p)}
                 for p in stage.rglob("*") if p.is_file()}
    data = dict(id=ident, version=record["version"], channel=record["channel"], revision=record.get("revision", 0),
                origin=record["origin"], files=inventory, **extra)
    token = hashlib.sha256(store.canonical(data)).hexdigest()
    (stage / "manifest.json").write_bytes(store.canonical(data))
    return token

