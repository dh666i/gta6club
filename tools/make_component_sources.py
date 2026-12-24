"""Build an offline corresponding-source ZIP for the two Rust binaries in a Club release."""

import argparse
import hashlib
import json
import os
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

LARP_VERSION = "v1.3.1-club.1"
LARP_COMMIT = "01a5913403c77f5f86823079791e963f92998daf"
GHST_COMMIT = "839b9f44bea8020d8dcebf30dc365c9a533c1cdc"
LOCKS = {
    "larp": "198da7688f8e33b8cfba4fc8da367d0803025b151cb5588f9f1744b7c86b99dc",
    "ghst": "896452477cdc50704a9dbc41f7f35c750d111fe84172114e5f54ae0d4c2ceb7b",
}
BUILD_FILES = {"Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "rustfmt.toml", "README.md",
               "LICENSE", "NOTICE.md", "THIRD_PARTY.md", "CONTRIBUTING.md", ".larp-root",
               "ghst-trainer.example.ini", "ghst-trainer-vehicles.example.txt"}
BUILD_DIRS = {"crates", "apps", ".cargo", "locales", "shaders"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_files(root):
    for folder, children, names in os.walk(root):
        children[:] = sorted(c for c in children if c != "target" and (Path(folder) != root or c in BUILD_DIRS))
        for name in sorted(names):
            path = Path(folder) / name
            rel = path.relative_to(root)
            if len(rel.parts) == 1 and name not in BUILD_FILES:
                continue
            # Upstream optional administration/injection utilities, previews and a
            # local-only screenshot example are not build inputs.
            if rel.as_posix().endswith("/examples/check_zh.rs") or path.suffix.lower() in {".pdb", ".exe", ".dll", ".zip"}:
                continue
            yield rel.as_posix(), path


def packages(lock):
    # Only registry entries in the version-4 Cargo.lock. The two release workspaces are fully pinned.
    try:
        import tomllib
    except ImportError:
        from pip._vendor import tomli as tomllib
    data = tomllib.loads(lock.decode("utf8"))
    return [c for c in data["package"] if "source" in c]


def add_vendor(archive, crate, pkg):
    raw = crate.read_bytes()
    if digest(raw) != pkg["checksum"]:
        raise ValueError(f"Crate source checksum failed: {crate.name}")
    prefix = pkg["name"] + "-" + pkg["version"]
    files = {}
    with tarfile.open(crate, "r:gz") as members:
        for item in members:
            path = PurePosixPath(item.name)
            if path.parts[0] != prefix or ".." in path.parts or path.is_absolute():
                raise ValueError(f"Invalid archive path: {item.name}")
            if not item.isfile():
                if item.isdir():
                    continue
                raise ValueError(f"Unexpected source link: {item.name}")
            rel = PurePosixPath(*path.parts[1:]).as_posix()
            content = members.extractfile(item).read()
            files[rel] = digest(content)
            archive.writestr("vendor/" + prefix + "/" + rel, content)
    archive.writestr("vendor/" + prefix + "/.cargo-checksum.json",
                     json.dumps({"files":files, "package":pkg["checksum"]}, separators=(",", ":")))


README = f"""# 对应源码

本压缩包包含本次发布的 LARP 和 GHST 实际使用的 Rust、HLSL、资源和配置源码，以及 Cargo.lock 中固定版本的第三方 crate、校验和及其原授权文件。LARP 的 shader-replace 文件由 larp/apps/larp/build.rs 通过 Windows SDK 的 DXC 从 larp/shaders 源码生成。

- LARP Windows NVIDIA {LARP_VERSION}，起点为 https://github.com/larpcity/larp/commit/{LARP_COMMIT}
- GHST v0.5.3，起点为 https://github.com/ghstace/ghst-trainer/commit/{GHST_COMMIT}
- 中文菜单适配参考 https://github.com/chromium4850/ghst-trainer-chinese/tree/v0.4.6-cn.1 ，新增菜单和状态文本按 v0.5.3 更新。GHST 的独立授权和原作者署名见 ghst/LICENSE、ghst/NOTICE.md 和 ghst/THIRD_PARTY.md。
- Club 版本的 LARP 按采样窗口统计实际呈现帧数，供 F9 面板和本地性能记录使用。发行文件采用路径映射。

## 构建

使用 64 位 Windows、Visual Studio C++ Build Tools、Windows SDK 及 DXC、Rust 1.98.1 x86_64-pc-windows-msvc。解压到可写文件夹，在此目录运行 Build.ps1。锁定的 Cargo 依赖已放在 vendor 目录，构建可离线执行。输出在 larp/target/release/larp.exe 和 ghst/target/release/ghst_trainer.dll，着色器在 larp/target/shader-replace。原项目和依赖的许可证位于各自目录内。Windows 工具链和供应商运行库由对应供应商提供。
"""
BUILD = r"""$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $env:CARGO_INCREMENTAL = '0'
    $env:LARP_BUILD = 'LARP_RELEASE_TAG'
    $env:RUSTFLAGS = '--remap-path-prefix=' + $env:USERPROFILE + '=/build/user --remap-path-prefix=' + $PSScriptRoot + '=/source'
    foreach ($component in 'larp', 'ghst') {
        Push-Location $component
        try {
            if ($component -eq 'larp') {
                & cargo build --release --locked --offline -p larp --bin larp
            } else {
                & cargo build --release --locked --offline -p ghst-trainer
            }
            if ($LASTEXITCODE) { throw "Build failed: $component" }
        } finally { Pop-Location }
    }
} finally { Pop-Location }
""".replace("LARP_RELEASE_TAG", LARP_VERSION)
CONFIG = """
[source.crates-io]
replace-with = "club-vendor"

[source.club-vendor]
directory = "../vendor"
"""


def generate(larp, ghst, caches, destination):
    crate_versions = {}
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(".part")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
            out.writestr("README.md", README.encode())
            out.writestr("Build.ps1", BUILD.replace("\n","\r\n").encode("utf-8-sig"))
            for label, root in (("larp",larp),("ghst",ghst)):
                lock = (root/"Cargo.lock").read_bytes()
                if digest(lock) != LOCKS[label]:
                    raise ValueError(f"Unexpected {label} lockfile")
                for pkg in packages(lock):
                    if pkg["source"] != "registry+https://github.com/rust-lang/crates.io-index":
                        raise ValueError(f"Source missing for registry dependency: {pkg['name']}")
                    crate_versions[pkg["name"]+"-"+pkg["version"]] = pkg
                for name, path in source_files(root):
                    if name != ".cargo/config.toml":
                        out.write(path, label+"/"+name)
                config = root/".cargo/config.toml"
                original = config.read_text(encoding="utf8") if config.is_file() else ""
                out.writestr(label+"/.cargo/config.toml", (original+"\n"+CONFIG).encode())
            for name, pkg in sorted(crate_versions.items()):
                crate = next((c/(name+".crate") for c in caches if (c/(name+".crate")).is_file()),None)
                if crate is None:
                    raise ValueError(f"Missing locked dependency: {name}")
                add_vendor(out, crate, pkg)
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)
    return destination


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--larp", required=True, type=Path)
    parser.add_argument("--ghst", required=True, type=Path)
    parser.add_argument("--crate-cache", type=Path, action="append", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args=parser.parse_args()
    print(generate(args.larp, args.ghst, args.crate_cache, args.output))

