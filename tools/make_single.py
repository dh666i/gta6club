"""Build a portable, self-extracting GTA 6 Club entry point using the audited public file set."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import __version__
from launcher.mods import VICETRACK
from launcher.online_updates import release_base
from launcher.single_format import CATALOG, CATALOG_ID, MAGIC, MAX_UNPACKED, TRAILER, inspect_entry
from launcher.updates import APP, REQUIRED, _native_version, version_key
from tools import make_distribution as public


def _json(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", value, re.ASCII):
        raise ValueError("Use a three-part public Windows release version such as 0.4.0.")
    if any(int(part) > 65534 for part in value.split(".")):
        raise ValueError("Windows release version part exceeds 65534.")
    return value


def _web_url(url):
    if not isinstance(url, str) or len(url) > 2048 or any(ord(c) < 33 or c in '\\<>"' for c in url):
        raise ValueError("Invalid HTTPS release URL")
    parts = urlsplit(url)
    if not parts.hostname or parts.username or parts.password or parts.fragment:
        raise ValueError("Invalid release URL host")
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1")):
        raise ValueError("Use HTTPS for the publisher channel (HTTP is only allowed on loopback).")
    return url


def publisher_channels(channel_url=None, *, github=None, gitee=None, cnb=None, trusted_hosts=()):
    if channel_url is None:
        urls = []
    elif isinstance(channel_url, str):
        urls = [channel_url]
    else:
        urls = list(channel_url)
    for repo, prefix in ((cnb, "https://cnb.cool/"), (github, "https://api.github.com/repos/"),
                         (gitee, "https://gitee.com/api/v5/repos/")):
        if repo is None:
            continue
        if not re.fullmatch(r"[\w-][\w.-]*/[\w-][\w.-]*", repo, re.ASCII):
            raise ValueError("The release repository must be owner/repo.")
        if prefix == "https://cnb.cool/":
            urls.insert(0, prefix + repo + "/-/releases/latest")
        else:
            urls.append(prefix + repo + "/releases/latest")
    unique = list(dict.fromkeys(_web_url(u) for u in urls))
    if not unique:
        return None
    channels = [{"url": url, "allowedHosts": list(trusted_hosts)} for url in unique]
    # Older clients understand the first member; new clients probe all listed publishers.
    return {**channels[0], "channels": channels}


def _write_member(archive, name, data):
    info = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_DEFLATED
    info.create_system = 0
    archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def write_payload(target, version, entries):
    """Store reviewed inputs with a deterministic inventory parsed by the .NET bootstrap."""
    _version(version)
    names = set()
    dirs = set()
    rows = [CATALOG_ID + "\t" + version]
    total = 0
    with ZipFile(target, "w", compression=ZIP_DEFLATED, compresslevel=9, allowZip64=False) as out:
        for name, value in sorted(entries.items()):
            if not isinstance(name, str) or len(name) > 220 or "\\" in name:
                raise ValueError("Invalid application member")
            parts = name.split("/")
            if any(not part or part.startswith(".") or len(part) > 120 or part.endswith((" ", "."))
                   or any(ord(c) < 32 or c in '<>:"|?*' for c in part) or
                   re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", part.split(".")[0], re.I)
                   for part in parts):
                raise ValueError("Invalid application member: " + name)
            canonical = name.casefold()
            if canonical in names or canonical == CATALOG.casefold():
                raise ValueError("Duplicate application member: " + name)
            names.add(canonical)
            dirs.update("/".join(parts[:i]).casefold() for i in range(1, len(parts)))
            data = value.read_bytes() if isinstance(value, Path) else value
            if not isinstance(data, bytes) or len(data) > 256 * 1024 * 1024:
                raise ValueError("Invalid length for " + name)
            total += len(data)
            if total > MAX_UNPACKED:
                raise ValueError("Unpacked application exceeds the bootstrap limit")
            rows.append(f"{hashlib.sha256(data).hexdigest()}\t{len(data)}\t{name}")
            _write_member(out, name, data)
        if dirs & names or len(names) > 2499:
            raise ValueError("Ambiguous application paths or too many files")
        _write_member(out, CATALOG, ("\n".join(rows) + "\n").encode("utf-8"))


def compile_entry(root, stage, version, payload_hash):
    """Compile only the tiny BCL bootstrap; it has no app-local DLL dependencies."""
    _version(version)
    if not re.fullmatch("[a-f0-9]{64}", payload_hash):
        raise ValueError("Invalid payload fingerprint")
    config = stage / "Release.cs"
    config.write_text(
        'namespace ClubPackage { internal static class Release {\n'
        f' internal const string Version="{version}";\n'
        f' internal const string WindowsVersion="{version}.0";\n'
        f' internal const string PayloadHash="{payload_hash}";\n'
        '} }\n', encoding="ascii")
    stub = stage / "ClubEntry.exe"
    compiler = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([
        str(compiler), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/debug-",
        "/out:" + str(stub), "/win32manifest:" + str(root / "desktop/app.manifest"),
        "/win32icon:" + str(root / "ui/assets/launcher.ico"), "/r:System.dll", "/r:System.Core.dll",
        "/r:System.IO.Compression.dll", "/r:System.Windows.Forms.dll",
        str(config), str(root / "desktop/SingleFile.cs"),
    ], check=True)
    return stub


def join_entry(stub, payload, output):
    digest = bytes.fromhex(public.file_hash(payload))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".single-", delete=False) as f:
        temp = Path(f.name)
    try:
        with temp.open("wb") as writer:
            for path in (stub, payload):
                with path.open("rb") as reader:
                    shutil.copyfileobj(reader, writer, 1024 * 1024)
            writer.write(TRAILER.pack(MAGIC, payload.stat().st_size, digest))
            writer.flush()
            os.fsync(writer.fileno())
        package = inspect_entry(temp)
        if package["sha256"] != digest.hex() or package["offset"] != stub.stat().st_size:
            raise ValueError("Finished entry point differs from its payload")
        os.replace(temp, output)
    finally:
        temp.unlink(missing_ok=True)


def _source_sidecar(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and public.file_hash(dest) == public.file_hash(source):
        return
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        shutil.copyfile(source, temp)
        if public.file_hash(temp) != public.file_hash(source):
            raise ValueError("Corresponding source changed during packaging")
        os.replace(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


EXTENSION_NOTICES = {
    "licenses/ReShade-BSD.txt": "237ded5b8344f820113efab1e65e91e1f159d9202c5b4856606a0590d3ffdab0",
    "licenses/RenoDX-MIT.txt": "e9e2da3991a48d9c09b710c9ddbf5673275b6d569c976bcffab3111d0c509d51",
}


def build(root, target, version=__version__, channel_url=None, source_url=None,
          trusted_hosts=(), github=None, gitee=None, with_local_extensions=False, cnb=None):
    root, target = Path(root).resolve(), Path(target).resolve()
    version = _version(version)
    if os.name != "nt":
        raise OSError("Build the Windows bootstrap on Windows.")
    if target.suffix.lower() != ".exe" or target == (root / APP):
        raise ValueError("Write a standalone .exe outside the build tree's desktop entry point.")
    channel_config = publisher_channels(channel_url, github=github, gitee=gitee, cnb=cnb, trusted_hosts=trusted_hosts)
    channel_url = channel_config["url"] if channel_config else None
    if source_url:
        source_url = _web_url(source_url)
    static = {name for name in public.STATIC_RUNTIME if not name.startswith(("bin/fsr/", "bin/dlss/"))}
    inputs = {n: public.checked_path(root, n) for n in REQUIRED | public.UI_FILES}
    inputs.update(public.work_input_files(root))
    inputs.update(public.lan_files(root))
    slim = bool(cnb and not with_local_extensions and len(channel_config["channels"]) == 1)
    if not slim:
        inputs.update(public.preview_files(root))
        inputs.update(public.story_files(root))
    for name, digest in public.ART.items():
        if public.file_hash(inputs[name]) != digest:
            raise ValueError("Unexpected application artwork: " + name)
    if _native_version(inputs[APP]) != version_key(version)[:3]:
        raise ValueError("Rebuild the desktop host for v" + version + " first.")
    public.verify_backend(inputs["desktop/backend.exe"])
    public.verify_desktop_icon(inputs[APP], inputs["ui/assets/launcher.ico"])
    from tools import protect_interface
    fingerprint = hashlib.sha256(protect_interface.source_archive(root)).hexdigest()
    protect_interface.verify_host(inputs[APP].read_bytes(), fingerprint)
    for name in protect_interface.MEMBERS:
        del inputs[name]
    inputs["ui/club-interface.id"] = fingerprint.encode("ascii")
    if slim:
        # The public bootstrap only needs metadata and defaults. Never install or run the legacy player here.
        relative = ("runtime/Larp/controls.default.ini", "runtime/Larp/mods/ghst-trainer.example.ini",
                    *("runtime/Larp/licenses/ViceTrack/" + n for n in
                      ("CREDITS.md", "LICENSE", "FONT-LICENSE.txt", "ViceTrack-zh-CN.patch")))
        runtime = {name: public.checked_path(root, name) for name in relative}
        manifest = public.checked_path(root, "runtime/Larp/manifest.json").read_bytes()
        records = json.loads(manifest)["files"]
        for name, path in runtime.items():
            item = records[name[len("runtime/Larp/"):]]
            if path.stat().st_size != item["bytes"] or public.file_hash(path) != item["sha256"]:
                raise ValueError("Runtime default mismatch: " + name)
    else:
        runtime, manifest = public.selected_runtime(root / "runtime/Larp", static_files=static)
        vice = VICETRACK["bundled"]
        if public.file_hash(runtime[vice]) != VICETRACK["sha256"]:
            raise ValueError("The bundled ViceTrack DLL differs from the Club build.")
    if with_local_extensions:
        inputs.update(runtime)
    else:
        from launcher.runtime import FPS_BUILD, FPS_PLAYER
        if not slim:
            player = public.checked_path(root, FPS_PLAYER)
            if player.stat().st_size != FPS_BUILD["bytes"] or public.file_hash(player) != FPS_BUILD["sha256"]:
                raise ValueError("Unexpected LARP performance build")
            inputs[FPS_PLAYER] = player
            inputs[vice] = runtime[vice]
        inputs["runtime/Larp/controls.default.ini"] = runtime["runtime/Larp/controls.default.ini"]
        inputs["runtime/Larp/mods/ghst-trainer.example.ini"] = runtime["runtime/Larp/mods/ghst-trainer.example.ini"]
        inputs["component-defaults.json"] = public.checked_path(root, "launcher/component-defaults.json")
        if cnb:
            from launcher.component_sources import CATALOG_NAME, signed_catalog
            catalog = public.checked_path(root, "launcher/" + CATALOG_NAME)
            signed_catalog(json.loads(catalog.read_bytes()))
            inputs[CATALOG_NAME] = catalog
        for name in ("CREDITS.md", "LICENSE", "FONT-LICENSE.txt", "ViceTrack-zh-CN.patch"):
            inputs["licenses/ViceTrack/" + name] = runtime["runtime/Larp/licenses/ViceTrack/" + name]
    inputs["runtime/Larp/manifest.json"] = manifest
    inputs.update({"licenses/" + n: public.checked_path(root, "licenses/" + n) for n in public.NOTICES})
    for name, expected in json.loads(inputs["licenses/terms.json"].read_bytes())["files"].items():
        if name not in public.NOTICES or public.file_hash(inputs["licenses/" + name]) != expected:
            raise ValueError("Supplier terms changed: " + name)

    # The full GPL source remains published alongside the binary as a separate, optional download.
    source = public.checked_path(root, public.SOURCE_ZIP if with_local_extensions else public.FPS_SOURCE_ZIP)
    public.public_sources(source, fps=not with_local_extensions)
    source_relative = "sources/GTA6Club-v" + version + "-source.zip"
    if not source_url and (cnb or github or gitee):
        site = "cnb" if cnb else ("github" if github else "gitee")
        base = release_base(site, *(cnb or github or gitee).split("/"))
        source_url = f"{base}/download/v{version}/{Path(source_relative).name}"
    if not source_url and channel_url:
        parsed = urlsplit(channel_url)
        if not (parsed.hostname == "api.github.com" or
                parsed.hostname == "gitee.com" and parsed.path.startswith("/api/")):
            source_url = urljoin(channel_url, "v" + quote(version) + "/" + source_relative)
    source_info = {"filename": Path(source_relative).name, "relativePath": source_relative,
                   "sha256": public.file_hash(source), "size": source.stat().st_size, "url": source_url}
    inputs["licenses/source-access.json"] = _json(source_info)
    index = inputs["licenses/INDEX.txt"].read_text(encoding="utf-8")
    original = "sources/LARP-GHST-source.zip 包含对应的完整组件源码"
    if original not in index:
        raise ValueError("Update the source notice for the single-file release layout.")
    index = index.replace(original, f"在发布 GTA 6 Club v{version}.exe 的同一位置另行提供 " + source_relative + "。其中包含对应的完整组件源码")
    if not with_local_extensions:
        start = index.index("成就目录、菜单与通知的中文改动见")
        end = index.index("\n", start)
        index = index[:start] + "中文构建的补丁、署名和字体许可位于本目录的 ViceTrack 文件夹。" + index[end:]
        index = index.replace("见 runtime/Larp/licenses。", "见本目录与相应作者的发行包。")
        index += "\n可选的 Worldsmith 修改器由 worldsmithh 及项目贡献者制作，美术为 Cavs。署名与许可见 Worldsmith 目录。\n"
        for name in ("NOTICE.md", "LICENSE"):
            inputs["licenses/Worldsmith/" + name] = public.checked_path(root, "runtime/Extensions/worldsmith/" + name)
    inputs["licenses/INDEX.txt"] = index.encode("utf-8")
    from launcher.component_sources import EXTENSION_INDEX, extension_records
    index_path = public.checked_path(root, "launcher/" + EXTENSION_INDEX)
    extension_records(json.loads(index_path.read_bytes()))
    inputs[EXTENSION_INDEX] = index_path
    for name, expected in EXTENSION_NOTICES.items():
        path = public.checked_path(root, name)
        if public.file_hash(path) != expected:
            raise ValueError("Extension notice changed: " + name)
        inputs[name] = path
    from launcher import lan
    lan_source, lan_digest = lan.SOURCE
    if public.file_hash(public.checked_path(root, "runtime/VI-MP/source.zip")) != lan_digest:
        raise ValueError("VI:MP 中文适配版源码未通过校验。")
    if cnb:
        lan_source = release_base("cnb", *cnb.split("/")) + "/download/components/" + lan_source
    credits = (
            "\nGHST 载具与武器预览图由 ghstace 发布。\n"
            "Mandy Love 由 Cosatal 发布，服装数据贡献者包括 KLVS and Z-ROX。GPL-3.0 许可与源码见 runtime/Extensions/mandy-love/source.zip。\n"
            "Florinida FR 由 ItsMK1 和贡献者制作，LTL-GZS 发布简体中文版，Club 调整了默认热键。"
            "GPL-3.0 许可、署名与源码见 runtime/Extensions/florinida/source.zip。\n"
            "VISE 由 letilav0 及贡献者制作，使用 MIT 许可。Leonida Patrol 由 Zockernext 及贡献者制作，代码采用 GPL-3.0。"
            "警员语音使用 RyanSpeech，采用 CC BY-NC-SA 4.0。署名、汉化源码和菜单补丁见 runtime/Extensions/vise/source.zip。\n"
            f"\n联机组件\nVI:MP v{lan.VERSION} 简体中文版，采用 GPL-3.0 许可，组件源码见 {lan_source}\n"
            "iroh 1.2.0 由 n0 及贡献者开发，采用 MIT 许可。\n"
            "\n按需安装的扩展\n"
            "ViceNet 中文适配版，原作者 trevaun23，项目 https://github.com/trevaun23/ViceNET\n"
            "Worldsmith 由 worldsmithh 制作，美术为 Cavs。使用 GPL-3.0-or-later 许可。\n"
            "项目源码 https://git.gtahub.st/WorldSmith/WorldSmithTrainerVI\n"
            "XeSS-CUDA 源自 sdli1995/dlssg_for_sm86，其许可和第三方声明随组件下载。\n"
            "网易云电台由 VideoStarVox 发布，使用 MIT 许可。项目源码 https://github.com/VideoStarVox/gtavi-netease-radio\n"
            "FishSub 字幕工具由 yiiyaahaa 发布，工具与识别引擎的许可见发行包内 LICENSE。字幕资源按需下载。项目源码 https://github.com/yiiyaahaa/fishsub\n"
            "DLSS5 Swapper 简体中文版由 CBEdwin 发布，项目 https://github.com/CBEdwin/DLSS5-Swapper-zh-CN\n"
            "Leonida Undead 由 ssyst3mfr 发布，项目 https://github.com/ssyst3mfr/leonida-undead\n"
            "网易云电台 Club 适配版支持动态菜单键。Menyoo DX12 单机修改器由 joeplenty 提供。\n"
        )
    if slim:
        from launcher.optional_assets import SOURCES
        download = release_base("cnb", *cnb.split("/")) + "/download/components/"
        for relative, attachment in SOURCES.items():
            credits = credits.replace(relative, download + attachment)
    credits += "\nGTA 6 Club · 迟迟 · GPL-3.0-only\nhttps://github.com/dh666i/gta6club\n"
    inputs["licenses/INDEX.txt"] += credits.encode("utf-8") + public.checked_path(root, "LICENSE").read_bytes()
    inputs["licenses/INDEX.txt"] += b"\niroh\n" + public.checked_path(root, "vendor/iroh/LICENSE-MIT").read_bytes()
    body = "GTA 6 Club v" + version + "\n\n"
    body += "LARP 和 GHST 修改版的完整对应源码、着色器、构建脚本和锁定依赖作为单独的 ZIP 提供，可离线重建。\n"
    body += "在取得本程序的发布页同时取得 " + source_info["filename"] + "。离线分发上述修改版组件时，应同时提供其对应源码。\n"
    body += "与启动文件的相对位置：" + source_relative + "\nSHA-256：" + source_info["sha256"] + "\n"
    body += "VI:MP 中文适配版源码、许可和构建说明\n" + lan_source + "\nSHA-256 " + lan_digest + "\n"
    if source_url:
        body += "对应源码下载：" + source_url + "\n"
    inputs["licenses/SOURCE-ACCESS.txt"] = body.encode("utf-8-sig")
    if channel_config:
        inputs["release-channel.json"] = _json(channel_config)
    with tempfile.TemporaryDirectory(prefix="gta6club-standalone-build-") as work:
        stage = Path(work)
        payload = stage / "app.zip"
        write_payload(payload, version, inputs)
        stub = compile_entry(root, stage, version, public.file_hash(payload))
        public.verify_desktop_icon(stub, inputs["ui/assets/launcher.ico"])
        _source_sidecar(source, target.parent / source_relative)
        join_entry(stub, payload, target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--channel-url", action="append", help="Publisher HTTPS feed; repeat for mirrors")
    parser.add_argument("--github", metavar="OWNER/REPO", help="Publisher's GitHub release repository")
    parser.add_argument("--gitee", metavar="OWNER/REPO", help="Publisher's Gitee release repository")
    parser.add_argument("--cnb", metavar="OWNER/REPO", help="Preferred public CNB release and component repository")
    parser.add_argument("--source-url", help="Optional explicit publisher URL for this exact source archive")
    parser.add_argument("--allowed-host", action="append", default=[], help="Publisher-approved release asset host")
    parser.add_argument("--with-local-extensions", action="store_true", help="Also embed the legacy LARP engine for local use")
    args = parser.parse_args()
    target = args.output or ROOT / "releases" / ("v" + __version__) / f"GTA 6 Club v{__version__}.exe"
    result = build(ROOT, target, channel_url=args.channel_url, source_url=args.source_url,
                   trusted_hosts=args.allowed_host, github=args.github, gitee=args.gitee, cnb=args.cnb,
                   with_local_extensions=args.with_local_extensions)
    size = result.stat().st_size
    print(f"{result} ({size:,} bytes, {size/1048576:.2f} MiB)")
    print("SHA-256:", public.file_hash(result))


if __name__ == "__main__":
    main()

