# The fastest completion of Super Mario Bros.: what is to be proved, and how

This page fixes the statement of the result this project is built for, what it trusts, and the
chain of reductions that makes a proof possible. What is proved so far stands in the
[status table](#status). Tracked in issue #25.

## The statement

> For every sequence of controller input, the number of frames from the first frame on which
> Start is held to the first frame on which the game is in its victory mode in world 8 is at
> least **T**; and a movie exists that takes exactly T.

The current interval for any finish is **2,329 ≤ T ≤ 3,389 frames**.
The [lower bound](#the-2329-frame-check) covers every allowed input.
[Elián’s replay](#the-3389-frame-replay) supplies the upper bound.
That leaves **1,060 frames** between them. Finding the minimum remains open.

A [second checked statement](#no-ending-before-world-1-1-is-finished-for-5839-frames) is about shortcuts
from World 1-1. As long as the game hasn’t counted 1-1 as finished, its ending can’t come before
frame 5,839.

We also time finishes at the axe in 8-4 separately. The best such movie
checked here takes 17,826 frames, counting the first Start press at frame 40
and the axe at frame 17,865. The lower bound applies to both goals.

The statement depends on choices. These are the defaults; each is a parameter of the theorem,
not a fact about the game.

| Choice | Default | Why it matters |
|---|---|---|
| Cartridge | The NROM image that TASVideos lists as `Super Mario Bros. (W) [!]` (the SHA-1 is in `tools/compare/corpus/smb_runs.json`) | Other revisions and regions are other games. |
| Power-on RAM | All `$00` | The game's reset routine skips clearing the top of memory when it finds a signature byte and six valid score digits there, and the top of memory holds the flags the title screen consults: with one byte set, B chooses the world; with another, A+Start begins in whatever world that byte names, on the very first press (measured, [docs/lift.md](lift.md)). Worse, a published console-verified run ([TASVideos 6012M](https://tasvideos.org/6012M)) starts this cartridge with RAM left over from another game and executes data as code; replayed here it meets the end condition in 17,577 frames on this clock ([docs/compare-ace.md](compare-ace.md)). It presses no button the theorem forbids. It is this row that excludes it. |
| Reset button | Never pressed, one power-on | Reset keeps RAM, so with it the warm-start path of the reset routine is reachable and the row above stops meaning anything. With Reset allowed the question is a different one. |
| Controllers | Both ports, any of the 256 button combinations at any time, including Left+Right; nothing else on the ports (bits 1 to 4 of a port read are zero) | A standard pad cannot press opposite directions; the port can carry them. The game also polls the second controller. Expansion hardware that drives the other bits is outside the statement. |
| Clock start | The first frame in which Start is held on either controller, on any CPU cycle of it, whether or not the program reads the port | Waiting at the title screen is free, so the state of the game when Start is pressed (its random numbers, its timers) is chosen by the player. Frames are the movie's own: frame 0 runs from power-on to the first vertical blank. |
| Clock end | The first frame at whose end `$0770 == 2` and `$075F == 7`; both ends count (`end − start + 1`). This is the moment when the game enters its final mode in the eighth world, and not yet the closing text. The checker looks only at these two bytes. For a recorded run we also ask for the whole closing text after it. For a finish at the axe of 8-4 also `$075C == 3` | The mode the game enters when the axe in 8-4 is touched, in the eighth world. The level test (`$075C`) tells a finish at the axe from one reached anywhere else. It also excludes a moment after 7-4 when the first two hold but no finish follows (section 2). The frame can end in the middle of an instruction; the test is on RAM as it is then. |
| Region | NTSC | PAL and Dendy tables are mostly `UNPINNED`; Dendy's `vblank_start_line` (`291`, [#27](https://github.com/mikolalysenko/ratnes/issues/27)) is fixed in `crates/ppu/src/timing.rt:86` and pinned by `tests/test_ppu_regions.py`. |
| Other power-on parameters | Every `Choice` and `Picture` in `R1Choices.span` | The bound must hold on every console. `R1.Picture` also spans the PPU's whole-dot lead at power-on (R264): every lead below nine dots since 2026-12-22, when the console's own lead became 6 to 8 (`clock::RELEASE_LEAD`), and 0 to 2 before. The certificates below that were accepted before this change came through executables proved against the older statement, so they speak for leads of 0 to 2 until an executable of the newer one has accepted them again. The composed `182` has been accepted again (run `51187032166`), and `184` was accepted by such an executable from the start: both hold for every lead of 0 to 8. For the controllers' shift registers at power-on, `R1Seeded.lower` (R276) extends an accepted V1 certificate to all 65,536 initial shift pairs when both of the certificate's root masks are zero. That theorem speaks of a finish at the axe; `R1Shifted.single` and `R1Shifted.lower` say it of any goal a certificate lists. The published `166` certificate has masks `00 ff 00 ff`, so it fixes both shift registers at zero, so it covers empty shift registers only; the `168` certificate below has zero root masks and covers every pair ([#33](https://github.com/mikolalysenko/ratnes/issues/33)). With no assumption about them, enumeration alone gives `168` (the composed bounds in the table below hold for every pair too, up to the newest one): the proof-checked `liftcheck` of hosted run `50776528171` (tested tree `593b71c`, landed on `main` as `a3e7451`, SHA-256 `7c565ded0d38f26e1c3204476becd142cc5e3811eb55051384937d5dae430676`) accepted a `168`-frame certificate with `--expect-shifts any` and printed `initial_shifts=any` (`R314`; same goal, flags and image; `15,718,281` members, root masks zero; `17,484.2 s`, `2,869,572 KiB`; controls with a corrupted `AllStates` member and with a non-zero shift mask rejected). Before that it was `159`: the proof-checked `liftcheck` of hosted run `50772671796` (`main` commit `8b86b86`, SHA-256 `c47751a4c9c3eb55e48f2d57da269499c28b7e99af6462e456ab05a326133ce2`) accepted a `159`-frame certificate with `--expect-shifts any` and printed `initial_shifts=any` (same goal, flags and image; `216,127` members, root masks zero; `52.2 s`, `681,028 KiB`; a control with one corrupted `AllStates` member and one with a nonzero shift mask were both refused; run by the R1 owner as `R292`; held privately, meta SHA-256 `4ea9e97cdabbab9a073fd1919a9ebba6c4a38e7863dba12db2457ea1a70d6673`, pages SHA-256 `91356247a5b5be5620cbd09cfda2852f1aa064c3e7a93ff8f7e9577506f0a02e`). The executable console takes the dot lead as `dot_offset`. |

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

### The 3,389-frame replay

**Elián** reached the ending from inside World 1-2 in **3,389 frames**
(`0:56.390`). The first Start press is on picture 40. The first picture
ending with both `$0770 = 02` and `$075F = 07` is 3,428. Counting both
ends gives `3,428 − 40 + 1 = 3,389`. The closing text follows.

On 28 December 2026 we replayed the original FM2 with
[`ratnes` at `10d33ca8`](https://github.com/mikolalysenko/ratnes/tree/10d33ca845d61414fa7cc6a5d3c81ca51e065546).
The timed interval took 1,211,113,620 master clocks, including six lag
frames. A replay of the first 3,428 pictures stopped before victory.
Including one more picture reproduced the finish. The closing text
marker occurred at picture 4,219. QuickNES and FCEUmm agreed on the
Start, victory and text pictures at default power-on.

On 1 January 2027 we replayed it with the
[proof-checked build of that day](https://github.com/mikolalysenko/ratnes/actions/runs/53159992409):
the same pictures and the same 1,211,113,620 master clocks. It also gave the same result from 26
power-on states, the 24 clock phases and two other fillings of the memory.

The movie is private. Its SHA-256 is
`236912186e5cee7752f69a9ce4c98d16dba39f23a0730ff0f9d7223cbaf26d31`.
To repeat the timing with the World cartridge image, set `MOVIE` to the
path of the original FM2 and run

```sh
ratnes run smb.nes --movie "$MOVIE" --frames 5100 \
  --split start=press-any:T --split end=ram:eq:0770:02,eq:075F:07 \
  --split text=ram:eq:0770:02,eq:075F:07,eq:0772:04 \
  --interval start..end --time
```

On 2 January 2027 the [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53344249791)
accepted the 3,389-frame witness with [whole-machine replay](semantics-lift.md#a-first-hit-upper-bound-for-a-masked-checkpoint).
The checker SHA-256 was
`e1d498a1345afa49c6cca5471478c8e22c080e979c812908a385ff06b02e1d3e`.
Its first match was at console cycle 102,114,972, including the pictures before Start.
The same movie cut one picture shorter gave `NoMatch`. Requiring the text marker
`$0772=04` as well gave picture 4,219, or 4,180 billed frames. The default
official-opcode monitor still reports `Unchecked` on this movie.

To repeat the first-hit check, run the following from the repository root with
the original FM2. The movie reader drops the empty power-on row. The digest
identifies the exact two-pad witness the checker reads.

```sh
python3 -B - "$MOVIE" <<'PYTHON'
import hashlib
import sys
from tools.video.movie_util import inspect_movie

movie = inspect_movie(sys.argv[1])
assert (movie.fmt, movie.region, movie.resets, movie.power_cycles) == ("fm2", "ntsc", 0, 0)
assert movie.first_start_frame == 40
prefix = bytes(c for pair in movie.pads[:3429] for c in pair)
assert hashlib.sha256(prefix).hexdigest() == "6cd62f94ea7e711efa15160de7edc2d4270bf73055c9c0ee6cc9c86bd08e8640"
with open("win.pads", "xb") as out:
    out.write(prefix)
PYTHON
liftcheck reach smb.nes win.pads '075F&FF=07,0770&FF=02' --whole
```

The witness uses the default boot parameters and empty shift registers.
[`R1Shifted.span`](../crates/lift/proofs/R1Shifted.antt) compares it with the
lower bound on the same cartridge, goal and clock. The lower bound still covers
all initial shift-register pairs and changes of the controllers on any cycle.

The [downloadable 3,416-frame
movie](../runs/README.md) finishes 27 frames later. Its comparison with Mesen
applies to that recording alone.

### The last two frames of the 3,389-frame replay

Fix the first 3,427 frames of the recording above, numbered 0 through
3,426. The first Start press was in frame 40, so 3,387 frames
have already been charged. From the resulting checkpoint
both controllers may change on every CPU cycle. Reset stays released.

The [checkpoint checker](semantics-search.md#checking-a-single-closing-frame)
can rule out victory on frame 3,427. That costs at least two more
charged frames for any finish from this prefix. The recording wins
on 3,428, so its final **two frames are optimal given this prefix**.
The bound for different openings still requires their own coverage.

To repeat the check, first prepare `win.pads` as above, then run

```sh
python3 -B - <<'PYTHON'
import hashlib
from pathlib import Path

prefix = Path("win.pads").read_bytes()[:2 * 3427]
assert len(prefix) == 6854
assert hashlib.sha256(prefix).hexdigest() == "b20fcd1663ec26b3dd67fecdd0905d7c8aa3460584f728678c8446885e54bf17"
assert next(j // 2 for j, b in enumerate(prefix) if b & 8) == 40
with open("prefix.pads", "xb") as out:
    out.write(prefix)
PYTHON
ratnes opening smb.nes --region ntsc --power-on-get-first 0 --power-on-dot-offset 0 \
    --after-pairs prefix.pads --silent 962 --cycles 32000 \
    --goal eq:075f:07 --goal eq:0770:02
```

The command checks the prefix from power-on. At cycle 102,055,411
it begins the new frame, follows 962 silent cycles and checks all
65,536 pairs at the latch. Success prints `excluded frame=3427`.
Changing the hint to 963 or the tail limit to zero should instead
report an inconclusive check. [`CheckpointCost.two-bytes`](../crates/exact/proofs/CheckpointCost.antt)
relates a successful exclusion to the inclusive bill from Start.

On 2 January the [checked executable](https://github.com/mikolalysenko/ratnes/actions/runs/53357712319)
(SHA-256 `888248533b8c5412b2e9aad6ebcb04c1dd41675afd33fe061dd2a79ee5f547ae`)
printed `excluded frame=3427 cycles_mod64=102055411 silent=962 tail=32000`
after 502 seconds. Both changed commands returned exit code 3,
`checkpoint inconclusive`. The following separate check on the same build
reported `independent pairs=65536 limit=5000000` for this power-on setting.

```sh
ratnes opening smb.nes --region ntsc --power-on-get-first 0 --power-on-dot-offset 0 \
    --initial-shifts --cycles 5000000
```

This last check removes dependence on the two controller shift bytes left
over at power-on. The [prefix argument](semantics-search.md#checking-a-single-closing-frame)
also covers prefixes that agree on the input bits used by the machine
and have the same first Start frame. It does not address a different
power-on picture or a different route to victory.

## What the theorem trusts

- The bytes of the cartridge image, by hash.
- That `Nes::cycle` in `crates/nes` is the console. This cannot be proved. It is tested against
  hardware test ROMs and compared with other emulators ([docs/properties.md](properties.md),
  [docs/comparison.md](comparison.md)).
- The Rattle compiler and proof checker.
- The part of `liftcheck` around the proved functions: it reads the arguments and files, compares the
  digests, calls the proved functions and prints the answer ([what it does](semantics-lift.md)). And the
  computer that runs it.
- The statement above.

Nothing else. In particular not the program that searches, not any abstraction of the game, and
not anything written by hand about how Mario moves. Everything of that kind either is proved
about the console once, or is checked on every step of a certificate by a small proved checker.

## The reductions

### 1. The lifted machine (proved once, about the NTSC console, for any NROM program)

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
finish happens at the fourth level. In ordinary play the axe is only there.
Both [Elián’s 3,389-frame replay](#the-3389-frame-replay)
and the downloadable 3,416-frame run reach the ending from World 1-2.
Until we rule out a frame ending during the transition after 7-4,
we use the following checks.

- **Lower bounds** are proved for the mode and world tests, which every finish meets. Each such
  bound also holds for the three-test goal, whose states are a subset.
- **The published axe run** is checked against all three tests by `R1Upper.Goal` and
  `liftcheck witness` with `--also` ([semantics-r1.md](semantics-r1.md)).
- **Elián’s 3,389-frame run** meets the mode and world tests, followed by the closing text.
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

- [The symbolic writer](../tools/lift/sym/README.md) groups states by
  known bits and writes candidate RLFT tables. Its worked example runs
  the separate checker on both an attainable bound and an overclaim.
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

### Distributed continuation search

A search can divide an opening into **starts**, the distinct entry states for the next
section. A **visit** is one arrival from the primary book, identified by its root and row.
Several visits can share a start. Each must admit the same destination slot, and the
cheapest arrival must pay enough. A worker can generate a joint book for a small group
of starts independently. The proof still requires assembling all visits and running the
unchanged checker on the complete certificate.

Use `python3 tools/liftcheck/batch.py` on Python 3.9 or later with the standard library.
This tool schedules work. It needs an existing extraction, a coverage search, and a local
writer for the continuation format. It has no game data or network client. Keep the
catalogue, assignments, results and logs in private storage. The scheduler never copies
the primary book or game image into the queue.

* `--source` is a TSV with columns `root`, `row`, `seed`, `charge`. The source has one row
  per visit. Start numbers are zero-based indices into the `--seeds` BSD1 catalogue
  (248-byte base rows). All starts must appear.
* `--coverage` has the same visits and charges plus `choices`, a comma-separated list
  like `old=7,other=21` of compatible book names and slots, or an empty field. Only
  choices shared by every visit of a start can be reused. Give each reusable book a
  `--credit NAME=UNITS`, including its terminal fee. The first adequate credit wins.
  These are proposals to check later against the actual books.
* To replan for a higher target, use `--previous FILE` in place of `--coverage`.
  This takes a complete TSV assignment with exactly the fields `seed`, `root`,
  `row`, `price`, `stage`, `slot`, `fee`, `payment`. The stage names the book.
  Each visit must occur once, with the original seed and a price equal to its source
  charge. Payment must equal price plus the book's fixed nonnegative fee.
* Each `--offer BOOK TSV` adds a new book's direct transfers for some or all visits.
  It takes exactly `root`, `row`, `seed`, `price`, `slot`, `paid`. The fee is
  `paid - price` and must be the same for the whole book. Offers can accompany
  either input above or stand alone. Only a common slot for **every** visit earns
  credit. The order is explicit credits first, previous books in order of first
  appearance, then offers in command order. The plan records the input digests
  and the queue includes the combined coverage table.
  Keep conditional transfers separate until their conditions have been enforced
  by the primary book. Neither a projected row nor an unchecked `collect` handoff
  establishes a direct transfer.
* For this price convention the strict cutoff is
  `(target - prefix) * scale + 1`. For every remaining start the planner takes the
  least depth d from 1 through the configured maximum that satisfies
  `min(charge) + (d + 1) * scale >= cutoff`. The last interval is counted once.
  Set `--max-depth` to the limit your writer supports (default 7). A larger required
  depth is an error. Optional `--groups` is a TSV with
  `seed` and `group` giving one numeric group for each remaining start. Within a group the
  planner sorts by decreasing depth and then start number and splits at `--size`.
  Use `--uniform-depth` to give every start in a job the same depth. For example,
  `--max-depth 12 --uniform-depth` keeps ten-step and eleven-step starts in separate
  jobs even if they share a group. A maximum above 9 requires this option.
* Both `plan` and `pool` take repeatable `--sum-limit LEFT RIGHT LIMIT` options.
  Use this when the writer adds two bytes, such as a base offset and an index.
  For example, two starts can have maxima (12, 2) and (4, 10). Joining them
  allows (12, 10), so `--sum-limit 0x20 0x21 15` keeps them apart. Addresses
  are distinct RAM cells in 0..2047, and the sum is an integer in 0..510.
  Decimal and hexadecimal with a `0x` prefix both work.

  The planner reads the largest allowed value in each start's local mask and
  uses 255 for a missing mask. It applies these rules in order within each
  pending group and depth restriction, before splitting by size. For one rule
  a start with maxima `a,b` can share any cutoff in `[a, LIMIT - b]`.
  Taking the earliest ending interval's upper endpoint repeatedly gives the
  minimum number of groups for feasible starts under that rule alone. A start
  already above the limit can only share a job with identical maxima for that
  rule. The planner retains every start. Pooling and widening happen first, so
  these limits cannot undo combinations already introduced by a merge.
  The campaign digest covers the ordered rules. They guide scheduling only.
  They imply no bound on later states, and the checker still checks every transfer.

For example, create a plan on the coordinator and pass its printed campaign digest
to the workers through a trusted channel. These values are illustrative.

```sh
batch=tools/liftcheck/batch.py
python3 "$batch" plan "$QUEUE" --primary "$PRIMARY" --image "$IMAGE" \
  --source arrivals.tsv --coverage menu.tsv --seeds starts.seed \
  --prefix 2 --scale 10 --target 6 --credit old=21 --size 16

python3 "$batch" work "$QUEUE" --expect "$ID" --image "$IMAGE" \
  --writer "$ADAPTER" --config "$CONFIG" --timeout 900 --limit 2
python3 "$batch" status "$QUEUE" --expect "$ID" --json
python3 "$batch" collect "$QUEUE" handoff.tsv --expect "$ID"
```

For a second campaign on the same starts, use a fresh queue. For example, with
an audited assignment and two further books, the planner can identify the starts
that still need a longer continuation.

```sh
python3 "$batch" plan "$NEXT" --primary "$PRIMARY" --image "$IMAGE" \
  --source arrivals.tsv --seeds starts.seed --previous assignment.tsv \
  --offer east east.tsv --offer west west.tsv \
  --prefix 2 --scale 10 --target 7 --size 16
```

On a shared filesystem each invocation takes one fresh job by default. `--limit N`
runs at most N sequentially. An atomic directory creation claims each job. A worker
publishes a finished directory in one rename. A failure stops that invocation, saves
the log in `failures/` and leaves the job available for an explicit retry with
`--job N` (zero-based). This keeps a failing job from blocking other starts. After a
machine loss, confirm the old process has stopped before removing its empty
`running/N` claim. Running jobs never count toward coverage.

For a long trial add `--history DIR` to `work`. Choose a private directory outside
the queue. Every attempt gets its own directory, so retries keep the earlier writer
logs and progress files. The worker writes `attempt.json` last. It contains the
campaign and job, writer and configuration digests, timeout in seconds, elapsed
nanoseconds through candidate checks, exit code when available, outcome and log
digests. A locally validated candidate includes its receipt digest. If a writer
times out, the last progress entry can help size the next run. History never
contributes coverage and stays local during export and merge.

On Linux and macOS, completed runs report the individual child's peak resident
memory in KiB as `maxrss_kib`. This is useful for estimating job sizes. Allow
extra room for the worker, concurrent jobs and changes to the search.

On Linux, `work --reserve-mib 3072` checks `MemAvailable` in `/proc/meminfo` before
launch and about once a second during the writer run. If less than 3 GiB remains,
the worker stops the process group, releases the claim and exits with code 2. A
fresh job stays pending so another machine can take it. An explicit retry retains
any previous failure. With `--history`, the attempt records the threshold, the
lowest observed availability in KiB and a `memory` outcome if the guard fired.
This measures host pressure. Keep a separate hard limit on the writer for bursts
between samples or a smaller memory allowance inside a container.

The locally chosen executable receives `CONFIG IMAGE OUTPUT` as three absolute paths
in a fresh working directory. It may read `sample.ids`, `sample.seed`, `depths` and
`span`. The environment variables `BWSEED` and `BWPROGRESS` name the local seed and
progress files. `RS6_DEPTH` and `span` give the maximum depth of the job. For jobs
through depth 9, `RS6_ORDER` and `depths` contain one depth digit per start. For
longer jobs the writer must support a single shared decimal `RS6_DEPTH`. In those
jobs `depths` has one decimal number per line and `RS6_ORDER` is unset to prevent
reading a depth of 12 as two separate starts. The adapter must use the given order, fail on incomplete generation,
and write its joint book beginning with `RLTJ` to OUTPUT only on success. Set bounds
on the writer's memory and threads on that host. The scheduler times out the whole
process group. It rechecks the local image, writer and config after a successful
run and records the writer and config digests, the exact assignment and
the hashes of the book and log. An adapter that calls another program should check
and record that program's identity too.

Some writers also emit a second joint book with individual frame contracts.
If assembly uses those contracts, add `--with-frames` to `plan` or `pool`.
The adapter must then write both `candidate.rltj` and `candidate-frames.rltj`
in its working directory. Each must start with `RLTJ` and contain a payload.
The job receipt binds both files. Export and merge transfer both, and
`collect` adds a `frames_sha256` column that stays empty for reused slots.
Two results with the same main book and different frame books conflict.
Without this flag the worker retains only the main book and its usual
metadata. Existing queues keep their original digests. The format check
does not establish that the frame contracts are valid or connect to the
same entries. Verify those properties during assembly and checker replay.

For disconnected workers, export a fresh queue, transfer it privately and assign
distinct job numbers. A second export can return just the completed jobs by repeating
`--job`. Transfer that directory back to the coordinator and merge it.

```sh
python3 "$batch" export "$QUEUE" outbound --expect "$ID"
python3 "$batch" work outbound --expect "$ID" --job 0 --writer "$ADAPTER" \
  --config "$CONFIG" --image "$IMAGE"
python3 "$batch" export outbound inbound --expect "$ID" --job 0
python3 "$batch" merge "$QUEUE" inbound --expect "$ID" --source-expect "$ID"
```

For more than a few jobs, use a fixed schedule across the independent
queues. The following example assigns four jobs to two workers. The first
worker is twice as fast and can fit a 16 GiB job. The second can fit 3 GiB.
The units of work are estimated milliseconds on a reference machine.

```sh
printf '2 16384\n1 3072\n' > workers.tsv
printf '0 32000 7400\n1 12000 2200\n2 13000 2700\n3 6000 700\n' > costs.tsv
python3 "$batch" schedule "$QUEUE" --expect "$ID" --shards 2 \
  --weights costs.tsv --workers workers.tsv
```

The output lists zero-based jobs in execution order for each worker. Send
the printed `schedule` digest, both data files and the campaign digest
to each worker. On worker 1 use the command below. Worker 2 changes
`--shard 1 2` to `--shard 2 2`. Each runs at most four fresh jobs in series.
Use the same export and merge procedure for results.

```sh
python3 "$batch" work outbound --expect "$ID" --shard 1 2 --limit 4 \
  --weights costs.tsv --workers workers.tsv --expect-schedule "$SCHEDULE" \
  --writer "$ADAPTER" --config "$CONFIG" --image "$IMAGE"
```

The schedule covers the full campaign, including completed jobs. Progress
on one host never moves a job to a different worker. Each worker skips
completed, busy and failed jobs as usual. Explicit `--job` retries are
separate. The schedule digest pins the campaign and the ordered assignments.
The worker checks it before claiming work. Recompute it after splitting a
queue. Keep using the host's runtime memory guard and hard process limits.

Without either file, assignments are round-robin. With `--weights` alone
give one job number and work estimate per line. With both files add the
estimated peak MiB as a third field. Give one relative speed and maximum
job size in MiB per line in `--workers`, in shard order. Separate fields
by whitespace. All estimates, budgets and speeds are positive integers.
The scheduler places jobs that fit the fewest workers first. Within that
group it takes the most expensive job first and chooses the eligible
worker with the earliest predicted finish time. If no worker fits a
job, planning stops before launching anything.

If a job times out or needs more memory than a worker has, split it in a
**new queue**. For example, the first command divides oversized failed jobs
into pieces of at most eight starts. The second shows how to select a
specific pending or failed job instead.

```sh
python3 "$batch" split "$QUEUE" smaller --expect "$ID" --failed --size 8
python3 "$batch" split "$QUEUE" retry --expect "$ID" --job 3 --size 4
```

Use `--pending` to split all oversized, unclaimed pending jobs, including
ones released by a memory guard. Repeat `--job` to select multiple job
numbers. Each listed job must be larger than the requested size and
neither running nor complete. The new campaign keeps the original visits,
charges, reuse decisions, depths and ordering within each job. It rechecks
and copies finished candidates with new receipts, including frame books
when required. It needs disk space for those copies. Only the selected
jobs change size. Unfinished jobs have no claims or failure history in
the new queue. The original queue and its workers remain independent.
Use the **new digest and job numbers** for workers on the new queue.
If a worker finishes in the original queue after the split, `merge` can
still bring over a result for an unchanged assignment.

A new grouping can import identical ordered assignments from an older plan if all
other inputs, prices and credits match. Supply each plan's own digest. Conflicting
books for the same assignment are errors. Both `status` and `collect` verify receipts
and return 1 while jobs are missing. Malformed data or a worker error returns 2.
`collect` only creates a new file for a complete plan. It lists the proposed book
and slot for every original visit. **No queue status is a proof.** Before making a
claim, reconstruct the transfers from the primary, check state containment and
priced paths including shared terminals, and verify the assembled packet with
`liftcheck` and the intended expectation flags.

### Sharing continuations across primary books

If two primary books reach the same start, a single writer job can try to
serve both. Use `pool` with a separate selection of visits for each book.
Each `--input` gives a distinct name, primary file, BSD1 catalogue, visit
TSV and number of frames still needed after that book's prefix. All inputs
must use the same image, scale and writer conventions.

```sh
python3 "$batch" pool "$QUEUE" --image "$IMAGE" --scale 10 --size 16 \
  --input first first.rltj first.seed first.tsv 4 \
  --input second second.rltj second.seed second.tsv 6
```

Use the usual `root`, `row`, `seed`, `charge` columns. Only the listed visits
are scheduled. Other starts in either catalogue are ignored. The plan records
hashes of both primaries, both complete catalogues and the selected visit files.
Root and row numbers may coincide across inputs. Within one input the pair
must identify exactly one visit.

The planner requires the same initial BSD1 tables. It compares the complete
row header, local byte masks and ordered pair descriptions, including the
contents of each relation. Two different relation numbers may name the same
table. Equal numbers alone do not establish a match.

Use `--merge-cell 7 --merge-cell 8` to combine starts without introducing
extra combinations of values. In the first pass, starts that differ only in
the mask for RAM byte 7 get one row with the union of those masks. The second
pass does the same for byte 8, requiring the new masks on byte 7 to agree.
For example, three starts with values (0,0), (1,0) and (0,1) reduce to two
rows. Neither includes (1,1). Pair constraints and price terms stay in the
comparison. Specify each byte once, in decimal or hex. Order can affect
the number of rows. Try the most repetitive byte first and inspect
`settings.pool.counts` in `plan.json` for the size after each pass.
With this option the planner reads each catalogue in seed order, hashes
even the unused rows, and keeps the relation table and the distinct groups
in memory. The handoff still identifies every original visit and charge.

To try a broader start, supply `--widen CELL` once per RAM address, in decimal
or with a `0x` prefix. This option is mutually exclusive with `--merge-cell`.
The planner unions the selected local masks only when
everything else agrees. An absent local mask leaves the byte unrestricted by
that row. This can introduce additional combinations of values. If the writer
cannot close the broader start, keep those inputs separate. `--min-depth`
requests a longer search on every pooled start. The configured maximum still
applies.

The queue uses the longest remaining duration as its target. In the example
the first book's charges increase by 20 units for scheduling, preserving their
margin against the longer target. A single continuation must cover the worst
visit. Use the standard `work`, `export`, `merge`, `status` and `collect`
commands with the printed campaign digest. The handoff restores the original
root, row, seed and charge, adding `origin` and `pool_seed` to identify the
source and the shared start. Check every original arrival against the resulting
receiver and its price. A pooled job cannot establish coverage of unlisted
visits or replace a checker replay.

### Finding shortfalls after splitting an arrival

Once the primary partitions some visits, a single price for each original start
can hide which branches need work. Use `margins` on the expanded assignment.
It reads three private tables and writes no queue.

```sh
python3 tools/liftcheck/batch.py margins --source arrivals.tsv --layout layout.tsv \
  --routes routes.tsv --target 8 --prefix 2 --scale 10 --pending work.tsv --json
```

* Use the same `--source` as for `plan`. Give the expected partition separately in
  `--layout`, with columns `seed`, `arm`, `dest`. List all arms of each start,
  numbered from zero. An unsplit start has only arm zero. Derive this layout
  from the original splitting plan so a lost branch is detectable.
* `--routes` has one row for every arm at every original visit. Its columns are
  `root`, `original_row`, `seed`, `arm`, `new_index`, `dest`, `stage`, `slot`,
  `price`, `fee`, `total`. The new row numbers (`new_index`) run from zero
  within each root. Every visit to a destination must name the same book
  (`stage`) and slot. Each book has a fixed fee including the terminal payment.
  The price before paying the fee must equal the original charge for a direct
  transfer and be at least that charge for a split transfer. The total must be
  the sum of the price and fee.

The report gives margins against the same strict cutoff as `plan`. In the example,
the cutoff is 61 units and a total of 60 falls short by one. If several destinations
use the same slot, `--pending` lists it once with the largest deficit, a visit at
that deficit, and the number of additional whole intervals needed if the entry
price stays fixed. It requires a new file. JSON includes the input digests and
separate counts for visits, starts, destinations and book slots.

To estimate what a longer restart could buy, repeat `--project-credit ROOT UNITS`
once per affected root. A credit applies once per visit. For example,
`--project-credit 1 10` adds 10 units to the projected margins of root 1.
The tool still validates the original payments and keeps the original report.
JSON puts the estimates under `projection`. The usual `--pending` file always
uses the original margins. Choose `--projected-pending FILE` instead for a work
list based on the estimate. It records the assumed credit for the worst visit
to each slot. A candidate restart must still be linked and checked.

A successful report means the tables agree arithmetically. Check that the
actual partitions cover the original states, that every destination accepts
its arrivals, and that the checker validates the prices. Keep these conditional
assignments separate from the direct transfers used by `plan`.

### Finding which continuations a change reaches

Use [`impact.py`](../tools/liftcheck/impact.py) to compare routes before
and after a proposed edit. Supply the compact joint books serving the
affected gates, including the original and proposed destinations.

```sh
python3 tools/liftcheck/impact.py --edits edits.tsv --save-index graph.json \
  --output endpoints.tsv packet/first.rltj packet/second.rltj
```

In `edits.tsv`, use the four tab-separated columns `source`, `exit`, `old`
and `new`, with decimal integers. Each gate row has the label
`2147483648 + 65536 * gate + row`. Give the source label, the exit number
starting at zero, and the old and proposed gate labels. The tool checks the
old destination at that exact exit. To track a route that stays in place,
repeat its old label in `new`. List an exit only once. Each change applies
on every visit, including a return to the same row.

For further queries, set `INDEX_SHA256` to the first report's
`index_sha256`. A saved index describes the books at the time of the scan.
Loading it verifies the index digest and skips the books. Rebuild it when
their bonds change. Keep the index, input tables and reports private.

```sh
python3 tools/liftcheck/impact.py --index graph.json --expect "$INDEX_SHA256" \
  --edits edits.tsv --cuts stops.tsv --output frontier.tsv
```

For a distributed scan, assign disjoint sets of books to workers. Each
worker can run `--save-index` without an edit list. Collect the index
files and each worker's `index_sha256` through a trusted channel. Merge
them with one `--shard` per index. You can scan changed books locally in
the same command.

```sh
python3 tools/liftcheck/impact.py --save-index left.json packet/first.rltj
python3 tools/liftcheck/impact.py --save-index right.json packet/second.rltj
python3 tools/liftcheck/impact.py --shard left.json "$LEFT_SHA256" \
  --shard right.json "$RIGHT_SHA256" --save-index merged.json \
  --edits edits.tsv --output updated.tsv packet/third.rltj
```

Leave out the previous index for a replaced book. If its shard also contains
unchanged books, rebuild that shard. The merge rejects overlapping gate
rows. It retains source paths as recorded by the workers, so the index
digest depends on paths and input order. Compare the reported book hashes
with the intended packet before using the results to schedule work.

An optional `stops.tsv` contains one column named `label`. A walk stops at
the first listed gate row on each path. Otherwise it follows all links,
including unpaid returns, and reports every row with an exit to a member.
A row with both kinds of exit is reported and its gate links are followed.
Repeated exits count separately in `member_exits`.

In the output, `before` and `after` are hexadecimal bit sets. Bit zero
represents the first data row of `edits.tsv`, bit one the second, and so
on. Each bit records which selected exits can lead to that endpoint.
The planner follows both versions of the graph in one traversal. It keeps
their bits separate, passing both sets along unchanged links together.
At an edited row each set follows its own links, including on returns to
that row. Only newly arrived bits travel farther, so cycles reach a fixed
point.
`origins_without_endpoint` counts selected exits with no path to a cut or
member. A path in this graph may be infeasible on the machine. The tool
does not check masks, prices, coverage of all possible starts or proof
listings. Use it to assign work and replay the assembled proof separately.

### Comparing sets of proposed continuations

Use [`offers.py`](../tools/liftcheck/offers.py) with a saved routing index
to find which combinations of work could cover the selected exits. Use
the same edits as above. The search follows the proposed destinations,
including any later redirects on a return.

```sh
python3 tools/liftcheck/offers.py --index graph.json --expect "$INDEX_SHA256" \
  --edits edits.tsv --needs needs.tsv --offers offers.tsv --plans
```

Both input tables are tab-separated, with a header.

* In `needs.tsv` give `source`, `exit`, `need` once for every edit. Use
  zero if the selected exit already has sufficient credit.
* In `offers.tsv` give `label`, `group`, `gain` once per candidate gate
  row and work group. Use a positive gain in the same units as the need.
  Group names begin with a letter and may also contain digits, underscores,
  dots and hyphens. A group can offer replacements at several rows.

Each path to a member needs one replacement with enough gain. A replacement
ends that path, so the calculation never adds gains at successive rows.
It assumes the same deficit throughout the old path and allows a visit to
skip an offer. Check these assumptions if an edge has slack or several
visits must share a fixed destination.

In the JSON report, pick at least one group from **each** list in
`requirements`. For instance, `[["early","left"],["early","right"]]`
allows either `early` alone or both `left` and `right`. An empty outer
list means no work is required. An empty inner list means a path has no
adequate offer. `profiles` groups exits with identical requirements and
`blocked` counts exits with an uncovered path. For positive needs, the
tool rejects a reachable row with no route to a member.

The calculation propagates alternatives backwards, discarding a list
when a subset already imposes a stronger requirement. This handles returns
without enumerating paths. The optional `--plans` lists every selection
with no redundant group. Omit it if there are many independent choices.
Both the requirements and the minimal selections can grow exponentially.
These projections guide scheduling. Each chosen replacement still needs
its incoming masks, prices, proof body and final assembly checked.

### Recovering the time spent waiting for an interrupt

A one-row gate loop can have a cheaper exit price inherited from a different
path. [idle.py](../tools/liftcheck/idle.py) checks for an enabled row with no
pending interrupt, no delay before the next tick and a jump to its own PC.
If its exit at that PC has an interrupt pending, the tick check has a full
frame to spend. Raise that exit to at least the row price plus one frame.

For a compact single-sided RLTJ v6 or v7 book, run

```sh
python3 -B tools/liftcheck/idle.py "$BOOK" candidate.rltj \
  --expect "$SHA256" --rom "$ROM" --pc 0x8057
```

The tool verifies the original book digest and the self-jump in the supplied
iNES or NES 2.0 NROM program. It reports the number of exits changed and the
largest increase, in price units. It keeps every later price delta relative
to its new predecessor. Recompute the gate prices and check the complete
result with `liftcheck`. The generator cannot establish which paths fire an
interrupt or which changes affect the lower bound.

### How far can the current gate prices rise?

[`gateprices.py`](../tools/liftcheck/gateprices.py) finds the largest simultaneous
increase at every gate row for a fixed routing, up to a cap. All amounts are
in **price units**. For example, with the [2,319-frame packet](../wip/smb-1-1/checkpoints/2319.json)
in a separate directory from the output, run

```sh
python3 -B tools/liftcheck/gateprices.py --limit 1000000 \
  --members "$PACKET/chain.rlft" --gates "$PACKET/slim.rlg" "$PACKET"/book-*.rltj \
  --request 0:0=23 --request 2:0=23 --save prices.rgp --write-gates candidate.rlg
python3 -B tools/liftcheck/gateprices.py --limit 1000000 --index prices.rgp \
  --request 0:0=143 --request 2:0=143 --trace 0:0
```

The first price is 260,138 units. The strict entrance test for 2,168
remaining frames needs 260,161. The planner finds 142 units available
at each root. Asking for 143 would require another 103 units at member
112346. The trace gives a limiting path as rows of
`[source, exit, spare, available, destination]`. Add `--gain 112346=103`
to examine that hypothetical improvement. Neither a hypothetical gain
nor an index can be used with `--write-gates`.

The reader accepts RLTG v1, RLFT v3 and RLTJ versions 2, 3, 6 and 7.
Supply one table's books, with one bond per gate row and starting prices
that satisfy the whole-frame test. The index freezes the inequalities
from the declarations and exits. Regenerate it on any change. For 2,319,
1,697,688 exits give 965,710 distinct constraints on 54,246 rows.
For the same source and destination only the smallest spare amount can
bind. Tied exits keep the first exit number.

The second pass through a compact book only keeps value sets for cells
that can appear in a price. It still counts the other cells when applying
insertions, deletions and edits. For [2,329](#the-2329-frame-check), the
full and filtered readers produced byte-identical indexes for all
1,697,777 exits across 54,258 rows. On one Mac mini the time to build
the index fell from 285.43 to 125.75 CPU seconds. At both starting rows
the largest increase was zero with those prices and destinations fixed.

For an experiment that changes only some books, add
`--cache "$PRIVATE_DIR"` to the first command. Use a private, disposable
directory. The report counts hits and misses. Repeat the command with
the new inputs, a fresh output name and the same directory.

The [cache](../tools/liftcheck/pricecache.py) keys each book by its bytes.
It also checks the gate tables used by that book, excluding the claims
and row charges. For every source and target it saves the smallest fixed
offset, computed as spare plus the source price minus the target price.
Changing prices shifts every exit of the pair by the same amount, so the
same exit stays tightest. On a hit the reader recovers the spare using
the **current** gate prices and segment bounds. The cache is for search
only. The proved checker still reads the actual certificate.

On the same Mac mini, building the 2,329 index took 127.32 CPU seconds
with an empty cache and 4.74 seconds on a second read with all 114 hits.
A candidate with 103 hits and 11 misses took 31.17 CPU seconds to read.
Both experiments produced byte-identical indexes to fresh parses of
their respective inputs. These times exclude solving and proof checking.

Write `U` for the original claim less the row's own charge. An exit with
spare `s` to a destination gaining `x` can pay `U + s + x`.
For a termless row with a positive offer, round this up to a multiple
of the step, leaving exact multiples unchanged. This is the inverse
of the [whole-frame test](semantics-lift.md#gates). Otherwise keep the offer.
Subtracting `U` gives a ceiling on the increase at the source.

The ceiling is monotone in `x`. With nonnegative spare it is at least `x`,
the [FIFO condition for time-dependent shortest paths](https://people.csail.mit.edu/bdean/tdsp.pdf).
Start at the fixed members and propagate ceilings backward in increasing
order. A later, larger label cannot tighten a settled one.

If a termless gate already uses the whole-frame rule, its spare may be
negative by up to `(U − 1) mod step` units for positive `U`. Even a capped
destination can then constrain the source. The solver queues each such
destination at the cap, and allows revisits. Every feasible increase is
bounded by the cap and by every propagated ceiling. The labels decrease
over nonnegative integers until all constraints hold, giving the greatest
solution. A trace stops at a member, the cap or the first repeated row.
For example, a pair of tight inequalities rounding down increases to
multiples of 2 and 3 can force both to the next lower multiple of 6.

The forward calculation sends only the unpaid part of a request to each
destination and takes the largest request at a shared row. For any finite
request, a common multiple of all the steps above the largest request
bounds this iteration. Raising every price by that multiple increases
each effective price by at most that amount. Version 2 of the index stores
spare relative to the effective price. Version 1 is still readable.

The program writes **candidate** gate prices. It keeps the books, member
bounds and routes fixed. It does not check machine steps. Rebuild the
segment if its bound changes and run the full `liftcheck` command on the
resulting files. A limiting path may have no corresponding controller sequence.

### Choosing a minimum-cost set of proposed changes

[`gateplan.py`](../tools/liftcheck/gateplan.py) compares changes that could
make a request affordable on the fixed routes in a price index. Each change
has a positive integer cost, paid once, and one or more proposed credits.
Each credit adds a positive number of units to **all** transfers from a
source to a target. A selector can be a single gate row (`6:0`), a whole
gate (`6:*`) or, for targets, a member (`m:112346`). Credits from different
changes add. Within one change, no two rules may touch the same transfer.

For example, build `prices.rgp` from the [2,329 packet](#the-2329-frame-check)
with the command above, omitting its requests and `--write-gates`. Model
three changes with illustrative costs and run

```sh
cat > menu.json <<'JSON'
[
  {"name":"start","cost":1,"credits":[["6:*","7:*",26]]},
  {"name":"four pixels","cost":3,"credits":[["98:*","16:*",184]]},
  {"name":"long walk","cost":6,"credits":[["16:*","51:*",160]]}
]
JSON
python3 -B tools/liftcheck/gateplan.py --index prices.rgp --menu menu.json \
    --limit 1000000 --request 0:0=121 --request 2:0=121
```

The minimum cost for this menu is 4. Moving the ground handoff by four
pixels at 46 units per pixel is enough for a one-unit request. Asking for
121 units at both entrances needs the change at the start too. A new
book can change the routes, rows and prices. These results only describe
the stated estimates on the old index.

The planner uses [implicit hitting sets](https://ijcai.org/proceedings/2023/215).
For a trial selection, propagate requests forward using the same integer
rounding as `gateprices.py`, subtracting the selected credits on each exit.
When a walk asks more than a member or the row cap can give, any solution
must buy at least one unselected change that affects that walk. Dropping
a selected change can only increase the demand. Remember the set of
remaining choices with each demand as it propagates, so a walk that
repeats a row keeps the choices from earlier visits.

Pick a cheapest selection that hits every such set found so far. The
search uses A* with the sum of the cheapest prices in disjoint sets as
a lower bound. Each new failing walk excludes the current selection.
The first feasible selection is optimal in this menu because it was
cheapest even under the constraints already learned. An empty set of
choices on a failing walk rules out the entire menu. Exhausting
`--budget` stops the search with an error and leaves the answer open.

### Reusing spare credit along a route

A shortfall at an exit may be smaller at the next row. To account for
each transfer, [horizon.py](../tools/liftcheck/horizon.py) takes the
[ordered routing index](#finding-which-continuations-a-change-reaches)
from `impact.py` and a table of spare credit. For a gate link this spare
credit is the right side minus the left side of the
[gate price inequality](semantics-lift.md#gates). The planner
uses a common unit throughout.

```sh
python3 tools/liftcheck/horizon.py --index graph.json --expect "$INDEX_SHA256" \
  --prices prices.tsv --alternatives extra.tsv --limit 640 \
  --bounds caps.tsv --requests requested.tsv
```

Each table has a tab-separated header. All fields are nonnegative integers.

* `--prices` has columns `source`, `exit`, `target`, `spare`. Supply one
  line for each indexed transfer, in exit order starting at zero for
  each source. Include waits and repeated targets.
* Optional `--alternatives` has the same columns. Each line adds one
  different receiver for that exit, with its own spare credit. Include
  only routes whose incoming state constraints have been checked.
* `--requests` has columns `label`, `credit` for the desired increase
  at each starting row. Optional `--bounds` uses the same columns for
  available increases. A member defaults to zero, a row to `--limit`.
  No increase may exceed the limit.

For instance, suppose one exit can reach either a member with 90 spare
units or a row with 20 spare units that can supply another 100. The
exit can cover 120. If another mandatory exit covers only 110, the row
can gain at most 110. A cycle with no tighter restriction keeps the
limit. The calculation assumes the contracts already cover the cycle.

The search works backward from small bounds. An exit gives an upper
bound when **all** its receivers have known bounds. For each receiver add its own spare credit
to its bound, take the largest sum for the exit, then take the smallest
of those results over the exits at a row. Since spare credit is nonnegative, an
unsettled receiver cannot lower a bound being settled. This finds
simultaneous ceilings without enumerating all paths or all combinations
of redirects. `Routing.solve` reuses the reverse index when the available
increases change.

The JSON `roots` list gives the label, request and ceiling. If any
request falls short, `limiting` lists the row, one limiting exit and
the ceiling for a chain of reasons. A null exit marks an input bound.
Otherwise `required` gives the positive increases and `edits` lists the
source, exit, old target and new target. The forward pass keeps an
existing transfer whenever it can pay and uses the largest demand at
a shared row. It does not minimize the number of changes.

Use `--trim-members` to find which proposed increases at terminal
members can be dropped together. The planner tries setting each
member's credit to zero in the order given by `--bounds`. Put costly
proposals first. A trial follows changed ceilings backward through
incoming transfers. If a requested row falls short, the planner
discards the trial. Otherwise it keeps the lower ceilings for subsequent
trials. Bounds on gate rows stay fixed.

For a feasible request, `members` lists the retained labels and their
available credits. The other output fields describe that reduced plan.
Each retained member is necessary given the others. Removing more
credits can only lower the ceilings, so a failed withdrawal never needs
a second try. Changing the order may yield a smaller set. For example,
if two exits can each use a separate member or both use a third, trying
the separate members first can leave just the shared one. An infeasible
request still reports the original shortfall.

The result describes only the supplied graph and margins. A proposed
price change still needs representable row prices, checked entrances,
all proof bodies and a complete replay.

### Choosing which rows to replace

Several deficient routes can meet at one row. A replacement there might
resolve all of them. [`separator.py`](../tools/liftcheck/separator.py)
finds a set of rows that intersects **every** underfunded path and
bounds the minimum cost of such a set for fixed destinations.

```sh
python3 tools/liftcheck/separator.py --index graph.json --expect "$INDEX_SHA256" \
  --prices prices.tsv --requests requested.tsv --bounds caps.tsv --costs costs.tsv
```

Use the index, prices, requests and optional bounds described above. Fix
one destination per exit first. The credit limit is the largest request.
The tab-separated `costs.tsv` has columns `label` and `cost`. List each
eligible row once, with a positive integer cost. Use 1 throughout to
minimize the row count. The model assumes a chosen row can replace its
whole continuation and cover the demand reaching it, even if its old
bound was lower.

A path is underfunded if the sum of spare credit along it and the bound
at its end falls short of the starting request. The planner works forward
from requests and backward from bounds. It retains edges that can occur
on an underfunded walk, then computes a minimum cut in this smaller graph.
This can join parts of different walks into a route that already has
enough credit. The planner checks coverage again using the original
margins. If even selecting every eligible row leaves a shortfall,
`feasible` is false and `uncovered` gives one such path.

On success, each entry in `rows` gives a label, the required credit at
the first selected row along a path, and the credit available there
before replacement. The set costs `cost`. To obtain a lower bound, the
planner packs underfunded paths. Each entry in `witnesses` gives a
positive weight and a path of labels. Use the smallest spare credit
between consecutive labels if there are parallel exits. The sum of
weights through any eligible row is at most its cost. Every valid set
must meet each path, so it must cost at least the total weight `lower`.
The planner makes up to `--retries` additional searches for witnesses
(default 32). When `exact` is true, the two bounds agree.

Optimality here concerns the choice of rows in the supplied graph.
The replacement contracts still have to be constructed and checked.

### Which transitions enter the last part of a short walk?

Suppose a short walk ends with a timer counting down. Many earlier
transitions may have entered the same timer mode and left it again.
To see which entrances matter at the end, mark the rows in that mode
and give explicit upper limits on the credit available at the selected
destinations.

```python
from tools.liftcheck import separator

trace = separator.Trace(routing, requests)
last = trace.last_entries(timer_rows, limits)
prior = trace.last_entries(movement_rows, last.upstream)
```

Use a fixed `horizon.Routing` and a map from starting row to requested
extra credit. The forward pass keeps the greatest demand reaching each
row. Each query works backward from the supplied limits and visits
predecessors only inside the selected region. A final exit may reach a
limit outside the region. There is no implicit limit at other members.

`last.exits` maps each incoming `(source, exit)` to its largest deficit.
`last.starts` covers walks whose final run begins at the starting row.
`last.rows` reports the deficits inside that run. All three maps omit
zero deficits. The prefix may contain cycles or earlier visits to the
region. To see why these numbers are exact for the supplied graph, take
the most demanding prefix to an outside source and subtract the exit
margin and the cheapest permitted suffix including its limit. A positive
difference gives a short walk by concatenation. No other prefix or
suffix at that exit can increase it.

For a preceding region, `last.upstream` takes the minimum of exit margin
plus suffix limit at each outside source. Passing these **limits** to the
next query accounts for the first region's margins once. Keep
the original routing and requests fixed across queries. Separate runs
that share rows are alternatives to investigate. Their deficits cannot
be added together. A graph walk can combine incompatible machine states,
so the result identifies where to try a finer partition. The checker
still has to verify every replacement and its connections.

This is a specialized use of the transition cuts studied by
[Pommerening, Büchner and Keller (ICAPS 2024)](https://ai.dmi.unibas.ch/papers/pommerening-et-al-icaps2024.pdf).
It uses the existing margins and two graph traversals. It needs no
linear programming solver.

### Looking for an existing continuation

Before generating a new suffix, try the receiver entries already on disk.
[`compatibility.py`](../tools/liftcheck/compatibility.py) compares the program
counter and the allowed values of each RAM byte and the A, X and Y registers.
It reads declarations from compact, single-sided RLTJ books (versions 5–7).
Supply a tab-separated file for the queries and another for the receivers.
Both have headers `label` and `contract`. Use unique nonnegative decimal
labels and zero-based contract numbers. A query can also have an `exit`
column. A blank or absent exit selects the contract entry. Exit numbers
start at zero. Receivers must be entries.

```sh
python3 tools/liftcheck/compatibility.py source.rltj queries.tsv receivers.tsv \
    --into suffix.rltj --nearest --list > candidates.tsv
```

Omit `--into` to search the same book. Each output row gives the query label,
the number of receivers with a compatible PC, the number of matches and the
first matching label in receiver file order. A match requires every projected
source value to fit the receiver, including its file-wide RAM sets. The tool
groups receivers by byte mask and intersects bitsets of receiver positions.
`--list` includes every match in the last column.

For a query with no match, `--nearest` finds the eligible receiver with the
fewest failing byte positions. Ties use file order. `first` then names this
near miss, `distance` gives the count and `cells` lists its decimal positions
(2048–2050 denote A, X and Y). When no PC fits, these fields stay blank.
A near miss always has zero matches.

Use this report to choose what to try or where to refine a split. Even a
zero distance leaves checks for other machine state, joint constraints,
timing, prices and coverage. Replay the assembled proof with `liftcheck`.

### Repeating a receiver search at several prices

When the entries are unchanged, [`maskplan.py`](../tools/liftcheck/maskplan.py)
can save the PC and byte comparisons from the same selections. Build the
plan once and record its SHA-256. Choose a new output filename. Labels
must fit in unsigned 64 bits.

```sh
pin=$(python3 tools/liftcheck/maskplan.py build source.rltj queries.tsv receivers.tsv \
    --into suffix.rltj --out trial.mask)
python3 tools/liftcheck/maskplan.py sweep trial.mask fees.tsv --expect "$pin" \
    --cutoff 640 --cutoff 1280 > nearest.tsv
```

`fees.tsv` has columns `label`, `fee` and optionally `group`. Supply every
receiver label once and a nonnegative integer fee in the same units as
the cutoffs. The sweep retains receivers at or above each cutoff. Repeat
`--exclude NAME` to omit groups, for example when the search would link
back to its own source. Fees are supplied by the caller.

Each row reports one query and cutoff. `eligible` counts receivers that
pass the PC, group and fee filters. `first` and `fee` identify the first
receiver at the minimum distance in the original receiver order. `ties`
counts all receivers at that distance. `cells` lists the first one's
failing positions. With no eligible receiver, the distance stays blank.

The plan stores one bit per receiver for each distinct conflict pattern.
The sweep counts the failing positions once per query and reuses the
counts across cutoffs. It runs without the original books. Rebuild if
either book, either selection or its order changes. The digest identifies
the saved plan and cannot detect subsequent edits to the source files.
Keep plans with the private search inputs. Check every selected link and
the full claim with the ordinary checker.

### Comparing changes to receiver groups

Use [`reprice.py`](../tools/liftcheck/reprice.py) when several proposed
changes affect the same receivers. For example, before rebuilding a group,
exclude it to see how many queries still have an exact byte match elsewhere.
Use the plan and digest above and give the receivers in `fees.tsv` group names.

```sh
printf 'scenario\tgroup\tfee\nwithout\tnorth\t-\nlonger\tsouth\t1920\n' > changes.tsv
python3 tools/liftcheck/reprice.py trial.mask fees.tsv changes.tsv \
    --expect "$pin" --cutoff 640 --cutoff 1280
```

This example assumes groups named `north` and `south`. The first output
scenario, `base`, uses the original fees. Each named scenario starts again
from those fees. Use one row per changed group within the scenario. An
integer replaces every fee in the group, including zero as a valid fee.
The value `-` makes the whole group unavailable even at cutoff zero.

For each scenario and cutoff, the columns `exact`, `one_cell`, `multiple` and
`unavailable` count queries whose nearest receiver has zero, one or several
missing byte positions, or which have no eligible receiver. `missing_cells`
sums the minimum distances over queries with an eligible receiver. Read it
alongside `unavailable`. Add `--details` for a row per query and cutoff,
including the selected receiver and its revised fee. Ties keep the original
receiver order. Even an exact byte match needs separate checks of joint
constraints, charges and the full transfer.

Run related scenarios together. The tool combines equal receiver sets and
counts how often each conflict mask occurs. When building a plan, keep
queries with similar conflicts next to each other. The CPU processes up
to 32 queries together. For wide plans with overlapping masks it also
shares sums within smaller groups. If a mask occurs three times in one
query and five times in its neighbor, both can reuse the first three
contributions. Query and receiver order stay unchanged.

The tool groups prices by the highest requested cutoff they meet. It
builds receiver bitmaps for those cutoffs, so a table with a different fee
on every row can still be swept at a few thresholds without storing a
bitmap per fee. Repeated cutoffs keep their first position in the report.

On CPU, when an edit only removes receivers, any surviving winner keeps
the same distance.
If every winner survives, the tool also reuses the first choice and tie count.
The eligible count always reflects the edit.

For a CPU summary of separate group removals, give each group its own
scenario. A query needs a second search only if all its nearest receivers
belong to the same group. For example, if two receivers in `north` and one
in `south` tie, removing either group leaves the distance unchanged. If
all three are in `north`, the tool finds the best alternative outside
`north` once. A scenario that removes both groups together still gets
a full search.

On little-endian Linux,
`--gpu "RTX 5090"` selects a single OpenCL GPU by a case-insensitive
substring of its name. This optional path requires an installed OpenCL
loader and a driver supporting OpenCL 1.2. Each work item compares 32
receivers at once, using integer bitsets for all 2,051 possible positions.
The GPU processes bounded batches of queries. It reports an error if a
table exceeds the per-buffer budget or the device fails. Omit `--gpu` to
run on CPU. GPU initialization can dominate small evaluations.

#### Trying changes in a running search

When each trial depends on the previous report, keep the distances in
memory between calls. Start Python in the repository root and pass the
plan digest from the original build as `pin`.

```python
from pathlib import Path
from tools.liftcheck import maskplan, reprice

def compare(pin, device=None):
    plan = maskplan.load(Path("trial.mask"), pin)
    fees = Path("fees.tsv").read_bytes()
    with reprice.prepare(plan, fees, [1280, 1920], gpu=device) as evaluate:
        for group in ("north", "south"):
            edit = f"scenario\tgroup\tfee\nremove\t{group}\t-\n".encode()
            print(group, list(evaluate(edit)))
```

Use `compare(pin, "RTX 5090")` for OpenCL. The CPU form is `compare(pin)`.
Each call includes the base case and applies changes to the original fees.
Pass `detail=True` to `evaluate` for the per-query report. Use the session
from one thread and leave the plan unchanged. Leaving the `with` block
releases its resources. A GPU session keeps multiple batches of up to 1,024
queries each, with a 512 MiB budget for saved masks, program counters and
distances. Each device buffer is limited to 64 MiB. Summary reports add
the counts on the device and transfer only the totals per batch. The
session saves these totals on the host by eligible receiver set, with an
estimated 8 MiB budget and at most 4,096 sets. For example, if a new fee
changes eligibility at one cutoff, only that set needs another scan.
Requests larger than this cache run directly on the GPU. Detailed reports
always scan the saved distances to find individual winners.

The CPU session budgets 96 MiB for saved distances by default. To raise
that limit on a larger machine, pass `cpu_mib=512` to `prepare`. Allow
additional memory for the plan, Python objects, and up to 64 MiB for the
base winners and group summaries. For a batch of independent single-group
changes, the session can cache the effect of each removal. A fee increase
that makes a whole group eligible needs only one search of that group per
query across the affected cutoffs. If the summary index would exceed the
cache budget the session uses the ordinary scoring path.
For plans that exceed the distance budget, use the streaming command above.
Changes to source or receiver states require a new plan and a fresh check
of proposed links.

### Keeping fractional position across handoffs

A movement bound can lose credit each time a handoff rounds away a
fraction of a pixel. The motion planner keeps one price for each possible
fraction. For example, try seven steps with a credit of 640 per step and
the following upper bounds on displacement, in units of 1/256 pixel.

```sh
python3 tools/liftcheck/motion.py --base 25088 --credit 640 --quantum 128 --require 26625 272 304 336 368 400 432 464
```

The last column gives the price left after subtracting the position term
rounded down to half pixels. At step seven the minimum is 26752, enough
to cover 26625 for every starting fraction. Keeping just the smallest
residual at every handoff would give 26368. The optional `--require`
also works backward and reports any shortfall by starting fraction.

For a branching graph, pass caps `(node, fraction, upper)` and edges
`(source, destination, advance, credit)` to `motion.ceilings`. For
each node the price is monotone and satisfies `P(x + width) = P(x) + width`.
An edge requires `P_dst(x + d) <= P_src(x) + credit` for every
`d <= advance`. Monotonicity makes the largest displacement sufficient.
Subtracting the position converts each edge to a difference constraint
with weight `credit - advance`. If the starting caps can reach a cycle
whose advance exceeds its credit, no finite prices work. Otherwise the
solver returns the greatest allowed prices at all reachable nodes.
`motion.requirements` takes lower bounds instead and returns the least
upstream prices needed to meet them.

These calculations depend on the supplied graph and movement bounds.
The certificate must still cover every machine transition, including
the ones that establish those bounds.

### Choosing which position splits to retain

When fractional carry matters, rounding a displacement at every instruction
can suggest an impossible run. [Trace partitioning](https://www.di.ens.fr/~rival/papers/esop05-partitioning.pdf)
keeps selected cases separate. [Schindler, Speck and Helmert](https://ai.dmi.unibas.ch/papers/schindler-et-al-icaps2026.pdf)
refine numeric intervals when an abstract plan fails. We use a related idea
for a fixed series of moves. The writer can ask where to distinguish the low
and high halves of a pixel to stay inside a given window.

Suppose the player starts at any fraction of pixels 33 through 46. Allow
a displacement of up to 2.5 pixels in either direction and a correction
of up to one pixel on every step. In units of 1/256 pixel this gives a
range of `-896..896`. Try keeping the player within pixels 0 through 79.

```sh
python3 tools/liftcheck/phase.py --start 8448 12031 --move -896 896 --window 0 20479 --steps 9
```

Rounding to whole pixels after each move would give pixels −3 through 82
after nine moves. The least expensive schedule keeps half pixels after
steps **4, 6 and 8**. At step 4 the low half allows pixels 18 through 62
and the high half allows 17 through 61. The distinction saves a pixel at
each end on the next move. After nine moves the window just holds.

Use `phase.plan(start, steps, charges, width)` for varying moves and windows.
Each step gives `(min_move, max_move, left, right)` in signed units. Positions
and limits are inclusive. Each `(count, cost)` choice divides a pixel of
`width` units into `count` equal bands. The command charges one unit for
each extra band. The API permits other nonnegative costs.

For each choice, add the move interval and round out to the occupied bands.
This is exact for the supplied interval model, including negative positions.
A backward pass excludes states that would miss a later window even with
exact fractions. It also finds the endpoints that would stay within every
remaining limit even with whole-pixel rounding. The search merges such
endpoints and recomputes the final bounds from the selected schedule.
A narrower interval reached at lower cost can replace a
wider one because addition and rounding preserve containment. Ties favor
the lexicographically first sequence of counts. `phase.bands` translates
each chosen interval into separate whole-pixel ranges for the writer.

The schedule minimizes the supplied cost. Like [certificate-aware search](https://arxiv.org/abs/2605.16472),
it leaves acceptance to an independent checker. A writer must establish
the starting states, movement limits, corrections and all transfers across
calls and returns. A schedule alone establishes no frame bound.

### Reducing the memory used by gates

A gate can inherit a large dictionary from the book that produced it.
A relation takes 8,192 bytes on disk and 65,536 bytes of flags when decoded.
The checker holds the gates together while it reads one book at a time.
Use a fresh output path to remove unused definitions before a replay.

```sh
python3 tools/liftcheck/gatepack.py chain.rlg small.rlg
```

For each gate, the tool keeps the sets and relations named by the table
or any row. It follows each row limit to its sum and each surviving sum
to its weight tables. It renumbers those definitions in their original
order. Gate and row numbers, RAM changes, prices and entrances stay the
same, so the books need no edits. The tool expects RLTG v1 with in-range
dictionary references. It does not check the proof. Use `small.rlg` in
place of `chain.rlg` in the full `liftcheck` command and its controls.

### Removing unreachable rows from a gate group

After changing a route, some gates may still serve rows that no entrance
can reach. [`sliceproof.py`](../tools/liftcheck/sliceproof.py) starts at
**every** entrance and follows every outgoing transfer of each row it
visits. It handles loops, repeated destinations and multiple entrances
to the same row. A member ends a path. The tool only needs the topology
for this decision.

Use it on one RLTG v1 file with the complete set of its one-sided compact
`--gate-joint` books. The group must have no outside references to its
row or contract numbers. Build an [index](#finding-which-continuations-a-change-reaches)
from those exact files with `impact.py`. Run from the same working
directory if the index contains relative paths. Use distinct base names
and a new output directory.

```sh
python3 tools/liftcheck/sliceproof.py gates.rlg reduced --expect "$GATES_SHA256" \
  --index graph.json --index-sha256 "$INDEX_SHA256"
```

Keep the inputs unchanged during the run. The tool checks their digests
and compares the index with the original bonds. It preserves gate numbers,
keeps surviving rows in order and renumbers them within their gate.
It combines RAM writes across deleted rows so that each remaining row
decodes from its new predecessor. It updates the entrances, bond tags
and destinations, then [prunes uncalled contracts](#removing-unused-contracts-from-a-gate-book)
in books that lost bonds.

Use the gate file in the output directory. The JSON report lists the
books in index order. For `replace`, use the file in the output directory.
For `reuse`, keep the original. For `omit`, leave out that book. Run the
complete proof again with the new group. Only the checker establishes
that the reduced candidate proves the requested bound.

### Checking a few gate books before replaying the whole proof

Use `tools/liftcheck/screen.py` to isolate a failure or divide a first pass
between machines. For each gate table, `liftcheck` checks the books in command
order, then asks whether all gate rows are served. A worker can therefore
catch a bad contract or transfer without reading every other book in that table.
**A screen cannot establish a bound.** Run the original complete command and
its negative controls before relying on any proposed repair.

Put the private input files in one directory with simple filenames. Include
`cases.json`, a list of named argument lists. The arguments follow the local
image path in a `liftcheck` command. For example, a small synthetic case can
use the following format.

```json
[
  {
    "name": "chain",
    "args": [
      "prefix", "--blocks", "pages", "--jobs", "1",
      "--via", "0000&FF=01,0001&FF=00", "--via-delay", "2",
      "--segment", "table", "--remaining", "3", "--gates", "0", "gates",
      "--gate-joint", "a", "--gate-joint", "b", "--gate-joint", "c",
      "--expect-before", "5", "--expect-clock", "from-start",
      "--expect-flags", "3", "--expect-goals", "0001&FF=01", "--expect-shifts", "any"
    ]
  }
]
```

Use a single segment, one job and at least two distinct books in the gate
table you want to split. The default is table zero.
If the segment uses auxiliary tables, put `--also TABLE` with its optional
`--also-joint FILE` before the handoffs (`--hand T COUNT U ROW`). Declare
both tables before a handoff. Put all handoffs before the first `--gates`
and each table's books together immediately after its `--gates T FILE`.
Keep `--threads` out of the case.

For a small first gate followed by a large group at `--gates 1 later`,
pass `--gate-table 1` to the scheduler, each worker and the collector.
Every worker keeps the small gate and all its books, all auxiliary tables
and the original handoffs in place. Only books from table 1 are distributed.
Use distinct gate filenames so a missing row in the first gate cannot
be mistaken for the expected missing row in `later`. Each worker repeats
the earlier checks, so grouping several books per invocation can save time.

Put the lowercase SHA-256 of each input and
`cases.json` in `SHA256SUMS`, one digest and filename per line. Supply the
digest of that manifest separately from a trusted source. The image and the
checker stay local. The worker only needs the manifest, case file, shared
inputs and its own books. To see the exact files to send, run the first
command on the source machine. Run the second on the worker.

```sh
python3 tools/liftcheck/screen.py packet --expect "$PIN" --case chain --shard 1 2 --files
python3 tools/liftcheck/screen.py packet --expect "$PIN" --case chain --shard 1 2 \
  --checker build/liftcheck --image game.nes --threads 2 > first.jsonl
```

For an existing packet with its own manifest, `--manifest PACKET.sha256`
selects that file. A separate `--case-file PATH SHA256` supplies a pinned
case list without changing any packet bytes. In this mode `--files` lists
only files inside the packet. Distribute the external case list and its
trusted digest separately. Each result records both digests.

Shards are one-based and take books round-robin. Use `--book NAME` repeatedly
to select books in a specific order before sharding. When runtimes differ,
pass the same `--weights costs.tsv` to every worker. Use one filename and
positive integer per line, separated by whitespace. Give each selected
book one weight, such as its elapsed milliseconds from an earlier run.
The scheduler assigns the heaviest book first to the shard with the least
work assigned so far. Ties use selection order, then shard number. Use
the same book selection, order and weights for every shard. For different
machine speeds or memory budgets use the same `--workers` format as
`batch.py schedule`, with rows of `BOOK WORK MIB` in the weights file.
An idle shard needs no packet files and produces no output.

Use `--schedule N` to print all assignments before transferring any large
files. It needs only the manifest and the pinned case list, plus any
weights and worker limits. Give each worker the same settings and the
printed `schedule` digest. For example, on worker two of three, use

```sh
python3 tools/liftcheck/screen.py packet --expect "$PIN" --case chain \
  --weights costs.tsv --workers workers.tsv --shard 2 3 --expect-schedule "$SCHEDULE" --files
```

Supply the same digest for replay. It covers the manifest, case list,
case name, ordered assignments and group size. A change to the partition
on any worker fails before replay. Each record also includes the actual
book digests, including any separately pinned replacement.

If a worker stops, give it its own partial log and the original schedule
digest. For example, to resume the second worker and write a fresh log, run

```sh
python3 tools/liftcheck/screen.py packet --expect "$PIN" --case chain \
  --weights costs.tsv --workers workers.tsv --shard 2 3 --expect-schedule "$SCHEDULE" \
  --checker build/liftcheck --image game.nes --resume partial.jsonl > second.jsonl
```

The worker copies completed missing-gate records with the same thread count
into the new log and retries everything else. It checks the packet, schedule,
case, checker and image digests, the book group, command and diagnostic
before reusing a record. Malformed lines, duplicate jobs and records from
another shard fail before any replay. Keep complete JSON lines only. To stage
the retry, add `--files` to the same command and omit the redirection. This
lists the packet inputs still needed, so completed groups need no transfer.
Use the new log alone for this shard in `--collect`. Do not append to the
input log or combine `--resume` with `--replace`. The worker logs are trusted
for scheduling only. The final stock check still reads the full packet.

Each checker thread can hold a decoded contract. Before assigning a compact
RLTJ file (formats 5 through 7), inspect its largest listings with

```sh
python3 tools/liftcheck/bookstats.py --threads 6 --row-budget 130000 packet/a packet/b
```

The tool reads the declarations and skips the encoded listings. It emits
one JSON record per file with its SHA-256, total rows, and the largest
contracts by side and index, both zero-based. For each thread count up to
the requested maximum, `concurrent_rows` sums that many largest listings.
`fitting_threads` gives the highest useful count that fits the supplied row
budget. Zero means that even one listing is too large for that budget. Use
this to flag work for another machine or a smaller proof. Choose a budget
from local measurements on similar books. Tables, exits and the number of
facts per row also affect memory. Counts describe the file layout only and
provide no evidence of coverage.

If one book has unusually large contracts, use `--thread-cap BOOK N` to limit the threads used for
that book. Repeat the option for other large books. Each invocation uses
the smallest of `--threads` and the caps on the books in the group.
On Linux, `--rss-limit-mib N` samples the checker's peak resident memory
from `/proc` about every 50 ms. It stops the job as inconclusive if a
sample exceeds N MiB. This is a sampled guard and can miss short peaks.
`--reserve-mib` watches the available memory of the whole host.

For example, suppose a worker using six threads stopped while checking
book `b`. To retry it with two threads while retaining completed jobs on
the same schedule, run

```sh
python3 tools/liftcheck/screen.py packet --expect "$PIN" --case chain \
  --expect-schedule "$SCHEDULE" --threads 6 --thread-cap b 2 \
  --rss-limit-mib 3200 --reserve-mib 1024 --resume partial.jsonl \
  --checker build/liftcheck --image game.nes > retry.jsonl
```

The schedule digest covers assignments and grouping. The effective thread
count is checked for each resumed group, so changing one cap only triggers
rechecks where the count changes. Reuse the same caps with `--weights-out`
to account for mixed thread counts on a worker. Retain those settings when
using the timings to estimate future work.

Save each worker's standard output in its own JSON Lines file. A coordinator
can check coverage without copying the books back. Use the original schedule
options and supply local copies of the expected image and checker for hashing.
For example, after a two-worker round-robin run, collect both logs with

```sh
python3 tools/liftcheck/screen.py packet --expect "$PIN" --case chain \
  --schedule 2 --expect-schedule "$SCHEDULE" --checker build/liftcheck --image game.nes \
  --collect first.jsonl second.jsonl --weights-out next.tsv --pad-mib 256
```

The report lists the jobs in shard order and totals the recorded seconds
on each shard. It checks the exact assignment, book digests, arguments,
tool and image hashes and reclassifies the recorded output. Exit 0 means
all groups reached missing-gate diagnostics. Exit 1 identifies groups with
other rejections. A missing, repeated, stopped or inconsistent job causes
exit 2. Omit `--weights-out` and `--pad-mib` to review a rejected or
grouped run. Collection assumes trusted worker logs and never executes
their commands. A full replay still has to check every bond and the claim.
Keep replacement trials separate from the original packet's logs.

For a complete run of individual books with only missing-gate diagnostics,
`--weights-out` creates a new file for the next schedule. The work estimate
is elapsed milliseconds rounded up, at least one, multiplied by the original
worker's relative speed. Without `--workers`, this assumes equal throughput.
Calibrate speeds for the thread counts in use. The optional `--pad-mib`
adds a third column for use with `--workers`. It rounds the measured peak
resident set up to MiB and adds the chosen margin. Pick a margin for the
machine and expected changes to the books. This estimate cannot enforce
a memory limit. Continue to use runtime guards.

By default each book
runs alone. Use `--group N` to share the loading cost across up to N books
per invocation. A failed group may have unchecked books after the first
failure. Rerun those individually. Every group must omit at least one book.

To test a new version in place of `b`, leave the original packet untouched.
The replacement needs its own trusted digest and must refer to the same
gate numbering as the packet.

```sh
python3 tools/liftcheck/screen.py packet --expect "$PIN" --case chain \
  --book b --replace b revised.rltj "$REVISED_PIN" \
  --checker build/liftcheck --image game.nes --timeout 400 --reserve-mib 3072
```

The worker checks all selected files before invoking the checker. Keep
them unchanged during the run. The default timeout is 600 seconds per group.
`--reserve-mib` polls Linux available memory. JSON Lines records the command,
digests, exit code, output, wall time and, on Linux, peak resident memory
(`maxrss_kib`) for each completed invocation. Keep these
records private. The screen exits 0 only when **every** group produces the
exact missing-row diagnostic for its gate table (`unserved`). This tells
you how far the checker got. Another checker rejection gives `rejected`
and exit 1 after the remaining groups. Input errors, interruptions and
unexpected responses stop the screen with exit 2.

### Removing unused contracts from a gate book

When a search reuses part of an older proof, the checker still visits
every contract written into the file. [`prune.py`](../tools/liftcheck/prune.py)
keeps the contract named by each bond and follows every call transitively,
including calls in cycles and forward references. It drops the other
contracts. Use it on a one-sided compact RLTJ book (version 5, 6 or 7)
passed as `--gate-joint` whose only public entry points are its bonds.
Any separate reference to a contract number could go stale.

```sh
python3 tools/liftcheck/prune.py original.rltj smaller.rltj --expect "$BOOK_SHA256"
```

Give the original file's SHA-256 and an unused output path. The writer keeps
the surviving contracts in order, renumbers their calls and bond roots and
recomputes entry deltas across gaps. Bond tags, destination words and the
order of instruction rows within each retained contract stay the same.
The JSON report gives both digests and counts of contracts, rows and bytes
before and after pruning.

To share implementations within a book, add `--share`. The writer compares
the entire decoded entry, including its price and RAM facts, then requires
identical bytes for the writes, allowed stores and ordered exits. The exits
use deltas from the same entry. A hash match only selects candidates for
the equality check. The writer leaves bonded roots distinct.

When internal contracts offer the same interface, calls go to the reachable
implementation with the fewest instruction rows. Ties prefer the smaller
listing, then the earlier contract. A second walk from the bonds removes
any dependencies that the chosen implementations no longer need. This
minimizes rows within each group and can miss a smaller combination across
groups. Checking an input digest and matching interfaces do not establish
the correctness of either implementation.

Run the full checker again with the candidate in the original book's place.
Only the checker verifies the rewritten contracts and their connections
to the rest of the proof.

### Specializing a relation after a call

A row can know that a pair of bytes belongs to a relation even when the
checker cannot derive that fact at a return. If the row already fixes one
of the two bytes, the same condition can be written as a set on the other.
For example, when the first byte is exactly 2, keep just the second-byte
values allowed by row 2 of the relation. When the second byte is fixed,
use the corresponding column.

[`cofactor.py`](../tools/liftcheck/cofactor.py) tries this change in
single-sided compact books. Give the input file's SHA-256 and a new path.

```sh
python3 tools/liftcheck/cofactor.py original.rltj candidate.rltj \
  --expect "$BOOK_SHA256" --pair 0x71a 0x71c --pc 0x80f3 \
  --entry-pc 0x8057 --after-call 0x8082
```

The two optional filters select contracts by entry PC and runs of consecutive
listing rows at the requested PC immediately following a call at the given
address. The latter skips a pair already asserted by the caller. These are
listing-order filters. The rewrite uses only facts on the row being edited.
Repeat `--contract INDEX` to limit the scan to selected zero-based contracts.

The tool intersects the row's known bits and sets for each byte. It skips
ambiguous pairs, empty intersections and cases where neither byte is fixed.
It removes a redundant pair or replaces it with the exact nonempty
intersection if the book already has a set for it. Entry rows, calls,
exits, prices, cuts and bindings remain unchanged. With the filters above,
a scan of 9,693 contracts changed four internal rows in two contracts. The
result matched the separately prepared candidate byte for byte.

The output is a **candidate**. Equivalent sets of concrete states can still
behave differently under abstract execution. Replay the edited book and
check the full packet before relying on a bound.

### Making terminal contracts smaller

When many exits go to the same unrestricted, zero-height member, their
separate RAM facts may add work without helping the next step. The optional
[`fold.py`](../tools/liftcheck/fold.py) generates a **candidate** for a
fresh check. Choose a compact, single-sided book with a distinct contract
for each binding. Confirm the member in the associated certificate first.
For example, to try gate 2 and terminal member 2, run

```sh
python3 tools/liftcheck/fold.py packet/b shorter.rltj --expect "$BOOK_SHA256" \
  --gate 2 --terminal 2
```

The input digest is for the book itself. The tool groups exits to that
member only when their row price is at least one frame above the entry
price. It keeps the price, registers, console state and identical RAM bits
of each group, and removes local sets, relations and limits from those exits.
Exits with different prices or machine headers stay separate. It copies
every other exit with its original destination, including branches that
return to a gate without paying for a frame.

If the last instructions have many nearly identical rows, try simplifying
them too. For instance, add `--pc 0x8065 --idle-pc 0x8014 --keep-cell 0x30`
for a program with a final branch at `$8065` and an idle loop at `$8014`.
The second address is eligible only when no NMI is pending. Repeat the
options for additional addresses. At those PCs the tool retains RAM bits,
register sets and the named RAM sets, and drops other local sets, relations
and limits. It removes duplicate instruction rows only when they also have
the same splits. When simplifying listings, it also clears fixed RAM bits
from the grouped terminal exits. It leaves first rows, calls and contract
entries intact.

Use a new output path on a filesystem that supports hard links. The JSON
report gives the candidate's digest and row counts. Dropping facts can
make a later instruction or transfer fail. Screen the candidate with
`--replace` as above, then rebuild the manifest and replay the complete
packet and controls with the original checker. Only the full replay can
establish a bound.

## Status

![Super Mario Bros. optimality progress: bounds, potential, attack campaign, BFS frontier, and stage splits](media/smb-lower-bound.svg)

| Part | State |
|---|---|
| Statement and defaults | This page; awaiting confirmation of the defaults |
| Upper bound | [Elián’s replay](#the-3389-frame-replay) gives **3,389 frames** (`0:56.390`) for any finish. For a finish at the axe of 8-4 `17,826` frames (`17,809` L-steps, `0:04:56.611`), by replaying TASVideos #1715; route `0000, 0001, 0300, 0301, 0700, 0701, 0702, 0703` (`1-1, 1-2, 4-1, 4-2, 8-1..8-4`) checked with `liftcheck witness --visits` (`R344`, run `50805908755`, `liftcheck` SHA-256 `c18772a9…`, `153.8 s`; property of this witness only) |
| Component contracts for R1 | **All discharged on `main`** across `crates/{cpu,ppu,cart,nes}`: CPU instruction/bus/pin/polling/hijacking/stalled-run contracts and `CPU7/8` (`cpu_clock_eq_fn`, `Cpu::sync`), PPU `20+` timing/VBlank/NMI/warm-up/ROM-invariance theorem groups, `Cart::new` & NROM immutability, and `NES9` (`cycle_sem`, `exec_sem`, `ok_state`, `get_first`, `dot_offset`) |
| R1 | **Discharged on `main`** in `crates/lift/proofs/R1Console.antt`: `R1Console.hardware : Chips cpu_clock_fn` discharges all seventeen component hypotheses from `crates/{cpu,ppu,cart,nes}`, so `R1Console.lower` and `R1Console.exact` carry no `Chips` premise (covering mid-instruction frame ends, delayed strobes, DMA stalls, and `2^64` counter rollover). `R1Choices.span` quantifies over every `Choice` (APU parity `get`, `alignment`, magic constants, DMC reload, open bus; CPU RAM `$00`) and `Picture` (initial `vblank`, `overflow`, CIRAM, OAM, palette, whole-dot lead `0..8`). `R1Seeded.lower` extends zero-root-mask V1 certificates to all 65,536 initial shift pairs. `R1Boundary`, `R1Interval.{checked,ordered,tight}`, and itineraries/deadline bands/necessary checkpoints (`R257`–`R333`) are all proved |
| L, checker & books in Rattle | `crates/lift`: **L**, proved interpreter, bit-level abstract step, **RLFT v1/v2/v3** certificate checkers (`verify_certificate{,_v2,_v3}_claim` with 24-bit slots, `GridTrack`, `GF_FREEZE`, `KIND_ZERO` boundary cuts, `RBLK v2`, `--observe`), proved **book-of-contracts** + **`--joint`** multi-book rely-guarantee checker, and proved **gates** (`--gates`) that lead from one file of books into another, so that each section of a long run can have a table and a price of its own ([semantics-lift.md](semantics-lift.md)). Full checked milestone log below |
| Exact lifted interpreter | Matches the console's RAM on every step of twenty runs (1,030,359 steps) |
| Untrusted C abstract interpreters (withdrawn) | Two C prototypes ([lift-invariant.md](lift-invariant.md), [lift-abstract.md](lift-abstract.md)) accepted `173`- and `156`-step bounds on their own models; **both claims were withdrawn** after read-only audits ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) found synthetic counterexamples accepted by both C checkers. Their empirical observations on the game (display-buffer overflow at step 174, branch counts) remain measurements only; all 26 `#32` + round-2 and round-6 attacks are pinned as negative tests in `tests/test_liftcheck*.py` |
| Potential | **None at present.** The last one, worth 16,398 steps at the first Start press (16,167 without one optional assumption), fell by at most one per step on 1.008×10⁹ transitions of L, but inputs saved since then break it in real play by up to 1,496 in one step, mostly after a death ([lift-gap.md](lift-gap.md#what-has-broken-s5-since)). It is withdrawn, like the 16,945 before it, and is being rebuilt level by level |
| Exact search on the console | From the state after the first 195 frames of the published run, with eight moves on controller 1 each held for one frame, controller 2 released, no Reset, and the avoid rule of [search.md](search.md) holding at the start and at every frame end including the goal, moving one pixel right needs **6 frames** (`15,902` states, `28,186` edges). With `crates/cpu/src/monitor.rt` and `nes::watch::frame`, `Direct.Answer` in `crates/exact` now drops the CPU premise completely ([semantics-search.md](semantics-search.md)); reproduced on CI proof-checked binaries (`run 50644058349`, `365 s`; earlier `3027b846` and `f5f946a`). A local result about one host-supplied root (#29) |
| Attack on the lifted machine | `3.99 × 10⁹` steps (`3,993,115,992`) with both controllers free across R1–R3 (`3.48 × 10⁹` R1-safety checked): **0** faster runs, **0** R1 safety or control-flow violations, and **6** real console-confirmed SMB anomalies (springboard scroll leak, W4-4 loopback underflow & 5-slot object-scan overflow, display-buffer overflows up to 79 B, W4-2 vine L+R jump, W1-2 wrong warps). Observations, not proofs ([lift-attack.md](lift-attack.md)) |
| Current proved bound | **[2,329 frames from Start](#the-2329-frame-check)** for all 65,536 initial controller shift-register pairs. The gap to [Elián’s 3,389-frame replay](#the-3389-frame-replay) is **1,060 frames**. The gap to `17,826` at the axe is `15,497`. |

The [World 1-1 work in progress](../wip/smb-1-1/) describes how the proof is put together and what comes next. The checks below leave the fastest possible finish open. See [issue #25](https://github.com/mikolalysenko/ratnes/issues/25).

### The 2,329-frame check

Eleven sections of 1-1 now charge 46 units per pixel. In those sections
[`idle.py`](../tools/liftcheck/idle.py) moves the charge for waiting for
an interrupt to 164 exits that still owed it. Together these changes
raise the first gate from 260,296 units in the 2,321-frame check to
261,210. With 120 units per frame this already gives
`152 + floor((261210 − 1) / 120) = 2328`.

Pricing the same routes again with [whole-frame obligations](semantics-lift.md#gates)
raises the first gate to 261,360 units. The strict entrance test gives
`152 + floor((261360 − 1) / 120) = 2329`. World 1-2 still ends at x = 623.

The [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53344249791)
accepted [all 121 inputs](../wip/smb-1-1/checkpoints/2329.json) in
1,361.419 seconds with 14 threads and no receipts. It checked
`entry_l_min=152 remaining=2177` and all 65,536 initial controller shift
pairs. It rejected a one-frame increase and a false initial world byte.
The [replay instructions](../wip/smb-1-1/checkpoints/) describe these
tests. They leave open whether other proofs can go higher.

A [second proved build](https://github.com/mikolalysenko/ratnes/actions/runs/53352976774)
checks a row with no split before making the copies needed for splitting.
On the same machine with 14 threads, it accepted the same inputs in
1,321.338 seconds and rejected both controls. These timings are single
runs and include reading the files.

### The 2,322-frame check

Eight sections before the first flagpole now charge 46 units per pixel
instead of 45, out of 120 per frame. They also track fractional motion.
The price of the first gate rose from 260,296 to 260,445 units. The
strict entrance test gives `152 + floor((260445 − 1) / 120) = 2322`.
This is one frame above [the previous check](#the-2321-frame-check).
The last section of 1-2 still ends at x = 623.

The [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53344249791)
accepted [all 121 inputs](../wip/smb-1-1/checkpoints/2322.json) in
1,359.921 seconds with 14 threads and no receipts. It checked
`entry_l_min=152 remaining=2170` and all 65,536 initial controller shift
pairs. It rejected a one-frame increase and a false initial world byte.
The [replay instructions](../wip/smb-1-1/checkpoints/) describe these
tests. They leave open whether other proofs can go higher.

### The 2,321-frame check

On 2 January 2027 the [proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/53190747243)
accepted two extensions to the [2,275-frame proof](#the-2275-frame-check). Both
start at power-on, admit all 65,536 initial controller shift pairs and use
the two-byte ending test. Neither check used receipts.

| Bound from Start | Change in the proof of 1-2 | Gate rows | Books |
| ---: | --- | ---: | ---: |
| [2,319](../wip/smb-1-1/checkpoints/2319.json) | Follow play from x = 512 to x = 623, including the ways to lose a life | 54,246 | 111 |
| [2,321](../wip/smb-1-1/checkpoints/2321.json) | Refine the start from rest and charge a wait where the next interrupt is still to come | 54,258 | 114 |

The longer walk costs 5,328 units at 120 units per frame. The two new
sections at the start recover 38 units. At the far end, 31,554 exits
return to the game loop without a pending interrupt. A short book
accounts for another 120 units on those paths. This brings the cheapest
route **in the proof** to 278,535 units. Rounding down gives 2,321.
The checker accepted `entry_l_min=152 remaining=2169` in 1,362.571 seconds
with 14 threads. A feasible input sequence need not attain that cost.

The checker rejected all 46 altered cases for 2,319, including the ten
that had been left unfinished. For 2,321 it rejected the claim raised by
one frame and the false initial world byte at the first gate. These are
tests of these files. They leave open whether other proofs can go higher.
The [inventories and replay instructions](../wip/smb-1-1/checkpoints/)
identify all inputs by digest. The new proof files are held privately.

### The 2,275-frame check

On 1 January 2027 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/53159992409)
accepted **152 + 2,123 = 2,275 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 2,251](#the-2251-frame-check): from the first Start
press through **all of World 1-1** and on into World 1-2, until Mario is at x 512 there. It assumes no
starting state after the first 152 frames.

**New: the start from rest in World 1-2.** So far the proof let Mario run at his highest speed from the
first picture of World 1-2 on. Now a small book of its own covers the first 33 frames after he gets
control there. In these frames he falls from the top of the picture, whatever is pressed, and in the air
he can hardly speed up: he comes at most 21 pixels forward instead of 82. That is worth a little more
than 24 frames, on every way through World 1-1. The other 106 books are the ones from the certificate
for 2,251: only the numbers of the books behind them have changed, and the one in front of the new book
leads into it now.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 24 | 176 | first pictures of the level and the start from rest |
| 312 | 488 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 89 | 577 | over the ground until Mario is at x 1,088; his position counts here too |
| 448 | 1,025 | from there until the flagpole’s column has been drawn; only the drawing counts |
| 23 | 1,048 | until the touch of the pole |
| 367 | 1,415 | the clock counts down to zero |
| 647 | 2,062 | the castle, the black screens and the short scene before 1-2, until control |
| 213 | 2,275 | World 1-2 until Mario is at x 512: the start from rest, then his position |

**What isn’t counted yet.** Behind x 1,088 of World 1-1 the proof counts, on the way over the ground,
how far the game has drawn the level, and not where Mario is. A column costs four frames there; at his
highest speed he needs more than six. In World 1-2 it ends where Mario is at x 512. In [Elián’s
run](#the-3389-frame-replay) the pole is touched in frame 1,376.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 2123` | Accepted | 2,124.1 s |
| Raise the claim to 2,276 with the same prices | Insufficient price at gate 0, row 0 | 1.9 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 2.1 s |

The checker read 107 books of contracts with 58,743,168 rows and compared 1,492,747 ways out with the
starting situations of the books behind them. The claim used 6 threads and less than 6 GB. With the
controls these are 114 inputs, 5,718,670,236 bytes. The price test says only that these prices can’t pay for one
more frame. Another five false versions were refused as well. How the way is cut, and
what each piece says, is in [the folder of the 1-1 proof](../wip/smb-1-1/).

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2275),
with the checker and a short guide. You need Linux on x86-64, 6 GB of memory for the checker
with 6 threads (more threads need more), and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2275.json)
records the hashes, commands and results.

**What comes next.** The rest of [World 1-2](../wip/smb-1-2/), and Mario’s position in the rest of 1-1.

| Item | SHA-256 |
|---|---|
| Input manifest | `ff7ddf39d50cd640dccadb1a3391d3ddcabd1874bc64c54a48a0c46dc9f2b651` |
| Run and control log manifest | `40c4fa6eee2b41a0a75f4927bd97f9f0cd286d3c41523332aecb65364485681a` |

### The 2,251-frame check

On 1 January 2027 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037)
accepted **152 + 2,099 = 2,251 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 2,239](#the-2239-frame-check): from the first Start
press through **all of World 1-1** and on into World 1-2, until Mario is at x 512 there. It assumes no
starting state after the first 152 frames.

**New: the start from rest.** So far the proof let Mario run at his highest speed from the first picture
of World 1-1 on. Now a small book of its own covers the first 21 frames after he gets control, in which
he still has to speed up. It knows how far he can move in each of them, and that makes 21 pixels
together instead of 52. The 31 pixels that he is short are worth nearly 12 frames. Over the ground the
flagpole can now be touched in frame 1,048 at the earliest, before in frame 1,035; through the pipe in
frame 1,154. The other 105 books are the ones from the certificate for 2,239: only the numbers of the
books behind them have changed, and the four in front of the new one lead into it now.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 24 | 176 | first pictures of the level and the start from rest |
| 312 | 488 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 89 | 577 | over the ground until Mario is at x 1,088; his position counts here too |
| 448 | 1,025 | from there until the flagpole’s column has been drawn; only the drawing counts |
| 23 | 1,048 | until the touch of the pole |
| 367 | 1,415 | the clock counts down to zero |
| 647 | 2,062 | the castle, the black screens and the short scene before 1-2, until control |
| 189 | 2,251 | World 1-2 until Mario is at x 512; his position counts here |

**What isn’t counted yet.** In World 1-2 the proof still lets him run at his highest speed from the
first picture on; the same step there would bring about 25 frames. Behind x 1,088 of World 1-1 it
counts, on the way over the ground, how far the game has drawn the level, and not where Mario is. A
column costs four frames there; at his highest speed he needs more than six. In [Elián’s
run](#the-3389-frame-replay) the pole is touched in frame 1,376.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 2099` | Accepted | 2,498.2 s |
| Raise the claim to 2,252 with the same prices | Insufficient price at gate 0, row 0 | 2.9 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 2.2 s |

The checker read 106 books of contracts with 56,426,824 rows and compared 1,476,028 ways out with the
starting situations of the books behind them. The claim used 6 threads and less than 7 GB. With the
controls these are 113 inputs, 5,605,957,558 bytes. The price test says only that these prices can’t pay for one
more frame. Another six false versions were refused as well. How the way is cut, and
what each piece says, is in [the folder of the 1-1 proof](../wip/smb-1-1/).

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2251),
with the checker and a short guide. You need Linux on x86-64, 7 GB of memory for the checker
with 6 threads (more threads need more), and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2251.json)
records the hashes, commands and results.

**What comes next.** The rest of [World 1-2](../wip/smb-1-2/), and Mario’s position in the rest of 1-1.

| Item | SHA-256 |
|---|---|
| Input manifest | `1cd41b1ff5b71216f7dd8b861dcd613165ca78d7a3f8126a4c25f616b12dfa08` |
| Run and control log manifest | `22f3394c9d37f3243f1134d0067b8484eeaacb4555ddd577bbb7a58fa1e01fc4` |

### The 2,239-frame check

On 1 January 2027 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037)
accepted **152 + 2,087 = 2,239 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 2,214](#the-2214-frame-check): from the first Start
press through **all of World 1-1** and on into World 1-2, until Mario is at x 512 there. It assumes no
starting state after the first 152 frames.

**New: one book of World 1-1 knows more.** The picture only moves on when Mario stood at least 80 pixels
right of its left edge at the last drawing. The book for the ground behind column 76 uses that now. So
when he is at x 1,088, column 85 is the last one that can have been drawn; before, it was column 86 at x
1,024. That way his own position counts for 64 pixels more, and more of the drawing still lies ahead of
him. Over the ground the flagpole can now be touched in frame 1,035 at the earliest, before in frame
1,009; through the pipe in frame 1,142. The new book replaces two of the
certificate for 2,214. Ten more differ from their older files only in the numbers of the books and starting
situations that come behind them; the other 94 are the same files.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 324 | 476 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 89 | 565 | over the ground until Mario is at x 1,088; his position counts here too |
| 448 | 1,013 | from there until the flagpole’s column has been drawn; only the drawing counts |
| 22 | 1,035 | until the touch of the pole |
| 368 | 1,403 | the clock counts down to zero |
| 647 | 2,050 | the castle, the black screens and the short scene before 1-2, until control |
| 189 | 2,239 | World 1-2 until Mario is at x 512; his position counts here |

**What isn’t counted yet.** Behind x 1,088 of World 1-1 the proof still counts, on the way over the
ground, how far the game has drawn the level, and not where Mario is. A column costs four frames there;
at his highest speed he needs more than six. In [Elián’s run](#the-3389-frame-replay) the pole is
touched in frame 1,376.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 2087` | Accepted | 2,777.8 s |
| Raise the claim to 2,240 with the same prices | Insufficient price at gate 0, row 0 | 1.8 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 2.2 s |

The checker read 105 books of contracts with 55,656,132 rows and compared 1,473,957 ways out with the
starting situations of the books behind them. The claim used 6 threads and less than 7 GB. With the
controls these are 112 inputs, 5,549,802,978 bytes. The price test says only that these prices can’t pay for one
more frame. Another seven false versions were refused as well. How the way is cut, and
what each piece says, is in [the folder of the 1-1 proof](../wip/smb-1-1/).

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2239),
with the checker and a short guide. You need Linux on x86-64, 7 GB of memory for the checker
with 6 threads (more threads need more), and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2239.json)
records the hashes, commands and results.

**What comes next.** The rest of [World 1-2](../wip/smb-1-2/), and Mario’s position in the rest of 1-1.

| Item | SHA-256 |
|---|---|
| Input manifest | `b8f115e11d4a6203a81394b3d2add937bd1a1280b2be347104960f1ba48ac775` |
| Run and control log manifest | `ad8adfe9e8150058afb636012dea0206e3a0aa2aabd5eb4cef6aeea7006782b3` |

### The 2,214-frame check

On 1 January 2027 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037)
accepted **152 + 2,062 = 2,214 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 2,192](#the-2192-frame-check): from the first Start
press through **all of World 1-1** and on into World 1-2, until Mario is at x 512 there. It assumes no
starting state after the first 152 frames.

**New: Mario’s own position counts on more of World 1-1.** There are two ways to the flagpole, and the
proof follows the one that ends sooner. So it only rises when both do.
On the way **over the ground** his position counts until he reaches x 1,024; before, it counted until column 76
had been drawn. The flagpole can now be touched in frame 1,009 at the earliest, before in frame 986.
On the way **through the pipe** it counts in the fall into the bonus room and behind the pipe up to the
flagpole as well; on the walk through the room it did already. There the
earliest touch is now frame 1,134, before 976. (The game clock stands still in the pipes, so more of it is left
to count down after this way. That is why the way over the ground set the bound before, too.)
**After a lost life in 1-2** every way is now followed until the player controls Mario again, at least
271 frames after the hit. Before, these ways ended when the life was taken or when the level was there
again, at least 117 and 252 frames after the hit.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 324 | 476 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 63 | 539 | over the ground until Mario is at x 1,024; his position counts here too |
| 447 | 986 | from there until the flagpole’s column has been drawn; only the drawing counts |
| 23 | 1,009 | until the touch of the pole |
| 369 | 1,378 | the clock counts down to zero |
| 647 | 2,025 | the castle, the black screens and the short scene before 1-2, until control |
| 189 | 2,214 | World 1-2 until Mario is at x 512; his position counts here |

**What isn’t counted yet.** Behind x 1,024 of World 1-1 the proof still counts, on the way over the ground, how far
the game has drawn the level, and not where Mario is. A column costs four frames there; at his highest speed he
needs more than six. In [Elián’s run](#the-3389-frame-replay) the pole is touched in frame 1,376.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 2062` | Accepted | 2,828.3 s |
| Raise the claim to 2,215 with the same prices | Insufficient price at gate 0, row 0 | 1.8 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 2.1 s |

The checker read 106 books of contracts with 55,796,061 rows and compared 1,404,450 ways out with the
starting situations of the books behind them. The claim used 6 threads and less than 7 GB. With the
controls these are 113 inputs, 5,536,150,129 bytes. The price test says only that these prices can’t pay for one
more frame. Another 47 false versions were refused as well. How the way is cut, and
what each piece says, is in [the folder of the 1-1 proof](../wip/smb-1-1/).

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2214),
with the checker and a short guide. You need Linux on x86-64, 7 GB of memory for the checker
with 6 threads (more threads need more), and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2214.json)
records the hashes, commands and results.

**What comes next.** The rest of [World 1-2](../wip/smb-1-2/), and Mario’s position in the rest of 1-1.

| Item | SHA-256 |
|---|---|
| Input manifest | `7e0196146298f3f2145cf72df38775379d7ba4c4dbe811d72d0da5ef91935528` |
| Run and control log manifest | `f6e88a4a900df433c5c0a4a40f3f213f435845fa074d67e13a811d368aaf6d89` |

### The 2,192-frame check

On 31 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037)
accepted **152 + 2,040 = 2,192 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 2,115](#the-2115-frame-check), and further: from
the first Start press through **all of World 1-1** and on into World 1-2, until Mario
is at x 512 there. It assumes no starting state after the first 152 frames.

**New: two more sections of World 1-2 and the way back from the title screen.** Mario’s own position
counts in these sections as well. At the first
moment of control he is at x 40. The books follow him until he is at x 512. At his highest speed, 2.5
pixels a frame, that takes 189 frames.
A life lost on the way there is followed until the game takes it, which is 117 frames at least, and
before column 46 also over the black screen until the level is there again, 252 frames at least.
After the last life the game goes back to its title screen. The certificate before ended there. This
one leads that way back into its own first part, where everything counts again.
The books of 1-1 say the same as in the certificate before.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 324 | 476 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 488 | 964 | over the ground until the flagpole’s column has been drawn |
| 22 | 986 | until the touch of the pole |
| 370 | 1,356 | the clock counts down to zero |
| 647 | 2,003 | the castle, the black screens and the short scene before 1-2, until control |
| 189 | 2,192 | World 1-2 until Mario is at x 512; his position counts here |

**What isn’t counted yet.** From column 76 of World 1-1 on, this proof still counts how far the game has
drawn the level, and not where Mario is. A column costs four frames there; at his highest speed he needs
more than six. In [Elián’s run](#the-3389-frame-replay) the pole is touched in frame 1,376, on the
cheapest way of this proof in frame 986.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 2040` | Accepted | 2,016.4 s |
| Raise the claim to 2,193 with the same prices | Insufficient price at gate 0, row 0 | 2.0 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 4.8 s |

The checker read 97 books of contracts with 46,541,476 rows and compared 1,025,148 ways out with the
starting situations of the books behind them. The claim used 6 threads and less than 5 GB. With the
controls these are 104 inputs, 4,708,381,809 bytes. The price test says only that these prices can’t pay for one
more frame. More false versions were refused as well, each at its false place. How the way is cut, and
what each piece says, is in [the folder of the 1-1 proof](../wip/smb-1-1/).

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2192),
with the checker and a short guide. You need Linux on x86-64, 5 GB of memory for the checker
with 6 threads (more threads need more), and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2192.json)
records the hashes, commands and results.

**What comes next.** Mario’s position in the rest of 1-1, and the rest of [World 1-2](../wip/smb-1-2/). Both are
[in work](../wip/smb-1-1/README.md#how-it-goes-on).

| Item | SHA-256 |
|---|---|
| Input manifest | `7a99fa79f2ec0adbef82201736b556be2382a2b5702fb451df75e3c22832f483` |
| Run and control log manifest | `33c5e6b563518ec74bf46557fcfa0781c810346161a8e0272c4c33efd8006715` |

### The 2,115-frame check

On 31 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037)
accepted **152 + 1,963 = 2,115 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 2,051](#the-2051-frame-check), and further: from
the first Start press through **all of World 1-1** and on into World 1-2, until the game begins to draw
column 42 there. It assumes no starting state after the first 152 frames.

**New: four more sections of World 1-2.** Mario’s own position counts in them as well. At the first
moment of control he is at x 40. When column 42 has been drawn, he is at x 319 at least, because the
picture has moved 320 pixels by then and he can’t fall behind its left edge. At his highest speed, 2.5
pixels a frame, that takes 112 frames.
A life lost on the way there is followed further than before: until the game takes it, which is 117
frames at least, and then over the black screen until the new start. If it was the last life, the
books go on until the title screen, 127 frames at least.
The books of 1-1 are those of the certificate before.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 324 | 476 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 488 | 964 | over the ground until the flagpole’s column has been drawn |
| 22 | 986 | until the touch of the pole |
| 370 | 1,356 | the clock counts down to zero |
| 647 | 2,003 | the castle, the black screens and the short scene before 1-2, until control |
| 112 | 2,115 | World 1-2 until column 42 has been drawn; Mario’s position counts here |

**What isn’t counted yet.** From column 76 of World 1-1 on, this proof still counts how far the game has
drawn the level, and not where Mario is. A column costs four frames there; at his highest speed he needs
more than six. In [Elián’s run](#the-3389-frame-replay) the pole is touched in frame 1,376, on the
cheapest way of this proof in frame 986.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 1963` | Accepted | 1,859.5 s |
| Raise the claim to 2,116 with the same prices | Insufficient price at gate 0, row 0 | 1.6 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 1.8 s |

The checker read 93 books of contracts with 44,512,214 rows and compared 983,093 ways out with the
starting situations of the books behind them. The claim used 6 threads and less than 5 GB. With the
controls these are 100 inputs, 4,493,500,861 bytes. The price test says only that these prices can’t pay for one
more frame. More false versions were refused as well, each at its false place. How the way is cut, and
what each piece says, is in [the folder of the 1-1 proof](../wip/smb-1-1/).

This is the first bound checked with a newer `liftcheck`, which looks at all prices before it opens the
books. It is proved correct in the same way. The false claim now raises the promise of the first book as
well, so it is refused within seconds.

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2115),
with the checker and a short guide. You need Linux on x86-64, 5 GB of memory for the checker
with 6 threads (more threads need more), and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2115.json)
records the hashes, commands and results.

**What comes next.** The rest of [World 1-2](../wip/smb-1-2/), and then Mario’s position in the rest of 1-1.

| Item | SHA-256 |
|---|---|
| Input manifest | `d0e84e11874a588b625dee11a45c38c3fcbc2071122fe5829fd5936f3642c9d8` |
| Run and control log manifest | `8d4c8ba7bac6c4ca794961d479712a5760e638306e47dc2e6b6a6d41d6f62734` |

### The 2,051-frame check

On 30 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52875285657)
accepted **152 + 1,899 = 2,051 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 2,020](#the-2020-frame-check): from the first
Start press through **all of World 1-1** and on into World 1-2, until the game begins to draw column
32 there. It assumes no starting state after the first 152 frames.

**New: Mario’s position in World 1-2.** In the certificate before, the cheapest end was a hit right
after the player got control in 1-2, because the books for a lost life there stopped after 16 frames.
Now they follow it for 117 frames, through most of the fall, so that way costs more than the one over
the ground. And the way over the ground is counted there by Mario himself. At the first moment of
control he is at x 40. When column 32 has been drawn, he is at x 159 at least, because the
picture has moved 160 pixels by then and he can’t fall behind its left edge.
At his highest speed, 2.5 pixels a frame, that takes 48 frames.
To pay for single pixels, a frame is split into 120 parts now instead of 24. Otherwise the books of 1-1
are those of the certificate before.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 324 | 476 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 488 | 964 | over the ground until the flagpole’s column has been drawn |
| 22 | 986 | until the touch of the pole |
| 370 | 1,356 | the clock counts down to zero |
| 647 | 2,003 | the castle, the black screens and the short scene before 1-2, until control |
| 48 | 2,051 | World 1-2 until column 32 has been drawn; Mario’s position counts here |

**What isn’t counted yet.** From column 76 of World 1-1 on, this proof still counts how far the game has
drawn the level, and not where Mario is. A column costs four frames there; at his highest speed he needs
more than six. In [Elián’s run](#the-3389-frame-replay) the pole is touched in frame 1,376, on the
cheapest way of this proof in frame 986.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 1899` | Accepted | 1,374.9 s |
| Raise the claim to 2,052 with the same prices | Insufficient price at gate 0, row 0 | 1,300.8 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 5.1 s |

The checker read 78 books of contracts with 38,312,904 rows and compared 918,765 ways out with the
starting situations of the books behind them. The claim and the price test used 12 threads and less
than 12 GB. With the controls these are 84 inputs, 5,234,797,519 bytes. The price test says only that
these prices can’t pay for one more frame. More false versions were refused as well, each at its
false place. How the way is cut, and what each piece says, is in
[the folder of the 1-1 proof](../wip/smb-1-1/).

This is the first bound checked with a newer `liftcheck`, which finds the rows it needs faster. It is
proved correct in the same way, and on the files of the 2,020-frame check it gives the same answers as
the one before.

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2051),
with the checker and a short guide. You need Linux on x86-64, 12 GB of memory for the checker,
and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2051.json)
records the hashes, commands and results.

**What comes next.** Mario’s position in the rest of 1-1, and then in the rest of [World 1-2](../wip/smb-1-2/).

| Item | SHA-256 |
|---|---|
| Input manifest | `6893db340e83bb6110cd6086d967168a2157e6f07a2120729a4636f0ac1ed852` |
| Run and control log manifest | `abdf2455b6f920d8b26e619142a4958a0ed3e016f263be4c60149671fff3d231` |

### The 2,020-frame check

On 30 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561)
accepted **152 + 1,868 = 2,020 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 1,965](#the-1965-frame-check): from the first
Start press through **all of World 1-1** and on into World 1-2, until the game begins to draw column
32 there. It assumes no starting state after the first 152 frames.

**New: Mario’s position until column 76 of World 1-1.** In the certificate before, the price followed
Mario himself until column 66 had been drawn. Now it does so for ten columns more, with the first pit
in between. When column 76 has been drawn, he is at x 863 at least. In the certificate before, the
cheapest way went into the pipe to the bonus room as soon as column 66 had been drawn. That way costs
more now, so the cheapest one goes over the ground.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 324 | 476 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 488 | 964 | over the ground until the flagpole’s column has been drawn |
| 22 | 986 | until the touch of the pole |
| 370 | 1,356 | the clock counts down to zero |
| 647 | 2,003 | the castle, the black screens and the short scene before 1-2, until control |
| 17 | 2,020 | World 1-2: a hit at once, and 16 frames behind it |

**What isn’t counted yet.** From column 76 of World 1-1 on, this proof still counts how far the game has
drawn the level, and not where Mario is. A column costs four frames there; at his highest speed he needs
more than six. In [Elián’s run](#the-3389-frame-replay) the pole is touched in frame 1,376, on the
cheapest way of this proof in frame 986.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 1868` | Accepted | 1,861.2 s |
| Raise the claim to 2,021 with the same prices | Insufficient price at gate 0, row 0 | 1,828.7 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 5.3 s |

The checker read 78 books of contracts with 37,588,586 rows and compared 904,629 ways out with the
starting situations of the books behind them. The claim and the price test used 12 threads and less
than 12 GB. With the controls these are 84 inputs, 5,128,336,379 bytes. The price test says only that
these prices can’t pay for one more frame. More false versions were refused as well, each at its
false place. How the way is cut, and what each piece says, is in
[the folder of the 1-1 proof](../wip/smb-1-1/).

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2020),
with the checker and a short guide. You need Linux on x86-64, 12 GB of memory for the checker,
and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/2020.json)
records the hashes, commands and results.

**What comes next.** Mario’s position in the rest of 1-1, and then in [World 1-2](../wip/smb-1-2/).

| Item | SHA-256 |
|---|---|
| Input manifest | `9ca3b73a40f29c6a33692642c05852f6a37cbc2b65a109e30324c52591959386` |
| Run and control log manifest | `3a4f1462321dac0770aa4c9354ce86e124681586028d18f1b891234c0dd611a5` |

### No ending before World 1-1 is finished, for 5,839 frames

On 30 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561) accepted a second statement,
**152 + 5,687 = 5,839 frames**. It stands beside the bound for the whole game:

> From the first Start press, whatever is pressed on both controllers, the game doesn’t come to its
> ending before frame 5,839 unless it has counted World 1-1 as finished before.

This isn’t a lower bound for every finish. The fastest known one takes 3,389 frames, and it finishes
1-1 and ends in 1-2, so the statement doesn’t speak about it. It says that a way that ends the game
without finishing 1-1, known or not, can’t beat it.

**How it is checked.** The checker answers one kind of question: from which frame on can the ending
come? It can’t be asked “before the level is finished”. So it is asked about a **copy of the game
with one changed instruction**. The game counts 1-1 as finished with a single instruction, at
`$B2FD`. In the copy the player loses a life there instead. So in the copy 1-1 can’t be finished:
whoever gets through the castle starts again. For this copy the checker accepted that no ending
comes before frame 5,839, under the
[same assumptions as the 428-frame check](#the-428-frame-check).

**What that says about the real game.** This step is an argument and not part of the check:

1. Only six of the books, those for the castle, run the changed instruction, in one row each. All
   other rows are right for the real game too: the checker has accepted them with the untouched image as
   well, as described below.
2. So the whole proof except these six rows is right for the real game too, and a run of the real game
   stays inside it until it gets to that instruction.
3. An ending before that moment is therefore ruled out for the real game before frame 5,839 too.

What the checker has accepted with the real game: the way to the start of 1-1, the list of
situations in front of the books and 54 books as parts of the
[2,020-frame proof](#the-2020-frame-check) (13 of them with other numbers for the books that they lead
to), six more books one by one, and in the six castle books everything except the changed instruction.
For this these six were written once more, with the part that has that instruction at the end. With the
real game the checker accepted 2,885,595 of their 2,885,601 rows and refused only the last row of each,
the changed instruction. That the six have the same contents as those in the proof was compared with a
small program.

**Where the number comes from.** It is where this proof stops and not the time of a way that exists.
On the cheapest way that the books can’t rule out, Mario falls into a pit as soon as column 76 has been
drawn, and goes on falling for 126 screens. Then the game’s counter for them has gone through all
positive values, and the books promise nothing behind that. In the real game the life is lost much
sooner, when the music for it has ended. The books don’t use this yet.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 2 | 154 | the first pictures of the level |
| 309 | 463 | outdoors until column 76 has been drawn; then the books can’t rule out that Mario falls into a pit at once. These are 322 frames of play. 13 of them, one for each unit of the clock, are given back at the fall, because no castle counts the clock down behind it |
| 5,376 | 5,839 | the fall: 126 screens at six lines a frame at most |

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 5687`, the copy | Accepted | 1,616.5 s |
| Raise the claim to 5,840 with the same prices | Insufficient price at gate 0, row 0 | 759.0 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 4.9 s |
| **The real game** instead of the copy | Refused at `$B2FD` | 4.5 s |

The checker read 66 books of contracts with 35,290,769 rows and compared 894,516 ways out with the
starting situations of the books behind them, with 12 threads and less than 11 GB. 41 of the
books are the files of the 2,020-frame proof, byte for byte. Eleven more
false versions were refused as well, each at its false place: four books that promise one frame too
many, two wrong bytes in start rows, and five games with one more changed instruction.

**What it doesn’t say.** Nothing about play after 1-1 has been counted as finished, and nothing about
later than frame 5,839. That the ending can’t come from 1-1 however long one plays there is still open.

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-1-1-5839). The replay tool makes the copy
from your own game file: `python3 -B replay.py 5839 --unfinished …`. The
[inventory](../wip/smb-1-1/checkpoints/unfinished/5839.json) records the hashes, commands and results.

| Item | SHA-256 |
|---|---|
| Input manifest | `8f60aa79bdb2d99eaf7cb00c18a3bf8c41f18c90ffcda0db8385e820c1bce9fe` |
| Run and control log manifest | `26033ad8baa134dd7220e860c70d844cd6df95a2ef1f515e7cfe4e3069620073` |

### The 1,965-frame check

On 30 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561)
accepted **152 + 1,813 = 1,965 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 1,803](#the-1803-frame-check) and a little
further: from the first Start press through **all of World 1-1** and on into World 1-2, until the
game begins to draw column 32 there. It assumes no starting state after the first 152 frames.

Three things are new:

- **Mario’s position.** The game can draw the level at 4 pixels a frame, but Mario runs 2.5 at most.
  From the start of 1-1 until column 66 has been drawn, the price follows Mario himself: a pixel to
  the right costs 9 of the 24 parts of a frame, and one part goes to the game clock.
- **The flag on the castle.** When the clock has been counted down, a small flag goes up on the
  castle’s roof, in 32 frames. They are counted now for every touch of the pole after which the
  books know how high the flag stands. For the rest they aren’t, and the cheapest way has such a
  touch. So the number gains less than 32 from it.
- **The beginning of World 1-2.** The [first two sections underground](../wip/smb-1-2/) are joined to
  the rest. They pay for 32 frames while Mario lives, but only 17 count so far: the books don’t rule
  out that he dies at once, and what comes after a death is paid for 16 frames only.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 261 | 413 | outdoors until column 66 has been drawn; Mario’s position counts here |
| 1 | 414 | into the pipe at once |
| 298 | 712 | the pipe and the bonus room |
| 121 | 833 | the part of the level behind the pipe is loaded, Mario comes up |
| 56 | 889 | outdoors until the flagpole’s column has been drawn |
| 22 | 911 | until the touch of the pole |
| 390 | 1,301 | the clock counts down to zero |
| 647 | 1,948 | the castle, the black screens and the short scene before 1-2, until control |
| 17 | 1,965 | World 1-2: a hit at once, and 16 frames behind it |

**What isn’t counted yet.** From column 66 of World 1-1 on, this proof still counts how far the game
has drawn the level, and not where Mario is. On the cheapest way that the books can’t rule out, he is
in the pipe as soon as column 66 has been drawn, although he was still 200 pixels in front of it a
frame before. In [Elián’s run](#the-3389-frame-replay) control in 1-2 comes in frame 2,567.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 1813` | Accepted | 1,634.1 s |
| Raise the claim to 1,966 with the same prices | Insufficient price at gate 0, row 0 | 2,223.8 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 4.3 s |

The checker read 76 books of contracts with 36,702,547 rows and compared 1,093,055 ways out with the
starting situations of the books behind them. The claim and the price test used 14 threads and less
than 14 GB. With the controls these are 82 inputs, 5,003,629,912 bytes. The price test says only that
these prices can’t pay for one more frame. More false versions were refused as well, each at its
false place. How the way is cut, and what each piece says, is in
[the folder of the 1-1 proof](../wip/smb-1-1/).

**Check it yourself.** All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-1965),
with the checker and a short guide. You need Linux on x86-64, a machine with more than 16 GB of
memory and your own copy of the game. The [inventory](../wip/smb-1-1/checkpoints/1965.json)
records the hashes, commands and results.

**What comes next.** Mario’s position in the rest of 1-1, and then in [World 1-2](../wip/smb-1-2/).

| Item | SHA-256 |
|---|---|
| Input manifest | `0fb67ef878e96ee4d5ed459dfb60d0d69f7d28e413348106058147beb4cbb7a2` |
| Run and control log manifest | `45d9f821761b07240c3869aac2ac2f89cf52e0e9a42ce626cd4e6892a403e9b2` |

### The 1,803-frame check

On 30 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561)
accepted **152 + 1,651 = 1,803 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes the same way as [the one for 1,421](#the-1421-frame-check): from the first
Start press through **all of World 1-1** until the player controls Mario in World 1-2, with lost
lives, falling, the restart half way, game over and the title screen. It assumes no starting state
after the first 152 frames.

New is **the game clock**. It starts at 400 and loses one unit every 24 frames. Behind the castle it
counts down to zero, one unit a frame, and only then does the level end. So whoever is fast has more
left on the clock, and whoever is slow has lost the time already. This proof counts both in one
price: an earlier flagpole is paid for by a longer count behind it.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 132 | 284 | outdoors until column 56 has been drawn |
| 298 | 582 | the pipe and the bonus room |
| 121 | 703 | the part of the level behind the pipe is loaded, Mario comes up |
| 57 | 760 | outdoors until the flagpole’s column has been drawn |
| 3 | 763 | the touch of the pole, the slide and the walk into the castle: hardly counted yet |
| 392 | 1,155 | the clock counts down to zero |
| 648 | 1,803 | the castle, the black screens and the short scene before 1-2, until control |

**What isn’t counted yet.** Outdoors this proof counts how far the game has drawn the level, at most
one column of 16 pixels in four frames, and not where Mario is. In
[Elián’s run](#the-3389-frame-replay) control in 1-2 comes in frame 2,567.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 1651` | Accepted | 739.1 s |
| Raise the claim to 1,804 with the same prices | Insufficient price at gate 0, row 0 | 1,110.3 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 4.5 s |

The checker read 58 books of contracts with 27,443,985 rows and compared 777,661 ways out with the
starting situations of the books behind them. The claim and the price test used 14 threads and less
than 9 GB. With the controls these are 64 inputs, 3,875,279,386 bytes. The price test says only that
these prices can’t pay for one more frame. More false versions were refused as well, each at its
false place. How the way is cut, and what each piece says, is in
[the folder of the 1-1 proof](../wip/smb-1-1/).

The [inventory](../wip/smb-1-1/checkpoints/1803.json) records the hashes, commands and results. A
replay needs the inputs, which are kept privately, and the game image.

**What comes next.** A price on Mario’s position in 1-1, and [World 1-2](../wip/smb-1-2/).

| Item | SHA-256 |
|---|---|
| Input manifest | `462ed6c86e28d36b9b93424c403549216636b764bae3fe776db586885ec494a7` |
| Run and control log manifest | `b2149d3b947ee8a29dc49c12fe4ab6d9885c3d8d67203fb89af522b2d25aebe5` |

### The 1,421-frame check

On 30 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561)
accepted **152 + 1,269 = 1,421 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes on where [the one for 769](#the-769-frame-check) stops. It contains every way
that the game can take from the first Start press through **all of World 1-1**, the touch of the
flagpole, the castle and the black screens, **until the player controls Mario in World 1-2**: play,
the pipe and the bonus room, lost lives, falling below the picture, the restart half way, game over
and the title screen. It assumes no starting state after the first 152 frames.

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of World 1-1 |
| 132 | 284 | outdoors until column 56 has been drawn |
| 307 | 591 | the pipe and the bonus room |
| 122 | 713 | the part of the level behind the pipe is loaded, Mario comes up |
| 57 | 770 | outdoors until the flagpole’s column has been drawn |
| 651 | 1,421 | the touch of the pole, the castle, the black screens and the short scene before 1-2, until control |

**What isn’t counted yet.** In [Elián’s run](#the-3389-frame-replay) control in 1-2 comes in frame
2,567. Outdoors this proof counts only how far the game has drawn the level, at most one column of
16 pixels in four frames, so Mario may be at the pole much earlier than he can run there. And it
doesn’t use the game clock, which counts down to zero after the castle, one unit a frame: here it
may be zero already. The [check for 1,803](#the-1803-frame-check) does.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 1269` | Accepted | 689.9 s |
| Raise the claim to 1,422 with the same prices | Insufficient price at gate 0, row 0 | 695.9 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 6.4 s |

The checker read 60 books of contracts with 23,360,360 rows and compared 475,270 ways out with the
starting situations of the books behind them. The claim and the price test used 14 threads and less
than 8 GB, the third run 4 threads. With the controls these are 66 inputs, 3,496,707,011 bytes. The
price test says only that these prices can’t pay for one more frame. Seven more false versions were
refused as well, each at its false place. How the way is cut, and what each piece says, is in
[the folder of the 1-1 proof](../wip/smb-1-1/).

The [inventory](../wip/smb-1-1/checkpoints/1421.json) records the hashes, commands and results. A
replay needs the inputs, which are kept privately, and the game image.

| Item | SHA-256 |
|---|---|
| Input manifest | `315aca8c2eb01771f3685e109b004f77a4039eccc92f0acf41b048fcbfb278f0` |
| Run and control log manifest | `3919d0b36128629b78e8e78e3b64004a890f9bf745b695842e830825d06b6ae6` |

### The 769-frame check

On 30 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 617 = 769 frames from Start**, under the
[same assumptions as the 428-frame check](#the-428-frame-check): any input on both controllers,
all 65,536 initial shift-register pairs, and as the ending `$075F=07` with `$0770=02` at the same
time, on any level.

This certificate goes through **all of World 1-1 up to the flagpole**. It contains every way that
the game can take from the first Start press: the level, the pipe and the bonus room, lost lives,
falling below the picture, the restart half way, game over and the title screen. It assumes no
starting state after the first 152 frames. Each section starts from what the sections before it can
lead to, and the checker compares them.

**Where the frames come from.** The proof counts how far the game has drawn the level. It draws at
most one column of 16 pixels in four frames, whatever Mario does. The count ends when the column
with the flagpole has been drawn, outside the right edge of the picture. The walk to the pole, the
touch and everything behind it aren't counted yet. In [Elián’s run](#the-3389-frame-replay) the
touch comes in frame 1,376: Mario runs at most 2.5 pixels a frame, where this proof still allows 4.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 617` | Accepted | 6,178.4 s |
| Raise the claim to 770 with the same prices | Insufficient price at gate 0, row 0 | 1,632.5 s |
| Alter one starting fact (`$075F = 01`) | Not allowed by the first book, at gate 0, row 0 | 1.815 s |

Two more full runs of the claim on another machine gave the same answer: the same checker with 14
threads in 2,842 s, and the [newer proved checker](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561)
(SHA-256 `1287077c434f…`) with 8 threads in 867 s.

The certificate is new. It shares only the first 152 frames with the ones for 424 to 435, and its
36 inputs, controls included, take 2,132,915,749 bytes, about a fifth of the packet for 435. The
checker read 30 books of contracts. The price test says only that these prices can't pay for one
more frame. How the level is cut, and what each piece says, is in
[the folder of the 1-1 proof](../wip/smb-1-1/).

The [inventory](../wip/smb-1-1/checkpoints/769.json) records the hashes, commands and results. A
replay needs the inputs, which are kept privately, and the game image.

The [check for 1,421](#the-1421-frame-check) goes on from there to control in 1-2.

| Item | SHA-256 |
|---|---|
| Input manifest | `78b815a7019f98bcd0de03f965ffc4918e621015da977395982eb703100f978b` |
| Run and control log manifest | `da5f8bc1eb1569ad4f4609c0b5c855839df735611554f65fe73a6ca816da274f` |

### The 435-frame check

On 29 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 283 = 435 frames from Start**. The check covers arbitrary
inputs on both controllers and all 65,536 initial shift-register pairs
under the [same assumptions as the 434-frame check](#the-434-frame-check).
The ending requires `$075F=07` and `$0770=02` simultaneously.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 283` | Accepted, four tables and five exits | 4,928.48 s |
| Raise the claim to 436 with the same prices | Insufficient price at gate 0, row 0 | 1.79 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.77 s |

The checker read 206 ordered contract books. The 222 inputs, including
controls, total 11,281,068,220 bytes. This is 550,572,467 bytes smaller
than the 434-frame packet even though the bound grew by a frame.
The claim took about 82 minutes of active time. The same process finished
after the host resumed from sleep.

The [inventory](../wip/smb-1-1/checkpoints/435.json) records input hashes,
command order and results. Anyone can check its internal consistency.
Replaying the proof requires the private inputs and game image.
The price test only rules out claiming an extra frame with these prices.
Whether a stronger certificate can establish 436 remains open.

| Item | SHA-256 |
|---|---|
| Input manifest | `670746115fddb1fe8e9283a1c1ee273f72657ef2b1ca0a92ee67100ab0607450` |
| Run and control log manifest | `f95fc5e24c9b1e0917ad20719048fde3a5061eb0dacd87d42248f7f187742aa6` |

#### A smaller certificate for 435

On 29 December 2026 the same checker accepted a second
[435-frame certificate](../wip/smb-1-1/checkpoints/compact/435.json)
from Start. It has the same endpoint, starting states and clock. Contracts
that fit together are shared and books are joined, so that 89 ordered books
do the work of 206. The checker still verified every remaining body and
transfer.

| Quantity | First | Smaller |
|---|---:|---:|
| Inputs including controls | 222 | 105 |
| Bytes | 11,281,068,220 | 10,381,013,616 |
| Instruction rows | 202,741,749 | 193,189,756 |
| Claim time | 4,928.48 s | 4,891.27 s |

The packet is 900,054,604 bytes smaller (7.98%). The times come from one
run of each, so the 37 seconds between them say little. The checker again
refused a request for 436 at the old prices (1.81 s) and a changed starting
fact (1.77 s), both at gate 0, row 0. Neither run settles 436.
The [replay instructions](../wip/smb-1-1/checkpoints/README.md#compare-two-certificates-for-the-same-bound)
explain how to select and compare the two input sets.

### The 434-frame check

On 28 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 282 = 434 frames from Start**. This covers arbitrary inputs
on both controllers and all 65,536 initial shift-register pairs under the
[same assumptions as the 433-frame check](#the-433-frame-check). The goal
requires `$075F=07` and `$0770=02` at the same time.

For the restart paths we reused a proof file whose instructions had
passed an isolated check. Each of the two entry contracts at gates 12
and 13 needed 790 transfers to later contracts.
We compared all 1,580 destinations with the proposed links before the
full replay. Only the complete check established the bound from Start.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 282` | Accepted, four tables and five exits | 4,856.60 s |
| Raise the claim to 435 with the same prices | Insufficient price at gate 0, row 0 | 1.83 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.77 s |

That price test left 435 open at the time. Of the 197 inputs, 134 came unchanged
from the 433-frame proof. They account for 8,860,877,470 of 11,831,640,687
bytes. The checker read the entire certificate. The claim took about
81 minutes of active time, up from 74 minutes for 433. The same process
finished after the host resumed from sleep.

The [public inventory](../wip/smb-1-1/checkpoints/434.json) records hashes,
commands and results. Replay requires the private inputs and game image.

| Item | SHA-256 |
|---|---|
| Input manifest | `cbd2bfa2069289c4a2c62b16ce3659bde507e496849863dc842c4ccea50f4d65` |
| Run and control log manifest | `6738796b8fa3cd7e5ae782128e9ba98672e47541dc933335e1cfa5c45a2eba76` |

### The 433-frame check

On 28 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 281 = 433 frames from Start**. The [432-frame check](#the-432-frame-check)
used the same console model, intermediate checkpoint, simultaneous goal,
horizon and set of 65,536 initial controller shift-register pairs.

In an earlier version, all four exits of one contract matched their
destinations, but the checker rejected an internal call at `$8082`.
We changed how the proof describes the return state. Where one byte
of a two-byte constraint was fixed, we recorded the allowed values of
the other byte directly. We replaced nine proof files and kept the other
156 unchanged. The same checker then verified the complete certificate.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 281` | Accepted, four tables and five exits | 4,444.15 s |
| Raise the claim to 434 with the same prices | Insufficient price at gate 0, row 0 | 1.78 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.77 s |

The price test leaves 434 open. Of the 165 inputs for 433, 92 came
unchanged from the 432-frame proof. They account for
4,132,373,305 of 11,063,769,932 bytes. The checker still read the whole
proof. It took about 74 minutes, up from 61 minutes for 432, excluding
standby. The [public inventory](../wip/smb-1-1/checkpoints/433.json)
records the hashes and commands. Replay requires the private certificate
and the specified game image.

| Item | SHA-256 |
|---|---|
| Input manifest | `2d44df6f092f9f1f4d35fb59120ac5581beaebf7212ab67f4607432e3a6f400f` |
| Run and control log manifest | `a135c8f7d071cab92cbe1e82618a06dcaf3b5dc47c9535455bb61e21156b6f53` |

### The 432-frame check

On 28 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 280 = 432 frames from Start**. The model, checkpoint,
simultaneous goal, horizon and controller coverage are unchanged from
the [431-frame check](#the-431-frame-check).

The previous proof fell short when asked for 432. We kept all four
files that made that request. One change to the supporting proof was
to keep the two halves of the fractional position range separate
across a pause when a timer went from 240 to 239. Combining those
cases had left the checker unable to match a successor to a row.

We also removed duplicate entries from the gate dictionaries. The
largest gate file shrank from 909,954,127 to 330,611,796 bytes. Peak
resident memory fell from 13,748,488 to 8,789,292 KiB. Checking the
stronger bound took 253 seconds longer. Both runs used two threads
and one job. The times exclude time in standby.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 280` | Accepted, four tables and five exits | 3,686.37 s |
| Raise the claim to 433 with the same prices | Insufficient price at gate 0, row 0 | 1.80 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.79 s |

The 433 rejection concerns this certificate’s prices. The checker
verified the opening and 96 numbered books. Of the 113 inputs,
91 match files from the 431 check byte for byte. The
[public inventory](../wip/smb-1-1/checkpoints/432.json) records the
input hashes and replay arguments. Replaying also requires the private
certificate and the specified game image.

| Item | SHA-256 |
|---|---|
| Input manifest | `66976d26bbc11e334e4bafa17231edb3bafeca8e799ebd4bf08ade3f88076af7` |
| Run and control log manifest | `1085df9b5e69ed6e50a3fbb627d92fbe3b11de076e622d91ed5da8c430bad070` |

### The 431-frame check

On 28 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 279 = 431 frames from Start**. The model, checkpoint,
simultaneous goal, horizon and controller coverage are unchanged from
the [430-frame check](#the-430-frame-check).

The previous check rejected a request for 431 with the 430-frame
certificate. We reused all four files that specify that higher request.
We extended the time guarantees behind that request. One change was
to preserve the page number at `$071F` across six restart contracts,
three at `$8082` and three at `$8138`. Removing that byte from each
contract’s declared writes lets the caller keep its value. The checker
verifies that the contract really does leave the byte unchanged.

The proof uses the opening and 90 numbered books. Of the 107 inputs,
85 match files from the 430-frame check byte for byte, including the
four that asked for 431. The checker still read every book and checked
each handoff. We reduced the thread count from three to two to stay
within the memory limit, so the two replay times reflect both a larger
proof and a change in concurrency.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 279` | Accepted, four tables and five exits | 3,433.38 s |
| Raise the claim to 432 with the same prices | Insufficient price at gate 0, row 0 | 1.78 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.81 s |

The price rejection shows that these prices fall short at 432. A different
certificate could establish a stronger bound. The 107 inputs total
6,885,494,802 bytes. The certificate is private. These digests identify
the files and logs for anyone with access to them.

| Item | SHA-256 |
|---|---|
| Input manifest | `e57b61197fc02a5638011f556b25c73873e9339d5e4ac65a2b22a7a5f5b18ccf` |
| Run and control log manifest | `21cdb219276ccce9ed6200620d76d0ae253ef82c155d2c152dcdfa99603d58bd` |

### The 430-frame check

On 27 December 2026 the [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 278 = 430 frames from Start**. The [429-frame check](#the-429-frame-check)
uses the same model, cartridge, checkpoint, simultaneous goal and horizon.
Both checks cover arbitrary inputs on both controller ports and all 65,536
initial shift-register pairs.

This proof uses the opening and 84 numbered books. A [gate](semantics-lift.md#gates)
records which machine states a book accepts and how much time it guarantees
from there. In one trial, the checker found a missing interrupt transition
in the book that handles restarts. We could repair just that book and keep
the other 100 input files byte for byte. The checker still replayed the
whole proof, including every handoff between books.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 278` | Accepted, four tables and five exits | 2,556.42 s |
| Raise the claim to 431 with the same prices | Insufficient price at gate 0, row 0 | 1.85 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.82 s |

The price rejection shows that these prices fall short at 431. A different
certificate could establish a stronger bound. The 101 inputs total
6,613,729,259 bytes. The certificate is private. These digests identify
the files and logs for anyone with access to them.

| Item | SHA-256 |
|---|---|
| Input manifest | `048c6958ddd0d663179f4f4b4895e9bd67fb394b0ffb7b23a88892aebcd6b0cb` |
| Run and control log manifest | `a5f4f23c09e22fbca844a94031f7772ca6a8f115e1456ae42b9f2446ac0c180a` |

### The 429-frame check

On 27 December 2026 the same [proof-checked `liftcheck` binary](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted **152 + 277 = 429 frames from Start**. The checkpoint, simultaneous
goal, horizon, cartridge and model are the same as in the [428-frame check](#the-428-frame-check).
The claim covers arbitrary input on both ports and all 65,536 initial shift-register pairs.

The opening now uses 78 numbered books. A [gate](semantics-lift.md#gates)
lets different callers use the same continuation if it covers every state
they can pass to it and guarantees the time they still need. For this update,
we checked 7,138 opening handoffs, 1,038 external continuations and 1,862
restarts before the full replay. Local checks help find mistakes quickly.
Only the full replay establishes the bound from Start.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 277` | Accepted, four tables and five exits | 2,406.82 s |
| Raise the claim to 430 with the same prices | Insufficient price at gate 0, row 0 | 1.82 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.83 s |

The 430 rejection concerns this certificate alone. The 95 inputs total
6,372,737,715 bytes. The certificate remains private. The following SHA-256
digests identify the two manifests for anyone with access to the data.

| Item | SHA-256 |
|---|---|
| Input manifest | `156e08c1cd7f17c16af8b2b0c3909a02263ce3967c5eb36f061cfd8344c06c33` |
| Run and control log manifest | `5b73377291ba360dbda1ba626dd8f8801bad6fc03a882667cc3cd978cda9ddcc` |

### The 428-frame check

On 27 December 2026 the proof-checked `liftcheck` binary from
[CI run 51712393736](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
accepted a **428-frame lower bound** in a separate run. This covers every admitted input
on both ports, including every initial controller shift-register pair. It uses the NTSC
cartridge and the assumptions above, including zeroed CPU RAM, one power-on, no later
Reset and silent DMC. The clock starts at the first Start press. The goal requires
`$075F = 7` and `$0770 = 2` together. The checker used a horizon of 17,827 frames.

The prefix establishes at least **152 frames** to the checkpoint where
`$0770 = 1`, `$0772 = 2`, `$075F = 0` and `$075C = 0`. The continuation establishes
**276 more frames** from the same checkpoint. These are lower bounds across all
admitted histories. No particular route through 1-1 is required.

The opening contract book connects to 72 numbered books through
[gates](semantics-lift.md#gates). At a handoff the receiving section must cover
every possible outgoing state and justify the time still owed. For example,
the restart proof keeps velocity and the half of the subpixel range together
over four movement steps. This avoids combining the velocity of one start
with the subpixel position of another. A section can then serve multiple
callers without recomputing those steps for each one.

| Check on this certificate | Result | Elapsed |
|---|---|---:|
| `--via-delay 152 --segment … --remaining 276` | Accepted, four tables and five exits | 2,330.04 s |
| Raise the claim to 429 with the same prices | Insufficient price at gate 0, row 0 | 1.80 s |
| Alter the starting fact | Membership mismatch at gate 0, row 0 | 1.80 s |

The two rejections test the first gate. The price rejection says only that this
certificate cannot pay for one more frame. A stronger certificate could.

The 89 input files total 6,138,093,851 bytes. The ROM-derived certificate remains
private. These SHA-256 digests identify the checked inputs and results for comparison.
An independent replay requires the certificate, the matching cartridge and the checker.

| Item | SHA-256 |
|---|---|
| 32,768-byte PRG | `5374abb64cfb9b5d961856c60166cedc55859164cf2b8867730e144fa2bdd594` |
| `liftcheck` | `5356febc3f442d0181d3edc8bbb6b3a36d796c5fade01b348c346986bef0d4eb` |
| Input manifest | `4a9262999c5f2f28d8e2c431f39dab5ec22f5bf948c74af9b3579f18b331a7a4` |
| Run and control log manifest | `7c99601e2360ee2c9587be0853e0dd7bc53268ea09c567a71298ad836b8deb37` |

### Checked lower-bound milestone log (`from-start` clock, packed V1)

The gap column measures the distance to the 17,826-frame axe run. Subtract 14,437 from a listed gap to get the distance to [Elián’s 3,389-frame finish](#the-3389-frame-replay). Every run below was accepted by a proof-checked `liftcheck` binary from CI; the proof files for the milestones from 1,965 through 2,275 are in the [releases](https://github.com/mikolalysenko/ratnes/releases), the older certificates are derived from the game's ROM and held privately (controls with a corrupted `AllStates` member — and non-zero shift mask where `any` is asserted — were rejected).

| Bound | Shift registers | Gap to `17,826` | CI run / commit (`liftcheck` SHA-256) | Members / size | Time / peak RSS | Notes & cert hashes (meta / pages SHA-256) |
| ---: | --- | ---: | --- | --- | --- | --- |
| **2,329** | **any (all 65,536)** | **15,497** | [`53344249791`](https://github.com/mikolalysenko/ratnes/actions/runs/53344249791) (`e1d498a1…`) | 121 inputs, 6,398,361,188 B | 1,361.4 s / 11.3 GiB | [152 + 2,177](../wip/smb-1-1/checkpoints/2329.json) |
| 2,322 | **any (all 65,536)** | **15,504** | [`53344249791`](https://github.com/mikolalysenko/ratnes/actions/runs/53344249791) (`e1d498a1…`) | 121 inputs, 6,399,184,519 B | 1,359.9 s / 11.2 GiB | [152 + 2,170](../wip/smb-1-1/checkpoints/2322.json) |
| 2,321 | **any (all 65,536)** | **15,505** | [`53190747243`](https://github.com/mikolalysenko/ratnes/actions/runs/53190747243) (`e3ef644a…`) | 121 inputs, 6,401,295,593 B | 1,362.6 s / 11.4 GiB | [152 + 2,169](../wip/smb-1-1/checkpoints/2321.json) |
| 2,319 | **any (all 65,536)** | **15,507** | [`53190747243`](https://github.com/mikolalysenko/ratnes/actions/runs/53190747243) (`e3ef644a…`) | 118 inputs, 6,387,569,816 B | 3,875.3 s / 6.9 GiB | [152 + 2,167](../wip/smb-1-1/checkpoints/2319.json) |
| 2,275 | **any (all 65,536)** | **15,551** | [`53159992409`](https://github.com/mikolalysenko/ratnes/actions/runs/53159992409) (`9d5ba332…`) | 114 inputs, 5,718,670,236 B | 2,124.1 s / under 6 GB | [152 + 2,123 frames, controls and hashes](#the-2275-frame-check). All of World 1-1 with the game clock, the start from rest and Mario’s position (over the ground until x 1,088, in the bonus room, and behind the pipe up to the flagpole), and the first nine sections of 1-2, from rest there too. The full replay used 6 threads. |
| 2,251 | **any (all 65,536)** | **15,575** | [`52926439037`](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037) (`6e6385a5…`) | 113 inputs, 5,605,957,558 B | 2,498.2 s / under 7 GB | [152 + 2,099 frames, controls and hashes](#the-2251-frame-check). All of World 1-1 with the game clock, the start from rest and Mario’s position (over the ground until x 1,088, in the bonus room, and behind the pipe up to the flagpole), and the first eight sections of 1-2. The full replay used 6 threads. |
| 2,239 | **any (all 65,536)** | **15,587** | [`52926439037`](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037) (`6e6385a5…`) | 112 inputs, 5,549,802,978 B | 2,777.8 s / under 7 GB | [152 + 2,087 frames, controls and hashes](#the-2239-frame-check). All of World 1-1 with the game clock and Mario’s position (over the ground until x 1,088, in the bonus room, and behind the pipe up to the flagpole), and the first eight sections of 1-2. The full replay used 6 threads. |
| 2,214 | **any (all 65,536)** | **15,612** | [`52926439037`](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037) (`6e6385a5…`) | 113 inputs, 5,536,150,129 B | 2,828.3 s / under 7 GB | [152 + 2,062 frames, controls and hashes](#the-2214-frame-check). All of World 1-1 with the game clock and Mario’s position (over the ground until x 1,024, in the bonus room, and behind the pipe up to the flagpole), and the first eight sections of 1-2. The full replay used 6 threads. |
| 2,192 | **any (all 65,536)** | **15,634** | [`52926439037`](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037) (`6e6385a5…`) | 104 inputs, 4,708,381,809 B | 2,016.4 s / under 5 GB | [152 + 2,040 frames, controls and hashes](#the-2192-frame-check). All of World 1-1 with the game clock, Mario’s position until column 76 and again in 1-2, and the first eight sections of 1-2. The full replay used 6 threads. |
| 2,115 | **any (all 65,536)** | **15,711** | [`52926439037`](https://github.com/mikolalysenko/ratnes/actions/runs/52926439037) (`6e6385a5…`) | 100 inputs, 4,493,500,861 B | 1,859.5 s / under 5 GB | [152 + 1,963 frames, controls and hashes](#the-2115-frame-check). All of World 1-1 with the game clock, Mario’s position until column 76 and again in 1-2, and the first six sections of 1-2. The full replay used 6 threads. |
| 2,051 | **any (all 65,536)** | **15,775** | [`52875285657`](https://github.com/mikolalysenko/ratnes/actions/runs/52875285657) (`968f8814…`) | 84 inputs, 5,234,797,519 B | 1,374.9 s / under 12 GB | [152 + 1,899 frames, controls and hashes](#the-2051-frame-check). All of World 1-1 with the game clock, Mario’s position until column 76 and again in 1-2, and the first two sections of 1-2. The full replay used 12 threads. |
| 2,020 | **any (all 65,536)** | **15,806** | [`52809867561`](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561) (`1287077c…`) | 84 inputs, 5,128,336,379 B | 1,861.2 s / under 12 GB | [152 + 1,868 frames, controls and hashes](#the-2020-frame-check). All of World 1-1 with the game clock, Mario’s position until column 76, and the first two sections of 1-2. The full replay used 12 threads. |
| 1,965 | **any (all 65,536)** | **15,861** | [`52809867561`](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561) (`1287077c…`) | 82 inputs, 5,003,629,912 B | 1,634.1 s / under 14 GB | [152 + 1,813 frames, controls and hashes](#the-1965-frame-check). All of World 1-1 with the game clock, Mario’s position until column 66, and the first two sections of 1-2. The full replay used 14 threads. |
| 1,803 | **any (all 65,536)** | **16,023** | [`52809867561`](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561) (`1287077c…`) | 64 inputs, 3,875,279,386 B | 739.1 s / under 9 GB | [152 + 1,651 frames, controls and hashes](#the-1803-frame-check). All of World 1-1 with the game clock, until control in 1-2. The full replay used 14 threads. |
| 1,421 | **any (all 65,536)** | **16,405** | [`52809867561`](https://github.com/mikolalysenko/ratnes/actions/runs/52809867561) (`1287077c…`) | 66 inputs, 3,496,707,011 B | 689.9 s / under 8 GB | [152 + 1,269 frames, controls and hashes](#the-1421-frame-check). All of World 1-1, until control in 1-2. The full replay used 14 threads. |
| 769 | **any (all 65,536)** | **17,057** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 36 inputs, 2,132,915,749 B | 6,178.4 s / under 7 GB | [152 + 617 frames, controls and hashes](#the-769-frame-check). World 1-1 up to the flagpole. The full replay used three threads and one job. |
| 435 | **any (all 65,536)** | **17,391** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 222 inputs, 11,281,068,220 B | 4,928.48 s | [152 + 283 frames, controls and hashes](#the-435-frame-check). |
| 434 | **any (all 65,536)** | **17,392** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 197 inputs, 11,831,640,687 B | 4,856.60 s / 9,555,232 KiB | [152 + 282 frames, controls and hashes](#the-434-frame-check). The full replay used three threads and one job. |
| 433 | **any (all 65,536)** | **17,393** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 165 inputs, 11,063,769,932 B | 4,444.15 s / 9,506,212 KiB | [152 + 281 frames, controls and hashes](#the-433-frame-check). The full replay used three threads and one job. |
| 432 | **any (all 65,536)** | **17,394** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 113 inputs, 6,582,102,902 B | 3,686.37 s / 8,789,292 KiB | [152 + 280 frames, controls and hashes](#the-432-frame-check). The full replay used two threads and one job. |
| 431 | **any (all 65,536)** | **17,395** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 107 inputs, 6,885,494,802 B | 3,433.38 s / 13,748,488 KiB | [152 + 279 frames, controls and hashes](#the-431-frame-check). The full replay used two threads and one job. |
| 430 | **any (all 65,536)** | **17,396** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 101 inputs, 6,613,729,259 B | 2,556.42 s / 13,435,392 KiB | [152 + 278 frames, controls and hashes](#the-430-frame-check). The full replay used three threads and one job. |
| 429 | **any (all 65,536)** | **17,397** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 95 inputs, 6,372,737,715 B | 2,406.82 s / 13,001,996 KiB | [152 + 277 frames, controls and hashes](#the-429-frame-check). The full replay used three threads and one job. |
| 428 | **any (all 65,536)** | **17,398** | [`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (`5356febc…`) | 89 inputs, 6,138,093,851 B | 2,330.04 s / 12,509,812 KiB | [152 + 276 frames, controls and hashes](#the-428-frame-check). The full replay used three threads and one job. |
| 372 | any (all 65,536) | 17,454 | `51530700725` / `1469692` (`cc1cd4e9…`) | `161,186` + `8` members and one contract book of `1,028,602` rows (`43,061,277` B in compact form), beside it two tables of `3` and `4` members with books of `13,665` and `30,521` rows | `95.8 s` / `1,133 MB` | Composed: `--via-delay 152 --segment --remaining 220 --joint --also … --hand …`, `initial_shifts=any`, `tables=3`, `exits=3`. For whole-dot leads 0 to 8. The two tables beside the book cover the time after a lost life and after game over and lead back into it ([Tables that lead back to each other](semantics-lift.md#tables-that-lead-back-to-each-other)). Controls rejected by the same checker: `--remaining 221`, a table that costs one frame more than its place in the book allows, an exit with one cell left out, the last `--hand` left out, one changed instruction of the game, one exit that claims the screen is a pixel further, and the bound one too high everywhere. Accepted before that by the checker of run `51495057550` (`36a1aba7…`, `126.2 s`). Meta and pages as for `169`, tail `6e79604e…`, book `45761eae…` |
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
