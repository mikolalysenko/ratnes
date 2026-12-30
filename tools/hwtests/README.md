# A test ROM from the chip itself

`build.py` makes a ROM for the NES that tests the machine it runs on: the CPU, the sound chip as far as a program can
see it, both kinds of DMA, and interrupts. Each test starts from the same known state, runs a short program and
compares what it left in memory **and how many cycles it took** with what a simulation of the 2A03's transistors did
with the same bytes.

    python3 tools/hwtests/build.py rom tests.nes                 # the ROM; needs nothing but Python
    python3 tools/hwtests/score.py tests.nes --mesen MESEN --core NAME=CORE --ratnes RATNES --list

The ROM isn't in the repository, only what makes it. `tests/test_hwtests.py` builds it and runs it on ratnes.

## Where the expected values come from

`expected.txt` has a line for each test. Its values come from `chip.c`, which runs the Visual 2A03's netlist
(https://www.nesdev.org/wiki/Visual_2A03) switch by switch. **Nothing here was run on a real console.** What that means:

- The netlist is of an early 2A03. Later chips differ in the DMC's DMA ([nondeterminism.md](../../docs/nondeterminism.md)).
- A switch is open or closed in the simulation, and takes no time. Where two signals race, their order has to be
  put in by hand. `chip.c` lists the four places, each settled by what consoles do.
- One race is left: `$4015` stops the sample channel one or two cycles before the output unit takes the buffer. There
  the simulation makes the whole fetch, and consoles give up after one cycle (AccuracyCoin, "Explicit DMA Abort").
  Tests stay away from those two distances.
- ANE and LXA depend on temperature and on the single chip, so they aren't tested. Nor are the opcodes that stop the CPU.

To fill `expected.txt` again you need the three files of the Visual 2A03. They have a licence of their own that forbids
commercial use, so they aren't here:

    python3 tools/hwtests/netlist.py FOLDER > 2a03.net
    python3 tools/hwtests/build.py chip 2a03.net --jobs 8 --all

## What keeps the tests honest

- **The clock.** A test ends with a look at the frame counter's interrupt flag, once in the cycle in which it must be
  set and once a cycle earlier, when it must still be clear. So a test that is one cycle off fails.
- **Each test runs twice on the chip**, at two addresses, with other junk in the ROM and RAM around it. If the results
  differ, the test is refused.
- **A series must hit its moment.** Tests that differ only in when something happens form a series. `build.py` refuses a
  series in which every result is the same, unless it is marked `steady`.

## How to read the result

The screen shows each group with the tests passed, and the names of those that failed; a button turns the page. For
programs, RAM has at `$0440` the letters `HWT`, then 1 while the tests run and 2 at the end, the number of tests that
failed and the number of tests (two bytes each, low byte first). From `$0500` on there are two bits for each test, the
first in the lowest bits: 0 not run, 1 right, 2 wrong bytes, 3 right bytes in the wrong time.

The board is an UNROM of 512 KiB (NES 2.0, mapper 2) with 8 KiB of character RAM.

## Credit

The idea of one ROM with a page of results that names each fault is Chris Siebert's
[AccuracyCoin](https://github.com/100thCoin/AccuracyCoin), which was measured on a console. No code or data of it is used
here. The Visual 2A03 is by Quietust, after the Visual 6502 by Greg James, Barry Silverman and Brian Silverman. The facts
behind each group are on the pages of the [NESdev wiki](https://www.nesdev.org/wiki/) that the `cases_*.py` files name.
