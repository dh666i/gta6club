"""Windows virtual keys used by the engine bindings and Club's analog stick adapter."""
import re


EXTENDED = {"capslock": 20, "insert": 45, "delete": 46, "home": 36, "end": 35, "pageup": 33, "pagedown": 34,
            "nummultiply": 106, "numadd": 107, "numsubtract": 109, "numdecimal": 110, "numdivide": 111,
            "minus": 189, "equals": 187, "comma": 188, "period": 190, "slash": 191, "semicolon": 186, "quote": 222,
            "lbracket": 219, "rbracket": 221, "backslash": 220, "grave": 192, "numlock": 144, "scrolllock": 145,
            "printscreen": 44, "pause": 19, **{f"f{i}": 111 + i for i in range(1, 13)},
            **{f"num{i}": 96 + i for i in range(10)}}

_HELD = dict(EXTENDED)
for _code, _names in (
        (1, "mouse1 lmb leftmouse"), (2, "mouse2 rmb rightmouse"), (4, "mouse3 mmb"),
        (5, "mouse4 xbutton1"), (6, "mouse5 xbutton2"), (8, "backspace back"), (9, "tab"),
        (13, "enter return"), (16, "shift"), (17, "ctrl control"), (18, "alt menu"), (20, "caps"),
        (27, "esc escape"), (32, "space spacebar"), (33, "pgup"), (34, "pgdn"),
        (37, "left arrowleft"), (38, "up arrowup"), (39, "right arrowright"), (40, "down arrowdown"),
        (45, "ins"), (46, "del"), (106, "num*"), (107, "numplus num+"), (109, "numminus num-"),
        (110, "num."), (111, "num/"), (160, "lshift leftshift"), (161, "rshift rightshift"),
        (162, "lctrl lcontrol leftctrl"), (163, "rctrl rcontrol rightctrl"),
        (164, "lalt lmenu leftalt"), (165, "ralt rmenu rightalt"),
        (186, ";"), (187, "plus ="), (189, "-"), (190, "dot ."), (191, "/"), (192, "tilde `"),
        (219, "["), (220, "\\"), (221, "]"), (222, "'")):
    _HELD.update(dict.fromkeys(_names.split(), _code))


def held_vk(name):
    """Return a physical key, leaving gestures and wheel pulses to the engine."""
    key = name.strip().lower().replace("_", "").replace("numpad", "num")
    if re.fullmatch(r"[a-z0-9]", key):
        return ord(key.upper())
    if re.fullmatch(r"0x[0-9a-f]{1,2}", key):
        value = int(key, 16)
        return value if value not in (0, 0x0e, 0x0f, 0xff) else None
    return _HELD.get(key)
