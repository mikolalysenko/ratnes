"""Tests for tools/writers, the list of all stores of a banked game, on images built here.

One image is an MMC1 cartridge with four banks. It has a bank switch behind a routine, a dispatcher
that reads a jump table behind its call, a table of pointers, code that is copied to cartridge RAM and
run there, loops that store with an index and through a pointer, and a store through a pointer that
comes from the controller. The tool has to find every store with the right addresses, and everything
that tools/banked sees such a game do has to be in the list.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import ines, need_c

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "writers")
BANKED = os.path.join(ROOT, "tools", "banked")


class Asm:
    """A few lines of assembler: bytes at an address, labels, and references that are filled in later."""

    def __init__(self, org):
        self.org, self.out, self.labels, self.refs = org, bytearray(), {}, []

    def here(self):
        return self.org + len(self.out)

    def label(self, name):
        self.labels[name] = self.here()

    def op(self, *bs):
        """Bytes; a string is a label's address, '<rel' + label a branch's distance."""
        for b in bs:
            if isinstance(b, str):
                rel = b.startswith("<rel")
                self.refs.append((len(self.out), b[4:] if rel else b, rel))
                self.out += b"\0" if rel else b"\0\0"
            else:
                self.out.append(b)

    def done(self, known=None):
        names = dict(known or {}, **self.labels)
        for at, name, rel in self.refs:
            a = names[name]
            if rel:
                self.out[at] = (a - (self.org + at + 1)) & 255
            else:
                self.out[at:at + 2] = bytes([a & 255, a >> 8])
        return bytes(self.out)


def bank(*parts):
    """16 KiB with each (offset, bytes) in place."""
    b = bytearray(b"\x02" * 0x4000)     # 02 is no official opcode
    for at, data in parts:
        b[at:at + len(data)] = data
    return bytes(b)


def mmc1_game():
    """The image, its labels, and the config that states the copy."""
    fix = Asm(0xC000)
    fix.label("reset")
    fix.op(0x78, 0xD8, 0xA2, 0xFF, 0x9A)                    # SEI; CLD; LDX #$FF; TXS
    fix.op(0xA9, 0x00, 0x8D, 0x00, 0x20)                    # NMI off
    fix.op(0xA9, 0xFF, 0x8D, 0x00, 0x80)                    # reset the mapper's shift register
    fix.op(0xA9, 0x01, 0x20, "switch", 0x20, 0x00, 0x80)    # bank 1: copy the code to $6000
    fix.op(0xA9, 0x80, 0x8D, 0x00, 0x20)                    # NMI on
    fix.label("idle")
    fix.op(0x4C, "idle")
    fix.label("switch")                                     # the bank in A, one bit at a time
    for _ in range(4):
        fix.op(0x8D, 0x00, 0xE0, 0x4A)
    fix.op(0x8D, 0x00, 0xE0, 0x60)
    fix.label("dispatch")                                   # jumps to the entry A of the table behind the call
    fix.op(0x0A, 0xA8, 0x68, 0x85, 0x00, 0x68, 0x85, 0x01, 0xC8, 0xB1, 0x00, 0x85, 0x02)
    fix.op(0xC8, 0xB1, 0x00, 0x85, 0x03, 0x6C, 0x02, 0x00)
    fix.label("nmi")
    fix.op(0xA9, 0x00, 0x8D, 0x00, 0x20)                    # NMI off
    fix.op(0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40)
    fix.op(0xA2, 0x08)
    fix.label("read")
    fix.op(0xAD, 0x16, 0x40, 0x4A, 0x26, 0x20, 0xCA, 0xD0, "<relread")  # the pad to $20
    fix.op(0xA9, 0x02, 0x20, "switch", 0x20, "modes", 0x20, 0x00, 0x60)
    fix.op(0xE6, 0x10, 0xA5, 0x10, 0xC9, 0x03, 0x90, "<relfine", 0xA9, 0x00, 0x85, 0x10)
    fix.label("fine")
    fix.op(0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40)              # NMI on; RTI

    two = Asm(0x8000)
    two.label("modes")
    two.op(0xA5, 0x10, 0x20, "dispatch", "clear", "slots", "pointers")
    two.label("clear")                                      # 00 to $0400-$05FF through a pointer
    two.op(0xA9, 0x00, 0x85, 0x04, 0xA8, 0xA9, 0x04, 0x85, 0x05, 0xA2, 0x02, 0xA9, 0x00)
    two.label("fill")
    two.op(0x91, 0x04, 0xC8, 0xD0, "<relfill", 0xE6, 0x05, 0xCA, 0xD0, "<relfill", 0x60)
    two.label("slots")                                      # two counters in one loop
    two.op(0xA2, 0x05, 0xA0, 0x10)
    two.label("slot")
    two.label("st_x")
    two.op(0x9D, 0x00, 0x03)
    two.label("st_y")
    two.op(0x99, 0x20, 0x03)
    two.op(0xC8, 0xC8, 0xCA, 0x10, "<relslot", 0x60)
    two.label("pointers")                                   # a pointer from a table, and one from the pad
    two.op(0xA5, 0x20, 0x29, 0x01, 0xAA, 0xBD, "lows", 0x85, 0x06, 0xBD, "highs", 0x85, 0x07, 0xA0, 0x02)
    two.label("st_table")
    two.op(0x91, 0x06)
    two.op(0xA9, 0x00, 0x85, 0x08, 0xA5, 0x20, 0x85, 0x09, 0xA5, 0x20, 0xC9, 0x06, 0xD0, "<relskip")
    two.label("st_known")                                   # only with the pad at 06: at $0600
    two.op(0x91, 0x08)
    two.label("skip")
    two.op(0xA5, 0x20, 0x29, 0x07, 0x85, 0x21, 0xE6, 0x22, 0xA6, 0x22)
    two.label("st_any")                                     # the index is a counter in RAM
    two.op(0x9D, 0x00, 0x06, 0x60)
    two.label("lows")
    two.op(0x40, 0x80)
    two.label("highs")
    two.op(0x02, 0x07)

    ram = Asm(0x6000)                                       # runs from cartridge RAM
    ram.op(0xA6, 0x21, 0xE0, 0x08, 0xB0, "<relout")
    ram.label("st_ram")
    ram.op(0x9D, 0x80, 0x03)
    ram.label("out")
    ram.op(0x60)

    one = Asm(0x8000)
    size = len(ram.out)
    one.op(0xA2, size - 1)
    one.label("copy")
    one.op(0xBD, 0x00, 0x90)
    one.label("st_copy")
    one.op(0x9D, 0x00, 0x60, 0xCA, 0x10, "<relcopy", 0x60)

    b2 = two.done(fix.labels)
    vectors = b"".join(bytes([a & 255, a >> 8]) for a in (fix.labels["nmi"], fix.labels["reset"], fix.labels["reset"]))
    prg = (bank() + bank((0, one.done()), (0x1000, ram.done())) + bank((0, b2))
           + bank((0, fix.done(two.labels)), (0x3FFA, vectors)))
    places = {}
    for form, asm in (("03:%04X", fix), ("02:%04X", two), ("01:%04X", one), ("wram:%04X", ram)):
        places.update({k: form % v for k, v in asm.labels.items()})
    config = {"start": "fixed", "copies": [{"from": "01:9000", "to": "6000", "length": "%X" % size}]}
    return ines(prg, mapper=1), places, config


class WritersTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="ratnes_writers_")
        self.addCleanup(self.dir.cleanup)

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def run_tool(self, rom, config, *more, status=0):
        with open(self.path("game.nes"), "wb") as f:
            f.write(rom)
        with open(self.path("config.json"), "w") as f:
            json.dump(config, f)
        res = subprocess.run(
            [sys.executable, "-B", os.path.join(TOOL, "writers.py"), self.path("game.nes"), "--config", self.path("config.json"),
             "--save", self.path("list.json"), "--quiet", *more], capture_output=True, text=True)
        self.assertEqual(res.returncode, status, res.stdout[-3000:] + res.stderr[-3000:])
        with open(self.path("list.json")) as f:
            found = json.load(f)
        return res.stdout, {s["place"]: s for s in found["stores"]}, found["instructions"]

    def check(self, stores, place, how, *runs):
        s = stores[place]
        self.assertEqual((s["how"], [tuple(r) for r in s["addresses"]]), (how, list(runs)), s)

    def test_mmc1(self):
        rom, at, config = mmc1_game()
        text, stores, _ = self.run_tool(rom, config, "--reach", "6000-7FFF")
        self.check(stores, at["fill"], "pointer", ("0400", "05FF"))
        self.check(stores, at["st_x"], "index", ("0300", "0305"))
        self.check(stores, at["st_y"], "index", *[("%04X" % a, "%04X" % a) for a in range(0x330, 0x33B, 2)])
        self.check(stores, at["st_table"], "pointer", ("0242", "0242"), ("0782", "0782"))
        self.check(stores, at["st_known"], "pointer", ("0602", "0602"))
        self.check(stores, at["st_any"], "any", ("0600", "06FF"))
        self.check(stores, at["st_ram"], "index", ("0380", "0387"))
        self.check(stores, at["st_copy"], "index", ("6000", "6009"))
        self.assertIn("REACH 6000-7FFF: 1 stores", text)
        stops = text.split("\nSTOPS")[1].split("\n")[1:]
        self.assertEqual([s for s in stops if s], [], text)

    def test_unknown_pointer(self):
        """Without the comparison the pointer from the pad can be anything, and the tool has to say so."""
        rom, at, config = mmc1_game()
        code = bytes([0xA5, 0x20, 0xC9, 0x06, 0xD0])
        i = rom.index(code)
        rom = rom[:i + 2] + bytes([0xEA] * 4) + rom[i + 6:]
        _, stores, _ = self.run_tool(rom, config)
        self.check(stores, at["st_known"], "unknown")

    def test_without_the_copy(self):
        """Code in cartridge RAM that nobody stated is reported, not passed over."""
        rom, at, config = mmc1_game()
        del config["copies"]
        text, stores, _ = self.run_tool(rom, config)
        self.assertNotIn(at["st_ram"], stores)
        self.assertIn("calls 6000, where no code is known", text)

    def test_unknown_bank(self):
        """A bank that comes from the pad is reported, and no code in it is guessed."""
        rom, at, config = mmc1_game()
        call = bytes([0xA9, 0x02, 0x20])
        i = rom.index(call)
        rom = rom[:i] + bytes([0xA5, 0x20]) + rom[i + 2:]
        text, stores, _ = self.run_tool(rom, config)
        self.assertNotIn(at["st_x"], stores)
        self.assertIn("in an unknown bank, where no code is known", text)

    def test_claims(self):
        rom, at, config = mmc1_game()
        config["claims"] = {"0022": "00-10"}
        text, stores, _ = self.run_tool(rom, config)
        self.check(stores, at["st_any"], "any", ("0600", "06FF"))
        self.assertRegex(text, "%s +STA \\$0600,X +index\\+claims 0601-0611" % at["st_any"])
        self.assertRegex(text.split("\nCLAIMS")[1], "INC \\$22 +0022: 11")

    def test_nrom(self):
        """The same tool on 16 KiB without a mapper, mirrored, with an RTS that jumps through a table."""
        a = Asm(0xC000)
        a.label("reset")
        a.op(0xA2, 0xFF, 0x9A, 0xA9, 0x80, 0x8D, 0x00, 0x20)
        a.label("idle")
        a.op(0x4C, "idle")
        a.label("nmi")
        a.op(0xA9, 0x00, 0x8D, 0x00, 0x20)
        a.op(0xA5, 0x30, 0x29, 0x01, 0xAA, 0x20, "go", 0xE6, 0x30, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40)
        a.label("go")
        a.op(0xBD, "highs", 0x48, 0xBD, "lows", 0x48, 0x60)
        a.label("first")
        a.op(0x86, 0x40, 0x60)
        a.label("second")
        a.op(0x96, 0x50, 0x60)
        a.label("lows")
        first, second = a.labels["first"] - 1, a.labels["second"] - 1
        a.op(first & 255, second & 255)
        a.label("highs")
        a.op(first >> 8, second >> 8)
        code = a.done()
        vectors = b"".join(bytes([a.labels[k] & 255, a.labels[k] >> 8]) for k in ("nmi", "reset", "reset"))
        _, stores, _ = self.run_tool(ines(bank((0, code), (0x3FFA, vectors))), {})
        self.check(stores, "00:%04X" % a.labels["first"], "fixed", ("0040", "0040"))
        self.assertEqual(stores["00:%04X" % a.labels["second"]]["instruction"], "STX $50,Y")

    def test_against_a_run(self):
        """What tools/banked sees the game do is in the list, and a store that is left out is a fault."""
        need_c()
        rom, at, config = mmc1_game()
        with open(self.path("run.nes"), "wb") as f:
            f.write(rom)
        with open(self.path("pads"), "w") as f:
            for i in range(400):
                f.write("%02X 00\n" % (0x60 if i % 7 == 0 else i * 37 & 255))   # the game reads A first
        exe = os.path.join(self.path("build"), "banked")
        subprocess.run(["make", "-s", "-C", BANKED, "OUT=" + self.path("build"), exe], check=True)
        res = subprocess.run([exe, "run", self.path("run.nes"), "--pads", self.path("pads"), "--steps", "390",
                              "--cover", self.path("cover"), "--writers", self.path("writers")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        seen = ["--cover", self.path("cover"), "--writers", self.path("writers")]
        text, stores, _ = self.run_tool(rom, config, *seen)
        for name in ("fill", "st_x", "st_y", "st_table", "st_known", "st_any", "st_ram", "st_copy"):
            self.assertIsNotNone(stores[at[name]]["seen"], name)
        self.assertIn("missing here or going elsewhere: 0", text)
        del config["copies"]
        text, _, _ = self.run_tool(rom, config, *seen, status=1)
        self.assertIn("%s stored and is not in the list of stores" % at["st_ram"], text)


if __name__ == "__main__":
    unittest.main()
