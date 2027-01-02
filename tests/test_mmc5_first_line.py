"""MMC5 pre-render scanline look-ahead (`rises::mmc5_before`) in blocks against single cycles.

Each test builds a small synthetic MMC5 ROM image and runs it both in blocks and cycle by cycle
(`--coverage`), asserting byte-for-byte agreement of the final console state, audio output, and
per-frame picture hashes across both even and odd frames.

Situations pinned here:
- Scanline IRQ enabled (`$5204 = $80`) across the whole pre-render line with `$5203` set to
  0, 1, 2, 3, and 239 (both fixed and cycling).
- Rendering switched on and off in vertical blank and swept across every part of the pre-render
  line (dots 0..340, including dot 1 flag clear, dots 280..304 vertical scroll reload, and odd-frame
  dot-340 skip).
- `$5203` and `$5204` written on the pre-render line, `$5204` read on the pre-render line
  (observing `in_frame` and `irq_pending`), and `$FFFA` read mid-pre-render while `last_nt_addr`
  is non-zero (including `v & $03FF = $03FF` where `nt_addr == at_addr`).
- Both 8x8 and 8x16 sprites (`$2000` bit 5 clear and set), even and odd frames, and all three
  regions (NTSC, PAL, Dendy).

https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ
https://www.nesdev.org/wiki/PPU_rendering#Pre-render_scanline_(-1_or_261)
"""
import os
import tempfile
import unittest

from harness import ines, ratnes

START_ADDR = 0xE000
NUMBER_ADDR = 0xE200
DELAY_ADDR = 0xE240
NMI_ADDR = 0xE280
IRQ_ADDR = 0xE480
LOOP_ADDR = 0xE540
OAM_ADDR = 0xE800
TARGETS_ADDR = 0xE900

JSR_NUMBER = [0x20, NUMBER_ADDR & 0xFF, NUMBER_ADDR >> 8]
JSR_DELAY = [0x20, DELAY_ADDR & 0xFF, DELAY_ADDR >> 8]
BNE, BEQ, BPL, BCC, BCS = 0xD0, 0xF0, 0x10, 0x90, 0xB0

# Target scanline table cycled through by tests ($5203 = 0, 1, 2, 3, 239).
TARGETS = [0, 1, 2, 3, 239]

# Approximate CPU cycles from NMI entry to ~50 cycles before pre-render dot 0 (in 20-cycle units).
# NTSC/Dendy: 20 lines * 341 dots / 3 = 2273 cycles (line ends at ~2387).
# PAL: 70 lines * 341 dots / 3.2 = 7459 cycles (line ends at ~7566).
REGION_BASE_UNITS = {
    "ntsc": 107,
    "dendy": 107,
    "pal": 365,
}


def skip(branch, code):
    """Skip `code` when `branch` is taken."""
    assert len(code) <= 127, len(code)
    return [branch, len(code)] + code


def again(branch, code):
    """Repeat `code` while `branch` is taken."""
    assert len(code) <= 125, len(code)
    return code + [branch, 0xFE - len(code)]


def store(value, addr):
    return [0xA9, value, 0x8D, addr & 0xFF, addr >> 8]


# Mix A into PRNG state $10 (keeping $10 non-zero) so every observed byte affects later state.
MIX = [0x45, 0x10] + skip(BNE, [0xA9, 0x5D]) + [0x85, 0x10]


def make_oam(seed=1):
    """Build 256 bytes of OAM with sprites spread across the picture."""
    out = bytearray(256)
    x = seed
    for i in range(64):
        x = (x * 73 + 19) & 0xFF
        y = (i * 11 + (x & 7)) % 232
        tile = (x * 29 + i * 13) & 0xFF
        attr = (x >> 2) & 0xE3
        xpos = (i * 23 + x) & 0xF8
        out[4 * i:4 * i + 4] = bytes([y, tile, attr, xpos])
    return bytes(out)


def number_sub():
    """$E200: 16-bit LFSR PRNG (clobbers A, Y, $10, $11; preserves X)."""
    return bytes([
        0xA0, 0x05,                          # LDY #5
        0x46, 0x11, 0x66, 0x10,              # LSR $11; ROR $10
        0x90, 0x06,                          # BCC +6
        0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11,  # $11 ^= $B4
        0x88, 0xD0, 0xF1,                    # DEY; BNE -15
        0xA5, 0x10, 0x60,                    # LDA $10; RTS
    ])


def delay_sub():
    """$E240: Wait `X * 20` cycles (+ JSR/RTS overhead) in pure RAM/CPU instructions.

    If X == 0, returns immediately. Runs cleanly in blocks while `rises::mmc5_before` is active.
    """
    # Loop body: 20 cycles per iteration (5 + 4 + 2 + 4 + 2 + 3 = 20).
    body = [
        0xE6, 0x12,              # INC $12     (5)
        0xAD, 0x00, 0x03,        # LDA $0300   (4)
        0xEA,                    # NOP         (2)
        0xAD, 0x01, 0x03,        # LDA $0301   (4)
        0xCA,                    # DEX         (2)
    ]
    return bytes([0xE0, 0x00] + skip(BEQ, again(BNE, body)) + [0x60])


def wait_units(units):
    """Emit calls to `delay_sub` totalling `units * 20` cycles."""
    code = []
    rem = units
    while rem > 0:
        chunk = min(rem, 250)
        code += [0xA2, chunk] + JSR_DELAY
        rem -= chunk
    return code


def wait_fine_zpg(addr):
    """Wait `(mem[addr] & 0x3F) * 5` cycles (0..315 cycles in 5-cycle steps, ~15 PPU dots/step)."""
    # DEX (2) + BNE taken (3) = 5 cycles per step.
    return [0xA6, addr, 0xE0, 0x00] + skip(BEQ, again(BNE, [0xCA]))


def build_mmc5_rom(nmi_body, loop_code, irq_body, ctrl_init=0x80, mask_init=0x1E,
                   target_init=1, irq_en_init=0x80):
    """Assemble a 32 KiB PRG + 8 KiB CHR MMC5 iNES image."""
    mmc5_init = (
        store(0x03, 0x5100)        # 8 KiB PRG banks ($E000-$FFFF fixed last bank)
        + store(0x00, 0x5101)      # 8 KiB CHR bank
        + store(0x01, 0x5104)      # ExRAM mode 1
        + store(0x44, 0x5105)      # vertical mirroring
        + store(0x00, 0x5127)
        + store(0x00, 0x512B)
        + store(target_init, 0x5203)
        + store(irq_en_init, 0x5204)
    )
    start = bytes(
        [0x78, 0xD8, 0xA2, 0xFF, 0x9A]
        + [0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11]
        + [0xA9, 0x00, 0x85, 0x12, 0x85, 0x13, 0x85, 0x14, 0x85, 0x15, 0x85, 0x16, 0x85, 0x17, 0x85, 0x19, 0x85, 0x1A]
        + store(0x40, 0x4017) + store(0x0F, 0x4015)
        + mmc5_init
        # Wait two VBlanks so PPU power-on warmup ends before writing $2006/$2007/$2000/$2001.
        + [0x2C, 0x02, 0x20]
        + again(BPL, [0x2C, 0x02, 0x20])
        + again(BPL, [0x2C, 0x02, 0x20])
        # Copy OAM from $E800 to $0200.
        + [0xA2, 0x00]
        + again(BNE, [
            0xBD, OAM_ADDR & 0xFF, OAM_ADDR >> 8,
            0x9D, 0x00, 0x02,
            0xE8,
        ])
        # Fill all 4 nametables ($2000-$2FFF) quickly with varied tiles.
        + [0x2C, 0x02, 0x20]
        + store(0x20, 0x2006) + store(0x00, 0x2006) + store(0x04, 0x18) + [0xA2, 0x00, 0xA9, 0x3D]
        + again(BNE, again(BNE, [
            0x18, 0x69, 0x37, 0x8D, 0x07, 0x20,
            0x49, 0x5A, 0x8D, 0x07, 0x20,
            0x18, 0x69, 0x29, 0x8D, 0x07, 0x20,
            0x49, 0xA5, 0x8D, 0x07, 0x20,
            0xE8,
        ]) + [0xC6, 0x18])
        # Fill palette ($3F00-$3F1F) with varied non-zero colors.
        + store(0x3F, 0x2006) + store(0x00, 0x2006) + [0xA2, 0x20, 0xA9, 0x0D]
        + again(BNE, [0x18, 0x69, 0x07, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA])
        + store(0x02, 0x4014)
        + store(ctrl_init, 0x2000)
        + store(mask_init, 0x2001)
        + [0x58]                   # CLI
        + [0x4C, LOOP_ADDR & 0xFF, LOOP_ADDR >> 8]
    )
    nmi = bytes(
        [0x48, 0x8A, 0x48, 0x98, 0x48]  # PHA; TXA; PHA; TYA; PHA
        + [0xE6, 0x14]                   # INC $14 (frame counter)
        + list(nmi_body)
        + [0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40]
    )
    irq = bytes(
        [0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA]
        + [0xBD, 0x05, 0x01, 0x5D, 0x02, 0x01]
        + MIX
        + [0xE6, 0x13] + skip(BNE, [0xE6, 0x15])
        + list(irq_body)
        + [0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40]
    )
    loop = bytes(list(loop_code) + [0x4C, LOOP_ADDR & 0xFF, LOOP_ADDR >> 8])

    assert len(start) <= 0x200, len(start)
    assert len(nmi) <= 0x200, len(nmi)
    assert len(irq) <= 0xC0, len(irq)
    assert len(loop) <= 0x2C0, len(loop)

    prg = bytearray((i * 37 + (i >> 8) * 11) & 0xFF for i in range(32768))
    segments = {
        START_ADDR: start,
        NUMBER_ADDR: number_sub(),
        DELAY_ADDR: delay_sub(),
        NMI_ADDR: nmi,
        IRQ_ADDR: irq,
        LOOP_ADDR: loop,
        OAM_ADDR: make_oam(seed=3),
        TARGETS_ADDR: bytes(TARGETS),
    }
    for addr, data in segments.items():
        off = addr - 0x8000
        prg[off:off + len(data)] = data
    prg[0x7FFA:0x8000] = bytes([
        NMI_ADDR & 0xFF, NMI_ADDR >> 8,
        START_ADDR & 0xFF, START_ADDR >> 8,
        IRQ_ADDR & 0xFF, IRQ_ADDR >> 8,
    ])
    chr_data = bytes((i * 73 ^ (i >> 4) * 29) & 0xFF for i in range(8192))
    return ines(prg, chr_data, mapper=5)


def fixed_target_rom(target, ctrl=0x80):
    """IRQ enabled across the whole pre-render line with a fixed `$5203` target (0, 1, 2, 3, or 239)."""
    # NMI updates scroll and re-arms $5203/$5204 during early VBlank, then returns so the main
    # loop runs pure CPU instructions straight across the pre-render line on every even/odd frame.
    nmi_body = (
        [0x2C, 0x02, 0x20]                       # BIT $2002
        + [0xAD, 0x04, 0x52] + MIX               # ack any stale IRQ
        + [0xA5, 0x14, 0x8D, 0x05, 0x20]         # scroll X = frame
        + [0xA5, 0x14, 0x0A, 0x8D, 0x05, 0x20]   # scroll Y = frame * 2
        + store(ctrl, 0x2000)
        + store(0x1E, 0x2001)
        + store(target, 0x5203)
        + store(0x80, 0x5204)
    )
    irq_body = (
        [0xAD, 0x04, 0x52] + MIX                 # read $5204 to acknowledge
        + [0xA5, 0x13, 0x09, 0x01, 0x8D, 0x00, 0x40]
    )
    # Pure CPU wait loop: allows long blocks over VBlank, pre-render (`mmc5_before`), and picture.
    loop_code = (
        [0xA2, 0x10] + JSR_DELAY
        + [0xE6, 0x16, 0xA5, 0x16] + MIX
    )
    return build_mmc5_rom(nmi_body, loop_code, irq_body, ctrl_init=ctrl, target_init=target)


def render_toggle_prerender_rom(region, mode, ctrl=0x80):
    """Toggle rendering in VBlank and at swept dots across the entire pre-render line.

    `mode`:
      - "on_in_pre": turn rendering OFF in VBlank, then ON at the swept dot of pre-render
        (with `$5203` cycling through 0, 1, 2, 3, 239 and IRQ enabled).
      - "off_then_on_in_pre": enter pre-render with rendering ON, turn OFF at the swept dot,
        wait a few cycles, and turn back ON (still on pre-render or early line 0).
      - "vblank_churn": toggle rendering ON/OFF inside VBlank, then enter pre-render with
        rendering either ON or OFF depending on frame parity, toggling again at the swept dot.
    """
    base = REGION_BASE_UNITS[region]
    # Advance $17 (target index 0..4) and $1A (fine sweep 0..39 -> 0..195 cycles = ~585 PPU dots).
    pick_target = (
        [0xA6, 0x17]
        + [0xBD, TARGETS_ADDR & 0xFF, TARGETS_ADDR >> 8]
        + [0x8D, 0x03, 0x52]
        + [0xE8, 0xE0, len(TARGETS)] + skip(BCC, [0xA2, 0x00])
        + [0x86, 0x17]
        + [0xE6, 0x1A, 0xA5, 0x1A, 0xC9, 40] + skip(BCC, [0xA9, 0x00, 0x85, 0x1A])
        + [0x85, 0x16]
    )
    if mode == "on_in_pre":
        vblank_part = (
            [0x2C, 0x02, 0x20]
            + store(0x00, 0x2001)                # rendering OFF in VBlank
            + [0xAD, 0x04, 0x52] + MIX
            + [0xA5, 0x14, 0x8D, 0x05, 0x20, 0xA5, 0x14, 0x0A, 0x8D, 0x05, 0x20]
            + store(ctrl, 0x2000)
            + pick_target
            + store(0x80, 0x5204)
            + wait_units(base)
            + wait_fine_zpg(0x16)
            + store(0x1E, 0x2001)                # turn rendering ON at swept pre-render dot
            + [0xA2, 0x04] + JSR_DELAY           # stay in blocks over rest of pre-render
        )
    elif mode == "off_then_on_in_pre":
        vblank_part = (
            [0x2C, 0x02, 0x20]
            + [0xAD, 0x04, 0x52] + MIX
            + [0xA5, 0x14, 0x8D, 0x05, 0x20, 0xA5, 0x14, 0x0A, 0x8D, 0x05, 0x20]
            + store(ctrl, 0x2000)
            + store(0x1E, 0x2001)                # rendering ON entering pre-render
            + pick_target
            + store(0x80, 0x5204)
            + wait_units(base)
            + wait_fine_zpg(0x16)
            + store(0x00, 0x2001)                # turn rendering OFF at swept pre-render dot
            + [0xA2, 0x01] + JSR_DELAY           # ~20 cycles dark
            + store(0x1E, 0x2001)                # turn rendering back ON
        )
    else:
        vblank_part = (
            [0x2C, 0x02, 0x20]
            + store(0x00, 0x2001)
            + [0xA2, 0x02] + JSR_DELAY
            + store(0x1E, 0x2001)
            + [0xA2, 0x02] + JSR_DELAY
            + [0xA5, 0x14, 0x29, 0x01]
            + skip(BEQ, store(0x00, 0x2001))     # half the frames enter pre-render dark, half lit
            + [0xAD, 0x04, 0x52] + MIX
            + [0xA5, 0x14, 0x8D, 0x05, 0x20, 0xA5, 0x14, 0x0A, 0x8D, 0x05, 0x20]
            + store(ctrl, 0x2000)
            + pick_target
            + store(0x80, 0x5204)
            + wait_units(base - 4)
            + wait_fine_zpg(0x16)
            + store(0x1E, 0x2001)                # enable at swept pre-render dot
        )
    irq_body = [0xAD, 0x04, 0x52] + MIX
    loop_code = [0xA2, 0x0C] + JSR_DELAY + [0xE6, 0x16, 0xA5, 0x16] + MIX
    return build_mmc5_rom(vblank_part, loop_code, irq_body, ctrl_init=ctrl)


def regs_on_prerender_rom(region, ctrl=0x80, alt_ctrl=0xA0, bad_v=False):
    """Write `$5203`/`$5204`, read `$5204`, and read `$FFFA` at swept dots of the pre-render line.

    Alternates `ctrl` (e.g. 8x8) and `alt_ctrl` (e.g. 8x16) across frames so both sprite sizes
    and both even/odd frames are hit on the pre-render line. When `bad_v` is True, sets `v` via
    `$2006` to `$03FF` (`nt_addr == at_addr == $23FF`) before pre-render so consecutive nametable
    and attribute fetches hit the same address.
    """
    base = REGION_BASE_UNITS[region]
    scroll_setup = (
        # Vary background palette color each frame so frames differ, then set v = $03FF (nt_addr == at_addr).
        store(0x3F, 0x2006) + store(0x00, 0x2006) + [0xA5, 0x14, 0x29, 0x3F, 0x8D, 0x07, 0x20]
        + store(0x03, 0x2006) + store(0xFF, 0x2006)
        if bad_v else
        [0xA5, 0x14, 0x8D, 0x05, 0x20, 0xA5, 0x14, 0x0A, 0x8D, 0x05, 0x20]
    )
    nmi_body = (
        [0x2C, 0x02, 0x20]
        + [0xAD, 0x04, 0x52] + MIX
        + scroll_setup
        # Alternate 8x8 and 8x16 sprites every frame.
        + [0xA9, ctrl, 0x85, 0x19]
        + [0xA5, 0x14, 0x29, 0x01] + skip(BEQ, [0xA9, alt_ctrl, 0x85, 0x19])
        + [0xA5, 0x19, 0x8D, 0x00, 0x20]
        + store(0x1E, 0x2001)
        # Start VBlank with IRQ enabled and previous target so entry into pre-render hits mmc5_before.
        + store(0x80, 0x5204)
        # Sweep $16 across 0..39 (5 cycles/step -> 0..195 cycles across the entire pre-render line).
        + [0xE6, 0x1A, 0xA5, 0x1A, 0xC9, 40] + skip(BCC, [0xA9, 0x00, 0x85, 0x1A])
        + [0x85, 0x16]
        + wait_units(base)
        + wait_fine_zpg(0x16)
        # Now at a swept dot on the pre-render line:
        # 1) Read $5204 and mix into $10.
        + [0xAD, 0x04, 0x52] + MIX
        # 2) Toggle $5204 off then on (or keep on), and write $5203 from TARGETS.
        + [0xA5, 0x14, 0x29, 0x02] + skip(BEQ, store(0x00, 0x5204))
        + [0xA6, 0x17, 0xBD, TARGETS_ADDR & 0xFF, TARGETS_ADDR >> 8, 0x8D, 0x03, 0x52]
        + [0xE8, 0xE0, len(TARGETS)] + skip(BCC, [0xA2, 0x00]) + [0x86, 0x17]
        + store(0x80, 0x5204)
        # 3) Occasionally read $FFFA mid-pre-render (clears VRAM_IN_FRAME without clearing last_nt_addr)
        #    and read $5204 again a few cycles later, then run blocks over the rest of pre-render.
        + [0xA5, 0x14, 0x29, 0x03] + skip(BNE, [0xAD, 0xFA, 0xFF] + MIX)
        + [0xAD, 0x04, 0x52] + MIX
        + [0xA2, 0x03] + JSR_DELAY
    )
    irq_body = [0xAD, 0x04, 0x52] + MIX + [0xA5, 0x13, 0x09, 0x01, 0x8D, 0x00, 0x40]
    loop_code = [0xA2, 0x0E] + JSR_DELAY + [0xE6, 0x16, 0xA5, 0x16] + MIX
    return build_mmc5_rom(nmi_body, loop_code, irq_body, ctrl_init=ctrl)


class Mmc5FirstLine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_it(self, name, *options):
        files = [self.path(name + end) for end in (".wav", ".state")]
        done = ratnes("run", self.path("first.nes"), "--hash-every", "1",
                      "--wav", files[0], "--save-state", files[1], *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        read = []
        for path in files:
            with open(path, "rb") as f:
                read.append(f.read())
        return done.stdout, read[0], read[1]

    def both(self, rom, frames=36, *options, min_pictures=None):
        with open(self.path("first.nes"), "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self.run_it("blocks", *opts)
        cycles = self.run_it("cycles", "--coverage", self.path("coverage.txt"), *opts)
        self.assertEqual(blocks[2], cycles[2], "the console")
        self.assertEqual(blocks[1], cycles[1], "the sound")
        self.assertEqual(blocks[0], cycles[0], "the pictures")
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        need = frames // 2 if min_pictures is None else min_pictures
        self.assertGreater(len(pictures), need)

    def test_scanline_counter_ahead_of_the_picture(self):
        # With coarse X=29 and Y=31 the third tile's name and attribute are
        # both at $23FF. The extra match advances the board ahead of the PPU.
        # Keep IRQ disabled so a single CPU block can span the rest of the
        # picture. Read $5204 during NMI and keep the result in RAM.
        # https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ
        nmi = ([0xAD, 0x04, 0x52, 0x85, 0x16, 0x2C, 0x02, 0x20]
               + store(232, 0x2005)
               + [0xA5, 0x14, 0x09, 0xF8, 0x8D, 0x05, 0x20])
        with open(self.path("first.nes"), "wb") as f:
            f.write(build_mmc5_rom(nmi, [], [], target_init=239, irq_en_init=0))
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                results = []
                for mode in (["--coverage", self.path("slow.txt"), "--hash-every", 1],
                             ["--hash-every", 1], []):
                    path = self.path(f"scanline{len(results)}.state")
                    run = ratnes("run", self.path("first.nes"), "--frames", 25,
                                 "--region", region, "--time", "--save-state", path, *mode)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    with open(path, "rb") as f:
                        results.append((f.read(), run.stdout.splitlines()))
                self.assertEqual(results[0], results[1])
                state, output = results[0]
                self.assertEqual((state, [s for s in output if b"sha256=" not in s]), results[2])

    def test_targets_8x8_and_8x16_ntsc(self):
        for target in TARGETS:
            for label, ctrl in (("8x8", 0x80), ("8x16", 0xA0)):
                with self.subTest(target=target, sprites=label):
                    # 24 frames covers 12 even and 12 odd frames (with NTSC odd-frame dot-340 skip).
                    self.both(fixed_target_rom(target, ctrl=ctrl), 24)

    def test_targets_pal_and_dendy(self):
        for region in ("pal", "dendy"):
            for target in (0, 1, 2, 3, 239):
                ctrl = 0xA0 if target in (1, 3) else 0x80
                with self.subTest(region=region, target=target):
                    self.both(fixed_target_rom(target, ctrl=ctrl), 16, "--region", region)

    def test_rendering_toggles_blank_and_prerender(self):
        for region in ("ntsc", "pal", "dendy"):
            for mode in ("on_in_pre", "off_then_on_in_pre", "vblank_churn"):
                ctrl = 0xA0 if mode == "off_then_on_in_pre" else 0x80
                with self.subTest(region=region, mode=mode):
                    # 40 frames sweeps the full pre-render line on both even and odd frames.
                    self.both(render_toggle_prerender_rom(region, mode, ctrl=ctrl),
                              40, "--region", region)

    def test_irq_regs_and_status_on_prerender(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region, v="scrolling"):
                self.both(regs_on_prerender_rom(region, ctrl=0x80, alt_ctrl=0xA0, bad_v=False),
                          40, "--region", region)
        with self.subTest(region="ntsc", v="03FF_same_nt_at"):
            # `v = $03FF` gives `nt_addr == at_addr == $23FF`, and `$FFFA` reads clear in_frame mid-line.
            self.both(regs_on_prerender_rom("ntsc", ctrl=0x90, alt_ctrl=0xB0, bad_v=True), 40)


if __name__ == "__main__":
    unittest.main()
