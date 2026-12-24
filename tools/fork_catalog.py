"""Check bundled catalogs or sign a verified copy for a new fork."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nacl.signing import SigningKey
from launcher import component_sources as sources, play_plans, story_packs
from launcher.component_store import canonical
from launcher.paths import atomic_bytes
from tools.make_content import sign

CHECK = {
    sources.CNB_CATALOG: sources.signed_catalog,
    sources.EXTENSION_INDEX: sources.extension_records,
    story_packs.INDEX: story_packs.verify,
    play_plans.INDEX: play_plans.verified_picks,
}
BUNDLED = {sources.CNB_CATALOG: "components.json", sources.EXTENSION_INDEX: sources.EXTENSION_INDEX}


def check_catalog():
    catalogs = {}
    for name, verifier in CHECK.items():
        document = json.loads((ROOT / "catalog" / name).read_bytes())
        verifier(document)
        if name in BUNDLED:
            bundled = json.loads((ROOT / "launcher" / BUNDLED[name]).read_bytes())
            if document != bundled:
                raise ValueError(f"Sync catalog/{name} with launcher/{BUNDLED[name]} first.")
        catalogs[name] = document
    return catalogs


def fork(keyfile):
    documents = check_catalog()
    keyfile = keyfile.expanduser().resolve()
    if ROOT == keyfile or ROOT in keyfile.parents:
        raise ValueError("Select a private location outside the checkout.")
    if not keyfile.exists():
        keyfile.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(keyfile, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(bytes(SigningKey.generate()))
    key = SigningKey(keyfile.read_bytes())
    public = key.verify_key.encode().hex()
    if public == sources.PUBLIC_KEY:
        raise ValueError("Already using this key.")
    module = ROOT / "launcher/component_sources.py"
    prior = ('PUBLIC_KEY = "' + sources.PUBLIC_KEY + '"').encode()
    contents = module.read_bytes()
    if contents.count(prior) != 1:
        raise ValueError("Unexpected public key declaration.")
    replacements = {module: contents.replace(prior, ('PUBLIC_KEY = "' + public + '"').encode())}
    for name, old in documents.items():
        row = sign(old["signed"], key)
        payload = canonical(row) + b"\n"
        replacements[ROOT / "catalog" / name] = payload
        if name in BUNDLED:
            replacements[ROOT / "launcher" / BUNDLED[name]] = payload
    originals = {path: path.read_bytes() for path in replacements}
    try:
        for path, data in replacements.items():
            atomic_bytes(path, data)
        # The validators bind the verification key at import. Check the result in a fresh interpreter.
        import subprocess
        subprocess.run([sys.executable, "-B", str(Path(__file__).resolve())], cwd=ROOT, check=True)
    except BaseException:
        for path, data in originals.items():
            atomic_bytes(path, data)
        raise
    print("Fork public key:", public)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--fork-key", type=Path,
                     help="Switch to this private key outside the repo. A missing key will be generated.")
    args = cli.parse_args()
    if args.fork_key:
        fork(args.fork_key)
    else:
        print("Verified", ", ".join(check_catalog()))
