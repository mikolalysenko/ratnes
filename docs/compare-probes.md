# Hardware Comparison Probes: ratnes vs. Mesen 2.1.1

> **Stale in part.** These measurements were taken before the AccuracyCoin work of
> [#18](https://github.com/mikolalysenko/ratnes/issues/18) was merged (139 of 147 then, 146 now);
> that work moved the sprite flags of `$2002`, the `$2001` write delay and `$2007` during
> rendering. The tables below describe the emulator before it and are being measured again (#21).
> Already known: `p02_vbl_clear` now gives what Mesen gives, `p04_ppumask_off` moved and still
> differs, and no other probe changed.

Each probe in [`tools/compare/probes/`](../tools/compare/probes/) builds a
self-contained iNES NROM ROM that writes a table of measured bytes to CPU RAM
starting at `$0300`, followed by the completion marker `$D0, $0D` at
`$03FE..$03FF`.

> **Another emulator is not hardware.** Agreement with Mesen 2.1.1 pins nothing
> and removes no `UNPINNED` mark. Every disagreement below is a lead to settle
> against a hardware test ROM or the NESdev wiki.

## Emulators run

- **ratnes** (`ratnes-dev`, unproved build on x86-64 Linux builder): default
  power-on parameters (`RamInit::Fill(0)`, `alignment = 0`, `odd_cycle = false`).
- **Mesen 2.1.1** (`--testrunner` headless Lua runner on arm64 macOS): default
  settings (`AllowIoOsAccess: true`; no explicit NES controller override in
  `settings.json`).
- **MAME**: not installed on the test machine (`mame` was absent from `PATH` and
  standard package locations), so these results are two-way (ratnes vs. Mesen
  2.1.1). Where the two disagree, the relevant hardware test ROM or NESdev wiki
  page is cited instead.

## Summary

| Probe | Behaviour | ratnes vs. Mesen 2.1.1 | Key finding |
| --- | --- | --- | --- |
| `p01_vbl_set` | `$2002` read around VBL set (`241, 1`) & NMI suppression | Agree | Both suppress VBL at 1 dot and NMI across 3 dots |
| `p02_vbl_clear` | `$2002` read around pre-render clear (`261, 1`) | **Differ (1 dot)** | Mesen clears S0/OVF 1 dot before VBL; ratnes clears all 3 together |
| `p03_sprite0_hit` | Sprite 0 hit first visible dot (pixel 40, scanline 41) | Agree | Exact same dot edge (`i = 7 -> 8`) |
| `p04_ppumask_on` | Mid-line `$2001` rendering ON near sprite 0 (x=120) | **Differ (large)** | ratnes hits on all 24 steps because `pat_lo`/`pat_hi` freeze during forced blanking |
| `p04_ppumask_off` | Mid-line `$2001` rendering OFF near sprite 0 (x=120) | **Differ (large)** | Both rise at `i = 15 -> 16`, but ratnes also returns `40` at `i = 1..11` |
| `p05_nmi_enable_delay` | `$2000` NMI enable/disable during VBL & 1-instr delay | Agree | Exact 1-instruction delay and edge counts |
| `p06_odd_frame` | Odd-frame skipped dot (off, on, dot-338 toggle) | Agree | Exact 2-cycle delta over 12 frames; identical dot-338 latch |
| `p07_frame_irq_inhibit` | `$4015.6` at step 4 with `$4017` inhibit set | Agree (parity flip) | Both set `$4015.6` on cycles `29828–29829` with `/IRQ` deasserted |
| `p08_4017_parity` | `$4017` write delay on even vs. odd cycle | Agree (parity flip) | Exact 3- vs. 4-cycle delay; opposite power-on parity |
| `p09_scroll_write_at` | `$2005` `fine_x` `0 -> 1` effective dot | Agree | Identical effective dot relative to `T_sync` |
| `p09b_scroll_write_off` | `$2005` `fine_x` `1 -> 0` effective dot | Agree | Identical effective dot relative to `T_sync` |
| `p10_open_bus` | `$2002` low 5, `$4015` bit 5, unmapped addresses | Agree | All 16 cases match |
| `p11_controllers` | `$4016`/`$4017` bits 5–7 open bus & strobe | **Differ (reads 9–10)** | Open bus & strobe match; reads 9–10 are `41` (ratnes) vs `40` (Mesen) |
| `p12_nrom_prgram` | `$6000–$7FFF` on iNES 1.0 NROM (byte 8 = 0) | Agree | Both allocate 8 KiB writable PRG RAM |
| `p13_len_halt_reload` | Length counter halt/reload race with half-frame | Agree (parity flip) | Verified by cycle-exact simulation; `ld1` gap is pure parity |
| `p14_v_copy_delay` | 2nd `$2006` write `t -> v` copy delay | **Differ (1 dot)** | ratnes takes effect 1 dot later (`i = 12 -> 13` vs `11 -> 12`) |
| `p15_irq_clear_parity` | Deferred `$4015` IRQ clear on PUT vs. GET | Agree | Minimum 6502 gap exceeds 1-cycle deferral |

---

## Per-probe details

All arrays below are hexadecimal bytes. Every PPU probe synchronizes with
blargg's `sync_vbl` routine (rendering off), anchoring `T_sync` to the earliest
dot at which `$2002` returns bit 7 = 1 so power-on CPU/PPU alignment cancels
out.

### 1. `p01_vbl_set` — `$2002` read around VBL set (`241, 1`) and NMI suppression

Docs: <https://www.nesdev.org/wiki/PPU_frame_timing>, <https://www.nesdev.org/wiki/NMI>

Sweeps `LDA $2002` one PPU dot at a time across 14 dots starting 5 dots before
`T_sync`, with NMI enabled (`$2000 = $80`), recording raw `$2002` and whether
the NMI handler ran (with cycle equalization so NMI timing does not drift the
loop).

```text
2002  ratnes: [00,00,00,00,00,80,80,80,80,80,80,80,80,80]
2002  mesen : [00,00,00,00,00,80,80,80,80,80,80,80,80,80]
nmi   ratnes: [01,01,01,01,00,00,00,01,01,01,01,01,01,01]
nmi   mesen : [01,01,01,01,00,00,00,01,01,01,01,01,01,01]
```

**Reading:** Agree. Step 4 (`241, 1`) reads `00` and suppresses both VBL and
NMI; steps 5–6 (`241, 2..3`) read `80` and suppress NMI; step 7 (`241, 4`)
onward reads `80` and allows NMI. Hardware coverage:
`blargg:ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes` (pass),
`06-suppression.nes` (pass), and `accuracycoin:PPU VBlank Timing / NMI Suppression` (pass).

### 2. `p02_vbl_clear` — `$2002` read around pre-render clear (`261, 1`)

Docs: <https://www.nesdev.org/wiki/PPU_frame_timing>

Enables rendering for scanlines ~1–68 so sprite 0 hit (`$40`) and sprite
overflow (`$20`, 9 sprites on scanline 40) are set, then disables rendering
before pre-render dot 338 (avoiding odd-frame skips) and sweeps `LDA $2002`
one PPU dot at a time across 14 dots centered on `(261, 1)`.

```text
2002  ratnes: [E0,E0,E0,E0,E0,E0,00,00,00,00,00,00,00,00]
2002  mesen : [E0,E0,E0,E0,E0,80,00,00,00,00,00,00,00,00]
```

**Reading:** **Differ by 1 dot (lead).** At index 5, ratnes still returns `E0`
(VBL, S0, OVF all set) and clears all three together at index 6; Mesen 2.1.1
returns `80` at index 5 (S0 and OVF cleared 1 dot earlier than VBL). In
`crates/ppu/src/lib.rt:395-398`, `tick_pre_render` clears `vblank`,
`sprite0_hit`, and `sprite_overflow` together at `dot == 1`. Notably, in
`tests/expected/accuracycoin.txt`, ratnes currently fails
`Sprite Evaluation / $2002 flag timing` (`fail 1`), which is the hardware test
to investigate for this exact 1-dot difference.

### 3. `p03_sprite0_hit` — Sprite 0 hit first visible dot

Docs: <https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits>

Single opaque pixel sprite 0 at `(x=40, y=41)` over solid opaque BG row 5
(rendering enabled at scanline 1 dot 0 with `v = 0` so row 5 appears on
scanlines 41–48; disabled after scanline 41 to avoid odd-frame skip). Sweeps
`LDA $2002` one PPU dot at a time across 24 dots around `(41, 41)`.

```text
2002  ratnes: [1E,1E,1E,1E,1E,1E,1E,1E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E]
2002  mesen : [1E,1E,1E,1E,1E,1E,1E,1E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E]
```

**Reading:** Agree. Both transition from `1E` to `5E` at `i = 7 -> 8`. The
`UNPINNED` comment at `crates/ppu/src/lib.rt:432` remains unpinned by this
comparison alone; check `onscreen:sprite_hit_tests_2005.10.05/09.timing_basics.nes`,
`10.timing_order.nes`, `11.edge_timing.nes`, and
`accuracycoin:Sprite Evaluation / $2002 flag timing` (currently `fail 1`).

### 4. `p04_ppumask_on` / `p04_ppumask_off` — Mid-line `$2001` rendering delay

Docs: <https://www.nesdev.org/wiki/PPU_registers#PPUMASK>

Sprite 0 has a single opaque pixel at `(x=120, y=41)` over solid opaque BG
row 5. Both probes sweep `STA $2001` one PPU dot at a time across 24 dots
starting at `T_sync + 7082` (14 dots before `(41, 121)`), then read `$2002`
60 cycles later:

- `p04_ppumask_on`: turns rendering OFF at scanline 41 dot ~20 (after scanline
  40 evaluated sprite 0), then sweeps `STA $2001 = $1E`.
- `p04_ppumask_off`: keeps rendering ON from scanline 1, then sweeps
  `STA $2001 = $00`.

```text
on  2002  ratnes: [5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E,5E]
on  2002  mesen : [5E,5E,5E,5E,5E,5E,5E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E,1E]

off 2002  ratnes: [00,40,40,40,40,40,40,40,40,40,40,40,00,00,00,00,40,40,40,40,40,40,40,40]
off 2002  mesen : [00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,40,40,40,40,40,40,40,40]
```

**Reading:** **Major disagreement (strong lead in ratnes).**

- On `p04_ppumask_on`, Mesen stops hitting at `i = 6 -> 7`, whereas ratnes hits
  (`5E`) on all 24 steps — even when rendering is re-enabled well after pixel
  120. Look at `crates/ppu/src/sprites.rt:429-444` (`shift_all`): during forced
  blanking (`rendering == false`), `ppu.spr.x[i]` keeps decrementing to `0` and
  sets `ppu.spr.active[i] = true`, **but** `pat_lo[i]`/`pat_hi[i]` do not shift
  (`else if rendering`). So sprite 0's pixel remains frozen in bit 7 and fires a
  spurious hit against the solid background the instant rendering turns back on.
- On `p04_ppumask_off`, both rise from `00` to `40` at `i = 15 -> 16`, so the
  main cutoff dot matches. However, ratnes also returns `40` at `i = 1..11`
  (before dropping back to `00` at `i = 12..15`). In `crates/ppu/src/registers.rt:89-94`,
  `ppu.mask` is written immediately while `rendering_active` is delayed by
  `MASK_RENDER_DELAY_DOTS = 5` (`UNPINNED`, `crates/ppu/src/lib.rt:43`), and
  `background::sample_pixel` / `sprites::sample_pixel` read `ppu.mask` directly
  rather than `rendering_active`. The exact cause of the `40` run at
  `i = 1..11` was not traced on the builder in this pass and needs a targeted
  PPU trace to explain (and check against hardware).
- Hardware coverage: `accuracycoin:PPU Misc. / Rendering Flag Behavior` (pass
  in ratnes, though it does not catch the `p04_ppumask_on` / `p04_ppumask_off`
  sprite-hit difference above).

### 5. `p05_nmi_enable_delay` — `$2000` NMI enable/disable and 1-instruction delay

Docs: <https://www.nesdev.org/wiki/NMI>

Tests:
- `delay[0]`: `X` value seen by NMI after `STA $2000 ($80); LDX #1; LDX #2; ...`
  while VBL is already set (without reading `$2002`).
- `delay[1..5]`: NMI count for test 1, `$80 -> $00` (0 gap), `$80 -> NOP -> $00`,
  `$80 -> NOP -> NOP -> $00`, and `$80 -> $00 -> $80 -> $00`.
- `on_pre`: NMI fired (0/1) when writing `$2000 = $80` across 14 dots near
  `(261, 1)`.
- `off_vbl`: NMI fired (0/1) when writing `$2000 = $00` across 14 dots near
  `(241, 1)`.

```text
delay   ratnes: [01,01,01,01,01,02]
delay   mesen : [01,01,01,01,01,02]
on_pre  ratnes: [01,01,01,01,01,01,01,01,01,01,01,00,00,00]
on_pre  mesen : [01,01,01,01,01,01,01,01,01,01,01,00,00,00]
off_vbl ratnes: [00,00,00,00,00,00,00,00,00,00,01,01,01,01]
off_vbl mesen : [00,00,00,00,00,00,00,00,00,00,01,01,01,01]
```

**Reading:** Agree on every byte. `LDX #1` executes before NMI is taken (exact
1-instruction delay), `$80 -> $00` back-to-back still triggers 1 NMI,
`$80 -> $00 -> $80 -> $00` triggers 2 NMIs, and both cutoffs match. Hardware
coverage: `blargg:ppu_vbl_nmi/rom_singles/04-nmi_control.nes`,
`05-nmi_timing.nes`, `07-nmi_on_timing.nes`, `08-nmi_off_timing.nes` (all pass).

### 6. `p06_odd_frame` — Odd-frame skipped dot

Docs: <https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames>

Measures:
- `off_12f` / `on_12f`: 12 consecutive frames (6 odd + 6 even) OFF vs. ON,
  polling `$2002 & $80` at 1-CPU-cycle steps starting at `T_sync + 357364`.
- `d338_on` / `d338_off`: odd frame synchronized via `sync_vbl_odd`, turning
  rendering ON or OFF at 1-PPU-dot steps around pre-render dot 338 (using
  `f_pairs` extra frame pairs to keep oddness and exact final read phase fixed).
  `$80` = short frame (89,341 dots); `$00` = normal frame (89,342 dots).

```text
off_12f  ratnes: [00,00,00,00,80,80,80,80]
off_12f  mesen : [00,00,00,00,80,80,80,80]
on_12f   ratnes: [00,00,80,80,80,80,80,80]
on_12f   mesen : [00,00,80,80,80,80,80,80]
d338_on  ratnes: [80,80,80,80,80,00,00,00,00,00,00,00]
d338_on  mesen : [80,80,80,80,80,00,00,00,00,00,00,00]
d338_off ratnes: [00,00,00,00,00,80,80,80,80,80,80,80]
d338_off mesen : [00,00,00,00,00,80,80,80,80,80,80,80]
```

**Reading:** Agree on every byte. 12 frames OFF takes `357,368` CPU cycles
(`i = 4`); 12 frames ON takes `357,366` CPU cycles (`i = 2`, 2 cycles / 6 dots
shorter across 6 odd frames). Turning rendering ON or OFF latches at the exact
same dot (`i = 4 -> 5`). Hardware coverage:
`blargg:ppu_vbl_nmi/rom_singles/09-even_odd_frames.nes` and
`10-even_odd_timing.nes` (both pass).

### 7. `p07_frame_irq_inhibit` — Frame counter `$4015.6` with inhibit bit set

Docs: <https://www.nesdev.org/wiki/APU_Frame_Counter> (first finding of issue #22)

Reads `$4015 & $40` at cycle offsets `t0 + 29828 + i` (`i = 0..11`) after
writing `$4017 = $40` on both parities (`inh_A`, `inh_B`) and after writing
`$4017 = $00` on parity A (`en_A`). Also records whether a CPU IRQ actually
fires under `CLI` (`irq[0..2]` for `inh_A`, `inh_B`, `en_A`).

```text
inh_A  ratnes: [00,00,00,00,40,40,00,00,00,00,00,00]
inh_A  mesen : [00,00,00,40,40,00,00,00,00,00,00,00]
inh_B  ratnes: [00,00,00,40,40,00,00,00,00,00,00,00]
inh_B  mesen : [00,00,00,00,40,40,00,00,00,00,00,00]
en_A   ratnes: [00,00,00,00,40,40,40,40,40,40,40,40]
en_A   mesen : [00,00,00,40,40,40,40,40,40,40,40,40]
irq    ratnes: [00,00,01]
irq    mesen : [00,00,01]
```

**Reading:** **Agree (opposite initial APU parity).** Both ratnes and Mesen
2.1.1 set `$4015.6` for exactly 2 cycles (`29828–29829`) even when
`irq_inhibit` is set (`$4017 = $40`), clear it on `29830`, and keep `/IRQ`
deasserted (`irq = [00, 00, 01]`). Notice that ratnes's parity A matches
Mesen's parity B (a 1-CPU-cycle power-on APU parity difference). This supports
the intentional behavior in `crates/apu/src/frame.rt:158` against the
simplified text of the wiki table; remember another emulator is not hardware,
and `blargg:apu_test/rom_singles/6-irq_flag_timing.nes` /
`3-irq_flag.nes` are the hardware tests.

### 8. `p08_4017_parity` — `$4017` write delay on even vs. odd CPU cycle

Docs: <https://www.nesdev.org/wiki/APU_Frame_Counter>

Pre-decrements pulse 1 length counter to `1`, writes `$4017` on parity A and
parity B, and reads `$4015 & $01`:
- `imm_A/B`: 5-step mode (`$4017 = $80`) read at `t0 + 4, 6, 7, 8`.
- `hf_A/B`: 4-step mode (`$4017 = $40`, first half-frame at cycle `14913`) read
  at `t0 + 14914 + i` (`i = 0..7`).

```text
imm_A  ratnes: [00,00,00,00]
imm_B  ratnes: [00,00,00,00]
hf_A   ratnes: [01,01,01,00,00,00,00,00]
hf_A   mesen : [01,01,00,00,00,00,00,00]
hf_B   ratnes: [01,01,00,00,00,00,00,00]
hf_B   mesen : [01,01,01,00,00,00,00,00]
```

**Reading:** **Agree (opposite initial APU parity).** Both exhibit an exact
3-cycle vs. 4-cycle delay depending on CPU/APU cycle parity (`hf` drops at
`i = 2` on the 3-cycle parity and `i = 3` on the 4-cycle parity). Hardware
coverage: `blargg:apu_test/rom_singles/4-jitter.nes`,
`blargg_apu_2005.07.30/04.clock_jitter.nes`, `apu_reset/4017_timing.nes` (all
pass).

### 9. `p09_scroll_write_at` / `p09b_scroll_write_off` — `$2005` `fine_x` effective dot

Docs: <https://www.nesdev.org/wiki/PPU_scrolling>

BG row 5 is transparent at `x = 0..63` and opaque at `x = 64..255`. Sprite 0 is
a single pixel at `(x=63, y=41)`. Sweeps the first `$2005` write (`fine_x`
`0 -> 1` in `p09`, `1 -> 0` in `p09b`) one PPU dot at a time across 20 dots
around `(41, 64)` and records `$2002 & $40`.

```text
p09  hit  ratnes: [40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00]
p09  hit  mesen : [40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00]
p09b hit  ratnes: [00,00,00,00,00,00,00,00,00,00,40,40,40,40,40,40,40,40,40,40]
p09b hit  mesen : [00,00,00,00,00,00,00,00,00,00,40,40,40,40,40,40,40,40,40,40]
```

**Reading:** Agree. Both transition symmetrically at `i = 9 -> 10`. Combined
with `p01` and `p03`, ratnes's `write_at - read_at` offset (`7 - 5 = 2` master
clocks, `UNPINNED` in `crates/nes/src/clock.rt:17`) matches Mesen 2.1.1's model
to the dot (as the comment in `clock.rt` states). This does not remove the
`UNPINNED` mark.

### 10. `p10_open_bus` — Open bus

Docs: <https://www.nesdev.org/wiki/Open_bus_behavior>

Tests `$2002` low 5 bits after `$2003` writes (`$5A, $00, $FF`), write-only
`$2000` read, `$4015` bit 5 via `LDA $4015` and indexed page-cross dummy reads
of `$3F15` (with PPU latch `$FF, $00, $20, $DF`), unmapped reads (`$5000`,
`$4020`, indexed `$4FF5,X`, `$4FF0,X`, `$57F0,X`), and whether `$2002`
refreshes low 5 bits of the PPU I/O latch.

```text
res  ratnes: [1A,5A,00,1F,00,20,00,20,50,40,4F,4F,57,1F,20,00]
res  mesen : [1A,5A,00,1F,00,20,00,20,50,40,4F,4F,57,1F,20,00]
```

**Reading:** Agree on all 16 cases. Hardware coverage:
`blargg:ppu_open_bus/ppu_open_bus.nes` and `accuracycoin:CPU Behavior / Open Bus`
(both pass).

### 11. `p11_controllers` — `$4016` / `$4017` open bus and strobe

Docs: <https://www.nesdev.org/wiki/Standard_controller>,
<https://www.nesdev.org/wiki/Open_bus_behavior>

Tests direct `LDA $4016/$4017`, indexed page-cross dummy reads (`$3F16` via
write-only `$2006` latch for `$4016`, and `$3F17` via primed `$2007` read buffer
for `$4017`) with values `$E0, $A5/$5A, $1F`, 10 reads of each port after
strobe `1 -> 0` (no buttons pressed), and 4 reads while strobe is `1`.

```text
bus    ratnes: [40,40,E0,E0,A0,40,00,00]
bus    mesen : [40,40,E0,E0,A0,40,00,00]
p1     ratnes: [40,40,40,40,40,40,40,40,41,41]
p1     mesen : [40,40,40,40,40,40,40,40,40,40]
p2     ratnes: [40,40,40,40,40,40,40,40,41,41]
p2     mesen : [40,40,40,40,40,40,40,40,40,40]
strb1  ratnes: [40,40,40,40]
strb1  mesen : [40,40,40,40]
```

**Reading:** Open bus bits 5–7 and strobe match. On reads 9 and 10, ratnes
returns `$41` (bit 0 = `1`), matching official NES standard controllers (4021
serial input pulled high). Mesen 2.1.1 in default `--testrunner` configuration
returned `$40` (bit 0 = `0`), likely because no NES controller was explicitly
configured in `settings.json`. Hardware coverage:
`accuracycoin:APU Tests / Controller Clocking` and `Controller Strobing` (pass).

### 12. `p12_nrom_prgram` — PRG RAM on iNES 1.0 NROM with no RAM declared

Docs: <https://www.nesdev.org/wiki/NROM>, <https://www.nesdev.org/wiki/INES>
(finding 3 of issue #23)

iNES 1.0 header with mapper 0, 16 KiB PRG, 8 KiB CHR, byte 8 = `0`. Reads
`$6000` (initial, after writing `$A5`, after writing `$5A`, and via
`LDA $5FF0,X`), and `$7FFF` (initial, after writing `$3C`).

```text
res  ratnes: [00,A5,5A,00,3C,A5]
res  mesen : [00,A5,5A,00,3C,A5]
```

**Reading:** Agree — both give 8 KiB of writable PRG RAM at `$6000–$7FFF` when
iNES 1.0 byte 8 is `0`. Per NESdev documentation (and issue #23 finding 3),
standard NROM/AxROM/UxROM/CNROM boards have no PRG RAM (open bus at
`$6000–$7FFF`), so agreement here reflects the shared iNES 1.0 compatibility
convention, not NROM hardware.

### 13. `p13_len_halt_reload` — Length counter halt/reload races

Docs: <https://www.nesdev.org/wiki/APU_Length_Counter>
(`UNPINNED` comments at `crates/apu/src/length.rt:24,86`)

Sweeps `$4003` reload or `$4000` halt writes across 8 consecutive CPU cycles
around the 4-step `14913` half-frame clock:
- `ld0`: counter = 0, write `$4003 = $18` (load 2); bitmask `r0 | r1<<1 | r2<<2`
  after 0, 1, 2 more clocks (`01` = decremented to 1; `03` = loaded as 2).
- `ld1`: counter = 1, write `$4003 = $08` (load 254); `00` = reload ignored and
  decremented to 0; `01` = active.
- `h1`: counter = 1, halt = 0, write `$4000 = $30` (halt = 1).
- `h0`: counter = 1, halt = 1, write `$4000 = $10` (halt = 0).

```text
ld0  ratnes: [01,01,01,03,03,03,03,03]
ld0  mesen : [01,01,03,03,03,03,03,03]
ld1  ratnes: [01,01,01,01,01,01,01,01]
ld1  mesen : [01,01,00,00,01,01,01,01]
h1   ratnes: [01,01,01,00,00,00,00,00]
h1   mesen : [01,01,00,00,00,00,00,00]
h0   ratnes: [00,00,00,01,01,01,01,01]
h0   mesen : [00,00,01,01,01,01,01,01]
```

**Reading:** **Agree (pure 1-cycle initial APU parity difference).** Because
the probe loop body has an odd cycle count before `if i % 2 == 1: delay(3)`,
the `STA $4017` parity toggles each step. Replaying the exact probe sequence
in a Python model of `crates/apu/src/length.rt` + `frame.rt` reproduces
ratnes's table verbatim at `odd = false` (`ld1 = [1×8]`, `h1 = [1,1,1,0×5]`,
`h0 = [0,0,0,1×5]`) and Mesen's table verbatim at `odd = true`
(`ld1 = [1,1,0,0,1×4]`, `h1 = [1,1,0×6]`, `h0 = [0,0,1×6]`). Hardware coverage:
`onscreen:blargg_apu_2005.07.30/10.len_halt_timing.nes` and
`11.len_reload_timing.nes` (both pass).

### 14. `p14_v_copy_delay` — Second `$2006` write `t -> v` copy delay

Docs: <https://www.nesdev.org/wiki/PPU_scrolling#Register_controls>
(`UNPINNED` `V_COPY_DELAY_DOTS = 3` at `crates/ppu/src/lib.rt:50`)

BG row 5 (`$20A0`) is transparent and row 7 (`$20E0`) is solid opaque; sprite 0
is a single opaque row at `x = 120..127` on scanline 41. Pre-loads the 1st
`$2006` write (`$20`) early, sweeps the 2nd `$2006` write (`$E0`) one PPU dot
at a time across dots `92..115`, and reads `$2002 & $40` afterward.

```text
hit  ratnes: [40,40,40,40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00,00]
hit  mesen : [40,40,40,40,40,40,40,40,40,40,40,40,00,00,00,00,00,00,00,00,00,00,00,00]
```

**Reading:** **Differ by 1 dot (lead).** Since `p09` (`$2005` `fine_x`) and
`p03` (sprite 0 hit) both align identically between ratnes and Mesen 2.1.1,
ratnes's `V_COPY_DELAY_DOTS = 3` makes the 2nd `$2006` write's `t -> v` copy
land 1 dot later than Mesen 2.1.1 (`i = 12 -> 13` vs `i = 11 -> 12`). Check
against real hardware / Visual 2C02 timing before changing the constant.

### 15. `p15_irq_clear_parity` — Deferred `$4015` IRQ flag clear

Docs: <https://www.nesdev.org/wiki/APU_Frame_Counter> (undocumented behavior
noted in issue #22)

After triggering a frame IRQ, reads `$4015` twice at minimum 6502 spacing
(`+4, +6, +7` cycles) on both parities (`rd_A`, `rd_B`), and executes
`CLI; LDA $4015; SEI` at 4 even-spaced offsets on both parities (`cli_A`,
`cli_B`).

```text
rd_A   ratnes: [40,00,00,00]
rd_A   mesen : [40,00,00,00]
rd_B   ratnes: [40,00,00,00]
rd_B   mesen : [40,00,00,00]
cli_A  ratnes: [01,01,01,01]
cli_A  mesen : [01,01,01,01]
cli_B  ratnes: [01,01,01,01]
cli_B  mesen : [01,01,01,01]
```

**Reading:** Agree. Because `CLI` polls `/IRQ` at the end of `LDA $4015`
(before the deferred PUT->GET clear runs on `t0 + 1` or `t0 + 2`) and the next
possible `$4015` read is at `t0 + 4`, this probe observes the IRQ still asserted
during `LDA $4015` and cleared by `t0 + 4` on both parities. Hardware coverage
for the 1-cycle PUT->GET deferral itself: `blargg:apu_test/rom_singles/6-irq_flag_timing.nes`,
`blargg_apu_2005.07.30/07.irq_flag_timing.nes`, and
`accuracycoin:APU Tests / Frame Counter IRQ` (all pass on NTSC).
