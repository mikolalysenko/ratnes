# Formal Semantics of the 6502 CPU (`crates/cpu`)

This document describes the layered AnTT specification of the Ricoh 2A03 NMOS 6502 core in
[`crates/cpu/specs/`](../crates/cpu/specs/), the proofs in
[`crates/cpu/proofs/`](../crates/cpu/proofs/), and how the Rattle implementation in
[`crates/cpu/src/`](../crates/cpu/src/) is tied end-to-end to them.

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

| File | Layer | Lines | Role |
|---|---|---:|---|
| [`specs/Lib.antt`](../crates/cpu/specs/Lib.antt) | Entry | 23 | Declares all spec modules and exports lowercase aliases (`specs.ops`, `specs.instructions`, `specs.cycles`, `specs.cycle_step`, `specs.refinement`, `specs.interrupts`, `specs.theorems`) for contracts in `crates/cpu/src/`. |
| [`specs/Ops.antt`](../crates/cpu/specs/Ops.antt) | 1 | 271 | Textbook mathematical definitions of flags, arithmetic (`ADC`, `SBC`), bitwise ops (`ORA`, `AND`, `EOR`), compares (`CMP`, `CPX`, `CPY`), `BIT`, shifts/rotates (`ASL`, `LSR`, `ROL`, `ROR`), `INC`/`DEC`, and branch conditions. |
| [`specs/Instructions.antt`](../crates/cpu/specs/Instructions.antt) | 2 | 727 | Architectural state (`Regs`, `Mem`, `State`), 16-bit address arithmetic and addressing modes (including `JMP (ind)` page-wrap bug), `decode_official` for all 151 official opcodes, `exec_instr`, `step_official`, `exec_irq`, `exec_nmi`, `exec_reset`, and numeric tag mappings (`mode_tag`, `op_tag`, `official_mode_ok`, `official_op_ok`). |
| [`specs/Cycles.antt`](../crates/cpu/specs/Cycles.antt) | 3 | 229 | `BusOp` (`Read addr` / `Write addr val`) and exact cycle-by-cycle `List BusOp` traces for every official instruction class and addressing mode (`trace_instr`, `trace_official`, `cycles_instr`), plus `trace_irq`, `trace_nmi`, and `trace_reset`. |
| [`specs/CycleStep.antt`](../crates/cpu/specs/CycleStep.antt) | 3 | 711 | Pure AnTT pin-level state machine (`Core`, `mk_core`, `core_matches`, `core_pins`, `core_clock_official`, `step_sys`, `run_cycles`) mirroring `Cpu::pins()` and `Cpu::clock()` under quiet lines (`rdy = true, reset = false, irq = false, nmi = false`), plus exported per-mode helpers for `modes.rt` and `interrupts.rt`. |
| [`specs/Refinement.antt`](../crates/cpu/specs/Refinement.antt) | 3→2 | 105 | Generic end-to-end refinement predicates (`PinOut`, `ImplRefinesPins`, `ImplRefinesClock`, `step_impl`, `run_impl_cycles`, `official_for_n`, `no_fetch_in_tail`, `ImplRefinesInstr`) tying any implementation satisfying `Cpu::pins` and `Cpu::clock`'s contracts to `CycleStep`, `Cycles`, and `Instructions`. |
| [`specs/Interrupts.antt`](../crates/cpu/specs/Interrupts.antt) | 3 | 121 | Mathematical specification of NMI rising-edge latching (`sample_lines_spec`), IRQ level/masking (`poll_spec`, `poll_or_spec`), priority (`finish_decision_spec`), hijacking (`hijack_spec`), RDY read-only stalling (`rdy_halts_cycle`), and the branch-delays-interrupt quirk (`rel_poll_on_step`). |
| [`specs/Theorems.antt`](../crates/cpu/specs/Theorems.antt) | Demo | 86 | Statements of three example theorems against the semantics (`ClcAdcImmTheorem`, `PhaPlaTheorem`, `TakenBranchNoCrossTheorem`). |

### Proof files

| File | Lines | What it proves |
|---|---:|---|
| [`proofs/Lib.antt`](../crates/cpu/proofs/Lib.antt) | 490 | Sets `auto` as `default_tactic`, re-exports `DecodeProofs`, and discharges the `ensures` goals for `ops::*`, `modes::*`, `interrupts::*`, `Cpu::pins`, and `Cpu::clock`. |
| [`proofs/Flags.antt`](../crates/cpu/proofs/Flags.antt) | 60 | Preserves `(p & 0x30) == 0x20` under `norm_p` and `set_flag` (pre-existing totality proofs). |
| [`proofs/OpsProofs.antt`](../crates/cpu/proofs/OpsProofs.antt) | 320 | Bridges `ops.rt`'s bit-manipulation code to `specs/Ops.antt`: `test_bit`, bit 7 vs. `v >= 128`, `with_flag` read-back, `ROL`/`ROR`, `ADC` overflow vs. `[-128, 127]`, `SBC` vs. `ADC(!val)`, plus `eff_bits_eq`, `sp_bits_eq`, `int_p_push_eq`, `bit_and_255_lt`, `bit_or_16_32_swap`, `rel_pc_lo_hi_eq`, `rel_same_page_eq`, and `rel_i32_eq`. |
| [`proofs/DecodeProofs.antt`](../crates/cpu/proofs/DecodeProofs.antt) | 66 | Proves `decode::addr_mode` and `decode::opcode_op` agree with `specs.instructions.decode_official` for all 151 official opcodes (`all_below 256 ... ≡ true = refl`) and `decode_official_is_exec`. |
| [`proofs/CycleProofs.antt`](../crates/cpu/proofs/CycleProofs.antt) | 3,033 | Proves the AnTT pin-level machine (`CycleStep.antt`) emits the exact `List BusOp` trace (`Cycles.antt`) and ends in `PhFetch` with the exact architectural state (`Instructions.antt`) for all 20 official addressing modes (`imp_cycles_ok`, `acc_cycles_ok`, `imm_cycles_ok`, `zp_cycles_ok`, `zpx_cycles_ok`, `zpy_cycles_ok`, `abs_cycles_ok`, `abx_cycles_ok`, `aby_cycles_ok`, `izx_cycles_ok`, `izy_cycles_ok`, `rel_*_cycles_ok`, `jmp_abs_cycles_ok`, `jmp_ind_cycles_ok`, `jsr_cycles_ok`, `rts_cycles_ok`, `rti_cycles_ok`, `push_cycles_ok`, `pull_cycles_ok`, `brk_cycles_ok`), unified in `official_cycles_ok`, plus `irq_cycles_ok`, `nmi_cycles_ok`, and `reset_cycles_ok`. |
| [`proofs/RefinementProofs.antt`](../crates/cpu/proofs/RefinementProofs.antt) | 887 | Proves `step_impl_refines_step_sys`, `run_impl_refines_run_cycles`, `no_fetch_to_official_for_n`, and `official_impl_eq_exec_instr` (combining `run_impl_refines_run_cycles` with `official_cycles_ok`), plus structural lemmas `exec_clock_preserves_mode_op`, `exec_clock_with_ik`, and `exec_clock_nj`. |
| [`proofs/InterruptProofs.antt`](../crates/cpu/proofs/InterruptProofs.antt) | 92 | Proves all 14 control-line properties: `nmi_ignores_i_flag`, `irq_masked_when_i_set`, `nmi_priority_over_irq`, `irq_taken_when_no_nmi`, `no_int_returns_to_fetch`, `nmi_edge_only`, `reset_not_hijackable`, `irq_hijacked_by_nmi`, `rdy_ignored_on_writes`, `reset_overrides_rdy`, `branch_same_page_no_step2_poll`, `branch_cross_polls_step1_and_step3`, `poll_or_monotone_nmi`, and `poll_or_monotone_irq`. |
| [`proofs/Theorems.antt`](../crates/cpu/proofs/Theorems.antt) | 92 | Proves `ClcAdcImmTheorem`, `PhaPlaTheorem`, and `TakenBranchNoCrossTheorem`. |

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

## The refinement relation (as written)

The abstraction function from a `Cpu` value's 18 architectural and sequencer fields to
`specs.CycleStep.Core` (omitting line-sampling latches and unofficial-opcode magic constants) is
defined in [`crates/cpu/specs/CycleStep.antt`](../crates/cpu/specs/CycleStep.antt):

```antt
abbrev pub mk_core :
    ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → CpuPhase → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Bool → CpuIntKind → Bool → Core
mk_core a x y s p pc phase opcode mode op step ptr addr_lo addr_hi bus_d crossed int_kind vec_nmi =
    record {
      a = a; x = x; y = y; s = s; p = p; pc = pc;
      phase = phase; opcode = opcode; mode = mode; op = op; step = step;
      ptr = ptr; addr_lo = addr_lo; addr_hi = addr_hi; bus_data = bus_d;
      crossed = crossed; int_kind = int_kind; vec_nmi = vec_nmi;
    }

abbrev pub core_matches :
    ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → CpuPhase → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Bool → CpuIntKind → Bool
    → Core → Type 0
core_matches a x y s p pc phase opcode mode op step ptr addr_lo addr_hi bus_d crossed int_kind vec_nmi c =
    mk_core a x y s p pc phase opcode mode op step ptr addr_lo addr_hi bus_d crossed int_kind vec_nmi ≡ c
```

The single-cycle and multi-cycle refinement predicates in
[`crates/cpu/specs/Refinement.antt`](../crates/cpu/specs/Refinement.antt) mirror the exact `ensures`
contracts proved on `Cpu::pins` and `Cpu::clock` in [`crates/cpu/src/lib.rt`](../crates/cpu/src/lib.rt):

```antt
-- Exact single-cycle contract proved for `Cpu::pins` in `crates/cpu/src/lib.rt`.
-- Note: on reads (`write = false`), `pin_data` is unspecified on real hardware.
abbrev pub ImplRefinesPins : {S : Type 0} → (S → Core) → (S → PinOut) → Type 0
ImplRefinesPins {S = S} abs pins =
    (s : S) → official_pins_ok (abs s).mode (abs s).op ≡ true
    → let p = pins s in
      let bus = core_pins (abs s) in
      (p.addr ≡ bus_addr bus)
      × (p.write ≡ bus_write bus)
      × (p.write ≡ true → p.pin_data ≡ bus_data bus)

-- Exact single-cycle contract proved for `Cpu::clock` in `crates/cpu/src/lib.rt`
-- under quiet control lines (`rdy = true, reset = false, irq = false, nmi = false`).
abbrev pub ImplRefinesClock : {S : Type 0}
    → (S → Core) → (S → Type 0) → (S → ℕ → S) → Type 0
ImplRefinesClock {S = S} abs quiet_latches clock =
    (s : S) (d : ℕ)
    → quiet_latches s
    → ((abs s).phase ≡ PhJammed → ⊥)
    → ((abs s).phase ≡ PhExec → is_official_exec (abs s).mode (abs s).op ≡ true)
    → ((abs s).phase ≡ PhFetch → is_official_opcode d ≡ true)
    → let s' = clock s d in
      (abs s' ≡ core_clock_official (abs s) d)
      × quiet_latches s'
      × ((abs s').phase ≡ PhExec → is_official_exec (abs s').mode (abs s').op ≡ true)

abbrev pub ImplRefinesInstr : {S : Type 0}
    → (S → Core) → (S → Type 0) → (S → PinOut) → (S → ℕ → S)
      → S → Regs → Mem → Instr → Type 0
ImplRefinesInstr abs quiet_latches pins clock s r m instr =
    let st : State = record { regs = r; mem = m } in
    let out = run_impl_cycles pins clock (cycles_instr st instr) s m in
    (out.0 ≡ trace_instr st instr)
    × ((abs out.1.0).phase ≡ PhFetch)
    × (core_regs (abs out.1.0) ≡ (exec_instr st instr).regs)
    × (out.1.1 ≡ (exec_instr st instr).mem)
    × quiet_latches out.1.0
```

In [`crates/cpu/src/lib.rt`](../crates/cpu/src/lib.rt), `quiet_latches` is instantiated as:

```
reset_prev ≡ false × rdy_dropped ≡ false × nmi_pending ≡ false
× irq_line ≡ false × run_nmi ≡ false × run_irq ≡ false
```

with quiet external control lines `rdy ≡ true × reset ≡ false × irq ≡ false × nmi ≡ false`.
`Cpu::pins` matches `core_pins` (checking `addr`, `write`, and `data` when `write ≡ true`; on
reads, `Pins.data` is unspecified on real hardware). `Cpu::clock` maps related states to related
states, preserves `quiet_latches`, and preserves `is_official_exec` whenever the next phase is
`Phase::Exec`.

## How the code is tied to the specification

No computational code was changed; only `ensures` clauses were added:

- [`src/ops.rt`](../crates/cpu/src/ops.rt): `norm_p`, `set_flag`, `set_nz`, `adc`, `cmp`, `asl`,
  `lsr`, `rol`, `ror`, `exec_read`, `exec_rmw`, `store_val`, `exec_imp`, and `branch_taken`.
- [`src/decode.rt`](../crates/cpu/src/decode.rt): `addr_mode` and `opcode_op`.
- [`src/modes.rt`](../crates/cpu/src/modes.rt): `read`, `write`, `eff`, `sp`, `exec_pins`,
  `exec_clock`, and all per-mode helpers (`zp_*`, `zpi_*`, `abs_*`, `abi_*`, `izx_*`, `izy_*`,
  `rel_clock`, `jmp_ind_clock`, `jsr_clock`, `rts_clock`, `rti_clock`, `special_pins`,
  `special_clock`).
- [`src/interrupts.rt`](../crates/cpu/src/interrupts.rt): `sample_lines`, `poll`, `poll_or`,
  `finish_instruction`, `vector_low`, `int_pins`, `int_clock`, `jam_pins`, and `jam_clock`.
- [`src/lib.rt`](../crates/cpu/src/lib.rt): `Cpu::pins` and `Cpu::clock` (under quiet lines and
  quiet latches; `Cpu::power_on` retains its existing `bit_and result.p 0x30 ≡ 0x20` contract).

## Coverage

### End-to-end instruction and sequence status

| Group / Mode | Opcodes | Count | Status | Theorem chain |
|---|---|---:|---|---|
| **Official `IMP`** (`BRK` excluded below) | `CLC`, `CLD`, `CLI`, `CLV`, `DEX`, `DEY`, `INX`, `INY`, `NOP`, `SEC`, `SED`, `SEI`, `TAX`, `TAY`, `TSX`, `TXA`, `TXS`, `TYA` (`$18,$D8,$58,$B8,$CA,$88,$E8,$C8,$EA,$38,$F8,$78,$AA,$A8,$BA,$8A,$9A,$98`) | 18 | **End-to-end proved** (code ≡ cycle model ≡ instruction semantics) | `Cpu::pins`/`Cpu::clock` → `imp_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `ACC`** | `ASL A`, `LSR A`, `ROL A`, `ROR A` (`$0A,$4A,$2A,$6A`) | 4 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `acc_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `IMM`** | `ADC`, `AND`, `CMP`, `CPX`, `CPY`, `EOR`, `LDA`, `LDX`, `LDY`, `ORA`, `SBC` (`$69,$29,$C9,$E0,$C0,$49,$A9,$A2,$A0,$09,$E9`) | 11 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `imm_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `ZP`** (read, store, RMW) | `ADC`, `AND`, `BIT`, `CMP`, `CPX`, `CPY`, `EOR`, `LDA`, `LDX`, `LDY`, `ORA`, `SBC`, `STA`, `STX`, `STY`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 21 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `zp_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `ZPX`** (read, store, RMW) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `LDY`, `ORA`, `SBC`, `STA`, `STY`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 16 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `zpx_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `ZPY`** (read, store; no official RMW) | `LDX` (`$B6`), `STX` (`$96`) | 2 | **End-to-end proved** (`decode_zpy_not_rmw` rules out RMW) | `Cpu::pins`/`Cpu::clock` → `zpy_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `ABS`** (read, store, RMW) | `ADC`, `AND`, `BIT`, `CMP`, `CPX`, `CPY`, `EOR`, `LDA`, `LDX`, `LDY`, `ORA`, `SBC`, `STA`, `STX`, `STY`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 21 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `abs_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `ABX`** (read, store, RMW) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `LDY`, `ORA`, `SBC`, `STA`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 15 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `abx_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `ABY`** (read, store) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `LDX`, `ORA`, `SBC`, `STA` | 9 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `aby_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `IZX`** (read, store) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `ORA`, `SBC`, `STA` | 8 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `izx_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `IZY`** (read, store) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `ORA`, `SBC`, `STA` | 8 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `izy_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `REL`** (not taken, taken same page, taken cross) | `BCC`, `BCS`, `BEQ`, `BMI`, `BNE`, `BPL`, `BVC`, `BVS` (`$90,$B0,$F0,$30,$D0,$10,$50,$70`) | 8 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `rel_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `JMP abs`** | `JMP $nnnn` (`$4C`) | 1 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `jmp_abs_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `JMP ind`** (with page-wrap bug) | `JMP ($nnnn)` (`$6C`) | 1 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `jmp_ind_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `JSR`** | `JSR $nnnn` (`$20`) | 1 | **End-to-end proved** (when `pc+2` does not alias the two stack push addresses) | `Cpu::pins`/`Cpu::clock` → `jsr_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `RTS`** | `RTS` (`$60`) | 1 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `rts_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `RTI`** | `RTI` (`$40`) | 1 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `rti_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `PUSH`** | `PHA` (`$48`), `PHP` (`$08`) | 2 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `push_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `PULL`** | `PLA` (`$68`), `PLP` (`$28`) | 2 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `pull_cycles_ok` → `official_impl_eq_exec_instr` |
| **Official `BRK`** | `BRK` (`$00`) | 1 | **End-to-end proved** | `Cpu::pins`/`Cpu::clock` → `brk_cycles_ok` → `official_impl_eq_exec_instr` |
| **Total official opcodes** (includes all **110** opcodes executed by Super Mario Bros.) | All 20 official modes | **151** | **End-to-end proved** | `official_cycles_ok` + `official_impl_eq_exec_instr` |
| **`IRQ`, `NMI`, `RESET`** (7 cycles each) | Hardware sequences | — | **Model-proved + per-cycle code-refined** (not yet composed into a single multi-cycle `ImplRefinesInt` theorem) | `int_pins`/`int_clock`/`Cpu::pins`/`Cpu::clock` + `irq_cycles_ok`/`nmi_cycles_ok`/`reset_cycles_ok` |
| **Interrupt polling, hijacking, branch-delays-interrupt, RDY** | Control-line logic | — | **Model-proved** (`InterruptProofs.antt`) + `sample_lines`/`poll`/`poll_or`/`finish_instruction` proved against `src/interrupts.rt` | `specs/Interrupts.antt` + `proofs/InterruptProofs.antt` |
| **Unofficial opcodes** (`LAX`, `SAX`, `DCP`, `ISC`, `SLO`, `RLA`, `SRE`, `RRA`, `ANC`, `ALR`, `ARR`, `ANE`, `LXA`, `SBX`, `LAS`, `SHA`, `SHX`, `SHY`, `TAS`, `JAM`, extra `NOP`s, `$EB` `SBC`) | Remaining opcode bytes | **105** | **Not yet specified or proved** (`decode_official` returns `none`) | — |

Two explicit hypotheses remain on `RefinementProofs.official_impl_eq_exec_instr`:

1. **Non-aliasing for `MJsr` (`$20`):** `exec_instr` reads the operand high byte `m (wrap16_add r.pc 2)`
   before pushing the return address, whereas the hardware reads it on cycle 6 after pushing
   `PCH` and `PCL`. Therefore `jsr_cycles_ok` (and `official_cycles_ok` / `official_impl_eq_exec_instr`)
   assume `(wrap16_add r.pc 2 ≡ stack_addr r.s → ⊥) × (wrap16_add r.pc 2 ≡ stack_addr (push_s r.s) → ⊥)`.
2. **`official_for_n (cycles_instr st instr) (fetch_core r) m`:** states that no cycle during the
   instruction's run enters `PhFetch` on an unofficial opcode. (It can be discharged from the
   boolean check `no_fetch_in_tail` via `no_fetch_to_official_for_n`.)

### Layer 1: Operations (`src/ops.rt` ↔ `specs/Ops.antt`)

All official operations (`norm_p`, `set_flag`, `set_nz`, `ADC`, `SBC`, `ORA`, `AND`, `EOR`, `CMP`,
`CPX`, `CPY`, `BIT`, `ASL`, `LSR`, `ROL`, `ROR`, `INC`, `DEC`, `LDA`, `LDX`, `LDY`, `STA`, `STX`,
`STY`, `INX`, `INY`, `DEX`, `DEY`, `TAX`, `TAY`, `TSX`, `TXA`, `TXS`, `TYA`, `CLC`, `CLD`, `CLI`,
`CLV`, `SEC`, `SED`, `SEI`, `NOP`, and all 8 branch conditions) are specified and proved against
`src/ops.rt`. Unofficial operations are not yet specified.

### Example theorems (`specs/Theorems.antt` / `proofs/Theorems.antt`)

| Theorem | Statement | Status |
|---|---|---|
| `ClcAdcImmTheorem` | `CLC; ADC #n` sets `A = (A + n) mod 256`, `C = (A + n ≥ 256)`, `V = signed8(A)+signed8(n) ∉ [-128,127]`, `Z`/`N` from result, preserves `X`/`Y`/`S`, advances `PC` by 3. | Stated and proved |
| `PhaPlaTheorem` | `PHA; PLA` (when `wrap16_add pc 1 ≠ stack_addr s`) leaves `A`/`X`/`Y`/`S` unchanged, sets `Z`/`N` from `A`, advances `PC` by 2. | Stated and proved |
| `TakenBranchNoCrossTheorem` | Any taken branch without page cross takes 3 cycles and jumps to `branch_target ((pc + 2) mod 65536) offset`. | Stated and proved |

## Proof size and what is not yet proved

- **Size:** 2,273 lines of specification across 8 files in `crates/cpu/specs/` and 5,040 lines of
  proofs across 8 files in `crates/cpu/proofs/` (including 60 pre-existing lines in `Flags.antt`),
  plus `ensures` clauses in `src/ops.rt`, `src/decode.rt`, `src/modes.rt`, `src/interrupts.rt`,
  and `src/lib.rt`.
- **What is not yet proved:**
  1. Discharging `official_for_n (cycles_instr st instr) (fetch_core r) m` automatically inside
     `RefinementProofs.official_impl_eq_exec_instr` via `no_fetch_in_tail` (eliminating that premise
     for callers).
  2. Composing `int_pins`/`int_clock`/`Cpu::pins`/`Cpu::clock` with `irq_cycles_ok`, `nmi_cycles_ok`,
     and `reset_cycles_ok` into a multi-cycle `ImplRefinesInt` theorem, and tying non-quiet line
     inputs (`rdy = false`, rising `reset`, `irq`, `nmi`, hijacking) directly into `Cpu::clock`'s
     contract rather than only the model-level `specs/Interrupts.antt` + `proofs/InterruptProofs.antt`.
  3. Unofficial opcodes (105 opcode bytes; Super Mario Bros. executes 110 official opcodes and no
     unofficial one).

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
