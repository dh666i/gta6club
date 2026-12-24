"""Use a common download cache and separate live files for each supported player."""
from .component_store import safe_location

LARP = ("larp", "nvidia")
VODKA = {("vodka", "nvidia"), ("vodka", "amd")}
SUPPORTED = {*VODKA, LARP}


def current(paths):
    return paths.selected_engine, paths.selected_larp_variant


def home(paths):
    scope = current(paths)
    if scope not in SUPPORTED:
        raise ValueError("此扩展适用于 VODKA 或 NVIDIA 版 LARP。")
    return paths.player_for_engine(*scope)


def record(paths, original):
    # Preserve existing LARP settings, including user hotkeys and recovery records.
    if paths.selected_engine == "vodka":
        original = original.parent / "vodka" / original.name
    return safe_location(original)
