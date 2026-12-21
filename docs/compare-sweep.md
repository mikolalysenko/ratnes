# Sweep: ratnes against Mesen (and all-games boot sweep)

> **Another emulator is not hardware.** Agreement with Mesen 2.1.1, FCEUmm, or Nestopia pins
> nothing and removes no `UNPINNED` mark. Disagreements are leads; hardware test ROMs and hardware
> documentation settle who is right.

> **Scope note (partly rerun on current `main`).** The published TASVideos sweep, all seven
> commercial leads from [compare-leads.md](compare-leads.md), the round-2 1,702-ROM boot sweep
> (Section 4), and the targeted World 3-1 lag investigation of *Super Mario Bros.* `#1962` and
> `#3728` (Section 2, rerun on `cf0d25e` after the pre-render dot-1 warm-up fix, then swept over the
> clock-phase parameters `power-on.get-first` and `power-on.dot-offset`) have been run on
> current `main` against **Mesen 2.1.1** with `--nes.autoConfigureInput=false` and explicit
> `--timeout=<N>`. This note remains because the historical 120-ROM comparison batch against
> Mesen, the FCEUmm and Nestopia references, and 25 long (`>62k`-frame) cached publications plus
> 2 duplicate `>100k`-frame mapper-23 publications were **not** rerun in this pass. Per-game raw
> traces and JSON summaries live under `~/.cache/ratnes/work/tassweep/`.

No private ROM filenames, hashes, or commercial-game RAM/ROM addresses or disassembly appear in
this document: published runs are identified by TASVideos publication ID and game title only.

## 1. Current-main published sweep summary (vs Mesen 2.1.1)

- **Runs completed**: **71** (`64` full published TASVideos runs totaling **2,064,370 frames**
  with zero truncation — `38` `.fm2` and `26` `.bk2` — plus `7` commercial 600-frame lead
  rechecks totaling **4,200 frames**).
- **Zero crashes / zero freezes / zero job errors**: `71 / 71` runs had active RAM changes after
  frame 2 in both `ratnes` and Mesen (`ratnes-fast` on the builder, `3` builder runs total;
  `ratnes` ran at `power-on.alignment=0`, `ram=fill:00`, `input_offset=0`; Mesen ran with
  `--nes.autoConfigureInput=false`, two standard pads, `AllZeros`, fixed alignment, and explicit
  `--timeout=<N>`).
- **Zero new confirmed `ratnes` hardware defects**: the single defect from the earlier sweep
  (**StarTropics / MMC6 RAM protection**) is **confirmed fixed** (`598/600` non-stack equal,
  final frame equal; the 72-byte cartridge PRG-RAM open-bus failure at frame 15 / instruction
  26,474 is gone).
- **BK2 import check (`tools/movie/bk2_to_rnm.py`)**: agreed with `tools/compare/corpus/movies.py`
  with **0 diffs** across all 27 convertible cached `.bk2` movies and all 5 newly fetched
  mapper-11/23/69/71 `.bk2` movies. Two valid NesHawk `.bk2` edge cases discovered during the
  sweep (`#4367` empty `LogKey:`; `#4543` localized Chinese `LogKey:`) were subsequently fixed on
  `main`.
- **Harness fixes**: `tools/compare/mesen_trace.py` and `tools/compare/tracediff/runner.py` now
  pass `--timeout=<N>` to Mesen `--testrunner` (avoiding its 100 s exit-255 default);
  `SUPPORTED_MAPPERS` in `tools/compare/sweep/published.py`, `commercial.py`, and
  `tools/compare/corpus/build_manifests.py` lists all 16 supported mappers (`0, 1, 2, 3, 4, 7,
  11, 13, 21, 22, 23, 25, 34, 66, 69, 71`); `published.py` resolves `hard_cases:<game>` keys and
  `build_manifests.py` refuses cross-region name fallbacks.
- **Open harness defect**: on macOS, Mesen 2.1.1 loads and persists battery-backed `.sav` files
  in `~/Library/Application Support/Mesen2/Saves/` (ignoring `$HOME`), contaminating **11 runs**
  with non-zero stale SaveRAM (`#1834` *Wizardry III*, `#3135`, `#3930`, `#4234`, `#4468`, `#4521`,
  `#4523`, `#4546`, `#6389`, `#6460`, and commercial *StarTropics*). In `#1834`, `tracediff`
  directly caught a read from the cartridge's PRG-RAM window returning a non-zero stale byte in
  Mesen vs `$00` in `ratnes`.

### Corpus accounting

| Corpus slice | Total | Ran (full) | Skipped | Not run (`>62k` / dup) | Notes |
|---|---:|---:|---:|---:|---|
| Cached (`smb` + `extreme` + `hard_cases`) | 92 | 53 | 14 | 25 | Skipped: 9 `SubNESHawk`/`subframe_input` (incl. `#6012`), 2 binary `.fm3` (`#4064`, `#4151`), 2 PAL vs missing PAL ROM (`#2671`, `#6622`), 1 Four Score (`#2197`) |
| Newly supported mappers (`11, 13, 21, 22, 23, 25, 34, 66, 69, 71`) | 21 | 11 | 8 | 2 | Skipped: 5 legacy (`.fcm`/`.bkm`/`.fm3`: `#503`, `#905`, `#1087`, `#2655`, `#3230`), 1 Zapper (`#2189`), 2 wrong-version name matches (`#2193`, `#6038`); not run: `#7463`, `#7475` (2p twins of `#4940`) |
| **Published total** | **113** | **64** | **22** | **27** | Mappers `13, 21, 22, 25` have 0 matching current TASVideos publications; `66` has only Zapper `#2189` |

Not run in this pass (25 cached publications `>62k` frames): `#2867` (62,839), `#4267` (69,421),
`#3124` (78,030), `#3232` (80,383), `#3992` (82,930), `#3747` (83,865), `#2878` (86,113),
`#3289` (88,928), `#4715` (89,471), `#2676` (91,303), `#1895` (91,953), `#2977` (94,369),
`#1939` (104,736), `#4767` (114,912), `#4367` (126,132), `#5187` (136,742), `#1997` (146,666),
`#3254` (163,831), `#3028` (167,092), `#5294` (182,180), `#7172` (194,042), `#4425` (226,022),
`#2835` (232,996), `#2079` (252,276), `#2015` (276,307).

### Counts per mapper and per class (64 published runs)

| Mapper | Runs | `identical` | `stack_only` | `blip_only` | `diverges` | Phase / NMI / `$2002` / DMA | Phase + stale `.sav` | Harness: stale `.sav` | Harness: reset | Unresolved (no split in prefix) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 19 | 8 | 2 | 5 | 4 | 3 | 0 | 0 | 0 | 1 |
| 1 | 10 | 0 | 0 | 0 | 10 | 3 | 4 | 0 | 2 | 1 |
| 2 | 2 | 0 | 0 | 0 | 2 | 1 | 0 | 0 | 0 | 1 |
| 3 | 1 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| 4 | 13 | 0 | 2 | 0 | 11 | 2 | 1 | 1 | 2 | 5 |
| 7 | 8 | 0 | 1 | 0 | 7 | 4 | 0 | 0 | 2 | 1 |
| 11 | 4 | 0 | 0 | 1 | 3 | 3 | 0 | 0 | 0 | 0 |
| 23 | 2 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 |
| 34 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| 69 | 2 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 |
| 71 | 2 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 1 | 1 |
| **Total** | **64** | **8** | **5** | **6** | **45** | **21** | **5** | **1** | **7** | **11** |

*(Also 7 commercial lead rechecks: `2` match [`stack_only`/`blip_only`], `3` phase / NMI /
`$2002`, `1` phase + stale `.sav` [*StarTropics*], `1` unresolved past 60,000-instruction prefix
[*3-D WorldRunner*, previously traced to startup NMI in [compare-leads.md](compare-leads.md)].)*

**`power-on.alignment` probes (`0..3` on `ratnes`)**: 17 non-reset divergences were probed
directly. Seven moved with `alignment` (marked `*` in Section 3); in particular, `#4349`
(*Marble Madness*) flips from `diverges@15` (`al=0,1`) to **`stack_only` (`20/20`)** at `al=2,3`,
and `#2601` (*Mega Man*) flips from `blip@1595` (`al=0`) to **`stack_only` (`1600/1600`)** at
`al=1,2,3`.

## 2. Super Mario Bros. endings (15 full runs) and `#1962`/`#3728` World 3-1 lag analysis

- **8 / 15 `identical`** (`#1330`, `#1332`, `#1715`, `#4444`, `#6313`, `#6555`, `#6785`, `#6972`):
  all 6 runs that reach the World 8-4 ending do so on the exact same frame in both emulators;
  `#6313` and `#6785` stop identically in World 8-4 (movie ends before the ending sequence).
- **5 / 15 `blip_only`** (`#1331`, `#1349`, `#3648`, `#3665`, `#4313`): every non-stack blip
  across all 5 runs (12 single-frame, single-byte blips in 340,770 frames) is a sample-point race
  (`scanline 241 dot 0` vs `dot 1`) on one OAM-buffer byte. All 5 reach the World 8-4 ending on
  the exact same frame as Mesen.
- **2 / 15 `diverges`** (`#1962`, `#3728`, warpless): bit-for-bit identical (including stack)
  between `ratnes` (`al=0`) and Mesen baseline through World 3-1 (`f = 17,427` and `17,406`),
  where a single lag frame flips in opposite directions (`ratnes` lags in `#1962`; Mesen lags in
  `#3728`). That comparison is at `ratnes`'s default clock phase. Both runs end in `ratnes` at
  `power-on.get-first 0`, `power-on.dot-offset 2` (item 2 below).

Below, what `ratnes`, NESdev, and TASVideos establish on their own is separated from Mesen 2.1.1
probe leads.

### What `ratnes`, NESdev, and TASVideos establish

1. **`ratnes` power-on sweep on `cf0d25e` (after the `630bb33` pre-render dot-1 warm-up fix)**:
   replaying `#1962` (`67,203` frames) and `#3728` (`67,116` frames) across all four exposed
   `power-on.alignment` values (`0..3`, default `ram=fill:00` and `palette=zero`) yields **0 / 8**
   completions — and **every lag count, CPU cycle count, master clock count, and final state is
   bit-for-bit identical to `192cb6f`** (before `630bb33`), because the game polls `$2002` through
   two VBlanks before writing `$2000`/`$2001`/`$2005`/`$2006`, well past pre-render dot 1 of
   frame 0. These are the `get-first 0`, `dot-offset 0` rows of item 2, which sweeps the clock
   phases added since:

| Pub | `alignment` | Frames | Lag | CPU cycles (`cf0d25e`) | Changed vs `192cb6f`? | Reaches World 8-4 ending? |
|---:|---:|---:|---:|---:|---|---|
| `#1962` | `0`, `1` | 67,203 | 60 | 2,001,336,713 | no (exact match) | no (lags at World 3-1) |
| `#1962` | `2`, `3` | 67,203 | 86 | 2,001,336,751 | no (exact match) | no (startup VBL suppressed) |
| `#3728` | `0`, `1` | 67,116 | 69 | 1,998,745,843 | no (exact match) | no (passes 3-1; lags at World 4-3) |
| `#3728` | `2`, `3` | 67,116 | 68 | 1,998,745,806 | no (exact match) | no (startup VBL suppressed) |

   Earlier runs on `192cb6f` also tested `ram=stripes` (`al=0..3`), `ram=fill:ff` (`al=0`), and
   `palette=blargg-nes` (`al=0`) — all 12 additional runs produced identical cycle/lag counts and
   likewise did not finish (`0 / 20`). At `al=2, 3`, `ratnes` places the startup `$2002` poll on
   `(241, 1)` (`CYC: 27,391`), suppressing the first VBlank flag and shifting startup by a frame.

2. **`ratnes` clock-phase sweep (after `power-on.get-first` and `power-on.dot-offset` were
   added; [nondeterminism.md](nondeterminism.md))**: both runs replayed at every `alignment`
   (`0..3`), `get-first` (`0, 1`) and `dot-offset` (`0..2`), with `ram=fill:00` and
   `palette=zero`. "Ends" means the run reaches the World 8-4 victory sequence before its last
   frame; the frame given is the first frame at whose end the game is in that sequence in World 8
   (`ratnes run --split`). Lag is the lag-frame count over the whole movie. The last column names
   the Mesen 2.1.1 probe orbit (table below) that corresponds to the row's `get-first` and
   `dot-offset`; at `alignment 0` and `1` each row's finish or failure of both runs is that
   orbit's in Mesen (ending frames were not compared).

| `alignment` | `get-first` | `dot-offset` | `#1962` lag | `#1962` ends | `#3728` lag | `#3728` ends | Mesen orbit |
|---:|---:|---:|---:|---|---:|---|---|
| 0 | 0 | 0 | 60 | no | 69 | no | (1, B) |
| 0 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 0 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 0 | 1 | 0 | 55 | yes, frame 67,201 | 77 | no | (1, A) |
| 0 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 0 | 1 | 2 | 60 | no | 77 | no | (0, A) |
| 1 | 0 | 0 | 60 | no | 69 | no | (1, B) |
| 1 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 1 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 1 | 1 | 0 | 55 | yes, frame 67,201 | 77 | no | (1, A) |
| 1 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 1 | 1 | 2 | 60 | no | 77 | no | (0, A) |
| 2 | 0 | 0 | 86 | no | 68 | no | (1, B) |
| 2 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 2 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 2 | 1 | 0 | 86 | no | 68 | no | (1, A) |
| 2 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 2 | 1 | 2 | 60 | no | 77 | no | (0, A) |
| 3 | 0 | 0 | 86 | no | 68 | no | (1, B) |
| 3 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 3 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 3 | 1 | 0 | 86 | no | 68 | no | (1, A) |
| 3 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 3 | 1 | 2 | 60 | no | 77 | no | (0, A) |

   - **Both runs end at `get-first 0`, `dot-offset 2`, at every `alignment` `0..3`**: `#1962`
     on frame `67,201` of `67,203` and `#3728` on frame `67,114` of `67,116`. `#1962` also ends at
     `get-first 1`, `dot-offset 0` (alignments `0` and `1`), and `#3728` at `get-first 0`,
     `dot-offset 1` (every alignment). Every other setting fails.
   - **The defaults change nothing**: `alignment 0`, `get-first 0`, `dot-offset 0` reproduces item
     1's lag and CPU cycle counts exactly (`60` / `2,001,336,713` and `69` / `1,998,745,843`).
     `ratnes`'s default stays at that phase: the sweep shows which phases finish, not which phase
     a console starts in.
   - **The evidence is the console verification**: each run finished on a real console (item 4),
     so some console phase finishes each run. That a single `ratnes` phase finishes both, and that
     it is this one, is shown only by this sweep; no hardware test pins it.
   - **Alignment is a parameter in its own right**: in every row measured, `alignment 1` gives the
     same lag and outcome as `alignment 0`, and `alignment 3` the same as `alignment 2` (the CPU
     cycle totals of `alignment 0` and `1` differ by one cycle in a few rows). At the dot level
     `alignment 2` moves the CPU one dot against the PPU: `#1715`'s near-vblank `$2002` read
     at `alignment 2` with `dot-offset 1` and `2` lands on the same dots as at `alignment 0` with
     `dot-offset 0` and `1` (table below). The movie outcomes do not follow that one-dot shift:
     `#1962` ends at `alignment 2`, `dot-offset 2` but not at `alignment 0`, `dot-offset 1`. At
     `alignment 2` or `3` with `dot-offset 0`, both runs suppress the first vblank flag at startup
     (item 1) and fail; `#1715` fails there too (`10` lag frames, cause not traced).
   - **`#1715` (warps, `17,867` frames)** ends at every setting except `alignment 2` or `3` with
     `dot-offset 0`, always with `23` lag frames (ending split on frame `17,865` of `17,867` where it
     was run). Its one `$2002` read near the vblank-set dot moves with the phase. The vblank
     flag is set at `(241, 1)`; a read one or two dots later
     returns the flag, clears it and suppresses that frame's NMI in `ratnes`, and a read three
     dots later suppresses nothing:

| `alignment` | `get-first` | `dot-offset` | `#1715` lag | ends | near-vblank `$2002` read | NMI suppressed |
|---:|---:|---:|---:|---|---|---:|
| 0 | 0 | 0 | 23 | yes | `(241, 2)` | 1 |
| 0 | 0 | 1 | 23 | yes | `(241, 3)` | 1 |
| 0 | 0 | 2 | 23 | yes | `(241, 4)` | 0 |
| 0 | 1 | 0 | 23 | yes | `(241, 2)` | 1 |
| 0 | 1 | 1 | 23 | yes | `(241, 3)` | 1 |
| 0 | 1 | 2 | 23 | yes | `(241, 4)` | 0 |
| 1 | 0 | 0 | 23 | yes | `(241, 2)` | 1 |
| 1 | 0 | 1 | 23 | yes | `(241, 3)` | 1 |
| 1 | 0 | 2 | 23 | yes | `(241, 4)` | 0 |
| 1 | 1 | 0 | 23 | yes | `(241, 2)` | 1 |
| 1 | 1 | 1 | 23 | yes | `(241, 3)` | 1 |
| 1 | 1 | 2 | 23 | yes | `(241, 4)` | 0 |
| 2 | 0 | 0 | 10 | no | — | — |
| 2 | 0 | 1 | 23 | yes | `(241, 2)` | 1 |
| 2 | 0 | 2 | 23 | yes | `(241, 3)` | 1 |
| 2 | 1 | 0 | 10 | no | — | — |
| 2 | 1 | 1 | 23 | yes | `(241, 2)` | 1 |
| 2 | 1 | 2 | 23 | yes | `(241, 3)` | 1 |
| 3 | 0 | 0 | 10 | no | — | — |
| 3 | 0 | 1 | 23 | yes | `(241, 2)` | 1 |
| 3 | 0 | 2 | 23 | yes | `(241, 3)` | 1 |
| 3 | 1 | 0 | 10 | no | — | — |
| 3 | 1 | 1 | 23 | yes | `(241, 2)` | 1 |
| 3 | 1 | 2 | 23 | yes | `(241, 3)` | 1 |

3. **Power-on phase parameters (previously unexposed; NESdev rules)**:
   - **GET/PUT parity**: `Apu::power_on` (`crates/apu/src/lib.rt`) starts with
     `odd_cycle = false`, and until this change nothing else was possible. Per
     [NESdev DMA](https://www.nesdev.org/wiki/DMA), *"At power-on, whether the first CPU cycle is
     get or put is random"*; that parity decides whether an OAM DMA write (`$4014`) stalls for
     `513` or `514` CPU cycles (`3` PPU dots difference). It is now `PowerOn::get_first`.
   - **Whole-dot CPU-PPU clock phase**: `Clock::power_on` (`crates/nes/src/clock.rt`)
     reduces `alignment` mod 4 (`ppu_div = 4`), a phase within one dot, and `PowerOn` exposed no
     `0..2` whole-dot CPU-PPU startup offset. It is now `PowerOn::dot_offset`
     ([nondeterminism.md](nondeterminism.md)). Per
     [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_clock_alignment) and
     [PPU power up state](https://www.nesdev.org/wiki/PPU_power_up_state), CPU-PPU clock alignment
     is random at power-on/reset; because every NTSC CPU cycle is 3 PPU dots and every even+odd
     rendering frame pair is `178,683 = 59,561 × 3` dots (`0 mod 3`), the `(dot mod 3)` phase
     remains fixed across rendering frames, partitioning steady-state execution into **6
     `(dot mod 3, GET/PUT parity)` classes**.
   - Neither NESdev nor existing hardware test ROMs fix a single cold-power-on `(dot mod 3,
     GET/PUT)` pair; a hardware test ROM measuring `(OAM DMA parity, sprite-0 hit dot mod 3,
     $2002 VBL-suppression dot)` across power cycles and NES-001 resets is required to pin which
     of the 6 classes real front-loading consoles reach.

4. **What the TASVideos `Verified` flag asserts on `#1962` and `#3728`**:
   - TASVideos defines the `Verified` flag (`https://tasvideos.org/Movies`,
     `https://tasvideos.org/ConsoleVerification`, `https://tasvideos.org/Glossary`) simply as
     *"Console-verified TASes - movies played back on a real console"* — *"(Specifically, if it
     finishes without desyncing then it's considered verified.)"* Its requirements page
     (`https://tasvideos.org/ConsoleVerification/Recording`) is an unfinished `TODO` stub and
     codifies no rule on cold power-on vs hardware reset, console revision, or single-attempt
     determinism.
   - Both publications' actual verification records confirm that multiple attempts and non-cold
     starts are permitted:
     - `#1962` (`https://tasvideos.org/1962M`): the original 2015 verification (Forum Topic 12324,
       post `#399151`) synced on **1 of 3 attempts** (*"the second time I ran the movie it desynced
       on 2-1, and the third time it desynced 3-3"*), and the 2021 re-recording (YouTube
       `ZM8g0Ezq6yk`) explicitly started from **the console's reset pin** rather than cold power-on.
     - `#3728` (`https://tasvideos.org/3728M`): the 2018 verification (Forum Topic 20204, post
       `#470231`, YouTube `nj16Dt5hAvQ`) was played back on a **Super Mario Bros. + Duck Hunt
       multicart** (booting through a selection menu before starting the game).
   - Therefore, `Verified` on `#1962` and `#3728` means **some** real-hardware startup or reset
     alignment finishes each run — not that both necessarily share one fixed cold-power-on state,
     and not that every power-on of an unmodified NES-001 finishes either run.

### Mesen 2.1.1 probe leads (another emulator pins nothing)

The findings below rest on `tracediff` and state-edit probes in Mesen 2.1.1; treat them as leads
for the hardware test above, not as hardware truth.

- **Exact parity match on World 3-1**: flipping only Mesen's initial GET/PUT parity
  (`cpu.cycleCount = 8` instead of `7`) matches `ratnes` (`al=0`) on **all `56,782 / 56,782`
  traced World 3-1 instructions** in `#1962` (`f = 17,424..17,430`) and **all `56,254 / 56,254`**
  in `#3728` (`f = 17,403..17,409`) modulo a pure reporting offset (`cyc -1`, `dots -2`), and
  reproduces `ratnes`'s full-run cycle counts and final state. Additionally aligning the reset dot
  (`ppu.cycle = 19, cpu.cycleCount = 8`) matches all `46,566 / 46,566` startup instructions
  (`f = 0..5`). This indicates no NMI, `$2002` suppression, sprite-0 hit, OAM DMA, or controller
  strobe discrepancy between `ratnes` and Mesen on these frames once initial phase is matched.
- **First bus split and lag-flip mechanism**: with reset dots aligned, the streams first diverge
  at instruction `36,621` (frame 4) on the game's per-frame OAM DMA write (`$4014`), where
  opposite GET/PUT parity gives a `513`- against a `514`-cycle DMA (`3` PPU dots earlier in
  `ratnes` than in Mesen baseline). On World 3-1:
  - In `#1962`, being `3` dots earlier makes the sprite-0 poll (`$2002`) miss sprite 0 hit
    (`scanline 30, dot 91`) by 2 dots, forcing an extra 27-dot poll iteration that pushes the
    end-of-NMI `$2002` read past `(241, 1)` (clearing VBL and dropping NMI → lag frame).
  - In `#3728`, Mesen baseline's `3` dots later puts the end-of-NMI `$2002` read directly on
    `(241, 0)` (the 1-dot VBL-suppression edge, dropping NMI → lag frame), while `ratnes` clears
    World 3-1 and later misses the sprite-0 poll edge by 1 dot in World 4-3 (`f = 28,155`).
- **6-orbit probe table (Mesen 2.1.1 lead only)**: sweeping all six `(dot mod 3, GET/PUT parity)`
  classes via one-shot reset-entry state edits in Mesen 2.1.1 produces:

| Orbit (`dot mod 3`, GET/PUT parity) | Mesen 2.1.1 probe | `#1962` (67,203f) | `#3728` (67,116f) |
|---|---|---|---|
| `(0, A)` | `ppu.cycle=21, cpu.cycleCount=7` | fails | fails |
| `(0, B)` | `ppu.cycle=21, cpu.cycleCount=8` | finishes | finishes |
| `(1, A)` | default `25/7` (`19/7`) | finishes | fails (World 3-1 lag) |
| `(1, B)` | `25/8` (`19/8`; matches `ratnes al=0,1`) | fails (World 3-1 lag) | fails (World 4-3 lag) |
| `(2, A)` | `ppu.cycle=20, cpu.cycleCount=7` | fails | fails |
| `(2, B)` | `ppu.cycle=20, cpu.cycleCount=8` | fails | finishes |

- **Agreement with the `ratnes` phase sweep (item 2)**: at `alignment 0`, `ratnes`'s six
  `(get-first, dot-offset)` settings reproduce all 12 cells of this table, with `get-first 0` as
  `B`, `get-first 1` as `A`, and `dot-offset d` as Mesen's `dot mod 3` class `(d + 1) mod 3`.
  Two emulators agreeing is a lead, not a pin: the evidence that some phase finishes both runs is
  the console verification in item 4.

## 3. Full per-run results (published sweep vs Mesen 2.1.1)

Asterisk (`*`) marks runs where changing `ratnes`'s `power-on.alignment` (`0..3`) altered the
first differing frame or match count.

### Published TASVideos runs (64)

| Pub | Game | M | Fmt | Frames | Verdict | Equal (ns) | 1st ns | Fin | First diff (`tracediff`) | Class |
|---:|---|---:|---|---:|---|---:|---:|---|---|---|
| `#4850` | Balloon Fight | 0 | `.bk2` | 8,794 | `stack_only` | 8,793/8,794 | 8088 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#2313` | Spelunker | 0 | `.fm2` | 16,140 | `stack_only` | 16,140/16,140 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1715` | Super Mario Bros. (warps) | 0 | `.fm2` | 17,867 | `identical` | 17,867/17,867 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1330` | Super Mario Bros. (warps) | 0 | `.fm2` | 17,868 | `identical` | 17,868/17,868 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6785` | Super Mario Bros. (minimum presses) | 0 | `.fm2` | 20,894 | `identical` | 20,894/20,894 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6313` | Super Mario Bros. (minimum presses) | 0 | `.fm2` | 20,916 | `identical` | 20,916/20,916 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6972` | Super Mario Bros. (warps, walkathon) | 0 | `.fm2` | 24,428 | `identical` | 24,428/24,428 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1332` | Super Mario Bros. (warps, walkathon) | 0 | `.fm2` | 24,471 | `identical` | 24,471/24,471 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#2732` | Mario Bros. | 0 | `.fm2` | 25,660 | `diverges` | 323/25,660 | 6 | no | — | Unresolved (no split in prefix) |
| `#6017` | Mario Bros. | 0 | `.fm2` | 27,632 | `diverges` | 966/27,632 | 6 | no | `interrupt` @ `26316` | Power-on phase / NMI / `$2002` |
| `#4444` | Super Mario Bros. (minimum A presses) | 0 | `.fm2` | 37,524 | `identical` | 37,524/37,524 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6555` | Super Mario Bros. (maximum score) | 0 | `.fm2` | 65,123 | `identical` | 65,123/65,123 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#3728` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,116 | `diverges` | 17,407/67,116 | 17407 | no | `timing_drift` @ `36621` (`$4014` DMA) / W3-1 `$2002` | Power-on GET/PUT & dot phase (see §2) |
| `#3665` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,157 | `blip_only` | 67,155/67,157 | 24339 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1962` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,203 | `diverges` | 17,428/67,203 | 17428 | no | `timing_drift` @ `36621` (`$4014` DMA) / W3-1 S0H | Power-on GET/PUT & dot phase (see §2) |
| `#1349` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,412 | `blip_only` | 67,410/67,412 | 32850 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1331` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,579 | `blip_only` | 67,575/67,579 | 17216 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#4313` | Super Mario Bros. (all items) | 0 | `.fm2` | 71,437 | `blip_only` | 71,434/71,437 | 18096 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#3648` | Super Mario Bros. (all items) | 0 | `.fm2` | 71,519 | `blip_only` | 71,518/71,519 | 51498 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#4890` | Spot: The Video Game | 1 | `.bk2` | 1,547 | `diverges` | 11/1,547 | 7 | no | `bus_read` @ `50377` | Power-on phase / NMI / `$2002` |
| `#4546` | Hokuto no Ken 3: Shinseiki Souzou: Seiken Retsuden | 1 | `.bk2` | 4,523 | `diverges` | 4,517/4,523 | 6 | yes | `timing_drift` @ `7834` | Phase + stale `.sav` * |
| `#4468` | Final Fantasy | 1 | `.bk2` | 5,798 | `diverges` | 2/5,798 | 2 | no | — | Harness: soft-reset timing |
| `#1915` | Indiana Jones and the Last Crusade (Taito) | 1 | `.fm2` | 10,670 | `diverges` | 47/10,670 | 43 | no | `interrupt` @ `42537` | Power-on phase / NMI / `$2002` * |
| `#3135` | Cosmo Police: Galivan | 1 | `.fm2` | 11,031 | `diverges` | 214/11,031 | 6 | no | `timing_drift` @ `27985` | Phase + stale `.sav` |
| `#4521` | Final Fantasy II | 1 | `.fm2` | 16,759 | `diverges` | 4/16,759 | 4 | no | — | Harness: soft-reset timing |
| `#4234` | Zelda II: The Adventure of Link | 1 | `.bk2` | 19,946 | `diverges` | 19,879/19,946 | 2 | yes | — | Phase + stale `.sav` |
| `#6782` | Demon Sword | 1 | `.bk2` | 22,069 | `diverges` | 86/22,069 | 40 | no | — | Unresolved (no split in prefix) |
| `#6460` | Hokuto no Ken 4: Shichisei Haken Den — Hokuto Shinken no Kanata e | 1 | `.bk2` | 26,114 | `diverges` | 632/26,114 | 11 | no | `bus_read` @ `9126` | Phase + stale `.sav` |
| `#4543` | Teenage Mutant Ninja Turtles | 1 | `.bk2` | 56,264 | `diverges` | 292/56,264 | 2 | no | `bus_read` @ `16338` | Power-on phase / NMI / `$2002` |
| `#2601` | Mega Man | 2 | `.fm2` | 1,929 | `diverges` | 1,923/1,929 | 1595 | yes | prefix ok (30,000) | Unresolved (no split in prefix) * |
| `#3944` | Indiana Jones and the Last Crusade (UBI Soft) | 2 | `.bk2` | 29,432 | `diverges` | 1,159/29,432 | 8 | no | `interrupt` @ `35514` | Power-on phase / NMI / `$2002` |
| `#3282` | Cybernoid: The Fighting Machine | 3 | `.bk2` | 16,729 | `diverges` | 39/16,729 | 39 | no | `bus_read` @ `24753` | Power-on phase / NMI / `$2002` * |
| `#1834` | Wizardry III: Legacy of Llylgamyn | 4 | `.fm2` | 772 | `diverges` | 3/772 | 3 | no | `bus_read` @ `26835` | Harness: stale `.sav` |
| `#6389` | Kirby's Adventure | 4 | `.bk2` | 2,044 | `diverges` | 3/2,044 | 3 | no | — | Harness: soft-reset timing |
| `#3421` | Adventures of Lolo 2 | 4 | `.bk2` | 7,212 | `diverges` | 7,201/7,212 | 636 | yes | `bus_read` @ `16335` | Power-on phase / NMI / `$2002` * |
| `#4211` | Rollerblade Racer | 4 | `.bk2` | 15,308 | `stack_only` | 15,308/15,308 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#3930` | Shadowgate | 4 | `.bk2` | 15,451 | `diverges` | 1,557/15,451 | 430 | no | — | Phase + stale `.sav` |
| `#4344` | River City Ransom | 4 | `.fm2` | 18,897 | `diverges` | 18,388/18,897 | 466 | yes | — | Unresolved (no split in prefix) |
| `#4523` | Final Fantasy III | 4 | `.fm2` | 21,315 | `diverges` | 4/21,315 | 4 | no | — | Harness: soft-reset timing |
| `#2539` | River City Ransom | 4 | `.fm2` | 21,440 | `diverges` | 481/21,440 | 481 | no | — | Unresolved (no split in prefix) |
| `#3050` | Super Mario Bros. 3 | 4 | `.fm2` | 29,822 | `diverges` | 11,598/29,822 | 3302 | no | — | Unresolved (no split in prefix) |
| `#4612` | Low G Man: The Low Gravity Man | 4 | `.bk2` | 36,649 | `diverges` | 392/36,649 | 2 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` |
| `#3922` | Super Mario Bros. 3 | 4 | `.fm2` | 37,521 | `diverges` | 37,504/37,521 | 4409 | yes | — | Unresolved (no split in prefix) |
| `#7246` | The Young Indiana Jones Chronicles | 4 | `.bk2` | 38,455 | `stack_only` | 38,449/38,455 | 8318 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6892` | Super Mario Bros. 3 | 4 | `.fm2` | 45,802 | `diverges` | 45,753/45,802 | 1665 | yes | — | Unresolved (no split in prefix) |
| `#7461` | Solar Jetman: Hunt for the Golden Warpship | 7 | `.fm2` | 3,325 | `diverges` | 4/3,325 | 4 | no | — | Harness: soft-reset timing |
| `#3528` | Battletoads | 7 | `.bk2` | 3,345 | `diverges` | 15/3,345 | 15 | no | `timing_drift` @ `16351` | Power-on phase / NMI / `$2002` |
| `#4349` | Marble Madness | 7 | `.fm2` | 9,739 | `diverges` | 15/9,739 | 15 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` * |
| `#7467` | Solar Jetman: Hunt for the Golden Warpship | 7 | `.fm2` | 10,686 | `diverges` | 4/10,686 | 4 | no | — | Harness: soft-reset timing |
| `#4839` | Ironsword: Wizards & Warriors II | 7 | `.bk2` | 25,786 | `stack_only` | 25,785/25,786 | 7976 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#4610` | Time Lord | 7 | `.bk2` | 35,273 | `diverges` | 1,035/35,273 | 3 | no | `timing_drift` @ `16348` | Power-on phase / NMI / `$2002` |
| `#4271` | Battletoads | 7 | `.bk2` | 38,500 | `diverges` | 15/38,500 | 15 | no | — | Unresolved (no split in prefix) |
| `#3347` | Cobra Triangle | 7 | `.bk2` | 60,323 | `diverges` | 56,530/60,323 | 11 | yes | `timing_drift` @ `16352` | Power-on phase / NMI / `$2002` |
| `#3212` | Bible Buffet | 11 | `.bk2` | 12,818 | `diverges` | 3/12,818 | 3 | no | `bus_read` @ `24778` | Power-on phase / NMI / `$2002` |
| `#2717` | Silent Assault | 11 | `.fm2` | 19,646 | `diverges` | 98/19,646 | 9 | no | `timing_drift` @ `37800` | Power-on phase / NMI / `$2002` |
| `#4512` | Wally Bear and the NO! Gang | 11 | `.bk2` | 22,935 | `diverges` | 22,834/22,935 | 382 | yes | `bus_read` @ `18268` | Power-on phase / NMI / `$2002` |
| `#3080` | The Adventures of Captain Comic | 11 | `.fm2` | 27,061 | `blip_only` | 27,060/27,061 | 13441 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1337` | Kid Dracula | 23 | `.fm2` | 71,464 | `diverges` | 28/71,464 | 5 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` |
| `#4940` | Konami Wai Wai World | 23 | `.bk2` | 109,218 | `diverges` | 204/109,218 | 12 | no | `interrupt` @ `23825` | Power-on phase / NMI / `$2002` |
| `#3896` | Lizard | 34 | `.fm2` | 65,145 | `diverges` | 65,111/65,145 | 1134 | yes | prefix ok (50,000) | Unresolved (no split in prefix) |
| `#7070` | Gimmick! | 69 | `.bk2` | 14,263 | `diverges` | 3,210/14,263 | 110 | no | `bus_read` @ `16336` | Power-on phase / NMI / `$2002` |
| `#1546` | Gimmick! | 69 | `.fm2` | 27,912 | `diverges` | 2,340/27,912 | 10 | no | `bus_read` @ `16336` | Power-on phase / NMI / `$2002` |
| `#6341` | Micro Machines | 71 | `.bk2` | 103,107 | `diverges` | 25,174/103,107 | 6 | no | prefix ok (50,000) | Unresolved (no split in prefix) |
| `#1719` | Linus Spacehead's Cosmic Crusade | 71 | `.fm2` | 103,585 | `diverges` | 19/103,585 | 19 | no | prefix ok (50,000) | Harness: soft-reset timing |

*(Twin notes: `#2732` *Mario Bros.* shares the exact `fd=6` split of `#6017` [`interrupt` @
`26,316`]; `#4271` *Battletoads* shares the exact `fd=15` split of `#3528` [`timing_drift` @
`16,351`].)*

### Commercial lead rechecks (7, 600 frames each)

| Game | M | Frames | Verdict | Equal (ns) | 1st ns | Fin | First diff (`tracediff`) | Class |
|---|---:|---:|---|---:|---:|---|---|---|
| 720 Degrees (USA) | 1 | 600 | `diverges` | 288/600 | 8 | no | `timing_drift` @ `52296` | Power-on phase / NMI / `$2002` * |
| 3-D WorldRunner (USA) | 2 | 600 | `diverges` | 309/600 | 17 | no | prefix ok (60,000) | Unresolved (no split in prefix) |
| DuckTales (USA) | 2 | 600 | `diverges` | 4/600 | 4 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` |
| Arkanoid (USA) | 3 | 600 | `stack_only` | 600/600 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| Mega Man 3 (USA) | 4 | 600 | `diverges` | 167/600 | 6 | no | `interrupt` @ `53495` | Power-on phase / NMI / `$2002` |
| StarTropics (USA) | 4 | 600 | `diverges` | 598/600 | 5 | yes | `interrupt` @ `25351` | Phase + stale `.sav` |
| A Nightmare on Elm Street (USA) | 7 | 600 | `blip_only` | 599/600 | 518 | yes | — | Match (`identical`/`stack`/`blip`) |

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
