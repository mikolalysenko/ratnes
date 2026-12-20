# Formal Semantics of the Lifted Machine **L** and Certificate Checker (`crates/lift`)

This document describes the lifted NES machine **L**, the game lower-bound
property, the statement of Theorem R1 linking `Nes::cycle` to **L**, and (in
subsequent phases) the proved interpreter, abstract interpreter, certificate
checker, and Theorem R3. See [optimality.md](optimality.md) for the overall
proof architecture (issue #25).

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
