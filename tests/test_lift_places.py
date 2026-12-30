"""Tests for `liftcheck places`: tables of places for a cartridge with an MMC1.

Small programs, each with a table written by hand. The first never does anything, so its byte never
changes. The second waits twice for the vertical blank, so one frame at least ends before its byte
changes. The third counts NMIs. The fourth switches the sample channel on, which may then hold the
CPU at any time, and the last one starts a sprite DMA at the end of a frame. Each table is
accepted for what is true, and refused as soon as anything in it, or in the claim, is wrong.

https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
https://www.nesdev.org/wiki/NMI
https://www.nesdev.org/wiki/APU_DMC
https://www.nesdev.org/wiki/DMA
"""
import copy
import os
import struct
import subprocess
import tempfile
import unittest

from tests.harness import ines
from tests.test_liftcheck import LIFTCHECK

NONE = 0xFFFFFFFF
RUN, STEP, CUT, FLAG, LATE, COUNT, BOOK = range(7)
FULL = 29781
NOT_HELD = "rejected: the table does not hold\n"


def program(code, nmi=0xC020):
    """32 KB with this code at C000, where the MMC1 shows its last bank at power-on."""
    prg = bytearray(b"\xEA" * 32768)
    prg[0x4000:0x4000 + len(code)] = code
    prg[0x7FFA:0x8000] = struct.pack("<HHH", nmi, 0xC000, nmi)
    return prg


class Node:
    """A place with its time. Without other words it is the console at power-on, but for the PC."""

    def __init__(self, pc, **words):
        self.a = self.x = self.y = (0, 255)
        self.s, self.p = (0xFD, 255), (0x24, 255)
        self.pc, self.chip = pc, (0, 0, 12, 0, 0, 0)
        self.on, self.up, self.due, self.held = 0, 2, 0, 0
        self.bounded, self.late, self.loan, self.soon, self.seen, self.loud = 1, 0, 0, 0, 0, 0
        self.ticks, self.lo, self.hi = 0, 2386, 2396
        self.known = {}
        for name, value in words.items():
            assert hasattr(self, name), name
            setattr(self, name, value)

    def pack(self, base, at):
        """With the number of its template, and of the first of its cells."""
        return (bytes([*self.a, *self.x, *self.y, *self.s, *self.p]) + struct.pack("<H", self.pc)
                + bytes(self.chip) + bytes([self.on, self.up, self.due, self.held, self.bounded, self.late,
                                            self.loan, self.soon, self.seen, self.loud])
                + struct.pack("<IIIIII", self.ticks, self.lo, self.hi, base, at, at + len(self.known)))


def run(n):
    return (RUN, 0, 0, n, 0, 0)


def step(nmi=NONE, tick=NONE, held=NONE):
    """The entries behind the entry to an NMI, behind a tick in the instruction, and behind one
    that comes while the CPU is held in front of it."""
    return (STEP, 0, 0, nmi, tick, held)


def flag(bit, one, to):
    return (FLAG, bit, one, 0, to, 0)


class Table:
    """The claim, and entries of a node, its lines and the entry that they lead to.

    The first template has 0 in every byte, and the second knows nothing."""

    def __init__(self, cell, value, ticks, *entries):
        self.cell, self.value, self.ticks, self.entries = cell, value, ticks, list(entries)
        self.base = 0

    def pack(self):
        lines = [l for _, ls, _ in self.entries for l in ls]
        cells = [(cell, *byte) for node, _, _ in self.entries for cell, byte in node.known.items()]
        out = b"WALK0002" + struct.pack("<HBBIIIII", self.cell, self.value, 0, self.ticks, 2,
                                        len(self.entries), len(cells), len(lines))
        out += bytes(10240) + b"\xFF" * 10240 + bytes(2 * 10240)
        at = 0
        for node, _, _ in self.entries:
            out += node.pack(self.base, at)
            at += len(node.known)
        out += b"".join(struct.pack("<HBB", *cell) for cell in cells)
        at = 0
        for _, ls, to in self.entries:
            out += struct.pack("<III", at, at + len(ls), to)
            at += len(ls)
        return out + b"".join(struct.pack("<BBBBIII", kind, bit, one, 0, *exits) for kind, bit, one, *exits in lines)


class PlacesCase(unittest.TestCase):
    CODE = b""

    def answer(self, data, image=None):
        with tempfile.TemporaryDirectory() as root:
            image = ines(program(self.CODE), mapper=1) if image is None else image
            for name, content in (("rom", image), ("table", data)):
                with open(os.path.join(root, name), "wb") as out:
                    out.write(content)
            return subprocess.run([os.path.abspath(LIFTCHECK), "places", "rom", "table"], cwd=root,
                                  capture_output=True, text=True, timeout=60)

    def accept(self, table):
        result = self.answer(table.pack())
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn(f"places ram[{table.cell}]={table.value} not-before={table.ticks} ", result.stdout)

    def refuse(self, table, change=None, message=NOT_HELD):
        table = copy.deepcopy(table)
        if change:
            change(table)
        result = self.answer(table.pack())
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", message))


class Still(PlacesCase):
    """SEI, then a jump to itself for ever."""

    CODE = bytes([0x78, 0x4C, 0x01, 0xC0])

    def table(self, ticks=1000000):
        loop = Node(0xC001, late=1, soon=2, lo=0, bounded=0)
        return Table(0x12, 0x13, ticks,
                     (Node(0xC000), [(LATE, 0, 0, 0, 0, 0), run(1)], 1),
                     (loop, [run(1)], 1))

    def test_the_byte_never_changes(self):
        self.accept(self.table())
        self.accept(self.table(ticks=0xFFFFFFFE))

    def test_a_value_that_is_there_already(self):
        def change(t):
            t.value = 0
        self.refuse(self.table(), change)

    def test_a_byte_that_the_theorem_does_not_speak_of(self):
        for cell in (0x100, 0x1FF, 0x800, 0x2012, 0xFFFF):
            with self.subTest(cell):
                def change(t):
                    t.cell = cell
                self.refuse(self.table(), change)
        for cell in (0xFF, 0x200, 0x7FF):
            with self.subTest(cell):
                table = self.table()
                table.cell = cell
                self.accept(table)

    def test_a_circle_without_a_window(self):
        def change(t):
            t.entries[1] = (t.entries[1][0], [], 1)
        self.refuse(self.table(), change)

    def test_an_exit_to_no_entry(self):
        def change(t):
            t.entries[1] = (*t.entries[1][:2], 2)
        self.refuse(self.table(), change)

    def test_a_wrong_place(self):
        for words in ({"pc": 0xC002}, {"a": (1, 255)}, {"on": 1}, {"due": 1}, {"known": {5: (7, 255)}},
                      {"known": {2048: (1, 255)}}, {"known": {10240: (0, 255)}}, {"chip": (0, 0, 8, 0, 0, 0)},
                      {"seen": 1}, {"soon": 1}, {"loud": 1},
                      {"lo": 5000}, {"ticks": 1}, {"bounded": 1}):
            with self.subTest(words):
                def change(t):
                    for name, value in words.items():
                        setattr(t.entries[1][0], name, value)
                self.refuse(self.table(), change)

    def test_a_wrong_start(self):
        for words in ({"pc": 0xC001}, {"known": {0x7FF: (1, 255)}}, {"lo": 2387}, {"hi": 2395}, {"ticks": 1},
                      {"p": (0x20, 255)}, {"loud": 1}):
            with self.subTest(words):
                def change(t):
                    for name, value in words.items():
                        setattr(t.entries[0][0], name, value)
                self.refuse(self.table(), change)

    def test_templates(self):
        def missing(t):
            t.base = 2
        self.refuse(self.table(), missing)

        def empty(t):  # It says nothing of the byte of the claim.
            t.base = 1
        self.refuse(self.table(), empty)

        def filled(t):
            empty(t)
            for node, _, _ in t.entries:
                node.known = {0x12: (0, 255)}
        table = self.table()
        filled(table)
        self.accept(table)

    def test_the_last_of_two_cells_counts(self):
        data = self.table()
        data.entries[1][0].known = {5: (0, 255), 6: (0, 255)}
        whole = data.pack()
        first = struct.pack("<HBBHBB", 5, 0, 255, 6, 0, 255)
        self.assertEqual(whole.count(first), 1)
        for cells, code in ((struct.pack("<HBBHBB", 5, 7, 255, 5, 0, 255), 0), (struct.pack("<HBBHBB", 5, 0, 255, 5, 7, 255), 1)):
            with self.subTest(code):
                self.assertEqual(self.answer(whole.replace(first, cells)).returncode, code)

    def test_files_that_are_no_table(self):
        whole = self.table().pack()
        for data in (b"", whole[:20], whole[:-1], whole + b"\0", b"X" + whole[1:]):
            with self.subTest(len(data)):
                self.assertEqual(self.answer(data).returncode, 1)

    def test_other_cartridges(self):
        code = program(self.CODE)
        trained = ines(code, mapper=1, flags6=4)
        for image, reason in ((ines(code, mapper=0), "mapper 0 instead of 1"),
                              (trained[:16] + bytes(512) + trained[16:], "the file has a trainer")):
            with self.subTest(reason):
                result = self.answer(self.table().pack(), image)
                self.assertEqual((result.returncode, result.stderr), (1, f"rejected: {reason}\n"))


class Waits(PlacesCase):
    """Two loops that wait for the flag of the vertical blank, then the store.

    The flag may be up at power-on, so the first loop can end at once. Reading it takes it down, so
    the second one ends only when a frame has."""

    CODE = bytes([0x78, 0x2C, 0x02, 0x20, 0x10, 0xFB, 0x2C, 0x02, 0x20, 0x10, 0xFB,
                  0xA9, 0x13, 0x85, 0x12, 0x4C, 0x0F, 0xC0])

    def table(self, ticks=1):
        loose = {"p": (0x24, 0x3D), "lo": 0, "hi": FULL, "soon": 2}
        return Table(0x12, 0x13, ticks,
                     (Node(0xC000), [run(1)], 1),
                     (Node(0xC001, **loose), [step(), flag(7, 0, 2), step()], 1),
                     (Node(0xC004, **{**loose, "p": (0xA4, 0xBD)}, seen=1), [step()], 3),
                     (Node(0xC006, **loose, seen=1), [step(), step()], 3))

    def test_one_frame_has_to_end(self):
        self.accept(self.table())

    def test_two_frames_need_not(self):
        self.refuse(self.table(ticks=2))

    def test_the_flag_is_down_only_behind_a_read(self):
        for k in (2, 3):
            with self.subTest(k):
                def change(t):
                    t.entries[k][0].seen = 0
                self.refuse(self.table(), change)

    def test_both_halves_are_needed(self):
        def lost(t):
            t.entries[1] = (t.entries[1][0], [step(), flag(7, 0, 3), step()], 1)
        self.refuse(self.table(), lost)

        def uncut(t):
            t.entries[1] = (t.entries[1][0], [step(), step()], 1)
        self.refuse(self.table(), uncut)


class Counts(PlacesCase):
    """The NMI goes on, and each one adds one to the byte.

    With the flag up at power-on the first comes at once. Each later one needs the end of a frame."""

    CODE = bytes([0x78, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x06, 0xC0]) + b"\xEA" * 23 + bytes([0xE6, 0x12, 0x40])

    def loop(self, count, **words):
        stack = {} if count == 0 else {cell: (0, 0) for cell in (0x1FB, 0x1FC, 0x1FD)}
        return Node(0xC006, a=(0x80, 255), p=(0xA4, 255), on=1, lo=0, hi=FULL,
                    known={0x12: (count, 255), **stack}, **words)

    def handler(self, count, ticks):
        return Node(0xC020, a=(0x80, 255), p=(0xA4, 255), s=(0xFA, 255), on=1, lo=0, hi=3840, ticks=ticks,
                    known={0x12: (count, 255), 0x1FD: (0xC0, 255), 0x1FC: (0x06, 255), 0x1FB: (0xA4, 255)})

    def table(self, value=3, ticks=2):
        near = {"soon": 2, "due": 2, "held": 2}
        entries = [(Node(0xC000), [run(3)], 1),
                   (self.loop(0, **near), [step(2, 1)], 1),
                   (self.handler(0, 0), [run(2)], 3),
                   (self.loop(1), [step(NONE, 4)], 3),
                   (self.loop(1, ticks=1, **near), [step(5, 4)], 4),
                   (self.handler(1, 1), [run(2)], 6),
                   (self.loop(2, ticks=1), [step(NONE, NONE)], 6)]
        # Where so many frames have ended already, nothing is left to show.
        return Table(0x12, value, ticks, *(e if e[0].ticks < ticks else (e[0], [], NONE) for e in entries))

    def test_the_third_nmi_needs_two_frames(self):
        self.accept(self.table())

    def test_it_does_not_need_three(self):
        self.refuse(self.table(ticks=3))

    def test_the_second_needs_one(self):
        self.accept(self.table(value=2, ticks=1))
        self.refuse(self.table(value=2, ticks=2))

    def test_an_nmi_left_out(self):
        for k in (1, 4):
            with self.subTest(k):
                def change(t):
                    t.entries[k] = (t.entries[k][0], [step(NONE, k)], k)
                self.refuse(self.table(), change)

    def test_a_tick_left_out(self):
        def change(t):
            t.entries[3] = (t.entries[3][0], [step()], 3)
        self.refuse(self.table(), change)

    def test_a_wrong_handler(self):
        for words in ({"pc": 0xC021}, {"s": (0xFB, 255)}, {"hi": 3000}, {"due": 1, "up": 1}, {"ticks": 1},
                      {"p": (0xA0, 255)}):
            with self.subTest(words):
                def change(t):
                    for name, value in words.items():
                        setattr(t.entries[2][0], name, value)
                self.refuse(self.table(), change)

    def test_a_wrong_return_address(self):
        def change(t):
            t.entries[2][0].known[0x1FC] = (0x07, 255)
        self.refuse(self.table(), change)


class Plays(PlacesCase):
    """The sample channel goes on, then a jump to itself for ever.

    From the store on a fetch of the channel can hold the CPU at any time, so a frame may also end
    between two instructions."""

    CODE = bytes([0x78, 0xA9, 0x1F, 0x8D, 0x15, 0x40, 0x4C, 0x06, 0xC0])
    CAP = 29866

    def loop(self, **words):
        return Node(0xC006, **{"a": (0x1F, 255), "loud": 1, "loan": 1, "soon": 2, "lo": 0, "hi": self.CAP, **words})

    def uncounted(self):
        return Table(0x12, 0x13, 1000000,
                     (Node(0xC000), [(LATE, 0, 0, 0, 0, 0), run(3)], 1),
                     (self.loop(late=1, bounded=0), [run(1)], 1))

    def table(self, ticks=2):
        return Table(0x12, 0x13, ticks,
                     (Node(0xC000), [run(3)], 1),
                     (self.loop(), [step(NONE, 2, 2)], 1),
                     (self.loop(ticks=1), [step()], 2))

    def test_the_byte_never_changes(self):
        self.accept(self.uncounted())
        self.accept(self.table())

    def test_the_third_frame_needs_an_entry(self):
        self.refuse(self.table(ticks=3))

    def test_a_tick_left_out(self):
        for exits in ((NONE, 2, NONE), (NONE, NONE, 2)):
            with self.subTest(exits):
                def change(t):
                    t.entries[1] = (t.entries[1][0], [step(*exits)], 1)
                self.refuse(self.table(), change)

    def test_a_wrong_mark(self):
        for k in (1, 2):
            for words in ({"loud": 0}, {"loan": 0}, {"hi": self.CAP - 1}, {"lo": 5000}):
                with self.subTest((k, words)):
                    def change(t):
                        for name, value in words.items():
                            setattr(t.entries[k][0], name, value)
                    self.refuse(self.table(), change)

    def test_a_mark_that_is_no_bit(self):
        data = self.table()
        data.entries[1][0].loud = 2
        self.assertEqual(self.answer(data.pack()).returncode, 1)


class Masks(PlacesCase):
    """A store to the same register, but bit 4 of it decides. The flag of the vertical blank and the
    bits below it are not known, and the mask lets some of them through."""

    def program(self, mask):
        return bytes([0x78, 0xAD, 0x02, 0x20, 0x29, mask, 0x8D, 0x15, 0x40, 0x4C, 0x09, 0xC0])

    def table(self, mask, **words):
        loop = Node(0xC009, **{"a": (0, 255 - mask), "p": (0x24, 0xFD), "late": 1, "soon": 2, "lo": 0,
                               "bounded": 0, **words})
        return Table(0x12, 0x13, 1000000,
                     (Node(0xC000), [(LATE, 0, 0, 0, 0, 0), run(4)], 1),
                     (loop, [run(1)], 1))

    def code_of(self, mask, **words):
        image = ines(program(self.program(mask)), mapper=1)
        return self.answer(self.table(mask, **words).pack(), image).returncode

    def test_a_bit_that_is_known(self):
        self.assertEqual(self.code_of(0x0F), 0)
        self.assertEqual(self.code_of(0x0F, loud=1, loan=1), 1)

    def test_a_bit_that_is_not(self):
        self.assertEqual(self.code_of(0x1F), 1)
        self.assertEqual(self.code_of(0x1F, loud=1, loan=1), 1)


class Copies(PlacesCase):
    """A sprite DMA, then a jump to itself for ever. The frame may end while the DMA holds the CPU."""

    CODE = bytes([0x78, 0x8D, 0x14, 0x40, 0x4C, 0x04, 0xC0])

    def loop(self, loan, **words):
        return Node(0xC004, loan=loan, soon=2, lo=0, hi=30295 if loan else FULL, **words)

    def table(self, ticks=2):
        return Table(0x12, 0x13, ticks,
                     (Node(0xC000), [run(2)], 1),
                     (self.loop(1), [step(NONE, 3, 2)], 4),
                     (self.loop(1, ticks=1), [step()], 3),
                     (self.loop(0, ticks=1), [step()], 3),
                     (self.loop(0), [step(NONE, 3)], 4))

    def test_the_byte_never_changes(self):
        self.accept(self.table())

    def test_a_tick_left_out(self):
        for k, exits in ((1, (NONE, 3, NONE)), (1, (NONE, NONE, 2)), (4, ())):
            with self.subTest((k, exits)):
                def change(t):
                    t.entries[k] = (t.entries[k][0], [step(*exits)], 4)
                self.refuse(self.table(), change)


if __name__ == "__main__":
    unittest.main()
