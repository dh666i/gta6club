"""Prepare signed standalone packages from the reviewed Club build, without uploading them."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import fidelityfx, graphics_sdk, teneight
from launcher.component_store import matches
from tools.make_component_catalog import add
from tools.make_distribution import SHADER, checked_path, file_hash
from tools.make_single import _write_member


def build(output, key, author_downloads=False):
    output.mkdir(exist_ok=True, parents=True)
    runtime = ROOT / "runtime/Larp"
    inventory = json.loads(checked_path(runtime, "manifest.json").read_bytes())
    files = inventory["files"]
    core, ghst = inventory["coreVersion"], inventory["trainerVersion"]
    catalog = output / "components.json"

    def verified(folder, name, spec):
        file = checked_path(folder, name)
        if not matches(file, spec):
            raise ValueError("Component differs from its reviewed inventory: " + name)
        return file

    def publish(folder, name, spec, ident, version, filename, channel, revision=0):
        src = verified(folder, name, spec)
        target = output / filename
        if not matches(target, spec):
            if target.exists():
                raise ValueError("A package at this name has a different digest: " + filename)
            with tempfile.NamedTemporaryFile(dir=output, prefix=".package-", delete=False) as tmp:
                pending = Path(tmp.name)
            try:
                shutil.copyfile(src, pending)
                if not matches(pending, spec):
                    raise ValueError("Component changed during packaging: " + name)
                os.replace(pending, target)
            finally:
                pending.unlink(missing_ok=True)
        add(catalog, key, ident, version, target, channel, revision)

    core_files = {"BUILD.txt", "LICENSE.txt", "licenses/Direct3D-1.620.2.txt", "licenses/LARP-Club.patch",
                  "bin/larp.exe", "bin/D3D12/D3D12Core.dll", "bin/msvcp140.dll", "bin/vcruntime140.dll",
                  "bin/vcruntime140_1.dll"} | {n for n in files if SHADER.fullmatch(n)}
    if not any(n.endswith(".dxil") for n in core_files):
        raise ValueError("LARP build is missing shader replacements.")
    with tempfile.TemporaryDirectory(dir=output) as work:
        work = Path(work)
        name = "larp-" + core + "-club-nvidia-r1.zip"
        with ZipFile(work / name, "w") as package:
            for n in sorted(core_files):
                _write_member(package, "Larp/" + n, verified(runtime, n, files[n]).read_bytes())
            _write_member(package, "Larp/licenses/Microsoft-VC-Runtime.txt",
                          checked_path(ROOT / "licenses", "Microsoft-VC-Runtime.txt").read_bytes())
        publish(work, name, {"sha256":file_hash(work/name), "bytes":(work/name).stat().st_size},
                "larp", core, name, "enhanced", 1)
    rel = "bundled-mods/ghst-trainer.dll"
    publish(runtime, rel, files[rel], "ghst", ghst, f"ghst-{ghst}-zh-CN-r1.dll", "enhanced", 1)
    size, sha = teneight.BUNDLE_SPEC
    publish(ROOT, teneight.BUNDLE, {"bytes":size, "sha256":sha}, "teneight", teneight.VERSION,
            "TenEight-" + teneight.VERSION + ".zip", "official")
    from tools.make_fsr_package import build as fsr_package
    from tools.make_graphics_offline import _NOTICE_HASHES
    with tempfile.TemporaryDirectory(dir=output) as work:
        work = Path(work)
        name = fidelityfx.RELEASE_ASSET
        fsr_package(runtime / "bin/fsr", work / name)
        publish(work, name, {"bytes":fidelityfx.RELEASE_SIZE, "sha256":fidelityfx.RELEASE_SHA256},
                "fsr", "v"+fidelityfx.VERSION, name, "official")
        for ident, version, libraries in (("dlss", graphics_sdk.VERSION, graphics_sdk.NGX),
                ("streamline", graphics_sdk.STREAMLINE, {**graphics_sdk.SL, **graphics_sdk.NGX})):
            name = ident + "-v" + version + "-windows-x64.zip"
            with ZipFile(work/name, "w") as package:
                for dll, (size, sha) in sorted(libraries.items()):
                    path = verified(runtime, "bin/dlss/"+dll, {"bytes":size, "sha256":sha})
                    _write_member(package, "bin/x64/"+dll, path.read_bytes())
                for notice, sha in sorted(_NOTICE_HASHES.items()):
                    path = checked_path(ROOT/"licenses", notice)
                    if file_hash(path) != sha:
                        raise ValueError("Supplier notice differs from the reviewed version: " + notice)
                    _write_member(package, "licenses/"+notice, path.read_bytes())
            publish(work, name, {"bytes":(work/name).stat().st_size, "sha256":file_hash(work/name)},
                    ident, "v"+version, name, "official")
        if author_downloads:
            from launcher.component_updates import _route_payload
            from launcher.paths import Paths
            paths = Paths.for_user(ROOT, work)
            seeds = json.loads((ROOT/"launcher/component-defaults.json").read_bytes())
            for row in seeds:
                ident = row["id"]
                if ident not in ("vodka", "larp", "larp-amd", "darner", "worldsmith", "ghst"):
                    continue
                spec = {"bytes":row["size"], "sha256":row["sha256"]}
                name = ident+"-"+row["version"]+"-upstream"+Path(row["asset"]).suffix
                if matches(output / name, spec):
                    add(catalog, key, ident, row["version"], output/name, "official", 0)
                    continue
                file = _route_payload(row, paths, work, lambda *_:None, [])
                publish(work, file.name, spec, ident, row["version"], name, "official")
    return catalog


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--key", type=Path, default=Path.home()/".gta6club-publisher/components-ed25519.key")
    parser.add_argument("--author-downloads", action="store_true", help="Also mirror authenticated, unmodified upstream assets")
    args = parser.parse_args()
    print(build(args.output, args.key, args.author_downloads))
