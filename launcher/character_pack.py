"""Retire the old Mandy package using the receipts written by earlier Club versions."""
from . import component_store as store
from .paths import read_json

LEGACY_ID = "mandy-lucia"
_MEMBERS = {
    "mods/mandy.asi": (18944, "416f9e8e0766d625476cabb76309582cee1c43762e702f502443c6ef38a4b421"),
    "mods/mandylarpruntime.dll": (111104, "8e8d1a22c3d9103e412819b555cf41860144e166296d10eb4530642d19fc0d61"),
    "mods/everyone-is-mandy/viper_everyone_is_mandy.dll": (
        493056, "6c773afd0b17542a17f3a4dbde92bd96fe7ad88eec1b0cb2c7add9dd60c1e231"),
    "bin/xinput1_4.dll": (173056, "40aa36f965a753429716f4a5ebe98b74e1dbcbc49e5c87528a86412bc851c19e"),
    "mods/vicehook.dll": (900608, "895899f745180fc138b4ab8bcc58932351713369de11974540f043591551e9b8"),
    "先读我-中文安装说明.txt": (1532, "2e9dd7a7d4bbd0e294a6d4d516613f60941510819dc285e581eb937190782c6a"),
    "已知问题-红裙肘部黑纹.txt": (686, "f2e90629619e6397814b77f546f849c346c990011a63a897beb2a39e162fa821"),
    "更新与修复说明.txt": (1968, "6fa022b8109a115365434925a033dd77c1206092da18bca65ab0dbd87a0250bc"),
}
_PLUGIN_FILES = ("ViceHook.dll", "MandyLarpRuntime.dll", "everyone-is-mandy/viper_everyone_is_mandy.dll", "Mandy.asi")

CONFLICT_FILES = tuple(name for name in _PLUGIN_FILES if name != "ViceHook.dll")


def is_character_component(path, digest):
    return (path.name.casefold() in {name.rsplit("/", 1)[-1].casefold() for name in CONFLICT_FILES}
            or any(digest == sha for name, (_, sha) in _MEMBERS.items() if name.endswith((".asi", ".dll"))))


def legacy_record(paths):
    return paths.local / "mod-library" / LEGACY_ID / "state.json"


def retire(paths, selection):
    """Called under the runtime lock. Either side of an interrupted switch can own a live DLL."""
    record = store.safe_location(legacy_record(paths))
    state = read_json(record, None)
    row = selection.get("items", {}).get(LEGACY_ID, {})
    pending = selection.get("pending") or {}
    switching = pending.get("id") == LEGACY_ID
    if state is not None:
        if not isinstance(state, dict) or not isinstance(state.get("owned"), dict):
            raise ValueError("旧角色包管理记录无效，请检查 " + str(record))
        known = {name: {_MEMBERS["mods/" + name.casefold()][1]} for name in _PLUGIN_FILES}
        tokens = [*row.get("history", []), row.get("active"), row.get("previous")]
        if switching:
            tokens.extend((pending.get("old"), pending.get("new")))
        for token in set(t for t in tokens if isinstance(t, str) and store.HEX.fullmatch(t)):
            try:
                files = store.entry(paths, LEGACY_ID, token)["files"]
            except (OSError, ValueError, KeyError):
                continue
            for name, digests in known.items():
                if "mods/" + name in files:
                    digests.add(files["mods/" + name]["sha256"])
        from . import protagonist_swap
        intent = state.get("pending")
        if (intent == "enable" or (not intent and state.get("enabled"))) and not protagonist_swap.preference(paths,legacy=True).exists():
            protagonist_swap.save_preference(paths, True,legacy=True)
        live = paths.player_for_engine("larp", "nvidia") / "mods"
        for name in reversed(_PLUGIN_FILES):
            file = store.safe_location(live / name)
            if store.ordinary(file):
                info = file.stat()
                owners = (state["owned"].get(name), state.get("replacing", {}).get(name))
                if [info.st_dev, info.st_ino] in owners and store.hash_file(file) in known[name]:
                    file.unlink()
            for digest in known[name]:
                if not store.HEX.fullmatch(digest):
                    continue
                blob = store.safe_location(record.parent / (digest + ".bin"))
                if store.ordinary(blob) and store.hash_file(blob) == digest:
                    blob.unlink()
        for rel in ("everyone-is-mandy", ""):
            folder = store.safe_location(live / rel)
            if rel in state.get("folders", []) and store.ordinary(folder, directory=True) and not any(folder.iterdir()):
                folder.rmdir()
        record.unlink()
        if not any(record.parent.iterdir()):
            record.parent.rmdir()
    if switching:
        del selection["pending"]
    if LEGACY_ID in selection.get("items", {}) or switching:
        selection.get("items", {}).pop(LEGACY_ID, None)
        store.save_choices(paths, selection)
