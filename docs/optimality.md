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
| Clock end | The first frame at whose end `$0770 == 2`, `$075F == 7` and `$075C == 3`; both ends count (`end − start + 1`) | The mode the game enters when the axe in 8-4 is touched, in the eighth world, at its fourth level. The level test excludes a moment after 7-4 when the first two hold but no finish follows (section 2). The frame can end in the middle of an instruction; the test is on RAM as it is then. |
| Region | NTSC | PAL and Dendy tables are mostly `UNPINNED`; Dendy's `vblank_start_line` (`291`, [#27](https://github.com/mikolalysenko/ratnes/issues/27)) is fixed in `crates/ppu/src/timing.rt:86` and pinned by `tests/test_ppu_regions.py`. |
| Other power-on parameters | Every `Choice` and `Picture` in `R1Choices.span` | The bound must hold on every console. `R1.Picture` also spans the PPU's whole-dot lead of 0 to 2 dots at power-on (R264). For the controllers' shift registers at power-on, `R1Seeded.lower` (R276) extends an accepted V1 certificate to all 65,536 initial shift pairs when both of the certificate's root masks are zero. The published `166` certificate has masks `00 ff 00 ff`, so it fixes both shift registers at zero, so it covers empty shift registers only; the `168` certificate below has zero root masks and covers every pair ([#33](https://github.com/mikolalysenko/ratnes/issues/33)). With no assumption about them, the bound is `168`: the proof-checked `liftcheck` of hosted run `50776528171` (tested tree `593b71c`, landed on `main` as `a3e7451`, SHA-256 `7c565ded0d38f26e1c3204476becd142cc5e3811eb55051384937d5dae430676`) accepted a `168`-frame certificate with `--expect-shifts any` and printed `initial_shifts=any` (`R314`; same goal, flags and image; `15,718,281` members, root masks zero; `17,484.2 s`, `2,869,572 KiB`; controls with a corrupted `AllStates` member and with a non-zero shift mask rejected). Before that it was `159`: the proof-checked `liftcheck` of hosted run `50772671796` (`main` commit `8b86b86`, SHA-256 `c47751a4c9c3eb55e48f2d57da269499c28b7e99af6462e456ab05a326133ce2`) accepted a `159`-frame certificate with `--expect-shifts any` and printed `initial_shifts=any` (same goal, flags and image; `216,127` members, root masks zero; `52.2 s`, `681,028 KiB`; a control with one corrupted `AllStates` member and one with a nonzero shift mask were both refused; run by the R1 owner as `R292`; held privately, meta SHA-256 `4ea9e97cdabbab9a073fd1919a9ebba6c4a38e7863dba12db2457ea1a70d6673`, pages SHA-256 `91356247a5b5be5620cbd09cfda2852f1aa064c3e7a93ff8f7e9577506f0a02e`). The executable console does not yet take the dot lead as a power-on parameter ([#14](https://github.com/mikolalysenko/ratnes/issues/14)). |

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
whole-dot `lead` of 0 to 2 dots). The bridge from `nes::PowerOn` maps `get_first` through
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
finish happens at the fourth level. In ordinary play the axe is only there. A run that reached
the ending anywhere else would be an exploit path and would be timed on its own. Until one of
two facts is proved (no console frame ends inside the moment after 7-4, or no finish happens
at another level), the two sides use these tests:

- **Lower bounds** are proved for the mode and world tests, which every finish meets. Each such
  bound also holds for the three-test goal, whose states are a subset.
- **The published run** is checked against all three tests: `R1Upper.Goal` and
  `liftcheck witness` with `--also` ([semantics-r1.md](semantics-r1.md)).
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
| R1 | Discharged on `main` in `crates/lift/proofs/R1Console.antt`: `R1Console.hardware : Chips cpu_clock_fn` discharges the seventeen component hypotheses from `crates/{cpu,ppu,cart,nes}`, so `R1Console.lower` and `R1Console.exact` carry no `Chips` premise (covering mid-instruction frame ends, delayed strobes, DMA stalls, and `2^64` counter rollover). `R1Choices.span` quantifies the lower bound over every `Choice` (including APU parity `get`, `alignment`, magic constants, DMC reload, open bus; CPU RAM remains `RamInit.Fill 0`) and every `Picture` (initial `vblank` and `overflow` flags, CIRAM, OAM, and palette bytes). `R1Interval.checked`, `R1Interval.ordered`, and `R1Interval.tight` prove two-sided bounds on the same program and clock |
| L in Rattle | `crates/lift`: L, an interpreter, a bit-level abstract step and a certificate checker. `verify_certificate_claim` / `verify_certificate_bytes` prove that any accepted file establishes `GameBoundSafe` and (with the header flag) `DmcSilentBound` on L ([semantics-lift.md](semantics-lift.md)). With `R1Console.lower` and `R1Choices.span`, the proof-checked `liftcheck` of hosted run `50731302032` (`main` commit `9f6159d`, SHA-256 `184bd9bd343ff958904aaf6ff6aa043fc7235c434e764dc1b6160eca1103a79f`) **accepted `166`** (`from-start`, packed V1, same goal and flags; `--jobs 2`, `12,268.2 s`, `2,304,732 KiB` peak; control with one corrupted `AllStates` member rejected in `29.3 s`; run by the R1 owner as `R250`; `1,160,090,832` B, `11,968,521` members; held privately, meta SHA-256 `25f739376a8090c546554c92452134850155e8d979dee02b097be6674d65bc50`, pages SHA-256 `f04b66b20a9ada67f4766056244c354d51db0670ed67bbc3a190943a78786e82`; gap `17,660` to `17,826`; `166` was checked alone, not as a joint bracket). Earlier **`165`**: `main`'s proof-checked `liftcheck` (`afb05a0`, run `50703506984`, SHA-256 `d4cacc53afb0d694e5ee645b4f42341802a47ad43c6337ca29daf746b0643bac`) **accepted the joint bracket `[165, 17826]`** in one run (`from-start`, packed V1, same goal and flags; run by the R1 owner as `R230` with the build of run `50706982549`, whose `liftcheck` has the same SHA-256: `11,295.3 s`, `1,319,408 KiB` peak; `663,326,120` B, `6,678,768` members; held privately, meta SHA-256 `403c4bcb3ed65cc25fdbb4b0dc26a9947e9998d9340b01f83c0c30daa1af33cf`, pages SHA-256 `85090f4c30aa5be412c6d4eae6406289a99ab8d5054e87663bf1633573077aae`; gap `17,661` to `17,826`). Earlier **`164`**: accepted (`from-start`, packed V1, `--jobs 2`, same goal and flags) in `3,383.1 s`, `1,081,156 KiB` peak (control with one corrupted `AllStates` index rejected in `10.0 s`; run by the R1 owner as `R220`; `367,452,588` B, `3,542,883` members; held privately, meta SHA-256 `5f5ef81615269f4abff902bbf7c7da40b6b75d9bfa21426bf14ed098242eae23`, pages SHA-256 `3dc6f990d4f060c3b1e4d701dd38db910b8ed2f52588aade6c82d375a121b47e`; gap `17,662` to `17,826`; `164` was not checked as a joint bracket). Earlier **`163` (history)**: the same binary accepted `163` in `1,819.9 s`, `1,003,460 KiB` (control rejected in `22.3 s`); the R1 owner's `R212` build (run `50700048943`) accepted the same `383,954,512`-byte certificate (`1,785,804` members; held privately, meta SHA-256 `2a3a868417d3553bc5a38056641c0e17d8fdd4a080d82dc1ced871f5e6d2872c`, pages SHA-256 `0f3b506917eb3e6dd556a2fcfab6087ec087728e2163f097a770a3f4f1d62de2`) in `1,586.5 s`, `1,003,600 KiB` (gap `17,663` to `17,826`; no joint bracket run covers `163` yet). Earlier **`162` milestone (history)**: `6679e89` (run `50699248605`, SHA-256 `79c79ef47c39ce30b4c85096cb66d26c5ee359c9a1fd3e72adca7caa8a7f8916`) accepted `162` frames (`from-start`, packed V1, `--jobs 2`, same goal and flags) in `774.3 s`, `765,616 KiB` peak (control with one corrupted `AllStates` index rejected in `9.4 s`); the R1 owner's `R199` build (run `50695945496`) accepted the same `190,600,496`-byte certificate (`866,714` members, frozen from the v3 generator whose reference checker accepted it in `218.2 s`; held privately, meta SHA-256 `d342d69b183bc259ead8797e9b0956c4309c39abe7d3340e0d9c1b092e8116bc`, pages SHA-256 `90a06ad2d128e9f2471e81d151fe553ff86a06776b434df6b1a8ae3e8b706b34`) in `720.6 s`, `765,648 KiB` (gap `17,664` to `17,826`; joint bracket `[162, 17826]` checked in one run by `R214` (owner's `R199` build, run `50695945496`, `1,517.4 s`, `547,488 KiB`)). Earlier **`160` milestone (history)**: `5a24caf` (run `50697389757`, SHA-256 `752f602dd40554336dcefd993fb97c572551b13f0fc7e5df316b8bf958ac78a4`, `183.9 s`, `602,672 KiB`; control rejected `2.9 s`), `R191` (run `50693178374`, SHA-256 `d959fe11f33ba3c066f14715fdd14236ed81b9fe1681c87abc0c53dcb067428b`, `187.3 s`, `602,832 KiB`; `58,060,912` B, `239,625` members; reference v3 checker `83.8 s`; first `T160` attempt rejected by both checkers for exceeding the per-member work budget; held privately, meta `9ecea45c0a0e8df83db34c4be866409573e6fd7d842d789acfce71701a2f2975`, pages `cdc1a22810ca51f24d518cfffd249c9261ae477c0abc3e6499b4deff7e4a8a90`), and `[160, 17826]` checked together by `R207`. Separately, `R191` checks the old `158` certificate in `169.1 s` (down from `741 s`; not combined with other speedups); `R193` packed bracket `[158, 17826]` still passes on checked `R189` (`1,446.9 s`, `440,016 KiB`, `17,867` pairs agree); and in `R198` checked `ratnes` matched the 2 KiB RAM digest at all `60` probe points across `17` branch cases (`5,142` branch steps, `0` mismatches). Earlier `from-start` milestones: `152` frames, `155` frames, `157` frames (`17d11a6`, run `50661436034`: raw bracket `[157, 17826]` in `417.1 s`, `900,884 KiB`; packed `157` in `339.2 s`, `286,356 KiB`), and `158` frames (`17d11a6`, run `50661436034`, digest `f70cef1e…`: packed `56,548,192` B in `1,446.8 s`, `439,700 KiB`, reconstructing `917,268,116` B SHA-256 `7f79cd10…`; raw `[158, 17826]` bracket in `1,705.8 s`, `1,280,148 KiB`, witness `17,866` frames: Start `40`, last `17,865`, billed `17,826`, `532,056,102` CPU cycles, both decoders agree on all `17,867` pairs). **Indicative `--jobs 2` timings** for `157`/`158` from adjacent shared-builder runs with proof-checked R138b (`6d93121`) and R148 (`6c6f1cf`; R155/BG `fff024f` later extended in-place to jumps and known branches), each compared against its own plain baseline — **never multiply them together**, and **in-place adds no robust gain on top of carry folding** ([semantics-lift.md](semantics-lift.md)): packed bracket R142 (`158`, R138b: `1,508.2 s`, `439,880 KiB`; `[158, 17826]`, `equal=false`, both decoders agree on `17,867` pairs); for `157` vs plain paired R151 (`268.5 s`, `504,904 KiB`), in-place R153 took `189.1 s` (`504,908 KiB`, `−29.6%`), plain paired R155 (R155 / BG `fff024f`) took `144.1 s` (`504,780 KiB`, `−124.4 s`, `−46.3%`), folded R141 took `158.5 s` (`500,808 KiB`, `−41.0%`; `146,825` rows, `15,255` reachable carry rows removed by `2,340` parent rewrites), and folded+in-place R158 took `206.6 s` (`500,812 KiB`, `−23.1%`); for `158` vs plain paired R149 (`1,016.8 s`, `808,980 KiB`), in-place R154 took `882.3 s` (`808,988 KiB`, `−13.2%`), folded R143 took `752.0 s` (`797,588 KiB`, `−26.0%`; `190,359` vs `258,107` entries, `48,372,456` vs `56,548,192` packed bytes), and folded R159 (R148) took `748.8 s` (`797,516 KiB`, `−26.4%`) |
| Exact lifted interpreter | Matches the console's RAM on every step of twenty runs (1,030,359 steps) |
| Abstract interpreter | Two prototypes in C, neither with a proved checker. The first ([lift-invariant.md](lift-invariant.md)) keeps a set of values per byte and has a C checker of its own. That checker accepted certificates for the title screen from power-on, for the last room, and, from power-on through the whole title and demonstration loop, that the end condition is not met within 173 steps of the first Start press; this row called that the first bound on the clock above, about the tool's own model. **Withdrawn as a checked statement.** The same kind of review ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) found this checker unsound too, and its scripts were rerun at intake on clean builds: a hand-built certificate of one node, whose only edge executes no instruction and returns to its own node, is accepted for any program with any bound, and twelve more small synthetic programs get the accepting line for false statements (a jump-table dispatch that keeps one target of several, a compare pruned against the wrong memory, an interrupt in the reset code's window, the same missing bus events as in the second tool). What the analysis found about the game is unaffected as observation: the generator stops at 174 because the display buffer's overflow is real (confirmed on the console), and scoped to the first level that overflow is what keeps an invariant from closing. The second ([lift-abstract.md](lift-abstract.md)): a step over known and unknown bits that agrees with the exact interpreter on all 17,845 steps of the published run and showed no unsound step in 39.6 million random cases. Its checker accepted a certificate that, from power-on with both controllers free, the end condition does not hold on steps 1 to 155 counted from the first Start press (a bound of 156), and this row called that the first bound on the clock above under R1's own conditions. **That claim is withdrawn.** A read-only review of the step and the checker ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) found the checker unsound, and each of its thirteen small synthetic programs was rerun at intake on a clean build with the same result: the checker prints its accepting line on all of them. On six, a concrete run reaches the goal, executes `BRK`, clears I or returns with NMI disabled, and the step given unknown inputs does not cover that run (a path is pruned against a recorded state without the relations the recorded path carried; a pull with an unknown stack pointer reads too few addresses; a read that may hit a register stops early; a write that only may hit `$2000` is taken as enabling NMI). On the others the accepted statement is false by the reviewer's reading of L, which is being checked against the proved definition in `crates/lift`: a controller that changes between two strobes of one step, the first write of a read-modify-write, an interrupt taken before the reset code reaches its idle loop or before the handler disables it, the dummy reads of indexed modes, `$2007` answered from the image where L returns any byte, a goal that already holds at power-on, and a verdict line that does not name the goal, the clock or the RAM fill it checked. The checker also links the generator's whole step, so it was never independent of it. On the game's own image the reset code runs two instructions with NMI enabled before the idle loop; the checker counts that window and ignores it. None of this shows that 156 is false; it shows that nothing certifies it. The tool is being repaired with every one of those programs as a test and a differential test of concrete against unknown inputs, and the old certificate will then be checked again. Until then this tool's numbers are measurements, and its earlier claim of no unsound step in 39.6 million random cases stands only for what those cases exercised (they never had an unknown stack pointer, a register address or a pruned path). The generator ends two steps into play: with a step counter in every member nothing merges across time, and the members multiply fourteen-fold with each step the player controls. No whole-game invariant yet (above) |
| Potential | Measured, not proved: an executable potential worth **16,398 steps** at the first Start press (the published run takes 17,809 steps) falls by at most one per step on 1.0×10⁹ transitions of L, after 21 real mechanisms of the game had each broken an earlier version; 16,167 without one optional assumption ([lift-gap.md](lift-gap.md), sections 5 to 8). The earlier 16,945 is withdrawn: five of its assumptions were false. Its proof obligations are ranked there by steps at stake; turning it into certificate members is in progress |
| Exact search on the console | From the state after the first 195 frames of the published run, with eight moves on controller 1 each held for one frame, controller 2 released, no Reset, and the avoid rule of [search.md](search.md) holding at the start and at every frame end including the goal, moving one pixel right needs six frames. The checked solver replays every recorded edge on the console and compares whole states in memory; that a frame ends at the first vertical blank, that the output buffer does not steer the console, and the bus wiring are proved from the console's own contracts. One hypothesis about the machine is left: that on every replayed cycle the CPU after the cycle is one fixed function of the CPU before, the byte read and the lines (nothing yet proves that of `Cpu::clock`; the CPU crate's current work). Outside the theorem: the starting state is built by unproved host code, and the six-frame run on the game, first made with the build that checks no proof, has since been repeated twice in the builder's sandbox with the executable the hosted job builds after checking every proof: for the snapshot that was merged (`3027b846`, executable SHA-256 `e1e53122afd98ce2cadf735b44b7324e405ba2634be9fb96718af09b03f38266`) and for `f5f946a` on `main` (`e1988ac51d0065a8741759ba5cf08c396c09933cf6fe20b3acc77d8f9e90bf50`), each time with depth 6, 15,902 states and 28,186 edges and both tests passing. Those runs read the game's image, so the hosted job cannot repeat them. A local result about one state (#29); a bound on the game needs the three reductions above |
| Attack on the lifted machine | 2.2×10⁹ steps with both controllers free, from the published runs, from power-on and from the anomalous states: no faster input and no control-flow anomaly observed; two RAM-corrupting overflows are reachable. On 1.7×10⁹ of those steps the four parts of the safety check were tested at every instruction: no failure. A one-pixel difference between L and the console on one witness was the conversion from steps to frames (a lag frame during play), not L: L matched the console's RAM on every step, and all eight witnesses are confirmed on the console. Observations, not proofs ([lift-attack.md](lift-attack.md)) |
| Current proved bound | **`168` frames** lower bound vs **`17,826`-frame** upper bound (gap **`17,658`** frames), for any controller shift registers at power-on: accepted by the proof-checked `liftcheck` of run `50776528171` (SHA-256 `7c565ded0d38f26e1c3204476becd142cc5e3811eb55051384937d5dae430676`; `--expect-shifts any`, `--jobs 2`, `17,484.2 s`, `2,869,572 KiB` peak; a control with one corrupted `AllStates` member rejected in `39.2 s`, one with a non-zero second shift mask in `39.5 s`; run by the R1 owner as `R314`; packed V1, `1,532,138,368` B, `15,718,281` members, `15,645,204` of them in the root; held privately, meta SHA-256 `b9ef7e3d5fb4947217cda3b4e9de6edf0af801f7670830e8e05f85fce5853351`, pages SHA-256 `86fe5ccaa2eb438e8614f2daedf2347e569d9c22449dccc9fe0842b50b81bb35`). Earlier: `166` frames for empty shift registers, and `159` frames for any (`R292`, see the power-on row). The upper end is the published run, which the joint bracket rechecked on run `50731302032`'s binaries ends with `$0770 = 2`, `$075F = 7` and `$075C = 3`. `liftcheck witness … --visits '0770&FF=01' 075F 075C` with the proof-checked binaries of run `50805908755` (`liftcheck` SHA-256 `c18772a9…`) replays the same run to the same receipt (`billed=17826`, `153.8 s`) and reports its route: at frame ends with `$0770 = 1`, the 16-bit key with `$075F` as its high byte and `$075C` as its low byte takes the values `0000, 0001, 0300, 0301, 0700, 0701, 0702, 0703` in that order, that is levels 1-1, 1-2, 4-1, 4-2 and 8-1 to 8-4. This is a property of this one witness, not a constraint on other runs; `166` accepted by the proof-checked `liftcheck` of run `50731302032` (SHA-256 `184bd9bd…`; `--jobs 2`, `12,268.2 s`, `2,304,732 KiB` peak; control with one corrupted `AllStates` member rejected in `29.3 s`; run by the R1 owner as `R250`; `1,160,090,832` B, `11,968,521` members; held privately, meta SHA-256 `25f739376a8090c546554c92452134850155e8d979dee02b097be6674d65bc50`, pages SHA-256 `f04b66b20a9ada67f4766056244c354d51db0670ed67bbc3a190943a78786e82`). Earlier `165`: joint bracket `[165, 17826]` checked in one run (`R230`, run `50706982549`, `11,295.3 s`, `1,319,408 KiB`, `liftcheck` SHA-256 `d4cacc53…`; packed V1, `663,326,120` B, `6,678,768` members; held privately, meta SHA-256 `403c4bcb3ed65cc25fdbb4b0dc26a9947e9998d9340b01f83c0c30daa1af33cf`, pages SHA-256 `85090f4c30aa5be412c6d4eae6406289a99ab8d5054e87663bf1633573077aae`). Earlier `164`: `from-start` clock, packed V1 (`367,452,588` B, `3,542,883` members; held privately, meta SHA-256 `5f5ef81615269f4abff902bbf7c7da40b6b75d9bfa21426bf14ed098242eae23`, pages SHA-256 `3dc6f990d4f060c3b1e4d701dd38db910b8ed2f52588aade6c82d375a121b47e`): accepted by `main`'s `liftcheck` (`afb05a0`, run `50703506984`, SHA-256 `d4cacc53afb0d694e5ee645b4f42341802a47ad43c6337ca29daf746b0643bac`, `--jobs 2`, `3,383.1 s`, `1,081,156 KiB`; control rejected in `10.0 s`; run by the R1 owner as `R220`); `164` was not checked as a joint bracket. Earlier `163` (history): packed V1 (`383,954,512` B, `1,785,804` members; held privately, meta SHA-256 `2a3a868417d3553bc5a38056641c0e17d8fdd4a080d82dc1ced871f5e6d2872c`, pages SHA-256 `0f3b506917eb3e6dd556a2fcfab6087ec087728e2163f097a770a3f4f1d62de2`): accepted by `main`'s `liftcheck` (`afb05a0`, run `50703506984`, SHA-256 `d4cacc53afb0d694e5ee645b4f42341802a47ad43c6337ca29daf746b0643bac`, `--jobs 2`, `1,819.9 s`, `1,003,460 KiB`; control rejected in `22.3 s`) and the owner's `R212` build (run `50700048943`, `1,586.5 s`, `1,003,600 KiB`); no joint bracket run covers `163` yet. Earlier `162` (history): packed V1 (`190,600,496` B, `866,714` members; held privately, meta SHA-256 `d342d69b183bc259ead8797e9b0956c4309c39abe7d3340e0d9c1b092e8116bc`, pages SHA-256 `90a06ad2d128e9f2471e81d151fe553ff86a06776b434df6b1a8ae3e8b706b34`): accepted by `main`'s `liftcheck` (`6679e89`, run `50699248605`, SHA-256 `79c79ef47c39ce30b4c85096cb66d26c5ee359c9a1fd3e72adca7caa8a7f8916`, `--jobs 2`, `774.3 s`, `765,616 KiB`; control rejected in `9.4 s`) and the owner's `R199` build (run `50695945496`, `720.6 s`, `765,648 KiB`); joint bracket `[162, 17826]` checked in one run by `R214` (owner's `R199` build, run `50695945496`, `1,517.4 s`, `547,488 KiB`) (earlier `[160, 17826]` by `R207`). Earlier `158` packed V1 on `R191`: `169.1 s` (down from `741 s`, separate figure); `R193` packed bracket `[158, 17826]` on checked `R189`: `1,446.9 s`, `440,016 KiB` (`17,867` pairs agree); `160` and `158` history in [semantics-lift.md](semantics-lift.md) |
