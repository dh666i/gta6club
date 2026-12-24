"""Add an independently versioned package to a signed Club component catalog (local output only)."""
import argparse
import base64
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nacl.signing import SigningKey
from launcher import component_sources as sources, component_store as store
from launcher.paths import atomic_bytes


def add(output, keyfile, ident, version, package, channel, revision, mirrors=None, *, summary=None, hold=None, conflicts=None, requires=None):
    if ident not in store.NAMES:
        raise ValueError("请选择可独立更新的组件。")
    extension_index = output.name == sources.EXTENSION_INDEX
    if (extension_index and ident not in sources.MIRRORED_EXTENSIONS
            or not extension_index and (ident == "xess-cuda" or mirrors is not None)):
        raise ValueError("请选择与组件匹配的签名目录。独立扩展目录名为 " + sources.EXTENSION_INDEX)
    verify = sources.extension_records if extension_index else sources.signed_catalog
    key = SigningKey(keyfile.read_bytes())
    if key.verify_key.encode().hex() != sources.PUBLIC_KEY:
        raise ValueError("签名密钥与启动器公钥不匹配。")
    previous = json.loads(output.read_bytes()) if output.exists() else None
    if previous:
        verify(previous)
    original = previous["signed"]["components"] if previous else []
    rows = [r for r in original if r["id"] in store.NAMES]
    item = dict(id=ident, version=version, channel=channel, revision=revision, asset=package.name,
                size=package.stat().st_size, sha256=store.hash_file(package))
    for field,value in (("summary",summary),("hold",hold),("conflicts",conflicts),("requires",requires)):
        if value is not None:
            item[field]=value
    for row in rows:
        if (row["id"], row["version"], row["channel"], row.get("revision", 0)) == (ident, version, channel, revision):
            if any(row.get(k)!=v for k,v in item.items() if k not in ("summary","hold","conflicts","requires")):
                raise ValueError("同一组件版本和修订号已有其他内容，请使用新的修订号。")
            if row == item and len(rows) == len(original) and (mirrors is None or mirrors == previous["signed"].get("mirrors", [])):
                return
            row.update(item)
            break
    else:
        rows.append(item)
    body = dict(previous["signed"] if previous else {}, schema=1, components=rows)
    if mirrors is not None:
        body["mirrors"] = mirrors
    signed = dict(signed=body, signature=base64.b64encode(key.sign(store.canonical(body)).signature).decode("ascii"))
    verify(signed)
    atomic_bytes(output, store.canonical(signed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id", choices=sorted(store.NAMES))
    parser.add_argument("version")
    parser.add_argument("package", type=Path)
    parser.add_argument("--channel", choices=["official", "enhanced"], default="enhanced")
    parser.add_argument("--revision", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--key", type=Path, default=Path.home()/".gta6club-publisher/components-ed25519.key")
    parser.add_argument("--mirror", action="append", help="HTTPS asset directory on an additional publisher CDN")
    parser.add_argument("--summary", help="Short player-visible change note")
    parser.add_argument("--hold", help="Suspend this version, empty string to lift")
    parser.add_argument("--conflicts", nargs="*", choices=sorted(store.NAMES))
    parser.add_argument("--requires", nargs="*", choices=sorted(store.NAMES))
    args = parser.parse_args()
    add(args.output, args.key, args.id, args.version, args.package, args.channel, args.revision, args.mirror, summary=args.summary, hold=args.hold, conflicts=args.conflicts, requires=args.requires)
    print(args.output)

