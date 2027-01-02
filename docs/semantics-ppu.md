# PPU Formal Semantics (`crates/ppu`)

This document describes the formal specification of the 2C02/2C07 PPU in `crates/ppu/specs/`,
how the Rattle implementation in `crates/ppu/src/` is proved to compute it, the standalone
theorems proved over the specification, the hardware/code findings noticed while writing the
specification, and a recipe for proving similar stateful hardware crates.

## What is specified

All specification files are AnTT modules under `crates/ppu/specs/`, re-exported through
`crates/ppu/specs/Lib.antt` so `.rt` contracts refer to every definition as `specs.NAME`.
Bazel picks up `specs/**/*.antt` and `proofs/**/*.antt` automatically via `rattle_library` —
no `BUILD.bazel` changes were needed.

| File | Contents | NESdev sources |
|---|---|---|
| `crates/ppu/specs/Palette.antt` | `mirror_index`, `read_color`, `pack_pixel` | [PPU palettes](https://www.nesdev.org/wiki/PPU_palettes), [PPUMASK](https://www.nesdev.org/wiki/PPU_registers#PPUMASK) |
| `crates/ppu/specs/Timing.antt` | `lines_for`, `dots_per_line`, `region_timing`, `vblank_start_line`, `vblank_start_pos`, `frame_dots`, `dots_to_vblank`, `increment_x_v`, `increment_x`, `increment_y_v`, `increment_y`, `copy_horizontal`, `copy_vertical`, `skip_last_dot`, `next_pos`, `finish_frame_ppu`, `finish_frame_video`, `advance_dot_ppu`, `advance_dot_video`, `ppu_is_rendering` | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing), [PPU scrolling](https://www.nesdev.org/wiki/PPU_scrolling) |
| `crates/ppu/specs/Background.antt` | `bg_new`, `nt_addr`, `at_addr`, `pt_addr`, `bg_shift`, `bg_tile_palette`, `bg_load_shifters`, `access_lands`, `bg_step_access`, `bg_raises_ale`, `bus_only`, `bg_store_low_address`, `bg_ale_conflict`, `bg_ale_contended`, `bg_ale_plain`, `bg_ale_body`, `bg_bus_ale`, `bg_names_ale_body`, `bg_names_ale`, `bg_read_under_body`, `bg_read_under_access`, `bg_read_body`, `bg_bus_read`, `bg_names_read`, `bg_keep_instead`, `bg_last_dot_body`, `bg_store_in_last_dot`, `bg_stops_early`, `bg_starts_early`, `bg_fetch_addr`, `bg_open_bus_body`, `bg_open_bus`, `bg_stepped_v`, `bg_step_v`, `bg_land_on_step`, `bg_fetch_body`, `bg_fetch_step`, `bg_unused_body`, `bg_unused_nt_fetch`, `bg_idle_ale` | [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [PPU scrolling](https://www.nesdev.org/wiki/PPU_scrolling) |
| `crates/ppu/specs/Sprites.antt` | `spr_new`, `spr_only`, `spr_secondary_byte`, `spr_inc_oam2_addr`, `spr_restart_secondary`, `spr_clear_body`, `spr_clear_step`, `spr_pre_render_body`, `spr_pre_render_step`, `sprite_height_nat`, `sprite_height`, `spr_in_range`, `spr_primary_byte`, `spr_copy_step`, `spr_ends_eval`, `spr_close_eval`, `spr_ctrl_ahead`, `spr_row_of`, `spr_step_addr`, `spr_settled_addr`, `spr_eval_body`, `spr_eval_step`, `spr_eval_last`, `spr_visible_step`, `spr_uses_primary`, `spr_shows_primary`, `spr_evaluates`, `spr_addr_at_rise`, `spr_corrupt_steps`, `spr_copy_row`, `reverse_bits_steps`, `reverse_bits`, `sprite_pattern_addr`, `spr_turn_rows`, `spr_show_secondary`, `spr_latch_row`, `spr_fetch_oam_body`, `spr_fetch_oam`, `spr_first_dot`, `spr_switch_body`, `spr_switch_step`, `fetch_only`, `spr_pattern_addr`, `spr_pattern_body`, `spr_fetch_pattern`, `spr_fetch_body`, `spr_fetch_step`, `spr_counting_reset_steps`, `spr_apply_counting_reset`, `spr_front_steps`, `spr_front_pixel`, `spr_shift_one`, `spr_shift_steps`, `spr_shift_all` | [PPU sprite evaluation](https://www.nesdev.org/wiki/PPU_sprite_evaluation), [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [PPU errata](https://www.nesdev.org/wiki/PPU_errata) |
| `crates/ppu/specs/Latch.antt` | `decay_steps`, `reg_tick_decay`, `refresh_age_steps`, `reg_refresh_latch`, `reg_follow` | [PPU registers](https://www.nesdev.org/wiki/PPU_registers), [Open bus behavior](https://www.nesdev.org/wiki/Open_bus_behavior#PPU_open_bus) |
| `crates/ppu/specs/Pixel.antt` | `pixel_new`, `is_border_pixel`, `pixel_shown_addr`, `pixel_own_address`, `pixel_held`, `pixel_capture`, `pixel_background`, `pixel_sprite`, `pixel_choose`, `pixel_only`, `pixel_show`, `pixel_colored`, `pixel_advance`, `pixel_step_body`, `pixel_step` | [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [PPUMASK](https://www.nesdev.org/wiki/PPU_registers#PPUMASK) |
| `crates/ppu/specs/Registers.antt` | `some_moment`, `in_render_line`, `reg_locked`, `reg_misses_set`, `reg_read_status`, `reg_read_oam_data`, `reg_write_oam_data`, `mask_wait`, `reg_seen`, `reg_shown`, `with_names`, `with_column`, `with_line`, `reg_reload_again`, `reg_write_ctrl`, `reg_write_mask`, `reg_write_scroll`, `reg_copy_again`, `reg_write_addr`, `access_wait`, `loses_second`, `address_step`, `reg_begin_body`, `reg_begin_access`, `reg_inc_v_after_data`, `reg_is_buffer`, `reg_port_body`, `reg_port_at`, `reg_port_byte`, `reg_read_data_body`, `data_only`, `reg_read_data`, `reg_store`, `reg_finish_body`, `reg_finish_access`, `reg_spoil_rows`, `reg_turn_again`, `reg_holds_addr`, `reg_oam_addr_body`, `reg_write_oam_addr`, `reg_read`, `reg_write_with_bus`, `reg_write` | [PPU registers](https://www.nesdev.org/wiki/PPU_registers), [VBL Flag Timing](https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing), [PPU power up state](https://www.nesdev.org/wiki/PPU_power_up_state), [Bit 0 race condition](https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition) |
| `crates/ppu/specs/Ppu.antt` | `video_new`, `ppu_power_on_flags`, `ppu_power_on`, `ppu_restart`, `ppu_reset`, `ppu_nmi`, `ppu_blank_line`, `ppu_vblank_ends_next`, `conflict_vertical`, `line_only`, `ppu_count_waits`, `ppu_visible_d0_body`, `ppu_tick_visible_d0`, `ppu_picture_body`, `ppu_tick_picture`, `ppu_sprite_fetch_body`, `ppu_tick_sprite_fetch`, `ppu_prefetch_body`, `ppu_tick_prefetch`, `ppu_visible_body`, `ppu_tick_visible`, `ppu_pre_render_body`, `ppu_clear_flags`, `ppu_tick_pre_render`, `ppu_tick_blank`, `ppu_sprite_latch_body`, `ppu_tick_sprite_latch`, `ppu_reload_body`, `ppu_reload_v`, `dot_only`, `ppu_open_bus`, `ppu_line_body`, `ppu_finish`, `ppu_tick_line`, `ppu_end_dot`, `ppu_tick_mask`, `ppu_begin_dot`, `ppu_tick`, `keeps_board`, `ppu_tick_step` | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing), [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [NMI](https://www.nesdev.org/wiki/NMI), [PPU-internal bus conflicts](https://www.nesdev.org/wiki/PPU_glitches#PPU-internal_bus_conflicts) |
| `crates/ppu/specs/Theorems.antt` | `step_pos`, `PpuOp`/`apply_op_ppu`, and the 20+ theorem groups proved in `crates/ppu/proofs/Theorems.antt` | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing), [PPU registers](https://www.nesdev.org/wiki/PPU_registers), [NMI](https://www.nesdev.org/wiki/NMI) |
| `crates/ppu/specs/Codec.antt`, `StateCodec.antt` | Primitive little-endian byte codecs and full/key savestate codec specs (`encode_ppu`, `encode_key`, `decode_ppu`, `decode_key_into`, `PpuValid`, `PpuKeyValid`, `KeyEq`) | [savestate-format.md](savestate-format.md) |
| `crates/ppu/specs/Facts.antt`, `Range.antt` | Exported PPU proof terms and beam/range helpers consumed by `crates/nes` and `crates/lift` | — |
| `crates/ppu/specs/Stretches.antt`, `Many.antt`, `Dark.antt`, `Decay.antt` | What `many.rt` promises: many dots without a fetch as one step | [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering) |
| `crates/ppu/specs/Whole.antt`, `Lines.antt`, `Unseen.antt`, `Ends.antt`, `Jump.antt` and the units below them | Lines with rendering on in closed form; see [Lines at once](#lines-at-once) | [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [PPU sprite evaluation](https://www.nesdev.org/wiki/PPU_sprite_evaluation) |
| `crates/ppu/specs/Lookalikes.antt`, `Events.antt` | For `crates/quick`: a dot does the same with two cartridges that look alike on the PPU's bus (`tick-alike`), and in the dots between two events of the vertical blank the interrupt line and the count of blanks hold still (`tick_between`) | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing) |
| `crates/ppu/specs/Lib.antt` | Root module re-exporting all submodules and definitions | — |

Cartridge nametable/CHR reads and writes reuse `Rattle.cart.specs.Cart` directly
(`cart_ppu_read_val`, `cart_ppu_write_cart`, `cart_ppu_write_ciram`, `cart_ppu_addr`), so the
PPU semantics compose with the cartridge specification without duplicating mirroring logic.

### Coverage

All **193 / 193** functions of the machine and of the savestate codec in `crates/ppu` are formally
specified and proved exact: all **172 / 172** machine functions carry `ensures sem` (or `sem_ppu` /
`sem_video`), and all **21 / 21** savestate codec functions in `crates/ppu/src/state.rt` carry
`ensures codec` (plus `valid` / `roundtrip` on `save` and `valid` / `key_injective`
on `key`). The crate is `#![total]` with **0** `#[partial]` annotations and **0** axioms.

| File | Semantic `ensures` / Total | Notes |
|---|---:|---|
| `crates/ppu/src/palette.rt` | 4 / 4 | `mirror_index`, `read_color`, `grey`, `pack_pixel` |
| `crates/ppu/src/timing.rt` | 9 / 9 | `region_timing`, `increment_x`, `increment_y`, `row_below`, `copy_horizontal`, `copy_vertical`, `is_rendering`, `advance_dot`, `finish_frame` (`advance_dot` and `finish_frame` carry both `sem_ppu` and `sem_video`) |
| `crates/ppu/src/background.rt` | 27 / 27 | `new`, `shift`, `tile_palette`, `load_shifters`, `bus_ale`, `names_ale`, `store_low_address`, `bus_read`, `read_under_access`, `raises_ale`, `access_lands`, `step_access`, `store_in_last_dot`, `keep_instead`, `names_read`, `stops_early`, `starts_early`, `open_bus`, `fetch_addr`, `step_v`, `land_on_step`, `fetch_step`, `unused_nt_fetch`, `idle_ale`, `nt_addr`, `at_addr`, `pt_addr` |
| `crates/ppu/src/sprites.rt` | 41 / 41 | `new`, `inc_oam2_addr`, `restart_secondary`, `clear_step`, `pre_render_step`, `eval_step`, `ends_eval`, `close_eval`, `copy_step`, `uses_oam`, `pulse`, `counts_up`, `step_late`, `ctrl_ahead`, `row_of`, `step_addr`, `settled_addr`, `eval_last`, `visible_step`, `uses_primary`, `shows_primary`, `turn_rows`, `evaluates`, `addr_at_rise`, `primary_byte`, `switch_step`, `sprite_height`, `in_range`, `latch_row`, `fetch_oam`, `show_secondary`, `first_dot`, `fetch_step`, `fetch_pattern`, `pattern_addr`, `sprite_pattern_addr`, `reverse_bits`, `apply_counting_reset`, `front_pixel`, `shift_all`, `copy_row` |
| `crates/ppu/src/pixel.rt` | 12 / 12 | `new`, `step`, `leave`, `show`, `advance`, `shown_addr`, `own_address`, `palette_color`, `capture`, `choose`, `background_pixel`, `sprite_pixel` |
| `crates/ppu/src/registers.rt` | 45 / 45 | `some_moment`, `tick_decay`, `refresh_latch`, `follow`, `locked`, `read`, `write`, `write_with_bus`, `write_oam_addr`, `turn_again`, `holds_addr`, `spoil_rows`, `read_status`, `read_oam_data`, `pulse_dot`, `pulse_line`, `steps_only`, `enters`, `step_wait`, `write_oam_data`, `replaced`, `take_back`, `store_late`, `write_scroll`, `seen`, `shown`, `with_names`, `with_column`, `with_line`, `reload_again`, `copy_again`, `write_addr`, `mask_wait`, `access_wait`, `loses_second`, `address_step`, `begin_access`, `is_buffer`, `port_at`, `port_byte`, `read_data`, `write_data`, `store`, `finish_access`, `increment_v_after_data_access` |
| `crates/ppu/src/lib.rt` | 34 / 34 | `new`, `power_on`, `power_on_with_flags`, `reset`, `restart`, `rendering_enabled`, `tick`, `count_waits`, `tick_line`, `end_dot`, `tick_blank`, `tick_sprite_latch`, `reload_v`, `conflict_vertical`, `tick_mask`, `read`, `write`, `write_with_bus`, `replaced`, `read_after`, `write_after`, `nmi`, `renders`, `second_read_waits`, `take_pins`, `blank_line`, `vblank_ends_next`, `tick_visible`, `tick_visible_d0`, `tick_picture`, `tick_sprite_fetch`, `tick_prefetch`, `tick_pre_render`, `is_border_pixel` |
| `crates/ppu/src/state.rt` | 21 / 21 | `ensures codec` on all 21 savestate/key codec functions, plus `valid`/`roundtrip` on `save` and `valid`/`key_injective` on `key` (see "Savestate codec" below) |
| **Total** | **193 / 193** | **All 172 machine functions and all 21 codec functions specified** |

Not counted are nine functions with which a host sets up a console before it starts: the two
tables of power-on palettes and the seven setters of `Ppu` (`set_power_on_palette`,
`set_power_on_palette_by_id`, `set_warmup_enabled`, `set_reset_wired`, `set_chip`, `set_oam_addr_copies`,
`set_slow_rise`). They are total, and nothing more is stated about them.

## Scope completed

1. **Frame timing.** `next_pos` gives the per-region successor of `(scanline, dot, odd_frame)`
   including the odd-frame skip at NTSC `(261, 339)`. `ppu_tick` captures the exact per-dot
   ordering of I/O latch decay, latching of `sprite_overflow_pending`,
   `v_copy_delay`, visible/pre-render/vblank-start dispatch, `mask_delay`, and `advance_dot`.
   `ppu_nmi` captures the NMI line. `reg_read_status` captures NTSC `(241, 1..3)` suppression.
2. **Registers.** Every read and write of `$2000`–`$2007`, with the place of the access within the
   CPU's cycle (`Moment`): loopy registers (`t`, `v`, `fine_x`, `w`) and `v_copy_delay`,
   `read_buffer`, two accesses to `$2007` in neighbouring cycles (`next_access`), address increment (`+1`/`+32`, or coarse-X+Y during rendering),
   `io_latch` and per-bit `latch_age` decay, the lock on writes while the PPU warms up (`reg_locked`), and
   `mask_delay`. The latch goes on following what the PPU shows for one more dot after some reads
   (`reg_follow`), and what a read of `$2007` shows is told by where it comes from (`Port`: `reg_port_at`,
   `reg_port_byte`).
3. **Memory.** Palette mirroring (`$3F10/$3F14/$3F18/$3F1C` -> `$3F00/$3F04/$3F08/$3F0C`),
   greyscale (`$2001` bit 0) and emphasis packing (`$2001` bits 5–7), backdrop palette hack,
   nametable/CHR accesses through `Rattle.cart.specs.Cart`, OAM reads/writes, and attribute byte
   masking (`& 0xE3`, dropping unimplemented bits 2–4).
4. **Rendering.** All of `timing.rt`, `background.rt`, `sprites.rt`, and `lib.rt` are specified
   and proved equal to their specs: scroll increments/copies, background fetches and shifters,
   OAM2 clear/evaluation (including the diagonal sprite overflow bug), sprite fetches/loading/
   bit reversal/counting reset/OAM corruption, sprite sampling/shifting, sprite 0 hit arming,
   pixel mux, and the way of a pixel through the chip's latches to the screen (`pixel.rt`).

5. **Savestate codec.** All 21 functions of `crates/ppu/src/state.rt` are specified in
   `crates/ppu/specs/StateCodec.antt` and proved exact with unconditional round-trip and key
   injectivity (see "Savestate codec" below).

## Region-generic framing (`vblank_start_line`)

`vblank_start_line`, `vblank_start_pos`, and `dots_to_vblank` in
`crates/ppu/specs/Timing.antt` are now functions of `(region_timing r).vblank_start_line`
rather than hardcoded `241` / `82182`. Every theorem in `crates/ppu/specs/Theorems.antt` that
names the vertical blank start line (4, 5, 8, 9, 12, 16, 17, 20) and `Ppu::tick`'s `progress`
contract in `crates/ppu/proofs/Lib.antt` now state it through `(region_timing r).vblank_start_line`
(and `pre_render_line` likewise). `crates/ppu/src/timing.rt:38` matches:
`result.vblank_start_line ≡ (specs.region_timing region).vblank_start_line`.

`vblank_start_line` is `241` on NTSC and PAL (`vblank_start_pos = 82,182`), and **`291`** on
Dendy (`vblank_start_pos = 99,232`; 240 visible lines, 51 post-render lines `240..=290`, 20
vertical blank lines `291..=310`, 1 pre-render line `311`; issue #27,
[Cycle_reference_chart](https://www.nesdev.org/wiki/Cycle_reference_chart),
[PPU_frame_timing](https://www.nesdev.org/wiki/PPU_frame_timing)). All PPU theorem statements
already quantify through `(region_timing r).vblank_start_line`, so moving Dendy to `291`
required no theorem-statement change (`DendyPreRenderToVbl` evaluates to `291 * 341 + 341 =
99,572` dots). Pinned by `tests/test_ppu_regions.py` and `tests/test_region_timing.py`.

## Choosing whether to copy pixels

`Video::new()` and `Output::new()` enable pictures. Callers that construct a
`Video` literal need the new field `blind: false`. A caller interested only
in the machine, its sound and the frame count can set `out.video.blind = true`.
The field belongs to the output, so a savestate or search key never records
it. The chip still fetches tiles, evaluates sprites and signals the cartridge.
The old pixel buffer stays untouched. Clear the flag before a complete frame
to get a fresh picture. Switching halfway through a frame leaves the earlier
pixels as they were.

[`emit_pixel`](../crates/ppu/specs/Pixel.antt) specifies the write at a dot.
[`silent_dots`](../crates/ppu/specs/Shown.antt) describes the effect of a run
of dots on a hidden picture. The accelerated renderer uses the same choice
for [whole rows and spans](../crates/quick/specs/Draw.antt), including the PAL
border. [The output tests](../tests/test_video_output.py) set every old pixel
to a sentinel, alternate between both settings and compare the machine and
the next visible frame against single-cycle execution.

`ratnes run` draws the frames requested for PNGs or hashes. It keeps drawing
throughout a run with a Zapper or other plugged devices, a Vs. cabinet or
`--draw-all`. If picture output is requested with a cycle limit, a movie with
cycle events or a reset, it keeps all frames because a partial picture can
still show pixels from the previous one. Beam search can discard pictures
because it checks RAM conditions with standard pads.

## Lines at once

`Ppu::tick` stays the reference. These theorems say what many ticks amount to, so that a faster way can
be proved equal to them.

- [crates/ppu/src/many.rt](../crates/ppu/src/many.rt) takes many dots in one step while the chip fetches
  nothing: in the vertical blank (`blank`) and with rendering off (`dark`), and `decay` ages the I/O
  latch by any number of dots. Their contracts are in
  [`Stretches`](../crates/ppu/specs/Stretches.antt).
- [`Whole`](../crates/ppu/specs/Whole.antt) has a whole line of the picture with rendering on: every
  byte is read from the cartridge as it stands at dot 1, and the pixels, the sprites and the registers
  follow from those (`whole_line`). [`Lines`](../crates/ppu/specs/Lines.antt) has the same for a part of
  a line, and [`Unseen`](../crates/ppu/specs/Unseen.antt) for the pre-render line. They ask for fewer
  than eight sprites on the next line, and for a cartridge whose answers the chip's own fetches leave as
  they are (`PlainPicture`). [`Carts`](../crates/ppu/specs/Carts.antt) shows that for 23 boards that
  ignore the chip's bus, the MMC1 and the MMC3.
- [`Forget`](../crates/ppu/specs/Forget.antt) and [`Jump`](../crates/ppu/specs/Jump.antt) say what
  remains of lines that nobody looks at, and [`Board`](../crates/ppu/specs/Board.antt) what a board that
  watches the address lines has seen of them. [`Screen`](../crates/ppu/specs/Screen.antt) is for a caller
  who leaves out the pixels.

## Theorems stated in `specs/Theorems.antt` and proved in `proofs/Theorems.antt`

Re-exported via `pub mod Theorems` in `crates/ppu/proofs/Lib.antt` so the hosted build always
checks them:

1. **`NtscFrameNormal`** — NTSC frames without the odd-frame skip take exactly **89,342** dots:
   ```antt
   (odd skip_latched : Bool) →
   ((odd ≡ false) ⊎ (skip_latched ≡ false)) →
   step_pos 89342 Ntsc 0 0 odd skip_latched ≡ (0, 0, not odd)
   ```
2. **`NtscFrameSkip`** — NTSC odd frames with `skip_latched = true` (i.e. `PPUMASK` bits 3–4
   on at the end of dot 339 of pre-render line 261) take exactly **89,341** dots:
   ```antt
   step_pos 89341 Ntsc 0 0 true true ≡ (0, 0, false)
   ```
3. **`PalFrameLength`** and **`DendyFrameLength`** — PAL and Dendy frames always take
   **106,392** dots (no odd-frame skip):
   ```antt
   (odd skip_latched : Bool) →
   step_pos 106392 Pal 0 0 odd skip_latched ≡ (0, 0, not odd)

   (odd skip_latched : Bool) →
   step_pos 106392 Dendy 0 0 odd skip_latched ≡ (0, 0, not odd)
   ```
4. **`VblankSetOnlyAt241_1`** — `vblank` transitions from `false` to `true` during `ppu_tick`
   only at `(scanline = 241, dot = 1)`:
   ```antt
   (ppu : Ppu) (c : Cart) (vid : Video) →
   ppu.scanline < lines_for ppu.region →
   ppu.dot < 341 →
   ppu.vblank ≡ false →
   (ppu_tick ppu c vid).0.vblank ≡ true →
   (ppu.scanline ≡ 241) × (ppu.dot ≡ 1)
   ```
5. **`VblankSuppressedAt241_1`** — At `(241, 1)` with `suppress_vbl = true`, `vblank` stays
   `false` while `vblanks` still increments by 1 (mod 2^64):
   ```antt
   (ppu : Ppu) (c : Cart) (vid : Video) →
   ppu.scanline ≡ 241 →
   ppu.dot ≡ 1 →
   ppu.vblank ≡ false →
   ppu.suppress_vbl ≡ true →
   ((ppu_tick ppu c vid).0.vblank ≡ false)
     × ((ppu_tick ppu c vid).0.vblanks ≡ (ppu.vblanks + 1) % 18446744073709551616)
   ```
6. **`NmiCondition`** — `ppu_nmi` asserts only when `vblank = true`, the enable bit has got to the output
   (`nmi_enabled`), and `suppress_nmi = false`. On a 2C02 that bit is `ctrl & $80`; on a 2C07 or UA6538 it
   is `nmi_on`, which follows some dots after a write ([the registers of a 2C07](#the-registers-of-a-2c07)):
   ```antt
   (ppu : Ppu) →
   ppu_nmi ppu ≡ true →
   (ppu.vblank ≡ true) × (nmi_enabled ppu ≡ true) × (ppu.suppress_nmi ≡ false)
     × (late_bits ppu.region ≡ false → bit_and ppu.ctrl 128 ≢ 0)
   ```
7. **`ReadStatusClears`** — Reading `$2002` always clears both `vblank` and `w`:
   ```antt
   (ppu : Ppu) →
   ((reg_read_status ppu).0.vblank ≡ false) × ((reg_read_status ppu).0.w ≡ false)
   ```

The remaining theorem groups (8–14) state what the console's lifted machine
(`docs/optimality.md` § "The lifted machine") needs from the PPU:

8. **The vertical blank flag rises only at a tick at `(241, 1)`**
   (`RegReadKeepsVblankFalse`, `RegWriteKeepsVblankFalse`, `VblankRiseOnlyAtTick241_1`):
   no read or write of any PPU register can turn `vblank` from `false` to `true`. Combined with
   `VblankSetOnlyAt241_1` over `PpuOp` (`OpTick | OpRead | OpWrite`), the only PPU operation
   after which `vblank` is `true` when it was `false` before is a tick at `(241, 1)`.
9. **The NMI output rises in only two ways**
   (`RegReadKeepsNmiFalse`, `TickNmiRiseOnlyAt241_1`, `RegWriteNmiRiseOnlyCtrl`):
   a register read never turns `ppu_nmi` from `false` to `true`; a tick turns `ppu_nmi` on only
   at `(241, 1)`; and a register write turns `ppu_nmi` on only when writing `$2000` (modulo 8)
   while not warming up, with bit 7 non-zero, while `vblank` is already `true` and
   `suppress_nmi` is `false`. On a 2C07 or UA6538 the second way goes through a tick too: the last of
   the dots that the written bit waits (`late_wait ≡ 1`).
10. **Three ways the NMI output falls**
    (`ReadStatusClearsNmi`, `WriteCtrlClearBit7ClearsNmi`, `TickPreRenderDot1ClearsNmi`):
    reading `$2002` makes `ppu_nmi` `false`; writing `$2000` (modulo 8) with bit 7 clear while
    not warming up makes `ppu_nmi` `false` (on an NTSC console; on the others the line falls when the bit
    arrives, 25); and ticking at `(pre_render_line, 1)` makes `ppu_nmi` `false` (clearing `vblank`).
11. **`ppu_tick` follows `next_pos` for every value of the non-position fields**
    (`TickFollowsNextPos`):
    for every valid `(scanline, dot)`, the post-tick `(scanline, dot, odd_frame)` equals
    `next_pos` applied to the pre-tick position, with `rendering_active` after the tick deciding
    on the odd frame's missing dot.
12. **Exactly one `(241, 1)` per frame, starting from `(241, 1)`**
    (`NtscVblToVblNormal`, `NtscVblToVblSkip`, `PalVblToVbl`, `DendyVblToVbl`):
    from `(241, 1)`, `step_pos` returns to `(241, 1)` (with flipped frame parity) after exactly
    **89,342** dots on NTSC when the odd-frame skip does not apply, **89,341** dots on NTSC when
    `odd = true` and `skip_latched = true`, and **106,392** dots on PAL and Dendy — and visits
    `(241, 1)` at no strictly intermediate step `0 < k < N`.
13. **Register accesses do not move the beam**
    (`RegReadKeepsBeam`, `RegWriteKeepsBeam`):
    no read or write of `$2000`–`$2007` changes `region`, `scanline`, `dot` or `odd_frame`.
14. **Bit-by-bit result of reading `$2002`**
    (`ReadStatusBits`):
    bit 7 is `vblank` masked to `0` inside the suppression window (NTSC `(241, 1)`), bit 6 is
    `sprite0_hit`, bit 5 is `sprite_overflow`, and bits 4–0 are the low five bits of `io_latch`.

The next six theorem groups (15–20) discharge the hypotheses `crates/nes` previously carried
about `crates/ppu` and supply the PPU's obligations for R1 (`ticks` and `nmi`):

15. **Cartridge board invariance**
    (`PpuTickKeepsBoard`, `PpuReadKeepsBoard`, `PpuWriteKeepsBoard`; also exported as
    `ensures keeps_board { specs.keeps_board cart.old cart.new }` on `Ppu::tick`, `Ppu::read`,
    and `Ppu::write`):
    `keeps_board c0 c1` guarantees that non-MMC3 boards (`Nrom`, `Mmc1`, `Uxrom`, `Cnrom`,
    `Axrom`) are completely unchanged (`c1.board ≡ c0.board`), while `Board.Mmc3` preserves the
    `Mmc3` variant tag while allowing `mmc3_ppu_addr` A12 counter/latch updates.
16. **Exact single-dot step**
    (`PpuTickStep`; also exported as `ensures step { specs.ppu_tick_step self.old self.new }`
    on `Ppu::tick`):
    discharges `crates/nes`'s `PpuTickStepHyp` parameterized by
    `(region_timing p.region).vblank_start_line` and `pre_render_line`. At
    `(vblank_start_line, 1)`, `vblanks` rises by 1 mod `2^64` and the beam moves to
    `(vblank_start_line, 2)`; elsewhere, `vblanks` is unchanged and `dots_to_vblank` drops by
    1, or by 2 on the NTSC odd-frame skip `(261, 339) -> (0, 0)`.
    *Note on the unguarded hypothesis*: without `ppu.scanline < lines_for ppu.region` and
    `ppu.dot < 341`, `PpuTickStepHyp` is **false** — counterexample: `region = Ntsc,
    scanline = 262, dot = 340`, where `advance_dot_ppu` wraps to `(0, 0)`
    (`dots_to_vblank Ntsc 0 0 = 82182`) while saturating nat subtraction gives
    `dots_to_vblank Ntsc 262 340 = (89342 - 89682) + 82182 = 82182`, so `dots_to_vblank` does
    not drop by 1 or 2. `Ppu` carries the struct invariants `scanline_ok` and `dot_ok`
    (`crates/ppu/src/lib.rt:171-172`), so `Ppu::tick`'s `ensures step` holds unconditionally
    for every valid `Ppu`.
17. **Exact NMI-field semantics**
    (`PpuNmiSemantics`):
    gives the exact update of `vblank`, `ctrl`, `suppress_nmi`, and `suppress_vbl`, and of `nmi_on` and
    `late_wait`, under `ppu_restart`, `reg_read`, `reg_write`, and `ppu_tick` (for valid positions):
    - `ppu_restart`: preserves `vblank`, clears `ctrl = 0`, `suppress_nmi = false`,
      `suppress_vbl = false`, `nmi_on = false` and `late_wait = 0`, so `ppu_nmi = false`.
    - `reg_read`: preserves `ctrl`; on `$2002` (mod 8) clears `vblank`, sets `suppress_nmi`
      on dots 1–3 of the region's suppression window, and sets `suppress_vbl` on dot 1.
    - `reg_write`: preserves `vblank` and `suppress_vbl`; sets `ctrl = byte` only when `reg & 7 == 0`
      and the registers aren't locked (`reg_locked ppu some_moment ≡ false`). Such a write sets
      `suppress_nmi` if the PPU still warms up, and otherwise leaves it as it is.
      (`reg_write_with_bus_nmi_fields` in `Facts.antt` has the same for a write at any moment.)
    - `ppu_tick`: preserves `ctrl`; clears `vblank`, `suppress_nmi`, `suppress_vbl` at
      `(pre_render_line, 1)`; at `(vblank_start_line, 1)` sets `vblank = true` unless
      `suppress_vbl` is set, and clears `suppress_vbl`.
    - A read leaves `nmi_on` and `late_wait` alone, a write may start `late_wait` but never touches
      `nmi_on`, and a tick counts `late_wait` down and sets `nmi_on` from `ctrl` with the last dot.
18. **Reset by the console's wiring**
    (`ResetByWiring`):
    with `reset_wired` (NES-001), `ppu_reset` restarts the beam at `(0, restart_dot)`; preserves `region`,
    `vblanks`, and `vblank`; clears `ctrl = 0`, `suppress_nmi = false`, `suppress_vbl = false`,
    and `odd_frame = false`; sets `warming_up = warmup_enabled`; and
    leaves `ppu_nmi = false`. Without it (Famicom, NES-101), `ppu_reset` changes nothing.
19. **Warm-up write lock**
    (`WriteWarmupKeepsCtrlAndNmi`):
    while the registers are locked, `reg_write` cannot alter `ctrl`, `vblank`, `suppress_nmi`,
    `suppress_vbl`, or `ppu_nmi`. They are locked (`reg_locked`) as long as `warming_up = true`, but for a write
    that is still under way in the dot that ends the warm-up. `Facts.antt` has both directions:
    `locked_is_warm` (locked only while the PPU warms up), and `locked_lets_go` (a write that counts during
    the warm-up is on the pre-render line, not past dot 1, and dot 1 comes before the write ends).
20. **Minimum dots from pre-render dot 1 to the next vertical blank start**
    (`NtscPreRenderToVblNormal`, `NtscPreRenderToVblSkip`, `PalPreRenderToVbl`,
    `DendyPreRenderToVbl`):
    bounds how soon after clearing `vblank` / `suppress_nmi` at `(pre_render_line, 1)` the
    next `(vblank_start_line, 1)` rise can occur, and proves no strictly intermediate dot hits
    `(vblank_start_line, 1)`:
    - NTSC skip (`odd = true, skip_latched = true`): **82,521** dots (`339 + 241 * 341 + 1`).
    - NTSC normal (`odd = false` or `skip_latched = false`): **82,522** dots (`340 + 241 * 341 + 1`).
    - PAL: **82,522** dots (`340 + 241 * 341 + 1`).
    - Dendy: **`vbl * 341 + 341`** dots (**99,572** with `vbl = 291`).

Two are about [the registers of a 2C07](#the-registers-of-a-2c07), and proved in
[`specs/LateBits.antt`](../crates/ppu/specs/LateBits.antt):

24. **An NTSC PPU is never late** (`NtscIsNeverLate`): at power-on and after a reset that reaches the PPU
    `late_wait` is 0 and `nmi_on` is `false`. Every read, every write and every dot of an NTSC console keep
    that. So its NMI line follows from `vblank`, `ctrl` and `suppress_nmi` alone.
25. **On a 2C07 or UA6538 the enable bit comes late** (`EnableBitComesLate`): a write to `$2000`, with the
    warm-up over, leaves `ppu_nmi` as it is. `nmi_on` keeps its old value until the last of `reg_late_wait`
    dots, at least one, and with that dot it becomes bit 7 of the written byte, if neither `$2000` nor
    `$2001` is written in between.

## R1 field-by-field coverage (`ticks` and `nmi`)

`R1Deps` in `R1.antt.txt` couples the concrete console to the lifted machine `L`. Below is
what `crates/ppu` proves for the PPU-dependent obligations and what remains in
`crates/nes` / `crates/lift`:

| R1 obligation | PPU theorem(s) / contract(s) serving it | Remaining outside `crates/ppu` |
|---|---|---|
| `ticks` (counting frame ticks via `counters.vblanks`) | `PpuTickStep` (`ensures step` on `Ppu::tick`), `VblankRiseOnlyAtTick241_1`, `NtscVblToVblNormal`, `NtscVblToVblSkip`, `PalVblToVbl`, `DendyVblToVbl`, `RegReadKeepsBeam`, `RegWriteKeepsBeam`, `ResetByWiring` (a reset restarts the beam at `(0, 0)` or changes nothing, by the console's wiring; it preserves `vblanks`) | `crates/nes` must connect `Ppu::vblanks` to `counters.vblanks` and account for the CPU-to-PPU clock divider (`NtscMinCyclesPerFrame`, `PalMinCyclesPerFrame`, `DendyMinCyclesPerFrame`) and `u64` rollover / `Meter`. |
| `nmi` (`LineLink` across `tick`, `read`, `write`, `reset`, and warm-up) | `NmiCondition`, `PpuNmiSemantics`, `RegReadKeepsNmiFalse`, `TickNmiRiseOnlyAt241_1`, `RegWriteNmiRiseOnlyCtrl`, `ReadStatusClearsNmi`, `WriteCtrlClearBit7ClearsNmi`, `TickPreRenderDot1ClearsNmi`, `ReadStatusBits`, `ResetByWiring`, `WriteWarmupKeepsCtrlAndNmi`, `NtscPreRenderToVblNormal`, `NtscPreRenderToVblSkip`, `PalPreRenderToVbl`, `DendyPreRenderToVbl` | `crates/nes` / `crates/lift` must connect `Ppu::nmi()` sampled at `timing.lines_at` to the CPU's edge detector (`nmi_prev`, `nmi_pending`, `nmi_inhibit`), model the CPU's view of `$2000` / `$2002` writes/reads across the oracle boundary, and prove the exact `gap` / `Spaced` bound using the per-region minimum dot counts above. |
| `PpuTickKeepsBoard` (supporting `memory` / NROM invariance) | `PpuTickKeepsBoard`, `PpuReadKeepsBoard`, `PpuWriteKeepsBoard` (`ensures keeps_board` on `tick`, `read`, `write`) | `crates/nes` can replace its `PpuTickKeepsBoard` hypothesis directly with `ensures keeps_board`. |

## Findings (where the code differs from, refines, or goes beyond the wiki)

1. **When `$2001` acts** (`registers::mask_wait`). NESdev gives 2 to 5 dots by revision and
   alignment ([PPUMASK](https://www.nesdev.org/wiki/PPU_registers#PPUMASK)). ratnes takes the first
   dot that begins after M2 has fallen, as the 2C02's netlist does; see
   [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks).
2. **When `$2007` acts while rendering** (`registers::access_wait`, `PPUDATA_ACCESS_DOTS`): from the
   same source. `ppudata_read_pending` counts a read down from at most 6 to 1, and a write from at
   most 12 to 7.
3. **`tick_decay` with `latch_decay_dots == 0`** (`crates/ppu/src/registers.rt:23`): returns
   immediately without decaying any bits, acting as infinite decay rather than immediate
   0-dot decay. `latch_age[i].saturating_add(1)` clamps at `2^64 - 1`.
4. **Deferred `$2007` increment during rendering**: `read_data` and `write_data` start the wait of
   finding 2 (`begin_access`), and `v` steps when it ends, in `background::bus_ale`, `names_ale` or
   `bus_read`, or in `registers::finish_access` when rendering has stopped meanwhile.
5. **`background::fetch_step` step 4 reads post-`bus_read` `ppu.v`**
   (`crates/ppu/src/background.rt:149-153`): `bus_read` can execute `increment_x`/`increment_y`
   if `ppudata_read_pending == 1`, so the attribute byte shift uses `r.0.v` (post-read), not
   the pre-read `ppu.v`. The spec mirrors this exact ordering.
6. **Sprite 0 hit and sprite overflow** (`crates/ppu/src/pixel.rt`, `crates/ppu/src/sprites.rt`):
   sprite 0's hit is found in the dot after the one in which the shift registers show the pixel,
   where the chip chooses between background and sprite. Evaluation sets `sprite_overflow_pending`,
   which goes over into `sprite_overflow` at the start of the next `Ppu::tick`. On dot 1 of the
   pre-render line that comes before `tick_pre_render` clears both flags and the pending bit.
7. **Pre-render line sprite fetch wraps `scanline` to 8 bits**
   (`crates/ppu/src/sprites.rt:310`): `eff_line = ppu.scanline & 0xFF` wraps NTSC pre-render
   line `261` to `5` (and PAL/Dendy `311` to `55`) when computing sprite pattern row addresses
   and range checks during pre-render sprite fetches.
8. **2C02 high pattern shifter fills with `1`** (`crates/ppu/src/background.rt:55`):
   `shift_pat_hi = (shift_pat_hi << 1) | 1`, modelling the 2C02 hardware quirk noted in the
   code comment ([PPU rendering](https://www.nesdev.org/wiki/PPU_rendering)).
9. **PAL and Dendy lines** (`region_timing` in `crates/ppu/src/timing.rt`): PAL's are in the tables on the
   2C07's own die, which `tests/test_chip_tables.py` reads; Dendy's follow the
   [Cycle reference chart](https://www.nesdev.org/wiki/Cycle_reference_chart) and are marked `UNPINNED`.
   Neither leaves out a dot (`odd_frame_skip = false`).
10. **`Ppu::vblanks` wraps at `2^64`** (`crates/ppu/src/lib.rt:299`): uses `wrapping_add(1)`
    so `tick` stays unconditionally total without a precondition on frame count.
11. **`$2002` read suppression window** (`registers::read_status` and its spec `reg_read_status`): on the line
    on which vertical blank starts, on all three consoles. A read during which dot 1 comes returns VBL as `0`, and
    sets `suppress_vbl` and `suppress_nmi`; one on the next two dots reads VBL as usual, clears it and sets
    `suppress_nmi`. Test ROMs pin it on NTSC only; on PAL and Dendy the width is marked `UNPINNED`.
12. **Two accesses to `$2007` in neighbouring cycles outside rendering**
    follow the same rule as while the PPU renders (`registers::begin_access`, `finish_access`): what
    the second one returns, and whether it counts, follows from the position of the
    clocks. A second write also makes the first one store two bytes (rule 4 of
    [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks);
    [PPUDATA](https://www.nesdev.org/wiki/PPU_registers#PPUDATA)).
13. **The way of a pixel to the screen** (`crates/ppu/src/pixel.rt`, `crates/ppu/specs/Pixel.antt`):
    a pixel passes through one latch in each half of a dot, and what `$2000` to `$2006` hold counts
    where the latch behind it closes. For the pixel that the shift registers show in dot D, fine X,
    the sprites' enable bit and the two left-column bits count at the end of dot D, and the
    background's enable bit in the middle of D + 1, where a layer that is off lets the other show
    through (`choose`). Dot D + 2 reads the palette, and greyscale counts at its end. The screen
    shows the colour from the middle of D + 3 to the middle of D + 4 with the emphasis of that time
    (`show`), and the picture keeps the one in the middle of the pixel. Read from the 2C02's netlist
    (`tests/test_ppu.py`, `tests/test_clock_edges.py`), but for greyscale's last half dot, which is
    the console's ([pinning.md](pinning.md#the-delay-between-the-chips)).
14. **The background palette hack** (`pixel::own_address`): with rendering off the picture has the
    backdrop, or the palette's entry at `v`
    ([PPU palettes](https://www.nesdev.org/wiki/PPU_palettes#The_background_palette_hack)). The
    colour comes a dot after its address, so a new `v` shows from the second dot after the one in which a
    write to `$2006` or an access to `$2007` changed it, and a byte written to the palettes shows
    for a dot before `v` moves on. Read from the simulated chips in all four positions
    (`tests/test_palette_hack.py`). Greyscale counts apart from it, at its own time.

## Proof notes and lessons for the next crate

- **`get_elem?-eq-get_or` in `default_tactic`**: adding
  `pub ruleset default_tactic = (auto, get_elem?-eq-get_or)` in `crates/ppu/proofs/Lib.antt`
  closes almost all array-index vs `get_or` goals automatically.
- **Factor `ppu_tick_visible` into `unfoldable pub` pieces to avoid exponential substitution**:
  AnTT `let` bindings substitute syntactically, so keeping `p0`/`r_d0`/all five dot ranges inside a
  single `abbrev` exceeded the 200,000-step conversion limit. Factoring `ppu_tick_visible_d0`,
  `ppu_tick_visible_rest`, `ppu_tick_visible_1_256`, and `ppu_tick_visible_else` as
  `unfoldable pub` (with no semantic change) made `ppu_tick_visible` verify cleanly.
- **Avoid `rw` on large `step_pos` terms**: `rw` tries to normalize `step_pos (261 * 341)` and
  `step_pos (311 * 341)` when searching for the left endpoint, hitting the recursion limit in
  `◌&&◌` / `is_le`. Writing a 3-line `step_pos_chain` helper using `step_pos_add`, `ap`, and
  `∙` avoids `rw` completely and typechecks instantaneously.
- **Use `cond-p` / `cond-eq` instead of large `grind` calls**: on deeply nested functions like
  `ppu_tick_visible`, `ppu_tick_pre_render`, and `vblank-suppressed-at-241-1`, splitting each
  `cond` with a 2-line helper (`cond-p` / `cond-eq`) avoids hitting `grind`'s step limit.
- **Direction of `subst` on loop invariants**: when `decay_steps (8 - i)` has already unfolded
  to `decay_steps (suc (8 - (i + 1)))`, `rw step` fails; use
  `subst (λ n. decay_steps n i cur ≡ ...) step inv` explicitly.
- **Nested `set` and `bit_and` inside loops**: `registers-tick_decay-loop-i-preserved` uses
  `native.List.{set-set, get_or-set_same, length-set}` and `native.Bits.bit_and-two-pow-sub-one`;
  `sprites-shift_all-loop-i-preserved` uses `native.List.{set-get_or, get_or-set_same, length-set}`.
- **`data` is reserved in AnTT**: escape parameters named `data` as `«data»` in `.rt` clauses
  and name them `byte` in `.antt` specs.
- **`pub mod Theorems` goes right under `mod proofs ... where`** at the top of `proofs/Lib.antt`.
- **Two subtle bugs caught by the proof**:
  - `specs/Background.antt` initially used pre-read `ppu.v` instead of post-read `r.0.v` in
    `bg_fetch_step` step 4.
  - `specs/Sprites.antt` initially initialized `attr = replicate 8 255` instead of
    `replicate 8 0` (the code initializes `[0; 8]`).

## PAL and Dendy

Changes from the region audit (issue #28), proved step by step as `sem-ppu4`. `vblank_start_line`
is **not** changed here (Dendy line `291` is #27, tracked separately).

### Step 1: `$2002` VBL/NMI suppression on PAL and Dendy

- **Wiki:**
  - [PPU_registers#Vblank_flag](https://www.nesdev.org/wiki/PPU_registers#Vblank_flag): reading
    `$2002` on the exact dot before VBL is set reads `0`, clears the flag, and can suppress NMI
    on NTSC, PAL, and Dendy (on Dendy it can even drop every frame).
  - [PPU_frame_timing](https://www.nesdev.org/wiki/PPU_frame_timing): *"Only the NTSC PPU is
    covered, though most probably applies to the PAL PPU."*
- **Implemented:** Set `vblank_suppress_enabled = true` for `Region::Pal` and `Region::Dendy`
  in `crates/ppu/src/timing.rt` and `crates/ppu/specs/Timing.antt`; updated the stale comment in
  `crates/ppu/src/registers.rt:123`.
- **Test:** `tests/test_ppu_regions.py` (`VblankSuppressionTests`, `ppucheck --region pal|dendy`):
  failed on both regions before (`dot 1 should keep NMI=0`: `'1' != '0'`), passed after (`2/2 OK`).
- **`UNPINNED`:** Exact 3-dot suppression window width (dots `1..=3`) on PAL and Dendy is measured
  only on NTSC.
- **Verification:** `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu4` ->
  `proved: every goal of proof/sem-ppu4 at d7d8f5486b594954306da6b5185932f338d7fcc2`.

### Step 2: Forced OAM refresh on the 2C07 (PAL only, scanlines `265..=310`)

- **Wiki:**
  - [PPU_OAM#Dynamic_RAM_decay](https://www.nesdev.org/wiki/PPU_OAM#Dynamic_RAM_decay):
    *"the 2C07 (PAL PPU) forcibly refreshes OAM during scanlines 265 through 310 (starting 24
    scanlines after the start of NMI), incrementing the OAM address once every 2 pixels (except
    at pixel 0)."*
  - [Cycle_reference_chart](https://www.nesdev.org/wiki/Cycle_reference_chart): OAM can be
    written on PAL *"Only during the first 24 scanlines after NMI (approximately 2557 CPU
    cycles)"*; Dendy is *"Like NTSC"*.
- **Implemented:** Added `forced_oam_refresh: bool` to `RegionTiming` (not `Ppu`, so no savestate
  change): `true` only for `Region::Pal`. In `Ppu::tick` / `ppu_tick_idle`, lines `265..=310`
  with `dot >= 1 && (dot & 1) == 0` increment `oam_addr` by 1 (wrapping mod 256). In
  `write_oam_data` / `reg_write_oam_data` (which also serves OAM DMA `$4014` via
  `crates/nes/src/lib.rt:539`), writes during PAL lines `265..=310` do not write OAM and
  perform the coarse increment `(oam_addr + 4) & 0xFC`.
- **Test:** `tests/test_ppu_regions.py` (`PalForcedOamRefreshTests`): both PAL tests failed
  before (`'10' != 'BA'`, `'AA' != '00'`), all 5 tests pass after (`5/5 OK`). Dendy is unaffected.
- **`UNPINNED`:** Exact dot parity (`dot & 1 == 0` vs `1`), dot `340` edge, exact `$2004` write
  glitch (`+4 & $FC` vs ignored write), and exact `$2004` read byte during PAL forced refresh.
- **Verification:** `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu4` ->
  `proved: every goal of proof/sem-ppu4 at 317091ac271889288b7ae70a0e94a988ff909780`.

### Step 3: PAL and Dendy 252×239 black border

- **Wiki:**
  - [PAL_video](https://www.nesdev.org/wiki/PAL_video) and
    [PPU_rendering#PAL](https://www.nesdev.org/wiki/PPU_rendering#PAL): on PAL (2C07) and Dendy
    (UA6538), the active picture is **252×239**: scanline `0` and columns `0..=1` and
    `254..=255` are always unemphasized black (unaffected by emphasis or greyscale). Internal
    rendering, sprite evaluation, and sprite-0 hit are unaffected.
- **Implemented:** Added `is_border_pixel` in `crates/ppu/src/lib.rt` and
  `crates/ppu/specs/Pixel.antt` (re-exported in `specs/Lib.antt`), used where a pixel reaches the
  screen to write unemphasized black (`0x000F`) for `y == 0 || x < 2 || x >= 254` on
  `Region::Pal` and `Region::Dendy`. Internal rendering and sprite 0's hit are untouched. No PAL picture verdicts exist in `tests/expected/pictures.txt`.
- **Test:** `tests/test_ppu_regions.py` (`PalDendyBorderTests`): all 3 PAL/Dendy border tests
  failed before (`'1C0' != '00F'`, `'016' != '00F'`), all 9 tests pass after (`9/9 OK`),
  including verifying `s0=1` when sprite 0 hits at `(0, 1)` inside the left border.
- **`UNPINNED`:** No PAL/Dendy hardware test ROM pins the border crop yet.
- **Verification:** `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu4` ->
  `proved: every goal of proof/sem-ppu4 at 035fa4fe7b706afe7a1e47b7f15107c3be799299`.

### Step 4: Warm-up end instant

- **Wiki & silicon:**
  - [PPU_power_up_state](https://www.nesdev.org/wiki/PPU_power_up_state): *"This reset signal
    is set on reset and cleared at the end of VBlank, by the same signal that clears the
    VBlank, sprite 0, and overflow flags."*
  - [PPU_registers#PPUSTATUS](https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS): *"The three
    flags in this register are automatically cleared on dot 1 of the prerender scanline."*
  - Visual 2C02 (`after_reset_reg` / `_res2` cleared by `vbl_clear_flags` = `++vpos_eq_261_3`)
    and delayered 2C02/2C07/UA6538 schematics (`RESCL` from `VPLA_out[8]` on line 261 NTSC /
    line 311 PAL & Dendy, delayed by two half-cycle D-latches so `RESCL` rises on dot 1).
- **Fixed in lane `warmup`:** Moved `warming_up = false` out of `finish_frame`
  (`crates/ppu/src/timing.rt` / `specs/Timing.antt`) into `Ppu::tick_pre_render` at `dot == 1`
  (`crates/ppu/src/lib.rt` / `specs/Ppu.antt`, before the `!rendering_enabled()` early return),
  right beside `vblank = false`, `sprite0_hit = false`, and `sprite_overflow = false`.
- **Theorems:** All existing PPU theorems (`1`–`23`), `tick_warming_only_if_was`, and
  `tick_warming_before_vblank` stay unchanged in statement and proved. Added theorem `24`
  (`TickWarmupClearAtPreRenderDot1`, proved via `tick_warming_clear_at_prerender_dot1` in
  `specs/Facts.antt` and `tick-warmup-clear-at-prerender-dot1` in `proofs/Theorems.antt`),
  proving `(ppu_tick ppu c vid).0.warming_up ≡ cond (eqb ppu.scanline t.pre_render_line &&
  eqb ppu.dot 1) false ppu.warming_up` for all regions.
- **Test coverage & `UNPINNED`:** No hardware test ROM in `/roms` pins the exact dot where
  warm-up ends (`AccuracyCoin`'s `TEST_PPUResetFlag` only checks an early write right after
  reset), so the `UNPINNED` comment is kept in `crates/ppu/src/lib.rt`. Synthetic tests in
  `tests/test_warmup.py` pin `(pre_render_line, 0)`, `(pre_render_line, 1)` (before/after),
  reset re-arming, and the full-console commercial-sweep reproduction across NTSC, PAL, and
  Dendy.
- **To the CPU cycle (31 December 2026):** the simulated 2A03 and 2C02, released from reset together, give the first
  write that counts in four positions of the clocks, and ratnes has the same (`ChipTests`). A simulation is not a
  console, so the mark stays. See rule 16 of
  [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks).

### Step 6: Dendy vertical blank start line (`291`, issue #27) and undecided items (`UNPINNED`)

- **Dendy `vblank_start_line = 291`:** Changed the Dendy row in `crates/ppu/src/timing.rt` and
  `crates/ppu/specs/Timing.antt` from `241` to `291` (240 visible lines, 51 post-render lines,
  20 vblank lines, 1 pre-render line;
  [Cycle_reference_chart](https://www.nesdev.org/wiki/Cycle_reference_chart),
  [PPU_frame_timing](https://www.nesdev.org/wiki/PPU_frame_timing)). Updated
  `tests/test_ppu_regions.py` (suppression on line 291, negative check on line 241, per-region
  vblank dot lengths: 6,820 NTSC, 23,870 PAL, 6,820 Dendy) and added
  `tests/test_region_timing.py` (per-region first-vblank/first-NMI CPU cycles and VBL flag
  duration in CPU cycles).
- **Undecided PPU items from #28 (kept `UNPINNED`):**
  1. **PAL/Dendy `$2002` suppression window width:** assumed to match NTSC's 3-dot window
     (dot 1 suppresses VBL and NMI; dots 2–3 suppress NMI). Marked `UNPINNED` in
     `crates/ppu/src/timing.rt` and `crates/ppu/specs/Timing.antt`.
  2. **Mid-screen OAM corruption on the 2C07 (PAL):** assumed to follow the 2C02 rule in
     `sprites::switch_step` (a switch of rendering late in a dot copies a row of OAM), while the pre-render dot-0 `OAMADDR >= 8` row-0 copy is disabled
     on PAL (`!t.forced_oam_refresh`). Marked `UNPINNED`.
  3. **Sprite row comparator on pre-render line `311` (PAL/Dendy):** `sprites::fetch_step`
     computes `eff_line = ppu.scanline & 0xFF`, wrapping line `311` to `55` (mirroring NTSC
     `261 & 0xFF = 5`). Marked `UNPINNED`.

### Step 5: The three failing pictures (investigation only; no code change)

- **`blargg_ppu_tests_2005.09.15b/power_up_palette.nes` (`fail $02` by default; `pass` with `--power-on-palette blargg-nes`):**
  Blargg's `readme.txt` explicitly says: *"Reports whether initial values in palette at
  power-up match those that my NES has. These values are probably unique to my NES. 1) Palette
  matches, 2) Palette differs from table."* `ratnes` keeps `Ppu::power_on_palette` defaulted to
  all zeros (`zero`) so the default power-on state stays bit-identical, and exposes the
  `blargg-nes` preset (`crates/ppu/src/palette.rt`) via `ratnes run --power-on-palette blargg-nes`
  (`docs/nondeterminism.md`). Not a PPU bug.
- **`scanline/scanline.nes` and `scanline-a1/scanline.nes` (`fail frame 120: 0 err px; frame 121: 10 err px`):**
  All 10 error pixels on frame 121 are white pixels in **`test1`** (`y = 53, 59, 65, 67, 77,
  83, 89, 91`, toggling `$2001` bit 3), all at **`x = 200..201`** (the left edge of the first
  star tile `******` at `x = 200..247`). `test2` (`$2000` bit 4) and `test3` (`$2005/$2006`)
  have **0** error pixels on both frames.
  Tracing `C500` (NMI entry), `C513` (`STA $4014` OAM DMA), and `C540` (`STA $2001 = $16` in
  `test1` on scanline 53) shows a 4-frame jitter cycle from `JMP waitframe` (3 CPU cycles =
  9 dots) and alternating 513/514-cycle OAM DMA parity:
  - Normal frames (e.g. `f120`): NMI enters at `(241, 27)` or `(241, 28)`, `C540` starts at
    `dot = 182..185` (writing `$2001 = $16` at `dot = 192..195`), before `x = 200` -> **0 errors**.
  - Every 4th frame (including `f121`): NMI enters at `(241, 34)` (`+7` dots), OAM DMA takes
    `+1` cycle (`8464` vs `8463` cycles from `C500` to scanline 53, `+3` dots), and the preceding
    even frame did not skip a dot (`+1` dot) -> `+11` dots total: `C540` starts at `dot = 193`,
    writing `$2001 = $16` at **`dot = 203`**. Even with zero `mask_delay` and zero `out_pipe`,
    a write at `dot = 203` still renders pixels `x = 200` and `x = 201` with BG enabled.
  - Setting `skip_last_dot` to `340` made both `scanline` pictures pass only because disabling
    the odd-frame skip changed the frame length from `89,341`/`89,342` to always `89,342`,
    shifting the 4-frame `JMP waitframe` / OAM DMA parity so frame 121 missed `(241, 34)`.
  - **No code change made** (`scanline.asm` does not synchronize NMI entry against `JMP waitframe`
    or OAM DMA parity). Also note `test1` toggles `$2001` between `$1E` and `$16`, keeping bit 4
    (sprites) set, so `rendering_active` stays `true` and `mask_delay` is not even involved.

## NTSC specification review (`sem-ppu5`)

*Record of an earlier state: where it differs from [The chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks), that section holds (issue #42).*

Follow-up from the NTSC review (`report-review-ppu.md`, issue #30). Finding **1.1** (slot 7 / 8th
sprite on a line) was already fixed on `main` (`3dba8949`).

### Step 1: BG/sprite enable gating at `out_pipe` exit (`scanline` pictures)

- **Hypothesis (from finding 1.11):** BG and sprite enable bits (`$2001` bits 3–4) gate pixels
  where they **leave** `out_pipe`, not where they enter (keeping sprite-0 hit using the live
  `$2001` bits at sample time, and skipping the gate when `!rendering_active` so backdrop
  override in `full_palette` is unaffected).
- **Result:** **Stood.** On the full `tools/builder.sh test` suite (296 tests), **294 / 296**
  passed and the **only** two failures were `scanline-a1/scanline.nes` and
  `scanline/scanline.nes` flipping from `fail` to `pass`.
- **Implemented:** Added `gate_pipe_pixel` in `crates/ppu/src/lib.rt` and
  `crates/ppu/specs/Ppu.antt` (re-exported in `specs/Lib.antt`), used in `emit_pixel` and
  `flush_pixel`. Updated `tests/expected/pictures.txt` (both `scanline` lines) and
  `docs/test-roms.md`.
- **Approximation noted then, removed since** (`out_pipe` now also carries the covered pixel, see
  `mux_layers`; `test_hidden_layer_does_not_cover_the_other`): With a 5-bit `out_pipe`, a BG pixel that obscured a behind-BG sprite
  blanks to backdrop `0` rather than exposing the sprite if BG is turned off before it leaves
  the pipe. Left-column clipping bits (`$2001` bits 1–2) were not moved to pipe exit because no
  test required it.
- **Proof check:** `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu5` ->
  `proved: every goal of proof/sem-ppu5 at 20a6aa48aeae558f56c975ced02dd3cfbcafd6fe`.

### Step 2: Stray clear lines in `apply_mask_active` (finding 1.5)

- **Finding:** When disabling rendering while `ppudata_read_pending > 0`, `apply_mask_active`
  zeroed `ppudata_read_cooldown` and `out_pipe` (two video pixels). Nothing in
  [PPU_registers](https://www.nesdev.org/wiki/PPU_registers) or
  [PPU_rendering](https://www.nesdev.org/wiki/PPU_rendering) supports this.
- **Test:** Removed both lines from `crates/ppu/src/lib.rt` and `crates/ppu/specs/Ppu.antt`
  and ran the full `tools/builder.sh test` suite: **`Ran 296 tests in 357.488s / OK (skipped=4)`**.
  No test needed them, so they stay removed.
- **Proof check:** `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu5` ->
  `proved: every goal of proof/sem-ppu5 at d1ab3b0735bb09666072d275b91101bebb91795b`.

### Step 3: Power-on flags and `reg_read_status` (finding 1.10 & §5)

- **Wiki confirmation:** [PPU_power_up_state](https://www.nesdev.org/wiki/PPU_power_up_state)
  documents PPUSTATUS at power-on as undefined (`+0+x xxxx`, often set), and
  [PPU_frame_timing#VBL_Flag_Timing](https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing)
  describes reading `$2002` one dot before VBL is set suppressing the upcoming set (it does not
  mask out a flag that was already `true`).
- **Implemented:**
  - Added `pub power_on_vblank: bool` and `pub power_on_sprite_overflow: bool` to `Ppu`
    (`crates/ppu/src/lib.rt`), with `Ppu::power_on_with_flags(region, vblank, sprite_overflow)`
    and `Ppu::power_on(region)` delegating with `(false, false)`.
  - Mirrored in `crates/ppu/specs/Ppu.antt` (`ppu_power_on_flags`, `ppu_power_on`) and
    exported in `crates/ppu/specs/Lib.antt`.
  - Carried both flags through `state.rt`, `specs/StateCodec.antt`, `proofs/StateCodec.antt`,
    and `proofs/Lib.antt` inside `include_full` only (same pattern as `power_on_oam` and
    `power_on_palette`), leaving `encode_key`, `PpuKeyValid`, and `key-injective` unchanged.
  - Removed `vbl = false;` at `(vblank_start_line, 1)` from `read_status`
    (`crates/ppu/src/registers.rt`) and `reg_read_status` (`crates/ppu/specs/Registers.antt`).
    Reading on dot 1 now returns the pre-existing `ppu.vblank`, clears `vblank`, and sets
    `suppress_vbl` / `suppress_nmi`.
  - Restated `ReadStatusBits` to `bit_and res 128 ≡ cond ppu.vblank 128 0` (and noted it covers
    the PPU read instant before `crates/nes`'s M2-fall sprite-flag refresh). Added and proved
    `PowerOnFlagsSet`.
  - Added the row to `docs/nondeterminism.md`.
- **Unowned follow-ups needed:**
  - `crates/nes/src/lib.rt`: add `power_on_vblank: bool` and `power_on_sprite_overflow: bool`
    (default `false`) to `PowerOn`, and at line 190 call
    `Ppu::power_on_with_flags(region, config.power_on_vblank, config.power_on_sprite_overflow)`.
  - `tools/ppucheck/src/main.rt`: no CLI flag exposes `power_on_with_flags`, so this step is
    verified formally via `PowerOnFlagsSet` and `ReadStatusBits` rather than a `test_ppu.py`
    subprocess test.
  - `docs/savestate-format.md`: note the two new `bool`s after `power_on_palette` in the full
    PPU savestate section (key format unchanged).
- **Proof check:** `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu5` ->
  `proved: every goal of proof/sem-ppu5 at 044dbd17e709727cec415895f397a2b5d6b3fbd9`.

### Step 4: Reset wiring parameter (finding 1.2)

- **Wiki confirmation:** [PPU_power_up_state](https://www.nesdev.org/wiki/PPU_power_up_state)
  states that on a front-loading NES-001 *"The PPU comes out of power and reset at the top of
  the picture"* and *"The VBL flag (PPUSTATUS bit 7) is random at power, and unchanged by
  reset"*, whereas on the Famicom / NES-101 top-loader reset does not reach the PPU at all.
- **Superseded by issue #36:** the wiring is now the field `Ppu::reset_wired`, which `Ppu::reset`
  obeys and `Nes::cycle` uses; `ResetWiring`, `reset_for`, `ppu_reset_for`, `ResetForWiring` and
  `ResetKeepsBeamAndVblank` are gone (theorem 18, `ResetByWiring`). What follows is the first step.
- **Implemented (no new field in `Ppu`):**
  - Added `pub enum ResetWiring { FrontLoader, Ignored }` and `Ppu::reset_for(&mut self, wiring)`
    in `crates/ppu/src/lib.rt`, mirrored as `ppu_reset_for` in `crates/ppu/specs/Ppu.antt`
    (exported in `specs/Lib.antt`).
  - `FrontLoader` calls `self.reset()` and sets `scanline = 0, dot = 6` (keeping `vblank` and
    `vblanks`). `Ignored` is a no-op.
  - Legacy `Ppu::reset` is kept unchanged because `crates/nes/src/lib.rt:299` calls it inside
    `Nes::cycle`, whose `ensures progress` clause requires `dots_to_vblank` not to increase.
  - Added and proved `ResetForWiring` in `specs/Theorems.antt` / `proofs/Theorems.antt` and
    updated the comment on `ResetKeepsBeamAndVblank` (plus all other §2 comments in
    `specs/Theorems.antt`).
- **Unowned follow-ups needed:**
  - `crates/nes/src/lib.rt`: add `reset_wiring: ResetWiring` to `PowerOn` / `Nes`, call
    `self.ppu.reset_for(self.reset_wiring)` at line 299, and relax `Nes::cycle`'s
    `ensures progress` clause when `input.reset && !self.reset_held` (for `FrontLoader`).
  - `tools/ppucheck/src/main.rt`: add a `reset_for` command if subprocess testing is desired
    (currently verified formally by `ResetForWiring`).
- **Proof check:** `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu5` ->
  `proved: every goal of proof/sem-ppu5 at 8db2dad3eb0ae25fdaffbcba33566163ea9576ea`.

### Step 5: Remaining review findings (`1.4`, `1.6`, `1.8`, open differences, and §2 comments)

#### Implemented and tested

- **1.4 External PPU address bus / MMC3 A12 on `$3F00–$3FFF`:**
  - Confirmed against [PPU_rendering#PPU_address_bus_contents](https://www.nesdev.org/wiki/PPU_rendering#PPU_address_bus_contents)
    (*"During VBlank and when rendering is disabled, the value on the PPU address bus is the
    current value of the v register"*), [PPU_registers#Reading_palette_RAM](https://www.nesdev.org/wiki/PPU_registers#Reading_palette_RAM),
    and [MMC3](https://www.nesdev.org/wiki/MMC3#IRQ_Specifics).
  - Removed the `bus < 0x3F00` guard in `write_addr` and `increment_v_after_data_access`
    (`registers.rt`, `Registers.antt`), and removed the `addr & 0x2FFF` mask in `read_data`,
    `apply_mask_active`, `tick_visible`, and `tick_pre_render` (`finish_pending_ppudata_read`),
    so A12 stays high on `$3F00–$3FFF` while `cart.ppu_read` continues to mirror `$3000–$3FFF`
    to CIRAM via `addr & 0x0FFF`.
  - Test: `tests/test_ppu.py::PpuAccuracyTests::test_2006_3f00_clocks_mmc3_a12` (synthetic
    MMC3 ROM disabling APU frame IRQ, pulling A12 low with `$0000`, then writing `$2006 = $3F00`
    and confirming the MMC3 IRQ fires).
- **1.6 Unconditional pre-render dot-0 `OAMADDR >= 8` row-0 copy (non-PAL):**
  - Confirmed against [PPU_registers#OAMADDR_precautions](https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions)
    (*"if OAMADDR is not less than eight when rendering starts, the eight bytes starting at
    `OAMADDR & 0xF8` are copied to the first eight bytes of OAM"*; *"in the 2C03, 2C04, 2C05,
    and 2C07, OAMADDR works as intended"*) and [Errata#Video](https://www.nesdev.org/wiki/Errata#Video)
    (2C02C/E/G/H).
  - Added `sprites::copy_oam_row0` (`spr_copy_oam_row0` in `Sprites.antt`), called in
    `tick_pre_render` at dot 0 when rendering is enabled, `!t.forced_oam_refresh` (excludes
    PAL 2C07, whose forced OAM refresh leaves `oam_addr` nonzero at pre-render dot 0), and
    `oam_addr >= 8`.
  - Tests: `tests/test_ppu.py::PpuAccuracyTests::test_prerender_dot0_oamaddr_ge_8_copies_row0`
    (NTSC copies row 2 at `0x10` over row 0) and
    `tests/test_ppu_regions.py::BorderTests::test_pal_prerender_dot0_does_not_copy_oam_row0`
    (PAL leaves row 0 unchanged).
- **1.8 `$2004` reads on pre-render dots `257..=340` and `oam_read_latch` on dots `321..=340`:**
  - Confirmed against [PPU_rendering#Pre-render_scanline_(-1_or_261)](https://www.nesdev.org/wiki/PPU_rendering#Pre-render_scanline_(-1_or_261))
    and [PPU_sprite_evaluation](https://www.nesdev.org/wiki/PPU_sprite_evaluation) (*"Cycles
    321-340+0: Background render pipeline initialization. Read the first byte in secondary OAM"*).
  - `read_oam_data` (`registers.rt`, `Registers.antt`) now returns `secondary_oam[oam2_addr & 31]`
    during pre-render dots `257..=340` with rendering enabled (dots `0..=256` remain unchanged
    because `clear_step`/`eval_step` do not run on the pre-render line). `tick_pre_render`
    (`lib.rt`, `Ppu.antt`) now refreshes `spr.oam_read_latch` on dots `321..=340`.
  - Test: `tests/test_ppu.py::PpuAccuracyTests::test_2004_prerender_fetch_and_scanline0_dot0_latch`.

#### Open differences (behaviour unchanged)

- **1.7 `$2007` double-increment and `t`/`v` bus conflict:**
  **Closed** by the model of [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks) (issue #42).
  As it was:
  When a deferred `$2007` read completes on `dot & 7 == 0`, `bg_bus_read` increments coarse X/Y
  and `bg_fetch_step` / `tick_visible` also increment X (and Y at dot 256); simultaneous `t -> v`
  and `v` increments apply sequentially instead of bitwise-ANDing both `t` and `v`; `$2007`
  writes during rendering do not collide with the rendering bus.
  ([PPU_scrolling#$2007_reads_and_writes](https://www.nesdev.org/wiki/PPU_scrolling#$2007_reads_and_writes),
  [Errata#Video](https://www.nesdev.org/wiki/Errata#Video),
  [PPU_registers#PPUDATA](https://www.nesdev.org/wiki/PPU_registers#PPUDATA))
- **1.9 `$2004` write during rendering clears low 2 bits of `oam_addr`:**
  **Closed**: a pulse some dots after the write makes the address step, and the low two bits go, as AccuracyCoin's
  "Address $2004 behavior" asks (`sprites::step_late`). As it was:
  `reg_write_oam_data` computes `(oam_addr + 4) & 0xFC` instead of preserving `oam_addr & 3`
  (pinned to `& 0xFC` by `tests/test_ppu.py:394`).
  ([PPU_registers#OAMDATA](https://www.nesdev.org/wiki/PPU_registers#OAMDATA))
- **1.11 `MASK_RENDER_DELAY_DOTS = 2` and live `ppu.mask`:**
  The delay is **closed** by the model of [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks) (issue #42).
  Left-column clipping and sprite-0 hit still read the live mask. As it was:
  Hardware rendering-toggle delay varies 2–5 dots by revision/alignment (wiki: ~3–4 dots;
  marked `UNPINNED` in `lib.rt`). BG/sprite enable gating moved to `out_pipe` exit in Step 1,
  while left-column clipping (`$2001` bits 1–2) and sprite-0 hit still read live `ppu.mask`.
  ([PPU_registers#Rendering_control](https://www.nesdev.org/wiki/PPU_registers#Rendering_control))
- **1.12 Odd-frame skip drops RD half of 2nd unused NT fetch at `(0, 0)`:**
  **Closed** by the model of [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks) (issue #42):
  the netlist loads the tile latch in the first unused fetch only. As it was:
  After jumping `(261, 339) -> (0, 0)`, dot 0 does not execute `bg_bus_read` for the skipped
  dummy nametable fetch.
  ([PPU_frame_timing#Even/Odd_Frames](https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames))
- **1.13 Attribute shift registers shift in `0` and select quadrant at dot 4:**
  **Closed**: the registers repeat their lowest bit (`background::shift`), and the palette is picked in the tile's last dot
  (`background::tile_palette`). As it was:
  `shift_at_lo`/`shift_at_hi` shift in `0` instead of repeating the 1-bit attribute latches, and
  `bg_fetch_step` step 4 muxes the attribute quadrant at dot 4 rather than dot 8.
  ([PPU_rendering#Picture_region](https://www.nesdev.org/wiki/PPU_rendering#Picture_region))
- **1.14 `bg_unused_nt_fetch` and dot-0 bus address:**
  **Closed** by the model of [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks) (issue #42).
  As it was:
  Unused NT fetches discard the read byte instead of loading `bg.latch_nt`, and dot 0 does not
  drive `pt_addr` onto the bus.
  ([PPU_rendering#Cycle_0](https://www.nesdev.org/wiki/PPU_rendering#Cycle_0))
- **1.15 Out-of-range sprite row clamp and non-rendering `v_copy_delay`:**
  The row of an empty slot is **closed** by the model of [the chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks) (issue #42).
  The copy outside rendering is still immediate. As it was:
  `sprite_pattern_addr` clamps out-of-range rows to `0` instead of `(line - y) & 0x0F`, and
  outside rendering `reg_write_addr` copies `t -> v` immediately instead of after 1–1.5 dots.
  ([PPU_scrolling#Register_controls](https://www.nesdev.org/wiki/PPU_scrolling#Register_controls))

#### `UNPINNED` constants (§5)

`DEFAULT_LATCH_DECAY_DOTS` (`3_221_590`) in `crates/ppu/src/lib.rt` carries an `UNPINNED` comment.
The constants for the delays of `$2001`, `$2006` and `$2007` that stood here are gone: the position
of the clocks gives them now.

#### Theorem comments (§2)

Updated comments in `crates/ppu/specs/Theorems.antt` for `NtscFrameNormal`, `NtscFrameSkip`,
`VblankSetOnlyAt241_1`, `NmiCondition`, `VblankRiseOnlyAtTick241_1`, `RegWriteNmiRiseOnlyCtrl`,
`TickFollowsNextPos`, `NtscVblToVblNormal`, `NtscVblToVblSkip`, `ReadStatusBits`,
`PpuTickKeepsBoard`/`Read`/`Write`, `PpuNmiSemantics`, `ResetKeepsBeamAndVblank` (with new
`ResetForWiring`), `WriteWarmupKeepsCtrlAndNmi`, and `NtscPreRenderToVblNormal`/`Skip`.

## Verification (`sem-ppu3`)

- **`//crates/ppu:ppu` proofs:**
  `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu3` (snapshot `d816c0865952f1d080efe3d5ae3bc7518493ac2f`)
  passed **0 errors** in `//crates/ppu:ppu` (all 63/63 machine functions, `proofs/Lib.antt`
  including the 4 new `keeps_board` / `step` proofs, and all 20 theorem groups in
  `proofs/Theorems.antt`).
- **Downstream proof update needed in unowned `crates/nes`:**
  The same run reported **1 error** in `crates/nes/proofs/Theorems.antt:1192`
  (`ppu_no_vblank_before_dots`):
  ```
  error: expected type `dots_to_vblank p.region 241 1 ≡ 0`, but this has type `dots_to_vblank p.region 241 1 ≡ dots_to_vblank p.region 241 1`
      --> crates/nes/proofs/Theorems.antt:1192:23
  ```
  Because `dots_to_vblank` now reads `(region_timing p.region).vblank_start_line` instead of
  the hardcoded constant `82182`, `rw (hv.0, hv.1) refl` gets stuck on abstract `p.region`.
  Because `crates/nes/` is outside this task's owned paths, it was not edited; the 1-line fix
  is:
  ```antt
  elim hreg [ inl hp ↦ rw (hp, hv.0, hv.1) refl | inr hd ↦ rw (hd, hv.0, hv.1) refl ]
  ```
  Once that line is updated, `tools/prove.sh --test sem-ppu3` can run end-to-end.
- **Mutation checks (`sem-ppu3`):**
  1. **Spec mutation (item 1 — region-generic `vblank_start_line`):**
     Changed `vblank_start_line = 241;` to `242;` in `region_timing Dendy`
     (`crates/ppu/specs/Timing.antt:53`). `tools/prove.sh sem-ppu3` rejected it only at
     `crates/ppu/src/timing.rt:33` (`timing-region_timing`):
     - `goal returns, line 79`: counterexample `region = Dendy`, `result.vblank_start_line = 241`
       vs spec `242`.
     - `goal returns-clause-sem, line 79`: counterexample `region = Dendy`, `vblank_start_line = 241`
       vs spec `242`.
     Every region-generic theorem in `crates/ppu/proofs/Theorems.antt` stayed proved without
     modification. Restored immediately.
  2. **Source mutation (item 2 — `PpuTickStep` / `vblanks` increment):**
     Changed `self.vblanks = self.vblanks.wrapping_add(1);` to `wrapping_add(2);` in `Ppu::tick`
     (`crates/ppu/src/lib.rt:324`). `tools/prove.sh sem-ppu3` rejected it at:
     - `crates/ppu/proofs/Lib.antt:330` (`impl-Ppu-tick-returns-clause-progress`):
       counterexample `self.vblanks = 2` vs `1` at `Ntsc (241, 1)`.
     - `crates/ppu/proofs/Lib.antt:638` (`impl-Ppu-tick-returns-clause-sem`).
     Restored immediately.
  3. **Spec mutation (item 3 — pre-render-to-VBL minimum dot count):**
     Changed `82521` to `82520` in `NtscPreRenderToVblSkip`
     (`crates/ppu/specs/Theorems.antt:364-365`). `tools/prove.sh sem-ppu3` rejected it at:
     - `crates/ppu/proofs/Theorems.antt:3335:10` (`(full, uniq)`): expected `k < 82520`,
       found `k < 82521`.
     Restored immediately.

### Previous verification (`sem-ppu`)

- **Proof and full test suite:**
  `RATNES_PROVE_LINES=2000 tools/prove.sh --test sem-ppu` passed:
  ```
  proved and tested: every goal and every test of try/sem-ppu at 9ce1a54243c508a056ea521b0093f0615f15aadf
  ```
  All 63/63 machine functions in `crates/ppu`, all `specs/*.antt` modules,
  `proofs/Invariants.antt`, all 14 theorem groups in `proofs/Theorems.antt`, and the entire
  repository test suite passed on the checked executables.
- **Mutation check 1 (`specs/`):**
  Changed `vblank_start_line = 241;` to `vblank_start_line = 242;` in `region_timing Ntsc`
  (`crates/ppu/specs/Timing.antt:55`). `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu` failed
  with 2 errors in `crates/ppu`:
  - `crates/ppu/proofs/Theorems.antt:707` (`rt-vbl-241 Ntsc`):
    `expected type (region_timing Ntsc).vblank_start_line ≡ 241` (`Path ℕ 242 241` vs `Path ℕ 242 242`).
  - `crates/ppu/src/timing.rt:33` (`timing-region_timing`, `goal returns-clause-sem, line 79`):
    `result ≡ specs.region_timing region`, counterexample at `region = Ntsc` (`vblank_start_line = 241` vs spec `242`).
  Restored immediately.
- **Mutation check 2 (`src/`):**
  Changed `pub const PPUDATA_READ_COOLDOWN_DOTS: u8 = 6;` to `5;`
  (`crates/ppu/src/lib.rt:45`). `RATNES_PROVE_LINES=2000 tools/prove.sh sem-ppu` failed with
  1 error in `crates/ppu`:
  - `crates/ppu/src/registers.rt:252` (`registers-read_data`, `goal returns-clause-sem, line 301`):
    `(ppu.new, cart.new, result) ≡ specs.reg_read_data ppu.old cart.old`.
  Restored immediately.

## Savestate codec

The canonical little-endian savestate and search-key codec for `crates/ppu`
([crates/ppu/src/state.rt](../crates/ppu/src/state.rt), GitHub issues #11 and
#25) is formally specified and proved exact. The wire format is documented in
[savestate-format.md](savestate-format.md) (format version `25`).

### Files

| File | Role |
|---|---|
| [crates/ppu/specs/Codec.antt](../crates/ppu/specs/Codec.antt) | Reusable primitive byte-codec specs (copied verbatim from `crates/apu/specs/Codec.antt`) |
| [crates/ppu/proofs/Codec.antt](../crates/ppu/proofs/Codec.antt) | Reusable round-trip and injectivity lemmas (copied verbatim from `crates/apu/proofs/Codec.antt`, import path changed to `Rattle.ppu.specs.Codec`) |
| [crates/ppu/specs/StateCodec.antt](../crates/ppu/specs/StateCodec.antt) | Encoding/decoding specs for `BgState`, `SpriteState`, `Ppu`, `PpuValid`, `PpuKeyValid`, `KeyEq`, `encode_ppu`, `encode_key`, `decode_ppu`, `decode_key_into` |
| [crates/ppu/proofs/StateCodec.antt](../crates/ppu/proofs/StateCodec.antt) | Round-trip (`decode-encode-ppu`, `decode-encode-ppu-exact`), template key round-trip (`decode-key-into-encode-key`), key injectivity (`key-injective`, `key-injective-full`), and reusable codec/loop helper lemmas |
| [crates/ppu/src/state.rt](../crates/ppu/src/state.rt) | `ensures codec` on all 19 codec functions, plus `ensures valid` and `ensures roundtrip` on `save`, and `ensures valid` and `ensures key_injective` on `key` (zero `requires` on `save`, `key`, `load`) |
| [crates/ppu/proofs/Lib.antt](../crates/ppu/proofs/Lib.antt) | Discharges the codec goals for `state.rt` and the three `Ppu` invariant goals affected by tightening `mask_delay_ok` and adding `out_pipe_ok` |
| [crates/ppu/proofs/Invariants.antt](../crates/ppu/proofs/Invariants.antt) | Strengthened loop invariants for the 6 `state-*` loop functions (`state-get_u64`, `state-get_bytes`, `state-save_spr`, `state-load_spr`, `state-write_common`, `state-load_regs_and_flags`) |

### Field audit and invariants

Every field of `Ppu`, `BgState`, and `SpriteState` is carried by `save`, `load`,
and `key` (except the 6 fields intentionally omitted from `key` below),
including `power_on_vblank`, `power_on_sprite_overflow`, `oam_prerender_copy`,
`latch_follows`, and the pixels on their way to the screen.

Two mismatches between `Ppu`'s `ghost` invariants in
[crates/ppu/src/lib.rt](../crates/ppu/src/lib.rt) and the checks enforced by
`state::load` were found and fixed:

1. **`Ppu::mask_delay_ok` was too weak.** It stated `mask_delay ≤ 5`, while
   `MASK_RENDER_DELAY_DOTS` was `2` and `state::load` rejects `mask_delay > 2`.
   Tightened to `mask_delay ≤ 2`. (The constant is gone since: the position of the clocks gives the delay.)
2. **`Ppu::out_pipe` had no `ghost` invariant.** `state::load` rejects
   `out_pipe[0] > 31 || out_pipe[1] > 31`. Added
   `ghost out_pipe_ok: { (get_or out_pipe 0 0 ≤ 31) × (get_or out_pipe 1 0 ≤ 31) }`
   (both bounds are `511` since format version `8`)
   (with `ghost { from native.List use get_or };`).

### What `key` omits and why

`encode_common include_full p` writes the exact same bytes for `save` (`true`)
and `key` (`false`) except for six fields:

| Field | Size | Why omitted from `key` |
|---|---|---|
| `frame` | 8 B (`u64` LE) | Monotonic frame counter; never read by `Ppu::tick` or register logic |
| `vblanks` | 8 B (`u64` LE) | Monotonic vblank counter; never read by `Ppu::tick` or register logic |
| `power_on_oam` | 256 B | Copied once into `oam` during `Ppu::power_on`; never read again, not even on reset |
| `power_on_palette` | 32 B | Copied once into `palette` during `Ppu::power_on`; never read again, not even on reset |
| `power_on_vblank` | 1 B (`bool`) | Applied once to `vblank` during `Ppu::power_on_with_flags`; never read again, not even on reset |
| `power_on_sprite_overflow` | 1 B (`bool`) | Applied once to `sprite_overflow` during `Ppu::power_on_with_flags`; never read again, not even on reset |

`latch_decay_dots`, `warmup_enabled`, and `oam_prerender_copy` are **kept** in
`key` because `tick_decay`, `Ppu::reset`, and pre-render dot 0 still read them.

### Validity predicates and theorems

In `crates/ppu/specs/StateCodec.antt`:

- `BgValid bg`: `latch_at ≤ 3`, the four 16-bit shifter fields `< 2^16`, `next_access ≤ 12` and
  `addr_high ≤ 63`.
- `SprValid spr`: `secondary_oam` length `32`, `oam2_addr ≤ 31`,
  `eval_copy_step ≤ 3`, `fetch_row < 2^16`, and the six 8-element arrays
  have length `8`.
- `PpuKeyValid p`: `scanline < ppu_lines_for p.region`, `dot < 341`,
  `ciram`/`oam`/`palette` lengths (`2048`/`256`/`32`), `latch_decay_dots < 2^64`,
  `mask_delay ≤ 2`, `v_copy_delay ≤ 5`, `v ≤ 32767`, `t ≤ 32767`,
  `fine_x ≤ 7`, `ppudata_read_pending ≤ 12`, `latch_follows ≤ 4`, `copy_lets ≤ $7FFF`,
  `out_pipe` length `2` with both entries `≤ 511`, `latch_age` length `8` with
  all entries `< 2^64`, `BgValid p.bg`, and `SprValid p.spr`.
- `PpuValid p`: `PpuKeyValid p` together with `frame < 2^64`, `vblanks < 2^64`,
  `length power_on_oam ≡ 256`, and `length power_on_palette ≡ 32`.
- `KeyEq a b`:
  ```antt
  record b {
    frame = a.frame;
    vblanks = a.vblanks;
    power_on_oam = a.power_on_oam;
    power_on_palette = a.power_on_palette;
    power_on_vblank = a.power_on_vblank;
    power_on_sprite_overflow = a.power_on_sprite_overflow;
  } ≡ a
  ```

Proved in `crates/ppu/proofs/StateCodec.antt`:

- `decode-encode-ppu : (p : Ppu) (rest : List ℕ) → PpuValid p → decode_ppu p.region (encode_ppu p ++ rest) ≡ Ok (p, rest)`
- `decode-encode-ppu-exact : (p : Ppu) → PpuValid p → decode_ppu p.region (encode_ppu p) ≡ Ok (p, [])`
- `decode-key-into-encode-key : (tmpl p : Ppu) (rest : List ℕ) → PpuKeyValid p → decode_key_into tmpl (encode_key p ++ rest) ≡ Ok (record p { frame = tmpl.frame; vblanks = tmpl.vblanks; power_on_oam = tmpl.power_on_oam; power_on_palette = tmpl.power_on_palette; power_on_vblank = tmpl.power_on_vblank; power_on_sprite_overflow = tmpl.power_on_sprite_overflow }, rest)`
- `key-injective : (a b : Ppu) → PpuKeyValid a → PpuKeyValid b → encode_key a ≡ encode_key b → KeyEq a b`
- `key-injective-full`: equal keys plus equal `frame`, `vblanks`, `power_on_oam`, `power_on_palette`, `power_on_vblank`, and `power_on_sprite_overflow` imply `a ≡ b`.

On the Rust side (`crates/ppu/src/state.rt`), with no `requires` on `save`,
`key`, or `load`:

- `save(ppu, out)`:
  - `ensures codec { out.new ≡ out.old ++ specs.encode_ppu ppu.now }`
  - `ensures valid { specs.PpuValid ppu.now }`
  - `ensures roundtrip { specs.decode_ppu ppu.now.region (specs.encode_ppu ppu.now) ≡ Ok (ppu.now, []) }`
- `key(ppu, out)`:
  - `ensures codec { out.new ≡ out.old ++ specs.encode_key ppu.now }`
  - `ensures valid { specs.PpuKeyValid ppu.now }`
  - `ensures key_injective { (other : types.Ppu) → specs.PpuKeyValid other → specs.encode_key ppu.now ≡ specs.encode_key other → specs.KeyEq ppu.now other }`
- `load(data, expect_region)`:
  - on `Ok (ppu, n)`: `n ≤ length data`, `decode_ppu expect_region data ≡ Ok (ppu, drop n data)`, and `PpuValid ppu`.
  - on `Err e`: `decode_ppu expect_region data ≡ Err e`.

### Mutation checks

- **Drop one field from `save`** (commented out
  `out.push(ppu.ppudata_read_cooldown);` in `write_common` in
  `crates/ppu/src/state.rt`): rejected in `//crates/ppu:ppu` at
  `state-write_common-loop-i-init` (missing `borrow-push-15`) and
  `state-write_common-returns-clause-codec` (missing `push-15`). Reverted.
- **Swap two adjacent fields in the spec** (swapped
  `encode_u8 p.ppudata_read_pending` and `encode_u8 p.ppudata_read_cooldown`
  in `encode_regs_and_flags` in `crates/ppu/specs/StateCodec.antt`): rejected
  in `//crates/ppu:ppu` at `decode-encode-regs-and-flags` and
  `state-write_common-returns-clause-codec`
  (`ppudata_read_cooldown ∷ ppudata_read_pending` vs
  `ppudata_read_pending ∷ ppudata_read_cooldown`). Reverted.

### Verification

- Pre-merge: `RATNES_PROVE_LINES=4000 tools/prove.sh --test codec-ppu` printed
  `proved and tested: every goal and every test of try/codec-ppu at fdc6df978d1bf239acd358d7ac9c4ffc61d1a2b2`.
- Post-merge verification is recorded in the final run on this branch.

## Exported proofs (`sem-ppu6`)

Item 0 resolved the Round 5 merge failures in `crates/nes/proofs/Lib.antt` by proving
`reg_read_keeps_frame`, `reg_write_keeps_frame`, `reg_read_keeps_region`,
`reg_write_keeps_region`, and `reg_write_keeps_frame_and_region` in
[crates/ppu/specs/Facts.antt](../crates/ppu/specs/Facts.antt) (re-exported in
[crates/ppu/specs/Lib.antt](../crates/ppu/specs/Lib.antt)) and replacing the bodies of
`reg_read_keeps_frame` and `reg_write_keeps_frame` in `crates/nes/proofs/Lib.antt` with
one-line calls (deleting the obsolete helpers `refresh_age_steps_keeps_frame`,
`reg_refresh_latch_keeps_frame`, and `reg_inc_v_keeps_frame`). Item 0 snapshot:
`6350b1428f5951b698c15b8924c9fedf4933c14d` (`proved and tested`).

Item 1 exported all requested proof terms as `pub` definitions with bodies in
[crates/ppu/specs/Facts.antt](../crates/ppu/specs/Facts.antt) (and re-exported from
[crates/ppu/specs/Lib.antt](../crates/ppu/specs/Lib.antt); `ppu_tick_step` is re-exported from
`Lib.antt` as `ppu_tick_step_proof` to avoid colliding with the relation `Ppu.ppu_tick_step`,
while keeping its name `ppu_tick_step` inside `Rattle.ppu.specs.Facts`). All 27 exports were
verified from outside via a temporary scratch import block in `crates/nes/proofs/Theorems.antt`
(since removed) at snapshot `edf4ad75c9798eabdec75d3a562279516a4a1720` (`proved`).

Note on `RegReadKeepsBeam` / `RegWriteKeepsBeam`: both gained the final conjunct
`× (p.vblanks ≡ ppu.vblanks)` in [crates/ppu/specs/Theorems.antt](../crates/ppu/specs/Theorems.antt),
with existing conjuncts kept first and in order.

Note on `c.rom.prg`: `cart_ppu_addr` only updates `c.board` and `cart_ppu_write_cart` only
updates `c.board`, `c.chr_ram`, and `c.vram` (`crates/cart/specs/Cart.antt`), so a companion
lemma proving that `ppu_tick`, `reg_read`, and `reg_write` preserve `c.rom.prg` (or all of
`c.rom`) would be cheap to add beside `ppu_*_keeps_board` (even simpler, since no `Board.Mmc3`
case split is needed).

### Added in `sem-ppu7`

Exported from [crates/ppu/specs/Facts.antt](../crates/ppu/specs/Facts.antt) and re-exported in
[crates/ppu/specs/Lib.antt](../crates/ppu/specs/Lib.antt) with no source-file changes:

- Warm-up flag facts (Item 0, outside-import checked from `crates/nes/proofs/Theorems.antt` at
  `2f408d109511ee10d20fa430a51519e592d9095b`, gate snapshot
  `a43c73dbfe0906946428f5cb519c4dd079822ab0`):
  ```antt
  tick_warming_only_if_was :
    (p : Ppu) (c : Cart) (v : Video) →
    (ppu_tick p c v).0.warming_up ≡ true →
    p.warming_up ≡ true

  reg_read_keeps_warming :
    (p : Ppu) (reg : ℕ) (c : Cart) →
    (reg_read p reg c).0.warming_up ≡ p.warming_up

  reg_write_keeps_warming :
    (p : Ppu) (reg byte : ℕ) (c : Cart) →
    (reg_write p reg byte c).0.warming_up ≡ p.warming_up
  ```
- Cartridge ROM preservation (Item 1):
  ```antt
  ppu_tick_keeps_rom :
    (p : Ppu) (c : Cart) (v : Video) →
    (ppu_tick p c v).1.rom ≡ c.rom

  reg_read_keeps_rom :
    (p : Ppu) (reg : ℕ) (c : Cart) →
    (reg_read p reg c).1.rom ≡ c.rom

  reg_write_keeps_rom :
    (p : Ppu) (reg byte : ℕ) (c : Cart) →
    (reg_write p reg byte c).1.rom ≡ c.rom
  ```

## `PpuNmiSemantics` critique and replacement proposal

`PpuNmiSemantics` (`crates/ppu/specs/Theorems.antt`) is exported unchanged as
`Rattle.ppu.specs.Facts.ppu_nmi_semantics` so existing consumers continue to typecheck.
Auditing its four conjuncts against hardware:

1. **Reset conjunct.** Now about `ppu_restart`, a reset that reaches the PPU: it preserves
   `vblank`, clears `ctrl`/`suppress_nmi`/`suppress_vbl`, and leaves `ppu_nmi = false`. Whether
   one does is the console's wiring (`ResetByWiring`).
2. **`reg_read` conjunct — model-only latches and fixed alignment-0 window.** `suppress_nmi`
   and `suppress_vbl` are model-internal latches rather than separate PPU registers, and the
   hard-coded dots `1..3` / dot `1` suppression window is measured only on NTSC at alignment 0
   (PAL/Dendy window width is `UNPINNED`). In a console that runs from power-on, nobody can see
   `suppress_nmi` on a warm PPU: while it is set the flag is down anyway, which every cycle keeps
   ([`SuppressNmi.antt`](../crates/nes/specs/SuppressNmi.antt)).
3. **`reg_write` conjunct — model-only latches.** `suppress_nmi` and
   `suppress_vbl` are model-only. `p.ctrl ≡ cond (eqb (bit_and reg 7) 0 && not (reg_locked ppu
   some_moment)) byte ppu.ctrl` matches `warming_up`, which now clears at pre-render dot 1
   (`https://www.nesdev.org/wiki/PPU_power_up_state`, marked `UNPINNED` on hardware test ROMs).
4. **`ppu_tick` conjunct — model-only latches.** The `suppress_nmi`/`suppress_vbl` updates
   describe internal latches. The `vblank` update describes the model's
   `(vblank_start_line, 1)` set and `(pre_render_line, 1)` clear (`241` on NTSC/PAL, `291` on
   Dendy).

The R1 proof's owner confirmed (`ppu-findings.md`, 2026-12-20 04:40 EST) that it uses **none**
of the reset clause and **none** of the exact suppression-window conjuncts, so all three
doubtful conjuncts can be dropped from what R1 depends on without loss.

**Proposed replacement** (keep the five standalone lemmas already exported in
`crates/ppu/specs/Facts.antt`, none of whose proofs depend on `ppu_reset` or the exact
suppression-window width):

- `reg_read_keeps_vblank_false` and `reg_write_keeps_vblank_false` (a register read/write never
  raises `vblank`).
- `tick_vblank_high_prev_or_start` (if `vblank` is high after a dot, it was high before or this
  dot is `(vblank_start_line, 1)`).
- `tick_prerender_dot1_clears_vblank` (`vblank` is clear after `(pre_render_line, 1)`).
- `reg_write_ctrl_or_warmup` (a write to `$2000` either stores `byte` into `ctrl` while the registers
  aren't locked, or leaves `ctrl` unchanged while they are, `reg_locked`).
- `reg_read_keeps_nmi_false`, `tick_nmi_rise_only_at_vbl_start`, and
  `reg_write_nmi_rise_only_ctrl_enable` (NMI output rises only at `(vblank_start_line, 1)` or
  on a non-warmup `$2000` write setting bit 7).

## Desired console contract for power-on flags and reset wiring

When `crates/nes` wires `power_on_vblank`, `power_on_sprite_overflow`, and `reset_wiring`
through `PowerOn` (using `Ppu::power_on_with_flags` from
`crates/ppu/src/lib.rt`), the PPU side would want the console's contracts to state:

1. On `Nes::power_on(rom, region, init)`:
   - `result.ppu ≡ ppu_power_on_flags region init.power_on_vblank init.power_on_sprite_overflow`
     (in particular `result.ppu.power_on_vblank ≡ init.power_on_vblank`,
     `result.ppu.vblank ≡ init.power_on_vblank`,
     `result.ppu.power_on_sprite_overflow ≡ init.power_on_sprite_overflow`, and
     `result.ppu.sprite_overflow ≡ init.power_on_sprite_overflow`).
2. On the reset line's falling edge: done in `Nes::cycle` with `Ppu::reset_wired` (issue #36).
3. Defaults in `PowerOn::default()` remain `power_on_vblank: false`,
   `power_on_sprite_overflow: false`, so existing tests keep their current behavior.

## PPU review follow-up (`ppu8`, issue #30)

*Record of an earlier state: where it differs from [The chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks), that section holds (issue #42).*

Status of each item from issue #30 reviewed and addressed in `crates/ppu` (excluding
findings 3, 10, and NTSC line 241 dot 1):

1. **Finding 5 (`$2007` pending on render-disable):** Already removed on `main`; `apply_mask_active`
   no longer clears `out_pipe` or `ppudata_read_cooldown`.
2. **Finding 9 (`$2004` write during rendering):** **Refuted by hardware test.** Removing the
   low-2-bit clear (`& 0xFC`) in `reg_write_oam_data` caused AccuracyCoin
   `PPU Misc. / Address $2004 behavior` to fail with `fail A`. Kept `(oam_addr + 4) & 0xFC`
   and updated comments in `crates/ppu/src/registers.rt` and `crates/ppu/specs/Registers.antt`.
3. **Finding 8 (`$2004` pre-render reads and dots 321–340 latch):** Already fixed on `main` and
   pinned by `test_2004_prerender_fetch_and_scanline0_dot0_latch`.
4. **Finding 6 (Pre-render OAM row copy when `OAMADDR >= 8`):** Parameterized via
   `Ppu::oam_prerender_copy: bool` (`crates/ppu/src/lib.rt`, `specs/Ppu.antt`, `state.rt`,
   `specs/StateCodec.antt`, `docs/nondeterminism.md`), defaulting at power-on to
   `!region_timing(region).forced_oam_refresh` (`true` on NTSC 2C02C/E/G/H & Dendy UA6538,
   `false` on PAL 2C07; toggleable to `false` for early 2C02 letterless/A/B/D and RGB PPUs).
   Proved via `OamPrerenderCopyParam` in `specs/Theorems.antt` / `proofs/Theorems.antt`.
   Exposing it through `crates/nes::PowerOn` / `--board-revision` and updating
   `docs/savestate-format.md` requires follow-up edits outside `crates/ppu`.
5. **Finding 12 (Odd-frame skip dummy NT fetch):** On NTSC `(261, 339) -> (0, 0)`,
   `tick_visible` (`ppu_tick_visible_d0`) now runs the RD half of the 2nd unused nametable
   fetch (`background::unused_nt_fetch(self, 340, cart)`) at `(0, 0)`, pinned by
   `test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0`.
6. **Finding 2 (Reset wiring parameter):** `Ppu::reset_wired`, documented in
   `docs/nondeterminism.md` and used by `Nes::cycle` since issue #36.
7. **Finding 7 (`$2007` during rendering):**
   - Suppressed duplicate coarse-X increment (`background::fetch_step` arm `0`) and duplicate Y
     increment (`tick_visible` / `tick_pre_render` dot `256`) when `ppudata_read_pending == 1`
     already incremented both on that dot (`test_2007_during_rendering_no_double_increment_dot16_and_dot256`).
   - Added bitwise-AND `t`/`v` conflict when a `$2007` read coincides with `copy_horizontal` at
     dot `257` (inside `sprites::fetch_step` arm `0`) or `copy_vertical` at pre-render dots
     `280..=304` (`conflict_vertical` / `apply_copy_vertical`), pinned by
     `test_tv_bitwise_and_conflict_2007_and_2006`.
   - The `$2006` `v_copy_delay == 1` conflict case in `ppu_tick` is blocked on unowned
     `crates/nes/specs/Facts.antt`, which duplicates `ppu_tick_indep_video` instead of calling
     `Rattle.ppu.specs.Facts.ppu_tick_indep_video`.
8. **Finding 4 (Palette addresses on cartridge bus):** `$2006`/`$2007` `$3F00–$3FFF` bus
   visibility was already on `main` (`test_2006_3f00_clocks_mmc3_a12`). Added bus drive
   (`cart.ppu_addr(self.v & 0x3FFF)`) when rendering disables in `apply_mask_active`, keeping
   `keeps_board` and `keeps_rom` unchanged, pinned by `test_render_disable_drives_3f00_to_mmc3_a12`.
9. **Finding 13 (Lower items):**
   - Attribute shift registers now repeat bit 0 (the 1-bit attribute latch) in `background::shift`
     / `bg_shift`, pinned by `test_bg_attribute_shifters_repeat_latch_bits`.
   - `background::unused_nt_fetch` / `bg_unused_nt_fetch` now updates `bg.latch_nt`, pinned by
     `test_unused_nt_fetch_updates_latch_nt`.
   - Empty sprite slot pattern row clamping is left unchanged (not definite on NESdev).
   - Immediate `t -> v` outside rendering on `$2006` write 2 is left unchanged and marked
     `UNPINNED` in `crates/ppu/src/registers.rt` (hardware delay is 1–1.5 alignment-dependent dots).

## The registers of a 2C07

Three things that a write to `$2000` or `$2001` sets in motion go another way in the PAL PPU than in the 2C02. The
source is the project [breaks](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/pal.md), with
photographs of the die on which the transistors are marked. Its page on the
[UA6538](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/umc6538.md) says that the Dendy's PPU has the
same circuits for the NMI, for rendering and for `$2003`. ratnes does the same for both (`timing::late_bits`).

- **Greyscale and the NMI's enable bit wait for the end of the write.** `Ppu::late_wait` counts the dots until they follow:
  `PixelState::mask` and `Ppu::nmi_on`, the bit as it has got to the output. `Moment::late` has the number, from M2's fall and
  `clock::LATE_WAY`, and it is at least one dot. `Ppu::nmi` therefore asks `nmi_on` where `late_bits` holds and bit 7 of
  `ctrl` elsewhere (`nmi_enabled`). Emphasis goes with greyscale, since a pixel takes both
  from the same place. Pinned for greyscale by a console's picture (`tests/test_host.py`,
  `test_nmi_sync_pal_finding`). For the NMI it follows from the circuit alone, and `tests/test_pal_registers.py` only holds what
  ratnes does: the NMI still comes if `$2000` is switched off in the cycle in which the vertical blank begins.
- **Rendering is switched by the pixel clock.** The new state is taken over at the first middle of a dot after M2's fall
  and handed on a dot later (`registers::switch_wait`). It always counts as a switch in the first half of its dot
  (`timing::switches_early`), for the background's fetches, the copies of `t` and the last step of the sprites'
  evaluation alike. **UNPINNED.**
- **OAMADDR turns no row in the middle of an access.** A write to `$2003` is held for the pixel clock, and one more latch lets
  OAM's address change only at the start of a dot when rendering goes off. So the rows that a 2C02G copies then
  (`SpriteState::addr_copies`) stay whole: "It is known that in the 2C03, 2C04, 2C05, and 2C07, OAMADDR works as
  intended" ([PPU_registers](https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions),
  [PPU_variants](https://www.nesdev.org/wiki/PPU_variants)). `Ppu::set_oam_addr_copies` leaves the switch off where
  `timing::late_bits` holds. The delay of the two latches is **not modelled**: what a program could see of it is less
  than a dot.

`quiet::beam_cycles` gives 0 while `late_wait` runs: the line can still move, so no block of instructions may start.

What is proved of it: each of these functions computes the one that is written for it in `crates/ppu/specs`
(`switch_wait`, `reg_late_wait`, `switches_early`, `nmi_enabled`, and `ppu_follow_writes` for the end of a dot), and the
two theorems [24 and 25](#theorems-stated-in-specstheoremsantt-and-proved-in-proofstheoremsantt) above. That a write never
waits for more than 3 dots is a bound of the state (`Ppu::late_wait`, `Moment::late`, `clock::count_late`). `Far` of
[`Beam.antt`](../crates/nes/specs/Beam.antt), what a block may rely on, has `late_wait ≡ 0` as its third part.

## PPUMASK delay and left-column clipping (`mask30`, issue #30 task 2)

*Record of an earlier state: where it differs from [The chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks), that section holds (issue #42). The delay is no longer a constant but follows from the position of the clocks.*

Read-only investigation of `MASK_RENDER_DELAY_DOTS` (`crates/ppu/src/lib.rt:66`, marked
`UNPINNED`) and left-column clipping (`$2001` bits 1–2) at `out_pipe` exit, without changing
`crates/`.

### Sources checked

- **NESdev Wiki:**
  - [PPU_registers#PPUMASK](https://www.nesdev.org/wiki/PPU_registers#PPUMASK): states that
    toggling rendering takes effect *"approximately 3-4 dots after the write"*, and notes that
    this delay is required by *Battletoads* to avoid a crash.
  - [PPU_rendering](https://www.nesdev.org/wiki/PPU_rendering): priority multiplexer decision
    table (background and sprite left-column clipping force the respective layer transparent
    before the priority mux, falling back to backdrop `$3F00` when both layers are transparent).
  - [PPU_OAM#Sprite_zero_hits](https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits): sprite-0
    hit does not occur when background or sprites are disabled or clipped in the left 8 pixels.
- **AccuracyCoin source (`/roms/AccuracyCoin/AccuracyCoin.asm`):**
  - `BG Serial In` (lines 16448–16460) states: *"writes to `$2001` don't happen immediately when
    the CPU writes there, and has a delay of 2 to 5 ppu cycles, depending on the ppu and the
    clock alignments"*, and comments on `STA $2001` that *"adding the smallest known delay of 2
    brings us to dot%8 == 0"*. It also writes a mirror (`$3E01`) on disable to avoid a hardware
    glitch where the wrong value is latched for a single dot.
  - `Frozen OAM2 Increment` (lines 14035–14190) disables rendering at scanline 194 dot 242 /
    scanline 196 dot 325 / scanline 196 dot 340 and re-enables at dot 256 to test the OAM2
    overflow freeze flag (cleared if rendering is enabled on dots 63, 255, and 339).
  - `Stale Sprite Shift Registers` (lines 3090–3140) explicitly relies on sprite pattern shift
    registers freezing while rendering is disabled (disabling at scanline 3 dot 334–335 /
    scanline 4 dot 258–259 and re-enabling at dot 161–162 / dot 336–337).
  - `Sprite 0 Hit behavior` (lines 7305–7360) checks static left-8 clipping at `X = 0` and
    `X = 1` (`$1A` and `$1C`), not mid-scanline `$2001` bit 1–2 toggles across `out_pipe`.
- **Builder mutation runs (copies under `/work` only; `crates/` untouched):**
  Unproved `make fast` builds swept `MASK_RENDER_DELAY_DOTS` in `{2, 3, 4, 5}` and tested
  moving `$2001` bits 1–2 gating to `gate_pipe_pixel`.

### Finding 1: `MASK_RENDER_DELAY_DOTS` sweep (`2..=5`)

Under `ratnes`'s current NTSC `write_at = 7` (`docs/pinning.md` pins `write_at <= 7`):

| `MASK_RENDER_DELAY_DOTS` | `p04_ppumask_off` (`2002`) | `p04_ppumask_on` (`2002`) | AccuracyCoin | Pictures & `05.left_clip.nes` |
| --- | --- | --- | --- | --- |
| `1` (`docs/pinning.md`) | fail (probe) | — | **2 fail**: `BG Serial In` (`fail 2`), `Frozen OAM2 Increment` (`fail 2`) | — |
| **`2`** (current `main`) | `[00, 40×14, 00, 40×8]` | `[5E×24]` | **147/147 pass** | `scanline`, `scanline-a1`, `demo_ntsc`, `05.left_clip` all **pass** |
| **`3`** | `[00, 40×13, 00×2, 40×8]` | `[5E×24]` | **147/147 pass** | `scanline`, `scanline-a1`, `demo_ntsc`, `05.left_clip` all **pass** |
| `4` | `[00, 40×12, 00×3, 40×8]` | `[5E×24]` | **2 fail**: `BG Serial In` (`fail 2`), `Misaligned OAM2 Address` (`fail 4`) | `scanline`, `scanline-a1`, `demo_ntsc`, `05.left_clip` all **pass** |
| `5` | `[00, 40×11, 00×4, 40×8]` | `[5E×24]` | **5 fail**: `BG Serial In` (`fail 2`), `Frozen OAM2 Increment` (`fail 3`), `Misaligned OAM2 Address` (`fail 4`), `Stale Sprite Shift Regs` (`fail 5`), `$2007 Stress Test` (`fail 2`) | `scanline`, `scanline-a1`, `demo_ntsc`, `05.left_clip` all **pass** |

Key takeaways:
1. Both `2` and `3` pass every checked hardware test (147/147 AccuracyCoin, `scanline`,
   `scanline-a1`, `demo_ntsc`, `05.left_clip.nes`).
2. `4` and `5` **fail** AccuracyCoin under `write_at = 7` (because `BG Serial In` disables
   rendering on `dot % 8 == 6` and re-enables on `dot % 8 == 0` to catch `load_shifters`;
   with delay `>= 4`, the disable lands too late relative to `write_at = 7` and `tick()`
   countdown order).
3. `MASK_RENDER_DELAY_DOTS` therefore remains `UNPINNED` between `2` and `3` (matching
   AccuracyCoin's lower bound of `2` and overlapping the NESdev wiki's `3-4` dots). Because
   real consoles vary with revision and CPU-PPU clock alignment, any eventual fix belongs as
   a parameter rather than a different single literal.

### Finding 2: Root cause of `p04_ppumask_off` and `p04_ppumask_on`

`p04_ppumask_off` returns `[00, 40×(16−d), 00×(d−1), 40×8]` for every tested `d ∈ {2, 3, 4, 5}`,
while Mesen 2.1.1 returns `[00×16, 40×8]`:
- For `i >= 16`, `STA $2001 = $00` lands at dot `>= 122` (after `emit_pixel(41, 120)` at
  dot `121`), so `saved_mask` is still `0x1E` and a real sprite-0 hit fires (`40`).
- For `i = 15`, `STA $2001 = $00` lands at dot `121` (before `emit_pixel(41, 120)`), so
  `saved_mask` is `0x00` and no hit fires on scanline 41 (`00`).
- For `i = 1..16−d`, the `40` hits do **not** happen on scanline 41 (where `saved_mask` is
  already `0x00`). By inspecting `tools/compare/probes/ppu_probes.py` and `crates/ppu/src/`
  (`lib.rt`, `sprites.rt`, `background.rt`), the exact boundary `i = 16−d` (`40`) vs
  `i = 17−d` (`00`) corresponds to `106 + i + d == 122` vs `123` — i.e. whether
  `emit_pixel(41, 121)` at dot `122` runs with `rendering_active == false` or `true`:
  - When frame `i` turns `rendering_active` off at dot `<= 121` (`i <= 15−d`),
    `sprites::shift_all(self, false)` leaves `spr.active[0] = true`, `spr.pat_lo[0] = 0x80`,
    and `spr.is_zero[0] = true` **frozen**, and `bg.shift_pat_lo` retains opaque tile 1 data
    from scanline 41.
  - When frame `i+1` re-enables rendering at `(1, 48 + i + 1)` before the next
    `load_shifters`, the stale BG shifter collides with the frozen sprite-0 shifter and sets
    `sprite0_hit = true` (`40`).
  - When frame `i` leaves `rendering_active == true` through dot `122` (`i >= 16−d`),
    `sprites::shift_all(self, true)` shifts `spr.pat_lo[0]` from `0x80` to `0x00`, so frame
    `i+1` reads `00` (until `i >= 16`, where frame `i` hits for real on scanline 41).
  - Frame `0` has no prior frame, so `i = 0` is always `00`.
- `p04_ppumask_on` returns `[5E×24]` for every `d ∈ {2, 3, 4, 5}` (vs Mesen 2.1.1
  `[5E×7, 1E×17]`) for the same reason: while rendering is disabled between `(41, 20)` and
  `(41, 106+i)`, `sprites::shift_all(self, false)` keeps decrementing `spr.x[0]` down to `0`
  and sets `spr.active[0] = true` while freezing `spr.pat_lo[0] = 0x80`. The moment rendering
  turns back on, sprite 0 collides with solid BG row 5.
- **Note on trace hook:** The temporary stderr trace hook added to `/work/mask30-trace/src/run.rt`
  in the builder run produced 0 lines in `off.log`/`on.log`, so the cross-frame carryover
  explanation above is derived from source inspection and verified quantitatively against all
  96 bytes of the `d ∈ {2, 3, 4, 5}` sweep (exact match at every index), not from a cycle log.
- **Subsequent check with both chip netlists.** The X counter keeps counting
  while the pattern shifter holds its bit. In the off sweep the stale hit
  can be seen on the next line 1. In the on sweep, OAM copies can change
  whether slot 0 is sprite 0 after the first hit. [The two PPUMASK sweeps](compare-probes.md#the-two-ppumask-sweeps)
  give the nodes, clock settings and all four results, now checked by
  [`test_ppumask_netlist.py`](../tests/test_ppumask_netlist.py). The delay
  sweep above describes the older pixel pipeline.

### Finding 3: Left-column clipping (`$2001` bits 1–2) at `out_pipe` exit

Moving `$2001` bits 1–2 gating from `background::sample_pixel` / `sprites::sample_pixel`
(`out_pipe` entry) into `gate_pipe_pixel` (`out_pipe` exit, keeping live
`(self.mask & 0x06) == 0x06` for sprite-0 hit at sample time) in an unproved `/work` copy:
- Passes AccuracyCoin 147/147, `scanline/scanline.nes`, `scanline-a1/scanline.nes`,
  `nmi_sync/demo_ntsc.nes`, and `sprite_hit_tests_2005.10.05/05.left_clip.nes`.
- **Did not preserve the priority-mux rule with the 5-bit `out_pipe` of that time** (since replaced): when a solid BG pixel
  obscures a behind-BG sprite (`attr & 0x20 != 0`) at `x < 8` and `PPUMASK = $1C` (BG clipped,
  sprites shown), real hardware forces BG transparent **before** the priority mux so the
  behind-BG sprite is visible. With a 5-bit post-mux `out_pipe`, BG wins at entry and is then
  blanked to backdrop `0` at `gate_pipe_pixel`, hiding the sprite (the same 5-bit approximation
  already documented for `$2001` bits 3–4 at `crates/ppu/src/lib.rt:838`).
- (In the builder run, the inline `test_ppu.py` invocation failed to import `ppu_ref` due to
  missing `PYTHONPATH=/ratnes/tests`, and the synthetic behind-BG sprite probe forgot to reset
  `oam_addr` to `0` before ticking, so both baseline and mutant returned `00F`.)
- **Recommendation:** Do **not** change `crates/ppu` in this lane. Keep
  `MASK_RENDER_DELAY_DOTS = 2` (marked `UNPINNED`, pinned to `2..=3` by AccuracyCoin under
  `write_at = 7`) and keep bits 1–2 at `sample_pixel` until either (a) a hardware ROM or Visual
  2C02 trace pins the exact tap point for `$2001` bits 1–4 and sprite X counter behavior during
  forced blanking, or (b) `out_pipe` is widened to carry separate BG and sprite candidates so
  gating bits 1–4 at pipe exit does not hide behind-BG sprites.

## PPU review audit & completion (`ppu30`, issue #30)

*Record of an earlier state: where it differs from [The chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks), that section holds (issue #42).*

Verified every finding of issue #30 against the NESdev wiki and added `tests/test_ppu30.py`
pinning Items 1, 9, 8, 6, 12, and 5 (plus supplementary checks for already-fixed Findings 4, 7,
and 13):

- **Finding 6 (9th DRAM byte of pre-render dot-0 row-0 copy):** Per
  [PPU_OAM](https://www.nesdev.org/wiki/PPU_OAM) (32 rows × 9 bytes: 8 bytes of OAM1 + 1 byte of
  OAM2) and [Errata#Video](https://www.nesdev.org/wiki/Errata#Video), the pre-render dot-0
  `OAMADDR >= 8` row-0 copy overwrites all 9 bytes of row 0. Updated `sprites::copy_oam_row0`
  (`crates/ppu/src/sprites.rt`), `spr_copy_oam_row0` (`crates/ppu/specs/Sprites.antt`), and
  `spr_copy_oam_row0_keeps_valid` (`crates/ppu/specs/Range.antt`) to also copy
  `secondary_oam[0] = secondary_oam[oam_addr >> 3]`. Pinned by
  `test_prerender_dot0_oamaddr_ge_8_copies_9th_byte_secondary_oam` in `tests/test_ppu30.py`
  (failed before: `['EE', 'EE'] != ['63', '63']`; passes after on NTSC and Dendy, unchanged on
  PAL and when `OAMADDR < 8`).
- **Finding 1 (Eighth sprite on a scanline):** Confirmed fixed (`3dba894`); added 8x16 and
  full-console OAM DMA PNG tests in `tests/test_ppu30.py`.
- **Finding 9 (`$2004` write during rendering):** Confirmed from `AccuracyCoin.asm` (`Address
  $2004 behavior` subtest A: sets `OAMADDR = 1`, writes `$2004` on pre-render dot 321, reads
  `OAM[4]`) that real 2C02G hardware clears the low 2 bits (`(oam_addr + 4) & 0xFC`). Kept
  unchanged and pinned across all 4 low-bit alignments on visible and pre-render scanlines in
  `tests/test_ppu30.py`.
- **Finding 8 (`$2004` reads on pre-render line):** Confirmed fixed (`7ca8b3a`); added `UNPINNED`
  comment in `crates/ppu/src/registers.rt` for pre-render dots `0..=256`, and pinned dots
  `257..=340`, scanline `0` dot `0` (normal and odd-frame-skipped), rendering-off, and PAL/Dendy
  in `tests/test_ppu30.py`.
- **Finding 12 (Odd-frame skip last dummy NT fetch):** Confirmed fixed (`1cff00c`); pinned
  `bg.latch_nt` update at `(0, 0)` after an odd-frame skip in `tests/test_ppu30.py`.
- **Finding 5 (`$2007` pending on render-disable):** Confirmed stray `out_pipe` and
  `ppudata_read_cooldown` clears were already removed (`7ca8b3a`); marked the remaining immediate
  flush in `Ppu::apply_mask_active` (`crates/ppu/src/lib.rt`) `UNPINNED` (no NESdev page pins
  mid-`$2007`-read render disable), and pinned preservation of `out_pipe` and
  `ppudata_read_cooldown` in `tests/test_ppu30.py`.
- **Skipped (touch lower-bound / R1 dependencies in `crates/nes` and `crates/lift`):** Findings
  2 (console reset wiring), 3 (warm-up end instant), 10 (`$2002` race at VBlank / `nes::PowerOn`
  flags), and 11 (`MASK_RENDER_DELAY_DOTS` and live-mask clipping/sprite-0 hit).

## PPUCTRL dot-257 bit-0 race & PPUDATA write conflict (`ppurace`)

*Record of an earlier state: where it differs from [The chip's own dots](#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks), that section holds (issue #42). The constants named here are gone; `access_wait` took their place.*

1. **PPUCTRL (`$2000`) bit-0 race at dot 257**
   ([PPU_registers#Bit_0_race_condition](https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition),
   [PPU_scrolling#At_dot_257_of_each_scanline](https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline)):
   - Added `registers::write_with_bus` / `Ppu::write_with_bus` (`crates/ppu/src/registers.rt`,
     `crates/ppu/src/lib.rt`) and `reg_write_with_bus` (`crates/ppu/specs/Registers.antt`),
     accepting the pre-write CPU data bus byte `prev_bus` and `early_dot: bool` (whether dot 257
     just completed inside the open-bus early-write window `(read_at, write_at]`, `UNPINNED`).
   - On a `$2000` write outside warm-up, `ctrl` and `t` receive `data` as before, and if
     `early_dot && ppu.dot == 258 && in_render_line && ppu.rendering_enabled()`, bit 10 of `v` is
     overwritten with `prev_bus & 1` (using mask `0x7BFF` so `v < 32768` stays proved).
   - Existing 3-argument `Ppu::write` / `registers::write` / `reg_write` remain intact and
     delegate with `early_dot = false` (definitionally identical to the previous `reg_write`),
     keeping every existing `reg_write` theorem statement unchanged.
   - Exported generalized `reg_write_with_bus_*` lemmas in `crates/ppu/specs/Facts.antt`,
     `crates/ppu/specs/Range.antt`, and `crates/ppu/specs/Lib.antt` (`ppu_write_with_bus_keeps_board`,
     `reg_write_with_bus_keeps_frame`, `reg_write_with_bus_keeps_region`,
     `reg_write_with_bus_keeps_frame_and_region`, `reg_write_with_bus_keeps_beam`,
     `reg_write_with_bus_keeps_vblank_false`, `reg_write_with_bus_ctrl_or_warmup`,
     `reg_write_with_bus_nmi_fields`, `reg_write_with_bus_nmi_rise_only_ctrl`,
     `reg_write_with_bus_nmi_rise_only_ctrl_enable`, `reg_write_with_bus_keeps_warming`,
     `reg_write_with_bus_keeps_rom`, `reg_write_with_bus_ranged_keeps_valid`) for `crates/nes` and
     downstream lift proofs.
2. **PPUDATA (`$2007`) write increment conflict against dot-257 horizontal / pre-render vertical
   reload**
   ([PPU_glitches#PPU-internal_bus_conflicts](https://www.nesdev.org/wiki/PPU_glitches#PPU-internal_bus_conflicts),
   [PPU_scrolling#$2007_reads_and_writes](https://www.nesdev.org/wiki/PPU_scrolling#$2007_reads_and_writes)):
   - Added `PPUDATA_WRITE_DELAY_DOTS = 6` (`UNPINNED`), `PPUDATA_WRITE_FINISH = 7`, and
     `PPUDATA_PENDING_MAX = 12` in `crates/ppu/src/lib.rt`, reusing `ppudata_read_pending`
     (`0` = idle, `1..=6` = read, `7..=12` = write increment) with zero savestate layout or
     `FORMAT_VERSION` change (`ppudata_read_pending_ok: { ppudata_read_pending ≤ 12 }`).
   - During rendering, `write_data` sets `ppudata_read_pending = 12` instead of incrementing `v`
     immediately. When the countdown reaches `7` (`PPUDATA_WRITE_FINISH`) during dot 257's
     `sprites::fetch_step`, `copy_horizontal` collides with `increment_x` (bitwise AND of
     horizontal bits into `t`, then copied into `v`); on pre-render dots `280..=304` it collides
     with `copy_vertical` via `conflict_vertical`; on dot 256 it suppresses double Y-increment;
     and because it does not assert RD (`pending == 1`), it neither refills `read_buffer` nor
     triggers the ALE+RD latch conflict.
   - Added `step_pending_ppudata_d0` in `crates/ppu/specs/Ppu.antt` and updated `Background.antt`,
     `Sprites.antt`, `Registers.antt`, `StateCodec.antt`, `Range.antt`, `Facts.antt`, and
     `proofs/{Lib,StateCodec,Theorems}.antt`. Tested by `tests/test_ppudata_write_conflict.py`.

## The chip's own dots: register effects in all four positions of the clocks

The CPU's clock is the crystal divided by 12 and the PPU's the crystal divided by 4, and a console
wakes with either divider at any count
([PPU_frame_timing](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment)). So an
access by the CPU can end in any quarter of a dot, and what a register does while the PPU renders
depends on which. `Moment` (`crates/ppu/src/registers.rt`) says where the access falls, and
`clock::moment` (`crates/nes/src/clock.rt`) works it out from the console's own clocks: from the
region's dividers and `ppu_wait`. No theorem assumes a position, and none is fixed in the code.

**Source.** The transistor netlists of the 2A03 and the 2C02 behind
[Visual 2C02](https://www.nesdev.org/wiki/Visual_2C02), run together at switch level with a memory
on the PPU's bus and with a console's delay between the two: the PPU sees the CPU's lines 3 master
clocks later ([pinning.md](pinning.md#the-delay-between-the-chips)). It is a simulation of one
revision of each chip and not a measurement of a console; analog effects are outside it. Records of
consoles come first where there are any: with these rules ratnes passes AccuracyCoin in all four
positions, prints for blargg's `dmc_dma_during_read4` in each position one of the results that its
readmes list, and has the values that the readme of
[NES-INC2007Alignment](https://github.com/100thCoin/NES-INC2007Alignment) gives for each. The
netlists are not in this repository. For PAL consoles and the Dendy there is no netlist that one could run, so the
same rules there are UNPINNED. What photographs of the 2C07's and the UA6538's dies show is in
[The registers of a 2C07](#the-registers-of-a-2c07).

The four positions, by the numbers of `tests/test_clock_edges.py`. The last two columns say where in
a dot the PPU sees M2's edges:

| Position | `alignment`, dot offset, get first | Dots begin at master clocks | M2 rises | M2 falls |
| --- | --- | --- | --- | --- |
| 0 | 0, 0, no | 4, 8, 12 | 3/4 into a dot | 5/8 into a dot |
| 1 | 3, 0, no | 3, 7, 11 | as a dot starts | 7/8 |
| 2 | 2, 2, yes | 2, 6, 10 | 1/4 | 1/8 |
| 3 | 1, 1, yes | 1, 5, 9 | 1/2 | 3/8 |

The CPU's byte replaces what was on the bus before 1 1/2 master clocks after M2's rise.
A dot whose copy of `t` into `v` falls between the two copies the nametable, the coarse X or the
address bits of the byte that was there before. NESdev describes this for the copy in dot 257
([bit 0 race condition](https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition)); the last copy of
the vertical bits, in dot 304 of the pre-render line, has the same race with bit 1 of `$2000`, and the
simulated 2C02 shows it in the same cycle and position as ratnes (`v304` in
`tests/expected/clock_edges.txt`). *Double Dragon* runs into it: the frame is drawn from the other
nametable and sprite 0 does not hit. Mesen 2.1.1 has the race as an option for dot 257 of the visible
lines alone, off by default.

An access ends when M2 falls. Below, *h* is the dot in which that happens, and a fall is *early* in
the first half of a dot (positions 2 and 3) and *late* in the second (positions 0 and 1).

### Rules

1. **`$2001`.** Rendering is on or off from the first dot that begins after the fall
   (`mask_wait`). When it goes off early, a step of `v` that is due in *h* still happens, but
   carries as it does with rendering off (`background::stops_early`). At a tile boundary
   before dot 256 only horizontal counters load that sum. For example, with a stride
   of 32 and `v = $23E0`, adding 32 gives `$2400`. Bit 10 and bits 0 through 4
   load, so `v` becomes `$27E0` even though X has stayed zero. With stride 1,
   `$23FF` becomes `$27E0` and `$23DF` becomes `$23C0`. The [carry probes](../tests/test_ppu_stop_carry.py)
   compare the two strides and all four alignments with the 2C02G netlist.
   The copy of dot 257 is decided one dot ahead, and those of dots 280 to 304
   in the middle of each dot (`reload_v`).
2. **`$2006`, second write.** `v` takes `t` in the first dot that begins after the fall, with
   rendering on or off (`v_copy_delay`). In position 1 it is the dot after that one, which begins
   too soon after the fall (`clock::COPY_DELAY`,
   [pinning.md](pinning.md#2006-misses-a-dot-that-2001-still-makes)). If that dot steps `v` as well, both get the bits that are set in both
   (`land_address`;
   [PPU_glitches](https://www.nesdev.org/wiki/PPU_glitches#PPU-internal_bus_conflicts)).
   An instruction like `INC $2006` writes again in the next cycle. If the first of its writes is the one that
   asks for the copy, the copy is still going on when the second one changes the high half of `t`, and `v`
   takes that too (`copy_again`). In position 0 the copy ends before the CPU's second byte is on the bus, so
   `v` gets the first byte in both halves. If the copy's dot steps `v` as well, the step goes on holding its
   bits at 0 in the second write's byte. In positions 1 and 2 the second write has already selected the PPU
   when the copy begins. That cuts `t` off from the wires, so `t` keeps the low byte that it had, and in
   positions 0 and 3 it keeps the common bits (`Ppu::copy_lets`). Read from the netlist in all four positions,
   and not checked on a console.
3. **`$2007`.** The PPU's own access comes in the third dot after the first one whose middle comes
   after the fall, with rendering on or off (`access_wait`). It raises ALE two dots earlier. If rendering reads in that dot,
   the octal latch takes the byte that comes in as the low half of the address, and what rendering
   gets is the byte there (`read_under_access`). A write drives /WR over the end of one dot and the start of the
   next, and stores at the addresses that the bus has then. With `v` in the palette's range the
   palette is neither read nor written while the PPU renders.

   At **pre-render dot 0** the OAM unit is active, but the external bus still shows
   `v`. A read or write ending here has the ordinary buffer or memory effect and
   steps `v` by 1 or 32. An access ending one dot later overlaps the first
   nametable address. On a read, memory answers the old address as ALE rises.
   The external latch takes that reply for the new low byte. For instance, with
   `v = $2185` and bytes `$86 $62` at that address, the CPU's read buffer gets
   `$62` from `$2186`. On a write, /WR can go low half a dot before the
   fetch. The old address receives its low byte, then the CPU's byte drives
   both the low address and the data. At the same `v`, writing `$BF` can leave
   `$85` at `$2185` and `$BF` at `$21BF`.

   For an indexed read of `$20FF,X` with X equal to eight the second
   address can arrive between dots 0 and 1. That shortens the first
   pulse and opens the latch even though the first read looked a dot
   too late at dot 0. Sample the old address before the nametable fetch
   at dot 1, after the last opportunity for the CPU to shorten the wait.
   Consecutive writes can also shorten a pulse. If the first ends on
   this boundary it still uses the CPU address and increment.

   [Pre-render probes](../tests/test_ppu_crossing.py) cover both increments,
   reads, writes, and a DMA from page `$2B` that reads mirrors of all eight
   registers. The reference is the NTSC two-chip simulation with the memory
   timing in [test_clock_edges](../tests/test_clock_edges.py). These overlaps
   are unmeasured on consoles, including PAL and Dendy. The external memory
   response time and mapper side effects during the double address remain open.
4. **`$2007` twice in neighbouring cycles**, as in `INC $2007` or an indexed read. In position 3
   the second is lost. In the others both count; the first of two reads, or of two writes, ends one
   dot earlier than it would alone, and a read followed by a write keep their times
   (`begin_access`). In positions 1 and 2 the first of two reads ends in a dot that begins while the CPU
   is still taking the byte of the second, and the PPU then drives what is on the pins that the
   address's low half and the memory's byte share (`Ppu::take_pins`, which `Nes::settle_read` calls as
   the CPU takes the byte). While the PPU renders that is the address if the dot is odd, and the byte if
   it is even. Outside rendering ALE has loaded the address for good, and the byte comes over it: in
   position 1 the CPU gets the address, and in position 2, where the dot began earlier, the byte with
   bit 0 still the address's, as `double_2007_read.nes` and NES-INC2007Alignment have it. In position 0 it
   ends too late for the CPU. A write comes when a read does, 5 master clocks into the cycle and not 7, so
   that the end of the one before falls into the right dot (`access_at`).
   With rendering off and `v` in the palette's range the CPU gets the colour, and not the pins.

   With rendering on, the first write of `INC $2007` may finish while
   the CPU drives the second byte and the PPU drives an attribute
   address. In the [Visual 2C02](https://www.nesdev.org/wiki/Visual_2C02)
   netlist, nodes 1275 and 1162 connect the data drivers to coarse
   X and Y bits 2 through 4. In the low-wins switch model each zero
   on D0..2 clears the corresponding X bit and each zero on D3..5
   clears the corresponding Y bit before the scroll increment.
   At line 2 dot 59 in program `rr 12`, position 3, `v` goes from
   `$2049` to `$3042`. Retaining the charge gives `$304A`.

   The older switch recordings in `clock_edges.txt` retain the charge.
   The coupled simulation with the revised latch delays differs in six
   of 804 cases, all in `rr 6` and `rr 12`. Both sets of answers are
   [tested](../tests/test_ppu_attribute_bus.py). Use
   `--attribute-feedback on` in `run` or `pipe` for the low-wins model.
   The default remains off. The setting survives reset and is included
   in the state and search key. A movie cannot encode it. Which voltage
   wins on a console, PAL behaviour and sprite fetches are unmeasured.

   Two writes with rendering off, as `INC $2007` makes them, store three bytes (`write_data`). /WR goes low
   for the first while ALE is still high. The low half of the address is on
   the data pins. The second byte takes its place, the octal latch catches it as ALE falls, and it is
   stored at the address with that low half. Then comes the second write itself, at the next address.
   Two things here are the console's and not the netlist's, which has no delays: what the
   latch catches, and that the early pulse also comes in position 3, where M2 rises just as the PPU
   decides about it. There the second write itself is lost. For the palette /WR stays high, and it takes the
   second byte in both places. With rendering on no record of a console shows which way
   position 3 goes, so there it is as in the netlist (UNPINNED).

   `--ppudata-latch` selects the value left in memory under the first
   address. On the NES-CPU-10 in [100thCoin's tests](https://github.com/100thCoin/NES-INC2007Alignment)
   it is the low address byte (`address`, the default). On console B
   the first location gets the new byte (`data`). The first write in the
   [A10 source](https://github.com/100thCoin/NES-INC2007Alignment/blob/main/source/INC2007Alignment_A10.asm)
   consistently leaves the AND of those two values (`and`). With a buffer
   of `$55` and address `$2110` these leave `$11`, `$56` and `$10` at
   `$2111` respectively. The next two writes have separate addresses.
   [Tests](../tests/test_ppu_write_latch.py) cover all four positions
   with both absolute and indexed INC. A10 tests the displaced write
   at `$2111` and `$2101` in positions 1 and 2, as seen in the actual
   LDY operands. Its readme gives `$2156` for both.

   These are rules for the first location. The other A recording
   differs from A10 on the indexed pair in position 3. On console B
   the final indexed store appears to miss `$2113` in positions 0 and 2.
   Neither variation is explained yet. Other data patterns, memory
   speeds and non-NTSC hardware are UNPINNED.
5. **`$2004`, read.** It returns what OAM showed in the last dot that ended before the fall
   (`read_oam_data`). So a read whose dot is dot 0 of the line after the picture still gets the picture's last byte, and one
   in dot 0 of the pre-render line the byte at OAMADDR. On the pre-render line it is `$FF` in dots 1 to 64, with nothing written,
   and then a byte of secondary OAM. The latch behind the PPU's data pins goes on following OAM until the
   PPU sees M2 fall, after the CPU has taken its byte. In positions 0, 2 and 3 one more dot ends in
   between, so the low five bits of a read of `$2002` that follows, which come from that latch, are the
   next dot's (`latch_follows`, and rule 13).
   **`$2004`, written with rendering off.** The byte is stored late. The write sets a latch, the PPU looks
   at it once a dot after the write has ended, and about two dots after the end OAM opens for one dot
   (node 157 of the 2C02's netlist, `delayed_write_2004_value`). It takes the byte from the PPU's own
   data bus, and only then OAMADDR moves on. The CPU's next cycle has begun by then. If that cycle
   reads or writes one of the PPU's registers, the byte on the data bus is that register's:
   - `INC $2004` stores the new value with the first of its two writes, where the old one was meant to go;
   - a sprite DMA from the pages `$20` to `$3F` stores for each byte what the read after it returns;
   - a read of `$2004` right after a write still finds the old address and the old byte, and this old byte
     is what is stored.

   What counts is the PPU's bus as the cell closes, one to four master clocks into the next cycle, by the position. That is
   before the CPU takes its byte, so the two can differ (`registers::late_byte`):
   - `$2002` gives OAM the flags as they are then, though the CPU may find them cleared already;
   - `$2007` with the address in the palette gives the colour, or at the edges of the picture what it shows a dot sooner
     than the CPU sees it. Where the video output is blanked, the colour's lower four bits come after the rest and are still
     0, but for position 0. That is so from dot 272 to dot 329 of each line, and all the time from line 241, dot 272, to line
     261, dot 329 (`registers::blanked`);
   - at the end of the picture dot 0 of line 240 copies a row (`turn_rows`), perhaps over the cell, after the write and before
     its store. A read of `$2004` then finds the copied byte, and if the store comes in dot 0 itself, the last byte that the
     sprite unit showed (`registers::shown_before`).

   This was read from the netlist with sprite DMAs from the PPU's registers (ROM `oam`, `REGISTERS TO OAM`).
   With row copies on, 220 random programs now give the same bytes as the simulated chips in all four
   positions, 880 runs in all. Two programs in position 3 showed why the byte that evaluation sees can
   differ from the one in the cell. In both, the DMA that sets up the sprites is in the vertical blank.
   The write to `$2003` and the start of the DMA from the registers are on line 1 of the picture.
   In position 3 the write first changes OAMADDR in dot 121 in program 132 (`$23`) and dot 179
   in program 136 (`$35`).

   - **A delayed `$2004` pulse in an odd dot of evaluation.** The write drives all eight bits while the
     row is open in the second half of the dot. An attribute cell stores only five. In program 132,
     during a later DMA from page `$02`, dot 109 of line 7 stores `$82` at `$5E` and dot 110 copies
     `$96` to secondary OAM. In dot 93 of line 9 the cell at `$56` takes `$00` but the counter tests
     `$04` as the Y. That puts the sprite in range, so the counter steps by one. Six dots later
     `$C2` lands at `$5A`, the first of seven bytes that used to differ at the end.
   - **A write to `$2003` in an odd dot of evaluation.** The column can change twice while the row
     is open. If the first row copies a zero over a one in the middle row, both bit lines in that
     column go low. If the second change selects that column, the cell takes zero and the bus
     keeps the bit from the preceding column.
     Selecting an attribute column leaves bits 2 to 4 as they were, even with just one change.
     In program 136 OAMADDR goes from `$B4` through `$20` to `$35` in the second half of dot 179.
     The cell at `$35` takes `$00` but the bus holds `$FF`, so no sprite is found. The DMA writes
     `$C8` at `$20` in dot 233. That store is overwritten. The one at `$40` in dot 245 accounts
     for the first of the three bytes that used to differ at the end.

   The two programs' full OAM dumps agree in all 2,048 bytes across the four positions. Eight shorter
   tests in `OAM BUS` check the two rules. No console's record of either is known.

   With RAM, the cartridge or the sound chip in the next cycle nothing is different. ratnes therefore stores
   at once and corrects the store in the next cycle if that accesses a register (`registers::replaced`,
   `Ppu::read_after`, `Ppu::write_after`). `LastAccess::Stored` carries the byte that was replaced from one
   cycle to the next. The rule was read from the netlist in all four positions
   (`tests/test_oam_store.py`). For the first write of opcodes like `INC $2004` there is a console's record as well:
   `cpu_dummy_writes_oam.nes` failed all 42 of its opcodes on one while its reads of OAM passed
   ([test-roms.md](test-roms.md#two-tests-that-consoles-fail)), and ratnes gives the same result. For DMA from
   the page `$20` there is one too: number 67 of `test_ppu_read_buffer.nes` wants each byte in its own place, and
   failed on two consoles in every run. For a read right after a write no record is known (UNPINNED on
   consoles), nor for the 2C07 and the UA6538, of which there is no netlist to run.

   Whether the *second* write of `INC $2004` stores as well is open. The pulse that ends the first
   store also clears the latch, and if it outlasts the second write, that write is lost. In the netlist
   this happens in position 3, by half a master clock (23 ns), and in position 0 the second write survives by
   as little. The delays of real gates are of that size. ratnes stores both in every position (UNPINNED).

   **`$2004`, written while the PPU renders.** The CPU's byte goes nowhere, but the pulse comes all the same, in
   the dot after the first one whose middle comes after the fall (`pulse_dot`). It opens the cell that OAM
   shows in that dot, and the sprite unit's bus still holds the byte of the dot before. So the cell takes that
   byte, and the dot shows it (`sprites::pulse`):
   - in the clear (odd dots 3 to 63, and 65) OAM at OAMADDR takes `$FF`, and in dot 1 the first byte of
     secondary OAM;
   - in an odd dot of evaluation OAM at OAMADDR takes the byte that the dot before judged or showed, and evaluation
     goes on with it. So a sprite can get the Y of the one before it;
   - in an even dot of evaluation secondary OAM takes the byte, also when it is full or all sprites are seen;
   - in the sprite fetches (257 to 320) secondary OAM takes it, and the picture shows that: in dot 258 the
     first sprite's tile becomes its Y;
   - in the clear's dots of the pre-render line secondary OAM takes `$FF`, though that line clears nothing.

   At the end of the dot OAMADDR takes the value that its counter has ready (`sprites::step_late`):
   - the next multiple of four, as AccuracyCoin's "Address $2004 behavior" has it on consoles;
   - one more, while evaluation copies a sprite, and also while it looks for one and the byte on the sprite unit's
     bus would be the Y of a sprite on this line (`sprites::counts_up`);
   - in an even dot of evaluation the counter is loaded anyway, so OAMADDR does what it would have done.

   <a id="end-of-oam"></a>

   **The end of the search.** Evaluation ends when OAMADDR steps out of the last sprite, whoever makes it step
   (`SpriteState::eval_end`). Only the clear of a rendered line, up to dot 64, takes that back:
   - the pulse of a write in the search ends it if OAMADDR was `$FC` or more (with a step by one, `$FF`);
   - in an even dot of evaluation the pulse overlaps the normal load. A carry from the new
     address appears briefly at the latch (nodes 288, 460 and 272). With
     [the estimated delay](../tools/hwtests/README.md) this pulse ends before the latch
     can turn. This is the default, `--oam-carry delayed`. The option `--oam-carry ideal`
     models an instantaneous switch. Neither setting advances the counter twice.
     For example, set OAMADDR to `$F0` before evaluation, in position 0, and end a CPU
     write to `$2004` at dot 67. The shared load takes `$F8` to `$FC`. The delayed latch
     allows the last sprite's Y through, giving `$F0` on the next read. With the ideal
     switch the flag goes up early and that read returns `$FF`.
     [The sweep](../tests/test_ppu_write_carry.py) covers 105 programs in all four clock
     positions with both delays. Six sets of reads change. The latch delay is UNPINNED
     on physical consoles, the 2C07 and the UA6538.
   - so does a store in byte `$FF` in the vertical blank, which every sprite DMA from OAMADDR 0 ends with. That
     doesn't show as long as rendering comes on before a line's clear is over. If it comes on later, that
     line finds no sprites.

   What counts is the dot of the pulse, not the dot of the write. If the pulse of a write at the end of line 239
   comes in line 240, the byte is stored as in the vertical blank, after that line's copy of a row
   (`turn_rows`). If the pulse of a write at the end of the vertical blank comes in the pre-render line, the byte
   is lost, but for dot 0: there it gets into OAM at OAMADDR and into the secondary byte of the same row,
   and OAMADDR moves on by four. A sprite DMA that runs into the picture or out of it meets these dots.

   In positions 0, 1 and 2 that dot 0 lasts until M2 has risen in the CPU's next cycle. If that cycle accesses one of
   the PPU's registers, the cell takes that register's byte in the end, as in the vertical blank. In position 3 only
   the flags of `$2002` are quick enough (`Nes::still_enters`). Dot 0 also copies the
   row at OAMADDR (`turn_rows`), and both rows are open, so the copy gets the byte as well. `Ppu::place` keeps the two
   places and the old byte, `LastAccess::Entered` carries them into the next cycle, and `Ppu::end_store` stores there. In
   position 3 the pulse may come in the last dot before, and the next access only after dot 0. Then the byte is put right at
   OAMADDR as ever, and `end_store` makes dot 0's copy once more.

   The wiki says that writes during rendering don't modify OAM. All of this but OAMADDR's step by four is
   read from the netlist, dot by dot, and no console's record of it is known. UNPINNED for the 2C07,
   which also moves OAMADDR in the lines in which it refreshes OAM, and for the UA6538.
6. **`$2003`.** OAMADDR follows the data bus for as long as M2 is high: first the byte that was on
   the bus before, then the CPU's (`write_oam_addr`). So the write acts from the dot in which M2
   *rises*, and `Nes` makes it there (`access_at`). An odd dot of evaluation shows the byte at the
   address reached in that dot, with the bits the bus keeps as above (`retained_oam_bits`).
   The next dot judges or stores that byte. In positions 2 and 3 M2
   falls just as such a dot hands evaluation its next address. The write is then lost, and
   evaluation goes on from where it was, with low bits that `settled_addr` gives. Dot 65 is an exception: the
   counter had no step to make for 64 dots, so the next one is ready, and evaluation goes on from there. In every other case
   the written value stands, in all positions but 1 through the step of the next dot as well
   (`holds_addr`). On the 2C02G each change of OAMADDR with its row open copies that row over the
   next (`spoil_rows`). `SpriteState::addr_copies` turns that on, and it is off by default
   ([nondeterminism.md](nondeterminism.md)).
7. **Sprite evaluation stopped by `$2001`** (`eval_last`): see the next section.
8. **Rows of OAM copied by `$2001`** (`switch_step`). OAM is read at OAMADDR with rendering off and
   mostly at secondary OAM's address with it on. A late fall changes the row while the old one is
   open, and the old row is then written over the new one
   ([Errata](https://www.nesdev.org/wiki/Errata#Video)). An early fall copies nothing. This too needs
   `addr_copies` (`Moment::row_turns`), because consoles differ: AccuracyCoin's "Address $2004
   behavior" switches rendering off in such dots, and passes on its author's. Dot 0 of the
   pre-render line copies the row at OAMADDR in every position (`oam_prerender_copy`), because OAM
   goes from OAMADDR to the secondary address there with a row open. The secondary address is 0 there, unless
   `$2001` cut the picture in the sprite fetches: it stays where they stopped, and row 0 lands on that
   row, whatever was written to OAM since (group `OAM CUTS` of the ROM `oam`, 24 dots in four positions;
   Mesen 2.1.1 has the same rule as an option, off by default). In dot 0 of the line after the
   picture it goes back, and copies the row the other way (`turn_rows`). That shows only when
   `$2003` was written after the last sprite fetches, which leave OAMADDR at 0. UNPINNED on
   consoles.
9. **Empty sprite slots** fetch the row `line - Y` modulo 8, or modulo 16 for tall sprites, and not
   row 0 (`latch_row`). If evaluation is still copying a sprite when dot 258 begins, the first
   sprite fetched counts as off the line too. Dot 0 of a visible line shows the first byte of
   secondary OAM (`show_secondary`).
10. **The bus around the picture.** Dot 0 of a visible line puts out the pattern address of the tile
    that the fetch of dots 337 and 338 named, and reads nothing; the last unused fetch does not load
    the tile latch
    ([PPU_rendering](https://www.nesdev.org/wiki/PPU_rendering#Cycle_0)). Dot 0 of the pre-render
    line still shows `v`. Dot 0 of line 240 puts out a pattern address like any line of the picture,
    and from dot 1 on the bus shows `v`. Bit 12 of `v` belongs to the scroll, so A12 can rise there
    and clock an MMC3 once more (`test_end_of_picture_drives_v_to_mmc3_a12`).
11. **The octal latch** on the board is loaded by ALE alone, so an access to `$2007` loads it and a
    write to `$2006` does not.
12. **The odd frame's missing dot** is decided by whether rendering is on at the end of dot 339 of
    the pre-render line.
13. **The PPU's own latch** follows what the PPU drives until M2 falls, and the CPU has taken its byte three
    master clocks before. If a dot begins in between, the latch keeps what that dot shows, and the CPU has what
    the dot before showed (`latch_follows`, `registers::follow`). The next read of `$2000`, or of the low bits of
    `$2002`, shows the difference. It concerns three reads:
    - `$2004` while the PPU renders (rule 5);
    - `$2002`, for sprite 0's hit and the ninth sprite. Both are cleared as a dot starts, and a hit is set in the
      middle of one, so in some positions only the clearing is still in time (`nes::flags_follow`);
    - the second of two reads of `$2007` in neighbouring cycles, when the first one's byte arrives in that dot.

    A 2C05, the PPU of some arcade boards, puts an identifier on the low bits of `$2002`, so it drives all eight and
    its latch follows nothing (`refresh_status_sprites`). There is no netlist of that chip.
14. **`$2007` with `v` in the palette's range, around the picture.** The CPU gets a colour only while the PPU
    isn't rendering, and otherwise the buffer, as at any other address. With rendering on, dots 0 to 2 of line 240
    still belong to the picture, and dots 0 to 2 of the pre-render line to the vertical blank. In dot 2 of line
    240 the palette's address is still the one that the PPU shows between two pictures, so the CPU gets the
    backdrop's colour, whatever `v` is (`registers::port_at`). Read from the netlist in all four positions, and
    not checked on a console.
15. **The sprites' height** in `$2000` counts at two times. In the search a sprite's Y is compared with the line
    late in an even dot, so a height that comes in that dot counts already (`sprites::ctrl_ahead`). OAMADDR's
    low two bits are settled later still: for them a height counts that comes in the first half of the dot after
    (`step_addr`). In the fetches, whether a sprite is on the line is settled once, in the dot that latches its row
    (`latch_row`, bit 15 of `fetch_row`). A height that comes later only changes the address of the
    pattern: a sprite of 8 rows then shows a row of the other tile, and none is lost or found. Read from the netlist in
    all four positions, and not checked on a console.
16. **The warm-up** ends in dot 1 of the pre-render line, with the flags. The registers follow the bus while M2 is
    high, so a write to `$2000`, `$2001`, `$2005` or `$2006` that is still under way in that dot counts
    (`registers::locked`). Until then the buffer behind `$2007` is held at 0 as well: a read moves `v` on and gives
    0 (`finish_access`). The simulated chips, started together from reset in four phases, have the first write that
    counts in the same CPU cycle as ratnes (`tools/hwtests/cold.py`, `tests/test_warmup.py`).
    Such a write to `$2000` can ask for interrupts while the flag of the vertical blank is still up. None comes, because the flag
    goes in the same dot (`suppress_nmi` in `registers::write_with_bus`).

### How well the two machines agree

Random programs of 22 kinds were run on both, 16 of each kind in each position. A program switches
rendering on, accesses the registers of its kind about twenty times at random distances with random
values, switches rendering off, and reads `$2007` four times, which shows `v`, the buffer and the
memory there, and `$2002`. Those that write `$2003` or only switch rendering read all of OAM as
well. The first three kinds have rendering off and access `$2002` and `$2000` around the two ends of
the vertical blank. The table counts the bytes in which ratnes differs from the simulation.

| Accesses | Bytes in each position | Differ: 0 | 1 | 2 | 3 |
| --- | --- | --- | --- | --- | --- |
| `$2002` as the vertical blank starts | 144 | 0 | 1 | 0 | 0 |
| NMI switched on and off there | 150 | 0 | 0 | 0 | 0 |
| `$2002` as the vertical blank ends | 128 | 0 | 0 | 0 | 0 |
| `$2000` | 80 | 0 | 0 | 0 | 0 |
| `$2001` | 80 | 0 | 0 | 0 | 0 |
| `$2002` read | 400 | 0 | 0 | 0 | 0 |
| `$2003` | 4,176 | 0 | 0 | 0 | 0 |
| `$2004` read | 400 | 0 | 0 | 0 | 0 |
| `$2005` | 80 | 0 | 0 | 0 | 0 |
| `$2006` | 80 | 0 | 0 | 0 | 0 |
| `$2007` read | 400 | 0 | 0 | 0 | 0 |
| `$2007` written | 80 | 0 | 0 | 0 | 0 |
| `$2003` twice in the vertical blank | 4,176 | 0 | 0 | 0 | 0 |
| `$2003` twice while rendering | 4,176 | 0 | 0 | 0 | 0 |
| `$2003` twice around dot 0 of line 240 or 261 | 4,176 | 0 | 0 | 0 | 0 |
| `$2001` and `$2004` reads | 220 | 0 | 0 | 0 | 0 |
| `$2001`, `$2003` and `$2004` reads | 4,286 | 0 | 0 | 0 | 0 |
| `$2001`, further apart, and OAM | 4,176 | 0 | 0 | 12 | 11 |
| `$2006` and `$2007` reads | 245 | 2 | 0 | 0 | 0 |
| `$2001` and `$2007` reads | 250 | 0 | 0 | 7 | 8 |
| `$2007` in neighbouring cycles, and single reads | 165 | 0 | 0 | 0 | 0 |
| all but `$2003` | 213 | 1 | 0 | 2 | 0 |

`tests/test_clock_edges.py` runs 113 of these programs, on which the two agree in all four positions. The
programs that differ are counted here, not hidden there. It also runs 72 programs with one
instruction each that accesses `$2007` in neighbouring cycles (`LDA $20FF,X`, `INC $2007` and
`INC $20FF,X`), begun at 24 cycles in a row, and so in every dot of a tile, three with a write to `$2000`
at the end of the pre-render line's copy of `v`, eight that read `$2002` right after `$2004`, and five that access
`$2007` in neighbouring cycles with rendering off. The two agree on all of them.

### Known differences

What is known about the values that differ, and what is not modelled:

- **The start of the vertical blank in position 1.** The dot that sets the flag begins on the very
  master clock on which a read of `$2002` freezes it. The simulated chips read 1 then, and
  AccuracyCoin, which is right on consoles, asks for 0. ratnes gives 0.
- **The end of the vertical blank in position 1.** The dot that clears the flag begins on the very master clock
  on which the CPU samples /NMI. NMI switched on just before that gives no interrupt in the simulation, and one on
  a console: the chip only pulls the line down, and a resistor lets it rise. AccuracyCoin's "NMI at VBlank end"
  has both sides of this edge, and fails in position 1 with the simulation's answer. ratnes goes with the console.
- **The PPU's own latch after a write to `$2007` while rendering** may change once more in the instant in
  which it parts from the address outputs and `v` steps. That is a race (`store_low_address` in
  `crates/ppu/src/background.rt`), and what is left of the last kind in the table.
- **A race on the carry of coarse X.** When rendering goes on or off just as coarse X overflows, the
  carry and its complement are both high for a moment, and the nametable or coarse Y bit may flip.
  The linear carry above accounts for early stops at a horizontal step. The physical
  race at other transitions remains unmeasured. These were all the differences of the kinds "`$2001` and `$2007` reads" and "`$2001`, further
  apart, and OAM" when they were looked at one by one, before the delay was in the simulation.
- **Rendering switched on in dots 5 to 8 of a tile, early:** the chip's address multiplexer pulls
  some bits of `v` low.
- **`$2003` while rendering** changes OAMADDR with a row open, and what a bit line then holds can be
  a matter of charge, which a simulation of switches does not settle. None of the random programs
  shows it.
- **Rows that `$2003` copies outside rendering** (`--oam-addr-copies on`). The simulation agrees in
  the kind "`$2003` twice in the vertical blank", but blargg's `oam_read` shows more damage in two
  positions than its author's console did ([nondeterminism.md](nondeterminism.md)).
- **The picture's own byte** in the dot in which the first of two writes stores.
- **`$2002`'s low bits** right after a write of 0 to `$2001`. In positions 2 and 3 the simulation puts bits
  of the sprite unit's bus into the I/O latch as rendering ends. For less than half a dot two switches join
  the two there, each 7 units wide, against drivers of 101. On a chip the latch wins by that ratio, and the
  simulation agrees once it takes the widths into account. ratnes keeps the latch.
- **A faster memory.** The simulated one answers in 140 ns. With one that answers within half a dot
  (93 ns) some bytes read under a raised ALE are different ones, and so is sometimes the byte that
  the second of two reads in neighbouring cycles returns.
- **`INC $2007` outside rendering.** The switch simulation with a digital address latch can
  miss the extra write through the external latch even when it sees the correct CPU write
  data. Changing the memory time from four through eight half master clocks did not
  reproduce the complete [console alignment table](https://github.com/100thCoin/NES-INC2007Alignment).
  `tests/test_clock_edges.py` checks the measured console. The [additional tests](../tests/test_ppu_rmw_addresses.py)
  check the destination of the extra byte, including carry across a page, and the two
  palette checks in [RMW2007Test](https://github.com/100thCoin/NES-INC2007Alignment/blob/main/source/RMW2007Test.asm).
  In the second palette case the assembly primes the buffer with `$10` and checks only the colour.
  A write behind that palette address remains UNPINNED.

## Sprite-zero identity when rendering resumes

The [2C02G netlist](https://www.nesdev.org/wiki/Visual_2C02) has a
transmission gate controlled by node 1107. During
[sprite fetches](https://www.nesdev.org/wiki/PPU_sprite_evaluation)
it connects the complement of the next-line flag (5907) to the latch
at 5868, which controls the current-line flag (5834). This gate opens
throughout the fetch interval. If rendering is off at dot 257, a later
write to $2001 can still arm the detector. It can flag an overlap even
when the pattern in slot zero is left over from a previous line.

Two random programs exposed missed hits in position 3. In one of them,
node 5934 went high on line 2 at dot 66, rendering stopped at dot 87,
and rendering resumed at dot 285. The current-line flag rose at dot 286,
then the [hit](https://www.nesdev.org/wiki/PPU_OAM#Sprite_0_hits)
at dot 4 of line 3. In the other, the transfer happened at dot 262 and
the hit on line 4 at dot 13. There is no new delay in the model. The
first dot of a restart that advances the sprite fetch address also
copies the flag, before the next visible pixel.

[Two sweeps](../tests/test_ppu_hit_gate.py) read the flag 18 times per
program across all four positions. The 200 runs include the last write
that arms the flag and the first that misses. The previous model missed
19 of the 148 runs in the second sweep. The observations are from the
switch simulation. Real-console behaviour, including on PAL and Dendy,
is UNPINNED.

## Rendering turned off in the middle of sprite evaluation

A write to `$2001` that clears both enable bits during dots 65 to 256 of a visible line stops
sprite evaluation and leaves OAMADDR somewhere inside OAM, because the reset to 0 of dots 257 to
320 ([PPU_registers#OAMADDR](https://www.nesdev.org/wiki/PPU_registers#OAMADDR)) no longer
happens. An OAM DMA started without a write to `$2003` then loads the sprites shifted. The wiki
says that OAMADDR increments during evaluation
([PPU_sprite_evaluation](https://www.nesdev.org/wiki/PPU_sprite_evaluation)), but not where a
write that stops it leaves the counter.

The source is the simulation of the section above. The write was swept in steps of one CPU cycle
over two lines with every sprite out of range, with a mixture, and with OAMADDR 1, 2 and 3 at the
start of the line, and OAMADDR was read off the chip's own nodes.

| *h*, the dot in which M2 falls | OAMADDR |
| --- | --- |
| even, 66 to 256 | one higher than before the dot. The byte is judged. It can be stored only on a late stop |
| odd, 67 to 255, early | the step of the dot before stands, and its low two bits count up as well |
| odd, 65 to 255, late, and 65 early | the step of the dot before stands |
| 257 | 0; the first step of the sprite fetches happens |

"Its low two bits count up as well" means that bits 2 to 7 are those the step gives, and bits 0
and 1 are one more than *before* the step. After a sprite that is out of range (a step of four)
the counter so stands at the next sprite's second byte; within a sprite being copied (a step of
one) the pulse changes nothing. `SpriteState::eval_from` holds OAMADDR before the last step, up to
the next odd dot, for this. A sprite that is being copied is copied to its end with rendering off, so the secondary
address goes on to the next multiple of four, which decides the row that is copied when rendering
comes back.

- Code: `sprites::eval_last`, `switch_step`, `copy_step`. Specification: `spr_eval_last`,
  `spr_switch_step`, `spr_copy_step` in `crates/ppu/specs/Sprites.antt`.
- Test: `tests/test_ppu_eval_stop.py`, which holds the readings, and `tests/test_clock_edges.py`.
- The game that showed it is *Time Lord*, whose DMA in the middle of a frame starts from such an
  OAMADDR.

### The last write to secondary OAM

The step of the counters and the write to the cell have different enables. An early stop
inhibits the write, both during clear (dots 1 to 64) and during evaluation (65 to 256).
The cell retains its previous contents. A late stop permits the same write as continued
rendering. A separate CPU write pulse on node 157 has already taken effect at this point.

For example, with the initial state of `tests/test_clock_edges.py`, stop rendering at CPU cycle
1848 in position 2. On dot 66 secondary OAM byte 0 received `01`. On dot 68 the sprite unit
sees `08` and advances. In the [2C02G netlist](https://www.nesdev.org/wiki/Visual_2C02),
node 261 stays low and node 334 (write disable) stays high through the second half. Byte 0
still holds `01`. Stopping on the same dot at cycle 1845 in position 0 permits the pulse
and byte 0 becomes `08`.

`sprites::visible_step` and `spr_visible_step` preserve the array across the inhibited step.
The grouped clear in `line::clear_some` defers a pending change to the individual dot stepper.
`tests/test_ppu_secondary_gate.py` compares clear prefixes on two scanlines and CPU reads
of `$2004` and `$2002` after resuming rendering. UNPINNED on physical consoles, including
the corresponding write window on a 2C07 or UA6538.
