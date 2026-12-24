"""Prepare the reviewed on-demand extension files and their signed baseline index."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from launcher import component_sources as sources, component_store as store, xess_cuda
from launcher.paths import atomic_bytes
from tools.make_component_catalog import add
from tools.make_single import _write_member


def package_files(target, folder, files):
    with ZipFile(target, "w") as archive:
        for name, (size, digest) in sorted(files.items()):
            source = store.safe_location(folder / name)
            if not store.matches(source, {"bytes": size, "sha256": digest}):
                raise ValueError("扩展原文件与审核版本不同：" + name)
            _write_member(archive, name, source.read_bytes())


def prepare(output, previous, xess, key):
    import tempfile
    output.mkdir(parents=True, exist_ok=True)
    records = sources.signed_catalog(json.loads((previous / sources.CATALOG_NAME).read_bytes()))
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        stage = Path(tmp)
        index = stage / sources.EXTENSION_INDEX
        for ident, channel in (("ghst", "enhanced"), ("worldsmith", "official")):
            row = max((r for r in records if r["id"] == ident and r["channel"] == channel),
                      key=lambda r: (sources.key(ident, r["version"]), r["revision"]))
            if sources.awaiting_review(row):
                continue
            asset = previous / row["asset"]
            if not store.matches(store.safe_location(asset), {"bytes": row["size"], "sha256": row["sha256"]}):
                raise ValueError("旧组件与签名记录不同：" + asset.name)
            shutil.copyfile(asset, stage / asset.name)
            add(index, key, ident, row["version"], stage / asset.name, channel, row["revision"])
        asset = stage / f"xess-cuda-{xess_cuda.VERSION}-r1.zip"
        package_files(asset, xess, xess_cuda.FILES)
        add(index, key, "xess-cuda", xess_cuda.VERSION, asset, "official", 1)
        for asset in stage.iterdir():
            dest = output / asset.name
            if dest.exists() and store.hash_file(dest) != store.hash_file(asset):
                raise ValueError("已有不同的目录或组件，请在新目录重建基线：" + asset.name)
        for asset in stage.iterdir():
            if asset != index:
                os.replace(asset, output / asset.name)
        atomic_bytes(output / index.name, index.read_bytes())
        atomic_bytes(ROOT / "launcher" / index.name, index.read_bytes())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--previous", type=Path, default=ROOT / "releases/v0.5.3/components")
    p.add_argument("--xess", type=Path, default=Path(os.environ.get("LOCALAPPDATA", ".")) /
                   "GTA6Club/components/xess-cuda" / xess_cuda.VERSION)
    p.add_argument("--key", type=Path, default=Path.home() / ".gta6club-publisher/components-ed25519.key")
    opts = p.parse_args()
    prepare(opts.output, opts.previous, opts.xess, opts.key)
    for row in sources.signed_catalog(json.loads((opts.output / sources.EXTENSION_INDEX).read_bytes())):
        print(row["asset"], row["size"], row["sha256"])
