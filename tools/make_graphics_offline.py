"""Package a verified Club EXE with its optional NVIDIA x64 runtime for offline use."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import graphics_sdk
from launcher.graphics_offline import SIDECAR, stage_offline
from launcher.online_updates import verify_release_file
from launcher.single_format import inspect_entry


_NOTICE_HASHES = {
    "NVIDIA-DLSS.txt": "3027f23ca5a46dd9cb8183fbd522983a86f64d7daac5982912bf9f214671f294",
    "NVIDIA-Reflex.txt": "ebf83c07fb3b2939908c3795d887afde3161c89a28ba391724efc784ce1bdabe",
    "NVIDIA-NIS.txt": "f80ecfbce8a84a5b4c1c59dc5a9f0ee9cf5a989c9fba3a9486ee874f7595a454",
    "Streamline.txt": "7b6f23e7d6f3ad6292f9308d2b42cdc3d82ae4e9b2abb55f230279d83bedd43d",
    "Streamline-third-party.md": "cb251639994465f31d2178c16acedf1ff4f9cef1c370a09782ed36d4c86c1dca",
}


def _write(z, name, value, compress=ZIP_DEFLATED):
    info = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    info.create_system = 0
    info.compress_type = compress
    if isinstance(value, bytes):
        z.writestr(info, value)
        return
    with value.open("rb") as stream, z.open(info, "w") as out:
        shutil.copyfileobj(stream, out, 1024 * 1024)


def _source_notice(entry, image, version):
    filename = f"GTA6Club-v{version}-source.zip"
    expected = f"https://github.com/dh666i/gta6-club/releases/download/v{version}/{filename}"
    # The build tool's standard EXE has no Authenticode overlay. A signed
    # executable can also carry a certificate after the ZIP payload.
    with tempfile.TemporaryFile() as payload, entry.open("rb") as binary:
        binary.seek(image["offset"])
        remaining = image["size"]
        while remaining:
            data = binary.read(min(remaining, 1024 * 1024))
            if not data:
                raise ValueError("启动器资源未读完整。")
            payload.write(data)
            remaining -= len(data)
        with ZipFile(payload) as z:
            if z.getinfo("licenses/source-access.json").file_size > 32768:
                raise ValueError("启动器的源码记录无效。")
            source = json.loads(z.read("licenses/source-access.json"))
    if source.get("filename") != filename or source.get("url") != expected:
        raise ValueError("请使用已配置对应版本源码下载地址的公开版 Club EXE。")
    if (not isinstance(source.get("size"), int) or source["size"] < 1 or
            not isinstance(source.get("sha256"), str) or not re.fullmatch("[a-fA-F0-9]{64}", source["sha256"])):
        raise ValueError("缺少 LARP 和 GHST 对应源码的校验信息。")
    return expected, source["sha256"]


def build(entry, sdk, output):
    entry, sdk, output = (Path(path).resolve() for path in (entry, sdk, output))
    image = inspect_entry(entry)
    version = image["version"].lstrip("v")
    verify_release_file(entry, version)
    if output.suffix.lower() != ".zip" or output in (entry, sdk):
        raise ValueError("请使用单独的 ZIP 作为完整离线版的输出。")
    source_url, source_sha = _source_notice(entry, image, version)
    root = "ClubGraphics/NVIDIA"
    notice = f"""GTA 6 Club v{version}（Windows x64） · NVIDIA 图形组件离线版

解压本目录后，打开「GTA 6 Club.exe」。请将 ClubGraphics 文件夹保留在程序旁边。
已有 Club 的玩家也可以在「画质与性能」或「关于」的图形组件中选择这个 ZIP 导入。

LARP 和 Darner 都可以使用随附的 NVIDIA® DLSS 与 NVIDIA® Streamline。
本包提供匹配的 DLSS {graphics_sdk.VERSION} 和 Streamline {graphics_sdk.STREAMLINE} x64 运行库。
包内的启动器与同版本的常规单文件 EXE 相同。Darner 内核、显卡驱动和游戏由玩家另行准备。

NVIDIA DLSS、NVIDIA Streamline、NVIDIA Reflex 和 NVIDIA Image Scaling 由 NVIDIA Corporation 提供。
NVIDIA 及其相关商标归 NVIDIA Corporation 所有。随附运行库用于 GTA 6 Club，在支持的 NVIDIA 显卡上使用。
使用随附 NVIDIA 组件适用 ClubGraphics/NVIDIA/licenses 目录中相应的原始许可与第三方声明。
官方组件来源
{graphics_sdk.SOURCE}
{graphics_sdk.STREAMLINE_SOURCE}

LARP 与 GHST 的 GPL 许可位于启动器「关于」中的第三方许可。对应版本的完整组件源码见同一发行版的附件。
{source_url}
源码附件 SHA-256  {source_sha}
"""
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".club-nvidia-build-", dir=output.parent) as tmp:
        stage = Path(tmp)
        dlls = stage / "x64"
        dlls.mkdir()
        stage_offline(sdk, dlls, complete=True)
        archive = stage / "app.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
            _write(z, "GTA 6 Club.exe", entry, ZIP_STORED)
            _write(z, "使用说明.txt", notice.encode("utf-8-sig"))
            for dll in sorted(dlls.iterdir()):
                _write(z, f"{SIDECAR}/{dll.name}", dll)
            for name, expected in sorted(_NOTICE_HASHES.items()):
                raw = (ROOT / "licenses" / name).read_bytes()
                if hashlib.sha256(raw).hexdigest() != expected:
                    raise ValueError("NVIDIA 许可文件与原版不一致：" + name)
                _write(z, f"{root}/licenses/{name}", raw)
        with ZipFile(archive) as z:
            if z.testzip():
                raise ValueError("离线版压缩包校验失败。")
        os.replace(archive, output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", type=Path, required=True, help="Final GTA 6 Club single-file executable")
    parser.add_argument("--sdk", type=Path, required=True, help="Official Streamline x64 SDK ZIP or release DLL directory")
    parser.add_argument("--output", type=Path, required=True, help="Complete Club offline distribution ZIP")
    args = parser.parse_args()
    print(build(**vars(args)))


if __name__ == "__main__":
    main()
