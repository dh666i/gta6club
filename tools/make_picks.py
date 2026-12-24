"""Build a local, signed CNB collection from the starter plans or exported .club files."""
import argparse
import base64
from pathlib import Path
import sys

from nacl.signing import SigningKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from launcher import component_sources, play_plans
from launcher.component_store import canonical
from launcher.paths import atomic_bytes


def build(output, keyfile, files):
    rows = [play_plans.read_plan(path) for path in files] if files else play_plans.DEFAULTS
    body = {"format": play_plans.PICKS_FORMAT, "plans": rows}
    key = SigningKey(keyfile.read_bytes())
    if key.verify_key.encode().hex() != component_sources.PUBLIC_KEY:
        raise ValueError("精选签名密钥与启动器公钥不匹配。")
    signature = key.sign(canonical(body)).signature
    envelope = dict(signed=body, signature=base64.b64encode(signature).decode("ascii"))
    play_plans.verified_picks(envelope)
    data = canonical(envelope)
    if len(data) > play_plans.PICKS_LIMIT:
        raise ValueError("精选清单超过 512 KB，请减少方案数量。")
    atomic_bytes(output, data)
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "releases/cnb/components" / play_plans.INDEX)
    parser.add_argument("--key", type=Path, default=Path.home() / ".gta6club-publisher/components-ed25519.key")
    args = parser.parse_args()
    try:
        print(build(args.output, args.key, args.files), "plans", args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
