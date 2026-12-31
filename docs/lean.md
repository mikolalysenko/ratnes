# Independent Lean 4 Model

This document describes the mechanical export of ratnes's AnTT formal specifications into
Lean 4 (`lean/`), starting with the 6502 CPU (`crates/cpu/specs/`). Its goal is to let a
reader check claims about the formal NES model in Lean 4's kernel without trusting Rattle,
AnTT, or `liftcheck`.

## Source Form

The exporter (`tools/lean/export.py`) translates directly from the surface `.antt` spec
files under `crates/cpu/specs/`.

We checked whether Rattle's compiler binary (`/rattle/rattle/build/rattle`, the only
Rattle/AnTT binary shipped on the builder; there is no standalone `antt` or `antt-export`
binary) produces readable elaborated `.core.antt` files:

- `rattle logic` checks the compiler's baked-in logic libraries (refusing any other set)
  and writes AnTT's binary `.oantt` cache artifacts (`--@ antt-checked` headers plus `ATB2`
  binary term DAGs with de Bruijn indices and kernel `Elim` recursors).
- `rattle contracts ROOT` requires the pre-checked logic cache and writes a binary
  `.contracts` archive wrapping `antt-formats` binary parts, not `.core.antt` text.

Translating from the surface `.antt` files instead has three concrete advantages:
1. It runs locally and in CI with Python 3 alone, without invoking the Linux-only `rattle`
   binary or building a checked logic cache.
2. It keeps the Lean model completely independent of Rattle and AnTT's toolchain.
3. It preserves readable definitions, inductive types, record structures, structural
   recursion, and exact git blob hashes of the human-audited spec files.

## What Is Exported and How

`tools/lean/export.py` parses and exports the transitive closure of the CPU specification
modules needed to compute one instruction's cycle-by-cycle bus trace and state transition:

- `crates/cpu/specs/Ops.antt` → `lean/RatnesModel/Cpu/Ops.lean`
- `crates/cpu/specs/Instructions.antt` → `lean/RatnesModel/Cpu/Instructions.lean`
- `crates/cpu/specs/Cycles.antt` → `lean/RatnesModel/Cpu/Cycles.lean`
- `crates/cpu/specs/CycleStep.antt` → `lean/RatnesModel/Cpu/CycleStep.lean`
- `crates/cpu/specs/Refinement.antt` → `lean/RatnesModel/Cpu/Refinement.lean` (imported by
  `Bus` and `Unofficial`)
- `crates/cpu/specs/Bus.antt` → `lean/RatnesModel/Cpu/Bus.lean`
- `crates/cpu/specs/Interrupts.antt` → `lean/RatnesModel/Cpu/Interrupts.lean`
- `crates/cpu/specs/Unofficial.antt` → `lean/RatnesModel/Cpu/Unofficial.lean`

Each generated file carries a header recording its source path and git blob SHA-1 hash.
The Lake project (`lean/`, pinned to `leanprover/lean4:v4.24.0`) uses **Lean core only**:
zero Mathlib and zero external packages.

### Handled vs. Refused Constructs

The exporter translates **definitions only**:

- **Handled:** `from ... use ...` imports (for sibling CPU specs and known native/std
  primitives), `data` (`inductive` + constructor `export`), `record` (`structure`, with
  implicit/explicit parameters), `abbrev` with defining clauses (`def`, or `abbrev` for
  0-argument `Type` synonyms such as `Mem`), multi-clause structural pattern matching on
  constructors/wildcards/cons, leading implicit parameters (`{S : Type 0}` and matching
  `{S = S}` clause bindings), `elim scrut [ | pat ↦ body ... ]`, `let x [: T] = e in body`,
  `λ`, `record { ... }` and `record r { ... }`, 2-tuples `(a, b)` with `.0`/`.1`, field
  projections, `cond` (emitted as short-circuiting `match` on `Bool`), binary operators
  with AnTT's exact fixities (`^ * / % *ℤ /ℤ %ℤ ∷ + - ++ +ℤ -ℤ ≤ < && || ≡ × ⊎`), and
  `Type 0` propositional connectives (`≡`, `<`, `≤`, `⊥`, `¬`, `⊎`, `×`) lifted into
  `Type` via `PLift`/`Empty`/`Sum`/`Prod`.
- **Explicitly skipped:** proof lemmas (plain non-`abbrev` declarations), opaque
  `unfoldable` Rattle `ensures` contract wrappers (their type ends in `Type 0`; an
  `unfoldable` that is a value, such as `hold_p`, is translated like an `abbrev`), and
  `*Facts`, `Theorems`, and `Range` modules.
- **Refused loudly (exits non-zero with file:line:col):** `mutual`, `axiom`, `instance`,
  `ruleset`, `mod`, `open`, bare `use`, `infix*`/`prefix`/`postfix`, `pattern`,
  `abbrev` without body or with `unfolding` or level parameters, `Type k` (`k ≠ 0`),
  cubical primitives (`𝕀`, `𝔽`, `coe`, `hcom`, `⊔`), holes (`?`, `{! !}`), `_` in
  expressions, tactics (`grind`, `omega`, `rw`, `simp`, …), `where`, `do`, `unfold ... in`,
  lambda-form `elim [ ... ]`, explicit-motive `elim e as P [ ... ]`, empty `elim e [ ]`,
  induction-hypothesis patterns `(x → ih)`, record/tuple patterns, flat n-tuples of
  arity ≥ 3 or projections `.k` (`k ≥ 2`), dependent Sigma `(x : A) × B`, anonymous record
  types `record { f : T }`, nested record updates `f.g = e`, bracketed list literals
  `[ a, b ]`, string/byte literals, renamed/glob imports, and unknown external imports.

No `partial def` is emitted anywhere in `RatnesModel`. Every recursive definition in the
exported CPU model recurses structurally on `Nat` or `List` and passes Lean's termination
checker.

### Primitive Mapping and Edge Cases

Primitives map to Lean core types (`Prim.Native.Nat` → `Nat`, `native.List` → `List`,
`native.Bool` → `Bool`, `std.Option` → `Option`, `RattleIntegers.Integer.ℤ` → `Int`), with
`RatnesModel.Prelude` defining `RattleIntegers.Integer` operations clause-for-clause from
`rattle/logic/semantics/integers/src/Integer.antt`. In particular, `intModulo` preserves
AnTT's `modulo (negsuc m) 0 = 0`, where Lean's `Int.emod (-1) 0 = -1` diverges.

All primitive edge cases (truncated subtraction, division/modulo by zero, powers, bitwise
AND/OR/XOR across widths and >64 bits, shifts, `min`/`max`/`log2`, comparisons, list
bounds, and `RattleIntegers.Integer`) are pinned by matching kernel-checked `refl`/`rfl`
suites in `tools/lean/native_edge_cases.antt` and `lean/RatnesCheck/NativeEdgeCases.lean`.

## What Is Trusted

For a claim proved in Lean about `RatnesModel.Cpu`:
- **Trusted:**
  1. `tools/lean/export.py` and `lean/RatnesModel/Prelude.lean` faithfully translate the
     surface `.antt` definitions and AnTT primitive semantics into Lean 4.
  2. Lean 4.24.0's type-checking kernel (for proofs and `rfl` checks).
  3. Lean 4.24.0's compiler and runtime (for executable differential runs via
     `ratnes-cpu-check`).
- **Not trusted:** Rattle's compiler, AnTT's elaborator/tactics/kernel, `liftcheck`, or
  ratnes's `.rt` implementation.

## What Is Validated and How

1. **Zero export drift:** `tests/test_lean_cpu.py` runs `tools/lean/export.py --check` on
   every test run (even without Lean installed) and verifies fail-loud refusals on 26
   unsupported constructs.
2. **Native primitive parity:** `lean/RatnesCheck/NativeEdgeCases.lean` pins all primitive
   edge cases in Lean's kernel via `rfl`; `tools/lean/native_edge_cases.antt` pins the
   exact same table in AnTT via `refl` (checked automatically when Bazel's `checked_logic`
   is available in CI).
3. **Axiom audit:** `lean/RatnesCheck/Axioms.lean` runs `#print axioms` on the main
   exported definitions during `lake build`. Every definition depends either on no axioms
   or solely on `[propext]` (from Lean core's `Nat.land`/`Nat.lor`/`Nat.xor`).
4. **Differential validation against SingleStepTests (`nes6502` v1, commit
   `2f6980a2d95757486c7bee24355c360e40e2a224`):**
   - `lean/RatnesCheck/Cpu.lean` (`ratnes-cpu-check`, entry point `lean/RatnesCpuMain.lean`) runs each SingleStepTests case
     against both the pin-level cycle stepper (`CycleStep.core_pins` +
     `CycleStep.core_clock_official` / `Unofficial.core_clock_unoff` /
     `Unofficial.core_clock_extra`) and the Layer 2/3 pure-memory definitions
     (`Instructions.exec_instr` + `Cycles.trace_instr`, `Unofficial.exec_unoff_instr` +
     `Unofficial.trace_unoff_instr`, or `Unofficial.exec_extra_instr` +
     `Unofficial.trace_extra_instr` / `Unofficial.jam_trace`), verifying every bus cycle's
     `(addr, data, write)`, instruction termination (`PhJammed` for the 12 `JAM` opcodes,
     `PhFetch` for the other 244), final registers, and final RAM.
   - For the 8 unstable opcodes:
     - **`ANE` (`$8B`) and `LXA` (`$AB`)**: SingleStepTests `nes6502/v1` fixes both magic
       constants to **`$EE`**, so `ratnes-cpu-check` and `tools/lean/validate_cpu.py` pass
       `ane_magic = $EE` and `lxa_magic = $EE` (overridable via `--ane-magic` /
       `--lxa-magic`). Note that the **console default** for `lxa_magic` is **`$FF`**
       ([`docs/nondeterminism.md`](nondeterminism.md)), which passes blargg's
       `instr_test-v5`; it differs from SingleStepTests's `$EE` because real NMOS 6502 chips
       vary by die and temperature. The emulator's default is unchanged.
     - **`SHA`/`TAS`/`SHY`/`SHX` (`$93`, `$9B`, `$9C`, `$9E`, `$9F`)**: the Lean differential
       run sets **`rdy_dropped = false`**, which is all that SingleStepTests exercises (no
       DMA stall occurs on the preceding dummy read). Both `rdy_dropped = false` and
       `rdy_dropped = true` are specified in `crates/cpu/specs/Unofficial.antt` and proved
       against `ops::prepare_indexed_store` in `crates/cpu/proofs/UnofficialContracts.antt`.
   - At 200 cases/opcode across all 256 opcodes (51,200 cases): **51,200 / 51,200 pass**
     (**256 / 256 opcodes pass 100%** — all 151 official opcodes, all 52 Batch-1 unofficial
     opcodes, all 33 Batch-2 stable unofficial opcodes, and all 20 Batch-3 `JAM`/unstable
     opcodes), matching ratnes's own `cpucheck` (`tests/test_cpu.py`, 51,200 / 51,200).
   - A 512-case subset (2 cases per opcode across all 256 opcodes, ~188 KB, MIT licensed with
     attribution in `tools/lean/fixtures/LICENSE-65x02`) is committed and checked by
     `tests/test_lean_cpu.py` whenever Lean is installed (and skips cleanly otherwise).
5. **Mutation control:** Mutating one constant in generated `lean/RatnesModel/Cpu/Ops.lean`
   (`adc_carry`: `256` → `255`) causes both `export.py --check` to fail and the
   differential suite on the 15 `ADC`/`RRA` opcodes (200 cases each) to drop from
   3,000/3,000 to 2,989/3,000 (11 carry-flag failures across 10 opcodes), confirming the
   checker catches single-constant semantic regressions.

## All 256 opcodes specified and the R1 theorem

All 256 NMOS 6502 opcodes are now specified in `crates/cpu/specs/` (`is_specified_opcode`:
151 official + 85 Batch 1+2 stable unofficial + 20 Batch 3 `JAM`/unstable). The 20 Batch 3
opcodes (12 `JAM`: `$02, $12, $22, $32, $42, $52, $62, $72, $92, $B2, $D2, $F2`; 8 unstable:
`$8B, $93, $9B, $9C, $9E, $9F, $AB, $BB`) are kept beside `decode_official` and
`decode_unofficial`, so the R1 lower bound is unchanged:

- `GameBoundSafe` (`crates/lift/specs/Safety.antt`) requires `SafeAt` on every prefix strictly
  shorter than the bound.
- `SafeAt` requires the fetched byte to decode as an official opcode under `decode_official`.
- `R1Opcode.official` recovers that fact at every granted fetch.

So any input on which the game reached a non-official opcode before the bound still falls
outside R1's hypothesis, while full-console replays in Lean now have formal definitions for
every opcode byte. `docs/semantics-r1.md` ("Delta from Machine.antt", item 4) states the
same condition.

## Continuous integration

`.github/workflows/lean.yml` runs on every push that touches a spec, `lean/`, `tools/lean/` or
the Lean test. It:
1. installs the pinned elan release (SHA-256 checked) and the toolchain named in
   `lean/lean-toolchain`;
2. checks that the generated files match the specs;
3. runs `lake build`, which kernel-checks the edge cases and prints the axiom audit;
4. runs `tests/test_lean_cpu.py`, and fails if any Lean test skips.

The full SingleStepTests differential (51,200 cases) is not run in CI. Run it locally with
`tools/lean/validate_cpu.py`.
