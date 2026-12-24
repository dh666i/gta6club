import hashlib
import io
import json
import os
from pathlib import Path
import socketserver
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
import zipfile
from launcher.online_updates import ASSET_NAME, ENTRY_NAME, FORMAT, Channel, OnlineUpdates, apply_single, verify_release_file
from launcher.paths import Paths
from launcher.single_format import CATALOG, CATALOG_ID, TRAILER, MAGIC
from tools.make_release_feed import make_feed


def compile_stub(folder, version, product="GTA 6 Club"):
    source=folder/"fixture.cs"; output=folder/"fixture.exe"
    cs='''using System.IO;
using System;
using System.Text;
[assembly:System.Reflection.AssemblyProduct("PRODUCT")]
[assembly:System.Reflection.AssemblyFileVersion("VERSION.0")]
class TestEntry {
  static void Main() {
    string p=Environment.GetEnvironmentVariable("CLUB_FIXTURE_MARK");
    if(!string.IsNullOrEmpty(p)) File.WriteAllText(p,"VERSION");
    string token=Environment.GetEnvironmentVariable("GTA6CLUB_UPDATE_ACK");
    if(String.IsNullOrEmpty(token) || !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("CLUB_SKIP_ACK"))) return;
    string dir=Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"),"GTA6Club","exe-updater");
    string ack="{\\"nonce\\":\\""+token+"\\",\\"sha256\\":\\""+Environment.GetEnvironmentVariable("GTA6CLUB_UPDATE_TARGET")+"\\"}";
    File.WriteAllText(Path.Combine(dir,token+".ack.json"),ack,new UTF8Encoding(false));
  }
}'''.replace("VERSION",version).replace("PRODUCT",product)
    source.write_text(cs,encoding="utf-8")
    csc=Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run([str(csc),"/nologo","/platform:x64","/target:winexe","/out:"+str(output),str(source)],check=True,capture_output=True)
    payload=io.BytesIO()
    with zipfile.ZipFile(payload,"w",zipfile.ZIP_DEFLATED) as arc:
        arc.writestr(CATALOG,CATALOG_ID+"\t"+version+"\n")
        arc.writestr("ui/test.txt","perform a separate non-game launch: "+version)
    packed=payload.getvalue(); raw=output.read_bytes()+packed+TRAILER.pack(MAGIC,len(packed),hashlib.sha256(packed).digest())
    output.write_bytes(raw)
    return output


@unittest.skipUnless(os.name=="nt","uses a Windows versioned executable")
class SingleUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiled=tempfile.TemporaryDirectory()
        folder=Path(cls.compiled.name)
        cls.builds={}
        for version,prod in [("0.4.0","GTA 6 Club"),("0.4.1","GTA 6 Club"),("0.6.2","Wrong Product")]:
            child=folder/version;child.mkdir();cls.builds[version]=compile_stub(child,version,prod).read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.compiled.cleanup()

    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.base=Path(temp.name).resolve()
        self.bundle=self.base/"cache"; (self.bundle/"desktop").mkdir(parents=True)
        self.local_app=self.base/"user state";self.local=self.local_app/"GTA6Club"
        self.paths=Paths(self.local/"library",self.bundle,self.local)
        self.run=self.base/"download 📦"
        self.run.mkdir();self.entry=self.run/"My renamed Club.exe"
        self.entry.write_bytes(self.builds["0.4.0"])
        (self.bundle/"desktop/backend.exe").write_bytes(b"a peer worker fixture")
        self.inbox=self.run/"updates";self.inbox.mkdir()
        self.next=self.inbox/ASSET_NAME;self.next.write_bytes(self.builds["0.4.1"])
        self.src=self.inbox/"GTA6Club-v0.4.1-source.zip";self.src.write_bytes(b"source fixture")
        self.mark=self.base/"launched.txt"
        self.jobs=[]
        self.up=OnlineUpdates(self.paths,current="v0.4.0",entry=self.entry,helper_start=lambda *a:self.jobs.append(a))
        self.guards=patch("launcher.runtime.game_running",return_value=False);self.guards.start();self.addCleanup(self.guards.stop)
        environ=patch.dict(os.environ,{"LOCALAPPDATA":str(self.local_app),"CLUB_FIXTURE_MARK":str(self.mark)})
        environ.start();self.addCleanup(environ.stop)
        self.player_saves=self.local/"library/data/title/saves/actual";self.player_saves.parent.mkdir(parents=True)
        self.player_saves.write_bytes(b"player save")
        self.other=self.local/"library/cache/shaders/known";self.other.parent.mkdir(parents=True);self.other.write_bytes(b"local cache")

    def release(self):
        _,manifest=make_feed(self.next,source=self.src)
        return manifest

    def pending(self):
        status=self.up.check();self.assertEqual(status["state"],"available",status)
        self.assertEqual(self.up.install(status["candidate"]["token"])["state"],"applying")
        self.assertEqual(len(self.jobs),1)
        return self.jobs[0][2][-1]

    def test_no_channel_and_same_version_are_not_network_success(self):
        first=self.up.check();self.assertEqual(first["state"],"unconfigured");self.assertFalse(first["configured"])
        self.next.write_bytes(self.builds["0.4.0"]);self.release()
        current=self.up.check();self.assertEqual(current["state"],"current")
        with self.assertRaises(ValueError):self.up.install(current["candidate"]["token"])
        self.assertFalse(self.jobs)

    def test_hash_detects_post_check_corruption_without_touching_original_or_data(self):
        self.release();c=self.up.check()["candidate"]
        self.next.write_bytes(self.next.read_bytes()+b"unexpected")
        with self.assertRaises(ValueError):self.up.install(c["token"])
        self.assertEqual(self.entry.read_bytes(),self.builds["0.4.0"]);self.assertFalse(self.jobs)
        self.assertFalse((self.local/"exe-updater/job.json").exists())
        self.assertEqual(self.player_saves.read_bytes(),b"player save")

    def test_guard_and_wrong_product_and_local_traversal(self):
        m=self.release();f=self.inbox/"release.json";m["asset"]["url"]="../foreign.exe";f.write_text(json.dumps(m))
        self.assertEqual(self.up.check()["state"],"error")
        self.next.write_bytes(self.builds["0.6.2"])
        with self.assertRaisesRegex(ValueError,"标识"):verify_release_file(self.next,"0.6.2")
        self.next.write_bytes(self.builds["0.4.1"]);self.release();state=self.up.check()
        with patch("launcher.runtime.game_running",return_value=True),self.assertRaisesRegex(ValueError,"退出游戏"):
            self.up.install(state["candidate"]["token"])

    def test_github_and_gitee_release_assets_validate_canonical_tag_origin_and_mapping(self):
        for host, option, prefix in (("github.com","github","https://api.github.com/repos/"),
                                     ("gitee.com","gitee","https://gitee.com/api/v5/repos/")):
            repo="company/release-only"; api=prefix+repo+"/releases/latest"
            _,m=make_feed(self.next,source=self.src,**{option:repo})
            folder=f"https://{host}/{repo}/releases/download/v0.4.1/"
            body={"tag_name":"v0.4.1","prerelease":False,"draft":False,"assets":[
                {"name":"release.json","browser_download_url":folder+"release.json"},
                {"name":ASSET_NAME,"browser_download_url":folder+ASSET_NAME}
            ]}
            channel=Channel(api)
            with patch.object(channel,"json",side_effect=[body,m]):
                self.assertEqual(channel.read()["url"],folder+ASSET_NAME)
            body["assets"][0]["browser_download_url"]=folder.replace("company/release-only","different/project")+"release.json"
            with patch.object(channel,"json",return_value=body),self.assertRaises(ValueError):
                channel.read()
            with self.assertRaises(ValueError):channel.permit("https://not-the-cdn.invalid/release.exe")
            with self.assertRaisesRegex(ValueError,"不同的仓库"):
                channel.permit("https://"+host+"/another/repository/releases/download/v0.4.1/release.json")
            with self.assertRaises(ValueError):
                channel.permit("https://"+host+"/company/release-only/../../different/release.json")
        self.assertTrue(Channel("https://api.github.com/repos/company/a/releases/latest").permit("https://release-assets.githubusercontent.com/github-production-release-asset/a"))
        self.assertTrue(Channel("https://gitee.com/a/b/raw/master/release.json").permit("https://raw.giteeusercontent.com/a/b/raw/master/release.json"))
        with self.assertRaises(ValueError):Channel("http://gitee.com/a/b/releases")

    def test_loopback_download_then_launch_updated_exe_and_preserve_actual_data(self):
        sent=self.builds["0.4.1"]
        class Requests(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(handler):
                if handler.path=="/release.json":
                    data=json.dumps({"product":"GTA 6 Club","format":FORMAT,"version":"v0.4.1","platform":"windows-x64",
                        "asset":{"url":"download","size":len(sent),"sha256":hashlib.sha256(sent).hexdigest()}}).encode()
                elif handler.path=="/download":
                    handler.send_response(302);handler.send_header("Location","/assets/GTA6Club.exe");handler.end_headers();return
                elif handler.path=="/assets/GTA6Club.exe":data=sent
                else:handler.send_error(404);return
                handler.send_response(200);handler.send_header("Content-Length",str(len(data)));handler.end_headers();handler.wfile.write(data)
        with ThreadingHTTPServer(("127.0.0.1",0),Requests) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                url=f"http://127.0.0.1:{server.server_port}/release.json"
                (self.bundle/"release-channel.json").write_text(json.dumps({"url":url}))
                nonce=self.pending()
            finally:
                server.shutdown();thread.join(2)
        self.assertTrue(apply_single(self.local,self.entry,nonce,wait=lambda p:None,timeout=3))
        self.assertEqual(self.entry.read_bytes(),sent);self.assertEqual(self.mark.read_text(),"0.4.1")
        self.assertFalse((self.local/"exe-updater/job.json").exists())
        self.assertEqual(self.other.read_bytes(),b"local cache");self.assertEqual(self.player_saves.read_bytes(),b"player save")

    def test_failed_restart_rolls_back_and_relaunches_previous_entry(self):
        self.release();nonce=self.pending()
        with patch.dict(os.environ,{"CLUB_SKIP_ACK":"1"}):
            self.assertFalse(apply_single(self.local,self.entry,nonce,wait=lambda p:None,timeout=.5))
        for _ in range(40):
            if self.mark.exists() and self.mark.read_text()=="0.4.0":break
            time.sleep(.05)
        self.assertEqual(self.entry.read_bytes(),self.builds["0.4.0"])
        self.assertEqual(self.mark.read_text(),"0.4.0")
        self.assertFalse(self.up.status()["lastResult"]["ok"])

    def test_prepared_job_survives_restart_and_is_resumed_without_reopening_a_file(self):
        self.release();nonce=self.pending()
        recovered=OnlineUpdates(self.paths,current="0.4.0",entry=self.entry,helper_start=lambda *args:None)
        view=recovered.status()
        self.assertEqual(view["state"],"available")
        self.assertEqual(recovered.check()["candidate"]["token"],nonce)
        self.assertEqual(recovered.install(nonce)["state"],"applying")
        self.assertTrue(apply_single(self.local,self.entry,nonce,wait=lambda _:None,timeout=3))
        self.assertTrue(recovered.status()["lastResult"]["ok"])

    def test_backend_ready_confirmation_rejects_the_wrong_target_or_update_state(self):
        self.release();nonce=self.pending()
        newer=OnlineUpdates(self.paths,current="0.4.1",entry=self.entry)
        with patch.dict(os.environ,{"GTA6CLUB_UPDATE_ACK":nonce,"GTA6CLUB_UPDATE_TARGET":"f"*64}):
            self.assertFalse(newer.acknowledge())
        digest=hashlib.sha256(self.builds["0.4.1"]).hexdigest()
        with patch.dict(os.environ,{"GTA6CLUB_UPDATE_ACK":nonce,"GTA6CLUB_UPDATE_TARGET":digest}):
            self.assertFalse(self.up.acknowledge())
            self.assertFalse(newer.acknowledge())
            self.entry.write_bytes(self.builds["0.4.1"])
            alias = self.entry.with_name(self.entry.name.swapcase()) if os.name == "nt" else self.entry
            self.assertTrue(OnlineUpdates(self.paths,current="0.4.1",entry=alias).acknowledge())
        self.assertFalse((self.local/"settings").exists())

    def test_network_error_cannot_relabel_offline_as_up_to_date(self):
        self.release()
        with socketserver.TCPServer(("127.0.0.1",0),socketserver.BaseRequestHandler) as socket:
            port=socket.server_address[1]
        channel=self.bundle/"release-channel.json";channel.write_text(json.dumps({"url":f"http://127.0.0.1:{port}/release.json"}))
        result=self.up.check();self.assertEqual(result["state"],"error");self.assertTrue(result["configured"]);self.assertIsNone(result["candidate"])
        self.assertFalse(self.jobs)

    def dual_channels(self):
        routes = {"GitHub":"https://api.github.com/repos/publisher/club/releases/latest",
                  "Gitee":"https://gitee.com/api/v5/repos/club-cn/club/releases/latest"}
        (self.bundle/"release-channel.json").write_text(json.dumps({
            "url":routes["GitHub"], "channels":[{"url":url} for url in routes.values()]}))

    def candidate(self, provider, version="v0.4.1", *, digest=None):
        fixture = self.builds.get(version.lstrip("v"), self.builds["0.4.1"])
        host = "gitee.com/club-cn" if provider == "Gitee" else "github.com/publisher"
        return {"version":version, "url":f"https://{host}/club/releases/download/{version}/{ASSET_NAME}",
                "source":None, "sha256":digest or hashlib.sha256(fixture).hexdigest(), "size":len(fixture)}

    def test_background_checks_are_joined_and_keep_the_verified_token(self):
        self.dual_channels()
        reached = threading.Barrier(3, timeout=3)
        proceed = threading.Event()
        calls = []
        def lookup(channel):
            calls.append(channel.provider)
            reached.wait()
            proceed.wait(3)
            return self.candidate(channel.provider)
        with patch.object(Channel, "read", lookup):
            first = self.up.start_check()
            self.assertEqual(first["state"], "checking")
            reached.wait()
            self.assertEqual(self.up.start_check()["state"], "checking")
            self.assertFalse(self.jobs)
            proceed.set()
            deadline = time.monotonic() + 3
            while self.up.status()["state"] == "checking" and time.monotonic() < deadline:
                time.sleep(.01)
        result = self.up.status()
        self.assertEqual(sorted(calls), ["GitHub","Gitee"])
        self.assertEqual(result["state"], "available", result)
        self.assertNotIn("url", result["candidate"])
        self.assertFalse(self.jobs)
        with patch.object(Channel, "read", lambda ch:self.candidate(ch.provider)):
            self.assertEqual(self.up.check()["candidate"]["token"], result["candidate"]["token"])

    def test_newest_reachable_release_and_conflicting_mirrors(self):
        self.dual_channels()
        with patch.object(Channel, "read", lambda ch:self.candidate(ch.provider, "v0.4.0" if ch.provider=="Gitee" else "v0.4.1")):
            result=self.up.check()
        self.assertEqual((result["state"],result["provider"]), ("available","GitHub"))
        with patch.object(Channel, "read", lambda ch:self.candidate(ch.provider, digest="0"*64 if ch.provider=="Gitee" else None)):
            conflict=self.up.check()
        self.assertEqual(conflict["state"], "error")
        self.assertIsNone(conflict["candidate"])
        with self.assertRaises(ValueError):
            self.up.install(result["candidate"]["token"])
        with patch.object(Channel, "read", lambda ch:self.candidate(ch.provider, "v0.3.0")):
            lower=self.up.check()
        self.assertEqual(lower["state"], "ahead")
        with self.assertRaises(ValueError):
            self.up.install(lower["candidate"]["token"])

    def test_slow_or_failed_source_does_not_hide_the_only_reachable_update(self):
        self.dual_channels()
        gate = threading.Event()
        def read(channel):
            if channel.provider == "GitHub":
                gate.wait(3)
                raise TimeoutError("test unreachable")
            return self.candidate(channel.provider)
        try:
            with patch.object(Channel,"read",read), patch("launcher.online_updates.MIRROR_GRACE",.07):
                start = time.monotonic()
                result = self.up.check()
                self.assertLess(time.monotonic()-start, 1.5)
        finally:
            gate.set()
        self.assertEqual((result["state"],result["provider"]), ("available","Gitee"))

    def test_download_fails_over_even_after_a_corrupt_binary_and_only_after_confirmation(self):
        self.dual_channels()
        visited=[]
        payload=self.builds["0.4.1"]
        def open_binary(channel, url, accept):
            self.assertTrue(url.endswith(ASSET_NAME))
            self.assertEqual(accept,"application/octet-stream")
            visited.append(channel.provider)
            return io.BytesIO(b"wrong payload" if len(visited)==1 else payload)
        with patch.object(Channel,"read",lambda ch:self.candidate(ch.provider)), patch.object(Channel,"open",open_binary):
            offer=self.up.check()
            self.assertEqual(visited,[])
            state=self.up.install(offer["candidate"]["token"])
        self.assertEqual(state["state"],"applying")
        self.assertEqual(state["provider"],visited[-1])
        self.assertEqual(sorted(visited),["GitHub","Gitee"])
        self.assertEqual(len(self.jobs),1)
        self.assertTrue(apply_single(self.local,self.entry,self.jobs[0][2][-1],wait=lambda _:None,timeout=3))
        self.assertEqual(self.entry.read_bytes(),payload)
        self.assertEqual(self.player_saves.read_bytes(),b"player save")

    def test_download_switches_from_byte_trickles_to_a_verified_alternate(self):
        self.dual_channels()
        visited=[]
        class Trickle(io.BytesIO):
            def read1(self, count):
                if self.tell()>0: raise AssertionError("stalled mirror was still being read")
                time.sleep(.04)
                return self.read(1)
        def open_binary(channel,url,accept):
            visited.append(channel.provider)
            data=self.builds["0.4.1"]
            return Trickle(data) if len(visited)==1 else io.BytesIO(data)
        with patch.object(Channel,"read",lambda ch:self.candidate(ch.provider)), patch.object(Channel,"open",open_binary), \
             patch("launcher.online_updates.SLOW_TRANSFER_WINDOW",.01):
            offer=self.up.check()
            self.assertEqual(self.up.install(offer["candidate"]["token"])["state"],"applying")
        self.assertEqual(sorted(visited),["GitHub","Gitee"])

    def test_github_rest_quota_uses_anonymous_website_tag_and_relative_feed(self):
        chan=Channel("https://api.github.com/repos/publisher/club/releases/latest")
        folder="https://github.com/publisher/club/releases/download/v0.4.1/"
        metadata = self.release()
        data = dict(metadata,asset=dict(metadata["asset"],url=ASSET_NAME))
        paths=[]
        def read_json(url,**options):
            paths.append(url)
            if url==chan.address:
                raise HTTPError(url,403,"quota",{},None)
            options["on_redirect"](folder+"release.json")
            options["on_redirect"]("https://release-assets.githubusercontent.com/a/release.json")
            return data
        with patch.object(chan,"json",side_effect=read_json):
            self.assertEqual(chan.read()["url"],folder+ASSET_NAME)
            self.assertEqual(paths,[chan.address,"https://github.com/publisher/club/releases/latest/download/release.json"])
            data["asset"]["url"]="other.exe"
            with self.assertRaisesRegex(ValueError,"启动器"):chan.read()
            data["version"]="v0.5.0"
            with self.assertRaisesRegex(ValueError,"标签"):chan.read()

