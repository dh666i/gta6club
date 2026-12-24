"""Club 0.8.2 add-on selection and availability with isolated player folders."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
from nacl.signing import SigningKey

from launcher import component_store as store, story_packs as packs
from launcher.paths import Paths, atomic_bytes
from tools.make_content import sign


class ClubExtras(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.paths=Paths.for_user(Path.cwd(),self.root)
        atomic_bytes(self.paths.engine_config,b'{"selected":"larp","larpVariant":"nvidia"}')
        self.table=deepcopy(packs.PACKS)
        self.requests=[]
        self.files={}
        for k in ("web-shooters","web-powers","fight-club","emote-wheel","sorry-officer","vise-core","companion-pets"):
            self.fake_pack(k,"1.0.0")
        def fake_archive(paths,k,row,install=False,report=None):
            f=self.root/row["asset"]
            if install:
                self.requests.append(k)
                f.write_bytes(self.files[row["asset"]])
            return f
        for mocked in (patch.object(packs,"PACKS",self.table),patch.object(packs,"archive",fake_archive),
                       patch("launcher.runtime.game_running",return_value=False),
                       patch("launcher.gpu.preferred_larp_variant",return_value="nvidia")):
            mocked.start()
            self.addCleanup(mocked.stop)

    def fake_pack(self,ident,version):
        asset="Club-"+ident+"-"+version+".zip"
        entry="jobs/companion-pets.ini" if ident=="companion-pets" else "scripts/"+ident+".luau"
        value=version.encode()
        p=self.root/"fixture.zip"
        with ZipFile(p,"w") as z:z.writestr(entry,value)
        self.files[asset]=buf=p.read_bytes()
        self.table[ident]=dict(version=version,asset=asset,bytes=len(buf),sha256=sha256(buf).hexdigest(),
             inventory=sha256(store.canonical({entry:sha256(value).hexdigest()})).hexdigest())

    def row(self,k):
        return next(m for m in packs.items(self.paths) if m["id"]==k)

    def test_only_current_index_is_accepted_from_network(self):
        key=SigningKey.generate()
        data=sign(dict(packs=packs.ORIGINAL,schema=1,sequence=2),key)
        public=key.verify_key.encode().hex()
        with self.assertRaises(ValueError):packs.verify(data,public)
        self.assertEqual(packs.verify(data,public,legacy=True)["packs"],packs.ORIGINAL)
        data["signed"]["sequence"]=3
        with self.assertRaises(ValueError):packs.verify(data,public,legacy=True)

    def test_seven_entries(self):
        self.assertEqual(set(packs.EXTRA),set(packs.EXTRA_PACKS))
        self.assertEqual(len(packs.EXTRA),7)
        for k in packs.EXTRA:
            self.assertFalse(self.row(k)["installed"])
            self.assertFalse(self.row(k)["update"])
            self.assertIn(k,packs.resolve({k},self.table))

    def test_download_and_update_leave_switch_off(self):
        ident="fight-club"
        packs.download(self.paths,ident)
        self.assertTrue(self.row(ident)["installed"])
        self.assertFalse(self.row(ident)["update"])
        self.fake_pack(ident,"1.0.1")
        self.assertTrue(self.row(ident)["update"])
        packs.update(self.paths,ident)
        self.assertFalse(self.row(ident)["update"])
        self.assertFalse(self.row(ident)["enabled"])
        self.assertFalse(packs._target(self.paths,"scripts/fight-club.luau").exists())
        self.assertFalse(packs._newer("1.0.1","1.0.1"))
        self.assertFalse(packs._newer("1.0.1","1.0.11"))
        self.assertTrue(packs._newer("1.10.0","1.9.9"))

    def test_shared_scripts_and_offline_deactivation(self):
        packs.download(self.paths,"web-powers")
        self.assertEqual(self.requests,["vise-core","web-shooters","web-powers"])
        packs.change(self.paths,"web-powers",True)
        self.assertEqual(packs.selected(self.paths),{"web-powers","web-shooters"})
        with self.assertRaises(ValueError):packs.change(self.paths,"web-shooters",False)
        self.requests.clear()
        packs.change(self.paths,"web-powers",False)
        self.assertTrue(packs._target(self.paths,"scripts/web-shooters.luau").exists())
        self.assertFalse(packs._target(self.paths,"scripts/web-powers.luau").exists())
        packs.change(self.paths,"web-shooters",False)
        self.assertFalse(packs._target(self.paths,"scripts/vise-core.luau").exists())
        self.assertEqual(self.requests,[])

    def test_preserve_pet_settings_and_manual_files(self):
        packs.change(self.paths,"companion-pets",True)
        ini=packs._target(self.paths,"jobs/companion-pets.ini")
        ini.write_bytes(b"ShowHud=0")
        packs.change(self.paths,"companion-pets",False)
        packs.change(self.paths,"companion-pets",True)
        self.assertEqual(ini.read_bytes(),b"ShowHud=0")
        script=packs._target(self.paths,"scripts/emote-wheel.luau")
        atomic_bytes(script,b"manual")
        with self.assertRaises(ValueError):packs.change(self.paths,"emote-wheel",True)
        self.assertEqual(script.read_bytes(),b"manual")
        self.assertEqual(packs.selected(self.paths),{"companion-pets"})

    def test_corruption_does_not_partially_activate(self):
        self.files[self.table["web-powers"]["asset"]]=b"bad"
        with self.assertRaises(ValueError):packs.change(self.paths,"web-powers",True)
        self.assertFalse(packs.selected(self.paths))
        self.assertFalse(packs._target(self.paths,"scripts/web-shooters.luau").exists())
