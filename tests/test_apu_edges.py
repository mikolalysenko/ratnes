"""The 2A03's DMC, OAM DMA, frame counter, length counters and interrupts against the chip itself, on
every CPU cycle.

`expected/apu_edges.txt` holds random programs and what each did on a switch-level simulation of the
2A03, made from the netlist of Visual 2A03 (https://www.nesdev.org/wiki/Visual_2A03) without a PPU. A
program writes $4010, $4012, $4013, $4015, $4014 and $4017 at random distances, reads $4015, and has an
interrupt handler that acknowledges in one of two ways. The netlist is not in this repository.

A simulation without gate delays decides one race in the DMC against consoles: which APU clock
catches the pulse that reports a fetched byte. The rows come from a simulation in which the pulse is
caught at once, as AccuracyCoin's "Interrupt flag latency" shows for consoles; docs/pinning.md, "The cycle in
which the DMC's interrupt flag reaches the CPU", has the details.

A line of the file: the group (`dmc`, `dma` with $4014 too, `irq` with interrupts allowed, `frame` around
the marks of the frame counter), the program's number, the CPU cycles to run, its code at $C000, the
handler at $A000, and after the bar what happened, each with its distance in cycles from the one
before: `N:VV` is a write of the byte VV, to the next address from $0300 on or by the handler to $05F0, and `N!`
the first cycle of the handler. Every halt of a DMA in between moves these, so they pin its cycles as well.
"""
import concurrent.futures
import os
import random
import subprocess
import tempfile
import unittest

from harness import RATNES

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS = os.path.join(HERE, "expected", "apu_edges.txt")
PROGRAM, HANDLER = 0xC000, 0xA000
STA_ABSOLUTE = 0x8D
# The pages of the stores that the file has: the results, and what the handler read from $4015.
STORES = (0x03, 0x05)
# What the CPU does between the end of an instruction and the handler's first cycle.
INTERRUPT_CYCLES = 7


def image(program, handler):
    # ratnes's reset takes two cycles less than the simulation's, so one more NOP lines up the
    # DMC's timer, which runs from the reset on.
    boot = bytes.fromhex("EA 78 D8 A2 FF 9A A9 40 8D 17 40 A9 00 85 10 4C 00 C0")
    prg = bytearray(b"\xEA" * 32768)
    prg[: len(boot)] = boot
    prg[0x1000] = 0x40
    prg[HANDLER - 0x8000 : HANDLER - 0x8000 + len(handler)] = handler
    prg[PROGRAM - 0x8000 : PROGRAM - 0x8000 + len(program)] = program
    samples = random.Random(7)
    prg[0x6000:0x7F00] = bytes(samples.randrange(256) for _ in range(0x1F00))
    prg[0x7FFA:] = bytes([0x00, 0x90, 0x00, 0x80, 0x00, 0xA0])
    return bytes([0x4E, 0x45, 0x53, 0x1A, 2, 1, 1, 0]) + bytes(8) + bytes(prg) + bytes(8192)


def steps(trace):
    """The program counter, A and the cycle of each instruction from the program's first one on."""
    found = []
    for line in trace.split("\n"):
        if "CYC:" in line and (found or line.startswith("C000")):
            found.append((int(line[:4], 16), int(line[8:10], 16), int(line.rsplit(":", 1)[1])))
    return found


def events(trace, program, handler):
    """The file's notation for what a trace of ratnes shows."""
    code = {PROGRAM + i: b for i, b in enumerate(program)}
    code.update((HANDLER + i, b) for i, b in enumerate(handler))
    out, found = [], steps(trace)
    last = found[0][2]
    for (pc, a, cycle), (after, _, end) in zip(found, found[1:]):
        if pc == HANDLER:
            out.append("%d!" % (cycle - last))
            last = cycle
        if code.get(pc) == STA_ABSOLUTE and code[pc + 2] in STORES:
            wrote = end - 1 - (INTERRUPT_CYCLES if after == HANDLER else 0)
            out.append("%d:%02X" % (wrote - last, a))
            last = wrote
    return out


def rows():
    with open(ROWS) as f:
        for line in f:
            if line.strip() and not line.startswith("#"):
                left, right = line.split("|")
                group, number, cycles, program, handler = left.split()
                yield group, int(number), int(cycles), bytes.fromhex(program), bytes.fromhex(handler), right.split()


class ChipTests(unittest.TestCase):
    def run_row(self, folder, row):
        group, number, cycles, program, handler, _ = row
        path = os.path.join(folder, "%s-%d.nes" % (group, number))
        with open(path, "wb") as f:
            f.write(image(program, handler))
        command = [RATNES, "run", path, "--trace", "--cycles", str(cycles)]
        return subprocess.run(command, capture_output=True, text=True).stdout

    def test_programs_do_what_they_do_on_the_chip(self):
        table = list(rows())
        with tempfile.TemporaryDirectory() as folder, concurrent.futures.ThreadPoolExecutor(4) as pool:
            traces = list(pool.map(lambda row: self.run_row(folder, row), table))
        for (group, number, _, program, handler, want), trace in zip(table, traces):
            with self.subTest(group=group, number=number):
                got = events(trace, program, handler)
                # The simulation runs on for a few hundred cycles in the last instruction, a jump to
                # itself, in which an interrupt can still come.
                self.assertGreaterEqual(len(got), len(want) - 1)
                self.assertEqual(got[: len(want)], want[: len(got)])
        self.assertEqual({row[0] for row in table}, {"dmc", "dma", "irq", "frame"})


if __name__ == "__main__":
    unittest.main()
