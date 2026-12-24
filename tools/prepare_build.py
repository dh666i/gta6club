"""Restore pinned, public Windows build dependencies without running any installer."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
HOSTS = {"api.nuget.org", "nuget.azure.cn", "globalcdn.nuget.org", "github.com", "api.github.com",
         "release-assets.githubusercontent.com", "files.pythonhosted.org"}


def checked_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in HOSTS:
        raise ValueError("Unexpected build dependency host")
    return url


class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, checked_url(newurl))


def inside(base, name):
    parts = PurePosixPath(name).parts
    if (not parts or "/".join(parts) != name or name.startswith("/") or
            ".." in parts or ":" in name or "\\" in name):
        raise ValueError("Invalid build asset path")
    path = base.joinpath(*parts)
    path.resolve().relative_to(base.resolve())
    return path


def matches(path, record):
    if not path.is_file() or path.stat().st_size != record["size"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest() == record["sha256"]


def write_stream(stream, dest, spec):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        candidate = Path(tmp) / "download"
        remaining = spec["size"]
        with candidate.open("wb") as output:
            while remaining:
                chunk = stream.read(min(1 << 20, remaining))
                if not chunk:
                    break
                output.write(chunk)
                remaining -= len(chunk)
            if remaining or stream.read(1):
                raise ValueError("Unexpected length for " + dest.name)
        if not matches(candidate, spec):
            raise ValueError("SHA-256 mismatch for " + dest.name)
        os.replace(candidate, dest)


def fetch(cache, name, spec, offline):
    path = inside(cache, name)
    if matches(path, spec):
        return path
    if offline:
        raise FileNotFoundError("Missing or damaged local dependency: " + name)
    print("Downloading", name, flush=True)
    urls = [checked_url(spec["url"])] + [checked_url(u) for u in spec.get("mirrors", [])]
    for attempt in range(3):
        url = urls[attempt % len(urls)]
        request = Request(url, headers={"User-Agent": "GTA6Club-source-build",
                                        "Accept": "application/octet-stream"})
        try:
            with build_opener(Redirect()).open(request, timeout=30) as response:
                write_stream(response, path, spec)
            return path
        except (OSError, ValueError) as exc:
            if attempt == 2:
                raise OSError(f"Could not fetch {name}. Place the verified file in {cache} and retry.") from exc
            print("Retrying", name, flush=True)
            time.sleep(2 ** attempt)


def prepare(cache, offline=False, assets=None):
    if assets is None:
        assets = json.loads((ROOT / "build-assets.json").read_bytes())
    count = 0
    for name, spec in assets.items():
        missing = []
        for rel, row in spec["files"].items():
            dest = inside(ROOT, rel)
            if not matches(dest, row):
                if dest.exists():
                    raise ValueError(f"{rel} differs from the pinned version. Move it aside before restoring.")
                missing.append((dest, row))
            count += 1
        if not missing:
            continue
        package = fetch(cache, name, spec, offline)
        for dest, row in missing:
            if row["member"] is None:
                with package.open("rb") as stream:
                    write_stream(stream, dest, row)
            else:
                with ZipFile(package) as z, z.open(row["member"]) as stream:
                    write_stream(stream, dest, row)
    print("Verified", count, "build and test inputs.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache", type=Path, default=ROOT / ".cache/club")
    cli.add_argument("--offline", action="store_true")
    args = cli.parse_args()
    prepare(args.cache.resolve(), args.offline)
