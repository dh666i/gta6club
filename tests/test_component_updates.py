import base64
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from nacl.signing import SigningKey

from launcher import component_sources as sources, component_store as store
from launcher import mods, worldsmith
from launcher.component_updates import ComponentUpdates
from launcher.offline_pack import OfflinePacks
from launcher.paths import Paths, atomic_bytes, update_json
from launcher.runtime import Runtime


def binary(marker, dll=True):
    head = bytearray(256)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 60, 128)
    head[128:134] = b"PE\0\0\x64\x86"
    struct.pack_into("<HH", head, 150, 0x2002 if dll else 2, 0x20b)
    return bytes(head) + marker.encode("ascii")


def spec(data):
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class ComponentUpdatesTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.paths = Paths.for_user(self.root / "app", self.root / "profile")
        self.manager = ComponentUpdates(self.paths)
        engine = self.paths.bundle / "runtime/Larp"
        self.original = binary("trainer")
        larp = binary("larp", False)
        files = {"bundled-mods/ghst-trainer.dll":self.original, "bin/larp.exe":larp,
                 "bin/D3D12/D3D12Core.dll":binary("d3d")}
        for name, data in files.items():
            atomic_bytes(engine/name, data)
        manifest = dict(coreVersion="v1.2.0", trainerVersion="v0.5.3", files={n:spec(d) for n,d in files.items()})
        atomic_bytes(engine/"manifest.json", store.canonical(manifest))

    def test_pause_blocks_progress_and_stale_controls_cannot_pause_the_next_transfer(self):
        import threading
        manager = self.manager
        manager.begin_job("larp", "install")
        manager._progress(state="downloading", size=100, received=20)
        attempt = manager.job["attempt"]
        manager.pause(attempt, True)
        worker = threading.Thread(target=manager._progress, kwargs={"received": 60}, daemon=True)
        worker.start()
        try:
            worker.join(0.05)
            self.assertTrue(worker.is_alive())
            self.assertEqual(manager.transfer_status()["current"]["received"], 20)
        finally:
            manager.pause(attempt, False)
        worker.join(2)
        self.assertEqual(manager.job["received"], 60)
        manager._progress(state="error", message="interrupted")
        manager.begin_job("larp", "install")
        manager._progress(state="downloading", size=100)
        self.assertRaises(ValueError, manager.pause, attempt, True)
        self.assertFalse(manager.job["paused"])
        self.assertEqual(manager.transfer_status()["history"][0]["message"], "interrupted")

    def run_action(self, ident, action, path=None, token=None, success=True):
        self.manager._run(ident, action, token, path)
        self.assertEqual(self.manager.job["state"], "done" if success else "error", self.manager.job)

    def archive(self, name, files):
        path = self.root/name
        with ZipFile(path, "w") as z:
            for relative, data in files.items():
                z.writestr(relative, data)
        return path

    def launcher_only(self):
        runtime = self.paths.bundle / "runtime/Larp"
        for name in ("bin/larp.exe", "bin/D3D12/D3D12Core.dll", "bundled-mods/ghst-trainer.dll"):
            (runtime / name).unlink()
        atomic_bytes(self.paths.bundle / "component-defaults.json", b"[]")
        return runtime

    def test_amd_component_page_and_import_only_offer_matching_graphics(self):
        with patch.object(Paths, "selected_larp_variant", "amd"), patch.object(Paths, "offers_vodka", False):
            ids = {row["id"] for row in self.manager.status()["items"]}
            self.assertTrue({"larp-amd", "fsr", "ghst"} <= ids)
            self.assertTrue(ids.isdisjoint({"larp", "vodka", "dlss", "streamline", "xess-cuda"}))
            offline = OfflinePacks(self.manager)
            self.assertFalse(offline._reason("fsr"))
            for ident in ("dlss", "streamline", "xess-cuda", "dlss5"):
                self.assertIn("NVIDIA", offline._reason(ident))

    def test_retired_components_are_not_offered_or_importable(self):
        retired = {"darner", "kelvaroq", "teneight"}
        with patch("launcher.kelvaroq_package.installed_releases") as scan:
            self.assertTrue(retired.isdisjoint(r["id"] for r in self.manager.status()["items"]))
            scan.assert_not_called()
        packs = OfflinePacks(self.manager)
        self.assertTrue(retired.isdisjoint(r["id"] for r in packs.available()))
        for ident in retired:
            with self.subTest(ident=ident):
                self.assertRaises(ValueError, self.manager.offer, ident)
                self.assertRaises(ValueError, self.manager.select_installed_engine, ident, store.BASE)
                self.assertRaises(ValueError, packs.export, self.root / "old.clubpack", [ident])
                for action in ("import", "install", "rollback", "restore"):
                    self.assertRaises(ValueError, self.manager.start, ident, action)

    def test_signed_latest_engine_offers_ignore_previous_track_preferences(self):
        folder = Path(sources.__file__).parent
        for name in (sources.CATALOG_NAME, "component-defaults.json"):
            atomic_bytes(self.paths.bundle / name, (folder / name).read_bytes())
        update_json(self.paths.bundle / "release-channel.json", {"url": "https://cnb.cool/team/club/-/releases/latest"})
        signed = json.loads((folder / sources.CATALOG_NAME).read_bytes())
        rows = sources.signed_catalog(signed)
        signed["signed"]["components"][-1]["size"] += 1
        self.assertRaises(ValueError, sources.signed_catalog, signed)
        for ident, minimum in (("vodka","v0.9.0"), ("larp","v1.4-rc.3"), ("larp-amd","v1.4-rc.3")):
            latest = max((r for r in rows if r["id"] == ident and r["channel"] == "official" and not r.get("hold")),
                         key=lambda r: sources.key(ident, r["version"]))["version"]
            self.assertGreaterEqual(sources.key(ident, latest), sources.key(ident, minimum))
            for track in (None, "stable", "preview"):
                state = {} if track is None else {"larpTrack":track, "vodkaTrack":track}
                with self.subTest(ident=ident, track=track), patch.object(Paths, "offers_vodka", True), \
                     patch.object(Paths, "selected_larp_variant", "amd" if ident == "larp-amd" else "nvidia"):
                    store.save_choices(self.paths, state)
                    status = self.manager.status()
                    self.assertFalse({"larpTrack", "vodkaTrack"} & status.keys())
                    self.assertEqual(self.manager.offer(ident)["candidate"]["version"], latest)
                    self.assertEqual(store.choices(self.paths), state)

    def test_latest_engine_includes_test_builds_without_downgrades_or_skipping_holds(self):
        for ident, prefix in (("vodka","v0.9.0"),("larp","v1.6.0"),("larp-amd","v1.6.0")):
            row = dict(id=ident, version=prefix+"-rc.4", origin="publisher", channel="official", revision=0,
                       size=200, asset="rc.zip", sha256="a"*64)
            def offer(installed, *records):
                state = {"vodkaTrack":"stable", "larpTrack":"stable", "items":{ident:{"active":"old"}}}
                with patch.object(store, "entry", return_value=dict(row, version=installed)), \
                     patch.object(self.manager, "_managed_ready", return_value=True):
                    return self.manager._build_row(ident, None, state, {"records":records})
            with self.subTest(ident=ident):
                old = "v0.8.1" if ident == "vodka" else "v1.3.1"
                for kind in ("alpha.1","beta.1","rc.1"):
                    result = offer(old, dict(row, version=old), dict(row, version=prefix+"-"+kind))
                    self.assertEqual(result["versionState"], "update")
                    self.assertEqual(result["candidate"]["version"], prefix+"-"+kind)
                self.assertEqual(offer(old, row, dict(row,version=prefix+"-rc.10"))["candidate"]["version"], prefix+"-rc.10")
                self.assertEqual(offer(row["version"], row, dict(row,version=prefix))["candidate"]["version"], prefix)
                self.assertIsNone(offer(row["version"], row)["candidate"])
                self.assertIsNone(offer(prefix, row)["candidate"])
                self.assertIsNone(offer(old, row, dict(row,hold="暂停"))["candidate"])
                self.assertIsNone(offer(old, dict(row,version="invalid"))["candidate"])

    def test_previous_offer_cannot_install_after_newer_rc_arrives(self):
        self.launcher_only()
        row = dict(id="vodka", version="v0.9.0-rc.4", origin="publisher", channel="official", revision=0,
                   size=200, asset="rc.zip", sha256="a"*64)
        update_json(self.manager.cache, {"records":[row, dict(row, version="v0.9.0-rc.5")]})
        with patch.object(Paths, "offers_vodka", True), \
             patch("launcher.component_updates._route_payload", side_effect=AssertionError("stale download")):
            with self.assertRaisesRegex(ValueError, "版本已经变化"):
                self.manager.start("vodka", "install", token=sources.fingerprint(row), wait=True)
        self.assertIsNone(store.active(self.paths, "vodka"))

    def test_radeon_vodka_visible_with_new_signed_package_and_old_cache(self):
        folder = Path(__file__).resolve().parents[1] / "launcher"
        atomic_bytes(self.paths.bundle / "components.json", (folder / "components.json").read_bytes())
        atomic_bytes(self.paths.bundle / "component-defaults.json", (folder / "component-defaults.json").read_bytes())
        update_json(self.paths.bundle / "release-channel.json", {"url": "https://cnb.cool/team/club/-/releases/latest"})
        old = [r for r in sources.signed_catalog(json.loads((folder / "components.json").read_bytes()))
               if r["id"] == "vodka" and r["version"] in ("v0.7.0", "v0.7.7")]
        update_json(self.manager.cache, {"records": old})
        with patch.object(Paths, "selected_larp_variant", "amd"), patch.object(Paths, "offers_vodka", True):
            status = {row["id"]: row for row in self.manager.status()["items"]}
            self.assertTrue({"larp-amd", "fsr", "vodka"} <= status.keys())
            self.assertFalse({"dlss", "streamline", "xess-cuda", "larp"} & status.keys())
            candidate = status["vodka"]["candidate"]
            self.assertEqual(candidate["origin"], "publisher")
            self.assertGreaterEqual(sources.key("vodka", candidate["version"]), sources.key("vodka", "v0.8.1"))
            self.assertEqual(Runtime(self.paths)._engine("vodka")["variant"], "amd")
            offline = OfflinePacks(self.manager)
            self.assertTrue(offline._reason("vodka", "v0.7.0"))
            self.assertFalse(offline._reason("vodka", "v0.8.1"))

    def test_amd_offline_pack_accepts_only_the_matching_shared_release_tag(self):
        from launcher.offline_pack import FORMAT, _asset
        ident = "larp-amd"
        self.launcher_only()
        offline = OfflinePacks(self.manager)
        def prepare(build, version):
            data = self.archive("runtime.zip", {
                "Larp/BUILD.txt": build.encode("ascii"),
                "Larp/bin/larp.exe": binary("runtime", False),
                "Larp/bin/D3D12/D3D12Core.dll": binary("d3d"),
            }).read_bytes()
            row = dict(id=ident, version=version, **spec(data))
            pack = self.archive("amd.clubpack", {
                _asset(ident): data, "manifest.json": store.canonical(dict(format=FORMAT, items=[row]))})
            return offline.inspect(pack)["ticket"]
        with patch.object(Paths, "selected_larp_variant", "amd"):
            build = "LarpCity v1.4-amd-rc.3 - Windows AMD (FULL) [Test]"
            for wrong in ("v1.4-rc.2", "v1.4", "v1.5-rc.3"):
                with self.assertRaisesRegex(ValueError, "版本与发行文件不一致"):
                    offline.install(prepare(build, wrong), [ident])
            with self.assertRaisesRegex(ValueError, "版本或显卡"):
                offline.install(prepare("LarpCity v1.4-rc.3 - Windows NVIDIA", "v1.4-rc.3"), [ident])
            self.assertIsNone(store.active(self.paths, ident))
            offline.install(prepare(build, "v1.4-rc.3"), [ident])
            self.assertEqual(store.active(self.paths, ident)["version"], "v1.4-rc.3")
            self.assertEqual(store.active(self.paths, ident)["origin"], "local")

    def test_old_offline_pack_keeps_only_supported_items(self):
        from launcher.offline_pack import _asset
        path, target, receiver = self.share_components()
        with ZipFile(path) as archive:
            files = {n: archive.read(n) for n in archive.namelist()}
        body = json.loads(files.pop("manifest.json"))
        for ident in ("darner", "kelvaroq", "teneight"):
            raw = ident.encode()
            files[_asset(ident)] = raw
            body["items"].append(dict(id=ident, version="v1", **spec(raw)))
        self.archive(path.name, dict(files, **{"manifest.json":store.canonical(body)}))
        preview = receiver.inspect(path)
        self.assertEqual({i["id"] for i in preview["items"]}, {"ghst", "larp"})
        self.assertRaises(ValueError, receiver.install, preview["ticket"], ["darner"])
        self.assertFalse(store.choices(target))


    def share_components(self):
        source = self.paths.bundle / "runtime/Larp"
        manifest = json.loads((source / "manifest.json").read_bytes())
        for name, data in {"BUILD.txt": b"LarpCity v1.2.0 - Windows NVIDIA FULL",
                           "bin/controls.ini": b"sender-only-keys"}.items():
            atomic_bytes(source / name, data)
            manifest["files"][name] = spec(data)
        atomic_bytes(source / "manifest.json", store.canonical(manifest))
        offered = OfflinePacks(self.manager)
        self.assertTrue({"ghst", "larp"} <= {r["id"] for r in offered.available()})
        pack = self.root / "share.clubpack"
        offered.export(pack, ["ghst", "larp"])
        recipient = Paths.for_user(self.root / "receiver-app", self.root / "receiver-profile")
        atomic_bytes(recipient.bundle / "runtime/Larp/manifest.json", store.canonical(manifest))
        atomic_bytes(recipient.bundle / "component-defaults.json", b"[]")
        atomic_bytes(recipient.controls, b"recipient-keys")
        return pack, recipient, OfflinePacks(ComponentUpdates(recipient))

    def test_offline_share_subset_and_repeat_keep_the_receivers_controls(self):
        import io
        from launcher.offline_pack import _asset
        path, target, receiver = self.share_components()
        with ZipFile(path) as outer, ZipFile(io.BytesIO(outer.read(_asset("larp")))) as core:
            self.assertNotIn("Larp/bin/controls.ini", core.namelist())
            self.assertIn("Larp/BUILD.txt", core.namelist())
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")):
            preview = receiver.inspect(path)
            self.assertEqual([(x["id"], x["version"]) for x in preview["items"]], [("ghst","v0.5.3"),("larp","v1.2.0")])
            ticket = preview["ticket"]
            with self.assertRaises(ValueError):
                receiver.install("stale", ["ghst"])
            receiver.install(ticket, ["ghst"])
            self.assertIsNone(store.active(target, "larp"))
            self.assertEqual(store.active(target,"ghst")["channel"], "enhanced")
            receiver.install(ticket, ["ghst","larp"])
            selection = store.choices(target)
            receiver.install(ticket, ["larp","ghst"])
            self.assertEqual(store.choices(target), selection)
        self.assertEqual(store.active(target, "larp")["channel"], "enhanced")
        self.assertEqual(target.controls.read_bytes(), b"recipient-keys")

    def test_offline_share_validates_all_selections_before_applying_any(self):
        from launcher.offline_pack import _asset
        path, target, receiver = self.share_components()
        preview = receiver.inspect(path)
        with ZipFile(path) as archive:
            files = {n:archive.read(n) for n in archive.namelist()}
        release = _asset("larp")
        original = files[release]
        files[release] = bytes([original[0] ^ 1]) + original[1:]
        self.archive(path.name, files)
        with self.assertRaisesRegex(ValueError, "校验"):
            receiver.install(preview["ticket"], ["ghst", "larp"])
        self.assertFalse(store.choices(target))
        files[release] = original
        body = json.loads(files["manifest.json"])
        body["items"].append(body["items"][0])
        self.archive(path.name, dict(files, **{"manifest.json":store.canonical(body)}))
        with self.assertRaisesRegex(ValueError, "重复"):
            receiver.inspect(path)
        self.archive(path.name, dict(files, **{"../settings.ini": b"unexpected"}))
        with self.assertRaisesRegex(ValueError, "路径"):
            receiver.inspect(path)

    def test_previous_ghst_without_the_engine_is_ready_and_can_be_enabled_offline(self):
        self.launcher_only()
        dll = self.paths.local / "app/0.5.6-0123456789abcdef/runtime/Larp/bundled-mods/ghst-trainer.dll"
        atomic_bytes(dll, self.original)
        client = mods.Mods(self.paths)
        self.assertTrue(client.trainer_ready())
        self.assertTrue(self.manager._base_ready("ghst"))
        client._toggle_trainer(True)
        self.assertEqual((client.active / dll.name).read_bytes(), self.original)

    def test_worldsmith_review_survives_old_catalogs_and_ends_with_a_new_signed_gitee_listing(self):
        self.launcher_only()
        row = dict(id="worldsmith", version="v2026.12.10.3", origin="publisher", channel="official",
                   revision=0, asset="worldsmith.dll", size=13839360,
                   sha256="dcd66d6e644023beee303610eb5ed4cc6d1c9e128e950b3e1ced7465ff53aa55")
        atomic_bytes(self.paths.component_defaults, store.canonical([dict(row, origin="author")]))
        atomic_bytes(self.manager.cache, store.canonical({"records":[row]}))
        self.assertEqual(self.manager.download_issue("worldsmith"), sources.REVIEW_MESSAGE)
        self.assertFalse(self.manager._catalog()["records"])
        def signed_rows(_):
            return [row.copy()]
        for host, provider in (("https://api.github.com/repos/test/club","GitHub"),
                               ("https://gitee.com/api/v5/repos/test/club","Gitee")):
            channel = sources.Channel(host + "/releases/latest")
            with patch.object(channel,"json",return_value={"type":"file","encoding":"base64","content":"e30="}), \
                    patch.object(sources,"extension_records",side_effect=signed_rows):
                records = sources._extension_catalog(channel)
            atomic_bytes(self.manager.cache,store.canonical({"records":records}))
            if provider == "GitHub":
                self.assertEqual(self.manager.download_issue("worldsmith"),sources.REVIEW_MESSAGE)
            else:
                self.assertIsNone(self.manager.download_issue("worldsmith"))
                self.assertEqual(self.manager.offer("worldsmith")["candidate"]["version"],row["version"])
        replacement = dict(row, version="v2026.12.12", sha256="f"*64)
        atomic_bytes(self.manager.cache,store.canonical({"records":[replacement]}))
        self.assertIsNone(self.manager.download_issue("worldsmith"))
        self.assertEqual(self.manager.offer("worldsmith")["candidate"]["version"],replacement["version"])

    def test_signed_cuda_revisions_install_offline_and_rollback_keeps_player_settings(self):
        from launcher import xess_cuda
        ordered = ["0.4.3", "0.4.3-bugfix2", "0.4.3-bugfix10", "0.4.4"]
        self.assertEqual(sorted(ordered, key=lambda v:sources.key("xess-cuda", v)), ordered)
        self.launcher_only()
        for revision in (1, 2):
            version = "0.4." + str(revision)
            parts = {n: binary(str(revision)) if n.endswith(".dll") else b"license" for n in xess_cuda.FILES}
            archive = self.archive("cuda-r" + str(revision) + ".zip", parts)
            row = dict(id="xess-cuda", version=version, origin="publisher", channel="official", revision=revision,
                       asset=archive.name, size=archive.stat().st_size, sha256=store.hash_file(archive))
            atomic_bytes(self.manager.cache, store.canonical({"records":[row]}))
            self.run_action("xess-cuda", "import", path=archive)
            self.assertEqual(xess_cuda.item(self.paths, ("larp", "nvidia"))["version"], version)
            xess_cuda.install(self.paths)
            if revision == 1:
                atomic_bytes(xess_cuda.root(self.paths) / "dlssg_sm86.ini", b"[Player]\r\nKeep=Yes\r\n")
                update_json(xess_cuda.prefs(self.paths), {"multiplier":"4x", "enabled":True})
            xess_cuda.configure(self.paths, "4x")
            ini = xess_cuda._Ini((xess_cuda.root(self.paths) / "dlssg_sm86.ini").read_bytes()).values()
            self.assertEqual((ini["player","keep"], ini["framegeneration","maxgeneratedframes"]), ("Yes", "3"))
            self.assertNotIn("dlssg_sm86.ini", store.active(self.paths, "xess-cuda")["files"])
        self.run_action("xess-cuda", "rollback")
        self.assertEqual(xess_cuda.item(self.paths, ("larp","nvidia"))["version"], "0.4.1")
        self.assertEqual((xess_cuda.root(self.paths) / "version.dll").read_bytes(), binary("1"))

    def test_gitee_then_signed_cdn_then_github_and_cached_newer_catalog(self):
        import io
        from launcher.component_updates import _route_payload
        self.launcher_only()
        row = dict(id="ghst", version="v0.7.0", origin="publisher", channel="enhanced", revision=2,
                   asset="ghst-r2.dll", size=5, sha256=hashlib.sha256(b"hello").hexdigest(),
                   mirrors=["https://test.example.org/club/"])
        atomic_bytes(self.manager.cache, store.canonical({"records": [row]}))
        with patch.object(sources, "lookup", return_value=([], {"Gitee/"+sources.EXTENSION_INDEX:"timeout"}, ["Gitee"])):
            self.manager._check()
        self.assertEqual(self.manager.offer("ghst")["candidate"]["version"], row["version"])
        channels = [sources.Channel("https://api.github.com/repos/test/club/releases/latest"),
                    sources.Channel("https://gitee.com/api/v5/repos/test/club/releases/latest")]
        tried = []
        def open_route(channel, url, *args, **kwargs):
            tried.append(channel.provider)
            if channel.provider != "GitHub":
                raise OSError("test offline")
            return io.BytesIO(b"hello")
        with patch.object(sources, "publishers", return_value=channels), patch.object(sources.Channel, "open", open_route):
            payload = _route_payload(row, self.paths, self.root, lambda *_: None, ["GitHub"])
        self.assertEqual(payload.read_bytes(), b"hello")
        self.assertEqual(tried, ["Gitee","test.example.org","GitHub"])

    def test_github_alternate_download_matches_release_tag_filename_size_and_digest(self):
        import io
        from launcher.component_updates import _route_payload
        row = dict(id="ghst", version="v0.7.0", origin="publisher", channel="enhanced",
                   revision=1, asset="ghst.dll", size=4, sha256=hashlib.sha256(b"data").hexdigest())
        c = sources.Channel("https://api.github.com/repos/test/club/releases/latest")
        asset = dict(id=37, name=row["asset"], size=row["size"], digest="sha256:" + row["sha256"])
        release = dict(tag_name="components", assets=[asset])
        def open_file(channel, url, *args, **kwargs):
            if url.endswith("/releases/assets/37"):
                return io.BytesIO(b"data")
            raise OSError("unreachable release link")
        with patch.object(sources, "publishers", return_value=[c]), patch.object(sources.Channel, "open", open_file), \
                patch.object(sources.Channel, "json", return_value=release):
            self.assertEqual(_route_payload(row, self.paths, self.root, lambda *_:None, []).read_bytes(), b"data")
            asset["digest"] = "sha256:" + "0"*64
            with self.assertRaises(ValueError):
                sources.github_asset_api(c, row)

    def test_vodka_official_import_update_and_rollback_keep_the_player_files(self):
        self.launcher_only()
        def package(version, shaders=True):
            files = {"vodka.exe": binary(version, False), "D3D12/D3D12Core.dll": binary("sdk"),
                     "vodka-launcher.exe": binary("upstream GUI", False), "LICENSE": b"license"}
            if shaders:
                files["shader-replace/fixture.dxil"] = version.encode()
            path = self.archive(version + ".zip", files)
            release = dict(tag_name=version, assets=[dict(name="vodka-win64.zip", size=path.stat().st_size,
                                                          digest="sha256:" + store.hash_file(path))])
            return path, release
        first, tag = package("v0.4.15")
        second, tag2 = package("v0.4.16")
        bad, tag3 = package("v0.4.17", shaders=False)
        seed = sources._official("vodka", [tag, dict(tag3, draft=True)])
        self.assertEqual(seed["version"], "v0.4.15")
        atomic_bytes(self.paths.bundle / "component-defaults.json", store.canonical([seed]))
        with patch("launcher.gpu.supports_vodka", return_value=True):
            self.run_action("vodka", "import", first)
            current = store.active(self.paths, "vodka")
            self.assertEqual((current["root"] / "bin/shader-replace/fixture.dxil").read_bytes(), b"v0.4.15")
            self.assertNotIn("vodka-launcher.exe", current["files"])
            self.assertTrue(Runtime(self.paths)._engine("vodka")["ready"])
            player = self.paths.kernel / "vodka/bindings.ini"
            atomic_bytes(player, b"RB = G\n")
            self.run_action("vodka", "import", second, success=False)
            self.assertEqual(store.active(self.paths, "vodka")["token"], current["token"])
            latest = sources._official("vodka", [tag, dict(tag2, prerelease=True), dict(tag3, draft=True)])
            self.assertEqual(latest["version"], "v0.4.16")
            atomic_bytes(self.manager.cache, store.canonical({"records": [latest]}))
            with patch("launcher.component_updates._route_payload", return_value=second):
                self.run_action("vodka", "install", token=sources.fingerprint(latest))
            self.assertEqual(store.active(self.paths, "vodka")["version"], "v0.4.16")
            broken = sources._official("vodka", [tag3])
            atomic_bytes(self.manager.cache, store.canonical({"records": [broken]}))
            self.run_action("vodka", "import", bad, success=False)
            self.assertEqual(store.active(self.paths, "vodka")["version"], "v0.4.16")
            self.run_action("vodka", "rollback")
            self.assertEqual(store.active(self.paths, "vodka")["token"], current["token"])
            self.assertEqual(player.read_bytes(), b"RB = G\n")

    def test_empty_install_offers_author_with_consent_and_no_phantom_rollback(self):
        self.launcher_only()
        payload = self.root / "ghst-trainer.dll"
        atomic_bytes(payload, binary("author"))
        offered = dict(id="ghst", version="v0.5.2", asset=payload.name, size=payload.stat().st_size,
                       sha256=store.hash_file(payload), origin="author", channel="official", revision=0)
        atomic_bytes(self.paths.bundle / "component-defaults.json", store.canonical([offered]))
        with patch.object(self.manager, "check"):
            row = self.manager.offer("ghst")
        self.assertFalse(row["ready"])
        self.assertTrue(row["fallback"])
        self.assertEqual(row["candidate"], self.manager._build_row("ghst", "v0.5.3", {}, self.manager._catalog())["candidate"])
        token = row["candidate"]["token"]
        self.run_action("ghst", "install", token=token, success=False)
        self.assertIsNone(store.active(self.paths, "ghst"))
        with patch("launcher.component_updates._route_payload", return_value=payload):
            self.manager._run("ghst", "install", token, None, allow_official=True)
        self.assertEqual(self.manager.job["state"], "done", self.manager.job)
        row = self.manager.offer("ghst")
        self.assertTrue(row["ready"])
        self.assertFalse(row["rollback"] or row["restore"])
        fresh = dict(offered, version="v0.5.4", sha256="f"*64)
        enhanced = dict(offered, version="v0.5.1", channel="enhanced", origin="publisher", revision=1)
        atomic_bytes(self.manager.cache, store.canonical({"records":[fresh, enhanced]}))
        updated = self.manager.offer("ghst")
        self.assertFalse(updated["fallback"])
        self.assertEqual(updated["candidate"]["version"], "v0.5.4")
        enhanced["version"] = "v0.5.3"
        atomic_bytes(self.manager.cache, store.canonical({"records":[fresh, enhanced]}))
        self.assertEqual(self.manager.offer("ghst")["candidate"]["channel"], "enhanced")
        self.run_action("ghst", "rollback", success=False)
        self.assertTrue(mods.Mods(self.paths).trainer_ready())

    def test_old_cache_requires_verified_manifest_and_intact_engine(self):
        import shutil
        runtime = self.paths.bundle / "runtime/Larp"
        old = self.paths.local/"app/0.5.2-0123456789abcdef/runtime/Larp"
        shutil.copytree(runtime, old)
        self.launcher_only()
        self.assertEqual(store.compatible_larp(self.paths), old)
        self.assertTrue(Runtime(self.paths)._engine("larp")["ready"])
        self.assertTrue(self.manager._base_ready("ghst"))
        atomic_bytes(old/"bin/D3D12/D3D12Core.dll", binary("corruption"))
        self.assertFalse(self.manager._base_ready("larp"))
        self.assertEqual(store.compatible_larp(self.paths), runtime)

    def test_author_engine_supplies_matching_graphics_without_another_download(self):
        from launcher import fidelityfx, graphics_sdk
        self.launcher_only()
        data = {name:binary(name) for name in (*graphics_sdk.NGX, *fidelityfx.FILES)}
        files = {"Larp/BUILD.txt":"Larp v1.3.2 Windows NVIDIA", "Larp/bin/larp.exe":binary("core",False),
                 "Larp/bin/D3D12/D3D12Core.dll":binary("agility")}
        for name, content in data.items():
            folder = "dlss" if name in graphics_sdk.NGX else "fsr"
            files["Larp/bin/"+folder+"/"+name] = content
        self.run_action("larp", "import", self.archive("full.zip", files))
        def specs(names):
            return {n:(len(data[n]), spec(data[n])["sha256"]) for n in names}
        with patch.object(graphics_sdk, "NGX", specs(graphics_sdk.NGX)), patch.object(fidelityfx, "FILES", specs(fidelityfx.FILES)):
            for ident in ("dlss", "fsr"):
                self.assertTrue(self.manager.offer(ident)["ready"])
                self.assertIsNone(store.active(self.paths, ident))
            self.assertFalse(self.manager._base_ready("streamline"))

    def test_first_install_graphics_and_engine_have_no_missing_baseline_to_restore(self):
        from launcher import fidelityfx, graphics_sdk
        self.launcher_only()
        for ident, files in (
                ("dlss", {n:binary(n) for n in graphics_sdk.NGX}),
                ("streamline", {n:binary(n) for n in (*graphics_sdk.SL, *graphics_sdk.NGX)}),
                ("fsr", {n:binary(n) for n in fidelityfx.FILES})):
            self.run_action(ident, "import", self.archive(ident + ".zip", files))
            self.assertFalse(self.manager._base_ready(ident), ident)
            self.assertFalse(self.manager.offer(ident)["rollback"], ident)
        shader = "bin/shader-replace/0123456789abcdef.compute.dxil"
        for ident, label, version in (("larp","NVIDIA","v1.3.2"), ("larp-amd","AMD","v1.3.2-amd")):
            package = self.archive(ident+".zip", {"Larp/BUILD.txt": "Larp "+version+" Windows "+label,
                "Larp/bin/larp.exe":binary(ident,False), "Larp/bin/D3D12/D3D12Core.dll":binary("agility"),
                "Larp/"+shader:b"shader"})
            self.run_action(ident, "import", package)
            release = store.active(self.paths, ident)
            self.assertEqual((release["root"]/shader).read_bytes(), b"shader")
            self.assertFalse(self.manager.offer(ident)["rollback"])

    def test_signature_changed_payload_and_escaping_names(self):
        key = SigningKey.generate()
        def signed(name):
            body = dict(schema=1, components=[dict(id="larp", version="v1.3.1-rc.2", revision=1, size=10,
                asset=name, sha256="a"*64, channel="enhanced")])
            return dict(signed=body, signature=base64.b64encode(key.sign(store.canonical(body)).signature).decode())
        feed = signed("larp.zip")
        public = key.verify_key.encode().hex()
        self.assertEqual(sources.signed_catalog(feed, public)[0]["revision"], 1)
        feed["signed"]["components"][0]["size"] = 99
        with self.assertRaises(ValueError):
            sources.signed_catalog(feed, public)
        with self.assertRaises(ValueError):
            sources.signed_catalog(signed("../asset"), public)

    def test_channels_gpu_separation_source_only_and_no_automatic_downgrade(self):
        def release(tag, name):
            return dict(tag_name=tag, prerelease=True, assets=[dict(name=name, size=10, digest="sha256:"+"b"*64)])
        data = [release("v1.3.1-amd-rc.9","larp-v1.3.1-amd-rc.9-windows-amd-FULL.zip"),
                release("v1.3.1-rc.2","larp-v1.3.1-rc.2-windows-FULL.zip"),
                release("v2.1.0","larp-v2.1.0-windows-UPDATE.zip")]
        nv = sources._official("larp", data)
        self.assertEqual(nv["version"], "v1.3.1-rc.2")
        self.assertEqual(sources._official("larp-amd", data)["version"], "v1.3.1-amd-rc.9")
        self.assertIsNone(sources._official("ghst", [release("v9.0.0","source.zip")]))
        base = dict(records=[nv])
        for state in ({}, {"mode":"enhanced"}, {"mode":"official"}):
            with self.subTest(state=state):
                self.assertEqual(self.manager._build_row("larp","v1.2.0",state,base)["candidate"]["version"], nv["version"])
        ghst = dict(nv, id="ghst", version="v0.5.2")
        self.assertIsNone(self.manager._build_row("ghst","v0.5.3",{"mode":"official"},{"records":[ghst]})["candidate"])

    def test_larp_short_release_names_are_platform_specific_and_keep_author_tag(self):
        from launcher.components import _releases
        def release(tag, *names):
            return dict(tag_name=tag, prerelease=True, published_at="2026-12-14",
                        assets=[dict(name=n, size=10, digest="sha256:"+"a"*64) for n in names])
        tag = "v1.4-rc.1"
        nv = "larp-v1.4-rc.1-windows-FULL.zip"
        amd = "larp-v1.4-amd-rc.1-windows-amd-FULL.zip"
        releases = [release("v1.4.0-rc.1", "larp-v1.4.0-rc.1-windows-FULL.zip"),
                    release(tag, nv, amd), release("v1.5", "larp-v1.5-windows-UPDATE.zip")]
        for ident, expected, other in (("larp", nv, amd), ("larp-amd", amd, nv)):
            self.assertLess(sources.key(ident, "v1.3.1"), sources.key(ident, tag))
            self.assertLess(sources.key(ident, tag), sources.key(ident, "v1.4-rc.2"))
            self.assertLess(sources.key(ident, tag), sources.key(ident, "v1.4.0"))
            self.assertEqual(sources._asset_name(ident, tag), expected)
            author = sources._official(ident, releases)
            self.assertEqual((author["version"], author["asset"]), (tag, expected))
            self.assertIsNone(sources._official(ident, [release(tag, other)]))
            latest = _releases(releases[:2], ident, sources.REPOS[ident])
            self.assertEqual([r["version"] for r in latest], [tag])
            self.assertTrue(latest[0]["sourceUrl"].endswith("/tag/" + tag))
        legacy = "larp-v1.3.1-rc.2-amd-windows-amd-FULL.zip"
        self.assertEqual(sources._official("larp-amd", [release("v1.3.1-rc.2", legacy)])["asset"], legacy)
        self.assertIsNone(sources.key("larp", "v1.4-amd-rc.1"))
        self.assertIsNone(sources.key("ghst", tag))
        self.assertEqual(sources.key("larp-amd", "v1.4-amd-rc.1"), sources.key("larp", tag))

    def test_larp_catalog_alias_requires_known_bytes_and_does_not_modify_the_signature(self):
        index = json.loads(Path(sources.__file__).with_name("components.json").read_bytes())
        original = store.canonical(index)
        rows = sources.signed_catalog(index)
        self.assertEqual(store.canonical(index), original)
        for ident in store.LARP:
            release = next(r for r in rows if r["id"] == ident and r["version"] == "v1.4-rc.1")
            cached = dict(release, version="v1.4.0-rc.1")
            self.assertEqual(sources.catalog_record(cached), release)
            for change in (dict(sha256="0"*64), dict(asset="other.zip"), dict(origin="local")):
                self.assertEqual(sources.catalog_record(dict(cached, **change))["version"], cached["version"])
            author = dict(release, origin="author")
            with patch.object(self.manager, "_managed_ready", return_value=True):
                def result(version):
                    state = {"items":{ident:{"active":"installed"}}}
                    with patch.object(store, "entry", return_value=dict(release, version=version)):
                        return self.manager._build_row(ident, None, state, {"records":[author, release]})
                self.assertEqual(result("v1.3.1")["candidate"]["origin"], "publisher")
                self.assertEqual(result("v1.4-rc.1")["versionState"], "current")
                self.assertEqual(result("v1.4.0-rc.1")["versionState"], "replace")
                self.assertEqual(result("v1.4.0")["versionState"], "ahead")

    def test_mirror_repack_is_current_but_a_new_component_version_is_offered(self):
        for ident, installed, newer in (("teneight", "0.4.0", "0.4.1"),
                                        ("xess-cuda", "0.4.3-bugfix2", "0.4.3-bugfix10")):
            release = dict(id=ident, version=installed, channel="official", origin="publisher",
                           revision=1, size=10, sha256="a"*64, asset="mirror.zip")
            with self.subTest(ident=ident), patch.object(self.manager, "_base_ready", return_value=True):
                for tag in (installed, "v" + installed):
                    row = self.manager._build_row(ident, installed, {}, {"records":[dict(release, version=tag)]})
                    self.assertEqual(row["versionState"], "current")
                    self.assertIsNone(row["candidate"])
                fresh = dict(release, version=newer, revision=0)
                row = self.manager._build_row(ident, installed, {}, {"records":[release, fresh]})
                self.assertEqual(row["versionState"], "update")
                self.assertEqual(row["candidate"]["token"], sources.fingerprint(fresh))
                ahead = self.manager._build_row(ident, newer, {}, {"records":[release]})
                self.assertEqual(ahead["versionState"], "ahead")
                self.assertIsNone(ahead["candidate"])
            with self.subTest(missing=ident), patch.object(self.manager, "_base_ready", return_value=False):
                row = self.manager._build_row(ident, installed, {}, {"records":[release]})
                self.assertEqual(row["versionState"], "install")
                self.assertEqual(row["candidate"]["token"], sources.fingerprint(release))

    def test_local_import_at_the_published_version_has_no_source_switch(self):
        ident, tag = "xess-cuda", "0.4.3-bugfix2"
        managed = dict(channel="local", version=tag, revision=0)
        mirror = dict(id=ident, channel="official", version=tag, revision=4, origin="publisher",
                      asset="mirror.zip", size=10, sha256="a"*64)
        state = {"items": {ident: {"active":"1"*64, "hadBase":False}}}
        with patch.object(store, "entry", return_value=managed), patch.object(self.manager, "_managed_ready", return_value=True):
            row = self.manager._build_row(ident, tag, state, {"records":[mirror]})
        self.assertEqual((row["versionState"], row["channel"]), ("current", "local"))
        self.assertIsNone(row["candidate"])

    def test_larp_tracks_full_author_packages_and_uses_byte_identical_mirrors(self):
        for ident, tag in (("larp", "v1.3.1-rc.2"), ("larp-amd", "v1.3.1-amd-rc.2")):
            with self.subTest(ident=ident), patch.object(self.manager, "_base_ready", return_value=True):
                author = dict(id=ident, version=tag, channel="official", asset="upstream.zip",
                              size=10, sha256="a"*64, revision=0, origin="author")
                mirror = dict(author, origin="publisher", asset="mirror.zip")
                previous = dict(mirror, version=tag[:-1]+"1")
                repack = dict(mirror, sha256="b"*64, revision=9)
                enhanced = dict(mirror, version=tag[:-1]+"4", channel="enhanced")
                records = [previous, repack, enhanced, author]
                def row(version, state=None):
                    return self.manager._build_row(ident, version, state or {}, {"records":records})
                self.assertEqual(row("v1.2.0")["candidate"]["token"], sources.fingerprint(author))
                records.append(mirror)
                self.assertEqual(row("v1.2.0", {"mode":"enhanced"})["candidate"]["token"], sources.fingerprint(mirror))
                self.assertIsNone(row("v1.4.0")["candidate"])
                # Only the legacy NVIDIA baseline was an enhanced build.
                same_version = row(tag)
                if ident == "larp":
                    self.assertEqual(same_version["channel"], "enhanced")
                    self.assertEqual(same_version["versionState"], "switch")
                    self.assertEqual(same_version["candidate"]["channel"], "official")
                else:
                    self.assertEqual(same_version["versionState"], "current")
                    self.assertIsNone(same_version["candidate"])

    def test_failed_main_index_keeps_its_cached_rows_and_replaces_current_extensions(self):
        gpu = dict(id="dlss", version="v310.9.0", channel="official", asset="graphics.zip",
                   size=10, sha256="1"*64, revision=0, origin="publisher")
        older = dict(gpu, id="ghst", version="v0.6.0", channel="enhanced")
        latest = dict(older, version="v0.7.0")
        atomic_bytes(self.manager.cache, store.canonical({"records":[gpu, older]}))
        errors = {"CNB/" + sources.CNB_CATALOG: "timeout"}
        with patch.object(sources, "lookup", return_value=([latest], errors, ["CNB"])):
            self.manager._check()
        self.assertEqual(json.loads(self.manager.cache.read_bytes())["records"], [latest, gpu])
        status = self.manager.status()
        rows = {row["id"]:row for row in status["items"]}
        self.assertIn("内核和图形组件", status["checkError"])
        self.assertEqual(rows["dlss"]["sourceIssue"], "在线版本未核实")
        self.assertIsNone(rows["ghst"]["sourceIssue"])
        with patch.object(sources, "lookup", return_value=([gpu, latest], {}, ["CNB"])):
            self.manager._check()
        self.assertFalse(self.manager.status()["checkError"])
        self.assertFalse(self.manager._build_row("dlss", None, {}, self.manager._catalog())["sourceIssue"])

    def test_author_confirms_cached_larp_during_mirror_outage(self):
        mirror = dict(id="larp", version="v1.3.1", channel="official", asset="larp.zip",
                      size=10, sha256="1"*64, revision=0, origin="publisher")
        cache = {"records":[mirror, dict(mirror, origin="author")],
                 "errors":{"CNB/" + sources.CNB_CATALOG: "offline"}}
        row = self.manager._build_row("larp", "v1.2.0", {}, cache)
        self.assertEqual(row["versionState"], "update")
        self.assertIsNone(row["sourceIssue"])
        cache["errors"][sources.REPOS["larp"]] = "offline"
        row = self.manager._build_row("larp", "v1.2.0", {}, cache)
        self.assertTrue(row["sourceIssue"])

    def test_first_larp_install_checks_author_even_with_offline_publisher_seed(self):
        self.launcher_only()
        mirror = dict(id="larp", version="v1.3.1-rc.1", channel="official", asset="old.zip",
                      size=10, sha256="1"*64, revision=0, origin="publisher")
        author = dict(mirror, version="v1.3.1-rc.2", sha256="2"*64, origin="author", asset="fresh.zip")
        atomic_bytes(self.manager.cache, store.canonical({"records":[mirror]}))
        def start_check():
            self.manager.checking = True
            self.manager.probing["Gitee"] = [mirror]
        def author_arrived(_):
            self.manager.probing[sources.REPOS["larp"]] = [author]
        with patch.object(self.manager, "check", side_effect=start_check), patch("launcher.component_updates.time.sleep", side_effect=author_arrived):
            row = self.manager.offer("larp")
        self.assertEqual(row["candidate"]["version"], author["version"])
        self.assertFalse(row["fallback"])
        self.assertEqual(self.manager._catalog()["mirrors"], ["Gitee"])

    def test_ghst_language_choice_and_old_mixed_catalog(self):
        author = dict(id="ghst", version="v1.2.0", channel="official", asset="ext.dll",
                      size=10, sha256="1"*64, revision=0, origin="author")
        localized = dict(author, version="v1.1.0", channel="enhanced", origin="publisher")
        for state, expected in (({},localized), ({"mode":"enhanced"},localized), ({"mode":"official"},author)):
            with self.subTest(state=state), patch.object(self.manager, "_base_ready", return_value=False):
                row = self.manager._build_row("ghst", None, state, {"records":[author, localized]})
                self.assertEqual(row["candidate"]["token"], sources.fingerprint(expected))
        vice = dict(localized, id="vicetrack")
        body = {"schema": 1, "components": [vice, localized]}
        key = SigningKey.generate()
        feed = {"signed": body, "signature": base64.b64encode(key.sign(store.canonical(body)).signature).decode()}
        public = key.verify_key.encode().hex()
        self.assertEqual(sources.signed_catalog(feed, public), [localized])
        vice["revision"] += 1
        with self.assertRaises(ValueError):
            sources.signed_catalog(feed, public)
        atomic_bytes(self.manager.cache, store.canonical({"records": [vice, localized]}))
        self.assertEqual(self.manager._catalog()["records"], [localized])
        self.assertNotIn("vicetrack", {r["id"] for r in self.manager.status()["items"]})
        with self.assertRaises(ValueError):
            self.manager.offer("vicetrack")
        for action in ("install", "import", "rollback", "restore"):
            with self.assertRaises(ValueError):
                self.manager.start("vicetrack", action)

    def test_interrupted_vicetrack_switch_retires_both_receipts_and_keeps_progress(self):
        bundled = binary("bundled Chinese")
        vice = mods.VICETRACK
        atomic_bytes(self.paths.bundle / vice["bundled"], bundled)
        tokens = []
        for version in ("previous", "interrupted"):
            file = binary(version)
            data = dict(id="vicetrack", version=version, files={"vicetrack.dll": spec(file)})
            token = hashlib.sha256(store.canonical(data)).hexdigest()
            directory = store.base_dir(self.paths) / "vicetrack" / token
            atomic_bytes(directory / "manifest.json", store.canonical(data))
            tokens.append(token)
        live = self.paths.mods_dir / "vicetrack.dll"
        atomic_bytes(live, file)
        progress = self.paths.runtime_profile / "ViceTrack/progresso.txt"
        atomic_bytes(progress, b"existing progress")
        other = {"active": "base", "history": ["base"]}
        store.save_choices(self.paths, {"mode": "official", "items": {"ghst": other, "vicetrack": {"active": tokens[0]}},
                                        "pending": {"id": "vicetrack", "old": tokens[0], "new": tokens[1]}})
        with patch.dict(vice, size=len(bundled), sha256=spec(bundled)["sha256"]), patch("launcher.ghst_previews.start"):
            self.manager.recover()
            self.assertEqual(store.choices(self.paths), {"mode": "official", "items": {
                "ghst": other, "vicetrack": {"history": tokens}}})
            self.assertIsNone(store.active(self.paths, "vicetrack"))
            manager = mods.Mods(self.paths)
            self.assertTrue(next(r for r in manager.list()["items"] if r["id"] == "vicetrack")["enabled"])
            manager.prepare()
            self.assertEqual(live.read_bytes(), bundled)
            manager.set_enabled("vicetrack", False)
            manager.prepare()
            self.assertFalse(live.exists())
            self.assertEqual(progress.read_bytes(), b"existing progress")

    def test_live_trainer_update_reopen_and_revert_keep_unknown_files(self):
        live = mods.Mods(self.paths)
        update_json(self.paths.config_json, {"cheat_menu_enabled":True})
        live._toggle_trainer(True)
        dst = live.active/"ghst-trainer.dll"
        ini = dst.with_suffix(".ini")
        atomic_bytes(ini,b"keep")
        file = self.root/dst.name
        atomic_bytes(file, binary("new"))
        self.run_action("ghst","import",file)
        self.assertEqual(dst.read_bytes(),file.read_bytes())
        self.assertTrue(mods.Mods(self.paths).trainer_ready())
        self.manager = ComponentUpdates(self.paths)
        self.run_action("ghst","rollback")
        self.assertEqual(dst.read_bytes(), self.original)
        self.assertEqual(ini.read_bytes(),b"keep")
        self.assertTrue(live.trainer_enabled())
        atomic_bytes(dst,b"external")
        self.run_action("ghst","rollback",success=False)
        self.assertEqual(dst.read_bytes(),b"external")
        self.assertIsNone(store.active(self.paths,"ghst"))
        self.assertNotIn("pending",store.choices(self.paths))

    def test_all_launch_modes_finish_a_switch_deferred_while_game_was_running(self):
        live = mods.Mods(self.paths)
        live._toggle_trainer(True)
        dll = live.active / "ghst-trainer.dll"
        ini = dll.with_suffix(".ini")
        atomic_bytes(ini, b"player settings")
        source = self.root / dll.name
        atomic_bytes(source, binary("next"))
        self.run_action("ghst", "import", source)
        token = store.active(self.paths, "ghst")["token"]
        runtime = Runtime(self.paths)
        for launch in (runtime.launch, runtime.launch_native, runtime.precompile):
            with self.subTest(mode=launch.__name__):
                atomic_bytes(dll, self.original)
                journal = {"mode":"official", "pending":{"id":"ghst", "old":store.BASE, "new":token}}
                store.save_choices(self.paths, journal)
                with patch("launcher.runtime._processes", return_value={123:"larp.exe"}):
                    manager = ComponentUpdates(self.paths)
                    self.assertEqual(store.choices(self.paths), journal)
                with patch.object(runtime, "info", side_effect=ValueError("已进入启动检查")) as launch_check, \
                        patch("launcher.runtime.subprocess.Popen") as spawn:
                    with self.assertRaisesRegex(ValueError, "已进入启动检查"):
                        launch()
                    launch_check.assert_called_once()
                    spawn.assert_not_called()
                self.assertNotIn("pending", store.choices(self.paths))
                self.assertEqual(store.active(self.paths, "ghst")["token"], token)
                self.assertEqual(dll.read_bytes(), source.read_bytes())
                self.assertEqual(ini.read_bytes(), b"player settings")
                self.assertFalse(manager.status()["job"])

    def test_damaged_pending_kernel_keeps_the_last_verified_selection(self):
        kernel = {"id":"larp", "version":"v1.3.1", "files":{"bin/larp.exe":spec(binary("old core", False))}}
        token = hashlib.sha256(store.canonical(kernel)).hexdigest()
        directory = store.base_dir(self.paths) / "larp" / token
        atomic_bytes(directory / "manifest.json", store.canonical(kernel))
        atomic_bytes(directory / "bin/larp.exe", binary("old core", False))
        selection = {"items":{"larp":{"active":token, "previous":store.BASE, "history":[store.BASE, token]}},
                     "mode":"official"}
        store.save_choices(self.paths, dict(selection, pending={"id":"larp", "old":token, "new":"f"*64}))
        self.manager.recover()
        self.assertEqual(store.choices(self.paths), selection)
        self.assertEqual(store.entry(self.paths, "larp", token, verify=True)["version"], "v1.3.1")

    def test_failed_undo_names_the_component_and_import_can_repair_its_receipt(self):
        live = mods.Mods(self.paths)
        live._toggle_trainer(True)
        dll = live.active / "ghst-trainer.dll"
        source = self.root / dll.name
        atomic_bytes(source, binary("retry"))
        self.run_action("ghst", "import", source)
        release = store.active(self.paths, "ghst")
        token = release["token"]
        journal = {"mode":"official", "pending":{"id":"ghst", "old":token, "new":store.BASE, "undo":True}}
        store.save_choices(self.paths, journal)
        (release["root"] / "manifest.json").unlink()
        runtime = Runtime(self.paths)
        with patch.object(runtime, "info") as launch_check:
            with self.assertRaisesRegex(ValueError, "GHST.*清单"):
                runtime.launch()
            launch_check.assert_not_called()
        self.assertEqual(store.choices(self.paths), journal)
        self.assertEqual(dll.read_bytes(), source.read_bytes())
        self.run_action("ghst", "import", source)
        self.assertEqual(store.active(self.paths, "ghst")["token"], token)
        self.assertNotIn("pending", store.choices(self.paths))
        self.assertEqual(dll.read_bytes(), source.read_bytes())

    def test_unlocking_a_file_allows_a_second_attempt_to_finish_the_rollback(self):
        live = mods.Mods(self.paths)
        live._toggle_trainer(True)
        dll = live.active / "ghst-trainer.dll"
        source = self.root / dll.name
        atomic_bytes(source, binary("interrupted"))
        self.run_action("ghst", "import", source)
        token = store.active(self.paths, "ghst")["token"]
        store.save_choices(self.paths, {"pending":{"id":"ghst", "old":store.BASE, "new":token}})
        runtime = Runtime(self.paths)
        with patch("launcher.component_updates.synchronize", side_effect=PermissionError("文件被占用")), \
                patch.object(runtime, "info") as launch_check:
            with self.assertRaisesRegex(ValueError, "GHST.*文件被占用"):
                runtime.launch()
            launch_check.assert_not_called()
        self.assertEqual(store.choices(self.paths)["pending"], {"id":"ghst", "old":token, "new":store.BASE, "undo":True})
        with patch.object(runtime, "info", side_effect=ValueError("已进入启动检查")):
            with self.assertRaisesRegex(ValueError, "已进入启动检查"):
                runtime.launch()
        self.assertNotIn("pending", store.choices(self.paths))
        self.assertIsNone(store.active(self.paths, "ghst"))
        self.assertEqual(dll.read_bytes(), self.original)

    def test_larp_import_uses_new_executable_and_preserves_profiles(self):
        package = self.archive("larp.zip",{"Larp/BUILD.txt":"LarpCity v1.3.2 - Windows NVIDIA (FULL)",
            "Larp/bin/larp.exe":binary("new core",False), "Larp/bin/D3D12/D3D12Core.dll":binary("d3d"),
            "Larp/bin/shader-replace/0123456789abcdef.vertex.dxil":b"shader", "Larp/post-install.cmd":b"ignored"})
        atomic_bytes(self.paths.controls,b"profiles")
        self.run_action("larp","import",package)
        runtime = Runtime(self.paths)
        self.assertFalse((runtime.root/"post-install.cmd").exists())
        self.assertTrue((runtime.bin/"shader-replace/0123456789abcdef.vertex.dxil").exists())
        runtime._prepare_player()
        self.assertEqual(runtime.exe.read_bytes(),binary("new core",False))
        self.run_action("larp","rollback")
        runtime._prepare_player()
        self.assertEqual(runtime.exe.read_bytes(),binary("larp",False))
        self.assertEqual(self.paths.controls.read_bytes(),b"profiles")
        package = self.archive("bad.zip",{"Larp/BUILD.txt":"LarpCity v1.3.2 - Windows NVIDIA",
                                         "../oops.dll":b"bad"})
        self.run_action("larp","import",package,success=False)
        self.assertEqual(runtime._engine("larp")["version"],"v1.2.0")

    def test_signed_catalog_install_is_rejected_if_download_digest_changes(self):
        record = dict(id="ghst",version="v0.5.4",size=3,sha256="0"*64,channel="enhanced",origin="publisher",
                      asset="ghst.dll",revision=1)
        atomic_bytes(self.manager.cache,store.canonical(dict(records=[record])))
        modified = self.root/"ghst.dll"
        atomic_bytes(modified,b"bad")
        from launcher.engine_packages import _download
        from launcher.component_updates import Download
        from io import BytesIO
        with self.assertRaisesRegex(ValueError,"校验"):
            _download(Download(3,"0"*64),self.root/"partial",lambda *_:BytesIO(b"bad"), lambda _:None)
        self.run_action("ghst","install",token="changed-token",success=False)
        self.assertIsNone(store.active(self.paths,"ghst"))

    def test_preview_recovery_preserves_other_choices_and_images_without_either_archive(self):
        ident, token = "ghst-previews", "a" * 64
        live = self.paths.mods_dir / ident / "vehicles/custom.jpg"
        atomic_bytes(live, b"player image")
        keep = {"ghst": {"active": store.BASE}, "larp": {"history": [store.BASE]}}
        for pending in ({"id": ident, "old": store.BASE, "new": token},
                        {"id": ident, "old": token, "new": store.BASE, "undo": True},
                        {"id": ident}, None):
            with self.subTest(pending=pending):
                state = dict(mode="official", items={**keep, ident: {"active": token}})
                if pending:
                    state["pending"] = pending
                store.save_choices(self.paths, state)
                manager = ComponentUpdates(self.paths)
                self.assertFalse(manager.status()["job"])
                manager.recover()
                self.assertEqual(store.choices(self.paths), dict(mode="official", items=keep))
                self.assertEqual(live.read_bytes(), b"player image")

    def test_retiring_previews_keeps_unrelated_pending_switch_for_recovery(self):
        pending = dict(id="ghst", old=store.BASE, new="c" * 64)
        store.save_choices(self.paths, {"items": {"ghst-previews": {"active": "bad"}}, "pending": pending})
        with patch("launcher.component_updates.game_running", return_value=True):
            manager = ComponentUpdates(self.paths)
        self.assertEqual(manager.job["id"], "ghst")
        self.assertEqual(store.choices(self.paths), {"items": {}, "pending": pending})

    def test_previews_ignored_in_cached_and_signed_catalogs_and_unavailable_as_a_component(self):
        ident = "ghst-previews"
        row = dict(id=ident, version="v0.7.0", origin="publisher", channel="official",
                   revision=2, asset="ghst-previews.zip", size=1, sha256=spec(b"x")["sha256"])
        atomic_bytes(self.manager.cache, store.canonical({"records": [row]}))
        atomic_bytes(self.paths.bundle / "component-defaults.json", store.canonical([row]))
        snapshot = Path(__file__).resolve().parents[1] / "launcher" / sources.EXTENSION_INDEX
        atomic_bytes(self.paths.bundle / sources.EXTENSION_INDEX, snapshot.read_bytes())
        records = self.manager._catalog()["records"]
        self.assertIn("ghst", {r["id"] for r in records})
        self.assertNotIn(ident, {r["id"] for r in records})
        self.assertNotIn(ident, {r["id"] for r in self.manager.status()["items"]})
        self.assertNotIn(ident, {r["id"] for r in OfflinePacks(self.manager).available()})
        with self.assertRaises(ValueError):
            self.manager.offer(ident)
        for action in ("import", "install", "restore", "rollback"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.manager.start(ident, action)

    def test_legacy_offline_preview_pack_imports_only_the_remaining_components(self):
        path, target, receiver = self.share_components()
        with ZipFile(path) as archive:
            files = {n: archive.read(n) for n in archive.namelist()}
        manifest = json.loads(files["manifest.json"])
        preview = dict(id="ghst-previews", version="v0.5.2", **spec(b"old"))
        manifest["items"].append(preview)
        files["components/ghst-previews/ghst-previews.zip"] = b"old"
        files["manifest.json"] = store.canonical(manifest)
        self.archive(path.name, files)
        view = receiver.inspect(path)
        self.assertEqual([r["id"] for r in view["items"]], ["ghst", "larp"])
        receiver.install(view["ticket"], ["ghst"])
        self.assertEqual(store.active(target, "ghst")["version"], "v0.5.3")
        self.assertNotIn("ghst-previews", store.choices(target)["items"])
        manifest["items"] = [preview]
        self.archive(path.name, {"components/ghst-previews/ghst-previews.zip": b"old",
                                 "manifest.json": store.canonical(manifest)})
        with self.assertRaisesRegex(ValueError, "自动准备预览图"):
            receiver.inspect(path)

    def test_retired_character_pack_cannot_be_offered_imported_or_restored(self):
        retired = "mandy-lucia"
        self.assertNotIn(retired, {r["id"] for r in self.manager.status()["items"]})
        with self.assertRaises(ValueError):
            self.manager.offer(retired)
        for action in ("import", "install", "restore", "rollback"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                self.manager.start(retired, action)
        self.assertNotIn(retired, {r["id"] for r in OfflinePacks(self.manager).available()})


