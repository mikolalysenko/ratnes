# From console cycles to a lower bound on completed frames

[`R1.antt`](../crates/lift/specs/R1.antt) is the composition interface
for [R1](optimality.md). The target is the NTSC console, one particular
NROM PRG, zero initial CPU RAM and any two standard US NES pad
bytes on **every** CPU cycle. Reset must stay released. Both initial
PPU status flags, all 2,048 nametable bytes, all 256 sprite bytes
and all 32 palette bytes can vary independently.
A Famicom with expansion inputs would need a different port proof.
The certificate starts once at `l_power_on prg`. The console proof
must cover each admitted power-on choice. The PRG RAM allocated by
the loader is fine. A second theorem is about [a 32 KB image on an
MMC1](#a-32-kb-image-on-an-mmc1), but only about images that never
write to the mapper. It gives no bound for a real MMC1 game. A third
covers [cartridges that switch program
banks](#a-cartridge-that-switches-program-banks), so far UNROM, AxROM
and MMC1. For an MMC1 with 8 KB of RAM, and for an MMC2,
`liftcheck places` checks [tables of places](#tables-of-places). No
program checks a certificate for UNROM or AxROM yet.

**Status.** The hosted prover checked the cycle induction in
[`R1Step.r1`](../crates/lift/proofs/R1Step.antt) and the transfer through
counter wrap in [`R1Wrap.wrapped-victory`](../crates/lift/proofs/R1Wrap.antt).
Both are conditional. [`R1Device`](../crates/lift/proofs/R1Device.antt)
specializes the construction to `nes_cycle_hooks ch`. This fixes the
console bus, DMA, divider and PPU calls. The adapter in
[`R1System`](../crates/lift/proofs/R1System.antt) also fixes the CPU
pins, the choice of plan and the oracle. Its inputs include the CPU
clock, local hardware facts and a game certificate. The final step in
[`R1Conclusion`](../crates/lift/proofs/R1Conclusion.antt) connects
`check_certificate` to the public console cycle postcondition for both
clocks and to a matching witness, when one exists.
[`R1Console`](../crates/lift/proofs/R1Console.antt) supplies the
component records from the CPU, PPU, cartridge and console contracts.
The [conditions on the certificate and launch](#what-still-has-to-hold-on-the-console)
remain explicit. The unrestricted statement for every NROM program has
concrete counterexamples.

The `FetchOnly` compatibility modules in [specs](../crates/lift/specs/FetchOnly.antt)
and [proofs](../crates/lift/proofs/FetchOnly.antt) preserve the
older statement and its conditional lemma. That lemma assumes a projection at CPU fetch boundaries.
A frame can end during an instruction. The published [`liftcheck bracket`](#what-the-bracket-means)
uses `R1Console` with frame-end observations and has no dependency on the
older conditional lemma or its projection hypothesis.

## What a component supplies

A `Point` contains the console, the output passed to the next cycle and a
meter. A `Beat` remembers the point and the input for one cycle.
`Open` records a chronological list of beats with no intervening
retirement. The adapter's domain must put its origin at an instruction
boundary. A `Window` extends that list by
one actual `cycle_spec` step. It may be just one stalled read. A boundary
is a fetch or step zero of an interrupt. A completed instruction can
dispatch an interrupt directly without ever returning to fetch.

The proposed `Plan` belongs to **one** window. It specifies an idle cycle,
the reset already accounted for in `l_power_on`, an instruction, NMI, IRQ or
a failed opcode or instruction check. It supplies an input pair, an oracle and the two
possible DMC shifts. A tick can precede or follow the atomic operation.
The choice must work for all components at once. None of the obligations
may pick a different ordering, oracle, controller sample or instruction.

`Aligned` relates L to the **start** of the open operation. It includes
RAM equality, a register relation allowing the initial reset, and separate
relations for CPU/PPU interrupt latches, controller shift registers and DMA
timing. While the operation is open, the machine is about to perform the
same atomic action. The hardware may already have performed part of
the bus trace. `core` projects the CPU sequencer, `core_pins` gives its
bus request, `owner` uses `dma_step`, and `ops` drops the stolen cycles
only from the CPU access list. There is one exception: a stolen cycle can move a dummy read to its
corrected address (`hold_core`, [semantics-cpu.md](semantics-cpu.md)). Such a read counts in its first stolen cycle, while the pins
still show the old address, and not again when the CPU gets the bus (`counted`). All cycles advance the meter.

`live` takes the physical and lifted states together. A hardware-only
well-formedness check would leave spurious windows. At RESET step zero,
L must already hold the registers after reset and a zero countdown.
Outside RESET, a clear sticky DMC flag must imply physical silence, even
if the timer is zero. Establish each extra constraint at power-on and
re-establish it at every retirement. No condition on a future game
outcome can replace either proof.

### The `R1Deps` fields

The right column names contracts to reuse or extend. Some are in progress
in the component worktrees. Naming a target does not claim it has landed
or that it alone proves the field.

| Field | Obligation on a single window | Owner and ingredients |
|---|---|---|
| `model` | Choose a joint domain invariant, the three hardware relations and a common plan. No access to the goal or the bound. | `lift` integration with `nes`. Keep the CPU bus oracle indexed by **granted** cycle. |
| `initial` | Establish the hardware relations before the first RESET cycle. | `nes` power-on, `ports_power_on`, `dma_power_on`, `clock_power_on`, `apu_power_on` and `Cpu::power_on`. The initial RAM and register links follow separately. |
| `writes` | On a window that passes the instruction guard, one cycle applies exactly the granted CPU RAM write, if any. | `nes`, `cpu_write_below_2000`, `ram_unchanged_on_dma_cycle`, `dma_never_halts_on_write` and `cpu_data_view`. CPU pin agreement is required only on accepted instructions. |
| `interim` | Given the RAM after earlier grants, a write before retirement changes only stack RAM, writes outside internal RAM or repeats the same RAM byte. | `cpu`, `trace_instr_bus` and `core_pins`, plus `nes` RAM read fidelity. Include the old-value write of a read-modify-write instruction and interrupt pushes. |
| `decode` | For `Normal k` the opcode decodes to `k`. The guard need not be true. For `Invalid`, no successful decode passing the guard may exist for the chosen memory. | `cpu`, `decode_official` and the actual fetched opcode. |
| `memory` | The instruction oracle gives bytes, with exact RAM and PRG contents. | `nes` and `cart`, `cpu_read_data_claim`, `cpu_read_below_2000`, `nrom_cpu_rom_invariant`, `nrom_16k_mirroring` and `nrom_32k_direct`. |
| `pads` | Supply two bytes. Driven port bits 1–4 vanish, and bit 0 matches when `joy_port_exact` holds. | `nes`, `read_joy_val`, `joy_read_latch_bits`, `ports_read_strobe_reloads`. Open bus bits 5–7 stay free. |
| `bus` | Granted operations equal the CPU trace for this instruction, RESET or interrupt. A stall at Fetch or at interrupt step zero can emit an empty `Idle` trace. | `cpu`, the four results in `GrantedProofs` from `official_with_stalls_eq_exec_instr` through `reset_with_stalls_eq_exec_reset`, with RDY supplied by `nes`, for stalls that leave the registers (`stalls_keep`); for held dummy reads `cpu_rdy_held_live_ok` and `live_run_held_then_granted`. |
| `registers` | The instruction memory also predicts the architectural registers. NMI and IRQ use `rom_ram_mem` for vector reads. RESET yields the registers already in `l_power_on`. | `cpu`, `exec_instr_bus` and `cpu_nmi_bus_eq_exec_nmi`. The move from the per-cycle oracle to `Mem` requires agreement on consumed bytes. |
| `interrupt` | NMI is pending and uninhibited when taken. An IRQ must meet L's I-flag guard. | `cpu`, `finish_decision_spec`, `nmi_edge_deferred_to_next_instr`, `sei_plp_delays_irq_mask` and `irq_hijacked_by_nmi`. The latter two show why the unrestricted claim fails. |
| `ticks` | The number of tick slots equals the number of cycles that changed vblank count, including DMA. | `ppu`, `tick-follows-next-pos`, `ntsc-vbl-to-vbl-normal`, `ntsc-vbl-to-vbl-skip`, `reg-read-keeps-beam` and `reg-write-keeps-beam`. `nes` must bound the duration of a completed window. |
| `sampling` | A Start chosen for L cannot add a charged frame before the physical press. | `nes`, `ports_write` and `ports_tick`. See the delayed latch below. |
| `gap` | The corresponding `until_tick` is zero at every actual tick slot. | `nes` clock and DMA with `ppu` beam spacing. Account for stolen cycles and interrupt entry. |
| `preserves` | Restore the joint domain on retirement. | `nes` and `lift`, NROM invariance, CPU validity and retained PPU and DMA invariants. |
| `nmi` | Restore the relation for the enable, flag, pending edge and inhibit latch. | `ppu` and `cpu`, `tick-nmi-rise-only-at-241-1`, `reg-write-nmi-rise-only-ctrl`, `read-status-clears-nmi`, `nmi_edge_only` and interrupt polling. |
| `ports` | Restore the strobe and shift relation. A held /OE line and a rising /OE edge have different effects. | `nes`, `ports_read_port`, `ports_finish_bus`, `ports_contiguous_read_no_shift`, `ports_read_release_shifts` and `ports_tick`. Include any port traffic during DMA. |
| `dma` | Restore the DMC activity and countdown relation with the beam and outstanding stalls. | `nes`, `dmc_silent_step_preserved`, `dmc_silent_apu_preserved`, `dmc_silent_write_4015_preserved`, OAM and DMC hold results. |

## Delta from `Machine.antt`

1. Replace `prg_ram ≡ []` by a PRG byte invariant. Tie the initial state to
   the actual power-on CPU, PPU, DMA, APU and clock, including PC and
   interrupt latches. Restrict hardware coverage to NTSC. Validate both
   input bytes. The `R1Deps` instance is indexed by the powered-on console.
2. Count vblank **changes**. Absolute `u64` values can wrap during free
   waiting. Neither subtraction nor equality with the final count is sound
   for arbitrary finite histories.
3. Retain `GameBound` and its cost. For frame-end timing use a prefix of L
   before charging the closing tick. Observe the console after that cycle,
   including when it is still executing an instruction. For a general RAM
   test require `StackSafe`. The end condition in [the category
   definition](optimality.md) satisfies this internally.
4. Let the certificate rule out unsupported instructions as well as
   unofficial opcodes. The current check asks for I set, instruction
   bytes in PRG ROM, no BRK and no two writes to `$4016`. This checks code
   placement and status at *every* relevant state, including interrupt
   targets. No observed trace implies those conditions for the game.
5. Handle external strobe timing even on those paths. An ordinary store
   on PUT may not cause a falling edge until the next cycle. A static
   oracle cannot be assumed to reproduce general stateful I/O.

### Delayed latch

The [port specification](../crates/nes/specs/Ports.antt) separates internal
strobe and external OUT0. `R1Step.Covers` defers the pad choice by maintaining
a witness for **each** legal next input at every cycle. At a falling
write on PUT, use the next cycle's pair. For an endpoint, use a released
pair. A tick inside that store must come before the speculative input in L.
No Start can be charged to an earlier closed frame. A read-modify-write
on `$4016` is a different problem. A one-cycle strobe pulse can disappear,
and the A bit observed earlier can be unrelated to the later latched byte.
That instruction needs a checked exclusion or a different L step.

### Why a blanket NROM claim would fail

An NMI can hijack BRK or an IRQ after part of the stack has been written.
SEI and PLP can accept IRQ using the previous I flag. A JSR executing in
the stack page can overwrite its own high operand byte, now accounted
for by `exec_instr`. Repeated IRQ/RTI
pairs also expose the seven cycles absent from `irq_state.until_tick`.
These are constraints on what the abstraction must cover or reject.
See [CPU interrupts](https://www.nesdev.org/wiki/CPU_interrupts),
[controller reads](https://www.nesdev.org/wiki/Controller_reading) and
[DMA](https://www.nesdev.org/wiki/DMA).

## What the composition proves

For **each finite prefix** the proof constructs a path in L. Two prefixes
may have different witnesses. There is no claim of one infinite schedule
of controller samples, or of a lift in the reverse direction. An L path
that looks fast can be spurious and needs console replay.

* [`R1Flight`](../crates/lift/proofs/R1Flight.antt) carries a reachable
  state at the last boundary, the open trace, an exact RAM fold over its
  granted writes, agreement outside the stack, and cost inequalities.
  [`R1Ram`](../crates/lift/proofs/R1Ram.antt) proves the RAM and interrupt
  stack facts. [`R1Actions`](../crates/lift/proofs/R1Actions.antt) constructs
  the events of a completed operation. A failed guard keeps a reachable
  violating prefix with a cost bound. The certificate must exclude it.
* [`R1Clock`](../crates/lift/proofs/R1Clock.antt) counts completed frames,
  billing the closing cycle if either controller has held Start by then.
  Forecasting sets a possible Start bit but never adds to the bill.
  [`R1Price`](../crates/lift/proofs/R1Price.antt) transports the inequalities
  through a whole operation. The L clock on a started path counts its open
  frame, so the fetch observation permits that one extra frame.
* `R1Step.close` keeps the number of ticks in the witness **strictly
  below** the number of frames completed at the observation. If an instruction commits on
  the closing cycle, replay just that instruction from the old L state
  without adding the closing tick. The RAM fold, decode and memory
  agreement are independent of that tick. This need not preserve all
  interrupt or PPU effects and the resulting path can stop here. If a
  partially executed operation or interrupt has changed only the stack,
  use the earlier prefix. A non-stack write must be accounted for even
  on the very last cycle.
* [`R1Bounds`](../crates/lift/proofs/R1Bounds.antt) relates `arrive` to
  `run_nes_end`, proves `StackSafe victory`, and gives the fetch and
  frame-end corollaries. `GameBoundSafe official_only` follows from the
  old `GameBound`. A more restrictive check adds a proof obligation at
  **all** reachable L states strictly below the threshold, including
  paths that never reach the goal.
* `R1Wrap.one` transfers the result to a step with the same core and
  output and the actual vblank increment reduced modulo 2⁶⁴. For a
  per-cycle increment below the modulus, the change bit agrees even
  when the absolute counts diverge. The core still includes the PPU's
  own counters. [`R1Real`](../crates/lift/proofs/R1Real.antt) uses the public postcondition
  to get `Wrapped` on the required cycles, subject to uniqueness of the
  CPU result there.

## Tick spacing and stolen cycles

[`R1Gap`](../crates/lift/proofs/R1Gap.antt) proves the divider identity
for `cycle_clock_run` starting from any legal phase. Count **all** CPU
cycles, including RDY stalls. In an interval containing both marked dots,
`n + 1` is the number of cycles and `n` is the difference of cycle indices.
The first column below uses more than `frame_dots` minus the possible
odd-frame skip. The second uses a conservative inclusive 82,521 PPU
calls from the latest possible high vblank source through the next tick.

| Region in the model | Minimum tick distance | Minimum source distance | Remaining loss allowance |
|---|---:|---:|---:|
| NTSC | 29,780 | 27,506 | 6,992 |
| PAL | 33,247 | 25,787 | 5,273 |
| Dendy | 35,464 | 27,506 | 6,992 |

Only NTSC is in the theorem's power-on domain. These are implications
from dot counts in the current model, not independent validation of PAL
or Dendy hardware. In particular check the Dendy vblank line against
the [cycle reference chart](https://www.nesdev.org/wiki/Cycle_reference_chart)
before extending that domain.

L charges the instruction length and prepays up to 514 stolen cycles on
an OAM write. `Pays` requires elapsed cycles plus the remaining reserve
to fit inside the charged cycles plus the incoming reserve. This telescopes,
so an interval starting inside a transfer needs only one initial allowance.
`source-settles` deducts that 514 and `MIN_TICK_GAP = 20000` to give the
last column. The loss must cover everything outside the counted interval,
including delayed NMI entry and placement of the atomic action. No bound
on that latency has been assumed inside the arithmetic proof.

A physical tick gap alone does **not** prove the countdown. For example,
IRQ entry consumes seven physical cycles but `irq_state` does not reduce
`until_tick`. Repeating IRQ and RTI charges just six cycles per thirteen,
defeating any one-off 514-cycle correction. `irq-loss` checks this arithmetic.
The safety check requires I in every pre-threshold state. The
[CPU polling argument](#from-components-to-execution) accounts for the
delay after instructions that change I.
When DMC is active L disables the countdown. See [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing)
and [DMA](https://www.nesdev.org/wiki/DMA).

### What an actual NTSC frame can cost

The arithmetic above is conditional on dot counts.
[`R1Cadence.step`](../crates/lift/proofs/R1Cadence.antt) instead uses
the postcondition of `Nes::cycle`. It needs the initial NTSC beam
and divider ranges and Reset low. It does not assume any CPU
instruction theorem or particular DMA owner. The proof follows
[the three PPU intervals](../crates/lift/proofs/R1Sweep.antt), the
intervening bus operation, the possible sprite status correction
and both wrapping counters. A CPU cycle consumes three dots, except
that the initial divider phase may give it only two.

[`R1Rates.first`, `counts` and `steady`](../crates/lift/proofs/R1Rates.antt)
apply this to `nes_run_frame_post`. The launch picture can start at
any of the first nine dots of scanline zero. The model's own launches are at 6 to 8:
[three NTSC dot offsets](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment)
behind the six dots of the two cycles in which the CPU comes out of reset
(`clock::RELEASE_LEAD`). This choice is independent of the divider phase and
of which DMA half-cycle comes first. Write `a` for that offset and `b`
for the missing dot on the first CPU cycle, either zero or one.
The first frame takes 27,395 cycles for `a ≤ b`, and one fewer for every three dots (or part of three)
that `a` is past `b`: 27,393 or 27,392 at offsets 6 to 8.
Every subsequent complete frame takes 29,780 or 29,781, including stolen cycles.
A change to rendering can alter the odd-frame skip. A status read
can affect NMI. Neither operation buys an additional dot.

[`R1Length`](../crates/lift/proofs/R1Length.antt) also covers traces
whose pads change on every cycle. Let `n` be the number of cycles,
including both endpoints when an interval is specified by indices.

* Any interval containing two vblank changes has at least 29,781
  cycles. The changes are at least 29,780 cycles apart.
* Between completed frame boundaries, `k` more complete frames
  obey `89341 k − 2 ≤ 3 n ≤ 89342 k + 2`. Only the residual dots
  at the two endpoints cost slack, even over long intervals.
* From power-on to a win at zero-based frame index `k`,
  `82183 + 89341 k ≤ 3 n + a ≤ 82186 + 89342 k`. The launch
  offset enters only once.

Starting at the first **cycle** with Start held is a different
interval. [`R1Elapsed`](../crates/lift/proofs/R1Elapsed.antt)
counts that cycle through the last cycle of the winning frame.
For `d` billed frames the range is
`89341 d ≤ 3 n + 89340` and `3 n ≤ 89342 d + 3`. In particular,
the first billed frame can cost just one cycle. Only the first
inequality can be used with a lower bound in place of an exact
score. This conversion does not change the category's frame clock.

When **both** pads are held constant on each frame, the first charged
cycle is at the start of a frame. The shorter initial frame can still
count. [`R1FrameCost`](../crates/lift/proofs/R1FrameCost.antt) uses the
same endpoint argument across any free title-screen prefix. For either
clock [`R1Rank.offset`](../crates/lift/proofs/R1Rank.antt) gives
`89341 d ≤ 3 n + 7158 + a` and `3 n ≤ 89342 d + 3` on a winning frame movie.
Here `d` counts completed frames and `n` the corresponding cycles.
`compare` separates the intervals for `d` and `d + 1` if `d + a < 82180`,
where `a` is the offset of the longer movie. This recovers `d < 82180`
for dot zero. `whole` and `strict` cover all offsets together using
`7166` and `d < 82172`. So in
this range, fewer charged frames also implies fewer charged cycles
among whole-frame movies. This says nothing about ties in frame count
and gives no license to drop inputs that change within a frame.

## Constructing an instruction oracle

[`R1Read`](../crates/lift/proofs/R1Read.antt) proves the NROM PRG branch of
the cartridge read even with PRG RAM present. Its `oracle` selects the
mirrored RAM and ROM bytes, sanitizes both joypad values, and masks
other values to bytes. `agrees` constructs `MemAgrees` from valid ROM
and RAM without any assumption about discarded reads. For a PRG PC
and a check independent of the memory argument, `from-rom` and `to-rom`
reduce `SafeAt` to a single ROM decode and check. They construct a
valid witness in the reverse direction to prevent vacuous safety.

The CPU and memory contracts meet in
[`R1Bridge.instruction`](../crates/lift/proofs/R1Bridge.antt). Given one
`Instruction` and the same plan for tick order and pad selection, it proves
five fields of `Effect` together. In particular the memory used for the
register result is exactly the one used for the bus trace.

1. [`R1View.view`](../crates/lift/proofs/R1View.antt) specializes
   `cpu_data_view` on a granted CPU read. The prior state supplies the
   addressed RAM byte and, for a used controller read, the low bit when
   exact. That a byte read in PRG is the image's is a premise, which
   `R1Loaded` proves below. The weaker `bus_access_data_claim` permits write
   data in place of a read. No value is required from a discarded I/O
   access. The byte itself must fit in eight bits.
2. [`R1Samples.construct`](../crates/lift/proofs/R1Samples.antt) turns
   granted reads into a single total memory. The code bytes are in PRG
   at PCs through `$FFFD`. Stack and zero-page pointer reads are internal.
   A remaining data read uses its own grant, including the extra grant
   on page crossing or RMW. Indirect JMP can read **two** volatile bytes.
   Its two pointer addresses are proved distinct even across page wrap.
   JSR's high operand is read after the pushes and still lies in PRG.
3. [`R1Bus.both`](../crates/lift/proofs/R1Bus.antt) proves equality of
   access lists, registers and grant counts for all 20 addressing modes
   under these consumed-byte equalities. This retains dummy accesses and
   doesn't assume their values are repeatable. The interrupt lemmas use
   the actual vector reads. Interrupt classification and CPU execution
   on the granted cycles still have to agree with those traces.

[`R1Responses.locate`](../crates/lift/proofs/R1Responses.antt)
indexes actual `nes_cycle_body` results by grants. The index advances
on dummy reads and writes. A stall consumes an index only where it moves a
dummy read, which then has none left at its grant.
[`R1Reply.returned`](../crates/lift/proofs/R1Reply.antt) obtains the
read view of that byte after the late sprite-status refresh. For a read
at `$8000` or above `R1Reply.loaded` says that it is the byte the
cartridge gives, whatever the board.
[`R1Loaded.sources`](../crates/lift/proofs/R1Loaded.antt) recovers the
RAM before each access from the path, the address and the sequence of
prior writes. It uses the ROM placement of the instruction to show
that a RAM read cannot follow a write within the instruction. Nor does
any read follow a store at `$8000` or above
([`R1Calm`](../crates/lift/proofs/R1Calm.antt)): at each fetch the
cartridge still reads as the image, which is what
[`Flat`](../crates/lift/specs/Flat.antt) says.
[`R1Reads`](../crates/lift/proofs/R1Reads.antt) lists what the chain
needs of a cartridge for that, and NROM is its first instance.
There [`R1Image`](../crates/lift/proofs/R1Image.antt) follows PRG ROM through
PPU accesses, CPU writes and mapper clocks. It keeps the board and PRG
bytes even when CHR RAM and VRAM change.
[`R1ImageCycle.at-bus`](../crates/lift/proofs/R1ImageCycle.antt)
carries the result across all the cycles up to the chosen access.
[`R1Rom`](../crates/lift/proofs/R1Rom.antt) establishes the image at
power-on and keeps it in the domain at successive boundaries. The
controller proof below supplies the two conditional low-bit equalities.
[`R1Safety`](../crates/lift/proofs/R1Safety.antt) handles the actual
read-dependent safety predicate. Both operands of absolute,X lie in
PRG, so a single decode and safety check on the ROM is sufficient.
The converse uses a concrete memory witness with legal controller
bits. [`R1Filter`](../crates/lift/proofs/R1Filter.antt) turns a failed
check into `Invalid` before consulting the CPU case, including at RESET.
[`R1Opcode`](../crates/lift/proofs/R1Opcode.antt) recovers the official
opcode at a **granted** Fetch. A byte supplied by DMA on a held Fetch
can be unrelated to the opcode. The grant condition is essential.

[`R1Writes`](../crates/lift/proofs/R1Writes.antt) reduces the RAM field
to the CPU read/write operation under the actual owner plus conservation
of RAM through the rest of the cycle. It proves the byte invariant through
arbitrary `apply_ram_writes` traces. In particular an assertion that
`ram_cycle_frame` holds cannot justify the result alone. That assertion
allows a write to an unrelated address and allows all writes to be omitted.

## Local timing interface for the console

[`R1Timing.fields`](../crates/lift/proofs/R1Timing.antt) proves `gap` and
`dma` for a model installing `R1Timing.timer credit`, given `Target` and
the granted trace. It also supplies the initial timer proof. There is
no need to assume a bound on the number of uncounted waits over a run.

* [`R1Beam`](../crates/lift/proofs/R1Beam.antt) uses the current NTSC
  `dots_to_vblank` and subtracts one if it exceeds 82,182. This reserves
  a possible odd-frame skip in the part of a frame that can still cross
  the pre-render line. With this adjusted distance `left`, the proved
  span inequality is `left(before) + 89341 × ticks ≤ dots + left(after)`.
  It adds across arbitrary sequences of ordinary steps, the skip at
  `(261,339)`, vblank steps and register accesses preserving the beam.
  The step disjunction must hold pointwise on reachable PPU states.
  An unrestricted `PpuTickStepHyp` over all logical records is too strong.
  For example, line 300 on NTSC is out of range, so the natural-number
  subtraction in `dots_to_vblank` saturates at both dots 0 and 1.
* [`R1Dots`](../crates/lift/proofs/R1Dots.antt) composes this with the
  PPU's wrapping increment, the divider and the console's modular
  subtraction. Supply one `Dots` fact per cycle and the hook's actual
  vblank delta. An NTSC cycle starting at positive `ppu_wait` has at
  most three PPU calls, so it cannot collapse multiple ticks into one.
* [`R1Timer`](../crates/lift/proofs/R1Timer.antt) uses
  `dist = floor(left / 3) + 1`, counting the cycle containing the tick.
  At a boundary either the timer is zero or
  `until_tick + credit + 8 ≤ dist`. In particular an active DMC flag
  forces zero, and the flag is proved sticky. The trace fold charges
  its length plus 514 once if there is any OAM write. If the old timer
  is positive, a window without a tick or NMI and with DMC still silent
  must pay its elapsed time and new reserve from that charge and the
  old reserve. RESET starts at zero and needs no such payment.
* A sufficient condition for the NMI countdown is a margin of
  61,563 adjusted PPU dots at the end of entry. One way to get this
  margin is a high source at most 6,986 CPU cycles earlier, using a
  local NTSC distance of at least 27,508 at that source minus 20,000,
  514 and 8. This distance estimate differs from the two-endpoint
  divider estimate in the table. The proof below establishes the
  margin directly, without assuming a global latency limit on NMI.

## Connecting the component proofs

[`R1Assemble.assemble`](../crates/lift/proofs/R1Assemble.antt) constructs
all seventeen fields together. A `Device` supplies the remaining local
facts, using the same lookup from cycle history to proposed action for
all of them. Its `bound` theorem composes this adapter through
`wrapped-victory`. This first interface separates the roles. The
concrete adapter below discharges several of the fields together.

| Input to `Device` | Local statement |
|---|---|
| `a` | Choose a joint domain, the common plan and the PPU bus hooks. The adapter installs the concrete signal, serial, OAM reserve and timer relations. |
| `start`, `stable` | Establish the domain at power-on and preserve it on every completed action. This includes the silent-DMC implication and the RESET conditions. |
| `access` | Exhibit the actual pre-bus RAM and `OnBus` using the current owner and pins while the plan is accepted. A CPU read or write and a DMA cycle have different cases. |
| `prefix` | A grant before retirement changes only the stack page or writes the old value back to internal RAM. Reads impose no condition. |
| `cpu` | Classify the current block as in [`R1Record.Case`](../crates/lift/proofs/R1Record.antt). For a normal instruction, supply the CPU bus result and read sources. For RESET or interrupt entry, identify the vector actually fetched. For `Invalid`, give a failing decode or check on a sanitized memory. |
| `lines` | Give the chronological signal events and poll described below, or the service-entry facts. |
| `port`, `sample` | Match the serial operations and select the controller pair used for this action. |
| `timing` | Supply the one-cycle observations and slot, entry and silence conditions in [`R1Channel.Chip`](../crates/lift/proofs/R1Channel.antt). `measured` derives the duration budget from these and the CPU trace. [`R1Window.tick-fields`](../crates/lift/proofs/R1Window.antt) sums the per-cycle inequalities, proves at most one tick for a window of at most 29,780 cycles, and shares that result with the timer proof. |

[`R1Transient.interim-on`](../crates/lift/proofs/R1Transient.antt)
derives the interim RAM condition from a strict prefix of a static-memory trace and the RAM equality
already carried by the cycle induction. It checks all addressing modes,
both interrupt traces and RESET. A non-final RMW write is an echo even
at a mirror. A stack push can change only the physical stack page.
A completed instruction can write arbitrary internal RAM.

Two details matter for instantiation.

* `Open` by itself permits a continuation after an unsupported fetch.
  [`R1ExactPins`](../crates/lift/proofs/R1ExactPins.antt) uses
  `cpu_pins_exact` to recover even unofficial write data. It also
  handles the pushed values that appear on the data pins during the
  suppressed writes of RESET. A read needs no equality of write data.
  The simulation still requires a safety failure in the preceding L
  state to reject an instruction. Exact pins alone do not establish
  its architectural effects.
* A program executing JSR at `$0980` with S equal to `$82` can overwrite
  its own high operand via the mirror at `$0182`. A flat memory updated
  at `$0182` misses that alias. `official_only` is an interface comparison
  with the old theorem. It cannot justify the required executable
  refinement for all official programs.

## Controller and interrupt observations

[`R1Ports`](../crates/lift/proofs/R1Ports.antt) relates the controller
state through the release of the current output-enable lines. At low
strobe the resulting shift bytes must agree. At high strobe a new latch
will replace them. [`R1Latch`](../crates/lift/proofs/R1Latch.antt)
handles falling strobe on either parity.
[`R1Wire`](../crates/lift/proofs/R1Wire.antt) follows the actual held
masks through a series of grants, possibly ending in a strobe write.
[`R1Serial.ports`](../crates/lift/proofs/R1Serial.antt) uses a neutral
first fetch to settle the prior mask or delayed latch. For silent DMC
it requires this sequence, or only neutral cycles for an idle block,
RESET or interrupt. In particular an OAM page of `$40` needs the
console's address-conflict rule as well as an account of the stalled
CPU address. See [DMA](https://www.nesdev.org/wiki/DMA).

[`R1PortBit`](../crates/lift/proofs/R1PortBit.antt) isolates what
a consumed read needs. While strobe is high the A bit may come from
that cycle. At low strobe, prove the addressed port hasn't been released
earlier in this operation. Release of the other port is allowed.
[`R1Coverage`](../crates/lift/proofs/R1Coverage.antt) checks where
a read consumed by the CPU can occur in each mode. A preceding
controller read can be contiguous with it, including the dummy read
of a non-crossing indexed operation. The only relevant earlier read
is then the one still holding the line. A later read of that same
port or a strobe write is excluded. [`R1ReadSlot`](../crates/lift/proofs/R1ReadSlot.antt)
and [`R1PortRead`](../crates/lift/proofs/R1PortRead.antt) apply the
physical shift rule to that prefix. [`R1Recent`](../crates/lift/proofs/R1Recent.antt)
finds the corresponding sample on a high strobe.
[`R1Buttons.buttons`](../crates/lift/proofs/R1Buttons.antt) discharges
the two bit conditions for the CPU read oracle. When L allows arbitrary
reads after DMC activation it imposes no exact bit condition.
[`R1SampleCost.sampling`](../crates/lift/proofs/R1SampleCost.antt)
proves the cost condition for a choice without Start, a current sample
whose late tick is on that same cycle, or a forecast with no late tick.
[`R1PadChoice.select`](../crates/lift/proofs/R1PadChoice.antt)
uses the last granted read of each pad for A, unless the final grant is
a strobe write and the trace contains no status read. Then it uses
the full current or following pair according to APU parity.
[`R1Separate`](../crates/lift/proofs/R1Separate.antt) checks all
addressing modes, including page-crossing dummy reads, to show that
a status read and a control or strobe write cannot both occur on the
admitted instruction trace. [`R1Slots.mark`](../crates/lift/proofs/R1Slots.antt)
puts a tick after a status-reading instruction and before an ordinary
instruction otherwise. No frame-long stability of either pad is assumed.

[`R1Edges`](../crates/lift/proofs/R1Edges.antt) includes an unsampled
PPU edge, a pending or selected CPU interrupt and the transfer to step
zero of NMI entry in the physical obligation to serve. The relation
allows an ignored enable during PPU warmup. When only L is enabled,
a high hardware flag requires a pending possibility in L. Serving a
real NMI requires agreement about that enable. For a control write
ignored at warmup, the chronological proof must in particular exclude
an outstanding hardware edge.
[`R1Lines`](../crates/lift/proofs/R1Lines.antt) checks the Boolean
form of this relation and its power-on case.

[`R1Order`](../crates/lift/proofs/R1Order.antt) proves two ways to
move a tick to a boundary. Move it earlier across a prefix with no
status reads, or later across a suffix with no control writes.
[`R1Poll`](../crates/lift/proofs/R1Poll.antt) shows why a pending
decision before the final grant rules out L's last-write inhibit.
[`R1Nmi.fields`](../crates/lift/proofs/R1Nmi.antt) uses these results
to prove permission to take an interrupt and restoration of the line
relation. [`R1Platform.history`](../crates/lift/proofs/R1Platform.antt)
assembles the order of PPU events and CPU decisions from individual
samples and the last CPU decision. Read suppression at the vblank
boundary cannot be inferred from the tick count alone.

## Component contracts for the duration bound

[`R1Record.Case`](../crates/lift/proofs/R1Record.antt) uses the CPU
oracle results `exec_instr_bus`, `exec_reset_bus`, `exec_nmi_bus` and
`exec_irq_bus`. The CPU proofs in `GrantedProofs` supply their
counterparts on lists of granted cycles. To apply them to a real window
one must still identify that list and the read bytes, show its initial
core, and show when the operation finishes. A pending interrupt or
sampling delay can matter even when an architectural register does not
change.

[`R1DotStep`](../crates/lift/proofs/R1DotStep.antt) consumes the public
`ppu_tick_step` postcondition. Each dot on NTSC gives a beam step and
the corresponding modular counter update. `Calls` allows intervening
register accesses that preserve the beam and vblank count.
[`R1Span`](../crates/lift/proofs/R1Span.antt) counts the actual
`run_ppu_loop_spec` calls. [`R1Sweep`](../crates/lift/proofs/R1Sweep.antt)
joins the three slices through the bus access and status refresh.
[`R1Divider`](../crates/lift/proofs/R1Divider.antt) derives the next
positive divider phase, call count and modular delta for `R1Dots.beat`,
including a skipped dot. The pointwise PPU contracts need only apply
to valid scanlines and dots. Their range is carried through the loops.
[`R1Reg.rules`](../crates/lift/proofs/R1Reg.antt) supplies those contracts
from the PPU's exported proofs.

[`R1Oam`](../crates/lift/proofs/R1Oam.antt) gives an explicit reserve.
With the DMC scheduler silent, an outstanding OAM request starts with
514 units. While active let `n = 256 − oam_offset`. A GET has `2n`
units, a PUT with the byte in hand has `2n − 1`, and a PUT still needing
the byte has `2n + 1`. Completion clears the reserve. `progress` checks
the arbitration step, parity flip and OAM read latch. A CPU grant
retains the reserve before its write. Each stolen cycle spends at least
one unit. An alignment that needs one fewer cycle can discard a unit.

[`R1GrantShape`](../crates/lift/proofs/R1GrantShape.antt) proves at most
eight grants in the selected trace. After any write to `$4014` only
writes remain. A read-modify-write can replace the request with another
write, but cannot service a transfer in between. This last fact needs
RDY to hold a read across stalls. [`R1Charges`](../crates/lift/proofs/R1Charges.antt)
names that requirement `Block` and proves two inequalities, where `n` is
the physical duration, `g` the number of CPU grants, and `x,z` the old
and new reserve.

```text
n ≤ g + x
n + z ≤ g + x + (514 if the trace writes $4014, else 0)
```

[`R1Arbitration.path`](../crates/lift/proofs/R1Arbitration.antt)
builds this trace by induction on an open operation and its final cycle.
Each stall must preserve whether the CPU is at a boundary and must leave
a read on the pins. An instruction starting with a pending OAM transfer
thus takes at most 522 cycles while the DMC scheduler stays silent.
[`R1Prepay.budget`](../crates/lift/proofs/R1Prepay.antt) uses these
inequalities to build `Budget`. Its `TimerReady`
requires `until_tick = 0` on RESET and on uncharged IRQ entry. An
adapter excluding IRQ entry can discharge the latter by contradiction.

### Active sample DMA

The other branch needs a bound even if the DMC and OAM requests overlap.
[`R1Channel.timing`](../crates/lift/proofs/R1Channel.antt) proves it
without assuming a sample rate, a minimum request interval, or a bound
on the number of requests. The calculation uses two facts.

* Without OAM service the phase of a DMC transfer has at most four
  steps left. Charge four more units if the output shifter could roll
  over before it finishes. An immediate replacement request requires
  a rollover to eight bits. [`R1Dmc`](../crates/lift/proofs/R1Dmc.antt)
  checks the shifter, timer and byte supply. [`R1Reload`](../crates/lift/proofs/R1Reload.antt)
  checks the effects of reload, abort and empty-buffer scheduling.
* During OAM service use three units per remaining OAM cycle, eight
  units for a possible DMC suffix and up to four units for a stolen
  GET. A DMC read can delay OAM by one cycle. The four-unit allowance
  pays for that increase and the current cycle. The preceding stages
  accumulate the allowance while continuing OAM service.

[`R1Trigger`](../crates/lift/proofs/R1Trigger.antt),
[`R1Contention`](../crates/lift/proofs/R1Contention.antt) and
[`R1Arbiter`](../crates/lift/proofs/R1Arbiter.antt) apply the argument
to the seven phases of `dma_step`. The potential is at most 1,558 and
each stall spends at least one. Even allowing a complete refill on
every grant, [`R1Stalls.duration`](../crates/lift/proofs/R1Stalls.antt)
gives `1,558 + 8 × (1,558 + 1) = 14,030` CPU cycles, less than the
NTSC frame gap. This is a conservative proof bound on the model.

[`R1Latency.span`](../crates/lift/proofs/R1Latency.antt) gives the
stronger bound used at interrupt entry. While OAM has work left, a
grant cannot refill the entire rank unless it triggers another transfer.
The first `$4014` write begins a suffix of consecutive writes. No
stalls can interrupt that suffix, even for the two writes of an RMW.
Each earlier grant needs at most 16 extra units. With the grant itself this costs at most `8 × 17`
beyond the initial rank. A completed window therefore lasts at most
1,694 cycles. A window without grants subtracts its entire length from
the rank. Repeated stalls cannot each start a new 1,694-cycle wait.

[`R1Age`](../crates/lift/proofs/R1Age.antt) maintains a quantitative
invariant when an NMI is owed. There must be at least three dots per
unit of outstanding DMA rank and 72,000 more dots before the next
tick, or 66,000 more if service has been selected. A tick or a vblank
flag exposed to interrupts refreshes the bound using the beam position.
With neither,
[`R1AgePoll`](../crates/lift/proofs/R1AgePoll.antt) needs a local CPU
fact. If an ordinary instruction starts and ends with an edge owed,
it must advance from no selection to selection. Idle cycles preserve
the decision while spending the DMA rank. At NMI entry the inequality
leaves at least `66000 − 3 × 136 = 65592` dots after the operation.
No tick can occur during that entry and the 61,563-dot condition
follows. The proof places no bound on the duration of the handler.

[`R1Hook`](../crates/lift/proofs/R1Hook.antt) projects the actual
`nes_cycle_body` calls, including the OAM offset, transfer and parity
equations. On stalls [`R1Ready`](../crates/lift/proofs/R1Ready.antt)
uses `cpu_clock_rdy_refines` and the pinned read to say what is left of the
CPU core: the same one, or `hold_core` of it after a held dummy read. [`R1After`](../crates/lift/proofs/R1After.antt) and
[`R1Tail`](../crates/lift/proofs/R1Tail.antt) account for the APU
timer and the actual request scheduling. [`R1NoLoad`](../crates/lift/proofs/R1NoLoad.antt)
restores the physical silence invariant if the updated DMC bit is
clear. For the stronger interior property, [`R1Echo`](../crates/lift/proofs/R1Echo.antt)
needs evidence that any earlier write to `$4015` was the echoed
status read of an RMW. [`R1Half`](../crates/lift/proofs/R1Half.antt)
builds that evidence and the RAM observation from the same strict
prefix condition. It locates the earlier granted read of that address,
with any intervening stalls. [`R1EchoShape`](../crates/lift/proofs/R1EchoShape.antt)
checks the possible shapes of the complete oracle trace in each mode.
The echoed status read cannot set bit 4 while silent. A final grant
may still enable DMC.

## From a lower bound to exact optimality

[`R1Movie`](../crates/lift/proofs/R1Movie.antt) proves the inclusive
clock on a wrapped trace. A prefix without Start costs zero. Otherwise
`Begins` records the first cycle with Start held on either port, using
the number of ticks **before** that cycle as the start frame. If the
price is positive, it equals the index of the last completed frame
minus the start index plus one. This includes Start on the very cycle
that ends a frame. [`R1First`](../crates/lift/proofs/R1First.antt)
trims a successful replay to its earliest victorious frame end without
increasing that price.

[`R1Optimal.optimal`](../crates/lift/proofs/R1Optimal.antt) takes a
family of starting configurations, a `Device` and a launch proof for
each, one `GameBoundSafe` certificate at price `d`, and a single
physical winning replay of price at most `d`. It concludes `Exact`.
Every winning replay in that family costs at least `d`, and one reaches
its first victory at exactly `d`. A replay with no Start is included,
even for `d = 0`. The no-earlier-victory assertion is transferred to
the specification so it cannot depend on a particular choice of the
wrapped counters.

[`R1Power`](../crates/lift/proofs/R1Power.antt) constructs one such
family for a fixed parsed NTSC NROM image. It permits PRG RAM and
keeps CPU RAM filled with zero. `Choice` includes the power-on record,
the initial DMA parity and both bus bytes. `admitted` proves the
launch predicate for this mathematical constructor.
[`R1Startup.ready`](../crates/lift/proofs/R1Startup.antt) obtains it
from the `Nes::power_on` success contract given the settings, the
full CPU reset state, the board and ROM identity, and cartridge byte
ranges. [`R1Cartridge.launch`](../crates/lift/proofs/R1Cartridge.antt)
derives the cartridge facts from a zero-filled mapper-zero construction
with the optional trainer copied into PRG RAM. Its lengths are arbitrary.
[`R1Parsed`](../crates/lift/proofs/R1Parsed.antt) starts one step
earlier at the [image parser](../crates/cart/src/ines.rt).
Given an actual list of bytes and a successful parse, `Layout`
identifies the exact PRG, CHR and optional trainer slices. In
particular the PRG starts after the 16-byte header and any trainer.
`admitted` obtains the nonempty PRG and all three byte bounds from
the image, leaving the NTSC region and power settings explicit.

[`R1Console.launch`](../crates/lift/proofs/R1Console.antt) joins
`ok_state` and `devices` from a successful `Nes::power_on` to the
parser result. It needs ordinary mapper zero, NTSC and zero-filled
internal RAM. The loader excludes a parsed PRG length of 49,152
bytes because [NROM-368](https://www.nesdev.org/wiki/NROM-368)
uses a different address map under mapper zero. Header, trainer and
CHR bytes do not contribute to this length. The witness checker
enforces this restriction before power-on.

Alignment and both unstable instruction constants can be any
byte. [`R1Loader`](../crates/lift/proofs/R1Loader.antt) uses the
actual cartridge constructor. The configured CPU equality covers the
sequencer and latches as well as the processor status flags.

### Initial audio state

The console bound needs only two facts about the initial APU.
The DMC has zero bytes remaining and an empty sample buffer.
The initial DMA state supplies the other four facts in `DmcSilent`.
The proof applies to different states of the other audio units,
including changes caused by a different first CPU/APU phase.
This generalization concerns the lower bound. A replay still runs
from the actual state produced by its chosen constructor.

### Varying the initial PPU state

The lower bound quantifies over all four choices of the initial
vblank and sprite-overflow bits. Independently, any byte values
can be present in the 2 KiB of internal nametable RAM (CIRAM), the
256 bytes of primary sprite memory (OAM) and the 32 bytes of palette
memory. The power-on copies of OAM and the palette match the initial
contents. The bound holds even with a full byte per palette entry.
[`R1Power.choose`](../crates/lift/proofs/R1Power.antt) makes these
choices on top of any allowed launch. It preserves the zero fill of
**CPU** RAM. The two bus bytes and initial CPU/APU parity were already
free. [`R1Choices.span`](../crates/lift/proofs/R1Choices.antt) puts the
winning movie and all these alternatives on the same parsed cartridge.
It identifies one concrete launch for the replay, with the constructor's
clear flags and zeroed memories. Every winning alternative must
cost at least as many frames as the certificate requires.

A program can finish its first wait on `$2002` a frame earlier with
the flag set. Two runs from different initial flags need not agree
on any input schedule. L already allows an arbitrary byte at a PPU
register read, including `$2002`, `$2004` and `$2007`. The subtle case is the
NMI edge that might be created by writing `$2000` while vblank is high.

[`R1InitialFlag.signal`](../crates/lift/proofs/R1InitialFlag.antt)
tracks which high vblank flags L must cover. During
[PPU warm-up](https://www.nesdev.org/wiki/PPU_power_up_state),
before the tick at line 241 dot 1, a disabled interrupt source
cannot be enabled by writing `$2000`. Only in that case can a high
flag be omitted from this part of the simulation. The CPU continues
to read the actual PPU. A high NMI output always requires the exposed
flag. Neither a register operation nor a dot without a tick can
introduce it. In particular [`tick_warming_before_vblank`](../crates/ppu/specs/Facts.antt)
covers even the last dot of every earlier scanline. If the raw
flag is still high at the tick, L can now account for it. This
argument survives counter wrap and does not fix the exact end of
warm-up on hardware.

[The launch test](../tests/test_nes.py) reads both status flags
twice before the first tick, then reads the first nametable byte
through the buffered data port. It also checks OAM and the six
palette bits during forced blanking. Both parities, all four flag
settings and two choices for each of the three memories give
64 launches. [The timing test](../tests/test_timing.py)
checks the first 242 scanlines, including the transition into
vblank and a control run with warm-up disabled. These are tests
of the emulator. The theorem relies on its register and tick
contracts. It leaves other PPU fields, including the read buffer,
beam position and warm-up options, at their constructor values.

## What still has to hold on the console

The high-level entry point is
[`R1Conclusion.checked`](../crates/lift/proofs/R1Conclusion.antt).
Take a nonempty program, an actual typed certificate `c`, the bound
`d` returned by [`check_certificate`](../crates/lift/src/cert.rt)
and a console satisfying `IsNromPowerOn'`. Three conditions matter.

1. [`Clause`](../crates/lift/proofs/R1Goals.antt) is the first
   conjunct of that checker's success guarantee. It fixes the PRG, goal,
   clock and bound. It does not require a separate claim of DMC silence.
   `R1Conclusion.accepted` derives it from `CertAccepted` too. A success
   message from a file reader needs its own link from the bytes to this
   **same** certificate. A bound for unspecified goals would be useless.
   [`R1Post.Check`](../crates/lift/proofs/R1Post.antt) spells out the
   entire postcondition of the typed checker, including its conditional
   DMC claim. `Accepted` requires that postcondition at `Ok d`, checks
   the clock against the requested one and applies the goal test below.
2. [`covers`](../crates/lift/proofs/R1GoalCover.antt) checks that victory
   implies every masked comparison in `c.goals`. The checked goal may be
   easier to meet. A stricter goal could miss the fastest win. For other
   games [`R1Checked.console`](../crates/lift/proofs/R1Checked.antt)
   handles a list of comparisons on CPU RAM outside the stack. This
   limitation is needed for observations in the middle of an instruction.
3. [`Chips`](../crates/lift/proofs/R1Components.antt) is one record of
   hardware properties shared by **all** programs and launch choices.
   [`R1Console.hardware`](../crates/lift/proofs/R1Console.antt)
   supplies the record. `R1Console.lower` therefore takes only the
   program, clock choice, threshold and a typed acceptance proof.
   Its conclusion quantifies over admissible consoles and calls.
   `R1Console.exact` additionally asks for a positive threshold and an
   attaining host replay whose final frame passes the fetch checks.

The price of a victory is measured on the cycle that closes its frame.
[`R1PriceAt`](../crates/lift/proofs/R1PriceAt.antt) uses the strict
inequality in `CloseProjection`. L may need the final instruction's RAM
write but need never include the tick closing that frame.

| Clock in the certificate | Price used in `Bound` | Completed-frame consequence of threshold `d` |
|---|---|---|
| `wait_for_start = false` | Number of vblank changes **before** the closing cycle, the zero-based frame index | At least `d + 1` completed frames from power-on. A threshold of 26 would exclude victories at indices 0 through 25. |
| `wait_for_start = true` | Number of frames from first Start through victory, inclusive. Zero if Start has never been held. | At least `d` billed frames. Start on the last cycle counts. There is no extra frame. |

The example illustrates the implication. Instantiating it for the game
still requires all three conditions. [`R1Minimum.optimal`](../crates/lift/proofs/R1Minimum.antt)
and `R1Conclusion.exact` combine the matching lower bound with one
winning trace of price at most `d`. They give a prefix of that very
trace whose **first** victory has price `d`, and a universal lower bound
for every winning trace over the specified launch family. A witness must
supply actual console step postconditions. A trace satisfying a loose
specification alone could give a spurious upper bound.

### Component obligations

| Field | Meaning |
|---|---|
| `law` | The CPU function follows `live_step_official` when Reset is low and the previous reset bit is clear. A low Reset leaves that bit clear. |
| `unique` | The public CPU postcondition selects that function under [`R1Admit.Safe`](../crates/lift/proofs/R1Admit.antt). Only a **granted** Fetch must decode. |
| `phase`, `tags` | An Exec clock either stays in Exec or returns to Fetch, preserving the recorded addressing mode and operation. |
| `library` | The CPU oracle runs yield [`courses`](../crates/lift/proofs/R1Course.antt) from the real boundary core. [RESET and NMI](../crates/lift/proofs/R1Vectors.antt) take seven grants. [`R1Canonical`](../crates/lift/proofs/R1Canonical.antt) and [`R1Rebase`](../crates/lift/proofs/R1Rebase.antt) reduce ordinary instructions to the CPU oracle theorem, absence of an early Fetch, and one-step congruence for stale sequencer fields. |

[`R1Cpu`](../crates/lift/proofs/R1Cpu.antt) supplies the CPU laws using
[`ClockFn`](../crates/cpu/specs/ClockFn.antt), the mode and operation
lemmas and [`BoundaryFacts`](../crates/cpu/specs/BoundaryFacts.antt).
The two range arguments required by [`R1Widths`](../crates/lift/proofs/R1Widths.antt)
come from [`R1CoreRange`](../crates/lift/proofs/R1CoreRange.antt) and
[`R1BusRange`](../crates/lift/proofs/R1BusRange.antt). This matters
because the mathematical specification uses unbounded naturals.

[`R1Ppu.warm`](../crates/lift/proofs/R1Ppu.antt) now supplies the
warm-up facts directly from the PPU crate. A dot cannot start warm-up,
and register reads and writes preserve its status.

### From components to execution

[`R1Following.walk`](../crates/lift/proofs/R1Following.antt) follows
a CPU oracle through the actual grants. A held read may sample the
lines but consumes no oracle slot, unless it is a dummy read that the hold moves. At each grant before the last,
[`R1Shadow`](../crates/lift/proofs/R1Shadow.antt) obtains equality of
the entire CPU core. At retirement a poll can dispatch straight into
an interrupt. The proof compares the boundary bit and the architectural
registers there. [`R1Witness`](../crates/lift/proofs/R1Witness.antt)
handles both strict prefixes and retirement. DMA need never release the
CPU for this argument to apply to a finite movie.

[`R1IGuard`](../crates/lift/proofs/R1IGuard.antt) handles the delayed
poll of the I flag. An admitted Fetch has I set. In modes that can
change P on the last clock, the earlier clocks leave P alone. In modes
that can update it earlier, the last clock leaves P alone. In particular
RTI can poll with the restored I clear. A resulting IRQ then still has
I clear at the next boundary, which the certificate's safety test must
exclude if the bound has yet to be reached. A taken branch can reuse
the decision made at step one. This is why checking just the output P
or just the final IRQ line would be insufficient.

[`R1Unified.inputs`](../crates/lift/proofs/R1Unified.antt) supplies
the following lower-level interface from these arguments. The older
[`R1Real.real`](../crates/lift/proofs/R1Real.antt) uses that interface
directly. Its conclusion
[`BoundOnCalls`](../crates/lift/proofs/R1Sublevel.antt) quantifies over
traces of the public `nes_cycle_post` relation. Each input is a pair
of legal controller bytes with reset released. It tests the goal on
every final cycle that changes the vblank count. The two settings of
`wait` select power-on time or inclusive Start time. A goal must be
unchanged by writes confined to stack RAM.

The trace carries no assumption about a future win or the instructions
that a run will execute. [`R1Sublevel`](../crates/lift/proofs/R1Sublevel.antt)
first supposes a cheaper win. Every prefix through its last input is then
still below the threshold, even if Start first occurs on the winning
cycle. The certificate supplies the safety check at each aligned state.
This makes it possible to apply the CPU contract **only at safe windows**.
The modulus in the counter update does not change which input was the
last of a frame.

[`R1Real.agreed`](../crates/lift/proofs/R1Real.antt) uses the pointwise
console postcondition to recover the CPU pins, write flag and clock
argument. Absolute counters cannot steer those arguments. The extra
condition `Unique` says that `CpuClockOf` selects the result of the
specified clock on such calls. [`R1Admit.unique`](../crates/lift/proofs/R1Admit.antt)
reduces this to a CPU function law on active official opcodes and a
CPU phase invariant. The byte during a stalled fetch can be arbitrary.
On a grant [`R1Opcode`](../crates/lift/proofs/R1Opcode.antt) obtains the
opcode from the checked address and the real PRG. A conditional CPU
postcondition by itself does not imply uniqueness.

[`R1Platform.Inputs`](../crates/lift/proofs/R1Platform.antt) describes the
local properties needed at this lower level. `well` is a predicate on the hardware
alone. It must hold at power-on and at the next boundary. The adapter
installs the extra RESET restrictions and checks the phase, DMA, beam
and line relations separately. The local obligations are as follows.

* `Signals` supplies an official execution phase, byte ranges and the
  RDY response on held reads. [`R1Arguments`](../crates/lift/proofs/R1Arguments.antt)
  recovers the CPU call on each cycle. [`R1Drives`](../crates/lift/proofs/R1Drives.antt)
  shows that a granted write drives its own value, so an oracle
  returning the bus value on that slot agrees with the CPU.
* `Running` supplies the trace and final registers at a retiring
  grant. `Interior` deals separately with the effects already visible
  before retirement. [`R1Forward`](../crates/lift/proofs/R1Forward.antt)
  gives the ordered calls with no earlier retirement.
  [`R1Prefix`](../crates/lift/proofs/R1Prefix.antt) derives the interior
  requirement when every open trace is a strict prefix of its oracle
  trace. A result only about completed operations would miss a goal
  reached mid-instruction.
* `Samples` rules out a pending edge during warmup and identifies
  what the CPU samples. [`R1LineCycle`](../crates/lift/proofs/R1LineCycle.antt)
  and [`R1Chrono`](../crates/lift/proofs/R1Chrono.antt) put the physical
  line changes, controller and status accesses and CPU samples in
  chronological order. `CpuEnd` and `Poll` cover the last decision,
  service and the progress of an earlier pending interrupt. A grant
  must not return the CPU to RESET.

An accepted certificate for L becomes a bound on console calls only
after the corresponding launch and component obligations are met.

## A 32 KB image on an MMC1

**Limit.** This holds only for 32 KB images that never write to the
mapper. A real MMC1 game writes to it to choose its banks and its
mirroring, so nothing here is a bound for such a game. The premise that
says so, `NoRomStore`, is not decided by any program yet: it has to be
proved for each image.

[`Mmc1Bound.lower`](../crates/lift/proofs/Mmc1Bound.antt) carries a
certificate for the flat 32 KB over to a console with an
[MMC1](https://www.nesdev.org/wiki/MMC1). It has three conditions.

1. `IsMmc1PowerOn`: the console holds this image on an MMC1 in mode 3
   with an even bank, and all else is as `IsNromPowerOn'` says.
2. `Visible` and `Clause`, the same two as for NROM. A certificate gets
   no new duty, and `check_certificate` is the same program.
3. `NoRomStore`: no instruction that L runs before the bound stores at
   `$8000` or above. Both writes of a read-modify-write count.

`lower-victory` and `lower-completed` are the forms of
[`R1Checked`](../crates/lift/proofs/R1Checked.antt).
[`Mmc1Launch.from-image`](../crates/lift/proofs/Mmc1Launch.antt) starts
from the image: what `Nes::power_on` makes of it satisfies the first
condition, if it is an NTSC image of mapper 1 and RAM is filled with
zeros. [Submappers 5 and 7](https://www.nesdev.org/wiki/NES_2.0_submappers#001:_MMC1)
of NES 2.0 are other boards and not covered, nor is mapper 155.

The third condition is needed. L ignores a store in ROM, as NROM does.
On an MMC1 five of them choose another bank, and then the console runs
bytes that L never saw. The proof goes as follows.

* [`Reads`](../crates/lift/proofs/R1Reads.antt) is a test of the
  cartridge. While it holds, the cartridge reads as the image at each
  access of an instruction, as long as the instruction has stored nothing
  at `$6000` or above by then. No official instruction reads after such a
  store. `Lasting` says that the test still holds behind a store below
  `$8000`. For NROM neither condition is used.
  [`Mmc1Reads.mmc1`](../crates/lift/proofs/Mmc1Reads.antt) is the second
  instance.
* It rests on [`Mmc1Held`](../crates/lift/proofs/Mmc1Held.antt): in a
  whole console cycle, with the PPU's accesses, DMA and the CPU's clock,
  only a CPU store at `$8000` or above changes the registers that choose
  the bank.
* [`FlatGuard`](../crates/lift/proofs/FlatGuard.antt) gives a window that
  ends on such a store the kind `Invalid`, which owes nothing. The third
  condition says that L meets none before the bound.
* [`FlatPlatform`](../crates/lift/proofs/FlatPlatform.antt),
  [`FlatUnified`](../crates/lift/proofs/FlatUnified.antt) and
  [`FlatModel`](../crates/lift/proofs/FlatModel.antt) repeat `R1Platform`,
  `R1Unified` and `R1Components` for any `Reads` and any proof that bytes
  stay bytes. [`FlatBound.general`](../crates/lift/proofs/FlatBound.antt)
  is the bound for all of them, `Mmc1Bound.nrom-bound` its case at NROM.

The model starts the chip's control register at 0Ch, which is mode 3.
Early revisions of the chip vary there, and no hardware test pins it
(`UNPINNED` in [`mmc1.rt`](../crates/cart/src/board/mmc1.rt)). Mode 3 is
a premise of the theorem, so for a chip that starts in another mode it
says nothing.

[`tests/test_mmc1_flat.py`](../tests/test_mmc1_flat.py) tries to refute
the theorem on running consoles. Programs sum their ROM while they store
at random below `$8000`, and images with a certificate have to keep its
bound. Images that also store five times at `$E000` give other sums and
reach the goal before the bound.

## A cartridge that switches program banks

**Limit.** `BankClause` says what a certificate has to show, and no
program decides it in this general form. For an MMC1 with 8 KB of RAM
there is a checker: see [Tables of places](#tables-of-places). Code in
the console's own RAM is outside the theorem: the test `safe_code` wants
the program counter at `$6000` or above, and between `$6000` and `$7FFF`
only where the machine knows what the cartridge RAM holds.

A bank switch changes one thing for the CPU, the flat 32 KB that it sees
at `$8000` to `$FFFF`. So the machine of
[`Bank.antt`](../crates/lift/specs/Bank.antt) is L with the chip's
registers beside its state. An instruction runs on the image now in view,
and then its stores go to the chip in the order in which the CPU made
them. Both writes of a read-modify-write count. Ticks, NMIs and IRQs
leave the chip alone.

A chip is a record `Chip`: its registers, what one bus operation does to
them, what is left of them when an instruction is over, the byte in view
at each address, and the cartridge RAM where the registers say what it
holds. The registers come first in every statement, because which bank a
board shows at power-on differs from console to console.

* [`BankLaws`](../crates/lift/proofs/BankLaws.antt) lists what has to be
  proved of a chip. [`Unrom`](../crates/lift/proofs/Unrom.antt)
  ([mapper 2](https://www.nesdev.org/wiki/UxROM), with and without bus
  conflicts) and [`Axrom`](../crates/lift/proofs/Axrom.antt)
  ([mapper 7](https://www.nesdev.org/wiki/AxROM)) are the instances
  with one latch. [`Mmc1Banks`](../crates/lift/proofs/Mmc1Banks.antt) is
  the [MMC1](https://www.nesdev.org/wiki/MMC1) in all its modes, the
  MMC1A of mapper 155 included, for programs of up to 256 KB. In a larger
  one [the half that the CPU sees depends on the PPU's
  address](https://www.nesdev.org/wiki/MMC1#SOROM,_SUROM_and_SXROM), which
  the machine doesn't have.
* [`BankBound.lower`](../crates/lift/proofs/BankBound.antt) is the bound
  for every chip that obeys the laws, `lower-completed` the same in
  completed frames. Nothing is assumed about what a program stores.
* [`BankLaunch`](../crates/lift/proofs/BankLaunch.antt) starts from the
  cartridge file. What `Nes::power_on` makes of an NTSC image of mapper 2,
  7, 1 or 155, with RAM filled with zeros, satisfies the premise.
  (Submappers 5 and 7 of mapper 1 are other boards, and of mappers 1 and
  155 the program has up to 256 KB.) `unrom-from-file`,
  `axrom-from-file` and `mmc1-from-file` are the whole way to the bound.
* That bytes stay bytes on these boards is proved in
  [`Range.antt`](../crates/cart/specs/Range.antt).

The MMC1 is the first chip here that does more than hold a bank number.
[It loses a store in the cycle after another
store](https://www.nesdev.org/wiki/MMC1#Consecutive-cycle_writes), so of
the two writes of a read-modify-write only the first counts, unless the
second has bit 7 set. The chip keeps a count for that, and the count goes
on while DMA holds the CPU, where the machine has no cycle. So `Holds true`
asks for equal counts, and `Holds false` only that both are at most 1: one
cycle later both are 0. `rest` clears the count, because every instruction
starts with a read. The registers at power-on are a parameter, so
`BankLaunch.mmc1-lower` holds for a chip that starts in any mode, while
`mmc1-from-file` starts where `Nes::power_on` does, in mode 3.

`mmc1_ram` is the same chip with 8 KB of cartridge RAM as one more
register, so every run carries the RAM along.
[`Mmc1Ram.answers`](../crates/lift/proofs/Mmc1Ram.antt) says that a read
at `$6000` to `$7FFF` gives the byte that the model holds.
[On an SNROM a CHR register can turn the RAM
off](https://www.nesdev.org/wiki/MMC1#SNROM), and which of the two counts
depends on the PPU's address lines, which the machine doesn't have. So a
store there counts only where the registers leave the RAM on whatever
those lines say. After any other store there the model says that it no
longer knows the RAM. `BankLaunch.mmc1-ram-from-file` starts from what the
loader puts in it.

### Code in cartridge RAM

Some programs copy routines to cartridge RAM and run them there. The
Legend of Zelda is one. While the model knows the RAM and the registers
surely leave it on, its 8 KB belong to the image in view. An instruction
then runs from there as it runs from ROM, and what it reads there is the
byte that the RAM holds. In all other cases the image is the 32 KB alone,
and a program counter below `$8000` ends the certificate.

[`Code.antt`](../crates/lift/specs/Code.antt) says how one list can stand
for both. Its first 32,768 entries are the ROM in view. If more is known,
entry 32,768 is a flag that no byte can be, 256, and the RAM follows. So a
list of bytes never claims to know the RAM, however long it is, and every
statement about NROM and about the flat MMC1 is what it was.

* `Stored` is the new premise of an instruction in the bank machine: its
  memory has the image's byte wherever the image knows one. In ROM that is
  a part of `MemAgrees`, which says nothing about addresses below `$8000`.
* `SafeIn` is `SafeAt` with that premise, and `safe_code` is `safe_instr`
  with `$6000` in place of `$8000`. `BankBound.looser` turns a certificate
  for `safe_instr` into one for `safe_code`.
* RESET reads its vector from ROM, so the state at power-on is made from
  `rom_view`, the 32 KB alone. The predicate for power-on names that too.
  With the RAM in it no console could meet it, since the flag is no byte.
* The chain of theorem R1 is one for both. Its lemmas on what the CPU
  fetches are now about any address whose byte the image knows, in
  [`R1Code`](../crates/lift/proofs/R1Code.antt).
* A chip has to obey three more laws in
  [`BankLaws`](../crates/lift/proofs/BankLaws.antt): `ram-shows`, that the
  cartridge answers with those bytes, and `ram-clock` and `ram-store`, that
  neither the end of a cycle nor a store below `$6000` changes them.

How a program of this kind gets a bound is in
[Tables of places](#tables-of-places).

### Gauges: runs that no console can do

The machine lets a tick come at any time once the least gap is over, and
lets a pending NMI wait for as long as it likes. A console does neither.
A certificate that has to cover those runs as well needs far more states
and gives a smaller bound.

[`BankGauge`](../crates/lift/proofs/BankGauge.antt) leaves such runs out.
A gauge is a value that starts at `zero` and moves on with each window of
the run. `Fits` is a condition on each window, and a run in which one
window does not fit is not counted. `Asks` is what the certificate has to
show of the machine's state in return. Why the console meets `Fits` is
proved apart from the machine, in a `Reader`
([`BankFlight`](../crates/lift/proofs/BankFlight.antt)): an invariant of
the console beside the value, and that each window keeps it.
[`BankBound.gauged`](../crates/lift/proofs/BankBound.antt) is the bound
for any gauge that has a reader. `both` and `pair` put two gauges side by
side. `plain` says nothing, and with it the theorem is the old one.

The first gauge is the [`clock`](../crates/lift/proofs/BankClock.antt),
with its bound `BankBound.clocked`. It keeps two numbers, how many cycles
have passed since the last tick, from below and from above:

* a tick fits only when more than 29,780 cycles can have passed;
* a window that would need more than a whole frame without a tick does
  not fit;
* an NMI is taken at most 3,839 cycles after its tick, and that sets the
  upper number anew. The 3,839 are the 2,273 of the vertical blank, then
  at most three operations of up to 522 cycles, sprite DMA included.

All three hold while the sample channel is silent. That is what the clock
asks for, so a certificate has to show it at every state.
[`BankPace`](../crates/lift/proofs/BankPace.antt) and
[`BankRecent`](../crates/lift/proofs/BankRecent.antt) hold the facts about
the console behind it.

The second is [`prompt`](../crates/lift/proofs/BankPrompt.antt). After a
tick with NMIs on, the operation that holds the tick and at most two more
run before the entry to the NMI. So a loop that waits for its NMI ends.
The count is dropped when an operation reads the status register, stores
to the control register, or starts a sprite DMA from the PPU's registers.
It also starts only once the PPU is known to take the enable bit, that is
from the first store to the control register behind the second tick. The
`BankDue` files prove this of the console, cycle by cycle.
`BankBound.prompted` is the bound with both gauges.

Four more gauges close what those two leave open:

* [`snug`](../crates/lift/proofs/BankSnug.antt) takes the place of
  `clock`. The two numbers of `clock` are carried on through a tick, and
  a sprite DMA is booked at both ends: 513 cycles below, 514 above. So
  the time between two ticks is known to a few cycles and not only to a
  frame. An idle cycle fits only while a sprite DMA is owed. The gauge
  does not count them, so a certificate has to treat idle cycles as a
  loop on the spot.
* [`flag`](../crates/lift/proofs/BankFlag.antt) says how the vertical
  blank flag reads. Once a window has read the status register, an
  instruction that loads from it finds bit 7 clear until the next tick.
  It also ties the place of a tick inside its window to that read. The
  extra read that an indexed instruction may make is not covered.
* [`stale`](../crates/lift/proofs/BankStale.antt) is the other side of
  `prompt`: an NMI is taken only within two operations of a tick or of a
  store to the control register.
* [`awake`](../crates/lift/proofs/BankAwake.antt) says that the CPU
  leaves RESET once. A window of the kind `Boot` would otherwise fit in
  any state.

[`BankTight.tight`](../crates/lift/proofs/BankTight.antt) joins the five,
and `BankTight.tightened` is the bound with it. It asks the same of the
console and the cartridge as `prompted`, and of the program that it never
switches the sample channel on.

[`BankSample.wide`](../crates/lift/proofs/BankSample.antt) takes the
place of `snug` where a program may do that. While the channel is silent
it is the same clock. From the store that switches it on, the channel can
hold the CPU at any time, and nothing in the machine's state says when. So
the lower number then counts the accesses of the program alone, and the
upper one what they can cost with the most that the channel takes:

* a tick fits when the upper number passes 28,287 instead of 29,780;
* a sprite DMA costs up to 1,558 more than its access, and a store to
  `$4015` up to 16 more;
* a tick can come while the CPU is held between two instructions, also
  without a sprite DMA.

The bounds on what the channel takes come from the DMC's fastest rate and
[the rules of its DMA](https://www.nesdev.org/wiki/DMA), cycle by cycle, in
the `BankSample` files. [`BankWide.broad`](../crates/lift/proofs/BankWide.antt)
is `tight` with this clock, and with `prompt` only while the channel is
silent. `BankWide.broadened` is its bound, and it asks nothing of the
program.

[`BankWhole.whole`](../crates/lift/proofs/BankWhole.antt) is `broad` with
one more mark, for bit 6 of the status register, the flag of the
[sprite 0 hit](https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits). Many
games wait for that flag to go down before they set the scroll, and the
length of the wait decides how much time a handler takes. The flag goes up
only while the picture is drawn. The pre-render line takes it down, 6,820
dots behind the start of the vertical blank. So up to then every load finds
what the last one found, and from then until the picture is drawn again
every load finds the bit clear. The gauge says so for loads that are over
in time: those of instructions that begin at most 2,262 cycles behind the
tick, and those that begin between 2,280 and 2,372. This holds while the
sample channel is silent. The proof that the console keeps to it is in the
`BankGlow` files. `BankWholly.wholly` is the bound with this gauge.

[`BankKeen.keen`](../crates/lift/proofs/BankKeen.antt) is `whole` with
sharper marks. All of this holds while the sample channel is silent:

* If a load has found bit 6 set, and its instruction began 2,280 cycles
  behind the tick or later, the bit stays set until the pre-render line of
  the next frame, over the tick in between.
* An instruction that loads from the status register makes that read in its
  last cycle. If the clock says that the tick came before that cycle, the
  read has taken the vertical blank flag down again, or the flag never came
  up. `flag` forgets it at every tick.
* A store to the control register is a cause for an NMI only while the
  vertical blank flag may be up.
* A run begins with the window of RESET. At power-on the beam stands at dot
  6 at least, and the vertical blank flag is down.

So a handler that switches the NMI off, reads the status register just
behind the tick and switches the NMI on again is not entered a second time
for that tick. `BankKeenly.keenly` is the bound with this gauge.
`BankKeen.Dawned` is what it asks of the console at power-on besides.

[`BankDusk.full`](../crates/lift/proofs/BankDusk.antt) is `keen` with one
rule more, for the time in which a program has the sprites switched off. A
hit needs both the background and the sprites, so nothing raises the flag
while bit 4 of the
[mask register](https://www.nesdev.org/wiki/PPU_registers#PPUMASK) is clear.
Once a load has found the flag down in that time, every later load finds it
down as well, until a store sets the bit again. The picture follows a store
to the mask register within the next cycle, so the instruction right behind
the store does not count yet. The rule looks at nothing but the PPU. It
needs no clock, a tick does not end it, and the sample channel may play. The
proof that the console keeps to it is in the `BankDusk` files.
`BankFully.fully` is the bound with this gauge, and the one to use for a
game. It asks nothing more of the console than `keenly`.

### Handlers that interrupt each other

Some programs switch NMIs on again before their handler has returned. If
the handler is still busy when the next vertical blank begins, it is
interrupted in turn. Each entry leaves three bytes on the stack.

The states of such a run differ in how many handlers are open. A
certificate that lists states would need each of them once for every
number. [`BankNest`](../crates/lift/proofs/BankNest.antt) lets it
describe one handler:

* `Nest` is the list of what the program has to show. `Inner` describes
  the code that runs, with the bytes of its own that are on the stack.
  `Left` describes a place where a handler was interrupted. Neither says
  how many handlers are open. All that a condition may use of that is
  that they are fewer than `depth`.
* `entered` and `returned` say that an entry leaves a frame and that the
  RTI over it finds it again. So the RTI goes back to a place of which
  `Left` is known.
* `count` says that each open handler has used up a tick.
* `nested` is the bound that follows, `depth` ticks from power-on.
  `nested-from` is for a chain that can begin only at a later tick. It
  adds what is left of `depth` to a bound for the time before. Both give
  `BankBoundSafe`, so `BankBound.bound` carries them to the console.

One tick can make more than one entry. A store to the control register
that switches NMIs on makes an NMI pending whenever the vertical blank
flag is up, and an entry doesn't take the flag down. So a handler has to
read the status register before it switches them on again, and `Nest`
asks for that: an instruction may make an NMI pending only if a tick has
passed since the last entry.

`Nest` also asks that a handler is interrupted only when its own bytes
are off the stack again. A program that is interrupted in the middle of
its work is not covered.

[`BankNestSample`](../crates/lift/proofs/BankNestSample.antt) is a small
program that meets all of it. No game has been put through it yet.

To add a chip, give a `Chip` and prove `Laws` for it. If its registers do
more than hold a bank number, `Holds true` describes them right after a
store and `Holds false` between two instructions. Only a chip that carries
its RAM along, as `mmc1_ram` does, has it in view. For the others the
machine leaves reads from `$4020` to `$7FFF` open.

### Tables of places

`liftcheck places ROM TABLE` proves that a byte of the console's RAM does
not have a certain value before so many frames have ended since power-on,
whatever the two controllers do in any cycle. It is for a cartridge with
an MMC1, a program of up to 256 KB and 8 KB of RAM, or with an
[MMC2](https://www.nesdev.org/wiki/MMC2). The program is
[`walk.rt`](../crates/lift/src/walk.rt), and its theorems
`accepted-from-file` and `accepted-from-mmc2-file` are in
[`WalkBounded`](../crates/lift/proofs/WalkBounded.antt).

The header of the file says which chip it is. What the rest of the proof
needs from a chip is listed in [`Dock.antt`](../crates/lift/specs/Dock.antt),
and [`DockLaws`](../crates/lift/proofs/DockLaws.antt) proves it for both.
Of an MMC2 a place knows only the bank at $8000. The other banks of the
program are fixed, and what the PPU reads can not change the bank, only
the tiles. There is no RAM on such a cartridge here, so a store to
$6000-$7FFF is refused.

The table is a finite list of *places*. A place is a set of states of the
machine: what is known of each bit of the registers, of the 2 KB and the
8 KB of RAM, of the chip, and of the NMI; and a time, that is how many
ticks have passed at least, between which two numbers the cycles since the
last tick lie, what the last load from the status register found in bit 6,
and whether the sprites are off and the flag has been found down since. The
first place holds the console right behind RESET, with which
every run begins. Each place has a *script*, which the checker follows
instruction by instruction. Wherever a run can leave the script, at a branch with an
unknown flag, at a tick, at the entry to an NMI, the script names another
place of the table, and the checker tests that this place holds every state
that gets there, with its time. At the end of the script the last place
has to do the same. On the way each instruction must be a safe one, and
the byte must not have its value while the ticks of the claim have not
passed.

If this is so for every place, then no run ever leaves the table. That is
an induction over the windows of the run, and it needs no order among the
places: a script may lead anywhere, back to its own place too, once a
window has gone by since its start. So there is nothing to search for when
a table is checked, and where the table came from does not matter. Every
line is only followed if its rule holds.

| Line | What it does |
|---|---|
| `Run n` | `n` instructions in which no tick can come and before which no NMI can |
| `Step` | one instruction, with a place for the entry to an NMI, one for a tick in the instruction, and one for a tick while the CPU is held in front of it |
| `Cut`, `Flag` | goes on where a bit of memory or of the status register has one value; the other half is in a place |
| `Late` | from here on ticks need not be counted at once. Only while NMIs are off and none is due |
| `Count` | counts them again. The runs with a tick still to count are in a place |
| `Book` | all runs have a tick to count, and it is counted |
| `Look` | one instruction that loads from the status register. The runs that find bit 6 set go to a place, and the others go on |
| `Rungs n` | the first `n` rungs of a ladder go to a place, and the rest goes on |

Two kinds of places stand for many at once, and keep the table short:

* **Rows.** A handler that is interrupted before it returns leaves its
  return address on the stack, and the next one runs one level deeper. It
  finds the same memory but for the stack, and a later time. So a row of
  the table is a place at up to 128 depths. At depth `d` it takes the
  template and the time that are `d` further on in their lists, and its
  bytes of the stack, with the stack pointer, `3 d` lower. Each of these
  entries is checked on its own, with the lines of the row lowered to its
  depth. A row has two scripts, one for depth 0 and one for all others,
  because a return at the lowest depth leads out of the row.
  [`Table.antt`](../crates/lift/specs/Table.antt) says which place an entry
  stands for.
* **Ladders.** A loop whose passes all take the same number of cycles has
  one place for all of them. Its time is a pair of numbers and any number
  of *rungs* more, the same number of rungs for both. Only a `Late` place
  can be one. A run that leaves the loop leaves the ladder from some rung,
  and `Rungs` splits off the first ones.

One rule is about an NMI that can not be left out. Once the PPU has the
program's bit for NMIs, the entry behind the end of a frame comes within two
more instructions, unless one of them reads the status register, stores to the
control register, or starts a sprite DMA from the PPU's own registers. A place
counts these instructions down, and the last `Step` needs no place for what
comes without the entry. The PPU ignores the control register for about a
frame [after power-on](https://www.nesdev.org/wiki/PPU_power_up_state), so the
rule only counts a store behind the second tick. Without it a table has to
follow runs in which the program goes on for a whole frame as if the NMI had
never come.

What `act.rt` does with one instruction is proved from the list of its bus
accesses ([`Trail`](../crates/lift/specs/Trail.antt)), not from the
addressing modes one by one: if all accesses but the last can change
nothing that a place speaks of, then the last one says what comes behind
it. A lookup whose index is not known gives any value. The rules for the
time are in [`Hour.antt`](../crates/lift/specs/Hour.antt), and
[`Beat`](../crates/lift/proofs/Beat.antt) shows that they say what the
gauge `full` says.

The checker refuses the addressing modes `($nn,X)` and `$nn,Y`, `BRK`,
opcodes that are not official, and a program counter outside the ROM and
the known part of the cartridge RAM. It also wants the interrupt flag set
at every instruction, so that no IRQ can come. The format of the file is
described in [`places.rt`](../tools/liftcheck/src/places.rt). A row is
stored as a template of the memory for each depth and the cells that differ
from it. Files that begin with `WALK0002`, from before there were rows and
ladders, are refused.

**Limits of the theorem.** NTSC. Mapper 1 without submappers 5 and 7, or
mapper 9 without RAM on the cartridge; no trainer. All RAM is zero at power-on, that of the cartridge too, so a
cartridge with a saved game is not covered. The vertical blank flag is down
at power-on, as it is in this emulator. On a console it is random then, and
[often set](https://www.nesdev.org/wiki/PPU_power_up_state), so that
everything may come a frame earlier. The reset button is never pressed. The
byte lies in the console's RAM and off the stack page, and it
counts only when a frame ends with the value in it. No table for a game is
in this repository.

## Using a movie with one input per frame

To compare a frame movie with a lower bound over **cycle** inputs,
expand just that movie. Keep all the inputs in the lower bound.
[`R1FrameBound.console`](../crates/lift/proofs/R1FrameBound.antt)
uses the first winning frame and checks the two conventions in the
table above. The witness hypothesis
[`Host`](../crates/lift/proofs/R1LagTrace.antt) has one
[`nes_run_frame_post`](../crates/nes/specs/NesCycle.antt) for
each call. Its input list ends at the first winning frame. The output
buffer at each call is arbitrary. The next call starts with the
returned console, clearing only `ports.polled` for lag accounting,
as `ratnes run` does. Every command supplies two legal pad bytes and
keeps Reset low. There is no intervening power command.

* [`LagBus`](../crates/lift/proofs/R1LagBus.antt),
  [`LagCycle`](../crates/lift/proofs/R1LagCycle.antt) and
  [`LagPost`](../crates/lift/proofs/R1LagPost.antt) transfer those
  calls to a continuous trace. Clearing the polled flag does not
  change the shift register, the data read by the CPU or the lines.
  The supplied output buffer may change the output stream. The
  terminal console agrees up to the lag flag.
* [`FrameWalk`](../crates/lift/proofs/R1FrameWalk.antt) and
  [`FrameTrace`](../crates/lift/proofs/R1FrameTrace.antt)
  expand each command by the **actual** number of CPU cycles in
  that call. No earlier cycle changed the vblank count. Applying
  the same Start input throughout a frame bills that frame at most
  once. The result [`Won`](../crates/lift/proofs/R1FrameEnd.antt)
  retains the expanded inputs, evidence of every cycle, the first
  victory and the exact score.
* `Optimal.lower` quantifies over every launch in
  `IsNromPowerOn'` for that PRG and every legal cycle input trace.
  `Optimal.same` supplies a movie of that price on the specific
  witnessed launch for **any** initial output buffer.

These are logical implications from call receipts. Host parsing,
detecting a victory in a particular movie file and obtaining those
receipts are separate obligations. A terminal RAM dump alone is
insufficient.

A second issue arises if one searches for an upper bound by solving
the logical relation without running the emulator. A weak postcondition
can permit *more* than the actual CPU would do. This is conservative
for a lower bound but can suggest a spurious win.
[`R1FrameBound.unique`](../crates/lift/proofs/R1FrameBound.antt)
adds [`Guarded`](../crates/lift/proofs/R1Sure.antt) on the proposed
witness itself. Each pre-clock state, byte and line vector must meet
`R1Admit.Safe`, including on the final cycle. Under this sufficient
test, **every** trace of the public postconditions from that starting
point with those cycle inputs agrees on the state before the final
cycle, the final state and output, and the absence of an earlier
victory. The compared trace does not have to pass the test separately.
The lower bound still covers all the allowed inputs.

[`R1Watched.exact`](../crates/lift/proofs/R1Watched.antt) reduces
that extra witness test to [`Watch`](../crates/lift/proofs/R1Watch.antt)
on successive pairs of states. If the old CPU is in Fetch, use
`dma_step` with the old DMA state, read direction and old APU parity.
If it grants that read to the CPU, the new `internal_bus` must be a byte
and an official opcode. [`R1FetchData`](../crates/lift/proofs/R1FetchData.antt)
identifies that byte even after the late sprite status correction.
The rule puts no opcode restriction on bytes fetched by the DMA unit.
The mode and reset guards are propagated from power-on. This proof
does not itself log the cycles of a particular run.

[`R1FrameBound.inclusive`](../crates/lift/proofs/R1FrameBound.antt)
also gives a direct reading in frame units. Write the movie as a
Start-free prefix, one frame holding Start and a suffix of `g` more
frames ending in the first win. For a Start-clock certificate of
threshold `d` the conclusion is `d ≤ 1 + g`. By `no-start` a winning
movie with no press at all forces `d = 0`.

### Replaying whole frames

[`R1Replay.verified`](../crates/lift/proofs/R1Replay.antt) uses
the fetched-byte check directly on the original frame receipts.
It combines `Optimal` with a guarantee about **every** replay at
the same launch and with the same list of frame commands. The replay
may have a different initial output buffer at each call. The only
change to the console between calls is the same clearing of the lag
bit. The second run need not already be known to win or to pass
the monitor.

[`R1Matched.frame`](../crates/lift/proofs/R1Matched.antt) proves
that the two runs cannot disagree even about when a frame ends.
At the first disagreement one call would both change and preserve
the same vblank count. By induction on the movie, `Forced` fixes
the list of pairs of the cycle count and the full console after
each frame, **before** any clearing of the lag bit. The RAM at every
frame end is therefore fixed, including the first win. This is a
statement about executions satisfying the call contracts. It does
not assert that a particular binary or file produced the witness.

### Checking the witness at the threshold

An accepted certificate can save work even for a replay. Suppose its
threshold `d` is positive, the clock matches, and the candidate movie
costs at most `d` billed frames from Start or `d + 1` completed frames
from power-on. [`R1LastFrame.optimal`](../crates/lift/proofs/R1LastFrame.antt)
then needs the opcode test on **only the final frame**. The other
inputs still require frame receipts.

* Before that frame the price used by the certificate is strictly less
  than `d`. From power-on, there is at least one more frame to complete.
  On the Start clock, every remaining frame after a press counts. The
  price is zero while awaiting the first press. This last case explains
  the positive threshold.
* A failed instruction check on such a prefix would violate the
  certificate's safety guarantee. For a granted Fetch the real bus
  therefore supplies a byte that decodes as an official opcode.
  [`R1CertifiedFetch`](../crates/lift/proofs/R1CertifiedFetch.antt)
  obtains that byte from the PRG and the executable cycle's reported
  bus. [`R1Backed`](../crates/lift/proofs/R1Backed.antt) uses it on
  successive cycles. [`R1CertifiedFrame`](../crates/lift/proofs/R1CertifiedFrame.antt)
  carries the result across held inputs and lag accounting.
* At price `d` the certificate may cease checking instructions.
  `Last` supplies the missing tests through the winning tick.
  With this condition the conclusion fixes every frame of a replay,
  including the number of cycles and first victory.

The guard on the last frame is sufficient. For an upper bound based
on a real invocation, `R1FrameBound.console` already takes all the
frame receipts directly. Determinism across *other* executions of
the postcondition is a stronger result.

## Three ways to reduce a lower-bound search

These results concern the lifted relation L. They do not allow
discarding the same state or input in an arbitrary console search.

### Which controller inputs must branch

[`R1Search.exact`](../crates/lift/proofs/R1Search.antt) gives both
directions of the safety and lower-bound statement, for either clock
and any goal that depends on RAM. The reduced steps are in
[`R1PadStep`](../crates/lift/proofs/R1PadStep.antt).

| Situation at the instruction | Pad pairs to consider |
|---|---:|
| DMC uncertainty is already sticky | 1 |
| Otherwise, at least one falling strobe during the bus trace | 65,536 |
| Otherwise, strobe starts high | 4 |
| Otherwise | 1 |

The test follows every bus write in order, including both writes of a
read-modify-write instruction. On the four-way branch it keeps the two
A bits. [`R1PadAccess`](../crates/lift/proofs/R1PadAccess.antt) shows
why old shift bytes can be hidden while the strobe is high or the DMC
uncertainty is sticky. The reduced step chooses zero for both uncertain
shift values. The memory oracle still ranges over all the reads that L
allows. A small number of pad pairs does not imply a small state graph.

Deleting Start from a pad pair can delay the first charge. A future
Start may then cost one more than it did on the original path.
[`R1PadPrice`](../crates/lift/proofs/R1PadPrice.antt) reserves that one
unit whenever only the original path has started. Thus a reduced path
can match every original path at no greater total cost. Every reduced
step also belongs to L. This proves equivalence of the two lower-bound
problems without claiming that the individual event prices agree.

### Which states can share a representative

[`R1Dominance`](../crates/lift/proofs/R1Dominance.antt) allows a visited
node to cover another node. The representative agrees on registers,
all RAM and the NMI enable bit. Its tick timer can expire earlier. It
can offer a vblank flag, a pending NMI or DMC uncertainty where the
other node lacks it. The implication for NMI inhibition goes the other
way. If the representative has an exact controller, the strobe must
agree and the shift bytes must agree whenever it is low.

The representative cannot already have started if the covered path is
still free. Its accumulated price plus the Start reserve must be at
most the covered price. [`R1Antichain.checked`](../crates/lift/proofs/R1Antichain.antt)
uses these comparisons to certify a table. Every representative below
threshold must exclude the goal, satisfy instruction safety and cover
every cheap reduced successor. This suffices even for zero-cost cycles
or extra representatives with no path from the root. It gives no
runtime or table-size guarantee.

### Splitting at a paid frame

[`R1Frontier`](../crates/lift/proofs/R1Frontier.antt) cuts a path
immediately when the price first reaches `k`. Subsequent zero-cost
events belong to the continuation. To extend a bound of `k` by `r`,
[`R1Stage.join`](../crates/lift/proofs/R1Stage.antt) requires a bound
of `r` **from every state at that cut**. A single movie checkpoint
does not cover that set.

For positive `k` all cut states have started. Different states can
use different certificates in [`R1Shards.threshold`](../crates/lift/proofs/R1Shards.antt).
Each one must supply actual membership, enough credit and the goal
implication. The member proof uses `CertAccepted`, which is stronger
than merely reading a successful bound from the typed checker.
These theorems specify what a producer and checker need to show.
They do not assert that a covering table has been constructed.

## Composing lower bounds

The following proof interfaces take evidence about **all** lifted
steps. They are independent of how a candidate price table was
found. They do not add an acceptance path to `liftcheck`.

### Prices at instruction boundaries

In [`R1Potential`](../crates/lift/proofs/R1Potential.antt) a domain
can associate several prices with a state and its Start bit. This
allows two paths through the same state to carry different witnesses.
A `Plan` proves three facts.

* A state satisfying the RAM goal has price zero.
* At positive price the next instruction is safe and DMC is silent,
  including the silence obligation for every instruction successor.
* Each lifted step from a positive price `h` either pays it off or
  leads to an actual successor with price `k` and `h ≤ cost + k`.

`walk` follows any finite run. A free step needs just as much
coverage as a paid one. Interrupts, revisits and a goal reached
before the next tick are included. `sound` gives `GameBoundSafe`
and `DmcSilentBound` from a power-on witness. The scale converts
frame costs to additive integer units. To claim a bound of `d`
frames, every `n < d` must buy fewer units than the initial price.
For example, 257 units at 256 units per frame prove two frames.

### Independent regions

[`R1Region.stitch`](../crates/lift/proofs/R1Region.antt) uses a
table of entry conditions. An entry can retain a phase or any
other fact needed by the next region. Starting at entry `i`, the
region keeps a private invariant with a lower estimate `k` of the
units paid since entry, initially zero. Every step must do one of
the following.

* Stay inside, with new estimate at most `k + cost`.
* Enter `j` in its actual successor state and clock mode, with
  `delay i j ≤ k + cost`.
* Account for an unclassified exit by paying `stop i ≤ k + cost`.

Every goal inside also requires `stop i ≤ k`. A graph price `v`
must satisfy `v i ≤ stop i` and `v i ≤ delay i j + v j`. The
resulting state price is `max(0, v i − k)`. If an unclassified
exit is possible immediately, `stop i` must be zero. Observing no
such exit in a set of runs does not establish its impossibility.
The argument allows loops among regions and overlapping entries.

### Sharing one frame among several estimates

[`R1Partition`](../crates/lift/proofs/R1Partition.antt) allows each
term to hold an estimate and a nonnegative reserve. On a step a
term changes from `(x, a)` to `(y, b)` and proves
`x + b + refund ≤ y + a + spend`. Total spending may exceed the
step's cost only by the total refunds on that same step. For
example, a drop of three in one estimate can be offset by an
increase of three in another on a free instruction. A reserve
can carry unused budget to a later step. The state price is the
sum of estimates less the sum of reserves, clamped at zero **once**.
An initial reserve lowers the bound by exactly the credit it lends,
up to that clamp.

### Moving a tick charge

[`R1Ticket`](../crates/lift/proofs/R1Ticket.antt) takes one bit of
credit when the clock has started and either `vblank` or
`nmi_pending` is true. An instruction cannot create this bit if
both flags are clear. A status read can clear the flag and a
control write can set pending only when the flag was already set.
The proof checks the whole sequence of bus accesses.

On an edge from `s` to `z`, charge `cost + credit(s) − credit(z)`.
The result is nonnegative, even on the first Start input. When a
tick creates credit its charge moves to the step that consumes
the credit. The price used by `R1Potential` is the adjusted
estimate minus the current credit, clamped at zero. Power-on
has zero credit. An interrupt can leave `vblank` set, so a proof
that charges every interrupt separately also needs to account for
the interval up to the clear.

### Charging interrupt entries

[`R1Armed`](../crates/lift/proofs/R1Armed.antt) keeps the full
first Start charge. A separate bit allows a later NMI to spend a
token. On entry it must drop the bit or prove the resulting token
is zero. To re-arm after a paid NMI, establish a clear state. This
rule can ignore ticks and leaves a first NMI free if the clock
started with credit already present. It still checks safety and
the goal during the handler, even before the clear.

[`R1Gate`](../crates/lift/proofs/R1Gate.antt) projects the
interrupt guard onto three cases. `Closed` requires both enable
and pending to be clear. `Delay` requires the inhibit bit. `Open`
allows any state. A tick preserves each case, and only `Open`
allows an NMI. At a closed gate the instruction proof uses every
bus operation to check for a control write that raises enable.
A last-only enable gives `Delay`. The next instruction can return
to `Open`. Applying a delay after an arbitrary earlier pulse would
miss a possible interrupt. This projection covers interrupt
eligibility only. The other fields of a step still need checking.

### Limiting the work between ticks

[`R1Density.Path`](../crates/lift/proofs/R1Density.antt) records the
sequence of lifted instruction windows. Each window uses the same
memory, input, interrupt, minimum-gap and decode conditions as the
forward simulation. If a tick is placed at either end, discard
the entire window's work and reset the age to zero. Otherwise add
the length of its CPU bus trace. At every completed window, require
`3 × age ≤ 89342`. This gives a necessary timing condition that
ordinary lifted runs can lack. `forget` erases the annotation and
`relax` imports a bound already proved on the larger set of runs.

[`R1AgeMeter`](../crates/lift/proofs/R1AgeMeter.antt) derives the
restriction from [the console interval
bound](../crates/lift/proofs/R1Length.antt). Between instruction
boundaries count all calls. Upon retirement replace that count
by the number of CPU grants, which cannot be larger. During a
window with no tick the accumulated work, measured in dots, plus
the remaining dots to vblank cannot exceed 89,342. This includes
the starting phase adjustment. Consequently 29,781 grants cannot
fit without a tick. The reasoning also works before Start, when
that tick has zero price.

[`R1Aged`](../crates/lift/proofs/R1Aged.antt) maintains this
inequality across the actual wrapping cycle calls. At the closing
vblank [`R1AgeEnd`](../crates/lift/proofs/R1AgeEnd.antt) can
observe the old state or include the final write without charging
the closing tick. `R1Density.Bound.last` explicitly requires the
goal check for that final instruction without any age restriction.
[`R1AgeConsole.lower`](../crates/lift/proofs/R1AgeConsole.antt)
then gives the ordinary lower bound on console calls for a goal
that is unchanged by stack writes.

This timing filter does not by itself price lag. A proof using a
forced tick as an extra charge must show that the clock has
started, account for each disjoint interval, and rule out using
the same tick again for a later interrupt.

### Sparse price corrections

[`R1Correction`](../crates/lift/proofs/R1Correction.antt) takes a
valid base inequality `h(x) ≤ cost + h(y)`. Its residual is the
nonnegative difference `cost + h(y) − h(x)`. A correction `k`
must satisfy `k(x) ≤ residual + k(y)`. Fix a common value `a`.
This second check follows immediately for an edge with
`k(x) ≤ a ≤ k(y)`. All remaining edges need the joint check,
including those from above `a` to below `a`. When both endpoints
have certified intervals, clamping the same `a` to each interval
preserves the inequality if both interval endpoints obey it.

The base case for a goal, safety up to the increased price and a
proof covering all outgoing steps are still necessary. A previously
verified small bound supplies none of the new coverage by itself.

### Reusing a checked segment

[`R1Reuse`](../crates/lift/proofs/R1Reuse.antt) imports a closed
member of another certificate for the same program. A uniform
discount may lower its price. A source must cover all new starts,
and every possible old continuation above the discount needs a
matching new one with sufficient price. Goal implication and DMC
requirements are explicit. `relocate` checks the state constraints
and the full RAM slice independently of its offset. `sound` still
requires the structural checks, power-on coverage and a proof for
every other member. A lower-priced old certificate alone cannot
justify raising the bound.

## Checking a winning movie and a lower bound together

The `liftcheck` front end accepts decimal arguments. The independent
replay command is useful while a lower-bound certificate is still
being constructed.

```sh
liftcheck witness ROM PADS ADDR VALUE ADDR VALUE [--also ADDR VALUE] [ALIGN ANE LXA RELOAD]
liftcheck bracket ROM CERT PADS ADDR VALUE ADDR VALUE [--also ADDR VALUE] [ALIGN ANE LXA RELOAD]
```

`PADS` is a binary stream with two bytes per frame, controller 1
first. The bits from low to high are A, B, Select, Start, Up, Down,
Left, Right. There is no header or command byte. Use the frames
*after* importing a movie. For the published FM2, drop its leading
button-free row once, as the normal importer does. The Reset marker
on that row does not reach the console. Reject later power, Reset
or other commands during conversion. The checker sees only the resulting bytes. It cannot
attest to the conversion, the name of a source movie or a particular
file on disk.

The launch uses NTSC NROM, RAM filled with zero and the usual console
initialization. The optional four values select alignment, the ANE
and LXA constants and unexpected DMC reload (0 or 1). They default
to 0, 238, 255 and 1. Neither controller can issue Reset. Both
bytes are applied throughout the frame. Supply two CPU RAM equalities and, for a third,
`--also ADDR VALUE` before any launch settings. Each address must be
in 0 through 2047. All requested equalities must hold at the same
frame end, the first change of the vblank counter for that frame.
For the objective in [optimality.md](optimality.md) use
`1904 2 1887 7 --also 1884 3`. A generic two-test run cannot verify
this three-test objective.

- `frames` counts calls through the first matching frame, inclusive.
  `last` is its zero-based index. A whole-frame suffix is ignored.
  An odd number of input bytes is always an error.
- `start` is the zero-based index of the first frame holding Start
  on either pad up through the win, even if the program never reads
  the button. A press on the winning frame costs one. Absent such
  a press the result is `start=none billed=0`.
- `billed` includes both the first press and the winning frame.
  `cycles_mod64` counts all CPU cycles **from power-on**, modulo
  2^64. It includes any free wait. Subtracting frame indices alone
  would omit the final paid frame.

### What the bracket means

Both numbers use the inclusive first-Start clock. Strict mode
requires **no trainer and a certificate requiring DMC silence**,
plus a PRG of exactly 16 or 32 KiB. The typed R1 lower theorem
itself has neither of the two extra restrictions. Silence is a
property checked for the lower-bound prefix in L. This flag does
not report a measurement of every sample channel access in the
winning movie.

One parsed image supplies the replay and the PRG used by the
lower checker. Both pad-pair and RNM brackets accept raw RLFT
v1, v2 and v3. V2 adds checked affine potentials and v3 the potentials of
[the v3 checker](semantics-lift.md). A v3 certificate is pinned in a pad-pair bracket
(`test_bracket_with_24bit_v3_cert`) and in an RNM one (`test_bracket_with_a_v3_cert_and_a_movie_of_cycles`). For packed v1 put
the metadata file in the `CERT` position and append `--blocks FILE`
after any launch settings, before `--cycles` if present. Keep both
files for reproduction. Packed and raw checks give the same
lower-bound theorem, including the fields in the metadata. An
empty or invalid blocks file causes rejection.

The header checks reject a nonstandard
console type, a nonzero submapper, or ambiguous iNES padding and
format bits. As in the lower checker, the model uses NTSC timing
for the NES 2.0 multi-region code. The returned byte vector supplies the reported
program length and SHA-256. That digest identifies the PRG only.
Keep the full image, input bytes, certificate, launch settings and
binary version for reproduction. The requested equalities must
imply **every** checked goal record. A masked comparison on the same
byte is allowed when the requested value implies it. An extra
unrelated comparison is refused even when the movie happens to
satisfy it. A checked record in the stack page is refused because
a frame can end between a stack write and instruction retirement.
A replay alone may inspect that page.

| Exit | Meaning for `bracket` |
|---:|---|
| 0 | Both checks passed. `equal=true` reports matching prices. |
| 1 | Usage, file, image, profile, data length or consistency error |
| 2 | Bad flags or certificate refused |
| 3 | No matching frame in the movie |
| 4 | Certificate comparisons do not cover the requested goal |
| 5 | CPU guard failed during replay |

`witness --cycles` uses the same codes. The frame-held `witness` exits 1
when no frame matches. A valid `bracket` with a lower bound of zero
prints `lower=0` and `vacuous=true` on the first line. The bound gives
no positive minimum. Both movie formats still require a successful
replay and report the upper bound on the same clock.

In [the synthetic example](../tests/test_witness.py), a trainer-free
counter and a DMC-silent certificate give `lower=2 upper=2`.
Five initial frames are free. Pressing Start on the unused second
controller during the first frame makes the same checked interval
`lower=2 upper=7` under those same restrictions. This shows why the
movie and the certificate have to agree on the clock. No result
for a commercial game follows from this test.

### Proof boundary

[The binary checker](../crates/lift/src/witness.rt) returns
[`Verified3` or `Paired3`](../crates/lift/specs/Witness.antt). The latter
ties a successful typed check, both required flag bytes, the parsed
program, the requested tests, the launch and the movie together.
[`Launch.unique`](../crates/nes/specs/Launch.antt) fixes the entire
starting console from the parsed image and zero-fill settings using
both constructor contracts. This includes the board, initial bus
bytes, CPU/APU parity and counters. The lower bound still covers
additional initial states.
[The claim checker](../crates/lift/src/cert.rt) ties the threshold,
flags, clock, DMC setting, optional PRG length and all goal records
to their locations in the certificate.
[`R1Strict.decoded`](../crates/lift/proofs/R1Strict.antt) gives a
statement directly about the decoded fields, including the implication
from the requested RAM comparisons to every file goal, the safe bound
and DMC silence through that bound. The theorem does not require a
unique proof encoding. The host argument parsing, file handling,
formatting, exit codes and use of the digest are outside this
theorem.

[`R1Joint.lower`](../crates/lift/proofs/R1Joint.antt) applies to
every allowed initial state for this PRG, including competitors
changing both pads within a frame. [`R1Interval.checked`](../crates/lift/proofs/R1Interval.antt)
supplies a matching execution at the upper price. `ordered` shows
that the prices are consistent. `tight` concludes minimality when
the prices agree. The replay needs a passing CPU check at each
step. Competitors need no such monitor.

The two-test library entry points keep their existing signatures by
repeating the second comparison. The three-test entry points take a
`Triple`. The official theorem requires `R1Upper.Goal`, which ties its
three comparisons to the fixed mode, world and level tests in that
order. The movie checks all three even when a certificate proves
a stronger lower bound using only a subset. `R1GoalCover.three` and
`includes` establish the implication used by `R1Goals.relax`.
A prior lower bound for the mode and world tests therefore still
applies. A prior two-test movie needs a fresh replay.

For the specific victory test, `R1Joint.together` also provides
[`R1Upper.Upper`](../crates/lift/proofs/R1Upper.antt), including the
first win, the forced frame reports and both timing conventions.
[`R1CycleCount.stamp`](../crates/lift/proofs/R1CycleCount.antt) ties
the counter to the expanded input list. `exact` uses the NTSC
timing bounds to rule out wrap up to 600,000,000,000,000 frames.
All conclusions refer to the formal console and the specified
RAM predicate. Identifying that predicate with the intended game
finish and checking the hardware model are separate obligations.

### Movies with CPU-cycle input

The second interface takes native [RNM](movie-format.md) bytes.
Supply the RAM comparisons in decimal and put `--cycles` last.

```sh
liftcheck witness ROM MOVIE.rnm ADDR VALUE ADDR VALUE [--also ADDR VALUE] --cycles
liftcheck bracket ROM CERT MOVIE.rnm ADDR VALUE ADDR VALUE [--also ADDR VALUE] --cycles
```

Here the movie header selects alignment, both unstable instruction
constants and the DMC reload setting. The region must be NTSC,
internal CPU RAM and PPU palette RAM must start filled with zeros,
and the initial machine must come from power-on. Both commands
accept an absent palette key or `power-on.palette zero`. They reject
`power-on.palette blargg-nes`. The checker also rejects resets, a
second power-on and extra command bits, even after an early win.
The usual checks on peripheral support, header extensions and
optional ROM identifiers also apply. The CLI reports
`source=rnm-cycles` with a successful receipt.

Cycle zero is the first CPU cycle. A frame supplies its two inputs
just before any events due on that cycle. Only the last event at
a timestamp drives the pins. If there are no frame records, the
initial input is neutral and the last event stays in effect across
frame boundaries. This kind of movie ends immediately after its
last event cycle. Otherwise the last supplied frame sets the limit.
Success requires a completed frame within the movie. The checker
stops at the first such frame ending with all requested comparisons true.
It refuses to advance past `2^64 - 1` elapsed cycles.

A single cycle of Start on either pad counts even if the program
never reads that pad. A change overwritten at the same timestamp
never reaches the pins. A pulse on the final cycle of a frame
charges that frame, while a pulse on the next cycle charges the
following frame. The [tests](../tests/test_witness.py) compare the
cycle count, first Start and RAM against `ratnes run`. They include
a synthetic two-frame optimum and an earlier pulse raising the
price of that very same route to seven frames.

[`WitnessCycles`](../crates/lift/specs/WitnessCycles.antt) starts
with the byte-level `decode_movie` result. The checked Rust-dialect
code uses the proved RNM parser and calls `nes::watch::cycle` on each
supplied input. `Group` specifies the entire contiguous group of events
due now and why the group stops. `Steps` relates winning prefixes to
real cycle calls, including the test at every earlier frame end.
[`R1CycleSame.file`](../crates/lift/proofs/R1CycleSame.antt) proves
that even a replay without the observer cannot produce a different
first-win receipt from the same decoded inputs and boot.

[`R1CycleBracket.account`](../crates/lift/proofs/R1CycleBracket.antt)
expands a successful paired replay into uninterrupted console calls.
The length through the winning call is exactly the reported CPU cycle
count. The number of actual frame transitions and the inclusive Start
charge agree with both frame fields. `checked` gives the same
`R1Interval.Interval` as the frame interface. Its lower side allows
all legal cycle inputs independently of how a movie encodes them.
The host still checks optional file identifiers, the meaning of
extension strings and events on unplugged ports. The theorem concerns
the decoded input bytes. A conversion from any other movie format is
a separate step.

### Pricing a bounded gap

[`R1AgePlan.Local`](../crates/lift/proofs/R1AgePlan.antt) gives
the checks for one instruction window. A row names an age, a
Start flag, a lifted state and a price. It may cover a whole range
of ages. For every permitted window that stays within the age
limit, show that its cost covers the price, or give the next row
and pay the difference. Compute that cost on the whole event list
to distinguish ticks before Start from those after it. Separately,
check a possible final write without the cap or the closing tick.

`R1AgePlan.calls` composes these checks with the console simulation.
Its scale can carry fractional prices. At a strictly cheaper prefix
the proof obtains a live row with positive price, which supplies
safety even in a loop of zero-cost transitions.

### Keeping route choices consistent

A proof may price two ways to reach the goal separately. Adding the
minimum travel cost to the minimum wait can underestimate the cost
of both routes if the minima occur on different routes.

[`R1Suffix`](../crates/lift/proofs/R1Suffix.antt) lets terms share
a label describing the remaining path. At a goal there must be a
label of price zero. For every allowed step and **every** label
and price at its destination, exhibit a predecessor label whose
price is at most that price plus the step cost. This is a backward
condition. The source lower bound must hold for *all* of its labels.
The proof propagates the unpaid amount forward and never needs to
guess the route an input will take. State coverage and safety remain
forward checks even at a state with no labelled completions.

`R1Suffix.split` checks the same condition with signed shares.
The predecessor label chosen for an edge is common to the entire
sum. A producer can infer such labels by scanning samples in
reverse, but it must still prove the condition on every step and
handle every goal.

### Charging for a forced tick

[`R1Delay`](../crates/lift/proofs/R1Delay.antt) carries one extra
unit through a span of work. Start must already have occurred.
At entry the age plus the required remaining work must be at least
29,781 grants. On each continuing instruction the remaining work
can decrease by at most that instruction's grants. A tick clears
the mark. Without a tick the age limit rules out reaching the
normal exit with zero work remaining.

`R1Delay.step` charges that tick against the same budget used for
every other price change. To combine a marked loop with an
interrupt price, the loop proof must cover its entries, skipped
paths, exits and final writes. It must show that the interrupt
price does not also spend the marked tick. There is no assumption
about a program's route or the number of visits.

### Raising the bound on an old segment

A completed lower-bound check can stop at its price. It can leave
an unchecked transition on the very next frame. Comparing the
bytes of two source rows alone cannot justify a higher price.

[`R1Raise.extend`](../crates/lift/proofs/R1Raise.antt) uses a
stronger record of the previous work. Keep the nodes and the
one-step proofs, including nodes on straight paths. For each
present Start flag, its **minimum** cost plus one must be strictly
below the old price. Every concrete match also matches at that
minimum. The step costs at most one, so the old proof cannot have
stopped for lack of budget. Internal matches remain valid when
the true cost is larger.

Use a table local to the segment when producing that proof. A
positive exit must still cover the same state and Start flag,
with a price increase at least as large as the source increase.
`mapped` gives a sufficient test using the row layout and all RAM
constraints. An unused exit may be omitted from the local table
when the old proof is built. Dropping it from an existing proof
requires fresh evidence. Split rows, changed exits and segments
that run out of room can always be rechecked. This is a proof
interface. The file checker still checks every row.

### More than one forced tick

[`R1WorkPrice.console`](../crates/lift/proofs/R1WorkPrice.antt)
uses a count of remaining work in place of a separate mark for
each forced tick. If `k` is the elapsed age and `w` the required
work remaining, the extra price after Start is

```
floor((k + w + 6) / 29787)
```

Count at most seven grants per window, even if the window is longer.
A tick can discard at most 29,780 grants of age plus those seven.
The offset makes the first tick due at 29,781. Counting work without
allowing for the lost boundary window could make the price drop by
two on a single tick.

When the extra price is positive, prove that the remaining work
decreases by at most the counted grants. Leave one unit of the
window's cost unspent by the base price if it contains a tick.
At entry, with no extra price outstanding, the base may use the next
row's total. At a goal prove both base price and remaining work zero.
As with a single mark, safety and a possible final write still have
their own checks. The proof needs no assumption that every path
enters the same intervals or enters one a fixed number of times.

### Buying a stronger bound at a small set of transitions

[`R1Cut.All`](../crates/lift/proofs/R1Cut.antt) records a base
proof with an explicit graph of possible transitions. Each live
row must exclude the goal, establish safety and DMC silence, and
cover every step. This applies even when that row's base price is
zero. A row where checking stops must be terminal with both price
and correction zero. A verifier which silently stops at the old
bound cannot supply this premise automatically.

Write `p, q` for the base prices, `c` for the step cost, and
`k(i), k(j)` for corrections at the source and destination. If
`k(i) ≤ k(j)`, the base inequality still suffices. On every
decrease require

```
p + (k(i) - k(j)) ≤ c + q
```

[`improve`](../crates/lift/proofs/R1Cut.antt) returns another
complete graph proof, so the next correction can use the remaining
slack. `lower` yields the lifted bound and DMC silence.

One way to find corrections of size `D` is a directed minimum
cut. Force the start onto the high side and terminals onto the low
side. An arc whose certified slack is less than `D` cannot cross
from high to low. Weight the other arcs by the cost of rechecking
them. For several levels introduce one vertex per threshold per
row. Membership in a higher level implies every lower level.
An arc with slack `r` requires that a source at level `x` go to a
level at least `max(0, x - r)`. Finite capacities between equal
thresholds can minimize the sum of positive drops. This objective
differs from counting distinct changed arcs when drops vary.

[`R1Fees`](../crates/lift/proofs/R1Fees.antt) permits a sparse
representation on a shared graph. Assign each downward arc a
charge covering the drop, assigning zero to the rest. Prove each
positive charge fits the base slack for every transition it
represents. Compute distances from the start using the charges.
Clip distances to `D`, including unreachable vertices at `D`.
Subtract each clipped distance from `D` to recover a correction.

The proof uses just three properties of the distance labels.
The start has label zero, each terminal has label at least `D`,
and no edge increases the label by more than its charge.
Uncharged edges are part of this last check. The proof requires
neither a correct minimum-cut solver nor an optimal correction.
This interface does not infer any edge coverage from sampled runs.

### Changing the scale of a rounded price

[`R1Scaled`](../crates/lift/proofs/R1Scaled.antt) gives arithmetic
rules for comparing clipped rational potentials with different
denominators. The rules are independent of the certificate format.
All subtractions in the price evaluation truncate at zero.

Suppose the signed numerator is `(a - b) + (p - n) * g` and the
denominator is `g * d`. Supply nonnegative integers `u, v, r` with

```
a + g * v = b + g * u + r
0 ≤ r < g
```

Then the price equals `max(0, u + p - v - n) / d` with floor
division. The witness encodes signed floor division of the constant
term. Rounding a negative constant toward zero could raise the price.
For parallel terms choose the common reduced slope and use this
identity on each side. With second constant `w - z`, checking
`u + z ≤ v + w + k * d` covers every value of `p, n` at cost `k`.

For unequal slopes write the signed numerators as `A` and `C`
and the positive denominators as `s` and `t`. The sufficient test
is `A * t - C * s < s + k * s * t`. If the source exceeded the
allowed floor by one, even the largest possible target remainder
`t - 1` would force the difference to be at least the right side.
For affine numerators on a common interval, check both endpoints
after moving negative terms to the opposite side. The theorem uses
unbounded naturals. Any implementation must also check that its
arithmetic fits and that its interval covers every possible value.

### Arbitrary predictions and exact uniform repairs

[`R1Repair`](../crates/lift/proofs/R1Repair.antt) takes a proposed
correction `H` and lower and upper limits `L, U` on each vertex.
Both limits must satisfy the same edge rule as a correction. For
example, on a graph with nonnegative residual costs, a required
start price `D` and zero terminal prices, use

```
L(i) = max(0, D - dist(start, i))
U(i) = min(D, dist(i, terminals))
A(i) = min over j of (dist(i, j) + H(j))
```

An unreachable destination has infinite distance. Compute `A`
by a reverse shortest-path search seeded with the predictions.
The empty path is available, so `A(i) ≤ H(i)`. Given a tolerance
`d`, check at every vertex

```
L ≤ U       L ≤ H + d       H ≤ U + d       H ≤ A + 2*d
```

Then `clamp(A + d, L, U)` is a feasible correction within `d` of
every prediction. For sufficiency, any `A ≤ H` obeying the edge
rule works. If each `A(i)` comes with an attaining path, these
tests are also necessary. A single path can therefore disprove a
proposed tolerance. The graph must cover all transitions to give
a game bound. An empirical graph only measures the fit of a formula.

### Replacing a row during an interrupt

Keep the saved clear bit separate from the effective permission to
charge an interrupt. [`R1ArmCover`](../crates/lift/proofs/R1ArmCover.antt)
uses `armed = seen_clear && !inside`, where `inside` identifies a
protected handler prefix. A replacement row claiming protection
must receive a protected state. Its effective permission can only
decrease unless the new balance is known to be zero. For instance,
forgetting protection while retaining a set clear bit would turn
permission on. If Start has occurred and the vertical blank flag
is still set, that would add a unit of credit for free.

[`R1Quiet`](../crates/lift/proofs/R1Quiet.antt) tracks a lower bound
on time to the next tick together with the absence of a pending
NMI. The pending bit is clear on NMI entry. A positive time bound
excludes a tick. Masking IRQ and excluding writes that enable NMI
let the checker advance through a protected instruction when its
elapsed-time bound is verified. A status read clears the flag.
Rearming then requires the pending bit to be clear as well. These
are local obligations for a proposed shorter clock representation.
The executable checker still checks its existing event rules.

### Which features can predict a price

[`R1Features`](../crates/lift/proofs/R1Features.antt) gives
complementary witnesses for a fixed graph. Link every grouped
row to a vertex for its feature key in both directions, each link
costing the allowed error `d`. Keep every original edge at its
residual cost. For a requested start correction `D`, an augmented
path from start to terminal with original cost `c` and `n` switches
between rows of the same key forces `D ≤ c + 2*n*d`. A cheaper
path rules out every predictor on these keys at that tolerance.
A single switch can identify two rows a proposed formula must
distinguish. Several switches can expose losses even if no pair
of price intervals is disjoint.

In the other direction, supply distances obeying all original
edges and both directions of every added link. Start distance
zero and terminal distances at least `D` suffice. Subtracting
the distances from `D`, truncated at zero, gives a feasible
correction on rows and a predictor on keys. This is a test of
a specific graph and band of prices. It gives no impossibility
claim for a finer machine model or a different base potential.

### Lower bounds on the number of keys to refine

For a finite residual graph,
[`R1Packing`](../crates/lift/proofs/R1Packing.antt) asks how many
feature keys need extra distinctions before a requested correction
is possible. Follow residual edges and permit jumps between rows
with the same key. On a walk from the start to a terminal that
costs less than the requested correction, at least one jump must
use a key whose rows have different prices. Otherwise the correction
could drop by at most the cost of the walk. Thus any collection of
such walks with disjoint sets of jump keys bounds the number of
required splits from below.

For instance, supply `2k` walks and count visits to keys. If a set of
`k` keys is visited at most twice apiece and the other keys at most
once, at least `k` keys have to split. A solution with exactly `k`
splits has to spend them all within that set. This gives a way to
rule out small feature maps using a collection of paths. A matching
feasible correction still needs its own check on every edge. Neither
calculation makes the graph a cover of the machine.

### Half units for a temporarily stopped clock

[`R1Freeze`](../crates/lift/proofs/R1Freeze.antt) gives local rules
for changing between an active price on a periodic grid and a
paused price that includes a countdown. They apply to an even
positive denominator `2v`. Use half units `x = floor(N/v)` for
the motion cost and `z = max(f - a, 0)` for the countdown above
a cutoff. The paused price `floor((x + z)/2)` equals
`floor((N + v*z)/(2v))`. Adding two separately rounded terms
would lose a unit when both half counts are odd.

Suppose an active price rounds `floor(x/2)` up by at most
`m - 1`, where `m` is the period. Write `y` and `w` for the next
motion and countdown. For a step costing `k`, these sufficient
tests do not depend on the clock phase.

| Transition | Sufficient inequality |
| --- | --- |
| Active to paused | `x + 2*(m-1) ≤ y + w + 2*k` |
| Paused to paused | `x + z ≤ y + w + 2*k` |
| Paused to active | `x + z ≤ y + 2*k` |

For two active states it suffices to bound `x ≤ y + 2*k` and
show that the old price and the new price plus `k` land on the
same grid. The numerator test `N ≤ N' + j*v` gives `x ≤ y + j`
for any `j`. The caller must still justify motion, counter
changes, phase alignment and every exceptional transition for the
states being covered. These rules do not establish any particular
motion limit, cutoff, period or reachability invariant.

### Integer distance bounds with acceleration and pushes

[`R1Motion`](../crates/lift/proofs/R1Motion.antt) compares two
ways to bound progress on a stretch of charged steps. Distances
and speeds use a common integer scale. A step starts with speed
bound `v`, increases speed by at most `a`, and has ordinary
displacement at most `min(c,v+a)`. A push may cover up to `e ≤ c`.
The caller must prove these inequalities on the actual segment.
A different route, a jump in position, an uncharged move or a
change of speed cap needs its own argument.

When a push can also increase speed, bound progress in `n` steps
by adding `max(e,min(c,v+i*a))` for `i = 1..n`. If the remaining
distance exceeds this sum, no permitted next step can make it
reachable in the remaining `n-1` steps. Even a push on every step
is allowed. The proof uses an upper speed that can grow past the
cap, then clips the possible displacement.

A certificate can supply three counts `l, m, r` summing to `n`.
Require `v+l*a ≤ e` if `l>0`, and `e ≤ v+l*a+a` if `m>0`.
An upper bound on the sum is

```text
l*e + m*(v+l*a) + tri(m)*a + r*c
```

The producer can choose the crossings of the two caps. The checker
only needs the two inequalities, the total count and the identity
`2*tri(m) = m*(m+1)`. With fixed counts this is affine in speed.
All products here are mathematical integers. A finite-width checker
would also have to justify its arithmetic ranges.

There is a stronger result if every push preserves or decreases
speed. In this case it suffices to take the larger of `n*e` and the
ordinary sum with no pushes. The proof covers arbitrary mixtures of
the two types of step. Applying this shortcut without the extra
speed condition can miss progress from early pushes followed by
fast motion.

### Limiting the price by the time left

[`R1Deadline`](../crates/lift/proofs/R1Deadline.antt) combines a
forward lower bound `f` on elapsed cost with a candidate remaining
price `x` for a target `D`. Use `min(x, max(0, D - f))` at each
state. Start with `f = 0` and `x >= D`. For a transition of cost
`c` to values `g, y`, require `g <= f + c`. The usual inequality
`x <= c + y` is necessary only if `f + c + y < D`. The test uses
the prefix through this edge, even when the destination admits a
cheaper arrival by another route. The proof covers zero-cost edges.

The prefix can be an abstract estimate or the exact elapsed cost
carried as history. An observed timestamp on one trace cannot serve
as a lower bound for every arrival at a state. The plan still
requires safety and DMC silence at positive prices, zero at goals
and coverage of every permitted successor until the target is paid.

### A displacement with a speed cap after a push

[`R1Capped`](../crates/lift/proofs/R1Capped.antt) allows an ordinary
move with speed growth at most `a` or a push of at most `e` leaving
speed at most `b`. That last bound may exceed the incoming speed.
For `n+1` remaining moves, take the larger of `apart(n+1,v)` and
`e + apart(n,b)` from `R1Motion`. This takes two ordinary ramp
bounds regardless of the number of possible pushes.

To see why a later push is covered, compare `b` with `v+a`. If the
ordinary update leaves a speed bound at least `b`, the next push
is already covered by the first term. Otherwise that first ordinary
step cannot beat an ordinary step from `b`, so allowing the push
first covers the pair. When `b <= v`, `small` proves that adding
this option costs nothing at entry.

`preserve` allows a reserve for additional displacement. A step
must pay for any excess and its successor's reserve. The hypotheses
on speed still apply. A new source of displacement or a change of
velocity law needs separate justification before using the bound.

### Keeping track of slack already spent

[`R1Savings`](../crates/lift/proofs/R1Savings.antt) applies the
deadline test to just an improvement `D`. For a step of cost `c`
between base prices `h,k`, first prove `h <= c+k`. Define the
available slack `s = c+k-h`. Give each state a forward label
`f` and an extra price `x`. Check the following conditions for
the successor's label `g` and offer `y`.

* `g <= f+s`.
* If `f+s+y < D`, require `x <= s+y`.

The resulting state price is `h + min(x, max(0,D-f))`. An entry
with `f=0` and `x >= D` gets the full improvement. One way to
construct the label from a lower bound `t` on elapsed time and
the initial base price `a` is to clamp `t+h-a` between zero and
`D`. The `accrue` lemma pays the first condition from a prefix
step inequality. A direct proof of that condition works too.

An auxiliary bit may remember a predicate at entry into a region.
The `remember` update takes the previous bit, membership before and
after the step, and the new observation. If two histories reach the
same state with different bits, both must have covered successors.
The plan permits any ghost update that satisfies these obligations.

### Paying for lag without spending an NMI twice

[R1Surplus](../crates/lift/proofs/R1Surplus.antt) uses the same
armed bit, balance and allowed edges as R1Armed. The price available
on a step is the billed cost plus the old balance minus the new
balance. The equality in `exact` makes the intermediate balances
cancel over a path. The available price covers the old charge.

After Start, a tick pays at least one frame if the balance stays
constant or decreases. A tick that creates a new reservation pays
zero now. This matters in a long interval with NMI disabled. One can
prove that a tick must occur, keep the balance at zero through the
interval, then rearm at a state allowed by R1Armed. The step
obligations still cover ticks at every allowed position, including
ticks after the last status read. The result alone does not show that
any particular game has a forced lag frame.

The `combine` lemma connects this rule to R1WorkPrice. Divide
the net price of an instruction window between the handler estimate
and a surplus. If work is owed on entry, prove the work step and
pay its tick toll from the surplus. If no work is owed yet, the
handler estimate can use newly established work in the successor.
In both cases the effective price is the sum of handler price and
owed work, minus the outstanding reservation, truncated at zero.

### Choosing between two prices

[R1TwoPrices](../crates/lift/proofs/R1TwoPrices.antt) assigns each
row a lower price and an optional nonnegative increment. The path
carries one bit selecting the price. Given a current price `h` and a
step of cost `c`, take the lower successor price if it is at least
`h - c`. Otherwise take the higher one. The step fails if even the
higher price is insufficient.

The `least` lemma compares this update to any other choice on the
same sequence of rows. If the initial greedy price is no larger, it
remains no larger after each successful competing step. In particular,
on a fixed sequence starting at the same price, keeping separate
histories for more expensive choices cannot help.

This argument is about prices. Two machine states with the same
prices can still have different continuations. The table has to
cover each selected bit on the actual successor, and the next-step
proof covers every allowed event. A terminal state must have price
zero. These obligations also apply when a control variable or a
timer has been omitted from the price formula.

### Progress relative to a moving reference

[R1Scroll](../crates/lift/proofs/R1Scroll.antt) measures progress
on a scale of 80 units per step. Write `n` for position in
sixteenths of a pixel, `x` for its integer part in pixels and `s`
for a moving reference in whole pixels. The ordinary progress is

    2 n + 48 max(0, x - s).

This permits a step of up to 40 sixteenths when the excess over
the reference cannot increase. A step of at most one pixel can
instead leave the reference stationary or advance it.

During a temporary loss of tracking use

    2 n + max(0, 3 n + 5 r - 48 s).

For a displacement cap `d <= 40` and the next reserve `q`, choose
`r = max(0, d + q - 16)`. The `needed` function computes the
least reserves meeting these inequalities by working backwards
from zero. A change from whole pixels to sixteenths can add up to
45 units. On the first step, `d + q <= 7` covers that change.
Returning to whole pixels simply rounds down. Each step still
requires the stated bounds on movement and the reference.

The `before` and `cross` lemmas combine the distance bound with
an independent lower bound to an intermediate position. At the
crossing, the remaining distance estimate must account for the
farthest permitted overshoot. Transitions that violate the movement
hypotheses require a separate argument.

### Rounded travel with a changing speed limit

[R1Envelope](../crates/lift/proofs/R1Envelope.antt) handles motion
whose speed and displacement bounds depend on the previous and
next modes. At each step a table keeps some representative points.
A point covers one of the same mode if its position, speed and
remaining resource are all at least as large. A resource can, for
example, be a flag encoded as zero or one. Several incomparable
points may be necessary in one mode.

The transfer rule bounds displacement separately from the speed
stored after the move. It must be monotone in the covering order.
The checker obligation for a source position `x`, a travel bound
`v` in 256ths of a position unit and a proposed next position `y` is

    256 x + v < 256 (y + 1).

The strict inequality implements a floor after each step. Rounding
the sum once at the end can lose a tight bound. The next row must
also cover the speed, resource and destination mode. It suffices
to cover every allowed destination mode at each representative.

The `lower` theorem rules out reaching a target in at most `d`
moves when every point in layers zero through `d` falls short.
Checking the final layer alone would miss an earlier crossing.
The caller has to cover the starting point, allow every real move,
justify the bounds on each move and relate move counts to charged
time. A finite table, even an exact one for a proposed transfer
rule, leaves those game-specific obligations open.

### Replacing path history with a fixed price

[R1Static](../crates/lift/proofs/R1Static.antt) asks when a single
choice of the two prices works at each key for **every** edge of a
given graph. A worklist of implications suffices.

1. Start with the higher price at every destination where the
   lower source price exceeds the edge cost plus the lower
   destination price.
2. Whenever a key is marked high, repeat this rule from its higher
   price on every outgoing edge. Keep marked keys marked.
3. Reject if a lower source price, or a forced higher one, exceeds
   the cost plus the **higher** destination price on any edge.

A chain of implications certifies the necessity of a higher price.
If the marks agree in both directions with this reachability
relation, the test is sufficient and its assignment is pointwise
least. Cycles and zero-cost edges are allowed. To insist on a
particular initial price, use a fixed price for a separate initial
key and connect it by a zero-cost edge.

A failed test can also help refine an abstraction. An implication
chain may splice outgoing edges from concrete states sharing one
key. A finer partition has to separate at least one such join to
remove the contradiction, assuming the prices stay the same.
The argument uses the supplied graph. Completeness of its
transition cover, safety and the relationship to the target remain
separate requirements.

### When a state merge loses time

`R1Levels` considers a graph whose edge charges are zero or one. It
works with any integer price that satisfies the edge inequality and
depends only on a chosen state key. A path costing `n` has a visit at
every remaining cost from 0 to `n`. On a tight path the price at each
visit is the price at the destination plus that remaining cost.

Suppose two visits have remaining costs `t` and `r`, with `t > r`, on
paths of the same cost between the same endpoints. Giving the visits
one key lets the pricing argument combine the earlier prefix with the
later continuation. The price difference between the endpoints is then
at most `n − (t − r)`. This bounds how much a proof can show, even if
the combined path is physically impossible. In particular, a tight
price needs at least `n + 1` distinct keys along one such path. With
an allowance of `d` units, `distinct` rules out merging visits farther
than `d` units apart. The key must include any history on which the
price depends.

This gives a way to reject a proposed compression using just two
short path fragments. It says nothing about the number of independent
predicates required to compute a key. A small arithmetic formula can
still represent many distinct prices. A sampled route also cannot
establish that the graph covers all machine transitions.

### Keeping one price at an exact state

[`R1Peak`](../crates/lift/proofs/R1Peak.antt) gives a test for removing
history labels from a lower-bound plan. At each lifted state and Start
flag supply a price that dominates every one of its live prices and,
when positive, is itself live. An uncovered state can be priced at
zero. `compress` proves that those single prices form a plan with the
same goal, safety requirements and cost scale. It uses the successor
of the maximizing history and then increases the price at the next
state to the maximum there. `relax` also permits all cheaper demands.

This makes a useful combination rule. Given two proved prices for
each state, `better` can select their pointwise maximum even when the
better choice changes in the middle of a run. The proof requires the
same transition system, billing flag, target and units for both.

The identity of the state matters. If two different states share a
coarse key, the history that supplies its maximum may be unable to
take an edge available at the other state. Pricing that key once
requires checking the maximum against every outgoing edge of the
whole class. The path-fragment tests in `R1Levels` can exhibit the
loss from such a merge.

### Separate prices for the goal and the first exit

[`R1Boundary`](../crates/lift/proofs/R1Boundary.antt) combines two proofs on
the same lifted state, started flag and cost scale. `Within` supplies goal exclusion,
instruction safety, DMC silence and progress while a state remains in a chosen
region. Its step rule may assume that the successor also belongs to the region.
`Distance` independently pays for reaching the complement. It must cover every
lifted step while its price is positive. The region can refer to registers as
well as RAM. `before` proves membership for every cheaper lifted prefix.

`merge` prices each state by the smaller of the two prices. If a step costs
less than this amount, its remaining distance is positive, which discharges the
ordinary proof's premise about the successor. The two proofs can use different
history labels. They must use the same concrete edge, whose cost is counted once.
`lower` gives `GameBoundSafe` and `DmcSilentBound` at the smaller root bound.
No property of a continuation beyond first exit is needed. The two universal
step proofs remain obligations. Timing two selected routes cannot supply them.

### Keeping the earlier two-byte lower bound

[`R1Sandwich`](../crates/lift/proofs/R1Sandwich.antt) extracts two
facts from the same bracket. The movie reaches all three requested
values. Every legal frame end matching just the first two costs at
least the lower bound, **provided** `Header` holds. This premise
checks implication for the goals decoded from the certificate
bytes. A certificate that needs the level comparison cannot simply
drop it. Both frame and cycle inputs have this result.

With `R1Upper.Goal`, the first two tests are mode and world. A
temporary match can make a lower bound harder to prove. It cannot
invalidate a proved lower bound. For a different definition of a
finish, `transfer` states the two remaining obligations. Every
cheaper legal finish must match mode and world at its frame end,
and the particular replay must finish. The definition may inspect
the execution history. No converse about arbitrary RAM, first-hit
assumption for the broader event, or level restriction on competing
finishes is needed. An event sampled inside a frame would require
its own relation to the clock.

### Two prices in a bonus room

`R1Room` gives local arithmetic lemmas for a candidate 21-step price grid.
Let `q` count elapsed timer steps, `b` the displayed countdown as an integer,
`r` its subtimer, `u` a remaining travel estimate and `w` the phase. Under
`q + r + 24b = 9600` and `0 ≤ r ≤ 24`, `linear` turns the comparison

    850 + w + floor((u + 47 - r) / 24) ≤ b + q + u

into `24(451 + w) ≤ 23(q + u)`. The shifted floor handles `u = 0, r = 24`
without signed division. For `13 ≤ w ≤ 17`, `window` reduces it further to
`472 + w ≤ q + u`. The disjunction of this timer test and `1619 + w ≤ h + q`
is preserved when the phase does not increase, the clock advances by the
edge cost, and neither the base estimate `h` nor `u` drops by more than that
cost (`keep`).

`band` and `follow` use the two prices `1619 + w - q` and `1640 + w - q`
before the first reaches zero. At constant phase the greedy label is unchanged.
For a unit exit from `h + q - w` equal to 1598 or 1619, assume `u ≤ 1`,
destination base `z ≥ 1126` with `z = h - 1` or `z ≥ h + 20`, and a destination
increment `f ≥ 21`. In the phase window above, `leave` pays the low price.
For the high price, the preserved disjunction suffices except possibly at
`h = 1127, u = 1, z = 1126, f < 42`. At level 1598 that case is genuinely
short (`corner_fails`). A generator must still prove the premises along the
actual edges, justify entries and any change of phase, and handle this case.
These lemmas assert no game reachability, elapsed time, or console bound.

### Two-step descent and the room clock

`R1Passage` proves a way to mark the high price on part of a cut. The
producer supplies an entry predicate, all implications between rows, a
descent predicate and a settled region closed under those implications.
Settled rows are marked. A descending row is marked only with entry evidence
or an incoming edge from another descending row. `seed` and `advance` reduce
closure to the first step at each entry, a two-step check on descent and
one-step closure once settled. The predecessor need only meet the descent
test. Supplying an arbitrary history bit would lose the two-step guarantee.
The producer must still exclude every forced low row from the marked set.

One candidate for the settled region combines `R1Room.Need` with a late
region. Use `q = 384 + t` for elapsed time in the room. After landing the
latter region requires `t ≥ 34`, `y + 4t ≥ 312` and `y + 3t ≥ 273`, with
height measured downward. `climb` allows a decrease in y of up to four
per charged step, reduced to three at y at most 156. Apply it only on
interior steps that still need the late region. A free step needs its
own closure check.

The proposed transition out of that region has a useful test on the
source alone. In units of 1/4096 pixel, `approach` applies
`R1Motion.envelope` twice. At x at most 51 with subpixel byte s, reaching
194 + 176/256 takes at least eight estimate steps at the speed cap of
10,240. Charging the first eight at acceleration 456 gives
`107868 ≤ 512x + 2s + v + 1280u`. With `50 ≤ x` and `v + 2s ≤ 6747`
this forces `x + u ≥ 110`. If `3x + y ≤ 288` then `x ≤ t + 5` and
`q + u ≥ 489`. Hence `handoff` proves `Late` for phases through 17.

These are sufficient conditions on a proposed cut. The code does not
assume these speeds, heights or routes on a console. Coverage, motion
and the relation to real steps still have to be proved or checked for
the particular certificate.

### Reusing internal steps and recording the cost of each exit

[`R1Relay.reuse`](../crates/lift/proofs/R1Relay.antt) lets a checker
keep a worklist whose steps stand independently of the source price.
Every concrete match must be safe and exclude the old goal. For every
legal event the next state must match an internal node or a recorded
exit at a proved minimum cost `d`. This includes self loops, both
Start flags and any enabled tick. `inside` handles a straight step
with only internal successors. It needs no price comparison.

For a new entry, prove that its states can start the same worklist,
check the goal implication and the DMC requirement, and fund each
recorded exit. Either `d` pays the new price in full, or a matching
new member must pay the remainder. Index equality and hash equality
alone do not prove this. A release table can name only the exits
that were actually used if its coverage was proved when the steps
were checked. It can also retain a conservative superset.

`from-node` converts an old one-step proof if the minimum cost
in every present lane is below the old price even after a possible
charge. The pre-Start lane reserves one for an instruction that
presses Start. In the started lane only a tick can charge one.
A positive minimum delay rules it out. In this conversion `Due`
includes all possible positive old targets and `from-exits` accepts
the same mapping as `R1Raise`. An old proof that could have stopped
early cannot use this conversion without further evidence.

The result is `MemberClosed` for one new entry. The new table still
needs its structural, initial and remaining member checks. This is a
proof interface. The executable checker continues to visit every row.

### Two comparisons for a change of acceleration

[`R1Speed`](../crates/lift/proofs/R1Speed.antt) uses a velocity estimate
`v(j) = a + g j + b min(j, r)`. The base acceleration `g` is shared.
Initial speed `a`, extra acceleration `b` and its duration `r` may
all change. For the successor estimate `w` with duration `s`, prove

```
w(0) ≤ v(1)
w(s) ≤ v(s + 1)
```

On the interval from zero to `s` the successor is affine and the
shifted source is the minimum of two affine functions. Both source
lines dominate at both ends, hence throughout the interval. Beyond
`s` the successor has only the base acceleration. `below` proves the
result for every index, including zero durations.

`preserve` rounds each velocity down by a positive scale, applies a
cap and sums the displacements. If the source cannot reach the finish
in the allotted steps and the actual move fits the rounded, capped
`w(0)`, the successor still falls short with one fewer step. When
the speed cap alone suffices, `distant` needs no comparison between
profiles. A producer must check the displacement, clock, coverage
and goal conditions on its transitions. The estimates do not
specify any particular game's physics.

### When the binary price choice matters

[`R1Ramp`](../crates/lift/proofs/R1Ramp.antt) uses
`f(t,b) = min(cap, max(0, top − t − b))`, where `b` is zero or one.
Zero selects the higher fee. Consider an edge with the index advancing
by `k` and a budget of `k` fee units. Define the active interval by
`t < top ≤ t + cap`.

The inequality `f(t,b) ≤ k + f(t+k,d)` fails exactly when both
indices are active and the choice changes from zero to one. In that
case the loss is exactly one unit. This includes the boundary at a
saturated high fee. The characterization concerns the specified fee
budget. A larger actual budget might cover a lost unit.

`from-cut` uses `R1Passage.advance` on edges between active indices.
The producer proves that a high source has the required mark and
that any marked active destination receives the high fee. `entry`
handles the first mark. `scale` converts the fee bound to
`R1Correction.Pass` when the base edge supplies the corresponding
slack in physical units. `price` gives the resulting total inequality.

For other regions, `move` handles simultaneous changes in the raw
affine expression and the cap. A lower cap can be justified by the
raw expression when the old cap is too loose. A discontinuous cutoff
needs a separate payment on the crossing edge, as in `drop`.

### Separating competing itineraries

`R1Itinerary.classify` reduces a route claim to local checks. Each allowed
step observes both endpoints and the event of the actual lifted run.
A monitor may keep its index on an internal step or advance on entry to
the next stage. Its end predicate specifies when the word is complete.
The choice of observations matters. An intermediate register update,
a restart, a return from a side room and an actual new stage need not
mean the same thing. A producer must justify those distinctions.

Every step that still owes time must either extend the accepted prefix or
enter a separate proof for the entire continuation from that exact state.
The departure step pays once. The second proof includes any later return
to the prefix, as well as wins reached before returning. An unpriced
departure can be left open only once the full threshold has been paid.
The split still checks instruction safety and sample DMA at every cheaper
state. Reaching a goal while following an incomplete prefix is an
obligation too.

At threshold `d` the result says that every cheaper winning lifted run
has an accepted itinerary. It permits ties at `d`. To exclude ties on
other itineraries use `d + 1` for the classification. An independent
lower bound on accepted runs gives the usual lifted safety and lower
bound by `R1Itinerary.lower`. Neither the monitor nor a bound on the
competing paths for a particular program is supplied by this lemma.

### Projecting a putative faster console victory

`R1Contest.separate` packages just the conclusions needed on cheap
lifted paths. On every such path the guard holds, and a win implies
acceptance by the itinerary monitor. `R1Contest.console` then takes any
legal series of console calls with a cheaper frame-end victory and
produces a lifted run. The run carries the itinerary proof, wins on
the three tested bytes, agrees with the final RAM outside the stack
and costs at most the actual console price. The simulation uses an
empty goal for its safety argument. It requires no bound on accepted
runs to construct the witness.

This is an existence statement about the projected run. A monitor
that reads intermediate fields still needs justification if it is to
describe a particular sequence of frame-end observations. Agreement
on the final RAM alone cannot give agreement at every previous frame.
With an independent lower bound on accepted lifted runs,
`R1Contest.lower` gives `R1FrameBound.All`, the console premise used by
the frame and replay results.

### When to check an extra fact

A coarse row may admit many residual prices. In `R1Activation`, an
assertion indexed by `x` is needed only when the residual exceeds `x`.
For an edge of cost `c`, a target assertion at `y` first matters at
source price `c + y + 1`. Check it once there, with precisely the
source assertions at indices up to `c + y`. Skip the check if that
first price exceeds the row cap. For a fixed transfer of static facts,
`necessary` and `sufficient` show equivalence to checking every
residual price up to the cap.

This allows a precise claim about a role to be inherited from a
different slot. A higher source threshold leaves a gap above `c + y`
through that threshold. Another proof must cover that interval or
exclude those demands. A copy, exchange or return cannot simply
forget the claim. `plan` keeps the goal and safety checks at every
positive price, takes the full residual through a free edge and
charges a paid edge only once.

### Paying for an ordered subsequence

`R1Subword` allows the monitor to retain a list of marked steps in
order, with arbitrary gaps. Different successful histories may select
different lists. When working backwards, a step can either leave the
list alone or prepend one observation on that very step. Both cases
check the available balance. An unused step may add its elapsed cost
to the balance, and a marked step must also pay its fee. This prevents
two overlapping intervals from both contributing the same time.

`extract` gives an actual ordered subsequence and bounds the sum of
its fees by elapsed cost plus the initial balance. When all unwanted
lists cost at least the threshold plus that balance, `remaining`
finds a retained list in every cheaper accepted run. Its observations
need not be consecutive. Any further bound on that list must still
allow the intervening play and any state changes it can cause.

### Rechecking only close intervals

`R1Critical` splits an elapsed time argument into two passes. Choose a
prefix price `p`, a phase reserve `r` and a window `w`. At each cut,
earned progress is `p − r`. First prove that its rise across **every**
interval is at most the interval cost. `screen` shows that an interval
with at least `w` to spare pays that much extra on the whole trace.
With prices in multiples of a period and a one-period window this
leaves only intervals meeting the target number of periods exactly.
The proof compares sums directly, including when a reserve decreases
or the change in progress is negative.

`bound` checks that the spare amount suffices at the endpoints. The
remaining obligation concerns the very same trace with every interval
close to its floor. A joint argument can use correlations across cuts.
Alternatively `local` checks an additive correction only on close
intervals. The correction can go down on a return. The two passes
must use the same partition. Combining separately rounded pieces from
different partitions would require another proof of the carry.

This result takes a covered trace as input. Its caller still needs to
cover starts, returns, unexpected exits and early goals, and to justify
the elapsed costs of the intervals.

### The first departure from a proposed route

When ruling out a different route, the time allowances before and
after a departure can differ. `R1Diversion.Prices` uses a lower
bound `pre` on the accumulated cost of a retained prefix and a
lower bound `post` on the cost of finishing. Work on a monitor that
already covers all cheap wins. For a retained step, propagate `pre`
forward. At a departure require that `pre`, this step's cost and the
successor's `post` together pay the threshold. Propagate `post`
backwards on **all** monitored steps. This includes every return and
later departure. At any accepted finish `post` must be zero.

`restrict` then gives a narrower `Short` for `R1Contest.console`.
The same steps, states and monitor transitions satisfy the extra
restriction. No lower bound for a complete retained run is needed.
The caller must define retention precisely. For example an ordered
subsequence alone is insufficient to require consecutive visits.

### Consecutive visits, including the last interval

`R1Records` observes an actual lifted step. Label zero is silent.
Labels from one through `last` are the proposed ordered visits. Give
any unrecognized visit a label above `last`. The retained word may
repeat the current visit and take silent steps. It must reach each
new rank in order and finish at `last`.

Start an interval when a new highest rank is first reached. A return to
a lower rank or a visit outside the list sets a flag. It neither starts
a new interval nor discards time. At the next record, pay the rise in
prefix price. Any skipped rank or outstanding flag also requires a
surcharge. Close the current interval at the actual end, charging the
last price rise even when the ending arrived before an expected visit.
This final check also catches a detour after the last ordinary record.

`enforce` returns a `Short` usable by `R1Contest.console`. The surcharge
need only cover the gap between the desired bound and the total of
the ordinary rises. This does not assume a lower bound of the desired
size on the proposed route. The observer must distinguish all visits
relevant to the claim. For each allowed cheap win the caller must prove
the interval obligations, including all possible early finishes. The
theorem places no restriction on where the program can go between
observations.

### Local tests for a level skip

`R1Permit` reduces the path premise of `R1Records` to local obligations.
Keep the record `i` and departure bit. The other witnesses are a permission
`q` and a credit `h`. Credit estimates the sum of the prefix price and
the age of this interval from below. It can rise by at most the actual
cost of a step and starts afresh at most at the price of a new record.
Discounting excess credit is always sound.

Use a table `need j` for the least permission enabling destination `j`.
One common choice is `j - 1` except at designated branches. The
permission can change on an unobserved step, including a restoration.
`Held` requires the current credit to cover the full price, with
surcharge, of every higher destination enabled beyond the current
record. This is equivalent to covering the maximum of these prices.
There is no such cost when the permission is at most the record.

At each higher destination and at the end, `Gate` accepts either the
full price or an enabled destination. In the latter case `Held` covers
destinations needing more than the current record. All others must
be clean adjacent visits paying their ordinary price, or use the
full-price alternative. Thus an exceptional branch can be priced
without ruling out the existence of any particular transition.
The end has its own permission and price, including at the initial
state. The caller must prove the rules on actual lifted steps in
the incoming cover. No inferred permission table or observed run
establishes those rules by itself.

### Matching a sequence of RAM observations

`R1Visit.Reader` observes pairs of RAM states. It must be silent
on unchanged data and invariant under changes to the stack page.
The emitted labels form a list with the most recent first. Repeated
visits are retained. `ordered` converts an accepted itinerary on
one lifted execution to an ordered word for that same execution.

A tick changes no RAM. Each projected CPU operation contains at
most one event other than ticks. Its entire contribution to the
word is therefore one test of its two endpoints, including when
the closing tick is omitted. `join` explicitly constructs the
concatenated path with the required word. Agreement on initial
and final RAM alone would not imply this property.

`FlightFrom` records a lifted path starting from a specified state.
The ordinary `Flight` takes `l_power_on` as before. For a different
start, both the initial alignment and a bound for paths from that
start must be established separately.

### Reading the actual sequence of calls

`R1Observed.project` lifts a particular execution of the public cycle
contract, including its final call. The word on the console side uses
the intermediate RAM values of that execution. The returned lifted
path has the same word, agrees on all non-stack RAM at the closing
frame and costs at most the pre-closing price. This holds when the
price is below the supplied threshold. It requires safety below that
threshold, an aligned launch and the component simulation.

The proof carries a path with the word of the prefix. Stalls and
unfinished instructions cannot emit a label. Retiring steps contribute
one comparison of the two RAM states, even if there are ticks in the
lifted block. The final step uses the shorter prefix from `R1Step`,
so a normal instruction writing on that cycle is still visible.
The construction never replaces the supplied execution with another
one reaching the same final state.

### Classifying a console movie

`R1Route.classify` concludes an equality of lists for every winning
console movie priced strictly below the threshold, including first
wins. The left side reads the supplied call history and coalesces
adjacent copies. The right side lists the proposed visit ranks from
`last` down to one because the list stores the newest visit first.
A return to an earlier rank after an intervening visit cannot vanish.

The supplied `Short` must use the same observer. `reader` builds one
from a label on RAM that ignores the stack. When the label changes it
emits the new value, skipping zero. It does not emit an initial value.
Use a silent initial label or account separately for an initial visit.
A genuine departure needs a positive label, including unexpected
destinations. Treating every unrecognized state as silence would
prove only a statement about the remaining visible visits.
The result does not exclude a time saving that preserves the word.

### Bounds between frame ends

`R1Moment.checked` applies the visible goal of an accepted V1
certificate after **any** prefix of legal console calls, including
an empty prefix. It also covers observations between abstract
checkpoints, during a stall or part way through an instruction.
It needs a certificate against the particular goal being observed.
Checking just the printed entry rows would miss intermediate states.

The price here is the number of completed ticks from power-on, or
the number of billed frames plus one for an open started frame on
the Start clock. This latter budget can exceed the frame-end price.
For a bound on a winning frame use the separate closing-cycle result
in `R1PriceAt`. The same stack-page restriction applies in both proofs.

### Naming visits from two visible bytes

`R1Keys.observe` reads two RAM bytes under a user-supplied list of visible
activation tests. A listed pair gets the position of its first occurrence,
starting at one. Inactive observations get zero. Every missing pair gets
one more than the list length. `lookup` and `within` prove that an active
observation with a code in range really names a pair in the supplied list.
The table does not assume any constraints on the bytes themselves.

`R1Listed.check` specializes the console projection to a table. Under
`Short` and an inactive initial state, every active observation on a
winning movie below the limit has a listed pair. This includes the
closing call, adjacent copies, and markers between frame ends. The
application must still justify its definition of a visit, cover the
relevant initial states, and establish `Short`. An unobserved detour
that never satisfies the activation tests is outside this conclusion.

### Changing both controller shift bytes at launch

`R1Seeds.checked` reuses the members of an accepted V1 certificate
for alternative lifted launches. Both shift masks at the initial row
must be zero. The original launch match supplies the start bit, all
other constraints and the fact that the masked shift values are zero.
Every pair of bytes then matches at the same price. Subsequent rows
are checked in the normal way, including any reads before the next
controller latch. Acceptance with a narrower initial row is insufficient.

`R1Seeded.lower` applies this result to winning movies on the
corresponding NES. It replaces only the two stored shift bytes of the
ordinary launch, then uses the actual console execution from that
state. It still needs a goal implied by the victory predicate. The
unchanged startup model and the upper witness remain separate.
This is a bound for a larger family of modeled initial conditions,
without a claim about how a specific controller powers up.

"Implied by the victory predicate" is a real limit: `R1.victory` has
three tests, the third of them for World 8-4, so `R1Seeded.Bound` and
`R1Segment.lower` say nothing about a movie that finishes elsewhere.
`R1Shifted` has the wider statement. `R1Shifted.lower` takes the
`Chain` that `liftcheck` proves with `initial_shifts=any` and gives,
for every pair of shift bytes, a bound on every legal run at whose
frame end the listed goals hold, whichever goals those are;
`R1Shifted.single` does so for one certificate. The goals must lie
outside the stack page, as `liftcheck` demands anyway.

### Combining independent checkpoint bounds

`R1ByteMask.unite` takes eight lower bounds on single-bit conditions
at one visible address, with a common activation predicate and clock.
When that predicate holds below the limit, all the bits must be zero.
The byte-width premise follows from the lifted path and the initial
RAM. A zero mask on the high bits of an unrestricted natural number
would not have implied that its value was zero.

`checked` allows a separate accepted certificate for each bit.
The query must imply the checked goal. The eight proofs need not use
the same abstraction or partition. An application can also supply
`GameBoundSafe` directly for the nonzero test.

`R1MaskListed.prefix` turns two such bounds into a statement about
the entire supplied sequence of physical calls. Every active key on
a cheap prefix is the single pair of zero bytes. `movie` handles
a winning movie with that same restriction. It checks the closing
observation using the frame-end theorem. A cheap score by itself
does not imply a cheap budget after the tick. A larger table would
need a joint restriction on the pair to prevent mixing the first
byte of one entry with the second byte of another.

### Extending a checked table after its last member

`R1Append.extend` reuses all the members of an earlier accepted V1
certificate when the identical member records remain at identical
indices and the effective RAM table is unchanged. A new goal must
imply the old goal. A new requirement for sample DMA silence must
already have held for the old check. Both certificates concern the
same program. The proof transports zero, split and stepped rows.
Old rows may still refer to any of the old rows, including themselves.

The new initial member and bound may differ. The enlarged table
needs structural validation, an all-states check, initial coverage
and `MemberOk` for every appended index. Copying a header, a digest
or a previous acceptance line supplies none of these. The theorem
uses the old table's acceptance proof, with a stronger type than a
bare numerical bound. The standalone command still checks every row.

### Requesting a bound for all initial controller shifts

The V1 lower-bound command accepts `--expect-shifts any` with raw or
packed data and either worker count. Success adds `initial_shifts=any`
to its usual output. The default command and output are unchanged.
Requiring this option for a certificate with either mask nonzero, a
different version, a duplicate option or a value other than `any`
fails. A vacuous bound is still vacuous.

`batch.free_shifts` checks the parsed initial member before the two
lanes process the same immutable plan. `batch.conclude` retains the
ordinary result and additionally supplies `Uniform` under the two
mask checks. It includes the accepted table, its two masks, goal,
clock and DMC requirement. `R1Seeded.claim` uses this evidence with
the implication from victory to the certified goal. The shift bytes
are unconstrained only at launch. The theorem keeps the standard
strobe, output-enable and controller timing and leaves every other
power-on hypothesis intact.

### Periodic countdowns

`R1Periods.prepend` extends an existing `R1Potential.Plan` with a region
whose remaining price is `max(0, phase + periods * p - offset)`. Each
observation may have several valid descriptions. A suffix credit may be
included in the phase before truncation. For an internal step, bound the
number of periods lost by a wrap count and pay for the same wraps in the
phase comparison. These tests use the actual `tick_cost`, including a zero
charge on an unbilled event. The period, observation relation and offset
are supplied by the proof author.

A step leaving the region has to cover its remaining price with the
original plan or pay the entire balance on that step. Every positive row
must establish safety and exclude the goal, including intermediate
updates. The construction gives no period or reachability fact for any
specific program.

### Checking a route at frame boundaries

`R1AtFrames.classify` observes post-cycle RAM when the console's frame
counter changes. It includes the closing cycle. The reader returns zero
for silence, ranks one through the last stage for the proposed order,
and may use a larger rank for any unexpected sample. The word is stored
in reverse order. Only consecutive equal observations collapse.
A transient between two frame ends need never be sampled.

The forward rule can charge a different suffix for any mismatch,
including a return to an earlier stage. The suffix must stay covered
and any win there must pay the whole threshold, even on the transition
into it. A cheap finish on the proposed route must have reached its
last rank and paid the specified lower bound. The clock is first Start,
including a press on the last call. These obligations use actual cycle
postconditions. They apply to varying inputs within a frame and do not
require a relation between the first observed marker and Start.

The theorem is conditional on those local rules and an initial
invariant. A proof for one reader says nothing about a different
definition of a visit without an additional argument.

### Prices at a paid certificate member

`R1Residue.stage` sharpens a continuation bound at an actual
`R1Stage.Member`. A separate finite table condition covers every
member compatible with the started clock above a chosen cutoff.
Its RAM slice has to name an exact byte. The member price must be on
the grid selected by that byte plus an offset, or one unit higher
when an explicit exception predicate allows it.

For a known lower price `k`, find the first point `x` on the first
grid at or above `k`. The second residue can undercut `x` only at `k`
itself. Any higher price on that residue has a predecessor on the
first grid at or above `k`. A request must account for the exceptional
case and both sides of a wrap. The theorem uses natural equalities,
so even a representative greater than the member price is allowed.
It gives a full `Stage` with the new lower bound and the same safety
guarantee below it. Ordinary certificate acceptance alone supplies
neither this table condition nor membership at a chosen event.

### Reusing a worklist up to its last paid edge

`R1PaidEdges.extend` handles the boundary case left by `R1Raise.Room`.
For each of the two clock states it keeps the old minimum when that
minimum is strictly below the old price `h`. The proof clears the
other lanes in a mathematical copy of the worklist. Any concrete
match at a larger cost can be considered first at its lane minimum.
This preserves the original safety, DMC and goal tests before `h`.

If the next cost remains below `h`, use the old transition and cover
its positive exits at the required increase. A first step reaching
`h` needs new evidence. It must still match a retained internal
state, or its **actual** successor must satisfy a predicate funded
by a new member at the requested increment. A previously accepted
certificate alone does not contain that evidence.

Once the clock is started, only a tick can make this crossing.
`only-tick` requires the pre-Start case to have been excluded or
shown unable to reach the threshold. `tick-row` uses an abstract tick result and a
full-state member match. `tick-loop` handles ticks already covered
by the same node. These lemmas return ordinary closure obligations.
They change neither the verifier nor the on-disk format.

`shut` excludes a crossing when the delay is still positive or
enough credit remains. `bind` lets a saved post-state descriptor
select a member of another table. The new member must cover all
the old states, preserve the clock and provide the new price.

### The frame after a mismatched marker

`R1Later.wrong` applies two nonzero-byte exclusions at a completed
marker on a legal power-on history. If the observed key differs from
the singleton zero pair, a positive threshold `d` has already been
paid. In particular, Start has occurred. The first following input
reserves another unit on this clock, even when that input releases
Start. Thus the price at a strictly later frame end is at least
`d + 1`. This includes a later winning sample with no intervening
markers. A mismatch on the very same tick as the event being priced
does not qualify. The proof uses the actual raw prefix and suffix
and requires no relation between their button choices.

### An event on a short prefix

Suppose the original table proves a Start-clock lower bound `T`.
Set a deadline `B < T` and a continuation price `D`. Keep the table
and change only the list of goal clauses to describe an event.
`batch.Watched` requires the ordinary member checks for this second
list at each row of price `h` with `T ≤ B + h`, except when the row
requires Start and `D ≤ h`. This is a partial check.

`R1Detect.fixed` and `R1Detect.wide` apply at **any** matching point on
an actual L prefix billed `n ≤ B`. Then `0 < n` and any continuation
to the original goal costs at least `D + 1 − n` more, with the usual
instruction safety guarantee up to that price. The second theorem
also allows arbitrary initial controller shifts with two free masks.
A run that never visits the event has only the original guarantee.
The partial check alone proves neither an unconditional increase in
`T` nor that the event must happen.

The proof follows each input and tick, including internal worklist
nodes. Before a sufficiently expensive started row, an active node
with local cost `k` satisfies `T + k ≤ n + h`. A goal test for the
event there would force `h ≤ k` and contradict the deadline. The
other case preserves the ordinary continuation bound at every step
after entering the started row. Splits progress by increasing index.

The lower-only V1 command accepts one extra observation. Supply
all three options together. For example, the synthetic counter test
can ask whether a count of 42 occurs by bill zero.

```sh
liftcheck ROM CERT --observe '0000&FF=2A' --observe-through 0 --observe-price 2
```

`--observe` uses the masked conjunction syntax of `--expect-goals`.
`--observe-through` is the inclusive deadline `B` and `--observe-price`
is `D`, the price required of a started row. Both are decimal unsigned
32-bit integers. The original table must use the Start clock. Supply
`--expect-shifts any` to require coverage of both initial shift bytes.
For a packed table, pass `--blocks PAGES` as usual.

The output retains the original goal, flags and lower bound. It adds
`event=... through=B conditional_l_min=...`. The last number is `D+1`
in widened arithmetic. `R1Detect.surveyed` proves this lower bound
on total L cost if the event occurs by the stated deadline and the
original goal occurs then or later. A run can miss the event entirely.
The statement makes no claim about the cost of reaching the event
alone beyond the positive first charge. Transferring the conditional
bound to a console requires a matching projection of both observations.

`batch.observe` runs after both lanes succeed. It checks the temporary
goal list on the same plan, including the same raw or packed RAM data,
and restores the original list before producing the claim. Checks of
selected rows include all relevant internal worklist nodes. They
can conservatively reject even if an offending node is unreachable.

### The preceding physical frame

`R1Previous.previous` extracts the previous completed frame from the
actual console inputs at any sample billed at least two. The proof
retains the exact order of the inputs. It shows that the previous
bill is one less and Start was already observed at that boundary.
From there to the new boundary, including the closing CPU call, there
are exactly 29,780 or 29,781 calls. This uses `R1Length.whole` on
one interval. It includes stalled calls and allows arbitrary legal
changes in the inputs.

Given a bound `d ≥ 2` for a RAM event, `R1Previous.raise` reduces
the next unit to excluding the equality case from a predecessor
at `d − 1` that does not yet show the event. A proof of that
exclusion has to include a possible write at the very last call.
Measured delays in particular movies do not establish it.

### Backward deadlines at actual frame samples

`R1Bands.classify` tests an ordered list of gates. A gate is a RAM
predicate, a strict deadline and a required rank through which the
previous block must have progressed. Samples carry their actual bills.
The first match belongs to the following block, even in a tie.
Each search starts at the preceding match. Nested gates therefore
select the first matching sample of the whole movie for each predicate.
An absent crossing puts the entire remaining word in the previous
block and prices the empty tail at the actual victory bill.

For each block, a timely right endpoint must imply both a timely
left endpoint and the required progress of the compressed word.
The final endpoint is victory. Chaining these duties backwards gives
the exact word on any sufficiently cheap movie. A jump across two
gates in one sample creates an empty block. The block must still
justify all of its required ranks. The duties need proof, including
when no marker is ever reached.

Use one common set of gates on several readers to impose independent
conditions on the combined sequence and its individual projections.
Reserve zero for silence. Give an unrecognized observation a nonzero
label outside the accepted range so that it remains visible.

### Continuing a selective event check on the console

`R1Resume.later` uses `R1Upon` to switch from the original table bound
to the stronger event bound in the same raw history. Given an accepted
Start-clock table of threshold T, a watched prefix through B < T and
a paid price D, suppose a console prefix *strictly below* B completed
charges satisfies the observed RAM tests. Any continuation to the
original goal at a later frame boundary costs at least D + 1 in total.
Both observations must respect R1's agreement off the stack. The prefix
may stop inside an instruction. The extra unit of margin at B covers
the reservation for the following call. A goal already present on the
observed boundary is handled by the original bound.

The proof carries the input-dependent open instruction through the cut.
Afterwards it only needs safety on extensions of the particular lifted
prefix that reached the observed RAM, including the final RAM effect
before a closing tick. No suffix is restarted from a RAM snapshot. No
occurrence of the event, or exclusion of unobserved routes, follows.

### Necessary checkpoints on a lifted run

`R1Checkpoint.Passage` is a relative claim. Let `T` be the header price. Each
positive row has to pass its usual closure check or carry both a forced
started bit and the stated checkpoint condition. On any particular run of cost strictly
below `T`, either a skipped row matches an actual state on that same run or
the final state is safe and fails the goal. The cut records the complete
lifted state, its member, and the positive prefix bill. The prefix includes
both endpoints. This allows the first observation on the winning step.
The result requires neither eventual progress nor a bound on the length of
an unpaid prefix. It allows arbitrary departures after a match.

`fixed` uses the ordinary initial shifts. `wide` requires an additional
mask check and covers each pair of starting bytes separately. `close`
shows how to recover a global lifted bound up to `T`. For every early cut,
supply a stage covering the same state with its remaining bill, and show
the requested finish implies the header goal. Being a cut does not itself
establish this continuation claim.

`R1Necessary.necessary` needs the lifted exclusion and safety result
only on prefixes whose observation log is empty. The proof uses it at the
actual state of the suspended operation. `R1Observed.last-checked`
finishes the last frame on that window, including a final write on the
closing call. The old unconditional interface is preserved.

`R1Required.calls` applies the open certificate when each cut implies a
RAM predicate unchanged by differences on the stack page. On the very
same sequence of physical calls, any cheaper matching frame must have a
checkpoint at launch, after some earlier call, or on the closing call.
The predicate is visible at CPU-call resolution. Claiming a visit at a
frame boundary requires a separate argument. A temporary observation
between frame ends need not persist.

### Frame-end keys on a verified witness

Append `--visits MASKS HIGH LOW` to a frame-held `liftcheck witness`
invocation. `MASKS` is a comma-separated conjunction of one to three
`ADDR&MASK=VAL` comparisons in hexadecimal, just like `--expect-goals`.
Both key addresses are also hexadecimal. The earlier witness arguments
keep their decimal syntax. For example, with the two-pad synthetic
program in `tests/test_witness.py`, `--visits '0010&01=00' 10 11`
selects frame ends with pad 1's stored A bit clear. The high byte comes
from address `0010` and the low byte from `0011`.

The checker samples every completed frame of the winning prefix,
including the first hit and any uncharged frames before Start. It
filters first, then contracts adjacent equal keys. The result prints as
`visits=0000,0001,0000` for a return to the initial key and `visits=none`
if the filter never holds. It does not classify, drop or reorder any
other key. A change between samples need never appear in the word.

`Visits.Checked` binds the word and the timing receipt to one
`Witness.Movie` derivation. `R1Journal.receipt` recovers the ordinary
three-test witness from that evidence. This checks a particular
chronological word. A proof that every cheaper movie follows a required
word still needs a lower bound for the alternatives.

### Checking a necessary CPU observation

For a v1 table, `--via GOALS [--via-delay D] [--expect-before T]` asks
whether every terminal frame cheaper than `T` has a checkpoint on its
history. Use `--expect-goals` for the terminal predicate and `--via` for
the checkpoint. Both are conjunctions over RAM outside the stack.
`--expect-shifts any` requires both power-on shift bytes to be unrestricted.
A raw or packed table uses one lane. The clock must start at first Start.
The command rejects `--expect-bound`, `--observe` and `--jobs 2` here.

The header supplies `T`. The optional comparison checks it exactly. This
form returns a `Via` result and prints `via before=...`. It establishes
neither a lower bound of `T` nor a witness. It also makes no global DMC
silence claim. The clock, flags, predicates, program identity and initial
shift policy should all be pinned by the caller.

For the default delay of one, a row can end the check only if it is paid
and its height exceeds `T`. For `1 < D < T`, the eligible paid rows have
`0 < h` and `h + D ≤ T`. Each such row must show the exact requested value
and mask at each checkpoint address. All other rows have their ordinary
check, even if their height happens to match. At least one eligible row is
required. Its presence alone gives no path to it.

`Batch.Relative` retains the single parsed plan. `R1Tagged` takes the
concrete matched state at each admission and proves the checkpoint
predicate on it. `entry_l_min` is a lower bound on the charged lifted
prefix at that admission. A predicate could have held even earlier.
`R1Via.fixed` and `R1Via.wide` derive a physical observation for each
legal history ending at a cheaper matching frame, including an observation
at launch or on the final call. This implication does not equate CPU
observation time with a frame sample.

### When a checkpoint must appear at a frame end

`R1Stamp.required` requires more than a checkpoint predicate. For
each actual admission, `R1Dwell.Stay` demands safety and persistence of
that predicate on every continuation of fewer than two lifted ticks.
One tick suffices when the admitted state has NMI enabled, no pending
NMI and a positive tick timer. Each predicate must agree on RAM outside
the stack as for the preceding CPU observation theorem.

A retirement contributes an optional early tick, at most one action
and an optional late tick. There is no paid admission at launch.
After an admission during a new retirement there is at most one
remaining tick. With the shorter promise, the admitting step cannot
be a tick because it would have set NMI pending. The action is spent
and the timer excludes the remaining tick.

The resulting state guarantees persistence until a tick. At that
commit the lifted and physical tick counts agree. A call without a
frame change can leave an operation suspended, or commit it with
zero new ticks. Either preserves the promise. A closing call is
projected with zero new ticks, including its final instruction effect
if it retires. If it does not retire, the previous committed data
still agrees off the stack. This argument also covers a first
admission in the final projection.

The conclusion is an actual frame end on the same raw derivation,
possibly the terminal frame itself. To demand an earlier frame,
prove disjointness from the terminal test. The result does not count
unobserved intra-frame changes or establish a full sequence of visits.


### Checking a necessary frame sample

Use `--via-idle GOALS` in place of `--via GOALS` to require a
frame observation on the same history. All options and eligibility
rules for the CPU test still apply. Every eligible row must additionally
have NMI enabled, no pending NMI, a positive minimum tick timer, an
interrupt-disable flag guard with value and mask both four, and a known PC
from `0x8000` through `0xFFFD` at an absolute jump to itself in the PRG.
It is fine for the jump to read mirrored PRG bytes.

`R1Waiting.stay` proves safety and RAM persistence for the entire
tick-free suffix in the lifted machine. `R1Tagged.dwell` supplies this
at each actual admission. `R1Via.fixed` and `R1Via.wide` give both the
CPU conclusion and, when the receipt has `sampled` set, the frame
conclusion of `R1Stamp.required`. The latter includes a match at the
terminal frame itself. It makes no claim about the duration in frames
between the observation and that frame.

Only this stronger mode appends `sampled=frame` to the relative
receipt. All such receipts are implications, even when the requested
delay or price is large.

### Excluding earlier detours

`R1FirstMark.prior` takes a frame receipt and a proof of
disjointness. It makes the checkpoint a strictly earlier frame on that
same raw history. An earlier frame may have the same price, especially
before charging starts.

`R1FirstMark.required` combines two such implications for a common
checkpoint. If it must precede every cheap win and every cheap
occurrence of an unwanted event, the first checkpoint on a cheap
winning history has no earlier occurrence of that event. The proof
checks all frame changes, including the ones before the first Start,
and never discards a visit just because the history later rejoins.
`combine` handles a union of unwanted events. `narrow` allows a smaller
threshold and a more restrictive target. This proves nothing about
later departures without additional implications.
