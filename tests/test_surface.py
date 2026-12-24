"""UI input data contracts for the Club desktop and single-file builds."""
from pathlib import Path
import unittest
import hashlib
import re

from launcher.performance import _trend
from tools.make_distribution import UI_FILES


class SurfaceTests(unittest.TestCase):
    @staticmethod
    def point(**overrides):
        return dict(dict(time=None, gameFps=30, presentFps=60, generatedFps=30,
                         duration=1, frameMs=33, p95=33, usedMiB=3000), **overrides)

    def test_downsampling_preserves_peak_and_stall(self):
        data = [self.point() for _ in range(401)]
        data[1] = self.point(p95=120, usedMiB=7654)
        data[-1] = self.point(p95=90)
        trend = _trend(data)
        self.assertLessEqual(len(trend), 200)
        self.assertEqual(trend[0]['peakMiB'], 7654)
        self.assertEqual(sum(p['slowWindows'] for p in trend), 2)
        self.assertEqual(trend[-1]['slowWindows'], 1)

    def test_missing_is_distinct_from_zero(self):
        missing, zero = _trend([self.point(usedMiB=None, p95=None, generatedFps=None),
                                self.point(usedMiB=0, p95=66, generatedFps=0)])
        self.assertIsNone(missing['peakMiB'])
        self.assertIsNone(missing['generatedFps'])
        self.assertEqual(zero['peakMiB'], 0)
        self.assertEqual(zero['generatedFps'], 0)
        self.assertEqual(zero['slowWindows'], 0)
        self.assertEqual(_trend([]), [])

    def test_ui_resources(self):
        root = Path(__file__).resolve().parents[1]
        index = (root / 'ui/index.html').read_text('utf-8')
        for name in ('surface.css', 'surface.js', 'liquid-glass.css', 'liquid-glass.js'):
            self.assertIn('ui/' + name, UI_FILES)
            self.assertIn(name, index)
            self.assertTrue((root / 'ui' / name).is_file())

    def test_cover_wallpaper_is_available_offline_in_packed_host(self):
        from tools.make_distribution import ART
        from launcher.updates import managed
        root = Path(__file__).resolve().parents[1]
        from tools.community_art import generate
        community = dict(generate())
        gallery = (root / 'ui/experience.js').read_text('utf-8')
        files = re.findall(r'"(vi-[a-z]+\.jpg)"', gallery)
        self.assertGreaterEqual(len(files), 8)
        self.assertEqual(len(files), len(set(files)))
        self.assertEqual(set(files), {Path(asset).name for asset in ART if asset.startswith("ui/assets/vi-")})
        host = (root / 'desktop/PackedInterface.cs').read_text('utf-8')
        for file in files:
            with self.subTest(file=file):
                asset = 'ui/assets/' + file
                self.assertIn(asset, UI_FILES)
                self.assertTrue(managed(asset))
                artwork = (root / asset).read_bytes()
                if hashlib.sha256(artwork).hexdigest() != ART[asset]:
                    self.assertEqual(artwork, community[asset])
                self.assertIn(f'"/assets/{file}","image/jpeg"', host)

    def test_liquid_glass_is_bundled_with_attribution(self):
        from io import BytesIO
        from zipfile import ZipFile
        from tools.protect_interface import source_archive

        root = Path(__file__).resolve().parents[1]
        with ZipFile(BytesIO(source_archive(root))) as ui:
            for name in ('liquid-glass.js', 'liquid-glass.css'):
                self.assertEqual(ui.read(name), (root / 'ui' / name).read_bytes())
            self.assertIn(b'assets/club-coast.webp', ui.read('liquid-glass.js'))
        credits = (root / 'licenses' / 'INDEX.txt').read_text('utf-8')
        self.assertIn('Amir Mushich', credits)
        self.assertIn('amirmushich.com/lab/liquid-glass/tool/liquid-glass.js', credits)

