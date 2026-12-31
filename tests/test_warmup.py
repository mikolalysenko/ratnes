"""Tests for PPU power-on/reset write-lockout ("warm-up") end timing.

Hardware references:
- https://www.nesdev.org/wiki/PPU_power_up_state
- https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
- https://www.nesdev.org/wiki/PPU_frame_timing
- Visual 2C02 (`after_reset_reg` / `_res2` cleared by `vbl_clear_flags` = `++vpos_eq_261_3`)

The internal reset signal holding $2000/$2001/$2005/$2006 (and `w` / fine X)
clear releases at dot 1 of the pre-render scanline (scanline 261 on NTSC 2C02;
scanline 311 on PAL 2C07 and Dendy UA6538) — on the exact same signal that
clears the VBlank, sprite 0 hit, and sprite overflow flags.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

from harness import PPUCHECK, RATNES, ines, ratnes

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "hwtests"))
import cold

PRE_RENDER_LINE = {"ntsc": 261, "pal": 311, "dendy": 311}
FRAME_DOTS = {"ntsc": 262 * 341, "pal": 312 * 341, "dendy": 312 * 341}

TRACE_RE = re.compile(
    r"^([0-9A-F]{4})\s+A:([0-9A-F]{2})\s+.*PPU:\s*(\d+),\s*(\d+)\s+CYC:(\d+)$"
)


def _run_ppucheck(region, *cmds):
    rom_bytes = ines(b"\xEA")
    with tempfile.TemporaryDirectory() as tmp:
        rom_path = os.path.join(tmp, "test.nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        res = subprocess.run(
            [PPUCHECK, rom_path, "--region", region],
            input=("\n".join(cmds) + "\n").encode(),
            capture_output=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise AssertionError(
                f"ppucheck ({region}) failed rc={res.returncode}: "
                f"{res.stderr.decode(errors='replace')}"
            )
        return res.stdout.decode(errors="replace").strip().splitlines()


def _parse_state(line):
    out = {}
    for tok in line.split():
        k, v = tok.split("=", 1)
        out[k] = v
    return out


def _emit_delay(code, cycles):
    """Appends 6502 instructions taking `cycles` CPU cycles (single page,
    `cycles >= 16`). Clobbers X and Y."""
    assert cycles >= 16
    rem = cycles
    if rem >= 1020:
        outer = (rem - 16) // 1001
        assert 1 <= outer <= 255
        code.extend((
            0xA0, outer,  # LDY #outer
            0xA2, 199,    # outer_loop: LDX #199
            0xCA,         # inner_loop: DEX
            0xD0, 0xFD,   # BNE inner_loop (-3)
            0x88,         # DEY
            0xD0, 0xF8,   # BNE outer_loop (-8)
        ))
        rem -= outer * 1001 + 1
    if rem >= 10:
        k = (rem - 4) // 5
        assert 1 <= k <= 255
        code.extend((
            0xA2, k,      # LDX #k
            0xCA,         # loop: DEX
            0xD0, 0xFD,   # BNE loop (-3)
        ))
        rem -= 5 * k + 1
    assert 2 <= rem <= 9, f"unexpected tail {rem}"
    if rem & 1:
        code.extend((0x24, 0x00))  # BIT $00 (3 cycles)
        rem -= 3
    code.extend([0xEA] * (rem // 2))  # NOP (2 cycles each)


def _build_prerender_nmi_rom(delay_cycles):
    """Synthetic NROM ROM reproducing docs/compare-sweep.md section 4 finding 2.

    Polls $2002 bit 7 until the first VBlank, delays `delay_cycles` CPU cycles,
    writes $80 to $2000 (enabling NMI) once, and spins forever. The NMI handler
    at $C100 increments $00 and returns.

    Returns `(rom_bytes, sta_2000_pc)`.
    """
    code = bytearray([
        0x78,             # SEI
        0xD8,             # CLD
        0xA2, 0xFF,       # LDX #$FF
        0x9A,             # TXS
        0xA9, 0x00,       # LDA #$00
        0x85, 0x00,       # STA $00
        0x24, 0x00,       # BIT $00 (keeps the 7-cycle vwait loop off the dot that sets the flag, on both)
        # vwait ($C00B): poll $2002 bit 7 until first VBlank
        0x2C, 0x02, 0x20, # BIT $2002
        0x10, 0xFB,       # BPL vwait (-5)
    ])
    _emit_delay(code, delay_cycles)
    code.extend((0xA9, 0x80))  # LDA #$80
    sta_pc = 0xC000 + len(code)
    code.extend((0x8D, 0x00, 0x20))  # STA $2000
    spin_pc = 0xC000 + len(code)
    code.extend((0x4C, spin_pc & 0xFF, (spin_pc >> 8) & 0xFF))  # JMP spin
    assert len(code) < 0x100, "reset code must fit in page $C0xx"

    nmi = bytes([
        0xE6, 0x00,       # INC $00
        0x40,             # RTI
    ])

    prg = bytearray([0xEA] * 16384)
    prg[0x0000:len(code)] = code
    prg[0x0100:0x0100 + len(nmi)] = nmi
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg, mapper=0), sta_pc


def _parse_peeks(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[k] = int(v, 16)
    return out


def _first_trace_at(stdout_bytes, pc_hex):
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        m = TRACE_RE.match(line.strip())
        if m and m.group(1) == pc_hex:
            return {
                "pc": m.group(1),
                "scanline": int(m.group(3)),
                "dot": int(m.group(4)),
                "cyc": int(m.group(5)),
            }
    return None


class WarmupEdgeTests(unittest.TestCase):
    """Exact dot-level verification of the warm-up lockout edge at (pre_render_line, 1)."""

    def _check_region_edge(self, region):
        pre = PRE_RENDER_LINE[region]

        # 1. The end of the line before (pre - 1, 340): warming_up is 1, and writes to $2000, $2001,
        #    $2005 and $2006 are ignored. It is still 1 at (pre, 1), before that dot ticks.
        # 2. Tick dot 1 -> (pre, 2): warming_up clears to 0 on the exact same dot as vbl.
        #    Writes to $2000, $2001, $2005, $2006 immediately take effect.
        out = _run_ppucheck(
            region,
            f"t {pre * 341 - 1}",  # now at (pre - 1, 340), before that dot ticks
            "pos",
            "state",
            "w 0 0x83",
            "w 1 0x18",
            "w 5 0x12",
            "w 6 0x20",
            "state",
            "t 2",               # run dots 340 and 0 -> now at (pre, 1), just BEFORE edge
            "pos",
            "state",
            "state",
            "nmi",
            "t 1",               # run dot 1 -> THE EDGE; now at (pre, 2)
            "pos",
            "state",
            "w 0 0x83",          # sets nt=3 (t bits 11-10 = 0x0C00) and NMI enable
            "w 5 0x12",          # 1st write: fine_x=2, coarse_x=2, w=1
            "w 6 0x20",          # 2nd write: low byte = 0x20 -> t=0x0C20, v=0x0C20, w=0
            "w 3 0x42",          # OAMADDR = 0x42
            "w 1 0x18",          # enable rendering (takes effect within two dots)
            "state",
            "t 260",             # advance past dot 257 of pre-render line -> OAMADDR clears if rendering on
            "state",
        )
        self.assertEqual(out[0], f"{pre - 1} 340 0")
        st_d0_before = _parse_state(out[1])
        self.assertEqual(st_d0_before["warm"], "1")
        self.assertEqual(st_d0_before["vbl"], "1")

        st_d0_after = _parse_state(out[2])
        self.assertEqual(st_d0_after["warm"], "1")
        self.assertEqual(st_d0_after["t"], "0000")
        self.assertEqual(st_d0_after["v"], "0000")
        self.assertEqual(st_d0_after["x"], "0")
        self.assertEqual(st_d0_after["w"], "0")

        self.assertEqual(out[3], f"{pre} 1 0")
        st_d1_before = _parse_state(out[4])
        self.assertEqual(st_d1_before["warm"], "1", f"{region}: warm must stay 1 before ({pre}, 1)")
        self.assertEqual(st_d1_before["vbl"], "1", f"{region}: vbl must stay 1 before ({pre}, 1)")

        st_d1_after_writes = _parse_state(out[5])
        self.assertEqual(st_d1_after_writes["warm"], "1")
        self.assertEqual(st_d1_after_writes["t"], "0000", f"{region}: writes before line {pre} must be ignored")
        self.assertEqual(st_d1_after_writes["v"], "0000")
        self.assertEqual(st_d1_after_writes["x"], "0")
        self.assertEqual(st_d1_after_writes["w"], "0")
        self.assertEqual(out[6], "0", f"{region}: $2000 write before line {pre} must not assert NMI")

        self.assertEqual(out[7], f"{pre} 2 0")
        st_d2 = _parse_state(out[8])
        self.assertEqual(st_d2["warm"], "0", f"{region}: warm must clear on ({pre}, 1)")
        self.assertEqual(st_d2["vbl"], "0", f"{region}: vbl must clear on ({pre}, 1)")

        st_d2_written = _parse_state(out[9])
        self.assertEqual(st_d2_written["warm"], "0")
        self.assertEqual(st_d2_written["t"], "0C20", f"{region}: $2000/$2005/$2006 writes at ({pre}, 2) must apply")
        self.assertEqual(st_d2_written["v"], "0C20")
        self.assertEqual(st_d2_written["x"], "2")
        self.assertEqual(st_d2_written["w"], "0")
        self.assertEqual(st_d2_written["oam"], "42")

        st_after_257 = _parse_state(out[10])
        self.assertEqual(st_after_257["oam"], "00", f"{region}: $2001 write at ({pre}, 2) must enable rendering")

        # Verify $2000 bit 7 written at (pre, 2) enables NMI on the very next VBlank.
        vbl_line = 291 if region == "dendy" else 241
        dots_to_next_vbl = (341 - 2) + vbl_line * 341 + 2
        out_nmi = _run_ppucheck(
            region,
            f"t {pre * 341 + 2}",  # at (pre, 2), just after dot 1
            "w 0 0x80",
            f"t {dots_to_next_vbl}",
            "nmi",
        )
        self.assertEqual(out_nmi, ["1"], f"{region}: $2000 NMI enable at ({pre}, 2) must fire next VBlank")

    def test_ntsc_warmup_clears_at_prerender_dot_1(self):
        self._check_region_edge("ntsc")

    def test_pal_warmup_clears_at_prerender_dot_1(self):
        self._check_region_edge("pal")

    def test_dendy_warmup_clears_at_prerender_dot_1(self):
        self._check_region_edge("dendy")

    def test_a_write_that_is_under_way_counts(self):
        """The CPU's byte is on the bus for about two dots, so a write just before dot 1 is still there when the registers are let
        go. The two simulated chips have the same (tools/hwtests/cold.py, RELEASE 29657)."""
        for region in ("ntsc", "pal", "dendy"):
            pre = PRE_RENDER_LINE[region]
            for dot in (0, 1):
                with self.subTest(region=region, dot=dot):
                    out = _run_ppucheck(region, f"t {pre * 341 + dot}", "w 5 0x34", "state", "t 2", "state")
                    self.assertEqual(_parse_state(out[0])["w"], "1")
                    self.assertEqual(_parse_state(out[1])["warm"], "0")
                    self.assertEqual(_parse_state(out[1])["w"], "1")
                    # The flag of the vertical blank goes in the same dot, so it asks for no interrupt (INTERRUPT 29657).
                    vbl_line = 291 if region == "dendy" else 241
                    later = (341 - dot - 2) + vbl_line * 341 + 2
                    out = _run_ppucheck(region, f"t {pre * 341 + dot}", "w 0 0x80", "nmi", "t 2", "nmi", f"t {later}", "nmi")
                    self.assertEqual(out, ["0", "0", "1"])

    def test_reset_rearms_warmup_until_next_prerender_dot_1(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                pre = PRE_RENDER_LINE[region]
                out = _run_ppucheck(
                    region,
                    f"t {pre * 341 + 2}",  # past first (pre, 1) -> warm=0
                    "state",
                    "reset",               # re-arms warm=1 and restarts the beam at (0, 6)
                    "state",
                    "w 5 0x34",
                    "state",
                    f"t {pre * 341 - 1 - 6}",  # to the end of the line before (pre, 1) again
                    "pos",
                    "state",
                    "w 5 0x34",
                    "state",
                    "t 3",                 # dot 1 clears warm again
                    "state",
                    "w 5 0x34",
                    "state",
                )
                self.assertEqual(_parse_state(out[0])["warm"], "0")
                self.assertEqual(_parse_state(out[1])["warm"], "1")
                self.assertEqual(_parse_state(out[2])["w"], "0")
                self.assertEqual(out[3], f"{pre - 1} 340 0")
                self.assertEqual(_parse_state(out[4])["warm"], "1")
                self.assertEqual(_parse_state(out[5])["w"], "0")
                self.assertEqual(_parse_state(out[6])["warm"], "0")
                self.assertEqual(_parse_state(out[7])["w"], "1")


class ChipTests(unittest.TestCase):
    """The end of the warm-up to the CPU cycle, and the buffer behind $2007 until then, as two simulated chips have them in four
    places of the clocks (tools/hwtests/cold.py)."""

    def test_like_the_simulated_chips(self):
        expected = cold.read_expected()
        found = cold.answers(lambda *a: cold.ask_ratnes(RATNES, *a), 2, True)
        self.assertEqual({name: [b.hex() for b in left] for name, left in found.items()},
                         {name: [b.hex() for b in left] for name, left in expected.items()})


class SweepWarmupReproductionTests(unittest.TestCase):
    """Full-console synthetic reproduction of docs/compare-sweep.md section 4 finding 2.

    A ROM that polls $2002 for frame 0 VBlank, delays onto the pre-render line
    after dot 1, writes $80 to $2000, and spins waiting for NMI must receive
    NMIs on subsequent frames (NMI counter $00 advances [0, 0, 1, 2, 3, 4]).
    Writing $2000 before pre-render dot 1 must still be ignored ($00 stays 0).
    """

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _save(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_sweep_repro_ntsc_enable_nmi_on_prerender_line(self):
        # NTSC VBlank is 20 lines (2,273.33 CPU cycles); pre-render line 261 is
        # 113.67 CPU cycles. Delay 2,310 cycles lands ~37 cycles (~111 dots)
        # into pre-render line 261, strictly after dot 1 and well before wrap.
        rom_bytes, sta_pc = _build_prerender_nmi_rom(delay_cycles=2310)
        rom = self._save("repro_ntsc.nes", rom_bytes)

        # Verify STA $2000 executes on scanline 261 after dot 1 and before wrap.
        tr = ratnes("run", rom, "--region", "ntsc", "--frames", 2, "--trace")
        self.assertEqual(tr.returncode, 0, tr.stderr.decode(errors="replace"))
        hit = _first_trace_at(tr.stdout, f"{sta_pc:04X}")
        self.assertIsNotNone(hit, "STA $2000 never executed")
        self.assertEqual(hit["scanline"], 261, f"expected pre-render line 261, got {hit}")
        self.assertGreater(hit["dot"], 1, f"expected STA $2000 after dot 1, got {hit}")
        self.assertLess(hit["dot"], 330, f"expected STA $2000 before frame wrap, got {hit}")

        # NMI counter at $00 must advance each frame once NMI fires: [0, 0, 1, 2, 3, 4].
        counts = []
        for frames in range(1, 7):
            res = ratnes("run", rom, "--region", "ntsc", "--frames", frames, "--peek", "0000")
            self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
            counts.append(_parse_peeks(res.stdout)["0000"])
        self.assertEqual(counts, [0, 0, 1, 2, 3, 4])

    def test_sweep_repro_before_prerender_dot_1_still_ignored(self):
        # Delay 2,200 cycles lands on scanline 260 (strictly before (261, 1));
        # STA $2000 = $80 must still be ignored during warm-up.
        rom_bytes, sta_pc = _build_prerender_nmi_rom(delay_cycles=2200)
        rom = self._save("repro_ntsc_early.nes", rom_bytes)

        tr = ratnes("run", rom, "--region", "ntsc", "--frames", 2, "--trace")
        self.assertEqual(tr.returncode, 0, tr.stderr.decode(errors="replace"))
        hit = _first_trace_at(tr.stdout, f"{sta_pc:04X}")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["scanline"], 260, f"expected scanline 260 before edge, got {hit}")

        res = ratnes("run", rom, "--region", "ntsc", "--frames", 6, "--peek", "0000")
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        self.assertEqual(_parse_peeks(res.stdout)["0000"], 0)

    def test_sweep_repro_pal_and_dendy_enable_nmi_on_prerender_line(self):
        # PAL: 70 VBlank lines = 7,459.38 cycles -> 7,500 lands on line 311 after dot 1;
        #      7,400 lands on line 310 before (311, 1).
        # Dendy: 20 VBlank lines (291..310) = 2,273.33 cycles -> 2,310 lands on line 311;
        #        2,200 lands on line 310 before (311, 1).
        for region, delay_after, delay_before in (
            ("pal", 7500, 7400),
            ("dendy", 2310, 2200),
        ):
            with self.subTest(region=region):
                rom_ok_bytes, sta_ok = _build_prerender_nmi_rom(delay_cycles=delay_after)
                rom_ok = self._save(f"repro_{region}_ok.nes", rom_ok_bytes)
                tr_ok = ratnes("run", rom_ok, "--region", region, "--frames", 2, "--trace")
                self.assertEqual(tr_ok.returncode, 0, tr_ok.stderr.decode(errors="replace"))
                hit_ok = _first_trace_at(tr_ok.stdout, f"{sta_ok:04X}")
                self.assertIsNotNone(hit_ok)
                self.assertEqual(hit_ok["scanline"], 311)
                self.assertGreater(hit_ok["dot"], 1)
                self.assertLess(hit_ok["dot"], 330)

                res_ok = ratnes("run", rom_ok, "--region", region, "--frames", 6, "--peek", "0000")
                self.assertEqual(res_ok.returncode, 0, res_ok.stderr.decode(errors="replace"))
                self.assertEqual(_parse_peeks(res_ok.stdout)["0000"], 4)

                rom_early_bytes, sta_early = _build_prerender_nmi_rom(delay_cycles=delay_before)
                rom_early = self._save(f"repro_{region}_early.nes", rom_early_bytes)
                tr_early = ratnes("run", rom_early, "--region", region, "--frames", 2, "--trace")
                self.assertEqual(tr_early.returncode, 0, tr_early.stderr.decode(errors="replace"))
                hit_early = _first_trace_at(tr_early.stdout, f"{sta_early:04X}")
                self.assertIsNotNone(hit_early)
                self.assertEqual(hit_early["scanline"], 310)

                res_early = ratnes("run", rom_early, "--region", region, "--frames", 6, "--peek", "0000")
                self.assertEqual(res_early.returncode, 0, res_early.stderr.decode(errors="replace"))
                self.assertEqual(_parse_peeks(res_early.stdout)["0000"], 0)


if __name__ == "__main__":
    unittest.main()
