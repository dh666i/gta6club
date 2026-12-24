"""VI:MP client and local room ownership for GTA 6 Club."""
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import secrets
import subprocess
import tempfile
import threading
import time

from . import component_store, lan_rooms, visual_packages
from .paths import LAN_ARCHIVE, atomic_bytes, read_json, update_json


VERSION = "0.3.8"
BUILD = VERSION + "-zh-r1"
SOURCE = (f"VI-MP-v{BUILD}-source.zip", "dfe09f61775a5b081dbd8650fc6af1e6ae03f08938341e57c750e000061ccbb3")
PACKAGE = visual_packages.Package(
    f"VI-MP-v{BUILD}.zip",
    8430021, "ce66cf26d2e59e772c076dfd6c01567c48bdba1f458abc00a5eb8749cb6f5e59", {
        'LICENSE': (35823, '230184f60bae2feaf244f10a8bac053c8ff33a183bcc365b4d8b876d2b7f4809'),
        'README-RELEASE.txt': (7477, 'd75cf4cba02dc1a303629bd8a2f314a6d54559a19500fbbf536402fea6ea4916'),
        'THIRD_PARTY.md': (21732, '66fa301a3ff13ad3b0e224f569734ab75c0ab02ad6c335d1e331ad1d033f82c4'),
        'ViceHook.dll': (925184, 'e33e949e1f11080ad9f4e56e8a2db7d937babb6c1cf710c48051304816a0bad5'),
        'client.sha256': (411, 'cc68b7c8fdf1401fd43b07a715493c3f7be58b4bcf779c221f6636b0bb4619c7'),
        'licenses/Cookie-Trainer-LICENSE.txt': (1196, '920d86726710e1d92ccd89e632b073045faa070acd009c4c7451e0a114dd629a'),
        'licenses/GTAVI-Native-Database-LICENSE.txt': (1104, '08d71809bda25ad0bf03d5892d1d2a4eb3325d4a8bcde28155f8a7d74eb764d9'),
        'licenses/LICENSE-MinHook.txt': (4443, '573cb7e07f3c69bef5d9a02f76f17241ae5b0c0a3dd66758ee6535ee1dbbab55'),
        'licenses/LICENSE-ViceHook.txt': (1217, '9e0a9593d7fb8377b17384d20b5b6d9cc5326f843836db479227821be568ce49'),
        'licenses/LICENSE-opus.txt': (1989, 'cbd8bd07329a234413710c02b19d22c0cf78fc451882593e817130779b5455e3'),
        'licenses/MinHook-LICENSE.txt': (4443, '573cb7e07f3c69bef5d9a02f76f17241ae5b0c0a3dd66758ee6535ee1dbbab55'),
        'licenses/NOTICE-ViceHook.md': (1553, 'f568983d2a8631e23353950ef6dfea4f728af8d807d15e46d21447a99a5bc730'),
        'licenses/OFL-Barlow.txt': (4470, 'b4cc842153e834885f3f9385ce26de4e1213d3ffbe473a6c0519e5522a8e3608'),
        'licenses/OFL-BarlowCondensed.txt': (4470, 'b4cc842153e834885f3f9385ce26de4e1213d3ffbe473a6c0519e5522a8e3608'),
        'licenses/OFL-MrDafoe.txt': (4492, 'eca0fcfe0f71912489dae4f8637c2c86a0b4fa3a5312f5b1e00e2930ba6894ad'),
        'licenses/OpenRage-LICENSE.txt': (1099, '65aac5bf9655ebb10429d00ab73100bb0303b3a5d4e38fe538221344186e1f7d'),
        'licenses/ScriptHookVI-LICENSE.txt': (1116, 'fb4f5446ab37e4fdd421fbe38120401d75a92b2755eab82771732287a954b38a'),
        'licenses/ViceHook-LICENSE.txt': (1091, 'fe15bbb2017be99571f485bf0c811f8aab5ea858ab18d776c45d077245838cfb'),
        'licenses/gta6-hash-database-LICENSE.txt': (1084, '30a98ed9410090551eeb9be63ee06b0ce3ef58414561ebdd89e4760ae452ffb4'),
        'loader/xinput1_4.dll': (185856, '1eca47acb73587241c7ea0e45be394d9fb72cc72b247dbc66cae47f41c448f32'),
        'server.cfg.example': (18369, '370055ef575672e7679051c67bc216049f72aae74ceb75dad4f3160eabf7db5a'),
        'vimp-server.exe': (7238144, '25898cdb42414c2e963a5bc316846a3b4b6d33b67903465088288ec1ea99b7e5'),
        'vimp.asi': (5120000, '900f43afaf20c0bed06ac5f355eb626def106907bd05fcfe1ee96022c5847922'),
        'vimp.exe': (5286912, '8d9853eff368162366a17414ce9c3a2b38c8ba4275022549cefbf0323ece63d7'),
        'vimp.ini.example': (42833, '2a235038c7d917394babcfc65e2976410d3f474cdb47a175100f5a15ce9f7bf9'),
        'vimp_stream.dll': (320000, 'cb43514cd6017c379c212e511e544f2b588d911dd13537994fdeff89519c6380'),
    }, bundled_archive=LAN_ARCHIVE)
SUPPORTED = ("larp", "vodka")


def label(value, field):
    name = value.strip() if isinstance(value, str) else ""
    if not name or not name.isprintable() or len(name.encode("utf-8")) > 32:
        raise ValueError(field + "不能为空，最多可填 10 个汉字或 32 个英文字母。")
    return name


def _seed_profile(paths, seed):
    from .migration import _walk
    # Carry over the player's preferences on the first visit. SARC* containers are story slots.
    for name in ("Player~*", "SettingsProfileSettings~*"):
        for container in paths.saves.glob("*/*/" + name):
            if component_store.ordinary(container, directory=True):
                relative = container.relative_to(paths.saves)
                for file, info in _walk(container, lambda p: not p.name.endswith(".inuse")):
                    if info is not None:
                        dest = component_store.safe_location(seed / "7952987A/saves" / relative / file.relative_to(container))
                        atomic_bytes(dest, file.read_bytes())


def _player_folder(player):
    folder = "".join(c for c in player if c.isalnum() or c in "-_") or "player"
    if PureWindowsPath(folder).is_reserved():
        raise ValueError("这个昵称与 Windows 资料夹名称冲突，请换一个昵称。")
    return folder


def _room_job(process):
    """Tie this server alone to the backend's lifetime, including ungraceful Windows exits."""
    if os.name != "nt":
        return None
    class Limits(ctypes.Structure):
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", ctypes.c_uint32),
                    ("min_working", ctypes.c_size_t), ("max_working", ctypes.c_size_t),
                    ("active", ctypes.c_uint32), ("affinity", ctypes.c_size_t),
                    ("priority", ctypes.c_uint32), ("schedule", ctypes.c_uint32)]
    class Extended(ctypes.Structure):
        _fields_ = [("basic", Limits), ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.restype = ctypes.c_void_p
    job = ctypes.c_void_p(api.CreateJobObjectW(None, None))
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Extended()
    limits.basic.flags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (api.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and api.AssignProcessToJobObject(job, ctypes.c_void_p(int(process._handle)))):
        error = ctypes.get_last_error()
        api.CloseHandle(job)
        raise ctypes.WinError(error)
    return job


@dataclass(frozen=True)
class LanPlay:
    folder: Path
    address: str
    room_name: str
    player: str
    password: str
    on_exit: object = None

    def command(self, paths, plan, env, game_log, scope):
        from .runtime import TITLE_EXE
        if scope[0] not in SUPPORTED:
            raise ValueError("请在游戏面板选择 LARP 或 VODKA 后加入房间。")
        # VI:MP's fresh mode copies its seed once and clears only its own autosaves at each start.
        # Club's story store may contain shared junctions. Seed only player preferences and
        # refresh the current engine's title settings in VI:MP's profile, even on repeat visits.
        lan_home = component_store.safe_location(paths.local / "lan")
        source = Path(env["LARP_DATA_DIR"]) / "7952987A"
        player_folder = _player_folder(self.player)
        title = component_store.safe_location(Path(plan["exe"]).parent.parent / "vimp" / player_folder / "data/7952987A")
        seed = component_store.safe_location(lan_home / "profiles" / player_folder / "seed")
        seed.mkdir(parents=True, exist_ok=True)
        if not title.parent.with_suffix(".made").is_file():
            _seed_profile(paths, seed)
        for filename in ("settings.ini", "menu_style.ini"):
            original = source / filename
            dest = component_store.safe_location(title / filename)
            if original.is_file():
                atomic_bytes(dest, original.read_bytes())
        for key in list(env):
            if key.upper().startswith("VIMP_"):
                del env[key]
        env.update(VIMP_CONFIG=str(lan_home / "config.ini"), LARP_NO_MODS="0")
        if self.password:
            env["VIMP_PASSWORD"] = self.password
        # VI:MP parses a multi-colon host as a raw IPv6 literal on its default port.
        endpoint = self.address[1:].split("]")[0] if self.address.startswith("[") else self.address
        args = [str(self.folder / "vimp.exe"), "play", endpoint, "--larp", plan["exe"],
                "--game", str(paths.game_dir / TITLE_EXE), "--name=" + self.player, "--freeroam",
                "--data", str(seed), "--wait", "--log", str(game_log)]
        extra = list(plan["args"][2:])  # Club's "run <game> ..."
        extra.remove("--execute")
        console = "series-x"
        if "--console" in extra:
            index = extra.index("--console")
            console = extra[index + 1]
            del extra[index:index + 2]
        elif scope == ("larp", "amd"):
            from .amd_settings import AmdSettings
            console = AmdSettings(paths).graphics()["values"]["console"]
        elif scope == ("larp", "nvidia"):
            from .settings import Settings
            console = Settings(paths).graphics()["values"]["console"]
        if scope[0] == "larp":
            # Suppress CLI defaults when the kernel reads these from Club's native settings.
            for key in ("LARP_RESOLUTION", "LARP_UPSCALER", "LARP_CONTROLS", "LARP_PROMPTS"):
                if not env.get(key):
                    args.extend(["--set", key + "="])
        args.extend(["--console", "s" if console == "series-s" else "x", "--no-skip-intro"])
        return args + (["--"] + extra if extra else [])


class Lan:
    def __init__(self, paths):
        self.paths = paths
        self.folder = paths.local / "components" / "vi-mp" / BUILD
        self.prefs = paths.local / "lan/preferences.json"
        self.default_name = "玩家" + str(1000 + secrets.randbelow(9000))
        self.lock = threading.RLock()
        self.operation = threading.Lock()
        self.closing = threading.Event()
        self.process = self.job_handle = self.room = None
        self.host_link = self.guest_link = self.waiting_link = None
        self.problem = ""
        self.cooperative=None
        self.coop_invite=""
        self.coop_mode=None
        self.transfer = {}

    def cooperative_room(self,mode,code=None):
        from .friend_room import FriendLink,parse_invite
        from . import club_addons
        from .runtime import game_running
        from .extension_keys import undead_key
        if mode not in ("host","join","close"):raise ValueError("请选择房间操作。")
        with self.operation:
            if mode=="close":
                self.close_coop()
                return {}
            if self.cooperative or self.status()["room"] or self.guest_link:
                raise ValueError("请先退出当前房间。")
            if game_running() or (self.paths.selected_engine,self.paths.selected_larp_variant)!=club_addons.SCOPE:
                raise ValueError("请先退出游戏，切换到 NVIDIA 版 LARP。")
            if not club_addons.enabled(self.paths) or not club_addons.item(self.paths,club_addons.UNDEAD)["installed"]:
                raise ValueError("请先下载并开启丧尸生存 1.4.0。")
            if mode=="join":
                if not isinstance(code,str) or not code.startswith("ClubZ1-"):raise ValueError("请粘贴丧尸合作邀请。")
                invite=code[7:]
                parse_invite(invite)
            link=FriendLink(coop=True)
            try:
                if mode=="host":
                    share="ClubZ1-"+link.host()
                    address="host"
                else:
                    share=""
                    peer,_=link.connect(invite)
                    address="127.0.0.1:"+str(peer[1])
                if self.closing.is_set():raise ValueError("启动器已关闭。")
                self.cooperative=link
                self.coop_invite=share
                self.coop_mode=address
                self.paths_coop(address)
                return dict(code=share,key=undead_key(self.paths) or "F4")
            except BaseException:
                link.close()
                raise

    def paths_coop(self,address):
        from . import club_addons
        club_addons.set_coop(self.paths,address)

    def close_coop(self):
        link,self.cooperative=self.cooperative,None
        self.coop_mode=None
        self.coop_invite=""
        self.paths_coop(None)
        if link:link.close()

    def status(self):
        prefs = read_json(self.prefs, {})
        with self.lock:
            if self.process is not None and self.process.poll() is not None:
                self._stop()
                self.problem = "房间服务已退出，可以重新创建房间。"
            elif self.room and self.host_link:
                # Friend rooms aren't broadcast on the LAN. Refresh the count
                # on the same local server without exposing its invite.
                reply = lan_rooms.query_peer(("127.0.0.1", lan_rooms.PORT), .15)
                if reply and reply["locked"] and reply["name"] == self.room["name"]:
                    self.room.update(players=reply["players"], capacity=reply["capacity"])
            return {"coopCode":self.coop_invite,"coop": "host" if self.coop_mode == "host" else "guest" if self.cooperative else None,
                    "reconnecting":bool(getattr(self.guest_link,"reconnecting",False)),
                    "room": dict(self.room) if self.room else None, "issue": self.problem,
                    "player": prefs.get("player", self.default_name), "roomName": prefs.get("roomName", "好友房间"),
                    "transfer": dict(self.transfer), "version": VERSION,
                    "installed": visual_packages.complete(self.folder, PACKAGE.files),
                    "bundled": visual_packages.matches(self.paths.bundle / LAN_ARCHIVE, (PACKAGE.size, PACKAGE.sha256))}

    def blocker(self):
        with self.lock:
            if self.cooperative:
                return "请先离开丧尸合作房间再更新。"
            if self.process is not None and self.process.poll() is None:
                return "房间正在开放，请先解散房间再更新。"
            if self.transfer:
                return "联机组件正在准备，完成后可更新。"
            return ""

    def _prepare(self):
        def report(stage, received, total, source):
            with self.lock:
                self.transfer = {"stage": stage, "received": received, "total": total}
        report("preparing", 0, PACKAGE.size, "")
        try:
            visual_packages.install(self.paths, self.folder, [PACKAGE], report=report)
        finally:
            with self.lock:
                self.transfer = {}
        if self.closing.is_set():
            raise ValueError("Club 已关闭。")

    def create(self, name, player, interface=None, public_address=None, route=None):
        if self.cooperative:raise ValueError("请先离开丧尸合作。")
        name, player = label(name, "房间名"), label(player, "昵称")
        public = lan_rooms.public_endpoint(public_address) if public_address is not None else None
        _player_folder(player)
        with self.operation:
            if self.cooperative:raise ValueError("请先离开丧尸合作。")
            if self.status()["room"]:
                raise ValueError("你已经创建了一个房间。")
            if route == "friends" and not public:
                public = "127.0.0.1", lan_rooms.PORT
                address = lan_rooms.display_address(public)
            elif route is not None:
                raise ValueError("请重新选择开房方式。")
            else:
                adapters = lan_rooms.interfaces()
                adapter = next((a for a in adapters if not interface or str(a.ip) == interface), None)
                if adapter is None:
                    raise ValueError("没有找到所选局域网，请连接 Wi-Fi 或网线，再点刷新。")
                address = f"{adapter.ip}:{lan_rooms.PORT}"
            self._prepare()
            log = self.paths.local / "lan/server.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with self.lock, log.open("wb") as stream, tempfile.TemporaryDirectory(dir=log.parent) as config_dir:
                if self.closing.is_set():
                    raise ValueError("Club 已关闭。")
                args = [str(self.folder / "vimp-server.exe"), "--bind", address, "--name", name, "--max", "8"]
                if public:
                    password = secrets.token_hex(16 if route == "friends" else 6)
                    cfg = Path(config_dir) / "room.cfg"
                    cfg.write_text(f'set sv_master 0\nset sv_password "{password}"\n', encoding="ascii")
                    args.extend(["--cfg", str(cfg)])
                self.process = subprocess.Popen(args, cwd=self.folder,
                                               stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                try:
                    self.job_handle = _room_job(self.process)
                    until = time.monotonic() + 4
                    while self.process.poll() is None and time.monotonic() < until and not self.closing.is_set():
                        if route:
                            reply = lan_rooms.query_peer(public, .24, local=public[0])
                            replies = [reply] if reply else []
                        else:
                            replies = lan_rooms.discover([adapter], (str(adapter.ip), lan_rooms.PORT), timeout=.24)
                        # A different server may answer while this child is still trying to bind.
                        # Only accept discovery once our own process has announced a successful bind.
                        if replies:
                            with log.open("rb") as startup_log:
                                announced = b" on " + address.encode() + b" (protocol " in startup_log.read(2048)
                            if not announced:
                                time.sleep(.04)
                                continue
                        if replies and replies[0]["name"] == name and self.process.poll() is None:
                            if public and not replies[0]["locked"]:
                                raise ValueError("房间密码没有生效，已停止开房。")
                            self.room = dict(replies[0], id=secrets.token_hex(8))
                            if route == "friends":
                                from .friend_room import FriendLink
                                self.host_link = FriendLink()
                                self.host_link.token = bytes.fromhex(password)
                                self.room.update(invite=self.host_link.host(), route=route)
                            elif public:
                                self.room.update(publicAddress=lan_rooms.display_address(public), roomCode=password)
                            self.problem = ""
                            update_json(self.prefs, {"player": player, "roomName": name})
                            return dict(self.room)
                    raise ValueError("开房失败，请关闭已开的房间再试。")
                except BaseException:
                    self._stop()
                    raise

    def prepare_join(self, address, player, password="", direct=False, invite=None, own=None):
        if invite is not None and own is not None:
            raise ValueError("请重新粘贴好友邀请。")
        player = label(player, "昵称")
        _player_folder(player)
        if not isinstance(password, str) or (password and not password.isprintable()) or len(password.encode("utf-8")) > 64:
            raise ValueError("房间密码太长或含有特殊字符。")
        if self.cooperative:raise ValueError("请先离开丧尸合作。")
        def check(room):
            if (direct or invite or own) and not room["locked"]:
                raise ValueError("房间密码未生效，请向房主索取新邀请。")
            if room["players"] >= room["capacity"]:
                raise ValueError("房间已满，请等待空位或加入其他房间。")
            if room["locked"] and not password:
                raise ValueError("请输入房主提供的房间密码。")
            return room
        with self.operation:
            if self.cooperative:raise ValueError("请先离开丧尸合作。")
            self.leave_guest()
            if invite is not None or own is not None:
                from .friend_room import FriendLink, parse_invite
                self._prepare()
                if own is not None:
                    if not self.room or self.room["id"] != own or not self.host_link:
                        raise ValueError("好友房间已关闭，请重新开房。")
                    peer, password = ("127.0.0.1", lan_rooms.PORT), self.host_link.token.hex()
                else:
                    parse_invite(invite)
                    waiting=self.waiting_link and self.waiting_link.wait_invite==invite
                    if waiting:
                        self.guest_link,self.waiting_link=self.waiting_link,None
                    else:
                        self.guest_link = FriendLink()
                try:
                    if invite is not None:
                        peer, password = self.guest_link.wait_address if waiting else self.guest_link.connect(invite)
                    reply = lan_rooms.query_peer(peer, 4)
                    if not reply:
                        raise ValueError("朋友的房间没有回应，请让房主重新发一次邀请。")
                    room = check(reply)
                    update_json(self.prefs, {"player": player})
                    guest = self.guest_link
                    return LanPlay(self.folder, room["address"], room["name"], player, password,
                                   (lambda: self.finish_guest(guest)) if guest else None)
                except BaseException:
                    self.leave_guest()
                    raise
            lookup = lan_rooms.direct_room if direct else lan_rooms.lookup
            room = check(lookup(address))
            self._prepare()
            current = check(lookup(address))
            if current["name"] != room["name"] or current["locked"] != room["locked"]:
                raise ValueError("这个地址的房间已经变了，请刷新后重新加入。")
            update_json(self.prefs, {"player": player})
            return LanPlay(self.folder, current["address"], current["name"], player, password if current["locked"] else "")

    def finish_guest(self, guest):
        with self.lock:
            if self.guest_link is guest:
                self.leave_guest()

    def leave_guest(self):
        with self.lock:
            guest, self.guest_link = self.guest_link, None
            if guest:
                guest.close()

    def _stop(self):
        if self.waiting_link:
            self.waiting_link.close()
            self.waiting_link=None
        if self.host_link:
            self.host_link.close()
            self.host_link = None
        if self.job_handle:
            ctypes.windll.kernel32.CloseHandle(self.job_handle)
            self.job_handle = None
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.wait(timeout=5)
        self.room = self.process = None

    def disband(self, room_id):
        with self.lock:
            if self.room and self.room["id"] != room_id:
                raise ValueError("房间已变化，请刷新后重试。")
            self._stop()
            self.problem = ""
        return True

    def close(self):
        self.closing.set()
        self.close_coop()
        with self.lock:
            self._stop()
            self.leave_guest()
