import codecs
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge import Desktop
from launcher import work_input
from launcher.amd_settings import AmdSettings
from launcher.darner import DarnerSettings
from launcher.larp_controls import NativeLarpControls
from launcher.paths import Paths, atomic_bytes
from launcher.runtime import Runtime
from launcher.settings import Settings, _Ini


class StickBindingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.paths = Paths(base / "library", base / "bundle", base / "local")
        self.stock = (Path(__file__).resolve().parents[1] / "runtime/Larp/controls.default.ini").read_bytes()
        atomic_bytes(self.paths.default_controls, self.stock)
        self.settings = Settings(self.paths)
        self.profiles, self.official = self.settings._profile_data(None, _Ini(self.stock))

    @staticmethod
    def value(view, scene, key):
        return next(b["value"] for s in view["scenes"] if s["id"] == scene for b in s["bindings"] if b["key"] == key)

    def test_fishing_adapter_uses_profile_alternates_and_leaves_unbound_directions_to_the_engine(self):
        adapter = NativeLarpControls(self.paths, "nvidia")
        view = adapter.save_keys([dict(scene="global", key="move_up", value="T, Up"),
                                  dict(scene="global", key="move_left", value="none"),
                                  dict(scene="global", key="move_right", value="Mouse4, Num6")])
        self.assertEqual(work_input.fishing_keys(view), "5426/53//0566/49/4B/4A/4C")
        work_input.scene_views(view)
        self.assertEqual(self.value(view, "fishing", "move_up"), "T, Up")
        enhanced = self.settings.save_keys([dict(scene="on_foot", key="LookRight", value="P, PageUp"),
                                            dict(scene="global", key="MoveUp", value="T")])
        self.assertEqual(work_input.fishing_keys(enhanced).split("/")[-1], "5021")
        self.assertEqual(work_input.fishing_keys(enhanced).split("/")[0], "54")

    def test_work_pedals_and_arm_share_the_active_profile_and_hints(self):
        native = NativeLarpControls(self.paths, "nvidia")
        view = native.save_keys([dict(scene="global", key=k, value=v) for k, v in
                                 (("move_up", "W"), ("move_down", "S"), ("shoot_key", "Mouse1"),
                                  ("aim_key", "Mouse2"), ("cover", "Q"))])
        original = native.controls_path.read_bytes()
        bindings = work_input.work_bindings(view)
        self.assertEqual(work_input.work_groups(bindings), "57/53/01/02")
        self.assertEqual(work_input.hint(bindings), "油门 W　刹车 / 倒车 S　抬臂 鼠标左键　降臂 鼠标右键　绳索 Q")
        work_input.scene_views(view)
        rows = next(s["bindings"] for s in view["scenes"] if s["id"] == "work")
        self.assertEqual({r["label"]:r["value"] for r in rows},
                         {"油门":"W", "刹车 / 倒车":"S", "抬起支臂":"Mouse1", "放下支臂":"Mouse2", "控制绳索":"Q"})
        self.assertEqual(native.controls_path.read_bytes(), original)
        custom = native.save_keys([dict(scene="global",key=k,value=v) for k,v in
                                   (("move_up","T, Up"), ("move_down","Ctrl"), ("shoot_key","Mouse4"), ("aim_key","Z"))])
        self.assertEqual(work_input.work_groups(work_input.work_bindings(custom)), "5426/A2A3/05/025A")

    def test_old_stock_profile_and_live_ini_migrate_together_once(self):
        raw = self.stock.decode().replace("LeftStickUp = none", "LeftStickUp = none ; old binding", 1)
        raw = raw.replace("\r\n", "\n").replace("\n", "\r\n")
        atomic_bytes(self.paths.controls, codecs.BOM_UTF16_LE + raw.encode("utf-16-le"))
        atomic_bytes(self.paths.profiles, json.dumps(self.profiles).encode())
        before = self.paths.controls.read_bytes()
        self.assertEqual(self.value(self.settings.keyboard(), "car", "LeftStickUp"), "PageUp")
        self.assertEqual(self.paths.controls.read_bytes(), before)
        self.settings.ensure_controls()
        text = self.paths.controls.read_bytes().decode("utf-16")
        self.assertIn("LeftStickUp = PageUp ; old binding\r\n", text)
        self.assertIn("[scene.bicycle]\r\nA = Shift\r\nB = Space\r\nLeftStickUp = none", text)
        saved = json.loads(self.paths.profiles.read_bytes())["profiles"][0]["bindings"]
        self.assertEqual(next(x["keys"] for x in saved["scene_rules"] if x["scene"] == "car" and x["target"] == "LeftStickDown"), "PageDown")
        with patch("launcher.settings.atomic_bytes", side_effect=AssertionError("unexpected second write")):
            self.settings.ensure_controls()
        self.assertEqual(self.paths.default_controls.read_bytes(), self.stock)

    def test_orphan_default_is_recognized_but_custom_car_unbind_and_key_conflicts_survive(self):
        atomic_bytes(self.paths.controls, self.stock)
        self.settings.ensure_controls()
        self.assertEqual(self.value(self.settings.keyboard(), "car", "LeftStickDown"), "PageDown")
        # Direct config edit after migration, with no profiles.json yet.
        atomic_bytes(self.paths.controls, self.paths.controls.read_bytes().replace(b"= PageUp", b"= none").replace(b"= PageDown", b"= none"))
        self.settings.ensure_controls()
        self.assertEqual(self.value(self.settings.keyboard(), "car", "LeftStickUp"), "none")
        custom = self.official
        custom.update(id="mine", source="custom", readonly=False)
        self.profiles["active_profile_id"] = "mine"
        atomic_bytes(self.paths.profiles, json.dumps(self.profiles).encode())
        atomic_bytes(self.paths.controls, self.stock.replace(b"MoveUp = W", b"MoveUp = 0x55").replace(b"Menu = Esc", b"Menu = XButton2") + b"\n")
        self.settings.ensure_controls()
        view = self.settings.keyboard()
        self.assertEqual(self.value(view, "global", "left_stick_drag"), "Mouse4")
        self.assertEqual(self.value(view, "global", "right_stick_drag"), "O")
        self.assertEqual(self.value(view, "car", "LeftStickDown"), "none")

    def test_edits_exportable_drags_and_rejects_pulses_or_scoped_drags(self):
        edited = self.settings.save_keys([dict(scene="global", key="right_stick_drag", value="P, Mouse5"),
                                          dict(scene="car", key="LeftStickDown", value="none")])
        self.assertEqual(self.value(edited, "global", "right_stick_drag"), "P, Mouse5")
        path = self.paths.controls
        before = path.read_bytes()
        for scene, value in (("car", "K"), ("global", "WheelUp"), ("global", "R:toggle"), ("global", "0x0F")):
            with self.assertRaises(ValueError):
                self.settings.save_keys([dict(scene=scene, key="right_stick_drag", value=value)])
        self.assertEqual(path.read_bytes(), before)
        self.settings.select_profile("official")
        self.assertEqual(self.value(self.settings.select_profile(edited["active"]), "car", "LeftStickDown"), "none")
        self.assertEqual(self.value(self.settings.keyboard(), "global", "right_stick_drag"), "P, Mouse5")

    def test_author_nvidia_launch_uses_flat_file_and_switch_back_retains_scene_keys(self):
        self.settings.ensure_controls()
        original = self.paths.controls.read_bytes()
        rt = Runtime(self.paths)
        app = Desktop.__new__(Desktop)
        app.paths, app.settings = self.paths, self.settings
        selected = {"channel": "official", "root": self.paths.bundle / "author"}
        with patch("launcher.component_store.active", side_effect=lambda p, ident: selected if ident == "larp" else None):
            self.assertIsInstance(app._keyboard_settings_for("larp", "nvidia"), NativeLarpControls)
            adapter = app._keyboard_settings_for("larp", "nvidia")
            view = app.keyboard_view(("larp", "nvidia"), include_shortcuts=False)
            self.assertEqual(view["stickLayout"], "native")
            self.assertFalse(view["profileToolsAvailable"])
            self.assertFalse(adapter.controls_path.exists())
            adapter.prepare_controls()
            self.assertEqual(rt._nvidia_settings({}, False)["LARP_CONTROLS_INI"], str(adapter.controls_path))
            actual = _Ini(adapter.controls_path.read_bytes()).values()
            self.assertTrue(all(not section for section, _ in actual))
            self.assertEqual((actual["", "enter_vehicle"], actual["", "dpad_up"]), ("F", "Up"))
            self.assertEqual(self.value(view, "global", "right_stick_drag"), actual["", "right_stick_drag"])
            with patch.object(app, "_scope", return_value=("larp", "nvidia")), self.assertRaisesRegex(ValueError, "已改变"):
                app.save_keyboard([], "larp", "nvidia", "club")
            adapter.save_keys([dict(scene="global", key="right_stick_drag", value="none")])
        self.assertEqual(self.paths.controls.read_bytes(), original)
        self.assertIs(app._keyboard_settings_for("larp", "nvidia"), self.settings)
        self.assertEqual(rt._nvidia_settings({}, False)["LARP_CONTROLS_INI"], str(self.paths.controls))
        adapter.prepare_controls()
        self.assertEqual(self.value(adapter.keyboard(), "global", "right_stick_drag"), "none")

    def test_work_vehicle_hud_keys_reach_the_same_pad_controls_and_restore_driving(self):
        for normal in ("0","1"):
            with self.subTest(normal=normal):
                controls = NativeLarpControls(self.paths, "nvidia")
                atomic_bytes(controls.controls_path, ("profile = custom\nmove_up = Y\nmove_down = N\n"
                             "rb = Q\nradio_wheel = Q\n[custom]\nkeyboard_driving = "+normal+"\n").encode())
                view = controls.save_keys([dict(scene="car", key="work_vehicle", value="1")])
                self.assertTrue(view["workVehicle"])
                controls.prepare_controls()
                vals = _Ini(controls.controls_path.read_bytes()).values()
                self.assertEqual([(s,v) for (s,k),v in vals.items() if k=="keyboard_driving"], [("", "0")])
                self.assertEqual([self.value(view, "global", k) for k in ("move_up","move_down","cover")], ["Y","N","Q"])
                self.assertEqual(vals["", "radio_wheel"], "Q")
                view = controls.save_keys([dict(scene="car", key="work_vehicle", value="0")])
                self.assertFalse(view["workVehicle"])
                self.assertEqual(_Ini(controls.controls_path.read_bytes()).values()["","keyboard_driving"], normal)

    def test_native_modern_keeps_unbound_side_and_darner_uses_its_own_look_keys(self):
        amd = AmdSettings(self.paths)
        atomic_bytes(amd.controls_path, b"profile = custom\nright_stick_drag = none\njump = Mouse4\n")
        self.assertEqual(self.value(amd.keyboard(), "global", "left_stick_drag"), "U")
        amd.prepare_controls()
        self.assertEqual(self.value(amd.keyboard(), "global", "right_stick_drag"), "none")
        darner = DarnerSettings(self.paths)
        view = darner.keyboard()
        self.assertEqual([self.value(view, "global", key) for key in ("LookUp","LookRight","LookDown","LookLeft")], list("ILKJ"))
        darner.save_keys([dict(scene="global", key="LookUp", value="P")])
        self.assertEqual(self.value(darner.keyboard(), "global", "LookUp"), "P")
        self.assertNotIn(b"stick_drag", darner.bindings.read_bytes())
