"""HTTPS routes for the same pinned, signed NVIDIA release binaries."""
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


ARCHIVE_URL = "https://github.com/NVIDIA-RTX/Streamline/releases/download/v2.14.16/streamline-sdk-v2.14.16.zip"
ARCHIVE_SIZE = 276016170
ARCHIVE_SHA256 = "32041e51db0cab709a271b72a352281b690c2abbd669a827809401a5dd23956b"
TIMEOUT = 9
CHINA_URL = "https://developer.nvidia.cn/downloads/assets/gameworks/downloads/secure/dlss/ue-dlss-5.5/8.9.0/2026.10.16_ue5.5_dlss4.5plugin_v8.9.0.zip"
CHINA_SIZE = 949889848
# NVIDIA's Unreal release contains seven of the same signed x64 binaries as the Streamline SDK.
CHINA_RANGES = {
    "nvngx_dlss.dll": (43028665, 31123363), "nvngx_dlssg.dll": (617250267, 3740014),
    "sl.common.dll": (620990373, 390611), "sl.dlss_g.dll": (621555830, 291415),
    "sl.interposer.dll": (621847341, 284521), "sl.pcl.dll": (622131951, 167273),
    "sl.reflex.dll": (622299316, 180986),
}


def _open_url(url, start=None, end=None, hosts=None):
    headers = {"User-Agent": "GTA6Club-Graphics", "Accept-Encoding": "identity"}
    if start is not None:
        headers["Range"] = f"bytes={start}-{end}"
    stream = urlopen(Request(url, headers=headers), timeout=TIMEOUT)
    final = urlsplit(stream.geturl())
    if final.scheme != "https" or (hosts and final.hostname not in hosts):
        stream.close()
        raise ValueError("下载线路重定向到了不同的来源。")
    return stream


def mirror(start=None, end=None):
    return _open_url("https://gh-proxy.com/" + ARCHIVE_URL, start, end, {"gh-proxy.com"})


def alternate_mirror(start=None, end=None):
    return _open_url("https://ghproxy.net/" + ARCHIVE_URL, start, end, {"ghproxy.net"})


def china(start, end):
    return _open_url(CHINA_URL, start, end, {"developer.nvidia.cn", "developer.download.nvidia.cn"})


def publisher(start=None, end=None):
    return _open_url(ARCHIVE_URL, start, end)
