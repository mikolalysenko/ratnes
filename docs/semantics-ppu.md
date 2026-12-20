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
| `crates/ppu/specs/Palette.antt` | `mirror_index`, `read_color`, `pack_pixel`, `backdrop_index` | [PPU palettes](https://www.nesdev.org/wiki/PPU_palettes), [PPUMASK](https://www.nesdev.org/wiki/PPU_registers#PPUMASK) |
| `crates/ppu/specs/Timing.antt` | `lines_for`, `dots_per_line`, `vblank_start_line`, `vblank_start_pos`, `frame_dots`, `dots_to_vblank`, `region_timing`, `increment_x`/`increment_x_v`, `increment_y`/`increment_y_v`, `copy_horizontal`, `copy_vertical`, `skip_last_dot`, `next_pos`, `finish_frame_ppu`/`finish_frame_video`, `advance_dot_ppu`/`advance_dot_video` | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing), [PPU scrolling](https://www.nesdev.org/wiki/PPU_scrolling) |
| `crates/ppu/specs/Background.antt` | `bg_new`, `bg_shift`, `bg_load_shifters`, `bg_bus_ale`, `bg_bus_read`, `bg_fetch_step`, `bg_unused_nt_fetch`, `bg_sample_pixel`, `nt_addr`, `at_addr`, `pt_addr` | [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [PPU scrolling](https://www.nesdev.org/wiki/PPU_scrolling) |
| `crates/ppu/specs/Sprites.antt` | `spr_new`, `spr_inc_oam2_addr`, `spr_clear_step`, `spr_eval_step`, `sprite_height`/`sprite_height_nat`, `spr_in_range`, `spr_eval_step_normal`, `spr_eval_step_full`, `spr_fetch_step`, `spr_load_slot`, `sprite_pattern_addr`, `reverse_bits`/`reverse_bits_steps`, `spr_apply_counting_reset`/`spr_counting_reset_steps`, `spr_sample_pixel`/`spr_sample_steps`, `spr_shift_all`/`spr_shift_one`/`spr_shift_steps`, `spr_apply_oam_corruption`/`spr_corrupt_steps` | [PPU sprite evaluation](https://www.nesdev.org/wiki/PPU_sprite_evaluation), [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [PPU errata](https://www.nesdev.org/wiki/PPU_errata) |
| `crates/ppu/specs/Registers.antt` | `decay_steps`, `reg_tick_decay`, `refresh_age_steps`, `reg_refresh_latch`, `in_render_line`, `reg_read_status`, `reg_read_oam_data`, `reg_write_oam_data`, `reg_write_scroll`, `reg_write_addr`, `reg_read_data`, `reg_write_data`, `reg_inc_v_after_data`, `reg_read`, `reg_write` | [PPU registers](https://www.nesdev.org/wiki/PPU_registers), [VBL Flag Timing](https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing), [PPU power up state](https://www.nesdev.org/wiki/PPU_power_up_state) |
| `crates/ppu/specs/Ppu.antt` | `video_new`, `ppu_power_on`, `ppu_reset`, `ppu_nmi`, `ppu_emit_pixel`, `finish_pending_ppudata_read`, `ppu_apply_mask_active`, `ppu_tick_visible_d0`, `ppu_tick_visible_rest`, `ppu_tick_visible_1_256`, `ppu_tick_visible_else`, `ppu_tick_visible`, `ppu_tick_pre_render`, `ppu_tick` | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing), [PPU rendering](https://www.nesdev.org/wiki/PPU_rendering), [NMI](https://www.nesdev.org/wiki/NMI) |
| `crates/ppu/specs/Theorems.antt` | `step_pos` and the 8 theorem types proved in `crates/ppu/proofs/Theorems.antt` | [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing), [NMI](https://www.nesdev.org/wiki/NMI) |
| `crates/ppu/specs/Lib.antt` | Root module re-exporting all submodules and definitions | — |

Cartridge nametable/CHR reads and writes reuse `Rattle.cart.specs.Cart` directly
(`cart_ppu_read_val`, `cart_ppu_write_cart`, `cart_ppu_write_ciram`, `cart_ppu_addr`), so the
PPU semantics compose with the cartridge specification without duplicating mirroring logic.

### Coverage

All **62 / 62** non-codec functions in `crates/ppu` carry `ensures sem` (or `sem_ppu` /
`sem_video`) clauses tied to `specs.*`. The crate is `#![total]` with **0** `#[partial]`
annotations, **0** axioms, and **0** behaviour changes in `crates/ppu/src/`.

| File | Semantic `ensures` / Total | Notes |
|---|---:|---|
| `crates/ppu/src/palette.rt` | 4 / 4 | `mirror_index`, `read_color`, `pack_pixel`, `backdrop_index` |
| `crates/ppu/src/timing.rt` | 7 / 7 | `region_timing`, `increment_x`, `increment_y`, `copy_horizontal`, `copy_vertical`, `advance_dot`, `finish_frame` (`advance_dot` and `finish_frame` carry both `sem_ppu` and `sem_video`) |
| `crates/ppu/src/background.rt` | 11 / 11 | `BgState::new`, `shift`, `load_shifters`, `bus_ale`, `bus_read`, `fetch_step`, `unused_nt_fetch`, `sample_pixel`, `nt_addr`, `at_addr`, `pt_addr` |
| `crates/ppu/src/sprites.rt` | 16 / 16 | `SpriteState::new`, `inc_oam2_addr`, `clear_step`, `eval_step`, `sprite_height`, `in_range`, `eval_step_normal`, `eval_step_full`, `fetch_step`, `load_slot`, `sprite_pattern_addr`, `reverse_bits`, `apply_counting_reset`, `sample_pixel`, `shift_all`, `apply_oam_corruption` |
| `crates/ppu/src/registers.rt` | 12 / 12 | `tick_decay`, `refresh_latch`, `read`, `write`, `read_status`, `read_oam_data`, `write_oam_data`, `write_scroll`, `write_addr`, `read_data`, `write_data`, `increment_v_after_data_access` |
| `crates/ppu/src/lib.rt` | 12 / 12 | `Video::new`, `Ppu::power_on`, `Ppu::reset`, `Ppu::rendering_enabled`, `Ppu::tick`, `Ppu::apply_mask_active`, `Ppu::read`, `Ppu::write`, `Ppu::nmi`, `Ppu::tick_visible`, `Ppu::tick_pre_render`, `Ppu::emit_pixel` |
| `crates/ppu/src/state.rt` | 0 / 19 | Savestate codec; stays proved `#[total]` with buffer-position bounds contracts |
| **Total** | **62 / 81** | **All 62 machine functions specified** |

## Scope completed

1. **Frame timing.** `next_pos` gives the per-region successor of `(scanline, dot, odd_frame)`
   including the odd-frame skip at NTSC `(261, 339)`. `ppu_tick` captures the exact per-dot
   ordering of I/O latch decay, latching of `sprite0_hit_pending` / `sprite_overflow_pending`,
   `v_copy_delay`, visible/pre-render/vblank-start dispatch, `mask_delay`, and `advance_dot`.
   `ppu_nmi` captures the NMI line. `reg_read_status` captures NTSC `(241, 1..3)` suppression.
2. **Registers.** Every read and write of `$2000`–`$2007`: loopy registers (`t`, `v`, `fine_x`,
   `w`) and `v_copy_delay`, `read_buffer`, address increment (`+1`/`+32`, or coarse-X+Y during
   rendering), `io_latch` and per-bit `latch_age` decay, `warming_up` write locking, and
   `mask_delay`.
3. **Memory.** Palette mirroring (`$3F10/$3F14/$3F18/$3F1C` -> `$3F00/$3F04/$3F08/$3F0C`),
   greyscale (`$2001` bit 0) and emphasis packing (`$2001` bits 5–7), backdrop palette hack,
   nametable/CHR accesses through `Rattle.cart.specs.Cart`, OAM reads/writes, and attribute byte
   masking (`& 0xE3`, dropping unimplemented bits 2–4).
4. **Rendering.** All of `timing.rt`, `background.rt`, `sprites.rt`, and `lib.rt` are specified
   and proved equal to their specs: scroll increments/copies, background fetches and shifters,
   OAM2 clear/evaluation (including the diagonal sprite overflow bug), sprite fetches/loading/
   bit reversal/counting reset/OAM corruption, sprite sampling/shifting, sprite 0 hit arming,
   and pixel mux.

Stopped only at `crates/ppu/src/state.rt` (savestate serialization/deserialization), which is
proved total with bounds-preservation contracts but intentionally has no `ensures sem`.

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
   non-zero when latched at dot 338 of pre-render line 261) take exactly **89,341** dots:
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
6. **`NmiCondition`** — `ppu_nmi` asserts only when `vblank = true`, `ctrl & $80 != 0`, and
   `suppress_nmi = false`:
   ```antt
   (ppu : Ppu) →
   ppu_nmi ppu ≡ true →
   (ppu.vblank ≡ true) × (bit_and ppu.ctrl 128 ≢ 0) × (ppu.suppress_nmi ≡ false)
   ```
7. **`ReadStatusClears`** — Reading `$2002` always clears both `vblank` and `w`:
   ```antt
   (ppu : Ppu) →
   ((reg_read_status ppu).0.vblank ≡ false) × ((reg_read_status ppu).0.w ≡ false)
   ```

## Findings (where the code differs from, refines, or goes beyond the wiki)

1. **`MASK_RENDER_DELAY_DOTS = 2`** (`crates/ppu/src/lib.rt:47`): marked `UNPINNED`. Real
   consoles vary between 2 and 5 dots depending on revision and CPU/PPU alignment
   ([PPUMASK](https://www.nesdev.org/wiki/PPU_registers#PPUMASK)).
2. **`PPUDATA_READ_DELAY_DOTS = 6` vs stale doc comment** (`crates/ppu/src/lib.rt:38,125`):
   the constant is `6` (marked `UNPINNED`), while the doc comment on `ppudata_read_pending`
   (`lib.rt:125`) still describes a "3-dot `$2007` read state machine (0..=3)".
3. **`tick_decay` with `latch_decay_dots == 0`** (`crates/ppu/src/registers.rt:23`): returns
   immediately without decaying any bits, acting as infinite decay rather than immediate
   0-dot decay. `latch_age[i].saturating_add(1)` clamps at `2^64 - 1`.
4. **Deferred `$2007` increment during rendering** (`crates/ppu/src/registers.rt:267-288`):
   when rendering is active on a visible or pre-render line, `read_data` arms
   `ppudata_read_pending = PPUDATA_READ_DELAY_DOTS` and defers the coarse-X/Y increment until
   the read state machine completes (in `background::bus_ale`, `background::bus_read`, dot 0 of
   `tick_visible`/`tick_pre_render`, or `apply_mask_active` when disabling rendering).
5. **`background::fetch_step` step 4 reads post-`bus_read` `ppu.v`**
   (`crates/ppu/src/background.rt:149-153`): `bus_read` can execute `increment_x`/`increment_y`
   if `ppudata_read_pending == 1`, so the attribute byte shift uses `r.0.v` (post-read), not
   the pre-read `ppu.v`. The spec mirrors this exact ordering.
6. **1-dot pipeline for sprite 0 hit and sprite overflow**
   (`crates/ppu/src/lib.rt:278-285,451-452,543`, `crates/ppu/src/sprites.rt:241`):
   `emit_pixel` sets `sprite0_hit_pending = true` and `eval_step_full` sets
   `sprite_overflow_pending = true`. Both latch into `sprite0_hit`/`sprite_overflow` at the
   start of the next `Ppu::tick`. On dot 1 of the pre-render line, `tick` latches any pending
   flags before `tick_pre_render` clears both the visible flags and the pending bits.
7. **Pre-render line sprite fetch wraps `scanline` to 8 bits**
   (`crates/ppu/src/sprites.rt:310`): `eff_line = ppu.scanline & 0xFF` wraps NTSC pre-render
   line `261` to `5` (and PAL/Dendy `311` to `55`) when computing sprite pattern row addresses
   and range checks during pre-render sprite fetches.
8. **2C02 high pattern shifter fills with `1`** (`crates/ppu/src/background.rt:55`):
   `shift_pat_hi = (shift_pat_hi << 1) | 1`, modelling the 2C02 hardware quirk noted in the
   code comment ([PPU rendering](https://www.nesdev.org/wiki/PPU_rendering)).
9. **PAL/Dendy timing placeholders** (`crates/ppu/src/timing.rt:54-79`): marked `UNPINNED`;
   follow the NESdev clock tables with `odd_frame_skip = false` and
   `vblank_suppress_enabled = false`.
10. **`Ppu::vblanks` wraps at `2^64`** (`crates/ppu/src/lib.rt:299`): uses `wrapping_add(1)`
    so `tick` stays unconditionally total without a precondition on frame count.
11. **`$2002` read suppression window** (`crates/ppu/src/registers.rt:123-133`): enabled only
    on NTSC at `scanline == 241`: dot 1 reads VBL as `0` and sets
    `suppress_vbl = true, suppress_nmi = true`; dots 2–3 read VBL normally, clear it, and set
    `suppress_nmi = true` (because CPU reads happen before `tick` for the current `ppu.dot`).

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

## Verification

Last hosted run (`RATNES_PROVE_LINES=2000 tools/prove.sh --test sem-ppu` on snapshot `d87450871378f4072571c223d5acb61f7fc0b68c`):

- **Passed:** all 62 `.rt` contracts, all `specs/*.antt` modules, `proofs/Invariants.antt`, all 7 standalone theorems in `proofs/Theorems.antt`, `impl-Ppu-tick` (`progress` and `sem`), and every branch of `impl-Ppu-tick_visible` (`1..=256` and `257..=320`).
- **Remaining (1 tactic error):** `crates/ppu/proofs/Lib.antt:682` (`inr w2` inside `impl-Ppu-tick_visible-returns-clause-sem`, covering dots `321..=336`, `337..=340`, and `else`): `grind` stopped at its case-split depth limit and needs one more `elim` on `w2`'s dot-range branch.
- **Blocker on next `tools/prove.sh` run:** `origin/main` advanced to `776d625` (commit `a0d590b` added `docs/media/smb-1-1-bound.gif`, `docs/media/smb-1-1-physics.gif`, and `docs/media/smb-8-4-axe.gif`). Because this worktree's `HEAD` is `0791601`, `tools/prove.sh`'s `git diff --cached --numstat origin/main` reports those 3 GIFs as deleted binary entries and exits `2` (`prove.sh: refusing to publish binary files`). Rebasing/fast-forwarding the worktree onto `origin/main` (or updating `tools/prove.sh` to filter `--diff-filter=AM` on the binary check) unblocks the final `tools/prove.sh --test sem-ppu` run.
