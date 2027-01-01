"""Tests for `liftcheck places`: tables of places for a cartridge with an MMC1 or an MMC2.

Small programs, each with a table written by hand. The first never does anything, so its byte never
changes. The second waits twice for the vertical blank, so one frame at least ends before its byte
changes. The third counts NMIs. The fourth switches the sample channel on, which may then hold the
CPU at any time, and another one starts a sprite DMA at the end of a frame. In the next four, an NMI
handler may be interrupted by the next NMI, so that a row stands for many depths of the stack, the
player leaves a loop whose passes all take the same time, a handler waits for bit 6 of the status
register, and a program looks at that bit for ever while the sprites are off. Then one waits for an
NMI that comes promptly once the PPU has the bit for it. The one for the MMC2 chooses a bank and
runs in it. The last two store through a pointer that an index picks, and compare a number with a
byte of which only some bits are known. Each table is accepted for what is true, and refused as soon as anything in it, or in
the claim, is wrong.

https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
https://www.nesdev.org/wiki/PPU_registers#PPUMASK
https://www.nesdev.org/wiki/NMI
https://www.nesdev.org/wiki/APU_DMC
https://www.nesdev.org/wiki/DMA
https://www.nesdev.org/wiki/Stack
https://www.nesdev.org/wiki/Standard_controller
https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits
https://www.nesdev.org/wiki/MMC2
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
RUN, STEP, CUT, FLAG, LATE, COUNT, BOOK, LOOK, RUNGS = range(9)
DEPTHS = 128
FULL = 29781
NOT_HELD = "rejected: the table does not hold\n"


def program(code, nmi=0xC020):
    """32 KB with this code at C000, where the MMC1 shows its last bank at power-on."""
    prg = bytearray(b"\xEA" * 32768)
    prg[0x4000:0x4000 + len(code)] = code
    prg[0x7FFA:0x8000] = struct.pack("<HHH", nmi, 0xC000, nmi)
    return prg


class Node:
    """A place with its time. Without other words it is the console at power-on, but for the PC.

    It is a row of the table, which stands at depth 0 alone if nothing else is said. `times` has the
    ticks and the least cycles for each depth from 0 on, where they are not the same for all."""

    def __init__(self, pc, **words):
        self.a = self.x = self.y = (0, 255)
        self.s, self.p = (0xFD, 255), (0x24, 255)
        self.pc, self.chip = pc, (0, 0, 12, 0, 0, 0)
        self.on, self.up, self.due, self.held = 0, 2, 0, 0
        self.bounded, self.late, self.loan, self.soon, self.seen, self.loud = 1, 0, 0, 0, 0, 0
        self.ticks, self.lo, self.hi = 0, 2386, 2396
        self.glow, self.rung, self.dusk = 1, 0, 0
        self.sure, self.owed = 0, 0
        self.low, self.high, self.other, self.base, self.times = 0, 1, NONE, 0, None
        self.known = {}
        for name, value in words.items():
            assert hasattr(self, name), name
            setattr(self, name, value)

    def moments(self):
        return [(self.ticks, self.lo)] * self.high if self.times is None else list(self.times)

    def pack(self, base, at, first):
        """The row, with the numbers of its template and of its moment at depth 0, and of the first of
        its cells."""
        return (bytes([*self.a, *self.x, *self.y, *self.s, *self.p]) + struct.pack("<H", self.pc)
                + bytes(self.chip) + bytes([self.on, self.up, self.due, self.held, self.bounded, self.late,
                                            self.loan, self.soon | self.owed << 2 | self.sure << 4,
                                            self.seen, self.loud, self.glow,
                                            self.low, self.high, self.dusk])
                + struct.pack("<IIIIIII", self.hi, self.rung, base, at, at + len(self.known), first, self.other))


def run(n):
    return (RUN, 0, 0, n, 0, 0)


def step(nmi=NONE, tick=NONE, held=NONE):
    """The entries behind the entry to an NMI, behind a tick in the instruction, and behind one
    that comes while the CPU is held in front of it."""
    return (STEP, 0, 0, nmi, tick, held)


def flag(bit, one, to):
    return (FLAG, bit, one, 0, to, 0)


def look(to):
    """An instruction that loads from the status register. The runs that find bit 6 set are in `to`."""
    return (LOOK, 0, 0, 0, to, 0)


def rungs(n, to):
    """The first rungs of a ladder are in `to`, and the others go on."""
    return (RUNGS, 0, 0, n, to, 0)


def count(to):
    return (COUNT, 0, 0, 0, to, 0)


LATER = (LATE, 0, 0, 0, 0, 0)
BOOKED = (BOOK, 0, 0, 0, 0, 0)


def number(row):
    """The entry that a line names: the one at the top of a row, or for a pair `(row, by)` the one
    that is `by` numbers further on. At depth `d` it means the one `d` further on again."""
    if row == NONE:
        return row
    row, by = row if isinstance(row, tuple) else (row, 0)
    return DEPTHS * row + by


def named(line):
    """A line as it stands in the file, where it names entries and not rows."""
    kind, bit, one, a, b, c = line
    if kind == STEP:
        a, c = number(a), number(c)
    if kind in (STEP, CUT, FLAG, COUNT, LOOK, RUNGS):
        b = number(b)
    return struct.pack("<BBBBIII", kind, bit, one, 0, a, b, c)


class Table:
    """The claim, and entries of a node, its lines and the entry that they lead to. Another two words
    are the lines and the entry for the depths behind the first, if they are not the same.

    The first template has 0 in every byte, and the second knows nothing."""

    def __init__(self, cell, value, ticks, *entries):
        self.cell, self.value, self.ticks, self.entries = cell, value, ticks, list(entries)
        self.base = 0
        self.templates = [bytes(10240) + b"\xFF" * 10240, bytes(2 * 10240)]

    def pack(self):
        nodes = [entry[0] for entry in self.entries]
        cells = [(cell, *byte) for node in nodes for cell, byte in node.known.items()]
        moments = [moment for node in nodes for moment in node.moments()]
        lines, scripts = [], b""
        for _, *words in self.entries:
            own = b""
            for ls, to in zip(words[::2], words[1::2]):
                own += struct.pack("<III", len(lines), len(lines) + len(ls), number(to))
                lines += ls
            scripts += own if len(words) == 4 else 2 * own
        out = b"WALK0003" + struct.pack("<HBBIIIIIII", self.cell, self.value, 0, self.ticks, len(self.templates),
                                        len(nodes), len(cells), len(moments), len(lines), 0)
        out += b"".join(self.templates)
        at = first = 0
        for node in nodes:
            out += node.pack(self.base + node.base, at, first)
            at += len(node.known)
            first += len(node.moments())
        out += b"".join(struct.pack("<HBB", *cell) for cell in cells)
        out += b"".join(struct.pack("<II", *moment) for moment in moments)
        return out + scripts + b"".join(named(l) for l in lines)


class PlacesCase(unittest.TestCase):
    CODE = b""

    def image(self):
        return ines(program(self.CODE), mapper=1)

    # The tables that were accepted already, with their programs.
    HELD = set()

    def answer(self, data, image=None):
        with tempfile.TemporaryDirectory() as root:
            image = self.image() if image is None else image
            for name, content in (("rom", image), ("table", data)):
                with open(os.path.join(root, name), "wb") as out:
                    out.write(content)
            return subprocess.run([os.path.abspath(LIFTCHECK), "places", "rom", "table"], cwd=root,
                                  capture_output=True, text=True, timeout=60)

    def accept(self, table):
        result = self.answer(table.pack())
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        entries = sum(max(0, node.high - node.low) for node, *_ in table.entries)
        self.assertIn(f"places ram[{table.cell}]={table.value} not-before={table.ticks} "
                      f"rows={len(table.entries)} entries={entries} ", result.stdout)

    def refuse(self, table, change=None, message=NOT_HELD):
        """With a change, the table without it is accepted. So the change alone is what is wrong."""
        table = copy.deepcopy(table)
        if change:
            whole = (self.CODE, table.pack())
            if whole not in self.HELD:
                self.accept(table)
                self.HELD.add(whole)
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

    def test_a_line_that_leads_back_without_a_window(self):
        for line in (flag(0, 1, 1), (CUT, 0, 1, 5, 1, 0), count(1)):
            with self.subTest(line):
                table = self.table()
                loop = table.entries[1][0]
                loop.p, loop.known = (0x24, 0xFE), {5: (0, 0xFE)}  # The bits that the lines cut by.
                table.entries[1] = (loop, [run(1), line, step(NONE, 1)], 1)

                def change(t):
                    del t.entries[1][1][0]
                self.refuse(table, change)

    def test_ticks_that_are_not_counted_yet(self):
        """A late place holds runs for which more ticks have gone by than it says. `Count` parts them
        from the others, and they need an entry as well as those that have a tick in the next window."""
        for words in ({}, {"bounded": 1, "hi": FULL}):
            table = self.table()
            loop = table.entries[1][0]
            after = copy.deepcopy(loop)
            after.ticks = 1
            for name, value in words.items():
                setattr(loop, name, value)
            table.entries[1:] = [(loop, [count(2), step(NONE, 2)], 1), (after, [run(1)], 2)]
            for k, line in enumerate((count(NONE), step(NONE, NONE))):
                with self.subTest((words, k)):
                    def change(t):
                        t.entries[1][1][k] = line
                    self.refuse(table, change)

            def later(t):
                t.entries[2][0].ticks = 2
            self.refuse(table, later)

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
        for words in ({"pc": 0xC001}, {"known": {0x7FF: (1, 255)}}, {"lo": 2396}, {"hi": 2395}, {"ticks": 1},
                      {"p": (0x20, 255)}, {"loud": 1}):
            with self.subTest(words):
                def change(t):
                    for name, value in words.items():
                        setattr(t.entries[0][0], name, value)
                self.refuse(self.table(), change)

    def test_the_start_is_exact(self):
        """The first entry begins behind the seven cycles of RESET, with the flag of the vertical blank
        down. `test_a_wrong_start` has one cycle more at the lower end and one less at the upper."""
        table = self.table()
        start = table.entries[0][0]
        start.lo, start.hi, start.seen = 2395, 2396, 1
        self.accept(table)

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
        def newer(prg, submapper):
            """The same image with a header of NES 2.0: https://www.nesdev.org/wiki/NES_2.0"""
            image = bytearray(ines(prg, mapper=1))
            image[7], image[8], image[10] = image[7] | 8, submapper << 4, 7      # 64 << 7 bytes of RAM
            return bytes(image)

        code = program(self.CODE)
        self.assertEqual(self.answer(self.table().pack(), newer(code, 0)).returncode, 0)
        trained = ines(code, mapper=1, flags6=4)
        for image, reason in ((ines(code, mapper=0), "mapper 0 instead of 1 or 9"),
                              (trained[:16] + bytes(512) + trained[16:], "the file has a trainer"),
                              (newer(code, 5), "submapper 5 is another board"),
                              (newer(code, 7), "submapper 7 is another board"),
                              (newer(code * 16, 0), "a program of 524288 bytes")):
            with self.subTest(reason):
                result = self.answer(self.table().pack(), image)
                self.assertEqual((result.returncode, result.stderr), (1, f"rejected: {reason}\n"))


class Waits(PlacesCase):
    """Two loops that wait for the flag of the vertical blank, then the store.

    The table leaves open whether the flag is up at power-on, so the first loop can end at once.
    Reading it takes it down, so the second one ends only when a frame has."""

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

    The table leaves open whether the flag is up at power-on, so the first can come at once. Each
    later one needs the end of a frame."""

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


class Deep(PlacesCase):
    """An NMI handler that switches the NMI on again while it runs, so that the next NMI can open a
    second one inside it, and so on.

    Before that it has switched the NMI off and read the status register. The player says whether it
    then returns or waits for ever. If it waits, the next NMI finds it there, and the handler of that
    one can return into it. The table leaves open whether the flag is up at power-on, so the first NMI
    can come at once, but each one more needs the end of a frame. The byte changes as soon as a handler
    finds `limit` others open below it. The stack begins so low that they take it round the end of its
    page.

    A row of the table is one place in all these handlers, and its depth says how many are below."""

    MAIN, HANDLER, CALLED, BACK, WAITING, DUE, LAST = range(1, 8)

    @staticmethod
    def code(limit):
        """At C020 the handler: TSX, CPX, BEQ C037, JSR C040, and with the NMI on again LDA 4016, LSR A,
        BCS C036. At C033 it waits, at C036 it returns, and at C037 it changes the byte. At C040 are
        the store that switches the NMI off, and the load from the status register."""
        main = bytes([0x78, 0xA2, 0x05, 0x9A, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x09, 0xC0])
        return main + b"\xEA" * 20 + bytes([
            0xBA, 0xE0, (2 - 3 * limit) % 256, 0xF0, 0x12, 0x20, 0x40, 0xC0,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0xAD, 0x16, 0x40, 0x4A, 0xB0, 0x03, 0x4C, 0x33, 0xC0, 0x40,
            0xA9, 0x13, 0x85, 0x12, 0x4C, 0x3B, 0xC0, 0xEA, 0xEA,
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0x60])

    CODE = code.__func__(3)

    @staticmethod
    def stack(depth):
        """The template of a depth. All is 0 but for the page of the stack. There only the three bytes
        are known that this handler takes back, which are from the main loop or from a handler that
        waits."""
        page = [(0, 0)] * 256
        back = [(0xC0, 255), (0x33, 255), (0x24, 0xFD)] if depth else [(0xC0, 255), (0x09, 255), (0xA4, 255)]
        for i, byte in enumerate(back):
            page[(5 - 3 * depth - i) % 256] = byte
        values, masks = (bytes(byte[i] for byte in page) for i in (0, 1))
        return bytes(256) + values + bytes(10240 - 512) + b"\xFF" * 256 + masks + b"\xFF" * (10240 - 512)

    def table(self, limit=3, ticks=None):
        def place(pc, high=limit, more=0, **words):
            """So many handlers need as many frames, and `more`."""
            return Node(pc, **{"a": (0, 0), "x": (0, 0), "s": (0x02, 255), "on": 1, "base": 2, "high": high,
                               "times": tuple((d + more, 0) for d in range(high)), **words})
        page = {cell: (0, 0) for cell in range(0x100, 0x200)}
        # A handler that waits takes nothing back any more.
        waits = {"p": (0x24, 0xFD), "hi": FULL, "known": {cell: (0, 0) for cell in (0x103, 0x104, 0x105)}}
        table = Table(
            0x12, 0x13, limit if ticks is None else ticks,
            (Node(0xC000), [run(5)], self.MAIN),
            (Node(0xC009, a=(0, 0), x=(0, 0), s=(0x05, 255), p=(0xA4, 255), on=1, due=2, held=2, soon=2, lo=0,
                  hi=FULL, known=page), [step(self.HANDLER, self.MAIN)], self.MAIN),
            (place(0xC020, p=(0x24, 0x7D), hi=3840), [run(4)], self.CALLED),
            (place(0xC040, s=(0x00, 255), p=(0x24, 0x7C), hi=3900, known={0x102: (0xC0, 255), 0x101: (0x27, 255)}),
             [run(8), flag(0, 0, self.BACK), run(1)], self.WAITING),
            # Out of the lowest handler, or into the one below, which waits.
            (place(0xC031, p=(0x25, 0xFD), up=0, hi=4000), [run(2)], self.MAIN, [run(2)], (self.WAITING, -1)),
            (place(0xC033, high=limit - 1, up=0, other=self.LAST, **waits), [step(NONE, self.DUE)], self.WAITING),
            (place(0xC033, high=limit - 1, more=1, up=1, due=1, soon=2, **waits),
             [step((self.HANDLER, 1), self.DUE)], self.DUE),
            # The highest handler that the claim allows has a row of its own, which knows less. When
            # the frame ends there, the claim is over.
            (place(0xC033, low=limit - 1, up=0, y=(0, 0), **waits), [step()], self.LAST))
        table.templates += [self.stack(d) for d in range(limit)]
        return table

    def test_each_further_handler_needs_a_frame(self):
        for ticks in (1, 2, 3):
            self.accept(self.table(ticks=ticks))
        self.refuse(self.table(ticks=4))

    def test_as_many_as_a_row_can_hold(self):
        for limit in (1, 2, DEPTHS):
            with self.subTest(limit):
                self.CODE = self.code(limit)
                self.accept(self.table(limit))
                self.refuse(self.table(limit, ticks=limit + 1))
        self.CODE = self.code(DEPTHS + 1)  # That would be true too, but a row has no more depths.
        self.refuse(self.table(DEPTHS + 1))

    def test_a_depth_left_out(self):
        for row in (self.HANDLER, self.CALLED, self.BACK, self.WAITING, self.DUE, self.LAST):
            for name, by in (("low", 1), ("high", -1)):
                with self.subTest((row, name)):
                    def change(t):
                        node = t.entries[row][0]
                        setattr(node, name, getattr(node, name) + by)
                    self.refuse(self.table(), change)

    def test_a_start_that_stands_nowhere(self):
        for low, high in ((0, 0), (1, 1)):  # Then no script of its own would have been looked at.
            with self.subTest((low, high)):
                def change(t):
                    t.entries[0][0].low, t.entries[0][0].high = low, high
                self.refuse(self.table(), change)

    def test_a_depth_too_many(self):
        def lower(t):  # Then the last row has to hold one depth further down, and a frame may end there.
            t.entries[self.LAST][0].low -= 1
        self.refuse(self.table(), lower)
        for row in (self.HANDLER, self.CALLED, self.BACK, self.LAST):  # There is no template for it.
            with self.subTest(row):
                def higher(t):
                    t.entries[row][0].high += 1
                self.refuse(self.table(), higher)

    def test_a_wrong_byte_of_the_stack_at_one_depth(self):
        for depth in range(3):
            for byte in range(3):
                with self.subTest((depth, byte)):
                    def change(t):
                        whole = bytearray(t.templates[2 + depth])
                        whole[256 + (5 - 3 * depth - byte) % 256] ^= 0x40
                        t.templates[2 + depth] = bytes(whole)
                    self.refuse(self.table(), change)

    def test_a_wrong_byte_of_the_row(self):
        for cell in (0x101, 0x102):
            with self.subTest(cell):
                def change(t):
                    t.entries[self.CALLED][0].known[cell] = (0x28, 255)
                self.refuse(self.table(), change)

    def test_a_wrong_time_at_one_depth(self):
        def later(row, depth, ticks, lo):
            def change(t):
                node = t.entries[row][0]
                times = list(node.times)
                times[depth] = (times[depth][0] + ticks, lo)
                node.times = times
            return change
        for row, depths in ((self.HANDLER, 3), (self.CALLED, 3), (self.BACK, 3), (self.WAITING, 2), (self.DUE, 2)):
            for depth in range(depths):
                with self.subTest((row, depth)):
                    self.refuse(self.table(), later(row, depth, 1, 0))
        self.refuse(self.table(), later(self.LAST, 2, 1, 0))
        for depth in range(3):  # The entry to an NMI takes 7 cycles.
            with self.subTest(depth):
                table = self.table()
                later(self.HANDLER, depth, 0, 7)(table)
                self.accept(table)
                self.refuse(self.table(), later(self.HANDLER, depth, 0, 8))

    def test_a_row_in_place_of_another(self):
        for other in (NONE, self.BACK, self.DUE, self.WAITING):
            with self.subTest(other):
                def change(t):
                    t.entries[self.WAITING][0].other = other
                self.refuse(self.table(), change)
        for words in ({"pc": 0xC036}, {"p": (0x25, 0xFD)}, {"y": (1, 255)}, {"s": (0x03, 255)}, {"up": 1},
                      {"known": {0x12: (1, 255)}}):
            with self.subTest(words):
                def change(t):
                    for name, value in words.items():
                        setattr(t.entries[self.LAST][0], name, value)
                self.refuse(self.table(), change)

    def test_the_other_row_may_be_named(self):
        table = self.table()
        table.entries[self.CALLED] = (*table.entries[self.CALLED][:2], self.LAST)
        table.entries[self.WAITING][0].other, table.entries[self.LAST][0].other = NONE, self.WAITING
        self.accept(table)

    def test_four_rows_are_looked_at(self):
        for more, accepted in ((1, True), (2, True), (3, False)):
            with self.subTest(more):
                table = self.table()
                first = len(table.entries)
                table.entries[self.WAITING][0].other = first
                for k in range(more):  # They stand nowhere, and each names the next one.
                    after = first + k + 1 if k + 1 < more else self.LAST
                    table.entries.append((Node(0xC033, high=0, other=after), [], NONE))
                if accepted:
                    self.accept(table)
                else:
                    self.refuse(table)

    def test_a_wrong_script(self):
        lowest, others = self.MAIN, (self.WAITING, -1)
        for ends in ((lowest, lowest), (others, others), (others, lowest), (lowest, NONE), (NONE, others),
                     (lowest, self.WAITING), (lowest, (self.WAITING, -2)), (lowest, (self.DUE, -1))):
            with self.subTest(ends):
                def change(t):
                    t.entries[self.BACK] = (t.entries[self.BACK][0], [run(2)], ends[0], [run(2)], ends[1])
                self.refuse(self.table(), change)


class Loops(PlacesCase):
    """A loop that the player can leave behind any pass, and then two loads from the status register,
    one right behind the other. A store changes the byte if the second one finds the flag of the
    vertical blank up, so only if a frame has ended just between them.

    The loop begins 2,388 to 2,398 cycles behind the last tick, and each pass takes 1,015. So 26 of the
    times when it can be over lie in the first frame, all of them early enough for both loads, then
    30 in the second and 29 in the third. Only the end of the fourth can hit the right moment. A
    ladder keeps all these times in one entry."""

    CODE = bytes([0x78, 0xA2, 201, 0xCA, 0xD0, 0xFD, 0xAD, 0x16, 0x40, 0x4A, 0x90, 0xF5,
                  0x2C, 0x02, 0x20, 0x2C, 0x02, 0x20, 0x10, 0xFE, 0xA9, 0x13, 0x85, 0x12, 0x4C, 0x18, 0xC0])
    PASS = 1015
    TOP, LEFT, EARLY, REST, END = range(1, 6)

    def places(self, **words):
        """At the start of a pass, in front of the branch that leaves the loop, and at the end."""
        a = {"a": (0, 0x8F), **words}
        return (Node(0xC001, p=(0x24, 0xFD), **a), Node(0xC00A, p=(0x25, 0xFD), **a),
                Node(0xC012, a=(0, 0x8F), p=(0x25, 0xBD), late=1, soon=2, lo=0, bounded=0))

    def table(self, ticks=4):
        top, left, end = self.places(late=1, soon=2, rung=self.PASS)
        top.lo, top.hi = 2388, 2398
        left.lo, left.hi = 3400, 3410
        early, rest = copy.deepcopy(left), copy.deepcopy(left)
        # The branch and the two loads take 10 cycles, and the frame ends behind 29,780.
        early.lo, early.hi, early.rung = 0, 29770, 0
        rest.ticks, rest.lo, rest.bounded, rest.rung = 3, 0, 0, 0
        return Table(0x12, 0x13, ticks,
                     (Node(0xC000), [run(1)], self.TOP),
                     (top, [run(405), flag(0, 0, self.LEFT), run(1)], self.TOP),
                     (left, [rungs(26, self.EARLY), BOOKED, rungs(30, self.EARLY), BOOKED,
                             rungs(29, self.EARLY), BOOKED], self.REST),
                     (early, [count(NONE), run(3)], self.END),
                     (rest, [count(NONE), run(3)], self.END),
                     (end, [run(1)], self.END))

    def test_three_frames_end_elsewhere(self):
        for ticks in (1, 2, 3, 4):
            self.accept(self.table(ticks=ticks))
        self.refuse(self.table(ticks=5))

    def test_a_rung_of_another_size(self):
        for rows in ((self.TOP,), (self.LEFT,), (self.TOP, self.LEFT)):
            for rung in (0, 1014, 1016, 2030):
                with self.subTest((rows, rung)):
                    def change(t):
                        for row in rows:
                            t.entries[row][0].rung = rung
                    self.refuse(self.table(), change)

    def test_another_number_of_rungs(self):
        for k, n in ((0, 26), (2, 30), (4, 29)):
            self.assertEqual(self.table().entries[self.LEFT][1][k], rungs(n, self.EARLY))
            for wrong in (0, n - 1, n + 1):
                with self.subTest((k, wrong)):
                    def change(t):
                        t.entries[self.LEFT][1][k] = rungs(wrong, self.EARLY)
                    self.refuse(self.table(), change)

    def test_a_time_that_is_not_right(self):
        for row, words in ((self.TOP, {"lo": 2389}), (self.TOP, {"hi": 2397}), (self.LEFT, {"lo": 3401}),
                           (self.LEFT, {"hi": 3409}), (self.EARLY, {"hi": 29771}), (self.EARLY, {"hi": 28784}),
                           (self.REST, {"ticks": 2}), (self.REST, {"ticks": 4})):
            with self.subTest((row, words)):
                def change(t):
                    for name, value in words.items():
                        setattr(t.entries[row][0], name, value)
                self.refuse(self.table(), change)

    def test_a_line_left_out(self):
        for row, lines in ((self.LEFT, 6), (self.EARLY, 1), (self.REST, 1)):
            for k in range(lines):
                with self.subTest((row, k)):
                    def change(t):
                        del t.entries[row][1][k]
                    self.refuse(self.table(), change)

    def test_a_script_goes_on_over_the_end_of_a_frame(self):
        table = self.table()
        table.entries[self.EARLY][1].extend([LATER, run(10000)])

        def change(t):  # Then each tick needs an entry.
            t.entries[self.EARLY][1].remove(LATER)
        self.refuse(table, change)

    def counted(self, hi):
        """The same loop with every tick counted, for a claim that ends with the first frame."""
        top, left, end = self.places(lo=0, hi=FULL, rung=self.PASS)
        top.lo, top.hi = 2388, hi
        return Table(0x12, 0x13, 1,
                     (Node(0xC000), [run(1)], 1),
                     (top, [run(405), flag(0, 0, 2), run(1)], 1),
                     (left, [run(3)], 3),
                     (end, [run(1)], 3))

    def test_a_rung_is_nothing_where_every_tick_is_counted(self):
        self.accept(self.counted(FULL))
        for hi in (2398, 2398 + self.PASS, FULL - 1):
            with self.subTest(hi):
                self.refuse(self.counted(hi))


class Sprite(PlacesCase):
    """An NMI handler that waits until bit 6 of the status register is down.

    The flag of the sprite 0 hit goes down about 2,273 cycles behind the tick, so the handler waits
    until then, or not at all. The byte changes if the last load finds that another frame has ended
    in the meantime, which can never be.

    The bit can only be up if a sprite was drawn, and here none is. But the rules do not know that, so
    the table has to cover it. `Look` cuts the runs in two right behind the tick. The half that found
    the bit up will find it up again until 2,262 cycles behind the tick, and down from 2,280 on. For
    what lies between, both have to be covered."""

    CODE = (bytes([0x78, 0x2C, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x09, 0xC0]) + b"\xEA" * 20
            + bytes([0x2C, 0x02, 0x20, 0x2C, 0x02, 0x20, 0x70, 0xFB, 0x10, 0x04, 0xA9, 0x13, 0x85, 0x12, 0x40]))
    MAIN, TICK, HANDLER, UP, DOWN = range(1, 6)

    def table(self, laps=321, open_laps=4, ticks=1000000):
        """`laps` with the bit known to be up, `open_laps` where it can be either, and the way out."""
        main = {"a": (0x80, 255), "p": (0xA4, 0xBF), "on": 1, "lo": 0}
        left = {cell: (0, 0) for cell in range(0x1F9, 0x1FE)}
        inside = {**main, "s": (0xFA, 255),
                  "known": {**left, 0x1FD: (0xC0, 255), 0x1FC: (0x09, 255), 0x1FB: (0xA4, 0xBF)}}
        either = [run(1), flag(6, 1, self.DOWN), run(1)]
        return Table(0x12, 0x13, ticks,
                     (Node(0xC000), [run(6)], self.MAIN),
                     (Node(0xC009, due=2, hi=FULL, known=left, **main), [step(NONE, self.TICK)], self.MAIN),
                     (Node(0xC009, up=1, due=1, soon=2, hi=4, known=left, **main),
                      [step(self.HANDLER), step(self.HANDLER)], self.MAIN),
                     (Node(0xC020, **{**inside, "up": 1, "lo": 7, "hi": 14}), [look(self.UP), run(4)], self.MAIN),
                     (Node(0xC023, **{**inside, "p": (0x64, 0x7D), "up": 0, "seen": 1, "glow": 64, "lo": 11, "hi": 18}),
                      [run(2 * laps)] + open_laps * either + [run(4)], self.MAIN),
                     (Node(0xC026, **{**inside, "p": (0x24, 0xFD), "up": 0, "hi": 3000}), [run(3)], self.MAIN))

    def test_the_byte_never_changes(self):
        self.accept(self.table())

    def test_down_too_early(self):
        for open_laps in range(4):
            with self.subTest(open_laps):
                self.refuse(self.table(open_laps=open_laps))

    def test_up_too_long(self):
        self.refuse(self.table(laps=322, open_laps=3))
        self.accept(self.table(laps=320, open_laps=5))

    def test_the_times_of_the_bit(self):
        """Each number is right, and one more or one less is not."""
        def table(lo, hi, open_laps=4):
            table = self.table(open_laps=open_laps)
            table.entries[self.UP][0].lo, table.entries[self.UP][0].hi = lo, hi
            return table
        # The last load that is sure to find it up begins 2,240 cycles on, the first that finds it
        # down 2,275, and 11 laps behind that, 2,352 cycles on, the picture is not drawn yet.
        self.accept(table(2280 - 2275, 2262 - 2240))
        self.refuse(table(2280 - 2275 - 1, 2262 - 2240))
        self.refuse(table(2280 - 2275, 2262 - 2240 + 1))
        self.accept(table(11, 2372 - 2352, open_laps=15))
        self.refuse(table(11, 2372 - 2352 + 1, open_laps=15))

    def test_a_half_left_out(self):
        def up(t):
            t.entries[self.HANDLER][1][0] = look(NONE)
        self.refuse(self.table(), up)

        def uncut(t):
            t.entries[self.HANDLER][1][0] = run(1)
        self.refuse(self.table(), uncut)

        def down(t):
            t.entries[self.UP][1][2] = flag(6, 1, NONE)
        self.refuse(self.table(), down)

        def other(t):  # The line names the entry where the bit is up, and here it is the other way.
            t.entries[self.HANDLER][1][0] = look(self.DOWN)
        self.refuse(self.table(), other)

    def test_a_mark_that_nobody_has_set(self):
        for row, glow in ((0, 0), (0, 64), (self.MAIN, 0), (self.TICK, 64), (self.HANDLER, 0), (self.HANDLER, 64),
                          (self.UP, 0), (self.DOWN, 64)):
            with self.subTest((row, glow)):
                def change(t):
                    t.entries[row][0].glow = glow
                self.refuse(self.table(), change)

        def cut(t):  # A cut by the flag of the CPU says nothing of the next load.
            t.entries[self.HANDLER][1][:1] = [run(1), flag(6, 0, self.UP)]
        self.refuse(self.table(), cut)

    def test_a_mark_that_is_missing(self):
        def change(t):
            t.entries[self.UP][0].glow = 1
        self.refuse(self.table(), change)


class SpritesOff(PlacesCase):
    """The sprites go on and off again. Then the program looks at bit 6 of the status register for ever,
    and the byte changes if it finds the bit up.

    Half of the runs find it up at the first load, and they stay at the branch behind that. In the
    others it is down, and with the sprites off nothing raises it: not while the picture is drawn, and
    not over the end of a frame. `dusk` is what a row says of this: 0 while the sprites are on, 1 behind
    the store that turns them off, 2 one instruction later, and 3 behind the load. At power-on it is 3."""

    @staticmethod
    def code(first=0x18, second=0x08, wait=True):
        """`first` and `second` are stored in $2001. The NOP stands between the second store and the
        first load, or without `wait` in front of both."""
        off = bytes([0xA9, second, 0x8D, 0x01, 0x20])
        return (bytes([0x78, 0xA9, first, 0x8D, 0x01, 0x20]) + (off + b"\xEA" if wait else b"\xEA" + off)
                + bytes([0x2C, 0x02, 0x20, 0x70, 0xFE, 0x2C, 0x02, 0x20, 0x50, 0xFB,
                         0xA9, 0x13, 0x85, 0x12, 0x4C, 0x1A, 0xC0]))

    CODE = code.__func__()
    START, UP, LOOP = range(3)

    def loop(self, pc, ticks):
        return Node(pc, a=(0, 0), p=(0x24, 0x7D), lo=0, hi=FULL, soon=2, ticks=ticks, dusk=3)

    def table(self, ticks=3):
        """For each number of ticks there is a row in front of the load and one in front of the branch.
        The tick can come in the window of either."""
        entries = [(Node(0xC000), [run(6), look(self.UP), run(1)], self.LOOP),
                   (Node(0xC00F, a=(0, 0), p=(0x64, 0x7D), late=1, bounded=0, lo=0, soon=2, dusk=2), [run(1)], self.UP)]
        for n in range(ticks):
            row = self.LOOP + 2 * n
            load, branch = (row + 2, row + 3) if n + 1 < ticks else (NONE, NONE)
            entries += [(self.loop(0xC011, n), [step(NONE, branch), step(NONE, load)], row),
                        (self.loop(0xC014, n), [step(NONE, load)], row)]
        return Table(0x12, 0x13, ticks, *entries)

    def code_of(self, table, **words):
        return self.answer(table.pack(), ines(program(self.code(**words)), mapper=1)).returncode

    def test_the_byte_never_changes(self):
        self.accept(self.table())
        self.accept(self.table(ticks=6))

    def test_only_bit_4_turns_them_on(self):
        for second, code in ((0xEF, 0), (0x00, 0), (0x10, 1), (0x18, 1)):
            with self.subTest(second):
                self.assertEqual(self.code_of(self.table(), second=second), code)

    def test_a_load_right_behind_the_store(self):
        """The PPU follows the store a little later, so what this load finds may change once more."""
        self.assertEqual(self.code_of(self.table(), wait=True), 0)
        self.assertEqual(self.code_of(self.table(), wait=False), 1)

    def test_sprites_that_were_never_on(self):
        """The bit is down at power-on, so then no load has to find that out."""
        table = self.table()
        table.entries[self.START] = (Node(0xC000, dusk=3), [run(8)], self.LOOP)
        self.assertEqual(self.code_of(table, first=0x08), 0)
        self.assertEqual(self.code_of(table, first=0x18), 1)
        table.entries[self.START][0].dusk = 2
        self.assertEqual(self.code_of(table, first=0x08), 1)

    def test_a_mark_that_is_too_high(self):
        for row, dusk in ((self.START, 4), (self.UP, 3), (self.LOOP, 4), (self.LOOP, 255), (self.LOOP + 3, 4)):
            with self.subTest((row, dusk)):
                def change(t):
                    t.entries[row][0].dusk = dusk
                self.refuse(self.table(), change)

    def test_a_mark_that_is_missing(self):
        for row in (self.LOOP, self.LOOP + 2):
            for dusk in range(3):
                with self.subTest((row, dusk)):
                    def change(t):
                        t.entries[row][0].dusk = dusk
                    self.refuse(self.table(), change)


class Prompt(PlacesCase):
    """The program waits for NMIs in a loop, and the handler stores in the control register again.
    Once two frames have ended, that store sets the bit for NMIs in the PPU too. From then on no NMI
    can be left out: behind the end of a frame it comes within two instructions, so nothing has to
    be shown of a third. `owed` counts them down, and `sure` says what is known of the PPU: 1 that
    no sprite DMA was started from its registers, and 2 that it has the bit as well."""

    @staticmethod
    def code(page=0x02, loop=(0x2C, 0x00, 0x03), store=(0x8D, 0x00, 0x20)):
        """`page` goes to $4014 at the start, `loop` is an instruction in front of the jump, and
        `store` is that of the handler."""
        start = bytes([0x78, 0xA9, page, 0x8D, 0x14, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20,
                       *loop, 0x4C, 0x0B, 0xC0])
        return start + b"\xEA" * (0x20 - len(start)) + bytes([*store, 0x40])

    CODE = code.__func__()
    LOOP = (0xC00B, 0xC00E)

    def table(self, ticks=4):
        """In the rows `in` the bit is not known to be in the PPU, in `on` it is, and `due` are those
        behind the end of a frame. `back` and `home` are the handler, for either kind."""
        loose = {"a": (0x80, 255), "on": 1, "lo": 0, "soon": 2}
        names, entries = ["start"], [(Node(0xC000, sure=1, dusk=3), [run(5)], ("in", 0, 0))]

        def add(name, node, *words):
            names.append(name)
            entries.append((node, *words))
        for t in range(ticks):
            for k, pc in enumerate(self.LOOP):
                stack = {cell: (0, 0) for cell in (0x1FB, 0x1FC, 0x1FD)}
                here = {"pc": pc, "p": (0x24, 0x3D), "hi": FULL, "ticks": t, "known": stack, **loose}
                there = {"pc": 0xC020, "p": (0x24, 0x3D), "s": (0xFA, 255), "hi": 3840, "ticks": t, **loose,
                         "soon": 0, "known": {0x1FB: (0x24, 0x3D), 0x1FC: (pc & 0xFF, 255), 0x1FD: (0xC0, 255)}}
                near = {"due": 2, "held": 2}
                add(("in", t, k), Node(**here, **near, sure=1),
                    [step(("back", t, k), ("in", t + 1, 1 - k))], ("in", t, 1 - k))
                add(("back", t, k), Node(**there, sure=1), [run(2)], ("on" if t > 1 else "in", t, k))
                if t < 2:
                    continue
                add(("on", t, k), Node(**here, sure=2), [step(NONE, ("due", t + 1, 1 - k))], ("on", t, 1 - k))
                add(("home", t, k), Node(**there, sure=2), [run(2)], ("on", t, k))
                if t > 2:
                    add(("due", t, k), Node(**{**here, "hi": 12}, **near, sure=2, owed=3),
                        [step(("home", t, j)) for j in (k, 1 - k, k)], NONE)
        at = {name: i for i, name in enumerate(names)}
        find = lambda name: at.get(name, NONE) if isinstance(name, tuple) else name
        self.at = at
        return Table(0x12, 0x13, ticks, *(
            (node, [(kind, bit, one, find(a), find(b), find(c)) for kind, bit, one, a, b, c in lines], find(to))
            for node, lines, to in entries))

    def code_of(self, ticks=4, **words):
        return self.answer(self.table(ticks).pack(), ines(program(self.code(**words)), mapper=1)).returncode

    def test_no_nmi_is_left_out(self):
        self.accept(self.table())
        self.accept(self.table(ticks=7))

    def test_an_instruction_that_touches_the_flags(self):
        """A load from the status register can take the NMI away, and a store to the control register
        can move it. The same load from RAM does neither."""
        for loop in ((0x2C, 0x02, 0x20), (0x8D, 0x00, 0x20)):
            with self.subTest(loop):
                self.assertEqual(self.code_of(loop=loop), 1)

    def test_the_handler_has_to_set_the_bit(self):
        for store, code in (((0x8D, 0x08, 0x20), 0), ((0x2C, 0x00, 0x03), 1)):
            with self.subTest(store):
                self.assertEqual(self.code_of(store=store), code)

    def test_a_copy_from_the_registers_of_the_ppu(self):
        """A sprite DMA from there reads the status register too."""
        for page, code in ((0x1F, 0), (0x20, 1), (0x3F, 1), (0x40, 0)):
            with self.subTest(page):
                self.assertEqual(self.code_of(page=page), code)

    def test_a_count_that_is_not_right(self):
        for row, owed in ((("due", 3, 0), 0), (("due", 3, 0), 1), (("due", 3, 0), 2), (("on", 2, 0), 1),
                          (("on", 2, 0), 3), (("home", 3, 0), 2), ("start", 1), ("start", 3)):
            with self.subTest((row, owed)):
                def change(t):
                    t.entries[self.at[row]][0].owed = owed
                self.refuse(self.table(), change)

    def test_more_than_is_known(self):
        for row, sure in (("start", 2), (("in", 0, 0), 2), (("in", 2, 0), 2), (("back", 1, 0), 2),
                          (("on", 2, 0), 3), (("due", 3, 0), 3), ("start", 15)):
            with self.subTest((row, sure)):
                def change(t):
                    t.entries[self.at[row]][0].sure = sure
                self.refuse(self.table(), change)

    def test_less_than_is_needed(self):
        for row, sure in (("start", 0), (("in", 0, 0), 0), (("back", 2, 0), 0), (("on", 2, 0), 1),
                          (("due", 3, 0), 1)):
            with self.subTest((row, sure)):
                def change(t):
                    t.entries[self.at[row]][0].sure = sure
                self.refuse(self.table(), change)


class Banks(PlacesCase):
    """An MMC2. SEI, then bank 1 at $8000, and a jump into it. There the program jumps to itself for
    ever. Bank 0, which is at $8000 at power-on, would store the value of the claim there.

    Banks 1, 2 and 3 of the four are always at $A000, $C000 and $E000."""

    CODE = bytes([0x78, 0xA9, 0x01, 0x8D, 0x00, 0xA0, 0x4C, 0x00, 0x80])

    def image(self):
        prg = program(self.CODE)
        prg[0x0000:0x0007] = bytes([0xA9, 0x13, 0x85, 0x12, 0x4C, 0x04, 0x80])
        prg[0x2000:0x2003] = bytes([0x4C, 0x00, 0x80])
        return ines(prg, mapper=9)

    def table(self, ticks=1000000):
        start = Node(0xC000, chip=(0, 0, 0, 0, 0, 0))
        loop = Node(0x8000, chip=(0, 0, 0, 0, 0, 1), a=(1, 255), late=1, soon=2, lo=0, bounded=0)
        return Table(0x12, 0x13, ticks, (start, [LATER, run(4)], 1), (loop, [run(1)], 1))

    def code_of(self, code):
        before, self.CODE = self.CODE, bytes(code)
        self.addCleanup(setattr, self, "CODE", before)

    def test_the_byte_never_changes(self):
        self.accept(self.table())
        self.accept(self.table(ticks=0xFFFFFFFE))

    def test_a_wrong_bank(self):
        for bank in (0, 2, 5):
            with self.subTest(bank):
                def change(t):
                    t.entries[1][0].chip = (0, 0, 0, 0, 0, bank)
                self.refuse(self.table(), change)

    def test_a_wrong_bank_at_power_on(self):
        def change(t):
            t.entries[0][0].chip = (0, 0, 0, 0, 0, 1)
        self.refuse(self.table(), change)

    def test_the_bank_that_stores(self):
        """The same program with bank 0, and a table that says so."""
        self.code_of([0x78, 0xA9, 0x00, *self.CODE[3:]])
        table = self.table()
        table.entries[1][0].chip, table.entries[1][0].a = (0, 0, 0, 0, 0, 0), (0, 255)
        table.entries[1][0].p = (0x26, 255)
        self.refuse(table)

    def test_a_state_that_the_chip_does_not_have(self):
        for chip in ((0, 0, 0, 0, 0, 16), (1, 0, 0, 0, 0, 1), (0, 0, 12, 0, 0, 1), (0, 0, 0, 0, 1, 1)):
            with self.subTest(chip):
                table = self.table()
                table.entries[1][0].chip = chip
                result = self.answer(table.pack())
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertIn("rejected: no such state of the chip at byte ", result.stderr)

    def test_there_is_no_ram_on_the_cartridge(self):
        def table():  # SEI, a store, and the jump to itself.
            loop = Node(0xC004, chip=(0, 0, 0, 0, 0, 0), late=1, soon=2, lo=0, bounded=0)
            return Table(0x12, 0x13, 1000000, (Node(0xC000, chip=(0, 0, 0, 0, 0, 0)), [LATER, run(2)], 1),
                         (loop, [run(1)], 1))
        self.code_of([0x78, 0x8D, 0x00, 0x04, 0x4C, 0x04, 0xC0])
        self.accept(table())
        self.code_of([0x78, 0x8D, 0x00, 0x60, 0x4C, 0x04, 0xC0])
        self.refuse(table())

    def test_an_open_byte_for_the_tiles(self):
        """A byte from a controller port is stored in the cartridge. Only at $A000 to $AFFF it would
        move the program. https://www.nesdev.org/wiki/MMC2#Registers"""
        def table(at):
            self.code_of([0x78, 0xAD, 0x16, 0x40, 0x8D, at % 256, at // 256, 0x4C, 0x07, 0xC0])
            loop = Node(0xC007, chip=(0, 0, 0, 0, 0, 0), a=(0, 0), p=(0x24, 0x7D), late=1, soon=2, lo=0, bounded=0)
            return Table(0x12, 0x13, 1000000, (Node(0xC000, chip=(0, 0, 0, 0, 0, 0)), [LATER, run(3)], 1),
                         (loop, [run(1)], 1))
        for at in (0x8000, 0x9FFF, 0xB000, 0xC000, 0xD000, 0xE000, 0xFFFF):
            with self.subTest(at):
                self.accept(table(at))
        for at in (0xA000, 0xAFFF):
            with self.subTest(at):
                self.refuse(table(at))

    def test_the_other_chip(self):
        """A table for one chip is none for the other."""
        image = self.image()
        other = bytearray(image)
        other[6] = other[6] & 0x0F | 0x10
        self.assertEqual(self.answer(self.table().pack(), bytes(other)).returncode, 1)


class Pointers(PlacesCase):
    """A store and a load through a pointer that X picks. The two cells of the pointer are $10 and
    $11, or $FF and $00 over the end of the zero page.

    https://www.nesdev.org/wiki/CPU_addressing_modes"""

    def program(self, base, x):
        low, high = (base + x) % 256, (base + x + 1) % 256
        self.CODE = bytes([0x78, 0xA9, 0x20, 0x85, low, 0xA9, 0x03, 0x85, high, 0xA2, x,
                           0xA9, 0x77, 0x81, base, 0xA9, 0x00, 0xA1, base, 0x4C, 0x13, 0xC0])
        return {low: (0x20, 255), high: (0x03, 255), 0x320: (0x77, 255)}

    def table(self, base=0x0C, x=4):
        words = {"a": (0x77, 255), "x": (x, 255), "known": self.program(base, x)}
        return Table(0x320, 0x13, 1000000, (Node(0xC000), [run(10)], 1),
                     (Node(0xC013, lo=2416, hi=2426, **words), [LATER, run(1)], 2),
                     (Node(0xC013, late=1, soon=2, lo=0, bounded=0, **words), [run(1)], 2))

    def test_the_byte_and_the_time(self):
        for base, x in ((0x0C, 4), (0x20, 0xF0), (0xFE, 1), (0, 0xFF)):
            with self.subTest((base, x)):
                self.accept(self.table(base, x))

    def test_what_is_wrong_behind_it(self):
        for words in ({"a": (0x76, 255)}, {"lo": 2417}, {"hi": 2425}, {"pc": 0xC012}):
            with self.subTest(words):
                def change(t):
                    for name, value in words.items():
                        setattr(t.entries[1][0], name, value)
                self.refuse(self.table(), change)

    def test_the_value_that_is_stored(self):
        def change(t):
            t.value = 0x77
        self.refuse(self.table(), change)

    def test_an_open_index_or_pointer(self):
        """X and the two cells are loaded from the program. Then one of them comes from a controller
        port instead."""
        def table(port=None):
            code = bytearray([0x78, 0xAD, 0x30, 0xC0, 0x85, 0x10, 0xAD, 0x31, 0xC0, 0x85, 0x11,
                              0xAE, 0x32, 0xC0, 0x81, 0x0C, 0x4C, 0x10, 0xC0]) + b"\xEA" * 29 + bytes([0x20, 3, 4])
            if port is not None:
                code[port:port + 2] = bytes([0x16, 0x40])
            self.CODE = bytes(code)
            loop = Node(0xC010, a=(0, 0), x=(0, 0), p=(0x24, 0x7D), late=1, soon=2, lo=0, bounded=0, base=1,
                        known={0x12: (0, 255)})
            return Table(0x12, 0x13, 1000000, (Node(0xC000), [LATER, run(7)], 1), (loop, [run(1)], 1))
        self.accept(table())
        for port in (2, 7, 12):
            with self.subTest(port):
                self.refuse(table(port))


class Compares(PlacesCase):
    """A controller port is read, and compared with a number. Bits 1 to 4 of the port are always 0.
    Where one of them is 1 in the number, the two are not equal, and the program never gets to the
    store.

    https://www.nesdev.org/wiki/Standard_controller"""

    def table(self, number=2, load=0xAD, compare=0xC9, name="a"):
        self.CODE = bytes([0x78, load, 0x16, 0x40, compare, number, 0xF0, 0x03, 0x4C, 0x08, 0xC0,
                           0xA9, 0x13, 0x85, 0x12, 0x4C, 0x0F, 0xC0])
        loop = Node(0xC008, late=1, soon=2, lo=0, bounded=0, p=(0x24, 0x7E), **{name: (0, 0x1E)})
        return Table(0x12, 0x13, 1000000, (Node(0xC000), [LATER, run(4)], 1), (loop, [run(1)], 1))

    REGISTERS = ((0xAD, 0xC9, "a"), (0xAE, 0xE0, "x"), (0xAC, 0xC0, "y"))

    def test_a_bit_that_differs(self):
        for register in self.REGISTERS:
            for number in (0x02, 0x04, 0x08, 0x10, 0x1F, 0xFF):
                with self.subTest((register, number)):
                    self.accept(self.table(number, *register))

    def test_they_may_be_equal(self):
        for register in self.REGISTERS:
            for number in (0x00, 0x01, 0x20, 0xE1):
                with self.subTest((register, number)):
                    self.refuse(self.table(number, *register))

    def test_the_flag_is_not_up(self):
        def change(t):
            t.entries[1][0].p = (0x26, 0x7E)
        self.refuse(self.table(), change)


if __name__ == "__main__":
    unittest.main()
