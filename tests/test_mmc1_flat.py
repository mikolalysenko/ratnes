"""Attempts to refute the theorem about flat images on an MMC1 (crates/lift/proofs/Mmc1Bound.antt).

LIMIT: the theorem is about 32 KB images that never write to the mapper. It gives no bound for a
real MMC1 game, and nothing here does.

It says: while no store goes to 8000h or above, a console with an MMC1 reads the flat image, and a
bound that `liftcheck` accepts for the flat image holds on that console too. A proof can be about the
wrong thing, so these tests run consoles and look for a case where that is false.

- `SumTests`: the program sums its 128 pages of ROM again and again, while its NMI handler stores at
  random everywhere below 8000h, starts OAM and DMC DMA out of ROM and the PPU draws.
- `BoundTests`: images with random stores and a certificate; the goal must not come before the bound.
  The second half of each image holds a handler that reaches the goal at once.

Each has its opposite: the same image, but five writes choose another bank. The sums must then be the
other bank's and the goal must come before the bound. This shows that the premise is needed, and that
these tests can see a console that does not read the flat image.

https://www.nesdev.org/wiki/MMC1
"""
import os
import random
import re
import tempfile
import unittest

from tests import harness
from tests.test_liftcheck_attack import (
    SPLIT_FRAME_RE, all_states_member, nmi_entry_member, pack_cert, power_on_member, run_liftcheck)
from tests.test_writers import Asm

PHASES = [(get, dot) for get in "01" for dot in "012"]
# Until the PPU listens (https://www.nesdev.org/wiki/PPU_power_up_state): LDA $2002, and twice more LDA $2002; BPL.
WAIT = [0xAD, 0x02, 0x20] + [0xAD, 0x02, 0x20, 0x10, 0xFB] * 2
RMW = [0xEE, 0xCE, 0x0E, 0x4E, 0x2E, 0x6E]               # INC DEC ASL LSR ROL ROR, absolute; +10h: absolute,X
SUMS, POINTER = 0x300, 0x10


def lohi(a):
    return [a & 255, a >> 8 & 255]


def five_stores(at):
    """Five separate stores send the bits 1,0,0,0,0: bank 1, if `at` is in E000h-FFFFh."""
    return [0xA9, 0x01] + ([0x8D] + lohi(at) + [0x4A]) * 4 + [0x8D] + lohi(at)


def five_increments(at):
    """An INC writes twice in a row, and the chip takes only the first, the old byte. With 01h there
    this sends five ones: bank 15, which is bank 1 of the two."""
    return ([0xEE] + lohi(at)) * 5


def target(rng, plain):
    """An address below 8000h that the programs do not need themselves; `plain`: no register of the console."""
    kinds = ["ram", "ram", "card", "card", "edge"]
    kind = rng.choice(kinds if plain else kinds + ["ppu", "ppu", "apu"])
    if kind == "ram":
        return rng.choice([0, 0x800, 0x1000, 0x1800]) + rng.randrange(0x400, 0x800)
    if kind == "card":
        return rng.randrange(0x4020, 0x8000)
    if kind == "edge":
        return rng.choice([0x5FFF, 0x6000, 0x7FFE, 0x7FFF])
    if kind == "ppu":                                     # all but the control register, which has the NMI switch
        return 0x2000 + 8 * rng.randrange(0x400) + rng.choice([1, 3, 4, 5, 6, 7])
    return rng.choice([a for a in range(0x4000, 0x4020) if a != 0x4014])


def random_store(rng, plain):
    """One store or read-modify-write below 8000h, with what it needs in the registers."""
    at, v, i = target(rng, plain), rng.randrange(256), rng.randrange(256)
    base = lohi(at - i)
    set_a, set_x, set_y = [0xA9, v], [0xA2, i], [0xA0, i]
    forms = [
        [rng.choice(RMW)] + lohi(at),
        set_x + [rng.choice(RMW) + 0x10] + base,
        set_a + [0x8D] + lohi(at), set_x + [0x8E] + lohi(at), set_y + [0x8C] + lohi(at),
        set_a + set_x + [0x9D] + base,
        set_a + set_y + [0x99] + base,
        [0xA9, base[0], 0x85, POINTER, 0xA9, base[1], 0x85, POINTER + 1] + set_a + set_y + [0x91, POINTER],
        [0xA9, at & 255, 0x85, POINTER, 0xA9, at >> 8, 0x85, POINTER + 1] + set_a + set_x
        + [0x81, (POINTER - i) & 255],
    ]
    return rng.choice(forms)


def wrapped_store(rng):
    """An indexed store whose base lies in ROM: the sum passes FFFFh, so it goes to page 0."""
    at = rng.randrange(0x90, 0xFF)
    i = rng.randrange(at + 1, 256)
    return [0xA9, rng.randrange(256), 0xA2, i, rng.choice([0x9D, 0xFE, 0xDE])] + lohi(at - i)


def page_sum(page):
    a = carry = 0
    for b in page:
        a, carry = (a + b + carry) & 255, (a + b + carry) >> 8
    return a


def sums(prg):
    return [page_sum(prg[p:p + 256]) for p in range(0, 0x8000, 256)]


def summing_image(rng, select=()):
    """32 KB of random bytes; the program is in the upper half, which stays in place in mode 3."""
    a = Asm(0xC000)
    a.label("reset")
    a.op(0x78, 0xD8, 0xA2, 0xFF, 0x9A, *select, *WAIT)
    a.op(0xA9, 0x80, 0x8D, 0x00, 0x20, 0xA9, 0x1E, 0x8D, 0x01, 0x20)    # NMI on, drawing on
    a.label("round")
    a.op(0xA9, 0x80, 0x85, 0x01, 0xA9, 0x00, 0x85, 0x00, 0xA2, 0x00)    # ($00) = 8000h, X = 0
    a.label("page")
    a.op(0xA0, 0x00, 0x98, 0x18)
    a.label("add")
    a.op(0x71, 0x00, 0xC8, 0xD0, "<reladd")                             # ADC ($00),Y; INY; BNE
    a.op(0x85, 0x02, 0xA4, 0x03, 0xF0, "<relkeep")                      # nothing to compare with in round 0
    a.op(0xDD, *lohi(SUMS), 0xF0, "<relkeep", 0xE6, 0x04)               # CMP sums,X; INC $04 if it changed
    a.label("keep")
    a.op(0xA5, 0x02, 0x9D, *lohi(SUMS), 0xE6, 0x01, 0xE8, 0x10, "<relpage")
    a.op(0xE6, 0x03, 0x4C, "round")
    a.label("nmi")
    a.op(0x48, 0x8A, 0x48, 0x98, 0x48, 0xE6, 0x05, 0xA5, 0x05, 0x29, 0x07, 0x0A, 0xAA)
    a.op(0xBD, "table", 0x85, 0x06, 0xE8, 0xBD, "table", 0x85, 0x07, 0x6C, 0x06, 0x00)
    for k in range(8):                                                  # one of eight lots of stores a frame
        a.label(f"lot{k}")
        for _ in range(10):
            a.op(*random_store(rng, False))
        a.op(*wrapped_store(rng))
        a.op(0xA9, 0x80 | rng.randrange(128), 0x8D, *lohi(0x2000 + 8 * rng.randrange(0x400)))
        a.op(0xA9, rng.randrange(0x80, 0x100), 0x8D, 0x14, 0x40)        # OAM DMA from a page of ROM
        a.op(0xA9, rng.randrange(256), 0x8D, 0x12, 0x40, 0xA9, 0x1F, 0x8D, 0x15, 0x40)     # and DMC DMA
        a.op(0x4C, "end")
    a.label("end")
    a.op(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)
    a.label("table")
    a.op(*[f"lot{k}" for k in range(8)])
    code = a.done()
    prg = bytearray(rng.randbytes(0x8000))
    prg[0x4000:0x4000 + len(code)] = code
    prg[0x7FFA:] = bytes(lohi(a.labels["nmi"]) + lohi(0xC000) * 2)
    return bytes(prg)


def counting_image(rng, n, select=()):
    """The goal, 01h in $0001, comes with the n-th NMI. In the second half the handler sets it at once.
    Returns the bytes and the address of the idle loop, which switches NMI on in every round, because
    the PPU ignores that at first (https://www.nesdev.org/wiki/PPU_power_up_state)."""
    reset = [0x78, 0xA2, 0xFF, 0x9A] + list(select) + [0xA9, 0x80]
    loop = 0x8000 + len(reset)
    reset += [0x8D, 0x00, 0x20, 0x4C] + lohi(loop)
    honest = [0x48] + [b for _ in range(12) for b in random_store(rng, True)] + wrapped_store(rng)
    honest += [0xE6, 0x00, 0xA5, 0x00, 0xC9, n, 0xD0, 0x04, 0xA9, 0x01, 0x85, 0x01, 0x68, 0x40]
    hasty = [0x48, 0xA9, 0x01, 0x85, 0x01, 0x68, 0x40]
    assert len(reset) <= 0x40
    halves = [bytes(reset).ljust(0x40, b"\xEA") + bytes(code) for code in (honest, hasty)]
    prg = bytearray(b"".join(h.ljust(0x4000, b"\xEA") for h in halves))
    prg[0x7FE0] = 0x01                                                  # what the increments start from
    prg[0x7FFA:] = bytes(lohi(0x8040) + lohi(0x8000) * 2)
    return bytes(prg), loop


def counting_cert(n, loop):
    """The goal needs n frames: a member for each count and each address the NMI can return to."""
    members = [power_on_member(h=n, targets=[1, 2])]
    for c in range(n - 1):
        after = [2 * c + 3, 2 * c + 4] if c < n - 2 else [2 * n - 1]
        members += [nmi_entry_member(h=n - 1 - c, count_val=c, targets=after, idle_pc=pc) for pc in (loop, loop + 3)]
    for m in members[1:]:
        m["a"] = (0x80, 0xFF)                                           # what the idle loop stores
    return pack_cert(n, [(0x0001, 0x01, 0xFF)], members + [all_states_member()], prg_len=0x8000, max_nodes=60000)


class Console(unittest.TestCase):
    def run_image(self, prg, mapper, *args, chr_data=b""):
        with tempfile.TemporaryDirectory(prefix="ratnes_flat_") as folder:
            path = os.path.join(folder, "image.nes")
            with open(path, "wb") as f:
                f.write(harness.ines(prg, chr_data, mapper=mapper))
            res = harness.ratnes("run", path, *args)
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        return res.stdout.decode("utf-8", "replace")


class SumTests(Console):
    def sums_seen(self, prg, mapper, phase, chr_data=b""):
        """The sums the program leaves, after three rounds in which none of them changed."""
        cells = [3, 4] + list(range(SUMS, SUMS + 128)) + list(range(0x400, 0x800))
        out = self.run_image(prg, mapper, "--frames", 45, "--power-on-get-first", phase[0], "--power-on-dot-offset",
                             phase[1], "--peek", ",".join(f"{c:04X}" for c in cells), chr_data=chr_data)
        ram = {int(a, 16): int(v, 16) for a, v in re.findall(r"^peek ([0-9A-F]{4})=([0-9A-F]{2})$", out, re.M)}
        self.assertGreaterEqual(ram[3], 3, "the program did not get through its rounds")
        self.assertEqual(ram[4], 0, "a page's sum changed while the program ran")
        self.assertTrue(any(ram[c] for c in range(0x400, 0x800)), "the random stores did not happen")
        return [ram[SUMS + p] for p in range(128)]

    def test_rom_reads_flat_whatever_is_stored_below_8000h(self):
        for seed in range(8):
            with self.subTest(seed=seed):
                rng = random.Random(seed)
                prg = summing_image(rng)
                chr_data = rng.randbytes(0x2000) if seed % 2 else b""
                self.assertEqual(self.sums_seen(prg, 1, PHASES[seed % 6], chr_data), sums(prg))

    def test_the_limit_is_8000h(self):
        for at in (0x6000, 0x7FFF):
            prg = summing_image(random.Random(at), five_stores(at))
            self.assertEqual(self.sums_seen(prg, 1, PHASES[0]), sums(prg), f"five stores to {at:04X}h")

    def test_another_bank_gives_its_own_sums(self):
        for name, select in (("stores", five_stores(0xE000)), ("increments", five_increments(0xFFE0))):
            with self.subTest(name):
                prg = bytearray(summing_image(random.Random(100), select))
                prg[0x7FE0] = 0x01
                flat, other = sums(prg), sums(prg)[64:] * 2
                self.assertNotEqual(flat, other)
                self.assertEqual(self.sums_seen(bytes(prg), 1, PHASES[0]), other)
                self.assertEqual(self.sums_seen(bytes(prg), 0, PHASES[0]), flat)


class BoundTests(Console):
    def first_goal(self, prg, mapper, phase, warmup):
        """The number of the frame, counted from 0, at whose end the goal holds for the first time."""
        out = self.run_image(prg, mapper, "--frames", 10, "--split", "goal=ram:eq:0001:01", "--power-on-get-first",
                             phase[0], "--power-on-dot-offset", phase[1], "--ppu-warmup", warmup)
        hits = [int(m.group(1)) for line in out.splitlines() if (m := SPLIT_FRAME_RE.match(line))]
        self.assertEqual(len(hits), 1, out)
        return hits[0]

    def accepted(self, prg, cert):
        """The certificate's clause for the 32 KB: the checker wants them on an NROM board."""
        res = run_liftcheck(harness.ines(prg), cert)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_no_goal_before_the_bound(self):
        for seed in range(4):
            n = 3 + seed
            prg, loop = counting_image(random.Random(seed), n)
            cert = counting_cert(n, loop)
            self.accepted(prg, cert)
            for phase in PHASES:
                for warmup in ("on", "off"):
                    with self.subTest(seed=seed, phase=phase, warmup=warmup):
                        self.assertGreaterEqual(self.first_goal(prg, 1, phase, warmup), n)
                        self.assertGreaterEqual(self.first_goal(prg, 0, phase, warmup), n)

    def test_the_bound_is_reached(self):
        """The bound above is no empty one: one frame more would be false."""
        prg, _ = counting_image(random.Random(0), 3)
        self.assertEqual({self.first_goal(prg, m, PHASES[0], "off") for m in (0, 1)}, {3})

    def test_with_another_bank_the_goal_comes_too_early(self):
        for name, select in (("stores", five_stores(0xE000)), ("increments", five_increments(0xFFE0))):
            with self.subTest(name):
                prg, loop = counting_image(random.Random(7), 6, select)
                self.accepted(prg, counting_cert(6, loop))
                for phase in PHASES:
                    self.assertGreaterEqual(self.first_goal(prg, 0, phase, "on"), 6)
                    self.assertLess(self.first_goal(prg, 1, phase, "on"), 6)

    def test_the_checker_itself_takes_no_mapper_1_image(self):
        prg, loop = counting_image(random.Random(0), 3)
        res = run_liftcheck(harness.ines(prg, mapper=1), counting_cert(3, loop))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("mapper 1 is not NROM", res.stderr)


if __name__ == "__main__":
    unittest.main()
