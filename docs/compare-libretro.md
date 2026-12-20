# Comparing ratnes with libretro NES cores

> **Hardware rule:** another emulator is not hardware. Agreement across
> Mesen 2, Nestopia, FCEUmm, QuickNES, and Mesen 0.9.9 pins nothing and removes
> no `UNPINNED` mark. A disagreement among references marks the **noise floor**
> of emulator-to-emulator comparison: a place where no emulator can judge
> ratnes, and a hardware test ROM or hardware documentation must settle it.

Because Homebrew's MAME install hangs during extraction on this machine (see
[compare-mame.md](compare-mame.md)), the second, third, and additional
references are built locally from source as **libretro cores** and driven by a
minimal headless C host (`tools/compare/libretro/host.c`) using only `libc` and
`dlopen` — no Homebrew and no system installs.

## How to build and run

Works on both macOS arm64 (`.dylib`) and Linux x86-64 (`.so`, `-ldl`), used in
CI by `.github/workflows/compare.yml` (cached by the hash of `pins.json`).

```sh
# 1. Clone pinned commits, apply the 1-line SOCD patches to Nestopia and
#    Mesen 0.9.9, build all four cores and host under $RATNES_LIBRETRO_DIR
#    (default: ~/.cache/ratnes/work/mame/libretro).
tools/compare/libretro/build.sh

# 2. Capture a ramtrace-1 pair (<out>.ramtrace.gz + <out>.ramtrace.json).
python3 tools/compare/libretro/trace.py --core fceumm ROM.nes INPUT.pad \
    -o OUT_BASE --input-offset 1 [--frames N] [--opt KEY=VAL]... [--verbose]
```

Direct host CLI (writes raw 2048-byte-per-frame RAM; pass `-` for no pad file):

```sh
host CORE.dylib ROM.nes PAD OUT.ram [--input-offset D] [--frames N] \
     [--opt KEY=VAL]... [--sysdir DIR] [--savedir DIR] [--meta OUT.json] [--quiet]
```

`host.c` logs every `RETRO_ENVIRONMENT_GET_VARIABLE` request and the exact
value answered (default or `--opt` override) when `--quiet` is omitted, and
writes full `variables_queried` / `variables_available` maps into `--meta`.
`trace.py` embeds the core's name, version, pinned commit, license, observed
power-on RAM prefix, and options into `<out>.ramtrace.json`.

## Cores, commits, licenses, and options

Pins live in [tools/compare/libretro/pins.json](../tools/compare/libretro/pins.json).

| Core | Lineage | Version | Pinned commit | License | Power-on RAM (observed first 16 bytes) | `need_fullpath` | FPS |
| --- | --- | --- | --- | --- | --- | --- | ---: |
| **Nestopia** | Nestopia UE / Jolly Good (`libretro/nestopia`) | `2.0.0 d071ee0` | `d071ee07c39b5501bb7de5122beae05e11649fc6` | GPL-2.0 | `00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00` | `false` | 60.098814 |
| **FCEUmm** | FCE Ultra (`libretro/libretro-fceumm`) | `(SVN) fb919fb` | `fb919fb6fa881aaa6279b765d480220579e5c606` | GPL-2.0 | default `FF`; set to `00` via `fceumm_ramstate=fill $00` | `true` | 60.099827 |
| **QuickNES** | blargg's Nes_Emu (`libretro/QuickNES_Core`) | `1.0-WIP 26bb785` | `26bb785c9deddb66a17717b21bb4e328f03ade32` | GPL-2.0 | `FF FF FF FF FF FF FF FF F7 EF DF FF FF FF FF BF` (hardcoded) | `false` | 60.000000 |
| **Mesen (libretro)** | Mesen 1 (`libretro/Mesen`) | `0.9.9` | `db07fcfce64cb09e95b4c61bff39d94c457eeddb` | GPL-3.0 | `00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00` | `true` | 60.099827 |

### Core options set in `pins.json`

Hacks, overclocking, sprite-limit removal, Game Genie, turbo, and audio hacks
are disabled; power-on RAM is set to `$00` where configurable to match Mesen
2.1.1's default:

- **Nestopia:** `nestopia_favored_system=ntsc`, `nestopia_force_system=auto`,
  `nestopia_ram_power_state=0x00`, `nestopia_nospritelimit=disabled`,
  `nestopia_genie_distortion=disabled`, `nestopia_dmc_pop_reducer=disabled`,
  `nestopia_button_shift=disabled`.
- **FCEUmm:** `fceumm_region=Auto`, `fceumm_ramstate=fill $00` (core default is
  `fill $ff`), `fceumm_overclocking=disabled`, `fceumm_nospritelimit=disabled`,
  `fceumm_game_genie=disabled`, `fceumm_up_down_allowed=enabled` (see below),
  `fceumm_turbo_enable=None`, `fceumm_swapduty=disabled`,
  `fceumm_hdpacks=disabled`.
- **QuickNES:** `quicknes_no_sprite_limit=disabled`,
  `quicknes_up_down_allowed=enabled` (see below),
  `quicknes_turbo_enable=none`. No RAM-fill option exists: `Nes_Core.cpp:312`
  hardcodes `memset(cpu::low_mem, 0xFF, low_ram_size)` plus cleared bits.
- **Mesen 0.9.9:** `mesen_region=Auto`, `mesen_ramstate=All 0s (Default)`,
  `mesen_overclock=None`, `mesen_nospritelimit=disabled`,
  `mesen_hdpacks=disabled`, `mesen_swap_duty_cycle=disabled`,
  `mesen_disable_noise_mode_flag=disabled`.

### Simultaneous opposing D-pad directions (`L+R` / `U+D`)

`smb-warps-happylee.pad` holds **`L+R` simultaneously** starting at pad frame
195 (`RL......|........`), which real NES controller hardware (a 4021 shift
register with 8 independent switches) passes straight through. All four
libretro cores **strip `L+R` and `U+D` by default**, causing every single core
to fail in World 1-1:

- **FCEUmm** and **QuickNES** expose `fceumm_up_down_allowed` and
  `quicknes_up_down_allowed`, which `pins.json` sets to `"enabled"`.
- **Nestopia** (`source/core/api/NstApiInput.hpp:102`) defaults
  `allowSimulAxes(false)` and never exposes it as a libretro option.
- **Mesen 0.9.9** (`Core/StandardController.h:54`) checks
  `EmulationFlags::AllowInvalidInput`, which `Libretro/libretro.cpp` never sets
  or exposes. (By contrast, Mesen 2.1.1's `emu.setInput` passes `L+R` through.)

`build.sh` applies an idempotent 1-line patch to Nestopia
(`allowSimulAxes(true)`) and Mesen 0.9.9 (`SetFlags(EmulationFlags::AllowInvalidInput)`)
without touching any emulation logic.

Also note a libretro lifecycle quirk: Mesen 0.9.9 allocates `_console` inside
`retro_init()` and dereferences it inside `retro_set_video_refresh()` and
friends, so `host.c` registers video/audio/input callbacks *after*
`retro_init()`.

## Calibration on `smb-warps-happylee.pad` (17,867 frames)

Swept `--input-offset` over `-2..+2` (target ending: `$0770 == 2` and
`$075F == 7`, world 8-4). Non-listed offsets in `-2..+2` failed in World 1-1.

| Emulator | Default `--input-offset` | Runtime (17,867 f) | Ending frame | World/level transitions `(frame, mode, world-level)` |
| --- | ---: | ---: | ---: | --- |
| **Mesen 2.1.1** (reference) | `0` | 34.50 s | 17865 | `(40,1,1-1) (1942,1,1-2) (3764,1,4-1) (6040,1,4-2) (7721,1,8-1) (10811,1,8-2) (12954,1,8-3) (15055,1,8-4) (17865,2,8-4)` |
| **Mesen 0.9.9** (libretro) | `0` | 13.92 s | 17865 | exact match (0-frame offset) |
| **Nestopia 2.0.0** (libretro) | `0` | 5.98 s | 17865 | exact match (0-frame offset) |
| **FCEUmm** (libretro) | `+1` | 2.84 s | 17866 | exact match (+1-frame offset) |
| **QuickNES** (libretro) | `-1` | 1.89 s | 17864 | exact match (-1-frame offset) |

### Full frame-by-frame comparison vs Mesen 2.1.1 (SMB)

| Core | Shift | Exact matching frames | Raw diff frames | First diff (next 600 f) | Addresses at first diff | Non-OAM (`$0000-$01FF`, `$0300-$07FF`) diff frames |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| **Mesen 0.9.9** | `0` | 17,867 / 17,867 | 0 | none | — | 0 |
| **FCEUmm** | `+1` | 17,866 / 17,866 | 0 | none | — | 0 |
| **Nestopia 2.0.0** | `0` | 17,866 / 17,867 | 1 | `41` (`1`) | `$022C`: `F8` vs `00`; `$0230`: `F8` vs `00` | 0 |
| **QuickNES** | `0`\* | 0 / 17,867 | 17,867 | `0` (`600`) | all 2,048 bytes (`00` vs `FF` fill) | 17,867 (uninitialized RAM) |

\* For QuickNES aligned at its movie offset (`shift = -1`), **both**
`$0750-$077F` (frames `42..17864`) and the entire zero-page `$0000-$00FF`
(frames `45..17864`) have **0 differing frames** across the entire run. All
17,867 raw frame diffs come from QuickNES's hardcoded dirty `0xFF` RAM fill
persisting in untouched bytes.

## Comparison on 10 public test ROMs (120 frames vs Mesen 2.1.1)

Comparison searches shifts `-3..+3` and reports exact matches over the
overlapping window, first differing frame, and frame-115 diff count at best
alignment (to distinguish transient startup/timing differences from lasting
state disagreements).

| ROM | Mesen 0.9.9 | Nestopia 2.0.0 | FCEUmm | QuickNES | 5-way @ f=115 |
| --- | --- | --- | --- | --- | --- |
| `instr_test-v5/rom_singles/01-basics.nes` | `s=0` 120/120 | `s=+2` 86/118 (f=0) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen, nestopia]`, `[fceumm]`, `[quicknes]` |
| `instr_timing/rom_singles/1-instr_timing.nes` | `s=0` 94/120 (f=13) | `s=+1` 63/119 (f=0) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen, nestopia]`, `[fceumm]`, `[quicknes]` |
| `cpu_dummy_writes/cpu_dummy_writes_oam.nes` | `s=0` 104/120 (f=26) | `s=0` 16/120 (f=12) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen]`, `[nestopia]`, `[fceumm]`, `[quicknes]` |
| `cpu_interrupts_v2/rom_singles/1-cli_latency.nes` | `s=0` 120/120 | `s=0` 98/120 (f=4) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen, nestopia]`, `[fceumm]`, `[quicknes]` |
| `ppu_vbl_nmi/rom_singles/01-vbl_basics.nes` | `s=0` 59/120 (f=7) | `s=+1` 37/119 (f=0) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen]`, `[nestopia]`, `[fceumm]`, `[quicknes]` |
| `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes` | `s=0` 120/120 | `s=+3` 38/117 (f=0) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen]`, `[nestopia]`, `[fceumm]`, `[quicknes]` |
| `ppu_open_bus/ppu_open_bus.nes` | `s=0` 91/120 (f=28) | `s=+1` 31/119 (f=0) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen]`, `[nestopia]`, `[fceumm]`, `[quicknes]` |
| `ppu_read_buffer/test_ppu_read_buffer.nes` | `s=0` 114/120 (f=19) | `s=-2` 44/118 (f=2) | `s=0` 1/120 (f=1) | `s=0` 1/120 (f=1) | `[m2, mesen]`, `[nestopia]`, `[fceumm]`, `[quicknes]` |
| `apu_test/rom_singles/1-len_ctr.nes` | `s=0` 120/120 | `s=0` 97/120 (f=4) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen, nestopia]`, `[fceumm]`, `[quicknes]` |
| `mmc3_test_2/rom_singles/1-clocking.nes` | `s=0` 120/120 | `s=-1` 82/119 (f=1) | `s=0` 1/120 (f=1) | `s=0` 0/120 (f=0) | `[m2, mesen, nestopia]`, `[fceumm]`, `[quicknes]` |

### Frame-115 byte-level diffs (best shift in `-3..+3` vs Mesen 2.1.1)

| ROM | Mesen 0.9.9 | Nestopia 2.0.0 | FCEUmm | QuickNES |
| --- | --- | --- | --- | --- |
| `01-basics` | exact | exact | 1 byte (`$0200`: `16` vs `0A`) | 2 bytes (`$0200`: `16` vs `15`, `$0223`: `00` vs `FF`) |
| `1-instr_timing` | exact | exact | 5 bytes (`$000B/0C/1F/705`, `$021F`: `16` vs `0A`) | 2 bytes (`$021F`: `16` vs `15`, `$0223`: `00` vs `FF`) |
| `cpu_dummy_writes_oam` | exact | 6 bytes (`$0012-$0016`, `$01FB`) | 9 bytes (`$0012-$0016`, `$0024`...) | 8 bytes (`$0012-$0015`, `$01F9/FA`...) |
| `1-cli_latency` | exact | exact | 1 byte (`$0200`: `16` vs `0A`) | 2 bytes (`$0200`: `16` vs `15`, `$0223`: `00` vs `FF`) |
| `01-vbl_basics` | exact | 1 byte (`$01F6`: `77` vs `EB`) | 1 byte (`$0200`: `16` vs `0A`) | 3 bytes (`$01F6`, `$0200`, `$0223`) |
| `05-nmi_timing` | exact | 3 bytes (`$01F4-$01F6`) | 11 bytes (`$0012-$001E`...) | 7 bytes (`$01F5-$01F8`, `$0200`, `$0221`...) |
| `ppu_open_bus` | exact | 1 byte (`$01FD`: `35` vs `75`) | 31 bytes (`$000E-$0014`...) | 1 byte (`$0224`: `13` vs `12`) |
| `test_ppu_read_buffer` | exact | 17 bytes (`$0000-$0003`, `$0063`...) | 8 bytes (`$000A/0B/4D/8E`...) | 11 bytes (`$000A/0B/4D/62/68/69`...) |
| `1-len_ctr` | exact | exact | 1 byte (`$0200`: `16` vs `0A`) | 2 bytes (`$0200`: `16` vs `15`, `$0223`: `00` vs `FF`) |
| `1-clocking` | exact | exact | 49 bytes (`$000A-$0013`...) | 2 bytes (`$0200`: `16` vs `15`, `$0223`: `00` vs `FF`) |

## What the multi-way comparison reveals (the noise floor)

The disagreements across these five references fall cleanly into four classes:

1. **Power-on RAM fill (`QuickNES`):** QuickNES hardcodes dirty `0xFF` RAM
   (e.g., `$0223` stays `FF` on every Blargg ROM, and untouched bytes differ on
   all 17,867 frames of SMB). It still agrees identically on SMB's active
   zero-page (`$0000-$00FF`) and game-state slice (`$0750-$077F`).
2. **Startup VBlank spin count (`$0200` / `$021F` / `$0224`):** on 6 of 10
   Blargg ROMs, the only byte separating FCEUmm (`0x0A`) and QuickNES (`0x15`)
   from Mesen 2 / Mesen 0.9.9 / Nestopia (`0x16`) is a single startup timing
   byte written on frame 1 or 2 and never changed thereafter (verified on
   `01-basics` frames 0–119). A raw byte-for-byte RAM diff flags these ROMs as
   "disagreeing from frame 1" even when the game/test logic is identical.
3. **Transient frame-boundary / sampling blips (even Mesen 2 vs Mesen 0.9.9):**
   - On SMB, Nestopia differs on exactly **1** of 17,867 frames (`f=41`,
     `$022C`/`$0230`: `F8` vs `00`, matching again at `f=42`).
   - Even **Mesen 2.1.1 vs Mesen 0.9.9** differed transiently on **5 of 10**
     Blargg ROMs (`1-instr_timing`, `cpu_dummy_writes_oam`, `01-vbl_basics`,
     `ppu_open_bus`, `test_ppu_read_buffer`) before converging to exact
     equality by frame 115.
4. **Genuine emulator-to-emulator divergence on hardware edge cases:**
   - `cpu_dummy_writes_oam` and `test_ppu_read_buffer`: **all four lineages
     disagree** in active test-state/CRC bytes (`$0012-$0016`,
     `$0000-$0003`/`$000A-$000B`/`$008E`). No majority vote exists here.
   - `mmc3_test_2/1-clocking`: Mesen 2, Mesen 0.9.9, Nestopia (and QuickNES
     outside `$0200`/`$0223`) agree, while **FCEUmm diverges in 49 bytes**.
   - `ppu_open_bus` and `05-nmi_timing`: **FCEUmm diverges in 31 and 11 bytes**
     respectively while Mesen 2 and Mesen 0.9.9 agree.

**Takeaway for comparing ratnes:**
- On **commercial game logic** (SMB, 17,867 frames), Mesen 2, Mesen 0.9.9,
  Nestopia, and FCEUmm agree to within a single 2-byte OAM blip — so any
  lasting disagreement between ratnes and *all four* is a very high-signal
  lead.
- On **hardware edge-case test ROMs** (`cpu_dummy_writes_oam`,
  `test_ppu_read_buffer`, `05-nmi_timing`, `ppu_open_bus`, `mmc3_test_2`), the
  reference emulators disagree with *each other* on startup counts, stack
  phase, and even CRC state — so raw RAM comparison against references cannot
  judge ratnes there; the test ROM's own `$6000`/screen verdict (and hardware
  documentation / silicon simulation) decides.

## Full-duration CI matrix (293 public ROMs, 204,420 frames)

Measured in CI (`.github/workflows/compare.yml`, run `50553503300`, compare step
**544.3 s**, total job **12m31s**). Each ROM runs at least 600 frames, up to
its measured Blargg settle budget (900–2,600 frames for the 14 slower Blargg
ROMs), `host_screen.py`'s suite budget (`blargg_nes_cpu_test5`: 3,000;
`cpu_timing_test6`: 2,120 holding `B`; `read_joy3`: 1,800), probe registry
frames (`p06_odd_frame`: 2,400), or 4,500 frames (`AccuracyCoin`).

### 5×5 matrix: final state agrees (last 30 aligned frames identical)

| Emulator | `ratnes` | `nestopia` | `fceumm` | `quicknes` | `mesen` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `ratnes` | — | 213/281 | 82/280 | 21/280 | 218/281 |
| `nestopia` | 213/281 | — | 79/280 | 19/280 | 216/281 |
| `fceumm` | 82/280 | 79/280 | — | 25/280 | 80/280 |
| `quicknes` | 21/280 | 19/280 | 25/280 | — | 19/280 |
| `mesen` | 218/281 | 216/281 | 80/280 | 19/280 | — |

### 5×5 matrix: whole run agrees (`identical` or `blips`)

| Emulator | `ratnes` | `nestopia` | `fceumm` | `quicknes` | `mesen` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `ratnes` | — | 73/281 | 33/280 | 11/280 | 46/281 |
| `nestopia` | 73/281 | — | 33/280 | 9/280 | 49/281 |
| `fceumm` | 33/280 | 33/280 | — | 10/280 | 47/280 |
| `quicknes` | 11/280 | 9/280 | 10/280 | — | 9/280 |
| `mesen` | 46/281 | 49/281 | 47/280 | 9/280 | — |

**What the matrix says:** on final state (last 30 frames identical), `ratnes`,
`nestopia`, and `mesen` form a tight cluster — `ratnes`–`mesen` **218/281**,
`nestopia`–`mesen` **216/281**, `ratnes`–`nestopia` **213/281** — while
`fceumm` agrees with that cluster on only 79–82/280 ROMs and `quicknes` on
19–21/280 (mostly due to QuickNES's hardcoded dirty `$FF` power-on RAM fill).
On whole-run equality (`identical` or `blips`), every pair disagrees heavily
because of mid-test stack and timing jitter: `ratnes`–`nestopia` is the closest
pair (73/281), ahead of `nestopia`–`mesen` (49/281), `fceumm`–`mesen` (47/280),
and `ratnes`–`mesen` (46/281).

### Cartridge RAM (`$6000`) verdicts

Reading the `$6000` Blargg protocol verdict directly from each libretro core
is **not supported** by the current host: `tools/compare/libretro/host.c` only
queries `RETRO_MEMORY_SYSTEM_RAM` (`$0000-$07FF`), not `RETRO_MEMORY_SAVE_RAM`
(`$6000-$7FFF`), and `tools/compare/libretro/` was outside this update's scope.
Adding a `$6000` snapshot to `host.c` would enable direct comparison against
the TASVideos table quoted in [comparison.md](comparison.md).

### ROMs where `ratnes` stands alone (no fix)

- **`nes-test-roms/full_palette/full_palette.nes`** (`pass`, `alone=yes/yes`)
  and **`nes-test-roms/full_palette/full_palette_smooth.nes`** (`pass`,
  `alone=yes/yes`):
  - **Bytes & frames:** `fd=3` vs Nestopia only (`$01FF`: `0x00` vs `0x80`);
    `fld=13` vs all three `$00`-RAM cores (`$01FE`: `0x4D` vs `0x63`, `$01FF`:
    `0x00` vs `0x30`); final frame **differs by 1 byte only**: `$0200`
    (`0x44` vs `0x4A` for Nestopia and Mesen 0.9.9 at `sh=0`; `0x43` vs `0x49`
    for FCEUmm at `sh=+1`).
  - **What the ROM does:** `full_palette.s` turns rendering off, runs a
    27-cycle double-`LDA $2002` VBL-synchronization loop, and increments
    `even_frame` (`$0200`) once per frame. `ratnes` takes 6 extra frames to
    lock onto VBL, shifting `$0200` by `-6`, and then passes cleanly.
- **`nes-test-roms/other/Duelito.nes`** (`unjudged`, `alone=yes/no`):
  - **Bytes & frames:** at best shift `-3` against Nestopia, FCEUmm, and Mesen
    0.9.9, `fd=0` / `fld=0` differ in `$0001-$0006`, `$0008`, `$01FE`
    (`ratnes` already has `AF 8B 50 8B 02 02 ... 8B ... E3` at frame 3 while
    the three references are still `00` at frame 0). By the **final 30 frames**,
    all three agree identically with `ratnes` (`final_ok=True`, `last_bytes=0`).
  - **What the ROM does:** an early homebrew game (`The Duel - Readme.txt`
    notes it was tuned for NESticle). The whole-run flag reflects an early
    startup frame-count offset (>3 frames at the start) that converges before
    frame 570.
- **Additional final-state stand-alones at 600 frames:**
  - `nes-test-roms/ny2011/ny2011.nes` (`unjudged`, `alone=no/yes`,
    `alone_all4_final=yes`): diverges from frame 2 (`$00FF`: `0x00` vs `0x01`,
    `$01FB-$01FE`), ending **358 bytes** apart from **all four** cores
    (including QuickNES, which agrees identically with the other three on the
    last 30 frames).
  - `nes-test-roms/scrolltest/scroll.nes` (`unjudged`, `alone=no/yes`):
    diverges from frame 1–2 (`$0000`, `$0013-$0014`, `$01F9-$01FB`), ending
    **19–20 bytes** apart (`ratnes` stays `0x00` in `$0000-$0013` while the
    three `$00`-RAM cores agree on the final 30 frames).
