"""CNB routing, prior inventories and compatibility."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import os
from hashlib import sha256
from launcher import component_sources, component_store, estate_packs, story_packs, lan
from launcher.paths import Paths

ROOT = Path(__file__).resolve().parents[1]


class ExtensionUpdates(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = Paths.for_user(base / "bundle", base / "profile")
        ctx = patch.dict(os.environ, GTA6CLUB_ENTRY_EXE=str(base / "Club.exe"))
        ctx.start()
        self.addCleanup(ctx.stop)

    def test_mirrored_attachments_do_not_open_author_sites_on_error(self):
        with patch("launcher.component_mirrors.release_assets", return_value=[]) as mirrors, \
             patch.object(estate_packs, "_author", side_effect=AssertionError("external download")):
            for key in sorted(estate_packs.MIRRORS):
                with self.assertRaisesRegex(ValueError, "重试"):
                    estate_packs.archive(self.paths, key, True, None)
                self.assertEqual(mirrors.call_args.kwargs["sites"], ("cnb",))
        self.assertEqual(set(estate_packs.SOURCES) - estate_packs.MIRRORS, {"homestead", "rent-mod"})

    def test_previous_inventory_signature_is_checked(self):
        old = {"scripts/old.luau": "8" * 64}
        key = "real-garages"
        prior = {"inventory": sha256(component_store.canonical(old)).hexdigest(), "version": "0.12.0"}
        state = {"inventory": {key: old}}
        with patch.dict(story_packs.LEGACY_087, {key: prior}):
            self.assertEqual(story_packs._installed_table(state)[key], prior)
            state["inventory"][key]["scripts/changed.luau"] = "9" * 64
            self.assertEqual(story_packs._installed_table(state)[key], estate_packs.PACKS[key])

    def test_shared_packages_and_cache(self):
        keys = story_packs.resolve({"real-garages", "leonida-registry", "vicenet-next"}, story_packs.PACKS)
        self.assertEqual(keys.count("phone-kit"), 1)
        self.assertEqual(keys.count("vise-core"), 1)
        self.assertEqual(story_packs.PACKS["vise-core"]["version"], story_packs.PACKS["vise-menu"]["version"])
        self.assertGreaterEqual(story_packs.CATALOG_FLOOR, 5)
        self.assertEqual(story_packs.current(self.paths)["packs"]["real-garages"]["version"], "0.20.0-beta.2")
        self.assertTrue(story_packs._newer("2.2.3", "2.1.47"))
        self.assertFalse(story_packs._newer("2.2.3", "2.2.3"))

    def test_language_and_packaging(self):
        extension = json.loads((ROOT / "launcher/club-extensions.json").read_bytes())
        rows = component_sources.extension_records(extension)
        self.assertTrue(any(r["id"] == "ghst" and r["channel"] == "enhanced" and r["version"]=="v0.5.9" for r in rows))
        self.assertTrue(any(r["id"] == "worldsmith" and r["version"]=="v2026.12.21" for r in rows))
        self.assertEqual(lan.VERSION, "0.3.8")
        self.assertIn("zh", lan.PACKAGE.name)
        self.assertIn("中文语音识别", story_packs.DETAILS["vicenet-next"][1])

    def test_tracker_key_matches_menu_and_ignores_invalid_files(self):
        from launcher.mods import Mods, VICETRACK, _VICE_ZH_R2
        from launcher.paths import atomic_bytes
        manager = Mods(self.paths)
        key = self.paths.runtime_profile / "ViceTrack/atalho.txt"
        self.assertEqual(VICETRACK["version"], "v1.0.1")
        self.assertIn(_VICE_ZH_R2, manager._vice_known())
        for raw, expected in [(b"f12\n","F12"), (b"\xef\xbb\xbfF3", "F3"), (b"F13","F8"),
                              (b"Ctrl+F1","F8"), (b"\xff","F8"), (b"F00","F8")]:
            atomic_bytes(key,raw)
            self.assertEqual(manager.tracker_key(),expected)

    def test_rent_mirror_fallback_keeps_exact_identity(self):
        row = estate_packs.SOURCES["rent-mod"]
        path = self.paths.local / "part"
        urls = []
        def fetch(opener, url, file, expected, report):
            self.assertEqual(expected, (row["bytes"],row["sha256"]))
            urls.append(url)
            if len(urls)==1:
                raise OSError("offline")
        with patch("launcher.fidelityfx._download",side_effect=fetch), \
                patch.object(component_store,"matches",return_value=True):
            estate_packs._author(row,path,None)
        self.assertEqual(urls,["https://gh-proxy.com/"+row["url"],"https://ghproxy.net/"+row["url"]])
        with patch("launcher.fidelityfx._download"),patch.object(component_store,"matches",return_value=False):
            with self.assertRaisesRegex(ValueError,"完整"):
                estate_packs._author(row,path,None)

    def test_subtitle_packages_only_contain_data_in_contiguous_parts(self):
        from launcher import subtitle_banks as subtitles
        self.assertEqual(set(subtitles.BANKS),{"radio","npc","police_unified","music"})
        for bank in subtitles.BANKS.values():
            lengths = {}
            for name, size, digest, pieces in bank["parts"]:
                self.assertTrue(name.endswith(".zip"))
                self.assertLess(size,256 << 20)
                self.assertEqual(len(digest),64)
                for file, offset, n in pieces:
                    self.assertTrue(component_store.safe_path(file))
                    self.assertIn(Path(file).suffix,{".bin",".npy",".sqlite",".json"})
                    self.assertEqual(offset,lengths.get(file,0))
                    lengths[file] = offset+n
            self.assertEqual(lengths,{k:v[0] for k,v in bank["files"].items()})

    def test_subtitle_resume_bad_hash_settings_and_second_install(self):
        from launcher import subtitle_banks as subtitles
        from launcher.paths import atomic_bytes
        from zipfile import ZipFile
        folder = self.paths.local / "fish"
        root = folder / "GameSub"
        name = "radio/engine.json"
        data = b'{"value":1}'
        atomic_bytes(root / "resources.json", b'{"resources":[{"id":"radio","revision":"one"}]}')
        atomic_bytes(root / name, b"custom")
        atomic_bytes(folder / "config.json", b"settings")
        files = {name:(len(data),sha256(data).hexdigest())}
        parts, local = [], []
        for i,(offset,chunk) in enumerate([(0,data[:4]),(4,data[4:])]):
            p = folder / (str(i)+".zip")
            with ZipFile(p,"w") as z:
                z.writestr(name,chunk)
            local.append(p)
            parts.append((p.name,p.stat().st_size,component_store.hash_file(p),[(name,offset,len(chunk))]))
        banks = {"radio":dict(files=files,parts=parts,revision="one")}
        with patch.object(subtitles,"BANKS",banks), \
             patch.object(subtitles.packages,"fetch_archive",side_effect=[local[0],OSError("断网"),local[0],local[0],*local]) as f:
            with self.assertRaises(OSError):
                subtitles.install(self.paths,folder)
            self.assertTrue(local[0].exists())
            with self.assertRaisesRegex(ValueError,"分包"):
                subtitles.install(self.paths,folder)
            self.assertEqual((root/name).read_bytes(),b"custom")
            subtitles.install(self.paths,folder)
            self.assertEqual((root/name).read_bytes(),data)
            self.assertEqual((folder/"config.json").read_bytes(),b"settings")
            self.assertEqual(next(root.glob("backup-*/radio/engine.json")).read_bytes(),b"custom")
            self.assertFalse(subtitles.missing(folder))
            subtitles.install(self.paths,folder)
            self.assertEqual(f.call_count,6)

    def test_one_click_recovers_after_cnb_timeout_then_stops(self):
        from launcher.component_mirrors import retry_pinned
        from unittest.mock import Mock
        probe = Mock(side_effect=[[], ["second"], ["last"]])
        with patch("launcher.online_updates.sole_cnb", return_value=True), \
             patch("launcher.component_mirrors.time.sleep"):
            self.assertEqual(next(retry_pinned(probe, self.paths, "demo.zip")), "second")
            self.assertEqual(probe.call_count, 2)
            empty = Mock(return_value=[])
            self.assertEqual(list(retry_pinned(empty, self.paths, "demo.zip")), [])
            self.assertEqual(empty.call_count, 3)
