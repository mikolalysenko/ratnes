# The fastest completion of Super Mario Bros.: what is to be proved, and how

This page fixes the statement of the result this project is built for, what it trusts, and the
chain of reductions that makes a proof possible. Nothing here is proved yet unless the status
table at the end says so. Tracked in issue #25.

## The statement

> For every sequence of controller input, the number of frames from the first frame on which
> Start is held to the first frame on which the game is in its victory mode in world 8 is at
> least **T**; and a movie exists that takes exactly T.

The second half is an upper bound and is easy to check: replay the movie (`ratnes run --split`).
The best movie known to this repository gives T ≤ 17,826 (the published "warps" run, first
Start press at frame 40, axe at frame 17,865). The first half is a claim about every input
sequence, and is the subject of this page.

The statement depends on choices. These are the defaults; each is a parameter of the theorem,
not a fact about the game.

| Choice | Default | Why it matters |
|---|---|---|
| Cartridge | The NROM image that TASVideos lists as `Super Mario Bros. (W) [!]` (the SHA-1 is in `tools/compare/corpus/smb_runs.json`) | Other revisions and regions are other games. |
| Power-on RAM | All `$00` | The game's reset routine skips clearing the top of memory when it finds a signature byte and six valid score digits there, and the top of memory holds the flags the title screen consults: with one byte set, B chooses the world; with another, A+Start begins in whatever world that byte names, on the very first press (measured, [docs/lift.md](lift.md)). Worse, a published console-verified run ([TASVideos 6012M](https://tasvideos.org/6012M)) starts this cartridge with RAM left over from another game and executes data as code; replayed here it meets the end condition in 17,577 frames on this clock ([docs/compare-ace.md](compare-ace.md)). It presses no button the theorem forbids. It is this row that excludes it. |
| Reset button | Never pressed, one power-on | Reset keeps RAM, so with it the warm-start path of the reset routine is reachable and the row above stops meaning anything. With Reset allowed the question is a different one. |
| Controllers | Both ports, any of the 256 button combinations at any time, including Left+Right; nothing else on the ports (bits 1 to 4 of a port read are zero) | A standard pad cannot press opposite directions; the port can carry them. The game also polls the second controller. Expansion hardware that drives the other bits is outside the statement. |
| Clock start | The first frame in which Start is held on either controller, on any CPU cycle of it, whether or not the program reads the port | Waiting at the title screen is free, so the state of the game when Start is pressed (its random numbers, its timers) is chosen by the player. Frames are the movie's own: frame 0 runs from power-on to the first vertical blank. |
| Clock end | The first frame at whose end `$0770 == 2` and `$075F == 7`; both ends count (`end − start + 1`) | The mode the game enters when the axe in 8-4 is touched. The frame can end in the middle of an instruction; the test is on RAM as it is then. |
| Region | NTSC | The PAL and Dendy tables are not pinned by any test, and one row is known wrong ([#27](https://github.com/mikolalysenko/ratnes/issues/27)). |
| Other power-on parameters | Every value of `PowerOn` other than `ram` | The bound must hold on every console. |

**`PowerOn` does not yet hold everything consoles differ on at power-on**, so today the
last row covers fewer consoles than it reads. Missing from it: the PPU's vertical-blank
and sprite-overflow flags (undefined on hardware, often set; clear here: the PPU now takes
both as parameters, the console does not pass them yet) and nametable
RAM ([#30](https://github.com/mikolalysenko/ratnes/issues/30)), and the parity of the
first CPU cycle against the APU ([#14](https://github.com/mikolalysenko/ratnes/issues/14)).
The first of these cannot be assumed harmless: the usual reset idiom waits twice for
vertical blank before using the PPU, and with the flag already set the first wait ends
at once, a frame early. Whether that changes anything the clock measures in this game
has not been examined. The proof of R1 also fixes these values for now. Each has to
become a parameter that R1 quantifies over, or be shown not to change the bound.

## What the theorem trusts

- The bytes of the cartridge image, by hash.
- That `Nes::cycle` in `crates/nes` is the console. This cannot be proved. It is tested against
  hardware test ROMs and compared with other emulators ([docs/properties.md](properties.md),
  [docs/comparison.md](comparison.md)).
- The Rattle compiler and proof checker.
- The statement above.

Nothing else. In particular not the program that searches, not any abstraction of the game, and
not anything written by hand about how Mario moves. Everything of that kind either is proved
about the console once, or is checked on every step of a certificate by a small proved checker.

## The reductions

### 1. The lifted machine (to be proved once, about the NTSC console, for any NROM program)

The console steps in master-clock cycles and has a PPU, an APU and a bus with decaying
capacitance. A game does not see most of that. The lifted machine **L** has only:

- the CPU's registers, the 2 KiB of RAM, the program ROM;
- two bits of the PPU: whether NMI is enabled (the last write to `$2000`) and whether the
  vertical blank flag may be set;
- the controller ports' shift registers.

It is written down in `crates/lift/specs/Machine.antt`. The proof of R1 is on a branch that
the hosted job checks and is not on the main branch yet.
Besides the above its state holds an NMI edge latch and a one-instruction inhibit (the CPU
polls for interrupts before the last cycle of an instruction), whether the sample channel has
ever been started (after which stolen cycles make timing unknown), and a countdown that
forbids two ticks closer together than a frame can be.

It has four kinds of step:

- **instruction**: one official instruction, as the CPU's specification defines it over a bus
  whose reads may have side effects (`crates/cpu/specs/Bus.antt`). A read of anything that is
  not RAM, ROM or a controller port returns an arbitrary value (an oracle). A read of `$2002`
  also clears the flag. A write to `$4016` strobes the ports, which latch the buttons.
- **tick**: a vertical blank begins; the flag becomes set. A frame of the console contains
  exactly one.
- **NMI**: the line to the CPU is "enabled and flag set", and the CPU answers its rising edge:
  when the line goes from low to high an NMI becomes pending, and a pending NMI is taken
  between two instructions, not before the instruction that follows the write that raised the
  line: push PC and P and jump through the vector. One tick can therefore cause a second NMI
  only if the program lowers and raises the enable bit while the flag is still set.
- **IRQ**: only while the I flag is clear.

**Theorem R1.** Every run of the NTSC console from power-on, with Reset never pressed and any
input on both controllers on every CPU cycle, projects to a run of L with the same RAM at
every instruction boundary and no more ticks than the console had frames, **or** reaches a
state that fails a safety check. The check is part of the statement: the program counter and
the instruction's bytes are in the cartridge's ROM, the I flag is set, the instruction is
official and is not `BRK`, and it does not write `$4016` twice. A certificate must show that
no reachable state fails it.

R1 was first stated for every program that executes official opcodes, and a review found that
false, with a concrete program each time: an NMI arriving during a `BRK` or an IRQ sequence
takes over its pushes; `SEI` and `PLP` let through an IRQ that the new flag forbids; a strobe
pulse one cycle long can fail to latch the controllers, depending on the parity of the cycle;
an IRQ sequence consumed no time in L; `JSR` executed from the stack page overwrites its own
operand. The safety check excludes every one of these instead of modelling it, and each
exclusion is an obligation on the certificate, not an assumption about the game.

Two further corrections came from the same review and from the proof itself. The frame count
is taken at frame ends, which can fall inside an instruction: the bound on L is used through
the run's prefix before the closing tick, which needs the end condition to be insensitive to
stack writes (it is: two bytes outside the stack). And input may change on any cycle while
the program reads the ports only at a few: that arbitrary input on both controllers reaches
exactly the histories that one choice per latch or read reaches is proved
(`crates/exact`, [docs/semantics-search.md](semantics-search.md)), under stated wiring
hypotheses.

R1 is proved in `crates/lift` by induction over CPU cycles from one record of seventeen
named hypotheses, each about one component in that component's own terms. Until every field
is discharged from the proved contracts of `crates/cpu`, `crates/ppu` and `crates/nes`, R1 is
a conditional theorem and is to be cited as one.

L is an over-approximation: it forgets when things happen inside a frame. That is sound for a
lower bound and it is what makes the rest tractable.

### 2. Counting frames in L

A lower bound on ticks is a lower bound on frames. A game whose work is done in its NMI
handler, as this one's is, does one unit of work per NMI (a *step*), and each NMI needs its
own tick as long as every path through the handler reads `$2002` between disabling NMI and
enabling it again. That condition is checked on every path the certificate covers; it is not
assumed. Frames on which the handler overruns only add ticks.

The clock counts both ends: the published run holds Start first on frame 40 and satisfies the
end condition at the end of frame 17,865, which is 17,826 frames. In L that is the number of
steps from the first step whose controller read sees Start to the step that makes the end
condition true, both included. Two details keep this a lower bound on the console's count:

- The step that first *sees* Start is no earlier than the frame in which Start is first
  *held*, so counting from the former never counts too many.
- A frame of the console can end while a handler that overran is still running. So the end
  condition is tested not only when a step ends but at every instruction boundary inside it:
  a step during which the condition may hold at any moment counts as reaching it.

### 3. The certificate

An **abstract state** is a set of states of L, written so that a program can step it: each
byte of RAM and each register is known, unknown, or constrained (which bits are known, or an
interval). An **abstract step** maps an abstract state and a set of inputs to abstract states
that together contain every successor of every state in the set. The abstract step is a
function in Rattle and is proved sound against L once.

A **certificate** is a finite set of abstract states, each with a number `h` (a lower bound on
the frames still needed), such that

1. the states of L at power-on are covered by a member with `h ≥ T`;
2. every abstract successor of a member `a` is covered by a member `a'` with
   `h(a) ≤ h(a') + c`, where `c` is 1 for the step that first sees Start on either controller
   and for every step after it, and 0 before (whether Start has been seen is part of the
   abstract state);
3. a member from which one step may make the end condition hold, at any instruction boundary
   of that step, has `h ≤ 1`, and a member that may contain a state satisfying it has `h = 0`;
4. the set of all states, with `h = 0`, is a member (so that a member with `h ≤ 1` needs no
   further successors).

**Theorem R3.** If the checker accepts a certificate, the statement holds with that T.

The search that finds a certificate is not trusted and may be written in anything. Every
simplification below is only a way to make a certificate small. None of them has to be proved
on its own: if a simplification is wrong, the certificate that uses it fails the check.

### 4. Simplifications (hypotheses until measured)

| # | Idea | What it buys |
|---|---|---|
| S1 | State the game does not read is unknown: sound engine, score, the picture | States merge. The first search found layers growing fivefold per frame on RAM alone; this measures how much of that is real. |
| S2 | Input the game ignores is unknown: one abstract step covers many button combinations | Branching per frame falls from 65,536 to the number of distinct effects. |
| S3 | The random number generator steps every frame regardless of play, so it is a function of the frame number and of when Start was pressed | It leaves the state; where it is read, the step forks. |
| S4 | The game changes level only when a timer that counts 21 frames expires ("frame rule") | To show a level cannot be finished one rule sooner, a bound within 20 frames of the truth is enough. |
| S5 | Progress is bounded: the screen scrolls right only, at a bounded rate | `h` for a state that has fallen behind: it is covered by a coarse member and never expanded. |
| S6 | The route is a small graph: worlds and levels change only at level ends, warp pipes and the title screen | The certificate splits into one piece per level, joined at the frame rule. |
| S7 | Only states still able to beat the record are expanded exactly | The exact part of the search is a corridor around the fastest runs, not the whole game. |

None of these is assumed: a certificate that leans on a false one fails its check. Measured
against the game ([docs/lift.md](lift.md), [docs/lift-gap.md](lift-gap.md),
[docs/lift-invariant.md](lift-invariant.md), [docs/smb-tricks.md](smb-tricks.md)), they stand
as follows. Everything in this list is measurement, not proof.

- **S1 holds only in part.** Some of what looks like picture and sound flows back into play:
  the event-music state ends level-end sequences, one sprite byte is read back, and the
  occupancy of the display buffer gates work. That buffer has no bound check on several
  paths and overruns its end **in the published run itself**, twice, without consequence
  there.
- **S2 holds**, once the byte in which the game stores the buttons is treated bit by bit:
  along the published run the 65,536 inputs have a median of 26 distinct effects on a step,
  and the second controller matters only at the title screen.
- **S3 needs restating.** The generator steps once per run of the handler, not per frame, and
  not on the frames the game spends loading; waiting at the title screen reaches every one
  of its 32,767 states at no cost on this clock.
- **S4 holds except** at the end of the last level and at pipes within a level, which do not
  wait for the 21-step timer; pause and loading freeze the timer. From Start to the first
  step with control takes `150 + ((counter at Start − 7) mod 21)` steps, and the published
  run presses Start on the last frame of the best phase.
- **S5 is false as written.** A looping castle moves the screen back four pages; a stale
  scroll amount moves it 3 pixels a step for 28 steps; the player's position can jump (a
  vine with Left+Right held, wall ejection, whirlpools, platforms). Amortized versions
  survive every attack so far: over any window of active play the screen advances at most
  `floor((5k+1)/2)` pixels in `k` steps on land.
- **S6 needs the wrong warps**: the game stores one pipe destination for the whole screen,
  so the route graph has edges the level designers did not intend.
- **S7 alone is not enough.** Exact breadth-first search from a state in the first level
  exhausts 2 GiB within 6 to 12 steps even on a key projected to the bytes the game was seen
  to read, and a corridor a few pixels wide around the record prunes almost nothing.

Two things follow. First, the bound has to come from `h` as a **potential** (a per-level
distance divided by a speed limit, rounded to the 21-step grid, plus fixed stretches), with
search only where the potential is slack. The potential built from the facts above gave
16,945 frames against the run's 17,826, the 881 between them sitting in accelerations from
rest, rooms that do not scroll, two warp-zone turnarounds, a wait on a cannon and the last
level's rooms. **That figure is withdrawn**: an attack on the lifted machine
([lift-attack.md](lift-attack.md)) found two of those facts false. The screen can advance
four pixels a step while the player stands still on a springboard, and its page counter
wraps in a looping castle, so the screen's position is not a sound measure of progress as
it stands. It has since been rebuilt as an executable function and attacked directly
([lift-gap.md](lift-gap.md), sections 5 to 8): the version that survives 1.0×10⁹
transitions without falling by more than one per step is worth 16,398 steps at the first
Start press. That is a measurement of what a proof could reach, not a bound. Second, **no invariant of the whole game exists in a domain that tracks each byte
separately**: in three places (the display buffer, a staircase counter, a vine counter) and
in a scan over the object slots, the game's own code stays in bounds only because of facts
that relate several bytes. Each has to be proved harmless with a relational fact, or shown to
be a real way to corrupt memory from the theorem's starting conditions. The attack settled
two of the four: the display buffer and the slot scan **do** overflow from those starting
conditions, so an invariant has to bound the damage instead of excluding it; the two
counters were not driven out of range in any step. For the two counters there are now two
small relational domains that would discharge them, tested on synthetic images only
([lift-invariant.md](lift-invariant.md), section 8).

## Tools

- `tools/lift/exact`, `tools/lift/gap`, `tools/lift/vsa`: the game as L runs it, generated
  from the image at run time. An exact interpreter (one NMI handler per step) checked against
  the console's own RAM on every step of twenty published runs; measurement and attack tools;
  a value-set analysis with an independent certificate checker. C, not trusted.
- `crates/exact`: exact search on the console itself with a checked verdict, and the proved
  reduction of per-cycle input ([docs/semantics-search.md](semantics-search.md)).
- `crates/lift`: L, the abstract step and the checker, in Rattle, with R1 and R3.
- No disassembly, table or level of the game is in this repository, and no hand-written model
  of its physics. Addresses of the game's variables appear only where a statement or a
  measurement needs them.

## Status

| Part | State |
|---|---|
| Statement and defaults | This page; awaiting confirmation of the defaults |
| Upper bound | 17,826 frames, by replaying the published run |
| Component contracts for R1 | On `main`, proved: the CPU's instruction theorem over a bus with side effects, its pins exact for every opcode, when it polls for interrupts and when an NMI takes over a vector, and a stalled run equal to its granted cycles; what changes RAM and what the CPU reads, on `Nes::cycle`; when the PPU's flag and NMI output change, that a tick moves the beam one dot, and the dots from the pre-render line to the next vertical blank. Since: one cycle of the executable console equals the written cycle up to the CPU's own step (`cycle_sem`: the pins and the next CPU are still unconstrained there, which is being closed from the CPU's contracts), a frame of the executable is a run of such cycles ending at the first that changes the vertical-blank count (`exec_sem`), and the console's power-on state (`ok_state`). Not yet: those two tied to the CPU, and the executable CPU's run while interrupt lines change |
| R1 | Restated after review (above). The composition is proved by induction over CPU cycles from seventeen component hypotheses, including a frame that ends inside an instruction and the delayed controller strobe; a further theorem carries the bound to a console whose frame counter wraps at 2^64, under one more per-cycle contract on the executable (its core and output follow the model, its counter is the model's modulo 2^64). Checked on the hosted job, on a branch, not yet on `main`. A further layer builds the seventeen from fixed controller, line and timing relations and local hypotheses about each device. An independent review of the statement found one hypothesis false as first written (fixed) and the power-on predicate both too loose (no byte bounds) and too tight (it fixed the APU's parity and the open-bus bytes); the second is being reworked. The concrete safety check is the checker's `safe_instr` (next row). No instance of the hypotheses for the executable console exists, so R1 is conditional |
| L in Rattle | `crates/lift`: L and its basic lemmas, an interpreter, a bit-level abstract step and a certificate checker. R3 is proved on the executable checker for the statement R1 consumes: if `check_certificate` returns `Ok t`, then on every run of L from power-on the end condition does not hold before step `t` and every state before it passes the safety check (program counter in ROM below the vectors, I set, an official opcode, not `BRK`, no read-modify-write of the controller port), on either clock, and with a header flag also that no step before `t` enables the DMC channel ([semantics-lift.md](semantics-lift.md)). On the real game it has accepted 26 steps on the power-on clock, run with the build that checks no proof; **no bound on the theorem's clock yet** (the generator had closed everything before Start and was in the loading stretch). No mutation check has been run on the safety additions. An independent review found the theorem about a parsed certificate sound and not vacuous, and the step from a certificate file to that theorem open: the parser carries no contract and the tool prints only the bound (the page lists seven open findings) |
| Exact lifted interpreter | Matches the console's RAM on every step of twenty runs (1,030,359 steps) |
| Abstract interpreter | Two prototypes in C, neither with a proved checker. The first ([lift-invariant.md](lift-invariant.md)) keeps a set of values per byte and has a C checker of its own. That checker accepted certificates for the title screen from power-on, for the last room, and, from power-on through the whole title and demonstration loop, that the end condition is not met within 173 steps of the first Start press; this row called that the first bound on the clock above, about the tool's own model. **Withdrawn as a checked statement.** The same kind of review ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) found this checker unsound too, and its scripts were rerun at intake on clean builds: a hand-built certificate of one node, whose only edge executes no instruction and returns to its own node, is accepted for any program with any bound, and twelve more small synthetic programs get the accepting line for false statements (a jump-table dispatch that keeps one target of several, a compare pruned against the wrong memory, an interrupt in the reset code's window, the same missing bus events as in the second tool). What the analysis found about the game is unaffected as observation: the generator stops at 174 because the display buffer's overflow is real (confirmed on the console), and scoped to the first level that overflow is what keeps an invariant from closing. The second ([lift-abstract.md](lift-abstract.md)): a step over known and unknown bits that agrees with the exact interpreter on all 17,845 steps of the published run and showed no unsound step in 39.6 million random cases. Its checker accepted a certificate that, from power-on with both controllers free, the end condition does not hold on steps 1 to 155 counted from the first Start press (a bound of 156), and this row called that the first bound on the clock above under R1's own conditions. **That claim is withdrawn.** A read-only review of the step and the checker ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) found the checker unsound, and each of its thirteen small synthetic programs was rerun at intake on a clean build with the same result: the checker prints its accepting line on all of them. On six, a concrete run reaches the goal, executes `BRK`, clears I or returns with NMI disabled, and the step given unknown inputs does not cover that run (a path is pruned against a recorded state without the relations the recorded path carried; a pull with an unknown stack pointer reads too few addresses; a read that may hit a register stops early; a write that only may hit `$2000` is taken as enabling NMI). On the others the accepted statement is false by the reviewer's reading of L, which is being checked against the proved definition in `crates/lift`: a controller that changes between two strobes of one step, the first write of a read-modify-write, an interrupt taken before the reset code reaches its idle loop or before the handler disables it, the dummy reads of indexed modes, `$2007` answered from the image where L returns any byte, a goal that already holds at power-on, and a verdict line that does not name the goal, the clock or the RAM fill it checked. The checker also links the generator's whole step, so it was never independent of it. On the game's own image the reset code runs two instructions with NMI enabled before the idle loop; the checker counts that window and ignores it. None of this shows that 156 is false; it shows that nothing certifies it. The tool is being repaired with every one of those programs as a test and a differential test of concrete against unknown inputs, and the old certificate will then be checked again. Until then this tool's numbers are measurements, and its earlier claim of no unsound step in 39.6 million random cases stands only for what those cases exercised (they never had an unknown stack pointer, a register address or a pruned path). The generator ends two steps into play: with a step counter in every member nothing merges across time, and the members multiply fourteen-fold with each step the player controls. No whole-game invariant yet (above) |
| Potential | Measured, not proved: an executable potential worth **16,398 steps** at the first Start press (the published run takes 17,809 steps) falls by at most one per step on 1.0×10⁹ transitions of L, after 21 real mechanisms of the game had each broken an earlier version; 16,167 without one optional assumption ([lift-gap.md](lift-gap.md), sections 5 to 8). The earlier 16,945 is withdrawn: five of its assumptions were false. Its proof obligations are ranked there by steps at stake; turning it into certificate members is in progress |
| Exact search on the console | From the state after the first 195 frames of the published run, with eight moves on controller 1 each held for one frame, controller 2 released, no Reset, and the avoid rule of [search.md](search.md) holding at the start and at every frame end including the goal, moving one pixel right needs six frames. The checked solver replays every recorded edge on the console and compares whole states in memory; that a frame ends at the first vertical blank, that the output buffer does not steer the console, and the bus wiring are proved from the console's own contracts. One hypothesis about the machine is left: that on every replayed cycle the CPU after the cycle is one fixed function of the CPU before, the byte read and the lines (nothing yet proves that of `Cpu::clock`; the CPU crate's current work). Outside the theorem: the starting state is built by unproved host code, and the six-frame run on the game, first made with the build that checks no proof, has since been repeated twice in the builder's sandbox with the executable the hosted job builds after checking every proof: for the snapshot that was merged (`3027b846`, executable SHA-256 `e1e53122afd98ce2cadf735b44b7324e405ba2634be9fb96718af09b03f38266`) and for `f5f946a` on `main` (`e1988ac51d0065a8741759ba5cf08c396c09933cf6fe20b3acc77d8f9e90bf50`), each time with depth 6, 15,902 states and 28,186 edges and both tests passing. Those runs read the game's image, so the hosted job cannot repeat them. A local result about one state (#29); a bound on the game needs the three reductions above |
| Attack on the lifted machine | 2.2×10⁹ steps with both controllers free, from the published runs, from power-on and from the anomalous states: no faster input and no control-flow anomaly observed; two RAM-corrupting overflows are reachable. On 1.7×10⁹ of those steps the four parts of the safety check were tested at every instruction: no failure. A one-pixel difference between L and the console on one witness was the conversion from steps to frames (a lag frame during play), not L: L matched the console's RAM on every step, and all eight witnesses are confirmed on the console. Observations, not proofs ([lift-attack.md](lift-attack.md)) |
| Any lower bound on the whole game | None |
