import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from launcher.input_tools import InputTools, input_environment
from launcher.paths import Paths, atomic_bytes
from launcher.runtime import Runtime, TITLE_EXE


PRESET = b"""# GTA 6 Club controls
sensitivity = 1.000
keyboard_driving = 1
walk = none
MoveUp = W
A = Space, Enter
B = C
DriverDuckMode = toggle
[scene.menu]
B = C, Backspace
"""


class InputToolTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base=Path(folder.name)
        self.paths=Paths(base/"config",base/"club",base/"state")
        atomic_bytes(self.paths.bundle/"runtime/Larp/controls.default.ini",PRESET)
        self.tools=InputTools(self.paths)
        p=patch("launcher.input_tools._xinput_slots",return_value=[1,3]);p.start();self.addCleanup(p.stop)

    def act(self,method,**kwargs):
        return self.tools.profiles_action(dict(kwargs,action=method))

    def test_read_only_status_preserves_empty_and_xinput_slot_labels(self):
        s=self.tools.status()
        self.assertEqual((s["active"],s["slots"]),("official",[1,3]))
        self.assertEqual(input_environment(self.paths),{"LARP_CONTROLS":"mnk","LARP_PROMPTS":"keys"})
        self.assertFalse(self.paths.config_json.exists())

    def test_clone_retains_external_changes_and_does_not_alter_official(self):
        self.tools.settings.ensure_controls()
        atomic_bytes(self.paths.controls,self.paths.controls.read_bytes().replace(b"MoveUp = W",b"MoveUp = U"))
        r=self.act("clone",name="首选方案");new=r["active"]
        self.assertNotEqual(new,"official")
        catalog=json.loads(self.paths.profiles.read_bytes())
        self.assertEqual([p["id"] for p in catalog["profiles"]],["official",new])
        self.assertEqual(catalog["profiles"][0]["bindings"]["entries"][0]["keys"],"W")
        self.assertEqual(catalog["profiles"][1]["bindings"]["entries"][0]["keys"],"U")
        self.assertTrue(catalog["profiles"][0]["readonly"])
        self.assertEqual(self.act("rename",name="新版方案")["profiles"][-1]["name"],"新版方案")
        with self.assertRaises(ValueError):self.act("rename",id="official",name="错误")
        self.assertEqual(self.act("delete",id=new)["active"],"official")
        self.assertIn(b"MoveUp = W",self.paths.controls.read_bytes())

    def test_import_and_export_json_and_both_ini_sensitivity_scales(self):
        self.act("clone",name="示例")
        self.tools.settings.save_keys([{"scene":"global","key":"MoveUp","value":"U, Mouse4"}])
        exported=self.act("export")
        self.assertIn("Sensitivity = 0.135",exported["text"])
        self.assertIn("sensitivity = 1.000",exported["larpText"])
        for payload in (exported["text"],exported["larpText"],exported["code"]):
            r=self.act("import",code=payload,name="导入")
            self.assertFalse(r["profiles"][-1]["readonly"])
            self.assertIn(b"MoveUp = U, Mouse4",self.paths.controls.read_bytes())
            self.assertIn(b"B = C, Backspace",self.paths.controls.read_bytes())
            self.assertEqual(json.loads(self.paths.profiles.read_bytes())["profiles"][-1]["bindings"]["sensitivity"],0.135)

    def test_portable_profile_export_keeps_custom_mouse_settings(self):
        self.act("clone",name="灵敏度测试")
        self.tools.settings.save_keys([{"scene":"mouse","key":"ads_sensitivity","value":"1.80"}])
        exported=self.act("export")["code"]
        self.tools.settings.save_keys([{"scene":"mouse","key":"ads_sensitivity","value":"0.50"}])
        imported=self.act("import",code=exported)
        self.assertEqual(float(next(f["value"] for f in imported["mouse"] if f["key"]=="ads_sensitivity")),1.8)

    def test_reset_restores_default_keys_and_keeps_unknown_sections(self):
        self.act("clone",name="手动配置")
        self.tools.settings.save_keys([{"scene":"menu","key":"A","value":"F6"}])
        data=self.paths.controls.read_bytes()+b"\n[third_party]\nfoo = retained\n"
        atomic_bytes(self.paths.controls,data)
        result=self.act("reset")
        self.assertNotEqual(result["active"],"official")
        self.assertNotIn(b"A = F6",self.paths.controls.read_bytes())
        self.assertIn(b"foo = retained",self.paths.controls.read_bytes())
        for op in ("reset","delete"):
            with self.assertRaises(ValueError):self.act(op,id="official")

    def test_invalid_import_never_replaces_original_profile_or_controls(self):
        self.act("clone",name="原始")
        original=self.paths.profiles.read_bytes(),self.paths.controls.read_bytes()
        for bad in ("{}",'{"bindings":{"entries":[{"action":"MoveUp","keys":"Invalid"}]}}',
                    "\n[s]\na=b","Sensitivity = nan\nMoveUp = W","GTA6HUB-KEYS-V4:unknown",
                    '{"name":"bad","bindings":{"entries":[{"action":"A","keys":"Enter"},{"action":"A","keys":"F1"}]}}'):
            with self.assertRaises(ValueError):self.act("import",code=bad)
        self.assertEqual(original,(self.paths.profiles.read_bytes(),self.paths.controls.read_bytes()))

    def test_input_settings_affect_runtime_plan_and_keep_f10_entries(self):
        menu=self.paths.shared_settings.with_name("menu_style.ini");atomic_bytes(menu,b"style = new\nfg_backend = streamline\n")
        g=self.paths.local/"game";g.mkdir(parents=True);(g/TITLE_EXE).write_bytes(b"game fixture");(g/"MicrosoftGame.config").write_text("<Game/>")
        atomic_bytes(self.paths.config_json,json.dumps({"game_dir":str(g),"user":"kept"}).encode())
        self.tools.save_options({"controls":"pad","prompts":"playstation","ds_triggers":"0","haptics_gain":"4"})
        plan=Runtime(self.paths).plan()["envOverrides"]
        self.assertEqual((plan["LARP_CONTROLS"],plan["LARP_PROMPTS"],plan["LARP_DS_TRIGGERS"],plan["LARP_HAPTICS_GAIN_DB"]),
                         ("pad","playstation","0","4"))
        before=menu.read_bytes()
        self.assertIn(b"fg_backend = streamline",before)
        with self.assertRaises(ValueError):self.tools.save_options({"ds_haptics":"99"})
        self.assertEqual(before,menu.read_bytes())
        self.assertEqual(json.loads(self.paths.config_json.read_bytes())["user"],"kept")


if __name__=="__main__":
    unittest.main()

