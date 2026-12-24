"""Discover nearby rooms and connect to an explicitly invited VI:MP endpoint."""
import ctypes
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import os
import secrets
import select
import socket
import struct
import time


PORT = 7788
PROTOCOL = 2
_LAN = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")))


def interfaces():
    """Windows IP Helper supplies interface masks and the preferred route without sending traffic."""
    if os.name != "nt":
        return []
    helper = ctypes.WinDLL("iphlpapi")
    size = ctypes.c_uint32()
    if helper.GetIpAddrTable(None, ctypes.byref(size), False) != 122:
        return []
    table = ctypes.create_string_buffer(size.value)
    if helper.GetIpAddrTable(table, ctypes.byref(size), False):
        return []
    preferred = ctypes.c_uint32()
    helper.GetBestInterface(struct.unpack("=I", socket.inet_aton("192.0.2.1"))[0], ctypes.byref(preferred))
    entries = []
    count, = struct.unpack_from("<I", table)
    for index in range(count):
        # MIB_IPADDRROW: address, interface index, mask, broadcast, reassembly, unused, type flags.
        address, nic, mask, _, _, _, flags = struct.unpack_from("<4sI4sIIHH", table, 4 + 24 * index)
        ip = IPv4Address(address)
        if flags & (0x08 | 0x40) or not any(ip in network for network in _LAN):
            continue
        interface = IPv4Interface(f"{ip}/{IPv4Address(mask)}")
        entries.append(((nic != preferred.value, ip.is_link_local, nic), interface))
    return list(dict.fromkeys(item for _, item in sorted(entries)))


def endpoint(value, adapters):
    if not isinstance(value, str):
        raise ValueError("请输入房主发来的局域网地址。")
    host, colon, raw_port = value.strip().partition(":")
    try:
        ip = IPv4Address(host)
        port = int(raw_port) if colon and raw_port.isascii() and raw_port.isdecimal() else (0 if colon else PORT)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError("房间地址格式有误，例如 192.168.1.20 或 192.168.1.20:7788。") from None
    if ip != IPv4Address("127.0.0.1") and not any(
        ip in a.network and (a.network.prefixlen >= 31 or ip not in (a.network.network_address, a.network.broadcast_address))
        for a in adapters
    ):
        raise ValueError("这个地址不在本机的局域网内。请连接房主所在的 Wi-Fi 或有线网络。")
    return str(ip), port


def parse_reply(data, nonce, peer):
    if len(data) < 17 or data[:3] != b"VM\x0d":
        return None
    echo, version, length = struct.unpack_from("<QHB", data, 3)
    pos = 14 + length
    if echo != nonce or version != PROTOCOL or length > 32 or len(data) < pos + 3:
        return None
    players, capacity, spawn = data[pos:pos + 3]
    tail = pos + 3 + (16 if spawn else 0)
    if spawn > 1 or not capacity or players > capacity or len(data) < tail:
        return None
    try:
        name = data[14:pos].decode("utf-8")
    except UnicodeError:
        return None
    name = "".join(c for c in name if c.isprintable()).strip() or "局域网房间"
    return {"name": name, "players": players, "capacity": capacity, "locked": data[tail:tail + 1] not in (b"", b"\0"),
            "address": f"{peer[0]}:{peer[1]}"}


def discover(adapters, target=None, timeout=0.85):
    """One broadcast per interface with one retry. Only accept replies to this query on that subnet."""
    if target and target[0] == "127.0.0.1":
        adapters = [IPv4Interface("127.0.0.1/8")]
    nonce = secrets.randbits(64)
    request = b"VM\x06" + struct.pack("<Q", nonce)
    sockets, rooms = {}, {}
    try:
        for adapter in adapters:
            if target and IPv4Address(target[0]) not in adapter.network:
                continue
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.bind((str(adapter.ip), 0))
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.setblocking(False)
                dest = target or (str(adapter.network.broadcast_address), PORT)
                sock.sendto(request, dest)
            except OSError:
                sock.close()
                continue
            sockets[sock] = (adapter, dest)
        if not sockets:
            raise ValueError("没有可搜索的局域网连接。请连接 Wi-Fi 或插入网线，再点刷新。")
        for attempt in range(2):
            deadline = time.monotonic() + timeout / 2
            while sockets and time.monotonic() < deadline:
                ready, _, _ = select.select(list(sockets), [], [], max(0, deadline - time.monotonic()))
                for sock in ready:
                    try:
                        data, peer = sock.recvfrom(512)
                    except (BlockingIOError, ConnectionResetError):
                        continue
                    except OSError:
                        sock.close()
                        del sockets[sock]
                        continue
                    adapter, dest = sockets[sock]
                    if peer[1] != dest[1] or (target and peer != target) or IPv4Address(peer[0]) not in adapter.network:
                        continue
                    room = parse_reply(data, nonce, peer)
                    if room:
                        rooms[peer] = room
                        if target or len(rooms) >= 64:
                            return list(rooms.values())
            if attempt == 0:
                for sock, (_, dest) in sockets.items():
                    try:
                        sock.sendto(request, dest)
                    except OSError:
                        pass
        return sorted(rooms.values(), key=lambda room: (room["name"], room["address"]))
    finally:
        for sock in sockets:
            sock.close()


def display_address(peer):
    host, port = peer
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def public_endpoint(value):
    """Public direct connections use the fixed VI:MP port only."""
    if not isinstance(value, str):
        raise ValueError("请输入房主发来的邀请。")
    value = value.strip()
    host, sep, port = value.partition(":")
    try:
        ip = IPv4Address(host)
        if not ip.is_global or ip.is_multicast or ip.is_reserved or (sep and port != str(PORT)):
            raise ValueError
    except ValueError:
        raise ValueError("邀请无效，请让房主重新复制。") from None
    return str(ip), PORT


def query_peer(peer, timeout, local=None):
    nonce = secrets.randbits(64)
    request = b"VM\x06" + struct.pack("<Q", nonce)
    with socket.socket(socket.AF_INET6 if ":" in peer[0] else socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            if local:
                sock.bind((local, 0))
            sock.connect(peer)
            for _ in range(2):
                sock.settimeout(timeout / 2)
                sock.send(request)
                try:
                    room = parse_reply(sock.recv(512), nonce, peer)
                except socket.timeout:
                    continue
                if room:
                    room["address"] = display_address(peer)
                    return room
        except OSError:
            pass
    return None


def direct_room(value, timeout=3):
    room = query_peer(public_endpoint(value), timeout)
    if room:
        return room
    raise ValueError("房间没有回应，请让朋友重新开房并复制邀请。")


def lookup(value, adapters=None, timeout=1.2):
    adapters = interfaces() if adapters is None else adapters
    rooms = discover(adapters, endpoint(value, adapters), timeout)
    if not rooms:
        raise ValueError("房间没有回应。请确认房主仍开着房间，两台电脑连在同一网络，并允许房主的联机组件通过专用网络防火墙。")
    return rooms[0]
