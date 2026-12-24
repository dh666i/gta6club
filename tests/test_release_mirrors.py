import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError

from launcher.online_updates import ASSET_NAME, Channel, FEED_NAME, OnlineUpdates, _latest_from_channels
from launcher import component_sources
from launcher.component_updates import ComponentUpdates, _download_gitee_parts, _route_payload
from launcher.paths import Paths
from tools import make_release_feed, make_single, publish_gitee, stage_release


class MirroredReleaseTests(unittest.TestCase):
    def cnb_paths(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        paths = Paths.for_user(root / "app", root / "profile")
        paths.bundle.mkdir(parents=True, exist_ok=True)
        config = make_single.publisher_channels(cnb="team/club")
        (paths.bundle / "release-channel.json").write_text(json.dumps(config))
        return paths

    @staticmethod
    def cnb_index(url):
        name = url.rsplit("/", 1)[-1]
        if name == component_sources.CNB_CATALOG:
            name = component_sources.CATALOG_NAME
        elif name != component_sources.EXTENSION_INDEX:
            raise AssertionError("Unexpected CNB index " + name)
        return json.loads((Path(component_sources.__file__).parent / name).read_bytes())

    def test_cnb_only_refresh_contacts_both_signed_indexes_without_author(self):
        paths = self.cnb_paths()
        fetch = Mock(return_value=[])
        def read_index(url):
            self.assertTrue(url.startswith("https://cnb.cool/team/club/-/releases/download/components/"))
            return self.cnb_index(url)
        with patch.object(Channel, "json", side_effect=read_index) as read:
            rows, errors, mirrors = component_sources.lookup(paths, fetch=fetch)
        self.assertFalse(errors, errors)
        self.assertEqual(mirrors, ["CNB"])
        self.assertEqual(read.call_count, 2)
        self.assertIn("xess-cuda", {r["id"] for r in rows})
        fetch.assert_not_called()

    def test_larpcity_uses_one_checksum_file_for_both_windows_builds(self):
        tag = "v1.4-rc.2"
        names = [component_sources._asset_name(k, tag) for k in ("larp", "larp-amd")]
        release = dict(tag_name=tag, prerelease=True, assets=[
            dict(name=n, size=42) for n in [*names, "SHA256SUMS.txt", "unrelated.zip"]])
        sums = "\n".join(c * 64 + "  " + n for c,n in zip("ab", names))
        fetch = Mock(return_value=sums)
        rows = component_sources._larp_official([release], fetch)
        fetch.assert_called_once_with("https://git.larpcity.xyz/larpcity/larp/releases/download/v1.4-rc.2/SHA256SUMS.txt")
        self.assertEqual([r["asset"] for r in rows], names)
        self.assertEqual([r["sha256"] for r in rows], ["a"*64, "b"*64])
        for bad in (sums.splitlines()[0], sums+"\n"+sums, sums.replace(names[0],"unrelated.zip")):
            with self.assertRaises(ValueError):
                component_sources._larp_official([release], Mock(return_value=bad))
        release["assets"][0]["digest"] = "sha256:" + "f"*64
        with self.assertRaises(ValueError):
            component_sources._larp_official([release], fetch)

    def test_broken_larp_connection_does_not_discard_the_cnb_catalog(self):
        from http.client import IncompleteRead
        paths = self.cnb_paths()
        with patch.object(Channel, "json", side_effect=self.cnb_index):
            rows, errors, mirrors = component_sources.lookup(paths, fetch=Mock(side_effect=IncompleteRead(b"[")))
        self.assertNotIn("larpcity/larp", errors)
        self.assertEqual(mirrors, ["CNB"])
        self.assertTrue({"larp", "larp-amd", "ghst"} <= {r["id"] for r in rows})


    def test_cnb_only_excludes_legacy_mirrors_and_author_for_all_engines(self):
        paths = self.cnb_paths()
        data = b"test file"
        seen = []
        def download(channel, url, *args, **kwargs):
            seen.append(url)
            if channel.provider == "CNB":
                raise OSError("CNB offline")
            return BytesIO(data)
        for ident, name in (("larp", "larp-v1.3.1-windows-FULL.zip"),
                            ("larp-amd", "larp-v1.3.1-amd-windows-amd-FULL.zip"), ("ghst", None)):
            seen.clear()
            record = dict(id=ident, version="v1.3.1", origin="publisher", asset=ident + ".zip",
                          channel="official", size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                          mirrors=["https://old.example.org/components/"])
            with patch.object(Channel, "open", download):
                with self.assertRaises(ValueError):
                    _route_payload(record, paths, paths.bundle, Mock(), ["Gitee"])
                self.assertEqual(len(seen), 1)
            self.assertTrue(seen[0].startswith("https://cnb.cool/"))

    def test_cnb_larp_rc_rejects_author_records_for_both_gpus(self):
        paths = self.cnb_paths()
        data = b"full archive"
        seen = []
        def download(channel, url, *args, **kwargs):
            seen.append(url)
            if channel.provider == "CNB":
                raise OSError("CNB offline")
            return BytesIO(data)
        for ident, name in (("larp", "larp-v1.4-rc.1-windows-FULL.zip"),
                            ("larp-amd", "larp-v1.4-amd-rc.1-windows-amd-FULL.zip")):
            row = dict(id=ident, version="v1.4-rc.1", origin="publisher", asset=name, channel="official",
                       size=len(data), sha256=hashlib.sha256(data).hexdigest())
            seen.clear()
            with patch.object(Channel, "open", download):
                with self.assertRaises(ValueError):
                    _route_payload(dict(row,origin="author"), paths, paths.bundle, Mock(), [])
            self.assertEqual(seen, [])

    def test_cnb_only_ignores_stale_component_feeds_and_selects_newer_larp(self):
        paths = self.cnb_paths()
        manager = ComponentUpdates(paths)
        manager.base.mkdir(parents=True, exist_ok=True)
        self.assertNotEqual(manager.cache.name, "available-cnb.json")
        legacy = manager.base / "available.json"
        legacy.write_text(json.dumps(dict(records=[dict(id="vodka", version="v99.0.0", origin="publisher")],
                                          mirrors=["GitHub", "Gitee"])))
        catalog = Path(component_sources.__file__).parent
        for name in ("component-defaults.json", "components.json"):
            (paths.bundle / name).write_bytes((catalog / name).read_bytes())
        rows = manager._catalog()
        self.assertFalse(rows["mirrors"])
        self.assertFalse(any(r["version"] == "v99.0.0" for r in rows["records"]))
        for ident in ("larp", "larp-amd"):
            records = [r for r in rows["records"] if r["id"] == ident]
            order = lambda r: (component_sources.key(ident, r["version"]), r["origin"] == "publisher")
            chosen = manager._official_release(ident, records, order)
            self.assertEqual(chosen["origin"], "publisher")
            author = dict(chosen, origin="author", version="v9.8.7")
            self.assertEqual(manager._official_release(ident, records + [author], order), author)
        self.assertTrue(legacy.exists())

    def test_cnb_public_release_uses_stable_tag_and_same_repository(self):
        config = make_single.publisher_channels(cnb="team/club", gitee="owner/club", github="author/club")
        channels = [Channel(item["url"]) for item in config["channels"]]
        channel = channels[0]
        base = "https://cnb.cool/team/club/-/releases"
        self.assertEqual((config["url"], channel.provider), (base + "/latest", "CNB"))
        self.assertEqual(channel.permit("https://asset.cnb.cool/assets/t/file"), "https://asset.cnb.cool/assets/t/file")
        for url in ("https://cnb.cool/team/other/-/releases/latest", "https://cnb.cool/team/club/files/x",
                    "https://asset.cnb.cool.example.org/x", base + "/%2e%2e/files"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                channel.permit(url)
        feed = {"format":"gta6club.single-release/1", "product":"GTA 6 Club", "platform":"windows-x64",
                "version":"v0.5.8", "asset":{"url":ASSET_NAME, "sha256":"a"*64, "size":10}}
        page = MagicMock()
        page.__enter__.return_value.geturl.return_value = base + "/tag/v0.5.8"
        with patch.object(channel, "open", return_value=page), patch.object(channel, "json", return_value=feed) as get:
            self.assertEqual(channel.read()["url"], base + "/download/v0.5.8/" + ASSET_NAME)
            get.assert_called_once_with(base + "/download/v0.5.8/release.json")
            for tag in ("components", "v0.5.8-rc.1", "v0.5.7"):
                page.__enter__.return_value.geturl.return_value = base + "/tag/" + tag
                with self.subTest(tag=tag), self.assertRaises(ValueError):
                    channel.read()

    def test_cnb_priority_never_masks_newer_or_conflicting_builds(self):
        channel = Channel("https://cnb.cool/team/club/-/releases/latest")
        other = Channel("https://gitee.com/api/v5/repos/owner/club/releases/latest")
        release = dict(version="v0.5.8", sha256="a"*64, size=10)
        def preferred():
            return _latest_from_channels([other, channel])[0][0].provider
        with patch.object(other, "read", return_value=release), patch.object(channel, "read") as read:
            read.return_value = release
            self.assertEqual(preferred(), "CNB")
            read.return_value = dict(release, version="v0.5.7")
            self.assertEqual(preferred(), "Gitee")
            read.return_value = dict(release, sha256="b"*64)
            with self.assertRaisesRegex(ValueError, "校验值不一致"):
                preferred()
            read.side_effect = OSError("offline")
            self.assertEqual(preferred(), "Gitee")

    def test_cnb_signed_index_and_resume_from_gitee_on_failure(self):
        cnb = Channel("https://cnb.cool/team/club/-/releases/latest")
        gitee = Channel("https://gitee.com/api/v5/repos/owner/club/releases/latest")
        base = "https://cnb.cool/team/club/-/releases/download/components/"
        data = json.loads((Path(component_sources.__file__).parent / "club-extensions.json").read_bytes())
        with patch.object(cnb, "json", return_value=data) as get:
            self.assertTrue(component_sources._extension_catalog(cnb))
            get.assert_called_once_with(base + "club-extensions.json")
            data["signed"]["components"][0]["size"] += 1
            with self.assertRaisesRegex(ValueError, "签名"):
                component_sources._extension_catalog(cnb)
        payload = b"abcdef"
        record = dict(id="ghst", version="v0.5.3", origin="publisher", asset="ghst.dll",
                      size=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        tail = BytesIO(payload[3:])
        tail.status = 206
        tail.headers = {"Content-Range": "bytes 3-5/6"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(component_sources, "publishers", return_value=[gitee, cnb]), \
                patch.object(cnb, "open", return_value=BytesIO(payload[:3])) as first, \
                patch.object(gitee, "open", return_value=tail) as second:
            root = Path(tmp)
            paths = Paths.for_user(root / "app", root / "profile")
            result = _route_payload(record, paths, root, Mock(), ["Gitee"])
            self.assertEqual(result.read_bytes(), payload)
            self.assertEqual(first.call_args.args[0], base + "ghst.dll")
            self.assertEqual(second.call_args.kwargs["headers"]["Range"], "bytes=3-")

    def test_graphics_component_resumes_bounded_github_ranges(self):
        channel = Channel("https://api.github.com/repos/owner/club/releases/latest")
        payload = b"0123456789"
        record = {"id": "streamline", "origin": "publisher", "version": "v2.14.16", "asset": "streamline.zip",
                  "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
        requested = []

        def fetch(url, accept, *, headers, timeout):
            span = headers["Range"]
            requested.append(span)
            first, last = map(int, span.removeprefix("bytes=").split("-"))
            stream = BytesIO(payload[first:last + 1])
            stream.status = 206
            stream.headers = {"Content-Range": f"bytes {first}-{last}/{len(payload)}"}
            return stream

        with tempfile.TemporaryDirectory() as tmp, patch.object(component_sources, "publishers", return_value=[channel]), \
                patch.object(channel, "open", side_effect=fetch), patch("launcher.fidelityfx.CHUNK", 4):
            root = Path(tmp)
            paths = Paths.for_user(root / "app", root / "profile")
            partial = root / (record["sha256"] + ".part")
            partial.write_bytes(payload[:2])
            result = _route_payload(record, paths, root, Mock(), [])
            self.assertEqual(result.read_bytes(), payload)
            self.assertCountEqual(requested, ["bytes=2-5", "bytes=6-9"])

    def test_split_gitee_executable_is_read_from_its_exact_release_and_verified(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(component_sources, "GITEE_ASSET_LIMIT", 5), \
                patch.object(component_sources, "GITEE_PART_SIZE", 4):
            root = Path(tmp)
            entry = root / "Club.exe"
            entry.write_bytes(b"0123456789")
            parts = publish_gitee.split_assets({ASSET_NAME: entry}, root)
            tag = "v0.5.6"
            base = "https://gitee.com/owner/club/releases/download/" + tag + "/"
            channel = Channel("https://gitee.com/api/v5/repos/owner/club/releases/latest")
            assets = [{"name": n, "browser_download_url": base + n} for n in (FEED_NAME, *parts)]
            feed = {"format": "gta6club.single-release/1", "product": "GTA 6 Club", "platform": "windows-x64",
                    "version": tag, "asset": {"url": ASSET_NAME, "size": 10, "sha256": hashlib.sha256(entry.read_bytes()).hexdigest()}}
            with patch.object(channel, "json", side_effect=[{"tag_name": tag, "assets": assets}, feed]):
                checked = channel.read()
            with patch.object(channel, "json", side_effect=[{"tag_name": tag, "assets": assets[:-1]}, feed]), self.assertRaises(ValueError):
                channel.read()
            def fetch(url, *args, **kwargs):
                self.assertTrue(url.startswith(base))
                return parts[url[len(base):]].open("rb")
            updater = OnlineUpdates(None, entry=entry)
            updater._source = "online"
            updater._routes = [(channel, checked["url"])]
            saved = root / "update.exe"
            with patch.object(channel, "open", side_effect=fetch):
                updater._download(checked, saved)
                self.assertEqual(saved.read_bytes(), entry.read_bytes())
                saved.unlink()
                next(iter(parts.values())).write_bytes(b"BAD!")
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    updater._download(checked, saved)
                self.assertFalse(saved.exists())

    def test_anonymous_gitee_quota_falls_back_to_the_public_stable_tag(self):
        base = "https://gitee.com/owner/club/releases"
        channel = Channel("https://gitee.com/api/v5/repos/owner/club/releases/latest")
        result = {"format":"gta6club.single-release/1","product":"GTA 6 Club","platform":"windows-x64",
                  "version":"v0.5.3","asset":{"url":ASSET_NAME,"sha256":"a"*64,"size":10}}
        denied = HTTPError(channel.address,403,"rate limited",{},None)
        landing = MagicMock()
        page = landing.__enter__.return_value
        page.geturl.return_value = base+"/tag/v0.5.3"
        with patch.object(channel, "open", return_value=landing), patch.object(channel,"json",side_effect=[denied,result]):
            self.assertEqual(channel.read()["url"], base+"/download/v0.5.3/"+ASSET_NAME)
        for tag in ("components", "v0.5.3-rc.1"):
            page.geturl.return_value = base+"/tag/"+tag
            with patch.object(channel, "open", return_value=landing), self.assertRaises(ValueError):
                channel._gitee_latest_asset("owner", "club")

    def test_gitee_kernel_parts_roundtrip_and_resume_with_a_whole_file_digest(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(component_sources, "GITEE_ASSET_LIMIT", 8), patch.object(component_sources,"GITEE_PART_SIZE",4):
            root = Path(tmp)
            source = root / "upstream.zip"
            source.write_bytes(b"abcdefghijk")
            with patch.object(publish_gitee, "component_assets", return_value={source.name:source}):
                parts = publish_gitee.component_files(root, root)
            self.assertEqual([p.stat().st_size for p in parts.values()], [4,4,3])
            record = {"asset":source.name, "size":11, "sha256":hashlib.sha256(source.read_bytes()).hexdigest()}
            channel = Mock(project=("gitee", ("owner","repo")), provider="Gitee")
            requested = []
            def fetch(url, *_args, **_kwargs):
                name = url.rsplit("/",1)[1]
                requested.append(name)
                return BytesIO(parts[name].read_bytes())
            channel.open.side_effect = fetch
            target = root/"partial"
            target.write_bytes(b"abcde")
            _download_gitee_parts(channel, record, target, Mock())
            self.assertEqual(requested,list(parts)[1:])
            self.assertEqual(target.read_bytes(),source.read_bytes())
            requested.clear()
            target.write_bytes(b"bad!")
            _download_gitee_parts(channel, record, target, Mock())
            self.assertEqual(requested,list(parts)[1:]+list(parts))
            self.assertEqual(target.read_bytes(),source.read_bytes())
            parts[source.name+".part03"].write_bytes(b"XYZ")
            target.unlink()
            with self.assertRaisesRegex(ValueError,"SHA-256"):
                _download_gitee_parts(channel, record, target, Mock())
            self.assertFalse(target.exists())

    def test_empty_gitee_release_is_prepared_before_final_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / ASSET_NAME
            existing.write_bytes(b"program")
            feed = root / FEED_NAME
            feed.write_bytes(b"manifest")
            files = {FEED_NAME: feed, ASSET_NAME: existing}
            service = Mock()
            service.request.side_effect = [None, {"default_branch":"main","private":False},
                                           {"id":9,"tag_name":"v1.0.0","prerelease":True}, {}]
            service.attachments.return_value = {}
            service.matches.return_value = True
            publish_gitee.publish(service, "v1.0.0", files, "Release notes")
            self.assertTrue(service.request.call_args_list[2].args[2]["prerelease"])
            self.assertEqual([x.args[1] for x in service.upload.call_args_list], [ASSET_NAME,FEED_NAME])
            self.assertFalse(service.request.call_args_list[-1].args[2]["prerelease"])
            # A retry verifies already present bytes. A mismatch must not replace public assets.
            service.reset_mock()
            service.request.side_effect = [{"id":9,"tag_name":"v1.0.0","prerelease":False}]
            service.attachments.return_value = {ASSET_NAME:{"size":7},FEED_NAME:{"size":8}}
            publish_gitee.publish(service, "v1.0.0", files, "Release notes")
            service.upload.assert_not_called()
            service.request.side_effect = [{"id":9,"tag_name":"v1.0.0","prerelease":False}]
            service.matches.return_value = False
            with self.assertRaisesRegex(ValueError,"同名"):
                publish_gitee.publish(service, "v1.0.0", files, "Release notes")
            service.upload.assert_not_called()

    def test_platform_channels_remain_compatible_with_the_single_url_reader(self):
        github = "https://api.github.com/repos/owner-a/club/releases/latest"
        gitee = "https://gitee.com/api/v5/repos/owner-b/club/releases/latest"
        config = make_single.publisher_channels(github, github="owner-a/club", gitee="owner-b/club")
        self.assertEqual(config["url"], github)
        self.assertEqual([row["url"] for row in config["channels"]], [github, gitee])
        self.assertEqual(make_single.publisher_channels(), None)
        for invalid in ("evil.example/../x", "a/../release", "owner//repo", "https://gitee.com/me/x"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                make_single.publisher_channels(gitee=invalid)

    def test_same_release_file_for_old_clients_on_each_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            entry = directory / "My Club.exe"
            source = directory / "GTA6Club-v4.0.0-source.zip"
            entry.write_bytes(b"executable")
            source.write_bytes(b"gpl source")
            with patch.object(make_release_feed, "inspect_entry", return_value={"version":"4.0.0"}), \
                 patch.object(make_release_feed, "verify_release_file"):
                path, feed = make_release_feed.make_feed(entry, source=source, github="one/club",
                                                         gitee="two/club", copy_local=True)
            self.assertEqual(json.loads(path.read_bytes()), feed)
            self.assertEqual(feed["asset"]["url"], ASSET_NAME)
            self.assertEqual(feed["source"]["url"], source.name)
            self.assertEqual((directory / ASSET_NAME).read_bytes(), entry.read_bytes())
            for host, repo, api in (("github.com","one/club","https://api.github.com/repos/"),
                                    ("gitee.com","two/club","https://gitee.com/api/v5/repos/")):
                base = f"https://{host}/{repo}/releases/download/v4.0.0/"
                data = {"tag_name":"v4.0.0","assets":[{"name":n,"browser_download_url":base + n}
                                                      for n in (FEED_NAME, ASSET_NAME, source.name)]}
                channel = Channel(api + repo + "/releases/latest")
                with patch.object(channel, "json", side_effect=[data, feed]):
                    checked = channel.read()
                self.assertEqual(checked["url"], base + ASSET_NAME)
                self.assertEqual(checked["sha256"], hashlib.sha256(entry.read_bytes()).hexdigest())
                self.assertEqual(checked["source"]["url"], base + source.name)

    def test_upload_staging_has_an_explicit_file_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "local-name.exe"
            entry.write_bytes(b"release data")
            (root / "private-extra.zip").write_bytes(b"private work")
            output = root / "upload"
            with patch.object(stage_release, "assets", return_value={ASSET_NAME: entry}):
                stage_release.stage(root, output)
                stamp = (output/ASSET_NAME).stat().st_mtime_ns
                stage_release.stage(root, output)
                self.assertEqual((output/ASSET_NAME).stat().st_mtime_ns, stamp)
                self.assertEqual([p.name for p in output.iterdir()], [ASSET_NAME])
                (output/"unreviewed.zip").write_bytes(b"private")
                with self.assertRaisesRegex(ValueError,"only"):
                    stage_release.stage(root, output)
                self.assertTrue((output/"unreviewed.zip").is_file())
