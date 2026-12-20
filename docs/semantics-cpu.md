# Formal Semantics of the 6502 CPU (`crates/cpu`)

This document describes the layered AnTT specification of the Ricoh 2A03 NMOS 6502 core in
[`crates/cpu/specs/`](../crates/cpu/specs/), the proofs in
[`crates/cpu/proofs/`](../crates/cpu/proofs/), and how the Rattle implementation in
[`crates/cpu/src/`](../crates/cpu/src/) is tied to them.

All definitions are written from the 6502 documentation (binary mode only — the 2A03 omits BCD
decimal mode for `ADC`/`SBC`):

- https://www.nesdev.org/wiki/CPU
- https://www.nesdev.org/wiki/Status_flags
- https://www.nesdev.org/wiki/Instruction_reference
- https://www.nesdev.org/wiki/CPU_addressing_modes
- https://www.nesdev.org/wiki/CPU_interrupts
- https://www.nesdev.org/wiki/CPU_power_up_state
- https://www.nesdev.org/wiki/Errata
- https://www.nesdev.org/obelisk-6502-guide/reference.html
- https://www.nesdev.org/6502_cpu.txt

The crate remains `#![total]` with 0 `#[partial]` functions, 0 axioms, and no `BUILD.bazel`
changes.

## How the specification is organised

| File | Layer | Role |
|---|---|---|
| [`specs/Lib.antt`](../crates/cpu/specs/Lib.antt) | Entry | Declares all spec modules and exports lowercase aliases (`specs.ops`, `specs.instructions`, `specs.cycles`, `specs.cycle_step`, `specs.theorems`) for contracts in `crates/cpu/src/`. |
| [`specs/Ops.antt`](../crates/cpu/specs/Ops.antt) | 1 | Textbook mathematical definitions of flags, arithmetic (`ADC`, `SBC`), bitwise ops (`ORA`, `AND`, `EOR`), compares (`CMP`, `CPX`, `CPY`), `BIT`, shifts/rotates (`ASL`, `LSR`, `ROL`, `ROR`), `INC`/`DEC`, and branch conditions. |
| [`specs/Instructions.antt`](../crates/cpu/specs/Instructions.antt) | 2 | Architectural state (`Regs`, `Mem`, `State`), 16-bit address arithmetic and addressing modes (including `JMP (ind)` page-wrap bug), `decode_official` for all 151 official opcodes, `exec_instr`, `step_official`, `exec_irq`, `exec_nmi`, `exec_reset`, and numeric tag mappings (`mode_tag`, `op_tag`, `official_mode_ok`, `official_op_ok`). |
| [`specs/Cycles.antt`](../crates/cpu/specs/Cycles.antt) | 3 | `BusOp` (`Read addr` / `Write addr val`) and exact cycle-by-cycle `List BusOp` traces for every official instruction class and addressing mode (`trace_instr`, `trace_official`, `cycles_instr`), plus `trace_irq`, `trace_nmi`, and `trace_reset`. |
| [`specs/CycleStep.antt`](../crates/cpu/specs/CycleStep.antt) | 3 | Pure AnTT pin-level state machine (`Core`, `core_pins`, `core_clock_official`, `step_sys`, `run_cycles`) mirroring `Cpu::pins()` and `Cpu::clock()` with `rdy = true, reset = false, irq = false, nmi = false`. |
| [`specs/Theorems.antt`](../crates/cpu/specs/Theorems.antt) | Demo | Statements of three example theorems against the semantics (`ClcAdcImmTheorem`, `PhaPlaTheorem`, `TakenBranchNoCrossTheorem`). |

### Proof files

| File | What it proves |
|---|---|
| [`proofs/Lib.antt`](../crates/cpu/proofs/Lib.antt) | Sets `auto` as `default_tactic`, re-exports `DecodeProofs`, and discharges the `ensures` goals for `ops::norm_p`, `ops::set_flag`, `ops::set_nz`, `ops::adc`, `ops::asl`, `ops::lsr`, `ops::rol`, `ops::ror`, `ops::exec_read`, and `ops::branch_taken`. |
| [`proofs/Flags.antt`](../crates/cpu/proofs/Flags.antt) | Preserves `(p & 0x30) == 0x20` under `norm_p` and `set_flag` (pre-existing totality proofs). |
| [`proofs/OpsProofs.antt`](../crates/cpu/proofs/OpsProofs.antt) | Bridges `ops.rt`'s bit-manipulation code to `specs/Ops.antt`: `test_bit` vs. `(p & 2^k) != 0`, bit 7 vs. `v >= 128`, `with_flag` read-back (`flag_bit_set_same`, `flag_bit_set_diff`), `ROL`/`ROR` `bit_or` vs. addition, `ADC` bit-trick overflow vs. signed range `[-128, 127]` (`adc_ov_eq_overflow`), and `SBC` subtraction vs. `ADC(!val)` (`sbc_value_eq`, `sbc_carry_eq`, `sbc_overflow_eq`, `sbc_p_eq_adc_not`). |
| [`proofs/DecodeProofs.antt`](../crates/cpu/proofs/DecodeProofs.antt) | Proves `decode::addr_mode` and `decode::opcode_op` agree with `specs.instructions.decode_official` for all 151 official opcodes (and stay within `≤ 34` / `≤ 75` for all 256 bytes) by computational evaluation (`all_below 256 ... ≡ true = refl`). |
| [`proofs/CycleProofs.antt`](../crates/cpu/proofs/CycleProofs.antt) | Proves the AnTT pin-level machine (`CycleStep.antt`) emits the exact `List BusOp` trace (`Cycles.antt`) and ends in `PhFetch` with the exact architectural state (`Instructions.antt`) for `IRQ`, `NMI`, `RESET`, `BRK`, and all three `REL` branch cases (not taken, taken same page, taken page cross), plus `mem_write_overwrite` and 16-bit address lemmas. |
| [`proofs/Theorems.antt`](../crates/cpu/proofs/Theorems.antt) | Proves `ClcAdcImmTheorem`, `PhaPlaTheorem`, and `TakenBranchNoCrossTheorem`. |

## Reading the definitions

Layer 1 defines arithmetic and flags as statements about numbers (`ℕ` and `RattleIntegers.Integer.ℤ`),
not bit tricks:

- `signed8 b` maps `0..127` to `pos b` and `128..255` to `difference b 256` (`-128..-1`).
- `overflows_s8 s` is `ltb_ℤ s (negsuc 127) || ltb_ℤ (pos 127) s` (literally `s < -128` or `s > 127`).
- `adc_value a m c` is `(a + m + bool_to_nat c) % 256`; `adc_carry` is `leb 256 (a + m + bool_to_nat c)`;
  `adc_overflow` is `overflows_s8 (signed8 a +ℤ signed8 m +ℤ pos (bool_to_nat c))`.
- `sbc_value a m c` is `(a + 256 - (m % 256) - (1 - bool_to_nat c)) % 256`; `sbc_carry` is
  `leb (m + (1 - bool_to_nat c)) a` (no borrow); `sbc_overflow` is
  `overflows_s8 (signed8 a -ℤ signed8 m -ℤ pos (1 - bool_to_nat c))`.
- `is_zero v` is `eqb (v % 256) 0`; `is_neg v` is `leb 128 (v % 256)`.
- `asl_value m` is `(m * 2) % 256` with carry `leb 128 m`; `lsr_value m` is `m / 2` with carry
  `eqb (m % 2) 1`; `rol`/`ror` include the incoming carry bit.

Layer 2 defines `exec_instr : State → Instr → State` by composing Layer 1 operations with explicit
addressing mode functions (`zp_addr`, `zpx_addr`, `zpy_addr`, `abs_addr`, `abx_addr`, `aby_addr`,
`izx_addr`, `izy_addr`, `branch_target`, `jmp_ind_target`).

Layer 3 gives `trace_instr : State → Instr → List BusOp` (including dummy reads, RMW dummy writes,
`JMP (ind)` page wrap, `JSR`/`RTS`/`RTI`, stack push/pull, and `BRK`), plus `trace_irq`,
`trace_nmi`, and `trace_reset`.

## How the code is tied to the specification

No computational code was changed; only `ensures` clauses were added to private-module functions
(leaving `Cpu`'s public API untouched so downstream crates `crates/nes` and `tools/cpucheck` need
no changes):

- [`src/ops.rt`](../crates/cpu/src/ops.rt): `norm_p`, `set_flag`, `set_nz`, `adc`, `cmp`, `asl`,
  `lsr`, `rol`, `ror`, `exec_read`, `exec_rmw`, `store_val`, `exec_imp`, and `branch_taken` carry
  `ensures` clauses expressing exact frame conditions (`cpu.new ≡ record cpu.old { ... }`) and
  exact agreement with `specs.ops.*`.
- [`src/decode.rt`](../crates/cpu/src/decode.rt): `addr_mode` and `opcode_op` carry `ensures`
  clauses tying both 256-entry lookup tables (`ADDR_MODE`, `OPCODE_OP`) to
  `specs.instructions.decode_official` for every official opcode.

## Coverage

### Layer 1: Operations (`src/ops.rt` ↔ `specs/Ops.antt`)

| Operations | Status |
|---|---|
| `norm_p`, `set_flag`, `set_nz` | Specified and proved against code |
| `ADC`, `SBC` (binary mode; no BCD on 2A03) | Specified and proved against code |
| `ORA`, `AND`, `EOR` | Specified and proved against code |
| `CMP`, `CPX`, `CPY`, `BIT` | Specified and proved against code |
| `ASL`, `LSR`, `ROL`, `ROR` (memory RMW & accumulator) | Specified and proved against code |
| `INC`, `DEC` | Specified and proved against code |
| `LDA`, `LDX`, `LDY` | Specified and proved against code |
| `STA`, `STX`, `STY` | Specified and proved against code |
| `INX`, `INY`, `DEX`, `DEY` | Specified and proved against code |
| `TAX`, `TAY`, `TSX`, `TXA`, `TXS`, `TYA` | Specified and proved against code |
| `CLC`, `CLD`, `CLI`, `CLV`, `SEC`, `SED`, `SEI`, `NOP` | Specified and proved against code |
| `BPL`, `BMI`, `BVC`, `BVS`, `BCC`, `BCS`, `BNE`, `BEQ` | Specified and proved against code |
| Unofficial ops (`LAX`, `LAS`, `ANC`, `ALR`, `ARR`, `ANE`, `LXA`, `SBX`, `SLO`, `RLA`, `SRE`, `RRA`, `DCP`, `ISC`, `SAX`, `SHA`, `SHY`, `SHX`, `TAS`, `JAM`, extra `NOP`s, `$EB` `SBC`) | Not yet specified |

### Layer 2: Opcodes and addressing modes (`src/decode.rt` ↔ `specs/Instructions.antt`)

| Group | Opcodes | Decode proof (`decode.rt`) | Instruction spec (`exec_instr`) |
|---|---|---|---|
| Official opcodes (all 20 modes) | 151 | Specified and proved (`all_below 256` = `refl`) | Specified (built from Layer 1) |
| Interrupts & reset (`IRQ`, `NMI`, `RESET`) | — | N/A | Specified (`exec_irq`, `exec_nmi`, `exec_reset`) |
| Unofficial opcodes | 105 | Out of scope (`decode_official` returns `none`) | Not yet specified |

### Layer 3: Cycles and pin-level refinement (`specs/Cycles.antt`, `specs/CycleStep.antt`, `proofs/CycleProofs.antt`)

| Sequence | Trace spec (`Cycles.antt`) | Pin-level model (`CycleStep.antt`) | Model→Layer 2/3 theorem (`CycleProofs.antt`) | Direct `ensures` on `modes.rt`/`interrupts.rt` |
|---|---|---|---|---|
| `IRQ` (7 cycles) | Specified | Specified | Proved (`irq_cycles_ok`) | Not yet |
| `NMI` (7 cycles) | Specified | Specified | Proved (`nmi_cycles_ok`) | Not yet |
| `RESET` (7 cycles) | Specified | Specified | Proved (`reset_cycles_ok`) | Not yet |
| `BRK` `$00` (7 cycles) | Specified | Specified | Proved (`brk_cycles_ok`) | Not yet |
| `REL` not taken (2 cycles) | Specified | Specified | Proved (`rel_not_taken_cycles_ok`) | Not yet |
| `REL` taken, same page (3 cycles) | Specified | Specified | Proved (`rel_taken_no_cross_cycles_ok`) | Not yet |
| `REL` taken, page cross (4 cycles) | Specified | Specified | Proved (`rel_taken_cross_cycles_ok`) | Not yet |
| `IMP`, `ACC`, `IMM`, `ZP`, `ZPX`, `ZPY`, `ABS`, `ABX`, `ABY`, `IZX`, `IZY`, `JMP abs`, `JMP ind`, `JSR`, `RTS`, `RTI`, `PHA`/`PHP`, `PLA`/`PLP` | Specified | Specified | Not yet | Not yet |

### Example theorems (`specs/Theorems.antt` / `proofs/Theorems.antt`)

| Theorem | Statement | Status |
|---|---|---|
| `ClcAdcImmTheorem` | `CLC; ADC #n` sets `A = (A + n) mod 256`, `C = (A + n ≥ 256)`, `V = signed8(A)+signed8(n) ∉ [-128,127]`, `Z`/`N` from result, preserves `X`/`Y`/`S`, advances `PC` by 3. | Stated and proved |
| `PhaPlaTheorem` | `PHA; PLA` (when `wrap16_add pc 1 ≠ stack_addr s`) leaves `A`/`X`/`Y`/`S` unchanged, sets `Z`/`N` from `A`, advances `PC` by 2. | Stated and proved |
| `TakenBranchNoCrossTheorem` | Any taken branch without page cross takes 3 cycles and jumps to `branch_target ((pc + 2) mod 65536) offset`. | Stated and proved |

## What it cost and what is not yet proved

- **Proof size:** 1,879 lines of specification across 6 files (`specs/{Lib,Ops,Instructions,Cycles,CycleStep,Theorems}.antt`) and 832 lines of proofs across 6 files (`proofs/{Lib,Flags,OpsProofs,DecodeProofs,CycleProofs,Theorems}.antt`, including 60 pre-existing lines in `Flags.antt`), plus `ensures` clauses in `src/ops.rt` and `src/decode.rt`.
- **Prover latency:** ~3 minutes per `tools/prove.sh sem-cpu` check on GitHub Actions; `ops-cmp`, `ops-store_val`, `ops-exec_rmw`, `ops-exec_imp`, and `irq`/`nmi`/`reset` 7-cycle theorems checked automatically (`refl` or `auto`) with zero hand tactics.
- **What is not yet proved:**
  1. Direct `ensures` clauses tying `modes.rt` (`exec_pins`, `exec_clock`) and `interrupts.rt` (`int_pins`, `int_clock`) and `Cpu::pins`/`Cpu::clock` to `specs.cycle_step.{exec_pins,exec_clock,int_pins,int_clock}` (kept separate to avoid modifying `Cpu`'s `pub` contract over private fields and adding large per-step frame obligations across 20 mode functions in this pass).
  2. The remaining 18 instruction-mode refinement theorems in `proofs/CycleProofs.antt` (`IMP`..`PULL`).
  3. RDY-stall and mid-instruction interrupt-hijacking / edge-detection timing (`sample_lines`, `poll`, `poll_or`, `rdy_dropped`) in `CycleStep.antt`.
  4. Unofficial opcodes (105 opcode bytes; Super Mario Bros. executes 110 official opcodes and no unofficial one).

## Savestate codec (`crates/cpu/src/state.rt`, GitHub issue #11)

All **13 / 13** functions in [`crates/cpu/src/state.rt`](../crates/cpu/src/state.rt) are
specified against [`crates/cpu/specs/StateCodec.antt`](../crates/cpu/specs/StateCodec.antt)
(with the reusable primitive layer copied verbatim from `crates/apu` into
[`crates/cpu/specs/Codec.antt`](../crates/cpu/specs/Codec.antt) and
[`crates/cpu/proofs/Codec.antt`](../crates/cpu/proofs/Codec.antt)) and proved in
[`crates/cpu/proofs/StateCodec.antt`](../crates/cpu/proofs/StateCodec.antt) and
[`crates/cpu/proofs/Lib.antt`](../crates/cpu/proofs/Lib.antt), with zero axioms, zero
`#[partial]`, no `BUILD.bazel` changes, and no runtime behaviour changes.

### What `key` leaves out

`encode_key` is identical to `encode_cpu`: **`key` omits zero fields.** Every register and
latch in `Cpu` feeds back into future execution, including `ane_const` and `lxa_const`
(read by unofficial opcodes `$8B` and `$AB`; see [savestate-format.md](savestate-format.md)).

### Validity invariants vs. loader checks

| Check in `state::load` | Type invariant / contract status |
|---|---|
| `mode ≤ 34`, `op ≤ 75`, `step ≤ 7` | Already enforced as `ghost` invariants on private `Seq` (`valid_mode`, `valid_op`, `valid_step`), preserved unconditionally across every `Cpu` method. |
| `pc < 2 ^ 16` | Guaranteed unconditionally by `pc: u16` (`known.ranges.cpu-pc`). |
| `(p & 0x30) == 0x20` | **Blocked as a `pub ghost` field on `Cpu`**: `tools/cpucheck/src/main.rt:214` writes `cpu.p = norm_p(case.init_p)` directly with its own uncontracted `norm_p`, so adding `pub ghost valid_p` on `Cpu` fails `//tools/cpucheck:cpucheck`'s theorem check (outside the files owned by this pass). Inside `crates/cpu`, `Cpu::power_on`, `ops::norm_p`, `ops::set_flag`, and `state::load` all establish/preserve `(p & 0x30) == 0x20`, and `modes::rti_clock` / `modes::pull_clock` assign `norm_p(data)`. |
| Cross-field phase coherence | `load` validates per-field bounds only (matching [savestate-format.md](savestate-format.md)). Unreachable combinations such as `Phase::Exec` with `mode == MODE_BRK`/`MODE_JAM`, `Phase::Fetch` with `step != 0`, `Phase::Exec` with `step == 0`, `Phase::Interrupt` with `step == 7`, or `Phase::Jammed` with `step ∈ {0, 6, 7}` pass `load`, but cannot panic because `crates/cpu` is `#![total]`. They were left as documented rather than tightening `load`. |

### Theorems proved

1. **Method contracts in [`crates/cpu/src/state.rt`](../crates/cpu/src/state.rt)** (13 / 13 functions):
   - All private `put_*`, `get_*`, `encode_*`, `decode_*` helpers carry `ensures codec` clauses
     (`decode_step` for stateful readers).
   - `save(cpu, out)` (no `requires`, so `crates/nes/src/state.rt` needs no change):
     - `ensures codec`: `out.new ≡ out.old ++ specs.encode_cpu cpu.now`
     - `ensures roundtrip`: `bit_and cpu.now.p 0x30 ≡ 0x20 → specs.decode_cpu (specs.encode_cpu cpu.now) ≡ Ok (cpu.now, [])`
   - `key(cpu, out)` (no `requires`):
     - `ensures codec`: `out.new ≡ out.old ++ specs.encode_key cpu.now`
     - `ensures key_injective`: `(other : types.Cpu) → bit_and cpu.now.p 0x30 ≡ 0x20 → specs.CpuValid other → specs.encode_key cpu.now ≡ specs.encode_key other → cpu.now ≡ other`
   - `load(data)` (no `requires`):
     ```antt
     elim result [
       Ok pair ↦
         (pair.1 ≤ length «data».now)
         × (specs.decode_cpu «data».now ≡ Ok (pair.0, drop pair.1 «data».now))
         × specs.CpuValid pair.0
     | Err e ↦ specs.decode_cpu «data».now ≡ Err e
     ]
     ```
2. **Pure AnTT theorems in [`crates/cpu/proofs/StateCodec.antt`](../crates/cpu/proofs/StateCodec.antt)**:
   - `decode-encode-phase`, `bind-encode-phase`, `decode-encode-int-kind`, `bind-encode-int-kind`
   - `decode-encode-cpu : (c : Cpu) (rest : List ℕ) → CpuValid c → decode_cpu (encode_cpu c ++ rest) ≡ Ok (c, rest)`
   - `decode-encode-cpu-exact : (c : Cpu) → CpuValid c → decode_cpu (encode_cpu c) ≡ Ok (c, [])`
   - `key-injective : (a b : Cpu) → CpuValid a → CpuValid b → encode_key a ≡ encode_key b → a ≡ b`
3. **Loader totality on arbitrary bytes**: `state::load` is `#[total]` with no `requires`,
   so for any `data: &[u8]` it returns either `Err e` matching `decode_cpu` or `Ok (cpu, pos)`
   with `pos ≤ length data` and `CpuValid cpu` (including `(cpu.p & 0x30) == 0x20`, `Seq`'s
   three `ghost` invariants, and `pc < 2 ^ 16`).

### Verification

- `RATNES_PROVE_LINES=3000 tools/prove.sh codec-cpu`:
  `proved: every goal of proof/codec-cpu at bac66fad948ed60ac3efb0925c86eee9a7ae023b`
