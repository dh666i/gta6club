"""Compatibility and upgrade boundaries for v0.8.9."""
from unittest import TestCase
from launcher import story_packs as packs, protagonist_swap as swap, estate_packs as estates
from launcher import florinida, club_addons, undead_files, lan, dlss5

class Upgrade089(TestCase):
    def test_previous_and_current_are_distinct(self):
        self.assertNotEqual(swap.PREVIOUS_DLL, swap.FILES[swap.DLL])
        self.assertEqual(swap.PREVIOUS_DLL["bytes"], 418304)
        for k in (florinida.DLL, florinida.HUD):
            self.assertNotEqual(florinida.PREVIOUS[k], florinida.FILES[k])
        self.assertIn(florinida.LIGHTS,florinida.FILES)
        self.assertNotEqual(dlss5.PREVIOUS_LOADER,dlss5.FILES["ReShade64.dll"])
        self.assertNotEqual(undead_files.PREVIOUS["mods/ZombieMode.asi"],undead_files.FILES["mods/ZombieMode.asi"])
    def test_newer_includes_beta(self):
        self.assertTrue(packs._newer("0.20.0-beta.2","0.14.0"))
        self.assertTrue(packs._newer("0.20.0-beta.10","0.20.0-beta.2"))
        self.assertTrue(packs._newer("0.20.0-rc.1","0.20.0-beta.10"))
        self.assertFalse(packs._newer("0.20.0-beta.2","0.20.0"))
        self.assertFalse(packs._newer("0.20.0-beta.2","0.20.0-beta.2"))
    def test_phone_lifetime(self):
        self.assertNotIn("phone-kit",packs.resolve({"real-garages"},packs.PACKS))
        self.assertIn("phone-kit",packs.resolve({"leonida-registry"},packs.PACKS))
        for path in ("scripts/real_garages_phone/apps/sunshine/index.html","plugins/rgvi-phone/rgvi-phone-host.exe","plugins/rgvi-phone.asi"):
            self.assertEqual(estates._destination("real-garages",path),path)
        self.assertIsNone(estates._destination("real-garages","scripts/phone_kit/apps/sunshine/app.json"))

    def test_older_component_shows_update_only_until_current_is_ready(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        from launcher.paths import Paths
        with TemporaryDirectory() as tmp:
            p=Paths.for_user(Path(tmp)/"app",Path(tmp)/"test")
            self.assertFalse(club_addons.item(p,club_addons.SWAPPER)["update"])
            with patch.object(club_addons.packages,"matches",side_effect=lambda path,spec: "v2.2.7-zh" in path.parts):
                item=club_addons.item(p,club_addons.SWAPPER)
                self.assertTrue(item["update"])
                self.assertEqual(item["latest"],"v2.2.9-zh")
            with patch.object(club_addons.packages,"matches",return_value=True):
                self.assertFalse(club_addons.item(p,club_addons.SWAPPER)["update"])
