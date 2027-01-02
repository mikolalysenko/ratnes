# Comparing ratnes with libretro NES cores

For 0.1.0, see the [current results](comparison.md#libretro-measurements-for-010).
The runs below record earlier builds and the checks used at the time.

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
     [--opt KEY=VAL]... [--sysdir DIR] [--savedir DIR] [--meta OUT.json] \
     [--wram-out OUT.bin] [--vram-out OUT.bin] [--blargg-reset] [--quiet]
```

`host.c` logs every `RETRO_ENVIRONMENT_GET_VARIABLE` request and the exact
value answered (default or `--opt` override) when `--quiet` is omitted, and
writes full `variables_queried` / `variables_available` maps plus memory-API
exposure (`save_ram_size`, `video_ram_size`, `mmap_wram_size`, `mmap_nt_size`,
`wram_source`, `vram_source`) into `--meta`. `--wram-out` dumps final
`$6000-$7FFF` (8 KiB) via `RETRO_ENVIRONMENT_SET_MEMORY_MAPS` or
`RETRO_MEMORY_SAVE_RAM`; `--vram-out` dumps final 2 KiB nametable RAM via
`RETRO_MEMORY_VIDEO_RAM` or `SET_MEMORY_MAPS` (`PPUNTA`/`NTARAM`).
`--blargg-reset` honors blargg's `$6000 = $81` reset request by calling
`retro_reset()` after 7 frames (~117 ms).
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

Swept `--input-offset` over `-2..+2` (target: the end condition of
[docs/optimality.md](optimality.md)). Non-listed offsets in `-2..+2` failed in World 1-1.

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
| **Nestopia 2.0.0** | `0` | 17,866 / 17,867 | 1 | `41` (`1`) | 2 OAM bytes: `F8` vs `00` | 0 |
| **QuickNES** | `0`\* | 0 / 17,867 | 17,867 | `0` (`600`) | all 2,048 bytes (`00` vs `FF` fill) | 17,867 (uninitialized RAM) |

\* For QuickNES aligned at its movie offset (`shift = -1`), **both** the
48-byte game-state slice (frames `42..17864`) and the entire zero-page `$0000-$00FF`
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
   zero-page (`$0000-$00FF`) and the 48-byte game-state slice.
2. **Startup VBlank spin count (`$0200` / `$021F` / `$0224`):** on 6 of 10
   Blargg ROMs, the only byte separating FCEUmm (`0x0A`) and QuickNES (`0x15`)
   from Mesen 2 / Mesen 0.9.9 / Nestopia (`0x16`) is a single startup timing
   byte written on frame 1 or 2 and never changed thereafter (verified on
   `01-basics` frames 0–119). A raw byte-for-byte RAM diff flags these ROMs as
   "disagreeing from frame 1" even when the game/test logic is identical.
3. **Transient frame-boundary / sampling blips (even Mesen 2 vs Mesen 0.9.9):**
   - On SMB, Nestopia differs on exactly **1** of 17,867 frames (`f=41`,
     two OAM bytes: `F8` vs `00`, matching again at `f=42`).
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

Measured in CI (`.github/workflows/compare.yml`, run `50557343641`, compare step
**456.54 s**, total job **11m01s**). Each ROM runs at least 600 frames, up to
its measured Blargg settle budget (900–2,600 frames for the 14 slower Blargg
ROMs), `host_screen.py`'s suite budget (`blargg_nes_cpu_test5`: 3,000;
`cpu_timing_test6`: 2,120 with `B` held for 120 frames then released;
`read_joy3`: 1,800), probe registry frames (`p06_odd_frame`: 2,400), or 4,500
frames (`AccuracyCoin`).

### 5×5 matrix: final state agrees (last 30 aligned frames identical)

| Emulator | `ratnes` | `nestopia` | `fceumm` | `quicknes` | `mesen` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `ratnes` | — | 213/281 | 81/280 | 21/280 | 211/281 |
| `nestopia` | 213/281 | — | 78/280 | 19/280 | 209/281 |
| `fceumm` | 81/280 | 78/280 | — | 24/280 | 79/280 |
| `quicknes` | 21/280 | 19/280 | 24/280 | — | 18/280 |
| `mesen` | 211/281 | 209/281 | 79/280 | 18/280 | — |

### 5×5 matrix: whole run agrees (`identical` or `blips`)

| Emulator | `ratnes` | `nestopia` | `fceumm` | `quicknes` | `mesen` |
| --- | ---: | ---: | ---: | ---: | ---: |
| `ratnes` | — | 73/281 | 33/280 | 11/280 | 44/281 |
| `nestopia` | 73/281 | — | 33/280 | 9/280 | 48/281 |
| `fceumm` | 33/280 | 33/280 | — | 10/280 | 47/280 |
| `quicknes` | 11/280 | 9/280 | 10/280 | — | 9/280 |
| `mesen` | 44/281 | 48/281 | 47/280 | 9/280 | — |

**What the matrix says:** on final state (last 30 frames identical), `ratnes`,
`nestopia`, and `mesen` form a tight cluster — `ratnes`–`nestopia` **213/281**,
`ratnes`–`mesen` **211/281**, `nestopia`–`mesen` **209/281** — while `fceumm`
agrees with that cluster on only 78–81/280 ROMs and `quicknes` on 18–21/280
(mostly due to QuickNES's hardcoded dirty `$FF` power-on RAM fill). On
whole-run equality (`identical` or `blips`), every pair disagrees heavily
because of mid-test stack and timing jitter: `ratnes`–`nestopia` is the closest
pair (73/281), ahead of `nestopia`–`mesen` (48/281), `fceumm`–`mesen` (47/280),
and `ratnes`–`mesen` (44/281).

### Per-emulator test-ROM verdicts (measured here)

Verdicts are computed by importing the repository's own parsers
(`tests/blargg_matrix.py::parse_outcome`, `tests/host_screen.py::classify_screen`,
and `tests/accuracycoin_matrix.py::{parse_tests,check_finished,decode_result}`).
Interactive onscreen ROMs (`cpu_timing_test6`, `read_joy3/test_buttons`,
`other/nestest`) replay `host_screen.movie_lines_for()`.

#### Core memory API exposure (libretro)

None of the four cores implements `RETRO_MEMORY_VIDEO_RAM` (`id=3`). All four
expose memory via `RETRO_ENVIRONMENT_SET_MEMORY_MAPS` (`36 | 0x10000`):

| Core | Runs | `SAVE_RAM` > 0 | `SET_MEMORY_MAPS` `$6000-$7FFF` (8K) | `VIDEO_RAM` > 0 | `SET_MEMORY_MAPS` nametable (>=2K) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `nestopia` | 281 | 6 | 114 | 0 | 281 (`PPUNTA`) |
| `fceumm` | 280 | 6 | 280 | 0 | 280 (`NTARAM`) |
| `quicknes` | 280 | 6 | 280 | 0 | 0 |
| `mesen` | 281 | 26 | 269 | 0 | 0 |

Notes on `unreadable` counts:
- **Nestopia** (`blargg.txt`: 17 unreadable): does not map `$6000-$7FFF` on
  NROM, so it falls back to `PPUNTA` screen text. Those 17 are 4 `apu_mixer`
  tone demos (no text verdict), 6 `apu_reset` + 2 `cpu_reset` ROMs waiting on
  reset (cannot trigger `--blargg-reset` without `$6000`), 4 ROMs using a
  shifted CHR font where `print_screen` outputs `0ASSED`, and
  `ppu_read_buffer` (custom CHR font).
- **Mesen 0.9.9** (`blargg.txt`: 12 unreadable, `onscreen.txt`: 72 unreadable):
  exposes no nametables, and its MMC3 initializes `_wramEnabled = 0` under
  `All 0s` power-on state while `mmc3_test` / `mmc3_test_2` write `$6000`
  without unlocking `$A001`.
- **QuickNES** (`blargg.txt`: 105 unreadable, `onscreen.txt`: 72 unreadable):
  exposes no nametables and leaves `$6000-$7FFF` unmapped on NROM; only the 9
  MMC1 multi-test ROMs report a `$6000` verdict (`5` pass, `3` fail, `1`
  timeout).
- **FCEUmm** (`blargg.txt`: 1 unreadable): `cpu_interrupts_v2/cpu_interrupts.nes`
  showed an empty screen at 900 frames. Both FCEUmm and QuickNES leave
  `AccuracyCoin` `unfinished` (`PostAllTestTally ($0037) == 0` at 4,500 frames).

#### Pass counts by suite

| Emulator | `blargg.txt` (114 judged) | `onscreen.txt` (72 judged) | `AccuracyCoin` (147 sub-tests) |
| --- | ---: | ---: | ---: |
| `ratnes` (`tests/expected`, 2026-12-20) | **114/114** (fail 0) | **72/72** (fail 0) | **147/147** (fail 0) |
| `nestopia` (`2.0.0 d071ee0`) | **97/114** (fail 0, unr 17) | **65/72** (fail 7) | **147/147** (fail 0) |
| `fceumm` (`fb919fb`) | **60/114** (fail 53, unr 1) | **32/72** (fail 40) | unfinished (`$0037=0`) |
| `quicknes` (`26bb785`) | **5/114** (fail 3, to 1, unr 105) | **0/72** (unr 72) | unfinished (`$0037=0`) |
| `mesen` (`0.9.9 db07fcf`) | **102/114** (fail 0, unr 12) | **0/72** (unr 72) | **109/147** (fail 38) |

All 7 `onscreen.txt` failures in `nestopia` are `pal_apu_tests/` (`04, 05, 06,
07, 08, 10, 11`), which fail identically on `ratnes`, `nestopia`, and `fceumm`
(`#2`, and `#3` on `08`) because their iNES headers lack a PAL region flag and
all three ran them in NTSC mode.

**What the table supports about `ratnes`:** (`ratnes` column updated 2026-12-20
from `tests/expected`; references as measured.) Against the three readable
references measured here, `ratnes` sits **ahead** of `mesen` `0.9.9` (`147/147`
vs `109/147` on AccuracyCoin) and far ahead of `fceumm` and `quicknes`, and now
passes all 6 NTSC tests that previously failed behind `nestopia` (`4` MMC3/MMC6
blargg tests, `5.MMC3_rev_A`, and `power_up_palette` under `--power-on-palette
blargg-nes`; `114/114`, `72/72`, and `147/147` with `0` failures in those three
suites). Separately, `pictures.txt` now judges 11 visual ROMs: `nrom368/fail368`
**passes**, while `MMC1_A12/mmc1_a12`, PAL `nmi_sync/demo_pal`, and
`scrolltest/scroll` **fail**. When originally measured, `ratnes` read `110/114`
and `63/72` (`62/72` and `146/147` before `double_2007_read` and `Implicit DMA
Abort` were fixed).

#### Tests `ratnes` fails that a reference passes (0 remaining; 6 previously listed)

`ratnes` column updated 2026-12-20 from `tests/expected`; references as measured. All six rows below (plus AccuracyCoin's `Implicit DMA Abort` and `double_2007_read` from the earlier run) now **pass** in `ratnes`;
`power_up_palette` passes under `--power-on-palette blargg-nes`.

| Suite | Test | `ratnes` | Passing refs | Failing refs |
| --- | --- | --- | --- | --- |
| `blargg` | `nes-test-roms/mmc3_test/4-scanline_timing.nes` | `pass` (was `fail 0C`) | 1: `nestopia` | `fceumm` (`fail 02`) |
| `blargg` | `nes-test-roms/mmc3_test/6-MMC6.nes` | `pass` (was `fail 03`) | 1: `nestopia` | `fceumm` (`fail 02`) |
| `blargg` | `nes-test-roms/mmc3_test_2/rom_singles/4-scanline_timing.nes` | `pass` (was `fail 0C`) | 1: `nestopia` | `fceumm` (`fail 02`) |
| `blargg` | `nes-test-roms/mmc3_test_2/rom_singles/6-MMC3_alt.nes` | `pass` (was `fail 02`) | 1: `nestopia` | `fceumm` (`fail 02`) |
| `onscreen` | `nes-test-roms/blargg_ppu_tests_2005.09.15b/power_up_palette.nes` | `pass` (`--power-on-palette blargg-nes`; was `fail $02`) | 1: `nestopia` | `fceumm` (`fail $02`) |
| `onscreen` | `nes-test-roms/mmc3_irq_tests/5.MMC3_rev_A.nes` | `pass` (was `fail #3`) | 1: `nestopia` | `fceumm` (`fail #2`) |

#### Tests `ratnes` passes that a reference fails (117)

- **`blargg.txt` (50):**
  - **2 refs fail (`fceumm`, `quicknes`):** `apu_test/apu_test.nes`,
    `instr_timing/instr_timing.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`.
  - **1 ref fails (`quicknes`):** `cpu_interrupts_v2/cpu_interrupts.nes`.
  - **1 ref fails (`fceumm`):** `apu_reset/{4017_timing,4017_written}`,
    `apu_test/rom_singles/{4-jitter,5-len_timing,6-irq_flag_timing}`,
    `cpu_dummy_writes/cpu_dummy_writes_oam`,
    `cpu_exec_space/test_cpu_exec_space_ppuio`,
    `cpu_interrupts_v2/rom_singles/{2-nmi_and_brk,3-nmi_and_irq,4-irq_and_dma,5-branch_delays_irq}`,
    `cpu_reset/registers`, `instr_misc/{instr_misc,rom_singles/03-dummy_reads}`,
    `instr_test-v3/{all_instrs,rom_singles/02-immediate,rom_singles/06-abs_xy}`,
    `instr_test-v5/{all_instrs,rom_singles/03-immediate,rom_singles/07-abs_xy}`,
    `instr_timing/rom_singles/1-instr_timing`,
    `mmc3_test/{1-clocking,2-details,3-A12_clocking,5-MMC3}`,
    `mmc3_test_2/rom_singles/{1-clocking,2-details,3-A12_clocking,5-MMC3}`,
    `nes_instr_test/rom_singles/{02-immediate,06-abs_xy}`,
    `oam_read/oam_read`, `oam_stress/oam_stress`, `ppu_open_bus/ppu_open_bus`,
    `ppu_read_buffer/test_ppu_read_buffer`,
    `ppu_vbl_nmi/rom_singles/{01-vbl_basics,02-vbl_set_time,03-vbl_clear_time,05-nmi_timing,06-suppression,07-nmi_on_timing,08-nmi_off_timing,09-even_odd_frames,10-even_odd_timing}`,
    `sprdma_and_dmc_dma/{sprdma_and_dmc_dma,sprdma_and_dmc_dma_512}`.
- **`onscreen.txt` (30, all `fceumm` fails):**
  `blargg_apu_2005.07.30/{04..09,11}`, `blargg_nes_cpu_test5/cpu`,
  `blargg_ppu_tests_2005.09.15b/sprite_ram`, `cpu_dummy_reads/cpu_dummy_reads`,
  `cpu_timing_test6/cpu_timing_test`,
  `dmc_dma_during_read4/{dma_2007_read,dma_4016_read}`,
  `mmc3_irq_tests/{1.Clocking,2.Details,3.A12_clocking,4.Scanline_timing,6.MMC3_rev_B}`,
  `read_joy3/count_errors_fast`,
  `sprite_hit_tests_2005.10.05/{05.left_clip,09.timing_basics}`,
  `sprite_overflow_tests/{3.Timing,4.Obscure}`,
  `vbl_nmi_timing/{1..7}`.
- **`AccuracyCoin` (37, all `mesen` `0.9.9` fails):**
  - *APU Registers and DMA tests:* `DMA + $2002 Read`, `DMA + $4015 Read`,
    `DMC DMA + OAM DMA`, `DMC DMA Bus Conflicts`, `Explicit DMA Abort`.
  - *APU Tests:* `Controller Strobing`, `Delta Modulation Channel`,
    `Frame Counter IRQ`.
  - *Advanced Background Evaluation:* `ALE + Read`, `BG Serial In`,
    `Hybrid Addresses`, `Stale BG Shift Registers`.
  - *Advanced Sprite Evaluation:* `Frozen OAM2 Increment`,
    `Misaligned OAM2 Address`, `Sprites On Scanline 0`,
    `Stale Sprite Shift Regs`.
  - *CPU Behavior / CPU Behavior 2 / CPU Interrupts:* `Open Bus`,
    `Branch Dummy Reads`, `DMC Reload Timing`, `Implied Dummy Reads`,
    `Internal Data Bus`, `JSR Edge Cases`, `Interrupt flag latency`.
  - *PPU Misc. / Sprite Evaluation:* `$2004 Stress Test`,
    `$2007 Stress Test`, `Address $2004 behavior`, `$2002 flag timing`,
    `Arbitrary Sprite zero`, `Misaligned OAM behavior`, `OAM Corruption`,
    `Suddenly Resize Sprite`.
  - *Unofficial instructions:* `$8B ANE immediate`, `$93 SHA indirect,Y`,
    `$9B SHS absolute,Y`, `$9C SHY absolute,X`, `$9E SHX absolute,Y`,
    `$9F SHA absolute,Y`.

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
  - **Since 2026-12-23 the pictures differ too**, from every other core: ratnes draws each column
    three dots further right than Mesen, evenly over the whole picture. The program changes the
    backdrop with writes to `$2006`, and on the 2C02 the colour follows some dots after the write
    (`tests/test_palette_hack.py`, from the simulated chips). The other cores show it at once.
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
- **`nes-test-roms/ny2011/ny2011.nes`** (`unjudged`, `alone=no/yes`,
  `alone_all4_final=yes`) and **`nes-test-roms/scrolltest/scroll.nes`**
  (`unjudged`, `alone=no/yes`) — **not the 4-dot PPU offset from
  [compare-trace.md](compare-trace.md):**
  - Both fail for the same reason: **the PPU power-on warmup write-ignore
    window** (`warmup_enabled = true` in `crates/ppu/src/lib.rt:97,171`,
    ignoring `$2000/$2001/$2005/$2006` writes until `finish_frame` clears
    `warming_up` at `crates/ppu/src/timing.rt:182`;
    <https://www.nesdev.org/wiki/PPU_power_up_state>). Neither is caused by the
    `+4`-dot power-on PPU dot offset (`0,21` vs `0,25` at `CYC:7`) found in
    [compare-trace.md](compare-trace.md).
  - **`ny2011.nes`:** writes `LDA #$80; STA $2000` at `$8012` (18 bytes after
    reset, during frame 0 while `warming_up` is true), calls `JSR $847E`
    (`BIT $2002` wait) at `$8015` and `$8034`, initializes music/ZP via
    `JSR $AC00` at `$805B`, and then calls `JSR $8487` (`LDA $00FF; CMP $00FF;
    BEQ $8487`) at `$815B` — **before** its only other `STA $2000` at `$816D`.
    `ratnes` ignores `$8012`, never triggers NMI (`$00FF = 0x00` vs `0x01` at
    frame 2 in Nestopia; `$01FB-$01FE` differ; `0x01FE = 0x36` is the `$8036`
    return address from `JSR $847E`), and stalls at `$815B` with `$00EC-$00EF =
    00 00 00 00` (`$0003 = 0x1D`, `$0005 = 0x35`), ending **358 bytes** apart
    from all four cores (Nestopia, FCEUmm, Mesen 0.9.9, and QuickNES all reach
    `$00EC-$00EF = 01 60 02 01`, `$00FF = 0x46`/`0x47`, `$0003 = 0x10`).
  - **`scrolltest/scroll.nes`:** immediately calls `setupppu`
    (`LDA #$80; STA $2000`) at `$C003`, then `detectntsc` → `waitvblank`, which
    spins waiting for `nmicount` (`$0000`) to increment via NMI (`INC $0000;
    RTI`). Because `ratnes` ignores that first `STA $2000`, it diverges at
    frame 1–2 (`$0000`: `0x00` vs `0x01`, `$0013-$0014`, `$01F9-$01FB`) and
    stays deadlocked with `$0000-$001C = 0x00` for all 600 frames (**20 bytes**
    from Nestopia/FCEUmm, **19 bytes** from Mesen 0.9.9, which reach `$0000 =
    0x56`/`0x57`).

## Mesen 2.1.1 comparison (public test ROMs)

> **Hardware rule:** another emulator is not hardware. A Mesen 2.1.1 verdict
> pins nothing and removes no `UNPINNED` mark.

Added as a fifth reference alongside the four libretro cores via
`tools/compare/public/mesen2.py` and `tools/compare/mesen/public_dump.lua`,
reusing `tools/compare/public/run.py`'s job list, pad files, and judges
(`_judge_blargg_wram`, `_judge_ciram_screen`, `_judge_accuracycoin_ram`, and
the same interactive movie replay for `read_joy3/test_buttons.nes` and
`other/nestest.nes`). Results are written to
[tests/expected/compare-mesen2.txt](../tests/expected/compare-mesen2.txt) and
uploaded by `.github/workflows/compare.yml` as the `compare-mesen2-results`
artifact (measured in CI run `50642237548`, **293 ROMs**, **204,420 frames**,
**298.83 s**; `0` errors, `0` unreadable, `0` timeouts, `0` unsupported).

### Pass table by suite

The `ratnes` column reflects the current `tests/expected/{blargg,onscreen,accuracycoin}.txt` expectations (`ratnes` column updated 2026-12-20 from `tests/expected`; references as measured).

| Suite | `ratnes` | `Mesen 2.1.1` |
| --- | ---: | ---: |
| `blargg.txt` (114 judged) | **114/114** (fail 0, to 0, unr 0) | **112/114** (fail 2, to 0, unr 0) |
| `onscreen.txt` (72 judged) | **72/72** (fail 0, to 0, unr 0) | **64/72** (fail 8, to 0, unr 0) |
| `AccuracyCoin` (147 sub-tests) | **147/147** (fail 0) | **128/147** (fail 19) |

Memory dumps in Mesen 2.1.1: `wram:nesDebug` answered **102/114** `blargg.txt` ROMs and `vram:nesNametableRam` answered the remaining **12/114** (the MMC3 ROMs whose `$A001` PRG-RAM enable starts cleared under `AllZeros`). All 8 blargg reset ROMs (`apu_reset/*` and `cpu_reset/*`) triggered `$6000=$81` resets (9 resets total, 2 on `4017_written.nes`) and passed.

### ROMs `ratnes` fails that Mesen 2.1.1 passes (0)

`ratnes` column updated 2026-12-20 from `tests/expected`; references as measured. `power_up_palette` now **passes** under `--power-on-palette blargg-nes`. The three newly judged `pictures.txt` failures (`MMC1_A12/mmc1_a12`, PAL `nmi_sync/demo_pal`, and `scrolltest/scroll`) and newly passing `nrom368/fail368` are all **unjudged** (`mesen2=-`) in `tests/expected/compare-mesen2.txt`.

| Suite | Test | `ratnes` | `Mesen 2.1.1` | Source |
| --- | --- | --- | --- | --- |
| `onscreen` | `nes-test-roms/blargg_ppu_tests_2005.09.15b/power_up_palette.nes` | `pass` (`--power-on-palette blargg-nes`; was `fail $02`) | `pass` | `vram:nesNametableRam` |

### ROMs and sub-tests `ratnes` passes that Mesen 2.1.1 fails (29)

All 10 `blargg.txt` / `onscreen.txt` entries below differ because `ratnes`'s
expected files were produced with per-ROM overrides in
`tests/blargg_matrix.py` and `tests/host_screen.py` (`--board-revision alt`
for the three MMC3A/alt tests; `--region pal` for the seven untagged
`pal_apu_tests/` ROMs), whereas Mesen 2.1.1 ran with header region and default
MMC3 revision (matching how `compare-public.yml` runs the libretro cores).
The 19 `AccuracyCoin` sub-tests have no per-ROM overrides.

| Suite | Test | `ratnes` | `Mesen 2.1.1` | Source |
| --- | --- | --- | --- | --- |
| `blargg` | `nes-test-roms/mmc3_test/6-MMC6.nes` | `pass` | `fail IRQ shouldn't occur when \| reloading after counter \| normally reaches 0 \| 6-MMC6 \| Failed #3` | `vram:nesNametableRam` |
| `blargg` | `nes-test-roms/mmc3_test_2/rom_singles/6-MMC3_alt.nes` | `pass` | `fail IRQ shouldn't be set when \| reloading to 0 due to counter \| naturally reaching 0 \| previously \| 6-MMC3_alt \| Failed #2` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/mmc3_irq_tests/5.MMC3_rev_A.nes` | `pass` | `fail MMC3 IRQ COUNTER REVISION A \| FAILED #3` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/pal_apu_tests/04.clock_jitter.nes` | `pass` | `fail APU CLOCK JITTER \| FAILED: #2` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/pal_apu_tests/05.len_timing_mode0.nes` | `pass` | `fail APU MODE 0 LENGTH TIMING \| FAILED: #2` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/pal_apu_tests/06.len_timing_mode1.nes` | `pass` | `fail APU MODE 1 LENGTH TIMING \| FAILED: #2` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/pal_apu_tests/07.irq_flag_timing.nes` | `pass` | `fail APU FRAME IRQ FLAG TIMING \| FAILED: #2` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/pal_apu_tests/08.irq_timing.nes` | `pass` | `fail APU FRAME IRQ TIMING \| FAILED: #3` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/pal_apu_tests/10.len_halt_timing.nes` | `pass` | `fail APU LENGTH HALT TIMING \| FAILED: #2` | `vram:nesNametableRam` |
| `onscreen` | `nes-test-roms/pal_apu_tests/11.len_reload_timing.nes` | `pass` | `fail APU LENGTH RELOAD TIMING \| FAILED: #2` | `vram:nesNametableRam` |
| `accuracycoin` | `AccuracyCoin / APU Registers and DMA tests / DMC DMA Bus Conflicts` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Background Evaluation / ALE + Read` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Background Evaluation / BG Serial In` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Background Evaluation / Hybrid Addresses` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Background Evaluation / Stale BG Shift Registers` | `pass` | `fail 3` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Sprite Evaluation / Frozen OAM2 Increment` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Sprite Evaluation / Misaligned OAM2 Address` | `pass` | `fail 4` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Sprite Evaluation / Sprites On Scanline 0` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Advanced Sprite Evaluation / Stale Sprite Shift Regs` | `pass` | `fail 3` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / CPU Behavior 2 / Branch Dummy Reads` | `pass` | `fail 5` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / CPU Behavior 2 / DMC Reload Timing` | `pass` | `fail 1` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / CPU Behavior 2 / Implied Dummy Reads` | `pass` | `fail Y` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / CPU Behavior 2 / Internal Data Bus` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / CPU Interrupts / Interrupt flag latency` | `pass` | `fail E` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / PPU Misc. / $2004 Stress Test` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / PPU Misc. / $2007 Stress Test` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / PPU Misc. / Address $2004 behavior` | `pass` | `fail A` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Sprite Evaluation / OAM Corruption` | `pass` | `fail 2` | `ram:nesInternalRam` |
| `accuracycoin` | `AccuracyCoin / Sprite Evaluation / Suddenly Resize Sprite` | `pass` | `fail 4` | `ram:nesInternalRam` |

### Settings and CI setup

- Archive: `Mesen_2.1.1_Linux_x64.zip` from `SourMesen/Mesen2` release `2.1.1`,
  SHA-256 pinned to
  `7a9947575cc198209f743fef83fb2b702b786ea705506bdf3f2aea01ab7c1ce9`.
- Runner: headless `--testrunner` (no `xvfb-run` needed),
  `input_offset=0`, sample point `inputPolled` (scanline 241, dot 0, before
  NMI; verified on all 293 ROMs), `blargg_reset=true` (7-frame delay matching
  `host.c`).
- Power-on settings from `tools/compare/mesen_trace.py::build_mesen_settings`:
  `nes.region` from iNES/NES 2.0 header (`Ntsc` on 292 ROMs, `Pal` on
  `synthetic/frame_counter_pal.nes`), `nes.ramPowerOnState=AllZeros`
  (`init_ram_nonzero=0` verified on all 293 ROMs),
  `nes.randomizeCpuPpuAlignment=false`,
  `nes.randomizeMapperPowerOnState=false`, `nes.consoleType=Nes001`,
  `nes.disablePpuReset=false`, `nes.restrictPpuAccessOnFirstFrame=true`,
  `nes.ppuExtraScanlinesBeforeNmi=0`, `nes.ppuExtraScanlinesAfterNmi=0`,
  `nes.enableOamDecay=false`, `nes.disableOamAddrBug=false`,
  `nes.disablePaletteRead=false`, `nes.disablePpu2004Reads=false`,
  `nes.enablePpu2000ScrollGlitch=false`,
  `nes.enablePpu2006ScrollGlitch=false`,
  `nes.enablePpuOamRowCorruption=false`, `nes.enablePpuSpriteEvalBug=false`,
  `nes.enableDmcSampleDuplicationGlitch=false`, `nes.enableCpuTestMode=false`,
  `nes.disableGameGenieBusConflicts=false`, `nes.autoConfigureInput=false`,
  `nes.port1.type=NesController`, `nes.port2.type=NesController`,
  `nes.expPort.type=None`.
- CI environment workarounds on `ubuntu-24.04`:
  - `LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6.0.33` for `Mesen`
    subprocesses (the shipped `MesenCore.so` statically links `libstdc++` and
    otherwise aborts with `std::bad_cast` in `Base6502Assembler`'s static
    `std::regex` constructor during `dlopen`).
  - Portable `settings.json` seeded beside `Mesen` with
    `{"Debug":{"ScriptWindow":{"AllowIoOsAccess":true}}}` and
    `--debug.scriptWindow.allowIoOsAccess=true` (otherwise Mesen launches the
    GUI setup wizard or disables Lua `os`/`io` libraries).
