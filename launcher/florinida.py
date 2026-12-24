"""Florinida FR Simplified Chinese for LARP story mode."""
from . import mod_scope
from . import component_store as store, work_input, optional_assets
from .paths import read_json
from .settings import _bytes, _commit

ID = "florinida"
NAME = "Florinida FR · 巡警执勤"
VERSION = "v0.7.0-zh.1"
BUNDLE = "runtime/Extensions/" + ID
SOURCE = "459fd8830d2d88b3422d8f390b18d8865bef88183ae1af253348af5a79a3293e"
DLL = "Florinida FR.dll"
HUD = "FlorinidaHud.renderer"
FILES = {'Florinida FR-station.ini': {'bytes': 1466,
                              'sha256': 'ac52b84ece62dcb38fd70c28dce84f949ca8bd3816e0b48367a24b03b6cef08b'},
 'Florinida FR-streets.ini': {'bytes': 39914,
                              'sha256': '590a7ce85f84c055d7223d290f3fa7b1e347a6ff2ce5ad6cbb6b302c82932393'},
 'Florinida FR.dll': {'bytes': 74940928,
                      'sha256': '5b9e292baa0e2b0d0a3d3202c0d4edc5dc260cdb9148a9b42a7146fbddc1a0e4'},
 'Florinida FR.ini': {'bytes': 2277,
                      'sha256': '1c2e10d4e89ec8b8560a058f160759e8d6c9486e9931612de5ce84df631c5114'},
 'FlorinidaHud.renderer': {'bytes': 1438720,
                           'sha256': '6b75ea7c0acbc7dedde6057676c3e41a371ca79292d6afb11d06c82e1eb26748'},
 'VIbrantFR.asi': {'bytes': 217088,
                   'sha256': 'd5138d503bac28f89d6a31e323bcbd94fec014850d83da80f38084b0ae0b8773'}}
LIGHTS = "VIbrantFR.asi"
PREVIOUS = {
    DLL: {"bytes": 1062400, "sha256": "4714e775eaf164c3db001dddb96dd8076c7aefc65e39a450ebf33df8c94e41ae"},
    HUD: {"bytes": 689152, "sha256": "c05bf3b86ad64d25cdafcd00a56dac70b1a028a38b455a7ae21a413c9379034a"},
    "Florinida FR.ini": {"bytes": 1030, "sha256": "db6c60c84e36989ffe979e09bdeefcd1669f7e8379e65be56ad1df3b1d1b16cf"},
    "Florinida FR-station.ini": {"bytes": 1466, "sha256": "ac52b84ece62dcb38fd70c28dce84f949ca8bd3816e0b48367a24b03b6cef08b"},
}


def _record(paths):
    return mod_scope.record(paths, paths.local / "mod-library/florinida.json")


def enabled(paths):
    return read_json(_record(paths), {}).get("enabled") is True


def item(paths):
    folder = optional_assets.folder(paths, ID)
    ready = all(store.matches(store.safe_location(folder / name), spec)
                for name, spec in FILES.items())
    active = enabled(paths)
    detail = "故事模式按 T 打开警用电台，到警局执勤、接警和拦车。小键盘 6 定住、7 上铐。"
    detail += "小键盘 8 擒抱、/ 戒备，警车亮灯时按 F2 换灯效。"
    old = paths.local / "components/pinned/bd147fe14681e934153441aad756f6137025c416d2b00ccefea22c24a72a4a05"
    upgrade = not ready and (active or store.matches(store.safe_location(old / DLL), PREVIOUS[DLL]))
    return dict(id=ID, name=NAME, version="v0.1.1-zh.1" if upgrade else VERSION,
                update=upgrade, latest=VERSION, bundled=ready and folder == paths.bundle / BUNDLE,
                downloadBytes=optional_assets.archives()[ID][1].size, available=True,
                installed=ready, enabled=active, canToggle=ready or active, hotkey="T", description=detail)


def _apply(paths, wanted):
    from .radio_tools import _folders, _target
    active = enabled(paths)
    folder = mod_scope.home(paths) / "mods"
    edits = []
    if wanted:
        edits.extend(work_input.host_edits(paths, _target(paths)))
        for other in _folders(paths):
            if other != folder and store.safe_location(other / DLL).exists():
                raise ValueError("其他目录已有巡警插件，请先检查：" + str(other / DLL))
    for name, spec in FILES.items():
        dest = store.safe_location(folder / name)
        if not wanted:
            if active and name in (DLL, HUD, LIGHTS) and (store.matches(dest, spec) or name in PREVIOUS and store.matches(dest, PREVIOUS[name])):
                edits.append((dest, dest.read_bytes(), None))
            continue
        if dest.exists():
            if not store.ordinary(dest):
                raise ValueError("已有手动安装或改动过的巡警组件：" + str(dest))
            if name not in (DLL, HUD, LIGHTS):
                continue
            if active and store.matches(dest, spec):
                continue
            if not active or name not in PREVIOUS or not store.matches(dest, PREVIOUS[name]):
                raise ValueError("已有手动安装或改动过的巡警组件：" + str(dest))
        source = store.safe_location(optional_assets.folder(paths, ID, install=True) / name)
        if not store.matches(source, spec):
            raise ValueError("巡警组件校验失败：" + name)
        edits.append((dest, _bytes(dest), source.read_bytes()))
    record = _record(paths)
    edits.append((record, _bytes(record), store.canonical({"enabled": wanted})))
    _commit(edits)


def prepare(paths):
    if enabled(paths):
        # Offline starts can keep the previous working installation.
        base = mod_scope.home(paths) / "mods"
        if all(store.matches(store.safe_location(base / n), PREVIOUS[n]) for n in (DLL, HUD)) and not item(paths)["installed"]:
            return
        _apply(paths, True)


def set_enabled(paths, wanted):
    from .runtime import _operation, game_running
    if type(wanted) is not bool:
        raise ValueError("请选择开启或关闭巡警执勤。")
    with _operation(paths.local):
        if mod_scope.current(paths) not in mod_scope.SUPPORTED:
            raise ValueError("请切换到 VODKA 或 NVIDIA 版 LARP。")
        if game_running():
            raise ValueError("请先退出游戏。")
        if wanted:
            from . import vise
            if vise.PATROL in vise.selected(paths):
                raise ValueError("请先关闭莱奥尼达巡警，再开启 Florinida FR。")
        _apply(paths, wanted)
