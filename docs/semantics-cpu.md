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
- https://www.nesdev.org/wiki/CPU_unofficial_opcodes
- https://www.nesdev.org/wiki/Programming_with_unofficial_opcodes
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
| [`specs/Lib.antt`](../crates/cpu/specs/Lib.antt) | Entry | 63 | Declares all spec modules and exports lowercase aliases (`specs.ops`, `specs.instructions`, `specs.cycles`, `specs.bus`, `specs.cycle_step`, `specs.refinement`, `specs.interrupts`, `specs.live`, `specs.theorems`, `specs.unofficial`) plus the savestate codec re-exports for contracts in `crates/cpu/src/`. |
| [`specs/Ops.antt`](../crates/cpu/specs/Ops.antt) | 1 | 471 | Textbook mathematical definitions of flags, arithmetic (`ADC`, `SBC`), bitwise ops (`ORA`, `AND`, `EOR`), compares (`CMP`, `CPX`, `CPY`), `BIT`, shifts/rotates (`ASL`, `LSR`, `ROL`, `ROR`), `INC`/`DEC`, branch conditions, Batch 1 unofficial combined ops (`LAX`, `SAX`, `SLO`, `RLA`, `SRE`, `RRA`, `DCP`, `ISC`/`ISB`), Batch 2 stable immediate ops (`ANC`, `ALR`, `ARR`, `AXS`/`SBX`), and Batch 3 unstable ops (`ANE`, `LXA`, `LAS`, `SHA`, `SHY`, `SHX`, `TAS`, with explicit magic-value and `rdy_dropped` parameters). |
| [`specs/Instructions.antt`](../crates/cpu/specs/Instructions.antt) | 2 | 742 | Architectural state (`Regs`, `Mem`, `State`), 16-bit address arithmetic and addressing modes (including `JMP (ind)` page-wrap bug), `decode_official` for all 151 official opcodes, `exec_instr` (with `MJsr` reading `b2` from `m2` after both pushes), `step_official`, `exec_irq`, `exec_nmi`, `exec_reset`, and numeric tag mappings (`mode_tag`, `op_tag`, `official_mode_ok`, `official_op_ok`). |
| [`specs/Cycles.antt`](../crates/cpu/specs/Cycles.antt) | 3 | 230 | `BusOp` (`Read addr` / `Write addr val`) and exact cycle-by-cycle `List BusOp` traces for every official instruction class and addressing mode (`trace_instr`, `trace_official`, `cycles_instr`), plus `trace_irq`, `trace_nmi`, and `trace_reset`. |
| [`specs/Bus.antt`](../crates/cpu/specs/Bus.antt) | 3→2 | 355 | Stateful bus abstraction (`BusModel B`, `BoundedMem`), per-cycle read oracle (`oracle_of_impl`, `step_core_oracle`, `run_core_oracle`), bus-oracle traces and register transitions (`trace_instr_bus`, `exec_instr_bus`, `cycles_instr_bus`, `exec_nmi_bus`, `exec_irq_bus`, `exec_reset_bus`), `BusInstrOk`, and R1 `interim` predicates (`is_stack_addr`, `nonfinal_writes_transient`). |
| [`specs/CycleStep.antt`](../crates/cpu/specs/CycleStep.antt) | 3 | 1,118 | Pure AnTT pin-level state machine (`Core`, `mk_core`, `core_matches`, `core_pins`, `core_pins_data_exact`, `core_clock_official`, `step_sys`, `run_cycles`) mirroring `Cpu::pins()` and `Cpu::clock()`, exported per-mode helpers, plus `unfoldable` wrapper predicates (`cpu_pins_refines`, `cpu_pins_exact` + `cpu_pins_exact_eq`, `cpu_clock_refines`, `cpu_clock_rdy_refines`, `cpu_clock_rdy_write_refines`, `cpu_clock_nmi_edge_refines`) and their `_elim` lemmas. It also defines what a held read leaves in the registers (`hold_core`). |
| [`specs/Held.antt`](../crates/cpu/specs/Held.antt) | 3 | 509 | What follows from that definition; see [What a held read does](#what-a-held-read-does). |
| [`specs/Refinement.antt`](../crates/cpu/specs/Refinement.antt) | 3→2 | 105 | Generic pure-memory refinement predicates (`PinOut`, `ImplRefinesPins`, `ImplRefinesClock`, `step_impl`, `run_impl_cycles`, `official_for_n`, `no_fetch_in_tail`, `ImplRefinesInstr`). |
| [`specs/Interrupts.antt`](../crates/cpu/specs/Interrupts.antt) | 3 | 265 | Mathematical specification of NMI rising-edge latching (`sample_lines_spec`), IRQ level/masking (`poll_spec`, `poll_or_spec`), priority (`finish_decision_spec`), hijacking (`hijack_spec`), RDY read-only stalling (`rdy_halts_cycle`), the latches after a held read (`hold_lat`), the branch-delays-interrupt quirk (`rel_poll_on_step`), the 1-instruction `CLI`/`SEI`/`PLP` delay vs. immediate `RTI` (`poll_before_p_update`, `poll_after_p_update`), plus `unfoldable` code-tied predicates (`poll_decision_eq`, `poll_clock_decision_eq`, `hijack_step_ok`, `rel_no_poll_eq`, `rel_no_poll_clock_eq`). |
| [`specs/Live.antt`](../crates/cpu/specs/Live.antt) | 3 | 268 | Live-line single-cycle and multi-cycle semantics for arbitrary `RDY`, `NMI`, and `IRQ` (`reset = false`, `reset_prev = false`): `LiveCpu`, `LiveCycle`, `is_fetch`, `finish_live`, `exec_clock_live`, `int_clock_live`, `live_step_granted`, `live_step_official`, `live_run`, `live_run_raw`, `nmi_latch_after`, `irq_line_after`, `boundary_from_lat`, and `unfoldable` wrapper predicates `live_exec_ok` (+ `_elim`), `live_int_ok` (+ `_elim`), and `cpu_clock_live_refines` (+ `_elim`). |
| [`specs/Theorems.antt`](../crates/cpu/specs/Theorems.antt) | Demo | 88 | Statements of three example theorems against the semantics (`ClcAdcImmTheorem`, `PhaPlaTheorem`, `TakenBranchNoCrossTheorem`). |
| [`specs/Unofficial.antt`](../crates/cpu/specs/Unofficial.antt) | 2–3 | 1,459 | Batch 1 + Batch 2 stable unofficial opcodes (85 opcodes: `LAX`, `SAX`, `SLO`, `RLA`, `SRE`, `RRA`, `DCP`, `ISC`/`ISB`, 27 `NOP`s, `$EB` `SBC`, `ANC`, `ALR`, `ARR`, `AXS`/`SBX`): `UnoffOp`, `UnoffInstr`, `decode_unofficial`, `exec_unoff_instr`, `step_unofficial`, pure-memory and bus-oracle cycle traces (`trace_unoff_instr`, `trace_unoff_instr_bus`, `exec_unoff_instr_bus`), pin-level transition model (`exec_clock_unoff`, `core_clock_unoff`, `run_cycles_unoff`, `run_core_oracle_unoff`), refinement predicates, and opaque `ensures unoff` wrappers; plus Batch 3 (20 opcodes: 12 `JAM` + 8 unstable `ANE`/`LXA`/`LAS`/`SHA`/`TAS`/`SHY`/`SHX`): `ExtraOp`, `ExtraInstr`, `decode_extra`, `is_jam_opcode`, `is_extra_opcode`, `is_specified_opcode` (all 256 opcodes), `jam_trace`, `jam_clock_spec`, `exec_extra_instr`, `trace_extra_instr`, `prepare_sh_store_spec`, `exec_clock_extra`, `core_clock_extra`, and opaque `ensures batch3` wrappers (`prepare_sh_store_ok`, `exec_clock_extra_ok`, `cpu_clock_extra_op_refines`). |
| [`specs/Block.antt`](../crates/cpu/specs/Block.antt) | 3 | 439 | What a run of whole instructions means: plain memory (`plain`, `read`, `takes`), a cycle on it (`step`, `steps`), where a run may begin (`may_start`) and what `block::run` promises (`Runs`). |
| [`specs/BlockStage.antt`](../crates/cpu/specs/BlockStage.antt) | 3 | 490 | The same cycles on a `Core`, for the contracts of the functions inside `block.rt`. Other crates need only `Block`. |
| [`specs/BlockStir.antt`](../crates/cpu/specs/BlockStir.antt) | 3 | 233 | What `stir.rt` promises: that the rounds of a waiting loop, taken at once, leave what they leave one by one. |
| [`specs/ClockHolds.antt`](../crates/cpu/specs/ClockHolds.antt) | 3 | 976 | The converse of `ClockFn`: what `cpu_clock_fn` gives keeps every promise of `Cpu::clock`, for the cycles that a run of `Block` may have. |
| [`specs/Plain.antt`](../crates/cpu/specs/Plain.antt) | 3 | 192 | Plain memory by where an access goes, for a caller that has to say what its map holds. |
| [`specs/Codec.antt`](../crates/cpu/specs/Codec.antt) | Codec | 101 | Reusable binary codec primitives (copied verbatim from `crates/apu`). |
| [`specs/StateCodec.antt`](../crates/cpu/specs/StateCodec.antt) | Codec | 170 | Savestate and key codec specification for `Cpu`. |

### Proof files

| File | Lines | What it proves |
|---|---:|---|
| [`proofs/Lib.antt`](../crates/cpu/proofs/Lib.antt) | 1,258 | Sets `auto` as `default_tactic`, re-exports `DecodeProofs`, `ExtraContracts`, `LiveContracts`, `UnofficialContracts`, `GrantedProofs`, and `InterimProofs`, and discharges the `ensures` goals for `ops::*`, `modes::*`, `interrupts::*` (including `poll`, `poll_or`, and `hijack`), `Cpu::pins` (`cpu_pins_refines` + `cpu_pins_exact`), `Cpu::clock` (quiet step, RDY read stall, RDY write pass-through, NMI edge deferral, `hijack`, `poll_i`, `rel_no_poll`), and savestate codec goals. |
| [`proofs/Flags.antt`](../crates/cpu/proofs/Flags.antt) | 60 | Preserves `(p & 0x30) == 0x20` under `norm_p` and `set_flag` (pre-existing totality proofs). |
| [`proofs/OpsProofs.antt`](../crates/cpu/proofs/OpsProofs.antt) | 434 | Bridges `ops.rt`'s bit-manipulation code to `specs/Ops.antt`: `test_bit` (including `test_bit_4`), bit 7 vs. `v >= 128`, `with_flag` read-back, `ROL`/`ROR`, `ADC` overflow vs. `[-128, 127]`, `SBC` vs. `ADC(!val)`, flag-composition lemmas for unofficial RMW ops (`set_nz_p_with_flag_c_idemp`, `flag_c_ror_p`, `adc_p_ror_p`), plus `eff_bits_eq`, `sp_bits_eq`, `int_p_push_eq`, `bit_and_255_lt`, `bit_or_16_32_swap`, `rel_pc_lo_hi_eq`, `rel_same_page_eq`, and `rel_i32_eq`. |
| [`proofs/DecodeProofs.antt`](../crates/cpu/proofs/DecodeProofs.antt) | 66 | Proves `decode::addr_mode` and `decode::opcode_op` agree with `specs.instructions.decode_official` for all 151 official opcodes (`all_below 256 ... ≡ true = refl`) and `decode_official_is_exec`. |
| [`proofs/CycleProofs.antt`](../crates/cpu/proofs/CycleProofs.antt) | 3,030 | Proves the AnTT pin-level machine (`CycleStep.antt`) emits the exact `List BusOp` trace (`Cycles.antt`) and ends in `PhFetch` with the exact architectural state (`Instructions.antt`) for all 20 official addressing modes (now with **no** `MJsr` non-aliasing premise), unified in `official_cycles_ok`, plus `irq_cycles_ok`, `nmi_cycles_ok`, and `reset_cycles_ok`. |
| [`proofs/BusProofs.antt`](../crates/cpu/proofs/BusProofs.antt) | 1,880 | Proves `run_impl_bus_refines_run_core_oracle`, `no_fetch_to_official_for_n_oracle`, `oracle_of_impl_lt`, all 20 official mode theorems (`imp_acc_oracle_ok`..`brk_oracle_ok`), `oracle_cycles_ok`, `official_impl_bus_eq_exec_instr` (arbitrary stateful `BusModel B`, **no** `official_for_n` premise, **no** `MJsr` premise), plus 7-cycle `nmi_impl_bus_eq_exec_nmi`, `irq_impl_bus_eq_exec_irq`, and `reset_impl_bus_eq_exec_reset`. |
| [`proofs/InterimProofs.antt`](../crates/cpu/proofs/InterimProofs.antt) | 197 | Proves R1 `interim`: `stack_addr_is_stack`, `stack_addr_mod_2048`, `interim_access_tail_ok`, `interim_instr_bus_ok` (all 20 official modes / 151 opcodes), `interim_nmi_ok`, `interim_irq_ok`, and `interim_reset_ok`. |
| [`proofs/GrantedProofs.antt`](../crates/cpu/proofs/GrantedProofs.antt) | 388 | Proves granted-cycle execution with interleaved RDY read stalls that leave the registers as they are (`run_with_stalls_eq_run_core_oracle`, `{official,nmi,irq,reset}_with_stalls_eq_exec_*`, with the premise `stalls_keep`), one cycle of `Cpu::clock` with any stall (`cpu_clock_granted_or_stalled`), and static-`Mem` bridges (`jsr_pc_high_safe_non_alias`, `mem_write_stack_ne_vec`, `exec_{nmi,irq,reset}_bus_eq_exec_*`, `oracle_agrees_with_mem`, `exec_instr_bus_eq_exec_instr_mem`). |
| [`proofs/RefinementProofs.antt`](../crates/cpu/proofs/RefinementProofs.antt) | 890 | Proves `step_impl_refines_step_sys`, `run_impl_refines_run_cycles`, `no_fetch_to_official_for_n`, and `official_impl_eq_exec_instr` (pure memory, **no** `MJsr` premise), plus structural lemmas `exec_clock_preserves_mode_op`, `exec_clock_with_ik`, and `exec_clock_nj`. |
| [`proofs/CpuRefinement.antt`](../crates/cpu/proofs/CpuRefinement.antt) | 427 | Instantiates the refinement theorems on `crates/cpu`'s concrete types (`Cpu`, `Pins`, `Lines`): `cpu_official_bus_eq_exec_instr`, `cpu_nmi_bus_eq_exec_nmi`, `cpu_irq_bus_eq_exec_irq`, `cpu_reset_bus_eq_exec_reset`, `cpu_rdy_held_reads_again`, `cpu_rdy_stall_repeats_read`, `cpu_nmi_edge_exec_deferred`, `cpu_nmi_pending_survives_fetch`, `mem_bus_model` (`step_impl_bus_mem_eq`, `run_impl_bus_mem_eq`), and `cpu_official_mem_eq_exec_instr`. |
| [`proofs/HoldContracts.antt`](../crates/cpu/proofs/HoldContracts.antt) | 205 | Proves the contracts of `hold.rt`, and that `Cpu::clock` hands them on in a held cycle. |
| [`proofs/InterruptProofs.antt`](../crates/cpu/proofs/InterruptProofs.antt) | 140 | Proves 19 control-line properties: the original 14 plus `nmi_edge_deferred_to_next_instr`, `cli_plp_delays_irq_enable`, `sei_plp_delays_irq_mask`, `rti_clears_i_takes_effect_immediately`, and `rti_sets_i_takes_effect_immediately`. |
| [`proofs/LiveContracts.antt`](../crates/cpu/proofs/LiveContracts.antt) | 1,400 | Discharges all 30 `ensures live` contract goals (`interrupts-int_clock-returns-clause-live`, `modes-exec_clock-returns-clause-live`, all 25 `modes-*-returns-clause-live`, `impl-Cpu-clock-returns-then-reset_edge-clause-live`, `impl-Cpu-clock-returns-then-not-write-clause-live`, and `impl-Cpu-clock-returns-clause-live`), proved at `2447f6e4cf60569ca8c5fc509873c3d9551d692b`. |
| [`proofs/Theorems.antt`](../crates/cpu/proofs/Theorems.antt) | 92 | Proves `ClcAdcImmTheorem`, `PhaPlaTheorem`, and `TakenBranchNoCrossTheorem`. |
| [`proofs/UnofficialContracts.antt`](../crates/cpu/proofs/UnofficialContracts.antt) | 995 | Discharges all 24 `ensures unoff` contract goals (`decode::{addr_mode, opcode_op}`, `ops::{exec_read, exec_rmw}`, `modes::exec_clock`, all 16 mode helpers `{zp, zpi, abs, izx}_{r, w, rmw}`, `{abi, izy}_{r, rmw}`, and `Cpu::clock`'s three return paths). |
| [`proofs/UnofficialProofs.antt`](../crates/cpu/proofs/UnofficialProofs.antt) | 3,354 | Proves `unoff_disjoint_official`, `decode_unoff_is_exec`, `exec_clock_unoff_preserves_mode_op`, `step_unoff_preserves_not_jammed`, concrete `Cpu` adapters (`cpu_pins_exact_refines`, `cpu_clock_unoff_contract_refines`), pure-memory `unoff_cycles_ok` / `unoff_impl_eq_exec_instr` / `cpu_unoff_mem_eq_exec_instr`, stateful bus-oracle `unoff_oracle_cycles_ok` / `unoff_impl_bus_eq_exec_instr` / `cpu_unoff_bus_eq_exec_instr`, and R1 `interim` (`unoff_interim_instr_bus_ok`) for all 52 Batch 1 unofficial opcodes. |
| [`proofs/Codec.antt`](../crates/cpu/proofs/Codec.antt) | 157 | Proofs for codec primitives. |
| `proofs/Block*.antt` (31 files) | 12,040 | Proves the contracts of `block.rt`, `block_ops.rt` and `stir.rt`; see [Whole instructions at once](#whole-instructions-at-once-cpublock). |
| [`proofs/StateCodec.antt`](../crates/cpu/proofs/StateCodec.antt) | 97 | Round-trip and key-injectivity proofs for `Cpu`'s savestate codec. |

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
reads, `Pins.data` is unspecified on real hardware). `Cpu::clock`'s `ensures` clause is a
three-part conjunction wrapped in `unfoldable` predicates in
[`specs/CycleStep.antt`](../crates/cpu/specs/CycleStep.antt) (keeping downstream proof contexts
such as `crates/nes`'s `Nes::cycle` clean):

1. `cpu_clock_refines`: under quiet lines and quiet latches, maps related states to related
   states via `core_clock_official`, preserves `quiet_latches`, and preserves `is_official_exec`
   whenever the next phase is `Phase::Exec`.
2. `cpu_clock_rdy_refines`: while `rdy = false` and `reset = false` on a read cycle, turns
   `Core` into `hold_core` of it, preserves `run_nmi`/`run_irq`, and continues sampling
   interrupt lines, with `hold_irq_line` for the IRQ detector. The next cycle reads again. In most
   cycles `hold_core` changes nothing, and `Cpu::pins` repeats the same address;
   [What a held read does](#what-a-held-read-does) lists the others.
3. `cpu_clock_nmi_edge_refines`: (a) on a `PhExec` cycle with no previously pending NMI/IRQ,
   `exec_clock` runs before `sample_lines`, so a rising NMI edge during an instruction's last
   cycle finishes into `PhFetch` while setting `nmi_pending = true`; (b) on a `PhFetch` cycle
   with `nmi_pending = true`, the latch survives the opcode fetch regardless of `lines.nmi`.

### Concrete `Cpu` instantiation (and what AnTT quantifies over)

[`proofs/CpuRefinement.antt`](../crates/cpu/proofs/CpuRefinement.antt) instantiates the general
theorems on `crates/cpu`'s own `Cpu`, `Pins`, and `Lines` types (`abs_cpu`, `pin_out_of_pins`,
`cpu_quiet_latches`, `cpu_quiet_lines`) via `cpu_pins_contract_refines` and
`cpu_clock_contract_refines`. Because `Cpu::pins(&self)` and `Cpu::clock(&mut self, data, lines)`
are Rust-dialect methods taking `&self`/`&mut self`, AnTT theorems cannot reference them directly
as pure functions; instead, the concrete theorems quantify over pure functions
`pins_fn : Cpu → Pins` and `clock_fn : Cpu → ℕ → Lines → Cpu` satisfying the exact `unfoldable`
`ensures` predicates proved on `Cpu::pins` and `Cpu::clock` in `src/lib.rt`.

## How the code is tied to the specification

No computational code was changed; only `ensures` clauses were added (and an unused `ph0` binding
was removed from `finish_instruction`):

- [`src/ops.rt`](../crates/cpu/src/ops.rt): `norm_p`, `set_flag`, `set_nz`, `adc`, `cmp`, `asl`,
  `lsr`, `rol`, `ror`, `exec_read`, `exec_rmw`, `store_val`, `exec_imp`, and `branch_taken`.
- [`src/decode.rt`](../crates/cpu/src/decode.rt): `addr_mode` and `opcode_op`.
- [`src/modes.rt`](../crates/cpu/src/modes.rt): `read`, `write`, `eff`, `sp`, `exec_pins`,
  `exec_clock`, and all per-mode helpers (`zp_*`, `zpi_*`, `abs_*`, `abi_*`, `izx_*`, `izy_*`,
  `rel_clock`, `jmp_ind_clock`, `jsr_clock`, `rts_clock`, `rti_clock`, `special_pins`,
  `special_clock`).
- [`src/interrupts.rt`](../crates/cpu/src/interrupts.rt): `sample_lines`, `poll`, `poll_or`, and
  `finish_instruction` carry `ensures` clauses referencing `specs.interrupts.{sample_lines_spec,
  poll_spec, poll_or_spec, finish_decision_spec}` directly. `vector_low`, `int_pins`, `int_clock`,
  `hold_vector`,
  `jam_pins`, and `jam_clock` carry `ensures` clauses referencing `specs.cycle_step`.
  **Model-only (not formally tied to `src/`):** `hijack_spec`, `rdy_halts_cycle`, and
  `rel_poll_on_step` in `specs/Interrupts.antt` are proved only inside
  `proofs/InterruptProofs.antt`. (Separately, what `Cpu::clock` does while RDY is low is proved
  directly: `cpu_clock_rdy_refines` and `cpu_rdy_held_reads_again` for each held read, and
  `cpu_rdy_stall_repeats_read` where it leaves the registers as they are.)
- [`src/hold.rt`](../crates/cpu/src/hold.rt): all functions, with the rules `held_*` of
  `specs.cycle_step`.
- [`src/lib.rt`](../crates/cpu/src/lib.rt): `Cpu::pins` (`cpu_pins_refines`) and `Cpu::clock`
  (`cpu_clock_refines × cpu_clock_rdy_refines × cpu_clock_nmi_edge_refines`; `Cpu::power_on`
  retains its existing `bit_and result.p 0x30 ≡ 0x20` contract).

## Coverage

### End-to-end instruction and sequence status

| Group / Mode | Opcodes | Count | Status | Theorem chain |
|---|---|---:|---|---|
| **Official `IMP`** (`BRK` excluded below) | `CLC`, `CLD`, `CLI`, `CLV`, `DEX`, `DEY`, `INX`, `INY`, `NOP`, `SEC`, `SED`, `SEI`, `TAX`, `TAY`, `TSX`, `TXA`, `TXS`, `TYA` (`$18,$D8,$58,$B8,$CA,$88,$E8,$C8,$EA,$38,$F8,$78,$AA,$A8,$BA,$8A,$9A,$98`) | 18 | **Proved** (bus oracle + pure memory; code contracts ≡ cycle model ≡ instruction semantics) | `imp_acc_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `imp_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `ACC`** | `ASL A`, `LSR A`, `ROL A`, `ROR A` (`$0A,$4A,$2A,$6A`) | 4 | **Proved** | `imp_acc_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `acc_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `IMM`** | `ADC`, `AND`, `CMP`, `CPX`, `CPY`, `EOR`, `LDA`, `LDX`, `LDY`, `ORA`, `SBC` (`$69,$29,$C9,$E0,$C0,$49,$A9,$A2,$A0,$09,$E9`) | 11 | **Proved** | `imm_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `imm_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `ZP`** (read, store, RMW) | `ADC`, `AND`, `BIT`, `CMP`, `CPX`, `CPY`, `EOR`, `LDA`, `LDX`, `LDY`, `ORA`, `SBC`, `STA`, `STX`, `STY`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 21 | **Proved** | `zp_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `zp_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `ZPX`** (read, store, RMW) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `LDY`, `ORA`, `SBC`, `STA`, `STY`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 16 | **Proved** | `zpx_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `zpx_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `ZPY`** (read, store; no official RMW) | `LDX` (`$B6`), `STX` (`$96`) | 2 | **Proved** (`decode_zpy_not_rmw` rules out RMW) | `zpy_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `zpy_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `ABS`** (read, store, RMW) | `ADC`, `AND`, `BIT`, `CMP`, `CPX`, `CPY`, `EOR`, `LDA`, `LDX`, `LDY`, `ORA`, `SBC`, `STA`, `STX`, `STY`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 21 | **Proved** | `abs_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `abs_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `ABX`** (read, store, RMW) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `LDY`, `ORA`, `SBC`, `STA`, `ASL`, `DEC`, `INC`, `LSR`, `ROL`, `ROR` | 15 | **Proved** | `abx_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `abx_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `ABY`** (read, store) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `LDX`, `ORA`, `SBC`, `STA` | 9 | **Proved** | `aby_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `aby_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `IZX`** (read, store) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `ORA`, `SBC`, `STA` | 8 | **Proved** | `izx_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `izx_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `IZY`** (read, store) | `ADC`, `AND`, `CMP`, `EOR`, `LDA`, `ORA`, `SBC`, `STA` | 8 | **Proved** | `izy_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `izy_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `REL`** (not taken, taken same page, taken cross) | `BCC`, `BCS`, `BEQ`, `BMI`, `BNE`, `BPL`, `BVC`, `BVS` (`$90,$B0,$F0,$30,$D0,$10,$50,$70`) | 8 | **Proved** | `rel_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `rel_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `JMP abs`** | `JMP $nnnn` (`$4C`) | 1 | **Proved** | `jmp_abs_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `jmp_abs_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `JMP ind`** (with page-wrap bug) | `JMP ($nnnn)` (`$6C`) | 1 | **Proved** | `jmp_ind_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `jmp_ind_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `JSR`** | `JSR $nnnn` (`$20`) | 1 | **Proved (no non-aliasing premise!)** — `exec_instr` reads `b2` from `m2` after both stack pushes | `jsr_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `jsr_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `RTS`** | `RTS` (`$60`) | 1 | **Proved** | `rts_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `rts_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `RTI`** | `RTI` (`$40`) | 1 | **Proved** | `rti_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `rti_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `PUSH`** | `PHA` (`$48`), `PHP` (`$08`) | 2 | **Proved** | `push_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `push_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `PULL`** | `PLA` (`$68`), `PLP` (`$28`) | 2 | **Proved** | `pull_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `pull_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Official `BRK`** | `BRK` (`$00`) | 1 | **Proved** | `brk_oracle_ok` → `cpu_official_bus_eq_exec_instr`; `brk_cycles_ok` → `cpu_official_mem_eq_exec_instr` |
| **Total official opcodes** (includes all **110** opcodes executed by Super Mario Bros.) | All 20 official modes | **151** | **Proved** (bus oracle with NO `official_for_n` and NO `MJsr` premise; pure memory with NO `MJsr` premise) | `official_impl_bus_eq_exec_instr` / `cpu_official_bus_eq_exec_instr` & `official_impl_eq_exec_instr` / `cpu_official_mem_eq_exec_instr` |
| **`IRQ`, `NMI`, `RESET`** (7 cycles each) | Hardware sequences | — | **Proved** (bus oracle 7-cycle entry + `Cpu::clock` contract + stalls before the last cycle) | `{nmi,irq,reset}_impl_bus_eq_exec_*` / `cpu_{nmi,irq,reset}_bus_eq_exec_*`, `{nmi,irq,reset}_with_stalls_eq_exec_*`, `cpu_nmi_edge_exec_deferred`, `cpu_nmi_pending_survives_fetch` |
| **`RDY` stall (reads) & pass-through (writes)** | Control line | — | **Proved** (on `Cpu::clock` & `Cpu::pins` contracts) | `cpu_clock_rdy_refines` (any held read: `hold_core`), `cpu_rdy_held_reads_again` (the next cycle reads), `cpu_rdy_stall_repeats_read` (at the same address, where `hold_core` changes nothing), `cpu_clock_rdy_write_refines`, `cpu_clock_granted_or_stalled`. See [What a held read does](#what-a-held-read-does) |
| **`Cpu::pins` determinism (all 256 opcodes)** | Bus pins | — | **Proved unconditionally** (including `OP_SAX` and suppressed `Reset` push data) | `cpu_pins_exact`, `cpu_pins_exact_elim`, `cpu_pins_exact_eq` |
| **`sample_lines`, `poll`, `poll_or`, `finish_instruction`** | Control-line helpers | — | **Code-tied to `specs/Interrupts.antt`** | `ensures` in `src/interrupts.rt` + `proofs/Lib.antt` |
| **`CLI`/`SEI`/`PLP` delay, `RTI` immediate effect, hijacking, branch no-poll** | Interrupt decisions | — | **Code-tied to `src/`** (`ensures poll_i`, `ensures hijack`, `ensures rel_no_poll` on `modes.rt`, `interrupts.rt`, and `Cpu::clock`) | `poll_decision_eq`, `poll_clock_decision_eq`, `hijack_step_ok`, `rel_no_poll_eq`, `rel_no_poll_clock_eq` |
| **Unofficial Batch 1 (`LAX`, `SAX`, `SLO`, `RLA`, `SRE`, `RRA`, `DCP`, `ISC`/`ISB`)** | `LAX` (6 modes: `$A3,$A7,$AF,$B3,$B7,$BF`), `SAX` (4 modes: `$83,$87,$8F,$97`), `SLO` (7 modes: `$03,$07,$0F,$13,$17,$1B,$1F`), `RLA` (7 modes: `$23,$27,$2F,$33,$37,$3B,$3F`), `SRE` (7 modes: `$43,$47,$4F,$53,$57,$5B,$5F`), `RRA` (7 modes: `$63,$67,$6F,$73,$77,$7B,$7F`), `DCP` (7 modes: `$C3,$C7,$CF,$D3,$D7,$DB,$DF`), `ISC`/`ISB` (7 modes: `$E3,$E7,$EF,$F3,$F7,$FB,$FF`) | **52** | **Proved** (bus oracle + pure memory, no `unoff_for_n` premise; disjoint from `decode_official`; R1 `interim`; bus behaviour pinned by SingleStepTests & `nestest`) | `unoff_oracle_cycles_ok` → `unoff_impl_bus_eq_exec_instr` / `cpu_unoff_bus_eq_exec_instr`; `unoff_cycles_ok` → `unoff_impl_eq_exec_instr` / `cpu_unoff_mem_eq_exec_instr`; `unoff_disjoint_official`; `unoff_interim_instr_bus_ok` |
| **Unofficial Batch 2 (27 `NOP`s, `$EB` `SBC`, `ANC`, `ALR`, `ARR`, `AXS`/`SBX`)** | 1-byte `NOP` (`$1A,$3A,$5A,$7A,$DA,$FA`), imm `NOP` (`$80,$82,$89,$C2,$E2`), zp `NOP` (`$04,$44,$64`), zpx `NOP` (`$14,$34,$54,$74,$D4,$F4`), abs `NOP` (`$0C`), abx `NOP` (`$1C,$3C,$5C,$7C,$DC,$FC`), `SBC #i` (`$EB`), `ANC` (`$0B,$2B`), `ALR` (`$4B`), `ARR` (`$6B`), `AXS`/`SBX` (`$CB`) | **33** | **Proved** (bus oracle + pure memory, no `unoff_for_n` premise; disjoint from `decode_official`; R1 `interim`; exact bus traces including abx page-cross dummy read) | `unoff_oracle_cycles_ok` → `unoff_impl_bus_eq_exec_instr` / `cpu_unoff_bus_eq_exec_instr`; `unoff_cycles_ok` → `unoff_impl_eq_exec_instr` / `cpu_unoff_mem_eq_exec_instr`; `unoff_disjoint_official`; `unoff_interim_instr_bus_ok` |
| **Unofficial Batch 3 (12 `JAM` + 8 unstable)** | `JAM` (`$02,$12,$22,$32,$42,$52,$62,$72,$92,$B2,$D2,$F2`), `ANE` (`$8B`, param `ane_magic`), `LXA` (`$AB`, param `lxa_magic`), `LAS` (`$BB`), `SHA` (`$93,$9F`, param `rdy_dropped`), `TAS` (`$9B`, param `rdy_dropped`), `SHY` (`$9C`, param `rdy_dropped`), `SHX` (`$9E`, param `rdy_dropped`) | **20** | **Specified & proved at single-cycle level** (`decode_extra`, `exec_extra_instr`, `trace_extra_instr`, `jam_trace`, `core_clock_extra`, `ensures batch3` on `decode`, `ops`, `interrupts`, `modes`, `Cpu::clock`; `is_specified_opcode` covers all 256 bytes; existing `decode_official` and `decode_unofficial` unchanged) | `opcode_is_specified`, `decode_extra_is_exec`, `exec_clock_extra_preserves_mode_op`, `prepare_sh_store_ok`, `exec_clock_extra_ok`, `cpu_clock_extra_op_refines` |

### R1 field-by-R1-field status (`crates/lift/specs/R1.antt`)

| R1 field | CPU theorem(s) exported | Status | What remains for `crates/nes` / `crates/lift` |
|---|---|---|---|
| `CpuPinsPure` (in `crates/nes`) | `CycleStep.cpu_pins_exact`, `cpu_pins_exact_elim`, `cpu_pins_exact_eq` on `Cpu::pins` (unconditional; models `OP_SAX` and `Reset` steps 2–4 suppressed push bytes in `core_pins_data_exact`) | **Proved on executable** | Call `cpu_pins_exact_eq` to equate the two `self.cpu.pins()` calls in `Nes::cycle` |
| `interim` | `Bus.is_stack_addr`, `Bus.nonfinal_writes_transient`; `InterimProofs.{stack_addr_is_stack, stack_addr_mod_2048, interim_access_tail_ok, interim_instr_bus_ok, interim_nmi_ok, interim_irq_ok, interim_reset_ok}` | **Proved on `trace_instr_bus` (all 151 opcodes) and `trace_{nmi,irq,reset}`** | Connect `grant w.here.n = [ op ]` to the matching index in `trace_instr_bus` and prove RAM read fidelity on the preceding RMW read |
| `decode` | `DecodeProofs.{decode-addr_mode-returns, decode-opcode_op-returns, decode_official_is_exec}` against `decode_official` | **Proved on executable** | Show `mem r.pc` matches the fetched opcode byte returned by the console bus |
| `bus` | `BusProofs.{official_impl_bus_eq_exec_instr, {nmi,irq,reset}_impl_bus_eq_exec_*}`, `CpuRefinement.{cpu_official_bus_eq_exec_instr, cpu_{nmi,irq,reset}_bus_eq_exec_*}`, `GrantedProofs.{run_with_stalls_eq_run_core_oracle, cpu_clock_granted_or_stalled, {official,nmi,irq,reset}_with_stalls_eq_exec_*}` | **Proved (granted-cycle oracle, RDY read stalls that leave the registers as they are, `stalls_keep`, & write pass-through)** | Tie `nes`'s `dma_step` bus owner to the boolean grant schedule `gs` and `oracle_agrees_with_mem` for static `Mem` |
| `registers` | `BusProofs` / `CpuRefinement` bus-oracle theorems + `GrantedProofs.{jsr_pc_high_safe_non_alias, mem_write_stack_ne_vec, exec_{nmi,irq,reset}_bus_eq_exec_*, oracle_agrees_with_mem, exec_instr_bus_eq_exec_instr_mem}` | **Proved (bus oracle + static-`Mem` bridge under `oracle_agrees_with_mem` and `32768 ≤ pc ≤ 65533` for `MJsr`)** | Supply `oracle_agrees_with_mem` from `nes`/`cart`/`pads` (and safety-check exclusions for `$4016` double-reads/RMW, which violate static `Mem`) |
| `interrupt` | Code-tied `ensures` on `src/interrupts.rt`, `src/modes.rt`, and `Cpu::clock`: `sample_lines_spec`, `poll_spec`, `poll_or_spec`, `finish_decision_spec`, `poll_clock_decision_eq` (`CLI`/`SEI`/`PLP` delay vs. `RTI` immediate), `hijack_step_ok` (cycles 1–4 of `BRK`/`IRQ` hijack to `$FFFA/$FFFB` preserving `int_kind`; cycle 5+ leaves pending; `RESET` never hijacked; after a held last read a pending NMI starts its own sequence at once), `rel_no_poll_clock_eq` (same-page taken branch skips step-2 poll), `cpu_clock_rdy_refines` (held read, with the IRQ that its polls keep), `cpu_clock_rdy_write_refines` (write pass-through), `cpu_clock_nmi_edge_refines` (edge deferral); plus `InterruptProofs` | **Proved on executable** | Compose with PPU NMI generation and L's `nmi_inhibit` / `Permitted` guard (R1's safety check excludes `SEI`/`PLP` accepting a pending IRQ and hijacked `BRK`) |

### Premises in plain words

On **`cpu_official_bus_eq_exec_instr`** / **`BusProofs.official_impl_bus_eq_exec_instr`** (the
bus-oracle theorem needed by `crates/nes` to lift the console to instructions, see
[optimality.md](optimality.md)):

- **`bm : BusModel B`**: any stateful bus whose reads return a byte `< 256` and a new bus state,
  and whose writes update the bus state. Covers memory-mapped I/O with side effects (`$2002`,
  `$4016`, `$4017`, `$4015`, mapper registers).
- **`pins_fn`, `clock_fn` + contract proofs**: pure functions satisfying the exact `unfoldable`
  contracts proved on `Cpu::pins` and `Cpu::clock` in `src/lib.rt`.
- **`abs_cpu c ≡ fetch_core r`**: execution begins at an instruction fetch boundary with
  architectural registers `r`.
- **`cpu_quiet_latches c` and `cpu_quiet_lines`**: `rdy = true`, `reset = false`, `irq = false`,
  `nmi = false`, and all six latches (`reset_prev`, `rdy_dropped`, `nmi_pending`, `irq_line`,
  `run_nmi`, `run_irq`) are `false` for the duration of the instruction. (No DMA stall, no
  interrupt, no hijacking, no `PhJammed`.)
- **`r.x < 256`, `r.y < 256`, `r.pc < 65536`**: index registers and program counter fit in their
  hardware widths.
- **`decode_official (oracle_of_impl ... 0) ≡ some instr`**: the opcode byte returned on cycle 0
  decodes to one of the 151 official instructions.
- **NO `official_for_n` premise** (discharged internally via `no_fetch_to_official_for_n_oracle`)
  and **NO `MJsr` non-aliasing premise**.

On **`cpu_official_mem_eq_exec_instr`** / **`RefinementProofs.official_impl_eq_exec_instr`** (the
pure-memory form, preserved under its existing name):

- Adds `r.a, r.s, r.p < 256` and `∀ a, m a < 256`, and still carries `official_for_n` (discharged
  via `no_fetch_to_official_for_n`). The `MJsr` non-aliasing premise is **gone**.
- `CpuRefinement.mem_bus_model` (`step_impl_bus_mem_eq`, `run_impl_bus_mem_eq`) shows that
  `step_impl_bus` / `run_impl_bus` on `BoundedMem` agree identically with `step_impl` /
  `run_impl_cycles` on pure `Mem`.

### Known specification notes and source differences

- **NESdev wiki vs. `6502_cpu.txt`**: the specification follows the NESdev wiki where the older
  `6502_cpu.txt` is outdated or has typos — NMI sets `I`; RESET takes 7 cycles with suppressed
  writes, `S -= 3`, and `I = 1` (vs. `6502_cpu.txt`'s 6 cycles / unmodified registers); BRK pushes
  `P | U | B` on cycle 5 (vs. `6502_cpu.txt` line 883's typo mentioning `B` on cycle 3).
- **`norm_p` convention**: `norm_p` forces `U = 1, B = 0` on `PLP`/`RTI` (the wiki notes bits 4–5
  do not exist inside `P` and are ignored on pull).
- **Unmasked helpers in `Ops.antt`**: `adc_value`, `adc_carry`, `sbc_carry`, `cmp_carry`,
  `asl_carry`, `lsr_value`, `rol_carry`, `ror_value`, `bit_z`, and `signed8` assume inputs `< 256`.
- **`Cycles.antt` cycle 3 of `MIzx`/`MIzy`**: passes raw `b1` (safe under `m a < 256`).
- **`Instructions.antt` `mode_tag`**: latent collision maps hypothetical `MZpy`+RMW to `10`
  (`MAbs`+Read); unreachable for official opcodes.

### Layer 1: Operations (`src/ops.rt` ↔ `specs/Ops.antt`)

All official operations (`norm_p`, `set_flag`, `set_nz`, `ADC`, `SBC`, `ORA`, `AND`, `EOR`, `CMP`,
`CPX`, `CPY`, `BIT`, `ASL`, `LSR`, `ROL`, `ROR`, `INC`, `DEC`, `LDA`, `LDX`, `LDY`, `STA`, `STX`,
`STY`, `INX`, `INY`, `DEX`, `DEY`, `TAX`, `TAY`, `TSX`, `TXA`, `TXS`, `TYA`, `CLC`, `CLD`, `CLI`,
`CLV`, `SEC`, `SED`, `SEI`, `NOP`, and all 8 branch conditions), Batch 1 unofficial combined
operations (`LAX`, `SAX`, `SLO`, `RLA`, `SRE`, `RRA`, `DCP`, `ISC`/`ISB`), Batch 2 stable
unofficial operations (`UNop`, `USbc`, `ANC`, `ALR`, `ARR`, `AXS`/`SBX`), and Batch 3 unstable
operations (`ANE`, `LXA`, `LAS`, `SHA`, `SHY`, `SHX`, `TAS`, plus `JAM`) are specified and proved
against `src/ops.rt` (with `ane_magic`, `lxa_magic`, and `rdy_dropped` kept as parameters).

### Example theorems (`specs/Theorems.antt` / `proofs/Theorems.antt`)

| Theorem | Statement | Status |
|---|---|---|
| `ClcAdcImmTheorem` | `CLC; ADC #n` sets `A = (A + n) mod 256`, `C = (A + n ≥ 256)`, `V = signed8(A)+signed8(n) ∉ [-128,127]`, `Z`/`N` from result, preserves `X`/`Y`/`S`, advances `PC` by 3. (Cycle count is not part of the theorem statement.) | Stated and proved |
| `PhaPlaTheorem` | `PHA; PLA` (when `wrap16_add pc 1 ≠ stack_addr s`) leaves `A`/`X`/`Y`/`S` unchanged, sets `Z`/`N` from `A`, advances `PC` by 2. | Stated and proved |
| `TakenBranchNoCrossTheorem` | Any taken branch without page cross takes 3 cycles and jumps to `branch_target ((pc + 2) mod 65536) offset`. (Vacuously true for non-branch `Op`s where `branch_cond 0 _ = false`.) | Stated and proved |

## Proof size and what is not yet proved

- **Size:** 3,271 lines of specification across 11 files in `crates/cpu/specs/` (including 271 lines
  for the savestate codec) and 8,582 lines of proofs across 14 files in `crates/cpu/proofs/`
  (including 60 pre-existing lines in `Flags.antt` and 254 lines for the savestate codec), plus
  `ensures` clauses in `src/ops.rt`, `src/decode.rt`, `src/modes.rt`, `src/interrupts.rt`,
  `src/state.rt`, and `src/lib.rt`.
- **What is not yet proved:**
  1. Discharging `official_for_n` inside `RefinementProofs.official_impl_eq_exec_instr` (already
     discharged in `BusProofs.official_impl_bus_eq_exec_instr`).
  2. Multi-cycle `Cpu::clock` composition with arbitrary interleaved non-quiet lines (e.g., an NMI
     hijack completing all 7 cycles end-to-end as a single `RunOk`). Each individual decision
     (`hijack_step_ok`, `poll_clock_decision_eq`, `rel_no_poll_clock_eq`, `cpu_clock_rdy_refines`,
     `cpu_clock_rdy_write_refines`, `cpu_clock_nmi_edge_refines`) is now tied directly to `src/`.
  3. All 256 NMOS 6502 opcodes are now specified (151 official + 85 Batch 1+2 stable unofficial +
     20 Batch 3 `JAM`/unstable; Super Mario Bros. executes 110 official opcodes and no unofficial
     one). Multi-cycle `JAM`/unstable composition lemmas analogous to `unoff_cycles_ok` remain
     future work; single-cycle contracts cover `decode`, `ops`, `interrupts`, `modes`, and
     `Cpu::clock`.

## Unofficial opcodes — Batch 1 (GitHub issue #11)

The first batch of stable combined NMOS 6502 unofficial opcodes (**52 opcodes** total) is
specified in [`specs/Unofficial.antt`](../crates/cpu/specs/Unofficial.antt) and
[`specs/Ops.antt`](../crates/cpu/specs/Ops.antt) and proved end-to-end against `crates/cpu/src/`
in [`proofs/UnofficialContracts.antt`](../crates/cpu/proofs/UnofficialContracts.antt) and
[`proofs/UnofficialProofs.antt`](../crates/cpu/proofs/UnofficialProofs.antt):

- **`LAX`** (`OP_LAX = 13`, `A = X = M`, sets `N`/`Z` from `M`; unstable immediate `$AB` `LXA`
  excluded): 6 modes (`$A3` `IZX`, `$A7` `ZP`, `$AF` `ABS`, `$B3` `IZY`, `$B7` `ZPY`, `$BF` `ABY`).
- **`SAX`** (`OP_SAX = 36`, stores `A & X`, affects no flags): 4 modes (`$83` `IZX`, `$87` `ZP`,
  `$8F` `ABS`, `$97` `ZPY`).
- **`SLO`** (`OP_SLO = 27`, `ASL M` then `ORA` into `A`): 7 modes (`$03,$07,$0F,$13,$17,$1B,$1F`).
- **`RLA`** (`OP_RLA = 28`, `ROL M` then `AND` into `A`): 7 modes (`$23,$27,$2F,$33,$37,$3B,$3F`).
- **`SRE`** (`OP_SRE = 29`, `LSR M` then `EOR` into `A`): 7 modes (`$43,$47,$4F,$53,$57,$5B,$5F`).
- **`RRA`** (`OP_RRA = 30`, `ROR M` then `ADC` into `A` with shifted-out carry): 7 modes
  (`$63,$67,$6F,$73,$77,$7B,$7F`).
- **`DCP`** (`OP_DCP = 31`, `DEC M` then `CMP` with `A`): 7 modes (`$C3,$C7,$CF,$D3,$D7,$DB,$DF`).
- **`ISC` / `ISB`** (`OP_ISC = 32`, `INC M` then `SBC` from `A`): 7 modes
  (`$E3,$E7,$EF,$F3,$F7,$FB,$FF`).

### Design and downstream preservation

All official types and predicates (`Instructions.Op`, `decode_official`, `is_official_opcode`,
`CycleStep.exec_clock`, `ClockFn.cpu_clock_fn`, `Live.live_step_official`) remain completely
unchanged so downstream proofs in `crates/nes` and `crates/lift` (which match exhaustively on
`Instructions.Op` and rely on `decode_official` returning `none` for all 105 unofficial bytes) are
unaffected. Unofficial code contracts are attached as additive named `ensures unoff` clauses
(wrapped in `unfoldable` predicates `exec_clock_unoff_ok` and `cpu_clock_unoff_refines`) on
`decode::{addr_mode, opcode_op}`, `ops::{exec_read, exec_rmw}`, `modes::exec_clock`, the 16
participating mode helpers, and `Cpu::clock`. `Cpu::pins` already carries the unconditional
`cpu_pins_exact` contract covering all 256 opcodes (including `OP_SAX` and all 7 RMW modes).

### Theorems proved

- `unoff_disjoint_official`: `decode_official` and `decode_unofficial` are disjoint across all 256
  opcode bytes.
- `unoff_cycles_ok`, `unoff_impl_eq_exec_instr`, `cpu_unoff_mem_eq_exec_instr`: pure-memory
  end-to-end refinement (exact `List BusOp` trace including dummy reads and RMW dummy write-backs,
  final `PhFetch`, final registers and memory, with no `unoff_for_n` premise).
- `unoff_oracle_cycles_ok`, `unoff_impl_bus_eq_exec_instr`, `cpu_unoff_bus_eq_exec_instr`:
  stateful bus-oracle end-to-end refinement over any `BusModel B` (exact `trace_unoff_instr_bus`,
  final `PhFetch`, and `exec_unoff_instr_bus`, with no `unoff_for_n` premise).
- `unoff_interim_instr_bus_ok`: R1 `interim` non-final write transience on `trace_unoff_instr_bus`
  for all 85 Batch 1+2 unofficial opcodes (each RMW dummy write repeats the immediately preceding read
  at the same address).

## Unofficial opcodes — Batch 2 (33 stable opcodes)

The remaining 33 stable NMOS 6502 unofficial opcodes are added in the same `specs/Unofficial.antt`
and `specs/Ops.antt` modules (bringing total specified unofficial opcodes to **85**, and total
specified opcodes to **236**):

- **27 `NOP`s** (`UNop`, `OP_NOP = 0`):
  - 1-byte implied (`MImp`, 2 cycles, dummy read `pc+1`): `$1A, $3A, $5A, $7A, $DA, $FA`.
  - 2-byte immediate (`MImm`, 2 cycles): `$80, $82, $89, $C2, $E2`.
  - 2-byte zero page (`MZp`, 3 cycles, dummy read `zp`): `$04, $44, $64`.
  - 2-byte zero page,X (`MZpx`, 4 cycles, dummy reads `zp` and `(zp+X) & $FF`):
    `$14, $34, $54, $74, $D4, $F4`.
  - 3-byte absolute (`MAbs`, 4 cycles, dummy read `abs`): `$0C`.
  - 3-byte absolute,X (`MAbx`, 4 cycles or 5 with page-cross dummy read at unfixed high byte):
    `$1C, $3C, $5C, $7C, $DC, $FC`.
- **`SBC` immediate** (`USbc`, `OP_SBC = 5`, `$EB`, 2 cycles): identical to official `$E9`.
- **`ANC`** (`UAnc`, `OP_ANC = 15`, `$0B, $2B`, 2 cycles): `A = A & imm`, `N`/`Z` from `A`, `C = N`.
- **`ALR`** (`UAlr`, `OP_ALR = 16`, `$4B`, 2 cycles): `A = (A & imm) >> 1`, `N`/`Z`/`C` from `LSR`.
- **`ARR`** (`UArr`, `OP_ARR = 17`, `$6B`, 2 cycles, binary mode): `A = ((A & imm) >> 1) | (C << 7)`,
  `N`/`Z` from `A'`, `C = bit 6 of A'`, `V = (bit 6 of A') ^ (bit 5 of A')`.
- **`AXS`/`SBX`** (`USbx`, `OP_SBX = 20`, `$CB`, 2 cycles): `X = (A & X) - imm` (no borrow),
  `C`/`N`/`Z` as `CMP (A & X) imm`.

## Unofficial opcodes — Batch 3 (12 `JAM` + 8 unstable opcodes)

The last 20 opcodes are added alongside Batch 1+2 in [`specs/Unofficial.antt`](../crates/cpu/specs/Unofficial.antt)
and [`specs/Ops.antt`](../crates/cpu/specs/Ops.antt) (keeping `decode_unofficial`,
`core_clock_unoff`, and `cpu_clock_unoff_refines` unchanged), bringing total specified opcodes to
**256 / 256** (`is_specified_opcode`):

- **12 `JAM` / `KIL` / `HLT` / `STP` opcodes** (`UJam`, `MODE_JAM = 34`, `OP_JAM = 75`):
  `$02, $12, $22, $32, $42, $52, $62, $72, $92, $B2, $D2, $F2`.
  Bus sequence from fetch cycle 0 onward (`jam_trace`, `jam_clock_spec`):
  `Read pc0`, `Read (pc0+1)%65536`, `Read $FFFF`, `Read $FFFE`, `Read $FFFE`, then `Read $FFFF`
  repeating forever (only RESET exits `PhJammed`).
- **`ANE` / `XAA`** (`UAne`, `OP_ANE = 18`, `$8B`, `MImm`, 2 cycles):
  `A = (A | ane_magic) & X & imm`, `N`/`Z` from result. Takes `ane_magic` as a parameter
  ([`docs/nondeterminism.md`](nondeterminism.md); never a hardcoded literal).
- **`LXA` / `ATX` / `OAL`** (`ULxa`, `OP_LXA = 19`, `$AB`, `MImm`, 2 cycles):
  `A = X = (A | lxa_magic) & imm`, `N`/`Z` from result. Takes `lxa_magic` as a parameter.
- **`LAS` / `LAR`** (`ULas`, `OP_LAS = 14`, `$BB`, `MAby`, 4 or 5 cycles with page-cross dummy read):
  `A = X = S = M & S`, `N`/`Z` from result.
- **`SH*` indexed stores** (`prepare_sh_store_spec`, `sh_term`, `sh_addr_hi`):
  both `rdy_dropped = false` (`& (H + 1)`, corrupted high byte = written value on page cross) and
  `rdy_dropped = true` (RDY low during preceding dummy read drops `& (H + 1)` from the byte, but not from
  the high byte of the address on a page cross) are specified verbatim:
  - **`SHA` / `AHX` / `AXA`** (`USha`, `OP_SHA = 37`, `$93` `MIzy` 6 cycles, `$9F` `MAby` 5 cycles):
    `A & X & (H + 1)` (or `A & X` when `rdy_dropped`).
  - **`TAS` / `SHS` / `XAS`** (`UTas`, `OP_TAS = 40`, `$9B` `MAby` 5 cycles):
    `S = A & X`, store `S & (H + 1)` (or `S` when `rdy_dropped`).
  - **`SHY` / `SYA` / `SAY`** (`UShy`, `OP_SHY = 38`, `$9C` `MAbx` 5 cycles):
    `Y & (H + 1)` (or `Y` when `rdy_dropped`).
  - **`SHX` / `SXA` / `XAS`** (`UShx`, `OP_SHX = 39`, `$9E` `MAby` 5 cycles):
    `X & (H + 1)` (or `X` when `rdy_dropped`).

## Live-line execution (`sem-cpu6`)

- **Checkpoint A (proved at `2447f6e4cf60569ca8c5fc509873c3d9551d692b`):**
  [`specs/Live.antt`](../crates/cpu/specs/Live.antt) defines the single-cycle and multi-cycle
  live-line semantics (`exec_clock_live`, `int_clock_live`, `live_step_official`, `live_run`,
  `live_run_raw`, `nmi_latch_after`, `irq_line_after`, `boundary_from_lat`) and opaque contracts
  `live_exec_ok`, `live_int_ok`, and `cpu_clock_live_refines` (without requiring
  `old.rdy_dropped ≡ false`, since official stores ignore and clear `rdy_dropped`).
  [`proofs/LiveContracts.antt`](../crates/cpu/proofs/LiveContracts.antt) proves all 30
  `ensures live` contract goals:
  - `impl-Cpu-clock-returns-clause-live`,
    `impl-Cpu-clock-returns-then-not-write-clause-live`,
    `impl-Cpu-clock-returns-then-reset_edge-clause-live`
  - `interrupts-int_clock-returns-clause-live`
  - `modes-exec_clock-returns-clause-live`, `modes-special_clock-returns-clause-live`,
    `modes-{rel,jmp_ind,jsr,rts,rti,pull}_clock-returns-clause-live`
  - `modes-{zp,zpi,abs,abi,izx,izy}_{r,w,rmw}-returns-clause-live`
- **Static bridge note:** R1 already defines `R1Bus.both` on its own side; this crate keeps
  `exec_instr_bus_eq_exec_instr_mem` and `*_with_stalls_eq_exec_*` without adding a third bridge.
  The latter speak of stalls that leave the registers as they are (`stalls_keep`).
- **Full live-line suite proved and tested (`sem-cpu7` item 0, snapshot `20479c438cbfdc6de577cc15af1916a4c53bae9c`):**
  [`proofs/LiveProofs.antt`](../crates/cpu/proofs/LiveProofs.antt) proves:
  - Lockstep: `run_impl_live_refines_live_run`.
  - RDY in one cycle: `cpu_rdy_held_live_ok` for any held read, `cpu_rdy_stall_live_ok` for one in a
    `quiet` cycle, which is the same read again, and `cpu_rdy_write_live_ok`.
  - RDY low for any number of cycles: `live_run_held_then_granted`. The access that the trace gets is
    the one of `core_after_stalls`, and the latches are `lat_after_stalls`.
    `live_run_kept_then_granted` (the registers stay) and `live_run_stalls_then_granted` (`quiet`)
    are its simpler cases.
  - Stream/latch helpers: `lat_after_cycles_append`, `lat_after_cycles_nmi_irq`, `live_run_append`,
    `live_run_raw_append`, `exec_clock_live_preserves_reset_prev`,
    `int_clock_live_preserves_reset_prev`, `live_run_exec_core`, `core_clock_fetch_eq`.
  - Official non-branch instructions (all 18 modes, 142 opcodes): `official_nonbranch_live_ok`, with
    stalls in quiet cycles (`stalls_where quiet`), `cli_sei_plp_poll_old_i_live`,
    `rti_poll_restored_i_live`.
  - Relative branches (all 8 opcodes), with stalls anywhere: `rel_live_ok`,
    `rel_taken_same_page_live_ok`, `rel_taken_cross_page_live_ok`. The poll sees `lat_after_stalls`,
    and the last access of a branch into another page is the one of the registers after its stalls.
  - Interrupt & BRK 7-cycle sequences (with step-3 hijacking): `int_live_pre_hijack`,
    `int_live_post_hijack`, `nmi_live_ok`, `irq_live_ok`, `reset_live_ok`, `brk_live_ok`, with no
    stall in the last cycle (`stalls_where keeps`). With a stall there too,
    `int_live_post_hijack_held` gives the same accesses and registers, and leaves open whether the
    handler or the sequence of an NMI comes next.
  - IRQ-masked corollary: `live_run_irq_irrel`.

## What a held read does

A DMA pulls RDY low, and the CPU then repeats its read until RDY is high again (https://www.nesdev.org/wiki/DMA). It
isn't quite true that nothing else happens meanwhile. The rules below come from the simulated 2A03, with each opcode held in
each of its cycles, and `crates/cpu/src/hold.rt` follows them:

1. **The address in a repeat.** `abs,X`, `abs,Y` and `(zp),Y` make a dummy read before the page of their address is
   corrected. If that read is held, its first cycle has the old page, and each repeat has the corrected one. The same holds for
   a taken branch to the next page. A branch to the page before keeps the old address. For SHA, SHX, SHY and SHS the
   corrected page is the masked one. So a DMA in the dummy read of `LDA $3FF5,X` with X = $20 can read `$4015` twice.
2. **Interrupts in a cycle that polls.** The chip polls in each repeat, and keeps a request that it saw once, even if
   it is gone by the last repeat. SEI and CLI change the mask after the first of these polls.
3. **The last cycle of an interrupt sequence.** It doesn't poll, so the handler's first instruction always runs. But if that
   cycle is held, it does, and an NMI that came by the last held cycle is taken first.

`tests/test_cpu_holds.py` compares ratnes with the chip in 298,112 traces: each opcode held for one to three cycles in each of
its cycles, with an IRQ or an NMI coming in each cycle as well, an NMI in each cycle of an IRQ's sequence and the reverse,
and 20,000 random programs with all three lines moving. `tools/hwtests/holds.py` makes the expected values. ANE and LXA are left
out, because their results differ from chip to chip.

**The definitions.** `hold_core` in [`CycleStep`](../crates/cpu/specs/CycleStep.antt) says what a held cycle leaves in the
registers. It can change P (rule 2, CLI), PC, the step, and the high byte of the address with its page-crossing bit (rule 1), and
the step of an interrupt sequence (rule 3: step 7 is the last cycle once it has been held, and `late_nmi` what it does). `hold_lat` in
[`Interrupts`](../crates/cpu/specs/Interrupts.antt) says the same for the latches, with `hold_irq_line` for the requests that rule 2
keeps. The functions of `hold.rt` ensure these rules, `Cpu::clock` hands them on in its clauses `cpu_clock_rdy_refines` and
`cpu_clock_held`, and `live_step_official` uses them for every held cycle.

**What follows from them.** [`Held`](../crates/cpu/specs/Held.antt) proves that

- the next cycle reads again (`hold_reads`), so that a stall can last for any number of cycles;
- a cycle held twice is as if held once, as long as the lines stay (`hold_twice`, `hold_irq_twice`, `hold_lat_twice`);
- nothing changes in the registers at an opcode fetch, in a jam, and in an interrupt sequence before its last cycle (`hold_fetch`,
  `hold_jammed`, `hold_int`). In an instruction something changes in three cases only: a dummy read whose page is still to be
  corrected, the last cycle of a branch into the next page, and the poll of CLI (`hold_exec`).

[`BoundaryFacts`](../crates/cpu/specs/BoundaryFacts.antt) adds that a held cycle reads no stale field of the sequencer (`hold_core_eq`,
`hold_irq_eq`), and that it neither begins nor ends an instruction (`hold_boundary`).

**What a stall can change for a whole instruction.** The CPU's own accesses are the same as without stalls, but for the address of a
dummy read that a stall has moved, and an interrupt can be taken that the poll of an instruction without stalls misses. So the theorems that
say "stalls don't show" have a premise on the held cycles: `keeps c` (`hold_core c` is `c`), or `quiet c` (and the instruction
doesn't poll in it either), for each held cycle of the run (`stalls_where` in
[`LiveFacts`](../crates/cpu/specs/LiveFacts.antt), `stalls_keep` in [`GrantedProofs`](../crates/cpu/proofs/GrantedProofs.antt)).
The theorems without such a premise are listed under [Live-line execution](#live-line-execution-sem-cpu6).

`hold_moves c` says that the read of `c` still has its old address and moves if it is held, and `hold_moved c` that it has moved.
`crates/lift` counts such a read once, in the cycle in which the pins have its old address: `grant` in
[`R1.antt`](../crates/lift/specs/R1.antt). So a trace has the accesses of an instruction without stalls, whatever a DMA does in between.

**One known difference.** While an interrupt sequence pushes P and reads the low byte of the vector, the chip's edge detector
for /NMI stands still. A pulse that begins and ends in these two cycles is lost, and ratnes takes it. No console can make such a
pulse: the PPU keeps /NMI low until the CPU reads `$2002` or writes `$2000`, and in these cycles it does neither.

## Clock agreement and instruction boundaries

The CPU exports the proofs used by other crates through [`specs/Lib.antt`](../crates/cpu/specs/Lib.antt).
Its `live_facts` module includes the live IRQ, NMI, branch and interrupt
results above. In particular, `exec_clock_phase_exec_or_fetch` says that
a core in `PhExec` either stays there or returns to `PhFetch` on an
`exec_clock` step. Polling and interrupt entry are separate operations.

[`ClockFn`](../crates/cpu/specs/ClockFn.antt) provides two functions
for the console.

* `cpu_pins_eq_fn` identifies every output of `Cpu::pins` with
  `cpu_pins_fn`, including the data byte on a read.
* `cpu_clock_eq_fn` identifies the whole post-state of `Cpu::clock`
  with `cpu_clock_fn` under the following conditions. RESET is released
  in both the sampled input and the old latch. On a granted cycle the
  core must be outside JAM, an executing instruction must have an
  official mode and operation, and a fetch must get an official opcode.
  An RDY stall on a read needs none of those three grant conditions.
  A write can proceed even with RDY low.

The `live` and `held` clauses fix the core and interrupt latches, `held` with `hold_core` and `hold_lat`.
The `extra` clause fixes `ane_const`, `lxa_const` and `rdy_dropped`.
The latter can change while a read repeats. See
[`ExtraContracts`](../crates/cpu/proofs/ExtraContracts.antt) for the
connections to the implementation. The theorem leaves the behavior of
unofficial operations, jammed grants and external resets open.

`Cpu::sync` returns `ClockFn.sync`. By `sync_fetch` it is true exactly
when the abstract core is in `PhFetch`. The console must also establish
that the bus was granted before interpreting the byte as an opcode.
`Cpu::power_on` returns `cpu_power_on`, the complete initial record at
step zero of the RESET sequence. The console then installs the selected
unstable constants. These are properties of this implementation's
initial state.

[`BoundaryFacts`](../crates/cpu/specs/BoundaryFacts.antt) transports
instruction proofs from the canonical fetch or interrupt core to a
boundary that can still hold stale sequencer fields. Its results cover
granted cycle counts, oracle reads, writes of a proper prefix and IRQ
exclusion at accepted boundaries. The first three hold with stalls that
leave the registers as they are (`stalls_where keeps`). The IRQ results
require their stated poll and latch conditions, and the one on
instructions also that the stalls fall into quiet cycles. In particular,
the final I bit alone does not settle an earlier interrupt poll.

[`ClockTests`](../tests/test_cpu.py) exercises `sync`, both RESET bits
and the RDY latch with a synthetic state for every phase, addressing
mode and step, three operation tags and all sixteen combinations of
the four control bits. It also runs indexed stores from the RESET
sequence, checking the address and data pins after a repeated dummy
read, both with and without a page crossing. These are implementation
regressions. The unusual store opcodes still need hardware evidence
for any claim of physical accuracy.

The non-branch live theorem checks for a second fetch only after the
first grant. Testing the tail from slot zero would reject the initial
fetch of every nonempty instruction. `nonbranch_no_fetch_ok` proves
the corrected condition starting at slot one.

## Whole instructions at once (`cpu::block`)

[crates/cpu/src/block.rt](../crates/cpu/src/block.rt) runs instructions without going through
their cycles, for as long as every access is one of plain memory: work RAM, cartridge RAM, program
ROM, and the picture chip's status register while its value is known. `Cpu::pins` and `Cpu::clock`
stay the reference. `crates/quick` calls `block`.

- `block::ready(cpu, nmi, irq)` says whether a run may begin (`specs.block.may_start`): at an opcode
  fetch, with no interrupt due or about to be.
- `block::run(cpu, ram, prg, wram, map, budget)` ensures `specs.block.Runs`: processor and memory
  end where that many cycles of `cpu_pins_fn` and `cpu_clock_fn` lead on plain memory, with the
  interrupt lines held. It never runs more than `budget` cycles, and after none at all everything is
  as it was.
- `block::hold_lines` sets the latches of the interrupt lines after a run of at least one cycle.

`steps` fails at the first access that isn't plain, so its success says that each access of the run
was. For a caller with a whole console around the processor, `steps_each` gives the states before
and after any cycle of the run, `step_plain` what that cycle read or wrote, and `admitted_supported`
the conditions under which `cpu_clock_eq_fn` ties the cycle to `Cpu::clock`.

A loop that comes back to the same registers, latches and memory is not run again but counted
(`turn`): `proofs/BlockLoop.antt` proves that its rounds repeat for as long as the status register
reads the same. A run ends in front of an unofficial opcode, which `cpu_clock_fn` does not cover.

Five loops in which a program waits for the next frame and stirs a random number, or counts,
meanwhile are never the same twice. [crates/cpu/src/stir.rt](../crates/cpu/src/stir.rt) knows them by
their bytes and takes as many rounds as fit at once; `specs/BlockStir.antt` says that they leave what the rounds
leave one by one. With `map.hollow`, the read that an indexed load throws away may go to $4020-$5FFF,
where nothing answers. Such a read gives the byte on the bus, so the state of a run has that byte.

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
| Cross-field phase coherence | `load` validates per-field bounds only (matching [savestate-format.md](savestate-format.md)). Unreachable combinations such as `Phase::Exec` with `mode == MODE_BRK`/`MODE_JAM`, `Phase::Fetch` with `step != 0`, `Phase::Exec` with `step == 0` in a mode other than an indexed load, or `Phase::Jammed` with `step ∈ {0, 6, 7}` pass `load`, but cannot panic because `crates/cpu` is `#![total]`. (`Phase::Exec` at step 0 of an indexed load and `Phase::Interrupt` at step 7 are reachable: a held read leaves them.) They were left as documented rather than tightening `load`. |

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

### Checking the sequencer

[`cpu::monitor`](../crates/cpu/src/monitor.rt) provides two tests
for consumers of `cpu_clock_eq_fn`. `supported` checks the previous
Reset latch, excludes a jammed CPU and, in execution phase, requires
`is_official_exec` on the live mode and operation. This catches a
bad initial sequencer even if the call begins partway through an
instruction. The caller still checks the Reset input.

`official` tests the opcode delivered on a granted fetch. Its table
is checked against `is_official_opcode` at all 256 indices in
[`MonitorProofs`](../crates/cpu/proofs/MonitorProofs.antt).
Testing only mode and operation after decode is insufficient.
For example, different NOP bytes may decode to the same operation.
A successful check establishes this clock contract. It makes no
claim of hardware validation for an unofficial opcode.
