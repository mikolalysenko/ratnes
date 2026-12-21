"""Synthetic counter-example and valid-variant tests for picture checkers.

Encodes every wrong and valid case from the independent review of
`tests/screen_pictures.py` (MMC1_A12/mmc1_a12.nes, nmi_sync/demo_pal.nes,
and scrolltest/scroll.nes) using synthetic frames built without ROM files.
"""
import os
import sys
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import screen_pictures as sp

W, H = 256, 240
BLUE = (0x00, 0x1F, 0xB2)
WHITE = (0xFF, 0xFF, 0xFF)
GRAY = (0x62, 0x62, 0x62)
MAP_COL = (0xAB, 0xAB, 0xAB)


def _run_mocked(fn, runner):
    with mock.patch.object(sp, "_run_png_with_args", side_effect=runner):
        return fn("unused.nes", wall_timeout=1)


def _mmc1_frame(gray_start=None, gray_end=None):
    rows = [[BLUE] * W for _ in range(H)]
    if gray_start is not None and gray_end is not None:
        for y in range(gray_start, gray_end):
            rows[y] = [GRAY] * W
    return rows


def _pal_frame(left_x, width=20):
    rows = [[sp.BLACK] * W for _ in range(H)]
    # demo_pal.s:95-100: top sprite y=119 x=82..105, bottom sprite y=123 x=84..105.
    for x in range(82, 106):
        rows[119][x] = WHITE
    for x in range(84, 106):
        rows[123][x] = WHITE
    # Right vertical sprite bar x=98..105.
    for x in range(98, 106):
        rows[121][x] = WHITE
    for x in range(left_x, min(W, left_x + width)):
        rows[121][x] = WHITE
    return rows


def _scroll_pair(
    backdrop=sp.BLACK,
    split_y=192,
    top_scroll_px=12,
    bot_shift=0,
    clip_left8=True,
    clip_bot_left=False,
):
    f0 = [[backdrop] * W for _ in range(H)]
    f1 = [[backdrop] * W for _ in range(H)]
    for y in range(0, split_y):
        for x in range(8 if clip_left8 else 0, W):
            if ((x // 8) + (y // 8)) % 2 == 0:
                f0[y][x] = MAP_COL
            if (((x + top_scroll_px) // 8) + (y // 8)) % 2 == 0:
                f1[y][x] = MAP_COL
    # paneltext2 row 0 (spaces) is split_y+1..split_y+8; row 1 starts at split_y+9,
    # with its first non-black RGB row at split_y+10 (fine Y = 1; row 0 of tile $1D
    # uses $1D black and letter glyphs have blank row 0).
    p_start = split_y + 10
    x0 = 8 if clip_bot_left else 5
    for y in range(p_start, min(H, p_start + 20)):
        for x in range(x0, 240):
            if (x + y) % 3 == 0:
                f0[y][x] = WHITE
                if 0 <= x + bot_shift < W:
                    f1[y][x + bot_shift] = WHITE
    return f0, f1


class Mmc1A12CheckerTests(unittest.TestCase):
    def _run(self, base, up):
        return _run_mocked(
            sp.check_mmc1_a12,
            lambda p, fr, movie_lines=None, **kw: ((W, H, up if movie_lines else base, ""), None),
        )

    def test_valid_variants(self):
        cases = [
            ("15->25 (+10)", (135, 150), (135, 160)),
            ("16->27 (+11)", (135, 151), (135, 162)),
            ("18->31 (+13)", (135, 153), (135, 166)),
        ]
        for label, b_rng, u_rng in cases:
            with self.subTest(label=label):
                self.assertEqual(self._run(_mmc1_frame(*b_rng), _mmc1_frame(*u_rng)), "pass")

    def test_rejects_wrong_outputs(self):
        cases = [
            ("0 gray rows (frozen)", _mmc1_frame(), _mmc1_frame()),
            ("2x-tall bar (35->55 rows)", _mmc1_frame(135, 170), _mmc1_frame(135, 190)),
            ("bar starts 30 lines early", _mmc1_frame(105, 150), _mmc1_frame(105, 160)),
            ("Up grows by only +6", _mmc1_frame(135, 150), _mmc1_frame(135, 156)),
            ("Up ignored (no growth)", _mmc1_frame(135, 151), _mmc1_frame(135, 151)),
            ("Up extends below y=165", _mmc1_frame(135, 153), _mmc1_frame(135, 167)),
            ("gray row below y=153 on base", _mmc1_frame(135, 155), _mmc1_frame(135, 166)),
        ]
        for label, base, up in cases:
            with self.subTest(label=label):
                self.assertTrue(self._run(base, up).startswith("fail "), label)


class DemoPalCheckerTests(unittest.TestCase):
    def _run(self, xs, width=20):
        frames = {120 + i: _pal_frame(xs[i], width=width) for i in range(4)}
        return _run_mocked(
            sp.check_nmi_sync_pal,
            lambda p, fr, **kw: ((W, H, frames[fr], ""), None),
        )

    def test_valid_pal_reset_offsets_and_diagram3(self):
        cases = [
            ("reset_off=0", [82, 83, 82, 83]),
            ("reset_off=2", [82, 84, 82, 84]),
            ("reset_off=4", [83, 84, 83, 84]),
            ("reset_off=6", [83, 85, 83, 85]),
            ("Diagram 3", [84, 85, 84, 85]),
        ]
        for label, xs in cases:
            with self.subTest(label=label):
                self.assertEqual(self._run(xs), "pass", f"{label}: {xs}")

    def test_rejects_wrong_outputs(self):
        cases = [
            ("1 px left (ratnes)", [83, 81, 83, 81], 20),
            ("no alternation", [82, 82, 82, 82], 20),
            ("irregular jiggle", [82, 84, 83, 82], 20),
            ("shift > 2 px", [82, 85, 82, 85], 20),
            ("lo > 84", [85, 86, 85, 86], 20),
            ("monochrome never turns off", [82, 83, 82, 83], 174),
        ]
        for label, xs, width in cases:
            with self.subTest(label=label):
                self.assertTrue(self._run(xs, width=width).startswith("fail "), label)


class ScrolltestCheckerTests(unittest.TestCase):
    def _run(self, f0, f1):
        return _run_mocked(
            sp.check_scrolltest,
            lambda p, fr, movie_lines=None, **kw: ((W, H, f1 if movie_lines else f0, ""), None),
        )

    def test_valid_real_backdrop_render(self):
        f0, f1 = _scroll_pair(backdrop=sp.BLACK, split_y=192, top_scroll_px=12)
        self.assertEqual(self._run(f0, f1), "pass")

    def test_rejects_wrong_outputs(self):
        solid_gray = [[sp.BACKDROP_GRAY] * W for _ in range(H)]
        solid_black = [[sp.BLACK] * W for _ in range(H)]
        frozen0, frozen1 = _scroll_pair(backdrop=sp.BLACK, split_y=192, top_scroll_px=0)
        frozen1[10][100] = (0xFF, 0x00, 0x00)
        cases = [
            ("solid #626262 hung screen", (solid_gray, solid_gray)),
            ("solid BLACK blank screen", (solid_black, solid_black)),
            ("wrong backdrop BACKDROP_GRAY ($00)", _scroll_pair(backdrop=sp.BACKDROP_GRAY, split_y=192, top_scroll_px=12)),
            ("split 1 line late (y=193)", _scroll_pair(backdrop=sp.BLACK, split_y=193, top_scroll_px=12)),
            ("split 4 lines late (y=196)", _scroll_pair(backdrop=sp.BLACK, split_y=196, top_scroll_px=12)),
            ("split 5 lines early (y=187)", _scroll_pair(backdrop=sp.BLACK, split_y=187, top_scroll_px=12)),
            ("split 1 line early (y=191)", _scroll_pair(backdrop=sp.BLACK, split_y=191, top_scroll_px=12)),
            ("top frozen + 1 glitched px", (frozen0, frozen1)),
            ("bottom panel scrolls with top", _scroll_pair(backdrop=sp.BLACK, split_y=192, top_scroll_px=12, bot_shift=4)),
            ("top left-8px clip off", _scroll_pair(backdrop=sp.BLACK, split_y=192, top_scroll_px=12, clip_left8=False)),
            ("bottom left-8px clip on", _scroll_pair(backdrop=sp.BLACK, split_y=192, top_scroll_px=12, clip_bot_left=True)),
        ]
        for label, (f0, f1) in cases:
            with self.subTest(label=label):
                self.assertTrue(self._run(f0, f1).startswith("fail "), label)


if __name__ == "__main__":
    unittest.main()
