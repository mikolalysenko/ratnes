"""What the PPU does before it has warmed up: small ROMs that start at reset, asked of the two simulated chips.

    cold.py chips DIR [--jobs N]     fills cold_expected.txt
    cold.py show RATNES              the same from ratnes, `*` where it differs

Until line 261 of the first frame a front loader's PPU is held in reset: writes to $2000, $2001, $2005 and $2006 do nothing, and the
buffer behind $2007 stays 0. https://www.nesdev.org/wiki/PPU_power_up_state

Every image runs in four places of the CPU's clock among the PPU's (PLACES). A row of cold_expected.txt has the test's name, and for
each place the bytes that it leaves at $0300."""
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
# The places, in the order of ratnes's alignments: how many clocks later than in the plain start the simulated CPU's divider starts, the
# dot offset of ratnes's power-on state with the same phase, and how many cycles ratnes needs more to come to the same dot. Both have
# twelve starts, one for each master clock of a CPU cycle, but three of ratnes's begin a CPU cycle before the chips' do
# (docs/semantics-ppu.md).
PLACES = [(5, 2, 0), (2, 0, 1), (3, 0, 1), (4, 0, 1)]
# The write that a RELEASE test is about comes this many cycles after the first opcode fetch.
RELEASES = range(29653, 29661)


def buffer_test():
    """$2007 read in the first lines, in the first vertical blank and after the warm-up."""
    text = Dots((250, 0)).do("bit $2007\n" * 16).look(0x2007, 0).look(0x2007, 1).look(0x2007, 2).text
    for loops, place in ((22, 3), (3, 5)):
        text += "ldx #%d\nouter%d: ldy #0\ninner%d: dey\nbne inner%d\ndex\nbne outer%d\n" % (loops, *[place] * 4)
        text += Dots((250, 0)).look(0x2007, place).look(0x2007, place + 1).text
    return text, 7


def release_test(cycles):
    """The first write to $2000 that counts. It chooses steps of 32, and a tile's bytes at $0020 and $0001 tell whether it did."""
    # SEI, CLD, LDX and the loops take 29,583 cycles, LDA two, and the write is STA's fourth.
    left = cycles - 29583 - 5
    text = "ldx #23\nouter: ldy #0\ninner: dey\nbne inner\ndex\nbne outer\n"
    text += "bit $00\n" * (left % 2) + "nop\n" * ((left - 3 * (left % 2)) // 2) + "lda #4\nsta $2000\n"
    text += "nop\n" * 6 + Dots((250, 0)).do("bit $2007\n").look(0x2007, 0).look(0x2007, 1).text
    return text, 2


def interrupt_test(cycles):
    """A first write to $2000 that asks for interrupts while the flag is still up. $0300 counts them."""
    # LDA and STA take six cycles more than in a RELEASE test.
    left = cycles - 29583 - 11
    text = "lda #0\nsta $0300\nldx #23\nouter: ldy #0\ninner: dey\nbne inner\ndex\nbne outer\n"
    text += "bit $00\n" * (left % 2) + "nop\n" * ((left - 3 * (left % 2)) // 2) + "lda #$80\nsta $2000\n"
    return text + "nop\n" * 6, 1


NAMES = (["BUFFER"] + ["RELEASE %d" % cycles for cycles in RELEASES]
         + ["INTERRUPT %d" % cycles for cycles in RELEASES])


def test(name, more):
    """Its code and how many bytes it leaves."""
    if name == "BUFFER":
        return buffer_test()
    return (interrupt_test if name.startswith("INTERRUPT") else release_test)(int(name.split()[1]) + more)


def image(text):
    prg, _ = asm.assemble("begin: sei\ncld\n" + text + "stop: jmp stop\nnmi: inc $0300\nrti\n.org $FFFA\n.word nmi,begin,stop\n")
    return asm.rom(prg, memory()[:8192])


def read_expected():
    with open(EXPECTED) as f:
        rows = [line.rstrip("\n").split("|") for line in f if line[0] != "#"]
    return {name: [bytes.fromhex(b) for b in left.split(" ")] for name, left in rows}


def ask_chips(folder, path, place, count):
    said = subprocess.run([os.path.join(folder, "chips"), "rom", path, str(PLACES[place][0]), "0", str(CYCLES)],
                          capture_output=True, text=True, check=True).stdout
    ram = bytes.fromhex(next(line[2:] for line in said.splitlines() if line.startswith("R ")))
    return ram[0x300 : 0x300 + count]


def ask_ratnes(ratnes, path, place, count):
    return score.run_ratnes(ratnes, path, 2, start=(place, PLACES[place][1], 0))[0x300 : 0x300 + count]


def answers(ask, jobs, late):
    """{name: the bytes in each place}. `late`: whether the images wait for the cycles that ratnes needs more."""
    with tempfile.TemporaryDirectory() as made, concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        rows = {}
        for name in NAMES:
            rows[name] = []
            for place, (_, _, more) in enumerate(PLACES):
                text, count = test(name, more if late else 0)
                path = os.path.join(made, "%s-%d.nes" % (name.replace(" ", "-"), place))
                with open(path, "wb") as f:
                    f.write(image(text))
                rows[name].append(pool.submit(ask, path, place, count))
        return {name: [a.result() for a in row] for name, row in rows.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("chips", "show"))
    parser.add_argument("where")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.what == "chips":
        found = answers(lambda *a: ask_chips(args.where, *a), args.jobs, False)
        with open(EXPECTED, "w") as f:
            f.write("# What each test of cold.py leaves behind in each of the four places.\n")
            f.writelines("%s|%s\n" % (name, " ".join(b.hex().upper() for b in left)) for name, left in found.items())
        return
    expected = read_expected()
    for name, left in answers(lambda *a: ask_ratnes(args.where, *a), args.jobs, True).items():
        for place in range(4):
            mark = " " if left[place] == expected[name][place] else "*"
            print("%-14s %d %s ratnes %s expected %s" % (name, place, mark, left[place].hex().upper(), expected[name][place].hex().upper()))


if __name__ == "__main__":
    main()
