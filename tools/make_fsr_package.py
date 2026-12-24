"""Build the optional, version-pinned AMD FSR download for Club's release mirrors."""
import argparse
import hashlib
import os
from pathlib import Path
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import __version__
from launcher.fidelityfx import FILES, RELEASE_ASSET, RELEASE_SHA256, RELEASE_SIZE


def build(source, output):
    source, output = Path(source), Path(output)
    if output.suffix.lower() != ".zip":
        raise ValueError("FSR 发行包需要使用 ZIP 扩展名。")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".fsr-release-", dir=output.parent) as temp:
        packed = Path(temp) / RELEASE_ASSET
        with ZipFile(packed, "w", compression=ZIP_DEFLATED, compresslevel=9) as out:
            for name, spec in sorted(FILES.items()):
                data = (source / name).read_bytes()
                if (len(data), hashlib.sha256(data).hexdigest()) != spec:
                    raise ValueError("FSR 组件原文件与发行版本不匹配：" + name)
                out.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED, compresslevel=9)
            for notice in ("FidelityFX-2.4.0.txt", "FidelityFX-third-party.md"):
                out.writestr(ZipInfo("licenses/" + notice), (ROOT / "licenses" / notice).read_bytes(),
                             compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(packed) as check:
            if check.testzip():
                raise ValueError("FSR 发行包未通过校验。")
        with packed.open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
        if packed.stat().st_size != RELEASE_SIZE or digest.hexdigest() != RELEASE_SHA256:
            raise ValueError("生成的 FSR 包与启动器固定的发行校验值不同。")
        os.replace(packed, output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "runtime/Larp/bin/fsr")
    parser.add_argument("--output", type=Path, default=ROOT / "releases" / ("v" + __version__) / RELEASE_ASSET)
    args = parser.parse_args()
    print(build(args.source, args.output))
