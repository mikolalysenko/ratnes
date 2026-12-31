"""What the PPU does before it has warmed up: small ROMs that start at reset, asked of the two simulated chips.

    cold.py chips DIR [--jobs N]     fills cold_expected.txt
    cold.py show RATNES              the same from ratnes, `*` where it differs

Until line 261 of the first frame a front loader's PPU is held in reset: writes to $2000, $2001, $2005 and $2006 do nothing, and the
buffer behind $2007 stays 0. https://www.nesdev.org/wiki/PPU_power_up_state

Every image runs in the four places of the CPU's clock among the PPU's. A row of cold_expected.txt has the test's name, and for each
place the bytes that it leaves at $0300."""
import argparse
import concurrent.futures
import os
import subprocess
import sys
import tempfile

import asm
import score
from cases_ppu import Dots
from ppu import memory

HERE = os.path.dirname(os.path.abspath(__file__))
EXPECTED = os.path.join(HERE, "cold_expected.txt")
CYCLES = 33000
# The write that a RELEASE test is about comes this many cycles after the first opcode fetch.
RELEASES = range(29653, 29661)


def buffer_test():
    """$2007 read in the first lines, in the first vertical blank and after the warm-up."""
    text = Dots((250, 0)).do("bit $2007\n" * 16).look(0x2007, 0).look(0x2007, 1).look(0x2007, 2).text
    for loops, place in ((22, 3), (3, 5)):
        text += "ldx #%d\nouter%d: ldy #0\ninner%d: dey\nbne inner%d\ndex\nbne outer%d\n" % (loops, *[place] * 4)
        text += Dots((250, 0)).look(0x2007, place).look(0x2007, place + 1).text
    return "BUFFER", text, 7


def release_test(cycles):
    """The first write to $2000 that counts. It chooses steps of 32, and a tile's bytes at $0020 and $0001 tell whether it did."""
    # SEI, CLD, LDX and the loops take 29,583 cycles, LDA two, and the write is STA's fourth.
    left = cycles - 29583 - 5
    text = "ldx #23\nouter: ldy #0\ninner: dey\nbne inner\ndex\nbne outer\n"
    text += "bit $00\n" * (left % 2) + "nop\n" * ((left - 3 * (left % 2)) // 2) + "lda #4\nsta $2000\n"
    text += "nop\n" * 6 + Dots((250, 0)).do("bit $2007\n").look(0x2007, 0).look(0x2007, 1).text
    return "RELEASE %d" % cycles, text, 2


def tests():
    return [buffer_test()] + [release_test(c) for c in RELEASES]


def image(text):
    prg, _ = asm.assemble("begin: sei\ncld\n" + text + "stop: jmp stop\n.org $FFFA\n.word stop,begin,stop\n")
    return asm.rom(prg, memory()[:8192])


def read_expected():
    with open(EXPECTED) as f:
        rows = [line.rstrip("\n").split("|") for line in f if line[0] != "#"]
    return {name: [bytes.fromhex(b) for b in left.split(" ")] for name, left in rows}


def ask_chips(folder, path, place, count):
    """Place 0 is the one in which the CPU's divider starts `place` clocks later than in the plain start; the order of the places is
    that of ratnes's --cpu-ppu-alignment."""
    said = subprocess.run([os.path.join(folder, "chips"), "rom", path, str(place), "0", str(CYCLES)],
                          capture_output=True, text=True, check=True).stdout
    ram = bytes.fromhex(next(line[2:] for line in said.splitlines() if line.startswith("R ")))
    return ram[0x300 : 0x300 + count]


def ask_ratnes(ratnes, path, place, count):
    return score.run_ratnes(ratnes, path, 2, place=place)[0x300 : 0x300 + count]


def answers(ask, jobs):
    with tempfile.TemporaryDirectory() as made, concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        rows = []
        for n, (name, text, count) in enumerate(tests()):
            path = os.path.join(made, "%d.nes" % n)
            with open(path, "wb") as f:
                f.write(image(text))
            rows.append((name, [pool.submit(ask, path, place, count) for place in range(4)]))
        return {name: [a.result() for a in row] for name, row in rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("chips", "show"))
    parser.add_argument("where")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.what == "chips":
        found = answers(lambda *a: ask_chips(args.where, *a), args.jobs)
        with open(EXPECTED, "w") as f:
            f.write("# What each test of cold.py leaves behind in each of the four places.\n")
            f.writelines("%s|%s\n" % (name, " ".join(b.hex().upper() for b in left)) for name, left in found.items())
        return
    expected = read_expected()
    for name, left in answers(lambda *a: ask_ratnes(args.where, *a), args.jobs).items():
        for place in range(4):
            mark = " " if left[place] == expected[name][place] else "*"
            print("%-14s %d %s ratnes %s expected %s" % (name, place, mark, left[place].hex().upper(), expected[name][place].hex().upper()))


if __name__ == "__main__":
    main()
