# Sweep: ratnes against three references

> **Another emulator is not hardware.** Agreement with Mesen 2.1.1, FCEUmm, or Nestopia pins
> nothing and removes no `UNPINNED` mark. Disagreements are leads; hardware test ROMs and hardware
> documentation settle who is right.

> **Partly stale.** When this sweep ran, Mesen 2.1.1 was choosing input devices from its game
> database and from NES 2.0 headers whatever port types it was given, so a game that shipped
> with a paddle or a four-player adapter was compared with different hardware attached. At
> least two of the commercial leads below are that and nothing else (they vanish with
> `--nes.autoConfigureInput=false`, which `tools/compare` now always passes).
>
> **Each of the eleven leads has since been taken down to its first different instruction**
> in [compare-leads.md](compare-leads.md), against Mesen only. One was a defect here (the
> MMC6 RAM enables, read as MMC3's; fixed since, with a synthetic test, and not yet re-run
> against that trace). Two came from the input device Mesen attached, three from when a
> reset or the first input was applied by the harness, and five move with the power-on
> clock alignment, which no source fixes ([issue #14](https://github.com/mikolalysenko/ratnes/issues/14)).
> Read the lead counts below as what the sweep printed, not as eleven defects.

This document summarizes the multi-emulator sweep produced by `tools/compare/sweep/` on
`main` as it was after `acc8` (AccuracyCoin 146 of 147). Raw traces are deleted immediately after each
comparison; only compact per-run JSON summaries and 5-frame diff windows are retained under
`~/.cache/ratnes/work/harness/sweep/`.

No private ROM filenames or hashes from `matches.json` appear in this document: published runs are
identified by TASVideos publication ID and game title.

## Method

- **References**:
  - **Mesen 2.1.1** via `tools/compare/mesen_trace.py` (`--nes.*` explicit flags, zeroed RAM,
    `inputPolled` at scanline 241 dot 0).
  - **FCEUmm** and **Nestopia 2.0.0** via `tools/compare/libretro/trace.py` using the pinned
    commits and options in `tools/compare/libretro/pins.json` (zeroed RAM, opposite D-pad
    directions `L+R`/`U+D` allowed via option or patch).
- **Per-run offset calibration** (`tools/compare/sweep/published.py`):
  - Checks the SMB-calibrated defaults (`mesen=0`, `nestopia=0`, `fceumm=+1`) first on
    `min(frames, 2500)` frames allowing record shifts in `-2..+2`; if all three references agree
    outside the stack page (`$0100-$01FF`) across the calibration prefix, keeps those defaults.
  - Otherwise sweeps `-2..+2` for Nestopia and FCEUmm (then Mesen if needed), maximizing longest
    non-stack run before a lasting difference, then total non-stack equal frames, then raw equal
    frames, breaking ties toward `(0, 0, +1)`.
  - `ratnes` ran at `input_offset = 0`; when all three references converged to a non-zero shared
    shift `D` (with `fceumm = D + 1`), any lead appearing on controller/input bytes is flagged as
    an **`offset_mismatch`** rather than an emulation lead.
- **Definition of a lead**: a lasting difference outside `$0100-$01FF` (using the same blip filter
  as `docs/compare.md`) where the three references agree with each other and `ratnes` stands alone.
- **Builder limits**: `ratnes-fast` ran with 2 concurrent processes inside each `tools/builder.sh
  run` call (`builder_parallel.py`), capped at **60,000 frames** per run, under 10 minutes per
  chunk.

## 1. Super Mario Bros. published runs (`pads/smb`, 22 pads)

Out of 22 converted `.pad` files:
- **8 full runs** under 60,000 frames completed in this sweep (all 8 finished within the cap).
- **2 FDS runs** (`#1365`, `#7167`) are unmatched in the cartridge index (FDS not supported).
- **12 runs exceed 60,000 frames** and were not yet run in this pass (all would be capped at 60,000
  frames): `#1331` (67,579), `#1349` (67,412), `#1895` (91,953), `#1962` (67,203), `#2676` (91,303),
  `#2977` (94,369), `#3648` (71,519), `#3665` (67,157), `#3728` (67,116), `#4313` (71,437),
  `#6012` (5,788,209 — also `starts_from_savestate,subframe_input`), `#6555` (65,123).

| Pub | Branch / note | Frames | Offsets (`M/N/F/R`) | Refs agree (non-stack) | Lead | Ending (mode/world/area) |
|---:|---|---:|---|---:|---|---|
| `#1330` | warps (FCEUX 2.0.2) | 17,868 | `-1/-1/0/0` (rechecked at `0/0/+1`) | `17,866/17,867` at `0/0/+1` | none at `0/0/+1`\* | Yes: all 4 reach `02/07/03` at `17,866` (`17,867` FCEUmm) |
| `#1332` | warps, walkathon | 24,471 | `0/0/+1/0` | `24,469/24,470` | none | Yes: all 4 reach `02/07/03` at `24,469` (`24,470` FCEUmm) |
| `#1715` | warps (current) | 17,867 | `0/0/+1/0` | `17,865/17,866` | none | Yes: all 4 reach `02/07/03` at `17,865` (`17,866` FCEUmm) |
| `#4444` | minimum A presses | 37,524 | `0/0/+1/0` | `37,522/37,523` | none | Yes: all 4 reach `02/07/03` at `37,522` (`37,523` FCEUmm) |
| `#6313` | minimum presses | 20,916 | `-1/-1/0/0` (rechecked at `0/0/+1`) | `20,914/20,915` at `0/0/+1` | none at `0/0/+1`\* | Final `01/07/03` (8-4) in all 4 (movie ends before mode `02`) |
| `#6622` | warps (`pal` movie vs NTSC ROM) | 14,759 | `0/0/+1/0` | `14,753/14,758` | none | No: all 4 stay in `01/00/00` (1-1; region mismatch) |
| `#6785` | minimum presses (current) | 20,894 | `-1/-1/0/0` (rechecked at `0/0/+1`) | `20,892/20,893` at `0/0/+1` | none at `0/0/+1`\* | Final `01/07/03` (8-4) in all 4 (movie ends before mode `02`) |
| `#6972` | warps, walkathon (current) | 24,428 | `0/0/+1/0` | `24,426/24,427` | none | Yes: all 4 reach `02/07/03` at `24,426` (`24,427` FCEUmm) |

\* `#1330`, `#6313`, and `#6785` ran before the default-offset fast path was added to
`published.py`; their initial auto-calibration picked `-1/-1/0` on the idle/reset title screen
while `ratnes` ran at `0`. Re-checking all three references at `0/0/+1` matched `ratnes`'s exact
final state (`02/07/03` at `17,866`, `01/07/03`, and `01/07/03`) with zero lasting non-stack
disagreement across the three references.

## 2. Extreme runs (`pads/extreme`, 26 pads)

All **21 unique runnable runs** completed (4 skipped: `#4065` and `#4135` are mapper 5 unsupported,
`#2636` and `#5414` unmatched; `#6012` is duplicated in `smb` and skipped due to
`starts_from_savestate,subframe_input` / 5.79M frames).

| Pub | Game | M | Frames | Offsets (`M/N/F/R`) | Refs agree | Lead | Classification |
|---:|---|---:|---:|---|---:|---|---|
| `#1834` | Wizardry III: Legacy of Llylgamyn | 4 | 772 | `0/0/+1/0` | `3/771` | none | noise floor (`soft_reset`) |
| `#2601` | Mega Man | 2 | 1,929 | `-1/-1/0/0` | `1,927/1,928` | `f=8` (12b) | offset mismatch (3 zero-page bytes `08/00`; `0/0/+1`: `594/599`) |
| `#3050` | Super Mario Bros. 3 | 4 | 29,822 | `-2/-2/-1/0` | `29,791/29,821` | `f=11` (5b) | offset mismatch (4 zero-page bytes `10/00`) |
| `#3135` | Cosmo Police: Galivan | 1 | 11,031 | `-1/-1/-1/0` | `7/11,030` | `f=50` (144b) | noise floor (`soft_reset`) |
| `#3528` | Battletoads | 7 | 3,345 | `-1/-1/0/0` | `9/3,344` | `f=2344` (670b) | noise floor (refs disagree at `f=4/14`) |
| `#3930` | Shadowgate | 4 | 15,451 | `-2/-2/-1/0` | `14,591/15,450` | `f=251` (2b) | offset mismatch (2 zero-page bytes `80/00, 10/00`) |
| `#4032` | Super Mario Bros. 3 | 4 | 2,201 | `+1/+1/+2/0` | `2,194/2,200` | `f=11` (2b) | offset mismatch (2 zero-page bytes `80/00`; `0/0/+1`: `599/599`) |
| `#4468` | Final Fantasy | 1 | 5,798 | `-2/0/+1/0` | `2/5,796` | none | noise floor (`soft_reset`) |
| `#4521` | Final Fantasy II | 1 | 16,759 | `0/-2/-2/0` | `6/16,756` | **`f=4` (1b)** | **real 3v1 lead** (1 zero-page byte `00/88`, see §5) |
| `#4523` | Final Fantasy III | 4 | 21,315 | `+2/-2/-2/0` | `10/21,312` | **`f=4` (1b)** | **real 3v1 lead** (1 zero-page byte `9E/81`, see §5) |
| `#4546` | Hokuto no Ken 3 | 1 | 4,523 | `+1/-2/-1/0` | `12/4,522` | `f=3` (1b) | noise floor (`0/0/+1`: `22/599` refs agree) |
| `#4554` | Super Mario Bros. 3 | 4 | 617 | `0/0/+1/0` | `616/616` | none | clean (`subframe_input`) |
| `#4567` | Super Mario Bros. 3 | 4 | 126 | `0/0/+1/0` | `125/125` | none | clean (`subframe_input`) |
| `#5273` | Dragon Warrior | 3 | 28,092 | `0/0/+1/0` | `4/28,091` | none | noise floor (`subframe_input`) |
| `#5765` | SWAT | 2 | 2,041 | `+1/-1/0/0` | `2,030/2,039` | none | clean (`subframe_input`) |
| `#5780` | Kaettekita! Gunjin Shougi | 1 | 1,881 | `-1/-1/0/0` | `1,873/1,880` | `f=8` (3b) | offset mismatch (3 zero-page bytes `80/00`; `0/0/+1`: `596/599`) |
| `#6260` | Wizardry | 1 | 3,012 | `-1/-1/-2/0` | `0/3,010` | none | noise floor (`subframe_input,soft_reset`) |
| `#6389` | Kirby's Adventure | 4 | 2,044 | `-2/0/+1/0` | `2/2,042` | none | noise floor (`soft_reset`) |
| `#6460` | Hokuto no Ken 4 | 1 | 26,114 | `-1/-2/-1/0` | `16/26,113` | none | noise floor |
| `#7280` | Super Mario Bros. 2 (U) | 4 | 2,427 | `0/0/+1/0` | `2,425/2,426` | none | clean (`subframe_input`) |
| `#7461` | Solar Jetman | 7 | 3,325 | `+2/-1/0/0` | `4/3,322` | none | noise floor (`soft_reset`) |

## 3. Hard cases (`pads/hard_cases`, 68 supported runs)

7 additional fresh runs completed (14 unique hard-case runs covered in total including `#4567`,
`#7461`, `#3528`, `#4468`, `#6622`, `#1715`, `#6785` above; 54 longer runs remain for future
resumable passes using `tools/compare/sweep/published.py hard_cases`).

| Pub | Game | M | Frames | Offsets (`M/N/F/R`) | Refs agree | Lead | Classification |
|---:|---|---:|---:|---|---:|---|---|
| `#1915` | Indiana Jones and the Last Crusade (Taito) | 1 | 10,670 | `-1/-1/-2/0` | `1,678/10,666` | none | clean (`dropped_frame_power_cycle`) |
| `#3421` | Adventures of Lolo 2 | 4 | 7,212 | `+1/+1/+2/0` | `7,042/7,211` | `f=304` (3b) | offset mismatch (2 zero-page bytes `10/00`) |
| `#4211` | Rollerblade Racer | 4 | 15,308 | `-1/-1/0/0` | `138/15,307` | **`f=4` (3b)** | **real 3v1 lead** (3 zero-page bytes, see §5) |
| `#4349` | Marble Madness | 7 | 9,739 | `-1/-1/0/0` | `4,241/9,736` | **`f=3756` (11b)** | **real 3v1 lead** (1 frame behind refs, see §5) |
| `#4850` | Balloon Fight | 0 | 8,794 | `-2/-2/-1/0` | `8,789/8,793` | `f=16` (47b) | offset mismatch (Start timing) |
| `#4890` | Spot: The Video Game | 1 | 1,547 | `+1/0/+1/0` | `555/1,546` | none | clean |
| `#7467` | Solar Jetman | 7 | 10,686 | `+2/-1/0/0` | `4/10,683` | none | noise floor (`soft_reset`) |

## 4. All-games boot sweep (round 2: 1,702 ROMs across 16 supported mappers)

> Counts only — no commercial game names, filenames, hashes, or internals appear in this
> section. Private per-game JSONL results live under `~/.cache/ratnes/work/sweep2/`.

Using `tools/compare/sweep/boot_sweep.py` and `tools/compare/sweep/builder_boot.py`
(`ratnes-fast` built on current `main`, `max_workers=2`, 3 builder runs), every ROM in
`index.tsv` on all 16 supported mappers (`0, 1, 2, 3, 4, 7, 11, 13, 21, 22, 23, 25, 34,
66, 69, 71`) was run for **600 frames** (300 idle then Start held 1 frame every 60 frames)
with the same startup refusal, signal/crash, hang/timeout (`60 s` per ROM), pipe-error,
and `ram_changes_after_frame2` checks as round 1. All `10` ROMs whose internal RAM did not
change after frame 2 were then triaged locally against Mesen 2.1.1 (exact SHA-1 check on
frames 2 and 599): `6` were genuinely static in both emulators, and `4` were stuck in
`ratnes` only.

| Mapper | Board | Total | Booted | Active RAM | Static (both) | Stuck (ratnes) | Refused | Crash | Timeout | Error |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | NROM | 182 | 178 | 178 | 2 | 1 | 1 | 0 | 0 | 0 |
| 1 | MMC1 | 536 | 532 | 532 | 2 | 2 | 0 | 0 | 0 | 0 |
| 2 | UxROM | 211 | 211 | 211 | 0 | 0 | 0 | 0 | 0 | 0 |
| 3 | CNROM | 146 | 144 | 144 | 1 | 1 | 0 | 0 | 0 | 0 |
| 4 | MMC3/6 | 471 | 470 | 470 | 1 | 0 | 0 | 0 | 0 | 0 |
| 7 | AxROM | 37 | 37 | 37 | 0 | 0 | 0 | 0 | 0 | 0 |
| 11 | Color Dreams | 36 | 36 | 36 | 0 | 0 | 0 | 0 | 0 | 0 |
| 13 | CPROM | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 21 | VRC4a/c | 4 | 4 | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| 22 | VRC2a | 3 | 3 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| 23 | VRC2b/4e/f | 13 | 13 | 13 | 0 | 0 | 0 | 0 | 0 | 0 |
| 25 | VRC2c/4b/d | 7 | 7 | 7 | 0 | 0 | 0 | 0 | 0 | 0 |
| 34 | BNROM/NINA-001 | 6 | 6 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| 66 | GxROM | 15 | 15 | 15 | 0 | 0 | 0 | 0 | 0 | 0 |
| 69 | FME-7 | 11 | 11 | 11 | 0 | 0 | 0 | 0 | 0 | 0 |
| 71 | Camerica | 23 | 23 | 23 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Total** | | **1,702** | **1,691** | **1,691** | **6** | **4** | **1** | **0** | **0** | **0** |

Summary: **1,701 / 1,702** exited cleanly after 600 frames (`0` crashes / `SIGILL`, `0`
timeouts, `0` pipe errors), **1,697 / 1,702** booted cleanly (`1,691` active + `6`
static-in-both matching Mesen 2.1.1 frame-2 and frame-599 RAM), and **119 / 119** ROMs on
the 10 newly supported mappers (`11, 13, 21, 22, 23, 25, 34, 66, 69, 71`) booted with
changing RAM and `0` errors.

*(Booted column shows active RAM; adding the 6 static-in-both ROMs gives **1,697 / 1,702**
non-stuck, non-refused ROMs.)*

### Round 2 findings (no emulator code changed in this lane)

1. **iNES 1.0 8 KiB PRG ROM refused (`1` ROM, mapper `0`)**
   - Component: `crates/cart/src/ines.rt` (`parse`, `RomError::NoPrg`) and `src/pipe.rt`
     (`init_session`).
   - Mechanism: iNES 1.0 header byte 4 counts PRG ROM in 16 KiB units, so an 8 KiB PRG
     ROM encodes byte 4 as `0` (per <https://www.nesdev.org/wiki/INES>, NES 2.0
     exponent-multiplier notation is required for PRG sizes under 16 KiB). `cart::parse`
     rejects `prg_len == 0` with `RomError::NoPrg`, and `ratnes pipe` prints
     `ratnes: not a ROM image that ratnes can read` and exits `1`.
   - Synthetic reproduction: 16-byte iNES 1.0 header `NES\x1a\x00\x01\x00\x00` followed
     by 8 zero bytes, 8,192 bytes of `$EA`, and 8,192 zero bytes (16,400 bytes total).

2. **PPU `warming_up` cleared at `finish_frame` instead of pre-render dot 1 (`2` ROMs: `1` mapper `0`, `1` mapper `3`)**
   - Component: `crates/ppu/src/timing.rt` (`finish_frame`, already marked `UNPINNED`).
   - Mechanism: per <https://www.nesdev.org/wiki/PPU_power_up_state>, the internal reset
     signal clears at the end of VBlank (pre-render scanline dot 1). `ratnes` clears
     `ppu.warming_up` at `finish_frame` (end of the pre-render line), so writes to
     `$2000`/`$2001`/`$2005`/`$2006` during pre-render dots `1..340` are ignored. Both
     affected ROMs write `$2000` (enabling NMI) during the pre-render scanline after dot 1
     and then spin waiting for NMI to set a zero-page flag, deadlocking permanently.
   - Synthetic reproduction: mapper 0, 16 KiB PRG (`tests/harness.py: ines(prg, mapper=0)`):
     poll `$2002` bit 7 until the first VBlank, delay ~2,350 CPU cycles to land on the
     pre-render scanline after dot 1, write `$80` to `$2000`, and spin until the NMI
     handler increments `$00`. Mesen advances `$00` every frame (`[0, 0, 1, 2, 3, 4]`);
     `ratnes` ignores the `$2000` write while `warming_up` is still `true`.

3. **512 KiB MMC1 (SUROM) missing PRG A18 banking (`2` stuck ROMs, mapper `1`; `3` other 512 KiB mapper-`1` ROMs also diverged when checked against Mesen)**
   - Component: `crates/cart/src/board/mmc1.rt` (`Mmc1::cpu_read`).
   - Mechanism: per <https://www.nesdev.org/wiki/MMC1#SUROM>, on 512 KiB MMC1 cartridges
     bit 4 of the CHR bank register (`$A000-$BFFF`, and `$C000-$DFFF` in 4 KiB CHR mode)
     selects the upper or lower 256 KiB PRG-ROM half for both the switchable and fixed
     16 KiB banks. `Mmc1::cpu_read` masks `prg_bank` to 4 bits and never applies PRG A18,
     so the two 256 KiB halves cannot be selected properly (in mode 3, `$8000` stays in
     the lower half while fixed `$C000` stays at bank 31 in the upper half).
   - Synthetic reproduction: mapper 1, 512 KiB PRG (`32 × 16 KiB` banks), 0 KiB CHR.
     Place distinct markers in banks 1 and 17 at `$8000`, and in banks 15 and 31 at
     `$C100` (with identical reset code in both banks 15 and 31). Select mode 3 (`$0E`),
     write `$10` to `$A000` and `$01` to `$E000`, copy `$8000` and `$C100` to `$00/$01`,
     then write `$00` to `$A000` and copy `$8000` and `$C100` to `$02/$03`. Mesen reads
     `[$22, $BB, $11, $AA]` across both halves; `mmc1.rt` ignores bit 4 of `$A000`.

### Round 1 comparison batch (historical, 120 / 1,583 ROMs on mappers 0, 1, 2, 3, 4, 7)

First resumable batch (`commercial.py`, 600 frames each, `ratnes` vs Mesen 2.1.1; per-ROM
JSON results remain under `~/.cache/ratnes/work/harness/sweep/commercial_all/`):

| Mapper | Board | Done | Identical | Blip only | Stack only | Diverges (non-stack) | Errors | Broken in ratnes only |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | NROM | 8 | 0 | 0 | 4 | 4 | 0 | 0 |
| 1 | MMC1 | 49 | 2 | 1 | 17 | 29 | 0 | 0 |
| 2 | UxROM | 19 | 4 | 0 | 6 | 9 | 0 | 0 |
| 3 | CNROM | 15 | 1 | 0 | 4 | 10 | 0 | 0 |
| 4 | MMC3/6 | 27 | 0 | 1 | 14 | 12 | 0 | 0 |
| 7 | AxROM | 2 | 0 | 0 | 1 | 1 | 0 | 0 |
| **Total** | | **120** | **7** | **2** | **46** | **65** | **0** | **0** |

Zero ROMs in that 120-ROM batch were refused by `ratnes`, zero errored, and zero had RAM
stuck after frame 2 in `ratnes` while advancing in Mesen.

## 5. Verified 3-against-1 leads (earliest first)

Cross-checking the 15 diverging commercial ROMs from `docs/compare.md` against Mesen 2.1.1,
FCEUmm, and Nestopia filtered **8 into the reference noise floor** (`Dragon Warrior IV`,
`Battletoads`, `Battletoads-Double Dragon`, `BurgerTime`, `Bomberman`, `Zelda II`, `Arch Rivals`,
`Time Lord`), leaving **7 verified 3-against-1 leads** plus **4 from the published sweeps** (**11
total**).

### Top 10 earliest narrowed leads

All byte transitions show `ratnes / mesen / fceumm / nestopia` at aligned frame index.

1. **`Arkanoid (USA)`** (mapper 3, `docs/compare.md` commercial batch; `refs_agree = 599/599`)
   - Frame `4`, 1 byte (`n600 = 595`): one zero-page byte is `0x00` vs `0x10` in all three
     references (stays `0x00` vs `0x10` on frames 4–6).
   - Suspect: CNROM startup / bus-conflict or power-on vblank timing (`crates/cart/src/board/cnrom.rt`
     `UNPINNED` submapper 0 default; `crates/nes/src/clock.rt` `UNPINNED` access/NMI timing).

2. **`Final Fantasy II`** (mapper 1, extreme `#4521`; `refs_agree = 6/16,756`)
   - Frame `4`, 1 byte (`n600 = 2`): the game's PPUCTRL (`$2000`) shadow byte in zero page is
     `0x88, 0x88, 0x00, 0x88` on frames 2–5 in `ratnes` vs `0x88, 0x88, 0x88, 0x88` in all three references.
   - Suspect: `crates/cart/src/board/mmc1.rt` (`UNPINNED` power-on control register) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

3. **`Final Fantasy III`** (mapper 4, extreme `#4523`; `refs_agree = 10/21,312`)
   - Frame `4`, 1 byte (`n600 = 6`): one zero-page byte transitions `0x00, 0x9E, 0x9E, 0x00, 0x9E`
     on frames 2–6 in `ratnes` vs `0x00, 0x9E, 0x81, 0x8E, 0x96` in all three references.
   - Suspect: MMC3 startup/PRG-RAM or scanline-counter timing (`crates/cart/src/board/mmc3.rt`
     `UNPINNED`; `mmc3_test_2/4-scanline_timing.nes` `fail 0C` in `tests/expected/blargg.txt`).

4. **`Rollerblade Racer`** (mapper 4, hard case `#4211`; `refs_agree = 138/15,307`)
   - Frame `4`, 3 bytes (`n600 = 134`): two zero-page bytes read `0x00/0x10` and a third reads
     `0xFE/0x30`. `ratnes` is 1 frame behind all three references on frames 3–6 (`0x30` arrives at `f=5` instead of
     `f=4`).
   - Game note: sprite-only status bar with background disabled (`docs/corpus.md`).
   - Suspect: `crates/cart/src/board/mmc3.rt` (`mmc3_test_2/4-scanline_timing.nes` `fail 0C`) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

5. **`A Nightmare on Elm Street (USA)`** (mapper 7, commercial batch; `refs_agree = 573/599`)
   - Frame `5`, 5 bytes (`n600 = 568`): five zero-page bytes read `0xFF/0x00`, `0xFF/0x00`,
     `0xFF/0x10`, `0xFF/0x20`, and `0x00/0x30`. Persists identically on frames 5–7.
   - Suspect: AxROM submapper default (`crates/cart/src/board/axrom.rt` `UNPINNED`),
     controller/open-bus bits, or `Ppu::latch_decay_dots` (`UNPINNED`).

6. **`720 Degrees (USA)`** (mapper 1, commercial batch; `refs_agree = 290/598`)
   - Frame `8`, 5 bytes (`n600 = 12`): two zero-page bytes read `0x06/0xFF`, and three others read
     `0x90/0x00`, `0x08/0x00`, and `0x20/0xA0`. `ratnes` runs **1 frame behind** all three references
     (at `f=9` `ratnes` matches the refs' `f=8`).
   - Suspect: `crates/cart/src/board/mmc1.rt` (`UNPINNED` power-on control register) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

7. **`StarTropics (USA)`** (mapper 4 / MMC6, commercial batch; `refs_agree = 589/599`)
   - Frame `15`, 72 bytes (`n600 = 584`): one zero-page byte reads `0x60/0x80`, and an 8-byte
     zero-page run is zero in `ratnes` vs populated (`0x60, 0xD0, 0x80, 0xD0, ...`) in all three references.
   - Suspect: **MMC6 WRAM protection** — directly matches `mmc3_test/6-MMC6.nes` `fail 03` in
     `tests/expected/blargg.txt`.

8. **`Mega Man 3 (USA)`** (mapper 4, commercial batch; `refs_agree = 54/599`)
   - Frame `18`, 1 byte (`n600 = 34`): one zero-page byte reads `0xBE/0xBC` (steps
     `BD, BB, BE, BA, BD` vs `BB, B9, BC, B7, BB` on frames 16–20).
   - Suspect: MMC3 IRQ timing (`mmc3_test_2/4-scanline_timing.nes` `fail 0C`) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

9. **`DuckTales (USA)`** (mapper 2, commercial batch; `refs_agree = 595/599`)
   - Frame `299`, 95 bytes (`n600 = 296`): two zero-page bytes are cleared 1 frame early (`f=299` in
     `ratnes` vs `f=300` in all three refs); the next two remain `0xC9/0x95` vs `0x23/0x8E`.
   - Suspect: `crates/cart/src/board/uxrom.rt` (`UNPINNED` submapper 0) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

10. **`3-D WorldRunner (USA)`** (mapper 2, commercial batch; `refs_agree = 582/599`)
    - Frame `312`, 110 bytes (`n600 = 286`): after the frame-300 Start press, `ratnes` is **1 frame
      behind** all three references (`f=313` in `ratnes` equals `f=312` in all three refs on
      the four reported zero-page bytes: `0x08`, `0x7E`, `0xFF`, `0x01`).
    - Suspect: `crates/nes/src/clock.rt` (`UNPINNED` access/NMI sample timing) or
      `crates/cart/src/board/uxrom.rt` (`UNPINNED`).

*(11th verified lead, beyond top 10: **`Marble Madness`**, mapper 7, hard case `#4349`,
`refs_agree = 4,241/9,736`, frame `3756`, 11 bytes — `ratnes` is 1 frame behind all three
references: `f=3757` matches `f=3756` on the four reported zero-page bytes: `0x88`, `0x00`, `0x09`, `0x0B`.)*
