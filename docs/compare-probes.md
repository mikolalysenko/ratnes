# Hardware Comparison Probes: ratnes vs. Mesen 2.1.1

Each probe in [`tools/compare/probes/`](../tools/compare/probes/) builds a
self-contained iNES NROM ROM that writes a table of measured bytes to CPU RAM
starting at `$0300`, followed by the completion marker `$D0, $0D` at
`$03FE..$03FF`.

Recorded outputs for both ratnes and Mesen 2.1.1 live in
[`tests/expected/probes.json`](../tests/expected/probes.json) (checked by
[`tests/test_probes.py`](../tests/test_probes.py)). Those recorded outputs are
**not hardware truth**: when a deliberate accuracy change moves an output,
re-record with `python3 -m tools.compare.probes.runner record` and note in the
commit which probes moved and why.

> **Another emulator is not hardware.** Agreement with Mesen 2.1.1 pins nothing
> and removes no `UNPINNED` mark. Every disagreement below is a lead to settle
> against a hardware test ROM, Visual 2C02/2A03 results, or the NESdev wiki.

## Emulators run

- **ratnes** (`ratnes-dev`, unproved build on x86-64 Linux builder, after the
  AccuracyCoin work of [#18](https://github.com/mikolalysenko/ratnes/issues/18):
  146 of 147 passing in [`docs/comparison.md`](comparison.md)): default
  power-on parameters (`RamInit::Fill(0)`, `alignment = 0`, `odd_cycle = false`).
- **Mesen 2.1.1** (`--testrunner` headless Lua runner on arm64 macOS): invoked
  with `--nes.port1.type=NesController --nes.port2.type=NesController` (see
  `p11_controllers` below for why).
- **MAME**: not installed on the test machine (`mame` was absent from `PATH` and
  standard package locations), so these results are two-way (ratnes vs. Mesen
  2.1.1).

## Probes that moved after the accuracy work (#18)

| Probe | Before #18 (139/147) | After #18 (146/147) | Mesen 2.1.1 | Direction |
| --- | --- | --- | --- | --- |
| `p02_vbl_clear` | `[E0×5, E0, 00×8]` | `[E0×5, 80, 00×8]` | `[E0×5, 80, 00×8]` | **Toward Mesen (now agrees)** |
| `p04_ppumask_off` | `[00, 40×11, 00×4, 40×8]` | `[00, 40×14, 00, 40×8]` | `[00×16, 40×8]` | **Away from Mesen** (`i=12..14` flipped `00 -> 40` as `MASK_RENDER_DELAY_DOTS` moved `5 -> 2`) |

All other probes from the original 17 (`p01`, `p03`, `p04_ppumask_on`, `p05`–`p15`)
are byte-for-byte unchanged in ratnes. Three new probes (`p16_smb_sprite0_poll`,
`p17_mid_2000_nt`, `p18_io_latch_decay`) were added for behaviours listed in
[`docs/mario-coverage.md`](mario-coverage.md).

## Summary (20 probes)

| Probe | Behaviour | ratnes vs. Mesen 2.1.1 | Status / evidence |
| --- | --- | --- | --- |
| `p01_vbl_set` | `$2002` read around VBL set (`241, 1`) & NMI suppression | Agree | Pinned by `blargg:ppu_vbl_nmi` `02`, `06` & AccuracyCoin |
| `p02_vbl_clear` | `$2002` read around pre-render clear (`261, 1`) | Agree | Moved toward Mesen after #18; AccuracyCoin `$2002 Flag Timing` now passes |
| `p03_sprite0_hit` | Sprite 0 hit first visible dot (pixel 40, scanline 41) | Agree | AccuracyCoin `$2002 Flag Timing` now passes |
| `p04_ppumask_on` | Mid-line `$2001` rendering ON near sprite 0 (x=120) | **Differ** | Chip results depend on OAM copies and clock position. See the [switch-level check](#the-two-ppumask-sweeps). |
| `p04_ppumask_off` | Mid-line `$2001` rendering OFF near sprite 0 (x=120) | **Differ** | A stale pixel can hit after the next pre-render line. |
| `p05_nmi_enable_delay` | `$2000` NMI enable/disable during VBL & 1-instr delay | Agree | Pinned by `blargg:ppu_vbl_nmi` `04`, `05`, `07`, `08` |
| `p06_odd_frame` | Odd-frame skipped dot (off, on, dot-338 toggle) | Agree | Pinned by `blargg:ppu_vbl_nmi` `09`, `10` |
| `p07_frame_irq_inhibit` | `$4015.6` at step 4 with `$4017` inhibit set | Agree (parity flip) | **Settled:** matches AccuracyCoin `Frame Counter IRQ` J–M (passes in ratnes) |
| `p08_4017_parity` | `$4017` write delay on even vs. odd cycle | Agree (parity flip) | Opposite power-on APU parity; 3 vs. 4 cycles matches `4-jitter` |
| `p09_scroll_write_at` | `$2005` `fine_x` `0 -> 1` effective dot | Agree | The 2C02's netlist in all four positions (`tests/test_clock_edges.py`) |
| `p09b_scroll_write_off` | `$2005` `fine_x` `1 -> 0` effective dot | **Differ** by one of 20 steps | The same. In this position of the clocks a dot ends between M2's rise and the CPU's byte, and sees what was on the bus before |
| `p10_open_bus` | `$2002` low 5, `$4015` bit 5, unmapped addresses | Agree | Pinned by `ppu_open_bus` & AccuracyCoin `Open Bus` |
| `p11_controllers` | `$4016`/`$4017` bits 5–7 open bus & strobe | Agree | **Settled:** Mesen `--testrunner` lacked controllers; with `NesController` both return `41, 41` |
| `p12_nrom_prgram` | `$6000–$7FFF` on iNES 1.0 NROM (byte 8 = 0) | Agree | Shared iNES 1.0 convention, not NROM hardware (issue #23 finding 3) |
| `p13_len_halt_reload` | Length counter halt/reload race with half-frame | Agree (parity flip) | Cycle-exact Python model matches both at opposite `odd_cycle` |
| `p14_v_copy_delay` | 2nd `$2006` write `t -> v` copy delay | Agree | Settled by the 2C02's netlist: `tests/test_clock_edges.py` pins the dot in all four positions of the clocks |
| `p15_irq_clear_parity` | Deferred `$4015` IRQ clear on PUT vs. GET | Agree | Minimum 6502 gap exceeds 1-cycle deferral |
| `p16_smb_sprite0_poll` | SMB-style `BIT $2002; BVC`/`BVS` polls & alignment | Agree (`set_iter`, `clr_iter`) | `align` differs (`[40,00,40,40]` vs `[00,00,40,40]`) from unsynchronized `BIT; BPL` phase |
| `p17_mid_2000_nt` | Mid-rendering `$2000` nametable write near dot 257 | Agree | Exact same transition dot (`i = 2 -> 3`) |
| `p18_io_latch_decay` | PPU I/O latch decay (~0..1000 ms) | **Differ (window)** | **UNPINNED** (consoles vary; ratnes ~600 ms, Mesen ~50–100 ms) |

---

## Evidence for each difference and for issue #22

### Settled by hardware test ROM or documentation

1. **`p07_frame_irq_inhibit` — `$4015.6` with `$4017` bit 6 (inhibit) set (issue #22 finding 1)**
   - **Verdict:** Both ratnes and Mesen match real hardware (opposite initial
     APU parity only). The simplified table text on the NESdev wiki omits this
     2-cycle quirk.
   - **Hardware evidence:** AccuracyCoin `README.md` at pinned commit
     `df7b38b3cdd68c6af34c898960e18c58094d6a39`
     (<https://github.com/100thCoin/AccuracyCoin/blob/df7b38b3cdd68c6af34c898960e18c58094d6a39/README.md>),
     section `Frame Counter IRQ` (which ratnes **passes** in
     `tests/expected/accuracycoin.txt`):
     > *"I: The Frame Counter Interrupt flag should not have been set 29827 cycles after resetting the frame counter."*
     > *"J: The Frame Counter Interrupt flag should have been set 29828 cycles after resetting the frame counter, even if suppressing Frame Counter Interrupts."*
     > *"K: The Frame Counter Interrupt flag should have been set 29829 cycles after resetting the frame counter, even if suppressing Frame Counter Interrupts."*
     > *"L: The Frame Counter Interrupt flag should not have been set 29830 cycles after resetting the frame counter if suppressing Frame Counter Interrupts."*
     > *"M: Despite the Frame Counter Interrupt flag being set for those 2 CPU cycles, if suppressing Frame Counter Interrupts, an IRQ should not occur."*
   - **Reference emulator check:** Mesen 2
     [`Core/NES/APU/ApuFrameCounter.h`](https://github.com/SourMesen/Mesen2/blob/master/Core/NES/APU/ApuFrameCounter.h)
     lines 104–115 unconditionally sets `_irqFlag = true` on steps 3, 4, and 5
     (`29828`, `29829`, `29830`), only asserting IRQ when `!_inhibitIRQ`, and
     clearing `_irqFlag = false` at step 5 when `_inhibitIRQ` is true.

2. **`p11_controllers` — Reads 9 and 10 of `$4016` / `$4017`**
   - **Verdict:** **Settled in favour of ratnes.** The earlier disagreement
     (`41` vs `40`) was a Mesen test-runner configuration issue: with no
     explicit `Nes` section in `settings.json`, Mesen `--testrunner` ran with
     **no controller plugged in** (`emu.getInput(0)` was `nil`). Passing
     `--nes.port1.type=NesController --nes.port2.type=NesController` makes
     Mesen return `41, 41`, matching ratnes.
   - **Hardware evidence:**
     - NESdev wiki [`Standard_controller`](https://www.nesdev.org/wiki/Standard_controller):
       > *"After 8 bits are read, all subsequent bits will report 1 on a standard NES controller, but third party and other controllers may report other values here."*
     - AccuracyCoin `README.md` (`df7b38b3`), `Controller Clocking` (which
       ratnes **passes**):
       > *"1: Reading $4016 more than 8 times should always result in bit 0 being set to 1."*

3. **`p07` / `p08` / `p13` — 1-cycle parity flip**
   - **Verdict:** Not a bug. Real consoles power on with arbitrary APU odd/even
     phase. A cycle-exact Python model of `crates/apu/src/length.rt` +
     `frame.rt` reproduces ratnes verbatim at `odd = false` and Mesen 2.1.1
     verbatim at `odd = true` (including `p13`'s `ld1`, where the loop body's
     odd cycle count makes `odd` toggle each step and jump over the clock at
     `odd = false`).

### Remaining differences / UNPINNED behaviours

4. **`p04_ppumask_on` / `p04_ppumask_off`**. The [switch-level check](#the-two-ppumask-sweeps)
   below explains both differences. The earlier comparison used the default OAM copy setting.
   The result on a physical console is still UNPINNED.

5. **`p14_v_copy_delay` — 2nd `$2006` write `t -> v` copy delay (settled)**
   - ratnes was one dot later than Mesen 2.1.1 here, and nothing pinned either.
   - In a switch-level simulation of the 2C02, `v` takes `t` in the middle of the first dot that
     begins after the write ends, or of the next one, by the position of the clocks. That is the
     "1 to 1.5 dots after the write completes" of
     [`PPU_scrolling`](https://www.nesdev.org/wiki/PPU_scrolling). ratnes now does so in all four
     positions, and this probe, which runs in one of them, agrees with Mesen.

6. **`p18_io_latch_decay` — PPU open-bus I/O latch decay**
   - **ratnes:** decays between frame 36 (~600 ms) and frame 42 (~700 ms),
     matching `DEFAULT_LATCH_DECAY_DOTS = 3_221_590` (36.06 NTSC frames).
   - **Mesen 2.1.1:** decays between frame 3 (~50 ms) and frame 6 (~100 ms).
   - **Status:** **UNPINNED** — real consoles vary widely by chip, temperature,
     and bit (`crates/ppu/src/lib.rt:28`).

### What to fix / investigate

| Item | Evidence | Action |
| --- | --- | --- |
| `p04_ppumask_on` / `p04_ppumask_off` | The two chip netlists give the four patterns in `test_ppumask_netlist.py` | Keep the X counter running through forced blanking. Check OAM corruption on a console. |
| `p14_v_copy_delay` | Settled: verified on the 2C02's netlist | The delay now depends on the position of the clocks (`Moment`) |
| `p12_nrom_prgram` | Issue #23 finding 3: both allocate 8 KiB PRG RAM on iNES 1.0 NROM byte 8 = 0 | Decide whether to model open bus on boards with no PRG RAM (tracked in #23) |
| `p11_controllers` | Settled: Mesen needed `--nes.port1.type=NesController --nes.port2.type=NesController` | Fixed in `tools/compare/probes/runner.py` |
| `p07_frame_irq_inhibit` | Settled: AccuracyCoin `Frame Counter IRQ` J–M requires `$4015.6 = 1` on `29828–29829` | Keep current ratnes behaviour; update wiki/spec comments (tracked in #22) |

---

## Per-probe details

All arrays below are hexadecimal bytes. Every PPU sweep probe synchronizes with
blargg's `sync_vbl` routine (rendering off), anchoring `T_sync` to the earliest
dot at which `$2002` returns bit 7 = 1 so power-on CPU/PPU alignment cancels
out.

### 1. `p01_vbl_set` — `$2002` read around VBL set (`241, 1`) and NMI suppression

Docs: <https://www.nesdev.org/wiki/PPU_frame_timing>, <https://www.nesdev.org/wiki/NMI>

```text
2002  ratnes: [00,00,00,00,00,80,80,80,80,80,80,80,80,80]
2002  mesen : [00,00,00,00,00,80,80,80,80,80,80,80,80,80]
nmi   ratnes: [01,01,01,01,00,00,00,01,01,01,01,01,01,01]
nmi   mesen : [01,01,01,01,00,00,00,01,01,01,01,01,01,01]
```

### PPUDATA at the first nametable fetch

Run [`crossing`](../tests/test_ppu_crossing.py) for addresses `$2185`,
`$23FF`, `$3F1F`, `$1FFF`, `$2000`, and `$3EEF`, steps 1 and 32, reads
and writes, on cycles 1704 through 1715. The program turns rendering off,
saves the accumulator and five `$2007` reads, rewinds the address and
saves three more. The [boot program](../tests/test_clock_edges.py) fills
the memories first. These are cycles from the jump into the probe.

The coupled 2A03/2C02 simulation and ratnes agree on all nine bytes for
all 288 programs in each of four clock positions. Mesen 2.1.1 with the
NTSC zero-RAM setup and both sprite options off or both on gave the
same results in the two runs. For 46 reads and 23 writes its nine bytes
differed from all four positions. For 20 reads and four writes the
result never appeared in any position at **any of the twelve cycles**
for the same address, step and operation. Three examples with step 1
are pinned in `test_first_tile`.

| Operation | Cycle | 2A03/2C02 position 2 | Mesen 2.1.1 |
| --- | ---: | --- | --- |
| Read at `$2185` | 1715 | `00 F9 CE B8 59 A2 09 86 62` | `00 20 CE B8 59 A2 09 86 62` |
| Read at `$23FF` | 1714 | `00 84 10 58 8C F0 D8 26 2C` | `00 26 10 58 8C F0 D8 26 2C` |
| Write `$BF` at `$23FF` | 1714 | `BF 00 10 58 8C F0 D8 26 2C` | `BF 00 10 58 8C F0 D8 FF 2C` |

The first two disagree on the read buffer, the last on the byte left
in CIRAM. A console test with known clock alignment and memory speed
would help distinguish the physical behaviour from bus delay and
boot timing assumptions in either model.

### Consecutive writes during the first two background tiles

Prime the read buffer from CHR with `00`, `07`, `1F`, `3F` or `FF`.
Run [`transfer`](../tests/test_ppu_attribute_bus.py) with `INC $2007`,
`v = $23FD`, and cycles 1705 through 1720. Compare the accumulator
and the next four reads of `$2007` after turning rendering off. Each
cycle and buffer has four 2A03/2C02 positions. The first five bytes
in Mesen 2.1.1 were the same with the two sprite options on or off,
using NTSC and zero RAM. In 55 of 80 programs those bytes differed
from all four simulated positions at the selected cycle. In 25 they
differed at all 16 cycles for the same starting buffer. Those five
cycles were 1712, 1713, 1715, 1716 and 1720 for every buffer.

For example, at cycle 1708 the switch simulation in position 0 gave
`BF 33 00 65 00` with buffer `00` and `BF 33 CA 00 00` with buffer
`07`. Mesen reported `BF 33 2C 79 65` for both. This specific row
can also arise on the switches at an earlier cycle. The tests check
the separate [scroll feedback](semantics-ppu.md) hypothesis with
`--attribute-feedback on`. The comparison does not determine
the response of a real console.

### 2. `p02_vbl_clear` — `$2002` read around pre-render clear (`261, 1`)

Docs: <https://www.nesdev.org/wiki/PPU_frame_timing>

```text
2002  before: [E0,E0,E0,E0,E0,E0,00,00,00,00,00,00,00,00]
2002  ratnes: [E0,E0,E0,E0,E0,80,00,00,00,00,00,00,00,00]
2002  mesen : [E0,E0,E0,E0,E0,80,00,00,00,00,00,00,00,00]
```

**Moved toward Mesen (now agrees).** After #18 added the 1-dot pipeline and
`lines_at` sampling of sprite 0 hit and sprite overflow in `$2002` reads
(`crates/nes/src/lib.rt:249-256`, `crates/ppu/src/lib.rt:270-277`), S0 and OVF
clear one dot before VBL, matching Mesen 2.1.1 and AccuracyCoin `$2002 Flag
Timing`.

### 3. `p03_sprite0_hit` — Sprite 0 hit first visible dot

Docs: <https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits>

```text
2002  ratnes: [1E,1E,1E,1E,1E,1E,1E,1E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E]
2002  mesen : [1E,1E,1E,1E,1E,1E,1E,1E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E]
```

### 4. `p04_ppumask_on` / `p04_ppumask_off` — Mid-line `$2001` rendering delay

Docs: <https://www.nesdev.org/wiki/PPU_registers#PPUMASK>

```text
on  2002  ratnes: [5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E]
on  2002  mesen : [5E,5E,5E,5E,5E,5E,5E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E]

off 2002  before: [00,40,40,40,40,40,40,40,40,40,40,40,00,00,00,00,40,40,40,40,40,40,40,40]
off 2002  then  : [00,40,40,40,40,40,40,40,40,40,40,40,40,40,40,00,40,40,40,40,40,40,40,40]
off 2002  ratnes: [00,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40,40]
off 2002  mesen : [00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,40,40,40,40,40,40,40,40]
```

#### The two PPUMASK sweeps

[`test_ppumask_netlist.py`](../tests/test_ppumask_netlist.py) runs these same two
programs with `--oam-addr-copies on`, as for the 2C02G in the
[Visual 2C02 netlist](https://www.nesdev.org/wiki/Visual_2C02).
Each program keeps OAM through the sweep. The 24 bytes of `$2002` are
written to `$0300-$0317`, followed by a completion marker elsewhere.
The two columns of output below come from running the CPU and PPU
netlists together. They include the low bits of the PPU I/O latch.

| Clock position | Extra reset clocks, CPU and PPU | Switch off | Switch back on |
| --- | --- | --- | --- |
| 0 | 1, 0 | 00, 40 × 23 | 5E, 1E × 23 |
| 1 | 0, 0 | 00, 40 × 23 | 5E, 1E × 23 |
| 2 | 7, 0 | 00, 40 × 14, 00, 40 × 8 | 5E × 24 |
| 3 | 10, 0 | 00, 40 × 14, 00, 40 × 8 | 5E × 24 |

The positions are the quarters of a dot in [`test_clock_edges.py`](../tests/test_clock_edges.py).
These programs synchronize to vblank themselves. The simulator applied
96 CPU and 4 PPU master clocks of reset before the extra clocks shown,
after initializing the dividers. At M2's falling edge, 7, 1, 3 and 5
half-master-clocks have elapsed since the horizontal counter changed,
respectively. This is measured from the nodes, cross-checked against
the four saved states used to simulate the register tests. Adding two
clocks while the PPU is held in reset does not move that edge.
The PPU bus memory and the CPU lines
at the PPU each have six half-master-clocks of delay (about 140 ns).
Writes to `$2006` end one half-clock later still. The simulator uses
delayed OAM row and column selection as in the [chip tests](../tools/hwtests/README.md).
The following observations are in position 0, with the horizontal count
of the chip at the falling edge of M2 except where a flag itself changes.

- **Switch off**. At line 41 dot 124, slot 0 has reached X = 0
  (`spr0_p0` through `spr0_p7`), its low shifter still contains the
  pixel (inverted `spr0_/l0` through `spr0_/l7`, read as $01), and
  `spr0_hit` (6776) is clear. The shifter still has that bit at line 1
  dot 49 of the next frame. The flag rises at line 1 dot 52 as drawing
  resumes. This explains a hit well before the sprite's normal line.
- **Switch back on**. On line 41 the X counter goes from $65 at dot 19
  to $14 at dot 100 to $00 at dot 121. The same shifter reads $01 at
  all three samples. The first hit is at dot 122. In the following
  iteration at dot 122, `bg_pixel_opaque` (1458) and
  `spr_slot_0_opaque` (8706) are both high, but
  `sprite_0_on_cur_scanline` (5834) is low. The first slot no longer
  represents sprite 0. During a later evaluation, OAM address $00 gives
  Y = $FF and $18 gives the original sprite's $28, $08, $00, $78.
  See [OAM corruption](https://www.nesdev.org/wiki/Errata#Video) and
  [sprite evaluation](https://www.nesdev.org/wiki/PPU_sprite_evaluation).

Neither pattern printed by Mesen 2.1.1 above matches any of the four
positions. The test pins this digital simulation. Which OAM rows a
physical console copies, including the effect of charge sharing, remains
UNPINNED. The setting therefore stays optional.

#### Restarting during sprite fetches

For each of the 50 [restart programs](../tests/test_ppu_hit_gate.py),
I compared the first sample with $2002 D6 high, counting from sample
zero. The two tables in that test are from the coupled 2A03 and 2C02G
simulation. Ratnes matches all four phases with row copies on.

Mesen 2.1.1 ran the same images in its headless test runner. I used
the NTSC, zero-RAM, NES-001 [settings](../tools/compare/mesen_trace.py)
with a fresh portable home for every run. I ran each program twice,
first with both `enablePpuOamRowCorruption` and `enablePpuSpriteEvalBug`
off, then with both on. These four results differed from every phase
in both runs. A dash means no hit in 18 samples.

| Line | Cycle at final $2001 store | Netlist positions 0, 1, 2, 3 | Mesen 2.1.1 |
| --- | ---: | --- | ---: |
| 1 | 2046 | –, –, –, – | 15 |
| 2 | 2131 | –, 0, –, – | 4 |
| 2 | 2134 | –, 0, –, – | 4 |
| 2 | 2135 | –, –, –, – | 4 |

The late transfer between [the two sprite-zero latches](semantics-ppu.md#sprite-zero-identity-when-rendering-resumes)
is visible on internal nodes. No console measurement is available for
these programs. The comparison includes differences in boot timing
and OAM behaviour between the machines.

#### Reading secondary OAM after a stop

I ran [these programs](../tests/test_ppu_secondary_gate.py) in the
same two Mesen configurations. Store zero in `$2001` at each cycle
from 1843 through 1914, resume with `$18` at cycle 1929 or 1933, and
read `$2004`, `$2002`, `$2004`, `$2002`. Save each byte to CPU RAM
before the next read. The two Mesen configurations agreed throughout.
For 4 of 72 stops at the first resume time and 25 of 72 at the second,
the four bytes differed from all four clock positions of the coupled
simulation. Examples below give the first two bytes in hex. The last
two were `FF 1F` in each of these examples.

| Stop | Resume | Position 0 | 1 | 2 | 3 | Mesen 2.1.1 |
| ---: | ---: | --- | --- | --- | --- | --- |
| 1911 | 1929 | E3 03 | E0 00 | E0 00 | 00 03 | FF 1F |
| 1912 | 1929 | 39 19 | 00 00 | 00 00 | 39 00 | FF 1F |
| 1859 | 1933 | FF 1F | FF 1F | FF 1F | FF 1F | 77 17 |
| 1860 | 1933 | FF 1F | FF 1F | FF 1F | FF 1F | 82 02 |

The low bits of the status read can reflect a later OAM bus value in
position 3. The [write pulse](semantics-ppu.md#the-last-write-to-secondary-oam)
also depends on clock position. These are end-to-end comparisons.
They do not isolate a cause in Mesen. Physical readings are outstanding.

#### A CPU write near the end of OAM evaluation

The [105 OAM carry programs](../tests/test_ppu_write_carry.py) use
the same sequence of four reads, here following a write to `$2004` with
rendering still enabled. I used the same two Mesen settings above.
Mesen 2.1.1 gave identical results with both settings. In 98 cases
the four bytes differed from all simulated positions. Looking at only
the two `$2004` bytes, 40 pairs still differed from every position.
For example, leave `$2003` alone and store `$13` at cycle 1885. Mesen
read `5C 08` from `$2004`. The netlists gave `08 F0`, `08 F0`,
`89 14`, and `C8 F0` respectively.

With `--oam-carry ideal`, ratnes matched the four reads in all 420 runs.
The [delay-aware simulator](../tools/hwtests/README.md) gives six different
sets of reads. Ratnes with its default `--oam-carry delayed` matched
that second sweep in all 420 runs. Comparing the 256
primary and 32 secondary bytes at a common time in sprite fetch
(1921 CPU cycles after the boot program) also gave equal results in
the ideal-switch setting.
The test pins the CPU reads. The internal memories were checked
separately. UNPINNED on physical hardware.

### 5. `p05_nmi_enable_delay` — `$2000` NMI enable/disable and 1-instruction delay

Docs: <https://www.nesdev.org/wiki/NMI>

```text
delay   ratnes: [01,01,01,01,01,02]
delay   mesen : [01,01,01,01,01,02]
on_pre  ratnes: [01,01,01,01,01,01,01,01,01,01,01,00,00,00]
on_pre  mesen : [01,01,01,01,01,01,01,01,01,01,01,00,00,00]
off_vbl ratnes: [00,00,00,00,00,00,00,00,00,00,01,01,01,01]
off_vbl mesen : [00,00,00,00,00,00,00,00,00,00,01,01,01,01]
```

### 6. `p06_odd_frame` — Odd-frame skipped dot

Docs: <https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames>

```text
off_12f  ratnes: [00,00,00,00,80,80,80,80]
off_12f  mesen : [00,00,00,00,80,80,80,80]
on_12f   ratnes: [00,00,80,80,80,80,80,80]
on_12f   mesen : [00,00,80,80,80,80,80,80]
d338_on  ratnes: [80,80,80,80,80,00,00,00,00,00,00,00]
d338_on  mesen : [80,80,80,80,80,00,00,00,00,00,00,00]
d338_off ratnes: [00,00,00,00,00,80,80,80,80,80,80,80]
d338_off mesen : [00,00,00,00,00,80,80,80,80,80,80,80]
```

### 7. `p07_frame_irq_inhibit` — Frame counter `$4015.6` with inhibit bit set

Docs: <https://www.nesdev.org/wiki/APU_Frame_Counter> (issue #22 finding 1)

```text
inh_A  ratnes: [00,00,00,00,40,40,00,00,00,00,00,00]
inh_A  mesen : [00,00,00,40,40,00,00,00,00,00,00,00]
inh_B  ratnes: [00,00,00,40,40,00,00,00,00,00,00,00]
inh_B  mesen : [00,00,00,00,40,40,00,00,00,00,00,00]
en_A   ratnes: [00,00,00,00,40,40,40,40,40,40,40,40]
en_A   mesen : [00,00,00,40,40,40,40,40,40,40,40,40]
irq    ratnes: [00,00,01]
irq    mesen : [00,00,01]
```

### 8. `p08_4017_parity` — `$4017` write delay on even vs. odd CPU cycle

Docs: <https://www.nesdev.org/wiki/APU_Frame_Counter>

```text
imm_A  ratnes: [00,00,00,00]
imm_A  mesen : [00,00,00,00]
imm_B  ratnes: [00,00,00,00]
imm_B  mesen : [00,00,00,00]
hf_A   ratnes: [01,01,01,00,00,00,00,00]
hf_A   mesen : [01,01,00,00,00,00,00,00]
hf_B   ratnes: [01,01,00,00,00,00,00,00]
hf_B   mesen : [01,01,01,00,00,00,00,00]
```

### 9. `p09_scroll_write_at` / `p09b_scroll_write_off` — `$2005` `fine_x` effective dot

Docs: <https://www.nesdev.org/wiki/PPU_scrolling>

```text
p09  hit  ratnes: [40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00]
p09  hit  mesen : [40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00]
p09b hit  ratnes: [00,00,00,00,00,00,00,00,00,00,00,40,40,40,40,40,40,40,40,40]
p09b hit  mesen : [00,00,00,00,00,00,00,00,00,00,40,40,40,40,40,40,40,40,40,40]
```

### 10. `p10_open_bus` — Open bus

Docs: <https://www.nesdev.org/wiki/Open_bus_behavior>

```text
res  ratnes: [1A,5A,00,1F,00,20,00,20,50,40,4F,4F,57,1F,20,00]
res  mesen : [1A,5A,00,1F,00,20,00,20,50,40,4F,4F,57,1F,20,00]
```

### 11. `p11_controllers` — `$4016` / `$4017` open bus and strobe

Docs: <https://www.nesdev.org/wiki/Standard_controller>,
<https://www.nesdev.org/wiki/Open_bus_behavior>

```text
bus    ratnes: [40,40,E0,E0,A0,40,00,00]
bus    mesen : [40,40,E0,E0,A0,40,00,00]
p1     ratnes: [40,40,40,40,40,40,40,40,41,41]
p1     mesen : [40,40,40,40,40,40,40,40,41,41]
p2     ratnes: [40,40,40,40,40,40,40,40,41,41]
p2     mesen : [40,40,40,40,40,40,40,40,41,41]
strb1  ratnes: [40,40,40,40]
strb1  mesen : [40,40,40,40]
```

Now agrees identically once Mesen 2.1.1 is invoked with
`--nes.port1.type=NesController --nes.port2.type=NesController`.

### 12. `p12_nrom_prgram` — PRG RAM on iNES 1.0 NROM with no RAM declared

Docs: <https://www.nesdev.org/wiki/NROM>, <https://www.nesdev.org/wiki/INES>
(issue #23 finding 3)

```text
res  ratnes: [00,A5,5A,00,3C,A5]
res  mesen : [00,A5,5A,00,3C,A5]
```

### 13. `p13_len_halt_reload` — Length counter halt/reload races

Docs: <https://www.nesdev.org/wiki/APU_Length_Counter>

```text
ld0  ratnes: [01,01,01,03,03,03,03,03]
ld0  mesen : [01,01,03,03,03,03,03,03]
ld1  ratnes: [01,01,01,01,01,01,01,01]
ld1  mesen : [01,01,00,00,01,01,01,01]
h1   ratnes: [01,01,01,00,00,00,00,00]
h1   mesen : [01,01,00,00,00,00,00,00]
h0   ratnes: [00,00,00,01,01,01,01,01]
h0   mesen : [00,00,01,01,01,01,01,01]
```

### 14. `p14_v_copy_delay` — Second `$2006` write `t -> v` copy delay

Docs: <https://www.nesdev.org/wiki/PPU_scrolling#Register_controls>

```text
hit  ratnes: [40,40,40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00,00,00]
hit  mesen : [40,40,40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00,00,00]
```

### 15. `p15_irq_clear_parity` — Deferred `$4015` IRQ flag clear

Docs: <https://www.nesdev.org/wiki/APU_Frame_Counter>

```text
rd_A   ratnes: [40,00,00,00]
rd_A   mesen : [40,00,00,00]
rd_B   ratnes: [40,00,00,00]
rd_B   mesen : [40,00,00,00]
cli_A  ratnes: [01,01,01,01]
cli_A  mesen : [01,01,01,01]
cli_B  ratnes: [01,01,01,01]
cli_B  mesen : [01,01,01,01]
```

### 16. `p16_smb_sprite0_poll` — SMB-style sprite 0 split polling loop

Docs: <https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits>,
<https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS>

Uses a single opaque pixel sprite 0 at `(x=24, y=31)` over opaque BG row 3
(enabled at scanline 1 dot 0 with `v = 0`). Synchronizes once via `sync_vbl`,
then steps with exact 3-frame (`89,342` CPU cycle) strides and a page-aligned
9-cycle poll loop padded to constant cycle length:
- `set_iter`: iterations of `INY; BIT $2002; BVC` waiting for sprite 0 hit
  across starting cycle offsets `0..8`.
- `clr_iter`: iterations of `INY; BIT $2002; BVS` waiting for pre-render clear
  across starting cycle offsets `0..6`.
- `align`: 4 consecutive 1-cycle `$2002 & $40` reads after an unsynchronized
  `BIT $2002; BPL` VBL wait (without `sync_vbl`).

```text
set_iter  ratnes (a=0..3): [06,06,05,05,05,05,05,05,05]
set_iter  mesen          : [06,06,05,05,05,05,05,05,05]
clr_iter  ratnes (a=0..3): [06,05,05,05,05,05,05]
clr_iter  mesen          : [06,05,05,05,05,05,05]
align     ratnes (a=0..3): [40,00,40,40]
align     mesen          : [00,00,40,40]
```

**Reading:** Both synchronized polling loops (`set_iter`, `clr_iter`) match
Mesen 2.1.1 identically and stay identical across ratnes alignments `0–3`
(because `sync_vbl` anchors to `T_sync`). `align` differs on `i = 0` (`40` vs
`00`) because its preceding `BIT $2002; BPL` loop only aligns within 7 cycles.

### 17. `p17_mid_2000_nt` — Mid-rendering `$2000` nametable select near dot 257

Docs: <https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline>

Vertical mirroring (`flags6 = 1`): NT0 (`$2000`) is transparent, NT1 (`$2400`)
has solid opaque tile 1 on row 5. Sprite 0 is at `(x=16, y=41)`. Sweeps
`STA $2000 = $01` one PPU dot at a time across 20 dots near scanline 40 dot
257 and records `$2002 & $40` after scanline 41 pixel 16.

```text
hit  ratnes: [40,40,40,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00]
hit  mesen : [40,40,40,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00]
```

**Reading:** Agree on the exact dot (`i = 2 -> 3`).

### 18. `p18_io_latch_decay` — PPU I/O latch decay (~0..1000 ms)

Docs: <https://www.nesdev.org/wiki/PPU_registers>

Writes `$FF` to `$2003`, then reads write-only `$2000` at cumulative frame
marks `0, 3, 6, 10, 14, 18, 24, 30, 36, 42, 60`.

```text
latch  ratnes: [FF,FF,FF,FF,FF,FF,FF,FF,FF,00,00]
latch  mesen : [FF,FF,00,00,00,00,00,00,00,00,00]
```

**Reading:** Both decay to `00` with no refresh; ratnes decays between frame
36 and 42 (`DEFAULT_LATCH_DECAY_DOTS = 3_221_590`, ~600 ms) while Mesen 2.1.1
decays between frame 3 and 6 (~50–100 ms). **UNPINNED:** real consoles vary
widely with temperature and chip revision.
