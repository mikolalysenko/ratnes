"""Tests for the experimental consoles whose CPU and PPU share one address space (`crates/cart/src/board/exp_onebus.rt`
and `exp_onebus_write.rt`, `crates/nes/src/vt.rt`): 256, 270, 408 and 436.

`expected/board-exp-onebus.txt` has random writes for each submapper and the banks after them. FCEUmm's libretro core
showed the same banks and mirroring at each of these looks. The rest is what the wiki's pages say
(https://www.nesdev.org/wiki/VT02%2B_Registers and those behind it) and what FCEUmm does: see `docs/boards.md`.
"""
import os
import re
import subprocess
import unittest

import harness
import test_board_exp_host as host
from cart_helpers import BoardCase, info_cmd, nes2, parse_info, run_cartcheck
from harness import STATECHECK
from test_board_exp_mmc3 import CHR, PRG

EXPECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "expected", "board-exp-onebus.txt")
SUBMAPPERS = {256: range(10), 270: range(4), 408: range(1), 436: range(2)}
PAGES = ["r %04X" % (0x8100 + 0x2000 * n) for n in range(4)]


def image(mapper, submapper=0, prg=PRG, chr_=CHR, **more):
    return nes2(prg, chr_, mapper=mapper, submapper=submapper, **dict({"prg_ram_shift": 7, "chr_ram_shift": 7}, **more))


def writes(text):
    """The console hands its writes to $2010-$201F over at $4F10-$4F1F."""
    return host.writes(re.sub(r"\b201(?=[0-9A-F]=)", "4F1", text))


def scripts():
    """(mapper, submapper, [(writes, picture), ...]) for each run in the file."""
    with open(EXPECTED) as f:
        text = re.sub(r"(?m)^#.*\n", "", f.read())
    for part in text.split("\n\n"):
        name, *lines = part.strip().split("\n")
        mapper, submapper, _ = name.split(".")
        yield int(mapper), int(submapper), list(zip(lines[0::2], lines[1::2]))


def big_prg(size):
    """PRG ROM in which each byte is the number of its 256 KiB."""
    return b"".join(bytes([n]) * 0x40000 for n in range(size >> 18))


def vt_program():
    """512 KiB without CHR ROM. Each 1 KiB begins with its number. The program sets the PPU's address, then the bank
    registers at $2012 and $2016, and puts what it reads from $2007 at $10. A PPU that took $2016 for its address
    register would read from elsewhere."""
    prg = bytearray(b"".join(bytes([n & 255]) + bytes(1023) for n in range(512)))
    code = (
        b"\x78\xA2\xFF\x9A" b"\x2C\x02\x20\x10\xFB" b"\x2C\x02\x20\x10\xFB" b"\x2C\x02\x20"
        b"\xA9\x10\x8D\x06\x20" b"\xA9\x00\x8D\x06\x20" b"\xA9\x57\x8D\x12\x20" b"\xA9\x22\x8D\x16\x20"
        b"\xAD\x07\x20\xAD\x07\x20\x85\x10"
    )
    code += b"\x4C" + (0xE100 + len(code)).to_bytes(2, "little")
    prg[-0x1F00 : -0x1F00 + len(code)] = code
    prg[-6:] = b"\x00\xE1" * 3
    return bytes(prg)


class ExpOneBusTests(BoardCase):
    def looks(self, mapper, submapper, texts):
        got = self.run_cmds(image(mapper, submapper), [c for n, t in enumerate(texts, 1) for c in writes(t) + host.look(n)])
        return [host.picture(got[n * host.LOOK:(n + 1) * host.LOOK], n + 1) for n in range(len(texts))]

    def value(self, mapper, submapper, text, cmds, **more):
        return self.run_cmds(image(mapper, submapper, **more), writes(text) + cmds)

    def test_random_writes(self):
        count = 0
        for mapper, submapper, looks in scripts():
            with self.subTest(mapper=mapper, submapper=submapper, run=count):
                self.assertEqual(self.looks(mapper, submapper, [text for text, _ in looks]), [wanted for _, wanted in looks])
            count += 1
        self.assertEqual(count, 36)

    def test_outer_lines(self):
        """Banks of 8 and 16 MiB, which only a large image shows. The same lines are above the pages of CHR."""
        prg = big_prg(32 << 20)
        for mapper, submapper, text, pages in (
            (256, 0, "4100=10", (8, 0)), (256, 0, "4100=01", (0, 8)), (256, 0, "2018=10", (0, 1)),
            (270, 0, "412C=02", (64, 64)), (270, 0, "412C=04", (64, 64)),
            (270, 1, "412C=02", (64, 64)), (270, 1, "412C=04", (0, 0)),
            (270, 2, "412C=02", (64, 64)), (270, 2, "412C=04", (0, 0)),
            (270, 3, "412C=02", (0, 0)), (270, 3, "412C=04", (64, 64)),
            (408, 0, "4139=02", (64, 64)), (408, 0, "4139=0C", (0, 0)),
            (436, 0, "410F=20", (32, 32)), (436, 0, "410F=00", (0, 0)),
            (436, 0, "410F=00 4100=40", (64, 0)), (436, 0, "410F=00 4100=04", (0, 64)),
            (436, 1, "411C=01", (64, 64)), (436, 1, "411C=05", (0, 0)),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, text=text):
                got = self.run_cmds(image(mapper, submapper, prg, b""), writes(text) + ["r 8000", "pr 0000"])
                self.assertEqual(got, ["%02X" % n for n in pages])

    def test_the_ppu_sees_the_prg_rom(self):
        prg = b"".join(bytes([n]) * 1024 for n in range(256)) * 2
        got = self.run_cmds(image(256, 0, prg, b""), writes("2016=20 2012=37") + ["pr 0000", "pr 1000", "pw 1000 55", "pr 1000", "r 8000"])
        self.assertEqual(got, ["20", "37", "37", "00"])

    def test_timer(self):
        rise = ["pa 0000", "clk 8", "pa 1000", "irq"]
        for start, stop in (("4101=02 4102=00 4104=00", "4103=00"), ("C000=02 C001=00 E001=00", "E000=00"),
                            ("4101=02 C001=00 4104=00", "E000=00")):
            for mapper in SUBMAPPERS:
                with self.subTest(mapper=mapper, start=start):
                    got = self.value(mapper, 0, start, rise * 3 + writes(stop) + ["irq"])
                    self.assertEqual("".join(got), "0010")

    def test_timer_that_counts_lines(self):
        """With bit 7 of $410B the third read in a row of one address in a nametable counts, and A12 doesn't."""
        rise = ["pa 0000", "clk 8", "pa 1000", "irq"]
        got = self.value(256, 0, "410B=80 4101=01 4102=00 4104=00", rise * 3 + ["pr 2000", "pr 2000", "irq", "pr 2000", "irq",
                         "pr 2000", "pr 0000", "pr 2001", "pr 2001", "irq", "pr 2001", "irq"])
        self.assertEqual([x for x in got if len(x) == 1], list("000" "00" "01"))

    def test_registers_of_an_mmc3_can_be_off(self):
        got = self.value(256, 0, "8000=06 8001=05 410B=08 8001=07 4107=09", ["r 8100"])
        self.assertEqual(got, ["09"])
        got = self.value(256, 0, "8000=06 8001=05 410B=08 8001=07", ["r 8100"])
        self.assertEqual(got, ["05"])

    def test_chr_ram(self):
        for mapper, on, off in ((270, "4242=01", "4242=00"), (408, "4100=08", "4100=00")):
            with self.subTest(mapper=mapper):
                got = self.value(mapper, 0, on, ["pw 0123 5A", "pr 0123"] + writes(off) + ["pr 0100", "pw 0123 77"] + writes(on) + ["pr 0123"])
                self.assertEqual([got[0], got[2]], ["5A", "5A"])

    def test_ram(self):
        self.assertEqual(self.value(256, 0, "6123=5A 7FFF=A5", ["r 6123", "r 7FFF"]), ["5A", "A5"])

    def test_port_of_270(self):
        self.assertEqual(self.value(270, 0, "412C=FF", ["r 412C", "r 412D"]), ["00", "--"])
        self.assertEqual(self.value(256, 0, "412C=FF", ["r 412C"]), ["--"])

    def bits(self, count):
        """The serial ROM's next bits, each after a rise of the clock, on D3."""
        return ["w 4139 00", "w 4139 02", "r 4139"] * count

    def test_serial_rom_of_408(self):
        rom = bytes((n * 37 + 11) & 255 for n in range(256))
        order = ["w 4139 04"] + [c for n in range(8) for bit in [8 * (0x20 >> (7 - n) & 1)]
                                 for c in ("w 4139 %02X" % bit, "w 4139 %02X" % (bit | 2))]
        with_rom = dict(misc=rom)
        got = self.value(408, 0, "", order + self.bits(32), **with_rom)
        value = 0
        for byte in got:
            self.assertEqual(int(byte, 16) & 0xF7, 0x02)
            value = value << 1 | int(byte, 16) >> 3 & 1
        self.assertEqual(value.to_bytes(4, "big"), rom[:4])
        # another command is no command, and with bit 3 of $4138 the port reads back what was written, but for bit 0
        other = [c.replace(" 08", " 00").replace(" 0A", " 02") for c in order]
        self.assertEqual(set(self.value(408, 0, "", other + self.bits(16), **with_rom)), {"02"})
        self.assertEqual(self.value(408, 0, "4138=08 4139=FF", ["r 4139"], **with_rom), ["FE"])
        self.assertEqual(self.value(408, 0, "4139=FF", ["r 4139"]), ["--"])

    def test_the_serial_rom_goes_on_after_its_last_bit(self):
        rom = bytes([0xFF]) * 256
        order = ["w 4139 04"] + [c for n in range(8) for bit in [8 * (0x20 >> (7 - n) & 1)]
                                 for c in ("w 4139 %02X" % bit, "w 4139 %02X" % (bit | 2))]
        got = self.value(408, 0, "", order + self.bits(2048) + self.bits(8), misc=rom)
        self.assertEqual(got[2047], "0A")
        # the next eight clocks are a command again: zeros, and the last bit stays
        self.assertEqual(set(got[2048:]), {"0A"})
        again = self.value(408, 0, "", order + self.bits(2048) + order[1:] + self.bits(1), misc=rom)
        self.assertEqual(again[-1], "0A")

    def test_with_the_serial_rom_another_register_has_408s_outer_lines(self):
        prg = big_prg(32 << 20)
        got = self.run_cmds(image(408, 0, prg, b"", misc=bytes(256)), writes("4139=02 410F=00") + ["r 8000"] + writes("410F=20") + ["r 8000"])
        self.assertEqual(got, ["00", "40"])

    def test_reset(self):
        for mapper in SUBMAPPERS:
            with self.subTest(mapper=mapper):
                start = self.value(mapper, 0, "", PAGES)
                got = self.value(mapper, 0, "4107=12 4108=13 410B=02 410A=40", ["rst 0"] + PAGES)
                self.assertEqual(got, start)

    def test_the_console_keeps_these_writes_from_the_ppu(self):
        path = self.rom(image(256, 0, vt_program(), b""))
        for length in (("--frames", 8), ("--cycles", 200000)):
            done = harness.ratnes("run", path, *length, "--peek", "0010")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(b"0010=57", done.stdout.replace(b" ", b""))
        for steps in ("step_n 8 00 00", "step_cycles 200000 00 00", "\n".join(["step 00 00"] * 8)):
            done = subprocess.run([harness.RATNES, "pipe", path], input=(steps + "\npeek 0010\nquit\n").encode(),
                                  capture_output=True, timeout=60)
            self.assertIn(b"ok peek 0010 57\n", done.stdout, steps)

    def test_states(self):
        for mapper in SUBMAPPERS:
            for more in ({}, {"misc": bytes(range(256))}):
                with self.subTest(mapper=mapper, misc=bool(more)):
                    done = subprocess.run([STATECHECK, "roundtrip", self.rom(image(mapper, **more)), "200", "3"],
                                          capture_output=True, timeout=60)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_cpu_with_exchanged_opcodes_is_refused(self):
        for mapper in SUBMAPPERS:
            for submapper in (10, 15):
                done = run_cartcheck(self.rom(image(mapper, submapper)), "r 8000\n")
                self.assertNotEqual(done.returncode, 0, (mapper, submapper))
                self.assertIn(b"unsupported mapper %d" % mapper, done.stderr)

    def test_info_says_that_they_are_experimental(self):
        for mapper, submappers in SUBMAPPERS.items():
            facts = dict(parse_info(info_cmd(self.rom(image(mapper, submappers[-1]))).stdout))
            self.assertEqual(facts["experimental"], "yes")
            self.assertNotEqual(facts["board"], "unknown")


if __name__ == "__main__":
    unittest.main()
