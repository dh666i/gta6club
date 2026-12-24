"""Write release.json from the final single-file executable, ready for a local or public channel.

For identical manifests, supply multiple repositories from --cnb, --github and --gitee. The update
assets are resolved relative to the release.json on the responding platform.

Publish the versioned EXE and its GTA6Club.exe updater alias alongside release.json and the source ZIP. The EXE on the
user's computer can have any filename. Without a publisher or --url the adjacent release
files form a local channel for testing an unpublished build without a server.
"""

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import quote, urljoin

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from launcher.online_updates import FORMAT, PRODUCT, PLATFORM, ASSET_NAME, FEED_NAME, _hash, _origin, release_base, verify_release_file
from launcher.paths import atomic_bytes
from launcher.single_format import inspect_entry


def make_feed(entry, *, output=None, source=None, github=None, gitee=None, url=None,
              source_url=None, copy_local=False, cnb=None, previous=None):
    entry=Path(entry).resolve()
    if not entry.is_file():
        raise ValueError("找不到已生成的单文件启动器。")
    version="v"+inspect_entry(entry)["version"].lstrip("v")
    verify_release_file(entry,version)
    repo=cnb or github or gitee
    multiple=sum(bool(r) for r in (cnb,github,gitee)) > 1
    if (repo and url) or (multiple and source_url):
        raise ValueError("多平台清单使用同名附件。自定义地址请单独指定。")
    if any(r and not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*",r)
           for r in (cnb,github,gitee)):
        raise ValueError("仓库名称应为 owner/repo。")
    prefix=None
    if repo and not multiple and not cnb:
        site = "github" if github else "gitee"
        prefix=release_base(site, *repo.split("/")) + f"/download/{quote(version,safe='')}/"
        url=prefix+ASSET_NAME
    if url:_origin(url)
    output=Path(output).resolve() if output else entry.parent/FEED_NAME
    output.parent.mkdir(parents=True,exist_ok=True)
    if output==entry:raise ValueError("发布清单不能覆盖启动器。")
    source=Path(source).resolve() if source else None
    if source_url:
        _origin(source_url)
        if source is None:raise ValueError("--source-url 需要搭配已生成的 --source 文件。")
    if source and (not source.is_file() or source.suffix.lower()!=".zip" or source==output):
        raise ValueError("找不到对应的源代码 ZIP。")
    asset_name=ASSET_NAME if repo or url else entry.name
    asset={"url":url or asset_name,"sha256":_hash(entry),"size":entry.stat().st_size}
    manifest={"format":FORMAT,"product":PRODUCT,"platform":PLATFORM,"version":version,"asset":asset}
    if source:
        source_link=source_url or (urljoin(prefix or url,quote(source.name)) if url else source.name)
        manifest["source"]={"url":source_link,"size":source.stat().st_size,"sha256":_hash(source)}
    if previous:
        from launcher.delivery import delta
        patch=output.parent/"Club.delta"
        spec=delta(previous,entry,patch)
        if spec["size"] < asset["size"]:
            manifest["delta"]=spec
        else:
            patch.unlink()
    if copy_local:
        for path,name in [(entry, asset_name), (source,source.name if source else "")]:
            if path and (output.parent/name).resolve()!=path:
                shutil.copy2(path,output.parent/name)
    atomic_bytes(output,(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n").encode("utf-8"))
    return output,manifest


def main():
    ap=argparse.ArgumentParser(description="Generate the validated update manifest for a single-file release.")
    ap.add_argument("entry",type=Path,help="Complete, already packaged single-file EXE.")
    ap.add_argument("--github",metavar="OWNER/REPO",help="Combine with --gitee to generate one portable release.json.")
    ap.add_argument("--gitee",metavar="OWNER/REPO")
    ap.add_argument("--cnb",metavar="OWNER/REPO")
    ap.add_argument("--url",help="Complete HTTPS asset URL, as published.")
    ap.add_argument("--source",type=Path,help="Corresponding source ZIP.")
    ap.add_argument("--source-url",help="Optional explicit source ZIP URL.")
    ap.add_argument("--output",type=Path,help="Defaults to release.json beside the EXE.")
    ap.add_argument("--copy-local",action="store_true",help="Also copy release assets beside the manifest.")
    ap.add_argument("--previous",type=Path,help="Generate an optional verified incremental update from this EXE")
    opts=ap.parse_args()
    try:
        dest,m=make_feed(**vars(opts))
    except (OSError,ValueError) as exc:
        ap.error(str(exc))
    print(dest,m["version"],m["asset"]["sha256"])


if __name__=="__main__":
    main()

