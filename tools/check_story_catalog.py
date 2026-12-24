"""Prepare or check a local, signed story catalog. No network access."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from launcher import component_store as store, story_packs as stories
from launcher.paths import atomic_bytes


def validate_files(folder, signed):
    body = stories.verify(signed)
    rows = body["packs"]
    if len({r["asset"].casefold() for r in rows.values()}) != len(rows):
        raise ValueError("每个组件应有独立的文件名。")
    for key, row in rows.items():
        if not row.get("hold"):
            stories.resolve({key}, rows)
        files = stories.read_files(store.safe_location(folder / row["asset"]), row)
        if key == "vice-jobs" and ("jobs/scripts/vicejobs/main.lua" not in files
                                 or "jobs/scripts/vicejobs/lang_zh-CN.txt" not in files):
            raise ValueError("多职业包缺少主脚本或中文资源。")
        if any(n.lower().endswith((".cmd", ".ps1", ".bat")) for n in files):
            raise ValueError("玩法包不接受安装器脚本。")
    return body


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--document", type=Path, help="Reviewed unsigned schema 1 manifest")
    cli.add_argument("--key", type=Path, help="Local publisher signing key")
    args = cli.parse_args()
    path = args.directory / stories.INDEX
    if args.document:
        from tools.make_content import sign
        from nacl.signing import SigningKey
        if not args.key:
            cli.error("签名需要提供本机密钥路径。")
        envelope = sign(json.loads(args.document.read_bytes()), SigningKey(args.key.read_bytes()))
        body = validate_files(args.directory, envelope)
        if path.exists():
            old = stories.verify(json.loads(path.read_bytes()))
            if old["sequence"] >= body["sequence"]:
                cli.error("玩法清单序号必须递增。")
            for ident, row in body["packs"].items():
                previous = old["packs"][ident]
                if (row["sha256"] != previous["sha256"] and
                        (row["asset"] == previous["asset"] or row["version"] == previous["version"])):
                    cli.error("改动资源时需要同时更新文件名和版本号。")
        atomic_bytes(path, store.canonical(envelope))
    else:
        body = validate_files(args.directory, json.loads(path.read_bytes()))
    print("OK", body["sequence"], len(body["packs"]))


if __name__ == "__main__":
    main()
