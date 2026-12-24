# Comparison with Breaknes, a simulation of the chips' gates

[Breaknes](https://github.com/emu-russia/breaknes) simulates the NES's chips with the logic circuits that
its authors reconstructed from the dies. That makes it a second source for a question that ratnes
otherwise answers from the netlists of Visual 2A03 and Visual 2C02 and from test programs: at which
instant of the CPU's cycle does an access to one of the PPU's registers count? This page has the
answers of its board `NES-CPU-07` with an RP2A03G and an RP2C02G, measured on 2026-12-23, beside ratnes's
figures from [pinning.md](pinning.md), "The CPU's cycle among the dots". Breaknes is CC0; the commit
is `215ab82e5ebaeab59312bbe8b38f03ea5429ce39` of October 2026.

> **A simulation is not hardware.** Agreement here pins nothing and removes no `UNPINNED` mark. Where
> the two differ, a program that passes on consoles decides.

## Result

- **The same.** The dot from which a read sees the vertical blank flag set or cleared, and the instant at
  which the CPU's byte reaches the registers, in all four positions of the clocks.
- **Breaknes 3 master clocks sooner.** The sprite flags, `$2004` and the NMI. One property of Breaknes
  accounts for these: its CPU takes the data bus as PHI2 rises, and not as it falls.
- **Breaknes later.** A read keeps the vertical blank flag down for 3 master clocks longer. A write to `$2001`
  counts for the odd frame's missing dot, and the second write to `$2006` for `v`, a dot later in two of the
  four positions. We don't know why.
- **What consoles say.** Of 17 programs by blargg for the vertical blank and the NMI, 6 pass in Breaknes in
  all four positions, 3 in some and 8 in none. Where their tables could be compared, they support ratnes on
  the NMI, on the end of a read's effect and on the missing dot. For `v` no such program was run.

## How to repeat it

```sh
git clone https://github.com/emu-russia/breaknes CHECKOUT
git -C CHECKOUT checkout 215ab82e5ebaeab59312bbe8b38f03ea5429ce39
cd tools/compare/breaknes
python3 measure.py CHECKOUT OUT tables
python3 measure.py CHECKOUT OUT screens ROM...
python3 measure.py CHECKOUT OUT accuracycoin AccuracyCoin.nes AccuracyCoin.asm
python3 measure.py --positions 2 CHECKOUT OUT accuracycoin AccuracyCoin.nes AccuracyCoin.asm --skip 'INC $4014'
python3 measure.py CHECKOUT OUT stress AccuracyCoin.nes AccuracyCoin.asm
```

It needs a C++17 compiler, `make`, `perl` and Python 3, and was run with Apple's clang on an ARM Mac.
The checkout is only read. All output goes to `OUT`, some 300 MB for the tables. Two source files are
edited on the way there:

- `SignalDefs.cpp`: clang rejects `offsetof(T, T::member)`, so the prefix goes. This changes nothing
  that the core computes.
- `NESBoard.cpp`, for the second executable only: the board lets a write reach the PPU's data pins only
  while PHI2 is high. `driver-ungated` has that condition taken out.

The tables take five minutes. AccuracyCoin takes 35 minutes to an hour and a half in each position,
at 25,000 to 60,000 CPU cycles a second.

## Units

Times are in master clocks from the start of the CPU's cycle, as in [pinning.md](pinning.md). The
driver counts *steps* of half a master clock from the instant at which M2 falls. An instant at step
*s* is master clock (*s* − 4) / 2: M2 rises at step 9 (2.5), PHI2 rises and the CPU's byte is on the bus
at step 12 (4), and M2 falls at step 24 (10). Breaknes's dots begin at odd steps, and the dot that
begins at step *s* is the one that pinning.md numbers (*s* − 3) / 2.

The positions of the clocks are named by the master clocks at which dots begin. Breaknes takes them
from the length of the PPU's reset, which restarts the PPU's divider and not the CPU's: 70, 64, 66 and
68 steps give 1, 5, 9, then 2, 6, 10, then 3, 7, 11, then 4, 8, 12. Its own setting is 64.

## Limits

Each cell has the clock at which the last dot begins that comes before the access, and the first that comes
after it. For a flag, the first of the two is the last dot whose change the read still sees. "Limit" is the
last clock of a dot before the access in any position. "Bus" is the same limit for what is on the data bus as
M2 falls, whatever the CPU took.

| Event | 1, 5, 9 | 2, 6, 10 | 3, 7, 11 | 4, 8, 12 | Limit | ratnes | Bus |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Vertical blank flag set | 1 / 5 | 2 / 6 | −1 / 3 | 0 / 4 | 2 | 2 | 2 |
| Vertical blank flag gone after the read | 9 / 13 | 10 / 14 | 7 / 11 | 8 / 12 | 10 | 7 | |
| Vertical blank flag cleared | 1 / 5 | 2 / 6 | −1 / 3 | 0 / 4 | 2 | 2 | 2 |
| Sprite 0 hit cleared | 1 / 5 | 2 / 6 | 3 / 7 | 4 / 8 | 4 | 7 | 10 |
| Sprite overflow cleared | 1 / 5 | 2 / 6 | 3 / 7 | 4 / 8 | 4 | 7 | 10 |
| Sprite overflow set | 1 / 5 | 2 / 6 | 3 / 7 | 4 / 8 | 4 | 7 | 10 |
| Sprite 0 hit set, in the middle of the dot | 1 / 5 | 2 / 6 | −1 / 3 | 0 / 4 | 2 | 5 | 8 |
| Dot whose byte of OAM `$2004` returns | −3 / 1 | −2 / 2 | −1 / 3 | 0 / 4 | 0 | 3 | 6 |
| NMI goes low | 1 / 5 | 2 / 6 | 3 / 7 | 4 / 8 | 4 | 7 | |
| Write to `$2001`, for the odd frame's missing dot | 9 / 13 | 10 / 14 | 11 / 15 | 12 / 16 | 12 | 10 | |
| Second write to `$2006`, for `v` | 9 / 13 | 10 / 14 | 11 / 15 | 12 / 16 | 12 | 10 | |

**The same.** The vertical blank flag, as a read sees it. In both machines it is frozen as M2 rises, so it does
not matter when the CPU takes the bus. AccuracyCoin's "VBlank beginning" and "VBlank end" pass on Breaknes
in all four positions, as they do on ratnes.

**Sooner by 3 master clocks.** The sprite flags, `$2004` and the NMI. That is one dot in 1, 5, 9, in 2, 6, 10
and in 3, 7, 11, and nothing in 4, 8, 12. For the start of the sprite 0 hit it is one dot in 1, 5, 9, in
3, 7, 11 and in 4, 8, 12, and nothing in 2, 6, 10.

The cause is in Breaknes's CPU. It evaluates the 6502 only when PHI0 changes, and so takes the data bus
and the NMI line as PHI2 rises (`Chips/APUSim/core.cpp`, `Chips/M6502Core/data_bus.cpp`). Its PPU goes on
updating the bus until M2 falls. The last column shows by how much: the limits there are 10, 8 and 6.
Between a console's chips a signal and its answer need about 3 master clocks (pinning.md, "The delay
between the chips"), and Breaknes has no such delay. Taken off, they leave 7, 5 and 3, which are
ratnes's figures. That last step is inferred: Breaknes was not run with a delay.

**A read's effect lasts 3 master clocks longer.** A read clears the vertical blank flag, and one that comes just
before the flag can keep it from being set at all. In Breaknes that lasts until M2 falls at 10, in ratnes
until 7. The CPU's early sampling doesn't explain this one, and the reason was not found.

**Two effects of a write come a dot later in 3, 7, 11 and in 4, 8, 12.** Both wait for M2's fall:

- An odd frame leaves out dot 340 of the pre-render line if rendering is on. Measured was the last dot 340
  for which switching rendering on comes too late. ratnes's 10 is worked out: `10-even_odd_timing` wants the
  same dot in every position, counted from the vertical blank flag, and only a limit of 10 gives that.
- `v` changes in the middle of the dot that begins at 13, 14, 15 or 16, with rendering on or off. ratnes
  changes it in the first dot that begins after M2's fall ([semantics-ppu.md](semantics-ppu.md), "Rules"), at
  13, 14, 11 or 12. In both, `v` steps to the next tile in dots 8, 16 and so on, so the dots are counted
  alike. ratnes's rule comes from the netlist of Visual 2C02, with which it agrees on every byte of the
  programs that write `$2006` (`tests/test_clock_edges.py`).

## Writes

The clock at which the CPU's byte reaches what a write changes. The last two rows have the byte that was on
the bus before it, on the board without the gate.

| What changes | 1, 5, 9 | 2, 6, 10 | 3, 7, 11 | 4, 8, 12 | ratnes |
| --- | --- | --- | --- | --- | --- |
| `$2003`; `$2005`, first; `$2006`, `t`; `$2000`, bits 0 and 1 | 4.5 | 5.5 | 4.5 | 5.5 | 4 |
| `$2000`, bits 2 to 6 | 4 | 4 | 4 | 4 | 4 |
| `$2001`, register and blue emphasis at the pin | 4 | 4 | 4 | 4 | 5 or 6 for greyscale |
| `$2001`, the layers and the other emphasis bits | 10 | 10 | 10 | 10 | 10 |
| `$2001`, the signal that starts and stops rendering | 10.5 | 11.5 | 10.5 | 11.5 | the first dot after 10 |
| `$2006`, second: `v` | 14.5 | 15.5 | 16.5 | 17.5 | see "Limits" |
| Without the gate: the old byte in the first row's registers | 2.5 to 4.5 | 3.5 to 5.5 | 2.5 to 4.5 | 3.5 to 5.5 | from 3 to 4 |
| Without the gate: the old byte in `$2000` and `$2001` | 2.5 to 4 | 2.5 to 4 | 2.5 to 4 | 2.5 to 4 | from 3 to 4 |

**The CPU's byte agrees.** The registers of the first row let the bus in only during one half of a dot, so
the byte that comes at 4 gets there at the next middle or start of a dot. The last dot that begins without
the new byte begins at 1, 2, 3 and 4 in the four positions, so the limit is 4, as in ratnes. Bit 7 of `$2000`
and greyscale were not measured.

**The old byte** never gets into the registers on the unedited board, which holds a write back until PHI2
rises. Its source calls that a correction for writes that latched the byte before
(`Breaknes/BreaksCore/NESBoard.cpp`, which names its issue 527). On a console the PPU is selected
some 80 ns before the CPU's byte comes (pinning.md), and ratnes models that. With the gate taken out,
Breaknes shows the old byte too. A dot begins with it in the position 4, 8, 12, as in ratnes, and also
in 3, 7, 11, where the dot begins in the same step in which M2 rises. ratnes lets that dot go before the
write. A simulation without delays can't say which is first.

## What test programs say

### AccuracyCoin

[AccuracyCoin](https://github.com/100thCoin/AccuracyCoin) is "designed for an NTSC console with an RP2A03G
CPU and RP2C02G PPU". ratnes passes all 147 tests in all four positions
(`tests/test_clock_positions.py`).

| Breaknes | 1, 5, 9 | 2, 6, 10 | 3, 7, 11 | 4, 8, 12 |
| --- | --- | --- | --- | --- |
| Passed | 97 | 97 | 101 | 101 |
| Failed | 50 | 49 | 46 | 46 |
| Left out | | 1 | | |
| "VBlank beginning", "VBlank end" | pass | pass | pass | pass |
| "NMI Timing", "NMI Suppression", "NMI Overlap BRK", "NMI Overlap IRQ" | fail | fail | pass | pass |
| "$2002 flag timing" | fail 1 | fail 1 | pass | pass |
| "Frozen OAM2 Increment" | pass | pass | fail 3 | fail 3 |

- "INC $4014" was left out in 2, 6, 10. With it the run made no progress for 27 million CPU cycles and was
  stopped. The test fails in the other three positions.
- "$2002 flag timing" takes two answers: the sprite flags go one dot before the vertical blank flag, or two. By
  their limits, 7 and 2, ratnes gives two in 3, 7, 11 and one elsewhere. Breaknes, with 4 and 2, gives
  one in 3, 7, 11 and in 4, 8, 12, and none in the other two, where it fails. So a pass in 3, 7, 11 does not
  mean that Breaknes is right there.
- 44 tests fail in all four positions: 35 of the CPU, its DMA and its sound, and 9 of the PPU, which are "PPU
  Register Open Bus", "Palette RAM Quirks", "NMI at VBlank end", "NMI disabled at VBlank", "Misaligned OAM
  behavior", "OAM Corruption", "$2004 Stress Test", "Sprites On Scanline 0" and "Misaligned OAM2 Address".
  Only the stress test was followed up.

### blargg's programs for the NMI and the vertical blank

The programs are `vbl_nmi_timing` (7) and `ppu_vbl_nmi/rom_singles` (10) of
[nes-test-roms](https://github.com/christopherpow/nes-test-roms). A number is the one that the program
gives for its first failure. The first set has no CHR ROM, and Breaknes's NROM board has no
CHR RAM: `measure.py` gives them 8 KiB of blank tiles, so the screen stays empty, and reads their text from
the PPU's memory.

| Program | 1, 5, 9 | 2, 6, 10 | 3, 7, 11 | 4, 8, 12 | ratnes |
| --- | --- | --- | --- | --- | --- |
| `1.frame_basics` | pass | pass | pass | pass | passes |
| `2.vbl_timing` | #4 | #4 | #4 | #4 | fails in 3, 7, 11 |
| `3.even_odd_frames` | #2 | #2 | #2 | #2 | fails in 3, 7, 11 |
| `4.vbl_clear_timing` | pass | pass | pass | pass | passes |
| `5.nmi_suppression` | #5 | #5 | #5 | #5 | fails in 3, 7, 11 |
| `6.nmi_disable` | #2 | #2 | #2 | #2 | fails in 3, 7, 11 |
| `7.nmi_timing` | #7 | #7 | pass | pass | fails in 3, 7, 11 |
| `01-vbl_basics` | pass | pass | pass | pass | passes |
| `02-vbl_set_time` | fail | fail | fail | fail | fails in 3, 7, 11 |
| `03-vbl_clear_time` | pass | pass | pass | pass | passes |
| `04-nmi_control` | pass | pass | pass | pass | passes |
| `05-nmi_timing` | fail | fail | pass | pass | fails in 3, 7, 11 |
| `06-suppression` | fail | fail | fail | fail | fails in 3, 7, 11 |
| `07-nmi_on_timing` | fail | fail | fail | fail | passes |
| `08-nmi_off_timing` | fail | fail | fail | fail | fails in 3, 7, 11 |
| `09-even_odd_frames` | pass | pass | pass | pass | passes |
| `10-even_odd_timing` | pass | pass | #2 | #2 | passes |

ratnes's column is that of `tests/test_clock_positions.py`, which was not run for this page. What five of
them print, by the dot, beside the table in the author's readme:

| Table | The author's | Breaknes: 1, 5, 9 and 2, 6, 10 | 3, 7, 11 and 4, 8, 12 |
| --- | --- | --- | --- |
| `05`: first line with "3" | 03 | 04 | 03 |
| `02`: lines with the flag in neither read | 04 | 03, 04 | 03, 04 |
| `06`: lines with neither flag nor NMI; with the flag and no NMI | 04; 05, 06 | 03, 04; 05 to 07 | 03, 04; 05, 06 |
| `07`: first line without an NMI | 05 | 03 | 02 |
| `08`: first line with an NMI | 07 | 05 | 04 |

The limits above account for all of these. That was worked out, not measured:

- `05` has the NMI's limit of 4 for 7. `02` has the read that keeps the flag down until 10 and not 7. `06` has
  both.
- In `07` and `08` a write to `$2000` switches the NMI on or off. Breaknes's CPU samples the line at 4, before
  that write can change it, and ratnes's at 7, after it. So in Breaknes the write counts a cycle later,
  which makes two or three dots. For `07` this takes the NMI's end to have the limit 4 as well, which was not
  measured. "NMI at VBlank end" and "NMI disabled at VBlank" of AccuracyCoin may fail for the same reason.

`10-even_odd_timing` prints 09 for 08 on its first line in 3, 7, 11 and in 4, 8, 12: rendering is switched on in
time for the missing dot on a console, and a dot too late in Breaknes. `3.even_odd_frames` fails in its first
part, in which rendering stays off, so its failure is not about that dot.

### The author's table of the four power-on states

blargg [measured on a console](https://forums.nesdev.org/viewtopic.php?p=58523#p58523) which events move by
a dot in each of the four states, relative to the start of the vertical blank flag. −1 is read here as a dot
sooner; the post doesn't say. The other rows are worked out from the limits of the two machines, with
ratnes's position 4, 8, 12 as zero.

| | NMI | Flag ends | Hit ends | Hit starts | Overflow ends | Overflow starts |
| --- | --- | --- | --- | --- | --- | --- |
| Console, first row | −1 | −1 | −1 | 0 | −1 | −1 |
| Console, second row | 0 | −1 | 0 | 0 | 0 | 0 |
| Console, third row | 0 | 0 | 0 | 0 | 0 | 0 |
| Console, fourth row | 0 | 0 | 0 | +1 | 0 | 0 |
| Breaknes, 1, 5, 9 and 2, 6, 10 | +1 | 0 | +1 | +1 | +1 | +1 |
| Breaknes, 3, 7, 11 and 4, 8, 12 | 0 | 0 | 0 | +1 | 0 | 0 |
| ratnes, 3, 7, 11 | −1 | 0 | −1 | 0 | −1 | −1 |
| ratnes, 1, 5, 9 and 4, 8, 12 | 0 | 0 | 0 | 0 | 0 | 0 |
| ratnes, 2, 6, 10 | 0 | 0 | 0 | +1 | 0 | 0 |

Two of Breaknes's positions give the fourth row, and the other two give none. ratnes's limits give the first,
third and fourth row but for the end of the vertical blank flag, where the console's first two rows have −1.
On Breaknes, `05-nmi_timing` and `03-vbl_clear_time` agree with the first two columns. No program was run for
the other four.

### "$2004 Stress Test"

The test reads `$2004` in each of a line's 341 dots and compares the bytes with a key. It fails in
Breaknes in all four positions, each time with the same 89 wrong bytes, so the reason is not a dot's
difference in when the read counts:

- The first wrong byte is that of dot 68. The key has `$FB`, the byte of OAM that is being written to
  secondary OAM. Breaknes returns `$FF`, which secondary OAM held before.
- The same goes for all 69 even dots from 68 to 204, where sprite evaluation writes: the byte returned is
  the one before the write each time. The odd dots, which read OAM, are right.
- In dots 321 to 340 the key has `$7F`, the first byte of secondary OAM, and Breaknes returns `$FF`.
- The other 252 bytes are right where they are. Among them are the sprite fetches in dots 257 to 272,
  which would show a shift by a dot. Against the key moved by a dot either way, 152 and 220 bytes are
  wrong.

That the reads line up although Breaknes's limit for `$2004` is 0 and not 3 has a reason. The test takes
its time from the clearing of the overflow flag, which Breaknes shows 3 master clocks early as well,
so the two cancel. ratnes passes the test in all four positions. Why Breaknes's buffer has the older
byte was not looked into.

## What the comparison can't show

- **Delays.** Breaknes has none, inside the chips or between them. Each step runs the CPU, the address
  decoder, the PPU, the cartridge and the memories once, in this order. What happens in one step on a
  console may be a race.
- **When the CPU takes the bus.** Breaknes takes it at PHI2's rise. Every figure for a read or the NMI
  has that in it. The column "Bus" leaves it out.
- **Copied rows of OAM.** Switching rendering off in the middle of a line can copy one row of OAM over
  another on a console ([Errata](https://www.nesdev.org/wiki/Errata#Video)). In Breaknes nothing changed
  in 1,893 switch-offs per position, which hit all 341 dots; a control write was noticed. In 1, 5, 9 and in
  2, 6, 10 no row was open at any of them, in the other two positions one was at each. Its model of OAM opens
  one row at a time, so two rows can't share the bit lines, and this says nothing about the chip.
  AccuracyCoin's "OAM Corruption" fails in Breaknes in all four positions, probably for want of that copy.
- **The rest of the CPU chip.** 35 of AccuracyCoin's tests of the CPU, its DMA and its sound fail in
  Breaknes in every position, so it is no reference there.
