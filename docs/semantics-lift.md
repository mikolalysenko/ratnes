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
booleans are `false` (including `vblank = false` in **L**'s abstraction, where
it tracks interrupt exposure since `$2002` is an oracle and warm-up suppresses NMI
before the first tick — `R1InitialFlag.antt`; `R1Choices.span` spans every
initial `Picture`), `ports` is `lports_power_on`, and `until_tick = 0`.

### Memory agreement and the controller bit-1 decision (`MemAgrees`)

In `crates/nes/specs/MemoryMap.antt` (`read_joy_val`) and `Ports.antt`:

```text
read_joy_val nes port pads = (nes.bus & 0xE0) | (ports_read_port ...).1
```

On a standard US NES-001 console with two standard controllers (74HC368
inverting buffers and `/OE` deduplication; Famicom expansion controllers and
microphones are outside this scope;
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
- `frames_after_start started evs` defines **two distinct clock conventions**
  (whichever convention applies must be stated next to every quoted bound):
  - **`from-start` (`wait_for_start = true`, `started = false`, the theorem's
    clock of [optimality.md](optimality.md))**: stays `0` across all ticks
    before the first `EvInstr` holding Start, adds `+1` on that first
    Start-holding `EvInstr`, and adds `+1` on every `EvTick` thereafter. On a
    run prefix ending strictly inside frame `f_end` **before** its closing
    `EvTick` `#(f_end + 1)`, this equals `(f_end + 1) - f_start` (matching
    [timing.md](timing.md) and Theorem R1's pre-closing-tick projection); on a
    run ending **after** `EvTick` `#(f_end + 1)`, it equals `f_end - f_start + 2`
    (`+1`).
  - **`from-power-on` (`wait_for_start = false`, `started = true`)**: 0-based
    count identically equal to `count_ticks evs`
    (`frames_after_start_true_eq_count_ticks`): `0` during frame 0 (before
    `EvTick` #1) and `k` during frame `k` (between `EvTick` `#k` and `#(k + 1)`),
    so a bound `T` excludes ticks `0 .. T - 1`.
  - Both clocks are strictly additive over run concatenation
    (`frames_after_start_append`).

`GameBound prg goal T wait_for_start` (`GameBoundFromStart` specializes to
`wait_for_start = true`) states that for every `LRun prg (l_power_on prg) evs st`:

1. If `goal st.ram ≡ true`, then `T ≤ frames_after_start (not wait_for_start) evs`.
2. If `frames_after_start (not wait_for_start) evs < T`, then `OfficialAt prg st`
   (no agreeing memory fetches an unofficial opcode before `T` frames elapse).

## 3. Projection to the frame where the game ends

The published bracket uses [the frame-end proof](semantics-r1.md)
and [`R1Console`](../crates/lift/proofs/R1Console.antt).
The proof checks the RAM observation at the closing frame even if the
CPU is part way through an instruction. It tracks the actual event
count across counter wraparound. See [the bracket contract](semantics-r1.md#what-the-bracket-means)
for the restrictions on the console, launch, goal and clock.

The older [`FetchOnly` specification](../crates/lift/specs/FetchOnly.antt)
and [conditional lemma](../crates/lift/proofs/FetchOnly.antt) are kept
separately. Under the hypothesis `R1Statement h`, the lemma derives
`ConsoleGameBound` from `GameBound` for observations at CPU fetch
boundaries. A frame can end between those boundaries. The frame-end
proof has no dependency on that hypothesis or lemma.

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
- **Progress lemma (`safe_state_progress`, `safe_instr_progress`)** in
  [`crates/lift/proofs/InterpProofs.antt`](../crates/lift/proofs/InterpProofs.antt):
  proves that for any non-empty valid `prg`, valid state `st` (`LStateValid st`),
  `SafeAt safe_instr prg st`, and any `PadsValid pads`, there exists `st'` with
  `StepInstr prg st pads st'` — establishing directly that **L** cannot get
  stuck before the certified bound `T` elapses.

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
Entries must have **strictly ascending `addr`** (rejecting duplicate or
contradictory constraints on the same RAM byte).

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 2 | `u16` | `addr` | Internal RAM offset (`0 ..= 2047`), strictly ascending across `GoalRec[]`. |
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
  (`abs_add8` masked byte addition unifying `ADC`/`SBC`/`CMP`/`CPX`/`CPY`/`INC`/
  `DEC`/`INX`/`INY`/`DEX`/`DEY`, exact bit-level logical/shift/rotate/`BIT`/
  `PHP`/`PLP`/`PLA`/flag updates, 3-valued `abs_branch_taken`, and
  `abs_refine_branch`).
- [`crates/lift/src/abs_step.rt`](../crates/lift/src/abs_step.rt): sound
  bit-level abstract single-step relation (`abs_step_all`) covering `EvInstr`,
  `EvTick` (skipping self-subsumed tick transitions via `tick_self_subsumed`),
  `EvNmi`, and `EvIrq`: non-forking `$4016`/`$4017` reads (bit 0 from
  shift register, bits 1–4 known 0, bits 5–7 unknown), masked indexed RAM reads,
  stores, and read-modify-write instructions (`abs_read_ram_masked`,
  `abs_apply_ram_masked`) for both zero-page indexed and absolute indexed modes,
  branch-flag refinement on both arms of conditional branches, and partial-mask
  `InputLeaf` splitting on clean `$4016` strobe latches.
- [`crates/lift/src/cert.rt`](../crates/lift/src/cert.rt): RLFT v1 parser
  (`parse_certificate`, `parse_cert_tables` with functional byte-decoding
  contracts), structural validator (enforcing strictly ascending goal and RAM
  addresses), zero-copy raw RAM table reader over `&bytes`, reusable exact+wild
  worklist (`EX_BUCKETS = 16384` keyed on `(pc, x, y, s, has_nmi, latched, leaf_idx)`
  plus `WL_BUCKETS = 4096` keyed on `pc`), straight-line run compression
  (`step_straight_run_raw`, `can_straight_advance`, `check_step_outs_raw`),
  `check_certificate`, `verify_certificate_claim`, and `verify_certificate_bytes`.

Outside the proved crate is the **unproved host CLI wrapper**:

- [`tools/liftcheck/src/main.rt`](../tools/liftcheck/src/main.rt): parses an
  iNES / NES 2.0 ROM image via `cart::parse`, refuses non-NROM (`mapper != 0`),
  non-NTSC (`region != Region::Ntsc`; accepts NTSC and NES 2.0 multi-region,
  refuses PAL and Dendy), 512-byte trainers, PRG sizes other than `16384` or
  `32768` bytes, non-standard console types in byte 7, non-zero NES 2.0
  submappers, dirty/archaic iNES 1.0 headers (bytes 7 bits 3–2, byte 9, or
  bytes 10–15 non-zero, per https://www.nesdev.org/wiki/INES), non-zero NES 2.0
  reserved bytes 12 (bits 7–2) or 13, miscellaneous ROMs in byte 14, non-standard
  expansion devices in byte 15 (only `0` unspecified or `1` standard
  NES/Famicom controllers accepted, per https://www.nesdev.org/wiki/NES_2.0),
  and trailing bytes beyond header + trainer + PRG + CHR (leaving `cart::parse`
  permissive for emulator replay); calls `verify_certificate_claim(&rom.prg, &cert_bytes)`;
  refuses goals in the 6502 stack page (`$0100-$01FF`, since console frame ends
  can fall between the two writes of a `JSR`, outside Theorem R1's `StackSafe`
  domain); enforces any caller-supplied `--expect-bound` (refusing `0` as
  vacuous), `--expect-clock`, `--expect-flags`, `--expect-dmc-silent`,
  `--expect-goals`, `--expect-prg-len`, or `--expect-prg-sha256` flags (rejecting
  repeated `--expect-*` flags with exit code 2 and naming the flag); and prints
  the full verified claim on one line:
  `<accepted|vacuous> <T> clock=<from-start|from-power-on> flags=0x<04X>(wait_for_start=<0|1>,require_dmc_silent=<0|1>) goals=<ADDR&MASK=VAL,...> prg_len=<N> prg_sha256=<64hex>`
  (`vacuous` instead of `accepted` when `T == 0`, with exit code 0; or
  `rejected: <reason>` on stderr with exit code 1, or 2 for repeated `--expect-*`).

### Safety Specification (`crates/lift/specs/Safety.antt`) and Theorem R3 (Verbatim Statements)

To compose directly with Theorem R1 on the NTSC console,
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

pub fn verify_certificate_claim(prg: &[u8], bytes: &[u8]) -> Result<VerifiedClaim, CertError>
    ensures r3 {
        (cl : types.cert-VerifiedClaim) → result ≡ Ok cl
        → (cl.bound_t ≡ specs.cert_bytes_bound_t bytes.now)
          × (cl.flags ≡ specs.cert_bytes_flags bytes.now)
          × (cl.wait_for_start ≡ specs.cert_bytes_wait_for_start bytes.now)
          × (cl.require_dmc_silent ≡ specs.cert_bytes_require_dmc_silent bytes.now)
          × (cl.prg_len ≡ specs.cert_bytes_prg_len bytes.now)
          × (cl.goals ≡ specs.cert_bytes_goals bytes.now)
          × specs.GameBoundSafe specs.safe_instr prg.now
              (specs.goal_holds_spec cl.goals)
              cl.bound_t
              cl.wait_for_start
          × (cl.require_dmc_silent ≡ true
             → specs.DmcSilentBound prg.now cl.bound_t cl.wait_for_start)
    }

pub fn verify_certificate_bytes(prg: &[u8], bytes: &[u8]) -> Result<u32, CertError>
    ensures r3 {
        (t : ℕ) → result ≡ Ok t
        → (t ≡ specs.cert_bytes_bound_t bytes.now)
          × specs.GameBoundSafe specs.safe_instr prg.now
              (specs.goal_holds_spec (specs.cert_bytes_goals bytes.now))
              t
              (specs.cert_bytes_wait_for_start bytes.now)
          × (specs.cert_bytes_require_dmc_silent bytes.now ≡ true
             → specs.DmcSilentBound prg.now t (specs.cert_bytes_wait_for_start bytes.now))
    }
```

**Trusted specification base:** a reader who trusts
`crates/cpu/specs/{Instructions,Cycles,Ops}.antt`,
`crates/lift/specs/{Machine,Safety,Cert}.antt` (`LRun`, `frames_after_start`,
`SafeAt`, `safe_instr`, `GameBoundSafe`, `DmcSilentBound`, `goal_holds_spec`,
`cert_bytes_*`), the Rattle compiler, and the small unproved host CLI wrapper
`tools/liftcheck/src/main.rt` needs to inspect nothing inside the parser,
abstract interpreter, or worklist checker: whenever
`verify_certificate_claim(prg, bytes)` returns `Ok(cl)` (or
`verify_certificate_bytes(prg, bytes)` returns `Ok(t)`), the returned bound,
flags, clock convention, PRG length, and goal list are proved equal to the
little-endian fields decoded directly from `bytes`, every run of **L** from
`l_power_on prg` reaching `cl.goals` takes at least `cl.bound_t` frames under
that clock convention, every state strictly before `cl.bound_t` satisfies
`SafeAt safe_instr` (and `DmcSilentAt` when `cl.require_dmc_silent` is set),
and by `safe_instr_progress` no safe state before `cl.bound_t` can get stuck.
Console-level conclusions follow from `R1Console.lower` and `R1Choices.span`
(no `Chips` premise; NTSC NROM, CPU RAM `$00`, US NES pads, every `Choice`/`Picture`).

## 7. The checker on a real game, and what limits it

The checker was run on a private NTSC NROM cartridge image of the game of
[optimality.md](optimality.md) (never in the repository), with that page's end
condition as the goal and both controllers free on every step from power-on.
Certificates, the generator that wrote them and its notes stay outside the
repository.

### Speed and memory improvements (round 5)

Three proved changes in `crates/lift/src/{abs_step,cert}.rt` removed the two
main bottlenecks of round 4 (worklist bucket scanning and duplicating the
501 MiB `RamRec` table):

1. **Zero-copy raw RAM table access** (`ram_entries_len`, `ram_entry_at`,
   `*_raw`): reads `RamRec` entries directly from the input byte slice `&bytes`
   via `decode_ram_table_spec`, eliminating the ~501–768 MiB `Vec<RamRec>`
   allocation while leaving `check_certificate`'s public signature and contract
   unchanged.
2. **Exact+wild worklist bucketing with dirty-list reuse** (`Worklist`,
   `EX_BUCKETS = 16384`, `WL_BUCKETS = 4096`): indexes nodes with known `pc`
   and exact `x, y, s` by `(pc, x, y, s, has_nmi, latched, leaf_idx)`, falling
   back to a `pc`-keyed wild table only for non-exact nodes, and reuses the
   worklist across members via dirty-bucket lists (cutting subsumption and
   loop-partner bucket hops by ~400×).
3. **Skipping self-subsumed `EvTick` transitions** (`tick_self_subsumed` in
   `abs_step_all`), skipping `find_loop_partner` when `min_until_tick == 0`,
   and skipping the redundant second `find_subsuming` when no loop partner was
   found.

Because round 5 enforces strictly ascending goal addresses (#31 finding 2), the
pre-round-5 certificates (`boot26.rlft`, `demo100.rlft`, and the 152-frame
certificate `a77696b5…a07e`) — whose two distinct goal records were serialized in
descending address order — are now rejected (`BadBounds`, verified in `0.373 s`,
`496,272 KiB` on `a77696b5…a07e`). Sorting those two 4-byte goal records in
ascending address order (and updating the private generator) produces
byte-identical RLFT v1 files (`b3c4e4a0…aad6` for the 152-frame file) with the
same members, RAM entries, and meaning.

Measurements below compare round 4 against the round 5 **proof-checked**
`liftcheck` (`ratnes-checked` artifact from hosted run `50640968824`, SHA-256
`a7e40786…dc16`) and the unproved `-O3 --whole-program` builder build:

| Certificate | Clock convention & flags | Bound `T` | Before (round 4) | After (round 5, proof-checked) | After (round 5, `-O3 --whole-program`) |
|---|---|---:|---|---|---|
| Boot (`251,712` B; 32 members, 62,428 RAM) | `from-power-on` (0-based ticks; `flags=0x0002`, `wait_for_start=0`, `require_dmc_silent=1`) | `26` ticks (excludes ticks `0..25`) | `25.350 s`, peak `236,184 KiB` (`-O3` unproved) | `1.252 s`, peak `236,048 KiB` | `0.826 s`, peak `236,076 KiB` |
| Demo throughput (`2,869,424` B; 351 members, 712,099 RAM) | `from-power-on` (0-based ticks; `flags=0x0002`, `wait_for_start=0`, `require_dmc_silent=1`) | `0` ticks | `2.176 s`, peak `50,328 KiB` (`-O3` unproved) | `1.232 s`, peak `11,160 KiB` | `0.775 s`, peak `11,228 KiB` |
| Pre-Start + loading (`507,781,968` B; 107,287 members, 125,315,836 RAM, SHA-256 `b3c4e4a0…aad6`) | `from-start` (1-based theorem clock of `optimality.md`; `flags=0x0003`, `wait_for_start=1`, `require_dmc_silent=1`) | `152` frames (before closing tick) | `1,250 s` (checked `d183e014`) | **`225.059 s`**, peak **`738,192 KiB`** | `128.023 s`, peak `737,944 KiB` |

### Certificates the checker accepted

1. **From power-on, on the `from-power-on` clock** (0-based `count_ticks`, `wait_for_start = false`, `require_dmc_silent = true`): `accepted 26`.
   - By Theorem R3 this is `GameBoundSafe safe_instr prg (goal_holds_spec goals) 26 false` and `DmcSilentBound prg 26 false`: for every run of **L** from power-on with RAM zero and both controllers arbitrary, the end condition does not hold during ticks `0..25` (before tick 26), every state strictly before tick 26 passes `SafeAt safe_instr`, and no step strictly before tick 26 enables the DMC channel.
   - This is **not** the theorem's clock (`from-start`); it stops where the title screen begins, and console-level conclusions are conditional on Theorem R1 (NTSC only).
2. **A throughput measurement** (`from-power-on` clock, `wait_for_start = false`, `require_dmc_silent = true`): `accepted 0` over a 100-frame stretch of the game's demonstration.
3. **Full pre-Start cycle + level loading on the theorem's `from-start` clock** (1-based from the first Start-holding instruction before the closing tick, `wait_for_start = true`, `require_dmc_silent = true`): `accepted 152` (107,287 members, 125,315,836 `RamRec` entries, 507,781,968 bytes).
   - By Theorem R3 this proves `GameBoundSafe safe_instr prg (goal_holds_spec goals) 152 true` and `DmcSilentBound prg 152 true`: for every run of **L** from power-on with both controllers arbitrary, the end condition cannot hold with `frames_after_start false es < 152`, every reachable state with `frames_after_start false es < 152` satisfies `SafeAt safe_instr`, and no instruction strictly before `152` enables the DMC channel.
   - Carried to the console by `R1Console.lower` and `R1Choices.span` (NTSC NROM, US NES pads, CPU RAM `$00`, every `Picture`).
4. **Earlier `from-start` run** (`main` `6354c58d`, hosted run `50652512381`, same flags, goals, and program checks): `accepted 155 clock=from-start` (`577 s`, peak `782 MiB` on the shared builder).
5. **Earlier `from-start` bracket `[157, 17826]`** (`17d11a6` / `9fc0b1d7`, run `50661436034`, digest `f70cef1e…`): raw `671,056,904` B (`166,994` members; `417.1 s`, `900,884 KiB`; Start `40`, last `17,865`, `532,056,102` cycles; both decoders agree); packed `--blocks`: `339.2 s`, `286,356 KiB`.
6. **Earlier `from-start` lower bound: `158` frames (packed form)** (`17d11a6` / `9fc0b1d7`, run `50661436034`, digest `f70cef1e…`): `liftcheck --blocks` (every `--expect-*` check, `wait_for_start`, `require_dmc_silent`, same goals and PRG identity) **accepted `158`** via the proved packed reader on `main` (`1,446.8 s`, `439,700 KiB` peak). Packed certificate: `56,548,192` B (`15,414,188` meta + `41,134,004` blocks), reconstructing the raw certificate exactly (`917,268,116` B, SHA-256 `7f79cd10…`; gap `17,668` to `17,826`). Using the same binary on that reconstructed raw certificate, the **raw `[158, 17826]` bracket was accepted** on the first-Start-inclusive clock (`wait_for_start`, `require_dmc_silent`; `1,705.8 s`, `1,280,148 KiB` peak; witness `17,866` frames: Start `40`, last `17,865`, billed `17,826`, `532,056,102` CPU cycles; both controller decoders agree on all `17,867` pairs).
7. **Earlier `from-start` lower bound: `160` frames (packed V1 form, history)**, same goal and flags as `158` (upper bound `17,826`, gap `17,666` frames; joint bracket `[160, 17826]` checked together by `R207`). **Check 1 (`main`'s binary):** proof-checked `liftcheck` from `main` commit `5a24caf` (hosted run `50697389757`, SHA-256 `752f602dd40554336dcefd993fb97c572551b13f0fc7e5df316b8bf958ac78a4`) accepted `160` with `--jobs 2` in `183.9 s`, `602,672 KiB`; a control certificate with one corrupted `AllStates` index was rejected in `2.9 s`. **Check 2 (owner's build):** R1 owner's proof-checked `liftcheck` of `R191` (hosted run `50693178374`, SHA-256 `d959fe11f33ba3c066f14715fdd14236ed81b9fe1681c87abc0c53dcb067428b`) accepted the same certificate in `187.3 s`, `602,832 KiB`. Produced by a private v3 generator (`239,625` members; reference v3 checker accepted it in `83.8 s`), with price terms frozen exactly into packed V1 (`58,060,912` bytes, every byte round-tripped); a first `T160` attempt was rejected by both checkers for exceeding the per-member work budget (a resource limit, not an unsoundness, and the two checkers agreed). Held privately (meta SHA-256 `9ecea45c0a0e8df83db34c4be866409573e6fd7d842d789acfce71701a2f2975`; pages SHA-256 `cdc1a22810ca51f24d518cfffd249c9261ae477c0abc3e6499b4deff7e4a8a90`). In `R198`, checked `ratnes` matched the full 2 KiB RAM digest at all `60` probe points across `17` branch cases (`5,142` branch steps, `0` mismatches).
8. **Earlier `from-start` lower bound: `162` frames (packed V1 form, history)**, same goal and flags (upper bound stays `17,826`, gap **`17,664`** frames; joint bracket `[162, 17826]` checked in one run by `R214` (owner's `R199` build, run `50695945496`, `1,517.4 s`, `547,488 KiB`); earlier `[160, 17826]` by `R207`). **Check 1 (`main`'s binary):** proof-checked `liftcheck` from `main` commit `6679e89` (hosted run `50699248605`, SHA-256 `79c79ef47c39ce30b4c85096cb66d26c5ee359c9a1fd3e72adca7caa8a7f8916`) **accepted `162`** with `--jobs 2` in **`774.3 s`**, **`765,616 KiB`**; the corrupted-`AllStates` control was rejected in `9.4 s`. **Check 2 (owner's build):** R1 owner's proof-checked `R199` build (hosted run `50695945496`) accepted the same certificate in **`720.6 s`**, **`765,648 KiB`**. Produced by the v3 generator (`866,714` members; reference v3 checker accepted it in `218.2 s`), frozen exactly to packed V1 (`190,600,496` bytes, every byte round-tripped). **Held privately** (meta SHA-256 `d342d69b183bc259ead8797e9b0956c4309c39abe7d3340e0d9c1b092e8116bc`; pages SHA-256 `90a06ad2d128e9f2471e81d151fe553ff86a06776b434df6b1a8ae3e8b706b34`).
9. **Earlier `from-start` lower bound: `163` frames (packed V1 form, history)**, same goal and flags (upper bound stays `17,826`, gap **`17,663`** frames; no joint bracket run covers `163` yet, the latest joint bracket being `[162, 17826]` by `R214`). **Check 1 (`main`'s binary):** proof-checked `liftcheck` from `main` commit `afb05a0` (hosted run `50703506984`, SHA-256 `d4cacc53afb0d694e5ee645b4f42341802a47ad43c6337ca29daf746b0643bac`) **accepted `163`** with `--jobs 2` in **`1,819.9 s`**, **`1,003,460 KiB`**; the corrupted-`AllStates` control was rejected in `22.3 s`. **Check 2 (owner's build):** the R1 owner's proof-checked `R212` build (hosted run `50700048943`, SHA-256 `019aecb50f4c9d5ddc8ea653bfc482c4421a2d00984cd206dcac3a1e53a12339`) accepted the same certificate in **`1,586.5 s`**, **`1,003,600 KiB`** (`R216`). Produced by the v3 generator (`1,785,804` members, `8,604,779,176` bytes, SHA-256 `48e1339354cc6b0dcd11fa6a3ab5892b1b5a1a003208d1e57846785fbb783f35`; reference v3 checker accepted it in `545.7 s`), frozen exactly to packed V1 (`383,954,512` bytes). **Held privately** (meta SHA-256 `2a3a868417d3553bc5a38056641c0e17d8fdd4a080d82dc1ced871f5e6d2872c`; pages SHA-256 `0f3b506917eb3e6dd556a2fcfab6087ec087728e2163f097a770a3f4f1d62de2`).
10. **Earlier `from-start` lower bound: `164` frames (packed V1 form, history)**, same goal and flags (upper bound stays `17,826`, gap **`17,662`** frames; `164` was not checked as a joint bracket, the latest joint bracket being `[162, 17826]` by `R214`). **Check (`main`'s binary, run by the R1 owner as `R220`):** proof-checked `liftcheck` from `main` commit `afb05a0` (hosted run `50703506984`, SHA-256 `d4cacc53afb0d694e5ee645b4f42341802a47ad43c6337ca29daf746b0643bac`) **accepted `164`** with `--jobs 2` in **`3,383.1 s`**, **`1,081,156 KiB`**; the corrupted-`AllStates` control was rejected in `10.0 s`. Produced by the owner's direct packed generator: `3,542,883` members in packed V1 form (`367,452,588` bytes). **Held privately** (meta SHA-256 `5f5ef81615269f4abff902bbf7c7da40b6b75d9bfa21426bf14ed098242eae23`; pages SHA-256 `3dc6f990d4f060c3b1e4d701dd38db910b8ed2f52588aade6c82d375a121b47e`).
11. **`372` frames for any initial shift registers** (24 December; the newest `from-start` bound is [`2,275`](optimality.md#the-2275-frame-check)), a composed one like those from `169` to `358` before it: a `161,186`-member certificate for the first `152` frames, continued by one symbolic contract book (`1,028,602` rows, no assumption left open) for the next `220`, from the start of World 1-1 to the point where the screen has moved 544 pixels, with two small books beside it for the time after a lost life and after game over, which lead back into it. The proof-checked `liftcheck` of hosted run `51530700725` (tree of `main` commit `1469692`, SHA-256 `cc1cd4e9…`) printed `segment lower=372 … entry_l_min=152 remaining=220 … initial_shifts=any` in `95.8 s` (bound `[372, 17826]`, gap `17,454` frames; details in [optimality.md](optimality.md)). **Earlier: `168` frames by enumeration alone** (`R314`: the proof-checked `liftcheck` of hosted run `50776528171`, SHA-256 `7c565ded…`, with `--expect-shifts any`; `15,718,281` members; bound `[168, 17826]`, gap `17,658` frames; details in [optimality.md](optimality.md)). **Earlier: `166` frames** (packed V1 form, same goal and flags; bound `[166, 17826]`, gap **`17,660`** frames). **Check (run by the R1 owner as `R250`):** the proof-checked `liftcheck` of hosted run `50731302032` (built from the tested tree of `main` commit `9f6159d`; SHA-256 `184bd9bd343ff958904aaf6ff6aa043fc7235c434e764dc1b6160eca1103a79f`) accepted it with `--jobs 2` in **`12,268.2 s`**, **`2,304,732 KiB`**, after rejecting a control with one corrupted `AllStates` member in `29.3 s`. The certificate has `11,968,521` members in packed V1 form (`1,160,090,832` bytes) and is **held privately** (meta SHA-256 `25f739376a8090c546554c92452134850155e8d979dee02b097be6674d65bc50`; pages SHA-256 `f04b66b20a9ada67f4766056244c354d51db0670ed67bbc3a190943a78786e82`). `166` was checked alone; the upper end `17,826` is the published run as checked by the `165` joint bracket below.

    **Earlier: `165` frames, as the joint bracket `[165, 17826]`** (packed V1 form, same goal and flags; gap **`17,661`** frames). The same joint bracket `[165, 17826]` was checked again with the proof-checked `ratnes` and `liftcheck` of run `50731302032` (SHA-256 `71fa5933…` and `184bd9bd…`) in `13,932.2 s`, `1,319,220 KiB`; at the witness's last frame `$0770 = 2`, `$075F = 7` and `$075C = 3`, so the published run meets the full three-byte end condition. **Check (run by the R1 owner as `R230`):** the proof-checked `liftcheck` of hosted run `50706982549` (SHA-256 `d4cacc53afb0d694e5ee645b4f42341802a47ad43c6337ca29daf746b0643bac`, the same binary as `afb05a0`'s) checked the lower bound and the published run together in one `bracket` run in **`11,295.3 s`**, **`1,319,408 KiB`**. The certificate has `6,678,768` members in packed V1 form (`663,326,120` bytes) and is **held privately** (meta SHA-256 `403c4bcb3ed65cc25fdbb4b0dc26a9947e9998d9340b01f83c0c30daa1af33cf`; pages SHA-256 `85090f4c30aa5be412c6d4eae6406289a99ab8d5054e87663bf1633573077aae`). Its goals are the mode and world tests; the published run also meets the level test ([optimality.md](optimality.md), section 2).

**Indicative checker performance** (proof-checked binaries from carry split mode R138b `6d93121`, in-place step R148 `6c6f1cf`, its extension to jumps and known branches R155 / BG `fff024f`, the earlier `O` = `17d11a6` / run `50661436034`, `R189`, `R191` / run `50693178374`, `main` `5a24caf` / run `50697389757`, `R199` / run `50695945496`, and `main` `6679e89` / run `50699248605`). All runs are two-worker (`--jobs 2`) unless marked. Because these come from adjacent runs on a shared builder, treat them as **indicative**; compare each improvement against the same plain baseline and **never multiply them together**. In-place adds no robust gain on top of carry folding.

| Run | Certificate | Binary | Time | Peak RSS | vs. plain baseline |
|---|---:|---|---:|---:|---|
| packed V1 (owner, `R250`, `--jobs 2`) | 166 | run `50731302032` | 12,268.2 s | 2,304,732 KiB | — (`11,968,521` members, `1,160,090,832` B; control rejected `29.3 s`) |
| packed V1 joint bracket (owner, `R230`) | 165 | run `50706982549` | 11,295.3 s | 1,319,408 KiB | — (`6,678,768` members, `663,326,120` B; the published run checked in the same run) |
| packed V1 (main binary, owner) | 164 | `afb05a0` | 3,383.1 s | 1,081,156 KiB | — (`3,542,883` members, `367,452,588` B; control rejected `10.0 s`; `R220`) |
| packed V1 (Check 1, main) | 163 | `afb05a0` | 1,819.9 s | 1,003,460 KiB | — (`1,785,804` members, `383,954,512` B; control rejected `22.3 s`) |
| packed V1 (Check 2, owner) | 163 | R212 | 1,586.5 s | 1,003,600 KiB | — (same certificate; `R216`; ref v3 `545.7 s`) |
| packed V1 (Check 1, main) | 162 | `6679e89` | 774.3 s | 765,616 KiB | — (`866,714` members, `190,600,496` B; control rejected `9.4 s`) |
| packed V1 (Check 2, owner) | 162 | R199 | 720.6 s | 765,648 KiB | — (same certificate; ref v3 `218.2 s`) |
| packed V1 (Check 1, main) | 160 | `5a24caf` | 183.9 s | 602,672 KiB | — (`239,625` members, `58,060,912` B; control rejected `2.9 s`) |
| packed V1 (Check 2, owner) | 160 | R191 | 187.3 s | 602,832 KiB | — (same certificate) |
| packed V1 (owner, separate) | 158 | R191 | 169.1 s | — | down from `741 s` (do not combine with other speedups) |
| packed bracket R193 | 158 | R189 | 1,446.9 s | 440,016 KiB | — (`[158, 17826]`, `17,867` pairs agree) |
| packed bracket R142 | 158 | R138b | 1,508.2 s | 439,880 KiB | — (bracket) |
| raw bracket, serial | 158 | O | 1,705.8 s | 1,280,148 KiB | — (bracket) |
| plain paired R151 | 157 | R138b | 268.5 s | 504,904 KiB | baseline (157) |
| in-place paired R153 | 157 | R148 | 189.1 s | 504,908 KiB | `−79.4 s` (`−29.6%`) vs. R151 |
| plain paired R155 | 157 | R155 | 144.1 s | 504,780 KiB | `−124.4 s` (`−46.3%`) vs. R151 |
| folded R141 | 157 | R138b | 158.5 s | 500,808 KiB | `−110.0 s` (`−41.0%`) vs. R151 |
| folded and in-place R158 | 157 | R148 | 206.6 s | 500,812 KiB | `−61.9 s` (`−23.1%`) vs. R151 (`+48.1 s` vs. R141) |
| plain paired R149 | 158 | R138b | 1,016.8 s | 808,980 KiB | baseline (158) |
| in-place paired R154 | 158 | R148 | 882.3 s | 808,988 KiB | `−134.5 s` (`−13.2%`) vs. R149 |
| folded R143 | 158 | R138b | 752.0 s | 797,588 KiB | `−264.8 s` (`−26.0%`) vs. R149 |
| folded R159 | 158 | R148 | 748.8 s | 797,516 KiB | `−268.0 s` (`−26.4%`) vs. R149 (`−3.2 s` vs. R143) |

- **Packed bracket R142.** Both controller decoders agree on 17,867 pairs, and the result is `[158, 17826]`, `equal=false`.
- **Folded R141.** Folding removes the carry rows: 146,825 rows, with 15,255 reachable carry rows removed by 2,340 parent rewrites.
- **Folded R143.** For 158: 190,359 entries against 258,107, and 48,372,456 packed bytes against 56,548,192.

### What limits it

1. **Per-instruction state copying inside `abs_step_all` / `AbsBus`.** Even with straight-line stepping, exact+wild buckets, and zero-copy RAM tables (152-frame file: ~2 min, ~721 MiB), each step still copies 4 KiB
   across `AbsBus`/`StepOut` and allocates temporary `Vec`s in `abs_ops`. An in-place `RamDelta` removes most remaining cost.
2. **Removing the 3× sprite-rotation phase multiplier in the generator.**
   Masked indexed RAM writes preserve the byte beyond the sprite table under
   a two-bit mask, but collapsing the three sprite-rotation phases also needs
   a cut inside the table-update loop so unknown-phase carries do not branch
   exponentially. That would cut demo members and steps roughly in thirds.
3. **No relation between bytes, and no arithmetic modulo a constant.** Closing
   the demonstration still needs four explicit phases of a frame counter modulo four and a split on one more of its bits, and a loop that counts down a table
   of timers of unknown value needs alternating cut points to avoid 2^36 branches.
4. **The format repeats RAM tables.** RLFT v1 shares a table only between members whose tables are identical; members that differ in a few bytes each emit 1,500 to 2,000 records, which is ~500 MiB at ~100 thousand members. Tables stored as differences from a base (a future v2 format, keeping v1 accepted) would be roughly an order of magnitude smaller.

### Status of independent review findings (#31) and adversarial tests (#32)

Of the seven findings from the independent review (#31):

1. **Tying the file to the theorem (closed):** `parse_header`, `parse_goals`,
   `parse_cert_tables`, `verify_certificate_claim`, and `verify_certificate_bytes`
   now prove equality of the bound, flags, clock mode, DMC flag, PRG length,
   and goals to pure byte decoders over `bytes`; `liftcheck` prints the full
   verified claim (including PRG length and SHA-256) and refuses mismatches
   against `--expect-*` flags.
2. **Ascending goal addresses (closed):** `parse_goals` and
   `validate_structure_raw` require strictly ascending `GoalRec.addr`, rejecting
   duplicate or contradictory constraints on the same byte.
3. **ROM header refusals in `tools/liftcheck` (closed):** `validate_nrom_ntsc_rom`
   refuses non-NROM mappers, PAL/Dendy regions, trainers, PRG sizes other than
   16 or 32 KiB, non-standard console types, non-zero NES 2.0 submappers, and
   dirty/archaic iNES headers.
4. **Two clock conventions (closed):** documented in Section 2 and stated beside
   every quoted number in Section 7.
5. **Power-on `vblank` and US NES controller scope (PPU closed in R1; US pads scoped):**
   `l_power_on` sets `vblank = false` for **L**'s interrupt-exposure abstraction (`R1InitialFlag.antt`), while `R1Choices.span` spans every `Picture` (`vblank`, `overflow`, CIRAM, OAM, palette); `MemAgrees` assumes standard US NES-001 pads.
6. **Named progress lemma (closed):** `safe_state_progress` and
   `safe_instr_progress` are proved in `crates/lift/proofs/InterpProofs.antt`.
7. **Missing tests, review mutations, and adversarial C-checker attacks (closed):**
   `tests/test_liftcheck.py` now pins `flags = 3` (accepted and DMC-violation
   rejected), bad version, unknown flags, non-zero reserved bytes, `prg_len`
   mismatch, masked `LDA ($00),Y` with known base `< $1F00`,
   `finish_after_any_reads` preserving `min_until_tick` inside an NMI handler,
   all 26 synthetic reproducers from the C abstract-interpretation and VSA
   reviews (#32) plus 4 round-2 attacks, and the exact largest accepted bounds on
   the four edge-case families (reset/handler preemption, mid-handler controller
   change between strobes, RMW hitting `$2000`, and indexed dummy read hitting
   `$4016`), confirming every review section-7 mutation is empirically caught.

### Synthetic potential-function member shapes (measurement for future play-phase bounds)

Measuring the five synthetic 6502 patterns that blocked the untrusted C abstract
step against the proved `check_certificate` (with a minimal 3-instruction reset
contributing 11 baseline nodes and multi-frame `h = 2 → h = 1` closure):

| Pattern | Closes today? | Smallest RLFT cert & nodes/interrupt | Missing domain operation (if any) & proof cost |
|---|---|---|---|
| 1a. Unknown-trip-count RAM clear loop (`LDY $10; LDA #0; STA $0400,Y; DEY; BNE`) | **Yes** | 1 member (25–27 nodes) or 2 members with `KIND_UNTIL_PC` at loop head (`min_until_tick = 0`, ≤ 11 NMI nodes; on `started = true`, any mid-loop `EvTick` charges `+1` frame cost). | None on `started = true`. |
| 1b. Non-power-of-two `< N` bound (`AND #7; CMP #6; BCS; TAY; LDA rom_tbl,Y`) | **Yes via `KIND_SPLIT`** (no with 1 member) | 13 members (6 splits + 6 exact leaves + 1 dead `{6,7}` leaf, ≤ 11 nodes/leaf). | Masked ROM table join (~30 lines of proof) + unsigned `[lo, hi]` interval (~300–500 lines). |
| 2a. Indexed RAM store (`STA $0200,Y`, unknown `Y`) | **Yes** | 1 member, ≤ 11 NMI nodes (`AbsBus::write_ram_masked` already handles all 256 slots in 1 step). | None. |
| 2b. Indirect-Y RAM store with known high byte & unknown low byte (`STA ($06),Y`, `$07 = $05`) | **No** (`UnsupportedStep`) | Fails with 1 member (splitting `$06` needs 256–512 leaves per store). | **Cheapest high-impact extension:** indirect-Y RAM range write when `hi` is known/masked in `$00..$1E`, reusing `AbsBus::write_ram_range` (~40–60 lines of proof). |
| 3. PPU `$2007` streaming loop (`LDX $02; BEQ; loop: LDA ($00),Y; STA $2007; INY; DEX; BNE`) | **Yes with 1 loop cutpoint** (`OutOfFuel` with 0 cutpoints) | 2 members (`entry` `KIND_UNTIL_PC → loop` + `loop` self-loop with `X, Y` unknown, `min_until_tick = 0`), 11–19 nodes. | None when base `$00:$01` is known (shares 2b's indirect-Y RAM read if base low byte is unknown). |
| 4. Multi-channel timer loop (`LDX #3; DEC $50,X; BNE; ... DEX; BPL`) | **Yes** | 1 member (50 nodes for 4 channels, `O(2^k)`) or 5 members (`KIND_UNTIL_PC` per channel, ≤ 11 nodes/member, linear `O(k)`). | None (`KIND_UNTIL_PC` at loop head eliminates exponential branching). |
| 5. Multi-slot object loop + indirect jump table (5 slots × 4-entry `JMP ($0006)`) | **Yes via cutpoint + `KIND_SPLIT`** (no with 1 member) | 36 members (`1` entry + `5 × (3` splits `+ 4` leaves`)`, ≤ 11 nodes/leaf, linear `O(slots × entries)`). | Masked ROM table read + bounded multi-target `JMP (ind)` (~80–120 lines of proof) to avoid per-slot `KIND_SPLIT`. |


### Optional block storage for RAM records

In a large proof many members can agree on most of their RAM constraints.
The following commands store those constraints once per distinct group of
32 records. Use a directory outside the source tree for the input and output.

```sh
python3 tools/liftcheck/pack.py INPUT.rlft META.rlft PAGES.rblk
liftcheck ROM META.rlft --blocks PAGES.rblk --expect-bound T
```

All of the usual `--expect-*` comparisons still apply. Check the intended
clock, flags, goals and program too. The converter requires new output
paths. It is an untrusted producer and never establishes a bound.

`META.rlft` has the v1 layout, with zero physical RAM records. Member
`ram_start` and `ram_len` address a **virtual** table. `PAGES.rblk`
contains the following fields in little-endian order. The converter
defaults to RBLK v1. Use `python3 tools/liftcheck/pack.py --page-offsets
INPUT.rlft META.rlft PAGES.rblk` for RBLK v2. Supply the resulting pair
to the same checker command. Both sidecar versions accompany **RLFT v1**
metadata. The two version numbers are independent.

| Offset | Contents |
| --- | --- |
| 0 | Four bytes `RBLK` |
| 4 | `u16` sidecar version, `u8` block shift, `u8` offset shift. Valid triples are `(1, 5, 0)` and `(2, 5, 5)` |
| 8 | `u32` number `n` of virtual blocks. RBLK v1 permits 1 through 2^27. RBLK v2 permits 1 through 2^32 − 1 |
| 12 | `u32` number `k` of stored blocks, between 1 and `n` inclusive |
| 16 | `n` block IDs as `u32`, each less than `k` |
| `16 + 4n` | Exactly `k` blocks of 32 consecutive four-byte RAM records each |

The member's four-byte start field at member offset 36 counts records
in RBLK v1 and blocks in RBLK v2. Its length always counts records. The
checker widens the start to `usize` before multiplying a v2 offset by
32, exactly once. Page 134,217,728 therefore starts at record 4,294,967,296.
The new format can address up to 137,438,953,440 virtual records. Both
formats check the full directory, dictionary and member ranges. Empty
slices can start at the end of the virtual table. The converter writes
zero for the start of every empty v2 slice.

The exported field `MemberRec.ram_start` has changed from `u32` to
`usize` and always holds a record offset in memory. The raw RLFT v1,
v2 and v3 layouts and offsets are unchanged. The two packed paths
use the same decoder as each other.

For a record at index `i`, look up the block ID at `i / 32` and read
slot `i % 32` of that block. Members can cross block boundaries or
share a virtual range. The writer starts each distinct nonempty input
slice in a fresh virtual block and fills unused slots with four zero
bytes. A dictionary entry must be a valid RAM record or this padding.
A member referencing padding fails validation because its mask is zero.
Every referenced slice still has to be in range and strictly sorted.

[The checker](../crates/lift/src/cert_packed.rt) uses the same
`check_certificate_core` and R3 guarantee. The specification expands
the requested slots into one logical list. The executable reads them
by index and does not allocate that list. A verdict binds the metadata
and the actual program to the checked claim. It says nothing about
equivalence to a separate original file. Unused or overlapping input
records need not be preserved. The number of proof obligations and the
cost of checking abstract steps may stay large even when the files shrink.

### RLFT v2 binary format (beside RLFT v1)

RLFT v2 keeps the exact RLFT v1 header, `GoalRec[]`, `MemberRec[]`, `RamRec[]`,
`InputNodeRec[]`, and `TargetRec[]` layouts unchanged — changing only `version`
from `1` to `2` at offset `4` — and appends one 16-byte `PotRec` per member:

```text
Offset 0 .. 64 + 4*G + 56*M + 4*R + 16*I + 4*E : identical to RLFT v1 (version = 2)
Trailing M * 16 bytes                          : PotRec[member_count]
```

Each `PotRec` (16 bytes, little-endian) attaches an optional affine potential over
one 8-bit or 16-bit internal RAM word `w(ram)` to member `i`:

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 1 | `u8` | `pot_dir` | `0 = POT_CONST`, `1 = POT_UP`, `2 = POT_DOWN` (`> 2` rejected). |
| 1 | 1 | `u8` | `reserved` | Must be `0`. |
| 2 | 2 | `u16` | `pot_div` | Positive divisor `≥ 1` when `pot_dir != 0`; `0` for `POT_CONST`. |
| 4 | 2 | `u16` | `w_lo` | Low-byte RAM offset `< 2048` (`0` for `POT_CONST`). |
| 6 | 2 | `u16` | `w_hi` | High-byte RAM offset `< 2048` with `w_hi != w_lo`, or `0xFFFF` for an 8-bit word (`0` for `POT_CONST`). |
| 8 | 2 | `u16` | `w_min` | Inclusive lower bound on `w(ram)` for membership (`0` for `POT_CONST`). |
| 10 | 2 | `u16` | `w_max` | Inclusive upper bound on `w(ram)` (`w_min ≤ w_max ≤ 255` for 8-bit, `≤ 65535` for 16-bit; `0` for `POT_CONST`). |
| 12 | 4 | `u32` | `pot_limit` | Threshold constant (`0` for `POT_CONST`). |

The concrete potential of member `(m, p)` on concrete `ram` is:

- `POT_CONST`: `m.h`
- `POT_UP`: `m.h + floor(max(0, pot_limit - w(ram)) / pot_div)`
- `POT_DOWN`: `m.h + floor(max(0, w(ram) - pot_limit) / pot_div)`

where membership also requires `w_min ≤ w(ram) ≤ w_max` whenever `pot_dir != 0`,
`KIND_ZERO` and `all_states_member` must use `POT_CONST`, `KIND_SPLIT` children
must share their parent's exact `PotRec`, and `init_member` must admit `w = 0`
with `bound_t ≤ pot_eval(m.h, p, 0)`.

### Stopping at a conservative boundary

A generator may give up on a region by assigning zero remaining price there.
Keep the required all-states member. Additional `KIND_ZERO` members may restrict
the PC, started flag or abstract state. Set `h = 0`, use `POT_CONST` and clear
the stop, split and target fields. No continuation is required from that row.
A predecessor still has to cover **every** successor. A transfer with local
cost `c` to zero can discharge a source slice only if `P(source) ≤ c` on the
whole slice. A fully paid node may close before looking up a target at all.
A zero-cost edge from a positive source cannot use this shortcut.

For example, give a generator zero distance at both the goal and every state
where it stops reasoning. Compute shortest distances to this union on a
covering graph, including free edges. A lower estimate must still satisfy
every local inequality, including edges between regions. If two component
distances use different formulas, take their pointwise minimum offline and
emit constant prices or separately targeted ranges. A `KIND_SPLIT` itself
cannot change the `PotRec`. Reducing the header's `bound_t` alone does not
repair a failing edge.

`test_affine_cut` uses an extra zero member for the last part of a watched
interval in a synthetic counter. A wrong target PC or one extra unit of
source price makes that interval fail coverage, even with a reduced header
bound. Acceptance certifies the requested lower bound. It does not certify
the generator's description of the cut set or give a separate lower bound
on first entry to an arbitrary named region.

### Watched-word symbolic overlay (`WordTrack`) and Theorem R3 v2

Because `WordTrack` sits beside `AbsState` as an orthogonal symbolic overlay
(`ExecNodeV2 { exec: ExecNode, wt: WordTrack }`), RLFT v1 and all existing
`Abs*` / `CertCheckProofs` proofs remain completely untouched. While stepping a
member with `pot_dir != 0`, `WordTrack` tracks:

- `[w0_min, w0_max]`: entry interval of `w0 = w(ram_entry)`, narrowed along
  `CMP`/`BCC`/`BCS`/`BEQ`/`BNE` branches (and 8-bit `LDA`/`INC`/`DEC` zero
  flags);
- `delta_bias` (biased by `65536` so all arithmetic is non-negative `ℕ`): exact
  displacement `w(ram_cur) = w0 + delta_bias - 65536` when `w_state == WS_SYNC`;
- half-updated states (`WS_LO_ADD`, `WS_LO_ADD_CY`, `WS_LO_SUB`, `WS_LO_SUB_BOR`)
  and register/flag tags (`a_tag`, `c_tag`) bridging 16-bit multi-instruction
  updates (`CLC; LDA lo; ADC k; STA lo` followed by either `BCC +2; INC hi` or
  `LDA hi; ADC #$00; STA hi`, and the symmetric `SEC`/`SBC`/`BCS`/`DEC` forms)
  plus 8-bit `INC`/`DEC`/`ADC`/`SBC`;
- sound fallback to `WS_LOST` on any unmodeled write to `w_lo`/`w_hi` or
  possible unsigned underflow/overflow at `0` or `255`/`65535`.

At a member's stopping boundary, `check_target_slice_v2_cost` greedily covers
`[w0_min, w0_max]` by a union of sub-intervals `[cur, seg_hi]` matched against
candidate targets in `TargetRec[]`, proving each sub-interval either via exact
relational arithmetic (`pot_up_relational` / `pot_down_relational` for
same-word, same-direction, same-divisor transitions, where `w0` cancels) or via
endpoint worst-case `pot_max_on_range(src) ≤ pot_min_on_range(tgt) + cost_v`
(for cross-word or constant-potential transitions).

`verify_certificate_v2_claim` in [`crates/lift/src/cert_v2.rt`](../crates/lift/src/cert_v2.rt)
carries the exact same contract as `verify_certificate_claim` (binding
`bound_t`, `flags`, `wait_for_start`, `require_dmc_silent`, `prg_len`, and
`goals` to `cert_bytes_*`, and concluding `GameBoundSafe` and conditional
`DmcSilentBound` via `r3_v2_implies_game_bound_safe` in
[`crates/lift/proofs/CertV2Thm.antt`](../crates/lift/proofs/CertV2Thm.antt)),
and dispatches version `1` directly to `verify_certificate_claim`.

### Toy scaling comparison: RLFT v1 vs RLFT v2 (`tests/test_liftcheck_pot.py`)

Measured on the synthetic NROM acceleration toy (`v = 4`, acceleration `±1`/frame,
16-bit position `$00:$01`, speed `$02`, goal `$03 = 1` once `pos ≥ P`):

| `P` | Clock convention | Exact min `T` | RLFT v1 members / bytes | RLFT v1 check time | RLFT v2 members / bytes | RLFT v2 accepted `T` |
|---:|---|---:|---|---:|---|---:|
| `40` | `from-power-on` (0-based ticks, `flags=0x0000`) | `12` | `167` / `15,364 B` | `0.492 s` | `8` / `840 B` | `12` (`13` rejected) |
| `160` | `from-power-on` (0-based ticks, `flags=0x0000`) | `42` | `767` / `70,564 B` | `2.376 s` | `8` / `840 B` | `42` |
| `400` | `from-power-on` (0-based ticks, `flags=0x0000`) | `102` | `1,967` / `180,964 B` | `5.790 s` | `8` / `840 B` | `102` (`103` rejected) |
| `1,600` | `from-power-on` (0-based ticks, `flags=0x0000`) | `402` | `7,967` / `732,964 B` | `23.602 s` | `8` / `840 B` | `402` |
| `4,000` | `from-power-on` (0-based ticks, `flags=0x0000`) | `1,002` | `19,967` / `1,836,964 B` | `> 60 s` (timeout) | `8` / `840 B` | `1,002` |
| `40,000` | `from-power-on` (0-based ticks, `flags=0x0000`) | `10,002` | `199,967` / `~17.5 MiB` (extrap.) | `~590 s` (extrap.) | `8` / `840 B` | `10,002` |
| `40` / `4,000` / `40,000` | `from-start` (1-based theorem clock, `flags=0x0003`, Start-gated title screen) | `13` / `1,003` / `10,003` | `O(P)` | `O(P)` | `10` / `1,156 B` (constant) | `13` / `1,003` / `10,003` (`T+1` rejected) |

The RLFT v2 suite (`tests/test_liftcheck_pot.py`) also verifies the alternative
`LDA $01; ADC #$00; STA $01` 16-bit carry idiom, an 8-bit `POT_DOWN` countdown
(`DEC`/`BNE`, `N = 10` and `N = 200` at constant size), a 16-bit `POT_DOWN`
countdown (`SBC #$04` / `SBC #$00`, `N = 40` and `N = 40,000` at constant size),
and 9 adversarial mutations (all rejected).

### What RLFT v2 can and cannot express

**What it can express:**
- **Distance/progress lower bounds at `O(1)` size** (`POT_UP`: `h + floor((L - w) / v)`)
  for any 8-bit or 16-bit unsigned RAM coordinate updated by exact per-member
  step constants (`ADC`/`INC`, both `BCC +2; INC hi` and `LDA hi; ADC #$00; STA hi`),
  including exact acceleration/deceleration transients by splitting on the
  small discrete velocity state while leaving the 16-bit position symbolic.
- **Countdown/timer lower bounds at `O(1)` size** (`POT_DOWN`: `h + floor((w - L) / v)`)
  for 8-bit or 16-bit timers decremented by `DEC`/`SBC`.
- **Piecewise potentials and phase handoffs:** interval-union target coverage
  (`check_target_slice_v2_cost`) lets a single symbolic member split across
  multiple target ranges (for example, `pos < P` looping back to the affine
  member while `pos ≥ P` exits to `AllStates`, or handing off from one room/timer
  word to another at a boundary via the constant/endpoint fallback).
- **Exact branch pruning on the watched word:** `CMP #c` + `BCC`/`BCS`/`BEQ`/`BNE`
  and 8-bit zero checks prune unreachable goal branches without enumerating the
  word's values.

**What it cannot express (and why):**
- **Multi-word coupled potentials (`c₁·w₁ + c₂·w₂`):** each member watches at
  most one 8-bit or 16-bit RAM word (`w_lo`, `w_hi`). A bound that depends
  jointly on two symbolic counters simultaneously (for example, horizontal
  position plus an unsplit multi-frame sub-pixel/timer accumulator, or two
  independent objects) must either split one counter in RAM or hand off
  sequentially between members.
- **Unknown symbolic step sizes without splitting:** `WordTrack` requires the
  per-frame increment `k` in `ADC k` / `SBC k` to be an exact byte on each
  execution path (`wt_read_exact`). If speed or stride is unknown, the
  certificate must split on speed (as in the toy's 5 speed members `0..4`);
  it does not track symbolic interval displacements `w1 ∈ [w0 + k_min, w0 + k_max]`.
- **Non-byte-aligned or signed/wrapping words:** `w(ram)` is an unsigned 8-bit
  or 16-bit value (`w_lo + 256 * w_hi`) that must not wrap across `0` or
  `65535` (possible wrap drops `WordTrack` to `WS_LOST`). Signed deltas,
  sub-pixel 24-bit fixed-point words, or bitfield-packed coordinates are not
  tracked directly.
- **Indirect/indexed writes or arithmetic through `X`/`Y`/memory transfers:**
  `WordTrack` follows direct zero-page/absolute loads/stores/RMWs on `w_lo`,
  `w_hi` through `A` (`LDA`/`ADC`/`SBC`/`CMP`/`STA`/`INC`/`DEC`). Updating
  the watched word via `LDX`/`INX`/`STX`, `STA ($zz),Y`, shifts (`ASL`/`LSR`),
  or bit masks (`AND`/`ORA`) drops tracking to `WS_LOST` (sound, never unsound).
- **General relational or modular invariants across bytes:** invariants like
  `frame_counter ≡ phase (mod 4)` or `x + y = const` are outside `WordTrack`.

### Step-level capabilities for streaming loops and multi-page RAM stores (`tests/test_liftcheck_steps.py`)

Two high-leverage patterns from abstract-step profiling are also pinned in
[`tests/test_liftcheck_steps.py`](../tests/test_liftcheck_steps.py):

1. **Indirect-Y pure-RAM range stores (`abs_step_izy_ram_range`, proved in
   `crates/lift/src/{abs_bus,abs_step}.rt` and
   `crates/lift/proofs/AbsStepProofs.antt`):** `write_ram_range` and
   `abs_apply_mem_range` now accept ranges up to `count ≤ 2048` bytes inside
   `$0000..$1FFF`, and `abs_step_izy_ram_range` handles `STA ($zz),Y` and
   indirect-Y read-modify-write instructions even when the zero-page pointer's
   low and/or high bytes are non-exact, whenever `hi_max < 0x1F` (proving both
   the unfixed dummy read and effective target lie in pure internal RAM) and
   `addr_hi - addr_lo + 1 ≤ 2048`. Multi-page tile-buffer writes (e.g., `$0400..$07FF`
   or `$0500..$06FE`) and indexed sprite-shadow writes (`STA $0200,Y` across all
   256 bytes of `$0200..$02FF`, already handled by `abs_apply_ram_masked`) both
   close in `≤ 40` worklist nodes per interrupt while leaving zero-page, stack,
   and untouched RAM pages intact; pointers that can mirror into zero page or
   reach I/O (`hi_max ≥ 0x1F`) are soundly widened or refused.
2. **Counted write-only PPU streaming loops (`LDX $02; BEQ done; loop: LDA ($00),Y; STA $2007; INY; DEX; BNE loop`):**
   - When the index register `Y` is unknown at loop entry (with NMI disabled
     around the loop so `min_until_tick` widening cannot fire a nested NMI),
     `LDA ($00),Y` uses `abs_apply_ram_masked` on `$0300..$03FF`, `STA $2007`
     leaves RAM untouched, and the loop closes on its first back-edge in
     `≤ 256` worklist nodes per interrupt (compatible with both RLFT v1 and
     RLFT v2 `POT_UP`).
   - When `Y` starts at exact `0` (`LDY #$00`) without a cutpoint at `loop:`,
     a single `KIND_UNTIL_NMI` member still closes cleanly without hitting any
     step failure, but unrolls `Y = 0..255` once before wraparound hits
     `find_loop_partner`. Avoiding that 256× unroll without losing the
     `BEQ done` exit (and avoiding `min_until_tick` widening to `0` on bounded
     8-bit `DEX; BNE` loops whose worst-case trip count is `< 20,000` cycles)
     is a natural future extension (for example, a cutpoint kind that stops on
     either `pc == stop_pc` or `EvNmi`, or sound back-edge register widening).

### Two-worker checking

The lower-only command accepts `--jobs 2` on either v1 layout.
Affine v2 and v3 files use the serial checker with both settings and give the same claim
(pinned for v3 by `test_a6_check_v3_alias_jobs_carry_and_packed_versions`). Omitting
the option or supplying `--jobs 1` uses the existing serial checker.

```sh
liftcheck ROM CERT.rlft --jobs 2 --expect-bound T
liftcheck ROM META.rlft --blocks PAGES.rblk --jobs 2 --expect-bound T
```

[The host](../tools/liftcheck/src/parallel.rt) parses once through the
[batch interface](../crates/lift/src/batch.rt). Structural checks and
both distinguished members precede the launch. Each worker has its own
worklist and borrows the same immutable program, certificate and RAM
storage. One checks even indices and the other checks odd indices. The
conclusion requires both checks, including the worker with an empty set
if the file has just one member. Two independent errors can be reported
in a different order from a serial run.

[The partition proof](../crates/lift/proofs/BatchFacts.antt) converts
both successes to the original pointwise `MemberOk` requirement and
back. The only thread operation is the host's fork and join. It returns
the postconditions of both closures. The bound uses the same R3 theorem.
The time saved depends on load balance, available processors and the
fraction of the run spent on member work. The second worklist needs more
memory and thread creation can fail on a constrained host.

### Splitting an unknown carry

An optional RLFT v1 or v3 hint keeps two possible values of the CPU carry
separate through one instruction. For example, if the accumulator
contains 255, adding zero can yield 255 or 0 depending on carry.
Joining those results into a bit mask admits every byte. A split can
prove that a following store never writes 1.

`--carry-at adc-sbc` requests splits before ADC and SBC in PRG.
The original `--carry-at auto` spelling requires a v1 input, including
when that input is joined to v3 continuations.
`--carry-at 8006,803a` selects individual PCs written in hexadecimal.
The hint works with v1 raw and packed tables with one or two workers.
It also applies to ordinary steps in a raw v3 certificate and to each
v3 table supplied by `--segment`, `--then` or `--otherwise`. A command
with both a v1 prefix and v3 continuations uses the same sites for
both. Contract bodies use their own routine checker. No hint is needed
for a split already explicit in the table. A split uses fuel
and may increase time or exhaust the worklist. An address can change
where the checker keeps precision. It cannot eliminate a possible
outcome.

A separate `--acc-at 8000,8006` hint partitions the accumulator before
ordinary steps in raw v3 tables and v3 continuations. It leaves the v1
prefix unchanged. Use explicit hexadecimal PCs. At each selected site
the checker keeps every value admitted by the incoming mask and executes
the instruction, tick and interrupt alternatives for each value. This
can preserve a relation between the result of a mask and the zero flag
without a separate tree of split rows for every caller. Both accumulator
and carry splits can apply to the same instruction. No success follows
from a partial list of values or an unsupported case.

For each selected instruction whose carry is unknown,
[the dispatcher](../crates/lift/src/carry.rt) invokes the same
instruction step twice. [The proof](../crates/lift/proofs/CarryFacts.antt)
chooses the matching refined state by inspecting the actual flag.
Both calls must succeed and all newly appended outputs must have valid
input routing. Tick, interrupt and NMI transitions still use the original
state. In particular an interrupt can save the unsplit flags to RAM.

### Updating a single successor in place

A v1 execution node holds 2,048 RAM values and 2,048 masks. Copying
both arrays between intermediate states is costly even when an
instruction reads only program bytes. The
[short path](../crates/lift/src/fast.rt) computes a small change to
the registers, delay, cost and up to two RAM bytes, then applies it
in place. Input routing stays in the node. If strobe is not known low,
the checker forgets both shift registers just as the bus model does.

The cases cover implied, accumulator and immediate operations in
PRG, zero-page reads and stores, absolute RAM stores,
absolute reads from RAM or PRG, direct jumps
back to PRG and relative branches with a known direction. RAM reads
pass the abstract byte and its mask to the register operation. The
immediate, zero-page and absolute paths take a single register file
from `read_one`. Implied and accumulator instructions do the same
with `imp_one`. The general bus appends these results to a list
when collecting alternatives. RAM mirrors all use the same underlying
2 KiB. An indexed zero-page read requires an exact X or Y. It
wraps the sum of that byte and the operand modulo 256 and counts
the discarded read from the unindexed address. A partial index
uses the general masked RAM transfer. An absolute read indexed by
X or Y takes the fast path only
when the index is exact and the effective address stays on the same
page. Reads in the range $2000 through $7FFF use the general bus.
Both taken branch paths require a target in PRG.
The page comparison uses the PC after the operand. On a crossing
the fourth read combines that PC's high byte with the target low
byte, so it too is in PRG. The flat and packed tests cover both
directions, including an operand at the end of a page.
Indexed reads that cross a page use the general bus.

PHA and PHP write the old stack slot and decrement the pointer in
three cycles. PLA and PLP first read the old slot, then read the new
slot and finish in four cycles. The pointer wraps inside the stack
page. It must be exact for the compact update. Data can retain a
partial mask. Both execution paths use the same register operations
for the pushed status bits, pulled flags and PLA's N and Z.

JSR can push two bytes in one compact update. It needs an exact stack
pointer, both operands in PRG and a target in PRG. The high operand
is read after the writes. The proof checks that neither write can
change that operand. The two bytes store the address of the high
operand, most significant byte first. S wraps within the stack page.

For RTS the stack pointer and both return bytes must be exact.
The two increments wrap within the stack page. The sixth read
uses the pulled address, then the next instruction starts one
byte later. Both addresses must be in PRG. A return through $FFFF,
a read below $8000 or any missing byte uses the general step.

The fast step requires no pending NMI, IRQ masked and DMC inactive.
A tick must either be impossible at that point or keep the
state and cost within the current node's bounds.
The result must have a single set of abstract registers with a known
PC in PRG. A selected carry split, occupied destination bucket, stop
PC or exhausted run budget goes through the general transfer, as does
any uncertain case. Both paths consult the same selector. A hint for
another address leaves this step eligible, even if the carry is
unknown. The checker still tests the goal at every step.

For absolute stores the selector `store_route` takes a RAM address
below $2000 and a PC through $FFFC. `put_abs.selected` and
`dispatch.selected` require the selected address and a write, or
fallback when the selector declines. The `reached` clause of
`preview` covers STY, STA and STX ($8C, $8D and $8E) before dispatch.
It assumes a known PRG PC through $FFFD, the interrupt and DMC
conditions above, positive time until the next tick and no carry
hints. Under these assumptions a RAM store with no PC wrap must
produce a write. A device address or a wrapped continuation must
return `None`. The separate `abs_safe_instr.abs_store` clause gives
success of the instruction safety guard for mode 11. These checks
end at the preview result. The stop, bucket and budget decisions
still apply to that result.

[FastFacts](../crates/lift/proofs/FastFacts.antt) uses the existing
bus and register proofs to justify the change against every concrete
step of L, including the event and cost. The straight run still has
to establish the same closure theorem at its end. The certificate
format and the v2 step are unchanged.

### Indexed reads at the end of a RAM or PRG range

For an absolute indexed read with a masked X or Y, the usual range
checks can fail even if every possible address is a pure read. The
fallback in `abs_step` handles both versions of the certificate. It
enumerates the indices allowed by the mask, adds each index modulo
65536 and joins the possible PRG or mirrored RAM bytes. For example,
at base `$fff0` the indices 0 and 16 address `$fff0` and `$0000`.

The preliminary access uses the base page. We require that page and
every possible final address to lie in RAM or PRG. On a crossing, the
preliminary access is followed by the corrected read. If at least one
index crosses, both accesses count toward the upper bound on cycles,
so the lower bound on time until the next tick remains conservative.
The extra pure read preserves the bus approximation for a shorter
execution because the previous output enable is clear and the last
cycle was an instruction fetch. The fallback refuses stores,
read-modify-write operations, device pages and unmapped addresses.

### Absolute indexed stores on the v1 path

An exact X or Y can select a single RAM store. Both the unindexed
base and the effective address must be below `$2000`. The fourth
access reads with the original high byte even when the index does
not cross a page. This read is pure because the base page is in RAM.
The fifth access changes exactly the addressed byte modulo 2,048,
including its mask. The proof accounts for both bus accesses. A
masked index, a base outside RAM or a final address outside RAM
takes the general path. Both paths check the goal after the write.

### Zero-page read-modify-write instructions on the v1 path

The straight run handles zero-page ASL, LSR, ROL, ROR, INC and DEC.
`rmw_one` supplies the same abstract register file and memory result
to both paths. The fast path reads a RAM byte and records its original
value and the new value as two writes to that same address, in order.
The proof accounts for five bus cycles, including both writes. The
certificate checks the goal again at the next instruction boundary.
The final-state tests cover the two shifts, two rotations, both directions
of wraparound, partial knowledge of a byte, the cycle bound and a transient
goal. They cannot distinguish the intermediate RAM write in isolation.

### Other RAM read-modify-write modes

The same operation handles zero page indexed by X, absolute, and absolute
indexed by X. The fast path requires an exact index when one is used.
The zero-page index wraps at 256 and the discarded read uses the base
byte. The absolute address must be in internal RAM. An absolute indexed
operation also reads through the original high byte, even on a
non-crossing access. Both the base and final addresses must be below
`$2000` for that optimization. The bus proofs account for six cycles
in the first two modes and seven in the third. Each still ends with the
two writes to one address.

The synthetic checks exercise zero-page wrapping, RAM mirrors, both
kinds of indexed page access, a masked shift, an unknown index, the
`$ffff` boundary, a device write, an unsafe controller operation and
an intermediate goal. The effects and cycle bounds are observable in
the certificate. Neither the discarded RAM read nor the first RAM write
is independently observable in its final state.

### Indirect indexed reads in the V1 checker

When both zero-page pointer bytes and Y are known, the in-place path
can use the usual pure RAM or PRG read if adding Y leaves the page
unchanged. It gets the high byte at `(pointer + 1) mod 256`. The proof
accounts for five reads, including both pointer bytes. The final value
may still have unknown bits. A page crossing, uncertain address or
device access uses the general step. This changes neither the allowed
controller inputs nor the V2 step.

The synthetic programs in `tests/test_batch.py` check the zero-page
wrap with a distinct byte at `$0100`, a masked RAM mirror, a PRG
read, a crossing into a RAM mirror and rejection of either single
value when Y can select two. A trailing instruction makes the time
bound apply to the successor.

### RLFT v3 (core)

RLFT v3 (`version = 3`) extends RLFT v2 with rational slopes, two-slot `COMB_ADD`
and `COMB_MAX` potentials, 24-bit unsigned binary slots (`SLOT_BIN`), and
periodic grid rounding with half-unit freeze awareness (`GridTrack` + `R1Freeze`).
It leaves room in the header and record layout for future companion tables and
slot kinds (`SLOT_SLOW`, `SLOT_BCD`, `GF_CAP`, `RangeRec`, `DiffRec`, `SlotRec`),
which the core v3 parser cleanly rejects.

#### Current scope

- **Proved and active in `crates/lift` (`verify_certificate_v3_claim`) and wired
  into `liftcheck` (plain checking and `bracket`) and `crates/lift/src/witness.rt`:**
  80-byte `PotRecV3` layout and parser; 8-bit, 16-bit (`a0 == 0xFFFF`, `a3 == 0xFFFF`),
  and 24-bit (`a0, a1, a2 < 2048` pairwise distinct, `a3 == 0xFFFF`) `SLOT_BIN`;
  rational slopes (`mul / div`, Rules E1 and E2c Lemmas L1–L4);
  two-slot `COMB_ADD` (Rule E2a direct and swapped, Rule E2c) and `COMB_MAX`
  (Rule E2b max-branch splitting, Rule E2c); periodic grid rounding (`GF_GRID`,
  `GF_UP`, `v3fix`-hardened `GridTrack`, Rule G1); and freeze-aware grid rounding
  (`GF_FREEZE`, `f_base`, `f_shift`, merged floor via `R1Freeze` half-units,
  explicit worst-case rejection of mixed endpoints). Versions 1 and 2 delegate
  to `verify_certificate_v2_claim` with unchanged semantics. `liftcheck check-v3`
  remains available for direct v3 checks.
- **Not yet covered:**
  - Non-zero auxiliary header counts (`range_count`, `diff_count`, `slot_count`,
    `reserved`), `SLOT_SLOW`, `SLOT_BCD`, and `grid_cap != 0` are rejected.
  - Packed `--blocks` mode (`verify_packed_claim`) accepts v1 only: packed metadata of version 2 or 3 is
    refused with `unsupported certificate version` (pinned by `test_a6_check_v3_alias_jobs_carry_and_packed_versions`).

#### Byte layout

```text
Offset 0                                       : Header          (64 bytes, version = 3)
Offset 64                                      : GoalRec[]       (goal_count   *  4 bytes)
Offset 64 + 4*G                                : MemberRec[]     (member_count * 56 bytes)
Offset 64 + 4*G + 56*M                         : RamRec[]        (ram_count    *  4 bytes)
Offset 64 + 4*G + 56*M + 4*R                   : InputNodeRec[]  (input_count  * 16 bytes)
Offset 64 + 4*G + 56*M + 4*R + 16*I            : TargetRec[]     (target_count *  4 bytes)
Trailing M * 80 bytes                          : PotRecV3[]      (member_count * 80 bytes)
```

In the 64-byte header, bytes `0..47` match RLFT v1/v2 with `version = 3` at
offset `4`; bytes `48..63` reserve four little-endian `u32` counts
(`range_count`, `diff_count`, `slot_count`, `reserved`), all required to be `0`
in core v3.

Each `SlotSpecV3` is 24 bytes little-endian (`<BBBBHHHHHII`):

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 1 | `u8` | `kind` | `0 = SLOT_NONE`, `1 = SLOT_BIN` (`≥ 2` rejected in core v3). |
| 1 | 1 | `u8` | `dir` | `0 = POT_CONST` (iff `SLOT_NONE`), `1 = POT_UP`, `2 = POT_DOWN`. |
| 2 | 1 | `u8` | `param` | Must be `0` for `SLOT_NONE`/`SLOT_BIN`. |
| 3 | 1 | `u8` | `slot_flags` | Reserved `0`. |
| 4 | 2 | `u16` | `mul` | Numerator multiplier (`0` iff `SLOT_NONE`; `1..=65535` for 8/16-bit `SLOT_BIN`; `1..=255` for 24-bit `SLOT_BIN`, ensuring `slot_max * mul < 2^32`). |
| 6 | 2 | `u16` | `a0` | `SLOT_BIN`: sub-byte RAM offset `< 2048` (24-bit) or `0xFFFF` (8/16-bit); `0` for `SLOT_NONE`. |
| 8 | 2 | `u16` | `a1` | `SLOT_BIN`: low-byte RAM offset `< 2048`; `0` for `SLOT_NONE`. |
| 10 | 2 | `u16` | `a2` | `SLOT_BIN`: high-byte RAM offset `< 2048` (16/24-bit, distinct from `a0`/`a1`) or `0xFFFF` (8-bit, only when `a0 == 0xFFFF`); `0` for `SLOT_NONE`. |
| 12 | 2 | `u16` | `a3` | `0xFFFF` for `SLOT_BIN`; `0` for `SLOT_NONE`. |
| 14 | 2 | `u16` | `pad` | Must be `0`. |
| 16 | 4 | `u32` | `val_min` | Inclusive entry lower bound on `eval_slot(slot, ram)` (`0` for `SLOT_NONE`). |
| 20 | 4 | `u32` | `val_max` | Inclusive entry upper bound (`val_min ≤ val_max ≤ slot_max`, where `slot_max` is `255`, `65535`, or `16777215`; `0` for `SLOT_NONE`). |

Each `PotRecV3` is 80 bytes little-endian:

| Offset | Size | Type | Field | Meaning |
|---:|---:|---|---|---|
| 0 | 1 | `u8` | `comb_mode` | `0 = COMB_SINGLE`, `1 = COMB_ADD`, `2 = COMB_MAX`. |
| 1 | 1 | `u8` | `grid_flags` | Bit 0 (`1`): `GF_GRID`; bit 1 (`2`): `GF_FREEZE` (requires `GF_GRID`); bit 2 (`4`): `GF_UP` (requires `GF_GRID`); bits `3..7` must be `0` in core v3. |
| 2 | 2 | `u16` | `div0` | Positive denominator for slot 0 (`COMB_SINGLE`/`COMB_MAX`) or shared denominator (`COMB_ADD`); `0` iff `COMB_SINGLE` with `SLOT_NONE`. |
| 4 | 2 | `u16` | `div1` | Positive denominator for slot 1 iff `COMB_MAX`, else `0`. |
| 6 | 2 | `u16` | `pad0` | Must be `0`. |
| 8 | 24 | `SlotSpecV3` | `slot0` | Primary value slot. |
| 32 | 24 | `SlotSpecV3` | `slot1` | Secondary value slot (`SLOT_NONE` iff `COMB_SINGLE`, `SLOT_BIN` iff `COMB_ADD`/`COMB_MAX`). |
| 56 | 4 | `u32` | `lim0` | `SINGLE`/`MAX`: term 0 scaled limit `L0`; `ADD`: positive numerator offset `L+`. |
| 60 | 4 | `u32` | `lim1` | `SINGLE`: `0`; `ADD`: negative numerator offset `L-`; `MAX`: term 1 scaled limit `L1`. |
| 64 | 4 | `u32` | `pre_add` | Pre-grid offset added before grid rounding (`0` if `!GF_GRID`). |
| 68 | 2 | `u16` | `g_addr` | Periodic counter RAM offset `< 2048` (`0` if `!GF_GRID`). |
| 70 | 1 | `u8` | `g_period` | Grid period `P ∈ [2, 255]` (`0` if `!GF_GRID`). |
| 71 | 1 | `u8` | `g_phase` | Target phase `θ ∈ [0, P - 1]` (`0` if `!GF_GRID`). |
| 72 | 2 | `u16` | `f_addr` | Freeze countdown RAM offset `< 2048`, `f_addr != g_addr` (`0` if `!GF_FREEZE`). |
| 74 | 1 | `u8` | `f_min` | Inclusive entry lower bound on `ram[f_addr]` (`0` if `!GF_FREEZE`). |
| 75 | 1 | `u8` | `f_max` | Inclusive entry upper bound (`f_min ≤ f_max`; `0` if `!GF_FREEZE`). |
| 76 | 1 | `u8` | `grid_cap` | Reserved `0` in core v3. |
| 77 | 1 | `u8` | `f_base` | Freeze cutoff `a` (`0` if `!GF_FREEZE`). |
| 78 | 1 | `u8` | `f_shift` | Freeze unit scale `∈ {0, 1}` (`0` if `!GF_FREEZE`). `f_shift == 1` is accepted only for a constant potential (`COMB_SINGLE` with `SLOT_NONE`, so `div0 == 0`) or for a linear one (`COMB_SINGLE` with `SLOT_BIN`, or `COMB_ADD`) with even `div0 = 2v`. `COMB_MAX` with `f_shift == 1` is rejected whatever `div0` is. |
| 79 | 1 | `u8` | `pad1` | Must be `0`. |

#### Potential value

For an active `SLOT_BIN`, `eval_slot(s, ram)` is `ram[a1]` (8-bit,
`a0 == 0xFFFF` and `a2 == 0xFFFF`), `ram[a1] + 256 * ram[a2]` (16-bit,
`a0 == 0xFFFF` and `a2 < 2048`), or `ram[a0] + 256 * ram[a1] + 65536 * ram[a2]`
(24-bit, `a0, a1, a2 < 2048` pairwise distinct). Let `term(dir, m, d, L, w)`
be `floor((L ∸ w*m) / d)` for `POT_UP`, `floor((w*m ∸ L) / d)` for `POT_DOWN`,
and `0` for `POT_CONST` (`∸` is saturating subtraction in `ℕ`). The inner
potential `inner(p, w0, w1)` is:

- `COMB_SINGLE`: `term(slot0.dir, slot0.mul, div0, lim0, w0)`
- `COMB_ADD`: `floor(((lim0 + Σ_{DOWN i} w_i * m_i) ∸ (lim1 + Σ_{UP i} w_i * m_i)) / div0)` (summed before the single truncated subtraction)
- `COMB_MAX`: `max(term(slot0..., w0), term(slot1..., w1))`

For the outer potential, let `c = pre_add + inner(p, w0, w1)` and define the
half-unit representation `x = half_units(p, w0, w1)`: when `p` is an active
`COMB_SINGLE` or `COMB_ADD` with even `div0 = 2v`, `x = 2 * pre_add + floor(N / v)`
(where `N` is the saturated inner numerator); otherwise `x = 2 * c`. In every
case `floor(x / 2) = c`.

- If `!GF_GRID`: `pot = h + inner(p, w0, w1)`.
- If `GF_GRID` and (`!GF_FREEZE` or `f == 0`, **active**):
  `pot = h + R_dir(g, g_phase, g_period, c)`, where
  `R_↓(g, θ, P, c) = c + ((g + P - θ) + P - (c % P)) % P` (`!GF_UP`) and
  `R_↑(g, θ, P, c) = c + ((θ + P - g) + P - (c % P)) % P` (`GF_UP`).
- If `GF_GRID` and `GF_FREEZE` and `f > 0` (**frozen**): `R_dir` is disabled
  and the freeze contribution `(f ∸ f_base)` is folded inside the single floor
  division via `R1Freeze.paused`:
  - for `f_shift == 1`: `pot = h + floor((x + (f ∸ f_base)) / 2)`. For a linear
    potential with even `div0`, `R1Freeze.merge` proves this equal to
    `h + pre_add + floor((N + (div0 >> 1) * (f ∸ f_base)) / div0)`. For a constant
    potential, `x = 2 * pre_add`, so `pot = h + pre_add + floor((f ∸ f_base) / 2)`;
  - for `f_shift == 0`: `pot = h + floor((x + 2 * (f ∸ f_base)) / 2) = h + c + (f ∸ f_base)`.

Membership also requires `val_min ≤ eval_slot(s, ram) ≤ val_max` for each active
slot, `ram[g_addr] < g_period` when `GF_GRID`, and `f_min ≤ ram[f_addr] ≤ f_max`
when `GF_FREEZE`. `KIND_ZERO` and `all_states_member` must have `COMB_SINGLE`,
`SLOT_NONE`, and `grid_flags == 0`.

#### Symbolic overlays and per-step obligations

`ExecNodeV3` carries orthogonal overlays beside `AbsState`: two 8/16-bit word
trackers (`wt0`, `wt1`), two 24-bit binary word trackers (`bt0`, `bt1`,
`BinTrack24`, tracking 3-byte `CLC; ADC`/`SEC; SBC` carry/borrow chains,
`BCC; INC` carries, `INC`/`DEC` RMW updates, and `CMP` narrowing), an 8-bit
freeze tracker `wt_f`, and the `v3fix`-hardened periodic counter tracker
`GridTrack` (supporting countdown Idiom A `DEC` with `P ≤ 128`, countdown Idiom B
`LDA; BNE; SEC; SBC #1; STA` with `GS_SYNC_NOWRAP` and carry/tag guards, count-up
Idioms C1/C2 `INC`/`ADC #1`/`CMP #P`/`BCC`/`STA #0` with `a_tag` guards, sync
`CMP #k`, `gt_pinned_g0`, and strict tag invalidation).

At a member's stopping boundary, `check_target_slice_v3_cost` performs a sort-free
3-axis elementary slab sweep over `(wt0/bt0, wt1/bt1, wt_f)` (splitting on shifted
target pullbacks and on `f_base` for frozen axes) and discharges each elementary
cell via:

- **Inner obligations:** Rule E1 (single-slot matched rational slope), Rule E2a
  (`COMB_ADD → COMB_ADD` direct or swapped), Rule E2b (`COMB_MAX` source split
  into both branches), Rule E2c (common synced-slot elimination across any
  combination of `SINGLE`/`ADD`/`MAX`: GCD-normalized matched slopes via Lemmas
  L1–L2 and unequal-slope endpoint cross-product via Lemmas L3–L4), and corner
  monotonicity (`inner_max_on_box ≤ inner_min_on_box + slack`).
- **Outer obligations (using [`crates/lift/proofs/R1Freeze.antt`](../crates/lift/proofs/R1Freeze.antt) directly):**
  - *Pure active → pure active:* Rule G1 (`R1Freeze.running` / `grid_round_running_v3`)
    with `gt_is_sync` and `budget = k_g + q * P`, plus exact `gt_pinned_g0` / box
    fallback.
  - *Pure active → pure frozen:* `R1Freeze.enter` (`2*h_src + x + 2*(m - 1) ≤ 2*h_tgt + y + z'_min + 2*k`).
  - *Pure frozen → pure frozen:* `R1Freeze.during`
    (`2*h_src + x + z ≤ 2*h_tgt + y + z' + 2*k`, with cutoff fast path `z = 0`
    when `bf ≤ f_base` and synced freeze drop bound when `af > f_base`).
  - *Pure frozen → pure active:* `R1Freeze.leave` (`2*h_src + x + z_max ≤ 2*h_tgt + y + 2*k`).
  - *Mixed endpoint (`af == 0 && bf > 0` or `tf_lo == 0 && tf_hi > 0`):* never
    assumed pure; checked against the explicit worst-case bound
    `h_src + max(active_max, frozen_max) ≤ h_tgt + min(active_min, frozen_min) + k`
    and rejected unless discharged.

`verify_certificate_v3_claim` in [`crates/lift/src/cert_v3.rt`](../crates/lift/src/cert_v3.rt)
carries the exact `r3` contract of `verify_certificate_v2_claim` (`GameBoundSafe`
and conditional `DmcSilentBound` tied to `cert_bytes_*`), delegating versions 1
and 2 to `verify_certificate_v2_claim`. Both `crates/lift/src/witness.rt` and
`tools/liftcheck/src/main.rt` (plain checking and `bracket`) dispatch through
`verify_certificate_v3_claim`.

#### Signed updates to a watched word

Both v2 and v3 can track a whole 16-bit position through zero-page
indexed `LDA` and `STA`. The index must be known for these transfers.
The operand plus X wraps modulo 256. An uncertain indexed store
still has to prove that it misses both bytes to preserve the word.

Suppose the low byte adds a known byte `b` with a known incoming
carry `c`. The caller can split on the carry bit after any earlier
calculation. This covers an unknown fractional byte without storing
that byte in the whole-word position. At the low-byte update, let
`k = b + c`. The following high-byte add must use the original
arithmetic carry.

* With high operand zero, the ordinary carry rule adds k for k < 256.
* With high operand 255 and 1 ≤ k ≤ 255, the update subtracts 256−k.
  The complementary low-byte sum borrows precisely when the original
  addition has no carry. For k = 256 the low byte is unchanged with
  carry set. The high operand 255 then restores the original word.

[WordIndex](../crates/lift/proofs/WordIndex.antt) proves the indexed
effects and the complementary borrow calculation. The existing
word-range checks still exclude wrap of the complete word. These
rules do not impose a speed limit or count an update as a tick.
The certificate must fund each path, including those that skip the
update. The synthetic example in [test_lift_v3.py](../tests/test_lift_v3.py)
checks both directions over a 500-tick bound with three members.

#### Using slot intervals to refine a member

At the start of a stepped member, both the RAM guard and each
binary slot interval must hold. For a byte at offset i of a slot,
divide the two endpoints by 256^i, rounding down. When their upper
bytes agree, the checker fixes each bit k for which the two quotients
still agree after shifting right by k. This keeps exactly the common
prefix of that interval in the selected byte. For example, [40,42]
fixes the five highest bits. The equal low bits of 40 and 42 alone
give no information about the low bit of 41.

[Band](../crates/lift/proofs/Band.antt) proves the refinement
contains every concrete state that matched before it. Each incoming
transition still has to establish the target interval. No RAM mask
or interval check is dropped, even for overlapping slots.

#### Joining gameplay proofs with `--then`

Use a v1 prefix, raw or packed, with `--via TESTS --via-delay D`.
Add `--segment A --remaining R` to require R more ticks at every
marked cut. The result is a lower bound D + R, which must fit under
the prefix ceiling. At each eligible cut in increasing member order,
the prefix has to show all tests. Roots 1, 2, ... of the raw v3 table
A have to cover the complete respective guards at a constant price
of at least R. The clock runs from Start. All tables use the same
program and ordered goal list, with the DMC check enabled.

A table can delegate the rest of a run to another table. For example,

```text
--via-delay 2 --segment A --remaining 3 --then 2 2 B --then 4 1 C
```

requires the last two rows of A to be covered by roots 1 and 2 of B
at price 2, and the last four of B by roots 1 through 4 of C at
price 1. The CLI requires positive exit counts and positive,
nonincreasing residual prices. Equal prices allow a division of the
work inside a single tick. The receipt `parts=2+1+1+1` gives the
allocation of a lower bound of 5. No additional credit comes from
passing control between files. Any of the tables can have
[books of its own](#several-books-that-share-a-table-with---joint-file).

In a segment, reserve the last K rows of the preceding table as
explicit exits for `--then K S NEXT`. An exit is a started, positive
`KIND_UNTIL_PC` row with `stop_pc = 0`, no input tree and no default
targets. Its base price must equal S. Use an all-zero v3 potential
record. This row pattern may appear only at the designated exits,
and the last table must have none. A normal standalone v3 check
still executes such rows. Roots in NEXT must be started and constant
priced. They must contain the full incoming state, including the
registers, clock, controller and device state. Forgetting information
in the next proof is sound only if its guard covers every arrival.

The checker closes tables from last to first.
[R1Handoff](../crates/lift/proofs/R1Handoff.antt) applies the
continuation theorem to the same run at the same state. This
discharges the exit's obligation, including the conditions for
an unfinished trace. Other rows still need their ordinary v3 checks.
A run may end inside a table or take a different paid branch.
The allocation does not assert that every run visits each exit, or
that an exit is observable at a physical frame boundary. For a
necessary frame observation use the separate persistence rule below.

#### Tables that lead back to each other

With `--then`, tables close from last to first and all exits of a table share
one price. A game can also go back: after a lost life in a later table, the
run continues in an earlier one, at a higher price. For that, name the tables
and their exits one by one:

```text
--segment A --remaining R [--segment-joint FILE] --also B [--also-joint FILE] --also C ... --hand T K U J ...
```

Table 0 is A, and the tables of `--also` are 1, 2, ... in their order.
`--hand T K U J` sends the next K exits of table T to rows J to J+K−1 of
table U, which may be any table, T included. An exit has the row pattern
described above. The exits are the last rows of a table, the `--hand` lines
have to use up all of them, and no other row may have the pattern. An exit
is priced by its own row, at most at the price of its root. The root can
cost more. It has to cover the complete state of the exit and be started and
constant priced, with the same goals. As with `--then`, only the known bits
of an exit count.

[Ring](../crates/lift/proofs/Ring.antt) proves that every table of such a
set is accepted, by induction on the length of the run. The order of the
tables plays no part in it. A handoff itself takes no step, so a root has to:
it can't be an exit or a split. The checker tells a split by the field
`aux0`, which has to be at most the row's own index or at least the number
of rows. A row without an input tree always passes. A stepped row whose
input tree has another index is refused too, although nothing is wrong with
it. Put such a root later in its table.

The statement is that of `--segment`: a lower bound D + R for the first
table. The receipt gives `tables=N exits=K`. It has no `parts`, since a sum
means nothing in a circle. The header, the tables and all handoffs are
checked before the first file of books is read. Then each table is checked
with its own books, which are read when its turn comes and let go after it.
The options can't be combined with `--then` or `--gap-site`.

#### Reusing a subroutine proof with `--contracts 1`

An ordinary v3 certificate and the v3 suffix of `--segment` may opt in.
The prefix of a segment still uses the usual passage checker. The v3 byte
layout does not change. Without this flag the same targets have the ordinary
meaning, even if they happen to match the following pattern.

Write the caller as a started `KIND_UNTIL_PC` row, with no input tree and
five default target indices `[all_states_member, P, Q, W, continuation]`.
The initial index selects the convention. The next three indices name
`KIND_ZERO` rows. Their dense states give the entry assertion P, return
assertion Q and RAM write set W. Any nonzero RAM mask in W grants the
**whole byte**. Include stack writes and the physical RAM offsets of
mirrors. Overestimating W loses information on return.

1. Prove the call from P, with known JSR address and stack pointer. The
   instruction checker follows all abstract successors, including nested
   calls. The outer return must reach the sequential PC with the original
   stack pointer. Each interior node must exclude the goal, satisfy the
   ordinary instruction and DMC checks, exclude interrupts and preserve
   every RAM byte outside W. A possible tick must lead back into the same
   abstract state, including the VBlank and pending NMI fields.
   A successor covered by an earlier row of the walk adds no row, so a loop
   with an unknown number of turns can still close.
   The checker requires the outer return address to stay intact.
   Unsupported steps, incomplete coverage and exhaustion of `max_nodes`
   reject the hint.
2. At **each** caller, check inclusion in P. Start with Q and replace
   bytes outside W by their caller values. Q alone supplies register,
   timing, DMA, controller and interrupt information. Check the resulting
   state against the continuation. Both rows must be started. They must
   have the same potential record, all its inputs outside W, and a
   nondecreasing base price. This rule spends no local tick credit.
3. A checked triple is reusable within this verification of the same
   program and goals. The checker caches up to 64 triples. It checks the
   caller obligations even on a cache hit. A failed hint rejects the
   certificate.

[Routine.walk](../crates/lift/proofs/Routine.antt) follows the actual
lifted run. It covers both a run ending inside the routine and a return
with a strictly shorter remaining trace. [PotV3Thm](../crates/lift/proofs/PotV3Thm.antt)
uses this same alternative for inline execution and for a contract.
The proof does not assume that a routine terminates. A suffix with a
zero power-on bound still needs a paid guard match through `--segment`
to imply an additive lower bound.

#### Sharing a block between two program counters

A block with ordinary instruction successors can also use `--contracts 1`.
Give its caller six indices
`[all_states_member, P, Q, W, continuation, all_states_member]`.
The final sentinel selects the block rule. The stop PC must agree with Q.
Both PCs must be known and distinct and lie in PRG. Both stack pointers
must be exact. They may differ, for example if the last instruction is a
call into a separately checked part of the program.

The checker steps from P and examines **every** instruction successor.
When a successor first reaches the PC of Q it must fit the entire Q
assertion. Other successors stay on the worklist. This policy imposes
no JSR or RTS shape on the intervening code. It still checks writes,
stack effects, interrupts, possible ticks, goals and the DMC condition
at every interior node. The caller, restoration and price checks above
are identical. The cache key includes the rule so a previously checked
block cannot satisfy the JSR policy on a later row. Both rules use
the same `Routine.walk` theorem and spend zero ticks locally.

#### A book of contracts with `--book FILE`

`liftcheck ROM CERT --book FILE` reads contracts from a file beside a raw v3
certificate (no `--blocks`, `--segment` or `--otherwise`). A contract has an
**entry** row, a list of RAM bytes and some **exit** rows. It says that the
program, from any state of the entry, writes only those bytes and leaves only
in a state of an exit. The file also lists every row in between, and the checker
follows each one: its instruction, the end of a frame and the interrupt must
lead to a listed row or to an exit. A row may instead go on through another
contract. Nothing in the file is trusted. The claim is that of the certificate.

A row is a state with known bits, as in a member, and facts about its **cells**:
a cell is in a set, or two cells are related. Cells 0-2047 are RAM, 2048 is A,
2049 X and 2050 Y. Each RAM byte also has one set for the whole file, which
applies in every row that does not know the byte exactly.

The **price** of a row is its own part `g` plus the value of one RAM byte.
Instructions and interrupts may not raise it, and the end of a frame may raise it
by at most `d`. A **link** lets member `m` go on through a contract, with a
member for each exit. For each such member `j` it needs
`d*h(m) + g(entry) + top < d*h(j) + d + g(exit)`, where `top` is the price byte
in the entry, or 255 if it is not known. Both members need `started = 1` and no
potential, so the all-states member cannot be a destination: add one with
`h = 0` that differs from it only there.

Numbers are little endian. Past the end of the file everything reads as 0.

| Part | Content |
|---|---|
| Header | `RLTB`, format `u32` = 1, price byte `u16`, `d` `u32` |
| Sets | count `u32`, then 32 bytes each: value `v` is bit `v % 8` of byte `v / 8` |
| Relations | count `u32`, then 8,192 bytes each: the pair `v`, `w` is bit `256*v + w`, counted the same way |
| Sets of RAM | 2,048 set numbers `u32` |
| Pairs | relations that hold in every row, as in a row |
| Contracts | count `u32`; each: entry row, count `u16` and addresses `u16` of the bytes it may write, count `u16` and exit rows |
| Links | count `u32`; each: member `u32`, contract `u32`, count `u16` and a member `u32` for each exit |
| Listings | for each contract: count `u32`, then each row and how it goes on: `u32` 0 for its instruction or 1 + a contract number, count `u8` and cells `u16` to split first (2051: the byte that the instruction reads) |

| Part of a row | Content |
|---|---|
| Registers | A, X, Y, S, P as value `u8` and mask `u8`; PC `u16`; 1 if PC is known `u8` |
| Console | NMI enabled, vblank, NMI pending, NMI inhibited, strobe `u8` each (0, 1, or 2 for either); two shift registers as value and mask; DMC active `u8`; cycles until a frame can end `u32` |
| RAM | count `u16`, then the changes: address `u16`, value `u8`, mask `u8` |
| Price | `g` `u32` |
| Sets | count `u16`, then cell `u16`, set `u32`, in the order of the cells |
| Relations | count `u16`, then cell `u16`, cell `u16`, relation `u32` |

`liftcheck` looks a set up by its cell with a binary search
(`crates/lift/src/typed_hint.rt`), so it may miss one that is out of order. Then it can
refuse a row that is right, but never accept one that is wrong. Only the mark of a
[stray](#several-books-that-share-a-table-with---joint-file) exit may stand before the
others.

RAM is told by its changes from another row: from the row before in a listing,
from the contract's own entry for its first row and its exits, from the entry
before for the next entry, and from nothing known for the first entry.

Most of a row is only compared. An instruction with a known address changes a few
registers and at most one or two bytes of RAM, so the checker compares everything
else in the next row with this row, 32 bytes at a time, without making a new
state. A fact about a cell follows from the same fact about the cell that held
the value before a load, a store or a transfer (`crates/lift/src/typed_copy.rt`).
Rows that this doesn't settle take the full abstract step. Both ways are proved
to accept only what is described above.

A refused row is reported as `[row of a book table=0 row=C pc=$P node=N target=R]`:
row `N` of contract `C`, both from zero. `R` is 0 for the entry or a call, 1 if
the goal, an IRQ or the DMC is possible, 2 for the end of a frame, 3 for the
interrupt, and 4 + i for the instruction in state i of the split. A refused link
is `[link to a book ... row=M ...]` with the member's number.
`tests/test_lift_book.py` writes a small book from scratch.

#### Several books that share a table with `--joint FILE`

One book has to follow everything at once. When two parts of the memory have
little to do with each other, their rows multiply. `liftcheck ROM CERT --joint
FILE` reads several books instead. Each has its own contracts and rows, which may
be about a few bytes only, and all of them share the sets of RAM and the pairs of
the file. Together these are the **table**. A state **obeys** the table when every
RAM byte is in its set and every pair is related, also where a row knows the bytes
exactly.

Every fact of the table has an **owner**: a book that shows for it that no step
breaks it. Only the set of all 256 values needs none. A row of a book may assume
that the state before the step obeys the table. After the step it has to show

1. the facts that its own book owns, without assuming anything about the state
   after the step;
2. that the state is in a listed row or at an exit, and that the contract may
   write what was written. For this it may assume the facts that others own. So a
   successor in which a known byte contradicts such a fact needs no row.

This is not circular. The books rely on each other only for the state before a
step and, at the state after it, only for facts whose owner shows them without
help. At the first step that broke a fact, its owner would have been refused.

The **first book** has the price, the goals and the exits. The others, its
helpers, have no price, may pass a goal, and may not have exits in the contracts
that a member starts in. Their own price parts `g` still may not rise by more than
`d` at the end of a frame; 0 will do.

The first book may also leave the table, for example with the store that meets the
goal. A successor for which its own facts fail is accepted when it is at a **stray**
exit: one whose first listed set is about a RAM byte that the exit knows exactly,
with a value outside the byte's set in the table. Its price counts as at any
exit. A caller of a contract that leaves at a stray exit has to be at a stray exit of
its own right away. Rows and entries may not be stray.

A contract of a joint file may also list sets for bytes that it doesn't mark as
written. Such a byte stays as it was, or it gets a value from one of its listed
sets. A caller then still knows that the byte is in any set that holds both what
the caller knew before and all the listed values, so one contract can serve callers
that know different things. The list of a callee has to be within that of the
caller, byte by byte, unless the caller marks the byte. The three bytes that an
interrupt pushes have to be marked.

Many contracts leave in the same states, and a state takes more than four
kilobytes. The check keeps each such row once
([`typed_store.rt`](../crates/lift/src/typed_store.rt)), and a contract has the
numbers of its exits. [`full`](../crates/lift/specs/TypedStore.antt) gives the
contracts back with their exits, and all that is shown is said of those.

What an accepted file means is [`joint`](../crates/lift/proofs/TypedJoint.antt).
Take any run from a state that obeys the table and is in the chosen entry of every
book. Then either every state of the run obeys the table and the last one is safe
and meets no goal, or the first book has left at one of its exits, at a price that
the frames until then have paid. `together` in
[TypedPass](../crates/lift/proofs/TypedPass.antt) makes this a passage of the v3
certificate, as for a single book.

`--joint` also works with `--via TESTS --segment TAIL --remaining R`, with a raw or a
packed prefix. In a chain with `--then`, every table can have a file of its own:

```text
--segment A --segment-joint X --remaining 3 --then 1 2 B --then-joint Y --then 1 1 C
```

| Option | The table that it belongs to |
|---|---|
| `--segment-joint FILE` | that of `--segment` |
| `--then-joint FILE` | that of the `--then K S NEXT` directly before it. Anywhere else it is refused |
| `--joint FILE` | the last one of the chain, which is that of `--segment` if there is no `--then` |

`--joint` can't be mixed with the other two, since beside them it would read as if it
belonged to the option before it. A table without a file is checked as usual. Tables of
`--also` have `--also-joint` instead, see
[above](#tables-that-lead-back-to-each-other).

The members of a table use its books through the bonds, and those of no other table.
A bond may lead to the exits that the table reserves for `--then`, but one that starts
at such an exit is never used: only the next table can close it. The books are proved
for the table's goals before any of its rows may use them, and the claim is the same as
without them ([Chain](../crates/lift/specs/Batch.antt)). The checker goes from the last
table to the first and frees the books of one before it reads those of the next. The
bytes of all the files stay in memory until the end. `--gap-site` refuses all three
options, and so does `--via` without a segment.

The file is laid out like a book, with these differences:

| Part | Content |
|---|---|
| Header | `RLTJ`, format `u32` = 1, price byte `u16`, `d` `u32`. Formats 2 and 3 have a list of bytes instead, see [below](#a-price-of-several-bytes), and 5 to 7 are [compact](#compact-files) |
| Sets, relations, sets of RAM, pairs | the table, as in a book |
| Books | count `u16`; each: 256 bytes with a bit for every RAM byte whose set it owns, a bit for every pair it owns in as many bytes as that takes (the lowest bit first), then its contracts |
| A contract | entry row, count `u16` and addresses `u16` of the bytes it marks, count `u16` and for each listed set address `u16` and set `u32`, count `u16` and exit rows |
| Bonds | count `u32`; each: member `u32`, a contract number `u32` for every book, count `u16` and a member `u32` for each exit of the first one |
| Listings | those of the first book, then those of the second, and so on |

A row is refused with the messages of [the next section](#locating-a-failed-check),
where the table is the number of the book, the row that of the contract, the node
that of the row and the target the state of the split, all from zero.
`fact that the book owns` is a step that breaks a fact of its own, which is also
the message for a stray exit that costs too much. `successor without a row` and
`row outside the table` say what they mean. `fact without an owner` has the RAM
byte as its node, or 2048 and the pair as its target. The other two are about a
member, given as the node: `entry outside the table`, and `entry of a book` with
the book as its target. After `--segment` the table is the number of the table in the
chain, as below, and `book=` gives the number of the book in that table's file, for
example `[successor without a row table=0 book=1 row=0 pc=$8040 node=0 target=0]`.
`fact without an owner` has no such number. A file that can't be read as one of books
ends its message with `[file of books table=0]`.
`tests/test_lift_joint.py` writes small files from scratch.

#### A price of several bytes

In format 1 the price of a row is `g` plus one byte. Format 2 has a list of up to
sixteen **terms**. A term is an address and a table `f` that says what each of the 256
values of the byte counts for:

```text
price = g + sum of f[byte]
```

As before, the price may rise by at most `d` for every frame and not at all
otherwise. The rows don't have to know the bytes: the checker reads the terms from
the machine's RAM, and `g` is only the part that the row adds. In the proofs this
price is `cost` in [TypedPrice](../crates/lift/specs/TypedPrice.antt).

| Field of the header | Content |
|---|---|
| Magic, format | `RLTJ`, `u32` = 2 |
| Terms | count `u16`, at most 16; each: address `u16`, then `f[0]` to `f[255]`, each `u32` |
| `d` | `u32` |

Everything after the header is as in format 1. A count above 16 is refused (a `liftcheck`
built before 30 December 2026 refuses more than 8). Any table is allowed, and an address
may occur in several terms, whose values then add up. Some shapes:

| The byte is | `f[v]` |
|---|---|
| the low or the high byte of a distance, `k` a pixel | `k * v`, `256 * k * v` |
| a counter that falls, each step down costs `k` | `k * (255 - v)` |
| a phase that is reached or not | 0 below it, `k` from it on |
| a timer that only counts below a limit | `k * min(v, limit)` |
| the high byte of a distance that starts just below 0 | `256 * k * ((v + 1) % 256)` |

For a distance that rises by at most 2.5 a frame, `f[v] = 2 * v` for `lo`,
`512 * v` for `hi` and `d` = 5 say it without rounding. No row rounds: the only
division by `d` is the comparison at the bond.

**A write to a byte of a term.** For every state of the row's split, the byte has to
be known exactly before and after the instruction, or the row is refused, whatever
the table says. What the next row may have as its `g` is

```text
g + f[byte before] - f[byte after]        summed over the terms that are written
```

and the next row needs one `g` for the whole split, so the worst pair of an old and a
new value decides. That can't be negative. With `f[v] = k * v`, a byte that wraps
from 0 to 255 is therefore a rise by 255 and not a fall by 1. The bytes that an
interrupt pushes follow the same rule.

**The bond.** Let `top` be the sum of the greatest `f[v]` of each term over the values
that the member's known bits and the sets listed in the entry allow. Let `bot` be the
sum of the least ones over the values that the known bits and the listed sets of the
exit allow. With `h` and `h'` for the bounds of the member and of the exit's member it
takes

```text
d * h + g(entry) + top < d * h' + d + g(exit) + bot
```

So the exit has to say itself how far the bytes have come at least. Format 1 is the
one term `f[v] = v` with the bond as it always was: `top` is the byte if the entry
knows it exactly and otherwise 255, and `bot` is 0.

**Contracts.** There is no field for how much a contract may move the bytes. It is
`g(entry) - g(exit)` in units of the price: if a pixel counts for 2 and the distance
may rise by 3 inside the contract without a frame's end, the exit has a `g` that is 6
lower. The rows of the contract show it, and a caller adds it up by itself.

**What a generator has to write.** A relation of the file is any set of pairs of byte
values, so it can also say "the sum of the byte and something from 0 to 3". Take
`CLC; LDA lo; ADC step; STA lo; LDA hi; ADC #0; STA hi`, where `step` has the set
0 to 3 in the table, and a pixel counts for `K`:

| Row at | Carry | Facts | Splits | `g` |
|---|---|---|---|---|
| `LDA lo` | 0 | | | `G` |
| `ADC step` | 0 | `(A, lo)` in SAME | `A`, `step` | `G` |
| `STA lo` | 0 | `(A, lo)` in UP | `A`, `lo` | `G` |
| `STA lo` | 1 | `(A, lo)` in OVER | `A`, `lo` | `G` |
| `LDA hi` | 0 | | | `G - 3 * K` |
| `LDA hi` | 1 | | | `G + 253 * K` |
| `ADC #0` | 0 | `(A, hi)` in SAME | `A` | `G - 3 * K` |
| `ADC #0` | 1 | `(A, hi)` in SAME | `A`, `hi` | `G + 253 * K` |
| `STA hi`, not carried | 0 | `(A, hi)` in SAME | `A`, `hi` | `G - 3 * K` |
| `STA hi`, carried | 0 | `(A, hi)` in NEXT | `A`, `hi` | `G + 253 * K` |
| after it | 0 | | | `G - 3 * K` |

The relations are SAME = `(v, v)`, UP = `(w + s, w)` for `s` from 0 to 3 without a
carry, OVER = `(w + s - 256, w)` for those with one, and NEXT = `(w + 1, w)` for `w`
below 255. Every row lists a set for `hi` that excludes 255. The carried `ADC #0` is
split on `hi` too, because only that set rules out `A` = 255, which would set the
carry again. A pair is written with the address `$800` for A, `$801` for X and `$802`
for Y. `tests/test_lift_terms.py` has these rows as a program that is accepted, and
the rows of a sum of three bytes, one of them a fraction, as another one.

- The low byte wraps before the high byte is raised. In between, the row's `g` has the
  253 steps that the price lost, and the store to `hi` spends them again.
- Every row whose instruction writes a byte of a term needs splits that make the byte
  and the new value exact: the register and the byte for a store, the byte alone for
  `INC` and `DEC`. The facts of the row keep the split small. Without them a store has
  65536 states, and the worst pair will be refused.
- A set that follows from a pair has to be listed at the exit. If the table relates a
  byte `p` with `hi`, then the step into the exit's row may use that pair to show the
  set of `hi`, provided that `p` is exact in the row before the step or in each state
  of its split. At the return from a contract only the facts of its exit count.
- A row may list two sets for the same byte. The byte is then in both.
- If all parts of the bound are in one price, time saved in one of them isn't lost in
  another: what one term gains, `g` or another term can use.

#### A limit on a sum

A set says something about one byte and a relation about two. In format 3 a row, an
entry or an exit may also say that a **sum** over several bytes is at most `K`:

```text
f1[byte 1] + f2[byte 2] + ... <= K
```

The file has the tables `f` and a list of sums. A sum is a list of terms, each an
address and the number of a table. A row only names a sum and its own `K`, and may
have several. The number `K` is absolute: it has nothing to do with the price, with
`g`, or with the row that comes before.

Format 3 is format 2 with these additions:

| Part | Content |
|---|---|
| Header | format `u32` = 3 |
| Tables, after the pairs of the shared table | count `u32`; each: 256 `u32` |
| Sums, after the tables | count `u32`; each: count of terms `u16`, at most 16; each term: address `u16`, table `u32` |
| Every row, after its pairs | count `u16`; each: sum `u32`, `K` `u32` |

Terms may name A, X and Y as `$800`, `$801` and `$802`. A table that the file doesn't
have counts for 0. A limit on a sum that it doesn't have is refused.

**How a row's limit is shown.** For a step from row `r` to row `r'`, a limit of `r'`
has to follow in one of two ways:

- **Directly.** The greatest values of its terms add up to at most `K'`. What the byte
  may be is told by the known bits after the step and by the sets that `r'` lists. A
  byte that the step didn't write is also still in the sets of `r` and of the table.
- **From one limit of `r`.** Both sums need the same number of terms, and the terms at
  the same place are compared. If the new term's byte holds what the old term's byte
  held, the term may rise by the greatest `f'[v] - f[v]` over the values that this can
  be, before and after the step. That can be negative, and it needs no store: the tables
  may change on any step. Otherwise the term may rise by the greatest `f'` after the
  step less the least `f` before it. `K` and all these numbers together have to be at
  most `K'`.

A byte holds what another one held if the instruction is a load, a store or a transfer
between the two, and it holds what it held itself if nothing wrote it. So a term can
move from a byte to a register and back. An instruction that changes the value, such as
`INX` or `ADC #n`, needs a split on the register, which makes both values exact.

So keep each address, or the register that has its value, at the same place in all sums,
and use a table of zeros where a term is missing. The known bits before a step are those of the split state, so a row
that writes a byte of a sum should be split on what makes the old and the new value
exact, as for a byte of the price.

**Contracts.** The entry's limits have to follow from the calling row's. After the
return, a limit follows from the exit's limits, or from the caller's own, where the
bytes that the contract may write count as written. A contract that writes a byte of
the sum can therefore only hand on the `K` of its exit, whoever called it.

**What a limit is good for.** After the split, a state is dropped if the least values of
the terms add up to more than the row's `K`. To cut the set of a byte with a sum, split
the row on that byte.

**An order of two numbers.** The high bytes `h` and `i` and the low bytes `l` and `m`
of two numbers are in order, `(h, l) <= (i, m)`, exactly if

```text
256 * h + l + 256 * (255 - i) + (255 - m) <= 65535
```

Between the stores to the low and to the high byte of a number the sum is off by up to
256, so the row there has another `K`.

#### Compact files

A row often differs from the one before it in a few numbers only. The formats 5, 6 and 7
are the formats 1, 2 and 3 with contracts and rows that say just what changes, which can
make a file with many facts per row some twenty times smaller, and `liftcheck` needs that
much less memory for its bytes. The rows that the checker sees are the same, and so is
everything else in the file: the header but for its format, the table, the bits of what a
book owns, and the bonds.

A **number** below takes one byte `v` if it is less than 192; two bytes, `192 + (v - 192) / 256`
and `(v - 192) % 256`, if it is less than 16,320; and otherwise 255 and a `u32`.

| Part | Content |
|---|---|
| Contracts | count `u32`; each: entry row; number of stretches of bytes that it marks, each with how many bytes to skip and how many to mark; number of listed sets, as changes to an empty list; number of exits and exit rows |
| Listings | for each contract: count `u32`, how many bytes its rows take `u32`, then each row and how it goes on: 0 for its instruction or 1 + a contract number, how many cells to split, and the cells, all as numbers |

An entry is told from the entry before it, and the first one from a state of which
nothing is known, without facts and with `g` = 0. The first exit is told from the entry
of its contract, any other from the exit before it. The first row of a listing is told
from the entry of its contract, any other from the row before it. A listing whose rows
take another number of bytes than it says has no rows, so it is refused.

| Part of a row | Content |
|---|---|
| What follows | `u8`: 1 registers, 2 RAM, 4 `g` rises, 8 `g` falls, 16 sets, 32 relations, 64 limits |
| Registers | `u8`: 1 A, 2 X, 4 Y, 8 S, 16 P, 32 PC, 64 console, 128 cycles; then those that are named, as in the other formats. The console is from "1 if PC is known" to "DMC active". For the cycles a number says how many fewer they are than before |
| RAM | number of changes, then each as in the other formats |
| `g` | a number to add, or to take away |
| Sets, relations, limits | for each list the number of changes, then the changes |

A change to a list begins with a number `v`. The next `v / 4` items stay as they are. If
`v % 4` is 0, the item after them gets another value, which follows: the set, the relation
or the limit. If it is 1, the item is left out. If it is 2, a new item comes there, all its
fields as numbers. What the changes don't reach stays.

`tests/compact_book.py` turns a file into its compact form, and `tests/test_lift_compact.py`
runs the tests of the other formats with it.

#### Checking the contracts on several threads

`liftcheck ROM CERT --joint FILE --threads N` checks the contracts of a compact file on N
threads, from 1 to 16. The line it prints, the message of a refusal and the theorem behind
them are the same as without the option. It works with a raw v3 certificate. A file of
format 1, 2 or 3 is refused, because there the rows of a contract can only be found by
reading all rows before them.

With several tables (`--also`) or gates (`--gates`, see below) the option is for every file
of books: that of `--segment-joint`, those of `--also-joint` and those of `--gate-joint`.
They are still read one after the other, so only one file is in memory at a time. What
comes after a file is shared too: each thread takes the next two contracts that start at a
row of a gate, and says which rows it found served. If one of them finds a fault, all are
looked at once more on one thread, so that the first one is named. For a table of 112,347
members with 97 files, all with receipts (see below), this brought a run from 280 to 124
seconds with four threads. The members of the
certificate are shared in the same way: each thread
takes the next 64 and marks those that are right (`Marked` in
[`Batch.antt`](../crates/lift/specs/Batch.antt)), and the last pass over all of them only looks at
those without a mark. So the first wrong one is named as without the option. A file of format 1, 2 or 3 is allowed there, and one thread
reads it. The option can't be used with `--via` and a single table.

The program reads the file up to the rows and hops over the listings to find where each of
them starts ([`parts.rt`](../crates/lift/src/parts.rt)). Then each thread takes the next
contract that nobody has, until none is left. They come in the order of the file, except
that a contract as large as a thread's share of what is left comes at once, so that the
others don't have to wait for it in the end. A thread holds the rows of one contract at a
time, and all of them share the bytes of the file.

After a refusal no thread takes a contract that comes later in the file, but those before
it are still checked. So the message names the first contract that is wrong, as without
the option.

Which thread takes what is not part of the proof. Each thread returns a list of marks, and
what is proved is that a marked contract does what it says (`Shown` in
[`Parts.antt`](../crates/lift/specs/Parts.antt)). At the end the program goes through all
contracts of all books and looks for the mark of each (`parts::proved`), and only then uses
the books for the certificate or for the rows of the gates. One contract is never split, so the time can't fall below that of the
largest one.

#### Gates

All books of a file share one table. The parts of a long run need different facts, and one
table that holds for all of them gets too large to check. With gates each part can have a
file of books of its own, with its own table, price and numbering. A **gate** lies between
them. It has

- a table: sets, pairs and sums, as in format 3;
- a price, which is a list of bytes with what each value counts for, and a step `d`;
- a number, its **claim**;
- a list of rows.

A state is in a row of a gate if it obeys the gate's table and is in the row. There the gate
**answers** for `h` frames if

```text
d * h + price of the state in that row < claim
```

That is a promise about every run that comes to the gate in such a state: it does not reach
the goal within fewer than `h` frames, or it comes to a member of the certificate whose own
bound covers the rest.

```text
--segment A --remaining R --gates T GATES --gate-joint FILE --gate-joint FILE ...
```

`--gates T GATES` reads the gates of table T, where 0 is the table of `--segment` and the
others are those of `--also`. The files of books follow it directly, in any order. Every one
is read, proved and let go before the next, and only the numbers of the rows that it
served are kept.

**Serving a row.** In these files a bond doesn't start at a member but at a row of a gate,
which has the number `0x80000000 + 65536 * gate + row`. An exit of the first book leads to a
member, or with such a number to a row of any gate. Several exits may lead to the same row,
and one file may serve many rows. For a bond from row `r` the checker shows, for every state
that is in `r`:

1. It obeys the table of the books, and it is in the entry of every contract that the bond
   names.
2. Each exit `x` of the first book's contract is in the member, as for any other bond, or in
   the row `r'`. An exit to a gate can't be stray, because a gate promises nothing for a
   state outside its table.
3. The prices fit. With the entry `e`, all differences at their worst,

```text
(price in e - price in r) + (price in r' - price in x) <= claim' - claim
(price in e - price in r) + claim <= d * h + d + price in x          for a member with h frames
```

The books, the gate that they serve and every gate that they lead to must have the same `d`.
Each file may still count its prices from another zero, since the rows of a gate have
numbers `g` of their own.

**Whole frames.** For a row `r` with no price terms and `d > 0`, write
`U = claim - r.g`. If `U > 0`, the greatest request this row answers is
`floor((U - 1) / d)` frames. It answers exactly the same requests with the
smaller claim `claim - ((U - 1) mod d)`. The checker may use that smaller
claim on the source side of both exit tests above. Incoming transfers may
still use the advertised claim. For example, at three units per frame,
a row with nine units left promises two whole frames. Seven units suffice
on every exit. A tenth unit would promise three frames and needs a new check.
See [`effective` and `serves`](../crates/lift/src/typed_serve.rt).

**One row in another.** The tables of the two sides know nothing of each other, and their
sets, relations and sums have other numbers. So a row `r` of table `t` is compared with a
row `e` of table `u` by what they say. For a byte, `r` and `t` leave the values that the
known bits, the listed sets and the set of the table have in common. Then

- the registers S and P, the PC and the state of the console have to fit `e`;
- the values of every RAM byte have to be in its set in `u` and fit the bits that `e` knows,
  and those of a byte that `e` lists have to be in that set too;
- for a pair of `u` or of `e`, every two values have to be related there, or a pair of `t` or
  of `r` has to exclude them. A pair of `e` whose two bytes `e` knows says nothing;
- a limit `K'` of `e` has to follow in one of two ways: the greatest values of its terms add
  up to at most `K'`, or `r` has a limit `K` on some sum, and `K` with the greatest
  `f'[v] - f[v]` of every byte is at most `K'`. Here the terms may stand in any order.

The limits of `r` do not narrow its values first. If a limit rules out a value that `e` does
not allow, split the row before the exit on that byte: a state of a split that the limits of
its row rule out needs no exit, so the exit can leave the value out.

The price at an exit to a member is the lowest that the known bits and the listed sets of `x`
allow. The set of the table, a pair or a limit don't raise it. So a byte of the price that only
one of those holds counts with its cheapest value there, and the same split helps. Between rows
only the difference of the two price lists counts: with the same list on both sides an open byte
costs nothing.

**Coming to a gate.** The file of the gates ends with a list of **entrances**, which say that
a member goes on through a row. The member has to be started and to have a constant price.
Its known bits have to obey the table of the gate and be in the row, and
`d * h + price < claim`. Its own rule then doesn't matter any more. All other members of the
table are checked as usual, also with the books of `--segment-joint` or `--also-joint`,
whose exits can't lead to gates. No member may use an entrance before every row of every
gate has been served.

**Why this is no circle.** Gates may lead to each other in any way, also back to a gate that
the run came from. A contract takes at least one step before it leaves, so what is left of
the run is shorter at the next gate. [`TypedGate`](../crates/lift/proofs/TypedGate.antt)
proves the promise by induction on the length of the run. What an accepted certificate means
stays the same as without gates. No table, row or claim of a gate is part of it, and a wrong
number in one can only lead to a refusal.

| Part of the file | Content |
|---|---|
| Header | `RLTG`, format `u32` = 1, number of gates `u32` |
| A gate | the list of bytes for the price, as in format 2; `d` `u32`; claim `u64`, less than 2^48; sets, relations, sets of RAM, pairs, tables and sums, as in format 3; count `u32` and rows |
| A row | as in format 3, told by its changes from the row before it, the first one from a state of which nothing is known |
| Entrances, after the last gate | count `u32`; each: member `u32`, number of a row `u32` |

A refusal names the gate and the row, then the exit if it is about one, and the byte or the
limit of the row if there is one, all from zero:

```text
rejected: gate=1 row=0 exit=2 byte=$0031: a pair of the next table lacks two values that can meet [FILE]
```

`FILE` is the file of the books, or that of the gates if it is about an entrance or a row
that no contract serves. An error in the books themselves has the messages of
[the next section](#locating-a-failed-check), with the name of the file at the end.
`tests/test_lift_gate.py` writes small files from scratch.

The rows of the books take nearly all of the time. With `--gates-first 1` everything that
can be wrong without them is looked at before: the prices and claims of all gates, their
entries and exits, and whether each row is served. So a claim that is one frame too high is
refused after seconds. The same certificates are accepted, with the same answer. If more
than one thing is wrong, another one may be named.

#### Receipts for books that did not change

Most books of a long certificate stay the same from one bound to the next. The proof that
a contract holds needs only the program, the goals and the file of books, not the gates or
the table around it. So it can be done once:

```sh
liftcheck books ROM GOALS [--threads N] FILE... > receipts
liftcheck ROM CERT ... --gates T GATES --gate-joint FILE ... --receipts receipts
```

The first command checks the contracts of each file for `GOALS`, written `ADDR&MASK=VAL,...`,
and prints a line for each that is right. The line has the SHA-256 of the file and of the
program, and the goals. It stops at the first wrong one. Several of these commands can run
at once, on several machines.

The second command leaves the rows of a file unread if there is a line for a file with the same
SHA-256, that program and those goals. (That no two different files have the same one is taken for granted.) Everything else is checked as always: what the file says
about its entries and exits, the rows of the gates that it serves, and the prices. A file
without a line that fits is read in full, and so is one of format 1, 2 or 3.

The members of a table with gates can have a receipt too. Whether a member is right depends
on the table and the program only, not on the gates or the books between them, unless it
goes on through a gate. So a run that changes nothing but gates and books can do without
another look at the others:

```sh
liftcheck ROM CERT ... --gates T GATES --gate-joint FILE ... --issue-members 1
```

This is a run like any other. If it accepts, it prints one more line before its answer for each
table with gates whose members it has looked at, so not for a table whose own line it has just used. The line has the SHA-256 of the table and of the program, how many members
come before the exits, and the numbers of those that go on through a gate (`but=`). Add it to
the file for `--receipts`. A later run uses it if all of this is the same. It still looks at the
header of the table, at the members that go on through a gate, and at everything about the gates.

**An answer that used receipts says so.** It starts with `if-receipts` and ends with how many times
it used a line (one line for two equal tables counts twice) and the SHA-256. What is proved of it has one more premise, that
those files, or those members, are right (`Vouched` in [`Receipts.antt`](../tools/liftcheck/specs/Receipts.antt)). So such an
answer is for the way there. Before a bound is published, run the command once without
`--receipts`: then nothing is left to believe, and the statement is the one from before.

**A line that is printed is proved too.** The program can't make a receipt without a proof of what
its line says (`Receipt` in [`receipts.rt`](../tools/liftcheck/src/receipts.rt)): the books or the
members are right for a program with the SHA-256 in the line. `Receipts.antt` spells out the text of
the line, character by character. What it says never depends on what the same run took by receipt.
And it is just what a later run asks for: if each line that the run used was printed by an earlier
one, its premise holds (`vouched_by` in [`Apart.antt`](../tools/liftcheck/proofs/Apart.antt)).

This still has to be believed:

- No two different files or programs have the same SHA-256.
- The line came from this tool. Nothing tells it from one that somebody wrote by hand.
- The proofs of the build that printed it were checked. The line doesn't name the build.
- That a run prints the lines of its receipts as they are, and that it uses a line only if it is in
  the file it was given, is ordinary code.
- For books: both runs have read the same books from the same file. No clause says so, though the
  reader has nothing but the file to go by. For a table it is proved, as
  [`Reading.antt`](../crates/lift/specs/Reading.antt) says what its bytes are read as.

The number after `form=` goes up when what the check of books or members means changes or a fault in
it is repaired, and then all older lines are refused. Both kinds share it: a member can be right by
the books of its table, so its line is only as good as the check of books was. The tests are in
`tests/test_liftcheck_round8.py` and `tests/test_liftcheck_round10.py`.

#### Locating a failed check

When checking a segment or an alternative, or using `--contracts 1`,
a rejected row can carry a location. For example,
`[contract write set table=0 row=1 pc=$8052 node=2 target=2]`
means that the first table could not establish the required write set
at $8052 for caller row 1. A possible write outside the set is enough
to reject the proof. The diagnostic gives no evidence of a reachable
concrete execution.

Tables are numbered from zero in command-line order. The prefix
has its own label. The node index is local to the member or routine.
The target identifies the requested root for a join or the continuation
row for a contract, and defaults to zero when unused. Unknown PCs show
as `?`. Parsing failures and checks outside a row may have no location.
The checker uses these fields only to explain a rejection.

#### Requiring a checkpoint only on cheap wins

Use `--via TESTS --via-delay D --otherwise V3` with a v1 prefix
(raw or packed) and a raw v3 file for the alternatives. This uses
the same cost convention and goals as `--segment`. Both files need
the from-Start clock and DMC check. `--contracts 1` may be used on
the v3 file. The price ceiling B is the bound in the prefix header.

At every paid cut selected by the ordinary delay rule, either the
guard shows all tests or a checked v3 root must cover that complete
guard with at least the full remaining row price h. Only the latter
consume v3 roots, numbered 1, 2, ... in increasing prefix row order.
Both kinds of cut must occur. All other prefix rows are checked as usual.

The real path to such a cut costs n with `B ≤ n + h`. If the goal were
reached below B on that same path, the remaining trace would cost
strictly less than h. [R1Otherwise](../crates/lift/proofs/R1Otherwise.antt)
uses the paid continuation to rule out this case or prove safety at
the end of an unfinished trace. Thus a winning history below B has
a marked visit. The report is `via ... alternatives=priced`, with
`entry_l_min` a lower bound on the lifted prefix cost to that visit.
This does not exclude all wins below B or imply a frame sample.

#### Following a checkpoint to a frame sample

With `--via TESTS --via-delay D --persist SITE`, only eligible
prefix guards whose PC is known and equal to SITE are cuts. Write
the address in decimal or with a `0x` prefix. Every other row,
including one with the same price at a different PC, still needs
the ordinary member proof. At least one cut must show all tests.
Both the from-Start and DMC checks must be enabled.

The checker in [hold.rt](../crates/lift/src/hold.rt) verifies a short
sequence ending in an inductive row. Every row must preserve the
tests, admit a safe instruction and cover every possible non-tick
successor. The last row must cover its own successors. A single
abstract output may represent many concrete executions. The search
stops after 32 rows. Exhaustion, a possible unhandled interrupt or
a missing bit needed by a test causes rejection. A successful proof
covers arbitrarily long tick-free continuations.

There are two ways a tick can coincide with admission.

* If the tick follows admission, the entire tick successor must still
  be covered by the entry guard. A strictly positive timer excludes
  this case.
* If admission was itself a tick, the checker reruns the next action
  with the reset timer and requires a positive time remaining. This
  excludes a second tick after that action in the same operation.

[R1Hold](../crates/lift/proofs/R1Hold.antt) proves both orders for
the same lifted history. Only the separate non-tick closure check
may forget the timer. The optional `--otherwise V3` still requires
an unmarked guard to pay its full residual. [R1Guard](../crates/lift/proofs/R1Guard.antt)
carries its safety and goal exclusion up to the frame sample.

[R1Persist.fixed and wide](../crates/lift/proofs/R1Persist.antt)
give the necessary frame observation on any win strictly below
the prefix ceiling, with the selected launch shifts. The output
adds `sampled=frame`. The `entry_l_min` field measures the lifted
cost at the cut. It supplies neither a deadline nor the physical
time of the frame sample. Only the requested RAM tests have
a frame-boundary guarantee.

#### Elapsed frames after a necessary checkpoint

```
liftcheck ROM PREFIX --via TESTS --via-delay D --gap-site SITE --segment TAIL --remaining R
```

The two conclusions use different clocks. For every legal history
ending in a completed frame that satisfies the target, the price
from Start is at least `D + R`. If that price is strictly below the
prefix ceiling, the **same history** contains a strictly earlier
frame satisfying all the checkpoint tests. At least `R - 1` physical
frames separate the two frame ends. Pauses count. The receipt adds
`sampled=frame gap_site=0x.... elapsed_min=...`. It does not identify
the first controller input, prescribe a route, or require the target
to be reached. The checkpoint may have been visited more than once.

The prefix must use Start pricing and require DMC silence. The marker
and target use the usual stack-free RAM tests. The checker requires
`D > 0`, `R ≥ 2` and `D + R ≤ before`. Use this mode with either a raw
or a packed prefix, a v3 continuation and optional `--then` links.
As with `--persist`, the site selects rows with a known PC that meet
the ordinary paid cut condition. Every other row has the usual full
prefix obligation.

The continuation roots start at slot 1, in the order of eligible
prefix rows. Both kinds of handoff consume one slot.

* A tagged row must pass the persistence check. Its whole entry guard
  must also fit a checked continuation root paying at least `R`.
* An untagged row must fit a root paying its entire old height. This
  rules out that exit on a cheap target history. It cannot supply
  the checkpoint.

The checker requires at least one tagged handoff. Matching the tested
RAM alone is insufficient for a join. The price and persistence
arguments use the same concrete state at admission, even when several
guards overlap. [R1Pace](../crates/lift/proofs/R1Pace.antt) discharges
the remaining price in either case.

[R1Clocked](../crates/lift/proofs/R1Clocked.antt) fixes the number
`T` of physical ticks before the target's closing call. At a tagged
admission after `u` ticks, if `u + R > T`, the continuation excludes
the target through that call. Otherwise the marker lasts to the
sample. An operation can still spend one tick after admission. The
committed prefix can also lag the physical clock on a frame-ending
projection. [R1Stamp](../crates/lift/proofs/R1Stamp.antt) handles
these two cases separately. The number `k` of ticks before the
marker's closing call satisfies `k + R ≤ T + 1` in either case.
[R1Distance.fixed and wide](../crates/lift/proofs/R1Distance.antt)
give both conclusions for the selected initial shifts. No subtraction
of independent lower bounds is involved.

#### A first-hit upper bound for a masked checkpoint

```
liftcheck reach ROM PADS '0000&03=02,0001&FF=01,0002&01=01' [--whole]
```

The goal language is the same conjunction as `--expect-goals`. Use
strictly increasing RAM addresses below $0800 and outside the stack page.
Masks must be nonzero and the value must have no bits outside the mask.
For a matching lower bound compare the entire predicate, program, boot
conditions and clock. A first hit is an upper bound for *that predicate*.
It does not establish that a winning play must cross it.

The file has two controller bytes per frame, port 0 then port 1. A reset
is never supplied. The checker uses the default boot parameters printed
in its receipt. It samples RAM **after each complete console frame**.
Every mask must match on the same sample. `frames` includes the first
matching frame, `last` is its zero-based index, and `billed` counts the
frames starting with the first Start press on either pad, inclusive.
A match before Start has `start=none billed=0`. The movie digest covers
the entire file, including any unused suffix. `cycles_mod64` is the
64-bit console cycle counter at the match.

By default the official-opcode monitor must pass on every consumed
frame. Use `--whole` to replay a movie that uses unofficial opcodes.
This prints `replay=whole` and uses `Nes::run_frame` with its deterministic
[full-opcode specification](../crates/nes/specs/EqualFrames.antt).
The result concerns this model at the printed parameters. It does not
assert that every physical CPU implements an unstable opcode identically.
Both modes also supply the ordinary cycle trace used by the lower-bound
comparison, with the same input, clock and sampling rules.

[`Reach.First`](../crates/lift/specs/Reach.antt) records each supplied
input, frame execution and earlier failed conjunction. `witness::reach`
returns a receipt only after this execution. `witness::reach_with` proves
the corresponding `CertifiedBy` proposition for the chosen mode.
[`R1CheckpointRange.replay`](../crates/lift/proofs/R1CheckpointRange.antt)
turns either certificate into a legal run at the billed cost, without
requiring a lower-bound certificate. The parser, printed fields
and file hashes belong to the CLI. Replay supplies an independent upper
bound and never discharges a lower-bound coverage condition.

[`R1CheckpointRange.bracket`](../crates/lift/proofs/R1CheckpointRange.antt)
combines a checked segment chain with this first-hit receipt. It requires
the exact same PRG and terminal goal list, with the terminal tests visible
outside the stack. The chain's admission marker and the terminal list
are separate arguments. The resulting interval compares a legal movie
with arbitrary legal cycle inputs. A tight interval settles the earliest
time of that checkpoint under this boot model. Neither command compares
two files on behalf of the other.

When the lower-bound chain has `initial_shifts=any`,
[`R1Shifted.span`](../crates/lift/proofs/R1Shifted.antt) places the
winning replay on the parsed cartridge and compares it with every
allowed power-on choice, initial picture and pair of controller shift
bytes. Competitors may change either pad every cycle. The replay uses
the printed boot settings and empty shift registers. `ordered` checks
the endpoint order. If the endpoints coincide, `tight` proves that no
such competitor can reach this goal earlier.

#### Budget for a rising interval

[`R1Rise`](../crates/lift/proofs/R1Rise.antt) counts possible upward
displacement, in fixed-point units, over at most `k` further updates.
With downward-positive position `y`, nonnegative upward speed bound
`u` and per-update loss at least `g`, the budget is

```
rise(0,u,g)   = 0
rise(k+1,u,g) = u + rise(k, max(u-g,0), g)
Clear(b,k,y,u,g)  iff  b + rise(k,u,g) <= y
```

A movement must give `y <= y' + u` and `u' <= max(u-g,0)`.
A wait preserves the budget under the stated monotonicity conditions.
Every launch or velocity reset needs a fresh entry proof. For instance,
`rise(3,20,5)` is 45, so a start at `y >= 100` with `u <= 20` and
`g >= 5` gives `Clear(55,3,y,u,g)`. The index counts updates. A console time bound also requires an update
count versus clock proof, coverage of the initial and restart states,
and coverage of every alternative transition.

For a fixed set of slopes, `budget` uses a drift `m` and speed bands:

```
q = max(u-m,0)
B = k*m + t * sum(max(q-j*w,0) for j in 0..n-1)
```

If `1 <= t`, `w <= g*t` and `q <= n*w`, the loss of the band term
pays at least `q`. Decreasing `k` pays the rest. A width that divides
the scale of the stored speed lines the breaks up with its high byte.
For example `n=2,w=10,t=2,m=0` with `g>=5` and `u=20` costs 60 units
at any `k`, against an exact rise of at most 50. Fewer bands need fewer
table entries and give a weaker budget.

#### An extra tick on a lifted path

[`R1SkipTick.strengthen`](../crates/lift/proofs/R1SkipTick.antt)
applies a previously proved lower bound to a shorter lifted path.
Suppose Start has already occurred and the next event is a tick.
The `Recovery` relation describes the suffix after that tick.
It permits a finite sequence of instructions entered with no pending
NMI, plus IRQ steps. It stops at a RAM sample, a state with both
vblank and pending NMI clear, or another tick entered with no pending
NMI. In the last two cases an arbitrary lifted continuation is allowed.

The proof constructs a second run of the lift with the first tick
omitted. Its memory oracle can return the same bytes, and resetting
the timer permits an earlier next tick. The final RAM agrees, and
the safety obligation transfers to the original path. The shorter
run is used only to invoke `GameBoundSafe`. A real PPU status read
can distinguish physical machines whose vblank flags differ.

This adds one to the lower bound on paths with that decomposition.
Using it for a whole console claim requires the decomposition on all
the relevant projected prefixes, including cheap safety prefixes,
or an independent argument for the other cases.

The `console` theorem can use a second lifted certificate for a
different goal at a larger price. Only its safety conclusion is used.
It covers the extra safety prefix at price `d`. That leaves `Cover`
to prove a removable tick only at exact price `d`, for both the
completed windows and the final, possibly partial, observation of
the target. This gives `d + 1` at the console interface for a
stack-independent target. The two certificates must agree on the
program, safety check and clock.

#### Charging finite instruction graphs

`R1WorkGraph` prices completed parts of one execution after Start. A
finite table assigns an instruction, a state predicate and a remaining
work function to each site. More than one site may use the same PC.
Every site with positive work must fetch its instruction from PRG with
interrupts masked and no pending NMI. Its successor for every allowed
memory and controller input must satisfy some site predicate. Work can
decrease by at most the number of CPU bus grants in that instruction.
A site with zero work has no instruction obligation.

At entry, elapsed grants since the last tick plus remaining work must
reach 29,781. On a tick-free window that sum cannot decrease. Boot and
idle leave the state unchanged, and the positive site's interrupt
conditions exclude both interrupt steps. At a completed exit every
matching site has zero work. The NTSC age bound rules out reaching that
exit without a tick. A tick on either side of the retiring operation
suffices. No condition on a site after the first tick is necessary.

`Chain` joins these intervals and unpriced gaps at a shared state and
age. `charge` proves a lower bound and a lifted run on the concatenated
events. `compose` adds independently priced events before and after the
chain, with Start required in the prefix. The application must supply
the actual intervals, any necessary entry or exit argument, and separate
coverage of partial observations. Neither a mandatory route nor a price
for an unfinished instruction follows from a table.

#### Exact continuations at a paid frame

[`R1Switch.extend`](../crates/lift/proofs/R1Switch.antt) uses a proved
from-Start bound `R1Shifted.Least` of `d + 1`, for positive `d`. Use
the theorem for each allowed initial shift pair. Every win has a
strictly earlier completed frame with exactly `d` charged frames. To
obtain `d + h`, supply a lower bound of `h` further charged frames from
every such reachable endpoint. For instance a proof of 2,275 would
allow a cut at 2,274. A bound of 1,115 on all its continuations would
then give 3,389. The cut and the win belong to the same execution. A
single replay or a set of sampled states cannot establish this premise.

The conclusion covers sequences of calls satisfying both the ordinary
and `whole` postconditions of `Nes::cycle`, with legal controller bytes
chosen anew on every call and no reset. The ordinary condition lets the
existing R1 theorem exclude an early win. The `whole` condition fixes the
CPU and console step even outside the instruction lift's domain.
The theorem makes no claim about arbitrary sequences satisfying only
the ordinary postcondition.

[`R1Keyed.table`](../crates/lift/proofs/R1Keyed.antt) is one way to
prove the continuation premise. `R1Switch.covered` requires every cut
to match a row worth at least `h`. Each representative has a number of
charged frames still required. At a cycle closing a winning frame its
charge must pay the full requirement. On every legal input, including
one that wins, either the charge suffices or a covering successor's
requirement plus the charge must suffice. Induction on the remaining
calls handles loops, including waits before Start.

A representative covers a console with the same `NesKeyEq` fields and
in-range vblank counts on both sides. If Start has already occurred
on the representative it must also have occurred on the covered
history. The reverse implication is unnecessary. Output buffers and
absolute bills need no comparison.
[`EqualFrames.equal_tick`](../crates/nes/specs/EqualFrames.antt) proves
that equal keys preserve the next cycle's vblank event across counter
wrap. This keeps both the RAM sample and the inclusive Start charge
correct. These theorems supply a rule for joining histories. An
application still has to prove coverage of every cut state and the
successor obligations of every table row.

### One frame of exact continuation

[`Closing.Excludes`](../crates/nes/specs/Closing.antt) rules out a
RAM predicate at the first change of the wrapped vblank count. Each
cycle receives a fresh pair of arbitrary bytes, with reset released.
[`FirstExport.certificate`](../crates/exact/proofs/FirstExport.antt)
obtains this fact from a successful [checkpoint check](semantics-search.md#checking-a-single-closing-frame)
for a console with valid ports.

[`R1Next.lower`](../crates/lift/proofs/R1Next.antt) turns it into a
two-frame continuation once either pad has held Start. The predicate
excluded by the checker must hold whenever the target holds. The first
subsequent frame already costs one, and any success after that costs
at least one more. `R1Next.raise` consumes these checks at **every**
cut of cost `d` to extend a `d+1` lower bound to `d+2`. An individual
successful check gives the local continuation alone.

For the two single-byte equality tests supplied in increasing address
order, use `FirstExport.two-bytes` and `R1Next.pair-bound` with the
same four naturals (address, value, address, value). The earlier
certificate uses masks of 255. A raw byte equal to the target satisfies
that mask test. The implication only needs the two target values to
fit in bytes.

### Extending all cuts by several frames

[`Closing.Through`](../crates/nes/specs/Closing.antt) excludes a RAM
predicate at **every** close through a finite horizon `h`.
[`DagExport.two-bytes`](../crates/exact/proofs/DagExport.antt) exports
this statement for the same two equality tests from a successful
[cycle search](semantics-search.md#merging-paths-between-controller-observations)
at a valid console.

With Start already held at least once, the horizon costs exactly
`h` billed frames. [`R1Next.horizon`](../crates/lift/proofs/R1Next.antt)
therefore gives a continuation bound of `h + 1`. Each point can supply
that check directly or use a representative through
[`R1Keyed.Covers`](../crates/lift/proofs/R1Keyed.antt). This second
route needs equality of the console fields that can affect the future,
the counter range hypotheses, and the clock implication.

`R1Next.pair-horizon` combines an earlier `d + 1` bound with this
evidence at **all** active cuts of cost `d`. It concludes
`d + h + 1` for the same pair of raw byte goals. Coverage of those
cuts remains a premise. One run can establish only some of them.

## 8. Ruling out a RAM value on a family of MMC1 consoles

[`lift::explore`](../crates/lift/src/explore.rt) answers a small question
about a running console. Can RAM byte `cell` equal `value` at any of the
next `ticks` frame ends? A `true` return **rules out** the value at all of
those samples. A `false` return is inconclusive. It can mean that the value
is possible, the cycle budget ran out, or the program used a feature that
the analysis cannot handle. A value reached between samples can go unseen.

For example, start with a supported MMC1 console `n` with a quiet APU.
Suppose RAM byte `$10` starts at zero except for two unknown bits and the
program copies it to `$20` before the first frame ends, then spins.

```rust
use lift::explore::{Aim, Known, Way, explore};

let mut known = Known {
    ram: vec![255; 2048], work: vec![255; 8192], names: vec![false; 2048],
};
known.ram[16] = 0x7E;
let start = Way { nes: n, known, ticks: 0 };
let aim = Aim { cell: 32, value: 2, ticks: 2 };
let excluded = explore(start, &aim, 300000);
```

Here the only copies are `00`, `01`, `80` and `81` in hex. The analysis
excludes `02`. A one bit in a RAM or work RAM mask means known. In the
nametable flags, `true` means an entire byte is unknown. A read of a
partially known RAM byte splits the search on each missing bit. A write can
establish its value without splitting. The budget counts emulated CPU
cycles across all branches. The [test driver](../tests/test_lift_explore.py)
includes setup, mirrored addresses, work RAM and failure cases.

The [soundness theorem](../crates/lift/proofs/ExploreCalls.antt) gives
`FlatBound.CallsFrom` at `ticks + 1` with no wait for Start. It quantifies
over legal inputs without reset and well-formed consoles related by
[`TwinNear`](../crates/nes/specs/TwinsNear.antt), with both vblank counters
in range and [APUs with frame IRQ inhibited and DMC quiet](../crates/apu/specs/Hush.antt).
The emulator can use idle pads internally because the check stops on
accesses to `$4000–$401F`, including either controller. It also checks for
idle DMA and safe nametable accesses. This is a library API for a bounded
interval. A longer route claim needs a separate argument connecting its
starting states and goal to that interval.
