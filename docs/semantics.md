# Formal Functional Semantics

This document describes how `ratnes` attaches a mathematical specification in
AnTT to a crate's Rattle implementation, starting with `crates/apu` (the 2A03
sound unit, GitHub issue #11).

Totality proves that every function returns without panicking. A functional
semantics goes one step further: it writes down the hardware's transition
function once in `crates/<crate>/specs/`, proves every method equal to it, and
proves system-level theorems directly against that specification.

## What `crates/apu/specs/` contains

`crates/apu/BUILD.bazel` needs no changes: `@rattle//bazel:rules.bzl` already
globs `specs/**/*.antt` automatically, after generating `Rattle.apu.types`.

| File | Models | Reference |
|---|---|---|
| [Envelope.antt](../crates/apu/specs/Envelope.antt) | Divider, 4-bit decay counter, start/loop/constant volume | https://www.nesdev.org/wiki/APU_Envelope |
| [Length.antt](../crates/apu/specs/Length.antt) | 32-entry table, enable/halt/load staging, half-frame race | https://www.nesdev.org/wiki/APU_Length_Counter |
| [Sweep.antt](../crates/apu/specs/Sweep.antt) | Ones'/two's complement target period, muting, divider | https://www.nesdev.org/wiki/APU_Sweep |
| [Pulse.antt](../crates/apu/specs/Pulse.antt) | Duty table, 11-bit timer, envelope, sweep, length | https://www.nesdev.org/wiki/APU_Pulse |
| [Triangle.antt](../crates/apu/specs/Triangle.antt) | 32-step sequence, linear counter, 11-bit timer, length | https://www.nesdev.org/wiki/APU_Triangle |
| [Noise.antt](../crates/apu/specs/Noise.antt) | NTSC/PAL period tables, 15-bit LFSR, envelope, length | https://www.nesdev.org/wiki/APU_Noise |
| [Frame.antt](../crates/apu/specs/Frame.antt) | NTSC/PAL 4-step and 5-step schedules, `$4017` delay, IRQ clear | https://www.nesdev.org/wiki/APU_Frame_Counter |
| [Dmc.antt](../crates/apu/specs/Dmc.antt) | NTSC/PAL rate tables, sample reader, loop/IRQ, output unit | https://www.nesdev.org/wiki/APU_DMC |
| [Apu.antt](../crates/apu/specs/Apu.antt) | Compositional whole-APU `power_on`, `reset`, `clock`, `write`, `read_status`, `irq`, `dmc_request`, `dmc_supply`, `levels` | https://www.nesdev.org/wiki/APU |
| [Observability.antt](../crates/apu/specs/Observability.antt) | `ObsEq`, `DmcObsEq`, `ApuEvent`, `run_event`, `run_events` | — |
| [Lib.antt](../crates/apu/specs/Lib.antt) | Re-exports every definition into `specs.NAME` | — |

### How to read a spec

Structs declared in `crates/apu/src/` become AnTT records in `Rattle.apu.types`
with the module name prefixed (`envelope-Envelope`, `length-LengthCounter`,
`pulse-Pulse`, `dmc-Dmc`, `frame-FrameCounter`, `frame-FrameTick`, and root
`Apu`, `Levels`). Their `ghost` invariant fields are excluded from the record.
Unsigned integers map to `ℕ` (where `-` saturates at 0), signed integers
(`i32`) map to `ℤ`, and `bool` maps to `Bool`.

Each spec function is marked `abbrev pub` so both contracts and tactics see
through it. Composite specs call the specs of their parts rather than repeating
their logic: `apu_clock` calls `triangle_clock_timer`, `noise_clock_timer`,
`dmc_clock_timer`, `pulse_clock_timer`, `frame_clock`, `*_clock_quarter_frame`,
`*_clock_half_frame`, and `apu_settle`, which calls `*_settle` of the channels.

## How a method is tied to its spec

Every machine method in `crates/apu/src/` carries a named `ensures sem` clause
alongside any existing totality/bound clauses:

- Pure/constructor method:
  ```rust
  pub fn power_on(pal: bool) -> Apu
      ensures sem { result ≡ specs.apu_power_on pal }
  ```
- Read-only method:
  ```rust
  pub fn irq(&self) -> bool
      ensures sem { result ≡ specs.apu_irq self.now }
  ```
- Mutating method:
  ```rust
  pub fn clock(&mut self)
      ensures sem { self.new ≡ specs.apu_clock self.old }
  ```
- Mutating method with a return value:
  ```rust
  pub fn read_status(&mut self) -> u8
      ensures { bit_and result 32 ≡ 0 }
      ensures sem { (self.new, result) ≡ specs.apu_read_status self.old }
  ```

All **65** non-codec methods in `crates/apu/src/` carry `ensures sem` and are
proved equal to their specs:

- 63 of 65 went through `default_tactic = auto` with no manual proof.
- The only 2 manual proofs are in [crates/apu/proofs/Lib.antt](../crates/apu/proofs/Lib.antt)
  and bridge `wrapping_add(1) & mask` in `Pulse::clock_timer` and
  `Triangle::clock_timer` to the spec's plain `(duty_pos + 1) % 8` and
  `(step + 1) % 32` using `native.Bits.bit_and-two-pow-sub-one`.

The savestate functions in `crates/apu/src/state.rt` carry `ensures codec`
clauses. See the savestate section below.

## CPU-observability non-interference theorem

Stated in [crates/apu/specs/Observability.antt](../crates/apu/specs/Observability.antt)
and proved in [crates/apu/proofs/Observability.antt](../crates/apu/proofs/Observability.antt).

The following agreements suffice for equality of `irq`, `dmc_request` and the
result of `read_status`. The theorem does not establish that every agreement
is necessary.

| Component | Required equal by `ObsEq` | Other fields |
|---|---|---|
| `Apu` (3) | `pal`, `odd_cycle` | `swapped_duty` |
| `pulse1`, `pulse2` (2 × 27) | `length` (all 6 fields each) | `duty`, `duty_pos`, `timer_period`, `timer_counter`, `envelope` (7), `sweep` (8), `sum_before`, `gate` |
| `triangle` (14) | `length` (all 6 fields) | `control_flag`, `linear_reload_value`, `linear_counter`, `linear_reload_flag`, `linear_reload_pending`, `timer_period`, `timer_counter`, `step` |
| `noise` (19) | `length` (all 6 fields) | `pal`, `mode`, `period_index`, `timer_counter`, `shift`, `envelope` (7), `gate` |
| `dmc` (17) | `pal`, `irq_enable`, `irq_flag`, `loop_flag`, `rate_index`, `timer_counter`, `sample_address`, `sample_length`, `current_address`, `bytes_remaining`, `bits_remaining`, `last_byte`, `unseen`, and `is_some sample_buffer` | `output_level`, `shift_register`, `silence`, and the byte inside `sample_buffer` |
| `frame` (8) | all 8 fields | — |

Of the 115 flattened fields of `Apu`, `ObsEq` requires equality on **47**
and equal occupancy on **1** (`dmc.sample_buffer`). It need not compare the
remaining **67** fields. The type's own invariants still apply.

A stop during a pending fetch sets `bytes_remaining` to zero. Whether
supplying that byte raises IRQ can still depend on `last_byte`. At a buffer
handoff `unseen` can defer consumption by the output unit.

Notable findings from checking the code directly:
- `noise.pal` is unobservable (it only selects the noise timer period).
- `triangle.control_flag` is unobservable (`$4008` bit 7 sets both
  `control_flag` and `length.halt_pending`, and only `length.halt_pending`
  affects `$4015`).
- `dmc.sample_buffer`'s payload byte is unobservable: even supplying two
  different bytes `d1` and `d2` via `obseq-dmc-supply` preserves `DmcObsEq`.

Main theorem (`obseq-after-events`):

```antt
pub obseq-after-events :
  {a b : Apu} (events : List ApuEvent) →
  ObsEq a b →
  (apu_irq (run_events a events) ≡ apu_irq (run_events b events))
  × (apu_dmc_request (run_events a events) ≡ apu_dmc_request (run_events b events))
  × ((apu_read_status (run_events a events)).1 ≡ (apu_read_status (run_events b events)).1)
```

where `ApuEvent` covers `EvClock`, `EvWrite addr val`, `EvReadStatus`,
`EvDmcSupply byte early`, and `EvReset`. The supply lemma permits different bytes
but requires the same `early` flag. Because the event methods are proved
equal to its spec function, this theorem applies directly to the compiled APU
transition system.

## Recipe for the next crate

1. **Write `specs/<Module>.antt` mirroring the crate's module tree**, using
   `abbrev pub` and importing generated records from `Rattle.<crate>.types`.
   Re-export everything from `specs/Lib.antt` so `.rt` clauses can use
   `specs.NAME`. No `BUILD.bazel` change is needed.
2. **Avoid AnTT reserved words as parameter names.** In particular, `data` is
   reserved in AnTT: use `val` or `byte` in `.antt` files, and escape existing
   `.rt` parameter names as `«data»` in `ensures sem { ... }` clauses.
3. **Avoid constructor names in patterns.** `no` (and `yes`) are built-in
   constructors in AnTT; never use `no` as a variable name for `noise`.
4. **Check `native.List.get_or` argument order:** `get_or list index default`.
5. **Write implicit value arguments explicitly on calls.** Bare `{x}` is a
   universe level in AnTT; pass `{a = a.dmc} {b = b.dmc}` whenever `grind`
   reports an undetermined implicit argument in a hypothesis.
6. **Bind branch variables instead of `_` in `elim`.** `grind` ignores
   hypotheses bound as `_`, so write `inr way ↦ grind`, not `inr _ ↦ grind`.
7. **Prefer natural-number specs over signed arithmetic where equivalent.**
   In `Sweep`, defining `sweep_target_nat : ... → ℕ` and
   `sweep_target_period s cur = pos (sweep_target_nat s cur)` avoided signed
   tactic friction while still matching the exact `i32` return type.
8. **Prove `wrapping_add(1) & mask ≡ (x + 1) % 2^k` with `native.Bits.bit_and-two-pow-sub-one`**
   rather than mirroring bitmasks in the spec: keep the spec clean and bridge
   the optimization in `proofs/Lib.antt`.
9. **For `Option` equivalence lemmas**, prove a small `option-same-shape`
   helper by clauses on `None`/`Some` instead of `elim a.field` (which does
   not refine `a.field` in the goal).

## What it cost

- Hosted `tools/prove.sh sem-apu` iterations: 8 total (including the final
  `--test sem-apu` run), ~3 minutes each for proof checks and ~6 minutes for
  `--test`:
  1. `data` reserved word in `specs/` + implicit binder syntax in `is_some`.
  2. `get_or` argument order + two missing `std.Bool` imports + `«data»` in `.rt`.
  3. One missed `«data»` (`Apu::write_status`), `no` constructor clash and
     `option-same-shape` in `Observability.antt`, and the 2 `wrapping_add`
     mask-to-mod proofs in `proofs/Lib.antt` (62/64 methods passed on first
     theorem check).
  4. Missing `inl`/`inr` import in `proofs/Lib.antt` and `{a = ...} {b = ...}`
     in `Observability.antt`.
  5. `inr _` hiding hypothesis in `proofs/Lib.antt` and `{a = a.dmc}` syntax.
  6. Last two `{a = ...} {b = ...}` calls in `obseq-clock` and `obseq-reset`
     (65/65 methods passed).
  7. Missing `{a = a} {b = b}` in `obseq-run-event` (`EvReadStatus`, `EvDmcSupply`).
  8. Final `tools/prove.sh --test sem-apu`.

## What was not proved

- `dmc_supply` non-interference (`obseq-dmc-supply`) is proved for two
  independent bytes `d1` and `d2` with a shared `early` flag. The event `ApuEvent::EvDmcSupply` wraps a single
  byte and the flag. A more general event trace carrying independent byte pairs for
  `EvDmcSupply` follows immediately from the same lemma.
- `FrameCounter` keeps `cycle ≤ cond pal 41565 37281` (`cycle_bound`), the last cycle of the five-step
  sequence, in both modes: a write to `$4017` that turns a five-step sequence into one of four steps
  counts at once, while the counter only restarts 2 or 3 cycles later. `load_frame`, `decode_frame` and
  `FrameValid` ask for the same.

## Savestate codec (`crates/apu/src/state.rt`, GitHub issue #11)

The APU savestate codec is specified in
[specs/Codec.antt](../crates/apu/specs/Codec.antt) and
[specs/StateCodec.antt](../crates/apu/specs/StateCodec.antt), proved in
[proofs/Codec.antt](../crates/apu/proofs/Codec.antt) and
[proofs/StateCodec.antt](../crates/apu/proofs/StateCodec.antt), and linked to
all 27 functions of [crates/apu/src/state.rt](../crates/apu/src/state.rt) via
`ensures codec` clauses.

### Invariant mismatches found and fixed

Comparing `state.rt`'s `load` checks against `Apu`'s `ghost` invariants found
two groups of checks that were not yet invariants of the type:

- **Cross-struct invariants on `Apu` (`crates/apu/src/lib.rt`):**
  - `noise_pal: { noise.pal ≡ pal }`
  - `dmc_pal: { dmc.pal ≡ pal }`
  - `frame_pal: { frame.pal ≡ pal }`
  - `pulse1_ones: { pulse1.sweep.ones_complement ≡ true }`
  - `pulse2_twos: { pulse2.sweep.ones_complement ≡ false }`
  Previously, an `Apu` value could satisfy every `ghost` field yet be rejected
  by `load(save(a), a.pal)` with `RegionMismatch` or `InvalidValue`. All 65
  APU method `ensures sem` proofs already preserve these five fields without
  changing any sub-struct contract or runtime behaviour.
- **Frame counter cycle bound and `u16` widths (`frame.rt`, `noise.rt`, `dmc.rt`, `state.rt`):**
  - Previously, `load_frame` rejected only `cycle > 41566` uniformly across all
    modes. Starting from a loaded state with `pending_mode = None` and
    `cycle = 41566` (for any `(pal, five_step)`), `FrameCounter::clock`
    incremented `cycle` to `41567` and never reset until `u32` wrap-around.
    Per https://www.nesdev.org/wiki/APU_Frame_Counter, the frame counter resets
    to `0` at `29830` (NTSC 4-step), `37282` (NTSC 5-step), `33254` (PAL
    4-step), and `41566` (PAL 5-step), so valid resting values satisfy
    `cycle ≤ cond pal (cond five_step 41565 33253) (cond five_step 37281 29829)`.
    (Since 2026-12-30 the bound is the five-step one in both modes: see `cycle_bound` above.)
  - `load_frame` and `decode_frame`/`FrameValid` enforce the maximum; `FrameCounter` carries it as `pub ghost cycle_bound`; and
    the private `step_ntsc`/`step_pal` helpers take the incremented candidate
    `next_cycle` and write `self.cycle` once at the end so `cycle_bound` holds
    at every call boundary without changing behaviour on any reachable state.
  - `Noise::timer_counter_bound` and `Dmc::{timer_counter,sample_address,sample_length,current_address,bytes_remaining}_bound`
    record `< 65536` as `pub ghost` fields so every clause of `ApuValid` is
    carried directly by the structs across `&mut` borrows.

### Reusable byte-codec lemma set

`specs/Codec.antt` and `proofs/Codec.antt` have zero crate-specific types and
can be copied verbatim by `cpu`, `ppu`, `cart`, `nes`, `movie`, and `search`:

- **Specs (`specs/Codec.antt`):** `encode_u8`, `encode_bool`, `encode_u16`,
  `encode_u32` (via `Rattle.core.specs.Numbers.Bits.little_endian`),
  `encode_option_u8`, `encode_option_bool`; matching `decode_*` parameterized
  by error constructors; `decode_bind`; and `decode_step` for `&mut usize`
  slice readers (`drop old_pos bytes` -> `drop new_pos bytes`).
- **Lemmas (`proofs/Codec.antt`):**
  - `of_little_endian-little_endian` (arbitrary byte count `count`)
  - `length-of-drop-nil`, `head-eq-of-append`, `drop-cons-of-get_elem?`
  - `decode-bind-ok`
  - `decode-encode-{u8,bool,u16,u32,option-u8,option-bool}` (with trailing `rest`)
  - `bind-encode-{u8,bool,u16,u32,option-u8,option-bool}`
  - `encode-bool-prefix-inj`

### Codec theorems proved

1. **Implementation matches spec (`crates/apu/src/state.rt`, `crates/apu/src/lib.rt`):**
   - `Apu::power_on` and every `&mut self` method of `Apu` (`reset`, `clock`,
     `read_status`, `write`, `dmc_supply`) carry `ensures valid { specs.ApuValid ... }`.
   - `save`:
     - `ensures codec`: `out.new ≡ out.old ++ specs.encode_apu apu.now`
     - `ensures valid`: `specs.ApuValid apu.now`
     - `ensures roundtrip`: `specs.decode_apu apu.now.pal (specs.encode_apu apu.now) ≡ Ok (apu.now, [])`
   - `key`:
     - `ensures codec`: `out.new ≡ out.old ++ specs.encode_key apu.now`
     - `ensures valid`: `specs.ApuValid apu.now`
     - `ensures key_injective`: `(other : types.Apu) → specs.ApuValid other → specs.encode_key apu.now ≡ specs.encode_key other → apu.now ≡ other`
   - `load`:
     ```antt
     elim result [
       Ok pair ↦
         (pair.1 ≤ length «data».now)
         × (specs.decode_apu expect_pal «data».now ≡ Ok (pair.0, drop pair.1 «data».now))
         × specs.ApuValid pair.0
     | Err e ↦ specs.decode_apu expect_pal «data».now ≡ Err e
     ]
     ```
   - All private `put_*`, `save_*`, `get_*`, `load_*` helpers carry matching
     `ensures codec` clauses. (`default_tactic = (auto, append_assoc)` closed
     every `save_*`/`put_*` and every `load_*` goal with no manual proof;
     `get_u8`, `get_u16`, `get_u32` use `drop-cons-of-get_elem?`, and
     `save::roundtrip` / `key::key_injective` apply `decode-encode-apu-exact`
     and `key-injective`.)
2. **Round trip (`crates/apu/proofs/StateCodec.antt`):**
   - Per-struct `decode-encode-{envelope,length,sweep,pulse,triangle,noise,dmc,frame}`
     and `bind-encode-*` helpers with arbitrary trailing `rest : List ℕ`.
   - `decode-encode-apu : (a : Apu) (rest : List ℕ) → ApuValid a → decode_apu a.pal (encode_apu a ++ rest) ≡ Ok (a, rest)`
   - `decode-encode-apu-exact : (a : Apu) → ApuValid a → decode_apu a.pal (encode_apu a) ≡ Ok (a, [])`
   - In AnTT, generated records in `Rattle.apu.types` omit `ghost` fields and
     erase `u8`/`u16`/`u32` to `ℕ`, so the pure AnTT theorems still take
     `ApuValid` explicitly. For every Rattle `Apu` value, `ApuValid` is
     guaranteed by the struct `ghost` invariants and proved unconditionally on
     `Apu::power_on`, every `&mut self` method, `state::save`, `state::key`, and
     `state::load`.
   - Paired with `load`'s `ensures codec` and `length-of-drop-nil`, calling
     `load` on `encode_apu a` returns `Ok (a, length (encode_apu a))`.
3. **Key injectivity and observability (`crates/apu/proofs/StateCodec.antt`):**
   - For `crates/apu`, `key` omits **zero** fields (`encode_key = encode_apu`).
   - `key-injective : (a b : Apu) → ApuValid a → ApuValid b → encode_key a ≡ encode_key b → a ≡ b`
   - `key-implies-obseq : (a b : Apu) → ApuValid a → ApuValid b → encode_key a ≡ encode_key b → ObsEq a b`
   - `key-after-events`: equal keys yield equal `irq`, `dmc_request`, and
     `read_status` bytes after any finite `List ApuEvent`.
4. **Loader totality on arbitrary bytes:** `state::load` is `#[total]` with
   no `requires`, and `Apu` carries all range and cross-struct `ghost`
   invariants (including `FrameCounter::cycle_bound`), so for any `data: &[u8]`
   and `expect_pal: bool`, `load` always terminates without panicking and
   returns either `Err(_)` or `Ok((apu, pos))` where `apu` satisfies
   `ApuValid` and every invariant, and `pos <= data.len()`.
