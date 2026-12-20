# Hardware test ROMs

This page records how every ROM in `nes-test-roms` (290 `.nes` files) plus
`AccuracyCoin` (147 sub-tests) reports its result, how ratnes checks it, and
where ratnes currently stands. The ratcheted expectation files under
`tests/expected/` are asserted by `tests/test_blargg.py`, `tests/test_host.py`,
and `tests/test_accuracycoin.py`.

## Overall summary

| Source | Total | Pass | Fail | Unsupported / Unreadable | Unjudged (with reason) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `tests/expected/blargg.txt` (`$6000` RAM protocol) | 127 | 114 | 0 | 13 | 0 |
| `tests/expected/onscreen.txt` (`--screen` text) | 72 | 71 | 1 | 0 | 0 |
| `tests/expected/pictures.txt` (`--png` / `--hash` rule) | 7 | 5 | 2 | 0 | 0 |
| `tests/expected/screen.txt` (unjudged entries) | 84 | 0 | 0 | 0 | 84 |
| **nes-test-roms total** | **290** | **190** | **3** | **13** | **84** |
| `tests/expected/accuracycoin.txt` (separate ROM) | 147 | 147 | 0 | 0 | 0 |

Note: `tests/expected/screen.txt` lists every ROM that never reports in memory, 163 of them.
The 79 that `onscreen.txt` or `pictures.txt` judges are bare paths there; the 84 that nothing
judges each carry a reason after a tab. `tools/matrix.sh` rewrites the file and keeps the
reasons.

## Known failures from the 104 previously unjudged ROMs

Of the 104 ROMs that previously had no verdict recorded:

- **13** moved to `tests/expected/onscreen.txt` (12 pass, 1 fail).
- **7** moved to `tests/expected/pictures.txt` (4 pass, 3 fail).
- **84** remain in `tests/expected/screen.txt` with a comment explaining why
  they are not automatically judged (unsupported board variant, PAL ROM whose
  iNES 1.0 header claims NTSC, peripheral required, audio waveform/ear test,
  interactive utility/game, or undocumented visual demo).

### Emulator failures found

1. **`dmc_dma_during_read4/double_2007_read.nes`** (`onscreen.txt`):
   - Output: `22 33 44 55 66 | 33 44 55 66 77 | D84F6815` on all four
     `power-on.alignment` values (`0..3`).
   - Source (`source/double_2007_read.s`) allows only `85CFD627`, `F018C287`,
     `440EF923`, or `E52F41A5` depending on CPU-PPU alignment.
   - Indicates ratnes advances the `$2007` read buffer on both consecutive reads
     of `LDA $20F7,X` (`X=$10`) rather than reproducing the hardware
     double-read suppression/glitch.

2. **`nmi_sync/demo_ntsc.nes`** (`pictures.txt`):
   - Per `nmi_sync/readme.txt` and `demo_ntsc.s`, the reference sprite lines at
     `y=119` and `y=123` start at `x=80`, and the middle monochrome-mode line
     (`y=121`) must start at `x=80..81` (1-pixel flash).
   - On frames 120–123, ratnes places the reference lines at `x=80` but draws
     `y=121` starting at `x=82..83` (at `alignment=0,1`) and `x=83..84` (at
     `alignment=2,3`): consistently 1-pixel stable, but shifted 2–3 dots right
     of the reference.

3. **`scanline/scanline.nes` and `scanline-a1/scanline.nes`** (`pictures.txt`;
   byte-identical SHA-256 `cde711acf138...`):
   - Per `scanline/scanline.asm` ("Stars Below Denote Errors"), the three right
     star blocks sit at `x=200..247` in `y=48..95`, `y=120..167`, and
     `y=192..223`; `x=192..255, y=48..239` should remain solid backdrop
     `#626262`.
   - Ratnes shows **0** error pixels on even frames (10, 60, 120) and **10**
     error pixels on odd frame 121, indicating a 1-dot odd-frame mid-scanline
     timing discrepancy.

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
| `240pee` | 240p Test Suite calibration ROMs | 1 unsupported mapper, 1 interactive menu | 2 | 0 | 0 | 1 | 1 |
| `MMC1_A12` | Interactive MMC1/A12 timing demo | Visual, controller-adjusted delay | 1 | 0 | 0 | 0 | 1 |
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
| `dmc_dma_during_read4` | DMC DMA conflicts on `$2007`/`$4016` | `--screen` text / documented CRC | 5 | 4 | 1 | 0 | 0 |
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
| `nmi_sync` | Cycle-exact NMI sync (NTSC & PAL) | `--png` line edge (`demo_pal` header is NTSC) | 2 | 0 | 1 | 0 | 1 |
| `nrom368` | NROM-368 (48 KiB PRG at `$4800-$FFFF`) | Unsupported board variant / visual banner | 2 | 0 | 0 | 0 | 2 |
| `ny2011` | New Year 2011 demo | Visual/music demo | 1 | 0 | 0 | 0 | 1 |
| `oam_read` | OAM `$2004` reads | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `oam_stress` | OAM read/write stress | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `other` | `nestest.nes` + misc demos/unsupported ROMs | Movie on both pages for `nestest`; rest unjudged | 63 | 1 | 0 | 8 | 54 |
| `pal_apu_tests` | PAL APU length & frame IRQ timing | `--screen` text verdict (`--region pal`) | 10 | 10 | 0 | 0 | 0 |
| `ppu_open_bus` | PPU open-bus decay/latch | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `ppu_read_buffer` | PPU `$2007` read buffer | `$6000` RAM protocol | 1 | 1 | 0 | 0 | 0 |
| `ppu_vbl_nmi` | VBL flag, NMI timing & suppression | `$6000` RAM protocol | 11 | 11 | 0 | 0 | 0 |
| `read_joy3` | DMC-safe joypad reading & button test | `--screen` text / `.rnm` button sequence | 4 | 4 | 0 | 0 | 0 |
| `scanline` | Mid-scanline `$2001`/`$2000`/`$2005`/`$2006` | `--png` error star column, frames 120 & 121 | 1 | 0 | 1 | 0 | 0 |
| `scanline-a1` | Identical binary to `scanline/scanline.nes` | `--png` error star column, frames 120 & 121 | 1 | 0 | 1 | 0 | 0 |
| `scrolltest` | MMC1 split-screen scroll demo | Visual demo | 1 | 0 | 0 | 0 | 1 |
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
  headers with region bit 0 (NTSC). `pal_apu_tests/` now runs with
  `--region pal` in `tests/host_screen.py`; these remaining ROMs are still
  unjudged in `screen.txt`.
- **`blargg_matrix.py` / `tools/matrix.sh`:** `blargg_matrix.py` (outside this
  change's file scope) writes bare paths to `tests/expected/screen.txt` when
  run via `tools/matrix.sh`, which would drop the comment column and re-add
  moved ROMs if run without updating `blargg_matrix.py`.
