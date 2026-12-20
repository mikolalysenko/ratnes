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
| Power-on RAM | All `$00` | The game's reset routine skips clearing the top of memory when it finds a signature byte and six valid score digits there. The top of memory holds the flag that enables choosing a world at the title screen. With RAM left undefined at power-on, "start in world 8" may be a legal run. (Read from the reset routine of the image; the consequence is believed, not yet measured.) |
| Reset button | Never pressed, one power-on | A published, console-verified run ([TASVideos 6012M](https://tasvideos.org/6012M)) resets the console in the middle of frames to corrupt memory and execute data as code, and finishes sooner than any run that only uses the controllers. With Reset allowed the question is a different one. |
| Controllers | Both ports, any of the 256 button combinations at any time, including Left+Right | A standard pad cannot press opposite directions; the port can carry them. The game also polls the second controller. |
| Clock start | The first frame in which Start is held on either controller | Waiting at the title screen is free, so the state of the game when Start is pressed (its random numbers, its timers) is chosen by the player. |
| Clock end | The first frame at whose end `$0770 == 2` and `$075F == 7` | The mode the game enters when the axe in 8-4 is touched. |
| Other power-on parameters | Every value of `PowerOn` other than `ram` | The bound must hold on every console. |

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

### 1. The lifted machine (proved once, about the console, for any NROM program)

The console steps in master-clock cycles and has a PPU, an APU and a bus with decaying
capacitance. A game does not see most of that. The lifted machine **L** has only:

- the CPU's registers, the 2 KiB of RAM, the program ROM;
- two bits of the PPU: whether NMI is enabled (the last write to `$2000`) and whether the
  vertical blank flag may be set;
- the controller ports' shift registers.

It has three kinds of step:

- **instruction**: one official instruction, as `exec_instr` in `crates/cpu/specs` defines it.
  A read of anything that is not RAM, ROM or a controller port returns an arbitrary value (an
  oracle). A read of `$2002` also clears the flag. A write to `$4016` strobes the ports, which
  latch the buttons held at that moment.
- **tick**: a vertical blank begins; the flag becomes set. A frame of the console contains
  exactly one.
- **NMI**: the line to the CPU is "enabled and flag set", and the CPU answers its rising edge:
  when the line goes from low to high an NMI becomes pending, and a pending NMI is taken
  between two instructions, not before the instruction that follows the write that raised the
  line: push PC and P and jump through the vector. One tick can therefore cause a second NMI
  only if the program lowers and raises the enable bit while the flag is still set.

**Theorem R1.** Every run of the console from power-on, with Reset never pressed, projects to a
run of L with the same RAM at every instruction boundary and one tick per frame. (If the
program executes an unofficial opcode, L stops; a certificate must show that this is not
reachable.)

L is an over-approximation: it forgets when things happen inside a frame. That is sound for a
lower bound and it is what makes the rest tractable. It needs, from the crates: the CPU's
instruction theorem over a bus with oracle reads, NMI entry and the RDY stall
(`crates/cpu`); when the PPU raises and lowers the NMI line (`crates/ppu`); the memory map,
the ports and the DMA (`crates/nes`, proved).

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

S5 and S6 are the hard ones. A coarse member has to be closed under the abstract step, and
with enemies unknown the game's code does not stay inside its tables. How much of the enemies'
state a coarse member must keep is the open question, and it is settled by experiment with the
tools below, not by argument.

## Tools

- `tools/lift/`: the game as L runs it, generated from the image at run time: an exact
  interpreter (one NMI handler per step) checked against the console's own RAM on every frame
  of every published run, and an abstract interpreter with the search. C, not trusted.
- `crates/lift/`: L, the abstract step and the checker, in Rattle, with R3.
- No disassembly, table or level of the game is in this repository, and no hand-written model
  of its physics. Addresses of the game's variables appear only where a statement needs them.

## Status

| Part | State |
|---|---|
| Statement and defaults | This page; awaiting confirmation of the defaults |
| Upper bound | 17,826 frames, by replaying the published run |
| R1 | Not started; its prerequisites in `crates/cpu` and `crates/ppu` are in progress |
| Exact lifted interpreter, checked against the console | Not started |
| Abstract interpreter and search | Not started |
| Checker and R3 | Not started |
| Any lower bound | None |
