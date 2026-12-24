"""Find verified component release assets on this build's configured publisher sites."""
import hashlib
from http.client import HTTPException
import queue
import re
import threading
import time
from dataclasses import dataclass
from urllib.parse import quote

from . import __version__
from .online_updates import configured_channels, release_base


_ACCEPT = "application/octet-stream"
_PROBE_WAIT = 4
_CNB_GRACE = 1.25
_NETWORK_ERRORS = (HTTPException, OSError, ValueError)


@dataclass(frozen=True)
class ReleaseAsset:
    channel: object
    url: str
    size: int

    @property
    def provider(self):
        return self.channel.provider

    def open(self, offset=0):
        headers = {"Accept-Encoding": "identity"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        return self.channel.open(self.url, _ACCEPT, headers=headers, timeout=12)

    def download(self, target, progress=None, sha256=None):
        """Consume at most the length verified during the probe."""
        count = 0
        checksum = hashlib.sha256() if sha256 else None
        with self.open() as stream, target.open("wb") as out:
            while True:
                block = stream.read(min(1 << 20, self.size - count + 1))
                if not block:
                    break
                count += len(block)
                if count > self.size:
                    raise ValueError("组件下载内容超过发行大小。")
                out.write(block)
                if checksum:
                    checksum.update(block)
                if progress:
                    progress(count, self.size)
        if count != self.size or checksum and checksum.hexdigest() != sha256:
            raise ValueError("组件下载不完整或未通过校验。")


def _probe(channel, filename, expected_size, limit):
    host, (owner, repo) = channel.project
    if host == "cnb":
        from .component_sources import publisher_location
        url = publisher_location(channel, filename)
    else:
        url = f"{release_base(host, owner, repo)}/download/v{__version__}/{quote(filename, safe='')}"
    headers = {"Range": "bytes=0-3", "Accept-Encoding": "identity"}
    with channel.open(url, _ACCEPT, headers=headers, timeout=_PROBE_WAIT) as stream:
        if stream.status == 206:
            match = re.fullmatch(r"bytes 0-3/(\d+)", stream.headers.get("Content-Range", ""))
            size = int(match[1]) if match else 0
        elif stream.status == 200:
            size = int(stream.headers.get("Content-Length") or 0)
        else:
            return None
        if not 4 <= size <= limit or expected_size is not None and size != expected_size:
            return None
        prefix = stream.read(4)
        magic = b"PK\x03\x04" if filename.endswith(".zip") else b"MZ"
        if not prefix.startswith(magic):
            return None
    return ReleaseAsset(channel, url, size)


def retry_pinned(probe, paths, filename, **kwargs):
    """The caller stops iteration after a verified download, including on the first try."""
    from .online_updates import sole_cnb
    attempts = 3 if sole_cnb(paths.bundle) else 1
    for attempt in range(attempts):
        if attempt:
            time.sleep(0.4 * attempt)
        yield from probe(paths, filename, **kwargs)


def release_assets(paths, filename, *, size=None, limit=256 << 20, cnb_filename=None,
                   sites=("cnb", "gitee", "github")):
    """Prefer a responsive CNB mirror, then yield other sites in response order.

    Four bytes are sufficient to distinguish a binary from a sign-in/404 page.
    Callers still verify the pinned binary hash or every component inside an archive.
    """
    try:
        channels = {channel.project: channel for channel in configured_channels(paths.bundle)
                    if channel.project and channel.project[0] in sites}
    except (OSError, ValueError):
        return  # Author downloads remain usable if a publisher channel is unavailable.
    replies = queue.Queue()
    def check(channel):
        result = None
        try:
            name = cnb_filename if cnb_filename and channel.project[0] == "cnb" else filename
            result = _probe(channel, name, size, limit)
        except _NETWORK_ERRORS:
            pass
        finally:
            replies.put((channel.project[0], result))

    # A release link can redirect through two hosts. The socket timeout applies
    # to each hop; give a reachable CDN time to send its first bytes.
    started = time.monotonic()
    deadline = started + 2 * _PROBE_WAIT
    pending_cnb = any(site == "cnb" for site, _ in channels)
    waiting = []
    for channel in channels.values():
        threading.Thread(target=check, args=(channel,), name="Probe " + channel.provider, daemon=True).start()
    remaining = len(channels)
    while remaining:
        until = started + _CNB_GRACE if waiting else deadline
        try:
            site, result = replies.get(timeout=max(0, until - time.monotonic()))
        except queue.Empty:
            if not waiting:
                break
            pending_cnb = False
            yield from waiting
            waiting.clear()
            continue
        remaining -= 1
        if site == "cnb":
            pending_cnb = False
        if result:
            if pending_cnb:
                waiting.append(result)
            else:
                yield result
        if not pending_cnb and waiting:
            yield from waiting
            waiting.clear()
