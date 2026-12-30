"""Makes the file that `chip` reads out of the three files of the Visual 2A03, by Quietust and others:
nodenames.js, segdefs.js and transdefs.js (https://www.nesdev.org/wiki/Visual_2A03).

    netlist.py FOLDER > 2a03.net

They have a licence of their own that forbids commercial use, so neither they nor the result belong in this repository.
"""
import re
import sys

PINS = "clk_in res irq nmi so rw sync phi2".split()
# The clock and the two sides of the latch of the pulse that reports a fetched sample byte.
LATCH = (11434, 13947, 13907)


def read(folder):
    text = lambda name: open(folder + "/" + name).read()
    names = {m[1] or m[2] or m[3]: int(m[4]) for m in re.finditer(
        r"""^\s*(?:'([^']+)'|"([^"]+)"|([A-Za-z_]\w*))\s*:\s*(\d+)""", text("nodenames.js"), re.M)}
    pulled = {}
    for m in re.finditer(r"^\s*\[\s*(\d+)\s*,\s*'([^']*)'\s*,\s*\d+", text("segdefs.js"), re.M):
        pulled.setdefault(int(m[1]), m[2] == "+")
    switches = [tuple(map(int, m.groups())) for m in re.finditer(
        r"^\s*\[\s*'[^']+'\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,", text("transdefs.js"), re.M)]
    return names, pulled, switches


def main():
    names, pulled, switches = read(sys.argv[1])
    ground, power = names["gnd"], names["pwr"]
    size = max(set(pulled) | {x for s in switches for x in s}) + 1
    line = lambda word, values: print(word, *values)
    line("size", (size, len(switches), ground, power))
    line("pins", [names[p] for p in PINS] + list(LATCH))
    line("data", [names["db%d" % i] for i in range(8)])
    line("address", [names["ab%d" % i] for i in range(16)])
    # The buses of the data path, and the strobes of the registers, which come later still (chip.c).
    slow = [(names["%s%d" % (b, i)], 0) for b in ("sb", "idb", "adl", "adh") for i in range(8)]
    slow += [(n, 1) for name, n in sorted(names.items()) if re.fullmatch(r"w40[01].", name)]
    line("slow", [len(slow)] + [x for pair in slow for x in pair])
    # What gives the address bus to the CPU, to a sprite DMA or to the sample channel.
    line("users", [names["ab_use_" + n] for n in ("cpu", "pcm", "spr_r", "spr_w")])
    up = sorted(n for n in pulled if pulled[n])
    line("pulled", [len(up)] + up)
    for gate, a, b in switches:
        print(gate, *((b, a) if a in (ground, power) else (a, b)))


if __name__ == "__main__":
    main()
