"""$C001 of the MMC3 written again straight after the clock that answered it.

The counter's high bits go up at the write, and the chip reloads at the next clock only if the
clock before was not itself such a reload: https://www.nesdev.org/wiki/MMC3#IRQ_Specifics. On a
Sharp MMC3B with $C000 = 0 and $C001 written in every interrupt, starting from 24, a picture shows
two grey lines and 129 lines below them two more, and nothing else:
https://forums.nesdev.org/viewtopic.php?p=260948#p260948 (test_sharpmmc3b.png, two rows to a
line: rows 44 to 47 and 302 to 305); https://forums.nesdev.org/viewtopic.php?p=261236#p261236 has the cause.
"""
from cart_helpers import BoardCase, nes2
from harness import ines, ratnes
from test_board_mmc5 import _Asm, _emit_clear_oam_and_sprite0, _emit_wait_vblanks

CLOCK = "clk 4;pa 1000;irq;pa 0000;"
AGAIN = "w E000 00;w E001 00;"  # Acknowledge, and allow the next.
RESTART = "w C001 00;"


class Mmc3ReloadTests(BoardCase):
    def clocks(self, cmds, submapper=0):
        """The clocks of the counter, from 1, at which the interrupt line is up."""
        image = nes2(bytes(0x8000), bytes(0x2000), mapper=4, submapper=submapper)
        got = [int(v) for v in self.run_cmds(image, [cmds])]
        return [n for n, line in enumerate(got, 1) if line]

    def picture(self, submapper):
        """The clocks with an interrupt when each interrupt writes $C001, as the program in the
        forum does it, over the 241 of a frame."""
        cmds, seen = "w C000 18;" + RESTART + AGAIN, []
        while True:
            got = [n for n in self.clocks(cmds + CLOCK * (241 - cmds.count("irq")), submapper) if n > (seen or [0])[-1]]
            if not got:
                return seen
            seen.append(got[0])
            cmds += CLOCK * (got[0] - cmds.count("irq")) + "w C000 00;" + RESTART + AGAIN

    def test_the_picture_of_a_sharp_mmc3b(self):
        self.assertEqual(self.picture(0), [25, 26, 154, 155])

    def test_the_older_sharp_chip_misses_it_too(self):
        # Its counter goes from a number above 127 to 0, which counts as a change.
        self.assertEqual(self.picture(4), [25, 26, 154, 155])

    def test_one_clock_between_is_enough(self):
        """After a clock that only counted, the request is taken: every second clock from 25 on."""
        cmds = "w C000 01;" + (RESTART + AGAIN + CLOCK * 2) * 5
        self.assertEqual(self.clocks(cmds), [2, 4, 6, 8, 10])

    def test_a_third_write_is_taken(self):
        """blargg, mmc3_irq_tests/readme.txt: "If $C001 is written again at this point, on the
        next counter clock it will be reloaded normally." """
        start = "w C000 02;" + AGAIN + RESTART + CLOCK  # The counter is 2.
        self.assertEqual(self.clocks(start + RESTART + CLOCK + RESTART + CLOCK * 4), [5, 6])
        # Without the third the counter runs down from 128 + 2.
        self.assertEqual(self.clocks(start + RESTART + CLOCK * 140)[0], 131)

    def test_two_writes_before_a_clock(self):
        self.assertEqual(self.clocks("w C000 01;" + AGAIN + RESTART * 2 + CLOCK * 2), [2])

    def interrupts(self, *args):
        """Interrupts in a frame with $C000 = 0 and a handler that writes $C001 each time."""
        a = _Asm(0xE000)
        a.sei()
        a.ldx_imm(0xFF)
        a.txs()
        a.lda_imm(0x40)
        a.sta_abs(0x4017)
        _emit_wait_vblanks(a, 2)
        _emit_clear_oam_and_sprite0(a, 0xF0, 0, 0, 0)
        for address, value in ((0x2006, 0), (0x2006, 0), (0xC000, 0), (0xC001, 0), (0xE000, 0), (0xE001, 0)):
            a.lda_imm(value)
            a.sta_abs(address)
        a.bit_abs(0x2002)
        a.label("top")
        a.bit_abs(0x2002)
        a.bpl("top")
        a.lda_imm(0x88)  # Sprites at $1000, and an NMI at the end of the picture.
        a.sta_abs(0x2000)
        a.lda_imm(0x1E)
        a.sta_abs(0x2001)
        a.cli()
        a.label("idle")
        a.jmp("idle")
        a.label("nmi")
        a.sei()
        a.lda_zp(0x10)
        a.sta_zp(0x11)
        a.label("end")
        a.jmp("end")
        a.label("irq")
        a.inc_zp(0x10)
        for address in (0xE000, 0xC001, 0xE001):
            a.sta_abs(address)
        a.rti()
        code = a.finish()
        prg = bytearray(b"\xEA" * 0x8000)
        prg[0x6000:0x6000 + len(code)] = code
        prg[-6:] = a.labels["nmi"].to_bytes(2, "little") + b"\x00\xE0" + a.labels["irq"].to_bytes(2, "little")
        path = self.rom(ines(bytes(prg), bytes(0x2000), mapper=4))
        done = ratnes("run", path, "--frames", 8, "--peek", "0011", *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        return int(done.stdout.split(b"peek 0011=")[1][:2], 16)

    def test_each_makers_bits(self):
        """The first clock of the 241 gives an interrupt and the write after it is missed. The
        next comes after 128, 240 or 255 clocks, and the one behind it if it was the Sharp's."""
        for revision, count in (("sharp-b", 3), ("alt", 3), ("nec-a", 2), ("nec-b", 1)):
            with self.subTest(revision):
                self.assertEqual(self.interrupts("--board-revision", revision), count)


if __name__ == "__main__":
    import unittest
    unittest.main()
