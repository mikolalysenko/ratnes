# Test ROMs from the chips themselves

Five ROMs for the NES that test the machine they run on. Each test starts from the same known state, runs a short
program, and compares what it leaves behind with what a simulation of the console's chips, transistor by transistor, did
with the same bytes. Where the simulation can't be right, the answers are records of consoles that others have published.

| ROM | what it tests | made by | expected values |
|---|---|---|---|
| `cpu` | opcodes, the sound chip as far as a program can see it, both kinds of DMA, interrupts, and how many cycles all of it takes | `build.py`, `cases_cpu.py`, `cases_apu.py`, `cases_random.py` | `expected.txt` |
| `ppu` | the PPU's flags, its interrupt, scrolling, the picture and the PPU's memory, dot by dot | `ppu.py`, `cases_ppu.py` | `ppu_expected.txt` |
| `oam` | sprite memory: reads, writes and DMA in each dot of a line, and how the PPU looks for sprites | `ppu.py`, `cases_oam.py` | `oam_expected.txt` |
| `bus` | the CPU and the PPU together: reads and writes that nobody asked for, DMA in the middle of an access, open bus, controllers, programs that run in registers | `ppu.py`, `cases_bus.py` | `bus_expected.txt` |
| `chr` | whether a cartridge's character ROM keeps its bytes when a program writes there, and what such a write does instead | `chars.py` | follow from what a ROM is; no simulation |

    python3 tools/hwtests/build.py rom cpu.nes                   # the ROMs; needs nothing but Python
    python3 tools/hwtests/ppu.py rom ppu ppu.nes
    python3 tools/hwtests/ppu.py rom oam oam.nes
    python3 tools/hwtests/ppu.py rom bus bus.nes
    python3 tools/hwtests/chars.py rom chr.nes
    python3 tools/hwtests/score.py ppu ppu.nes --mesen MESEN --core NAME=CORE --ratnes RATNES --list

The ROMs aren't in the repository, only what makes them. `tests/test_hwtests.py` builds them and runs them on ratnes.

## Where the expected values come from

`chip.c` runs the Visual 2A03's netlist (https://www.nesdev.org/wiki/Visual_2A03) switch by switch, for `cpu`. For the
other three the Visual 2C02 (https://www.nesdev.org/wiki/Visual_2C02) runs next to it, with a console's parts between them.
**We have run nothing here on a real console.** What that means:

- The netlists are of an early 2A03 and a 2C02G. Later 2A03s differ in the DMC's DMA, and other 2C02s in what a write to
  `$2003` does to OAM ([nondeterminism.md](../../docs/nondeterminism.md)).
- The published netlist of the 2A03 lacks a transistor: the decoder of `$4015` for reads doesn't look at A1, so a read of
  `$4017` would also reach the sound chip's flags, which no console does. `netlist.py` puts it in (`MISSING`).
- `TWICE IN A ROW` in `bus` is about accesses in cycles next to each other. For `$2007` they hang on delays that the
  simulation doesn't have, so those answers are from consoles: blargg's `double_2007_read` and the readme of 100thCoin's
  [NES-INC2007Alignment](https://github.com/100thCoin/NES-INC2007Alignment). For `$2004` the simulation and a console's record
  agree ([test-roms.md](../../docs/test-roms.md#two-tests-that-consoles-fail)). What stays open there, whether the second of two writes
  stores a byte as well, no test asks.
- A switch is open or closed in the simulation, and takes no time. Where two signals race, their order has to be put in
  by hand. `chip.c` lists the four places in the 2A03, each settled by what consoles do.
- Three things in the 2C02 and between the chips are settled by hand as well:
  - **A read of `$2002` in the dot in which the vertical blank begins.** In place 1 the read and the flag fall on the same
    instant, and the simulation sees the flag. Consoles don't (AccuracyCoin, "VBlank beginning"). It matters far beyond that one
    read, because the runner looks for this flag to find the dot from which it starts.
  - **The same read in place 0** ends 23 ns after the flag goes up, which is less than the chip needs for it. On consoles only one
    of the four places is unlike the others there ("NMI Suppression" in AccuracyCoin), and place 1 is that one already. So the six
    tests that ask take the answer of place 3 (`CONSOLES` in `ppu.py`).
  - **A byte that the CPU writes stays on the bus** after the write has ended, until something else drives it. The 6502's
    data sheets call this the hold time. Without it the PPU finds the
    wrong byte on the bus between the two writes of `DEC $2001`.
- Three races inside the 2C02 are settled by the sizes of the transistors in the drawing. **These are inferences: no console's record
  of any of them is known to us.**
  - **The latch behind the CPU's data bus holds against the registers' switches while it is driven.** Its drivers are 90 to 111 units
    wide and each switch is 7 or 9. It matters as a write to `$2003` ends, when OAMADDR may be counting already.
  - **The same latch takes time to change when nothing drives it**, since its wires are long and the switches narrow. As rendering ends,
    the switch to the sprites' data bus is open for an instant, and as a write to `$2007` ends while the PPU
    draws, so is the one to the address outputs. The latch keeps its byte in both.
  - **The latch that says that all sprites have been seen** goes over when OAMADDR counts past the last one. As the
    count after a write to `$2004` ends, the new address is there for an instant while the old count is still on. That lasts about a
    third of the time that the latch needs, by a computation with the drawing's sizes. With every size varied at random the latch
    went over in one of 150 draws.
- `SCROLL 05` of `RANDOM SCROLL` is left out (`UNKNOWN` in `cases_ppu.py`), because its result hangs on a race
  that nothing we know of decides.
- The simulation of both chips has more of that: how late the PPU sees the CPU's lines and its memories answer, and four
  numbers for long wires in the 2C02. They were chosen so that it agrees with `tests/expected/clock_edges.txt`, the rows
  of an earlier simulation. A fault that both simulations share would be in these tests too.
- One race is left: `$4015` stops the sample channel one or two cycles before the output unit takes the buffer. There
  the simulation makes the whole fetch. Consoles give up after one cycle (AccuracyCoin, "Explicit DMA Abort"), and so does the
  second chip below. The two tests at those distances (`ASL $4015 AT A FETCH -2` and `-1`) expect what consoles do (`CONSOLES` in
  `build.py`), and all others stay away from them.
- ANE and LXA depend on temperature and on the single chip, so they are tested only with values for which they don't. The
  opcodes that stop the CPU aren't tested.
- `CONTROLLERS` in `bus` needs a controller of the usual kind in both ports, with no button held.

### A second chip

`second.py` asks the `cpu` tests of another 2A03: the Verilog of [emu-russia/breaks](https://github.com/emu-russia/breaks),
which its authors read from photographs of an RP2A03G. The Visual 2A03 is an earlier chip and other people's work. So where
the two agree, two readings of two revisions do. `second.txt` has the result: the same bytes in the same number of cycles in
all but a few tests, and those are ANE, LXA and LAE, in which two values meet on a bus. Five slips in the Verilog are put
right first, each with its reason (`SLIPS`), and the same two orders of events as in `chip.c` are put in, the ones that
consoles decide. The PPU of that project can't serve in the same way, because its memories and shift registers are models.

### The CPU alone, held and interrupted

A program can't choose freely in which cycle a DMA holds the CPU. `holds.py` can: it moves RDY, /IRQ and /NMI of the
simulated 2A03 directly, in each cycle of each opcode and in 20,000 random programs, and writes checksums of the bus to
`tests/expected/cpu_holds.txt`. `tests/test_cpu_holds.py` runs the same on ratnes' CPU. What came out is in
[semantics-cpu.md](../../docs/semantics-cpu.md#what-a-held-read-does).

    python3 tools/hwtests/holds.py chip 2a03.net --jobs 6
    python3 tools/hwtests/holds.py second BREAKS_CHECKOUT --jobs 6

### What the sound channels put out

A program can't read the levels of the channels, so none of the ROMs above can ask for them. `sound.py` runs short programs on the simulated
2A03 and writes down the five levels whenever one of them changes: 574 programs, of which 534 aim one write at a clock of the frame
counter or at a cycle next to it. `sound_expected.txt` has a line for each, with its writes and a checksum for each channel, and
`tests/test_sound_levels.py` does the same writes in the same cycles on ratnes' sound chip. `sound.h` is the part that both chips share.

    python3 tools/hwtests/sound.py chip VISUAL_2A03_FOLDER WORK_FOLDER 6 > sound_expected.txt
    python3 tools/hwtests/sound.py second BREAKS_CHECKOUT WORK_FOLDER 6

The two chips' files aren't alike, because their clocks start in different places. Put side by side cycle by cycle they are, in all 574
([pinning.md](../../docs/pinning.md#when-a-channel-starts-and-stops)).

The published netlist of the Visual 2A03 has one switch too many in the noise's table of periods. `netlist.py` leaves it out (`SURPLUS`).

## The four places of the clocks

The CPU takes a cycle for three dots of the PPU, and a console wakes up with the two in one of four places against each
other (https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment). What a register does in the dot of an
access can depend on that. So `ppu`, `oam` and `bus` have up to four right answers for a test, one for each place, and at the
end they choose the place that fits the most tests. **A test only counts if it fits that same place**, and the screen
says which one it was.

Before each test the runner finds the one dot from which it starts (`hunt.py`, `ppu.s`), knows which half of the APU's
cycle it is in, and starts in a frame of the kind that leaves out a dot.

## What keeps the tests honest

- **The clock.** A test of `cpu` ends with a look at the frame counter's interrupt flag, once in the cycle in which it
  must be set and once a cycle earlier, when it must still be clear. So a test that is one cycle off fails.
- **Each test of `cpu` runs twice on the chip**, at two addresses, with other junk in the ROM and RAM around it. If the
  results differ, the test is refused.
- **A series must hit its moment.** Tests that differ only in when something happens form a series. `build.py` refuses a
  series in which every result is the same, unless it is marked `steady`.
- **Every subject of AccuracyCoin has a test here**, and `subjects.py` says which. `tests/test_hwtests.py` checks the list.

## How to read the result

The screen shows each group with the tests passed, and the names of those that failed; a button turns the page. For
programs, RAM has at `$0440` the letters `HWT`, then 1 while the tests run and 2 at the end, the number of tests that
failed and the number of tests (two bytes each, low byte first), and for `ppu`, `oam` and `bus` the place of the clocks, 0 to 3.
From `$0500` on there are two bits for each test, the first in the lowest bits: 0 not run, 1 right, 2 wrong bytes, 3
right bytes in the wrong time.

A machine that can't run a program in the PPU's registers may hang in `bus`. **The Reset button then counts that test as
wrong and goes on with the next one** (`again.s`), and `$0449` says how often that was. `score.py` presses it by itself when a test takes
longer than five seconds. On a console a reset can also move the clocks to another place, and the tests before and after it
would then fit two different ones, so there it is better to start again with the power switch.

`one.py` runs single tests on ratnes and shows their bytes beside the expected ones. `disagree.py` runs each test alone in
several emulators and sorts the tests by who gives the same bytes. It finds the places worth a closer look: a test that all
of them fail in the same way is either a mistake that they share or a wrong expected value. It never decides which.

**OAM in ratnes.** The simulated 2C02G copies rows of OAM when `$2003` is written, or rendering switched, at a bad moment.
Consoles differ there, so ratnes does it only with `--oam-addr-copies on`. `score.py` turns it on
for `ppu`, `oam` and `bus`, which it runs once for each place of the clocks.

The board is a UNROM of up to 512 KiB (NES 2.0, mapper 2) with 8 KiB of character RAM, and for `chr` an NROM with 8 KiB of
character ROM.

## A ROM for PAL consoles and the Dendy

Nobody has a simulation of a 2A07, a 2C07, a UA6527P or a UA6538, so there are no expected values for them. `regions.s` is a ROM that only
measures and judges nothing. What it shows on a real console would settle what ratnes has only derived from pictures of
the chips ([pinning.md](../../docs/pinning.md#pal-and-the-dendy)). **If you have a PAL console or a Dendy, a photo of this screen helps**, best from
several starts with the power switch, since the clocks wake up in different places. It takes up to a minute until the text appears.

    python3 tools/hwtests/regions.py rom regions.nes       # an NROM with 8 KiB of character ROM
    python3 tools/hwtests/regions.py run RATNES pal        # what ratnes shows, for each place of the clocks
    python3 tools/hwtests/regions.py mesen MESEN           # and Mesen

All distances are in CPU cycles from the first one in which a read of `$2002` finds the vertical blank flag. Cycles and dots don't
fit evenly into a frame, so the ROM measures in three frames in a row on NTSC, in two on PAL and in one on a Dendy. Each has its own numbers.

| Line | What the numbers are |
|---|---|
| `NMI OFF AGAIN` | The NMI is enabled, and disabled by a write 6 cycles before to 5 cycles after: 1 where it came all the same |
| `FLAG READ` | `$2002` is read 4 cycles before to 3 cycles after, with the NMI enabled. 0: neither flag nor NMI, 1: the flag alone, 2: the NMI alone, 3: both |
| `NMI NOPS` | How many NOPs ran before the NMI, from two starts a cycle apart (hexadecimal) |
| `READS BY DMA` | How many bytes of PPU memory 4,096 reads of `$2007` lost to the sample channel's DMA. The number is chance, but it is 0 on a 2A07 |
| `SPRITES FROM 00 AND FROM 20` | The first 8 bytes of sprite memory after a picture that began with OAMADDR at `$00` and at `$20`. They are `20 21 22 …` in the second row if the PPU copies a row there |
| `WRITES IN LINE 20` | Whether a write to `$2004` held in lines 20 to 29 after the flag, with the picture off. On a 2C07 the PPU refreshes sprite memory by itself from some line on |

**When does the enable bit take effect?** `FLAG READ` and `NMI OFF AGAIN` of the same frame go together, from whatever place the clocks start:

| `FLAG READ` | `NMI OFF AGAIN` if the bit counts during the write, as on NTSC | if it counts from the end of the write, as the drawings of the 2C07 and the UA6538 say |
|---|---|---|
| `22222133` | `000000001111` | `000000011111` |
| `22220333` or `22221333` | `000000011111` | `000000111111` |
| `22203333` | `000000111111` | `000001111111` |

ratnes shows the last column on PAL and on the Dendy, and Mesen 2.1.1 the one before. So one photo decides it.

**How long does the CPU take to see the NMI?** On PAL, ratnes has 6 master clocks between the last moment at which the flag is read as 0 and the last at which
the NMI is seen in the same cycle, and Mesen has 9. Some screens come with only one of the two. These are `FLAG READ` of both frames, from ratnes with either
number in all 20 places of its clocks:

| `FLAG READ` on PAL | 6 clocks | 9 clocks |
|---|---|---|
| `22220333 22221333`, `22221333 22203333` | yes | yes |
| `22221333 22221333`, `22222133 22221333` | yes | no |
| `22220333 22203333`, `22203333 22203333` | no | yes |

The two frames can also stand the other way round. Numbers between 6 and 9 weren't tried.

`tests/test_hwtests.py` holds ratnes to these tables. On NTSC the same ROM shows what test ROMs have pinned on consoles for long
([ppu_vbl_nmi](https://github.com/christopherpow/nes-test-roms/tree/master/ppu_vbl_nmi)), and it does so in ratnes and in Mesen.

## To make the expected values again

You need the netlists of both chips. They have licences of their own, so they aren't here:

    python3 tools/hwtests/netlist.py FOLDER > 2a03.net
    python3 tools/hwtests/build.py chip 2a03.net --jobs 8 --all
    python3 tools/hwtests/ppu.py chips ppu FOLDER --jobs 8      # and the same for oam and bus

The last one also needs the simulator of both chips, which isn't in the repository yet, since parts of it are made from
the netlists. `ppu.py` says what `FOLDER` must hold. Each answer goes into a journal there at once, under a checksum of the simulator, the
netlists and the runner, so a run that was stopped goes on where it was, and no answer of another runner is taken.

### OUT pins and DMC samples

This smaller check needs only the [Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03)
netlist. From the repository root, set `FOLDER` to the directory containing
its JS files. It makes its own test programs in a temporary directory.

```sh
set -e
d=$(mktemp -d)
python3 -B tools/hwtests/netlist.py "$FOLDER" > "$d/portpins.net"
cc -O3 '-DPROGRAM="portpins.h"' tools/hwtests/chip.c -o "$d/portpins"
PYTHONPATH=tests python3 -B - "$d" <<'PY'
from pathlib import Path
from sys import argv
from test_dma_registers import image
for i in range(4):
    (Path(argv[1]) / f'dma{i}.prg').write_bytes(image(i, 0xff, keyboard=True)[16:])
for value in (0xF8, 0xE4):
    program = bytearray(image(0, 0xff)[16:])
    program[0x4016] = value
    (Path(argv[1]) / f'open{value:02X}.prg').write_bytes(program)
PY
"$d/portpins" "$d/portpins.net"
for i in 0 1 2 3; do
    port=0
    if [ "$i" = 1 ]; then port=2; fi
    "$d/portpins" "$d/portpins.net" "$d/dma$i.prg" "$port"
done
for byte in F8 E4; do
    "$d/portpins" "$d/portpins.net" "$d/open$byte.prg" 1 C016
done
rm -r "$d"
```

The first run measures OUT0 through OUT2 at every cycle boundary. For
`INC $4016` at cycles 55 and 56 they show the first write at 55 and the
second at 57. With the opposite parity at 64 and 65 the first value never
appears. The second run of the four DMA cases selects port 2 at cycle
10909, when the sample fetch reaches $C017. The CPU pins and PCM buffer
read $5E. The ROM supplies that byte, including the bits that an idle
Family BASIC keyboard would drive. The simulator samples the port enables,
without modelling the external keyboard or competing drivers. Compare
[`test_dma_registers.py`](../../tests/test_dma_registers.py), which runs
the same program with a keyboard connected to ratnes.

The last two runs select port 1 during the sample read of $C016 at
cycle 10477. The buffer holds $F8 or $E4, respectively. Only the ROM
drives the pins in this simulation. Those values keep the normally
driven low bits zero and set just D3 and D4 for Famicom or D2 for
NES-101, the lines [left open on each console](https://www.nesdev.org/wiki/Controller_reading#Unconnected_data_lines_and_open_bus).

## Credit

The idea of one ROM with a page of results that names each fault is 100thCoin's
[AccuracyCoin](https://github.com/100thCoin/AccuracyCoin), which was measured on a console. No code or data of it is used
here. The Visual 2A03 and the Visual 2C02 are by Quietust, after the Visual 6502 by Greg James, Barry Silverman and Brian
Silverman. The facts behind each group are on the pages of the [NESdev wiki](https://www.nesdev.org/wiki/) that the
`cases_*.py` files name.
