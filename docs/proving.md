# Proving ratnes

This guide covers how totality and functional contracts are proved in this repository, what the
checked build enforces, the patterns that cleared the first five proved crates, the traps to
avoid, and what changes when you edit a proved crate. Read [design.md](design.md) first for how
the machine is structured.

## What is proved and how it is checked

In Rattle's Rust dialect (`#![dialect(Rust)]`), checked `+`, `-`, `*`, `<<`, `>>`, indexing and
slicing abort on overflow or a bad index. Putting `#[total]` on a function — or `#![total]` at a
crate's root — obligates the compiler to prove that the function does not panic, terminates if no
thread is starved, and performs no IO. `#[partial]` opts a single function out of `#![total]`
(for example while a dependency is not proved yet). `wrapping_add`, `wrapping_sub`, masks and
`as` casts never abort.

A crate's proofs live in `proofs/` next to `src/`. Bazel's `rattle_library` and `rattle_binary`
rules pick up that folder automatically; no `BUILD.bazel` edit is needed.

Current status in this repository (all ten machine crates are proved `#![total]` with zero
`#[partial]` and zero axioms; see [properties.md](properties.md) for full function and
specification counts):

| Crate / tool | Root mark | `#[partial]` | Proof files |
|---|---|---|---|
| `crates/apu` | `#![total]` | 0 | `proofs/Lib.antt`, `StateCodec.antt`, `Observability.antt`, … |
| `crates/cart` | `#![total]` | 0 | `proofs/Lib.antt`, `Invariants.antt`, `StateCodec.antt`, `Theorems.antt`, … |
| `crates/cpu` | `#![total]` | 0 | `proofs/Lib.antt`, `Flags.antt`, `StateCodec.antt`, `Cycles.antt`, … |
| `crates/movie` | `#![total]` | 0 | `proofs/Lib.antt`, `Invariants.antt`, `Time.antt`, `Rnm.antt`, `Fm2.antt`, … |
| `crates/ppu` | `#![total]` | 0 | `proofs/Lib.antt`, `Invariants.antt`, `StateCodec.antt`, `Theorems.antt`, … |
| `crates/nes` | `#![total]` | 0 | `proofs/Lib.antt`, `Invariants.antt`, `Theorems.antt`, … |
| `crates/quick` | `#![total]` | 0 | `proofs/Lib.antt`, `Invariants.antt`, `Dots.antt`, `Lines.antt`, `Clocks.antt`, `Draw.antt`, `Run.antt`, … |
| `crates/search` | `#![total]` | 0 | `proofs/Lib.antt`, `Invariants.antt`, `TableFunctional.antt`, … |
| `crates/exact` | `#![total]` | 0 | `proofs/Lib.antt`, `Invariants.antt`, `Direct.antt`, … |
| `crates/lift` | `#![total]` | 0 | `proofs/Lib.antt`, `R1Console.antt`, `CertCheckProofs.antt`, `TypedJoint.antt`, … |
| `tools/{ppucheck,statecheck,liftcheck,…}` | checked in CI | 0 | `proofs/Lib.antt` |

The `tools/builder.sh dev` and `tools/builder.sh test` commands check **no** proof. Proofs are
checked by the hosted GitHub Actions workflow in [`.github/workflows/check.yml`](../.github/workflows/check.yml),
which builds `//:ratnes`, `//tools/cpucheck`, `//tools/cartcheck`, `//tools/ppucheck`,
`//tools/apucheck`, `//tools/statecheck`, and `//tools/liftcheck` with `--keep_going`.

To run it on your working tree without touching your branch:

```sh
tools/prove.sh NAME          # pushes to proof/NAME; stops after the proof build (~4–14 min)
tools/prove.sh --test NAME   # pushes to try/NAME; proofs plus full test suite (~11 min more)
```

The time depends on what you changed. A run of `main` proves everything and publishes each crate's
results; a run of another branch takes those of every crate whose own files, and those of the crates
below it, are the same as on `main` ([`tools/proof_cache.py`](../tools/proof_cache.py)). So an edit of
`crates/lift` leaves only `lift` and the programs to prove, and an edit of `crates/cart` also `ppu`,
`nes`, `exact` and `lift`. The log's step "Take the proof results that main published" lists what was
taken. After a change to the pinned tools or to `check.yml` nothing is, until `main` has run with it.

`NAME` is lowercase letters, digits and dashes. The script snapshots tracked and untracked
(non-ignored) files into a detached commit, rejects binary files, ROM extensions (`.nes`, `.fds`,
`.unf`, `.unif`, `.zip`, `.7z`, `.fm2`, `.sav`, `.bin`), files over 400 kB, and lines matching
`~/.config/ratnes/private-patterns` (or `$RATNES_PRIVATE_PATTERNS`), pushes, and waits for the
run.

The script prints only the last `${RATNES_PROVE_LINES:-300}` lines of the failing step. Set
`RATNES_PROVE_LINES=2000` (or inspect the full log with `gh run view "$id" --log-failed`) when
multiple modules fail so early errors are not truncated.

Run `tools/builder.sh dev` first when the shared builder lock is free to catch syntax and type
errors in seconds; when the lock is busy it has taken 4–7 minutes in practice, while
`tools/prove.sh` runs independently on GitHub Actions (batch changes rather than running one proof
per edit, and never run two `tools/prove.sh` calls for the same `NAME` at once).

### Trying a proof while you write it

```sh
tools/builder.sh trial lift                                # one crate, all its proofs
tools/builder.sh trial lift --only batch-owner --no-callees   # one function
```

`trial` runs the prover on one crate and keeps its caches on the builder, so only what an edit
touches is proved again. On `crates/lift` the first run took 73 seconds, a run after an edit 14
to 34, and one function 6; the hosted job takes several minutes for any edit. Names for `--only`
are written as the compiler prints them, `batch-owner` and not `batch::owner`.

A trial is **not** a verdict. It trusts its caches, does not link or check the theorem of the
whole program, and does not look at the crates that use this one. Finish with `tools/prove.sh`.

### Reading a failure

When a goal fails, the compiler prints the local context (`this-call`, `args`, `target`,
`wide_words`, `ranges`, branch records for `match`/`if`, call results), the goal itself, and a
copyable template for `proofs/`. Shortened example from the pilot output (`pilot-goal.txt` in
the proof reports; before `board-ciram_index` was proved):

```text
error: `board-ciram_index` has goals that its tactic doesn't prove
  --> crates/cart/src/board.rt:97:1
   |
97 | pub fn ciram_index(arrangement: Arrangement, addr: u16) -> usize
   | ^
      args : { arrangement : board-Arrangement-Value; addr : ℕ; }
      offset : { result : ℕ; is : offset.result ≡ bit_and args.addr 4095; range : offset.result < (address_space target); }
      match-arrangement : { value : ℕ; branch :
      | inl way
        in-Horizontal : { is : args.arrangement ≡ board-Arrangement-make-Horizontal; }
        value-is : match-arrangement.value ≡ bit_or (bit_and (offset.result / (2 ^ 1)) 1024) (bit_and offset.result 1023)
      | inr (inl way) ...
      }
    goal returns-clause-inside, line 107 : ⟦result < 2048⟧ where result = match-arrangement.value
    if a goal is false, fix the code, its contract or an invariant
    otherwise answer each goal in proofs/, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod proofs ⦃this_target : ThisTarget⦄ where
      from Rattle.cart.crate.needs use board-ciram_index-returns-clause-inside-goal
      pub board-ciram_index-returns-clause-inside {𝓁} : board-ciram_index-returns-clause-inside-goal {𝓁}
      board-ciram_index-returns-clause-inside known = grind_qf
```

How to read this:

- The goal name gives the declaration name (`board-ciram_index-returns-clause-inside-goal`) and
  the definition name to export (`board-ciram_index-returns-clause-inside`).
- `known` is a record holding every field printed above (`known.args`, `known.offset`,
  `known.match-arrangement.branch`, `known.ranges`, `known.requires`, etc.).
- Check first whether the goal is actually **true**. A false goal means a bug in the code, a
  too-strong contract, or a missing/non-inductive invariant.
- If a callee is not total, the compiler instead emits `*-ends` and `*-allowed` goals (taken from
  the `crates/ppu` report, before `crates/cart` was proved):

```text
    goal ppu_read-val-ends, line 104 : (background-bus_read-total_if this-call args.ppu args.addr args.cart) → (impl-Cart-ppu_read-total_if this-call args.cart eff_addr.result { now = args.ppu.old.ciram; })
    goal ppu_read-val-allowed, line 104 : (impl-Cart-ppu_read-panics_only_if this-call args.cart eff_addr.result { now = args.ppu.old.ciram; }) → (background-bus_read-panics_only_if this-call args.ppu args.addr args.cart)
    the contract of `ppu_read` lets it run forever or panic
      so goal ppu_read-val-ends and 1 more like it are false, unless that code is never reached
    to let `bus_read` do that too, mark it `#[partial]`, which cancels `#![total]`
```

Note that `grind_qf` in the template is a placeholder: it does **not** include `auto`'s lemmas.
See [Traps](#traps).

## The recipe

### 1. Start with `proofs/Lib.antt` and `#![total]`

Every proved crate starts with a `proofs/Lib.antt` containing:

```antt
pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic
```

(That is the entire contents of `crates/apu/proofs/Lib.antt`, `crates/nes/proofs/Lib.antt`,
`tools/ppucheck/proofs/Lib.antt` and `tools/statecheck/proofs/Lib.antt`.)

Add `#![total]` at the crate root (`src/lib.rt`), run `tools/prove.sh NAME`, and read all open
goals together before editing.

### 2. What goes through with no manual proof

With `auto` as `default_tactic`, all of the following passed with zero AnTT lemmas in the five
proved crates:

- Loop-free arithmetic with masks, shifts, `wrapping_add`/`wrapping_sub`/`wrapping_mul`,
  `checked_add`, `saturating_add`, `rotate_left`/`rotate_right`, and plain `match` dispatches.
- Array/table lookups guarded by masks (`& 0x07`, `& 0x0F`, `& 0x1F`), `u8 as usize`, or struct
  invariants (e.g. `DUTY_TABLE` in `crates/apu/src/pulse.rt` with `duty ≤ 3`, `duty_pos ≤ 7`, and
  `[u8; 256]` opcode tables in `crates/cpu/src/decode.rt` with `ensures { result ≤ 34 }` /
  `ensures { result ≤ 75 }`).
- `is_empty()`-guarded indexing and `% len` (e.g. `bank_offset` in `crates/cart/src/board.rt`).
- `to_le_bytes`/`from_le_bytes`/`from_be_bytes`/`to_be_bytes`, `Vec::push`, `extend_from_slice`,
  `to_vec`, `String::push`/`push_str`, `core::str::from_utf8`, `String::from_utf8`, and
  `format!` (total when formatting succeeds).
- `for` loops over bounded ranges or slices/bytes (`Cart::new`'s `for i in 0..rom.trainer.len()`
  and `movie::parse_u64`'s `for byte in text.bytes()` needed no `Invariants.antt` entry).
- Simple `ensures` bounds derived directly from masks or callee `ensures` (e.g.
  `crates/ppu/src/palette.rt`'s `result < 32` / `result < 64`, `crates/apu/src/lib.rt`'s
  `Apu::levels` field bounds, and `Apu::read_status`'s `ensures { bit_and result 32 ≡ 0 }`).
- Savestate encoders (`state::save` / `state::key`).

### 3. Struct invariants (`ghost` fields)

When a field is always in range because of how the type is constructed and updated, express that
as a `ghost` field rather than adding `requires` on every function that uses the type. The
`InvalidValue` checks in `state.rt` are the first place to look.

Examples from the codebase:

- `crates/apu/src/`: bounds on `Envelope`, `Sweep`, `Pulse`, `Triangle`, `Noise`, `Dmc`, and
  `FrameCounter::pending_delay` (e.g. `pub ghost pending_delay_bound: { pending_delay ≤ 4 }` in
  `crates/apu/src/frame.rt:40`).
- `crates/cart/src/board/mmc1.rt:35`: `ghost count_ok: { count ≤ 4 }` proves `self.count += 1`
  cannot overflow.
- `crates/cpu/src/lib.rt:72-79`: private `struct Seq` holding `mode`, `op`, `step` with
  `valid_mode`, `valid_op`, `valid_step` (`step ≤ 7`, not `6` — `izx_rmw` and `izy_rmw` run an
  8th cycle at `step == 7`).
- `crates/movie/src/md5.rt:34` and `sha256.rt:26`: `ghost buf_ok: { buf_len < 64 }`.
- `crates/movie/src/time.rt:32`:
  `ghost valid: { (rem_den > 0) × (rem_num < rem_den) × (nat_gcd rem_num rem_den ≡ 1) }`,
  importing `ghost { from native.Gcd use gcd as nat_gcd };` at line 10.
- `crates/ppu/src/lib.rt:150-157`, `background.rt:25`, `sprites.rt:50-51`, `timing.rt:25-27`:
  bounds on `scanline`, `dot`, `v`, `t`, `fine_x`, delays, `latch_at`, `oam2_addr`,
  `eval_copy_step`, and `RegionTiming`.

**When a bound is *not* inductive — do not add it:**

- `FrameCounter::cycle <= 41566` (`crates/apu/src/state.rt:371`): `load_frame` accepts any
  `cycle <= 41566` regardless of `pal` and `five_step`, whereas `FrameCounter::clock` resets
  `cycle` at `29830` / `37282` / `33254` / `41566` (`crates/apu/src/frame.rt:158,170,209,221`).
  Starting at `cycle = 41566` with `pal = false, five_step = false` steps to `41567`, so the
  bound is not preserved by `clock()` without tightening `load_frame`.
- `Rom` non-empty PRG (`0 < length prg`): `crates/nes/src/state.rt:517` constructs a `stub_rom`
  with empty `prg` and `chr`. `crates/cart` kept `is_empty()` checks instead so public `Cart`
  methods need no precondition.
- Cross-struct invariants (like `noise.pal ≡ pal`): because callers do not see callee bodies,
  stating `a.x ≡ b.y` on a parent struct forces every `&mut self` method on the child struct to
  carry `ensures { self.new.x ≡ self.old.x }`. Skip them unless totality needs them.

**Check invariant timing at calls and early returns:**

Rattle checks struct invariants at every `&mut self` call and on return (including `Err`
returns). Three small behaviour-preserving rewrites solved this:

- In `crates/movie/src/md5.rt:62,97` (and `sha256.rt`), set `self.buf_len = 0;` **before**
  calling `self.compress(&block);` so `buf_ok` (`buf_len < 64`) holds at the call boundary.
- In `crates/ppu/src/state.rt:324-375` (`load_regs_and_flags`), decode and validate into locals
  before writing to `ppu.*` so an early `Err` never leaves `ppu` invalid.
- In `crates/ppu/src/timing.rt:123-147` (`advance_dot`), compute `next_dot` and `next_line` in
  locals before mutating `ppu` so `finish_frame` is never called with `scanline == lines_per_frame`.

If a `pub struct` has a `ghost` invariant and external callers mutate its public fields directly,
either move invariants on private fields into a private inner struct (as `crates/cpu` did with
`Seq`), provide setters, or give those callers a `proofs/Lib.antt` (as `tools/ppucheck` and
`tools/statecheck` have).

### 4. The position-in-buffer contract for decoders

Keep `pub fn load` free of `requires` (it starts at `let mut pos = 0;`). On private `get_*` and
`load_*` helpers in `state.rt`, add the position-in-buffer contract, and check remaining space
with subtraction (`data.len() - *pos < k`) rather than addition (`*pos + k > data.len()`).

From `crates/cart/src/state.rt:58-68`:

```rust
fn get_u32(data: &[u8], pos: &mut usize) -> Result<u32, CartStateError>
    requires in_bounds { pos.old ≤ length data.now }
    ensures keeps_bounds { pos.new ≤ length data.now }
{
    if data.len() - *pos < 4 {
        return Err(CartStateError::Truncated);
    }
    let v = u32::from_le_bytes([data[*pos], data[*pos + 1], data[*pos + 2], data[*pos + 3]]);
    *pos += 4;
    Ok(v)
}
```

The same pair appears (unnamed) on the private `get_*` and `load_*` helpers in
`crates/apu/src/state.rt`, `crates/cpu/src/state.rt` and `crates/ppu/src/state.rt`.

For string parsers (`crates/movie/src/fm2.rt`, `rnm.rt`, `lib.rt`), avoid manual byte-index
`&s[a..b]` slicing, which desugars to a UTF-8 boundary check. Use `split_once`, `strip_prefix`
and `strip_suffix`; their contracts expose exact length relations that prove loop measures
directly (e.g. `split_lines` in `crates/movie/src/lib.rt:363-370`).

### 5. Loops (`proofs/Invariants.antt`)

Every `while` loop needs an invariant (`loop-VAR`) and, for totality, a decreasing natural-number
measure (`loop-VAR-measure`) in `proofs/Invariants.antt`. The compiler prints the exact
`FN-given` record type on the first failure; copy the field names and types from there (note that
`&mut` bindings are `MutValue T` in invariants, so you write `now.pos.old`, while measures may see
the plain value).

Full file from [`crates/cart/proofs/Invariants.antt`](../crates/cart/proofs/Invariants.antt):

```antt
from RattleGenerated.Prelude use ThisTarget
mod invariants ⦃this_target : ThisTarget⦄ where

from Prim.Native.Nat use ◌+◌, ◌-◌, ◌≤◌
from Rattle.cart.crate.given use state-load_mmc3-given
from native.List use length

abbrev pub state-load_mmc3 {𝓁} : state-load_mmc3-given {𝓁, _}
state-load_mmc3 = record {
  loop-i = λ now. (now.i ≤ 8) × (now.pos.old + 8 ≤ length now.data.now);
  loop-i-measure = λ now. 8 - now.i;
}
```

Line by line:

- Lines 1–2: required header binding `this_target` for the target-parameterized `invariants`
  module.
- Lines 4–6: explicit imports for every operator and helper used in the invariants (`◌+◌`, `◌-◌`,
  `◌≤◌`, `length`), plus the compiler-generated `state-load_mmc3-given` record type.
- Line 8: `abbrev pub` matching the mangled function name (`state::load_mmc3` → `state-load_mmc3`).
  `abbrev` lets the checker unfold the definition when checking the function.
- Line 10: `loop-i` holds before, across and after the `while i < 8` loop in
  `crates/cart/src/state.rt:166-174`. `now.i ≤ 8` bounds `regs[i]`;
  `now.pos.old + 8 ≤ length now.data.now` carries the slice-length check from line 166
  (`if data.len() - *pos < 8`) into the loop body so `data[*pos + i]` is safe.
- Line 11: `loop-i-measure` is `8 - now.i`, which stays in `ℕ` because `now.i ≤ 8` and strictly
  decreases on `i += 1`.

A loop keeps **only** what its invariant states. If a function has an `ensures` clause about an
unchanged field and also contains a loop, carry that equality inside `loop-VAR` — for example,
`crates/ppu/proofs/Invariants.antt:52-53`:

```antt
  loop-i = λ now. (now.i ≤ 8) × (now.src_base ≤ 248) × (now.dst_base ≤ 248) × (now.src_row < 32) × (now.dst_row < 32) × (now.ppu.old.scanline ≡ now.args.ppu.old.scanline);
  loop-i-measure = λ now. 8 - now.i;
```

For multi-phase loops (like `Md5::update` in `crates/movie/proofs/Invariants.antt:95-105`), a
disjunction such as `(now.self.old.buf_len ≡ 0) ⊎ (now.pos ≡ now.len)` separates the full-block
loop from the tail loop cleanly.

### 6. Answering a goal by hand (`proofs/Lib.antt`)

When `auto` cannot discharge a goal, write a function in `proofs/Lib.antt` with the signature
from the compiler message. Example from
[`crates/cart/proofs/Lib.antt:14-42`](../crates/cart/proofs/Lib.antt#L14-L42) for
`board::ciram_index` (`ensures inside { result < 2048 }`):

```antt
pub board-ciram_index-returns-clause-inside {𝓁} : board-ciram_index-returns-clause-inside-goal {𝓁}
board-ciram_index-returns-clause-inside known =
    elim known.match-arrangement.branch [
        inl way ↦
            omega (
                way.value-is,
                bit_or-lt-two-pow 11
                    (bit_and (known.offset.result / (2 ^ 1)) 1024)
                    (bit_and known.offset.result 1023)
                    (omega (bit_and-le_right (known.offset.result / (2 ^ 1)) 1024))
                    (omega (bit_and-le_right known.offset.result 1023))
            )
        | inr (inl way) ↦
            omega (way.value-is, bit_and-le_right known.offset.result 2047)
        | inr (inr (inl way)) ↦
            omega (way.value-is, bit_and-le_right known.offset.result 1023)
        | inr (inr (inr (inl way))) ↦
            omega (
                way.value-is,
                bit_or-lt-two-pow 11
                    1024
                    (bit_and known.offset.result 1023)
                    omega
                    (omega (bit_and-le_right known.offset.result 1023))
            )
        | inr (inr (inr (inr way))) ↦
            omega (way.value-is, bit_and-le_right known.offset.result 2047)
    ]
```

What this does:

- `elim known.match-arrangement.branch [...]` splits the 5-arm `match` on `Arrangement` into its
  nested sum (`inl`, `inr (inl ...)`, …, `inr (inr (inr (inr ...)))`). Each `way` carries
  `way.value-is`, the equation for `match-arrangement.value` in that arm.
- The `Vertical`, `SingleLower` and `FourScreen` arms are pure masks, so `bit_and-le_right` plus
  `omega` closes `< 2048`.
- The `Horizontal` and `SingleUpper` arms combine two parts with `bit_or`. `bit_or-lt-two-pow 11`
  proves `bit_or a b < 2 ^ 11` (i.e. `2048`) once each operand is shown `< 2 ^ 11` via
  `bit_and-le_right` (or `omega` for the literal `1024`).

For non-linear product bounds (such as `units * unit < 2 ^ 64` in
`ines-nes2_rom_size-mul-else-msb-eq15-allowed` at
[`crates/cart/proofs/Lib.antt:44-62`](../crates/cart/proofs/Lib.antt#L44-L62)), bind intermediate
inequalities with typed `let`s and combine `mod-le`, `bit_or-lt-two-pow`, `mul-le-mul_left` and
`mul-le-mul_right`, then finish with `absurd (omega (overflow, prod_le, known.wide_words.address_space))`.

For exact bitwise identities (preserving `(p & 0x30) == 0x20` or resetting command bits), factor
the operation into a small helper so you prove the lemma once rather than at every call site.
Two patterns appear in the repo:

- Separate plain AnTT module with `eq_of_test_bit-eq` and `simp digit_laws`
  ([`crates/cpu/proofs/Flags.antt`](../crates/cpu/proofs/Flags.antt)).
- Equational proofs inside `proofs/Lib.antt` using `bit_and_assoc`,
  `bit_and-bit_or_distrib_right`, `bit_and-zero`, `bit_or-zero`, `zero-bit_or`
  ([`crates/movie/proofs/Lib.antt`](../crates/movie/proofs/Lib.antt)).

### 7. Tactics and library lemmas that worked

| Tactic / lemma | What it is for |
|---|---|
| `auto` (`Rattle.core.specs.Lemmas.Auto`) | Default tactic. Closes masked indexing, wrapping arithmetic, `is_empty()` checks, and simple bounds without hand proofs. |
| `omega` | Linear arithmetic over `ℕ`, combining equalities and inequalities passed as arguments (e.g. `omega (way.value-is, bit_and-le_right ...)`). |
| `grind` / `grind_qf` | Equality/congruence and branch/boolean reasoning with an explicit ruleset or facts (`grind mask_laws`, `grind_qf goal-p`). Does **not** load `auto`. |
| `simp digit_laws` | Rewrites `test_bit` over bitwise operators and `2 ^ k` (used in `crates/cpu/proofs/Flags.antt`). |
| `elim` | Case-splits `match` or `if` branch sums (`inl` / `inr`). |
| `subst`, `sym`, `ap`, `∙` | Path equality rewriting and chaining (`p ∙ q` composes equalities). |
| `ruleset NAME = (...)` | Bundles extra lemmas for `grind`, or scopes them to one module via `pub ruleset MOD-default_tactic = (auto, ...)` (see `time-default_tactic` in `crates/movie/proofs/Lib.antt:17-18`). |
| `native.Bits` | `bit_and-le_right`, `bit_or-lt-two-pow`, `bit_and_assoc`, `bit_and-bit_or_distrib_right`, `bit_and-zero`, `bit_or-zero`, `zero-bit_or`, `bit_not_of_lt`, `eq_of_test_bit-eq`, `digit_laws`, `test_bit-bit_and`, `zero-test_bit`. |
| `native.Nat` | `mod-le`, `mul-le-mul_left`, `mul-le-mul_right`, `div-lt_iff_lt-mul`, `div-mul_cancel`, `dvd-mod_iff`, `dvd_antisymm`, `pos_of_dvd_of_pos`, `mul_assoc`, `mul_comm`. |
| `native.Gcd` | `gcd`, `dvd-gcd`, `gcd-dvd_left`, `gcd-dvd_right`, `Coprime-div-gcd`, `Coprime-iff_gcd-eq-one` (see `crates/movie/proofs/Time.antt`). |

## Traps

- **Missing `pub` on `default_tactic`.**
  *Symptom:* every function in the crate reports open goals (46 spurious errors in `cart`).
  *Fix:* write `pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic` in
  `proofs/Lib.antt`.

- **`grind_qf` does not load `auto`.**
  *Symptom:* copying the compiler's template literally fails with a counterexample such as
  `bit_or ... = 2048`.
  *Fix:* pass the needed lemmas explicitly (`bit_and-le_right`, `bit_or-lt-two-pow`, etc.) to
  `omega` or `grind`.

- **Named vs. unnamed `requires` / `ensures`.**
  *Symptom:* `known.requires` is a record instead of a proof, or a hand-written proof name does
  not match the goal.
  *Fix:* a named `requires small_unit { ... }` is `known.requires.small_unit` and a named
  `ensures inside { ... }` produces `FN-returns-clause-inside-goal`. Unnamed clauses use
  `known.requires` and `FN-returns-goal`.

- **Missing imports in `proofs/Invariants.antt`.**
  *Symptom:* `+ is not in scope`, `-`, `≤`, or `⊤` rejected in `Invariants.antt`, hiding the
  rest of the function's goals until the next run.
  *Fix:* import `◌+◌`, `◌-◌`, `◌≤◌` from `Prim.Native.Nat`, `length` from `native.List`, `⊤`
  from `RattleGenerated.Prelude`, `◌⊎◌` from `std.Logic`, and `◌≡◌` from `std.Path` as used.

- **Missing `Invariants.antt` entry dumps every goal in the function.**
  *Symptom:* a looping function reports trivial errors (such as `3 < 8`) alongside the missing
  invariant prompt.
  *Fix:* `default_tactic` does not run on a function until its `Invariants.antt` entry exists.
  Supply the loop invariant and measure first; most other errors disappear.

- **Untyped `let` with a tactic RHS or `elim`.**
  *Symptom:* `` `omega` can only be checked against a known type, and nothing at this position supplies one ``,
  or a synthesis error on `let x = elim ...`.
  *Fix:* annotate the `let` binding (`let units_le : known.units.result ≤ 65536 = omega units_lt in`).
  Likewise, do not pass `(omega ...)` inline to a lemma whose implicit bounds are not yet
  determined; hoist it into a typed `let`.

- **Type ascriptions inside AnTT expressions.**
  *Symptom:* `(48 : ℕ)` fails to elaborate in a proof term.
  *Fix:* drop the ascription and write `48`; the expected type supplies it.

- **Untyped `let mut i = 0;` in a loop.**
  *Symptom:* `expected type ℕ, but this has type ℤ` in `Invariants.antt` when `i` is not used as
  an array index.
  *Fix:* write `let mut i = 0usize;` (as in `crates/ppu/src/sprites.rt:367`).

- **Logical operators in contracts and invariants.**
  *Symptom:* `&&` fails to typecheck in `{ ... }` clauses.
  *Fix:* use `×` for conjunction, `⊎` for disjunction, `→` for implication, `≡` for equality, and
  `⊤` for truth. (`&&` is for `Bool`.)

- **Decimal vs. `2 ^ k` in `bit_or-lt-two-pow` and `simp`.**
  *Symptom:* `auto` does not prove `bit_or ... < 16384`, or `simp digit_laws` ignores `/ 16` or
  `& 0xf`.
  *Fix:* `bit_or-lt-two-pow` and `simp digit_laws` match `2 ^ k` explicitly. Supply
  `bit_or-lt-two-pow 14 ...` directly (or `omega` to bridge `16384` and `2 ^ 14`).

- **Stale `known.if-on.*` field vs. `known.args.*.new.*`.**
  *Symptom:* after `elim` over an `if` branch, the proved equality mentions `known.if-on.cpu-p`
  rather than `known.args.cpu.new.p` (`crates/cpu/proofs/Lib.antt:24-33`).
  *Fix:* close the return goal with `grind_qf goal-p` (with a typed `let` binding).

- **Truncated `tools/prove.sh` logs.**
  *Symptom:* only the last Bazel target's errors show up.
  *Fix:* run with `RATNES_PROVE_LINES=2000`, or read the full log with
  `gh run view "$id" --log-failed`.

- **Host tools / external crates writing public fields of a struct with `ghost` invariants.**
  *Symptom:* `//tools/ppucheck` or `//tools/statecheck` fails with `invariant_of-ppu` errors even
  though the library crate itself passes.
  *Fix:* give the tool a `proofs/Lib.antt` setting `default_tactic = auto` (done for
  `tools/ppucheck` and `tools/statecheck` in commit `c6f1d06`), add setters on the struct, or put
  invariants on private fields inside a private inner struct (as `crates/cpu` did with `Seq`).

- **Mutating before validating, or calling a `&mut self` method before restoring an invariant.**
  *Symptom:* invariant failure on an `Err` return or right before an internal call.
  *Fix:* validate into locals before assigning to `self` (`load_regs_and_flags`, `advance_dot`),
  and reset fields before calling `&mut self` helpers (`self.buf_len = 0; self.compress(&block);`).

- **`native.Bits.test_bit` sealing error.**
  *Symptom:* reported in `report-proof-movie.md` as `` stopped at a definition that it had to unfold, whose body this check was not handed ``.
  *Fix:* if you hit this inside `mod proofs ⦃this_target : ThisTarget⦄ where`, either use the
  algebraic laws (`bit_and_assoc`, `bit_and-bit_or_distrib_right`, `bit_and-zero`, `bit_or-zero`,
  `zero-bit_or`) or place the helper lemmas in a plain standalone `mod` file like
  `crates/cpu/proofs/Flags.antt`.

- **Shared builder lock vs. hosted prover.**
  *Symptom:* `tools/builder.sh dev` stalls for several minutes behind another job on the shared
  builder.
  *Fix:* do not run tight edit-compile loops; batch changes and use `tools/prove.sh` (which runs
  on GitHub Actions) for proof iteration.

- **Non-wrapping `u64` counter waiting in `crates/ppu`.**
  *Symptom:* `crates/ppu/src/lib.rt:262` still has `self.vblanks += 1;` inside a `#[partial]`
  function.
  *Fix:* when removing `#[partial]` from `Ppu::tick`, change it to `wrapping_add(1)` (matching
  `timing::finish_frame`) or prove a bound.

## Changing behaviour in a proved crate

When you are fixing NES behaviour rather than writing proofs:

1. **Keep what is already proved true.**
   - Do not introduce panicking `+`, `-`, `*`, `<<`, `>>`, indexing or slicing without a guard,
     mask or proof; use `wrapping_*` where hardware wraps.
   - Keep every `ghost` invariant on structs you touch, and keep every `requires`/`ensures`
     contract intact.
   - If you change a `while` loop's condition, bound or mutated fields, update its entry in
     `proofs/Invariants.antt`.
   - Do not delete a contract, remove `#![total]`/`#[total]`, add an axiom, or add `#[partial]`
     to get past a failure without explicitly flagging it.

2. **How you find out you broke a proof.**
   - `tools/builder.sh dev` and `tools/builder.sh test` check **no** proofs.
   - Run `tools/prove.sh NAME` (or `tools/prove.sh --test NAME`) before finishing. CI runs the
     same proof build on every push to `main`.
   - Remember that adding or tightening a `ghost` invariant on a `pub struct` also checks every
     downstream crate and host tool that writes its fields (`tools/cpucheck`, `tools/ppucheck`,
     `tools/statecheck`, `crates/nes`).

3. **What to do when a proof breaks.**
   - Read the failing goal first and ask whether it is **false**. Real bugs show up this way:
     proving `crates/cpu` found that `crates/cpu/src/state.rt:163` rejected `step > 6` even
     though `izx_rmw` and `izy_rmw` reach `step == 7`.
   - If the code is right and an arithmetic/mask/loop proof stopped closing, update the local
     invariant in `proofs/Invariants.antt` or the matching lemma in `proofs/Lib.antt` following
     the recipe above.
   - Finish with `tools/prove.sh --test NAME` so both proofs and tests run on the checked
     executables.

## Disagreements between the reports and the code

The five proof reports (`report-proof-{apu,cart,cpu,movie,ppu}.md`) disagree with each other or
with the current repository on the following points:

1. **Hex literals in AnTT clauses.** `report-proof-apu.md` and `report-proof-cart.md` state that
   decimal literals are required in AnTT clauses, not hex (`0x6000`). In the repository,
   `crates/cpu/src/lib.rt:129` (`ensures { bit_and result.p 0x30 ≡ 0x20 }`) and
   `crates/cpu/src/ops.rt:22,28,29` (`0x30`, `0x20`) use hex literals and pass; AnTT's lexer
   spec (`antt/docs/elaborator/s2-lexing-layout-mixfix.md`) accepts lowercase `0x`, `0o` and `0b`
   numerals (`0X` is rejected), though error messages always print numbers in decimal. No `.antt`
   file in `crates/*/proofs/` uses hex literals outside comments.
2. **`eq_of_test_bit-eq` and `simp digit_laws`.** `report-proof-movie.md` reports that
   `native.Bits.test_bit` failed to unfold across the compiled logic boundary in
   `crates/movie/proofs/Lib.antt` and switched to algebraic laws. In `crates/cpu/proofs/Flags.antt`
   (a separate plain `mod Flags` module rather than inside
   `mod proofs ⦃this_target : ThisTarget⦄ where`), `eq_of_test_bit-eq` and `simp digit_laws` are
   in the repository and pass.
3. **Number of `while` loops in `crates/movie`.** `report-proof-movie.md` states there are 25
   `while` loops in `crates/movie/proofs/Invariants.antt`. The file actually contains **53**
   `loop-*-measure` entries across 31 functions, matching the 53 `while` loops in
   `crates/movie/src/`.
4. **Status of `crates/ppu`'s blockers.** `report-proof-ppu.md` reports that `crates/cart` is
   not total yet and that `tools/ppucheck` and `tools/statecheck` have no `proofs/` folder. Both
   are now outdated in the repository: `crates/cart` is `#![total]` with 0 `#[partial]`, and
   commit `c6f1d06` added `tools/ppucheck/proofs/Lib.antt` and `tools/statecheck/proofs/Lib.antt`.
   However, the 17 `#[partial]` marks in `crates/ppu/src/` have not yet been removed.
5. **Status of `docs/savestate-format.md`.** `report-proof-cpu.md` states that
   `docs/savestate-format.md:116` still documents CPU `step` as `(<= 6)`. Commit `f2fed21` already
   updated it to `step` (`<= 7`).
6. **Named vs. unnamed contracts and redundant `#[total]`.** `cart` and `nes` name their
   `requires`/`ensures` clauses; `apu`, `cpu` and `ppu` leave them unnamed; `movie` mixes both.
   `crates/movie` also keeps per-function `#[total]` attributes alongside `#![total]` at the
   root, while `apu`, `cart`, `cpu` and `ppu` rely on `#![total]` alone.
7. **`pub struct` invariants vs. host tools.** `cpu` kept its `ghost` invariants in a private
   `Seq` struct (and kept `(p & 0x30) == 0x20` as contracts) so `tools/cpucheck` would not need a
   `proofs/` folder. `ppu` put `ghost` invariants directly on `pub struct Ppu`, which led to
   adding `proofs/Lib.antt` to `tools/ppucheck` and `tools/statecheck`.
8. **Test suite status in reports.** `report-proof-apu.md` and `report-proof-cpu.md` report 5
   pre-existing `test_accuracycoin.py` failures (from commit `f0556e6`), while
   `report-proof-cart.md` and `report-proof-movie.md` report every test passing.
