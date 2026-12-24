"""Prepare the desktop host's encrypted, authenticated WebView scripts and styles."""
import base64
import hashlib
import hmac
import io
import os
from pathlib import Path
import re
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.make_distribution import UI_FILES, checked_path
from tools.make_single import _write_member

MEMBERS = sorted(n for n in UI_FILES if n.count("/") == 1 and n.endswith((".js", ".css")))


def source_archive(root):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        for name in MEMBERS:
            _write_member(archive, name[3:], checked_path(root, name).read_bytes())
    return buf.getvalue()


def verify_host(host, fingerprint):
    if not re.fullmatch("[0-9a-f]{64}", fingerprint) or ("Club.Interface." + fingerprint).encode() not in host:
        raise ValueError("Rebuild the desktop host with the current interface.")


def prepare(stage):
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.padding import PKCS7
    plain = source_archive(ROOT)
    name = "Club.Interface." + hashlib.sha256(plain).hexdigest()
    key, auth, iv = os.urandom(32), os.urandom(32), os.urandom(16)
    pad = PKCS7(128).padder()
    encrypt = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    body = iv + encrypt.update(pad.update(plain) + pad.finalize()) + encrypt.finalize()
    (stage / "interface.bin").write_bytes(body + hmac.digest(auth, body, "sha256"))
    public = base64.b64encode(key + auth).decode("ascii")
    (stage / "InterfaceKey.cs").write_text(
        'namespace GTA6Club { internal static class InterfaceKey {\n'
        f'    internal const string Name = "{name}";\n'
        f'    internal const string Keys = "{public}";\n'
        '} }\n', encoding="ascii")
    return name


if __name__ == "__main__":
    print(prepare(Path(sys.argv[1])))
