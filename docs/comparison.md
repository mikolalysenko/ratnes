# Accuracy Comparison: ratnes vs Published Emulator Results

> **Another emulator is not hardware.** Agreement with a reference emulator pins nothing
> and removes no `UNPINNED` mark. Disagreements are leads: a hardware test ROM or hardware
> documentation settles who is right.

This page places `ratnes`'s recorded test results (`tests/expected/*.txt` and
[test-roms.md](test-roms.md)) beside two published benchmarks:

1. **TASVideos NESAccuracyTests** — <https://tasvideos.org/EmulatorResources/NESAccuracyTests>
   (page last edited **2026-09-15** by `carmiker`).
2. **AccuracyCoin** — <https://github.com/100thCoin/AccuracyCoin> at pinned commit
   `df7b38b3cdd68c6af34c898960e18c58094d6a39` (2026-12-17, MIT).

## 1. TASVideos NESAccuracyTests (156 ROMs)

The TASVideos page explicitly cautions: *"This is not a definitive source of truth, and may
contain out of date information."* Version numbers are taken exactly as reported on the
page; entries marked *unknown* have no version stated in the page text or cell notes.

### Summary table (published figures + ratnes)

| Emulator / Console | Version reported on page | APU (40) | CPU (50) | Mapper (13) | PPU (45) | Misc (5) | Demo (3) | Total (156) | Grade |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| FCEUX (old-ppu) | `r2085` (in cells; old SVN revision) | 18 | 35 | 1 | 16 | 5 | 0 | 75 | 48.08% |
| FCEUX (new-ppu) | `r2085` (in cells; old SVN revision) | 18 | 34 | 2 | 25 | 5 | 0 | 84 | 53.85% |
| QuickNES | unknown | 17 | 44 | 10 | 33 | 4 | 0 | 108 | 69.23% |
| RockNES | `5.074` / `5.08` (in cells) | 34 | 27 | 11 | 42 | 4 | 3 | 121 | 77.56% |
| Famicom AV (+InviteNES) | hardware flashcart | 34 | 47 | 5 | 32 | 2 | 3 | 123 | 78.85% |
| NES (+PowerPak)** | hardware flashcart | 29 | 42 | 8 | 44 | 1 | 2 | 126 | 80.77% |
| Famicom AV (+EverDrive) | hardware flashcart | 33 | 44 | 7 | 43 | 2 | 3 | 132 | 84.62% |
| Nintendulator | `0.9.70` / `0.9.75b` (in cells) | 36 | 40 | 11 | 40 | 3 | 3 | 133 | 85.26% |
| MyNes | `4.1.4488` / `5.0 alpha` / `6.2.55` (in cells) | 32 | 47 | 10 | 41 | 4 | 3 | 137 | 87.82% |
| puNES | unknown (note references `>= 0.67` HQ audio) | 40 | 50 | 13 | 45 | 2 | 3 | 153 | 98.08% |
| Nestopia | `1.53.1` (stated in page prose) | 40 | 50 | 13 | 45 | 5 | 3 | 156 | 100% |
| Mesen | unknown (not stated on page) | 40 | 50 | 13 | 45 | 5 | 3 | 156 | 100% |
| BizHawk | `2.3` (in detail header `Bizhawk (2.3)`) | 40 | 50 | 13 | 45 | 5 | 3 | 156 | 100% |
| **ratnes** (`tests/expected/*.txt`) | working tree (detail-table match below) | **34** | **50** | **9** | **42*** | **2*** | **2** | **139 / 156** | 89.1% (94.6% of 147 judged) |

Notes:
- `**` on NES (+PowerPak) is quoted from the page: *"denotes emulators that haven't been
  tested against full_nes_palette yet."* The page also notes PowerPak fails `power_up_palette`
  and some APU tests because its menu alters power-on palette/APU state before launching a ROM.
- `*` The TASVideos detail table groups its 156 rows as APU (40), CPU (50), Mapper-specific (13),
  PPU/graphics (47), Miscellaneous (3), Demos (3), which differs slightly from the summary table's
  `ppu=45, misc=5`. In `ratnes`, **139 pass**, **7 fail**, **1 is unsupported** (`exram/mmc5exram`),
  and **9 are not matched/unjudged** in `tests/expected/` (`dmc_tests/buffer_retained`,
  `dmc_tests/latency`, `dmc_tests/status_irq`, `dmc_tests/status`, `volume_tests/volumes`,
  `scrolltest/scroll`, `tvpassfail/tv`, `PaddleTest3/PaddleTest`, and `full_nes_palette`, though
  `ratnes` passes `full_palette/full_palette.nes`).

### Tests where published tables say another emulator passes and `ratnes` does not

Every non-pass among the 147 matched rows in `tests/expected/{blargg,onscreen,pictures}.txt`
is listed below with verbatim cell text from TASVideos (page last edited 2026-09-15).

| Test ROM | `ratnes` result | FCEUX (old / new, `r2085`) | BizHawk (`2.3`) | Mesen | Nestopia (`1.53.1`) | Nintendulator | puNES | NES (+PowerPak) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `dmc_dma_during_read4/double_2007_read` | `fail 22 33 44 55 66 \| 33 44 55 66 77 \| D84F6815` | Fail / Fail | **Pass** | **Pass** | **Pass** | Pass? (0.9.70) [1] | **Pass** | Pass? |
| `exram/mmc5exram` | `unsupported` (MMC5 not implemented) | **Pass** / **Pass** | **Pass** | **Pass** | **Pass** | **Pass** (0.9.70) | **Pass** | **Pass** |
| `mmc3_irq_tests/5.MMC3_rev_A` | `fail MMC3 IRQ COUNTER REVISION A \| FAILED #3` | Fail / Fail (#2) | **Pass** | **Pass** | **Pass** | **Pass** (0.9.75b) | **Pass** | Fail |
| `mmc3_test/4-scanline_timing` | `fail 0C` | Fail / Fail (#9) | **Pass** | **Pass** | **Pass** | **Pass** (0.9.70) | **Pass** | **Pass** |
| `mmc3_test/6-MMC6` | `fail 03` | Fail / Fail (#2) | **Pass** | **Pass** | **Pass** | **Pass** (0.9.75b) | **Pass** | Fail (#2) |
| `blargg_ppu_tests_2005.09.15b/power_up_palette` | `fail $02` | Fail / Fail ($02) | **Pass** | **Pass** | **Pass** | Fail (0.9.70) | Fail ($02) | Fail (powerpak?) |
| `nmi_sync/demo_ntsc` | `fail y=121 left edge x=82..83 (expected 80..81; 2 px right of reference)` | Fail / Fail | **Pass** | **Pass** | **Pass** | Fail (0.9.75b) | Fail | **Pass** |
| `scanline/scanline` | `fail frame 120: 0 err px; frame 121: 10 err px in star column` | **Pass** / **Pass** | Fail | **Pass** | **Pass** | Fail? (0.9.70) [1] | Fail | Test |

Additional `ratnes` failures not present as separate rows in the TASVideos table:
- `mmc3_test_2/4-scanline_timing.nes` (`fail 0C`) and `mmc3_test_2/6-MMC3_alt.nes` (`fail 02`) — same MMC3 scanline / Rev A vs Rev B class as `mmc3_test`.
- `pal_apu_tests/` — 7 PAL timing failures (`04`, `05`, `06`, `07`, `08`, `10`, `11`).
- `scanline-a1/scanline.nes` — byte-identical duplicate of `scanline/scanline.nes`.

Where to look in reference emulator source (leads only; hardware tests settle who is right):
1. `double_2007_read`: Mesen / Nestopia / puNES / BizHawk (NesHawk) `$2007` rapid double-read suppression.
2. `nmi_sync/demo_ntsc`: Mesen / Nestopia / BizHawk NMI-to-rendering dot alignment.
3. `scanline/scanline`: Mesen / Nestopia odd-frame mid-scanline timing.
4. `4-scanline_timing`, `5.MMC3_rev_A`, `6-MMC6`: MMC3 scanline counter timing and revision selection (Rev A vs Rev B / MMC6).
5. `power_up_palette`: note TASVideos explicitly remarks this varies across NES revisions and tests one canonical power-up palette.

## 2. AccuracyCoin (147 sub-tests)

- **Repository / commit:** <https://github.com/100thCoin/AccuracyCoin> at
  `df7b38b3cdd68c6af34c898960e18c58094d6a39` (2026-12-17, MIT).
- **Published emulator score table:** `README.md` at this commit contains **no emulator score
  table** (it documents menu navigation, error codes, success codes, and removed tests only).
  Other third-party posts cite varying test counts (125–147) across older AccuracyCoin revisions,
  so those figures are not directly comparable to commit `df7b38b3`.
- **Local Mesen 2.1.1 check:** Running `AccuracyCoin.nes` (`df7b38b3`) via
  `Mesen --testrunner` returned empty controller tables (`emu.getInput(0..4, 0) == {}`) because
  the host's default `settings.json` has no `Nes` controller configuration, so the automated
  `Start` input did not launch the test suite. Re-running with a configured NES port 1 in the
  Mesen adapter will produce an exact version-pinned comparison.

### `ratnes` results on AccuracyCoin (`tests/expected/accuracycoin.txt`)

- **Pass:** **139 / 147** (94.6%)
- **Fail:** **8 / 147** (Note: `docs/test-roms.md` line 55 still reads *"7 of 147 sub-tests fail"*,
  which is stale relative to its own summary table and `tests/expected/accuracycoin.txt`, both of
  which record 8 failures.)

Exact error descriptions quoted from AccuracyCoin `README.md` (`df7b38b3`) for each `ratnes` failure:

| Suite / Test | `ratnes` | Meaning quoted from AccuracyCoin `README.md` (`df7b38b3`) |
| --- | --- | --- |
| `APU Registers and DMA tests / Implicit DMA Abort` | `fail 2` | *"The aborted DMAs did not spend the correct number of CPU cycles."* |
| `Advanced Background Evaluation / BG Serial In` | `fail 2` | *"Background shift registers should bring in a 1 into bit 0 when shifted. These can be drawn on screen with carefully timed writes to $2001 to enable/disable rendering to skip reloading the shift registers."* |
| `Advanced Sprite Evaluation / Frozen OAM2 Increment` | `fail 3` | *"If the OAM2 address overflows for any reason, including the end of sprite fetch where the address is incremented on dot 321, the 'OAM2 Overflowed Flag' is raised."* |
| `Advanced Sprite Evaluation / Misaligned OAM2 Address` | `fail 4` | Listed error codes in `README.md` stop at `3`; consult `AccuracyCoin.asm` at `df7b38b3` for code `4` (misaligned OAM2 address during sprite fetch with rendering toggle). |
| `Advanced Sprite Evaluation / Stale Sprite Shift Regs` | `fail 5` | *"Sprites should be drawn as soon as rendering is enabled if the shifters were reset during H-Blank, but dot 339 was during F-Blank."* |
| `PPU Misc. / $2004 Stress Test` | `fail 2` | *"Reading from $2004 (with rendering enabled) should read from the 'OAM Buffer' used during OAM Evaluation. Your results did not match the expected results of the test where OAMADDR overflows."* |
| `PPU Misc. / $2007 Stress Test` | `fail 2` | *"Reading from $2007 should set up the PPU Read Buffer two ppu cycles after the CPU Read ends... If you fail this test, you are likely reading from memory to set up the PPU Read Buffer on the wrong ppu cycle, missing dummy nametable reads during sprite fetch, or missing dummy nametable reads at the end of a scanline."* |
| `Sprite Evaluation / $2002 flag timing` | `fail 1` | *"The flags were not cleared on the correct ppu cycle."* |
