"""tools/clocked: the step machine that counts every cycle, against `ratnes`, on images made here.

The program is of the kind that the tool is for. A loop that waits for the next vertical blank stirs a
number, so every cycle that a frame takes shows in RAM. NMI stays on while the handler works, and some
handlers are longer than a frame. Sprite DMA, the sample channel at every rate, reads of both
controllers while a sample plays, and switches of the picture come at changing moments.
"""
import os
import random
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRAMES = 400


def asm(org, items):
    """Bytes as they are; ("name",) is a label; (opcode, "name") an instruction with its address, or
    with the distance to it if it is a branch."""
    places, at = {}, org
    for it in items:
        if isinstance(it, bytes):
            at += len(it)
        elif len(it) == 1:
            places[it[0]] = at
        else:
            at += 2 if it[0] & 0x1F == 0x10 else 3
    out = b""
    for it in items:
        if isinstance(it, bytes):
            out += it
        elif len(it) == 2:
            to = places[it[1]]
            if it[0] & 0x1F == 0x10:
                far = to - org - len(out) - 2
                assert -128 <= far < 128, it
                out += bytes([it[0], far & 0xFF])
            else:
                out += bytes([it[0], to & 0xFF, to >> 8])
    return out


def h(text):
    return bytes.fromhex(text)


def game(seed):
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x1E, 0x2001), lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000),
        ("idle",), h("A5 1A 65 34 85 34"), (0x4C, "idle")])
    # $1A counts frames, $1B says that a handler is at work, $34 is stirred, $50 counts nested handlers,
    # $04/$05 are the pads and $06/$07 what they were
    busy = []
    for i in range(5):  # LDX $34 or a pad; count down; then something that depends on the time
        busy += [bytes([0xA6, rnd.choice([0x34, 0x34, 0x04, 0x1A])]), ("b%d" % i,), h("CA"), (0xD0, "b%d" % i),
                 h("A5 34 69") + bytes([rnd.randrange(256)]) + h("85 34")]
    nmi = asm(0xD000, [
        h("08 48 8A 48 98 48 AD 02 20 A4 1B"), (0xF0, "first"), (0x4C, "nested"), ("first",),
        h("E6 1B E6 1A"), lda_sta(0, 0x2003), lda_sta(2, 0x4014),
        lda_sta(0x10, 0x2000), lda_sta(0x90, 0x2000),
        # both controllers, as they are read while a sample may stop the processor
        h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88"), (0xD0, "pad")]
        + busy + [
        # A starts a sample whose place, length and rate depend on $34; B ends it
        h("A5 04 29 80"), (0xF0, "no_a"),
        h("A5 34 29 0F 8D 10 40 A5 34 8D 12 40 29 03 8D 13 40"),
        lda_sta(0x0F, 0x4015), lda_sta(0x1F, 0x4015), ("no_a",),
        h("A5 04 29 40"), (0xF0, "no_b"), lda_sta(0x0F, 0x4015), ("no_b",),
        # Down switches the picture off, Up on
        h("A5 04 29 04"), (0xF0, "no_d"), lda_sta(0, 0x2001), ("no_d",),
        h("A5 04 29 08"), (0xF0, "no_u"), lda_sta(0x1E, 0x2001), ("no_u",),
        # Start: a handler longer than a frame. LDY #30; LDX #0; DEX; BNE; DEY; BNE
        h("A5 04 29 10"), (0xF0, "short"),
        h("A0") + bytes([rnd.randrange(20, 50)]) + h("A2 00"), ("long",), h("CA"), (0xD0, "long"), h("88"), (0xD0, "long"), ("short",),
        # a bank by the low bits of $34, through a table: the board sees both values
        h("A5 34 29 03 A8 B9 00 FF 99 00 FF 20 00 80"),
        h("A9 00 85 1B"), (0x4C, "out"),
        ("nested",), h("E6 50 A5 34 65 1A 85 51 A0 01 B9 00 FF 99 00 FF 20 00 80"),
        ("out",), h("68 A8 68 AA 68 28 40")])
    banks = b"".join((bytes([0xA5, 0x34, 0x69, 17 * n + 1, 0x9D, 0x00, 0x03, 0xE6, 0x60 + n, 0x60])).ljust(0x4000, bytes([n])) for n in range(3))
    last = bytearray(rnd.randrange(256) for _ in range(0x4000))
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFF00, bytes([0, 1, 2, 1])), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        last[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(banks + bytes(last), mapper=2)


def inputs(seed):
    """Buttons held for some frames; seldom Start, which makes long handlers."""
    rnd, out, now = random.Random(seed), [], [0, 0]
    for _ in range(FRAMES):
        for k in (0, 1):
            if rnd.random() < 0.3:
                now[k] = rnd.choice([0, 1, 2, 0x10, 0x20, 0x40, 0x80, 0x81, 0xFF if k else 0x82, 8 if rnd.random() < 0.3 else 1])
        out.append(tuple(now))
    return out


class ClockedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.need_c()
        cls.dir = tempfile.TemporaryDirectory()
        cls.tool = os.path.join(cls.dir.name, "ckrun")
        subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "tools", "clocked"), "OUT=" + cls.dir.name], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def theirs(self, rom, pads, dot, get):
        """RAM at the start of every vertical blank, from `ratnes pipe`."""
        cmds = "".join("step_n 1 %02x %02x\npeek 0000 2048\n" % p for p in pads) + "quit\n"
        res = subprocess.run([harness.RATNES, "pipe", rom, "--power-on-dot-offset", str(dot), "--power-on-get-first", str(get)],
                             input=cmds.encode(), capture_output=True, timeout=300)
        lines = [l for l in res.stdout.decode().splitlines() if l.startswith("ok peek")]
        self.assertEqual(len(lines), len(pads), res.stdout[-300:])
        return b"".join(bytes.fromhex(l.split()[3]) for l in lines)

    def compare(self, seed, dot, get):
        rom, pads, trace = self.path("g.nes"), self.path("g.pads"), self.path("g.ram")
        with open(rom, "wb") as f:
            f.write(game(seed))
        given = inputs(seed)
        with open(pads, "w") as f:
            f.write("".join("%02X %02X\n" % p for p in given))
        want = self.theirs(rom, given, dot, get)
        with open(trace, "wb") as f:
            f.write(want)
        res = subprocess.run([self.tool, rom, pads, "--dot-offset", str(dot), "--get-first", str(get), "--compare", trace], capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, "seed %d, dot offset %d, get first %d: %s" % (seed, dot, get, res.stdout + res.stderr))
        self.assertIn("%d frames equal" % FRAMES, res.stdout)
        end = want[-2048:]
        return end[0x50], sum(end[0x60:0x63])

    def test_equal_to_ratnes_in_every_frame(self):
        nested = switched = 0
        for seed in range(12):
            a, b = self.compare(seed, seed % 3, seed // 3 % 2)
            nested, switched = nested + a, switched + b
        self.assertGreater(nested, 0)      # the games did what they are here for
        self.assertGreater(switched, 0)


if __name__ == "__main__":
    unittest.main()
