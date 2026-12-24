"""Identify and validate a GTA 6 Club single-file payload, including signed Windows images."""

import hashlib
import os
from pathlib import Path
import struct
import zipfile

MAGIC = b"GTA6CLUB.SINGLE1"
TRAILER = struct.Struct("<16sQ32s")
CATALOG = "club-files.tsv"
CATALOG_ID = "GTA6CLUB.APP/1"
MAX_PAYLOAD = 512 * 1024 * 1024
MAX_UNPACKED = 576 * 1024 * 1024


def _certificate_offset(file, total):
    if total < 64:
        return None
    file.seek(0)
    dos = file.read(64)
    if dos[:2] != b"MZ":
        return None
    pe = struct.unpack_from("<I", dos, 60)[0]
    if pe < 64 or pe + 24 > total:
        return None
    file.seek(pe)
    header = file.read(24)
    if header[:4] != b"PE\0\0":
        return None
    opt = file.read(int.from_bytes(header[20:22], "little"))
    magic = int.from_bytes(opt[:2], "little")
    first = {0x20B: 112, 0x10B: 96}.get(magic)
    if not first or len(opt) < first + 40 or int.from_bytes(opt[first - 4:first], "little") < 5:
        return None
    offset, size = struct.unpack_from("<II", opt, first + 32)
    return offset if size >= 8 and offset + size == total and offset >= pe + 24 + len(opt) else None


def _trailer(file, end, has_padding):
    for pad in range(8 if has_padding else 1):
        if end - pad < TRAILER.size:
            break
        file.seek(end - pad - TRAILER.size)
        magic, length, digest = TRAILER.unpack(file.read(TRAILER.size))
        if magic == MAGIC and 0 < length <= MAX_PAYLOAD and length < end - pad - TRAILER.size:
            if pad and file.read(pad) != bytes(pad):
                continue
            return end - pad - TRAILER.size - length, length, digest
    return None


def inspect_entry(path, verify=True):
    """Return overlay offset, length, digest and embedded product version; reject bare host EXEs."""
    path = Path(path)
    with path.open("rb") as file:
        total = os.fstat(file.fileno()).st_size
        file.seek(0)
        if file.read(2) != b"MZ":
            raise ValueError("此文件不是 GTA 6 Club 单文件程序。")
        found = _trailer(file, total, False)
        if found is None:
            certificate = _certificate_offset(file, total)
            found = _trailer(file, certificate, True) if certificate is not None else None
        if found is None:
            raise ValueError("缺少有效的 GTA 6 Club 单文件发行标记。")
        offset, size, expected = found
        file.seek(offset)
        if file.read(4) != b"PK\x03\x04":
            raise ValueError("单文件内置程序包无效。")
        if verify:
            file.seek(offset)
            digest = hashlib.sha256()
            remaining = size
            while remaining:
                block = file.read(min(remaining, 1024 * 1024))
                if not block:
                    raise ValueError("单文件未下载完整。")
                remaining -= len(block)
                digest.update(block)
            if digest.digest() != expected:
                raise ValueError("内置程序包 SHA-256 校验失败。")
        # Read through an offset-bounded view so an Authenticode timestamp of arbitrary
        # length is outside the ZIP parser and cannot change ZIP-relative offsets.
        import io

        class Slice(io.RawIOBase):
            def __init__(self):
                self.pos = 0

            def tell(self):
                return self.pos

            def seekable(self):
                return True

            def seek(self, at, origin=0):
                pos = at if origin == 0 else (self.pos if origin == 1 else size) + at
                if pos < 0:
                    raise OSError("negative seek")
                self.pos = pos
                return pos

            def read(self, n=-1):
                remaining = max(0, size - self.pos)
                count = remaining if n < 0 else min(n, remaining)
                file.seek(offset + self.pos)
                data = file.read(count)
                self.pos += len(data)
                return data

        try:
            with zipfile.ZipFile(Slice()) as archive:
                if not 1 <= len(archive.infolist()) <= 2500:
                    raise ValueError("单文件内置文件数量无效。")
                info = archive.getinfo(CATALOG)
                if info.file_size > 1024 * 1024:
                    raise ValueError("单文件清单过大。")
                with archive.open(info) as manifest:
                    first = manifest.readline(180).decode("ascii").rstrip("\n")
                product, sep, version = first.partition("\t")
                if product != CATALOG_ID or not sep or not version or len(version) > 60:
                    raise ValueError("单文件版本清单无效。")
        except (zipfile.BadZipFile, KeyError, UnicodeError) as exc:
            raise ValueError("单文件缺少版本清单。") from exc
    return {"offset": offset, "size": size, "sha256": expected.hex(), "version": version}

