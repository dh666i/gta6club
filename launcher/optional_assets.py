"""Pinned CNB assets shared by the player, extension manager and release tooling."""
from pathlib import Path
import os

from . import component_store as store


SOURCES = {
    'runtime/Extensions/mandy-love/source.zip': 'Mandy-Love-7b5c5c3-source.zip',
    'runtime/Extensions/florinida/source.zip': 'Florinida-FR-v0.7.0-zh-r1-source.zip',
    'runtime/Extensions/vise/source.zip': 'VISE-Patrol-zh-r3-source.zip',
}


def package(name, size, digest, files=None):
    from .visual_packages import Package
    members = {key: (value['bytes'], value['sha256']) for key, value in (files or {}).items()}
    return Package(name, size, digest, members)


def archives():
    from . import florinida, protagonist_swap, runtime
    from .mods import VICETRACK
    return {
        'fps': (Path(runtime.FPS_PLAYER).parent.as_posix(), package(
            'larp-v1.3.1-club-fps-r1.zip', 6995340,
            '331cf80c49f165cca5ac6e6ce80dd81f99aaffad00902e5318a84f8fe11fdf85',
            {'larp.exe': runtime.FPS_BUILD})),
        'vicetrack': (Path(VICETRACK['bundled']).parent.as_posix(), package(
            'ViceTrack-v1.0.1-zh-r1.zip', 251709,
            '971db620618d57609efcca1a2a75b31bc1001afb92c09900b39f772d8525b77e',
            {VICETRACK['file']: dict(bytes=VICETRACK['size'], sha256=VICETRACK['sha256'])})),
        protagonist_swap.ID: (protagonist_swap.BUNDLE, package(
            'Mandy-Love-7b5c5c3-r1.zip', 311150,
            '0d68bf18d9c63a07a62674f1595af23b8a5ebcb01fed42894ba881825dd2123a', protagonist_swap.FILES)),
        florinida.ID: (florinida.BUNDLE, package(
            'Florinida-FR-v0.7.0-zh-r1.zip', 66062311,
            'dd0af3917a27a700c915d2d286a190237d3d91f492f0f971e53600c3feaaa99d', florinida.FILES)),
    }


def folder(paths, ident, *, install=False, report=None):
    from . import visual_packages
    from .fidelityfx import _install_lock
    from .online_updates import sole_cnb
    relative, archive = archives()[ident]
    current = paths.bundle / relative
    if visual_packages.complete(current, archive.files):
        return current
    cached = store.safe_location(paths.local / 'components/pinned' / archive.sha256)
    if visual_packages.complete(cached, archive.files):
        return cached
    for base in store.previous_bundles(paths):
        previous = base / relative
        if visual_packages.complete(previous, archive.files):
            return previous
    if install:
        if not sole_cnb(paths.bundle):
            raise ValueError('内置组件缺失，请重新打开完整的 Club。')
        cached.mkdir(parents=True, exist_ok=True)
        with _install_lock(cached, '该组件正在准备，请稍后重试。'):
            visual_packages.install(paths, cached, [archive], report=report)
    return cached


def archive_file(paths, relative, archive, *, install=False, report=None):
    """Keep the verified ZIP for resources that have their own extraction rules."""
    from . import visual_packages
    from .fidelityfx import _install_lock
    from .online_updates import sole_cnb
    spec = dict(bytes=archive.size, sha256=archive.sha256)
    current = store.previous_asset(paths, relative, spec)
    if store.matches(current, spec):
        return current
    from .component_sources import local_folder
    local = local_folder()
    if local and store.matches(store.safe_location(local / archive.name), spec):
        return local / archive.name
    # safe_location checks every ancestor, including the cache directory.
    cache = paths.local / 'components/pinned' / archive.sha256
    target = store.safe_location(cache / archive.name)
    if install and not store.matches(target, spec):
        if not sole_cnb(paths.bundle):
            raise ValueError('请先更新启动器再下载。')
        cache.mkdir(parents=True, exist_ok=True)
        with _install_lock(cache, '该组件正在准备，请稍后重试。'):
            if not store.matches(target, spec):
                part = visual_packages.fetch_archive(paths, archive, cache, report=report)
                if not store.matches(part, spec):
                    raise ValueError('组件校验失败，请重新下载。')
                os.replace(part, target)
    return target
