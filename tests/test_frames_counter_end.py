"""MMC3 and MMC5 counter-end, mid-line, rendering-off, four-screen, and 8x16 sprite cases.

Each test builds a small synthetic ROM image and runs it both in blocks and cycle by cycle
(`--coverage`), asserting byte-for-byte agreement of the final console state, audio output, and
per-frame picture hashes, with distinct pictures across the run.

Situations pinned here:
- MMC3 latch 0 and 1 left enabled for the whole picture (both acknowledged/re-enabled on every
  line under CLI and held pending unacknowledged under SEI).
- MMC3 IRQ enabled while rendering is off or reloaded, with `$2006` address writes while dark.
- MMC3 tiles in the upper half with sprites in the lower half (`$2000 = $10`, dot 325 rise), and
  same-half tiles/sprites (`$00`, `$18`, 0 clocks/line), with counter at 1 or 2.
- MMC3 8x16 sprites (`$2000 = $20/$30`): all-even OAM tiles (`Monotone`, 1 clock/line at dot 261)
  and alternating even/odd OAM tiles (`Mixed`, up to 4 clocks/line and per-sprite `257..=320` runs).
- MMC3 four-screen mirroring (`flags6 = 0x08`) with low latches on NTSC and PAL.
- Mid-line re-opens (`$E000`/`$E001`/`$C001`) and short 2..7-cycle budgets across regions.
- MMC5 multi-split programs stepping across the lines right before `$5203` (`target - 3..target`),
  frame-end lines `236..239`, mid-line dots `1..=339` (including `257..=320`), and `coarse_y >= 30`.
- MMC5 rendering off (not pending and pending) and pending scanline IRQs held under `SEI`.

https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ
"""
import os
import tempfile
import unittest

from harness import ines, ratnes

# Fixed last 8 KiB bank ($E000-$FFFF, file offset 0x6000..0x7FFF in 32 KiB PRG) works on both
# MMC3 and MMC5 regardless of PRG bank switches in lower windows.
START_ADDR = 0xE000
NUMBER_ADDR = 0xE200
WAIT_ADDR = 0xE240
NMI_ADDR = 0xE280
IRQ_ADDR = 0xE300
LOOP_ADDR = 0xE400
OAM2_ADDR = 0xE800
OAM3_ADDR = 0xE900
BANKS_ADDR = 0xEA00

JSR_NUMBER = [0x20, NUMBER_ADDR & 0xFF, NUMBER_ADDR >> 8]
JSR_WAIT = [0x20, WAIT_ADDR & 0xFF, WAIT_ADDR >> 8]
BNE, BEQ, BPL, BCC, BCS = 0xD0, 0xF0, 0x10, 0x90, 0xB0


def skip(branch, code):
    """Skip `code` when `branch` is taken."""
    assert len(code) <= 127, len(code)
    return [branch, len(code)] + code


def again(branch, code):
    """Repeat `code` while `branch` is taken."""
    assert len(code) <= 125, len(code)
    return code + [branch, 0xFE - len(code)]


def one_in(count, code):
    """Run `code` once in `count` times (power of two)."""
    return JSR_NUMBER + [0x29, count - 1] + skip(BNE, code)


def store(value, addr):
    return [0xA9, value, 0x8D, addr & 0xFF, addr >> 8]


# Mix A into PRNG state $10 (keeping $10 non-zero).
MIX = [0x45, 0x10] + skip(BNE, [0xA9, 0x5D]) + [0x85, 0x10]


def make_oam(mode, seed=1):
    """Build a 256-byte OAM page for the requested sprite pattern-table layout."""
    out = bytearray(256)
    x = seed
    for i in range(64):
        x = (x * 73 + 19) & 0xFF
        tile = (x * 29 + i * 13) & 0xFF
        attr = (x >> 2) & 0xE3
        xpos = (i * 29 + x) & 0xF8
        if mode == "even":
            # 5 visible even-tile sprites per 32-line band (leaving 3 empty $FF slots in
            # secondary OAM -> Monotone low-before-high pattern in 8x16 mode).
            band, slot = divmod(i, 5)
            y = 16 + band * 32 if band < 7 else 0xF8
            tile = tile & 0xFE
            xpos = 16 + slot * 40
        elif mode == "mixed":
            # 8 visible sprites per 28-line band with alternating even/odd tiles so secondary OAM
            # toggles A12 up to 4 times during dots 257..=320.
            band, slot = divmod(i, 8)
            y = 16 + band * 28 if band < 8 else 0xF8
            tile = (tile & 0xFE) | (slot & 1)
            xpos = 12 + slot * 28
        elif mode == "odd":
            y = (i * 19 + x) % 232
            tile = tile | 1
        else:
            y = (i * 17 + x) % 232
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


def wait_sub():
    """$E240: X iterations of mixed 2..7-cycle instructions (27 cycles/iter + RTS)."""
    body = [
        0xE6, 0x12,              # INC $12       (5)
        0xBD, 0x80, 0x03,        # LDA $0380,X   (4)
        0xEA,                    # NOP           (2)
        0x1E, 0x00, 0x04,        # ASL $0400,X   (7)
        0xCA,                    # DEX           (2)
    ]
    return bytes(again(BNE, body) + [0x60])


def nmi_handler(y_mask=0x7F, y_or=0x00):
    """$E280: Bump frame counter $14 and update $2005 scroll so every visible frame differs."""
    return bytes([
        0x48,                    # PHA
        0x2C, 0x02, 0x20,        # BIT $2002 (reset write latch)
        0xE6, 0x14,              # INC $14
        0xA5, 0x14,              # LDA $14
        0x8D, 0x05, 0x20,        # STA $2005 (scroll X)
        0x45, 0x10,              # EOR $10
        0x29, y_mask,            # AND #y_mask
        0x09, y_or,              # ORA #y_or
        0x8D, 0x05, 0x20,        # STA $2005 (scroll Y)
        0x68, 0x40,              # PLA; RTI
    ])


def irq_handler(body):
    """$E300: Mix interrupted PC and X into $10, bump $13/$15, run `body`, RTI."""
    return bytes(
        [0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA]       # PHA; TXA; PHA; TYA; PHA; TSX
        + [0xBD, 0x05, 0x01, 0x5D, 0x02, 0x01]     # LDA $0105,X; EOR $0102,X
        + MIX
        + [0xE6, 0x13] + skip(BNE, [0xE6, 0x15])
        + list(body)
        + [0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40]     # PLA; TAY; PLA; TAX; PLA; RTI
    )


def build_rom(mapper, board_init, loop_code, irq_body, ctrl_init=0x80,
              oam_mode="random", flags6=0, y_mask=0x7F, y_or=0x00, cli_start=True):
    """Assemble a 32 KiB PRG + 8 KiB CHR iNES image with fixed $E000-$FFFF bank."""
    start = bytes(
        [0x78, 0xD8, 0xA2, 0xFF, 0x9A]             # SEI; CLD; LDX #$FF; TXS
        + [0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11]
        + [0xA9, 0x00, 0x85, 0x12, 0x85, 0x13, 0x85, 0x14, 0x85, 0x15, 0x85, 0x16]
        + [0xA9, 0x01, 0x85, 0x17]                 # $17 = next MMC5 target scanline
        + store(0x40, 0x4017) + store(0x0F, 0x4015)
        + list(board_init)
        # Copy precomputed OAM tables from $E800/$E900 to RAM pages $0200/$0300.
        + [0xA2, 0x00]
        + again(BNE, [
            0xBD, OAM2_ADDR & 0xFF, OAM2_ADDR >> 8, 0x9D, 0x00, 0x02,
            0xBD, OAM3_ADDR & 0xFF, OAM3_ADDR >> 8, 0x9D, 0x00, 0x03,
            0xE8,
        ])
        # Fill all 4 nametables ($2000-$2FFF, 4 KiB = 4 * 256 * 4 bytes) quickly with varied tiles.
        + store(0x20, 0x2006) + store(0x00, 0x2006) + store(0x04, 0x18) + [0xA2, 0x00]
        + again(BNE, again(BNE, JSR_NUMBER + [
            0x8D, 0x07, 0x20, 0x49, 0x5A, 0x8D, 0x07, 0x20,
            0x49, 0xA5, 0x8D, 0x07, 0x20, 0x49, 0x3C, 0x8D, 0x07, 0x20,
            0xE8,
        ]) + [0xC6, 0x18])
        # Fill palette ($3F00-$3F1F).
        + store(0x3F, 0x2006) + store(0x00, 0x2006) + [0xA2, 0x20]
        + again(BNE, JSR_NUMBER + [0x8D, 0x07, 0x20, 0xCA])
        + store(0x02, 0x4014)
        + store(ctrl_init, 0x2000) + store(0x1E, 0x2001)
        + ([0x58] if cli_start else [])
        + [0x4C, LOOP_ADDR & 0xFF, LOOP_ADDR >> 8]
    )
    number = number_sub()
    wait = wait_sub()
    nmi = nmi_handler(y_mask=y_mask, y_or=y_or)
    irq = irq_handler(irq_body)
    loop = bytes(list(loop_code) + [0x4C, LOOP_ADDR & 0xFF, LOOP_ADDR >> 8])
    oam2 = make_oam(oam_mode, seed=1)
    oam3 = make_oam(oam_mode, seed=7)
    banks = bytes([0, 2, 4, 5, 6, 7, 0, 1])

    assert len(start) <= 0x200, len(start)
    assert len(number) <= 0x40, len(number)
    assert len(wait) <= 0x40, len(wait)
    assert len(nmi) <= 0x80, len(nmi)
    assert len(irq) <= 0x100, len(irq)
    assert len(loop) <= 0x400, len(loop)

    prg = bytearray((i * 37 + (i >> 8) * 11) & 0xFF for i in range(32768))
    segments = {
        START_ADDR: start,
        NUMBER_ADDR: number,
        WAIT_ADDR: wait,
        NMI_ADDR: nmi,
        IRQ_ADDR: irq,
        LOOP_ADDR: loop,
        OAM2_ADDR: oam2,
        OAM3_ADDR: oam3,
        BANKS_ADDR: banks,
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
    return ines(prg, chr_data, mapper=mapper, flags6=flags6)


MMC3_INIT = (
    [0xA2, 0x07]
    + again(BPL, [
        0x8E, 0x00, 0x80,
        0xBD, BANKS_ADDR & 0xFF, BANKS_ADDR >> 8,
        0x8D, 0x01, 0x80,
        0xCA,
    ])
)

MMC5_INIT = (
    store(0x03, 0x5100)       # 8 KiB PRG banks ($E000-$FFFF stays last bank)
    + store(0x00, 0x5101)     # 8 KiB CHR bank
    + store(0x01, 0x5104)     # ExRAM extended-attributes/read-write mode
    + store(0x44, 0x5105)     # standard vertical nametable mapping
    + store(0x00, 0x5127)
    + store(0x00, 0x512B)
)


def mmc3_rom(ctrl_fixed, ctrl_mask=0x00, latch_mask=0x03, latch_fixed=0x00,
             oam_mode="random", flags6=0, dark_stretches=False, sei_stretches=False,
             wait_mask=0x0F, reload_prob=2, irq_reenable=True, mapper=4, extra_init=()):
    """Build a synthetic MMC3 (or mmc3_hosted) ROM targeting a specific counter-end regime."""
    irq_body = store(0x00, 0xE000)
    if irq_reenable:
        irq_body += store(0x00, 0xE001)
    loop = (
        # Low latch (0, 1, 2, or 0..latch_mask) + frequent reload and enable.
        JSR_NUMBER + [0x29, latch_mask, 0x09, latch_fixed, 0x8D, 0x00, 0xC0]
        + one_in(reload_prob, [0x8D, 0x01, 0xC0])
        + one_in(8, [0x8D, 0x00, 0xE0])
        + [0x8D, 0x01, 0xE0]
        + (one_in(4, JSR_NUMBER + [0x29, ctrl_mask, 0x09, ctrl_fixed, 0x8D, 0x00, 0x20])
           if ctrl_mask else [])
        + one_in(8, JSR_NUMBER + [0x29, 0x01, 0x09, 0x02, 0x8D, 0x14, 0x40])
        + JSR_NUMBER + [0x29, 0x0F, 0xAA] + JSR_NUMBER + [0x9D, 0x00, 0x40]
    )
    if dark_stretches:
        # Turn rendering off while IRQ is armed/reloaded, toggle $2006, wait, then re-enable.
        loop += one_in(4, (
            store(0x00, 0x2001)
            + one_in(2, [0x8D, 0x01, 0xC0])
            + one_in(2, JSR_NUMBER + [0x29, 0x3F, 0x8D, 0x06, 0x20] + JSR_NUMBER + [0x8D, 0x06, 0x20])
            + JSR_NUMBER + [0x29, 0x1F, 0x09, 0x04, 0xAA] + JSR_WAIT
            + store(0x1E, 0x2001)
        ))
    if sei_stretches:
        # Hold SEI across multiple lines so IRQ fires and remains pending (irq_pending == true),
        # then randomly ack with $E000 or release with CLI mid-frame.
        loop += one_in(2, (
            [0x78]                                   # SEI
            + store(0x00, 0xC000) + store(0x00, 0xC001) + store(0x00, 0xE001)
            + JSR_NUMBER + [0x29, 0x3F, 0x09, 0x08, 0xAA] + JSR_WAIT
            + one_in(2, [0x8D, 0x00, 0xE0])
            + [0x58]                                 # CLI
        ))
    loop += JSR_NUMBER + [0x29, wait_mask, 0x09, 0x01, 0xAA] + JSR_WAIT
    return build_rom(mapper, MMC3_INIT + list(extra_init), loop, irq_body, ctrl_init=ctrl_fixed,
                     oam_mode=oam_mode, flags6=flags6)


def mmc5_multi_split_rom(coarse_y_bad=False):
    """MMC5 ROM stepping $5203 by 1..4 lines per IRQ across the whole picture including 236..239."""
    # Inside IRQ: read $5204 (ack + mix), advance $17 by 1..4, wrap >= 240 to 1, write $5203.
    irq_body = (
        [0xAD, 0x04, 0x52] + MIX
        + [0xA5, 0x10, 0x29, 0x03, 0x18, 0x69, 0x01]  # A = 1..4
        + [0x18, 0x65, 0x17]                          # A = $17 + (1..4)
        + [0xC9, 0xF0] + skip(BCC, [0xA9, 0x01])      # if >= 240: A = 1
        + [0x85, 0x17, 0x8D, 0x03, 0x52]              # STA $17; STA $5203
    )
    loop = (
        # Keep scanline IRQ enabled; occasionally jump $5203 right near 235..239 or 1..15.
        store(0x80, 0x5204)
        + one_in(4, JSR_NUMBER + [0x29, 0x07, 0x18, 0x69, 0xE9, 0x85, 0x17, 0x8D, 0x03, 0x52])
        + one_in(8, JSR_NUMBER + [0x29, 0x0F, 0x09, 0x01, 0x85, 0x17, 0x8D, 0x03, 0x52])
        + one_in(8, [0xAD, 0x04, 0x52] + MIX)
        + one_in(8, JSR_NUMBER + [0x29, 0x01, 0x09, 0x02, 0x8D, 0x14, 0x40])
        + JSR_NUMBER + [0x29, 0x0F, 0xAA] + JSR_NUMBER + [0x9D, 0x00, 0x40]
        # Varying wait lengths (1..16 iterations -> 27..432 cycles) so instructions land at
        # dots 0..2, 3..256, 257..320, 321..339, pre-render, and VBlank.
        + JSR_NUMBER + [0x29, 0x0F, 0x09, 0x01, 0xAA] + JSR_WAIT
    )
    y_mask, y_or = (0x0F, 0xF0) if coarse_y_bad else (0x7F, 0x00)
    return build_rom(5, MMC5_INIT + store(0x01, 0x5203) + store(0x80, 0x5204),
                     loop, irq_body, ctrl_init=0x80, y_mask=y_mask, y_or=y_or)


def mmc5_dark_and_pending_rom():
    """MMC5 ROM testing rendering-off (not pending and pending) and pending IRQ held under SEI."""
    irq_body = (
        [0xAD, 0x04, 0x52] + MIX
        + [0xA5, 0x17, 0x18, 0x69, 0x07, 0xC9, 0xEF] + skip(BCC, [0xA9, 0x02])
        + [0x85, 0x17, 0x8D, 0x03, 0x52]
    )
    loop = (
        store(0x80, 0x5204)
        # 1) Rendering off with IRQ enabled (not pending): exercises mmc5_off.
        + one_in(4, (
            store(0x00, 0x2001)
            + [0xAD, 0x04, 0x52] + MIX
            + JSR_NUMBER + [0x29, 0x1F, 0x09, 0x04, 0xAA] + JSR_WAIT
            + store(0x1E, 0x2001)
        ))
        # 2) SEI with early $5203 so IRQ becomes pending and stays asserted across visible lines
        #    (1..=256, 257..=320, 321..=339), VBlank, and a dark stretch before ack/CLI.
        + one_in(2, (
            [0x78]                                   # SEI
            + JSR_NUMBER + [0x29, 0x1F, 0x09, 0x01, 0x8D, 0x03, 0x52]
            + store(0x80, 0x5204)
            + JSR_NUMBER + [0x29, 0x3F, 0x09, 0x10, 0xAA] + JSR_WAIT
            + one_in(2, store(0x00, 0x2001) + [0xA2, 0x10] + JSR_WAIT + store(0x1E, 0x2001))
            + one_in(2, [0xAD, 0x04, 0x52] + MIX)
            + [0x58]                                 # CLI
        ))
        + JSR_NUMBER + [0x29, 0x0F, 0xAA] + JSR_NUMBER + [0x9D, 0x00, 0x40]
        + JSR_NUMBER + [0x29, 0x1F, 0x09, 0x01, 0xAA] + JSR_WAIT
    )
    return build_rom(5, MMC5_INIT + store(0x04, 0x5203) + store(0x80, 0x5204),
                     loop, irq_body, ctrl_init=0x80, y_mask=0x7F)


class CounterEnd(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_it(self, name, *options):
        files = [self.path(name + end) for end in (".wav", ".state")]
        done = ratnes("run", self.path("counter.nes"), "--hash-every", "1",
                      "--wav", files[0], "--save-state", files[1], *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        read = []
        for path in files:
            with open(path, "rb") as f:
                read.append(f.read())
        return done.stdout, read[0], read[1]

    def both(self, rom, frames=60, *options):
        with open(self.path("counter.nes"), "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self.run_it("blocks", *opts)
        cycles = self.run_it("cycles", "--coverage", self.path("coverage.txt"), *opts)
        self.assertEqual(blocks[2], cycles[2], "the console")
        self.assertEqual(blocks[1], cycles[1], "the sound")
        self.assertEqual(blocks[0], cycles[0], "the pictures")
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 2)

    def test_mmc3_latch_0_and_1(self):
        cases = {
            "latch 0 every line": mmc3_rom(0x88, latch_mask=0x00, latch_fixed=0x00, wait_mask=0x07),
            "latch 1 every two lines": mmc3_rom(0x88, latch_mask=0x00, latch_fixed=0x01, wait_mask=0x0F),
            "latch 0-1 pending under SEI": mmc3_rom(0x88, latch_mask=0x01, sei_stretches=True, wait_mask=0x0F),
        }
        for name, rom in cases.items():
            with self.subTest(name):
                self.both(rom, 60)

    def test_mmc3_rendering_off_and_reloaded(self):
        rom = mmc3_rom(0x88, ctrl_mask=0x38, latch_mask=0x03, dark_stretches=True, wait_mask=0x0F)
        for region in ("ntsc", "pal"):
            with self.subTest(region):
                self.both(rom, 60, "--region", region)

    def test_mmc3_tiles_high_sprites_low_and_same_half(self):
        # Tiles $1000, sprites $0000 (dot 325 rise, !a12_last entry) on NTSC and PAL.
        hi_lo = mmc3_rom(0x90, latch_mask=0x03, wait_mask=0x0F)
        for region in ("ntsc", "pal"):
            with self.subTest(f"tiles high sprites low ({region})"):
                self.both(hi_lo, 60, "--region", region)
        # Same-half tiles & sprites (0 clocks/line to line 240).
        for ctrl in (0x80, 0x98):
            with self.subTest(f"same half $2000=${ctrl:02X}"):
                self.both(mmc3_rom(ctrl, latch_mask=0x03, wait_mask=0x1F), 60)

    def test_mmc3_tall_sprites_monotone_and_mixed(self):
        cases = {
            "8x16 monotone tiles low": mmc3_rom(0xA0, latch_mask=0x03, oam_mode="even", wait_mask=0x0F),
            "8x16 monotone tiles high": mmc3_rom(0xB0, latch_mask=0x03, oam_mode="even", wait_mask=0x0F),
            "8x16 mixed tiles low": mmc3_rom(0xA0, latch_mask=0x07, oam_mode="mixed", wait_mask=0x07),
            "8x16 mixed tiles high": mmc3_rom(0xB0, latch_mask=0x07, oam_mode="mixed", wait_mask=0x07),
        }
        for name, rom in cases.items():
            with self.subTest(name):
                self.both(rom, 60)

    def test_mmc3_four_screen(self):
        rom = mmc3_rom(0x80, ctrl_mask=0x38, latch_mask=0x03, flags6=0x08, wait_mask=0x0F)
        for region in ("ntsc", "pal"):
            with self.subTest(region):
                self.both(rom, 60, "--region", region)

    def test_mmc3_mid_line_reopened_and_short_budgets(self):
        rom = mmc3_rom(0x80, ctrl_mask=0x38, latch_mask=0x03, reload_prob=1, wait_mask=0x03)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region):
                self.both(rom, 60, "--region", region)

    def test_mmc3_hosted_counter_end(self):
        # TxSROM (mapper 118) and TQROM / Mmc3x (mapper 119, mixed CHR ROM/RAM) under low latches,
        # mid-line re-opens, dark stretches, and SEI pending stretches.
        txsrom_init = store(0x00, 0x8000) + store(0x80, 0x8001) + store(0x02, 0x8000) + store(0x84, 0x8001)
        tqrom_init = store(0x02, 0x8000) + store(0x44, 0x8001) + store(0x03, 0x8000) + store(0x45, 0x8001)
        cases = {
            "TxSROM (mapper 118)": mmc3_rom(
                0x80, ctrl_mask=0x38, latch_mask=0x03, dark_stretches=True,
                sei_stretches=True, wait_mask=0x07, mapper=118, extra_init=txsrom_init,
            ),
            "TQROM (mapper 119)": mmc3_rom(
                0x80, ctrl_mask=0x38, latch_mask=0x03, dark_stretches=True,
                sei_stretches=True, wait_mask=0x07, mapper=119, extra_init=tqrom_init,
            ),
        }
        for name, rom in cases.items():
            with self.subTest(name):
                self.both(rom, 60)

    def test_mmc5_near_target_and_frame_end(self):
        sharp = mmc5_multi_split_rom(coarse_y_bad=False)
        for region in ("ntsc", "pal"):
            with self.subTest(f"sharp ({region})"):
                self.both(sharp, 60, "--region", region)
        with self.subTest("coarse_y >= 30 fallback"):
            self.both(mmc5_multi_split_rom(coarse_y_bad=True), 60)

    def test_mmc5_rendering_off_and_pending_sei(self):
        rom = mmc5_dark_and_pending_rom()
        for region in ("ntsc", "pal"):
            with self.subTest(region):
                self.both(rom, 60, "--region", region)


if __name__ == "__main__":
    unittest.main()
