"""Per-region console timing tests (NTSC 2A03/2C02, PAL 2A07/2C07, Dendy UA6527P/UA6538).

Pins issue #27 (Dendy vertical blank starts on line 291: 240 visible, 51 post-render,
20 vblank, 1 pre-render) across full console execution via `ratnes run`:
- CPU cycle of the first vblank and first NMI after power-on, per region.
- CPU cycles from the vblank flag rising to it being cleared on the pre-render line
  (20 lines NTSC = ~2,273 cycles, 70 lines PAL = ~7,459 cycles, 20 lines Dendy = ~2,273 cycles).

References:
- https://www.nesdev.org/wiki/Cycle_reference_chart
- https://www.nesdev.org/wiki/PPU_frame_timing
"""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes
import screen_pictures

TRACE_RE = re.compile(
    r"^([0-9A-F]{4})\s+A:([0-9A-F]{2})\s+.*PPU:\s*(\d+),\s*(\d+)\s+CYC:(\d+)$"
)


def emit_delay(code, cycles):
    """Appends 6502 instructions taking `cycles` CPU cycles (must stay within one page,
    and `cycles >= 16`). Clobbers X and Y."""
    assert cycles >= 16
    rem = cycles
    # Outer loop: LDY #outer (2) + outer * (LDX #199 (2) + 199*5-1 (994) + DEY (2) + BNE (3)) - 1
    #           = outer * 1001 + 1 cycles.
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
    # Medium loop: LDX #k (2) + k*5 - 1 = 5*k + 1 cycles.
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


def build_nmi_probe_rom(delay_cycles=None):
    """Synthetic NROM ROM that enables NMI as soon as PPU warm-up finishes.
    On the first NMI (at `$C100`), if `delay_cycles` is given, waits exactly
    `delay_cycles` CPU cycles, reads `$2002`, stores it to `$00`, and spins."""
    reset = bytes([
        0x78,             # SEI
        0xD8,             # CLD
        0xA2, 0xFF,       # LDX #$FF
        0x9A,             # TXS
        0xA9, 0x80,       # LDA #$80
        # loop ($C007): repeatedly writes $2000 so NMI enables right after frame-0 warm-up.
        0x8D, 0x00, 0x20, # STA $2000
        0x4C, 0x07, 0xC0, # JMP $C007
    ])
    nmi = bytearray()
    if delay_cycles is None:
        nmi.extend((
            0xE6, 0x00,       # INC $00
            0x4C, 0x02, 0xC1, # spin: JMP $C102
        ))
    else:
        emit_delay(nmi, delay_cycles)
        # Keep the whole NMI handler inside page $C1xx so no branch crosses a page.
        assert len(nmi) < 200
        nmi.extend((
            0xAD, 0x02, 0x20, # LDA $2002 (read occurs on 4th cycle)
            0x85, 0x00,       # STA $00
        ))
        spin_addr = 0xC100 + len(nmi)
        nmi.extend((0x4C, spin_addr & 0xFF, (spin_addr >> 8) & 0xFF))

    prg = bytearray([0xEA] * 16384)
    prg[0x0000:len(reset)] = reset
    prg[0x0100:0x0100 + len(nmi)] = nmi
    # Vectors at $FFFA-$FFFF: NMI=$C100, RESET=$C000, IRQ=$C000.
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg)


def parse_kv(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def parse_peeks(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[k] = int(v, 16)
    return out


def first_trace_at(stdout_bytes, pc_hex):
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        m = TRACE_RE.match(line.strip())
        if m and m.group(1) == pc_hex:
            return {
                "pc": m.group(1),
                "a": int(m.group(2), 16),
                "scanline": int(m.group(3)),
                "dot": int(m.group(4)),
                "cyc": int(m.group(5)),
            }
    return None


# The dot of line 0 that the picture is on when the CPU's first cycle starts (`clock::RELEASE_LEAD`).
# https://www.nesdev.org/wiki/PPU_power_up_state
RELEASE_LEAD = 6


class RegionVblankTimingTests(unittest.TestCase):
    """Issue #27: per-region first-vblank/first-NMI cycle and VBL flag duration."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _save(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_first_vblank_and_first_nmi_cycle_per_region(self):
        # Frame 0 vblank start dot (0-indexed tick from the CPU's first cycle, when the picture is on dot 6:
        # `clock::RELEASE_LEAD`, https://www.nesdev.org/wiki/PPU_power_up_state):
        #   NTSC:  241*341+1-6 = 82,176 -> master 82,177*4 = 328,708 -> ceil(/12) = 27,393 cycles
        #   PAL:   241*341+1-6 = 82,176 -> master 82,177*5 = 410,885 -> ceil(/16) = 25,681 cycles
        #   Dendy: 291*341+1-6 = 99,226 -> master 99,227*5 = 496,135 -> ceil(/15) = 33,076 cycles
        # First NMI fires on frame 1 (after frame-0 warm-up ends). The CPU sees it in the same cycle if
        # the dot begins by `Timing::lines_at` (7 of 12, 10 of 16, 10 of 15), else in the next:
        #   NTSC:  dot 89,342 + 82,176 = 171,518 -> master 686,076 = 57,173 * 12 + 0 -> 57,173
        #   PAL:   dot 106,392 + 82,176 = 188,568 -> master 942,845 = 58,927 * 16 + 13 -> 58,928
        #   Dendy: dot 106,392 + 99,226 = 205,618 -> master 1,028,095 = 68,539 * 15 + 10 -> 68,539
        # https://www.nesdev.org/wiki/Cycle_reference_chart
        # https://www.nesdev.org/wiki/PPU_frame_timing
        rom = self._save("nmi.nes", build_nmi_probe_rom())
        cases = [
            ("ntsc",  27393, 241, 57173),
            ("pal",   25681, 241, 58928),
            ("dendy", 33076, 291, 68539),
        ]
        for region, exp_first_vbl_cyc, exp_vbl_line, exp_nmi_signal_cyc in cases:
            with self.subTest(region=region):
                r1 = ratnes("run", rom, "--region", region, "--frames", 1, "--time")
                self.assertEqual(r1.returncode, 0, r1.stderr.decode(errors="replace"))
                kv = parse_kv(r1.stdout)
                self.assertEqual(int(kv["cycles"]), exp_first_vbl_cyc)

                r2 = ratnes("run", rom, "--region", region, "--frames", 3, "--trace")
                self.assertEqual(r2.returncode, 0, r2.stderr.decode(errors="replace"))
                hit = first_trace_at(r2.stdout, "C100")
                self.assertIsNotNone(hit, f"{region}: NMI handler at $C100 was never entered")
                self.assertEqual(hit["scanline"], exp_vbl_line,
                                 f"{region}: first NMI entered on wrong scanline")
                # 7-cycle NMI sequence plus up to 4 cycles to finish the interrupted instruction.
                self.assertGreaterEqual(hit["cyc"], exp_nmi_signal_cyc + 7)
                self.assertLessEqual(hit["cyc"], exp_nmi_signal_cyc + 12)

    def test_vblank_duration_cpu_cycles_per_region(self):
        # CPU cycles from VBL rising at (vbl_line, 1) to clearing at (pre_render_line, 1):
        #   NTSC:  20 * 341 / 3   = 2273.33 cycles (lines 241..260 -> cleared on 261)
        #   PAL:   70 * 341 / 3.2 = 7459.38 cycles (lines 241..310 -> cleared on 311)
        #   Dendy: 20 * 341 / 3   = 2273.33 cycles (lines 291..310 -> cleared on 311)
        # https://www.nesdev.org/wiki/Cycle_reference_chart
        # https://www.nesdev.org/wiki/PPU_frame_timing
        cases = [
            # (region, expected_vbl_cycles, last_vbl_line, pre_render_line)
            ("ntsc",  2273, 260, 261),
            ("pal",   7459, 310, 311),
            ("dendy", 2273, 310, 311),
        ]
        for region, exp_vbl_cycles, last_vbl_line, pre_render_line in cases:
            with self.subTest(region=region):
                # NMI entry at $C100 occurs ~8..11 cycles after (vbl_line, 1), and
                # `LDA $2002` reads $2002 on its 4th cycle (+3).
                # `delay_before` lands strictly before (pre_render_line, 1) on `last_vbl_line`.
                # `delay_after` lands strictly after (pre_render_line, 1) on `pre_render_line`.
                rom_before = self._save(
                    f"{region}_before.nes",
                    build_nmi_probe_rom(delay_cycles=exp_vbl_cycles - 20),
                )
                rom_after = self._save(
                    f"{region}_after.nes",
                    build_nmi_probe_rom(delay_cycles=exp_vbl_cycles - 2),
                )

                rb = ratnes("run", rom_before, "--region", region, "--frames", 3,
                            "--peek", "0000", "--trace")
                self.assertEqual(rb.returncode, 0, rb.stderr.decode(errors="replace"))
                pb = parse_peeks(rb.stdout)
                self.assertEqual(
                    pb["0000"] & 0x80, 0x80,
                    f"{region}: VBL flag cleared too early (before {exp_vbl_cycles} CPU cycles)",
                )
                # Confirm the probe read $2002 on the last vblank scanline.
                nmi_b = first_trace_at(rb.stdout, "C100")
                self.assertIsNotNone(nmi_b)
                # Find the STA $00 (just after LDA $2002) via A register or PC scan.
                lines_b = rb.stdout.decode("utf-8", errors="replace").splitlines()
                lda_b = None
                for i, ln in enumerate(lines_b):
                    m = TRACE_RE.match(ln.strip())
                    if m and int(m.group(5)) >= nmi_b["cyc"] + (exp_vbl_cycles - 20):
                        lda_b = (int(m.group(3)), int(m.group(5)))
                        break
                self.assertIsNotNone(lda_b)
                self.assertEqual(lda_b[0], last_vbl_line)

                ra = ratnes("run", rom_after, "--region", region, "--frames", 3,
                            "--peek", "0000", "--trace")
                self.assertEqual(ra.returncode, 0, ra.stderr.decode(errors="replace"))
                pa = parse_peeks(ra.stdout)
                self.assertEqual(
                    pa["0000"] & 0x80, 0x00,
                    f"{region}: VBL flag still set after {exp_vbl_cycles} CPU cycles",
                )
                nmi_a = first_trace_at(ra.stdout, "C100")
                self.assertIsNotNone(nmi_a)
                lines_a = ra.stdout.decode("utf-8", errors="replace").splitlines()
                lda_a = None
                for ln in lines_a:
                    m = TRACE_RE.match(ln.strip())
                    if m and int(m.group(5)) >= nmi_a["cyc"] + (exp_vbl_cycles - 2):
                        lda_a = (int(m.group(3)), int(m.group(5)))
                        break
                self.assertIsNotNone(lda_a)
                self.assertEqual(lda_a[0], pre_render_line)

    def test_pal_and_ntsc_ppumask_write_instant_dot(self):
        # The first grey column after a write to $2001. On NTSC it goes by the CPU's byte on the PPU's
        # bus (`byte_at` in crates/nes/src/clock.rt, 5). On PAL and the Dendy greyscale waits for the end of the
        # write and comes `LATE_WAY` after M2's fall, 14 + 5 and 13 + 5. On real consoles these moments show in where the
        # grey line of `nmi_sync`'s demos begins (tests/test_host.py):
        # https://www.nesdev.org/wiki/Consistent_frame_synchronization
        # https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/pal.md
        # References:
        # - https://www.nesdev.org/wiki/Clock_rate
        # - https://www.nesdev.org/wiki/CPU_pinout
        # - https://www.nesdev.org/wiki/Consistent_frame_synchronization
        # With rendering off, palette $3F00 = $01 (chromatic blue) is output as backdrop, and writing
        # $2001 = $01 (greyscale) turns the pixels whose colour is read after it to grey ($00).
        # The colour of column x is read in dot x + 3, and greyscale counts until dot x + 4 begins
        # (docs/semantics-ppu.md). On NTSC a dot that begins one master clock after `byte_at`
        # still shows the byte that was on the bus before (`shown` in
        # crates/ppu/src/registers.rt), which has bit 0 clear here.
        # Five delays in a row put the write at all five places that it can have in a PAL dot, and
        # there is only one on NTSC.
        def build_rom(delay_cycles, nops):
            code = bytearray([0xEA] * nops + [
                0x78,             # SEI
                0xD8,             # CLD
                0xA2, 0xFF,       # LDX #$FF
                0x9A,             # TXS
                0x24, 0x00, 0xEA, # BIT $00; NOP: no read of $2002 below meets the flag's own dot
                0x2C, 0x02, 0x20, # BIT $2002
                0x2C, 0x02, 0x20, # v1: BIT $2002
                0x10, 0xFB,       #     BPL v1
                0x2C, 0x02, 0x20, # v2: BIT $2002
                0x10, 0xFB,       #     BPL v2
                0xA9, 0x3F,       # LDA #$3F
                0x8D, 0x06, 0x20, # STA $2006
                0xA9, 0x00,       # LDA #$00
                0x8D, 0x06, 0x20, # STA $2006
                0xA9, 0x01,       # LDA #$01 (chromatic blue)
                0x8D, 0x07, 0x20, # STA $2007
                0xA9, 0x00,       # LDA #$00 (reset v=0 so backdrop=$3F00)
                0x8D, 0x06, 0x20, # STA $2006
                0x8D, 0x06, 0x20, # STA $2006
                0x2C, 0x02, 0x20, # v3: BIT $2002 (frame 2 VBL)
                0x10, 0xFB,       #     BPL v3
            ])
            emit_delay(code, delay_cycles)
            code.extend((0xA9, 0x01))        # LDA #$01 (grayscale on)
            sta_on_pc = 0xC000 + len(code)
            code.extend((0x8D, 0x01, 0x20))  # STA $2001
            emit_delay(code, 20)
            code.extend((0xA9, 0x00))        # LDA #$00 (grayscale off)
            code.extend((0x8D, 0x01, 0x20))  # STA $2001
            spin_pc = 0xC000 + len(code)
            code.extend((0x4C, spin_pc & 0xFF, (spin_pc >> 8) & 0xFF))
            assert len(code) < 0x100
            prg = bytearray([0xEA] * 16384)
            prg[0x0000:len(code)] = code
            prg[0x3FFA:0x4000] = bytes([0x00, 0xC0, 0x00, 0xC0, 0x00, 0xC0])
            return ines(prg), sta_on_pc

        cases = [
            # (region, delay_cycles, cpu_div, ppu_div, frame_dots, moment of the write, old byte after it)
            ("pal",  18230, 16, 5, 312 * 341, 19, 0),
            ("pal",  18231, 16, 5, 312 * 341, 19, 0),
            ("pal",  18232, 16, 5, 312 * 341, 19, 0),
            ("pal",  18233, 16, 5, 312 * 341, 19, 0),
            ("pal",  18234, 16, 5, 312 * 341, 19, 0),
            ("dendy", 13762, 15, 5, 312 * 341, 18, 0),
            ("ntsc", 13762, 12, 4, 262 * 341, 5, 1),
        ]
        for region, delay, cpu_div, ppu_div, frame_dots, want_byte_at, old in cases:
            with self.subTest(region=region, delay=delay):
                rom_bytes, sta_pc = build_rom(delay, 1 if region == "dendy" else 0)
                rom_path = self._save(f"gray_{region}.nes", rom_bytes)
                png_path = os.path.join(self.dir.name, f"gray_{region}.png")
                res = ratnes(
                    "run", rom_path, "--region", region, "--frames", 4,
                    "--png", png_path, "--trace",
                )
                self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
                hit = first_trace_at(res.stdout, f"{sta_pc:04X}")
                self.assertIsNotNone(hit, f"{region}: STA $2001 never executed")
                self.assertEqual(hit["scanline"], 100, f"{region}: expected scanline 100, got {hit}")
                with open(png_path, "rb") as source:
                    w, _h, rows = screen_pictures.decode_png(source.read())
                gray_xs = [x for x in range(2, w - 2) if rows[100][x][0] == rows[100][x][1] == rows[100][x][2]]
                self.assertTrue(gray_xs, f"{region}: no grayscale pixels found on y=100")
                m_write = cpu_div * (hit["cyc"] + 3) + want_byte_at
                want_x = ((m_write + old) // ppu_div) - (3 * frame_dots + 100 * 341 + 4 - RELEASE_LEAD)
                self.assertEqual(
                    gray_xs[0], want_x,
                    f"{region}: grayscale started at x={gray_xs[0]}, expected x={want_x} "
                    f"(moment={want_byte_at}, cyc={hit['cyc']})",
                )


if __name__ == "__main__":
    unittest.main()
