"""The MMC3's filter on PPU A12: a rise clocks the counter if three falls of M2 before it found A12 low.

Three flip-flops in a row on the chip's die do that: "The IRQ timer is ticked after PPU_A12 has been
low for 3 falling edges of M2" (https://github.com/furrtek/SiliconRE/tree/master/Nintendo/MMC3C), as
the wiki has it: https://www.nesdev.org/wiki/MMC3#IRQ_Specifics.
"""
import os

from cart_helpers import BoardCase, nes2
from harness import ratnes
from test_board_mmc5 import _Asm, _emit_clear_oam_and_sprite0, _emit_wait_vblanks
from test_host import make_rnm

FRAMES = 25


class A12FilterTests(BoardCase):
    def test_three_falls_of_m2(self):
        """With a latch of 0 every clock of the counter is an interrupt. The clocks: 2 cycles are too
        few, 3 are enough, and a rise in between starts the count again."""
        image = nes2(bytes(0x8000), bytes(0x2000), mapper=4)
        start = "w C000 00;w C001 00;w E001 00;pa 1000;w E000 00;w E001 00;pa 0000;"
        for cycles in range(8):
            with self.subTest(cycles=cycles):
                got = self.run_cmds(image, [start + "clk %d;pa 1000;irq" % cycles])
                self.assertEqual(int(got[0]), int(cycles >= 3))
        got = self.run_cmds(image, [start + "clk 2;pa 1000;pa 0000;clk 2;pa 1000;irq;pa 0000;clk 3;pa 1000;irq"])
        self.assertEqual([int(v) for v in got], [0, 1])

    def program(self, tables, latch):
        """Loads the counter with `latch` in each vertical blank, with `tables` in $2000, and stores at $20
        and up, for each frame, $80 and the number of its interrupts."""
        a = _Asm(0xE000)
        a.sei()
        a.ldx_imm(0xFF)
        a.txs()
        a.lda_imm(0x40)
        a.sta_abs(0x4017)
        _emit_wait_vblanks(a, 2)
        _emit_clear_oam_and_sprite0(a, 0xF0, 0, 0, 0)
        for address, value in ((0x2006, 0), (0x2006, 0), (0xC000, latch), (0xC001, 0), (0xE000, 0), (0xE001, 0)):
            a.lda_imm(value)
            a.sta_abs(address)
        a.bit_abs(0x2002)
        a.label("top")
        a.bit_abs(0x2002)
        a.bpl("top")
        a.lda_imm(0x80 | tables)
        a.sta_abs(0x2000)
        a.lda_imm(0x1E)
        a.sta_abs(0x2001)
        a.cli()
        a.label("idle")
        a.jmp("idle")
        a.label("irq")
        a.inc_zp(0x10)
        a.sta_abs(0xE000)
        a.sta_abs(0xE001)
        a.rti()
        a.label("nmi")
        a.sta_abs(0xC001)
        a.emit(0xA6, 0x11)  # LDX $11
        a.lda_zp(0x10)
        a.emit(0x09, 0x80)  # ORA #$80
        a.emit(0x95, 0x20)  # STA $20,X
        a.inc_zp(0x11)
        a.lda_imm(0)
        a.sta_zp(0x10)
        a.rti()
        code = a.finish()
        prg = bytearray(b"\xEA" * 0x8000)
        prg[0x6000:0x6000 + len(code)] = code
        prg[-6:] = a.labels["nmi"].to_bytes(2, "little") + b"\x00\xE0" + a.labels["irq"].to_bytes(2, "little")
        return nes2(bytes(prg), bytes(0x2000), mapper=4)

    def frames(self, tables, latch, region="ntsc", alignment=0, offset=0):
        """The interrupts in each of 18 whole frames."""
        image = self.program(tables, latch)
        path, movie = self.rom(image), os.path.join(self.dir.name, "a.rnm")
        with open(movie, "wb") as out:
            out.write(make_rnm(image, ["f . ........ -"] * FRAMES, region=region, alignment=alignment))
        done = ratnes("run", path, "--movie", movie, "--region", region, "--frames", FRAMES, "--power-on-dot-offset",
                      offset, "--peek", ",".join("%04X" % (0x20 + n) for n in range(20)))
        self.assertEqual(done.returncode, 0, done.stderr)
        shown = [int(line.split(b"=")[1], 16) for line in done.stdout.splitlines() if line.startswith(b"peek ")]
        self.assertTrue(all(value >= 0x80 for value in shown[:20]), shown)
        return [value - 0x80 for value in shown[2:20]]

    def test_the_line_that_shakes(self):
        """With the background at $1000 the counter gets a clock at the first pattern fetch of the pre-render
        line, one there at dot 325, and one in each line of the picture: 242. "The missing dot on the 2C02
        causes the very first scanline to sometimes count twice": A12 is low for 8 dots, which hold two or
        three falls of M2. Two frames last a whole number of CPU cycles, so it is every second frame or none,
        and which of them hangs on the phase at power-on: in Wario's Woods a line may flicker "with some
        PPU-CPU reset alignments". Of the three dots at which the CPU can start, two show it. UNPINNED: which."""
        for alignment in range(4):
            shaken = 0
            for offset in range(3):
                got = self.frames(0x10, 242, alignment=alignment, offset=offset)
                with self.subTest(alignment=alignment, offset=offset):
                    self.assertIn(got, ([0] * 18, [0, 1] * 9, [1, 0] * 9))
                    shaken += any(got)
            self.assertEqual(shaken, 2, alignment)
        self.assertEqual(self.frames(0x10, 241), [1] * 18)
        self.assertEqual(self.frames(0x10, 243), [0] * 18)

    def test_no_line_shakes_without_the_missing_dot(self):
        """Nor with the background at $0000, nor on PAL, where every frame has all its dots."""
        self.assertEqual(self.frames(0x08, 240), [1] * 18)
        self.assertEqual(self.frames(0x08, 241), [0] * 18)
        self.assertEqual(self.frames(0x10, 241, region="pal"), [1] * 18)
        self.assertEqual(self.frames(0x10, 242, region="pal"), [0] * 18)
