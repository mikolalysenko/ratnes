"""`step_subframe` when a controller strobe ends as a vertical blank starts.

docs/pipe-protocol.md: if `$4016.0` is cleared on a PUT cycle and OUT0 falls
on the following GET cycle, which also starts a vertical blank, two records
end there: the strobe ends one, and the vertical blank ends the next after zero
cycles. Which records reach the console must not depend on how a client splits
them into commands, and `tools/compare/subframe/replay.py` must not count a
Start press on a record that drove no cycle.

https://www.nesdev.org/wiki/Standard_controller
https://www.nesdev.org/wiki/PPU_frame_timing
https://www.nesdev.org/wiki/CPU_interrupts (the 7-cycle reset sequence)
"""
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness import RATNES
from test_pipe import PipeSession, make_rom
from tools.compare.subframe import replay

START = 0x08

# CPU cycles are counted from power-on, the first one being cycle 0. The
# APU's GET/PUT phase starts at PUT, so even cycles are PUT and odd ones GET.
# With rendering off, the third NTSC vertical blank starts on this cycle
# (test_schedule checks it on the emulator).
VBLANK3_CYCLE = 86955
# The program writes 0 to $4016 on the PUT cycle just before it, so OUT0
# falls on the GET cycle that starts the third vertical blank.
STROBE_LOW_CYCLE = VBLANK3_CYCLE - 1

# Five records. Record 2 is ended by the strobe and record 3 by the vertical
# blank, after zero cycles, so record 3's A and Start never reach the
# console. Record 4 then drives the frame in which the program reads A.
RECORDS = ["0000", "0000", "0000", "0009", "0000"]
# The same, with Start held on record 4 as well, which does drive a cycle.
RECORDS_LATE_START = ["0000", "0000", "0000", "0009", "0008"]


def collision_program():
    """Waits until STROBE_LOW_CYCLE, lowers the strobe there, then raises it
    again, reads A of controller 2 into $00 and spins."""
    code = bytearray()
    # After the 7-cycle reset sequence: 2 + 67 * 1283 + 66 * 3 + 2 cycles, so
    # the BIT below starts on cycle 86170.
    code.extend((0xA2, 0x43))                    # LDX #$43
    outer = 0x8000 + len(code)
    code.extend((0xA0, 0x00))                    # LDY #$00
    inner = 0x8000 + len(code)
    code.extend((0x88,))                         # DEY
    code.extend((0xD0, (inner - (0x8000 + len(code) + 2)) & 0xFF))  # BNE inner
    code.extend((0xCA,))                         # DEX
    code.extend((0xD0, (outer - (0x8000 + len(code) + 2)) & 0xFF))  # BNE outer
    code.extend((0x24, 0x00))                    # BIT $00: 3 cycles, to 86173
    code.extend((0xEA,) * 385)                   # NOP x385: to 86943
    code.extend((0xA9, 0x01, 0x8D, 0x16, 0x40))  # $4016 = 1 on cycle 86948
    code.extend((0xA9, 0x00, 0x8D, 0x16, 0x40))  # $4016 = 0 on cycle 86954
    code.extend((0xA9, 0x01, 0x8D, 0x16, 0x40))  # $4016 = 1: OUT0 stays high
    code.extend((0xAD, 0x17, 0x40))              # LDA $4017
    code.extend((0x29, 0x01))                    # AND #$01
    code.extend((0x85, 0x00))                    # STA $00
    spin = 0x8000 + len(code)
    code.extend((0x4C, spin & 0xFF, spin >> 8))  # JMP spin
    return bytes(code)


def schedule():
    """The cycle on which the program writes 0 to $4016, from the cycle
    counts of the instructions above (6502 timing, no page crossings)."""
    reset = 7
    loop = 2 + 67 * (2 + 255 * (2 + 3) + (2 + 2) + 2) + 66 * 3 + 2
    before_low = reset + loop + 3 + 385 * 2 + (2 + 4) + 2
    return before_low + 3  # STA abs writes on its fourth cycle


def rnsf(records, has_events=False):
    """An RNSF v1 movie (tools/compare/subframe/bk2.py) of `records`: hex
    `<pad0><pad1>` strings, or with `has_events` (pr_flags, pad0, pad1)."""
    if has_events:
        body = b"".join(struct.pack("<IBBBx", 0, f, p0, p1) for f, p0, p1 in records)
        flags = 4
    else:
        body = bytes.fromhex("".join(records))
        flags = 0
    return struct.pack("<4sBBHII", b"RNSF", 1, flags, 0, len(records), 0) + body


def subframe_fields(reply):
    """(consumed, vblank, stepped_cycles, frames, cycles) of a step_subframe reply."""
    parts = reply.split(" ")
    if parts[:2] != ["ok", "subframe"] or len(parts) != 10:
        raise AssertionError(f"expected a subframe reply, got {reply!r}")
    return tuple(int(p) for p in parts[2:7])


class SubframeCollisionPipeTests(unittest.TestCase):
    """The pipe itself, driven with every way of batching the five records."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.rom_path = os.path.join(self.dir.name, "collision.nes")
        with open(self.rom_path, "wb") as f:
            f.write(make_rom(collision_program()))

    def open_pipe(self, extra_args=()):
        s = PipeSession(self.rom_path, extra_args)
        self.addCleanup(s.close)
        return s

    def collide(self, s):
        """Runs records 0, 1 and 2 one command each: the third reply is the
        vertical blank that ends record 2, and owes record 3."""
        for _ in range(3):
            last = subframe_fields(s.cmd("step_subframe 0000"))
        self.assertEqual(last[:2], (1, 1))
        self.assertEqual(last[3:], (3, VBLANK3_CYCLE + 1))

    def test_schedule(self):
        self.assertEqual(schedule(), STROBE_LOW_CYCLE)
        self.assertEqual(STROBE_LOW_CYCLE % 2, 0)  # a PUT cycle
        s = self.open_pipe()
        reply = s.cmd(f"step_cycles {VBLANK3_CYCLE} 00 00").split(" ")
        self.assertEqual(reply[3:5], ["2", str(VBLANK3_CYCLE)])
        reply = s.cmd("step_cycles 1 00 00").split(" ")
        self.assertEqual(reply[3:5], ["3", str(VBLANK3_CYCLE + 1)])

    def test_one_record_per_command(self):
        s = self.open_pipe()
        got = [subframe_fields(s.cmd("step_subframe " + r)) for r in RECORDS]
        self.assertEqual([g[:2] for g in got], [(1, 1), (1, 1), (1, 1), (1, 0), (1, 1)])
        self.assertEqual(got[2][3:], (3, VBLANK3_CYCLE + 1))
        self.assertEqual(got[3][2:], (0, 3, VBLANK3_CYCLE + 1))  # the owed record
        self.assertEqual(got[4][3], 4)
        self.assertEqual(s.cmd("peek 0000"), "ok peek 0000 00")

    def test_batching_does_not_change_the_run(self):
        # Each list gives how many records each command sends from the
        # cursor; records a command leaves (it stops at its first vertical
        # blank) are sent again, one a command, once the list is used up.
        splits = [[1, 1, 1, 1, 1], [1, 1, 1, 2], [1, 1, 2, 1], [1, 1, 3], [5]]
        seen = []
        for split in splits:
            s = self.open_pipe()
            cursor = 0
            sizes = split + [1] * len(RECORDS)
            while cursor < len(RECORDS):
                batch = RECORDS[cursor:cursor + sizes.pop(0)]
                cursor += subframe_fields(s.cmd("step_subframe " + "".join(batch)))[0]
            seen.append((cursor, s.cmd("ppu"), s.cmd("peek 0000")))
            self.assertEqual(s.quit(), "ok bye")
        self.assertEqual(seen[0][0], 5)
        self.assertEqual(seen[0][1].split(" ")[4], "4")
        self.assertEqual(seen[0][2], "ok peek 0000 00")
        for split, got in zip(splits, seen):
            self.assertEqual(got, seen[0], f"split {split}")

    def test_two_records_in_one_command(self):
        s = self.open_pipe()
        for _ in range(2):
            s.cmd("step_subframe 0000")
        got = subframe_fields(s.cmd("step_subframe 00000009"))
        self.assertEqual(got[:2], (2, 1))
        self.assertEqual(got[3:], (3, VBLANK3_CYCLE + 1))
        # Nothing is owed: the next record drives the console.
        got = subframe_fields(s.cmd("step_subframe 0000"))
        self.assertEqual(got[:2], (1, 1))
        self.assertGreater(got[2], 0)
        self.assertEqual(s.cmd("peek 0000"), "ok peek 0000 00")

    def test_owed_record_survives_commands_that_do_not_step(self):
        s = self.open_pipe()
        self.collide(s)
        state = os.path.join(self.dir.name, "kept.state")
        for line in ("ppu", "peek 0000", "time", "hash", "movie", f"save {state}",
                     "step_subframe zz", "step_cycles x 00 00", "bogus"):
            s.cmd(line)
        s.palette()
        got = subframe_fields(s.cmd("step_subframe 0009"))
        self.assertEqual(got[:3], (1, 0, 0))
        self.assertEqual(s.cmd("peek 0000"), "ok peek 0000 00")

    def test_commands_that_step_or_load_drop_the_owed_record(self):
        state = os.path.join(self.dir.name, "collided.state")
        movie = os.path.join(self.dir.name, "one.rnm")
        rec = self.open_pipe(("--record", movie))
        rec.step()
        self.assertEqual(rec.quit(), "ok bye")
        commands = [
            "step_n 0 00 00",
            "step_n 1 00 00",
            "step_cycles 0 00 00",
            "step_cycles 1 00 00",
            "reset",
            f"load {state}",
            "step 00 00",
            "step_movie",
        ]
        for command in commands:
            s = self.open_pipe(("--movie", movie))
            self.collide(s)
            if command.startswith("load "):
                self.assertTrue(s.cmd(f"save {state}").startswith("ok saved "))
            if command.startswith("step ") or command == "step_movie":
                s.send(command)
                s._read_frame()
            else:
                self.assertTrue(s.cmd(command).startswith("ok "), command)
            got = subframe_fields(s.cmd("step_subframe 0000"))
            self.assertEqual(got[0], 1, command)
            self.assertGreater(got[2], 0, command)
            self.assertEqual(s.quit(), "ok bye")


class SubframeCollisionReplayTests(unittest.TestCase):
    """`replay.py` on the same ROM, at batch sizes that split the records
    differently around the collision."""

    def run_replay(self, records, size):
        with tempfile.TemporaryDirectory() as tmp:
            rom = os.path.join(tmp, "collision.nes")
            with open(rom, "wb") as f:
                f.write(make_rom(collision_program()))
            movie = os.path.join(tmp, "collision.rnsf")
            with open(movie, "wb") as f:
                f.write(rnsf(records))
            r = replay.replay(ratnes_bin=RATNES, rom_spec=rom, input_path=movie,
                              batch_size=size, max_vblanks=4, watch_addrs=[0])
        return (
            r["records_consumed"],
            r["vblanks_observed"],
            r["final_watch"]["0000"],
            r["first_start_record"],
            r["first_start_vblank"],
            r["first_effective_start_record"],
            r["first_effective_start_vblank"],
        )

    def test_start_on_the_zero_cycle_record_is_not_billed(self):
        seen = {size: self.run_replay(RECORDS, size) for size in (1, 2, 900)}
        expected = (5, 4, "00", 3, 2, None, None)
        self.assertEqual(seen, {size: expected for size in seen})

    def test_start_on_a_record_that_drives_is_billed(self):
        seen = {size: self.run_replay(RECORDS_LATE_START, size) for size in (1, 2, 900)}
        expected = (5, 4, "00", 3, 2, 4, 3)
        self.assertEqual(seen, {size: expected for size in seen})


class ModelPipe:
    """A stand-in for `ratnes pipe` that follows docs/pipe-protocol.md's
    `step_subframe` rules over a fixed list of record endings, each
    `(cycle, kind)` with kind `strobe`, `vblank`, or `both` (the strobe on
    the PUT cycle before a vertical blank). No emulator runs."""

    def __init__(self, endings):
        self.endings = list(endings)
        self.cycles = 0
        self.frames = 0
        self.owed = False
        # (pads, cycles driven, frame) for every record consumed.
        self.driven = []

    def cmd(self, line):
        if line.startswith("step_subframe "):
            return self.step_subframe(bytes.fromhex(line.split(" ")[1]))
        if line.startswith("step_cycles 0 "):
            # Steps nothing, and drops an owed record.
            self.owed = False
            return f"ok cycles 0 {self.frames} {self.cycles} 241 1"
        if line.startswith("peek "):
            return "ok peek 0000 " + "00" * int(line.split(" ")[2])
        if line == "ppu":
            return f"ok ppu 241 1 {self.frames} {self.cycles} 8000"
        if line in ("time", "hash"):
            return "ok " + line
        raise AssertionError(f"unexpected command {line!r}")

    def step_subframe(self, chunk):
        pads = [(chunk[i], chunk[i + 1]) for i in range(0, len(chunk), 2)]
        consumed = 0
        stepped = 0
        if self.owed:
            self.owed = False
            self.driven.append((pads[0], 0, self.frames - 1))
            consumed = 1
        vblank = False
        while consumed < len(pads) and not vblank:
            at, kind = self.endings.pop(0)
            self.driven.append((pads[consumed], at - self.cycles, self.frames))
            stepped += at - self.cycles
            self.cycles = at
            consumed += 1
            if kind != "strobe":
                vblank = True
                self.frames += 1
            if kind == "both":
                if consumed < len(pads):
                    self.driven.append((pads[consumed], 0, self.frames - 1))
                    consumed += 1
                else:
                    self.owed = True
        return (f"ok subframe {consumed} {int(vblank)} {stepped} {self.frames} "
                f"{self.cycles} 241 1 8000")

    def quit(self):
        pass

    def close(self):
        pass


# Frame 0 ends at 100. Frame 1: records 1 and 2 end on strobes, record 3 on
# a strobe as frame 1 ends at 200, and record 4 after zero cycles. Frame 2:
# records 5 and 6. Frame 3: record 7 as it ends at 400, record 8 after zero
# cycles. Then one record a frame.
ENDINGS = [(100, "vblank"), (150, "strobe"), (160, "strobe"), (200, "both"),
           (250, "strobe"), (300, "vblank"), (400, "both")]
ENDINGS += [(400 + 100 * k, "vblank") for k in range(1, 8)]


def truth(driven):
    """(first Start record, its frame, first Start record that drove a
    cycle, its frame) from what the model consumed."""
    first = effective = (None, None)
    for i, (pads, cycles, frame) in enumerate(driven):
        if (pads[0] | pads[1]) & START:
            if first[0] is None:
                first = (i, frame)
            if cycles > 0 and effective[0] is None:
                effective = (i, frame)
    return first + effective


class SubframeCollisionBillingTests(unittest.TestCase):
    """How `replay.py` bills Start, against the protocol model above."""

    def billing(self, records, size, has_events=False):
        model = ModelPipe(ENDINGS)
        with tempfile.TemporaryDirectory() as tmp:
            movie = os.path.join(tmp, "model.rnsf")
            with open(movie, "wb") as f:
                f.write(rnsf(records, has_events))
            with mock.patch.object(replay, "PipeDriver", return_value=model):
                r = replay.replay(ratnes_bin="", rom_spec="", input_path=movie,
                                  batch_size=size, max_vblanks=7, desync_vblanks=0)
        got = (r["first_start_record"], r["first_start_vblank"],
               r["first_effective_start_record"], r["first_effective_start_vblank"])
        return got, model.driven, r

    def check(self, records, expected, has_events=False):
        runs = [self.billing(records, size, has_events) for size in (1, 2, 3, 900)]
        for got, driven, r in runs:
            self.assertEqual(driven, runs[0][1])
            self.assertEqual(r["vblanks_observed"], 7)
            self.assertEqual(r["records_consumed"], runs[0][2]["records_consumed"])
            self.assertEqual(got, expected)
        if not has_events:
            self.assertEqual(truth(runs[0][1]), expected)

    def test_zero_cycle_starts_are_not_billed(self):
        # Start on records 4 and 8, which drive no cycle, then on record 9.
        records = ["0000"] * 14
        for i in (4, 8, 9):
            records[i] = "0800"
        self.check(records, (4, 1, 9, 4))

    def test_start_inside_a_frame_is_billed(self):
        records = ["0000"] * 14
        records[2] = "0008"
        self.check(records, (2, 1, 2, 1))

    def test_no_start(self):
        self.check(["0000"] * 14, (None, None, None, None))

    def test_power_records_drive_nothing(self):
        # (pr_flags, pad0, pad1). Power-only records 0 and 5 hold Start but
        # step no cycle. Record 4 ends on the strobe as frame 1 ends; record
        # 5 is the next, so it drops the zero-cycle record owed to the pipe,
        # and record 6 drives the start of frame 2 with Start held.
        records = [(1, 0x08, 0)] + [(0, 0, 0)] * 14
        records[5] = (1, 0, 0x08)
        records[6] = (0, 0, 0x08)
        self.check(records, (0, 0, 6, 2), has_events=True)


if __name__ == "__main__":
    unittest.main()
