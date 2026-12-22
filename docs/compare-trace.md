# Instruction-level trace comparison: ratnes vs. Mesen 2.1.1

**Another emulator is not hardware.** Agreement with Mesen 2.1.1 pins nothing and removes no
`UNPINNED` mark. Every difference below is a lead that a hardware test ROM or hardware
documentation settles; where documentation settles one, the page is cited and the side it
supports is stated explicitly.

> **Since 2026-12-22** ratnes's first instruction starts at `PPU: 0, 27`, six dots later than in
> the traces below, because the way from the release of `/RST` to the first instruction is two CPU
> cycles longer than the reset sequence (`nes::clock::RELEASE_LEAD`,
> [`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)). Mesen's own start is
> ratnes with `power-on.get-first 1`, so cause 1 is settled: where the PPU stands *is* fixed by
> the documentation, to within the phase of the dividers.

## Method

- Tool: `tools/compare/tracediff/` (Python 3 standard library plus `mesen_exec.lua`).
- **ratnes**: built unproved as `ratnes-dev` on the Linux builder. Because `ratnes run --trace`
  cannot accept a `.pad` file directly, `tracediff` converts `.pad` input into a temporary
  `.rnm` version 1 movie with explicit `region`, `power-on.ram fill:00`, and
  `power-on.alignment` headers and runs `ratnes run ROM --movie in.rnm --force --frames N --trace`.
- **Mesen 2.1.1**: run headless with `--testrunner` and all explicit `--nes.*` switches from
  `tools/compare/mesen_trace.py` (`--nes.randomizeCpuPpuAlignment=false`,
  `--nes.ramPowerOnState=AllZeros`, `--nes.port1.type=NesController`,
  `--nes.port2.type=NesController`, etc.). `mesen_exec.lua` logs each instruction from
  `emu.callbackType.exec` with side-effect-free `nesDebug` opcode bytes (`OP:`), read
  observations (`RD:`), and NMI/IRQ event tags (`INT:`).
- **Alignment & representation normalization**:
  - `align_streams` measures constant `(cyc_offset, dot_offset)` = `(Mesen - ratnes)` from
    the first 200 matched instructions.
  - Processor status `P` is compared masked with `0xCF`: bits 5 (unused) and 4 (`B`) do not
    exist in the 6502 status register. `ratnes` stores bit 5 as `1` (`$24`); Mesen stores
    bit 5 as `0` (`$04`).
  - **ratnes `--trace` DMA-stall quirk**: `src/run.rt:429` calls `trace` whenever
    `nes.cpu.sync()` is true. While OAM DMA (`$4014`) holds `RDY` low during the next opcode
    fetch, the CPU stays in `Phase::Fetch` and `ratnes` emits 513/514 duplicate lines for the
    stalled PC (`cyc` incrementing by 1, registers unchanged). `iter_trace(..., collapse_dma_stalls=True)`
    collapses these so the real post-DMA instruction and cycle delta are classified cleanly.
    `src/run.rt` was not modified for this study. It has been fixed since: the trace now
    prints such an instruction once, at the cycle its fetch was first attempted, which is
    also what Mesen's log shows.
- Traces were streamed/gzipped during analysis and deleted afterward; only compact summary
  JSON was kept under `~/.cache/ratnes/work/tracediff`.

## Headline findings (grouped by cause)

Across **36** trace runs (Super Mario Bros. calibration, Kung Fu at all 4 `--alignment`
settings, `ppu_read_buffer`, 8 failing test ROMs, and 22 commercial leads), **every single
first instruction divergence collapses into just three root causes**:

| Root cause | Runs | Settled by |
| --- | ---: | --- |
| **1. Constant `+4`-dot power-on PPU offset** (`ratnes` `PPU: 0, 21` vs. Mesen `PPU: 0, 25` at `CYC:7`) | **30** | Neither side: where the PPU stands when the CPU leaves reset is not fixed by the hardware's documentation. ratnes follows the convention of `nestest.log` (seven cycles of three dots: dot 21), Mesen starts at dot 25. It belongs with the power-on parameters, and is not one yet (see below) |
| **2. Opposite power-on APU `odd_cycle` (GET/PUT) parity** (`ratnes` `false` vs. Mesen `true`, flipping OAM DMA 513↔514) | **5** | Hardware leaves APU power-on parity arbitrary (`docs/nondeterminism.md`) |
| **3. Power-on palette RAM** (`$00` in `ratnes` vs. `$09` in Mesen) | **1** | Hardware varies; `Ppu::power_on_palette` is a parameter (`docs/nondeterminism.md`) |

> **Important consequence for issue #21:** Because Mesen 2.1.1 starts the PPU 4 dots ahead of
> `ratnes` on every single run (`off=(+0,+4)` on all 32 `alignment=0` runs), most commercial
> and test-ROM leads hit their first `$2002` VBL poll loop or first NMI edge **before**
> reaching any mapper or rendering logic. Resolving or parameterizing that 4-dot startup
> offset is required before instruction traces can expose deeper divergences in those games.

---

## 1. Super Mario Bros. calibration

Even though RAM is **bit-for-bit identical** on all 17,868 frames of the published run
(`docs/compare.md`), instruction logs **do not** match through frame 60:

- Offset from the first 200 instructions: `cyc_offset = +0`, **`dot_offset = +4`**.
- First divergence at instruction **36,598** (`CYC:116734`): NMI arrives **one
  instruction earlier on Mesen** (`3` CPU cycles / `9` PPU dots earlier) while spinning in
  the game's idle jump loop (at `ratnes` `PPU:(240,336)` vs. Mesen `PPU:(240,340)`).
- Cause: **Root cause 1** (`+4`-dot power-on offset).

## 2. Power-on alignment on plain NROM (Kung Fu)

With no input for 5 frames on Kung Fu (NROM, identical RAM across all 1,200 frames):

| `ratnes` `--alignment` | First instruction (`CYC:7`) | `ratnes` `PPU` | Mesen `PPU` | `(cyc_off, dot_off)` | First diff |
| ---: | --- | --- | --- | --- | --- |
| `0` | reset vector | `0, 21` | `0, 25` | `(+0, +4)` | insn 9,130: read of `$2002` (`$00` vs `$80`) |
| `1` | reset vector | `0, 20` | `0, 25` | `(+0, +5)` | insn 9,130: read of `$2002` (`$00` vs `$80`) |
| `2` | reset vector | `0, 20` | `0, 25` | `(+0, +5)` | insn 9,130: read of `$2002` (`$00` vs `$80`) |
| `3` | reset vector | `0, 20` | `0, 25` | `(+0, +5)` | insn 9,130: read of `$2002` (`$00` vs `$80`) |

- **Why `ratnes` gives `0, 21` (and `0, 20` for `alignment=1..3`):** in
  `crates/nes/src/clock.rt`, `ppu_wait = 4 + (alignment % 4)` (NTSC `cpu_div=12`,
  `ppu_div=4`). At `alignment=0`, all 7 reset CPU cycles complete 3 dots each (`7 × 3 = 21`
  dots). At `alignment=1..3`, cycle 0 completes only 2 dots (`2 + 6 × 3 = 20` dots).
- **Why Mesen gives `0, 25`:** probing Mesen 2.1.1 at reset reports
  `INIT sl=0 dot=25 cyc=7 mclk=104`, placing the PPU **4 dots ahead** of `ratnes` from the
  very first instruction (and matching `dot_offset = +4` on every run tested).
- **Does `ratnes`'s `--alignment` remove it?** **No.** `--alignment` shifts only the
  sub-dot CPU/PPU divider phase (`0..3` master clocks, `< 1` dot on NTSC). It can shift the
  offset from `+4` to `+5`, never to `0`.
- **What the NESdev wiki says:**
  - <https://www.nesdev.org/wiki/CPU_power_up_state> and
    <https://www.nesdev.org/wiki/PPU_power_up_state>: the CPU executes a 7-cycle reset
    sequence (`3 × 7 = 21` NTSC PPU dots) while the PPU starts out of reset at the start of
    the frame (ignoring writes to `$2000/$2001/$2005/$2006` for ~29,658 CPU cycles).
  - <https://www.nesdev.org/wiki/PPU_frame_timing>: 1 CPU cycle = 3 NTSC PPU dots; an NTSC
    frame is 262 × 341 = 89,342 dots (one dot skipped on odd frames when rendering is on).
  - **For whom it settles:** for neither. None of these pages fixes where the PPU stands
    when the CPU leaves reset: on a console the two chips come out of reset independently.
    ratnes's `PPU: 0, 21` at `CYC:7` is the convention of the canonical `nestest.log` (seven
    cycles of three dots after a PPU that starts at dot 0); Mesen's dot 25 is another
    convention. `docs/nondeterminism.md` already notes that the alignment at reset is not a
    parameter beyond the sub-dot `alignment`. It should become one: then this comparison can
    be run with ratnes started where Mesen starts, and what remains are real differences.

---

## 3. Group 1 — Constant `+4`-dot power-on PPU offset (30 runs)

### 1a. `$2002` VBL poll flips on scanline 240 (21 runs)

Because Mesen is 4 dots ahead, the 4-cycle read of `$2002` (`LDA`/`LDY`/`BIT $2002`) lands
past scanline `241, 1` in Mesen while still reading before VBL in `ratnes` (or, for
**Bomberman**, lands on `241, 0` in Mesen and suppresses VBL). All runs have
`off = (+0, +4)` except Kung Fu `a1..a3` (`+0, +5`).

| Group | ROM / Game | First insn | Trigger | Address | Values (`ratnes`/`Mesen`) | PPU `ratnes` / `Mesen` | `CYC` | Suspect / status |
| --- | --- | ---: | --- | --- | --- | --- | ---: | --- |
| power-on | Kung Fu (`alignment=0`) | 9,130 | read `$2002` | `$2002` | `$00` / `$80` | `(240,330)` / `(240,334)` | 27,390 | Root cause 1 |
| power-on | Kung Fu (`alignment=1..3`) | 9,130 | read `$2002` | `$2002` | `$00` / `$80` | `(240,329)` / `(240,334)` | 27,390 | Root cause 1 (`--alignment` moves to `+5`) |
| test (pass) | `ppu_read_buffer/test_ppu_read_buffer.nes` | 16,981 | `$EBD5 BIT $2002` | `$2002` | `N=0` / `$80` | `(240,328)` / `(240,332)` | 57,170 | Root cause 1; shifts test's frame-10 & frame-599 RAM (`005E..0060`, 285 bytes) while test still passes in `tests/expected/blargg.txt` |
| test (fail) | `dmc_dma_during_read4/double_2007_read.nes` | 7,546 | `$E49E BIT $2002` | `$2002` | `N=0` / `$80` | `(240,330)` / `(240,334)` | 27,390 | Root cause 1 masks later `$2007` fail (`tests/expected/onscreen.txt`) |
| test (fail) | `mmc3_test_2/rom_singles/4-scanline_timing.nes` | 355,113 | `$E331 BIT $2002` | `$2002` | `N=0` / `$80` | `(240,327)` / `(240,331)` | 920,809 | Root cause 1 masks later MMC3 `0C` fail (`tests/expected/blargg.txt`, `mmc3.rt:17` `UNPINNED`) |
| test (fail) | `mmc3_test/6-MMC6.nes` | 34,332 | `$E7A8 BIT $2002` | `$2002` | `N=0` / `$9F` | `(240,327)` / `(240,331)` | 116,731 | Root cause 1 masks later MMC6 `03` fail (`tests/expected/blargg.txt`) |
| test (fail) | `mmc3_irq_tests/5.MMC3_rev_A.nes` | 178,195 | `$E4A2 BIT $2002` | `$2002` | `N=0` / `$80` | `(240,329)` / `(240,333)` | 444,319 | Root cause 1 masks later Rev A fail (`tests/expected/onscreen.txt`, `mmc3.rt` defaults to `SharpB`) |
| test (fail) | `nmi_sync/demo_ntsc.nes` | 7,824 | `$8304 BIT $2002` | `$2002` | `N=0` / `$80` | `(240,327)` / `(240,331)` | 27,389 | Root cause 1 masks later 2-px edge fail (`tests/expected/pictures.txt`) |
| comm (ns) | Dragon Warrior IV (USA) | 7,825 | read `$2002` | `$2002` | `$00` / `$80` | `(240,330)` / `(240,334)` | 27,390 | Root cause 1 (`mmc1.rt:22` `UNPINNED`) |
| comm (ns) | Arkanoid (USA) | 19,056 | read `$2002` | `$2002` | `$00` / `$80` | `(240,328)` / `(240,332)` | 57,170 | Root cause 1 |
| comm (ns) | A Nightmare on Elm Street (USA) | 16,337 | read `$2002` | `$2002` | `$00` / `$80` | `(240,328)` / `(240,332)` | 57,170 | Root cause 1 |
| comm (sh±1) | Zelda II - The Adventure of Link (USA) | 7,826 | read `$2002` | `$2002` | `$00` / `$80` | `(240,327)` / `(240,331)` | 27,389 | Root cause 1 |
| comm (sh±1) | Bomberman (USA) | 24,706 | read `$2002` | `$2002` | `$80` / `$00` | `(241,6)` / `(241,10)` | 86,957 | Root cause 1: prior `$2002` read at `M(240,330)` hit `(241,0)` and suppressed VBL |
| comm (sh±1) | DuckTales (USA) | 7,827 | read `$2002` | `$2002` | `$00` / `$80` | `(240,330)` / `(240,334)` | 27,390 | Root cause 1 |
| comm (sh±1) | Crystalis (USA) | 7,827 | test `$2002` | `$2002` | `N=0` / `$80` | `(240,330)` / `(240,334)` | 27,390 | Root cause 1 |
| comm (stk) | Marble Madness (USA) | 7,827 | read `$2002` | `$2002` | `$00` / `$80` | `(240,330)` / `(240,334)` | 27,390 | Root cause 1 |
| comm (stk) | 8 Eyes (USA) | 16,448 | read `$2002` | `$2002` | `$00` / `$80` | `(240,328)` / `(240,332)` | 57,170 | Root cause 1 |
| comm (stk) | Spy Hunter (USA) | 16,336 | read `$2002` | `$2002` | `$10` / `$90` | `(240,331)` / `(240,335)` | 57,171 | Root cause 1 |
| comm (stk) | Balloon Fight (USA) | 16,334 | read `$2002` | `$2002` | `$00` / `$80` | `(240,328)` / `(240,332)` | 57,170 | Root cause 1 |

Note on `BIT $2002`: `ratnes` reports `val_a=None` when no `RD:` hint is attached because
`BIT` updates flags (`N`/`V`/`Z`) rather than loading `A`/`X`/`Y`; the trace confirms `P`
bit 7 (`N`) remained `0` on `ratnes` and became `1` on Mesen (`RD:2002=80` / `$9F`).

### 1b. NMI arrives one instruction earlier on Mesen (7 runs)

All 7 have `off = (+0, +4)`. On every one, the CPU was running a tight loop across
scanline `240 -> 241`; Mesen's `+4`-dot lead crossed the NMI sample point on the preceding
instruction.

| Group | ROM / Game | First insn | Interrupt | Vector | First on | Delta (cyc / dots) | Prev PC | `CYC` | Suspect / status |
| --- | --- | ---: | --- | --- | --- | --- | --- | ---: | --- |
| cal | Super Mario Bros. (World) | 36,598 | NMI | NMI handler | Mesen | `-3` cyc / `-9` dots | idle loop | 116,734 | Root cause 1 (RAM still identical all 17,868 frames) |
| test (fail) | `scanline/scanline.nes` (first 10 frames) | 36,451 | NMI | `$C500` | Mesen | `-3` cyc / `-9` dots | `$C400` | 116,733 | Root cause 1 masks frame-121 fail (`tests/expected/pictures.txt`) |
| comm (ns) | StarTropics (USA) | 25,351 | NMI | NMI handler | Mesen | `-3` cyc / `-9` dots | spin loop | 86,952 | Root cause 1 masks any later MMC6 RAM diff |
| comm (ns) | Mega Man 3 (USA) | 53,495 | NMI | NMI handler | Mesen | `-2` cyc / `-6` dots | spin loop | 176,293 | Root cause 1 |
| comm (sh±1) | BurgerTime (USA) | 24,842 | NMI | NMI handler | Mesen | `-3` cyc / `-9` dots | spin loop | 86,951 | Root cause 1 |
| comm (sh±1) | Isolated Warrior (USA) | 25,218 | NMI | NMI handler | Mesen | `-2` cyc / `-6` dots | spin loop | 86,953 | Root cause 1 |
| comm (stk) | Tiger-Heli (USA) | 16,212 | NMI | NMI handler | Mesen | `-2` cyc / `-6` dots | spin loop | 57,173 | Root cause 1 |

### 1c. Constant offset spanning a frame boundary (1 run)

| Group | Game | Instructions | Classification | Last instruction | Cause |
| --- | --- | ---: | --- | --- | --- |
| comm (ns) | 3-D WorldRunner (USA) | 172,082 | `constant_offset` (`+0, +4`) | 5-cycle zero-page RMW at `R(240,327)` / `M(240,331)`, `CYC:563441` | Zero instruction divergence through frame 19; the 5-cycle decrement straddles the vblank sample boundary (`DD/DE` in `docs/compare.md`) |

### 1d. Odd-frame skipped-dot wraparound artifact (1 run)

| Group | Test ROM | Instructions | First blip | Actual match | Cause |
| --- | --- | ---: | --- | --- | --- |
| test (fail) | `mmc3_test_2/rom_singles/6-MMC3_alt.nes` | 342,686 | insn 199,374: `$E848`/`$E84B`, `cyc +0, dots +1` | **All 342,686 PCs match** | Both skip the odd-frame dot; Mesen wraps `(-1,330) -> (0,2)` one instruction before `ratnes` wraps `(261,338) -> (0,7)`. On insn 199,375 the offset returns to exact `(+0, +4)`. Both emulators default to Sharp Rev B MMC3 (`crates/cart/src/board/mmc3.rt`), so both fail `6-MMC3_alt`. |

---

## 4. Group 2 — Opposite power-on APU `odd_cycle` parity (5 runs)

All 5 have `off = (+0, +4)` and match identically until their first OAM DMA (`STA $4014`),
where the DMA stalls for **513** cycles on one parity and **514** on the other — flipping
sign cleanly with the parity of `CYC`!

| Group | Game | First insn | Trigger | `CYC` (before→after `ratnes` / `Mesen`) | DMA stall delta (`M - R`) | `CYC` parity |
| --- | --- | ---: | --- | --- | ---: | --- |
| comm (ns) | 720 Degrees (USA) | 52,296 | post-DMA (after `$4014`) | `179718 → 180233` / `180234` | `+1` cyc, `+3` dots (`513` vs `514`) | even |
| comm (stk) | Paperboy (USA) | 26,897 | post-DMA RAM load (after `$4014`) | `86994 → 87511` / `87512` | `+1` cyc, `+3` dots (`513` vs `514`) | even |
| comm (ns) | Battletoads-Double Dragon (USA) | 16,351 | post-DMA (after `$4014`) | `57217 → 57733` / `57732` | `-1` cyc, `-3` dots (`514` vs `513`) | odd |
| comm (ns) | Battletoads (USA) | 16,351 | post-DMA (after `$4014`) | `57217 → 57733` / `57732` | `-1` cyc, `-3` dots (`514` vs `513`) | odd |
| comm (ns) | Time Lord (USA) | 16,348 | post-DMA (after `$4014`) | `57211 → 57727` / `57726` | `-1` cyc, `-3` dots (`514` vs `513`) | odd |

- **Suspect:** `crates/apu/src/lib.rt:66` (`odd_cycle: false` at power-on), vs. Mesen 2.1.1
  starting on the opposite GET/PUT parity.
- **Hardware status:** Real consoles power on with arbitrary APU GET/PUT phase.
  `docs/nondeterminism.md` explicitly lists *"the PPU's and APU's own alignment to the CPU
  clock at reset"* as a known gap not yet exposed as a `PowerOn` field. This matches the
  exact parity flip already documented for probes `p07`, `p08`, and `p13` in
  `docs/compare-probes.md`.
- Note: before adding `collapse_dma_stalls=True`, `tracediff` reported `state_mismatch` at
  these instructions because `ratnes --trace` emits one line per RDY-low stall cycle.

---

## 5. Group 3 — Power-on palette RAM (1 run)

| Group | Test ROM | First insn | Trigger | Address | Values (`ratnes`/`Mesen`) | PPU `ratnes` / `Mesen` | `CYC` | Suspect |
| --- | --- | ---: | --- | --- | --- | --- | ---: | --- |
| test (fail) | `blargg_ppu_tests_2005.09.15b/power_up_palette.nes` | 46,121 | `$E053 LDA $2007` | `$2007` | `$00` / `$09` | `(241,127)` / `(241,131)` | 116,778 | `Ppu::power_on_palette` defaults to all zeros (`docs/nondeterminism.md`); Mesen initializes non-zero palette RAM (`$09, $01, $00, $01, ...`) |

---

## Coverage notes & what remains

- **Not traced in this batch**: `Arch Rivals - A Basketbrawl! (USA)` (`fd0=307`, post-input
  in `docs/compare.md`; requires running past frame 300 with Start input).
- **Test ROM `ppu_read_buffer/test_ppu_read_buffer.nes`**: the instruction divergence is
  rooted in the `+4`-dot offset at instruction 16,981 (`BIT $2002`), not a `$2007` read
  buffer mismatch up to that point. A run with matched initial PPU dot position is needed to
  confirm whether frames 10..599 still differ in RAM.
- **Unresolved hardware / `UNPINNED` items masked by Root Cause 1**: `double_2007_read`,
  `mmc3_test_2/4-scanline_timing`, `mmc3_test/6-MMC6`, `mmc3_irq_tests/5.MMC3_rev_A`,
  `nmi_sync/demo_ntsc`, `scanline/scanline`, and `StarTropics` (MMC6).
- **Recommended next steps**:
  1. Add a PPU/APU power-on dot/parity offset option (or parameter in `PowerOn`, per
     `docs/nondeterminism.md`) or align Mesen's initial dot in the trace runner when chasing
     post-vblank divergences.
  2. Consider skipping RDY-low DMA-stall duplicate lines in `src/run.rt::trace` (separate
     change, not made here).
