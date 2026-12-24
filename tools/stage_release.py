"""Stage only Club's reviewed public assets for upload to GitHub or Gitee."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import fidelityfx, graphics_sdk
from launcher import component_sources, component_store
from launcher.engine_packages import PACKAGES, _AMD_CLUB
from launcher.lan import PACKAGE as LAN_PACKAGE
from launcher.mods import VICETRACK
from launcher.online_updates import ASSET_NAME, ENTRY_NAME, FEED_NAME, _manifest, _plain_json, verify_release_file
from launcher.single_format import inspect_entry
from tools.make_distribution import file_hash, public_sources
from tools.make_engine_mirrors import AMD_MIRROR, DARNER_BINARY, SOURCES
from tools.make_graphics_offline import _NOTICE_HASHES


def _verify_nvidia(archive, binary, version):
    root = "ClubGraphics/NVIDIA/"
    expected = {"GTA 6 Club.exe": (binary.stat().st_size, file_hash(binary))}
    expected.update({root + "bin/x64/" + k: v for k, v in {**graphics_sdk.NGX, **graphics_sdk.SL}.items()})
    expected.update({root + "licenses/" + k: ((ROOT / "licenses" / k).stat().st_size, v)
                     for k, v in _NOTICE_HASHES.items()})
    with ZipFile(archive) as z:
        names = z.namelist()
        if len(set(names)) != len(names) or set(names) != set(expected) | {"使用说明.txt"}:
            raise ValueError("NVIDIA offline archive has unexpected contents.")
        notes = z.getinfo("使用说明.txt")
        if notes.file_size > 32768 or ("GTA 6 Club v" + version).encode() not in z.read(notes):
            raise ValueError("NVIDIA package release label differs from the EXE.")
        for name, (size, sha) in expected.items():
            info = z.getinfo(name)
            if info.file_size != size or hashlib.sha256(z.read(info)).hexdigest() != sha:
                raise ValueError("NVIDIA package no longer matches the release: " + name)


def assets(directory):
    directory = Path(directory)
    binary = directory / f"GTA 6 Club {directory.name}.exe"
    if not binary.is_file():
        binary = directory / ENTRY_NAME
    version = inspect_entry(binary)["version"]
    from tools.make_single import EXTENSION_NOTICES
    version_parts = tuple(map(int, version.split(".")))
    notices = EXTENSION_NOTICES if version_parts >= (0, 5, 6) else {}
    with ZipFile(binary) as archive:
        names = archive.namelist()
        on_demand = "component-defaults.json" in names
        protected = "ui/club-interface.id" in names
        slim = on_demand and version_parts >= (0, 6, 2) and "runtime/Extensions/vise/shared.zip" not in names
        if slim:
            channels = json.loads(archive.read("release-channel.json"))["channels"]
            if len(channels) != 1 or not channels[0]["url"].startswith("https://cnb.cool/"):
                raise ValueError("The lightweight build requires a CNB component channel.")
        has_lan = (not slim or version_parts >= (0, 6, 5)) and (protected or "ui/lan.js" in names)
        if protected:
            from tools.protect_interface import verify_host
            verify_host(archive.read(ENTRY_NAME), archive.read("ui/club-interface.id").decode("ascii"))
            if any(n.startswith("ui/") and n.count("/") == 1 and n.endswith((".js", ".css")) for n in names):
                raise ValueError("The protected interface also contains loose scripts or styles.")
        if has_lan:
            member = LAN_PACKAGE.bundled_archive
            if (member not in names or archive.getinfo(member).file_size != LAN_PACKAGE.size
                    or hashlib.sha256(archive.read(member)).hexdigest() != LAN_PACKAGE.sha256):
                raise ValueError("The built-in LAN component is missing or differs from the reviewed VI:MP release.")
        plugin = {}
        if not slim and version_parts >= (0, 5, 9):
            from launcher.updates import STORY_FILES
            from launcher.vise import BUNDLE as VISE_BUNDLE
            plugin.update((path, digest) for path, digest in STORY_FILES.items()
                          if version_parts >= (0, 6, 2) or not path.startswith(VISE_BUNDLE + "/"))
        elif not slim and (protected or any(n.startswith("runtime/Extensions/protagonist-swap/") for n in names)):
            from launcher.protagonist_swap import OLD_FILE
            prefix = "runtime/Extensions/protagonist-swap/"
            plugin[prefix + "protagonist-swap.dll"] = OLD_FILE["sha256"]
            plugin[prefix + "protagonist-swap.ini"] = "2241ef996dd87f3c1e17786d34d94d65acc009af8812ac587eaa182f3fd8a92b"
            plugin[prefix + "使用说明.txt"] = "20532cab59074d8c3748fa298b116b3180720631bda97aab7a227024544d86b0"
        if any(n not in names or hashlib.sha256(archive.read(n)).hexdigest() != digest for n, digest in plugin.items()):
            raise ValueError("The bundled story extensions do not match the reviewed releases.")
        if not slim and version_parts >= (0, 5, 8):
            from launcher import ghst_previews
            member, release = ghst_previews.BUNDLE, ghst_previews.RELEASE
            if (member not in names or archive.getinfo(member).file_size != release["size"]
                    or hashlib.sha256(archive.read(member)).hexdigest() != release["sha256"]):
                raise ValueError("The built-in GHST preview archive is missing or has changed.")
            plugin[member] = release["sha256"]
        if any(name.startswith("runtime/Extensions/") and name not in plugin for name in names):
            raise ValueError("The executable contains an on-demand extension.")
        for name, expected in notices.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError("The extension notice has changed: " + name)
        if notices:
            component_sources.extension_records(json.loads(archive.read(component_sources.EXTENSION_INDEX)))
        if on_demand:
            vice = VICETRACK["bundled"]
            allowed = {"runtime/Larp/manifest.json", "runtime/Larp/controls.default.ini",
                       "runtime/Larp/mods/ghst-trainer.example.ini"}
            if not slim:
                allowed.add(vice)
            if not slim and version_parts >= (0, 6, 1):
                from launcher.runtime import FPS_BUILD, FPS_PLAYER
                allowed.add(FPS_PLAYER)
                if FPS_PLAYER not in names or hashlib.sha256(archive.read(FPS_PLAYER)).hexdigest() != FPS_BUILD["sha256"]:
                    raise ValueError("Unexpected LARP performance build")
            if has_lan:
                allowed.add(LAN_PACKAGE.bundled_archive)
            if any(n.startswith("runtime/") and n not in allowed and n not in plugin for n in names):
                raise ValueError("The launcher contains an unexpected runtime file.")
            if vice in names:
                if archive.getinfo(vice).file_size != VICETRACK["size"] or hashlib.sha256(archive.read(vice)).hexdigest() != VICETRACK["sha256"]:
                    raise ValueError("The bundled ViceTrack DLL differs from the Club build.")
            elif not slim and not any(r["id"] == "vicetrack" for r in json.loads(archive.read("component-defaults.json"))):
                raise ValueError("The bundled ViceTrack DLL is missing.")
    from launcher.work_input import BUNDLE_FOLDER, DIGESTS
    if version_parts >= (0, 5, 4):
        with ZipFile(binary) as z:
            for name, digest in DIGESTS.items():
                if hashlib.sha256(z.read(BUNDLE_FOLDER + "/" + name)).hexdigest() != digest:
                    raise ValueError("Unexpected keyboard adapter: " + name)
    verify_release_file(binary, version)
    feed_path = directory / FEED_NAME
    feed = _manifest(_plain_json(feed_path.read_bytes()))
    source_name = f"GTA6Club-v{version}-source.zip"
    source_path = directory / "sources" / source_name
    if (feed["version"] != "v" + version or feed["url"] != ASSET_NAME or not feed["source"]
            or feed["source"]["url"] != source_name):
        raise ValueError("Build the matching portable --github and --gitee release manifest first.")
    if binary.stat().st_size != feed["size"] or file_hash(binary) != feed["sha256"]:
        raise ValueError("The executable does not match release.json.")
    if source_path.stat().st_size != feed["source"]["size"] or file_hash(source_path) != feed["source"]["sha256"]:
        raise ValueError("The source archive does not match release.json.")
    public_sources(source_path, fps=on_demand and version_parts >= (0, 6, 1))
    with ZipFile(binary) as z:
        record = json.loads(z.read("licenses/source-access.json"))
        if record.get("sha256") != feed["source"]["sha256"] or record.get("filename") != source_name:
            raise ValueError("The executable points to a different component source archive.")
    result = {ASSET_NAME: binary, FEED_NAME: feed_path, source_name: source_path}
    if feed.get("delta"):
        patch=directory/"Club.delta"
        if patch.stat().st_size!=feed["delta"]["size"] or file_hash(patch)!=feed["delta"]["sha256"]:
            raise ValueError("差异包校验失败")
        result[patch.name]=patch
    if version_parts >= (0, 6, 0):
        # v0.5.9 accepts only the fixed update name. Both names point to the same reviewed bytes.
        if binary.name != f"GTA 6 Club v{version}.exe":
            raise ValueError("发行文件名中的版本号与内嵌版本不一致。")
        result[binary.name] = binary
    if on_demand:
        return result
    nvidia = directory / f"GTA6Club-v{version}-NVIDIA-offline.zip"
    _verify_nvidia(nvidia, binary, version)
    result[nvidia.name] = nvidia
    digests = {fidelityfx.RELEASE_ASSET: fidelityfx.RELEASE_SHA256,
               AMD_MIRROR: _AMD_CLUB.sha256,
               DARNER_BINARY: PACKAGES["darner"].sha256,
               **{name: digest for name, (_, digest) in SOURCES.items()}}
    for name, digest in digests.items():
        item = directory / name
        if file_hash(item) != digest:
            raise ValueError("Public engine or component digest changed: " + name)
        result[name] = item
    return result


def component_assets(directory, catalog_name=component_sources.CATALOG_NAME):
    directory = Path(directory) / "components"
    catalog = directory / catalog_name
    records = component_sources.signed_catalog(json.loads(catalog.read_bytes()))
    if not records:
        raise ValueError("The signed catalog contains no components.")
    files = {catalog.name: catalog}
    for row in records:
        name = row["asset"]
        path = component_store.safe_location(directory / name)
        if row["id"] == "mandy-lucia" or not component_store.matches(path, {"bytes":row["size"], "sha256":row["sha256"]}):
            raise ValueError("Unreviewed or changed public component: " + name)
        files[name] = path
    return files


def stage(directory, output, *, components=False):
    files = component_assets(directory) if components else assets(directory)
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    extras = {p.name for p in output.iterdir()} - files.keys()
    if extras:
        raise ValueError("Choose an upload folder containing only this release's named assets.")
    for name, source in files.items():
        dest = output / name
        if dest.is_file() and file_hash(dest) == file_hash(source):
            continue
        with tempfile.NamedTemporaryFile(dir=output, prefix=".stage-", delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            shutil.copyfile(source, pending)
            if file_hash(pending) != file_hash(source):
                raise ValueError("Source changed while staging " + name)
            os.replace(pending, dest)
        finally:
            pending.unlink(missing_ok=True)
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Folder containing the final EXE, release.json and components")
    parser.add_argument("--output", type=Path, required=True, help="Destination for the verified public files")
    parser.add_argument("--components", action="store_true", help="Stage the separate components tag")
    args = parser.parse_args()
    for name, file in stage(args.directory, args.output, components=args.components).items():
        print(name, file.stat().st_size, file_hash(file))
