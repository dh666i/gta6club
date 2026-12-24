"""VI:MP room transport. One ephemeral identity per room, always loopback on the game side."""
import asyncio
import base64
import hashlib
import hmac
import re
import secrets
import threading
import time

from . import lan_rooms

ALPN = b"gta6club/vimp/1"
PREFIX = "Club6-"
LOCAL = "127.0.0.1"
RELAY = re.compile(r"[a-z0-9-]{1,42}\.relay\.n0\.iroh\.link\.?")
FAILED = "暂时连不上好友房间，请检查网络或稍后重试。"
_LIMIT = 65507


def _relay(url):
    match = re.fullmatch(r"https://([^/:]+)/?", url or "")
    if not match or not RELAY.fullmatch(match[1]):
        raise ValueError(FAILED)
    return match[1]


def invitation(identity, relay, token):
    name = _relay(relay).split(".", 1)[0].encode("ascii")
    data = identity + token + name
    return PREFIX + base64.urlsafe_b64encode(data + hashlib.sha256(data).digest()[:4]).decode().rstrip("=")


def parse_invite(text):
    try:
        if not isinstance(text, str) or not re.fullmatch(r"Club6-[A-Za-z0-9_-]{71,126}", text):
            raise ValueError
        code = text[len(PREFIX):]
        raw = base64.b64decode(code + "=" * (-len(code) % 4), altchars=b"-_", validate=True)
        identity, token, region = raw[:32], raw[32:48], raw[48:-4].decode("ascii")
        relay = "https://" + region + ".relay.n0.iroh.link./"
        if invitation(identity, relay, token) != text:
            raise ValueError
        return identity, relay, token
    except (ValueError, UnicodeError):
        raise ValueError("邀请不完整，请让房主重新复制整条邀请。") from None


def _auth(token, client_id):
    return hmac.digest(token, ALPN + client_id, "sha256")


async def _write_control(conn, data):
    stream = await conn.open_uni()
    await stream.write_all(data)
    await stream.finish()


async def _read_control(conn):
    stream = await conn.accept_uni()
    return await stream.read_to_end(32)


class Frames:
    """Keep packet boundaries across QUIC datagram MTUs, including large snapshots."""
    def __init__(self):
        self.seq = 0
        self.partial = {}

    def send(self, conn, data):
        if not data or len(data) > _LIMIT:
            return
        size = min(1024, (conn.max_datagram_size() or 0) - 6)
        if size < 512:
            return
        seq = self.seq.to_bytes(4, "big")
        self.seq = (self.seq + 1) & 0xffffffff
        count = (len(data) + size - 1) // size
        for i in range(count):
            conn.send_datagram(seq + bytes((i, count)) + data[i * size:(i + 1) * size])

    def take(self, packet):
        if not 6 < len(packet) <= 1030:
            return
        seq, index, count = packet[:4], packet[4], packet[5]
        if not index < count <= 128:
            return
        if count == 1:
            return packet[6:]
        if seq not in self.partial:
            if len(self.partial) >= 16:
                self.partial.pop(next(iter(self.partial)))
            self.partial[seq] = (time.monotonic(), count, {})
        started, expected, pieces = self.partial[seq]
        if expected != count or time.monotonic() - started > 2:
            self.partial.pop(seq)
            return
        pieces[index] = packet[6:]
        if len(pieces) == count:
            self.partial.pop(seq)
            data = b"".join(pieces[k] for k in range(count))
            if len(data) <= _LIMIT:
                return data


from .activities import Lobby, TAG, LOCK

class GamePort(asyncio.DatagramProtocol):
    lobby=None
    def __init__(self, conn, host, coop=False):
        self.magic = b'LUND' if coop else b'VM'
        self.conn = conn
        self.frames = Frames()
        self.host = host
        self.peer = (LOCAL, 27420 if coop else lan_rooms.PORT) if host else None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if addr[0] != LOCAL or (self.host and addr != self.peer) or not data.startswith(self.magic):
            return
        if not self.host:
            self.peer = addr
        try:
            self.frames.send(self.conn, data)
        except Exception:
            pass  # Unreliable datagrams can be dropped on path changes.

    async def _signal(self):
        while True:
            if self.lobby:
                try:
                    self.conn.send_datagram(self.lobby.packet(id(self)))
                except Exception:
                    pass
            await asyncio.sleep(1)

    async def _keep_alive(self):
        # Loading a save can leave the game socket quiet for several minutes.
        while True:
            await asyncio.sleep(6)
            self.conn.send_datagram(b"ping")

    async def receive(self, keep_port=False):
        ping = asyncio.create_task(self._keep_alive())
        signal = asyncio.create_task(self._signal())
        try:
            while True:
                packet = await self.conn.read_datagram()
                if self.lobby and packet.startswith(TAG):
                    self.lobby.receive(id(self),packet)
                    continue
                payload = self.frames.take(packet)
                if payload and payload.startswith(self.magic) and self.peer:
                    self.transport.sendto(payload, self.peer)
        finally:
            ping.cancel()
            signal.cancel()
            if self.lobby:
                with LOCK:self.lobby.peers.pop(id(self),None)
            await asyncio.gather(ping, signal, return_exceptions=True)
            if not keep_port:
                self.transport.close()
            self.conn.close(0, b"finished")


class FriendLink:
    """Own a single host or guest endpoint until disband, disconnect or launcher exit."""
    def __init__(self, coop=False):
        self.coop=coop
        self.protocol=b"gta6club/undead/1" if coop else ALPN
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True, name="Club-Friends")
        self.thread.start()
        self.endpoint = None
        self.peers = set()
        self.lobby=Lobby()
        self.guest = None
        self.reconnecting = False
        self.token = secrets.token_bytes(16)

    def _call(self, task, timeout):
        future = asyncio.run_coroutine_threadsafe(task, self.loop)
        try:
            return future.result(timeout)
        except Exception as exc:
            future.cancel()
            raise ValueError(FAILED) from exc

    async def _bind(self, host):
        from vendor import iroh
        self.endpoint = await iroh.Endpoint.bind(iroh.EndpointOptions(
            alpns=[self.protocol] if host else [], preset=iroh.preset_minimal(), relay_mode=iroh.RelayMode.default_mode()))

    async def _host(self):
        self.lobby.host=True
        await self._bind(True)
        await asyncio.wait_for(self.endpoint.online(), 12)
        addr = self.endpoint.addr()
        code = invitation(self.endpoint.id().to_bytes(), addr.relay_url(), self.token)
        self.accept = asyncio.create_task(self._listen())
        return code

    def host(self):
        return self._call(self._host(), 16)

    async def _listen(self):
        while True:
            incoming = await self.endpoint.accept_next()
            if incoming is None:
                break
            if len(self.peers) >= (3 if self.coop else 10):
                await incoming.refuse()
                continue
            task = asyncio.create_task(self._handle(incoming))
            self.peers.add(task)
            task.add_done_callback(self.peers.discard)

    async def _handle(self, incoming):
        conn = None
        try:
            accepting = await incoming.accept()
            conn = await asyncio.wait_for(accepting.connect(), 9)
            challenge = _auth(self.token, conn.remote_id().to_bytes())
            if not hmac.compare_digest(await asyncio.wait_for(_read_control(conn), 5), challenge):
                return
            await _write_control(conn, b"ready")
            _, port = await self.loop.create_datagram_endpoint(lambda:GamePort(conn, True, self.coop), local_addr=(LOCAL, 0))
            port.lobby=self.lobby
            await port.receive()
        except Exception:
            pass
        finally:
            if conn is not None:
                conn.close(0, b"closed")

    async def _dial(self, fields):
        from vendor import iroh
        identity, relay, token = fields
        addr = iroh.EndpointAddr(iroh.EndpointId.from_bytes(identity), relay, [])
        conn = await asyncio.wait_for(self.endpoint.connect(addr, self.protocol), 14)
        try:
            await _write_control(conn, _auth(token, self.endpoint.id().to_bytes()))
            if await asyncio.wait_for(_read_control(conn), 6) != b"ready":
                raise ValueError(FAILED)
        except BaseException:
            conn.close(0,b"failed")
            raise
        self.connection = conn
        return conn

    async def _resume(self, port, fields):
        # Keep the game's local UDP address and the original peer identity.
        try:
            while True:
                try:
                    await port.receive(keep_port=True)
                except Exception:
                    pass
                self.reconnecting=True
                for delay in (0.25, 1, 2, 4):
                    await asyncio.sleep(delay)
                    try:
                        port.conn=await self._dial(fields)
                        port.frames=Frames()
                        self.reconnecting=False
                        break
                    except Exception:
                        continue
                else:
                    break
        finally:
            self.reconnecting=False
            port.transport.close()

    async def _connect(self,fields):
        await self._bind(False)
        conn=await self._dial(fields)
        transport, port = await self.loop.create_datagram_endpoint(lambda:GamePort(conn, False, self.coop), local_addr=(LOCAL, 0))
        port.lobby=self.lobby
        self.guest = asyncio.create_task(self._resume(port,fields))
        self.guest.add_done_callback(lambda t: None if t.cancelled() else t.exception())
        return transport.get_extra_info("sockname")[:2]

    def connect(self, invite):
        fields = parse_invite(invite)
        return self._call(self._connect(fields), 24), fields[2].hex()

    async def _shutdown(self):
        tasks = [t for t in asyncio.all_tasks() if t != asyncio.current_task()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self.endpoint:
            await asyncio.wait_for(self.endpoint.close(), 3)

    def close(self):
        if not self.thread.is_alive():
            return
        try:
            self._call(self._shutdown(), 5)
        except ValueError:
            pass
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(timeout=2)
            if not self.thread.is_alive():
                self.loop.close()
