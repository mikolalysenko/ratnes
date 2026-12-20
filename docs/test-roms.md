# Hardware test ROMs

This page records how every ROM in `nes-test-roms` (290 `.nes` files) plus
`AccuracyCoin` (147 sub-tests) reports its result, how ratnes checks it, and
where ratnes currently stands. The ratcheted expectation files under
`tests/expected/` are asserted by `tests/test_blargg.py`, `tests/test_host.py`,
and `tests/test_accuracycoin.py`.

## Overall summary

| Source | Total | Pass | Fail | Unsupported / Unreadable | Unjudged (with reason) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `tests/expected/blargg.txt` (`$6000` RAM protocol) | 121 | 114 | 0 | 7 | 0 |
| `tests/expected/onscreen.txt` (`--screen` text) | 72 | 71 | 1 | 0 | 0 |
| `tests/expected/pictures.txt` (`--png` / `--hash` rule) | 11 | 8 | 3 | 0 | 0 |
| `tests/expected/screen.txt` (unjudged entries) | 86 | 0 | 0 | 0 | 86 |
| **nes-test-roms total** | **290** | **193** | **4** | **7** | **86** |
| `tests/expected/accuracycoin.txt` (separate ROM) | 147 | 147 | 0 | 0 | 0 |

Note: `tests/expected/screen.txt` lists every ROM that never reports in memory, 169 of them.
The 83 that `onscreen.txt` or `pictures.txt` judges are bare paths there; the 86 that nothing
judges each carry a reason after a tab. `tools/matrix.sh` rewrites the file and keeps the
reasons.

## Findings from previously unjudged ROMs

Of the 104 ROMs that previously had no verdict recorded:

- **13** moved to `tests/expected/onscreen.txt` (all 13 now pass).
- **11** moved to `tests/expected/pictures.txt` (8 pass, 3 fail).
- **86** remain in `tests/expected/screen.txt` with a comment explaining why
  they are not automatically judged (unsupported board variant, peripheral
  required, audio waveform/ear test, interactive utility/game, undocumented
  visual demo, or awaiting a `tests/screen_pictures.py` check).

### Emulator findings

1. **`nmi_sync/demo_pal.nes`** (`pictures.txt`; **fail** — finding pinned in `pictures.txt` and `tests/test_host.py`):
   - `demo_pal.nes` carries an untagged iNES 1.0 header (region bit 0 / NTSC)
     but targets PAL (`init_nmi_sync_pal` in `demo_pal.s`). Run with `--region pal`.
   - Per `nmi_sync/readme.txt` and `demo_pal.s`, the upper reference sprite line
     at `y=119` starts at `x=82` ("the farthest left it can ever be after
     reset") and the lower reference line at `y=123` starts at `x=84` ("the
     farthest right it can be"). The monochrome-mode line at `y=121` (loop delay
     `N = 13010` cycles; `(13010 * 16 - 1444) / 5 = 41343.2`, i.e., `y=121, x=82`)
     must start within `x=82..84`.
   - On frames 120–123 with `--region pal`, ratnes places `y=119` at `x=82` and
     `y=123` at `x=84`, but draws `y=121` starting at `x=83` on even frames
     (120, 122) and `x=81` on odd frames (121, 123) for `power-on.alignment`
     0–2 (`x=82` / `x=81` for alignment 3) — the 2-dot odd/even jitter matches
     PAL's 1.6-dot half-cycle shift, but odd frames start **1 pixel left** of
     the `x=82` upper reference line. (`crates/nes/src/clock.rt` marks PAL
     `write_at: 9` and `lines_at: 15` as `UNPINNED`.)
   - Judged by `check_nmi_sync_pal` in `tests/screen_pictures.py` (`--region pal`) and
     recorded as `fail` in `tests/expected/pictures.txt`; the `{120: 83, 121: 81, 122: 83, 123: 81}`
     output is also pinned by `PictureMatrix.test_nmi_sync_pal_finding` in `tests/test_host.py`.

2. **`dmc_dma_during_read4/double_2007_read.nes`** (`onscreen.txt`; **now passes**):
   - Previously produced `D84F6815`; now matches one of the documented CRCs
     (`85CFD627`, `F018C287`, `440EF923`, or `E52F41A5`) in `source/double_2007_read.s`.

3. **`nmi_sync/demo_ntsc.nes`** (`pictures.txt`; **now passes**):
   - Previously shifted 2–3 dots right of the `x=80` reference lines; `y=121`
     now aligns within `x=80..81` on frames 120–123.

4. **`scanline/scanline.nes` and `scanline-a1/scanline.nes`** (`pictures.txt`; **now pass**):
   - Per `scanline/scanline.asm` ("Stars Below Denote Errors"), `x=192..255, y=48..239`
     remains solid backdrop `#626262` on both frames 120 (even) and 121 (odd) after gating
     `$2001` BG/sprite enable bits where pixels leave `out_pipe` (`gate_pipe_pixel` in
     `crates/ppu/src/lib.rt`).

5. **`MMC1_A12/mmc1_a12.nes`** (`pictures.txt`; **fail**):
   - Per `MMC1_A12/mmc1_a12.asm`, sprite 0 at `Y=$85` triggers `DisplayTestBar`, which writes
     `TestConst` (`$9f`) to `$6000`, sets MMC1 reg 2 = `$10` (SNROM CHR bank 1 bit 4 disables
     PRG-RAM when PPU A12=1), enables grayscale (`$2001=$1f`), waits `Delay` (initial `16`)
     scanlines where `$6000 != $9f`, and disables grayscale. `ratnes` renders 0 grayscale rows
     (identical frame hash across frames 60, 120, 240) because `crates/cart/src/board/mmc1.rt`
     only gates PRG-RAM on `prg_bank & 0x10`, not SNROM CHR-bank bit 4 / PPU A12.

6. **`nrom368/fail368.nes`** (`pictures.txt`; **pass**):
   - Disassembly of `nrom368/fail368.nes` (`$FE01..$FF63`) shows it verifies 2 KiB RAM, then
     checks `(*(page<<8) + page) & $FF == 0` for pages `$40..$FE` starting at `$2180` (row 12,
     col 0). On a 32 KiB NROM-256 image, pages `$40..$47` are 8 white `$3F` (`HZ`) tiles,
     `$48..$7F` are 56 red `$3D` (`X`) tiles, and `$80..$FE` are 127 white `$3C` (check) tiles.
     Both `--screen` and rendered PNG tile colors match exactly.

7. **`scrolltest/scroll.nes`** (`pictures.txt`; **fail**):
   - Per `scrolltest/scroll.s` & `scrtest.pal` (byte 0 = `$0D` `BLACK`), on NTSC this draws a
     split-screen MMC1 scrolling demo (`y=0..191` scrolling left on `Right` with left-8px clip
     ON, split at `y=192`, `paneltext2` starting at `y=201` with left-8px clip OFF in `x=5..7`,
     stationary bottom panel `y=193..239`). `ratnes` renders a solid `#626262` blank screen:
     `scroll.s:75-78` calls `setupppu` (`sta $2000` with `$80`) before PPU warm-up completes
     (~29,658 cycles per `PPU_power_up_state`), so on a cold-booted 2C02G `Ppu::warmup_enabled`
     ignores it and `scroll.s` loops forever in `waitvblank2` with `nmicount = 00` (a real
     NES-001 cold-boot hang; it runs only after warm-up, e.g., flashcart menu or NES-101 reset).

### Other existing failures (already tracked)

- `blargg_ppu_tests_2005.09.15b/power_up_palette.nes` (`fail $02`)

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

## Suites in `nes-test-roms`

| Suite | What it checks | How it reports | ROMs | Pass | Fail | Unsupp. | Unjudged |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `240pee` | 240p Test Suite calibration ROMs | Interactive menus (UNROM & BNROM both boot) | 2 | 0 | 0 | 0 | 2 |
| `MMC1_A12` | MMC1/A12 WRAM-disable scanline counter test | `--png` grayscale bar, frames 120 (+ `Up` movie) | 1 | 0 | 1 | 0 | 0 |
| `PaddleTest3` | Arkanoid Vaus paddle test | Requires paddle peripheral | 1 | 0 | 0 | 0 | 1 |
| `apu_mixer` | APU DAC mixing levels | `$6000` RAM protocol | 4 | 4 | 0 | 0 | 0 |
| `apu_reset` | APU register/status state after reset | `$6000` RAM protocol | 6 | 6 | 0 | 0 | 0 |
| `apu_test` | APU length, frame counter, sweep, DMC | `$6000` RAM protocol | 9 | 9 | 0 | 0 | 0 |
| `blargg_apu_2005.07.30` | Legacy APU timing & length tests | `--screen` hex code (`$01` = pass) | 11 | 11 | 0 | 0 | 0 |
| `blargg_litewall` | NTSC raster/lightwall demos | Visual demo (no pass/fail rule) | 5 | 0 | 0 | 0 | 5 |
| `blargg_nes_cpu_test5` | Official & unofficial 6502 opcodes | `--screen` (`All tests complete`, 3000f) | 2 | 2 | 0 | 0 | 0 |
| `blargg_ppu_tests_2005.09.15b` | Legacy PPU palette, OAM, VBL, VRAM tests | `--screen` hex code (`$01` = pass) | 5 | 4 | 1 | 0 | 0 |
| `branch_timing_tests` | Branch timing and page crossing | `--screen` text verdict | 3 | 3 | 0 | 0 | 0 |
| `cpu_dummy_reads` | 6502 dummy reads | `--screen` text verdict | 1 | 1 | 0 | 0 | 0 |
| `cpu_dummy_writes` | 6502 dummy writes | `$6000` RAM protocol | 2 | 2 | 0 | 0 | 0 |
| `cpu_exec_space` | Executing code from PPU/APU space | `$6000` RAM protocol | 2 | 2 | 0 | 0 | 0 |
| `cpu_interrupts_v2` | NMI, IRQ, BRK, CLI latency & overlap | `$6000` RAM protocol | 6 | 6 | 0 | 0 | 0 |
| `cpu_reset` | CPU state & RAM after reset | `$6000` RAM protocol | 2 | 2 | 0 | 0 | 0 |
| `cpu_timing_test6` | Cycle timing for official + unofficial ops | `--screen` + `.rnm` movie holding `B` | 1 | 1 | 0 | 0 | 0 |
| `dmc_dma_during_read4` | DMC DMA conflicts on `$2007`/`$4016` | `--screen` text / documented CRC | 5 | 5 | 0 | 0 | 0 |
| `dmc_tests` | DMC waveform/status oscilloscope tests | Audio marker beep only | 4 | 0 | 0 | 0 | 4 |
| `dpcmletterbox` | DPCM IRQ top/bottom letterbox split | `--png` solid `#626262` bands, frames 120–122 | 1 | 1 | 0 | 0 | 0 |
| `exram` | MMC5 expansion RAM | Unsupported mapper (MMC5) | 1 | 0 | 0 | 1 | 0 |
| `full_palette` | Full NTSC palette & emphasis grid | `--png` (`>=180` rows, `>=200` RGB colors) | 3 | 3 | 0 | 0 | 0 |
| `instr_misc` | Misc 6502 instruction edge cases | `$6000` RAM protocol | 5 | 5 | 0 | 0 | 0 |
| `instr_test-v3` | 6502 official & unofficial opcodes | `$6000` RAM protocol | 17 | 17 | 0 | 0 | 0 |
| `instr_test-v5` | 6502 official & unofficial opcodes | `$6000` RAM protocol | 18 | 18 | 0 | 0 | 0 |
| `instr_timing` | 6502 instruction & branch timing | `$6000` RAM protocol | 3 | 3 | 0 | 0 | 0 |
| `m22chrbankingtest` | Mapper 22 (VRC2a) CHR banking | Unsupported mapper | 1 | 0 | 0 | 1 | 0 |
| `mmc3_irq_tests` | Legacy MMC3 IRQ clocking & rev A/B | `--screen` text verdict (`5.MMC3_rev_A` with `--board-revision alt`) | 6 | 6 | 0 | 0 | 0 |
| `mmc3_test` | MMC3 IRQ counter, details, rev A/B | `$6000` RAM protocol (`6-MMC6` with `--board-revision alt`) | 6 | 6 | 0 | 0 | 0 |
| `mmc3_test_2` | MMC3 IRQ counter (v2), rev A/B | `$6000` RAM protocol (`6-MMC3_alt` with `--board-revision alt`) | 6 | 6 | 0 | 0 | 0 |
| `mmc5test` | MMC5 features | Unsupported mapper (MMC5) | 1 | 0 | 0 | 1 | 0 |
| `mmc5test_v2` | MMC5 features (v2) | Unsupported mapper (MMC5) | 1 | 0 | 0 | 1 | 0 |
| `nes15-1.0.0` | Fifteen Puzzle (NTSC & PAL) | Interactive game; PAL header claims NTSC | 2 | 0 | 0 | 0 | 2 |
| `nes_instr_test` | 6502 instruction suite | `$6000` RAM protocol | 11 | 11 | 0 | 0 | 0 |
| `nmi_sync` | Cycle-exact NMI sync (NTSC & PAL) | `--png` line edge (`demo_pal` with `--region pal`) | 2 | 1 | 1 | 0 | 0 |
| `nrom368` | NROM-368 (48 KiB PRG) & NROM-256 control | `--png`/`--screen` for `fail368`; `test1` unsupported | 2 | 1 | 0 | 0 | 1 |
| `ny2011` | New Year 2011 demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `oam_read` | OAM `$2004` reads | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `oam_stress` | OAM read/write stress | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `other` | `nestest.nes` + misc demos/unsupported ROMs | Movie on both pages for `nestest`; rest unjudged | 63 | 1 | 0 | 8 | 54 |
| `pal_apu_tests` | PAL APU length & frame IRQ timing | `--screen` text verdict (`--region pal`) | 10 | 10 | 0 | 0 | 0 |
| `ppu_open_bus` | PPU open-bus decay/latch | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `ppu_read_buffer` | PPU `$2007` read buffer | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `ppu_vbl_nmi` | VBL flag, NMI timing & suppression | `$6000` RAM protocol | 11 | 11 | 0 | 0 | 0 |
| `read_joy3` | DMC-safe joypad reading & button test | `--screen` text / `.rnm` button sequence | 4 | 4 | 0 | 0 | 0 |
| `scanline` | Mid-scanline `$2001`/`$2000`/`$2005`/`$2006` | `--png` error star column, frames 120 & 121 | 1 | 1 | 0 | 0 | 0 |
| `scanline-a1` | Identical binary to `scanline/scanline.nes` | `--png` error star column, frames 120 & 121 | 1 | 1 | 0 | 0 | 0 |
| `scrolltest` | MMC1 split-screen scroll demo | `--png` split-screen + `Right` movie | 1 | 0 | 1 | 0 | 0 |
| `soundtest` | Interactive APU register sandbox | Human ear | 1 | 0 | 0 | 0 | 1 |
| `sprdma_and_dmc_dma` | OAM DMA + DMC DMA overlap timing | `$6000` RAM protocol | 2 | 2 | 0 | 0 | 0 |
| `sprite_hit_tests_2005.10.05` | Sprite 0 hit geometry & timing | `--screen` text verdict | 11 | 11 | 0 | 0 | 0 |
| `sprite_overflow_tests` | Sprite overflow flag & quirk timing | `--screen` text verdict | 5 | 5 | 0 | 0 | 0 |
| `spritecans-2011` | 64-sprite bouncing cans demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `stars_se` | Starfield/music demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `stomper` | MMC3 + SMW music visual demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `stress` | NEStress interactive menu | Human navigation; incomplete tests | 1 | 0 | 0 | 0 | 1 |
| `tutor` | NES 101 tutorial demo | Interactive example | 1 | 0 | 0 | 0 | 1 |
| `tvpassfail` | NTSC composite crosstalk & aspect ratio | Human eye / NTSC composite decoding | 1 | 0 | 0 | 0 | 1 |
| `vaus-test` | Arkanoid Vaus controller test | Requires paddle peripheral | 1 | 0 | 0 | 0 | 1 |
| `vbl_nmi_timing` | VBL/NMI timing & even/odd frames | `--screen` text verdict | 7 | 7 | 0 | 0 | 0 |
| `volume_tests` | APU nonlinear channel balance | Interactive; compare vs recordings | 1 | 0 | 0 | 0 | 1 |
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
  (`fail`, 1 px early on odd frames; also pinned in `tests/test_host.py`);
  the remaining five are unjudged because they have no documented pass/fail rule.
- **Unjudged ROMs with documented output not yet runnable:**
  - `nrom368/test1.nes`: `nrom368/test1.c` expects shifted-ASCII (`ASCII - $20`)
    text starting with `HELLO, WORLD!` in nametable 0, but the 48 KiB PRG image
    uses NROM-368 (`$4800-$FFFF`), which `crates/cart/src/board/nrom.rt` does
    not yet support (renders a blank screen).
  - `volume_tests/volumes.nes`: `volume_tests/README.txt` specifies 12 tones
    repeated with `$4011` held at `0`, `48`, and `96` (tone 12 reaching `+30`
    above each level), but asks users to compare relative volumes against
    reference `.ogg` recordings rather than defining a numeric pass/fail threshold.
  - `other/blargg_litewall-9.nes`: verified identical SHA-256 (`d6ef2a72c283`)
    to `blargg_litewall/blargg_litewall-9.nes`.
- **`blargg_matrix.py` / `tools/matrix.sh`:** `tests/blargg_matrix.py` preserves
  the reason comments in `tests/expected/screen.txt` via `load_screen_reasons`.
