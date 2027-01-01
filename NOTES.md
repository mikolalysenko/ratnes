# Notes for `crates/ppu/specs/Settled.antt`

## Statement adjustments and counterexamples

The theorem statements in `crates/ppu/specs/Settled.antt` keep the exact meaning of the brief while
adding the hardware and line-carry preconditions required for mathematical soundness (and avoiding
one AnTT reserved keyword):

1. **Parameter name `free` instead of `open`**:
   `open` is a reserved keyword in AnTT (used for record opening `open t use ...`), so parameter
   binders use `free : ℕ → Bool`. All exported declaration names match the brief (`Lasting`, `drawn`,
   `beside`, `quiet`, `shut`, `lasting_line`, `lasting_lines`, `settled`), with `settled` aliased as
   `settled_picture` only in `crates/ppu/specs/Lib.antt` to avoid colliding with `Many.settled`.

2. **`patterns_off_ciram c ≡ true` (boards mapping CIRAM into pattern tables `$0000-$1FFF`)**:
   - **Why needed**: In `crates/cart/specs/Cart.antt` (`cart_ppu_read_val`), three hardware modes
     read console `ciram` at pattern-table addresses (`< 8192`): Namco 163 when any pattern slot
     `0..7` maps to CIRAM, mapper 218, and mapper 542 when its CIRAM tile window is enabled.
   - **Counterexample**: Namco 163 with pattern slot 0 (`$0000-$03FF`) mapped to CIRAM page 0
     (`free 0 = true`) and nametables mapped to CIRAM page 1 (`1024..2047`, all closed). Both
     `beside` and `shut` evaluate to `true` (every nametable/attribute fetch hits page 1), yet
     pattern fetches at `$0000` read `ciram[0]`, yielding unequal `sprite0_hit` and unequal
     `bg.shift_pat_*`/`spr.pat_*`.
   - **Adjustment**: Require `patterns_off_ciram c ≡ true` (true for every standard NES board).

3. **`Small p.oam` (`(k : ℕ) → get_or p.oam k 0 < 256`)**:
   - **Why needed**: `sprite_pattern_addr` (`Sprites.antt`) computes `(tile * 16) % 65536` in 8x8
     mode. If an OAM tile byte were `≥ 256` (e.g., `512`), `sprite_pattern_addr` would equal `8192`
     (nametable space) and read `ciram`.
   - **Counterexample**: `p.oam[1] = 512` (invalid non-byte OAM), `free 0 = true`, nametables mapped
     elsewhere; sprite pattern fetch hits `$2000` (`ciram[0]`), breaking both `lasting_line` and
     `settled`.
   - **Adjustment**: Require `Small p.oam` (automatically preserved by `drawn_next`).

4. **`Fresh p`, `Fresh q` (`Counters.antt`) and `OneZero p`, `OneZero q` (`SpriteLine.antt`)**:
   - **Why needed**: Standard invariants of the closed-form line theorems (`Tiles.line_strikes`,
     `ZeroHit.first_hits`, `Forget.next_entries`), both preserved by `drawn_next`.
   - **Counterexample without `Fresh`**: `spr.x[0] = 80`, `spr.active[0] = true` (already active at
     dot 1) shifts sprite 0 in columns `0..7` instead of `80..87`, hitting an open tile at column 0
     while `beside` inspects column 80.
   - **Counterexample without `OneZero`**: (a) `spr.is_zero = [false, true, false, ...]` makes
     `beside = true` (slot 0 clear) while slot 1 triggers a sprite 0 hit on an open tile; (b)
     `drawn_next` only overwrites `spr.is_zero[0]`, so a difference in `spr.is_zero[1]` persists
     indefinitely past any number of `shut` lines.

5. **Line-carry invariant `Carried free c p q`**:
   - **Why needed**: `worn` omits `spr.{is_zero, x, pat_lo, pat_hi}` and `bg.shift_pat_{lo,hi}`, so
     `Lasting free p q` alone leaves line-0 slot 0 and the two prefetched tiles unconstrained.
   - **Counterexample 1 (slot 0)**: Even with `free = λ _. false` (`p.ciram = q.ciram`),
     `p.spr.is_zero[0] = false` (so `beside = true`, `p1.sprite0_hit = false`) vs
     `q.spr.is_zero[0] = true`, `q.spr.x[0] = 16`, `q.spr.pat_lo[0] = 255` (giving
     `q1.sprite0_hit = true`, which sticks forever).
   - **Counterexample 2 (`bg.shift_pat_*`, tiles 0 and 1)**: Even with `free = λ _. false` and
     `p.spr = q.spr` (sprite 0 at `x = 0`, `pat_lo[0] = 255`), `p.bg.shift_pat_lo = 0` vs
     `q.bg.shift_pat_lo = 65280` gives `held_left p ≠ held_left q`, causing `p1.sprite0_hit ≠
     q1.sprite0_hit` permanently.
   - **Adjustment**: Require `Carried free c p q` (slot 0 agrees when present, and `held_left` /
     `held_right` shapes agree whenever `right_of p.v 62` / `63` are closed). It holds immediately
     from `KeyedClosed` (`carried_of_keyed_closed`) and is established automatically after any
     `drawn_next` from `Lasting` alone (`carried_next`).

6. **Unused nametable fetches at dots 337–340 included in `shut`**:
   - **Why needed**: `Whole.loads_at` fetches `nt_addr (line_v p.t p.v)` at dots 337–340 into
     `bg.latch_nt` and `bus_data`, and dot 0 (`crossed`) uses `bg.latch_nt` for `addr_latch` and
     `bg.addr_high`.
   - **Counterexample**: `v = 0x7000` (fine_y = 7, coarse_y = 0, coarse_x = 0), `t = 0`, horizontal
     mirroring, `free 34 = true`. The 32 visible columns read `0..31`, `first_read` reads `32`, the
     2 prefetches read `32..33`, and dots 337–340 read `34`, leaving `bg.latch_nt`, `bus_data`,
     `addr_latch`, and `bg.addr_high` unequal after the line.
   - **Adjustment**: `shut` checks `closed_addr free c (nt_addr (line_v p.t p.v))` in addition to
     the 32 visible columns, the dot-257 sprite-0 `first_read`, and the 2 prefetched columns (whose
     first column also covers sprites 1..7's unused nametable fetches).

## Hosted proof runs

### Run 1
- **Result**: Refused (exit 1, 3m18s).
- **What was refused and why**: Parse error at `crates/ppu/specs/Settled.antt:161:1`: `open` is a
  reserved keyword in AnTT, so using `open` as a parameter name failed parsing and voided the module.
- **Changes made**:
  - Renamed every parameter `open` to `free` across `crates/ppu/specs/Settled.antt`.
  - Renamed local lambda variable `no` to `absent` in `hit-same` to avoid clashing with the `Dec`
    constructor `no`.

### Run 2
- **Result**: Refused (exit 1, 4m19s).
- **What was refused and why**: 5 errors reported in `crates/ppu/specs/Settled.antt`:
  1. `ciram-at-masked` (L151), `read-low` (L210), `read-hi` (L228): `inside this case of elim bd [ ... ], bd is _` — referring to the bare scrutinee variable `bd` in the wildcard `_` arm is rejected without a motive.
  2. `closed-get` (L323): `sym (ap not e) ∙ closed` had type `not true ≡ true` (`false ≡ true`) instead of `true ≡ false`.
  3. `keyed-drawn-line` (L1154): untyped `let ln = λ i. ...` — path lambdas require an explicit type.
- **Changes made**:
  - Removed the redundant `bd : Board` parameter from `ciram-at-masked`, `closed-addr-masked`, `read-low`, and `read-hi`, matching `elim c.board [ ... | _ ↦ ... ]` identically to `Cart.cart_ppu_read_val`, and updated `read-low-same`, `read-hi-same`, `patterns_ignore_ciram`, and `nametable_read_same`.
  - Fixed `closed-get` to `sym closed ∙ ap not e`.
  - Added explicit type annotations to `ln` and `lds` in `keyed-drawn-line` and proactively annotated all path-lambdas in downstream declarations skipped in Run 2 (`hit-same`, `lasting_line`, `sprites-swap-all`, `drawn-next-shut-ciram`, `settled-two`).
  - Added `unfolding row_tile` to `carried_next`, split `columns-swap` into explicit `zero`/`suc zero`/`suc (suc n1)` clauses for syntactic structural recursion, and passed explicit `{i = 5}` and typed `five_lt` to `get_or-replicate` in `sample_witness`.

### Run 3 (blocked locally before push)
- **Result**: Refused locally by `tools/prove.sh` with exit 2 (no hosted run was launched).
- **What was refused and why**: `origin/main` advanced from `018e6f95` to `c92f85b2`, which removed two binary media files under `runs/media/` and replaced them with newer ones. Because this worktree is still at `018e6f95` and `tools/prove.sh` diffs the staged tree against `origin/main`, the two pre-existing files from `018e6f95` appear as added binary files and trigger `prove.sh`'s binary-file refusal.
- **Changes made**: None; stopped and reported the block rather than modifying `tools/prove.sh`, deleting files under `runs/media/`, or running mutating `git` commands.

### Run 1 on `c92f85b2` (after worktree moved to `c92f85b2`)
- **Result**: Refused (exit 1, 3m49s).
- **What was refused and why**: Only 2 errors in `crates/ppu/specs/Settled.antt`:
  1. `drawn-next-shut-ciram` (L1498): `evaluated xm` did not reduce definitionally to `record (evaluated x) { ciram = m }` because `look_at_all` and `overflows` are `unfoldable`.
  2. `sample_witness` (L1778): `length-replicate 2048 0` could not infer implicit `{A}` for numeral `0`.
- **Changes made**:
  - Proved `ev : evaluated xm ≡ record (evaluated x) { ciram = m }` in `drawn-next-shut-ciram` via `found_by xm x refl refl refl` and `overflow_by xm x refl refl refl`, and used `ev i` in `ht`.
  - Passed `{A = ℕ}` explicitly to `length-replicate` in `sample_witness`.
