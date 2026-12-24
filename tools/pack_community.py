"""Assemble the open-source launcher without a personal release channel or game payloads."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import __version__
from launcher.updates import APP, REQUIRED, _native_version, version_key
from tools import community_art, fork_catalog, make_distribution as public, make_single, protect_interface


def collect(root, github=None):
    fork_catalog.check_catalog()
    # Keep only the public photo and the generated covers and icon from the artwork set.
    names = set(REQUIRED | public.UI_FILES) - public.ART.keys() - set(protect_interface.MEMBERS)
    names.update({"ui/assets/club-coast.webp", "runtime/Larp/manifest.json"})
    inputs = {name: public.checked_path(root, name) for name in names}
    for name, data in community_art.generate():
        path = public.checked_path(root, name)
        if path.read_bytes() != data:
            raise ValueError("Regenerate the community artwork: " + name)
        inputs[name] = path
    inputs.update(public.work_input_files(root))
    if _native_version(inputs[APP]) != version_key(__version__)[:3]:
        raise ValueError("Desktop host version differs from launcher/__init__.py")
    public.verify_backend(inputs["desktop/backend.exe"])
    public.verify_desktop_icon(inputs[APP], inputs["ui/assets/launcher.ico"])
    fingerprint = hashlib.sha256(protect_interface.source_archive(root)).hexdigest()
    protect_interface.verify_host(inputs[APP].read_bytes(), fingerprint)
    inputs["ui/club-interface.id"] = fingerprint.encode("ascii")
    for name in ("components.json", "component-defaults.json", "club-extensions.json"):
        inputs[name] = public.checked_path(root, "launcher/" + name)
    records = json.loads(inputs["runtime/Larp/manifest.json"].read_bytes())["files"]
    for rel in ("controls.default.ini", "mods/ghst-trainer.example.ini"):
        name = "runtime/Larp/" + rel
        path = public.checked_path(root, name)
        if public.file_hash(path) != records[rel]["sha256"] or path.stat().st_size != records[rel]["bytes"]:
            raise ValueError("Update the defaults manifest for " + name)
        inputs[name] = path
    for notice in public.NOTICES:
        name = "licenses/" + notice
        inputs[name] = public.checked_path(root, name)
    for name, expected in json.loads(inputs["licenses/terms.json"].read_bytes())["files"].items():
        if name not in public.NOTICES or public.file_hash(inputs["licenses/" + name]) != expected:
            raise ValueError("License digest mismatch: " + name)
    for local, member in (("runtime/Larp/licenses/ViceTrack", "licenses/ViceTrack"),
                          ("runtime/Extensions/worldsmith", "licenses/Worldsmith")):
        for name in (("CREDITS.md", "LICENSE", "FONT-LICENSE.txt", "ViceTrack-zh-CN.patch")
                     if member.endswith("ViceTrack") else ("LICENSE", "NOTICE.md")):
            inputs[member + "/" + name] = public.checked_path(root, local + "/" + name)
    inputs["licenses/GPL-3.0.txt"] = public.checked_path(root, "LICENSE")
    inputs["licenses/iroh-MIT.txt"] = public.checked_path(root, "vendor/iroh/LICENSE-MIT")
    inputs["licenses/INDEX.txt"] = (
        "GTA 6 Club · 迟迟 · GPL-3.0-only\n原始项目 https://github.com/dh666i/gta6club\n"
        "社区构建仅含启动器。下列历史组件说明供查阅，游戏内核、联机包和第三方扩展需另行准备。\n\n"
    ).encode("utf-8") + inputs["licenses/INDEX.txt"].read_bytes()
    if github:
        inputs["release-channel.json"] = make_single._json(make_single.publisher_channels(None, github=github))
    return inputs


def build(github=None):
    version = make_single._version(__version__)
    output = ROOT / "releases" / ("v" + version) / ("GTA 6 Club v" + version + ".exe")
    entries = collect(ROOT, github)
    with tempfile.TemporaryDirectory(prefix="club-community-") as tmp:
        stage = Path(tmp)
        payload = stage / "app.zip"
        make_single.write_payload(payload, version, entries)
        host = make_single.compile_entry(ROOT, stage, version, public.file_hash(payload))
        public.verify_desktop_icon(host, entries["ui/assets/launcher.ico"])
        make_single.join_entry(host, payload, output)
    print(output, output.stat().st_size, "bytes")
    print("SHA-256", public.file_hash(output))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--github", metavar="OWNER/REPO", help="Optional release channel for your own fork")
    build(cli.parse_args().github)
