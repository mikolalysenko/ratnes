"""What the CPU does while RDY is low, and with an interrupt asked for in each cycle: the chip against ratnes.

    holds.py chip NETLIST [WHAT] [--jobs N]   asks the Visual 2A03 and writes tests/expected/cpu_holds.txt
    holds.py second CHECKOUT [WHAT] [--jobs N]   asks the second 2A03 (second.py) and compares
    holds.py traces NETLIST WHAT          the traces themselves, for a look at a difference

`holds.h` says which runs there are, and tools/cpucheck/src/holds.rt does the same on ratnes' CPU. The file has a checksum for the traces
of each opcode in each kind of run, and one for each hundred random programs. tests/test_cpu_holds.py compares.
"""
import argparse
import collections
import os
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
RESULT = os.path.join(HERE, "..", "..", "tests", "expected", "cpu_holds.txt")
KINDS = "hinstr"


def group(line):
    """The name under which a trace is counted: its kind, and the opcode or the hundred of the random program."""
    kind, first = line.split(" ", 2)[:2]
    return "r %03d" % (int(first.rstrip(":").split(":")[0]) // 100) if kind == "r" else "%s %s" % (kind, first)


def sums(lines):
    """{group: (number of traces, checksum)}, whatever the order of the lines."""
    found = collections.defaultdict(lambda: [0, 0])
    for line in lines:
        line = line.rstrip("\n")
        if line:
            entry = found[group(line)]
            entry[0] += 1
            entry[1] = (entry[1] + zlib.crc32(line.encode())) & 0xFFFFFFFF
    return {name: tuple(entry) for name, entry in found.items()}


def read():
    with open(RESULT) as f:
        rows = [line.split() for line in f if line.strip() and not line.startswith("#")]
    return {"%s %s" % (kind, name): (int(count), int(total, 16)) for kind, name, count, total in rows}


def traces(tool, netlist, kinds, jobs):
    """All lines that the simulated chip prints."""
    for kind in kinds:
        files = [tempfile.TemporaryFile("w+") for _ in range(jobs)]
        running = [subprocess.Popen([tool, netlist, str(i), str(jobs), kind], stdout=f) for i, f in enumerate(files)]
        if any([process.wait() for process in running]):
            raise SystemExit("holds: the chip stopped in " + kind)
        for f in files:
            f.seek(0)
            yield from f


def build(folder, source, *options):
    tool = os.path.join(folder, "holds")
    subprocess.run(["cc", "-O2", "-w", '-DPROGRAM="holds.h"', *options, "-o", tool, os.path.join(HERE, source)], check=True)
    return tool


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("who", choices=("chip", "second", "traces"))
    parser.add_argument("source")
    parser.add_argument("what", nargs="?", default=KINDS)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        if args.who == "second":
            import second
            with open(os.path.join(folder, "second_net.h"), "w") as f:
                second.translate(args.source, f)
            found, known = sums(traces(build(folder, "second.c", "-I", folder), "-", args.what, args.jobs)), read()
            wrong = sorted(name for name in found if found[name] != known.get(name))
            print("%d of %d groups agree" % (len(found) - len(wrong), len(found)))
            print("\n".join(wrong))
        elif args.who == "traces":
            sys.stdout.writelines(traces(build(folder, "chip.c"), args.source, args.what, args.jobs))
        else:
            found = {} if args.what == KINDS else {name: entry for name, entry in read().items() if name[0] not in args.what}
            found.update(sums(traces(build(folder, "chip.c"), args.source, args.what, args.jobs)))
            with open(RESULT, "w") as f:
                f.write("# The bus of the simulated 2A03 with RDY, /IRQ and /NMI moved in each cycle (tools/hwtests/holds.py).\n")
                f.write("# kind, opcode or hundred of random programs, number of traces, sum of their CRC-32\n")
                for name in sorted(found, key=lambda n: (KINDS.index(n[0]), n)):
                    f.write("%s %d %08X\n" % ((name,) + found[name]))
            print(len(found), "groups,", sum(count for count, _ in found.values()), "traces")


if __name__ == "__main__":
    sys.exit(main())
