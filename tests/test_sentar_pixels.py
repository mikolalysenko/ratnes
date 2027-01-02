"""Differential checks for the optional picture library and Python palette path."""
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.release.check_pixels import check
from tools.sentar.cli import arguments
from tools.sentar.vision import Matcher, Renderer
from tools.video import pixels
from tools.video.pipe_client import pixels_to_rgb24


class Pictures(unittest.TestCase):
    def test_palette(self):
        rng = random.Random(916)
        lut = [rng.randbytes(3) for _ in range(512)]
        for mask in (0xff, 0x1ff, 0xffff):
            values = [rng.getrandbits(16) & mask for _ in range(pixels.COUNT)]
            frame = b"".join(i.to_bytes(2, "little") for i in values)
            expected = b"".join(lut[i & 511] for i in values)
            self.assertEqual(pixels_to_rgb24(frame, lut), expected)
            self.assertEqual(Renderer(lut).rgb(frame), expected)


@unittest.skipUnless(shutil.which("cc") and sys.platform != "win32", "needs a Unix C compiler")
class Kernels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="sentar pixels ")
        cls.addClassCleanup(tmp.cleanup)
        lib = Path(tmp.name, "test.so")
        subprocess.run(["cc", "-O3", "-std=c11", "-fPIC", "-shared", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tools/video/pixels.c"), "-o", str(lib)], check=True)
        cls.kernel = pixels.Native(lib)

    def test_scalar(self):
        check(self.kernel)
        with self.assertRaises(ValueError):
            self.kernel.rgb(b"", bytes(1536))
        with self.assertRaises(ValueError):
            self.kernel.compare(bytes(122880), bytes(1536), bytes(184320), b"", 0, 0)
        with self.assertRaises(ValueError):
            self.kernel.delta(b"one", b"four")
        with self.assertRaises(ValueError):
            self.kernel.luma(b"four")

    def test_equal_scores(self):
        rng = random.Random(916)
        lut = [rng.randbytes(3) for _ in range(512)]
        frame = rng.randbytes(2 * pixels.COUNT)
        renderer = Renderer(lut)
        rgb = renderer.rgb(frame)
        modified = bytearray(rgb)
        for _ in range(20):
            modified[rng.randrange(len(rgb))] ^= 37
        pictures = [rgb, bytes(modified), rng.randbytes(len(rgb))]

        class Capture:
            def picture(self, index):
                return pictures[index]

        groups = [[0], [1], [0, 1], [1, 2], [], [0, 0]]
        for extra in ([], ["--exhaustive", "0"], ["--exhaustive", "45", "--outliers", "10"],
                      ["--metric", "luma"], ["--shift", "1"], ["--backtrack", "1"]):
            for ignore in ([], ["--ignore", "14,20,25,30"]):
                options = arguments().parse_args(["game.nes", "clip.mkv", "-o", "out.rnm", *extra, *ignore])
                with self.subTest(extra=extra, ignore=ignore):
                    scores = []
                    for fast in (None, self.kernel):
                        with patch.object(pixels, "native", return_value=fast):
                            matcher = Matcher(Capture(), groups, renderer, options)
                            scores.append([matcher.compare(i, frame) for i in range(len(groups))])
                    self.assertEqual(*scores)
