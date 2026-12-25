# The fastest completion of Super Mario Bros.: what is to be proved, and how

This page fixes the statement of the result this project is built for, what it trusts, and the
chain of reductions that makes a proof possible. Nothing here is proved yet unless the status
table at the end says so. Tracked in issue #25.

## The statement

> For every sequence of controller input, the number of frames from the first frame on which
> Start is held to the first frame on which the game is in its victory mode in world 8 is at
> least **T**; and a movie exists that takes exactly T.

The second half is an upper bound and is easy to check: replay the movie (`ratnes run --split`).
The best movie known to this repository gives T ≤ 3,416: [`runs/mario-3416.fm2`](../runs/README.md),
first Start press at frame 40, victory mode in world 8 at frame 3,455. It gets there from inside
World 1-2, and the game then shows its whole closing text. Runs that touch the axe in 8-4 are
timed on their own; the best of them is the published "warps" run, with 17,826 frames (first
Start press at frame 40, axe at frame 17,865). The first half is a claim about every input
sequence, and is the subject of this page. The lower bounds proved so far hold for both kinds of
finish (section 2).

The statement depends on choices. These are the defaults; each is a parameter of the theorem,
not a fact about the game.

| Choice | Default | Why it matters |
|---|---|---|
| Cartridge | The NROM image that TASVideos lists as `Super Mario Bros. (W) [!]` (the SHA-1 is in `tools/compare/corpus/smb_runs.json`) | Other revisions and regions are other games. |
| Power-on RAM | All `$00` | The game's reset routine skips clearing the top of memory when it finds a signature byte and six valid score digits there, and the top of memory holds the flags the title screen consults: with one byte set, B chooses the world; with another, A+Start begins in whatever world that byte names, on the very first press (measured, [docs/lift.md](lift.md)). Worse, a published console-verified run ([TASVideos 6012M](https://tasvideos.org/6012M)) starts this cartridge with RAM left over from another game and executes data as code; replayed here it meets the end condition in 17,577 frames on this clock ([docs/compare-ace.md](compare-ace.md)). It presses no button the theorem forbids. It is this row that excludes it. |
| Reset button | Never pressed, one power-on | Reset keeps RAM, so with it the warm-start path of the reset routine is reachable and the row above stops meaning anything. With Reset allowed the question is a different one. |
| Controllers | Both ports, any of the 256 button combinations at any time, including Left+Right; nothing else on the ports (bits 1 to 4 of a port read are zero) | A standard pad cannot press opposite directions; the port can carry them. The game also polls the second controller. Expansion hardware that drives the other bits is outside the statement. |
| Clock start | The first frame in which Start is held on either controller, on any CPU cycle of it, whether or not the program reads the port | Waiting at the title screen is free, so the state of the game when Start is pressed (its random numbers, its timers) is chosen by the player. Frames are the movie's own: frame 0 runs from power-on to the first vertical blank. |
| Clock end | The first frame at whose end `$0770 == 2` and `$075F == 7`, with the whole closing text after it; both ends count (`end − start + 1`). For a finish at the axe of 8-4 also `$075C == 3` | The mode the game enters when the axe in 8-4 is touched, in the eighth world. The level test (`$075C`) tells a finish at the axe from one reached anywhere else. It also excludes a moment after 7-4 when the first two hold but no finish follows (section 2). The frame can end in the middle of an instruction; the test is on RAM as it is then. |
| Region | NTSC | PAL and Dendy tables are mostly `UNPINNED`; Dendy's `vblank_start_line` (`291`, [#27](https://github.com/mikolalysenko/ratnes/issues/27)) is fixed in `crates/ppu/src/timing.rt:86` and pinned by `tests/test_ppu_regions.py`. |
| Other power-on parameters | Every `Choice` and `Picture` in `R1Choices.span` | The bound must hold on every console. `R1.Picture` also spans the PPU's whole-dot lead at power-on (R264): every lead below nine dots since 2026-12-22, when the console's own lead became 6 to 8 (`clock::RELEASE_LEAD`), and 0 to 2 before. The certificates below that were accepted before this change came through executables proved against the older statement, so they speak for leads of 0 to 2 until an executable of the newer one has accepted them again. The composed `182` has been accepted again (run `51187032166`), and `184` was accepted by such an executable from the start: both hold for every lead of 0 to 8. For the controllers' shift registers at power-on, `R1Seeded.lower` (R276) extends an accepted V1 certificate to all 65,536 initial shift pairs when both of the certificate's root masks are zero. The published `166` certificate has masks `00 ff 00 ff`, so it fixes both shift registers at zero, so it covers empty shift registers only; the `168` certificate below has zero root masks and covers every pair ([#33](https://github.com/mikolalysenko/ratnes/issues/33)). With no assumption about them, enumeration alone gives `168` (the composed `372` in the table below holds for every pair too): the proof-checked `liftcheck` of hosted run `50776528171` (tested tree `593b71c`, landed on `main` as `a3e7451`, SHA-256 `7c565ded0d38f26e1c3204476becd142cc5e3811eb55051384937d5dae430676`) accepted a `168`-frame certificate with `--expect-shifts any` and printed `initial_shifts=any` (`R314`; same goal, flags and image; `15,718,281` members, root masks zero; `17,484.2 s`, `2,869,572 KiB`; controls with a corrupted `AllStates` member and with a non-zero shift mask rejected). Before that it was `159`: the proof-checked `liftcheck` of hosted run `50772671796` (`main` commit `8b86b86`, SHA-256 `c47751a4c9c3eb55e48f2d57da269499c28b7e99af6462e456ab05a326133ce2`) accepted a `159`-frame certificate with `--expect-shifts any` and printed `initial_shifts=any` (same goal, flags and image; `216,127` members, root masks zero; `52.2 s`, `681,028 KiB`; a control with one corrupted `AllStates` member and one with a nonzero shift mask were both refused; run by the R1 owner as `R292`; held privately, meta SHA-256 `4ea9e97cdabbab9a073fd1919a9ebba6c4a38e7863dba12db2457ea1a70d6673`, pages SHA-256 `91356247a5b5be5620cbd09cfda2852f1aa064c3e7a93ff8f7e9577506f0a02e`). The executable console does not yet take the dot lead as a power-on parameter ([#14](https://github.com/mikolalysenko/ratnes/issues/14)). |

**`PowerOn` in `crates/nes/src/lib.rt` holds `ram`, `alignment`, `ane_magic`, `lxa_magic`,
`unexpected_dmc_reload`, the GET/PUT parity `get_first` (which starts the whole APU one CPU cycle
ahead) and the PPU's whole-dot lead `dot_offset`.** It does not yet expose the PPU's initial
vertical-blank or sprite-overflow flags, nametable RAM, OAM or palette
([#14](https://github.com/mikolalysenko/ratnes/issues/14), [#30](https://github.com/mikolalysenko/ratnes/issues/30)).
On the proof side, however, **`R1Choices.span`** (`crates/lift/proofs/R1Choices.antt`)
already quantifies over every `Choice` (including `alignment`, `ane_magic`, `lxa_magic`,
`unexpected_dmc_reload`, APU parity `get : Bool`, and open-bus bytes, with CPU RAM fixed
to all `$00`) and every `Picture` (independent initial `vblank` and `overflow` flags,
2,048 bytes of nametable RAM/CIRAM, 256 bytes of OAM, 32 bytes of palette RAM, and the
whole-dot `lead` of 0 to 8 dots). The bridge from `nes::PowerOn` maps `get_first` through
`apu_power_on_phase` and `dot_offset` through `ppu_power_on_ahead`, with no extra premise.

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

It is written down in `crates/lift/specs/Machine.antt`. R1 is discharged on `main`
(`R1Console.lower`, `R1Console.exact`, `R1Choices.span`, `R1Interval.checked`, `R1Interval.tight`).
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

R1 is discharged on `main` in `crates/lift/proofs/R1Console.antt`: `R1Console.hardware`
instantiates `Chips cpu_clock_fn` from `crates/{cpu,ppu,cart,nes}`, giving unconditional
`R1Console.lower` and `R1Console.exact` with no `Chips` premise. `R1Choices.span` spans
every `Choice` (APU parity, alignment, magic constants, DMC reload, open bus; CPU RAM `$00`)
and `Picture` (initial `vblank`, `overflow`, CIRAM, OAM, palette). `R1Interval.checked` and
`R1Interval.tight` prove two-sided bounds on the same program and clock.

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

Because the condition is tested inside steps, it must hold at no moment that is not a finish.
With only the mode and world tests, it does. After 7-4, inside one NMI handler, the world byte
reaches 7 while the mode is still 2, for 20 instructions (74 CPU cycles). The game then
switches back to play and loads 8-1. No console frame end has been seen in that moment: it
closes more than 23,000 CPU cycles before the frame ends. But L tests every instruction
boundary, so a bound on the two-test goal can never pass the time of a route through 7-4, about
17,200 frames. The level test removes the moment. The level byte is 0 throughout it and 3 at
the axe in 8-4. This was checked at all 20 instruction boundaries of nine transitions out of
world 7, and at the finish of ten whole-game movies.

The game chooses the ending from the world byte alone, so the level test assumes that every
finish happens at the fourth level. In ordinary play the axe is only there. A run that reaches
the ending anywhere else is an exploit path and is timed on its own. Since 25 December 2026 there
is one: [`runs/mario-3416.fm2`](../runs/README.md) meets the mode and world tests inside World
1-2 after 3,416 frames, and the whole closing text follows. So there are two upper bounds, one
for any finish and one for a finish at the axe. Until it is proved that no console frame ends
inside the moment after 7-4, the two sides use these tests:

- **Lower bounds** are proved for the mode and world tests, which every finish meets. Each such
  bound also holds for the three-test goal, whose states are a subset.
- **The published run** is checked against all three tests: `R1Upper.Goal` and
  `liftcheck witness` with `--also` ([semantics-r1.md](semantics-r1.md)).
- **The 3,416-frame run** is checked against the mode and world tests and by its closing text, on
  `ratnes`, Mesen and FCEUX ([runs/README.md](../runs/README.md)). Its level byte is 1 there, so
  it says nothing about a finish at the axe.
- `R1Sandwich` gives both from one bracket: the two-test lower bound and the three-test check of
  the movie.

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
transitions without falling by more than one per step was worth 16,398 steps at the first
Start press. **That figure is withdrawn too** (2026-12-23): inputs saved since then make it
fall by up to 1,496 in one step in real play, mostly after a death
([lift-gap.md](lift-gap.md#what-has-broken-s5-since)). It is being rebuilt; there is no
whole-game figure until that is done. Second, **no invariant of the whole game exists in a domain that tracks each byte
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

![Super Mario Bros. optimality progress: bounds, potential, attack campaign, BFS frontier, and stage splits](media/smb-lower-bound.svg)

| Part | State |
|---|---|
| Statement and defaults | This page; awaiting confirmation of the defaults |
| Upper bound | For any finish **`3,416`** frames (`0:56.839`), by replaying [`runs/mario-3416.fm2`](../runs/README.md), which reaches the ending from inside World 1-2 (`ratnes`; Mesen 2.1.1, `4,976` of `4,976` pictures equal in all 2,048 bytes of RAM; FCEUX; the same `3,416` in all `26` power-on states tried). For a finish at the axe of 8-4 `17,826` frames (`17,809` L-steps, `0:04:56.611`), by replaying TASVideos #1715; route `0000, 0001, 0300, 0301, 0700, 0701, 0702, 0703` (`1-1, 1-2, 4-1, 4-2, 8-1..8-4`) checked with `liftcheck witness --visits` (`R344`, run `50805908755`, `liftcheck` SHA-256 `c18772a9…`, `153.8 s`; property of this witness only) |
| Component contracts for R1 | **All discharged on `main`** across `crates/{cpu,ppu,cart,nes}`: CPU instruction/bus/pin/polling/hijacking/stalled-run contracts and `CPU7/8` (`cpu_clock_eq_fn`, `Cpu::sync`), PPU `20+` timing/VBlank/NMI/warm-up/ROM-invariance theorem groups, `Cart::new` & NROM immutability, and `NES9` (`cycle_sem`, `exec_sem`, `ok_state`, `get_first`, `dot_offset`) |
| R1 | **Discharged on `main`** in `crates/lift/proofs/R1Console.antt`: `R1Console.hardware : Chips cpu_clock_fn` discharges all seventeen component hypotheses from `crates/{cpu,ppu,cart,nes}`, so `R1Console.lower` and `R1Console.exact` carry no `Chips` premise (covering mid-instruction frame ends, delayed strobes, DMA stalls, and `2^64` counter rollover). `R1Choices.span` quantifies over every `Choice` (APU parity `get`, `alignment`, magic constants, DMC reload, open bus; CPU RAM `$00`) and `Picture` (initial `vblank`, `overflow`, CIRAM, OAM, palette, whole-dot lead `0..8`). `R1Seeded.lower` extends zero-root-mask V1 certificates to all 65,536 initial shift pairs. `R1Boundary`, `R1Interval.{checked,ordered,tight}`, and itineraries/deadline bands/necessary checkpoints (`R257`–`R333`) are all proved |
| L, checker & books in Rattle | `crates/lift`: **L**, proved interpreter, bit-level abstract step, **RLFT v1/v2/v3** certificate checkers (`verify_certificate{,_v2,_v3}_claim` with 24-bit slots, `GridTrack`, `GF_FREEZE`, `KIND_ZERO` boundary cuts, `RBLK v2`, `--observe`), proved **book-of-contracts** + **`--joint`** multi-book rely-guarantee checker, and proved **gates** (`--gates`) that lead from one file of books into another, so that each section of a long run can have a table and a price of its own ([semantics-lift.md](semantics-lift.md)). Full checked milestone log below |
| Exact lifted interpreter | Matches the console's RAM on every step of twenty runs (1,030,359 steps) |
| Untrusted C abstract interpreters (withdrawn) | Two C prototypes ([lift-invariant.md](lift-invariant.md), [lift-abstract.md](lift-abstract.md)) accepted `173`- and `156`-step bounds on their own models; **both claims were withdrawn** after read-only audits ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) found synthetic counterexamples accepted by both C checkers. Their empirical observations on the game (display-buffer overflow at step 174, branch counts) remain measurements only; all 26 `#32` + round-2 and round-6 attacks are pinned as negative tests in `tests/test_liftcheck*.py` |
| Potential | **None at present.** The last one, worth 16,398 steps at the first Start press (16,167 without one optional assumption), fell by at most one per step on 1.008×10⁹ transitions of L, but inputs saved since then break it in real play by up to 1,496 in one step, mostly after a death ([lift-gap.md](lift-gap.md#what-has-broken-s5-since)). It is withdrawn, like the 16,945 before it, and is being rebuilt level by level |
| Exact search on the console | From the state after the first 195 frames of the published run, with eight moves on controller 1 each held for one frame, controller 2 released, no Reset, and the avoid rule of [search.md](search.md) holding at the start and at every frame end including the goal, moving one pixel right needs **6 frames** (`15,902` states, `28,186` edges). With `crates/cpu/src/monitor.rt` and `nes::watch::frame`, `Direct.Answer` in `crates/exact` now drops the CPU premise completely ([semantics-search.md](semantics-search.md)); reproduced on CI proof-checked binaries (`run 50644058349`, `365 s`; earlier `3027b846` and `f5f946a`). A local result about one host-supplied root (#29) |
| Attack on the lifted machine | `3.99 × 10⁹` steps (`3,993,115,992`) with both controllers free across R1–R3 (`3.48 × 10⁹` R1-safety checked): **0** faster runs, **0** R1 safety or control-flow violations, and **6** real console-confirmed SMB anomalies (springboard scroll leak, W4-4 loopback underflow & 5-slot object-scan overflow, display-buffer overflows up to 79 B, W4-2 vine L+R jump, W1-2 wrong warps). Observations, not proofs ([lift-attack.md](lift-attack.md)) |
| Current proved bound | **`372` frames** lower bound vs **`3,416`-frame** upper bound for any finish (**gap `3,044` frames**) and `17,826` for a finish at the axe (gap `17,454`), holding for **all 65,536 initial shift-register pairs** (`--expect-shifts any`): a `161,186`-member certificate for the first `152` frames, continued by one symbolic contract book (`1,028,602` rows, no assumption left open) for the next `220`, from the start of World 1-1 to the point where the screen has moved 544 pixels, with two small books beside it for the time after a lost life and after game over, which lead back into it (`--via … --segment … --remaining 220 --joint …`, checker of run `51530700725`, `95.8 s`). The console statement is `R1Segment.lower`. Before it, `168` frames by enumeration alone (`R314`, run `50776528171`, `15,718,281` members, `17,484.2 s`). State-enumerating V1 certificates roughly double per frame entering active play, so the way on is symbolic: routine contracts and gameplay invariants checked by `--joint` books and composed at proved checkpoints |

The unfinished proof through all of level 1-1, with its plan, the facts about the game's program, the tools and the state of each piece, is in [`wip/smb-1-1`](../wip/smb-1-1/). It proves no higher bound yet; help is welcome in [issue #25](https://github.com/mikolalysenko/ratnes/issues/25).

### Checked lower-bound milestone log (`from-start` clock, packed V1)

The gap column counts to `17,826`, the finish at the axe; to `3,416`, the fastest finish of any kind, it is `14,410` less. Every run below was accepted by a proof-checked `liftcheck` binary from CI; each certificate is derived from the game's ROM and held privately (controls with a corrupted `AllStates` member — and non-zero shift mask where `any` is asserted — were rejected).

| Bound | Shift registers | Gap to `17,826` | CI run / commit (`liftcheck` SHA-256) | Members / size | Time / peak RSS | Notes & cert hashes (meta / pages SHA-256) |
| ---: | --- | ---: | --- | --- | --- | --- |
| **372** | **any (all 65,536)** | **17,454** | `51530700725` / `1469692` (`cc1cd4e9…`) | `161,186` + `8` members and one contract book of `1,028,602` rows (`43,061,277` B in compact form), beside it two tables of `3` and `4` members with books of `13,665` and `30,521` rows | `95.8 s` / `1,133 MB` | Composed: `--via-delay 152 --segment --remaining 220 --joint --also … --hand …`, `initial_shifts=any`, `tables=3`, `exits=3`. For whole-dot leads 0 to 8. The two tables beside the book cover the time after a lost life and after game over and lead back into it ([Tables that lead back to each other](semantics-lift.md#tables-that-lead-back-to-each-other)). Controls rejected by the same checker: `--remaining 221`, a table that costs one frame more than its place in the book allows, an exit with one cell left out, the last `--hand` left out, one changed instruction of the game, one exit that claims the screen is a pixel further, and the bound one too high everywhere. Accepted before that by the checker of run `51495057550` (`36a1aba7…`, `126.2 s`). Meta and pages as for `169`, tail `6e79604e…`, book `45761eae…` |
| 358 | any (all 65,536) | 17,468 | `51296230051` / `d0083dd` (`6ffb940e…`) | `161,186` + `6` members and one contract book of `803,285` rows (`884,522,930` B) | `199.6 s` / `1,638 MB` | Composed: `--via-delay 152 --segment --remaining 206 --joint`, `initial_shifts=any`. For whole-dot leads 0 to 8. The book reaches from the start of World 1-1 to the point where the screen has moved two pages, and two members of the tail start it. Controls rejected by the same checker: `--remaining 207` with a tail made for `207` (`162.5 s`), the two members swapped, one row of the book left out, one limit in the book lowered by one. Accepted again by the checker of run `51432715951` (`c7edadb`, `94cb0d20…`, `182.7 s`), with the same book in compact form. Meta and pages as for `169`, tail `d25d1033…`, book `706d016a…` |
| 188 | any (all 65,536) | 17,638 | `51202625086` / `abadd06` (`26e5c667…`) | `161,186` + `4,425` members and one contract book of `5,018,208` rows (`589,218,614` B) | `1,103.7 s` / `2,676 MB` | Composed: `--via-delay 152 --segment --remaining 36 --joint`, `initial_shifts=any`. For whole-dot leads 0 to 8. Two controls rejected by the same checker: `--remaining 37` with the same tail (`944.8 s`), one changed byte in the book (`927.0 s`). Meta and pages as for `169`, tail `174027a5…`, book `b5fbc9b4…` |
| 184 | any (all 65,536) | 17,642 | `51202625086` / `abadd06` (`26e5c667…`) | `161,186` + `4,425` members and one contract book of `2,254,220` rows (`279,808,422` B) | `415.1 s` / `1,160 MB` | Composed: `--via-delay 152 --segment --remaining 32 --joint`, `initial_shifts=any`. For whole-dot leads 0 to 8. Accepted before that by the checker of run `51194036549` (`f355975`, `240.5 s`) too, which rejected two controls: `--remaining 33` with the same tail, one changed row in the book. Meta and pages as for `169`, tail `242f08d5…`, book `42d2af85…` |
| 182 | any (all 65,536) | 17,644 | `51194036549` / `f355975` (`bb7f77e4…`) | `161,186` + `4,425` members and one contract book of `3,850,584` rows (`515,173,863` B) | `383.5 s` / `1,680 MB` | Composed: `--via-delay 152 --segment --remaining 30 --joint`, `initial_shifts=any`; for whole-dot leads 0 to 8. Accepted before that by the checkers of runs `51187032166` (`d79d9cd`, `389.7 s`) and `51178935323` (`331.1 s`) too; the latter rejected two controls: `--remaining 31` with the same tail, one changed row in the book. Meta and pages as for `169`, tail `9c685ba4…`, book `cb113d50…` |
| 181 | any (all 65,536) | 17,645 | `51178935323` / `cbccfdb` (`f04f1525…`) | `161,186` + `4,425` members and one contract book of `2,677,789` rows (`361,415,851` B) | `325.1 s` / `1,187 MB` | Composed: `--remaining 29`, `initial_shifts=any`. No controls run on this certificate. Meta and pages as for `169`, tail `4fe7a154…`, book `951e621f…` |
| 180 | any (all 65,536) | 17,646 | `51178935323` / `cbccfdb` (`f04f1525…`) | `161,186` + `4,425` members and one contract book of `2,445,653` rows (`311,252,938` B) | `142.8 s` / `890 MB` | Composed: `--via-delay 152 --segment --remaining 28 --joint`, `initial_shifts=any`. The book follows the camera when it starts to move. No controls run on this certificate. Meta and pages as for `169`, tail `00917a6d…`, book `d37ee665…` |
| 178 | any (all 65,536) | 17,648 | `51178935323` / `cbccfdb` (`f04f1525…`) | `161,186` + `4,425` members and one contract book of `1,225,692` rows (`169,942,356` B) | `163.0 s` / `643 MB` | Composed: `--remaining 26`, `initial_shifts=any`. First book that follows the camera. No controls run on this certificate. Meta and pages as for `169`, tail `d0e0763d…`, book `ebfe7ab4…` |
| 177 | any (all 65,536) | 17,649 | `51178935323` / `cbccfdb` (`f04f1525…`) | `161,186` + `4,425` members and one contract book of `858,721` rows (`128,810,380` B) | `160.1 s` / `511 MB` | Composed: `--via-delay 152 --segment --remaining 25 --joint`, `initial_shifts=any`. Accepted before that by the checker of run `51170787297` too (`158.2 s`). Two controls rejected by that checker: `--remaining 26` with the same tail, one changed row in the book. Meta and pages as for `169`, tail `7aae61c2…`, book `41e55254…` |
| 173 | any (all 65,536) | 17,653 | `51170787297` / `5cf9071` (`cb8ea414…`) | `161,186` + `4,425` members and one contract book of `921,568` rows (`139,357,933` B) | `254.4 s` / `724 MB` | Composed: `--via-delay 152 --segment --remaining 21 --joint`, `initial_shifts=any`. Meta and pages as for `169`, tail `29d45a08…`, book `7206f4a2…` |
| 169 | any (all 65,536) | 17,657 | `51170787297` / `5cf9071` (`cb8ea414…`) | `161,186` + `4,425` members and one contract book of `506,026` rows (`93,499,553` B) | `137.9 s` / `467 MB` | First composed bound: `--remaining 17`, `initial_shifts=any`. Three controls rejected: `--remaining 18` with the same tail, a tail made for `18`, one changed byte in the book. Meta `d54a4791…`, pages `f926ec7f…`, tail `ca82809e…`, book `c09cef4d…` |
| 168 | any (all 65,536) | 17,658 | `50776528171` / `593b71c`→`a3e7451` (`7c565ded…`) | `15,718,281` (`1,532,138,368` B) | `17,484.2 s` / `2,869,572 KiB` | `R314` (`--expect-shifts any`, `--jobs 2`; controls rejected in `39.2 s`/`39.5 s`); meta `b9ef7e3d…`, pages `86fe5cca…` |
| 166 | empty (`00 ff 00 ff`) | 17,660 | `50731302032` / `9f6159d` (`184bd9bd…`) | `11,968,521` (`1,160,090,832` B) | `12,268.2 s` / `2,304,732 KiB` | `R250` (`--jobs 2`; control rejected `29.3 s`); meta `25f73937…`, pages `f04b66b2…` |
| 165 | empty (joint `[165, 17826]`) | 17,661 | `50703506984` & `50706982549` / `afb05a0` (`d4cacc53…`) | `6,678,768` (`663,326,120` B) | `11,295.3 s` / `1,319,408 KiB` | `R230` joint bracket `[165, 17826]` in one run; meta `403c4bcb…`, pages `85090f4c…` |
| 164 | empty | 17,662 | `50703506984` / `afb05a0` (`d4cacc53…`) | `3,542,883` (`367,452,588` B) | `3,383.1 s` / `1,081,156 KiB` | `R220` (`--jobs 2`; control rejected `10.0 s`); meta `5f5ef816…`, pages `3dc6f990…` |
| 163 | empty | 17,663 | `50703506984` / `50700048943` (`d4cacc53…` / `019aecb5…`) | `1,785,804` (`383,954,512` B) | `1,819.9 s` (`1,586.5 s` `R212`) / `1,003,460 KiB` | Control rejected `22.3 s`; meta `2a3a8684…`, pages `0f3b5069…` |
| 162 | empty (joint `[162, 17826]`) | 17,664 | `50699248605` / `6679e89` (`79c79ef4…`) | `866,714` (`190,600,496` B) | `774.3 s` (`1,517.4 s` joint `R214`) / `765,616 KiB` | Control rejected `9.4 s`; meta `d342d69b…`, pages `90a06ad2…` |
| 160 | empty (joint `[160, 17826]`) | 17,666 | `50697389757` / `5a24caf` (`752f602d…`) | `239,625` (`58,060,912` B) | `183.9 s` / `602,672 KiB` | `R207` joint bracket; meta `9ecea45c…`, pages `cdc1a228…` |
| 159 | any (all 65,536) | 17,667 | `50772671796` / `8b86b86` (`c47751a4…`) | `216,127` | `52.2 s` / `681,028 KiB` | `R292` first `--expect-shifts any` bound; meta `4ea9e97c…`, pages `91356247…` |
| 152–158 | empty (brackets `[157/158, 17826]`) | 17,668–17,674 | `50640968824`–`50661436034` (`17d11a6`, `R191` `169.1 s`) | up to `258,107` (`56.5 MB`) | `169.1 s`–`1,705.8 s` | Early milestones & carry-folding / in-place timings in [semantics-lift.md](semantics-lift.md) |
