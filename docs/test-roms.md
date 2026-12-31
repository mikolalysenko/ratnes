# Hardware test ROMs

This page records how every ROM in `nes-test-roms` (290 `.nes` files) plus
`AccuracyCoin` (147 sub-tests) reports its result, how ratnes checks it, and
where ratnes currently stands. The ratcheted expectation files under
`tests/expected/` are asserted by `tests/test_blargg.py`, `tests/test_host.py`,
`tests/test_accuracycoin.py`, `tests/test_suites.py`, `tests/test_suites_audio.py` and `tests/test_suites_dma.py`.

## Benchmark credits

- **[AccuracyCoin](https://github.com/100thCoin/AccuracyCoin)** is by Chris Siebert
  ([100thCoin](https://github.com/100thCoin)), who also wrote
  [NES-INC2007Alignment](https://github.com/100thCoin/NES-INC2007Alignment).
  The 147 results here are for [`df7b38b3`](https://github.com/100thCoin/AccuracyCoin/tree/df7b38b3cdd68c6af34c898960e18c58094d6a39)
  ([license at that revision](https://github.com/100thCoin/AccuracyCoin/blob/df7b38b3cdd68c6af34c898960e18c58094d6a39/LICENSE)).
- Thomas Harte and the [SingleStepTests contributors](https://github.com/SingleStepTests/65x02)
  supplied the `nes6502` bus traces. Kevin Horton wrote
  [`nestest`](https://github.com/christopherpow/nes-test-roms/blob/95d8f621ae55cee0d09b91519a8989ae0e64753b/other/nestest.txt).
- [`nes-test-roms`](https://github.com/christopherpow/nes-test-roms) collects work by many authors.
  Shay Green (blargg) wrote the [PPU VBL/NMI tests](https://github.com/christopherpow/nes-test-roms/blob/95d8f621ae55cee0d09b91519a8989ae0e64753b/ppu_vbl_nmi/readme.txt)
  and the [palette demo](https://forums.nesdev.org/viewtopic.php?t=1209), among others.
  The `blargg.txt` group identifies a reporting protocol, so authorship varies within it.
- The [TASVideos NESAccuracyTests list](https://tasvideos.org/EmulatorResources/NESAccuracyTests)
  defines the 156 entries in the [comparison](comparison.md). These overlap the collection above.
- Damian Yerrick (pinobatch) wrote [Holy Mapperel](https://github.com/pinobatch/holy-mapperel).
  Heemin’s [Famicom-Tests](https://github.com/HeeminTV/Famicom-Tests) include `saxtest`.
  Chris Teague published the [Tengen RAMBO-1 tests](https://github.com/teaguecl/nes_tengen_rambo1_research).
- See [test programs of many authors](#test-programs-of-many-authors) for the other suites,
  original NESdev posts and console measurements. If a credit is missing, please
  [send us the program name and original source](https://github.com/mikolalysenko/ratnes/issues/new).

## Overall summary

| Source | Total | Pass | Fail | Unsupported / Unreadable | Unjudged (with reason) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `tests/expected/blargg.txt` (`$6000` RAM protocol) | 115 | 114 | 0 | 1 | 0 |
| `tests/expected/onscreen.txt` (`--screen` text) | 72 | 72 | 0 | 0 | 0 |
| `tests/expected/pictures.txt` (`--png` / `--hash` rule) | 15 | 15 | 0 | 0 | 0 |
| `tests/expected/audio.txt` (`--wav` rule) | 5 | 5 | 0 | 0 | 0 |
| `tests/expected/screen.txt` (unjudged entries) | 83 | 0 | 0 | 0 | 83 |
| **nes-test-roms total** | **290** | **206** | **0** | **1** | **83** |
| `tests/expected/accuracycoin.txt` (separate ROM) | 147 | 147 | 0 | 0 | 0 |
| `tests/expected/holy_mapperel.txt` (`holy-mapperel` v0.02) | 40 | 40 | 0 | 0 | 0 |
| `tests/expected/famicom_tests.txt` (`Famicom-Tests/saxtest`) | 1 | 1 | 0 | 0 | 0 |
| `tests/expected/demos.txt` (`full_nes_palette`) | 1 | 1 | 0 | 0 | 0 |
| `tests/expected/suites.txt` (programs of many authors, see [below](#test-programs-of-many-authors)) | 111 | 90 | 0 | 0 | 21 |
| `tests/expected/suites_audio.txt` (their tests of sound) | 24 | 15 | 0 | 0 | 9 |
| `tests/expected/suites_dma.txt` (their tests of the DMC's transfers) | 7 | 6 | 0 | 0 | 1 |
| `tools/hwtests` (made here from the chips, see [below](#test-roms-from-the-chips-themselves)) | 4,096 | 4,094 | 2 | 0 | 0 |

The `$6000` protocol is the one that blargg's readme files describe: a signature at `$6001`, a status at
`$6000` and a text at `$6004`. `ratnes run --blargg` looks at them at the end of each frame, and in a frame
that ends with another status or signature, at each cycle. So a result, a timeout and the reset that a
program asks for come in the cycle in which they are due, but a status that comes and goes again within one
frame is not seen. A program that has ended leaves its result there, and one that asks for a reset waits
for it.

Note: `tests/expected/screen.txt` lists every ROM that never reports in memory, 175 of them.
The 92 that `onscreen.txt`, `pictures.txt` or `audio.txt` judges are bare paths there; the 83 that nothing
judges each carry a reason after a tab. `tools/matrix.sh` rewrites the file and keeps the
reasons.

## Findings from previously unjudged ROMs

Of the 104 ROMs that previously had no verdict recorded:

- **13** moved to `tests/expected/onscreen.txt` (all 13 now pass).
- **15** moved to `tests/expected/pictures.txt` and **5** to `tests/expected/audio.txt` (all 20 now pass).
- **83** remain in `tests/expected/screen.txt` with a comment explaining why
  they are not automatically judged (unsupported board variant, peripheral
  required, audio waveform/ear test, interactive utility/game, undocumented
  visual demo, or awaiting a `tests/screen_pictures.py` check).

### Emulator findings

1. **`nmi_sync/demo_pal.nes`** (`pictures.txt`; **now passes** — fixed in `crates/nes/src/clock.rt`):
   - `demo_pal.nes` carries an untagged iNES 1.0 header (region bit 0 / NTSC)
     but targets PAL (`init_nmi_sync_pal` in `demo_pal.s`). Run with `--region pal`.
   - Per `nmi_sync/readme.txt` and `demo_pal.s`, the upper reference sprite line
     at `y=119` starts at `x=82` ("the farthest left it can ever be after
     reset") and the lower reference line at `y=123` starts at `x=84` ("the
     farthest right it can be"). The monochrome-mode line at `y=121` (loop delay
     `N = 13010` cycles; `(13010 * 16 - 1444) / 5 = 41343.2`, i.e., `y=121, x=82`)
     must start within `x=82..84`.
   - Previously, the unpinned PAL placeholder `write_at: 9` (`write_at - read_at = 2`)
     drew odd frames at `x=81` (1 px left of reference). Updating PAL `write_at` to `14`
     (matching the RP2A07 19/32 M2 duty cycle on 16 master clocks, `write_at - read_at = 7`,
     with NTSC untouched) placed `y=121` at `x=84` on even frames (120, 122) and `x=82`
     on odd frames (121, 123). Since then the vertical blank flag and the picture have instants of
     their own (`flag_at`, `byte_at`; [pinning.md](pinning.md#pal-and-the-dendy)).
   - Judged by `check_nmi_sync_pal` in `tests/screen_pictures.py` (`--region pal`),
     pinned synthetically by `tests/test_region_timing.py::test_pal_and_ntsc_ppumask_write_instant_dot`,
     and pinned at `{120: 84, 121: 82, 122: 84, 123: 82}` in `tests/test_host.py`.

2. **`dmc_dma_during_read4/double_2007_read.nes`** (`onscreen.txt`; **now passes**):
   - Previously produced `D84F6815`; now matches one of the documented CRCs
     (`85CFD627`, `F018C287`, `440EF923`, or `E52F41A5`) in `source/double_2007_read.s`.

3. **`nmi_sync/demo_ntsc.nes`** (`pictures.txt`; **now passes**):
   - Previously shifted 2–3 dots right of the `x=80` reference lines; `y=121`
     now aligns within `x=80..81` on frames 120–123.

4. **`scanline/scanline.nes` and `scanline-a1/scanline.nes`** (`pictures.txt`; **now pass**):
   - `scanline/scanline.asm` writes "Stars Below Denote Errors" over `x=192..255, y=48..239`. In one
     frame of four its NMI comes 11 dots later than in the others, and a write to `$2001` then
     switches the background off a few pixels into the first star. The author gives no recording of a
     console. With the pixel's way through the chip read from the 2C02's netlist
     (`crates/ppu/src/pixel.rt`), those pixels show in ratnes as they do on the simulated chips, and
     `check_scanline` in `tests/screen_pictures.py` asks for exactly them.

5. **`MMC1_A12/mmc1_a12.nes`** (`pictures.txt`; **now passes** — fixed in `crates/cart`):
   - Per `MMC1_A12/mmc1_a12.asm`, sprite 0 at `Y=$85` triggers `DisplayTestBar`, which writes
     `TestConst` (`$9f`) to `$6000`, sets MMC1 reg 2 = `$10` (SNROM CHR bank 1 bit 4 disables
     PRG-RAM when PPU A12=1), enables grayscale (`$2001=$1f`), waits `Delay` (initial `16`)
     scanlines where `$6000 != $9f`, and disables grayscale. `crates/cart/src/board/mmc1.rt`
     and `crates/cart/src/lib.rt` now track PPU A12 via `Cart::ppu_addr` and gate SNROM PRG-RAM
     on CHR A16 (bit 4 of the active CHR bank register), pinned synthetically by
     `tests/test_board_mmc1.py::test_snrom_chr_a16_wram_disable`.

6. **`nrom368/fail368.nes`** (`pictures.txt`; **pass**):
   - Disassembly of `nrom368/fail368.nes` (`$FE01..$FF63`) shows it verifies 2 KiB RAM, then
     checks `(*(page<<8) + page) & $FF == 0` for pages `$40..$FE` starting at `$2180` (row 12,
     col 0). On a 32 KiB NROM-256 image, pages `$40..$47` are 8 white `$3F` (`HZ`) tiles,
     `$48..$7F` are 56 red `$3D` (`X`) tiles, and `$80..$FE` are 127 white `$3C` (check) tiles.
     Both `--screen` and rendered PNG tile colors match exactly.

7. **`scrolltest/scroll.nes`** (`pictures.txt`; **pass with `--ppu-warmup off`**, cold-boot default hangs):
   - Per `scrolltest/scroll.s` & `scrtest.pal`/`scrtest.chr` (BG palette 0 = `$0D, $1D, $00, $20`,
     where `$0D` and `$1D` are both RGB black), on NTSC this draws a split-screen MMC1 scrolling
     demo (`y=0..191` scrolling left on `Right` with left-8px clip ON, split at `y=192`,
     `paneltext2` row 1 spanning `y=201..208` with first non-black RGB row at `y=202`, left-8px
     clip OFF in `x=5..7`, stationary bottom panel `y=193..239`).
   - `scroll.s:75-78, 1140-1144` (written in 2000/2004, before the 2008 warm-up lockout
     discovery) calls `setupppu` (`sta $2000` with `$80`) ~18 CPU cycles after reset with no
     `$2002` warm-up wait and relies on that first write landing. Per
     `https://www.nesdev.org/wiki/PPU_power_up_state`, every standard 2C02/2C07 PPU ignores
     `$2000` until pre-render dot 1 (~29,658 cycles), so a cold-booted NES-001 (`--ppu-warmup on`,
     ratnes default) genuinely hangs on a solid screen; an original Famicom (RC-delayed CPU `/RST`)
     and the menu of a flash cartridge start with a PPU that is past it (`--ppu-warmup off`), under which
     `scroll.nes` passes. Both parameter verdicts are tested in `tests/test_host.py`.

### Previously failing ROMs (now passing)

- `blargg_ppu_tests_2005.09.15b/power_up_palette.nes` now passes under `--power-on-palette blargg-nes` (the initial palette is a console-dependent [chance parameter](nondeterminism.md)).

### MMC3-family revision selection

All five ROMs across `mmc3_irq_tests`, `mmc3_test`, and `mmc3_test_2` have plain
iNES 1.0 mapper 4 headers (no NES 2.0 submapper). The runners
(`tests/blargg_matrix.py` and `tests/host_screen.py`) pass `--board-revision`
for the three ROMs that specifically target the alternate zero-reload IRQ
behaviour (Sharp MMC3A / NEC MMC3; NES 2.0 submapper 4):

| ROM | `--board-revision` | Why |
| --- | --- | --- |
| `mmc3_test/6-MMC6.nes` | `alt` | Despite its filename (renamed to `6-MMC3_alt.nes` in `mmc3_test_2`), it tests only the alternate zero-reload IRQ behaviour (no IRQ on natural `0 → 0` reload), not MMC6 RAM protection. |
| `mmc3_test_2/rom_singles/6-MMC3_alt.nes` | `alt` | Explicitly tests the alternate zero-reload IRQ behaviour (passes under `alt`, fails `#2` under `sharp-b`). |
| `mmc3_irq_tests/5.MMC3_rev_A.nes` | `alt` | Explicitly tests MMC3 revision A / alternate zero-reload IRQ behaviour (passes under `alt`, fails `#3` under `sharp-b`). |

All other MMC3 test ROMs (`1-clocking`, `2-details`, `3-A12_clocking`,
`4-scanline_timing`, `5-MMC3`, `6.MMC3_rev_B`, etc.) run under the default
`sharp-b` revision (Sharp MMC3B/C).

## Two tests that consoles fail

`cpu_dummy_writes_oam.nes` checks the two writes of opcodes like `INC` through `$2004`. It expects the first write to put the old value back
into `OAM[0]`. Its readme says that a console fails, and gives unreliable reads of OAM as the cause. But on
2 April 2012 infiniteneslives [reported](https://forums.nesdev.org/viewtopic.php?t=8738&start=30) runs on a console in which the
test's own check of OAM reads passed ("OK"), and then all 42 opcodes failed, with the final error 5. That is what the PPU's late
store gives ([semantics-ppu.md](semantics-ppu.md), under "`$2004`, written with rendering off"): the first write
already stores the new value. ratnes shows the same: "OK", 42 failed opcodes, error 5. Emulators that store at once pass the test.

`test_ppu_read_buffer.nes`, by the same author, has among its 79 tests one that fills OAM with a sprite DMA from the PPU's own registers
(`$4014` <- `$20`). It expects each byte that the DMA reads at its place in OAM. Its author named it among those most likely to fail on a
console. In April 2012 two people [ran the ROM](https://forums.nesdev.org/viewtopic.php?t=8847) on their consoles, many times each, and
this test failed every time that it ran. It is number 67, which the program's status byte gives as `43` in hexadecimal. It is the late
store again: each byte is stored when the DMA already reads the next one. infiniteneslives, with the console of the other ROM, got

- "Failed tests: 67" or
- "Failed tests: 67 63",

and nothing else in about 20 resets. ratnes with `--oam-addr-copies on` gives these two lists and no other one in all 24 positions that the
clocks can have at power-on. Test 63 pokes a sprite into OAM through `$2003` and `$2004`, and in one of four positions the last write to
`$2003` copies another row over it. On the other ROM it gives that console's two results as well: OAM reads that fail with error 2, or
"OK", 42 failed opcodes and error 5. `tests/test_oam_store.py` holds ratnes to all this.

tepples got the same two lists on another console, and a third, "Failed tests: 67 52 51 50 7". The tests that it adds read and write the
palette. We don't know why they fail there, and ratnes doesn't show it.

We count both ROMs as failures in all figures, since that is the programs' verdict.

## Test ROMs from the chips themselves

[`tools/hwtests`](../tools/hwtests/README.md) makes five ROMs with 4,096 tests. AccuracyCoin asks about 147 subjects, and each of them has tests here
as well; `tools/hwtests/subjects.py` says which. The rest goes further into the corners: each dot of a
line in which sprite memory can be written, DMA in the middle of other accesses, two accesses in neighbouring cycles, programs that
run in the PPU's registers, and 538 random programs that mix all of it.

| ROM | tests | what it asks |
| --- | ---: | --- |
| `cpu` | 1,594 | opcodes, the sound chip as a program sees it, both kinds of DMA, interrupts, and the time that all of it takes |
| `ppu` | 1,013 | flags, the blank's interrupt, odd frames, scrolling, sprite 0, overflow, palettes, the picture |
| `oam` | 680 | sprite memory: reads, writes and DMA in each dot, and the search for sprites |
| `bus` | 785 | both chips together: reads and writes that nobody asked for, open bus, controllers, code in registers |
| `chr` | 24 | a cartridge with character ROM: writes there change nothing but the address |

**Where the answers come from.** But for `chr`, whose answers follow from what a ROM is, the expected bytes are those of a simulation of the 2A03 and the 2C02, transistor by transistor, for
each of the four places that the two clocks can have. Where the simulation can't be right, published records of
consoles decide. A second 2A03, read from another chip by other people, gives the same bytes in all `cpu` tests but
three, the opcodes ANE, LXA and LAE, in which two values meet on a bus. We have run none of the ROMs on a real console, and the README lists each race that was settled by hand and what
it rests on. So a wrong answer here is a strong lead and not yet a proof. If you own a console and a flash cartridge, we
would like to hear what it says.

### Other emulators

| ROM | tests | ratnes | Mesen 2.1.1 | Nestopia | FCEUmm | QuickNES |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `cpu` | 1,594 | 1,594 | 1,515 | 1,406 | 1,377 | 1,296 |
| `ppu` | 1,013 | 1,013 | 738 | 709 | 575 | 265 |
| `oam` | 680 | 678 | 281 | 234 | 49 | 49 |
| `bus` | 785 | 785 | 649 | 638 | 504 ¹ | 488 ¹ |
| `chr` | 24 | 24 | 24 | 24 | 24 | 24 |
| **all** | **4,096** | **4,094** | 3,207 | 3,011 | 2,529 | 2,122 |

¹ FCEUmm and QuickNES don't get to the end of this ROM. The numbers are from running each test alone, where the answers may also
fit different places of the clocks.

Each number counts the tests whose bytes, and in `cpu` also whose time, are those of the chip. For `ppu`, `oam` and `bus` all
answers have to fit one place of the clocks. Mesen 2.1.1, Nestopia, FCEUmm and QuickNES ran as they come, without options, and ratnes with
the lowest of its results over the places. Its two misses are known ([semantics-ppu.md](semantics-ppu.md#known-differences)).
**ratnes was corrected with these ROMs and its rules come from the same netlists**, so its own column shows that it does what the
simulated chips do, and is no independent mark. The others have never seen the ROMs.
**These are not marks for how well a game runs** either. Most tests are about moments that games avoid, and a simplification that
costs an emulator a hundred tests here may never have cost it a game.

`tools/hwtests/disagree.py` runs each test alone in all of them and sorts the tests by who says the same. Where all four
agree against the chip, one of two things is true: they share a simplification, or the expected value is wrong. We looked at
each of those tests, and found two expected values that were wrong (`ASL $4015` just before a sample is fetched). What the emulators
share:

- **A write to `$2004` is stored at once.** On the chip it is stored late, with what the next cycle has put on the PPU's bus
  ([above](#two-tests-that-consoles-fail)). None of the four gives the chip's bytes for `INC $2004` or for a sprite DMA from the PPU's
  registers, and in both cases consoles were seen to do what the chip does.
- **A write to `$2004` while the picture is drawn only moves OAMADDR.** On the chip it also puts a byte into sprite memory
  ([semantics-ppu.md](semantics-ppu.md), under "`$2004`, written while the PPU renders"). Nothing but the netlist says so.
- **`$4017` changes the mode and restarts the counter in the same cycle.** On both 2A03s the mode comes first, so a write
  just before the counter's end can still set the interrupt flag, or miss it.
- **A change of OAMADDR, or rendering that is switched on or off in the middle of a line, leaves sprite memory alone.** On the chip it can copy
  a row over another. Consoles differ in what `$2003` does, so in ratnes this is an option (`--oam-addr-copies on`), which is off by
  default and on in these tests.
- **`INC $2006`, begun with the second half of the address, gives the address that both writes make one after the other.** On the chip the first
  write's copy is still going on when the second one comes. Nothing but the netlist says so.

What was wrong in ratnes and came to light with these ROMs is listed in [pinning.md](pinning.md) and in the commits that name `tools/hwtests`.

## Suites in `nes-test-roms`

| Suite | What it checks | How it reports | ROMs | Pass | Fail | Unsupp. | Unjudged |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `240pee` | 240p Test Suite calibration ROMs | Interactive menus (UNROM & BNROM both boot) | 2 | 0 | 0 | 0 | 2 |
| `MMC1_A12` | MMC1/A12 WRAM-disable scanline counter test | `--png` grayscale bar, frames 120 (+ `Up` movie) | 1 | 1 | 0 | 0 | 0 |
| `PaddleTest3` | Arkanoid Vaus paddle test | `--png`/`--screen` with `--vaus 1:…`: the value on screen follows the knob | 1 | 1 | 0 | 0 | 0 |
| `apu_mixer` | APU DAC mixing levels | `$6000` RAM protocol | 4 | 4 | 0 | 0 | 0 |
| `apu_reset` | APU register/status state after reset | `$6000` RAM protocol | 6 | 6 | 0 | 0 | 0 |
| `apu_test` | APU length, frame counter, sweep, DMC | `$6000` RAM protocol | 9 | 9 | 0 | 0 | 0 |
| `blargg_apu_2005.07.30` | Legacy APU timing & length tests | `--screen` hex code (`$01` = pass) | 11 | 11 | 0 | 0 | 0 |
| `blargg_litewall` | NTSC raster/lightwall demos | Visual demo (no pass/fail rule) | 5 | 0 | 0 | 0 | 5 |
| `blargg_nes_cpu_test5` | Official & unofficial 6502 opcodes | `--screen` (`All tests complete`, 3000f) | 2 | 2 | 0 | 0 | 0 |
| `blargg_ppu_tests_2005.09.15b` | Legacy PPU palette, OAM, VBL, VRAM tests | `--screen` hex code (`$01` = pass; `power_up_palette` with `--power-on-palette blargg-nes`) | 5 | 5 | 0 | 0 | 0 |
| `branch_timing_tests` | Branch timing and page crossing | `--screen` text verdict | 3 | 3 | 0 | 0 | 0 |
| `cpu_dummy_reads` | 6502 dummy reads | `--screen` text verdict | 1 | 1 | 0 | 0 | 0 |
| `cpu_dummy_writes` | 6502 dummy writes | `$6000` RAM protocol; the OAM version [fails here as it does on a console](#two-tests-that-consoles-fail) | 2 | 1 | 1 | 0 | 0 |
| `cpu_exec_space` | Executing code from PPU/APU space | `$6000` RAM protocol | 2 | 2 | 0 | 0 | 0 |
| `cpu_interrupts_v2` | NMI, IRQ, BRK, CLI latency & overlap | `$6000` RAM protocol | 6 | 6 | 0 | 0 | 0 |
| `cpu_reset` | CPU state & RAM after reset | `$6000` RAM protocol | 2 | 2 | 0 | 0 | 0 |
| `cpu_timing_test6` | Cycle timing for official + unofficial ops | `--screen` + `.rnm` movie holding `B` | 1 | 1 | 0 | 0 | 0 |
| `dmc_dma_during_read4` | DMC DMA conflicts on `$2007`/`$4016` | `--screen` text / documented CRC | 5 | 5 | 0 | 0 | 0 |
| `dmc_tests` | DMC waveform/status oscilloscope tests | `--wav` waveform & bit-count checks (`audio.txt`) | 4 | 4 | 0 | 0 | 0 |
| `dpcmletterbox` | DPCM IRQ top/bottom letterbox split | `--png` solid `#626262` bands, frames 120–122 | 1 | 1 | 0 | 0 | 0 |
| `exram` | MMC5 expansion RAM | `--png` ExGrafix screen check (`pictures.txt`) | 1 | 1 | 0 | 0 | 0 |
| `full_palette` | Full NTSC palette & emphasis grid | `--png` (`>=180` rows, `>=200` RGB colors) | 3 | 3 | 0 | 0 | 0 |
| `instr_misc` | Misc 6502 instruction edge cases | `$6000` RAM protocol | 5 | 5 | 0 | 0 | 0 |
| `instr_test-v3` | 6502 official & unofficial opcodes | `$6000` RAM protocol | 17 | 17 | 0 | 0 | 0 |
| `instr_test-v5` | 6502 official & unofficial opcodes | `$6000` RAM protocol | 18 | 18 | 0 | 0 | 0 |
| `instr_timing` | 6502 instruction & branch timing | `$6000` RAM protocol | 3 | 3 | 0 | 0 | 0 |
| `m22chrbankingtest` | Mapper 22 (VRC2a) CHR banking | Visual bank cycling (`0-127.c`); human eye (`screen.txt`) | 1 | 0 | 0 | 0 | 1 |
| `mmc3_irq_tests` | Legacy MMC3 IRQ clocking & rev A/B | `--screen` text verdict (`5.MMC3_rev_A` with `--board-revision alt`) | 6 | 6 | 0 | 0 | 0 |
| `mmc3_test` | MMC3 IRQ counter, details, rev A/B | `$6000` RAM protocol (`6-MMC6` with `--board-revision alt`) | 6 | 6 | 0 | 0 | 0 |
| `mmc3_test_2` | MMC3 IRQ counter (v2), rev A/B | `$6000` RAM protocol (`6-MMC3_alt` with `--board-revision alt`) | 6 | 6 | 0 | 0 | 0 |
| `mmc5test` | MMC5 features | Interactive visual test (v1); no automated verdict (`screen.txt`) | 1 | 0 | 0 | 0 | 1 |
| `mmc5test_v2` | MMC5 features (v2) | Interactive MMC5 test; requires input/visual inspection (`screen.txt`) | 1 | 0 | 0 | 0 | 1 |
| `nes15-1.0.0` | Fifteen Puzzle (NTSC & PAL) | Interactive game; PAL header claims NTSC | 2 | 0 | 0 | 0 | 2 |
| `nes_instr_test` | 6502 instruction suite | `$6000` RAM protocol | 11 | 11 | 0 | 0 | 0 |
| `nmi_sync` | Cycle-exact NMI sync (NTSC & PAL) | `--png` line edge (`demo_pal` with `--region pal`) | 2 | 2 | 0 | 0 | 0 |
| `nrom368` | NROM-368 (48 KiB PRG) & NROM-256 control | `--png`/`--screen` for `fail368`; `test1` unsupported | 2 | 1 | 0 | 0 | 1 |
| `ny2011` | New Year 2011 demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `oam_read` | OAM `$2004` reads | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `oam_stress` | OAM read/write stress | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `other` | `nestest.nes` + misc demos/utilities (`LINUSMUS.NES` unreadable) | Movie on both pages for `nestest`; rest unjudged (`screen.txt`) | 63 | 1 | 0 | 1 | 61 |
| `pal_apu_tests` | PAL APU length & frame IRQ timing | `--screen` text verdict (`--region pal`) | 10 | 10 | 0 | 0 | 0 |
| `ppu_open_bus` | PPU open-bus decay/latch | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `ppu_read_buffer` | PPU `$2007` read buffer | `$6000` RAM protocol; one of its 79 tests [fails here as it does on consoles](#two-tests-that-consoles-fail) | 1 | 0 | 1 | 0 | 0 |
| `ppu_vbl_nmi` | VBL flag, NMI timing & suppression | `$6000` RAM protocol | 11 | 11 | 0 | 0 | 0 |
| `read_joy3` | DMC-safe joypad reading & button test | `--screen` text / `.rnm` button sequence | 4 | 4 | 0 | 0 | 0 |
| `scanline` | Mid-scanline `$2001`/`$2000`/`$2005`/`$2006` | `--png` error star column, frames 120 & 121 | 1 | 1 | 0 | 0 | 0 |
| `scanline-a1` | Identical binary to `scanline/scanline.nes` | `--png` error star column, frames 120 & 121 | 1 | 1 | 0 | 0 | 0 |
| `scrolltest` | MMC1 split-screen scroll demo | `--png` split-screen + `Right` movie (`--ppu-warmup off`; default `on` hangs) | 1 | 1 | 0 | 0 | 0 |
| `soundtest` | Interactive APU register sandbox | Human ear | 1 | 0 | 0 | 0 | 1 |
| `sprdma_and_dmc_dma` | OAM DMA + DMC DMA overlap timing | `$6000` RAM protocol | 2 | 2 | 0 | 0 | 0 |
| `sprite_hit_tests_2005.10.05` | Sprite 0 hit geometry & timing | `--screen` text verdict | 11 | 11 | 0 | 0 | 0 |
| `sprite_overflow_tests` | Sprite overflow flag & quirk timing | `--screen` text verdict | 5 | 5 | 0 | 0 | 0 |
| `spritecans-2011` | 64-sprite bouncing cans demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `stars_se` | Starfield/music demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `stomper` | MMC3 + SMW music visual demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `stress` | NEStress interactive menu | Human navigation; incomplete tests | 1 | 0 | 0 | 0 | 1 |
| `tutor` | NES 101 tutorial demo | Interactive example | 1 | 0 | 0 | 0 | 1 |
| `tvpassfail` | NTSC composite crosstalk & aspect ratio | `--png` with `--ntsc 0`, `1` and `2`: "PASS!" is read, and is not without `--ntsc` (the aspect-ratio screen is not judged) | 1 | 1 | 0 | 0 | 0 |
| `vaus-test` | Arkanoid Vaus controller test | `--png` with `--vaus 2:…` and `expansion:…`: brackets at the lowest and highest positions, a ball at the present one | 1 | 1 | 0 | 0 | 0 |
| `vbl_nmi_timing` | VBL/NMI timing & even/odd frames | `--screen` text verdict | 7 | 7 | 0 | 0 | 0 |
| `volume_tests` | APU nonlinear channel balance | `--wav` nonlinear mixer ratios (`audio.txt`, presses `A`) | 1 | 1 | 0 | 0 | 0 |
| `window5` | Color-window raster demo (NTSC & PAL) | Visual demo; PAL header claims NTSC | 2 | 0 | 0 | 0 | 2 |

## Notes on picture checks and limitations

- **`full_palette` RGB count:** `full_palette/full_palette.s` draws 4 rows ×
  14 colors × 8 emphasis values (448 cells). Because `src/png.rt` applies a
  per-channel `746/1000` attenuation for any active emphasis bit, multi-bit
  emphasis combinations collide in RGB, producing 238 distinct RGB colors on
  `full_palette.nes` / `full_palette_smooth.nes` and 213 on
  `flowing_palette.nes`. The test asserts non-black coverage (`>=180` rows)
  and `>=200` distinct RGB colors rather than pinning an unverified hash.
- **PAL ROMs with NTSC headers:** `nes15-1.0.0/nes15-PAL.nes`,
  `nmi_sync/demo_pal.nes`, `other/logo (E).nes`, `other/window2_pal.nes`,
  `other/window_old_pal.nes`, and `window5/colorwin_pal.nes` carry iNES 1.0
  headers with region bit 0 (NTSC). `ratnes run` now supports `--region pal`.
  `pal_apu_tests/` runs with `--region pal` in `tests/host_screen.py`;
  `nmi_sync/demo_pal.nes` has a documented picture rule checked in `tests/screen_pictures.py`
  (`pass`, also pinned at `{120: 84, 121: 82, 122: 84, 123: 82}` in `tests/test_host.py`);
  the remaining five are unjudged because they have no documented pass/fail rule.
- **Audio checks (`tests/audio_checks.py`, `tests/expected/audio.txt`):**
  - `dmc_tests/*.nes`: no README/source ships in `nes-test-roms/dmc_tests`;
    rules come from disassembling the 16 KiB ROMs (`$E0C0-$E154`, sample `$E040`
    = `$55`, rate 0 = 428 cycles/bit) and `https://www.nesdev.org/wiki/APU_DMC`.
  - `volume_tests/volumes.nes`: `volume_tests/README.txt` and `src/sound.s`
    specify 12 tones × 3 `$4011` levels (`0`, `48`, `96`); checked as
    DC/gain-invariant peak-to-peak ratios against
    `https://www.nesdev.org/wiki/APU_Mixer` (skipping the first frame of each
    square/noise block where `sound.s` clears bit 4 of `$4004`/`$400C`).
- **Unjudged ROMs with documented output not yet runnable:**
  - `nrom368/test1.nes`: `nrom368/test1.c` expects shifted-ASCII (`ASCII - $20`)
    text starting with `HELLO, WORLD!` in nametable 0, but the 48 KiB PRG image
    uses NROM-368 (`$4800-$FFFF`), which `crates/cart/src/board/nrom.rt` does
    not yet support (renders a blank screen).
  - `other/blargg_litewall-9.nes`: verified identical SHA-256 (`d6ef2a72c283`)
    to `blargg_litewall/blargg_litewall-9.nes`.
- **`blargg_matrix.py` / `tools/matrix.sh`:** `tests/blargg_matrix.py` preserves
  the reason comments in `tests/expected/screen.txt` via `load_screen_reasons`.

## Additional fetched suites (`tools/fetch-test-roms.sh`)

Both `.github/workflows/check.yml` and `.github/workflows/compare.yml` call
`tools/fetch-test-roms.sh`, so only small (< 50 MB) suites with documented
machine-checkable verdicts were added. They are freely licensed, or their authors
posted them for people to run as tests; the text says which.

- **`holy-mapperel` v0.02** (`pinobatch/holy-mapperel`, Zlib, 18 KB `.7z`,
  SHA-256 `70f85671e21f293599baebb662faeb06a4c04e9c9ceb283d96d4197f09e4ce7a`;
  repo HEAD `4e48b59432b5f1d3c011ac830e40ddf7ed5bbc61`): 40 ROMs testing mapper
  bank switching, PRG-RAM, CHR-RAM, mirroring, WRAM protection, and MMC3 IRQ across
  mappers 0, 1, 2, 3, 4, 7, 9, 10, 11, 28, 34, 66, 69, 78.3, 118, and 180.
  Judged in `tests/test_host.py` (`HolyMapperelMatrix`) using
  `host_screen.classify_holy_mapperel` on `--frames 1200 --screen` (6-bit ASCII
  output). Results in `tests/expected/holy_mapperel.txt`: **40 / 40 pass**
  (the earlier 512 KiB MMC1 SUROM/SXROM `code=0300` failure was fixed by routing
  `chr_bank0` bit 4 to PRG A18, and all 16 previously unsupported mappers were
  implemented).
- **`Famicom-Tests/saxtest`** (`HeeminTV/Famicom-Tests`, DBPL v1.1, sparse checkout
  at commit `e4c11fdd102f765320daef2a7ec412d39b81bac3`, ~5 KB fetched): tests all
  four addressing modes of unofficial `SAX` (`($E0,X)`, `zp`, `abs`, `zp,Y`).
  Judged in `tests/test_host.py` (`FamicomTestsMatrix`) via `--frames 30 --png`
  because `saxtest.asm` uses a custom tile map; checks that verdict text renders
  at cols 19–20 (`x=152..167`) and that cols 21–24 (`x=168..199`) stay black
  (`OK`, not `FAILED`) on rows 13, 15, 17, 19. Result in
  `tests/expected/famicom_tests.txt`: **1 pass**. The two Namco 163 programs of that
  repo are in `tests/expected/suites.txt`.

- **`full_nes_palette`** (blargg, 2006, 16 KB, SHA-256
  `715494583c17c3884923e47032374da12f0a8aac3b5e68dc59a29fd02f005033`): the one ROM of TASVideos'
  accuracy list that `nes-test-roms` lacks. blargg posted it in
  [Full 410-Color NES Palette Demo](https://forums.nesdev.org/viewtopic.php?t=1209); his site and the copy
  that TASVideos links are gone, so it comes from the Internet Archive. Judged in `tests/test_host.py`
  (`DemoPictures`): all 448 patches (14 columns, 4 brightnesses, 8 emphasis settings) stand where the
  program puts them, in the colours of the composite signal. Result in `tests/expected/demos.txt`: **1 pass**.

### Test programs of many authors

`tests/test_suites.py`, `tests/test_suites_audio.py` and `tests/test_suites_dma.py` judge them. Each line of
`tests/expected/suites.txt`, `suites_audio.txt` and `suites_dma.txt` names what is looked at and the readme, source, post or wiki page that
asks for it. A program without such a rule stands there with the reason.

| Folder | What it has | License |
| --- | --- | --- |
| [`Famicom-Tests/`](https://github.com/HeeminTV/Famicom-Tests) | Two tests of the Namco 163 beside `saxtest` | DBPL v1.1 |
| [`nes-audio-tests/`](https://github.com/bbbradsmith/nes-audio-tests) | Brad Smith's sound tests: the console's mixer, VRC6, VRC7, MMC5, Namco 163, Sunsoft 5B | "may be freely redistributed and modified for any purpose" (`readme.md`) |
| [`little-things-nes/`](https://github.com/pinobatch/little-things-nes) | Damian Yerrick's programs, release v20.10. Tests: `a53bigchrram`, `bntest`, `fme7acktest`, `fme7ramtest`, `mmc3bigchrram`, `tellinglys`, `test28`, `test78`; the rest are demos | zlib, GNU all-permissive or CC0, by each program's readme |
| [`nestests/`](https://github.com/calcwatch/nestests) | Richard Calvi's test of the MMC5's multiplier | MIT |
| [`allpads/`](https://github.com/pinobatch/allpads-nes) | Damian Yerrick's test of controllers, which tells an NES-001, an NES-101 and a Famicom apart by the open lines of `$4016` | zlib |
| [`MesenTests/`](https://github.com/nesdev-org/MesenTests) | MesenCE’s copies of NESdev tests including [x0000’s `test_apu_2`](https://forums.nesdev.org/viewtopic.php?t=11174), `dma_sync_test`, `31_test`, the submapper tests, `vrctest`, `vrc6test` | `serom` is CC0; the others have none, their authors posted them for people to run |
| [`INC2007Alignment/`](https://github.com/100thCoin/NES-INC2007Alignment) | 100thCoin's test of the extra writes of `INC $2007` | None; its readme is for people who run it on their consoles |
| [`2nd2006/`](https://github.com/FredYeye/2nd2006) | fred's test of the second write to `$2006`, `2nd2006_next_level` | None; put up for people to run |
| `nesdev-forum/` | Straight from the posts: `mmc1atest` (zlib), `mmc5ramsize`, `mmc3irqtest`, `n163_soundram`, `n163wraptest`, `apu_phase_reset`, `dma_sync_test`, `oamtest3`, `bxrom_512k_test`, `ppu_2000_glitch` and its variants for `$2100`, `$2005` and `$2406`, `catcmono`, `emph2_sparkle_test`, `256inc`, `split_scroll_test`, `split_scroll_test_v2`, `apu_register_activation_test`, `dmc_irq`, and the `dmc_dma_…` tests of starting, stopping and the status bit | None, except where named; the authors posted them for people to run |

If the forum does not answer, the script says so and goes on, and the tests of those files are skipped. A file
with other contents than expected is an error, as everywhere. Of MesenCE's recordings only the ROM is
used: what they expect is what Mesen showed. The ROMs equal the authors' files, except that those of `vrc6test`
could not be compared. `MesenTests` has more programs, for which neither a license
nor a post of the author was found; the script leaves them out.

`INC2007Alignment` passes in all four positions of the clocks, with the values of its author's console in
each: `INC $2007` with rendering off writes three times, and `INC $2007,X` does something else in each
position. The pulses behind it were read off the 2C02's netlist
([semantics-ppu.md](semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks)).
The netlist has no delays and leaves two races open, and there the program's table decides. Without the
program, `tests/test_clock_edges.py` checks the same table.

Five of the forum's programs write to a PPU register while the CPU's byte isn't on the bus yet. Their authors
saw the fault on consoles, and it depends on the position of the clocks. `ppu_2000_glitch` shows it
[reliably in one position of four](https://forums.nesdev.org/viewtopic.php?p=112503#p112503) and at times in
another. Its variants write to `$2100`, `$2005` and `$2406`.
[`catcmono`](https://forums.nesdev.org/viewtopic.php?p=256431#p256431) shows dots, or nothing at all. ratnes
runs each in all four positions and must show the fault in exactly one, and its pictures for `$2000` and `$2100`
have the lines of [the two from a console](https://forums.nesdev.org/viewtopic.php?p=230462#p230462).

`split_scroll_test_v2` writes `$2006` at the end of a line. Its split must jitter at the setting 40,39 in three
positions and at 3F,38 in the fourth, as its author counted on a console
([pinning.md](pinning.md#2006-misses-a-dot-that-2001-still-makes)).
`split_scroll_delay` hits the dot in which the PPU steps the address itself, and six pictures must go wrong the
way they did on a console.

`256inc` and `2nd2006_next_level` write to `$2006` around dot 256 too. Here a console's pictures are the expected
values: Eugene.S recorded [both](https://forums.nesdev.org/viewtopic.php?p=230085#p230085)
[programs](https://forums.nesdev.org/viewtopic.php?p=230105#p230105) on a Famicom AV, frame by frame. ratnes shows
the same ten pictures in the same order, and the same two at each of the nine offsets, when the PPU starts one or
two dots later (`--power-on-dot-offset 1`). With offset 0 the writes fall a dot elsewhere: a start that the
recording doesn't show. In position 3 of the clocks `2nd2006_next_level` stays black. It waits for the vertical
blank flag without an NMI in two frames in a row, a dot apart, and there only one dot has that, as in the first
of the power-on states that blargg [measured](https://forums.nesdev.org/viewtopic.php?p=58523#p58523), whose NMI
comes a dot sooner. No recording from a console in that state is known.

[Fiskbit reset a console in batches of 30](https://forums.nesdev.org/viewtopic.php?p=231283#p231283) and
counted the fault in 25 of 90 resets for `$2005`, 20 of 90 for `$2100`, 25 of 90 for `$2406` and 47 of 90 for
`$2000`. Only in the last does the CPU have to raise a line that the open bus left low, and
[one reading](https://forums.nesdev.org/viewtopic.php?p=231289#p231289) is that this takes longer, so that a second
position sees the old byte. With `--slow-rise on` ratnes has that second position, for `$2000` and for none of
the other four; it is off by default. `emph2_sparkle_test` is not judged, because
its blue emphasis goes off for half a dot and a colour of ratnes lasts whole dots.

All 111 judged entries pass across the three files (90 general, 15 audio, 6 DMA). Three of them needed something that no other test had asked for:

- **`mmc3irqtest`**: a write to `$C001` sets the counter's high bits at once, and the next clock reloads the
  counter only if the clock before was not such a reload itself. With `$C000 = 0` and `$C001` written in
  every interrupt, a Sharp MMC3B gives two lines with an interrupt and the next two 129 lines below them,
  as measured in [the picture of its author](https://forums.nesdev.org/viewtopic.php?p=260948#p260948).
  blargg's readme (`mmc3_irq_tests/readme.txt`) has the clock after the missed write leave the counter
  alone, which would put them 130 lines apart.
- **`test_vrc7`**: bit 3 of the VRC7's register `$0F` stops the envelopes as long as it is set
  ([what a recording of a cartridge shows](https://forums.nesdev.org/viewtopic.php?p=236377#p236377); the
  reason, read off the chip's die, is [below it](https://forums.nesdev.org/viewtopic.php?p=236408#p236408)).
- **`clip_vrc7`**: the VRC7's amplifier cuts off what goes beyond 2.1 times one channel on the side to which a
  note begins and 1.8 times on the other, measured in
  [the recording of its author](https://forums.nesdev.org/viewtopic.php?p=224897#p224897).

The Sunsoft 5B's amplifier compresses too. Its author gives
[a model of it](https://forums.nesdev.org/viewtopic.php?p=225080#p225080) (from 1 dB above one channel at
volume 14 on, 2.7 dB more in is 1 dB more out) but not yet how fast it lets go, and ratnes doesn't model it,
so `clip_5b` is not judged.

## Candidate suite survey (NESdev `Emulator_tests` and GitHub)

[`tools/fetch-test-roms.sh`](../tools/fetch-test-roms.sh) pins these revisions
for reproducibility (`christopherpow/nes-test-roms` `95d8f621ae55`,
`SingleStepTests/65x02` `2f6980a2d957`, `100thCoin/AccuracyCoin` `df7b38b3cdd6`).

| Candidate | License | Pinned commit / release | Size | In `nes-test-roms`? | Machine-checkable verdict? | Status |
| --- | --- | --- | ---: | --- | --- | --- |
| `pinobatch/holy-mapperel` | Zlib | `v0.02` (`70f85671e21f...`, repo `4e48b59432b5`) | 18 KB | No | Yes (on-screen 4-digit hex code + `OK`/`PROBLEM`) | **Added** (40 ROMs: 40/40 pass) |
| `HeeminTV/Famicom-Tests` | DBPL v1.1 | `e4c11fdd102f765320daef2a7ec412d39b81bac3` | 21 KB | No | Yes (`saxtest`, `n163_rammirroringtest`); `n163_addresswrappingtest` needs the cartridge to be swapped while it runs | **Added** |
| `bbbradsmith/nes-audio-tests` | Permissive (`readme.md`) | `99ef107f3f3ffe19f72937507ca0820a4f5c34cd` | 263 KB | No | Yes for 14 programs, from the sources and the author's posts; the others are for listening or analysis | **Added** |
| `xram64/nes-tests` | MIT | `c871f6fe06b5f00b305e977c50f0d16e1bd444dd` | 16 KB | No | No (APU players and melody loops) | Not added |
| `100thCoin/NES-UninitializedRAMViewer` | MIT | `2ade07c2740f22469e3217ce2948aff4ca21b4e4` | 44 KB | No | No (interactive RAM/VRAM viewer) | Not added |
| `100thCoin/NES-INC2007Alignment` | None specified | `52d6c686512eb67c96866df729e18351d7615cdc` | 102 KB | No | Yes (table of four consoles). `RMW2007Test.nes` as built jumps over its first two tests, so its PASS says little | **Added** (`INC2007Alignment.nes`) |
| `100thCoin/NES-PaletteCorruption` | None specified | `a3a94067be3c685961ef1a3426c03a00fd4624d5` | 12 KB | No | No (interactive visual tool) | Not added (no license) |
| `100thCoin/NES-RMW2007` | None specified | `eb4e76d689470ad472f94ea79885e16bd0e6d7f4` | 41 KB | No | Source only (no prebuilt `.nes`) | Not added (no license / source only) |
| `teaguecl/nes_tengen_rambo1_research` | MIT | `19f06123a05d8d8e183a13dec31d9b6ef19f3554` | 12.8 MB (six ROMs fetched) | No | Yes: results in PRG RAM and on screen | **Added** (mapper 64, `tests/test_board_rambo.py`) |
| `pinobatch/little-things-nes` | zlib, all-permissive or CC0, by program | release `v20.10` | 266 KB | Partial concepts | Yes for eight programs | **Added** |
| `pinobatch/allpads-nes` | Zlib | release v0.09 | 32 KB | No | Its name for the console | Added, see [above](#test-programs-of-many-authors) |
| `pinobatch/zap-ruder` | NOASSERTION | release `ruder.nes` | 113 KB | No | No (Zapper peripheral required) | Not added |
| `calcwatch/nestests` | MIT | release `v0.1.2` | 45 KB | No | Yes (`mmc5_multiplier_check`); `keyboard_check` needs the Family BASIC keyboard | **Added** |
| `nesdev-org/MesenTests` | None specified | `30d3fef97a1014b0f6b5c7e760e33d4481bb68a1` | 46.6 MB (sparse) | Partly | Its own verdicts are Mesen's pictures; the ROMs in it have their authors' rules | **Added** where the author's post is known |
| `TakuikaNinja/FDS-*` | Mixed / none | various | < 200 KB | No | FDS: they need a copy of Nintendo's program | Not added |
| Older blargg APU (`test_apu_env`, `test_apu_sweep`, `test_apu_timers`, `test_tri_lin_ctr`, `square_timer_div2`) | Freeware (parodius) | — (URLs 404) | — | No | Yes (historical) | Not added (dead URLs); `test_apu_2`, once listed here, is by x0000 and in `MesenTests` |
| [`mmc5_pcmread_test`](https://www.nesdev.org/wiki/Emulator_tests) | None | — (comment on a pull request) | — | No | Judged by ear | Not added (no license) |
| [`n163_soundram_init`](https://forums.nesdev.org/viewtopic.php?p=285135) | None | attachment 23817 | 4 KB | No | No (the contents at power-on are left to chance) | Not added |
| `mict`, `vaus`, `characterize-vs` (forum attachments) | None | — | — | No | No (a menu, or numbers to read) | Not added |
