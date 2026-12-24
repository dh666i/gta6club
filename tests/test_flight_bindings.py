"""The flight diagram must describe the same inputs that reach the kernel."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from launcher import work_input
from launcher.settings import _Ini
from launcher.paths import Paths, atomic_bytes
from launcher.larp_controls import NativeLarpControls
from launcher.vodka_controls import VodkaControls, _pilot, _values


def rows(view):
    return {r["key"]:r["value"] for group in view["scenes"] if group["id"]=="flight" for r in group["bindings"]}


class FlightBindingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.paths = Paths.for_user(Path(temp.name) / "app", temp.name)
        self.vodka = VodkaControls(self.paths)

    def check_round_trip(self, controls, original):
        file = controls.controls_path
        atomic_bytes(file, original)
        expected = rows(controls.keyboard())
        self.assertEqual(file.read_bytes(), original)
        saved = controls.prepare_controls().read_bytes()
        self.assertEqual(rows(controls.keyboard()), expected)
        self.assertEqual(controls.prepare_controls().read_bytes(), saved)
        return expected, saved

    def test_larp_older_profiles_get_independent_pitch_and_vertical(self):
        for variant in ("nvidia", "amd"):
            for name in ("modern","custom"):
                ctl = NativeLarpControls(self.paths, variant)
                original = ("profile = "+name+"\nflight_throttle_up = W\nflight_throttle_down = S\n; F10\n").encode()
                view, saved = self.check_round_trip(ctl,original)
                self.assertEqual(view["flight_pitch_down"], "W")
                self.assertEqual(view["flight_pitch_up"], "S")
                self.assertIn(b"flight_pitch_down = W",saved)
                self.assertIn(b"; F10",saved)
                self.assertEqual(view["flight_throttle_up"],"Shift")
                self.assertEqual(view["flight_throttle_down"],"Ctrl")
                self.assertEqual(view["flight_fire"],"Mouse1, Space")
                self.assertFalse(work_input.suppress_larp_mouse_lift(ctl.keyboard()))

    def test_larp_preset_migration_keeps_alternates_and_other_actions(self):
        ctl = NativeLarpControls(self.paths,"nvidia")
        original = (b"profile=custom\nmove_up=T\nmove_down=G\n[flight]\nFlightPitchDown=NUM8,I # my note\n"
                    b"flight_pitch_up=Num5,K\nflight_throttle_up=W,NUMADD\nflight_throttle_down=S,NumSubtract\n"
                    b"flight_fire=Space, Num0\nflight_yaw_left=A\n")
        view,saved = self.check_round_trip(ctl,original)
        self.assertIn(b"move_up=T\nmove_down=G",saved)
        self.assertIn(b"FlightPitchDown=W, Num8, I # my note",saved)
        self.assertEqual(view["flight_pitch_up"],"S, Num5, K")
        self.assertEqual(view["flight_throttle_up"],"Shift, NumAdd")
        self.assertEqual(view["flight_throttle_down"],"Ctrl, NumSubtract")
        self.assertEqual(view["flight_fire"],"Mouse1, Space, Num0")
        self.assertEqual(view["flight_yaw_left"],"A")
        original = (b"profile=classic\nflight_pitch_down=W,Num8\nflight_pitch_up=S,Num5\n"
                    b"flight_throttle_up=NumAdd\nflight_throttle_down=NumSubtract\n")
        view,_ = self.check_round_trip(ctl,original)
        self.assertEqual(view["flight_pitch_down"],"W, Num8")
        self.assertEqual(view["flight_throttle_up"],"Shift, NumAdd")

    def test_larp_rc3_custom_actions_and_steering_survive_club_flight_profile(self):
        for variant in ("amd", "nvidia"):
            ctl = NativeLarpControls(self.paths, variant)
            extra = (b"input_phone = T\nphoto_action_435 = Q\ninput_move_lr = D, -A\n"
                     b"right_stick_up = I\nsmooth_steering = 140\npad_layout = default\n")
            view, saved = self.check_round_trip(ctl, b"profile = custom\n" + extra)
            self.assertIn(extra, saved)
            self.assertEqual([view[k] for k in ("flight_pitch_down", "flight_pitch_up",
                             "flight_throttle_up", "flight_throttle_down", "flight_fire")],
                             ["W", "S", "Shift", "Ctrl", "Mouse1, Space"])

    def test_larp_customized_and_cleared_fields_unchanged(self):
        ctl = NativeLarpControls(self.paths,"nvidia")
        view, saved = self.check_round_trip(ctl,b"profile=custom\nFlightPitchDown=W\nflight_pitch_up=none\n")
        self.assertEqual(view["flight_pitch_down"],"W")
        self.assertEqual(view["flight_pitch_up"],"none")
        self.assertNotIn(b"flight_pitch_down",saved)
        self.assertEqual(view["flight_throttle_up"],"Shift")
        view, _ = self.check_round_trip(ctl,b"profile=custom\nflight_yaw_left=0x57\nflight_yaw_right=S\nflight_gear=LShift\n")
        self.assertEqual(view["flight_pitch_down"],"Num8")
        self.assertEqual(view["flight_pitch_up"],"Num5")
        self.assertEqual(view["flight_throttle_up"],"NumAdd")
        view = ctl.save_keys([dict(scene="flight",key="flight_fire",value="Space")])
        self.assertTrue(work_input.suppress_larp_mouse_lift(view))
        ctl.prepare_controls()
        self.assertEqual(rows(ctl.keyboard())["flight_fire"],"Space")

    def test_new_install_defaults(self):
        for ctl in (NativeLarpControls(self.paths,"nvidia"),NativeLarpControls(self.paths,"amd"),self.vodka):
            with self.subTest(layout=ctl.stick_layout):
                pilot = rows(ctl.keyboard())
                self.assertEqual(list(pilot.values())[:5],["W","S","Shift","Ctrl","Mouse1, Space"])
                self.assertFalse(ctl.controls_path.exists())

    def test_vodka_081_shift_is_sprint_only_outside_the_pilot_seat(self):
        original=b"MoveUp=W\nMoveDown=S\nLS=Shift\nA=Space, Enter\nLookUp=I\nLookDown=K\n"
        view,saved=self.check_round_trip(self.vodka,original)
        self.assertEqual((view["AircraftPitchForward"],view["AircraftPitchBack"]),("W","S"))
        self.assertEqual((view["AircraftThrottleUp"],view["AircraftThrottleDown"]),("Shift","Ctrl"))
        self.assertEqual(view["AircraftFire"],"Mouse1, Space")
        self.assertFalse({"MoveUp","MoveDown","RT","LT"}.intersection(view))
        self.assertIn(b"LS=Shift",saved)
        for pair in (b"",b"AircraftPitchForward=y\nAircraftPitchBack=h\n"):
            self.check_round_trip(self.vodka,original+pair)
            self.assertEqual(rows(self.vodka.keyboard()),view)

    def test_vodka_pilot_edits_are_separate_from_global_throttle(self):
        original=b"MoveUp=W\nMoveDown=S\nLS=Ctrl\nA=Shift, Enter\nLandingGear=P\n"
        view,saved=self.check_round_trip(self.vodka,original)
        self.assertEqual(view["AircraftGear"],"P")
        self.assertNotIn(b"AircraftPitch",saved)
        new=self.vodka.save_keys([dict(scene="flight",key="AircraftPitchForward",value="Num8"),
                                  dict(scene="flight",key="AircraftThrottleUp",value="T"),
                                  dict(scene="flight",key="AircraftFire",value="Mouse5")])
        self.assertEqual(rows(new)["AircraftPitchForward"],"Num8")
        self.assertEqual(rows(new)["AircraftThrottleUp"],"T")
        self.assertEqual(rows(VodkaControls(self.paths).keyboard()),rows(new))
        self.assertEqual(next(b["value"] for b in new["scenes"][0]["bindings"] if b["key"]=="MoveUp"),"W")
        self.assertEqual(self.vodka.controls_path.read_bytes(),saved)
        self.assertEqual(self.vodka.controls_path.read_text().count("MoveUp"),1)
        env = {}
        self.vodka.prepare_controls(pilot_env=env)
        self.assertTrue(env["GTA6CLUB_FLIGHT_BINDINGS"].startswith("68/53/54/A2A3/06/"))
        with self.assertRaises(ValueError):
            self.vodka.save_keys([dict(scene="flight",key="AircraftFire",value="WheelUp")])

    def test_vodka_route_outputs_cover_native_pitch_and_fallback_without_leaking(self):
        for data,version,expected in [
            (b"LS=Ctrl\nA=Shift\n","v0.9.0-rc.4","aircraftpitchforward"),
            (b"LS=Ctrl\nA=Shift\n","v0.8.1","aircraftpitchforward"),
            (b"LS=Shift\nA=Space\n","v0.8.1","moveup"),
            (b"LS=Shift\nAircraftPitchForward=Y\nAircraftPitchBack=H\n","v0.7.7","aircraftpitchforward"),
            (b"AircraftPitchForward=none\n","v0.8.1","moveup"),
            (b"LS=Ctrl\nA=Shift\n","v0.6.2","moveup")]:
            with self.subTest(data=data,version=version), patch("launcher.component_store.active",return_value={"version":version}):
                raw=b"MoveUp=W\nMoveDown=S\nRT=Mouse1\nLT=Mouse2\nRB=Q\nY=F, 0x7C\n"+data
                before,normal=self.check_round_trip(self.vodka,raw)
                env={}
                routed=self.vodka.prepare_controls(pilot_env=env).read_bytes()
                self.assertEqual(routed,self.vodka.prepare_controls(pilot_env=env).read_bytes())
                self.assertEqual(rows(self.vodka.keyboard()),before)
                cfg=_values(_Ini(routed))
                self.assertEqual(cfg[expected].split(", ")[-1],"0x7D")
                self.assertEqual(cfg["rt"],"Mouse1, 0x7F")
                self.assertEqual(cfg["lt"],"Mouse2, 0x80")
                self.assertEqual(cfg["rb"],"Q, 0x81")
                if version=="v0.8.1":
                    self.assertEqual(bool(_pilot(cfg)[1]),expected=="aircraftpitchforward")
                token=env["GTA6CLUB_FLIGHT_BINDINGS"].split("/")
                self.assertEqual(token[:5],["57","53","A0A1","A2A3","0120"])
                self.assertTrue(token[5].startswith("57530102"))
                self.assertEqual(token[6],"7D7E7F8081")
                # A live F10 edit must survive cleanup.
                self.vodka.controls_path.write_bytes(routed+b"InvertY=1\n")
                self.vodka.clear_pilot_routes()
                self.assertEqual(self.vodka.controls_path.read_bytes(),normal+b"InvertY=1\n")

    def test_vodka_09_alternate_yaw_uses_native_pilot_fire_and_keeps_user_bindings(self):
        raw = (b"MoveUp=W\nMoveDown=S\nRT=Mouse1\nLT=Mouse2\nRB=Q\n"
               b"AircraftBumperYaw=1\nAircraftPitchDown=Num8\nAircraftPitchUp=Num2\nAircraftFire=Space\n")
        atomic_bytes(self.vodka.controls_path, raw)
        normal = self.vodka.prepare_controls().read_bytes()
        with patch("launcher.component_store.active", return_value={"version":"v0.9.0-rc.4"}):
            env = {}
            routed = self.vodka.prepare_controls(pilot_env=env).read_bytes()
            mapping = _values(_Ini(routed))
            token = env["GTA6CLUB_FLIGHT_BINDINGS"].split("/")
            self.assertEqual(mapping["rb"], "Q")
            self.assertEqual(mapping["aircraftfire"], "0x" + token[-1][-2:])
            self.assertTrue(mapping["aircraftpitchforward"].startswith("Num8, "))
            self.assertTrue(mapping["aircraftpitchback"].startswith("Num2, "))
            self.assertEqual(token[2:5], ["A0A1", "A2A3", "0120"])
            self.vodka.clear_pilot_routes()
            self.assertEqual(self.vodka.controls_path.read_bytes(), normal)

    def test_vodka_options_only_does_not_lose_walk_or_drive(self):
        atomic_bytes(self.vodka.controls_path,b"Prompts=keys\nSensitivity=0.222\n")
        raw=self.vodka.prepare_controls(pilot_env={}).read_bytes()
        self.assertIn(b"MoveUp = W",raw)
        self.assertIn(b"RT = Mouse1",raw)
        self.assertIn(b"Sensitivity=0.222",raw)
        self.assertIn(b"AutoPadLayout = 1",raw)

    def test_vodka_overlap_and_fallback_do_not_claim_existing_keys(self):
        for a,b in [("W","S"),("Shift","LShift"),("I","K"),("Q","E"),("Mouse1","Mouse2"),("F9","Num5"),("Num8","none")]:
            explicit,pair,repair=_pilot(dict(moveup="W",movedown="S",lookup="I",lookdown="K",rt="Mouse1",lt="Mouse2",
                                             aircraftpitchforward=a,aircraftpitchback=b))
            self.assertTrue(explicit)
            self.assertIsNone(pair)
            self.assertEqual(repair,("Shift","Ctrl"))
        self.assertEqual(_pilot(dict(aircraftpitchforward="F9, Num8",aircraftpitchback="Num2"))[1],("Num8","Num2"))
        _,saved=self.check_round_trip(self.vodka,b"MoveUp=W\nMoveDown=S\nAircraftPitchForward=none\nAircraftPitchBack=K\n")
        self.assertIn(b"AircraftPitchForward=none",saved)
        self.assertEqual(rows(self.vodka.keyboard())["AircraftPitchForward"],"W")
        custom=b"AircraftPitchForward=Num8\nAircraftPitchBack=Num2\n"
        view,_=self.check_round_trip(self.vodka,custom)
        self.assertEqual(view["AircraftPitchForward"],"Num8")
        self.assertEqual(view["AircraftPitchBack"],"Num2")
        # With Shift/Ctrl available, 0.8.1 would not have selected Y/H.
        view,_=self.check_round_trip(self.vodka,b"MoveUp=W\nMoveDown=S\nAircraftPitchForward=Y\nAircraftPitchBack=H\n")
        self.assertEqual((view["AircraftPitchForward"],view["AircraftPitchBack"]),("Y","H"))
