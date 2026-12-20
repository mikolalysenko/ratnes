# Formal Semantics of the Lifted Machine **L** and Certificate Checker (`crates/lift`)

This document describes the lifted NES machine **L**, the game lower-bound
property, the statement of Theorem R1 linking `Nes::cycle` to **L**, and the
proved interpreter, bit-level abstract interpreter, certificate checker, and
Theorem R3. See [optimality.md](optimality.md) for the overall proof
architecture (issue #25).

## 1. The lifted machine **L** ([`crates/lift/specs/Machine.antt`](../crates/lift/specs/Machine.antt))

**L** abstracts an NROM NES console into a small state machine that keeps only
what game logic observes across frames. Its 6502 semantics is defined strictly
from [`crates/cpu/specs/Instructions.antt`](../crates/cpu/specs/Instructions.antt)
(`decode_official`, `exec_instr`, `exec_nmi`, `exec_irq`, `exec_reset`) and
[`crates/cpu/specs/Cycles.antt`](../crates/cpu/specs/Cycles.antt)
(`trace_instr`, `cycles_instr`, `trace_nmi`, `trace_irq`); no second semantics
of the 6502 is written.

### State (`LState`, `LPorts`, `Pads`)

A cartridge's NROM PRG ROM (`prg : List ℕ`, non-empty; 16 KiB mirrored or 32 KiB
direct over `$8000-$FFFF`, matching `nrom_cpu_read` in `crates/cart/specs/Boards.antt`)
is a fixed parameter of the transition relation. Mutable state is `LState`:

| Field | Type | Meaning |
|---|---|---|
| `regs` | `Regs` | 6502 architectural registers (`a`, `x`, `y`, `s`, `p`, `pc`) from `crates/cpu/specs/Instructions.antt`. |
| `ram` | `List ℕ` | 2 KiB internal RAM (`length ram ≡ 2048`), mirrored every 2 KiB across `$0000-$1FFF`. |
| `nmi_enabled` | `Bool` | PPUCTRL (`$2000`, mirrored across `$2000-$3FFF` mod 8) bit 7. |
| `vblank` | `Bool` | Whether PPUSTATUS (`$2002` mod 8) bit 7 may be set. |
| `nmi_pending` | `Bool` | Whether the CPU's edge-triggered NMI detector may be latched (set on `EvTick` while `nmi_enabled`, or on a `false -> true` transition of `nmi_enabled` while `vblank`; cleared only by `EvNmi`). |
| `nmi_inhibit` | `Bool` | 1-instruction delay latch: set when `nmi_pending` and `nmi_enabled` were both `false` and the instruction's only `$2000` write occurs on its final cycle with bit 7 set (`last_enables_nmi`), preventing `EvNmi` from firing before the immediately following instruction (e.g. `STA $2000; RTI`). |
| `ports` | `LPorts` | Controller port state: `strobe : Bool`, `shift0 : ℕ`, `shift1 : ℕ` (standard 4021 shift registers for `$4016`/`$4017`). |
| `dmc_active` | `Bool` | Becomes `true` if `$4015` bit 4 is ever written `1` or PC enters `$4000-$401F` (where DMA bus conflicts can distort port shifts). While `false`, port shifts are exact; once `true`, shift registers and cycle gaps are unconstrained so R1 remains unconditional. |
| `until_tick` | `ℕ` | Lower bound on CPU cycles remaining before the next `EvTick` (`MIN_TICK_GAP = 20000` after `EvTick` or `EvNmi` while `!dmc_active`). Prevents physically impossible nested NMIs during the few instructions before an NMI handler disables NMI. |

At power-on (`l_power_on prg`), RAM is all `$00` (`replicate 2048 0`), CPU
registers are `(exec_reset cpu0).regs` from `power_on_raw_regs` (`A=X=Y=0`,
`S=$FD`, `P=$24` with `U=1, I=1`, `PC=prg[$FFFC..$FFFD]`), all PPU/NMI/DMC
booleans are `false`, `ports` is `lports_power_on`, and `until_tick = 0`.

### Memory agreement and the controller bit-1 decision (`MemAgrees`)

In `crates/nes/specs/MemoryMap.antt` (`read_joy_val`) and `Ports.antt`:

```text
read_joy_val nes port pads = (nes.bus & 0xE0) | (ports_read_port ...).1
```

On an NES with two standard controllers (74HC368 inverting buffers;
https://www.nesdev.org/wiki/Standard_controller,
https://www.nesdev.org/wiki/Open_bus_behavior):

- **Bit 0 (`0x01`)**: shift register output (`shift[port] & 1`, or `pads[port] & 1` while `strobe` is high).
- **Bits 1–4 (`0x1E`)**: driven to `0` by the console.
- **Bits 5–7 (`0xE0`)**: undriven open bus (arbitrary in **L**).

**The bit-1 trap:** games such as Super Mario Bros. OR bit 1 of `$4016`/`$4017`
into their button state (to support Famicom expansion controllers). If **L**
treated bit 1 as arbitrary, **L** could fabricate a Start press while Start is
not held, invalidating any lower bound timed from the first Start press.
Therefore `MemAgrees` enforces `bit_and (mem a) 30 ≡ 0` (bits 1–4 are `0`,
matching `crates/nes` exactly) and, when `joy_port_exact st`,
`bit_and (mem a) 31 ≡ bit_and (port_shift_val st.ports port pads) 1`, while
leaving bits 5–7 completely unconstrained. `joy0_bit1_zero` and `joy1_bit1_zero`
in [`crates/lift/proofs/MachineProofs.antt`](../crates/lift/proofs/MachineProofs.antt)
prove that bit 1 is always `0` on both ports.

Every address outside RAM (`$0000-$1FFF`), PRG ROM (`$8000-$FFFF`), and the
driven bits of `$4016`/`$4017` is existentially quantified in `StepInstr` as an
arbitrary byte `< 256` (the oracle).

### Transitions (`StepInstr`, `StepTick`, `StepNmi`, `StepIrq`, `LStep`, `LRun`)

- **`StepInstr prg st pads st'` (`EvInstr pads`)**: `PadsValid pads`, and there
  exist `mem : Mem`, `instr : Instr`, and `dmc_s0, dmc_s1 : ℕ` such that
  `MemAgrees prg st pads mem`, `decode_official (mem st.regs.pc) ≡ some instr`,
  and `st' ≡ finish_instr_state st pads mem instr dmc_s0 dmc_s1`. Architectural
  registers come from `exec_instr`; RAM writes (mirrored mod 2048; writes to ROM
  change nothing), `$2002` reads (`vblank := false`), `$2000` writes
  (`nmi_enabled` and rising-edge `nmi_pending`), `$4016` writes (strobe latch),
  `$4016`/`$4017` `/OE` release shifts (`release_oe`), `$4015` bit 4 (`dmc_active`),
  `$4014` OAM DMA cycle cost (`+514`), and `last_enables_nmi` (`nmi_inhibit`)
  are read directly off `trace_instr` (`apply_trace`) and `cycles_instr`. If
  `decode_official` returns `none`, no instruction step exists (**L** stops).
- **`StepTick st st'` (`EvTick`)**: requires `st.until_tick ≡ 0`; sets
  `vblank := true`, `nmi_pending := st.nmi_pending || st.nmi_enabled`, and
  `until_tick := MIN_TICK_GAP` (or `0` if `dmc_active`), preserving `nmi_inhibit`.
- **`StepNmi prg st st'` (`EvNmi`)**: requires `st.nmi_pending ≡ true` and
  `st.nmi_inhibit ≡ false`; updates `regs` via `exec_nmi` and stack RAM via
  `apply_ram_writes st.ram (trace_nmi st.regs)`, clears `nmi_pending` and
  `nmi_inhibit`, leaves `vblank` unchanged (matching hardware), and sets
  `until_tick := MIN_TICK_GAP` (or `0` if `dmc_active`).
- **`StepIrq prg st st'` (`EvIrq`)**: enabled only when `flag_i st.regs.p ≡ false`;
  updates `regs` via `exec_irq` and stack RAM via `trace_irq`. For programs that
  keep `I = 1`, `irq_blocked_when_i_set` proves this step is never enabled;
  including it keeps R1 unconditional for all NROM programs.

`LRun prg s0 evs s_end` is the inductive sequence of `LStep` transitions.

## 2. Frame counting and the game property (`frames_after_start`, `GameBound`)

- `count_ticks evs` counts `EvTick` events in `evs`.
- `has_start s evs` tracks whether Start (`START_MASK = 8`, bit 3 of either pad)
  has been held by the end of `evs`.
- `frames_after_start started evs`:
  - With `started = false` (`wait_for_start = true`, the default of
    [optimality.md](optimality.md)): returns `(f_end + 1) - f_start` (frames
    from the first frame in which Start is held through the final frame,
    inclusive, matching [timing.md](timing.md); `0` if Start is never held).
  - With `started = true` (`wait_for_start = false`): identically equal to
    `count_ticks evs` (`frames_after_start_true_eq_count_ticks`).
  - Exactly additive over run concatenation (`frames_after_start_append`).

`GameBound prg goal T wait_for_start` (`GameBoundFromStart` specializes to
`wait_for_start = true`) states that for every `LRun prg (l_power_on prg) evs st`:

1. If `goal st.ram ≡ true`, then `T ≤ frames_after_start (not wait_for_start) evs`.
2. If `frames_after_start (not wait_for_start) evs < T`, then `OfficialAt prg st`
   (no agreeing memory fetches an unofficial opcode before `T` frames elapse).

## 3. Theorem R1 statement (`R1Statement`, `NesProjectsToL`, `ConsoleGameBound`)

Stated in [`crates/lift/specs/Machine.antt`](../crates/lift/specs/Machine.antt)
against `CycleHooks` and `cycle_spec` from `crates/nes/specs/MemoryMap.antt`,
`ports_power_on` from `crates/nes/specs/Ports.antt`, `Board.Nrom` from
`crates/cart/types`, and `encode_cpu` from `crates/cpu/specs/StateCodec.antt`.

`R1Statement h` states that for every NROM PRG image `prg`, every power-on
console state `nes0` satisfying `IsNromPowerOn prg nes0` (all-zero RAM; all
other `PowerOn` parameters universally quantified), every `out0 : Output`, and
every reset-free cycle input sequence `inputs` (`AllNoReset inputs`), whenever
`nes_end = (run_nes_end h nes0 out0 inputs).0` is at an instruction boundary
(`cpu_at_fetch nes_end.cpu ≡ true`), either:

- there is a run `LRun prg (l_power_on prg) evs lst` with `lst.ram ≡ nes_end.ram`,
  `lst.regs ≡ regs_of_cpu nes_end.cpu`, `count_ticks evs ≡ nes_end.counters.vblanks`,
  and `frames_after_start false evs ≤ nes_frames_after_start h false nes0 out0 inputs`; or
- some valid run of **L** with no more frames reaches a state failing `OfficialAt`.

`r1_and_lbound_implies_console_bound` in
[`crates/lift/proofs/MachineProofs.antt`](../crates/lift/proofs/MachineProofs.antt)
proves that `R1Statement h` and `GameBound prg goal T wait_for_start` together
imply `ConsoleGameBound h prg goal T wait_for_start`.

The prerequisites needed from `crates/cpu`, `crates/ppu`, and `crates/nes` to
discharge `R1Statement h` are listed in full in `crates/lift/specs/Machine.antt`.

## 4. The proved interpreter of **L** ([`crates/lift/src/`](../crates/lift/src/), [`crates/lift/specs/Interp.antt`](../crates/lift/specs/Interp.antt))

An executable instruction-level interpreter of **L** in plain `#![total]` Rattle
(zero `#[partial]`, zero axioms) is proved equal to `Machine.antt`:

- [`crates/lift/src/state.rt`](../crates/lift/src/state.rt): concrete plain-data
  types (`Regs`, `Pads`, `Ports`, `LState`, `Oracle`), memory reads (`prg_read`,
  `ram_read`, `port_shift_val`, `joy_port_exact`, `read_byte`), and non-instruction
  transitions (`power_on`, `step_tick`, `step_nmi`, `step_irq`). Each carries an
  `ensures sem` clause matching its `Machine.antt` counterpart (`l_power_on`,
  `StepTick`, `StepNmi`, `StepIrq`, `oracle_mem`).
- [`crates/lift/src/decode.rt`](../crates/lift/src/decode.rt): 256-entry
  `ADDR_MODE` and `OPCODE_OP` tables (`255` for the 105 unofficial opcodes).
  [`crates/lift/proofs/DecodeProofs.antt`](../crates/lift/proofs/DecodeProofs.antt)
  proves `decode_official` agrees identically with
  `Rattle.cpu.specs.Instructions.decode_official` on all 256 byte values (`0..255`).
- [`crates/lift/src/ops.rt`](../crates/lift/src/ops.rt): ALU, shift/rotate,
  compare, load/store, flag, implied, and branch helpers, proved in
  [`crates/lift/proofs/OpsProofs.antt`](../crates/lift/proofs/OpsProofs.antt)
  against `crates/cpu/specs/Ops.antt` and `Instructions.antt`.
- [`crates/lift/src/bus.rt`](../crates/lift/src/bus.rt): zero-allocation bus
  side-effect accumulator `BusAcc` (`init`, `read`, `write`, `finish`), proved in
  [`crates/lift/proofs/InterpProofs.antt`](../crates/lift/proofs/InterpProofs.antt)
  (`bus_acc_finish_eq_finish_instr`) to compute `apply_trace`, `last_enables_nmi`,
  `cycles_instr`, and `finish_instr_state` identically.
- [`crates/lift/src/step.rt`](../crates/lift/src/step.rt): `step_instr` over all
  151 official opcodes (unofficial opcodes return `None`), proved in
  [`crates/lift/proofs/StepProofs.antt`](../crates/lift/proofs/StepProofs.antt)
  (`step-step_instr-returns-clause-sem`) to satisfy both:
  - `Some(next) => step_instr_spec prg st pads oracle next × StepInstr prg st pads next`
  - `None => decode_official (oracle_mem prg st pads oracle st.regs.pc) ≡ none`

### Localization of `crates/cpu/specs` dependencies (`JSR` read ordering)

All direct references to `crates/cpu/specs` instruction/interrupt definitions
(`exec_instr`, `trace_instr`, `cycles_instr`, `exec_nmi`, `trace_nmi`, `exec_irq`,
`trace_irq`, `exec_reset`) are isolated in the adapter section of
`crates/lift/specs/Machine.antt` (`cpu_exec_instr_regs`, `cpu_trace_instr`,
`cpu_cycles_instr`, `cpu_exec_nmi_regs`, `cpu_trace_nmi`, `cpu_exec_irq_regs`,
`cpu_trace_irq`, `cpu_exec_reset_regs`).

The only code and proof items sensitive to whether `JSR` reads `pc + 2` before
or after pushing the return address to the stack are:
- `step_ctrl_modes` (`MODE_JSR` arm) in [`crates/lift/src/step.rt`](../crates/lift/src/step.rt),
- the `MJsr` arm of `step-step_ctrl_modes-returns-clause-sem` in
  [`crates/lift/proofs/StepProofs.antt`](../crates/lift/proofs/StepProofs.antt),
- `jsr_b2_after` and `abs_step_ctrl_modes` (`MODE_JSR` arm) in
  [`crates/lift/src/abs_step.rt`](../crates/lift/src/abs_step.rt), and
- `abs_step-jsr_b2_after-returns-clause-sem` and the `MJsr` arm of
  `abs_step-abs_step_ctrl_modes-returns-clause-sem` in
  [`crates/lift/proofs/AbsStepProofs.antt`](../crates/lift/proofs/AbsStepProofs.antt).

All four have been updated to match the corrected `crates/cpu/specs/Instructions.antt`
semantics (reading `pc + 2` from post-push memory `mem_write (mem_write m sp0 hi) sp1 lo`).

## 5. Binary Certificate Format (`RLFT` v1 — Stable)

This format is fixed and stable across both whole-byte and bit-level
certificates (unchanged between Phases C and D). Untrusted search and
abstract-interpretation tools (`tools/lift/abs`, `tools/lift/vsa`) may emit
certificates directly in this format.

All multi-byte integers are **little-endian**. Every table consists of
**fixed-size records** laid out contiguously immediately after the 64-byte
header, with no padding between tables and no trailing bytes.

### Encodings

- **Byte constraint `(val: u8, mask: u8)`**: constrains a concrete byte `b` to
  satisfy `(b & mask) == val`. Canonical form is mandatory: `(val & !mask) == 0`.
  - `(0x00, 0x00)`: unconstrained (unknown byte).
  - `(v, 0xFF)`: exact known byte `b == v`.
  - Partial `mask` (`0x01..=0xFE`): known bits (accepted on all member
    registers, RAM entries, shift registers, and `InputNodeRec` bit-split
    leaves).
- **`TriBool: u8`**: `0 = False`, `1 = True`, `2 = Any` (values `> 2` rejected).

### File Layout

```text
Offset 0                                       : Header        (64 bytes)
Offset 64                                      : GoalRec[]     (goal_count   *  4 bytes)
Offset 64 + 4*G                                : MemberRec[]   (member_count * 56 bytes)
Offset 64 + 4*G + 56*M                         : RamRec[]      (ram_count    *  4 bytes)
Offset 64 + 4*G + 56*M + 4*R                   : InputNodeRec[](input_count  * 16 bytes)
Offset 64 + 4*G + 56*M + 4*R + 16*I            : TargetRec[]   (target_count *  4 bytes)
```

Total byte length must equal `64 + 4*G + 56*M + 4*R + 16*I + 4*E` exactly.

### Header (64 bytes)

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 4 | `[u8; 4]` | `magic` | ASCII `"RLFT"` (`52 4C 46 54`). |
| 4 | 2 | `u16` | `version` | Must be `1`. |
| 6 | 2 | `u16` | `flags` | Bit 0 (`1`): `wait_for_start` (`1` = count from first Start press; `0` = count all ticks from power-on). Bit 1 (`2`): `require_dmc_silent` (`1` = enforce `DmcSilentBound`, i.e., `dmc_active` stays `false` and no reachable instruction before the bound writes `$4015` bit 4 = 1). Bits 2–15 must be `0`. |
| 8 | 4 | `u32` | `bound_t` | Claimed lower bound **T** (frames). |
| 12 | 4 | `u32` | `init_member` | Member index (`< member_count`) covering `(not wait_for_start, l_power_on prg)` with `h ≥ bound_t`. |
| 16 | 4 | `u32` | `all_states_member` | Member index (`< member_count`) of the `AllStates` member (`h == 0`, `kind == KIND_ZERO`, all fields unconstrained, `ram_len == 0`). |
| 20 | 4 | `u32` | `max_nodes` | Per-member abstract worklist node budget (`1 ..= 1_048_576`). |
| 24 | 4 | `u32` | `goal_count` | Number of `GoalRec` records (`≥ 1`). |
| 28 | 4 | `u32` | `member_count` | Number of `MemberRec` records (`≥ 1`). |
| 32 | 4 | `u32` | `ram_count` | Number of `RamRec` records. |
| 36 | 4 | `u32` | `input_count` | Number of `InputNodeRec` records. |
| 40 | 4 | `u32` | `target_count` | Number of `TargetRec` records. |
| 44 | 4 | `u32` | `prg_len` | Expected PRG ROM length in bytes (`0` = unchecked; else must equal `prg.len()`). |
| 48 | 16 | `[u8; 16]` | `reserved` | Must be all `0`. |

### `GoalRec` (4 bytes)

Conjunction of RAM bit-mask constraints defining the concrete goal predicate:
`goal_holds(goals, ram) ⇔ ∀ g ∈ goals, (ram[g.addr] & g.mask) == g.val`.

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 2 | `u16` | `addr` | Internal RAM offset (`0 ..= 2047`). |
| 2 | 1 | `u8` | `val` | Required masked bit values (`(val & !mask) == 0`). |
| 3 | 1 | `u8` | `mask` | Bit mask (`mask != 0`; `0xFF` for exact byte match). |

### `MemberRec` (56 bytes)

Each member `i` (`0 .. member_count`) describes a set of concrete `(started, LState)`
pairs, a potential `h`, and how its outgoing transitions are witnessed.

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 4 | `u32` | `h` | Lower bound on frames remaining from any concrete state in this member. |
| 4 | 1 | `u8` | `kind` | Transition witness kind (see table below). |
| 5 | 1 | `u8` | `pc_known` | `0` = PC unconstrained (`pc` must be `0`); `1` = PC exact (`pc`). |
| 6 | 2 | `u16` | `pc` | Exact 16-bit program counter when `pc_known == 1`. |
| 8 | 2 | `u16` | `stop_pc` | For `KIND_UNTIL_PC`: stop PC. For `KIND_SPLIT`: split selector (see below). Otherwise `0`. |
| 10 | 1 | `u8` | `split_bit` | For `KIND_SPLIT` on RAM/reg: bit index `0..=7`. Otherwise `0`. |
| 11 | 1 | `u8` | `started` | `TriBool` for whether Start has already been held. |
| 12 | 2 | `u8, u8` | `a_val, a_mask` | `AbsByte` for `A`. |
| 14 | 2 | `u8, u8` | `x_val, x_mask` | `AbsByte` for `X`. |
| 16 | 2 | `u8, u8` | `y_val, y_mask` | `AbsByte` for `Y`. |
| 18 | 2 | `u8, u8` | `s_val, s_mask` | `AbsByte` for `S`. |
| 20 | 2 | `u8, u8` | `p_val, p_mask` | `AbsByte` for `P` (each bit is a 3-valued flag). |
| 22 | 2 | `u8, u8` | `shift0_val, shift0_mask` | `AbsByte` for `ports.shift0`. |
| 24 | 2 | `u8, u8` | `shift1_val, shift1_mask` | `AbsByte` for `ports.shift1`. |
| 26 | 1 | `u8` | `nmi_enabled` | `TriBool`. |
| 27 | 1 | `u8` | `vblank` | `TriBool`. |
| 28 | 1 | `u8` | `nmi_pending` | `TriBool`. |
| 29 | 1 | `u8` | `nmi_inhibit` | `TriBool`. |
| 30 | 1 | `u8` | `strobe` | `TriBool`. |
| 31 | 1 | `u8` | `dmc_active` | `TriBool`. |
| 32 | 4 | `u32` | `min_until_tick` | Concrete `st.until_tick ≥ min_until_tick` (`0` = unconstrained). |
| 36 | 4 | `u32` | `ram_start` | Start index in `RamRec[]` (`ram_start + ram_len ≤ ram_count`). |
| 40 | 2 | `u16` | `ram_len` | Count of `RamRec` entries (`0 ..= 2048`), strictly ascending by `addr`. |
| 42 | 2 | `u16` | `default_target_len` | For stepped kinds: length in `TargetRec[]` for paths finishing without latching `$4016`. Otherwise `0`. |
| 44 | 4 | `u32` | `aux0` | Stepped kinds: `input_root` (`< input_count`, or `0xFFFF_FFFF` for no input tree). `KIND_SPLIT`: `child_zero` (`> i`). `KIND_ZERO`: `0`. |
| 48 | 4 | `u32` | `aux1` | Stepped kinds: `default_target_start` (`aux1 + default_target_len ≤ target_count`). `KIND_SPLIT`: `child_one` (`> i`). `KIND_ZERO`: `0`. |
| 52 | 4 | `u32` | `reserved` | Must be `0`. |

#### Member `kind` values

| Value | Name | Semantics |
|---:|---|---|
| `0` | `KIND_ZERO` | Requires `h == 0`. Vacuously closed (no expansion). |
| `1` | `KIND_UNTIL_NMI` | Abstractly steps from member `i` (requiring ≥ 1 concrete `LStep`) and stops immediately after `EvNmi`. Used for both the reset routine (`l_power_on` → first `NMI_VEC`) and NMI-entry-to-NMI-entry frames (`NMI_VEC` → next `NMI_VEC`, where normal runs and `$2002`-loop overrun frames merge at the same `NMI_VEC` member). |
| `2` | `KIND_UNTIL_RTI` | Abstractly steps from member `i` through an `EvNmi` and stops immediately after the matching `RTI` (idle-to-idle certificates). |
| `3` | `KIND_UNTIL_PC` | Abstractly steps from member `i` (≥ 1 `LStep`) and stops whenever `pc == stop_pc` (arbitrary cutpoint). |
| `4` | `KIND_SPLIT` | Zero-step logical case split into `child_zero = aux0` and `child_one = aux1` with strict DAG order `i < child_zero < member_count` and `i < child_one < member_count`, `h(i) ≤ h(child_zero)`, `h(i) ≤ h(child_one)`, where `child_zero` subsumes `refine(i, stop_pc, split_bit, false)` and `child_one` subsumes `refine(i, stop_pc, split_bit, true)`. Supports arbitrary value-set partitions (`tools/lift/vsa`) and pre-step bit-splits (`tools/lift/abs`). |

#### `KIND_SPLIT` selector encoding (`stop_pc`)

- `0x0000 ..= 0x07FF`: RAM byte at `stop_pc`, bit `split_bit` (`0..=7`).
- `0x1000 ..= 0x1006`: register `A, X, Y, S, P, shift0, shift1` respectively, bit `split_bit` (`0..=7`).
- `0x2000 ..= 0x2006`: `TriBool` field `started, nmi_enabled, vblank, nmi_pending, nmi_inhibit, strobe, dmc_active` respectively (`split_bit` must be `0`).

### `RamRec` (4 bytes)

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 2 | `u16` | `addr` | RAM offset (`0 ..= 2047`). Strictly ascending within a member's slice. |
| 2 | 1 | `u8` | `val` | Known bit values (`(val & !mask) == 0`). |
| 3 | 1 | `u8` | `mask` | Non-zero bit mask (`1..=0xFF`). |

Any RAM address not listed in a member's `RamRec` slice is unconstrained `(0x00, 0x00)`.

### `InputNodeRec` (16 bytes)

A finite DAG binary bit-split tree partitioning all 65,536 `(pad0, pad1)` pairs
at the first `$4016` strobe latch (`strobe: true → false`) inside a stepped
member. Walking from `input_root` starts at `(v0=0, m0=0, v1=0, m1=0)`; each
`INPUT_SPLIT` fixes one bit of `pad0` (`split_bit ∈ 0..=7`) or `pad1`
(`split_bit ∈ 8..=15`) to `0` (`zero_child`) or `1` (`one_child`). Because
completeness is structural, an incomplete input partition is unrepresentable.

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 1 | `u8` | `kind` | `0 = INPUT_LEAF`, `1 = INPUT_SPLIT`. |
| 1 | 1 | `u8` | `split_bit` | For `INPUT_SPLIT`: `0..=7` (`pad0` bit), `8..=15` (`pad1` bit `split_bit - 8`). For `INPUT_LEAF`: `0`. |
| 2 | 2 | `u16` | `target_len` | For `INPUT_LEAF`: slice length in `TargetRec[]`. For `INPUT_SPLIT`: `0`. |
| 4 | 4 | `u32` | `field0` | `INPUT_LEAF`: `target_start`. `INPUT_SPLIT`: `zero_child` (`> node_idx` and `< input_count`). |
| 8 | 4 | `u32` | `field1` | `INPUT_LEAF`: `0`. `INPUT_SPLIT`: `one_child` (`> node_idx` and `< input_count`). |
| 12 | 4 | `u32` | `reserved` | Must be `0`. |

### `TargetRec` (4 bytes)

A single `u32` member index (`< member_count`). When a path of a stepped member
reaches its stopping boundary, the checker checks only the tiny candidate slice
for its active input leaf (or `default_target_start .. + default_target_len` if
no `$4016` latch occurred) — `O(1)` per join-based successor (`target_len == 1`)
and independent of fork order, with no search over the member table.

### Handling `$2002` Oracle Spin Loops and Handler Cycle Bounds

- The abstract state tracks `min_until_tick: u32`, a sound lower bound on
  `st.until_tick` (decremented on each instruction by its cycle count, plus 514
  on `$4014` OAM DMA, saturating at `0`, and reset to `MIN_TICK_GAP = 20000` on
  `EvTick` and `EvNmi` when `!dmc_active`).
- While `min_until_tick > 0`, `EvTick` is disabled (proving a short preamble or
  handler cannot be interrupted by a nested NMI).
- On a backward branch returning to an already-visited `pc` in a state that is
  identical in every field except `min_until_tick` (such as `BIT $2002;
  BPL/BVS/BVC -` or idle `JMP self`), the worklist sets `min_until_tick := 0`.
  It joins nothing else.
  Once `min_until_tick == 0`, the abstract step explores both the no-tick path
  and the `EvTick` path (`vblank := true`, `min_until_tick := 20000`, and `+1`
  frame cost when `started == true`). Because the widened node subsumes every
  subsequent iteration, any `$2002` spin loop closes in a handful of worklist
  nodes while soundly accounting for unbounded iterations and possible VBlank
  overruns.
- With `KIND_UNTIL_NMI` (members at `NMI_VEC`), both a non-overrun frame
  (`RTI` → idle → `EvTick` → `EvNmi`) and a `$2002`-loop overrun frame
  (`EvTick` during/after loop → `STA $2000` sets `nmi_pending` → `RTI` → `EvNmi`)
  land on the same `NMI_VEC` successor member with frame cost `≥ 1`. Conversely,
  a buggy handler that re-enables NMI via `$2000` without clearing `vblank` via
  `$2002` reaches `NMI_VEC` with frame cost `0` and is rejected whenever `h`
  decreases.

## 6. Bit-Level Abstract Interpreter, Certificate Checker, and Theorem R3

Every module in `crates/lift/src/` is `#![total]`, plain data, zero IO, zero
`#[partial]`, and zero axioms:

- [`crates/lift/src/abs.rt`](../crates/lift/src/abs.rt): bit-level abstract
  state domain (`AbsByte` known-bits `(val, mask)`, 3-valued flags on `P`,
  `AbsRegs`, `AbsState`, `CostBound`, `ExecNode`, `TriBool` helpers, bit-level
  `bit_not`/`bit_ora`/`bit_and_abs`/`bit_eor`/`bit_asl`/`bit_lsr`/`bit_rol`/`bit_ror`/
  `set_bit_tb`/`is_zero_tb`/`set_nz_abs`, join, and subsumption).
- [`crates/lift/src/abs_bus.rt`](../crates/lift/src/abs_bus.rt): sound bit-level
  abstract bus accumulator (`AbsBus`: `init`, `read`, `read_pure`, `write`,
  `write_ram_masked`, `write_ram_range`, `write_rom_noop`, `finish`) tracking
  RAM (including masked indexed stores that widen only slots matching an
  index's `(val, mask)`), PPUCTRL/PPUSTATUS flags, NMI edge/inhibit,
  `$4016`/`$4017` strobe and bit-level shifts (`shift_right_hi`), `$4015` DMC,
  `$4014` OAM DMA cycles, and `min_until_tick`.
- [`crates/lift/src/abs_ops.rt`](../crates/lift/src/abs_ops.rt): sound
  non-forking bit-level transfer functions for all 151 official 6502 opcodes
  (`abs_add8` 8-bit ripple-carry unifying `ADC`/`SBC`/`CMP`/`CPX`/`CPY`/`INC`/
  `DEC`/`INX`/`INY`/`DEX`/`DEY`, exact bit-level logical/shift/rotate/`BIT`/
  `PHP`/`PLP`/`PLA`/flag updates, 3-valued `abs_branch_taken`, and
  `abs_refine_branch`).
- [`crates/lift/src/abs_step.rt`](../crates/lift/src/abs_step.rt): sound
  bit-level abstract single-step relation (`abs_step_all`) covering `EvInstr`,
  `EvTick`, `EvNmi`, and `EvIrq`: non-forking `$4016`/`$4017` reads (bit 0 from
  shift register, bits 1–4 known 0, bits 5–7 unknown), masked indexed RAM reads,
  stores, and read-modify-write instructions (`abs_read_ram_masked`,
  `abs_apply_ram_masked`) for both zero-page indexed and absolute indexed modes,
  branch-flag refinement on both arms of conditional branches, and partial-mask
  `InputLeaf` splitting on clean `$4016` strobe latches.
- [`crates/lift/src/cert.rt`](../crates/lift/src/cert.rt): RLFT v1 parser
  (`parse_certificate`), structural validator, per-member verifier (linear in the
  certificate: one bounded worklist run per stepped member with straight-line
  run compression via `can_skip_second`, `can_straight_advance`,
  `step_straight_run`, and `check_step_outs`, plus `O(1)` slice lookup per
  successor, no search; supports partial-mask constraints and `KIND_SPLIT` on
  RAM bits, register bits, and `TriBool` fields), `check_certificate`, and
  `verify_certificate_bytes`.
- [`tools/liftcheck/src/main.rt`](../tools/liftcheck/src/main.rt): CLI executable
  `liftcheck <rom.nes> <cert.rlft>` printing `accepted <T>` or
  `rejected: <reason>`.

### Safety Specification (`crates/lift/specs/Safety.antt`) and Theorem R3 (Verbatim Statements)

To compose directly with Theorem R1 on the NTSC console (`crates/lift/specs/R1.antt`),
[`crates/lift/specs/Safety.antt`](../crates/lift/specs/Safety.antt) defines:

```antt
abbrev pub Path : List ℕ → List LEvent → LState → Type 0
Path prg es s = LRun prg (l_power_on prg) es s

-- A restriction is an obligation of a certificate, never an assumption
-- about paths in the game. Any failure must be exposed at an L prefix.
abbrev pub Check : Type 0
Check = Regs → Mem → Instr → Bool

abbrev pub official_only : Check
official_only _ _ _ = true

abbrev pub SafeAt : Check → List ℕ → LState → Type 0
SafeAt check prg s =
    (pads : Pads) (mem : Mem) → PadsValid pads → MemAgrees prg s pads mem →
    (k : Instr) × (decode_official (mem s.regs.pc) ≡ some k) × (check s.regs mem k ≡ true)

abbrev pub GameBoundSafe : Check → List ℕ → GoalPred → ℕ → Bool → Type 0
GameBoundSafe check prg g d wait =
    (es : List LEvent) (s : LState) → Path prg es s →
    (g s.ram ≡ true → d ≤ frames_after_start (not wait) es)
    × (frames_after_start (not wait) es < d → SafeAt check prg s)

abbrev pub safe_instr : Check
safe_instr r m k =
  leb 32768 r.pc
  && leb r.pc 65533
  && flag_i r.p
  && not (is_brk_mode k.mode)
  && not (is_rmw_4016 r m k)

abbrev pub DmcSilentAt : List ℕ → LState → Type 0
DmcSilentAt prg s =
  (s.dmc_active ≡ false)
  × ((pads : Pads) (s' : LState) → StepInstr prg s pads s' → s'.dmc_active ≡ false)

abbrev pub DmcSilentBound : List ℕ → ℕ → Bool → Type 0
DmcSilentBound prg d wait =
  (es : List LEvent) (s : LState) → Path prg es s
  → frames_after_start (not wait) es < d
  → DmcSilentAt prg s
```

Because `AbsState` tracks all 2,048 RAM bytes (including the stack page `$0100-$01FF`)
at bit precision `(val, mask)`, NMI entry (`push_interrupt_stack`) records bit 2 (`I = 1`)
on the pushed stack status byte, and `RTI` / `PLP` restore bit 2 directly from that
stack byte; any path on which `I` becomes `0` or unknown is rejected at the very next
instruction by `abs_safe_instr`.

In [`crates/lift/proofs/CertProofs.antt`](../crates/lift/proofs/CertProofs.antt):

```antt
pub r3_certificate_implies_game_bound_safe :
  (prg : List ℕ) (cert : RtCert) (T : ℕ)
  → CertAccepted prg cert T
  → GameBoundSafe safe_instr prg (goal_holds_spec cert.goals) T cert.wait_for_start
    × (cert.require_dmc_silent ≡ true → DmcSilentBound prg T cert.wait_for_start)

pub r3_safe_from_start :
  (prg : List ℕ) (cert : RtCert) (T : ℕ)
  → CertAccepted prg cert T
  → cert.wait_for_start ≡ true
  → GameBoundSafe safe_instr prg (goal_holds_spec cert.goals) T true

pub game_bound_safe_implies_game_bound :
  (check : Check) (prg : List ℕ) (g : GoalPred) (T : ℕ) (wait : Bool)
  → GameBoundSafe check prg g T wait
  → GameBound prg g T wait

pub r3_certificate_implies_game_bound :
  (prg : List ℕ) (cert : RtCert) (T : ℕ)
  → CertAccepted prg cert T
  → GameBound prg (goal_holds_spec cert.goals) T cert.wait_for_start

pub r3_from_start :
  (prg : List ℕ) (cert : RtCert) (T : ℕ)
  → CertAccepted prg cert T
  → cert.wait_for_start ≡ true
  → GameBoundFromStart prg (goal_holds_spec cert.goals) T
```

Directly on the executable Rattle checker in
[`crates/lift/src/cert.rt`](../crates/lift/src/cert.rt) (discharged in
[`crates/lift/proofs/CertCheckProofs.antt`](../crates/lift/proofs/CertCheckProofs.antt)
via `r3_certificate_implies_game_bound_safe`):

```rust
pub fn check_certificate(prg: &[u8], cert: &Certificate) -> Result<u32, CertError>
    ensures r3 {
        (t : ℕ) → result ≡ Ok t
        → specs.GameBoundSafe specs.safe_instr prg.now (specs.goal_holds_spec cert.now.goals) t cert.now.wait_for_start
          × (cert.now.require_dmc_silent ≡ true
             → specs.DmcSilentBound prg.now t cert.now.wait_for_start)
    }

pub fn verify_certificate_bytes(prg: &[u8], bytes: &[u8]) -> Result<u32, CertError>
    ensures r3 {
        (t : ℕ) → result ≡ Ok t
        → (cert : types.cert-Certificate)
          × specs.GameBoundSafe specs.safe_instr prg.now (specs.goal_holds_spec cert.goals) t cert.wait_for_start
          × (cert.require_dmc_silent ≡ true
             → specs.DmcSilentBound prg.now t cert.wait_for_start)
    }
```

A reader who trusts only `crates/lift/specs/Machine.antt`, `Safety.antt`
(`LRun`, `frames_after_start`, `SafeAt`, `safe_instr`, `GameBoundSafe`,
`DmcSilentBound`), `goal_holds_spec`, and the Rattle compiler needs to inspect
nothing inside the checker or abstract interpreter: whenever
`check_certificate(prg, cert)` returns `Ok(t)`, every run of **L** from
`l_power_on prg` that reaches a RAM state satisfying `cert.goals` takes at least
`t` frames, and every state before `t` frames satisfies `SafeAt safe_instr`
(official opcode, `PC ∈ $8000..$FFFD`, `I = 1`, not `BRK`, not RMW targeting
`$4016`), plus `DmcSilentAt` before `t` frames when `cert.require_dmc_silent` is
set. Combined with Theorem R1 (consuming `GameBoundSafe safe_instr`), acceptance
implies the console lower bound.

That is a statement about the parsed `cert`. The contract of
`verify_certificate_bytes` says only that *some* certificate has the property:
nothing proved ties its goals, its clock or its flag to the bytes of the file,
and `liftcheck` prints only `accepted t`. Until that is closed (below), a
reader of `accepted t` has to decode the file's header to know which goal,
which clock and which flag were checked.

## 7. The checker on a real game, and what limits it

The checker was run on a private cartridge image of the game of
[optimality.md](optimality.md) (never in the repository), with that page's end
condition as the goal and both controllers free on every step from power-on. The
executable was `/work/build/liftcheck`, built by `tools/builder.sh liftcheck
'flags=-O3 --whole-program'`: the same sources whose proofs the hosted job
checks, but compiled by the build that checks no proof. Certificates, the
generator that wrote them and its notes stay outside the repository.

### Certificates the checker accepted

1. **From power-on, on the power-on clock** (`wait_for_start = false`,
   `require_dmc_silent = true`): `accepted 26`.
   - 32 members, 62,428 `RamRec` entries, no input nodes, 34 targets, 251,712
     bytes; 25.350 s and peak 236,184 KiB with straight-line stepping (down from
     34.982 s and 245,260 KiB before it).
   - By Theorem R3 this is `GameBoundSafe safe_instr prg (goal_holds_spec goals)
     26 false` and `DmcSilentBound prg 26 false`: for every run of **L** from
     power-on with RAM zero and both controllers arbitrary, the end condition
     does not hold within 26 steps of power-on, every state before step 26
     passes `SafeAt safe_instr`, and no step before step 26 enables the DMC
     channel.
   - This is **not** the theorem's clock. It counts from power-on, where the
     theorem counts from the first step on which Start is held, and it stops
     where the title screen begins. It shows the proved checker working on the
     real program from its real starting state, not a bound on play.
   - For the console it is conditional on Theorem R1.
2. **A throughput measurement**: a certificate for a 100-step stretch of the
   game's demonstration, with bound zero (`accepted 0`), made only to time the
   checker: 351 members, 712,099 `RamRec` entries, 2,869,424 bytes, 476,522
   worklist nodes, 2.176 s, peak 50,328 KiB.

### The theorem's clock: generated and locally verified, not yet checked within ten minutes

Any bound of one step or more with `wait_for_start = true` has to close
everything the game can do before Start is pressed (start-up, the title screen,
the demonstration, and the return from the demonstration to the title screen)
and then follow the loading of the first level, about 152 steps, before play
begins.

An untrusted generator (kept outside the repository) closed the entire pre-Start
cycle (start-up, the title screen including its initial warm-up frames, all
twelve phases of the demonstration, and the return from the demonstration back
to the title screen) together with the full loading stretch to `T = 152`,
writing RLFT v1 certificates for `T = 1` (85,142 members, 117,370,554 `RamRec`
entries, 474,672,140 bytes; 25.0 million worklist nodes, ~158 million total
abstract instruction steps) and `T = 152` (107,287 members, 125,315,836 `RamRec`
entries, 507,781,968 bytes; 26.3 million worklist nodes, ~199 million total
abstract instruction steps), both passing the generator's parallel C re-checker
with zero failures. **No certificate with a nonzero bound on the theorem's clock
has yet been accepted by `liftcheck` within the ten-minute command budget.**

Two checker additions were made and proved in this round (on top of the earlier
unknown-pointer read, masked RAM read, and `PC % 4096` bucket indexing):

1. **Masked indexed RAM writes** (`AbsBus::write_ram_masked`,
   `abs_apply_ram_masked`): zero-page indexed and absolute indexed RAM stores
   and read-modify-write instructions widen only RAM addresses consistent with
   the index byte's known-bit mask `(val, mask)` rather than an entire 256-byte
   range.
2. **Straight-line stepping** (`step_straight_run`, `can_straight_advance`,
   `can_skip_second`, `check_step_outs`): advances through chains of
   single-successor (or two-successor where the second successor is subsumed by
   the current node, such as an already-subsumed tick transition) non-stopping
   instructions without copying intermediate states into the worklist or
   scanning buckets.

All four safety/soundness mutation checks owed from the previous round (dropping
the I-flag check in `abs_safe_instr`, dropping the indexed-by-X controller-port
read-modify-write check in `abs_safe_instr`, skipping the post-step DMC-silent
check in `check_successor`, and making `jsr_b2_after` return `b2`
unconditionally) were run against `tools/prove.sh cert`, failed to prove on the
expected goals, and were restored.

### What limits it

1. **Per-instruction state copying inside `abs_step_all` / `AbsBus`.** Although
   straight-line stepping cut worklist nodes by roughly 5× on the full-game
   certificates, each abstract instruction step still copies the full 4 KiB
   abstract RAM arrays several times across `AbsBus::init`, `AbsBus::finish`,
   and `StepOut`, capping throughput on the builder at ~230–250 thousand
   abstract instruction steps per second. At ~158–199 million total steps across
   85–107 thousand members, a single-threaded `liftcheck` run exceeds ten
   minutes (and placing a ~500 MiB input file on `/tmp`'s `tmpfs` inside the
   1,500 MiB sandbox cgroup exhausts RAM; placing it on disk in `/work` fits in
   memory). Mutating RAM in place along straight-line runs (or storing a small
   write log in `AbsBus` instead of a full RAM copy) would remove this bottleneck.
2. **Removing the 3× sprite-rotation phase multiplier in the generator.**
   Masked indexed RAM writes are now proved and preserve the byte just beyond
   the sprite table under a two-bit alignment mask, but collapsing the three
   phases of the routine that rotates the order of the sprites in the generator
   also requires cutting its sprite-table update loop so unknown-phase carries
   do not branch exponentially. Doing so would cut the demonstration member and
   step counts roughly in thirds.
3. **No relation between bytes, and no arithmetic modulo a constant.** Closing
   the demonstration still needs four explicit phases of a frame counter modulo
   four and a split on one more of its bits, and a loop that counts down a table
   of timers of unknown value needs alternating cut points to avoid 2^36 branches.
4. **The format repeats RAM tables.** RLFT v1 shares a table only between
   members whose tables are identical; members that differ in a few bytes each
   emit 1,500 to 2,000 records, which is ~500 MiB at ~100 thousand members.
   Tables stored as differences from a base (a future v2 format, keeping v1
   accepted) would be roughly an order of magnitude smaller.

### Open findings of an independent review

A read-only review of this crate at the snapshot above found no way to make the
checker accept a bound that is false of L for the goal in the certificate: an
empty member or goal list, a bound above the initial member's counter and an
initial member that already has Start held are all rejected; L can get stuck at
an unofficial opcode, but the safety clause rules that out before the bound;
and the safety check rejects each of the six programs on which the unguarded
statement was false. What it found open, none of it fixed yet:

1. **The file is not tied to the theorem** (above): the parser has no contract,
   so the bytes-level statement is about some certificate, and the tool prints
   neither the goal nor the clock nor the flag nor which program it read.
2. **Goal lists may contradict themselves** (two records for one byte), which
   makes a goal that never holds and a bound that is true and says nothing. The
   structure check should require ascending addresses.
3. **The tool accepts images it should refuse**: a region other than NTSC, a
   program that is not 16 or 32 KiB, a trainer, and headers whose mapper number
   only looks like zero.
4. **Two clocks, two conventions.** With `wait_for_start = false` the count is
   the number of frame ticks so far (zero during the first frame). With
   `wait_for_start = true` it is one from the instruction on which Start is
   first held and grows by one at each later tick, so a state inside the frame
   at whose end the goal first holds has the count of
   [optimality.md](optimality.md), and a state after that frame's tick has one
   more. The theorem is stated for every reachable state, so the bound is sound
   either way; the convention has to be stated wherever a number is quoted.
5. **Power-on.** L starts with the vertical-blank flag clear and reads
   controller bits 1 to 4 as zero. A console that powers on with the flag set,
   or with other hardware on the controller port, is outside the statement
   until R1's power-on condition says so.
6. **No progress lemma is stated** (a safe state has a step for every input);
   it follows from what is proved but is not a named theorem.
7. **Tests**: nothing exercises a certificate with both header flags set, the
   rejection of unknown versions, flags or reserved bytes, or the masked read
   through a zero-page pointer with a known base.

