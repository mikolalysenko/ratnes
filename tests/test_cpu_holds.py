"""ratnes' CPU with RDY, /IRQ and /NMI moved in each cycle, against the simulated 2A03.

tools/hwtests/holds.py made the expected checksums from the chip: about 300,000 traces of single opcodes, each held and asked to
interrupt in each of its cycles, and 20,000 random programs. The same runs here are tools/cpucheck/src/holds.rt.
https://www.nesdev.org/wiki/DMA says when RDY is low in a console, https://www.nesdev.org/wiki/CPU_interrupts when it polls.
"""
import os
import subprocess
import sys
import tempfile
import unittest

from harness import CPUCHECK

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "hwtests"))
import holds  # noqa: E402


class CpuHolds(unittest.TestCase):
    def same(self, kind):
        with tempfile.TemporaryFile("w+") as f:
            done = subprocess.run([CPUCHECK, "holds", kind], stdout=f, timeout=600)
            self.assertEqual(done.returncode, 0)
            f.seek(0)
            found = holds.sums(f)
        want = {name: entry for name, entry in holds.read().items() if name[0] == kind}
        self.assertEqual(sorted(found), sorted(want))
        wrong = [name for name in sorted(want) if found[name] != want[name]]
        self.assertEqual(wrong, [], "other traces than the chip's (tools/hwtests/holds.py traces NETLIST %s)" % kind)

    def test_each_opcode_held_in_each_cycle(self):
        self.same("h")

    def test_an_irq_in_each_cycle(self):
        self.same("i")

    def test_an_nmi_in_each_cycle(self):
        self.same("n")

    def test_an_nmi_in_each_cycle_of_an_irq(self):
        self.same("s")

    def test_an_irq_in_each_cycle_of_an_nmi(self):
        self.same("t")

    def test_random_programs(self):
        self.same("r")


if __name__ == "__main__":
    unittest.main()
