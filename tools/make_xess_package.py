"""Build Club's optional r10FIX component from a compiled copy and the supplied SDKs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED


ASSET = "GTA6Club-LARP-RR-r10FIX-XeSS-CUDA.zip"
ROOT = Path(__file__).resolve().parents[1]


def write(archive, name, data):
    entry = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
    entry.compress_type = ZIP_DEFLATED
    archive.writestr(entry, data)


def build(source, runtime, compiled, output):
    files = {"bin/larp.exe": compiled / "release/larp.exe", "LICENSE": source / "LICENSE",
             "bin/D3D12/D3D12Core.dll": ROOT / "runtime/Larp/bin/D3D12/D3D12Core.dll",
             "licenses/Direct3D.txt": ROOT / "runtime/Larp/licenses/Direct3D-1.620.2.txt",
             "bindings.default.ini": source / "crates/larp-hle/src/modules/gameinput/bindings.ini",
             "licenses/Intel-XeSS.txt": runtime / "bin/xess/LICENSE.txt",
             "licenses/Intel-third-party.txt": runtime / "bin/xess/third-party-programs.txt"}
    for prefix, directory in (("bin/shader-replace", compiled / "shader-replace"),
                              ("bin/xess-cuda", runtime / "bin/xess-cuda")):
        for file in directory.rglob("*"):
            if file.is_file():
                files[prefix + "/" + file.relative_to(directory).as_posix()] = file
    for name in ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        files["bin/" + name] = runtime / "bin" / name
    if not all(name in files for name in ("bin/xess-cuda/version.dll", "bin/xess-cuda/dlssg_sm86/xefg/xefg_kernels.dll")):
        raise ValueError("Incomplete XeSS runtime")
    output.mkdir(parents=True, exist_ok=True)
    path = output / ASSET
    manifest = {}
    with ZipFile(path, "w") as archive:
        for name, file in sorted(files.items()):
            data = file.read_bytes()
            manifest[name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            write(archive, name, data)
        catalog = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode()
        write(archive, "files.json", catalog)
    source_file = output / "sources/LARP-RR-r10FIX-source.zip"
    source_file.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(source_file, "w") as archive:
        for parent, dirs, names in os.walk(source):
            dirs[:] = sorted(d for d in dirs if d not in ("target", ".git"))
            for name in sorted(names):
                file = Path(parent) / name
                write(archive, file.relative_to(source).as_posix(), file.read_bytes())
    print(path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest(), hashlib.sha256(catalog).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for arg in ("source", "runtime", "compiled", "output"):
        parser.add_argument(arg, type=Path)
    build(**vars(parser.parse_args()))
