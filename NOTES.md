# Proof Run Notes (`crates/ppu/specs/Unread.antt`)

## Run 1
- **Status:** Refused (exit 1)
- **What was refused and why:** Parse error at `crates/ppu/specs/Unread.antt:148:1`: `open` is a reserved keyword in AnTT (`open M use ...`), so `NearCiram open m1 m2 =` failed to parse (and voided the rest of the file).
- **What changed:** Renamed the bound parameter `open : ℕ → Bool` to `unk : ℕ → Bool` throughout `crates/ppu/specs/Unread.antt` (α-equivalent; the signatures of `Near`, `clear_dot`, `clear_read`, `clear_write`, and all five theorems are unchanged up to binder name). Verified no other AnTT reserved words appear as identifiers in `Unread.antt`.

## Rebase to `018e6f95` (counter reset: 16 runs available from here)
- Adapted `crates/ppu/specs/Unread.antt` to the new main (`018e6f95`):
  - Updated `follow-ciram` and `end-ciram` for `reg_follow_at` and `oam_shows`.
  - Updated `oam-data-ciram` for the updated `reg_read_oam_data`.
  - Updated `near_read` for `reg_unstored` and `reg_left`.
  - Added unconditional `Near` congruence theorems for every additional `crates/ppu` function called by `crates/nes/specs/{MemoryMap,Lines,NesCycle,Dma}.antt`: `near_reset`, `near_end_store`, `near_late_at`, `near_replaced`, `near_place`, `near_second_read_waits`, plus `near_write_with_bus` (guarded by `clear_write`, which reduces to `true` for `$2004`).
  - Registered the new exports in `crates/ppu/specs/Lib.antt`.

## Run 1 (on `018e6f95`, 1/16)
- **Status:** Refused (exit 1; 10 errors)
- **What was refused and why:**
  1. `cart_high_read_at`, `cart_high_val`, `cart_write_high`, `cart-write-near` (4 places, plus `cart-read-high`): `let four = elim c.rom.header.mirroring [...]` had no type annotation on `let`, so AnTT could not infer the type of `elim`.
  2. `tilebank-lt`: wildcard arm `ciram-index-lt _ addr` could not infer the `Arrangement` argument.
  3. `picture-indep`: `(refl, refl)` failed because `ppu_picture_body` wraps a `cond ppu.rendering_active` whose third component still mentions `v1` vs `v2`.
  4. `visible-indep`: `cond_holds (λ b. ...) (leb dot 260) true false` proved `P (cond (leb dot 260) true false)` instead of `P (leb dot 260)`.
  5. `pixel-keeps-pat`: `spr_pattern_addr (pixel_only p (pixel_capture q))` used `p.ctrl_out` while `shift-keeps-pat` / `advance-keeps-pat` used `q.ctrl_out`.
  6. `near_pins`: `ap (λ k. with_ciram k _) (sym cq)` could not infer the `.ciram` component of `_` because `with_ciram` overwrites `.ciram`.
- **What changed:**
  1. Annotated all 5 `let four : Bool = elim ...`.
  2. Passed explicit `tilebank_arrangement (record b { kind = other })` in `tilebank-lt`.
  3. Rewrote `picture-indep` using `cond-eq-01` (placed before `picture-indep`) and `pixel-step-indep`.
  4. Added `bool-holds` and replaced all 6 `cond_holds ... true false` calls (`visible-indep`, `picture-near`, `visible-near`) with `bool-holds`.
  5. Parameterized `shift-one-keeps-pat`, `shift-keeps-pat`, `advance-keeps-pat` by `ctrl` via `pat-with ctrl x`.
  6. Replaced all 3 `with_ciram k _` and 4 `NearCiram unk k _` underscores (`pre-render-near`, `tick-ciram-near`, `read-ciram-near`, `near_pins`) with explicit terms.

## Run 2 (on `018e6f95`, 2/16)
- **Status:** Refused (exit 1; 6 errors)
- **What was refused and why:**
  1. `read-near` (`go true`): `rw hland h` exceeded 100,000 nodes because `clear-taken` expands `cart_ppu_write_*` across all boards.
  2. `idle-ale-near`: `pair-if-with` returned `cond follows (..., ...) (..., ...)`, whereas `bg_idle_ale` puts `cond follows` inside each component of the pair.
  3. `open-bus-near`: `rw (hodd, hnr, hs) refl` rewrote `not p.rendering_active` inside `bg_starts_early p` first, hiding `bg_starts_early p` from `hs`.
  4. `visible-near`: `cond_out` produced `cond ... (...).0 ...` instead of `(cond ... (...) (...)).0`.
  5. `clear-begin-not-rendering` (2 errors): non-dependent `elim_bool (eqb first 8) (λ _. refl) (λ _. refl)` did not refine `eqb first 8` in the goal.
- **What changed:**
  1. Replaced `rw hland h` in `read-near` with `subst` on an explicit 2-field family over `access_lands p`.
  2. Added `ale-pending-2-cart` and rewrote `idle-ale-near` with a `where` helper `go` matching directly on `eqb p.ppudata_read_pending 2`.
  3. Reordered `rw (hodd, hs, hnr) refl` in `open-bus-near`.
  4. Rewrote `eq-f` in `visible-near` using `bool-holds`.
  5. Replaced `elim_bool ... (λ _. refl)` with `bool-holds` and replaced `rw` over `Cart`-bearing goals with `subst` in both `clear-begin-not-rendering` and `blank-near`.

## Run 3 (on `018e6f95`, 3/16 — blocked before push)
- **Status:** Refused locally by `tools/prove.sh` (exit 2) before publishing to the hosted job.
- **What was refused and why:** A newer commit (`c92f85b2`) landed on `origin/main` while Run 2 was running, deleting two binary media files under `runs/media/` (and replacing them with newer ones). Because this worktree is still at `018e6f95`, `tools/prove.sh`'s check against `origin/main` (`git diff --cached --numstat --no-renames --diff-filter=d origin/main`) sees those two old tracked binary files in `018e6f95` as added binaries and refuses to publish.
- **Action:** Stopped without working around the refusal, modifying `tools/prove.sh`, touching `runs/media/`, or running mutating `git` commands. Waiting for the worktree to be moved to `c92f85b2` (`origin/main`) so Run 3 can check the fixes from Run 2.

## Rebase to `c92f85b2` (counter reset: 16 runs available from here)
- Worktree moved from `018e6f95` to `c92f85b2` (`origin/main`); nothing under `crates/` changed. Ready to run hosted proof check on the Run 2 fixes.

## Run 1 (on `c92f85b2`, 1/16)
- **Status:** Refused (exit 1; 1 error)
- **What was refused and why:** `picture-near`: `let res = cond p.rendering_active (spr_visible_step f'.0 dot, f'.1, em'.1) (p1', c, em'.1)` (both in `body` and in `body'`) lacked a type annotation for the tuple inside `cond`.
- **What changed:** Annotated both `let res : Ppu × Cart × Video = cond ...` in `picture-near`.
