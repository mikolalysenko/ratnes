# Eleven commercial comparison leads, down to the first different instruction

> **Current-main recheck ([compare-sweep.md](compare-sweep.md)).** All eleven leads were rerun
> against Mesen 2.1.1 with `--nes.autoConfigureInput=false` and equal input offset `0`:
> - **StarTropics** (MMC6): **fixed** — the 72-byte cartridge PRG-RAM open-bus failure at
>   instruction 26,474 is gone (`598/600` non-stack equal, final frame equal; only the startup NMI
>   phase split at instruction 25,351 remains).
> - **Arkanoid** (`stack_only`, `600/600`), **A Nightmare on Elm Street** (`blip_only`, `599/600`,
>   final frame equal), and **Rollerblade Racer** (`#4211`, `stack_only`, `15,308/15,308`) all
>   clear completely.
> - **Final Fantasy II** (`#4521`) and **Final Fantasy III** (`#4523`) remain soft-reset timing
>   artifacts (`rst=[4]`, `fd=4`).
> - **720 Degrees**, **Mega Man 3**, **DuckTales**, and **Marble Madness** (`#4349`) reproduce
>   the same phase-sensitive splits (`#4349` becomes `stack_only` at `power-on.alignment=2,3`).
> - **3-D WorldRunner** matched all 60,000 captured startup instructions.
> - **Super Mario Bros. `#1962` and `#3728` (warpless)** are analyzed in
>   [compare-sweep.md §2](compare-sweep.md#2-super-mario-bros-endings-15-full-runs-and-19623728-world-3-1-lag-analysis),
>   separating what `ratnes`, NESdev, and TASVideos establish (neither run finishes at the
>   default clock phase; with the GET/PUT parity and the whole-dot CPU-PPU phase, both random at
>   power-on per [DMA](https://www.nesdev.org/wiki/DMA) and
>   [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_clock_alignment),
>   now `power-on.get-first` and `power-on.dot-offset`, both runs end at `get-first 0`,
>   `dot-offset 2`; the evidence that a console reaches such a phase is the TASVideos console
>   verification, not Mesen;
>   TASVideos `Verified` records a single completion on hardware and allows retries, reset-pin
>   starts, and multicarts) from Mesen 2.1.1 probe leads (flipping only Mesen's initial GET/PUT
>   parity matches `ratnes` across all `56,782` / `56,254` traced World 3-1 instructions, and one
>   Mesen orbit completes both runs; another emulator pins nothing).
> - Separate harness finding, **fixed in sweep 3**: Mesen 2.1.1 loaded battery saves kept in its
>   user folder (on macOS it ignores `$HOME`), which reached 11 battery-backed runs (including
>   `#1834` *Wizardry III*, caught on a read from the cartridge's PRG-RAM window returning a stale
>   non-zero byte in Mesen against `$00` in `ratnes`). Every Mesen run now starts from a new,
>   empty home ([compare-sweep.md §0.1](compare-sweep.md#01-harness-changes)).

The [three-reference sweep](compare-sweep.md#5-verified-3-against-1-leads-earliest-first)
found eleven useful disagreements. All eleven original non-stack RAM diffs reproduced in
ratnes and Mesen, including the byte counts and every published address. This follow-up
compares those two machines. It did not rerun the other two references.

**The clearest hardware issue is the MMC6 read in StarTropics.** Two cases depend on
which controller Mesen plugged in, three on when input or reset was applied, and five
are sensitive to clock phase and sampling. A mismatch in a startup loop can precede
an unrelated mismatch in RAM by thousands of frames. Keep the first differing instruction
and the cause of the reported RAM difference separate.

## First split

The baseline is `e802384` with the sweep's Mesen 2.1.1 settings, before `9a17d69`
disabled automatic device selection. Frame numbers are zero-based. `f` is the Mesen
frame and `r` the **actual** ratnes comparison frame after the sweep's shift. `bytes`
excludes `$0100–$01FF`. `n` is `tracediff`'s zero-based index of the first differing
instruction record. For a read or timing drift the triggering instruction is in the
previous record. Values are ratnes / Mesen. `window` is the instruction run in frames,
starting at power-on. RAM was traced separately through each reported difference.

| Title | f / r | bytes | window | n | First split after constant-offset alignment |
|---|---:|---:|---:|---:|---|
| Arkanoid | 4 / 4 | 1 | 7 | 19,056 | load from `$2002`, `00 / 80` |
| Final Fantasy II, #4521 | 4 / 4 | 1 | 8 | 26,099 | instruction after `$4014` write, Mesen one CPU cycle earlier |
| Final Fantasy III, #4523 | 4 / 4 | 1 | 8 | 7,826 | test of `$2002`, N clear / set |
| Rollerblade Racer, #4211 | 4 / 4 | 3 | 8 | 25,543 | Mesen takes NMI one instruction earlier |
| A Nightmare on Elm Street | 5 / 5 | 5 | 8 | 16,337 | load from `$2002`, `00 / 80` |
| 720 Degrees | 8 / 8 | 5 | 10 | 52,296 | instruction after `$4014` write, Mesen one CPU cycle later |
| StarTropics | 15 / 15 | 72 | 17 | 25,351 | Mesen takes NMI one instruction earlier |
| Mega Man 3 | 18 / 18 | 1 | 20 | 53,495 | Mesen takes NMI one instruction earlier |
| DuckTales | 299 / 300 | 95 | 7 | 7,827 | load from `$2002`, `00 / 80` |
| 3-D WorldRunner | 312 / 312 | 110 | 26 | 181,626 | Mesen takes NMI one instruction earlier |
| Marble Madness, #4349 | 3,756 / 3,759 | 11 | 9 | 7,827 | load from `$2002`, `00 / 80` |

For `BIT` the following P register exposes N. There is no basis here for inferring
the entire byte from the ratnes log. In the four NMI rows ratnes enters the same
vector one instruction later. The five `$2002` instructions start at scanline 240,
dots 328 / 332 (Arkanoid and Elm Street) or 330 / 334 (the other three). These are
opcode fetch times. The register read occurs later.

## Controls and reproducibility

* Follow [the trace protocol](compare-trace.md#method) on NTSC, both pads released
  unless specified, RAM `fill:00`, ratnes alignment 0. Use the sweep's 600-frame
  input with Start at frame 300 for the seven commercial cases. For the four numbered
  cases use the corresponding archived publication inputs. Run
  `tools.compare.tracediff.runner`'s `batch-ratnes` with the windows above. Use
  `run_mesen_exec` with `with_rd=True, with_op=True`. Compare with `compare_streams`,
  `align_window=200`, `p_mask=0xCF`, `collapse_dma_stalls=True` and both interrupt
  vectors from the image. The table uses input offset zero. Repeating at the
  sweep's Mesen offsets left the first split unchanged.
* For RAM, use `tools.compare.ratnes_trace.run_trace` and
  `tools.compare.mesen_trace.run_trace` through at least `max(window, r + 4)`
  frames. Use Mesen input offsets +2 for #4523, −1 for #4211 and #4349, zero
  otherwise to reproduce the old leads. Compare each pair of 2,048-byte RAM
  samples at `r` and `f`. Recheck at equal frame numbers and equal input offsets
  before judging which emulator is ahead.
* To reproduce the old device setup with newer tools, turn on
  `nes.autoConfigureInput` in both Mesen launches. For the standard-pad control,
  turn it off and set both ports to `NesController`. Mesen's
  [console setup](https://github.com/SourMesen/Mesen2/blob/2.1.1/Core/NES/NesConsole.cpp#L152)
  can override the requested devices when the option is on.
* The baseline first opcode was at scanline 0 dot 21, CPU count 7 in ratnes and
  dot 25, count 7 in Mesen in **every** case. Below, `D/C` is an intervention at
  Mesen's first reset-vector opcode. In a temporary copy of `mesen_exec.lua`, after
  getting the first state and before recording it, set the following once. In the
  RAM script use the same change in a one-shot exec callback on the reset vector.

```lua
if total_insns == 1 then
  emu.setState({["ppu.cycle"] = D, ["cpu.cycleCount"] = C})
  s = emu.getState()
end
```

Changing the count from 7 to 8 changes CPU parity. That can affect DMA. Changing
the dot can change which side of a vblank edge a read sees. Neither intervention
is a measured physical startup state. Editing two fields cannot reconstruct a
whole power-on sequence, and the two emulators need not number a dot at the same
point in its execution. Test agreement after removing constant offsets. The
[power-up](https://www.nesdev.org/wiki/PPU_power_up_state),
[frame timing](https://www.nesdev.org/wiki/PPU_frame_timing),
[NMI](https://www.nesdev.org/wiki/NMI) and [DMA](https://www.nesdev.org/wiki/DMA)
descriptions support phase-sensitive reads, interrupt timing and 513/514-cycle OAM
transfers. They do not choose a unique emulator startup phase. No control here
justifies changing a timing constant or removing an `UNPINNED` mark.

## Which side does the evidence support?

### StarTropics

The image specifies NES 2.0 submapper 004:1. At 21/7 and 21/8 the initial NMI
disagreement goes away. At index 26,474, a load from a battery-RAM address in
`$7000–$71FF` returns high-byte open bus / `$00`. Both PCs are at 9:327 at 21/8.
The difference survives the four ratnes divider alignments and the 19/8 and 20/8
probes. The 72 RAM differences survive too.

The code writes bank select values with bit 5 set, writes `$30` to `$A001` (MMC6
RAM protect), then writes `$66` to `$8000` just before the read. Under
[MMC6](https://www.nesdev.org/wiki/MMC6) this enables the lower 512-byte bank
for reads and writes. At the baseline commit `mmc3.rt` uses the
[MMC3](https://www.nesdev.org/wiki/MMC3) bit 7 test. It therefore disables
the RAM, exposing the high operand byte on the bus. **Mesen's mapped read
is supported** for this board. Zero is contingent on RAM contents. A regression
should write a distinctive byte, exercise the two enables separately and check
the mirrors, so the test cannot pass just because the memory started at zero.

### Two different input devices

**Arkanoid.** At 21/8 the first split moves to 44,594, a load from `$4017` returning
`$40 / $50`. D4 accounts for the `$10` difference in one zero-page byte. The image specifies expansion
device `$0F`, the [NES Arkanoid Vaus](https://www.nesdev.org/wiki/NES_2.0).
At the original 25/7, disabling auto-configuration alone removes the difference
at frame 4. All eight non-stack samples agree. At 19/8 with two standard pads
the common instruction prefix is 78,177 records, ending with the ratnes stream.
[Standard controller wiring](https://www.nesdev.org/wiki/Controller_reading)
supports ratnes for the specified pads. A run with a Vaus answers a different question.

**A Nightmare on Elm Street.** At 21/8, split 41,934 is an indexed read from `$4017`
returning `$41 / $40`. After strobing `$4016` high then low, this is the ninth read
from `$4017`. The first 24 observed D0 bits in Mesen, in read order, were

| Devices | First eight | Next eight | Last eight |
|---|---|---|---|
| Auto | `00000000` | `00000000` | `00100000` |
| Standard | `00000000` | `11111111` | `11111111` |

The [Four Score](https://www.nesdev.org/wiki/Four_Score) signature explains the first
row. The [standard controller](https://www.nesdev.org/wiki/Standard_controller)
supports ratnes after bit eight. Disabling auto-configuration alone removes all five
differences at frame 5. All nine RAM samples agree, including stack. At 19/8 the
common prefix reaches the end of the ratnes trace at 73,418 instructions.

### Reset and input placement

**Final Fantasy II and III.** Both inputs request reset at frame 4. In II, a
write to `$4014` precedes the one-cycle drift. In III the first `$2002` test sees
different VBL flags. At 19/8 with equal input offsets, the streams instead split at
35,840 and 34,487, respectively. Ratnes is already fetching inside the reset vector
area at CPU count 116,745 while Mesen still executes on the stack page `$0100` in
each case. Check the reset event before blaming either mapper.

At 25/7, standard pads, zero offsets, frame 4 differs by one non-stack byte in
each case. Removing just the reset from both inputs reduces both counts to zero.
Comparing each machine with **itself** with and without reset, the first non-stack
change in ratnes is at frame 4 (one byte each). In Mesen it is at frame 6
(five and 25 bytes). `cmd_reset` in `src/pipe.rt` runs with reset asserted.
[CPU initialization](https://www.nesdev.org/wiki/CPU_power_up_state) describes
the chip. It cannot decide when a movie command reaches the reset pin.

**Settled in sweep 3** ([compare-sweep.md](compare-sweep.md), Sections 0.1 items 2 and 7, 0.3 and
0.4): both harnesses placed the reset wrongly. Mesen's script counted the extra input poll that
`Emulator::Reset` fires as a frame and reset a frame late; ratnes's `reset` held `/RST` from the
start of vblank, after the NMI had been raised, and that NMI survived the reset. With both
resetting at the start of scanline 240 (FCEUX's point for `.fm2`), *Final Fantasy III* `#4523`
has no lasting difference, and *Final Fantasy II* `#4521` matches Mesen's NES-001 run on all
but 4 frames when the reset falls where Mesen puts it, about 12 CPU cycles before scanline 240.
Which cycle of the frame a reset falls on is not in the movie, and with the PPU left running
through a reset (ratnes, and Mesen's `disablePpuReset`) it can move the reset handler's first
VBL wait by a frame.

**Rollerblade Racer.** The first Start is line 5, counting from zero. A Mesen
offset of −1 applies it at frame 4 while ratnes has not pressed it yet. Keeping
both offsets at zero removes all three differences at frame 4 and matches all
eight non-stack samples at the default timing with standard pads. The effect
persists across the tested 18/8 through 21/8 clocks. The startup NMI still
requires separate study. NESdev gives no reason to prefer a one-frame shift
in the movie, or to change MMC3 for this observation.

### Phase-sensitive cases

| Title | Controlled rerun at equal frame and input indices, two standard pads | What remains open |
|---|---|---|
| 720 Degrees | At 21/8 the `$4014` write drift disappears, leaving an NMI split at 60,909. Ratnes alignment 2 or 3 with 18/8 matches all 86,429 records and all 12 RAM samples including stack. | At ratnes alignment 0, 16/8 and 17/8 also match all 12 RAM samples but split on a `$2002` read at 32,664. RAM agreement alone misses this. Neither phase is established. |
| Mega Man 3 | At 21/7 the NMI split becomes DMA drift, at 21/8 an interrupt split at 89,729. At 19/8 all 222,867 records and 22 complete RAM samples match, including the differing zero-page byte at frame 18. | The first split changes with phase. No isolated MMC3 IRQ defect in this experiment. |
| DuckTales | At 19/8 the 61,941-record common prefix ends with the ratnes stream. All 304 same-index non-stack samples agree, 293 including stack. | The sweep used a +1 shift. Even at 19/8 that shift produces **42** differences. At baseline the same-index count was 91. Start is on frame 300. No UxROM conclusion. |
| 3-D WorldRunner | At 19/8 all 241,101 records and all 316 complete RAM samples match, including frame 312. | Delaying Start by one frame at 25/7 leaves **one** difference at 312. That is a distinct intervention. No UxROM conclusion. |
| Marble Madness | At 19/8 all 84,332 records in the nine-frame window and 3,761 of 3,763 non-stack samples agree. Only one zero-page byte differs at 1,548 and 3,142, `07 / 08`. Frame 3,756 matches. | The old comparison combines input offset −1 and RAM shift +3. Removing both alone at 25/7 leaves 842 differences at 3,756. The startup trace cannot identify the first cause of a difference thousands of frames later. |

For all five, NESdev supports a dependence on sampling phase or DMA alignment.
**The evidence does not uniquely select a machine.** The 720 Degrees control is
especially useful for checking a future phase model because both an early VBL read
and a later NMI have to line up. Preserve the measured exceptions and validate any
proposed clock change against the timing ROMs before revising the reference results.
