"""Read desktop mod archives without extracting archive paths into the player's directories."""
from contextlib import contextmanager
import os
from pathlib import Path, PurePosixPath
import shutil
import struct
import subprocess
import tarfile
import tempfile
from zipfile import BadZipFile, ZipFile
import zlib

from . import button_icons, component_store as store, dlss5, menyoo, xess_cuda


FORMATS = {".zip", ".7z", ".rar"}
NATIVE = {".dll", ".asi"}
CONFIG = {".ini", ".cfg", ".json", ".xml", ".toml", ".yaml", ".yml"}
DATA = CONFIG | {".txt", ".dat", ".csv", ".png", ".jpg", ".jpeg", ".bmp", ".dds", ".webp",
                 ".ttf", ".otf", ".wav", ".ogg", ".mp3", ".bin", ".ytd", ".ydr", ".ydd", ".ymt", ".yft"}
MAX_ARCHIVE = 512 << 20
MAX_LOCAL = 128 << 20
MAX_COUNT = 6000


def _name(value):
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value.rstrip("/")


def _zip_name(item):
    name = item.orig_filename
    if not item.flag_bits & 0x800 and not name.isascii():
        raw = name.encode("cp437")
        extra = item.extra
        while len(extra) >= 4:
            field, size = struct.unpack_from("<HH", extra)
            data, extra = extra[4:4 + size], extra[4 + size:]
            if field == 0x7075 and len(data) >= 5 and data[0] == 1 and int.from_bytes(data[1:5], "little") == zlib.crc32(raw):
                return _name(data[5:].decode("utf-8"))
        try:
            name = raw.decode("gbk")
        except UnicodeError:
            pass
    return _name(name)


def _convert(source, destination):
    # Stream the Windows tar reader into our own bounded ZIP. It never writes archive paths.
    reader = Path(os.environ["SystemRoot"]) / "System32/tar.exe"
    if not reader.is_file():
        raise ValueError("这台电脑缺少 Windows 解压组件，请将完整目录重新打成 ZIP 后导入。")
    with source.open("rb") as raw:
        prefix = raw.read(8)
    signature = b"7z\xbc\xaf\x27\x1c" if source.suffix.lower() == ".7z" else b"Rar!\x1a\x07"
    if not prefix.startswith(signature):
        raise ValueError("文件内容与所选压缩包格式不符，请选择完整的 7z 或 RAR。")
    args = [str(reader), "-cf", "-", "--format", "pax", "@" + str(source)]
    error = "Windows 无法完整读取压缩包，请检查文件、密码或分卷，或重新打成 ZIP。"
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=subprocess.CREATE_NO_WINDOW) as process:
        try:
            seen, total = set(), 0
            with tarfile.open(fileobj=process.stdout, mode="r|") as source_stream, ZipFile(destination, "x") as out:
                for info in source_stream:
                    name = _name(info.name)
                    if not name and info.isdir() and info.name in (".", "./"):
                        continue
                    if not store.safe_path(name) or name.casefold() in seen or len(seen) >= MAX_COUNT:
                        raise ValueError("压缩包的路径重复、无效或文件过多。")
                    seen.add(name.casefold())
                    if info.isdir():
                        continue
                    if not info.isreg() or info.linkname or info.issparse():
                        raise ValueError("压缩包含有链接或特殊条目。")
                    total += info.size
                    if not 0 <= info.size <= 256 << 20 or total > MAX_ARCHIVE:
                        raise ValueError("压缩包解开后超过大小限制。")
                    with source_stream.extractfile(info) as data, out.open(name, "w") as dest:
                        shutil.copyfileobj(data, dest, 256 << 10)
            process.stdout.close()
            if process.wait() != 0:
                raise ValueError(error)
        except (tarfile.TarError, EOFError) as exc:
            raise ValueError(error) from exc
        finally:
            if process.poll() is None:
                process.kill()


def _document(name):
    p = PurePosixPath(name.lower())
    return ("__macosx" in p.parts or p.name.startswith("._") or p.name in (".ds_store", "thumbs.db")
            or p.suffix in (".md", ".pdb") or p.name in ("readme", "license", "licence", "copying", "authors")
            or p.suffix in (".txt", ".pdf", ".html", ".rtf") and p.stem.startswith(
                ("readme", "read me", "license", "licence", "copying", "changelog", "credits", "先读我", "说明", "安装说明")))


@contextmanager
def open_package(source):
    from .component_payloads import safe_members
    source = store.safe_location(Path(source))
    if not source.is_absolute() or not store.ordinary(source) or not 0 < source.stat().st_size <= MAX_ARCHIVE:
        raise ValueError("请选择不超过 512 MiB 的完整本地扩展包。")
    with tempfile.TemporaryDirectory(prefix="gta6club-import-") as temporary:
        folder = Path(temporary)
        path = source
        try:
            if source.suffix.lower() != ".zip":
                path = folder / "converted.zip"
                _convert(source, path)
            # Community downloads sometimes wrap the intact author ZIP and a readme.
            for depth in range(2):
                with ZipFile(path) as archive:
                    entries = dict(safe_members(archive, count=MAX_COUNT, limit=MAX_ARCHIVE, normalize=_zip_name))
                    payload = [n for n in entries if not _document(n)]
                    if len(payload) == 1 and PurePosixPath(payload[0]).suffix.lower() == ".zip" and depth == 0:
                        inner = folder / "inner.zip"
                        with archive.open(entries[payload[0]]) as data, inner.open("xb") as dest:
                            shutil.copyfileobj(data, dest, 256 << 10)
                        path = inner
                        continue
                    yield path, archive, entries
                    return
        except (BadZipFile, EOFError, NotImplementedError, UnicodeError, zlib.error) as exc:
            raise ValueError("压缩包损坏、缺少分卷或压缩方式不受支持，请重新下载完整文件。") from exc


def visual_package(path, names):
    known = [(menyoo.ID, n, sha) for n, sha in menyoo.ARCHIVES.values()]
    known.append(("button-icons", button_icons.ARCHIVE["bytes"], button_icons.ARCHIVE["sha256"]))
    known.extend((id_, p.size, p.sha256) for id_, packages in (
        (xess_cuda.ID, (xess_cuda.PACKAGE,)), (dlss5.ID, dlss5.PROVIDERS)) for p in packages)
    for ident, size, digest in known:
        if path.stat().st_size == size and store.hash_file(path) == digest:
            return ident
    # These two importers verify the hashes of individual files, including wrapped distributions.
    lower = {"/" + n.casefold() for n in names}
    if any(n.endswith("/dlssg_sm86/kernels/fg_kernels.dll") for n in lower):
        return xess_cuda.ID
    if any(n.endswith(("/renodx-dlss5.addon64", "/nvngx_dlssnr.dll")) for n in lower):
        return dlss5.ID
    if any(n.endswith("/menyoostuff/menyooconfig.ini") for n in lower):
        raise ValueError("识别到 Menyoo。请选择作者原版 Windows x64 ZIP，以校验修改器和配套资源。")
    if any(n.endswith("/payload/button-icons-dxgi.dll") for n in lower):
        raise ValueError("识别到键鼠图标扩展。请选择作者原版高清图标 ZIP。")
    return None


def check_character_plugins(entries):
    from .character_pack import CONFLICT_FILES
    from .protagonist_swap import RESERVED
    names = {PurePosixPath(name).name.casefold() for name in entries}
    if names.intersection(RESERVED | {PurePosixPath(name).name.casefold() for name in CONFLICT_FILES}):
        raise ValueError("请在游戏扩展中开启「露西亚 → 曼迪」。")


def local_payload(archive, entries):
    names = [PurePosixPath(n) for n in entries if not _document(n)]
    x64 = {"x64", "win64", "amd64", "win-x64", "windows-x64"}
    x86 = {"x86", "win32", "x32", "win-x86", "windows-x86"}
    if any(p.suffix.casefold() in NATIVE and x64.intersection(p.as_posix().casefold().split("/")[:-1]) for p in names):
        names = [p for p in names if not x86.intersection(p.as_posix().casefold().split("/")[:-1])]
    if not any(p.suffix.casefold() in NATIVE for p in names):
        raise ValueError("包内没有可加载的 x64 DLL 或 ASI。请下载作者的 Windows 插件发行包。")
    if sum(entries[str(p)].file_size for p in names) > MAX_LOCAL:
        raise ValueError("本地插件及配套文件解开后最多为 128 MiB。")
    parent = PurePosixPath(os.path.commonpath([str(p.parent) for p in names]).replace("\\", "/"))
    files = {p.relative_to(parent).as_posix(): entries[str(p)] for p in names}
    folded = {name.casefold() for name in files}
    if any(str(ancestor).casefold() in folded for name in files for ancestor in PurePosixPath(name).parents):
        raise ValueError("扩展包中有冲突的文件和目录名称。")
    roots = [n for n in files if "/" not in n and PurePosixPath(n).suffix.casefold() in NATIVE]
    if not roots:
        raise ValueError("包内有多个安装目录。请选择单个扩展的发行包，保留它的配置和资源目录。")
    for name in files:
        if PurePosixPath(name).suffix.casefold() not in NATIVE | DATA:
            raise ValueError("这个扩展需要专用安装方式，包内含有 " + name + "。请按作者说明安装。")
    sidecars = {PurePosixPath(n).stem.casefold() for n in files if PurePosixPath(n).suffix.casefold() in CONFIG}
    main = min(roots, key=lambda n: (PurePosixPath(n).suffix.casefold() != ".asi",
                                     PurePosixPath(n).stem.casefold() not in sidecars, n.casefold()))
    return main, {name: archive.read(info) for name, info in files.items()}
