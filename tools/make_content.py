"""Make and verify a local signed data-only Club content attachment."""
from pathlib import Path
import sys,argparse,base64,json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from nacl.signing import SigningKey
from launcher.delivery import RULES, verified, canonical
from launcher.paths import atomic_bytes

def sign(data,key):
    return dict(signed=data,signature=base64.b64encode(key.sign(canonical(data)).signature).decode())

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("document",type=Path)
    cli.add_argument("--key",type=Path,required=True)
    cli.add_argument("--output",type=Path,default=Path(RULES))
    a=cli.parse_args()
    envelope=sign(json.loads(a.document.read_bytes()),SigningKey(a.key.read_bytes()))
    checked=verified(envelope)
    if a.output.exists() and verified(json.loads(a.output.read_bytes()))["revision"]>=checked["revision"]:
        cli.error("内容版本需要递增。")
    atomic_bytes(a.output,canonical(envelope))
    print(a.output,checked["revision"])

