# Comparing ratnes against reference emulators

> **Stale in part.** These measurements were taken before the AccuracyCoin work of
> [#18](https://github.com/mikolalysenko/ratnes/issues/18) was merged (139 of 147 then, 146 now);
> that work moved the sprite flags of `$2002`, the `$2001` write delay and `$2007` during
> rendering. Every table below describe the emulator before it and are being measured again (#21).

**Another emulator is not hardware.** Agreement with a reference emulator pins nothing and removes
no `UNPINNED` mark. A disagreement is a lead that points at where to look; a hardware test ROM or
hardware documentation settles who is right.

## Method

The comparison harness lives under `tools/compare/` (Python 3 standard library only, plus Lua for
Mesen 2.1.1):

- **`tools/compare/common.py`**: shared `.pad` parser/writer (`RLDUTSBA` order, optional `|pad2`
  and ` reset`), `.nes` / `ZIP:member` / single-`.nes` `.zip` loader, `.ramtrace.gz` +
  `.ramtrace.json` (`ramtrace-1`) writer/reader, and FM2-to-pad helper (drops the first FM2 input
  line so frame 0 matches ratnes).
- **`tools/compare/ratnes_trace.py`**: drives `ratnes pipe` with `step_n 1 <pad0> <pad1>` (or
  `reset`) and one `peek 0000 2048` per frame. Non-default `PowerOn` parameters (`--ram`,
  `--alignment`, `--ane-magic`, `--lxa-magic`) are passed through a temporary `.rnm` movie header
  with `--movie ... --force` because `ratnes pipe` has no standalone power-on flags.
- **`tools/compare/mesen/trace.lua` and `tools/compare/mesen_trace.py`**: runs Mesen 2.1.1 with
  `--testrunner`, passing every `--nes.*` option explicitly on the command line (never relying on
  `settings.json` defaults) and recording all flags in `NAME.ramtrace.json`. Samples `$0000-$07FF`
  via 512 little-endian `emu.read32` calls inside `emu.eventType.inputPolled`.
- **`tools/compare/diff.py`**: compares two or three traces, searches record shifts in `-3..+3`
  (maximizing equal frames, then farthest `first_diff`, then smallest `|shift|`), and separates
  isolated one-frame blips from lasting divergences:
  - `first_diff`: earliest frame where any of the 2,048 bytes differ.
  - `diffs_next_600`: number of differing frames in `[first_diff, min(n, first_diff + 600))`.
  - `first_lasting_diff`: pass 1 finds the first differing frame where another differing frame
    follows within 3 frames (`[f, f + 4)`), which skips isolated 1-frame blips even if a real
    divergence starts shortly after. Pass 2 (only if no clustered divergence exists) flags a
    periodic mismatch with at least 10 differing frames in `[f, f + 600)`.
  - For three traces, reports `stands_alone` at the earliest frame where the three disagree.
- **`tools/compare/run.py` and `tools/compare/batch_worker.py`**: runs missing Mesen traces locally,
  copies only the job manifest and `.pad` files into a temporary directory under the repository
  root, runs all missing `ratnes` traces in **one** `tools/builder.sh run` call returning a single
  tar stream on stdout, compares every pair, and skips work whose outputs already exist.

- **`tools/compare/sweep/beside.py`**: plays a run beside a finished Mesen trace and reads RAM twice a frame, after the
  frame's last CPU cycle and after the one before it. Mesen samples at scanline 241 dot 0 and `Nes::run_frame` ends with
  the cycle that reaches dot 1, so a write in that cycle shows one frame earlier in ratnes's trace. With the
  second sample such frames count as equal, and every frame that still differs is a real difference.
- **`tools/compare/console_replay.py`**: plays an `.r08` file, the input that replay devices feed to a real console's
  controller ports. Such a file has a record for each frame in which the game reads the controllers, and none for a
  frame in which it doesn't, so it stays in step only while ratnes needs a second frame just where the console did. A
  run that reaches the game's ending this way agrees with a console on that over its whole length. No replay file is part
  of the repository.

Default tool locations come from environment variables (`RATNES_REF_MESEN`, `RATNES_REF_MAME`,
`RATNES_GAMES_ZIPS`, `RATNES_GAMES_INDEX`, `RATNES_CORPUS`) with `~`-relative defaults.

### Explicit Mesen 2.1.1 settings

`mesen_trace.py` passes these flags on every run (with `nes.region` set to `Ntsc`, `Pal`, `Dendy`,
or `Auto` from the ROM header, and `nes.ramPowerOnState` set to `AllZeros` or `AllOnes`):

```text
--nes.region=Ntsc
--nes.ramPowerOnState=AllZeros
--nes.randomizeCpuPpuAlignment=false
--nes.randomizeMapperPowerOnState=false
--nes.consoleType=Nes001
--nes.disablePpuReset=false
--nes.restrictPpuAccessOnFirstFrame=true
--nes.ppuExtraScanlinesBeforeNmi=0
--nes.ppuExtraScanlinesAfterNmi=0
--nes.enableOamDecay=false
--nes.disableOamAddrBug=false
--nes.disablePaletteRead=false
--nes.disablePpu2004Reads=false
--nes.enablePpu2000ScrollGlitch=false
--nes.enablePpu2006ScrollGlitch=false
--nes.enablePpuOamRowCorruption=false
--nes.enablePpuSpriteEvalBug=false
--nes.enableDmcSampleDuplicationGlitch=false
--nes.enableCpuTestMode=false
--nes.disableGameGenieBusConflicts=false
--nes.autoConfigureInput=false
--nes.port1.type=NesController
--nes.port2.type=NesController
--nes.expPort.type=None
```

Notable Mesen 2.1.1 behaviours observed directly during setup:

1. **Testrunner controller ports**: without `--nes.port1.type=NesController`, `emu.getInput(0)`
   returns an empty table and inputs are ignored.
2. **`emu.setInput` port indexing**: in Mesen 2.1.1, calling `emu.setInput(tbl, 1)` overwrites
   controller 1 rather than setting controller 2. Passing `(tbl, 0, 0)` addresses controller 1 and
   `(tbl, 0, 1)` addresses controller 2 (verified via `getInput(0)` / `getInput(1)`).
3. **Sampling point**: `emu.eventType.endFrame` fires at scanline 240 dot 0, whereas
   `emu.eventType.inputPolled` fires at scanline 241 dot 0 (immediately before NMI). Every one of
   the 70 test and commercial traces confirmed `first_sample_scanline=241`, `first_sample_dot=0`,
   and `init_ram_nonzero=0` in `mesen_log`.
4. **Power-on palette RAM**: Mesen initializes `ppu.paletteRam` to non-zero hardware values, while
   ratnes defaults `Ppu::power_on_palette` to all zero (`docs/nondeterminism.md`).

### Timings observed (current `main`, 2 parallel `ratnes-fast` workers)

| Batch | Frames/job | Jobs | ratnes (`ratnes-fast`) | Mesen 2.1.1 |
|---|---:|---:|---:|---:|
| Super Mario Bros. run | 17,868 | 1 | 130.75 s (under 2-worker load) | 33.06 s |
| Public test ROMs | 600 | 20 | 2.97–6.22 s (under 2-worker load) | 1.32–1.79 s |
| Commercial ROMs | 1,200 | 50 | 6.69–13.70 s (under 2-worker load) | 2.51–3.17 s |

All 71 `ratnes` traces completed in a single 344.8 s builder call with 2 concurrent processes.

### What moved on current `main` (after AccuracyCoin 139 → 146/147)

Re-running all three batches into fresh output folders after the accuracy merges (`$2002` sprite
flags, `$2001` write delay, `$2007` during rendering) produced no change to the headline results:

- **Super Mario Bros. (17,868 frames)** remains **bit-for-bit identical** to Mesen 2.1.1 at
  `shift = +0` (`17,868 / 17,868` frames equal, ending at frame `17,865`).
- **20 public test ROMs**: zero verdict, shift, `first_diff`, `first_lasting_diff`, late-frame, or
  final-byte changes. The `ppu_read_buffer/test_ppu_read_buffer.nes` lead (`eq@0 = 10/600`,
  `300/300` late frames, 285 bytes at frame 599) is still present (see
  [compare-libretro.md](compare-libretro.md) — all four reference lineages disagree with each other
  on this ROM as well).
- **50 commercial ROMs**: zero verdict, shift, or `first_lasting_diff` changes across all 50
  games; all 12 non-stack leads remain and no new leads appeared. The only numeric change in the
  table is `Zelda II - The Adventure of Link (USA)` shifting from `n600 = 513` to `n600 = 512`
  differing frames within frames 1..600 (consistent with its `$2007` / scroll-split behaviour).

## Calibration: Super Mario Bros. (World)

Movie: `smb-warps-happylee.fm2` (TASVideos 1715), converted to `.pad` (17,867 pad lines after
dropping the FM2 power-on lead frame; traced for all 17,868 frames, 0..17,867).
ROM: `Super Mario Bros. (World).zip` (`sha1_file = 33d23c2f2cfa4c9efec87f7bc1321ce3ce6c89bd`).

| Adapter | `input_offset` | Shift | Equal / compared | First diff | First lasting diff | Reaches end condition |
|---|---:|---:|---:|---:|---:|---|
| ratnes | `0` | — | — | — | — | Yes (frame 17,865: victory mode in World 8-4) |
| Mesen 2.1.1 | `-1` | `+0` | 39 / 17,868 | 39 | 39 | No |
| Mesen 2.1.1 | **`0`** | **`+0`** | **17,868 / 17,868** | **none** | **none** | **Yes (frame 17,865)** |
| Mesen 2.1.1 | `+1` | `+0` | 40 / 17,868 | 40 | 40 | No |

The calibrated default `input_offset` is **`0`** for both `ratnes_trace.py` and `mesen_trace.py`.

**Headline result**: on all **17,868 frames** (36,593,664 RAM bytes) of the published Super Mario
Bros. run, `ratnes` and Mesen 2.1.1 are **bit-for-bit identical** with `shift = 0`. Both reach the
end condition of [docs/optimality.md](optimality.md) at frame 17,865.

*(As noted at the top, this agrees with Mesen 2.1.1 under the explicit settings above; it does not
by itself pin any hardware constant.)*

## Public test ROMs (20 ROMs, no input, 600 frames each)

All 20 ROMs were traced under `/roms/nes-test-roms/` with `zero600.pad`, `ram = fill:00`,
`region = ntsc`, and `input_offset = 0`. Because blargg-style ROMs finish early and sit idle, the
shift search sometimes prefers a non-zero shift that overlaps a few more idle frames; the table
below shows both the best-shift verdict and the `shift = 0` comparison plus late-frame stability
(frames 300..599 and final frame 599).

| `tests/expected` | ROM | Best-shift verdict (`sh`) | `eq/600` (`sh=0`) | `fd` (`sh=0`) | `fld` (`sh=0`) | Late diffs (`300..599`) | Frame 599 bytes | First lasting diff addrs (`sh=0`, `ratnes`/`mesen`) |
|---|---|---|---:|---:|---:|---:|---:|---|
| pass | `apu_test/rom_singles/1-len_ctr.nes` | identical (`+0`) | 600/600 | - | - | 0/300 | 0 | |
| pass | `apu_test/rom_singles/3-irq_flag.nes` | blip_only (`+0`) | 599/600 | 21 | - | 0/300 | 0 | |
| pass | `apu_test/rom_singles/7-dmc_basics.nes` | blip_only (`+0`) | 599/600 | 25 | - | 0/300 | 0 | |
| pass | `cpu_interrupts_v2/rom_singles/1-cli_latency.nes` | identical (`+0`) | 600/600 | - | - | 0/300 | 0 | |
| pass | `cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes` | differs_from_frame_0 (`+3`) | 490/600 | 15 | 15 | 0/300 | 0 | `01F4:5D/E2, 01F5:E4/29, 01F6:01/E2, 01F7:3D/0A` |
| pass | `cpu_reset/registers.nes` | diverges (`+0`) | 590/600 | 3 | 3 | 0/300 | 0 | `01FA:E9/3F, 01FB:00/5D, 01FC:42/E8, 01FD:E8/34` |
| pass | `instr_misc/rom_singles/03-dummy_reads.nes` | differs_from_frame_0 (`-1`) | 551/600 | 7 | 7 | 0/300 | 0 | `01FB:B4/B6` |
| pass | `instr_test-v5/rom_singles/01-basics.nes` | differs_from_frame_0 (`-1`) | 550/600 | 3 | 3 | 0/300 | 0 | `01FA:E7/F0, 01FB:00/ED, 01FC:D2/E6, 01FD:E6/34` |
| pass | `instr_timing/rom_singles/1-instr_timing.nes` | diverges (`+0`) | 449/600 | 16 | 16 | 78/300 | 0 | `000B:E7/E8` |
| pass | `mmc3_test_2/rom_singles/1-clocking.nes` | differs_from_frame_0 (`+1`) | 556/600 | 18 | 18 | 0/300 | 0 | `01EB:34/00, 01EC:EB/00, 01ED:30/00, 01EE:64/52` |
| pass | `mmc3_test_2/rom_singles/3-A12_clocking.nes` | blip_only (`+0`) | 599/600 | 27 | - | 0/300 | 0 | |
| pass | `ppu_open_bus/ppu_open_bus.nes` | diverges (`+0`) | 534/600 | 68 | 68 | 0/300 | 0 | `01FC:FF/00` |
| pass | `ppu_read_buffer/test_ppu_read_buffer.nes` | differs_from_frame_0 (`+2`) | 10/600 | 10 | 10 | 300/300 | 285 | `001C:01/00, 001D:01/00, 005E:13/11, 005F:8E/A2` |
| pass | `ppu_vbl_nmi/rom_singles/01-vbl_basics.nes` | diverges (`+0`) | 498/600 | 7 | 12 | 0/300 | 0 | `01FC:1F/00, 01FD:34/36` |
| pass | `sprite_hit_tests_2005.10.05/09.timing_basics.nes` | diverges (`+0`) | 544/600 | 19 | 19 | 0/300 | 0 | `01F2:C9/D5` |
| pass | `sprdma_and_dmc_dma/sprdma_and_dmc_dma.nes` | diverges (`+0`) | 544/600 | 8 | 38 | 0/300 | 0 | `0014:B8/00` |
| fail | `mmc3_test_2/rom_singles/4-scanline_timing.nes` | differs_from_frame_0 (`-3`) | 98/600 | 31 | 31 | 300/300 | 40 | `01F0:E8/5D, 01F1:01/E8, 01F2:2B/01, 01F3:E3/83` (frame 599: `$000A=0C/00`) |
| fail | `mmc3_test_2/rom_singles/6-MMC3_alt.nes` | blip_only (`+0`) | 598/600 | 31 | - | 0/300 | 0 | |
| fail | `blargg_ppu_tests_2005.09.15b/power_up_palette.nes` | diverges (`+0`) | 4/600 | 4 | 4 | 300/300 | 14 | `00F0:02/01, 01F8:BE/00, 01F9:E0/00, 01FA:07/BE` |
| fail | `dmc_dma_during_read4/double_2007_read.nes` | diverges (`+0`) | 6/600 | 6 | 6 | 300/300 | 4 | `01FA:25/03, 01FB:FF/E0, 01FC:33/40, 01FD:FF/E0` (frame 599: `$0010-$0013`) |

What this shows:

- **15 of 16 passing ROMs** finish with **0 differing bytes** at frame 599 (14 match across all of
  frames 300..599; `instr_timing/1-instr_timing.nes` finishes after frame 300 and also converges).
  Mid-test differences on those ROMs are predominantly CPU stack / frame-timing offsets while the
  test runs.
- **3 of 4 failing ROMs** stand out immediately with 300/300 late differing frames:
  - `blargg_ppu_tests_2005.09.15b/power_up_palette.nes`: `$00F0 = 0x02` (fail) vs `0x01` (pass),
    matching the documented power-on palette difference (`docs/nondeterminism.md`).
  - `mmc3_test_2/rom_singles/4-scanline_timing.nes`: `$000A = 0x0C` (error 0C) vs `0x00` (pass).
  - `dmc_dma_during_read4/double_2007_read.nes`: 4-byte checksum at `$0010-$0013` differs
    (`ea 97 b0 27` vs `78 3d e7 0f`).
- **1 failing ROM** (`mmc3_test_2/rom_singles/6-MMC3_alt.nes`) converges to 0 differing bytes
  because both ratnes and Mesen 2.1.1 default to Sharp Rev B MMC3 behaviour rather than the
  alternate revision.
- **Unexpected lead**: `ppu_read_buffer/test_ppu_read_buffer.nes` passes in `tests/expected/` yet
  diverges permanently (`300/300` late frames, 285 differing bytes at frame 599). Worth checking
  why the RAM state differs despite the passing result.

## Commercial ROMs (50 ROMs across mappers 0, 1, 2, 3, 4, 7; 1,200 frames each)

Input: `start1200.pad` (no input for frames 0..299, then Start held for 1 frame every 60 frames
starting at frame 300). All runs used `ram = fill:00`, `region = ntsc`, `input_offset = 0`.

### Summary by category

| Category | Count | Meaning |
|---|---:|---|
| `identical` | 8 | All 1,200 frames (2,457,600 bytes) bit-for-bit identical |
| `blip_only` | 4 | Only isolated 1–2 frame blip(s); no lasting divergence |
| `stack_only` (never non-stack) | 11 | Every differing byte across all 1,200 frames lies in `$0100-$01FF` (CPU stack, often NMI return address off by ±2 bytes) |
| `stack_first` (rare non-stack) | 4 | Starts on `$0100-$01FF`; only 1–7 frames differ outside the stack |
| `stack_first` (later non-stack) | 5 | Starts on `$0100-$01FF`, later spreads outside the stack |
| `shift_±1` (best shift ≠ 0) | 6 | Score best at `shift = ±1`, though at `shift = 0` all 6 agree on frames 0–1 and diverge at frames 2–5 |
| `early_nonstack` / `post_input` | 12 | First lasting diff is outside `$0100-$01FF` at `shift = 0` (lead) |

None of the 50 games differ at frame 0 (power-on RAM matched across all 50).

### Summary by mapper

| Mapper | Board | Games | Identical | Blip only | Diverges |
|---:|---|---:|---:|---:|---:|
| 0 | NROM | 9 | 2 | 1 | 6 |
| 1 | MMC1 | 9 | 2 | 2 | 5 |
| 2 | UxROM | 8 | 2 | 1 | 5 |
| 3 | CNROM | 8 | 1 | 0 | 7 |
| 4 | MMC3/6 | 9 | 1 | 0 | 8 |
| 7 | AxROM | 7 | 0 | 0 | 7 |

### Full table (50 games)

Note: `addrs` shows up to 4 differing bytes at `first_lasting_diff` as `ratnes/mesen` (stack-page addresses `$0100–$01FF` are shown; commercial-game zero-page addresses are omitted).

| M | Game | Verdict | `sh` | `fd` | `fld` | `n600` | `#b` | Category / lead | First lasting diff addrs |
|---:|---|---|---:|---:|---:|---:|---:|---|---|
| 0 | Balloon Fight (USA) | diverges | `+0` | 11 | 11 | 322 | 1 | stack only (0 non-stack) | `01F3:6B/69` |
| 0 | Bomberman (USA) | diverges | `+1` | 1 | 5 | 594 | 4 | shift +1 (`sh=0`: `fd=3`) | 1 zp byte `01/00`, `01FC:85/11, 01FD:DE/C2, 01FE:60/3E` |
| 0 | Kung Fu (Japan, USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 0 | 1942 (Japan, USA) | diverges | `+0` | 2 | 8 | 105 | 2 | stack first | `01F1:26/A4, 01F2:EA/EC` |
| 0 | BurgerTime (USA) | diverges | `-1` | 1 | 1 | 581 | 13 | shift -1 (`sh=0`: `fd=3`) | 2 zp bytes `90/00, 08/00`, `01F5:90/00, 01F6:E6/00` |
| 0 | Galaga - Demons of Death (USA) | blip_only | `+0` | 302 | - | 1 | 0 | blip only | |
| 0 | Magmax (USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 0 | Othello (USA) | diverges | `+0` | 4 | 8 | 366 | 1 | stack only (0 non-stack) | `01F8:EB/ED` |
| 0 | Spy vs Spy (USA) | diverges | `+0` | 3 | 7 | 340 | 1 | stack first | `01F0:0C/0A` |
| 1 | Metroid (USA) | diverges | `+0` | 7 | 13 | 6 | 4 | stack only (0 non-stack) | `01F7:BB/BC, 01FA:35/B5, 01FB:25/A5, 01FC:AE/B1` |
| 1 | Mega Man 2 (USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 1 | Castlevania II - Simon's Quest (USA) | diverges | `+0` | 3 | 3 | 600 | 1 | stack first | `01FE:41/3F` |
| 1 | Tetris (USA) | blip_only | `+0` | 3 | - | 1 | 0 | blip only | |
| 1 | Final Fantasy (USA) | blip_only | `+0` | 361 | - | 1 | 0 | blip only | |
| 1 | Zelda II - The Adventure of Link (USA) | diverges | `-1` | 1 | 1 | 512 | 18 | shift -1 (`sh=0`: `fd=2`) | 4 zp bytes `02/00, 74/00, 7A/00, 75/00` |
| 1 | 720 Degrees (USA) | diverges | `+0` | 8 | 8 | 600 | 9 | early non-stack | 4 zp bytes `06/FF, 06/FF, 90/00, 08/00` |
| 1 | Dragon Warrior IV (USA) | diverges | `+0` | 3 | 3 | 600 | 2 | early non-stack | 1 zp byte `47/4B`, `01FC:47/4B` |
| 1 | Palamedes (USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 2 | Contra (USA) | diverges | `+0` | 3 | 3 | 599 | 1 | stack first | `01FE:57/5D` |
| 2 | DuckTales (USA) | diverges | `-1` | 6 | 6 | 593 | 3 | shift -1 (`sh=0`: `fd=4`) | `01FC:34/36, 01FD:24/26, 01FE:3E/40` |
| 2 | Mega Man (USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 2 | Metal Gear (USA) | blip_only | `+0` | 751 | - | 2 | 0 | blip only | |
| 2 | 1943 - The Battle of Midway (USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 2 | 3-D WorldRunner (USA) | diverges | `+0` | 17 | 17 | 311 | 1 | early non-stack | 1 zp byte `DD/DE` |
| 2 | Ghosts'n Goblins (USA) | diverges | `+0` | 3 | 3 | 450 | 2 | stack first (2 non-stack) | `01FD:A4/24, 01FE:A0/9E` |
| 2 | Adventures of Gilligan's Island, The (USA) | diverges | `+0` | 9 | 9 | 9 | 1 | stack only (0 non-stack) | `01F3:80/7E` |
| 3 | Adventure Island (USA) | diverges | `+0` | 436 | 436 | 2 | 1 | stack first | `0135:09/08` |
| 3 | Arkanoid (USA) | diverges | `+0` | 4 | 4 | 600 | 2 | early non-stack | 1 zp byte `00/10`, `01FE:8A/89` |
| 3 | Gradius (USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 3 | Paperboy (USA) | diverges | `+0` | 4 | 4 | 597 | 2 | stack only (0 non-stack) | `01EB:A5/27, 01EC:07/05` |
| 3 | Solomon's Key (USA) | diverges | `+0` | 4 | 4 | 599 | 1 | stack first | `01FE:6B/6F` |
| 3 | Spy Hunter (USA) | diverges | `+0` | 7 | 7 | 418 | 1 | stack only (0 non-stack) | `01F8:81/7F` |
| 3 | Tiger-Heli (USA) | diverges | `+0` | 3 | 3 | 314 | 2 | stack only (0 non-stack) | `0148:A4/24, 0149:14/12` |
| 3 | Alpha Mission (USA) | diverges | `+0` | 301 | 301 | 44 | 1 | stack only (0 non-stack) | `01FA:CF/CD` |
| 4 | Mega Man 3 (USA) | diverges | `+0` | 6 | 6 | 506 | 3 | early non-stack | 1 zp byte `B7/B5`, `01FD:B4/34, 01FE:B6/B4` |
| 4 | Ninja Gaiden (USA) | diverges | `+0` | 423 | 423 | 67 | 1 | stack first (7 non-stack) | `01F8:06/04` |
| 4 | Crystalis (USA) | diverges | `-1` | 1 | 1 | 424 | 93 | shift -1 (`sh=0`: `fd=5`, `01FA:98/9A`) | 4 zp bytes `88/00, 02/00, FF/00, FF/00` |
| 4 | StarTropics (USA) | diverges | `+0` | 3 | 3 | 600 | 9 | early non-stack (MMC6) | 4 zp bytes `F4/00, 80/FF, 01/FF, 05/00` |
| 4 | Batman - The Video Game (USA) | diverges | `+0` | 5 | 5 | 303 | 1 | stack first (1 non-stack) | `01F6:D1/D3` |
| 4 | Bubble Bobble Part 2 (USA) | identical | `+0` | - | - | 0 | 0 | identical | |
| 4 | 8 Eyes (USA) | diverges | `+0` | 6 | 6 | 148 | 2 | stack only (0 non-stack) | `01F6:02/23, 01F8:E1/DF` |
| 4 | Isolated Warrior (USA) | diverges | `+1` | 1 | 1 | 419 | 60 | shift +1 (`sh=0`: `fd=3`, `01F2/01F4`) | 4 zp bytes `00/07, 00/73, 00/87, 00/73` |
| 4 | Rollerblade Racer (USA) | diverges | `+0` | 3 | 8 | 252 | 1 | stack only (0 non-stack) | `01FC:1C/1E` |
| 7 | Battletoads (USA) | diverges | `+0` | 15 | 15 | 600 | 4 | early non-stack | 4 zp bytes `29/4C, 4C/9C, 65/D0, 39/50` |
| 7 | Marble Madness (USA) | diverges | `+0` | 5 | 5 | 3 | 2 | stack only (0 non-stack) | `01F5:80/81, 01F8:00/03` |
| 7 | Arch Rivals - A Basketbrawl! (USA) | diverges | `+0` | 307 | 307 | 600 | 1 | post-input | 1 zp byte `10/90` |
| 7 | Battletoads-Double Dragon (USA) | diverges | `+0` | 3 | 12 | 592 | 1 | early non-stack | 1 zp byte `14/43` |
| 7 | Time Lord (USA) | diverges | `+0` | 3 | 404 | 11 | 1 | post-input | 1 zp byte `14/8A` |
| 7 | Beetlejuice (USA) | diverges | `+0` | 429 | 429 | 34 | 1 | stack first (2 non-stack) | `0120:47/49` |
| 7 | Nightmare on Elm Street, A (USA) | diverges | `+0` | 5 | 5 | 600 | 5 | early non-stack | 4 zp bytes `FF/00, FF/00, FF/10, FF/20` |

### Notable leads from the commercial batch

- **1-instruction NMI stack jitter (`$01F0-$01FF` off by ±2 bytes)**: the largest single group
  (Balloon Fight, Othello, Metroid, Spy vs Spy, Paperboy, Spy Hunter, Tiger-Heli, Alpha Mission,
  8 Eyes, Rollerblade Racer, Marble Madness, Crystalis, etc.). On Balloon Fight, frame 11 differs
  at `0x01F3: 0x6B/0x69`, frame 14 agrees completely, and frame 15 flips back — characteristic of
  sampling one dot/cycle apart on an idle wait loop before NMI fires (e.g., `sl=241 dot=0` vs
  `dot=1` or power-on CPU/PPU phase).
- **Zero `frame_0` differences**: every single game agrees on frames 0 and 1.
- **High-signal non-stack leads**: `StarTropics` (MMC6 submapper), `Battletoads`,
  `Battletoads-Double Dragon`, `Nightmare on Elm Street`, `Dragon Warrior IV`, `720 Degrees`,
  `Mega Man 3`, `Arkanoid`, `3-D WorldRunner`, `Arch Rivals`, and `Time Lord`.

## Automated CI comparison (public ROMs)

**Another emulator is not hardware.** Agreement with the libretro cores pins nothing and removes
no `UNPINNED` mark; "ratnes stands alone" is a lead, not a failure.

`.github/workflows/compare.yml` runs on every push to `main` (and `try/cmp-ci*`). It builds the
checked `ratnes` executable, fetches the public test ROMs via `tools/fetch-test-roms.sh`, builds
the pinned libretro cores (`nestopia`, `fceumm`, `quicknes`, `mesen`) and headless host via
`tools/compare/libretro/build.sh` (cached by the hash of `tools/compare/libretro/pins.json`), and
runs `tools/compare/public/run.py` across every fetched test ROM (including `AccuracyCoin` with
its menu Start press), every probe ROM in `tools/compare/probes`, and the synthetic ROMs built
with `tests/harness.py`.

The recorded classification table lives at `tests/expected/compare-public.txt`, recording:
- whole-run verdict per core (`identical`, `blips`, `differs`, `unsupported`, or `error`),
- final-state check over the last 30 aligned frames (`ok`, or `diff:<N>` with the differing byte count in the final frame), and
- each core's own test-ROM verdict (`v:<core>=...`, from `$6000` WRAM / `SAVE_RAM`, nametable fallback, or AccuracyCoin RAM) read by importing the suite's own parsers (`blargg_matrix.py`, `host_screen.py`, `accuracycoin_matrix.py`).

The job summary shows the 5×5 pairwise agreement matrix across `ratnes`, `nestopia`, `fceumm`,
`quicknes`, and `mesen`, the per-emulator pass table by suite (including AccuracyCoin's 147
sub-tests), the tests `ratnes` fails that a reference passes (and vice versa), core memory-API
exposure, and the ROMs where `ratnes` stands alone. No commercial ROM or movie of one ever runs
in CI.

When the workflow goes red after a deliberate change, inspect the diff, then run
`tools/compare/public/accept.sh [RUN_ID]` (default: latest completed `compare.yml` run on
`main`) to download the `compare-public-results` artifact into `tests/expected/compare-public.txt`,
and commit the result saying which ROMs moved. (Locally with a built `ratnes`,
`tools/compare/public/run.py --write` regenerates the same file.)
