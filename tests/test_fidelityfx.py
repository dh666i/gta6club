import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from launcher import fidelityfx as fsr
from launcher.paths import Paths
from launcher.runtime import Runtime, TITLE_EXE


class Response(io.BytesIO):
    def __init__(self, data, status=200, content_range=None):
        super().__init__(data)
        self.status = status
        self.headers = {}
        if content_range is not None:
            self.headers["Content-Range"] = content_range


class FidelityFXTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.paths = Paths(base/"data", base/"app", base/"user")
        self.contents = {name: (name.encode("ascii")+b"-fixture")*212 for name in fsr.FILES}
        self.specs = {name: (len(data), hashlib.sha256(data).hexdigest()) for name,data in self.contents.items()}
        self.patcher = patch.object(fsr, "FILES", self.specs)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.requests = []
        self.sdk = fsr.FidelityFX(self.paths, fetch=self.respond)

    def respond(self, name, offset):
        self.requests.append((name,offset))
        buf = self.contents[name]
        return (Response(buf[offset:], 206, f"bytes {offset}-{len(buf)-1}/{len(buf)}")
                if offset else Response(buf))

    def verify_installed(self):
        for name,content in self.contents.items():
            self.assertEqual((self.sdk.root/name).read_bytes(),content)

    def test_clean_status_does_not_create_paths_or_contact_vendor(self):
        status = self.sdk.status()
        self.assertFalse(status["ready"])
        self.assertEqual(status["downloadBytes"],sum(map(len,self.contents.values())))
        self.assertFalse(self.paths.local.exists())
        self.assertEqual(self.requests, [])

    def test_atomic_install_and_ready_noop(self):
        status = self.sdk.install()
        self.assertTrue(status["ready"] and status["upscalerReady"] and status["frameGenerationReady"])
        self.verify_installed()
        self.assertEqual({name for name, offset in self.requests if offset==0},set(self.contents))
        self.assertTrue(self.sdk.install()["ready"])
        self.assertEqual(len(self.requests),len(self.contents))
        self.assertFalse(self.sdk.partials.exists())

    def test_short_download_resumes_at_verified_offset(self):
        stopped = fsr.UPSCALER
        part = len(self.contents[stopped])//2
        self.sdk.fetch = lambda n,o: Response(self.contents[n][:part]) if n==stopped else self.respond(n,o)
        with self.assertRaisesRegex(ValueError,"下载未完成"):
            self.sdk.install()
        self.assertFalse(self.sdk.root.exists())
        self.assertGreaterEqual(self.sdk.status()["partialBytes"],part)
        self.requests.clear()
        self.sdk.fetch = self.respond
        self.assertTrue(self.sdk.install()["ready"])
        self.assertEqual(self.requests,[(stopped,part)])
        self.verify_installed()

    def test_server_ignores_range_and_hash_failure_never_publishes(self):
        self.sdk.partials.mkdir(parents=True)
        (self.sdk.partials/fsr.UPSCALER).write_bytes(self.contents[fsr.UPSCALER][:23])
        broken=fsr.FRAME_GENERATOR
        self.sdk.fetch=lambda n,o: Response(b"x"*len(self.contents[n]) if n==broken else self.contents[n])
        with self.assertRaisesRegex(ValueError,"校验"):
            self.sdk.install()
        self.assertFalse((self.sdk.partials/broken).exists())
        self.assertFalse(self.sdk.root.exists())
        self.sdk.fetch=self.respond
        self.sdk.install()
        self.verify_installed()

    def test_wrong_range_and_excess_bytes_rejected(self):
        self.sdk.partials.mkdir(parents=True)
        f=self.sdk.partials/fsr.LOADER
        data=self.contents[fsr.LOADER]
        f.write_bytes(data[:5])
        with self.assertRaisesRegex(ValueError,"断点"):
            fsr._download(lambda *_:Response(data[5:],206,f"bytes 4-{len(data)-1}/{len(data)}"),
                          fsr.LOADER,f,self.specs[fsr.LOADER])
        self.assertFalse(f.exists())
        with self.assertRaisesRegex(ValueError,"大小"):
            fsr._download(lambda *_:Response(data+b"x"),fsr.LOADER,f,self.specs[fsr.LOADER])
        self.assertFalse(self.sdk.root.exists())

    def test_parallel_ranges_match_server_offsets_and_stream_in_order(self):
        data = self.contents[fsr.UPSCALER]
        seen = []
        def serve(name, address):
            m = re.fullmatch(r"bytes=(\d+)-(\d+)", address)
            self.assertEqual(name, fsr.UPSCALER)
            start, end = map(int, m.groups())
            seen.append((start, end))
            # The result for the second range often arrives after a later one.
            if start == 23+127: time.sleep(.01)
            return Response(data[start:end+1], 206, f"bytes {start}-{end}/{len(data)}")
        with patch.object(fsr, "CHUNK", 127), patch.object(fsr, "_request", side_effect=serve):
            with fsr._PublisherStream(fsr.UPSCALER, 23) as response:
                self.assertEqual(response.status, 206)
                joined = b"".join(iter(lambda:response.read(51), b""))
        self.assertEqual(joined, data[23:])
        self.assertEqual(sorted(seen), [(i,min(len(data)-1,i+126)) for i in range(23,len(data),127)])

    def test_partial_download_ignores_range_when_server_replies_with_entire_file(self):
        data = self.contents[fsr.UPSCALER]
        with patch.object(fsr,"CHUNK",127), patch.object(fsr,"_request",return_value=Response(data)) as request:
            with fsr._PublisherStream(fsr.UPSCALER,16) as response:
                self.assertEqual(response.status,200)
                self.assertEqual(response.read(len(data)),data)
            request.assert_called_once()

    def test_failed_publish_rolls_back_existing_directory_and_reuses_verified_files(self):
        self.sdk.root.mkdir(parents=True)
        (self.sdk.root/'personal.txt').write_text('retain me',encoding='utf8')
        original=Path.rename
        def locked(src,dest):
            if src==self.sdk.partials:
                raise PermissionError('fixture busy')
            return original(src,dest)
        with patch.object(Path,"rename",locked),self.assertRaises(PermissionError):
            self.sdk.install()
        self.assertEqual((self.sdk.root/'personal.txt').read_text(),'retain me')
        self.assertFalse(self.sdk.status()['ready'])
        self.requests.clear()
        self.assertTrue(self.sdk.install()['ready'])
        self.assertEqual(self.requests, [])

    def test_import_preserves_an_unrelated_file_and_uses_no_network(self):
        self.sdk.root.mkdir(parents=True)
        (self.sdk.root/'readme-custom').write_bytes(b'my note')
        folder=self.paths.local/'local package'
        folder.mkdir()
        for name,data in self.contents.items():(folder/name).write_bytes(data)
        (folder/'extraneous.dll').write_bytes(b'not allowed')
        self.assertTrue(self.sdk.import_from(folder)["ready"])
        self.verify_installed()
        self.assertEqual(set(self.contents),{p.name for p in self.sdk.root.iterdir()})
        self.assertEqual(next(self.sdk.parent.glob('old-*/readme-custom')).read_bytes(),b'my note')
        self.assertEqual(self.requests,[])

    def test_incomplete_folder_does_not_disturb_a_valid_install(self):
        self.sdk.install()
        missing=self.paths.local/'incomplete'
        missing.mkdir()
        with self.assertRaisesRegex(ValueError,"缺少"):
            self.sdk.import_from(missing)
        self.verify_installed()

    def _make_runtime(self, graphics):
        p=self.paths
        game=p.local/'game fixture'
        game.mkdir(parents=True)
        (game/TITLE_EXE).write_bytes(b'not executable')
        (game/'MicrosoftGame.config').write_text('<Game><TitleId>7952987A</TitleId></Game>',encoding='utf8')
        p.storage.mkdir(parents=True,exist_ok=True)
        p.config_json.write_text(json.dumps({'game_dir':str(game),'cheat_menu_enabled':False}),encoding='utf8')
        p.settings_json.parent.mkdir(parents=True, exist_ok=True)
        p.settings_json.write_text(json.dumps(graphics),encoding='utf8')
        p.controls.write_text('MoveUp = W\n[scene.car]\nDriverHorn = H\n',encoding='utf8')
        rt=Runtime(p); rt.root.mkdir(parents=True,exist_ok=True); files={}
        for name,data in {'bin/larp.exe':b'fake-core','bin/D3D12/D3D12Core.dll':b'fake-d3d',
                          'controls.default.ini':p.controls.read_bytes()}.items():
            part=rt.root/name;part.parent.mkdir(parents=True,exist_ok=True);part.write_bytes(data)
            files[name]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
        (rt.root/'manifest.json').write_text(json.dumps({'files':files}),encoding='utf8')
        return rt

    def test_fresh_single_file_profile_starts_native_without_extra_libraries(self):
        rt=self._make_runtime({})
        g=self.paths.settings_json.read_bytes()
        self.assertTrue(rt.info()['ready'])
        opts=rt.plan()['envOverrides']
        self.assertEqual((opts['LARP_UPSCALER'],opts['LARP_FRAME_GENERATION']),('off','off'))
        self.assertFalse(any(s in opts for s in ('LARP_FSR_PATH','LARP_DLSS_PATH')))
        self.assertEqual(self.paths.settings_json.read_bytes(),g)
        self.assertFalse(self.sdk.root.exists())

    def test_requested_fsr_resumes_on_demand_native_override_keeps_preferences(self):
        rt=self._make_runtime({'upscaler':'fsr','frame_generation':'2x','frame_generator':'fsr'})
        g=self.paths.settings_json.read_bytes()
        s=rt.info()
        self.assertTrue(s['nativeReady'])
        self.assertFalse(s['ready'])
        self.assertEqual(s['missingGraphics'],['fsr'])
        with self.assertRaisesRegex(ValueError,'AMD FSR'):rt.launch()
        self.assertEqual(rt.plan(native=True)['envOverrides']['LARP_FRAME_GENERATION'],'off')
        self.sdk.install()
        self.assertTrue(rt.info()['ready'])
        env=rt.plan()['envOverrides']
        self.assertEqual((env['LARP_FSR_PATH'],env['LARP_UPSCALER'],env['LARP_FRAME_GENERATION']),
                         (str(self.sdk.root),'fsr','2x'))
        self.assertEqual(self.paths.settings_json.read_bytes(),g)

    def test_native_launch_reaches_a_real_non_game_fixture_and_never_changes_selected_rtx_profile(self):
        rt=self._make_runtime({'upscaler':'dlss','frame_generation':'4x','frame_generator':'dlss','reflex':'boost'})
        before=self.paths.settings_json.read_bytes()
        self.assertTrue(rt.info()['nativeReady'])
        self.assertFalse(rt.info()['ready'])
        self.assertEqual(rt.info()['missingGraphics'],['dlss'])
        real_popen=subprocess.Popen
        probe=self.paths.local/'child.py'
        probe.write_text("import os,json\nprint(json.dumps([os.environ.get(k) for k in ('LARP_UPSCALER','LARP_FRAME_GENERATION','LARP_REFLEX')]))",encoding='utf8')
        def fake(args,**kwargs):
            self.assertEqual(args[0],str(rt.exe))
            return real_popen([sys.executable,str(probe)],**kwargs)
        with patch('launcher.runtime.subprocess.Popen',side_effect=fake):
            job=rt.launch_native()
            for _ in range(150):
                if rt.session_file.exists() and json.loads(rt.session_file.read_bytes()).get('status')=='completed':
                    break
                time.sleep(.025)
        self.assertEqual(json.loads(Path(job['log']).read_bytes()),['off','off','off'])
        self.assertEqual(before,self.paths.settings_json.read_bytes())
        self.assertFalse(self.sdk.root.exists())

