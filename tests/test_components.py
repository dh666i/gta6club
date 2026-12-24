import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from launcher.components import Components, _releases


def release(tag, *assets, pre=False, draft=False):
    return {"tag_name": tag, "published_at": "2026-12-08T05:44:22Z", "prerelease": pre, "draft": draft,
            "assets": [{"name": name} for name in assets]}


class LocalPaths:
    def __init__(self, temp):
        self.bundle = temp / "app"
        self.local = temp / "own"


class ComponentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = LocalPaths(Path(tmp.name))
        self.manifest = {"coreVersion": "v1.2.6-rc.1", "trainerVersion": "v0.5.3", "trainerCommit": "a" * 40}
        self.initial = {name: {"id": name, "ready": ready, "installedVersion": version,
                               "name": name, "channel": "", "sourceUrl": ""}
                        for name, version, ready in [("larp", "v1.2.6-rc.1", True), ("ghst", "v0.5.3", True),
                                                     ("vicetrack", None, False), ("ghst-previews", "v0.5.2", True)]}
        self.urls = []
        self.values = {
            "larpcity/larp/releases": [release("v1.2.8-linux", "larp-v1.2.8-linux-FULL.zip"),
                release("v1.2.7", "larp-v1.2.7-windows-amd-FULL.zip"),
                release("v1.2.4", "larp-v1.2.4-windows-FULL.zip"),
                release("v1.2.6-rc.1", "larp-v1.2.6-rc.1-windows-UPDATE.zip", pre=True),
                release("v1.2.9", "larp-v1.2.9-windows-FULL.zip", draft=True)],
            "ghstace/ghst-trainer/releases": [release("v0.5.2", "ghst-trainer.dll", "ghst-previews.zip")],
            "ghstace/ghst-trainer/tags": [{"name": "v0.5.2", "commit": {"sha": "b" * 40}}],
            "ghstace/ghst-trainer/commits": {"sha": "a"*40, "commit": {"committer": {"date": "2026-12-08T04:31:13Z"}}},
            "TrustNo1/Darner/releases": [release("v2026.12.08.01", "darner.exe"),
                                          release("v2026.12.04.01", "darner.exe")],
        }
        def fetch(url):
            self.urls.append(url)
            lookup = next(key for key in self.values if key in url)
            value = self.values[lookup]
            if isinstance(value, BaseException):
                raise value
            return value
        self.service = Components(self.paths, fetch=fetch)
        p = patch.object(self.service, "_local", return_value=(self.manifest,self.initial))
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def rows(out):
        return {r["id"]: r for r in out["items"]}

    def test_reading_installed_state_makes_no_requests_and_creates_no_files(self):
        state = self.service.installed()
        self.assertIsNone(state["checkedAt"])
        self.assertEqual({r["status"] for r in state["items"]}, {"unchecked"})
        self.assertFalse(self.paths.local.exists())
        self.assertFalse(self.urls)

    def test_nvidia_release_channel_and_its_stable_version_are_separate(self):
        rows = self.rows(self.service.check())
        self.assertEqual(rows["larp"]["status"], "current")
        self.assertEqual(rows["larp"]["latestVersion"], "v1.2.6-rc.1")
        self.assertEqual(rows["larp"]["stableVersion"], "v1.2.4")
        self.assertNotIn("vicetrack", rows)
        self.assertFalse(any("vicetrack" in url.lower() for url in self.urls))
        self.assertNotIn("ghst-previews", rows)
        self.assertEqual(rows["ghst"]["sourceUrl"], "https://github.com/ghstace/ghst-trainer/tree/v0.5.3")
        self.assertEqual(rows["ghst"]["taggedAt"], "2026-12-08T04:31:13Z")
        self.assertIsNone(rows["ghst"]["publishedAt"])
        self.assertEqual(rows["ghst"]["status"], "current")
        calls = len(self.urls)
        self.assertEqual(rows,self.rows(self.service.installed()))
        self.assertEqual(len(self.urls),calls)

    def test_amd_windows_releases_use_the_matching_channel(self):
        self.values["larpcity/larp/releases"] += [
            release("v1.3.0-rc.1", "larp-v1.3.0-rc.1-windows-FULL.zip", pre=True),
            release("v1.3.0-amd-rc.1", "larp-v1.3.0-amd-rc.1-windows-amd-FULL.zip", pre=True),
            release("v1.3.0-amd-rc.2", "larp-v1.3.0-amd-rc.2-windows-amd-FULL.zip", pre=True),
            release("v1.4.0-amd-rc.1", "larp-v1.4.0-amd-rc.1-windows-FULL.zip", pre=True),
        ]
        self.service.check()
        installed = dict(self.initial["larp"], variant="amd", active=True)
        installed.update(installedVersion="v1.3.0-amd-rc.1", channel="Windows AMD")
        self.service._local = lambda selection=None: (self.manifest, {"larp": installed})
        self.assertIsNone(self.rows(self.service.installed())["larp"]["latestVersion"])
        rows = self.rows(self.service.check())
        self.assertEqual((rows["larp"]["latestVersion"], rows["larp"]["status"]),
                         ("v1.3.0-amd-rc.2", "update"))
        self.assertIn("amd", rows["larp"]["channel"].lower())
        installed["variant"] = "nvidia"
        self.assertEqual(self.rows(self.service.installed())["larp"]["latestVersion"], "v1.3.0-rc.1")

    def test_darner_windows_release_is_checked_on_its_upstream_feed(self):
        self.service._local = lambda selection=None: (self.manifest, {
            "darner": {"id": "darner", "name": "Darner", "channel": "Windows x64",
                       "ready": True, "installedVersion": "v2026.12.04.01",
                       "sourceUrl": "https://git.gtahub.st/TrustNo1/Darner/releases"}})
        rows = self.rows(self.service.check())
        self.assertEqual((rows["darner"]["latestVersion"], rows["darner"]["status"]),
                         ("v2026.12.08.01", "update"))
        self.assertTrue(any("git.gtahub.st/api/v1/repos/TrustNo1/Darner" in url for url in self.urls))
        self.assertEqual(rows["darner"]["sourceUrl"],
                         "https://git.gtahub.st/TrustNo1/Darner/releases/tag/v2026.12.08.01")

    def test_shared_release_with_platform_specific_assets_supersedes_amd_rc(self):
        self.values["larpcity/larp/releases"] = [
            release("v1.3.0", "larp-v1.3.0-windows-FULL.zip", "larp-v1.3.0-amd-windows-amd-FULL.zip"),
            release("v1.3.0-amd-rc.2", "larp-v1.3.0-amd-rc.2-windows-amd-FULL.zip", pre=True),
            release("v1.3.1", "larp-v1.3.1-windows-FULL.zip", "larp-v1.3.1-linux-linux-FULL.zip"),
        ]
        self.initial["larp"].update(variant="amd", installedVersion="v1.3.0-amd-rc.2")
        result = self.rows(self.service.check())["larp"]
        self.assertEqual((result["status"], result["stableVersion"], result["latestVersion"]),
                         ("update", "v1.3.0", "v1.3.0"))
        self.assertTrue(result["sourceUrl"].endswith("/releases/tag/v1.3.0"))
        for installed in ("v1.3.0", "v1.3.0-amd"):
            self.initial["larp"]["installedVersion"] = installed
            self.assertEqual(self.rows(self.service.installed())["larp"]["status"], "current")

    def test_other_platform_files_and_malformed_tags_are_ignored(self):
        self.assertFalse(_releases(
            [release("v2026.12.09.01-rc.1", "darner.exe"),
             release("v2026.12.09.01", "darner-amd.exe")], "darner", "TrustNo1/Darner"))
        self.assertFalse(_releases(
            [release("v1.3.0-rc.1", "larp-v1.3.0-rc.1-windows-FULL.zip", pre=True)],
            "larp-amd", "larpcity/larp"))

    def test_installed_engine_versions_follow_the_runtime_selection_offline(self):
        runtime = Mock()
        runtime.engines.return_value = {
            "selected": "darner",
            "items": [
                {"id": "larp", "variant": "amd", "version": "v1.3.0-amd-rc.2", "ready": False},
                {"id": "darner", "variant": "windows", "version": "v2026.12.08.01", "ready": True},
            ],
        }
        with patch("launcher.components.Mods") as mods:
            mods.return_value.list.return_value = {"items": []}
            service = Components(self.paths, fetch=self.fail, runtime=runtime)
            rows = self.rows(service.installed())
        self.assertIn("AMD", rows["larp"]["channel"])
        self.assertFalse(rows["larp"]["active"])
        self.assertIsNone(rows["larp"]["installedVersion"])
        self.assertTrue(rows["darner"]["active"])
        self.assertEqual(rows["darner"]["installedVersion"], "v2026.12.08.01")
        self.assertFalse(self.paths.local.exists())

    def test_last_verified_version_survives_an_offline_refresh(self):
        known = self.rows(self.service.check())["larp"]
        self.values["larpcity/larp/releases"] = OSError("offline")
        offline = self.rows(self.service.check())["larp"]
        self.assertEqual(offline["latestVersion"], known["latestVersion"])
        self.assertEqual(offline["lastVerifiedAt"], known["lastVerifiedAt"])
        self.assertTrue(offline["stale"])
        self.assertEqual(offline["status"], "unknown")
        self.assertEqual(offline, self.rows(self.service.installed())["larp"])

    def test_new_release_can_be_offered_and_same_release_supersedes_rc(self):
        self.values["larpcity/larp/releases"].insert(0,release("v1.2.6", "larp-v1.2.6-windows-FULL.zip"))
        self.values["ghstace/ghst-trainer/tags"].insert(0,{"name":"v0.6.0","commit":{"sha":"c"*40}})
        rows = self.rows(self.service.check())
        for name, version in [("larp","v1.2.6"),("ghst","v0.6.0")]:
            self.assertEqual((rows[name]["status"], rows[name]["latestVersion"]),("update",version))

    def test_network_errors_are_not_reported_as_latest_or_missing_packages(self):
        self.values.update({k: OSError("作者源离线") for k in self.values if not k.endswith("commits")})
        rows = self.rows(self.service.check())
        self.assertEqual({r["status"] for r in rows.values()},{"unknown"})
        self.assertIn("暂未", rows["ghst"]["message"])
        self.assertIsNone(rows["larp"]["latestVersion"])
        self.assertIn("离线", rows["larp"]["message"])

    def test_localized_tag_is_never_replaced_by_older_release_or_unmatched_sha(self):
        self.values["ghstace/ghst-trainer/commits"]={"sha":"d"*40}
        rows = self.rows(self.service.check())
        self.assertEqual(rows["ghst"]["status"],"ahead")
        self.assertEqual(rows["ghst"]["installedVersion"],"v0.5.3")
        self.assertEqual(rows["ghst"]["latestVersion"],"v0.5.2")

    def test_corrupt_local_display_cache_recovers_from_its_own_source(self):
        self.paths.local.mkdir()
        self.service.cache.write_bytes(b"incorrect data")
        self.assertIsNone(self.service.installed()["checkedAt"])
        self.service.check()
        self.assertTrue(json.loads(self.service.cache.read_bytes())["checkedAt"])


if __name__ == "__main__":
    unittest.main()

