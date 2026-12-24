"""Offline regression checks for friend rooms and reviewed Chinese components."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from launcher import club_addons, extension_keys as keys, friend_room as link, lan, lan_rooms, menyoo, radio_tools, vise
from launcher.paths import Paths, atomic_bytes, update_json


ROOT = Path(__file__).resolve().parents[1]


class FriendTests(unittest.TestCase):
    def test_invitation_roundtrip_and_corruption(self):
        fields = bytes(range(32)), "https://example.relay.n0.iroh.link./", bytes(range(16))
        code = link.invitation(*fields)
        self.assertEqual(fields, link.parse_invite(code))
        for invalid in (None, "", code[:-4], code+'=', code[:8]+"!!"+code[10:], 'Club6-'+'X'*180):
            with self.assertRaises(ValueError):
                link.parse_invite(invalid)
        with self.assertRaises(ValueError):
            link.invitation(fields[0], 'https://localhost/', fields[2])

    def test_frames_tolerate_reordering_and_bound_incomplete_messages(self):
        packets = []
        connection = Mock()
        connection.max_datagram_size.return_value = 1024
        connection.send_datagram.side_effect = packets.append
        send, receive = link.Frames(), link.Frames()
        payload = b'VM' + b'hello'*12000
        send.send(connection, payload)
        self.assertEqual([payload], [b for b in map(receive.take,reversed(packets)) if b])
        self.assertFalse(receive.partial)
        for i in range(100):
            self.assertIsNone(receive.take(bytes([i,0,0,0,0,2,1])))
        self.assertLessEqual(len(receive.partial),16)
        for data in (b'', b'ping', b'1234\x02\x02hello', b'1'*1031):
            self.assertIsNone(receive.take(data))

    def test_only_game_endpoint_is_forwarded(self):
        conn = Mock()
        conn.max_datagram_size.return_value = 1250
        port = link.GamePort(conn, True)
        for addr in (("127.0.0.1",5), ("10.0.0.1",lan_rooms.PORT)):
            port.datagram_received(b'VMpacket',addr)
        port.datagram_received(b'not a game',port.peer)
        conn.send_datagram.assert_not_called()
        port.datagram_received(b'VMpacket',port.peer)
        conn.send_datagram.assert_called_once()

    def test_guest_is_ephemeral_and_never_saved(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(link, "FriendLink") as tunnel, \
                patch.object(lan_rooms, "query_peer", return_value=dict(players=0, capacity=8, name='测试', locked=True, address="127.0.0.1:30001")):
            manager=lan.Lan(Paths.for_user(ROOT,Path(tmp)))
            tunnel.return_value.connect.return_value=(("127.0.0.1",30001), 'f'*32)
            code=link.invitation(b'b'*32, "https://example.relay.n0.iroh.link./", b'z'*16)
            with patch.object(manager, "_prepare"):
                play=manager.prepare_join(None, "客人", invite=code)
            self.assertEqual(play.address, "127.0.0.1:30001")
            self.assertNotIn(code.encode(), manager.prefs.read_bytes())
            self.assertNotIn(play.password.encode(), manager.prefs.read_bytes())
            play.on_exit()
            play.on_exit()
            tunnel.return_value.close.assert_called_once()

    def test_friend_room_count_refreshes_without_lan_broadcast(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(lan_rooms, "query_peer") as query:
            manager = lan.Lan(Paths.for_user(ROOT,Path(tmp)))
            manager.host_link = Mock()
            manager.room = dict(name="测试", players=0, capacity=8, locked=True, invite="example")
            query.return_value = dict(name="测试", players=3, capacity=8, locked=True)
            self.assertEqual(manager.status()["room"]["players"], 3)
            query.return_value = None
            self.assertEqual(manager.status()["room"]["players"], 3)
            self.assertEqual(manager.status()["room"]["invite"], "example")
            manager.close()

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "runtime/VI-MP/windows-x64.zip").is_file(),
                         "Requires the optional runtime/VI-MP/windows-x64.zip fixture")
    def test_chinese_client_manifest_matches_payload(self):
        with ZipFile(ROOT / lan.PACKAGE.bundled_archive) as z:
            prefix=z.namelist()[0].split('/')[0]+'/'
            manifest=z.read(prefix+'client.sha256').decode('utf8')
            for line in manifest.splitlines()[1:]:
                checksum,name=line.split('\t')
                self.assertEqual(checksum,hashlib.sha256(z.read(prefix+name)).hexdigest())
            self.assertIn("联机设置".encode(), z.read(prefix+'vimp.asi'))


class AddonTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p=Paths.for_user(ROOT,Path(tmp.name))
        update_json(self.p.engine_config,dict(selected="larp",larpVariant="nvidia"))

    def test_conflicts_match_runtime_and_preserve_user_settings(self):
        p=self.p
        update_json(p.config_json,dict(cheat_menu_enabled=True))
        for record in [club_addons.receipt(p),menyoo.receipt(p),
                       radio_tools._record(p,radio_tools.RADIO),radio_tools._record(p,radio_tools.FISH)]:
            update_json(record,dict(enabled=True))
        update_json(vise._record(p),dict(enabled=[vise.VICENET,vise.PATROL]))
        atomic_bytes(keys._zombie_ini(p),b'[keys]\nmenu=115\n[game]\nstart_money=235\n')
        atomic_bytes(p.controls,b'[controls]\nhandbrake=N\n')
        with patch("launcher.worldsmith.Worldsmith._enabled",return_value=True):
            self.assertTrue(keys.resolve(p,preview=True))
            self.assertFalse(keys._file(p).exists())
            self.assertTrue(keys.resolve(p))
            self.assertEqual([],keys.resolve(p))
        env={}
        keys.prepare_env(p,env,True)
        codes=list(map(int,env["GTA6CLUB_VICENET_KEYS"].split(',')))
        self.assertEqual(list(keys.vicenet_keys(p)),list(map(keys.label,codes)))
        self.assertEqual(keys.label(int(env["GTA6CLUB_RADIO_KEY"])),keys.radio_key(p))
        labels=[keys.undead_key(p), keys.radio_key(p), menyoo.item(p)["hotkey"], *keys.vicenet_keys(p)]
        self.assertEqual(len(labels),len(set(labels)),labels)
        self.assertFalse(set(labels)&{'F1','F2','F4','F5','N','Home','Insert'},labels)
        self.assertIn(b'start_money=235',keys._zombie_ini(p).read_bytes())
        keys.prepare_env(p,env,False)
        self.assertFalse(env)

    def test_menu_fallback_labels_and_game_keys_are_respected(self):
        p = self.p
        update_json(menyoo.receipt(p),dict(enabled=True))
        update_json(vise._record(p),dict(enabled=[vise.VICENET]))
        atomic_bytes(p.controls,b'[controls]\nx=Insert,End,PageUp,PageDown,F1,F2,F3,ScrollLock,Pause,Delete,NumMultiply,NumSubtract,NumAdd,NumDivide,Minus,N\n')
        keys.resolve(p)
        labels=[menyoo.item(p)["hotkey"],*keys.vicenet_keys(p)]
        self.assertEqual(len(labels),5)
        self.assertEqual(len(set(labels)),5)
        self.assertTrue(set(labels).issubset({'=', '分号', '单引号', '反斜杠','小键盘 .','F11','F12'}),labels)
        self.assertFalse(keys.resolve(p))

    def test_previous_patrol_offline_removal_and_upgrade(self):
        base=ROOT/'releases/cnb/components'
        original={'shared.zip':base/'VISE-v0.5.0-club-r2.zip',
                  'patrol.zip':base/'Leonida-Patrol-v1.0.0-zh-r1.zip'}
        if not all(p.is_file() for p in original.values()):
            self.skipTest("previous release files required")
        p=self.p
        folder=p.player_for_engine(*vise.SCOPE)/"bin"
        progress=folder/'scripts/.data/record'
        atomic_bytes(progress,b'my patrol')
        for update in [False,True]:
            inventory={}
            managed={}
            for package,path in original.items():
                with ZipFile(path) as archive:
                    inventory[package]={}
                    for name in archive.namelist():
                        data=archive.read(name)
                        atomic_bytes(folder/name,data)
                        managed[name]=inventory[package][name]=hashlib.sha256(data).hexdigest()
            update_json(vise._record(p),dict(enabled=[vise.PATROL],packages=list(original),
                                              managed=managed,inventory=inventory))
            if update:
                vise._apply(p,{vise.PATROL})
                self.assertIn('你要去哪儿？',(folder/'scripts/lib/leonida_patrol_talk.luau').read_text('utf8'))
                with ZipFile(ROOT/vise.BUNDLE/'shared.zip') as z:
                    self.assertEqual(z.read('vise_core.dll'),(folder/'vise_core.dll').read_bytes())
            with patch.object(vise,'_bundle',side_effect=AssertionError("offline")):
                vise._apply(p,set())
            self.assertEqual(progress.read_bytes(),b'my patrol')
            self.assertFalse(any((folder/name).exists() for name in managed))

    def test_vicenet_reuses_loader_and_leaves_private_files(self):
        path=ROOT/"releases"/"cnb"/"components"/vise.ASSETS["vicenet.zip"]
        if not path.exists():
            self.skipTest("requires reviewed ViceNet archive")
        p=self.p
        with patch("launcher.runtime.game_running",return_value=False), \
                patch.dict('os.environ',GTA6CLUB_ENTRY_EXE=str(path.parent.parent/'Club.exe')):
            vise.set_enabled(p,vise.VICENET,True)
            folder=p.player_for_engine(*vise.SCOPE)/"bin/plugins"
            self.assertTrue((folder/"ViceNet.asi").exists())
            scripts=folder.parent/"scripts"
            required=[folder/"vise-luau.asi", scripts/"lib/phone_app.luau",
                      scripts/"lib/ui_kit.luau", scripts/"lib/game_ui.luau"]
            patrol=[folder/"leonida_native.asi",scripts/"leonida_patrol.luau",
                    scripts/"lib/leonida_patrol_talk.luau"]
            font=scripts/"vicenet_fonts/vicenet.ttf"
            self.assertTrue(font.exists() and all(x.exists() for x in required))
            self.assertIn("输入短信".encode(),(folder/"ViceNet.asi").read_bytes())
            self.assertTrue((folder/"ViceNet/licenses/NotoSansSC-OFL.txt").is_file())
            self.assertFalse(any(x.exists() for x in patrol))
            save=scripts/".data/patrol.save"
            atomic_bytes(save,b'saved')
            vise.set_enabled(p,vise.PATROL,True)
            self.assertTrue(all(x.exists() for x in patrol))
            vise.set_enabled(p,vise.PATROL,False)
            self.assertTrue(all(x.exists() for x in required))
            self.assertFalse(any(x.exists() for x in patrol))
            vise.set_enabled(p,vise.PATROL,True)
            generated=b"-- ViceNet 2.1.20: written by ViceNet.asi at every game start (don't edit).\r\n-- Shows ViceNet's notices with the game's own UI (vise.gameui). Needs VISE 0.3.2+.\n"
            atomic_bytes(scripts/"vicenet_ui.luau", generated)
            atomic_bytes(scripts/"vicenet_apps.luau", b'-- manual')
            settings=folder/'ViceNet/config.json'
            atomic_bytes(settings,b'original configuration')
            vise.set_enabled(p,vise.TIGHTS,True)
            env={}
            vise.prepare(p,vise.SCOPE,env,story=False)
            self.assertEqual(env.get("VISE_DISABLE_BOOTSTRAP"),"1")
            vise.set_enabled(p,vise.VICENET,False)
            self.assertFalse((scripts/"vicenet_ui.luau").exists())
            self.assertIn(generated,[x.read_bytes() for x in (folder.parent/"ClubBackups").glob('*.disabled')])
            self.assertEqual((scripts/"vicenet_apps.luau").read_bytes(), b'-- manual')
            self.assertTrue(all(x.exists() for x in patrol+required))
            self.assertFalse(font.exists())
            atomic_bytes(font,b'my font')
            vise.set_enabled(p,vise.VICENET,True)
            with patch.object(vise,"_bundle",side_effect=AssertionError("offline")):
                vise.set_enabled(p,vise.VICENET,False)
                vise.set_enabled(p,vise.PATROL,False)
            self.assertFalse(any(x.exists() for x in patrol+required))
            self.assertEqual(save.read_bytes(),b'saved')
            self.assertEqual(font.read_bytes(),b'my font')
            self.assertFalse((folder/"ViceNet.asi").exists())
            self.assertTrue((folder.parent/vise.LOADER).exists())
            self.assertEqual(settings.read_bytes(),b'original configuration')

    def test_user_facing_text(self):
        for filename in ('lan.js','cache-tools.js','app.js','tools.js','release-notes.js'):
            text=(ROOT/'ui'/filename).read_text('utf-8')
            for technical in ('Tailscale','ZeroTier','CNB','开始预编译','重新检测旧缓存','沿用旧缓存'):
                self.assertNotIn(technical, text, filename+' contains '+technical)
