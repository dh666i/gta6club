"""Prepare distributable Windows engine assets and their corresponding sources for Club releases."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher.engine_packages import PACKAGES, _AMD_CLUB, _AMD_FILES, _AMD_SHADER, _inventory_hash
from tools.make_distribution import file_hash


VC_RUNTIME = {"bin/msvcp140.dll", "bin/vcruntime140.dll", "bin/vcruntime140_1.dll"}
AMD_MIRROR = _AMD_CLUB.asset
AMD_SOURCE = f"larp-{_AMD_CLUB.version}-source.tar.gz"
DARNER_BINARY = "darner-v2026.12.08.01.exe"
# Unmodified source archives for the exact binaries; both include the original
# license, source, build scripts and lockfile.
SOURCES = {
    AMD_SOURCE: (
        "https://codeload.github.com/larpcity/larp/tar.gz/cd23ba3f5f9a0f2a6b57ef0f52c6603e503cbcce",
        "bda2f8c8e0e8bdc10979f8637e8683cd06eca4b3b958de6004e8768d68e5a1bc"),
    "darner-v2026.12.08.01-source.tar.gz": (
        "https://git.gtahub.st/TrustNo1/Darner/archive/75577da497e5113c7c13d121bea4a9b395baf39e.tar.gz",
        "e4f15fac8cfaff5e168cac92ff4bacf3b625d5db6f38f38b8a08741e55cf093a"),
}


def _verified(source, digest):
    source = Path(source)
    if not source.is_file() or file_hash(source) != digest:
        raise ValueError(f"{source.name} does not match the upstream release.")
    return source


def _write(archive, name, data):
    info = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    info.create_system = 0
    archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=6)


def _amd_zip(source, output):
    release = PACKAGES["larp-amd"]
    _verified(source, release.sha256)
    if Path(source).stat().st_size != release.size:
        raise ValueError("Unexpected upstream LARP archive size")
    inventory = {}
    with ZipFile(source) as src, ZipFile(output, "w") as out:
        for upstream in sorted(src.namelist()):
            if not upstream.startswith("Larp/"):
                continue
            name = upstream[len("Larp/"):]
            if name not in _AMD_FILES and not _AMD_SHADER.fullmatch(name):
                continue
            data = src.read(upstream)
            inventory[name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            if name not in VC_RUNTIME:
                _write(out, upstream, data)
        if _inventory_hash(inventory) != release.inventory_sha256:
            raise ValueError("Unexpected list of files in upstream LARP AMD archive")
        # The launcher requires the official system VC++ Redistributable at startup.
        # Ship the original notices for the Direct3D Agility and FidelityFX runtimes.
        for name in ("Direct3D-1.620.2.txt", "FidelityFX-2.4.0.txt", "FidelityFX-third-party.md"):
            _write(out, "licenses/" + name, (ROOT / "licenses" / name).read_bytes())
        _write(out, "SOURCE.txt", (
            "GTA 6 Club - optional Windows AMD LARP component\n"
            f"LARP {release.version}, GPL-3.0-or-later. Files are unchanged from the upstream release.\n"
            f"The complete corresponding source is available in {AMD_SOURCE} "
            "alongside this ZIP.\n" + SOURCES[AMD_SOURCE][0] + "\n"
        ).encode("utf-8"))
    return _inventory_hash({k: v for k, v in inventory.items() if k not in VC_RUNTIME})


def stage(output, amd, darner, sources):
    output, sources = Path(output).resolve(), Path(sources)
    darner = _verified(darner, PACKAGES["darner"].sha256)
    archives = [_verified(sources / name, digest) for name, (_, digest) in SOURCES.items()]
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".engines-", dir=output) as scratch:
        scratch = Path(scratch)
        inventory = _amd_zip(amd, scratch / AMD_MIRROR)
        shutil.copyfile(darner, scratch / DARNER_BINARY)
        for item in archives:
            shutil.copyfile(item, scratch / item.name)
        for item in scratch.iterdir():
            os.replace(item, output / item.name)
    return inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--amd", type=Path, required=True, help="Original Windows AMD FULL ZIP")
    parser.add_argument("--darner", type=Path, required=True, help="Original Windows Darner executable")
    parser.add_argument("--sources", type=Path, required=True, help="Directory containing the two pinned source archives")
    args = parser.parse_args()
    inventory = stage(**vars(args))
    for name in (AMD_MIRROR, DARNER_BINARY, *SOURCES):
        path = args.output / name
        print(name, path.stat().st_size, file_hash(path))
    print("AMD installed inventory SHA-256", inventory)


if __name__ == "__main__":
    main()
