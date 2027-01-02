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

## Run 2 (on `c92f85b2`, 2/16)
- **Status:** Proved (exit 0)
- **Output:** `proved: every goal of proof/unread-cells at 5337a0b5cf19b5038b3fe1b3044d411502bc0fe9`
- **What changed:** None. Deleted `prove.log` after recording the result.

## Summary of differences from the brief
1. **Parameter name `unk` instead of `open`:** `open` is a reserved keyword in AnTT (`open M use ...`), so the predicate parameter `ℕ → Bool` is named `unk` throughout `crates/ppu/specs/Unread.antt` (α-equivalent; identical types).
2. **`clear_read` for `reg_read_after` (with `clear_read_of_valid`):** `reg_read_after` calls `bg_begin_access p (access_wait m) m c`. For hardware-valid `Moment`s (`m.middles ≤ 2`), `access_wait m ≤ 6`, so `ltb 6 wait` is `false` and `bg_begin_access` never invokes `bg_store_in_last_dot` (proved in `clear_read_of_valid : m.middles ≤ 2 → clear_read unk p reg m c ≡ true`). However, for an unconstrained `Moment` with `m.middles ≥ 3` (concrete counterexample: `m` with `m.middles = 3`, `m.dots = 0`, `m.after_dot = 0`, `m.over = 0`, `m.holds = false` gives `access_wait m = 7 > 6`; on a rendering PPU with `ppudata_read_pending = 8`, `dot` odd, `reg = 7`, `access_lands p = false`, `loses_second m = false`, `bg_begin_access` executes `bg_store_in_last_dot`, which calls `cart_ppu_read` at `at` — and on VRC5 or M495, `cart_ppu_read` can read `ciram`). Therefore `near_read` takes `clear_read unk p reg m c ≡ true`, which collapses to `true` via `clear_read_of_valid` on every valid `Moment`.
3. **Additional congruence theorems for `crates/nes/specs/{MemoryMap,Lines,NesCycle,Dma}.antt`:** Following the post-rebase update, added `near_write_with_bus` (guarded by `clear_write`, which reduces to `true` for `$2004`) and unconditional theorems `near_reset`, `near_end_store`, `near_late_at`, `near_replaced`, `near_place`, and `near_second_read_waits`.

---

# Proof Run Notes (`crates/nes/specs/TwinsNear.antt`)

## Run 1 (`twins-near` on `c92f85b2`, 1/16)
- **Status:** Proved (exit 0)
- **Output:** `proved: every goal of proof/twins-near at 43572173b30deaf2579970696e52c4aff18f6e8a`
- **What changed:** None. Deleted `prove.log` after recording the result.
- **Notes:** Joined `Twins.antt` and `Unread.antt` without modifying either file. Proved `count_by_le_2`, `ppu_moment_middles_le_2`, and `clear_read_ppu_moment` so no `middles ≤ 2` hypothesis is asked for in `twins_near`. Proved `clear_cycle_example` and `clear_cycle_nonempty_example` showing `clear_cycle (λ _. true) example_nes ≡ true`.

---

# Proof Run Notes (`explore` in `crates/lift`)

## Run 1 (`explore` on `c92f85b2`, 1/40)
- **Status:** Refused (exit 1; 29 errors: 24 in `ExploreClear.antt`, 5 functions with open goals in `explore.rt`)
- **What was refused and why:**
  1. `ExploreClear.antt`:
     - `test-bit-of-and-pow-eq-zero` (line 111): `test_bit 0 k` did not compute to `false` without `zero-test_bit`.
     - `bit_and_pow_eq_self` (line 163): `test_bit x j && false` needed an `and-false` helper (and `zero-test_bit` in the `false` branch).
     - `supported_of_codec` (line 197): `cond c.reset_prev 1 0 ≡ 0` needed `{A = ℕ}` for numeral typing.
     - `mmc1-write-chr-len` (line 260): `mmc1_ppu_write_chr` calls `Addressing.write_chr` (`bit_and`, not `%`).
     - `safe-cart-ppu-read-state` (line 366): `(cart_ppu_read_state c a).vram` needed rewriting `c.board` via `hm` before `length c.vram` reduced.
     - `safe-cart-all-known` (line 909) & `safe-cart-single-screen` (line 961): **real spec bug caught!** `cart_arrangement` matches on `c.rom.header.mirroring` first, returning `Arrangement.FourScreen` (vertical fallback on `ciram`) whenever `mirroring ≡ FourScreen`, even if `length c.vram < 4096`. Thus `SingleScreenSafe` must require `c.rom.header.mirroring ≢ Mirroring.FourScreen` (and `safe-cart-all-known` should case-split `cart_arrangement` directly).
     - `clear-dot-of-rendering-off`, `tick-keeps-rendering-off`, `clear-dot-of-vblank`, `tick-keeps-vblank` (lines 1044, 1067, 1283, 1301): `ppu_begin_dot p` wraps `reg_tick_decay p`, which is stuck on `cond (eqb p.io_latch 0 || ...)` and needs a `begin-dot-keeps` lemma preserving `region/scanline/dot/rendering_active/mask_delay/ppudata_read_pending`.
     - `reg-write-keeps-rendering-off` / `reg-write-keeps-vblank` (lines 1120, 1123, 1124, 1370, 1371, 1374, 1376): `reg_write_{ctrl,mask,scroll,addr}` branch on `reg_locked` (and `reg_refresh_latch` loops via `refresh_age_steps`), needing explicit field-preservation lemmas.
     - `reg-read-keeps-rendering-off` / `reg-read-keeps-vblank` (lines 1136, 1137, 1388, 1389): underscore in `reg_store_late stored _ z.0` left unsolved metavariables, `reg_read` checks `eqb r 4 && u.memories_readable`, and `reg_read_{status,oam_data}` need field-preservation lemmas.
     - `clear-bus-no-2007` (line 1188): `cond_holds` was missing its `true true` branch value arguments.
     - `loop-vblank` (line 1347): `0 + k` did not compute to `k` without `zero-add`.
  2. `explore.rt`: 18 of 23 Layer-1 functions (including all 5 `clone_*` helpers and `is_supported_cpu`) proved automatically; the remaining 5 (`lowest_bit` ×7, `summarize_names` ×1, `check_start` ×1, `check_allowed_work` ×1, `check_clear_cycle` ×2) had 12 open goals because `ExploreProofs.antt` was not written yet.
- **What changed:**
  1. Added `c.rom.header.mirroring ≢ Mirroring.FourScreen` to `SingleScreenSafe` in `crates/lift/specs/Explore.antt` and guarded `single_screen_safe` in `crates/lift/src/explore.rt`.
  2. Fixed all 24 errors in `crates/lift/proofs/ExploreClear.antt`, adding `DecayKept` preservation lemmas for `ppu_begin_dot`, `reg_refresh_latch`, `reg_write_*`, and `reg_read_*`.
  3. Created `crates/lift/proofs/ExploreProofs.antt` proving all 12 open Layer-1 goals and registered it in `crates/lift/proofs/Lib.antt`.

## Run 2 (`explore` on `c92f85b2`, 2/40)
- **Status:** Refused (exit 1; only `ExploreClear.antt` had errors: 4 root causes)
- **What was refused and why:**
  1. `bit_7_of_others_zero` (line 144): `grind` needed `unfolding test_bit` under the signature.
  2. `SafeCart` helpers (lines 457–741): `cond_holds` with `_` placeholders for conditions/branches (and `SafeCart unk` applied directly where `.1` sat outside `cond`) left unresolved metavariables; also `bg_fetch_body`/`bg_unused_body`/`spr_fetch_body` call `bg_names_ale` (`bg_names_ale_body` unfoldable), and `reg_read_data_body`/`reg_write_data_body`/`reg_finish_body` had slightly different branching than assumed.
  3. `same-mmc1-regs-alike` (lines 837–838): pattern `(e, _)` on 7-tuple `SameMmc1Regs` needed `.0`.
  4. `safe-cart-all-known` (lines 948–952): `cond_holds ... _ _ _ omega omega` needed explicit branch expressions so `omega` saw concrete goals.
  - All `DecayKept`, `RenderingOff`, `InVBlank`, `WorkWriteAlways`, `single_screen_safe`, and non-dependent `ExploreProofs` goals checked cleanly.
- **What changed:**
  1. Added `unfolding test_bit` to `bit_7_of_others_zero`.
  2. Rewrote the `SafeCart` `clear-*` / `bg-*` / `spr-*` / `tick-*` / `ppu-finish` / `reg-*` helpers using explicit `elim_bool` with zero `_` metavariables, adding `bg-names-ale-safe`.
  3. Replaced `(e, _)` with `r` / `r.0` in `same-mmc1-regs-alike`.
  4. Passed explicit condition and branches to `cond_holds` in `safe-cart-all-known`.

## Run 3 (`explore` on `c92f85b2`, 3/40)
- **Status:** Refused (exit 1; only 4 sites left in `ExploreClear.antt`)
- **What was refused and why:**
  1. `tick-visible-safe` (line 608): `rw hr` on `p.rendering_active` rewrote inside `pixel_step p ...`, clashing with `let p1` bound outside `rw hr`.
  2. `tick-pre-render-safe` (line 638): rewriting `p0.rendering_active` inside `ppu_sprite_fetch_body` after `not p0.rendering_active` left an unreduced `cond true`.
  3. `access-safe-cart` (line 921): `write_4015_nes` (and `write_oam_dma_nes`, `write_4016_nes`, `write_apu_nes`, `write_open_bus_nes`) also apply `cart_snoop_vram` (and `write_4016_nes` calls `cart_out_write`).
  4. `decay-steps-keeps` (line 1294): implicit `{r q p : Ppu}` on `decay-kept-trans` could not be inferred because `DecayKept` only mentions 7 of `Ppu`'s fields.
  - All other lemmas in `ExploreClear.antt` (`bit_7_of_others_zero`, all `clear-*`, `bg-*`, `spr-*`, `ppu-finish-safe`, `reg-*`, `same-mmc1-regs-alike`, `safe-cart-all-known`), `Explore.antt`, `explore.rt` (now calling `cpu::monitor::supported` directly), `Invariants.antt`, and `ExploreProofs.antt` passed cleanly!
- **Spec note (`Explored` in `crates/lift/specs/Explore.antt`):** Added `(n.counters.vblanks < 2 ^ 64) × (n.ppu.vblanks < 2 ^ 64)` to `Explored` because `WellFormed n` does not bound these two `u64` fields (which are modeled as `ℕ` in AnTT and erased by `rest_near`):
  - Counterexample 1 (`n.counters.vblanks = 2 ^ 64`): on a mid-frame cycle with `dv = 0` where `n.ram[aim.cell] == aim.value` (later overwritten before the actual frame end so `explore` returns `true` for `aim.ticks = 1`), `nes_cycle_post` sets `z.counters.vblanks = (2 ^ 64 + 0) % 2 ^ 64 = 0 ≠ 2 ^ 64`, so `changed n z = true` on cycle 1 with `closed true meter = 1 < 2 = aim.ticks + 1`, violating `CallsFrom`.
  - Counterexample 2 (`n.ppu.vblanks = 2 ^ 65`): on a VBlank-start cycle (`starts = true`), `ppu_tick_blank` sets `ppu.vblanks = (2 ^ 65 + 1) % 2 ^ 64 = 1`, giving `dv = (1 + 2 ^ 64 - 2 ^ 65) % 2 ^ 64 = 0` (truncated `ℕ` subtraction), so `changed n z = false` while `start.nes` sees `changed = true` and stops after `aim.ticks = 1`, leaving `n` uncounted and free to hit `aim.value` on the following frame.
  - Both fields are `u64` on every Rattle `Nes`, so `< 2 ^ 64` holds for every hardware/Rattle console and preserves the statement's exact meaning.
- **What changed:**
  1. Factored `tick-picture-safe`, `tick-sprite-fetch-safe`, and `tick-prefetch-safe` using `cond_holds` with explicit terms, simplifying `tick-visible-safe` and `tick-pre-render-safe`.
  2. Added `mmc1-out-keeps` and applied `snoop` on all non-`CartSpace` arms of `access-safe-cart`.
  3. Made `r q p` explicit in `decay-kept-trans`, eliminated all `_` metavariables across `DecayKept`, `RenderingOff`, `InVBlank`, and `work_write_always_at_access`, and split `leb p.dot 260` in `tick-keeps-rendering-off`.

## Run 4 (`explore` on `c92f85b2`, 4/40)
- **Status:** Refused (exit 1; only 4 tiny spots left across `ExploreClear.antt` and `ExploreProofs.antt`)
- **What was refused and why:**
  1. `ExploreClear.antt:936` (`access-safe-cart`): left one `_` in `snoop _ addr (...)`.
  2. `ExploreClear.antt:1457, 1492` (`tick-keeps-rendering-off`): unfolding 7 PPU bodies at once caused `rw` to exceed 100,000 nodes; also `(ppu_tick p c v).0` wraps `advance_dot_ppu` around `ppu_tick_mask`, needing an `advance-dot-keeps-off` helper.
  3. `ExploreClear.antt:1732` (`tick-keeps-vblank`): `rw (nvis, npre, npost, qpd) qpd` had already rewritten the goal to `0 ≡ 0`, needing `refl`.
  4. `ExploreProofs.antt:127` (`explore-check_start-returns-clause-ok`): `let wf = (...)` needed its type annotation `: WellFormed nes`.
- **What changed:**
  1. Replaced `_` with the explicit `reg_write_after` cart expression in `access-safe-cart`.
  2. Split `tick-keeps-rendering-off` into single-unfolding helpers (`visible-d0-pd-off`, `picture-pd-off`, `sprite-fetch-pd-off`, `prefetch-pd-off`, `visible-pd-off`, `pre-render-pd-off`, `advance-dot-keeps-off`).
  3. Changed `qpd` to `refl` in `tick-keeps-vblank`.
  4. Added `: WellFormed nes` on `let wf` in `ExploreProofs.antt`.

## Run 5 (`explore` on `c92f85b2`, 5/40)
- **Status:** Refused (exit 1; only 7 errors left, all in `ExploreClear.antt`; `ExploreProofs.antt`, `Explore.antt`, `explore.rt`, `Invariants.antt` all passed!)
- **What was refused and why:**
  1. `clear_cycle_of_all_known` (line 1223): `_ _` in `mmc1_cpu_write_board m1 _ _` left unresolved metavariables.
  2. `clear_cycle_of_four_screen` (line 1233): `hf.0` had type `n.cart.rom.header.mirroring ≡ FourScreen`, needing `hrom : c.rom ≡ n.cart.rom` (and `length c.vram ≡ length n.cart.vram` from `mmc1-rom-dots`).
  3. `clear_cycle_of_single_screen` (line 1256): path over `record m1 { control = ... }` differed from `m` in untouched fields; `.control` only depends on `(control, shift, count, write_cooldown)`.
  4. `visible-d0-pd-off` (line 1444): `rw qra refl` expanded `bg_idle_ale` past 100,000 nodes.
  5. `picture-pd-off` (line 1459): `(cond b ...).0` needed a typed `let` or `{A = Ppu × Cart × Video}` inside `ap`.
  6. `tick-keeps-vblank` (line 1800): `rw` directly on `(ppu_tick p c v).0` expanded `ppu_line_body` past 100,000 nodes.
- **What changed:**
  1. Extended `SameMmc1WithRom`/`mmc1-rom-dots`/`clear_cycle_of_safe_cart` to also carry `length c.vram ≡ length n.cart.vram`, passed explicit `pins.addr`/`pins.«data»` in `clear_cycle_of_all_known` and `clear_cycle_of_four_screen`, and added `mmc1-next-control-ext` for `clear_cycle_of_single_screen`.
  2. Used `ap` with typed `let` in `visible-d0-pd-off` and `picture-pd-off`.
  3. Factored `advance-dot-keeps-vblank` (with zero `unfolding`) out of `tick-keeps-vblank`.

## Run 6 (`explore` on `c92f85b2`, 6/40)
- **Status:** Refused (exit 1; only 3 errors left, all in `ExploreClear.antt`)
- **What was refused and why:**
  1. `mmc1-next-control-ext` (line 1226): `.control` projected outside `cond` in `mmc1_cpu_write_board` stayed stuck on `record a { ... }` vs `record b { ... }`.
  2. `clear_cycle_of_rendering_off` (line 1690) and `clear_cycle_of_vblank` (line 1946): `rw w` on `pins.write` also rewrote inside `n1 = (run_ppu_spec n (access_at ... pins.write ...) ...).0`.
- **What changed:**
  1. Split the `cond`s of `mmc1_cpu_write_board` with `elim_bool` in `mmc1-next-control-ext`.
  2. Factored `access-keeps-rendering-off` and `access-keeps-vblank` with abstract `n1 : Nes` so `rw w` only rewrites `perform_bus_access_spec`.

## Run 7 (`explore` on `c92f85b2`, 7/40)
- **Status:** **PROVED (exit 0)** — Layer 1 complete!
- **Output:** `proved: every goal of proof/explore at 5fe0376d0043dbf8b722cb2632bd1cb9f9870d02`
- **What changed:** Proceeding to Layer 2 (one cycle of a way and one split): extended `Explore.antt` with `WayOk`, `TwinValid`, `StepSound`, `SplitSound`, `set_mask`, `unk_bits_byte`, `read_unk`; created `crates/lift/proofs/ExploreStep.antt`; added `is_beam_valid`, `check_vblanks`, `quiet_input`, `cpu_pins`, `split_ram_way`, `split_work_way`, `Step`, and `step_way` to `crates/lift/src/explore.rt`.

### Run 8 (`explore`, Layer 2 initial check, 10m58s, exit 1)
- Refused:
  1. `crates/lift/specs/Explore.antt`: `changed` was imported privately instead of `pub`, causing `specs.explore.changed` in `step_way`'s `done_ok`/`tick_ok` clauses to fail resolution.
  2. `crates/lift/proofs/ExploreStep.antt:429`: missing one closing `)` in `cpu-cycle-lines`.
  3. Unanswered obligations for newly added `split_ram_way` (2 goals), `split_work_way` (2 goals), and `step_way` split arms (2 goals). `is_beam_valid`, `check_vblanks`, `quiet_input`, `cpu_pins`, and updated `check_start` all proved on the first try.
- Changes: re-exported `changed` in `Explore.antt`, fixed the closing `)` in `ExploreStep.antt`, and proved the 6 goals (`split_ram_way` x2, `split_work_way` x2, `step_way` split arms x2) in `ExploreProofs.antt` and registered them in `crates/lift/proofs/Lib.antt`.

### Run 9 (`explore`, Layer 2 proofs, 11m06s, exit 1)
- Refused:
  1. `crates/lift/proofs/ExploreStep.antt`: 5 small errors (`update-dmc-ppu` `.ppu` inside `elim` motive; `vbl-step-beam-right`/`vbl-step-trans` untyped `let` wrapping `elim`; `changed-of-dv` missing `∙ omega` on `c + 0 ≡ c`; `after_work_set` `rw` expanding `cart_at_access`). `step_sound_of_cycle` itself passed with zero errors.
  2. `crates/lift/proofs/ExploreProofs.antt`: `split_ram_way`/`split_work_way` had inverted `sym` on `deref_mut.ensures.before`. Both `step_way` `split_ok` goals passed on the first try.
  3. Unanswered obligations: `step_way`'s `done_ok` and `tick_ok` goals (newly visible after re-exporting `changed`).
- Changes: fixed all 5 small errors in `ExploreStep.antt` (plus added `after_ram_keep`/`after_ram_set`), simplified `deref_mut` paths in `split_ram_way`/`split_work_way` with `grind_qf only`, and proved `explore-step_way-returns-clause-done_ok` and `explore-step_way-returns-clause-tick_ok` in `ExploreProofs.antt` and registered them in `crates/lift/proofs/Lib.antt`.

### Run 10 (`explore`, Layer 2 complete check, 11m33s, exit 1)
- Refused (only 2 errors in `ExploreStep.antt`; all 4 `split_*_way` and all `ExploreProofs` items checked up to `step_sound_of_cycle` passed):
  1. `ExploreStep.antt:662`: untyped `λ x.` in `subst (λ x. x.1 < lines_for x.0)` inside `vbl-step-beam-right`.
  2. `ExploreStep.antt:806`: `r5-ppu-of` needed `unfolding r5-ppu-of` on `body-ppu-eq-r5`.
- Changes: annotated `λ (x : Region × ℕ).` in `vbl-step-beam-right` and `step_sound_of_cycle`, added `unfolding r5-ppu-of` to `body-ppu-eq-r5` and `body-vbl-step`, and inlined `elim s_fin.3` into the return tuple of `body-vbl-step`.

### Run 11 (`explore`, Layer 2 complete, 14m02s, exit 0)
- Result: `proved: every goal of proof/explore at 444dfb9c41b1ed572eb45fce84af3189f88a0fcc` (exit 0).
- **Layer 2 (`split_ram_way`, `split_work_way`, `step_way`, `ExploreStep.antt`, and all Layer 1+2 goals) is 100% proved.**
- Next: Layer 3 (`CellDiffers`, `SafeWay`, `WayInv`, `StackInv`, `AllSafe`, `way_weight`, `stack_weight` in `Explore.antt`; `ExploreWay.antt`; `check_frame_end` and `run_way` in `explore.rt`; loop invariants in `Invariants.antt`).

### Run 12 (`explore`, Layer 3 initial check, 11m32s, exit 1)
- Refused:
  1. `crates/lift/proofs/ExploreWay.antt`: 4 small typos (`tt` built in, `runraw_ticks` 5-tuple projections `.2`/`.3`/`.4` instead of `.2.0`/`.2.1`/`.2.2`, `aim_ticks + 1 - 0 ≡ aim_ticks + 1` needs `subst`, `stack_weight_app [] ys` needs `omega` not `refl`).
  2. Unanswered obligations: `check_frame_end` (4 goals) and `run_way` (3 goals; `loop-cur-smaller` was discharged automatically by `auto`). `Explore.antt` and `Invariants.antt` passed with zero errors.
- Changes: fixed the 4 typos in `ExploreWay.antt`, proved all 7 goals of `check_frame_end` and `run_way` in `ExploreProofs.antt`, and registered them in `crates/lift/proofs/Lib.antt`.

### Run 13 (`explore`, Layer 3 complete check, 11m02s, exit 1)
- Refused:
  - `crates/lift/proofs/ExploreProofs.antt`: the previous `edit_file` target matched both `done_ok` and `tick_ok`, duplicating the 7 Layer 3 proofs (7 "already declared in this block" errors). Zero other errors anywhere in `ExploreWay.antt` or `ExploreProofs.antt`!
- Changes: removed the duplicate block between `explore-step_way-returns-clause-done_ok` and `explore-step_way-returns-clause-tick_ok`.

### Run 14 (`explore`, Layer 3 complete, 13m36s, exit 0)
- Result: `proved: every goal of proof/explore at c053e961c20da5b2bbffcdae56fc278d481c414a` (exit 0).
- **Layer 3 (`ExploreWay.antt`, `check_frame_end`, `run_way`, and all Layer 1+2+3 goals) is 100% proved.**
- Next: Layer 4 (`pub fn explore` in `crates/lift/src/explore.rt` and `explore-explore` loop invariant/measure in `crates/lift/proofs/Invariants.antt`).

### Run 15 (`explore`, Layer 4 initial check, 12m05s, exit 1)
- Refused:
  - Unanswered obligations for `explore` (5 goals: `run_way-requires-clause-ok`, `run_way-requires-clause-summary`, `run_way-requires-clause-ticks_le`, `loop-stack-preserved`, `loop-stack-smaller`). `loop-stack-init` and both `returns-*-clause-explored` goals were discharged automatically by `auto`!
- Changes: proved all 5 goals of `explore` in `ExploreProofs.antt` and registered them in `crates/lift/proofs/Lib.antt`.

### Run 16 (`explore`, Layer 4 complete check, 18s, exit 1 — transient push timeout)
- Failed during snapshot push with `error: RPC failed; HTTP 408 curl 22` before reaching the hosted job.
- Retrying unchanged as Run 17.

### Run 17 (`explore`, Layer 4 complete, 11m57s, exit 0)
- Result: `proved: every goal of proof/explore at 52661355747770f6b38b2b4a6327c36deecfbcb5` (exit 0).
- **Layer 4 (`pub fn explore` and all Layer 1+2+3+4 goals) is 100% proved.**
- Next: Layer 5 (`crates/lift/proofs/ExploreCalls.antt` proving equivalence of `CallsBound` and `FlatBound.CallsFrom` and exporting `pub explored`).
