"""Regression for a same-cycle VBL suppression invisible to end-of-cycle coverage.

Current origin/main should fail only the ppu.vbl_suppressed expectation.
This is about event accounting in the NTSC model with alignment zero.
https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
"""
from pathlib import Path
import tempfile
import unittest


FIRST = 27392  # CPU cycle index, alignment zero, rendering off: a read there meets the flag
# The dot that the PPU is on when the CPU's first cycle starts (`clock::RELEASE_LEAD`).
# https://www.nesdev.org/wiki/PPU_power_up_state
LEAD = 6
# CPU index, (line, dot) at read_status, first VBL bit, second bit, suppressions
CASES = [(FIRST - 1, (240, 339), 0, 128, 0),
         (FIRST,     (241, 1),   0,   0, 1),
         (FIRST + 1, (241, 4), 128,   0, 0)]


def program(at):
    # LDX #21. Each Y loop goes 0 -> 255 -> ... -> 0, no page crossing.
    code = bytes.fromhex("a215 a000 88 d0fd ca d0f8")
    delay = at - 7 - (1 + 21 * (5 * 256 + 6)) - 3
    if delay & 1:
        code += bytes.fromhex("2400")
        delay -= 3
    code += b"\xea" * (delay // 2)
    code += bytes.fromhex("ad0220 2980 8500 ad0220 2980 8501")
    idle = 0x8000 + len(code)
    return code + b"\x4c" + idle.to_bytes(2, "little")


class VblObserver(unittest.TestCase):
    def test_schedule(self):
        target = 241 * 341 + 1
        for cycle, pos, left, right, losses in CASES:
            code = program(cycle)
            nop = code.index(bytes.fromhex("ad0220")) - 10
            counted = 7 + 2 + 21 * (2 + 256 * 2 + 255 * 3 + 2 + 2) + 20 * 3 + 2
            if code[10] == 0x24:
                counted += 3
                nop -= 2
            self.assertEqual(counted + 2 * nop + 3, cycle)
            # The flag's buffer freezes two master clocks into the cycle (tests/test_pin_clock.py).
            read = LEAD + (12 * cycle + 2) // 4
            end = LEAD + (12 * cycle + 12) // 4
            self.assertEqual(divmod(read % (262 * 341), 341), pos)
            self.assertEqual((int(read > target) * 128, int(read < target) * 128),
                             (left, right))
            self.assertEqual(int(read == target), losses)
            self.assertEqual(bool(read == target and end <= target), False)

    def test_vblank_suppression_event(self):
        from harness import ratnes
        from test_coverage import parse_coverage, rom_with_vectors
        with tempfile.TemporaryDirectory() as d:
            rom = Path(d) / "observe.nes"
            cov = Path(d) / "observe.cov"
            for cycle, (line, dot), left, right, losses in CASES:
                with self.subTest(cycle=cycle):
                    image = rom_with_vectors(program(cycle), nmi=0xc100, irq=0xc200)
                    rom.write_bytes(image)
                    r = ratnes("run", rom, "--cycles", FIRST + 50, "--peek", "0000,0001",
                               "--coverage", cov)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertIn(f"peek 0000={left:02X}".encode(), r.stdout)
                    self.assertIn(f"peek 0001={right:02X}".encode(), r.stdout)
                    _, _, stats = parse_coverage(cov)
                    self.assertEqual(stats["ppu.r2002.total"], 2)
                    self.assertEqual(stats[f"ppu.r2002.s{line:03}.d{dot:03}"], 1)
                    self.assertEqual(stats["ppu.nmi_suppressed"], losses)
                    self.assertEqual(stats["ppu.vbl_suppressed"], losses)


if __name__ == "__main__":
    unittest.main()
