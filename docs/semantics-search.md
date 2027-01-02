# What an exact search establishes

[`ratnes search`](search.md) answers a question about **one starting console**,
a finite list of controller-1 moves and a depth limit. The game, its revision,
the contents of RAM and every power-on choice are fixed by the time search begins.
A caller can supply the starting state directly or derive it from one
[fixed movie prefix](#from-a-movie-prefix-to-the-root). Neither theorem
asserts reachability from every power-on configuration.

[`exact::solve`](../crates/exact/src/lib.rt) has eight postconditions.

| Clause | What it establishes |
|---|---|
| `checked` | The graph has the required closure and, for a win, a legal labelled walk. |
| `replayed` | The checker obtained the start and edge evidence described below. |
| `sound` | Intermediate implication from a graph interpretation to the verdict. |
| `console` | Intermediate implication from frame behavior and output independence to the verdict. |
| `machine` | The checker supplies a cycle trace for each replayed frame. Given CPU clock agreement below, the verdict holds for `nes_cycle_hooks`. |
| `verified` | If the monitor succeeds on all recorded calls, the verdict holds for `machine cpu_clock_fn`. |
| `direct` | Under that same check, the lower bound covers every competing sequence of frame receipts. The winner works with any prior output buffer. |
| `final_ram` | For a win, a separate replay ends in RAM satisfying the goal and avoidance tests. |

Only one-frame exhaustive search takes this path. The CLI parser, movie
loading, printing, `--beam` and `--hold K` for K > 1 lie outside the proof.

The [global speedrun statement](optimality.md) asks about all allowed power-on
choices, arbitrary inputs on both controllers every CPU cycle, free waiting
before Start and an inclusive finish clock. A separate theorem below reduces
the input space for that **larger** problem. The current CLI still searches the
smaller one.

## The quantified statement

Let `s` denote the entire starting `Nes`, cartridge included. A move is a byte
`p` present at some index of `q.moves`. Hold `[p, 0]` on the two ports and keep
reset false. [`Frame`](../crates/exact/specs/Console.antt) is a **nonempty**
sequence of [`cycle_spec`](../crates/nes/specs/MemoryMap.antt) steps, through
the first step that changes `counters.vblanks`. It is defined by the stopping
rule of `Nes::run_frame`. There is no fixed number of cycles per frame.
Output buffers can start arbitrarily. Within one frame each cycle receives
the previous cycle's output.

[`Classifies`](../crates/exact/specs/Rules.antt) uses only the 2 KiB of CPU RAM.
A rule assembles its selected bytes most significant first and compares the
result as an unsigned integer. The CLI accepts one through eight addresses in
`0000–07FF`. The total library also defines out-of-range reads as zero and
retains only the low 64 bits of longer words.

* A state is admissible if **none** of the avoid rules match.
* A win is admissible and satisfies **all** goal rules.
* A live state is admissible and fails at least one goal. Thus an avoided
  goal does not count as a win. All tests include the root and frame ends.
  There is no test in the middle of a frame.

`Reaches h q s ps` means that `ps` is a legal list of moves, there is a frame
execution from `s` with each proper prefix admissible, and its endpoint wins.
A win at an earlier admissible prefix counts in its own right.

| Verdict of `solve` | Conclusion for `nes_cycle_hooks (machine clock)` under `Clocked` |
|---|---|
| `Exhausted` | For **every** move list of length at most `q.depth`, including the empty list, `Reaches` is false. The same is true of every prefix of every such list. |
| `Found(ps)` | `Reaches h q s ps`, the length is at most `q.depth`, and no shorter list reaches an admissible win. |
| `StateLimit(d)`, `RestoreFailed(d)`, `InvalidEvidence` | No reachability conclusion. |

The empty list wins exactly at an admissible winning root. If the root is
avoided, every list is disallowed. The CLI requires a nonempty alphabet and
at least one goal. The library theorem even covers empty lists of rules or
moves. Neither a state cap nor failed replay is evidence of exhaustion.

## How the proof works

[`crates/search`](../crates/search/src/table.rt) keeps the data structures
independent of the emulator. [`crates/exact`](../crates/exact/src/bfs.rt)
uses `search`, `nes` and the component codecs. It contains no IO. The
producer keeps one layer of lookup keys, frontier IDs, a predecessor
tree and a graph. The checker owns the console representatives for
the two active layers.
No ROM or snapshot is embedded in that graph. A row number denotes a node
and the row records its depth. Edge `j` stores the actual pad byte in column
`j` and one outcome, `Cut`, `Hit` or `Next(id)`.

1. [`intern_with_hash`](../crates/search/src/table.rt) returns the index of
   the matching **whole key** in insertion order, including when a hash
   collides. This producer uses the entire `Nes::save` as its key.
   The checked postcondition names the exact byte slice at the
   returned index. A fresh index is the previous table length. A duplicate
   keeps the old entries and arena. The producer checks fresh slot and row
   numbering and records a duplicate's existing target. For each successful
   call of `step`, [`Tagged`](../crates/exact/specs/Edges.antt) proves the
   input label and the outcome's classification of the post-step RAM.
   For `Next`, a single slot must contain both the full lookup key in the
   table and the target identifier in the next frontier. An error can only
   carry a verdict that makes no claim.
2. [`certify`](../crates/exact/src/check.rt) ignores discovery order, scores,
   statistics and the tree. [`Closed`](../crates/exact/specs/Graph.antt)
   requires row zero at depth zero and, below the stated cutoff, one
   correctly labelled edge per move. It forbids a hit there. A cut is
   terminal and every other target must exist exactly one level deeper.
   Thus missing moves and skipped levels cannot hide a shorter win.
3. A negative answer requires closure through `q.depth`. A nonempty winning
   list of length `k` requires closure through `k − 1` plus a legal `Walk`
   ending in a hit on exactly the last move. No completeness at depth `k`
   is needed. [`Soundness.antt`](../crates/exact/proofs/Soundness.antt)
   excludes a shorter win by induction on the hypothetical input list,
   and constructs a winning execution along the stored walk.
4. [`advance`](../crates/exact/src/audit.rt) obtains a representative
   from the checker's own slots and calls `watch::frame` on the labelled
   move. [`FromSlot`](../crates/exact/specs/Online.antt) binds the call
   to the source ID, pad and result. The producer can inspect this result
   and propose a target. `accept` checks the proposal against the **same**
   frame call. A `Cut` requires an avoided state, a `Hit` a winning state
   and a `Next` a live state equal to the target. The first reference to
   a new node must use the next available number. The checker keeps its
   own copy of that endpoint. No hash, table index or saved byte string
   establishes an edge. For an external graph, `audit::review` still
   re-executes every edge in a separate pass.
5. [`replay`](../crates/exact/src/check.rt) executes the winning list on the
   original console without restoring a snapshot, merging keys or using
   the graph. It rejects an avoided prefix, an earlier win and a final
   non-win. [`Solve.antt`](../crates/exact/proofs/Solve.antt) combines the
   checks. Any failed check can only withdraw a claim.

The producer has no obligation to finish. It may stop or use a different
search order. To get a verdict it must still submit a graph accepted by
all the checks. An all-`Cut` graph can be closed, but will be rejected
when the checker replays a move that is actually admissible.

### How a checked edge is tied to a frame

[`Audit.antt`](../crates/exact/specs/Audit.antt) defines the evidence.
A slot retains a logical stamp containing its representative, with
the immutable ROM buffers removed. At runtime it holds one console
until its row finishes, then releases it. The slot invariant requires
its first element, when present, to agree with the stamp. Each frame
call records its source, input, destination and both output buffers.
Its `played` field carries the starting counter range and the public
`nes_run_frame_post` execution proof. `seal` lifts this invariant of every
call in the slice to the book, even after failed reviews.
`Seen` keeps those values in the logic without copying them into the
runtime graph. The `official` flag is the only part of each receipt
that must be stored at runtime. The slot and graph data are separate.

[`copies.rt`](../crates/exact/src/copies.rt) strips the PRG, CHR and
trainer vectors. It replaces the image with the root's image before
executing a frame. The public ROM preservation postcondition of
`watch::frame` and [`Structural.restore`](../crates/exact/proofs/Structural.antt)
justify this even when the cartridge has RAM. Mapper state and cartridge
RAM always stay with the representative.

[`compare.rt`](../crates/exact/src/compare.rt) tests the fields of the
two packed states. A successful comparison must imply logical identity.
The derived `PartialEq` supplies no such postcondition. For the CPU,
PPU and APU the checker compares the encodings whose decoders have
proved round trips. It matches the region arguments before relying on
a decoder. The CPU decoder restricts the status register, so the
checker compares the status separately and normalizes it in **both**
local copies. Board registers, cartridge memory, DMA, ports, counters,
buses and RAM are compared directly. A table collision, a bug in the
whole-console codec or an incorrect merge proposed by the producer
cannot substitute for this check.

[`AuditProof.antt`](../crates/exact/proofs/AuditProof.antt) and
[`AuditFacts.antt`](../crates/exact/proofs/AuditFacts.antt) track which
rows and columns have been checked. Appending a slot or releasing
its buffer preserves all earlier stamps. Each accepted edge has a source
lookup, a frame call using the restored representative and actual pad,
and a checked destination. The producer maintains `Audited` for every intermediate graph.
Appending an empty row introduces no edge obligation. Appending to an
existing row requires a `Witnessed` proof for that row and edge. New
slots and calls preserve all previous evidence, including the stamps
of released rows. At the end, `finish` seals the evidence and checks
every clock flag. Only the structural checker decides whether the
recorded edges suffice for a bound.

### Optional proposal

`guided` and `image::guided` take a sequence of untrusted pad
bytes in addition to the query. Their postconditions are the same
as for `solve` and `from_image`. The proposal does not occur in
`Checked`, `Executed`, `Answer` or `Session`. It can direct the
producer to record a particular final row first, after the normal
construction of all earlier rows. The last transition is still
recorded in its own column. The speculative frame that led to this
choice is never used by the checker.

For a reported win with `k` moves the checker needs a walk to a
hit and complete rows at depths strictly below `k - 1`. That
covers every sequence shorter than `k`. Other parents at depth
`k - 1` may have no columns. The structural checker still checks the
complete recorded graph. Changing the order of discovery in
an *earlier* layer could invalidate the verifier's slot numbering,
so a failed probe changes no graph or slot and falls back to the
ordinary order.

## From executed frames to the console model

[`ConsoleSound`](../crates/exact/specs/Interface.antt) quantifies over
`CycleHooks h` and `ConsoleBridge h q.moves root book`. This record has
no rows, outcomes, targets, goals, avoid rules or producer invariants.
Here `book` is the checker's logical record of its own calls.

* `blind` requires that one cycle from the **same core state** and
  the same allowed move gives the same next core and vblank increment
  regardless of the previous output buffer.
* `frames` requires a first-vblank execution on each recorded frame's
  arguments with the resulting core state. The mathematical specification
  counts in unbounded naturals and the executable wraps its `u64` counters.
  Equating the absolute counters would fail at rollover.

[`Structural.laws`](../crates/exact/proofs/Structural.antt) proves
the single-cycle law for `core_of` from `blind`. This projection keeps
every field except the four top-level counters. `cycle_spec` never
passes these counters to the next core step. Adding equal increments
changes both mathematical vblank counts or neither. The projection
still includes both PPU counters, `ports.polled`, the power-on copies of
OAM and palette and the entire cartridge image. At an executable merge
the checker compares even the four top-level counters.

[`Interpret.bridge`](../crates/exact/proofs/Interpret.antt) **derives**
`GraphBridge.initial` and `GraphBridge.observed` from these two obligations
and `replayed`. It obtains a representative from its stamp, connects the
actual source to that representative and transfers the observed RAM
and destination to the mathematical endpoint. Applying `sound` proves
`console`. [`Frames.antt`](../crates/exact/proofs/Frames.antt) lifts the
synchronization of cycles to complete frames, including the first
stopping event. It constructs a matching run from a related state and
proves that any such run agrees on the resulting core.

### What is proved about the executable?

[`Executed`](../crates/exact/specs/Executable.antt) requires a witness of
[`RunFrameExec`](../crates/nes/specs/NesCycle.antt) for **every** call
before it quantifies over a CPU model. A witness contains a positive
number of individual cycles with the same input. Each intermediate
vblank count equals the starting count. The terminal count differs.
`Seen::of` alone cannot prove this. The proof of the `played` field
uses the unconditional `receipt` clause of `nes::watch::frame`. It has
the same statement as `Nes::run_frame`'s `exec_sem` clause.

[`Executable.walk`](../crates/exact/proofs/Executable.antt) inducts on
that concrete witness. [`Wrap.sync`](../crates/exact/proofs/Wrap.antt)
relates each physical change of a bounded counter to an unbounded
counter increment, including the step from `2^64 - 1` to zero. This
gives a mathematical frame with the same final core and discharges
`frames` for the checker. `Executed` uses the actual trace regardless
of the graph the producer proposed. No path from the producer and no
successful replay of a published movie is among its hypotheses.

[`ClockReceipt`](../crates/exact/proofs/ClockReceipt.antt) discharges
two more conditions with the public
[console proofs](../crates/nes/specs/Facts.antt).

* `independent` proves `Blind` for the console hooks. Prior video and
  audio output cannot change the next core or either frame increment.
* `link` proves `Connect` from `nes_cycle_post_to_step_core`. Given
  matching CPU calls, the core, output and wrapped increment all
  agree with the specification. No additional frame law is needed.

**The general theorem takes CPU clock agreement as a premise.** For arbitrary
`CpuHooks`, `Follows` requires agreement of the pins, write direction
and CPU result on the recorded steps. The stronger specialization
`machine clock` chooses the pins from `cpu_pins_exact`, including
the data on reads. The write direction is already part of
`nes_cycle_post`. This leaves `Clocked`. On every step in the
checker traces, the next CPU must equal the result of the same
deterministic `clock` on that step's pre-clock CPU, data and lines.

The receipt proof is available unconditionally. The implication
works on **any** receipt for the same frame calls, so one can use
the actual CPU traces without having to prove that every logical
witness is the same. The current CPU contract alone need not determine
a unique full CPU state. Nothing here asserts that each arbitrary
choice of `clock` meets this condition.

The theorem concerns this model of the console. Agreement with the
physical console, movie parsing and the interpretation of an arbitrary
game goal are separate questions.

[`Example.antt`](../crates/exact/proofs/Example.antt) checks that the
intermediate `console` theorem can be used both ways. A one-cycle
model puts the first controller byte in RAM. One query is exhausted
and another finds a one-step win. Both include a concrete bridge,
row and evidence book. These are checks on the proof interface.
They make no claim about `Nes::run_frame`.

## From a movie prefix to the root

The CLI calls [`exact::prefix::inspect`](../crates/exact/src/prefix.rt)
before `solve`. Its inputs are one configured console `boot`, a list
of per-frame commands and a count `j`. Each command gives both pads,
Reset and a power flag. Power restores `boot` immediately before the
frame. Reset is a level throughout the frame. Past the list, both pads
and Reset are released and there is no power command. A count of zero
leaves `boot` unchanged.

[`Played`](../crates/exact/specs/Prefix.antt) relates all `j` actual
frame calls in order. The receipt at index `i` must start at the previous
endpoint or at `boot`, take exactly command `i` and produce the next
state after clearing `ports.polled`. This last field records lag for
the host. The checker keeps it in the comparison. The frame proof
accepts either port and either Reset level during the prefix. Only the
suffix restricts moves to one byte on pad 1 and keeps Reset off.

[`Movie.starts`](../crates/exact/proofs/Movie.antt) turns the recorded
calls into `Starts`. Its additional hypothesis `Aligned` is the same
pointwise CPU clock agreement as `Clocked`, applied to each prefix
receipt. Under that hypothesis a `Prefix` execution exists and **every**
such execution ends with the same `core_of` as the actual root. Output
buffers may differ from frame to frame. The core includes the chips,
cartridge, ports, memory, region and clock phase. The equality omits the
accounting counters. The proof still uses the first change in the
wrapping vblank counter to decide when each frame ends.

[`Start.answer`](../crates/exact/proofs/Start.antt) combines `Starts`
and `Executed` at the same state. For one `clock` satisfying `Aligned`
on the prefix and `Clocked` on the search, it gives both an execution of
the prefix and `Answer` for **every** possible endpoint of that prefix.
A missing execution therefore cannot make the lower bound true by
default. Goal and avoid tests start at the endpoint.

`Start.answer` takes the constructed boot as input. The
[image entry point](#from-image-bytes-to-a-search-verdict) below
also covers image parsing and construction of `boot`. Movie parsing,
region selection, translation to commands, the count, the query, the
host call sites and output movie serialization are external inputs
or operations in both cases. The [CLI tests](../tests/test_search.py) compare saved states
against `ratnes run` on short movies including power, Reset, truncation
and neutral padding. They also replay a witness on an ambiguous mapper 4
image where the result depends on `--board-revision`.

### Discharging CPU agreement on a particular run

[`nes::watch::frame`](../crates/nes/src/watch.rt) calls the ordinary
`Nes::cycle`. It checks the incoming CPU, Reset and the actual opcode
of every granted fetch. The checks continue through the cycle that
changes the vblank counter. See the
[console observer](semantics-nes.md#observing-the-cpu-clock).
A failure is sticky for the frame. The frame still completes.

For every successful frame the `observed` field of `Call` supplies
[`Observed`](../crates/exact/specs/Monitor.antt), including the
initial counter range, the actual frame execution and the checked
cycles of that very execution. `audit::covered` tests every flag.
[`Monitor.receipt`](../crates/exact/proofs/Monitor.antt) projects the
clock fact of each cycle and supplies both `Logged` and `Aligned`
for the slice. No uniqueness of an arbitrary proof object is needed.

* `prefix::inspect` supplies `Starting` for `cpu_clock_fn` when its
  flag is true. `play` still returns just the original receipts.
* `solve` supplies `Proved` for that same clock when its flag is true.
  A `StateLimit`, `RestoreFailed` or `InvalidEvidence` verdict still
  carries no bound, even if every recorded call passed.
* `Monitor.answer` combines both conclusions at the same intermediate
  state. A prefix execution exists, and the verdict applies at every
  endpoint of that prefix in the model. The CPU premise in `Start.answer`
  is now discharged for this function and these calls.

The CLI only reports clock coverage for a definite verdict. The tests
include a two-move graph where the losing move executes an unofficial
opcode and the winner avoids it. Monitoring just the selected path
would incorrectly report full coverage.

### Comparing other executions of the same input

There is a stronger interpretation of those same checked edges.
[`Direct.Answer`](../crates/exact/specs/Direct.antt) quantifies over
`nes_run_frame_post` directly. A competitor may choose a different
output buffer and any legal receipt at every frame. It does not
have to present a CPU function or pass the monitor. On a win, the
reported input has an execution from every prior output buffer
and all such executions reach the same console state.

1. [`SameFrame.same`](../crates/exact/proofs/SameFrame.antt)
   compares the checked call with another call on exactly the same
   console and input. `replace` changes the prior output without
   affecting the bus or the CPU. `Determinate` forces the other
   CPU result. All four wrapping counters agree. `unique` applies
   this argument repeatedly, until both calls have to stop on
   the same first change in the vblank counter.
2. [`Replays.table`](../crates/exact/proofs/Replays.antt) attaches
   the root's immutable ROM to the saved node. An accepted live
   edge proves equality of the entire resulting console, counters
   included. This would need another argument if the audit ever
   removed counters from its comparison.
3. [`DirectProof.answer`](../crates/exact/proofs/DirectProof.antt)
   follows the recorded winner and uses coverage to exclude every
   shorter qualifying input. `join` also applies the answer to
   every legal replay of the supplied prefix, including power
   commands and the host's clearing of the lag indicator.

The two `direct` clauses use the same flags as `verified`. They do
not broaden the suffix alphabet, relax avoidance, or supply a
bound after a state limit.

### From image bytes to a search verdict

[`from_image`](../crates/exact/src/image.rt) takes image bytes, a
region, zero-fill power settings, a list of decoded prefix commands,
a count and a query. It returns the prefix state, the prefix receipts
and the search report together. On success, its
[`Session` contract](../crates/exact/specs/Image.antt) binds the
constructor, prefix, graph, replay and final RAM clauses to the same
intermediate state. A rejected image, board or memory setting supplies
no result.

* `Source` applies `parse_rom` to those bytes, changes just the
  region in the header and uses both success clauses of
  `Nes::power_on`. [`Launch.unique`](../crates/nes/specs/Launch.antt)
  gives a unique console, including board memory and counters.
* `joined` uses a passing clock monitor on the prefix and on the
  recorded edges. For **every** constructor result there is a forced
  prefix replay, from any output buffers. Every competing replay
  under the public frame contract reaches that exact root. The
  search answer holds at every such endpoint.
* A found path is shortest under the query. An exhausted result
  excludes admitted paths through the requested depth. Limits and
  failures still give no bound. The goal and avoid checks start
  only **after** the fixed prefix.

The CLI uses this path when CPU RAM starts at zero, the movie has no
cycle events and no board override is requested. A nonzero fill,
stripes, explicit revision or a file with cycle events takes the
host-boot path. An event inside the selected prefix is still refused.
The image theorem does not interpret filenames or movie syntax and
does not decide which region the caller should use.

## Controller timing

The port proofs use the console's [actual port specifications](../crates/nes/specs/Ports.antt).
The [standard pad](https://www.nesdev.org/wiki/Standard_controller) reloads while
the external strobe OUT0 is high. A high read can see A directly. After OUT0
falls, reads see the latched serial data. [Controller reading](https://www.nesdev.org/wiki/Controller_reading)
and [DMA](https://www.nesdev.org/wiki/DMA) matter even when there is no explicit
controller instruction. A stall or a DMA access can expose a port.

[`Wiring.console` and `Wiring.lines`](../crates/exact/proofs/Wiring.antt)
establish [`Wiring h`](../crates/exact/specs/Sampling.antt) and `Lines` for
`h = nes_cycle_hooks ch`, for **every** choice of CPU functions `ch`.
The bus owner, access and GET/PUT phase depend only on the rest of the
console. [`BusPort`](../crates/exact/proofs/BusPort.antt) handles a CPU
transfer, a repeated halt read, OAM writes, and OAM or DMC reads. In the
model a DMA read can reach the ports when the CPU address is in
`$4000..$401F` and the low five bits of the DMA address select `$16` or
`$17`. Each effective read asserts the corresponding /OE mask, 1 or 2.

The proof replaces both shift bytes by the single bit returned by the
access, with OUT0 low and both pads released. The same bus arbitration
and the rest of the cycle now give the same result **outside the ports**,
including the output. For the ports themselves the proof uses the real
access, `ports_finish_bus` and `ports_tick`. Thus raw pad values and
hidden port registers have no second path to the rest of the machine.

The guard `Valid` requires two bytes. `PortsValid` requires two shift
bytes and an /OE mask at most 3. The request must return a mask in the
same range. [`valid-exchange`](../crates/exact/proofs/PortBounds.antt)
derives preservation through access, release and tick from the port
equations. Each simulation requires valid ports initially and carries
the bounds for both executions, including the zero-input probe.

### From cycle inputs to the existing controller-1 search

[`CycleWin`](../crates/exact/specs/Sampling.antt) partitions a source trace
at the actual first vblank changes. Reset stays released. For each frame
there must be a byte in the query's alphabet satisfying all of the following.

* Every effective falling edge of OUT0 samples this same controller-1 byte.
  The edge is at the **external** strobe update. A CPU write to `$4016`
  merely changes the internal latch. A frame without a falling edge can
  use any permitted move.
* There is no read of controller 1 while OUT0 is high.
* There is no effective read of controller 2. Its buttons may still vary.

[`match-frame` and `match-win`](../crates/exact/proofs/Sampling.antt)
construct a frame-held replay with the same RAM and vblank count at each
boundary. The relation also handles a latch spanning a frame boundary.
`sampled-lower-bound` transfers an exhausted verdict to all such traces of
at most the queried length under `ConsoleBridge` and `Wiring`, with
`PortsValid` at the starting state. For the NES cycle use
`Wiring.console ch` for the wiring. This is a bound from
a fixed root. It does not preserve the first held Start. The
no-read condition on port 2 already fails in the measured movie below.
`LegalRead` and `CycleWin` are program hypotheses. Nothing in the
checker establishes them for arbitrary executions.

### An exact alphabet for arbitrary changes on both pads

[`inputs.rt`](../crates/exact/src/inputs.rt) supplies a different primitive
for future cycle-level searches. It allows all 256 bytes on each pad, including
opposite directions. It makes **no** one-poll assumption. Use the current
external strobe. If it is high, run a trial cycle on a copy with both pads
released. Read the resulting strobe and /OE from that copy. Choose the branch
on the original state. Never advance the original for the trial.

Maintain two bits `seen` recording whether each pad has ever held Start.
Set `both = seen[0] && seen[1]`. This is distinct from the speedrun clock,
which runs once **either** bit is true.

| Observation of new inputs in this cycle | At least one pad has never held Start | Both have held Start |
|---|---:|---:|
| OUT0 was low, or remained high with no read | 4 | 1 |
| OUT0 remains high and one port is read | 8 | 2 |
| OUT0 falls, even during a read | 65,536 | 65,536 |

A nonstandard active /OE mask while OUT0 stays high conservatively keeps the
entire pair. A silent cycle needs at most two independent Start bits.
A high-strobe read needs one additional A bit on the selected port.
A and Start occupy different bits, so both can be pressed on **that same
pad**. For example, a Start-only pulse on controller 1 during a high
read of that port maps to `(8, 0)`. A simultaneous Start on both with
controller 1 holding A maps to `(9, 8)`. A falling edge keeps both bytes.

For sample mode `m`, enumerate `0..count(m,both)`. Cast each index to
`u16` **after** choosing it. The count itself is `u32`.
`input(m,both,j)` decodes a representative. Update `seen` with `track`.
For an original pair `x`, `index(m,both,x)` selects an in-range representative
preserving the observation and the updated bits. The executable contracts
refer to the same functions as [the proof](../crates/exact/proofs/Choices.antt).

[`exact-reduction`](../crates/exact/proofs/Normalize.antt) gives an equivalence.
For **any predicate on the entire history** of RAM, vblank count and both
ever-held Start bits, including the initial sample and every CPU cycle,
a legal input trace satisfies it if and only if a legal trace over the
reduced choices does. The reverse inclusion holds because the generated
choices are ordinary inputs. In the forward direction
[`simulate`](../crates/exact/proofs/TwoPorts.antt) preserves equality of the
rest of the machine and both port shift registers whenever OUT0 is low.
While high those registers may differ, since a high read reloads them and
a falling edge overwrites them. This is also why a trial can choose
the correct alphabet without knowing the source buttons.
`Wiring.reduction` specializes the equivalence to the NES cycle.
It needs valid initial ports and legal input bytes with `reset = false`.
It has no
hypothesis about the number or spacing of the game's polls.

[`FirstPress.preserved`](../crates/exact/proofs/FirstPress.antt) constructs
**one** replay and compares three clocks on the original and replayed
inputs. Select controller 1 (`press:T`), controller 2 or either
(`press-any:T`). Each clock records the first held Start's zero-based
cycle and frame if it occurs, and the number of charged frames at
**every** prefix. A press on a frame's last cycle bills that frame.
A victory before any Start costs zero. A first press in a still-open
frame is recorded immediately and billed when the frame ends.
`Wiring.starts` gives the result for the NES cycle, also with valid
initial ports, legal pad bytes and `reset = false`. The result concerns
first presses. Later releases and repetitions
such as `press:T@2` can differ.

Any finite waiting time before Start is allowed. This theorem removes
irrelevant input choices. It places no limit on the number of reachable
states or how long the player can wait.

### Minimizing elapsed frames on the full CPU

For a lower bound from the first Start on either pad to a test of RAM at
the end of a frame, the rightmost column suffices **from power-on**.
Call `count`, `input` and `index` with `both = true` for this reduction.
Track the actual clock separately with `started`, initially false. A
silent cycle uses released buttons. A direct high read needs only the
selected A bit. A latch still requires both complete bytes.

[`WholeCycle.pair`](../crates/exact/proofs/WholeCycle.antt) applies
the controller simulation to the cycle in the `whole` clause of
`Nes::cycle`, with reset released and both standard pads. It uses
`cpu_cycle` for the full CPU, including instructions outside the
clock monitor. Wrapping the four counters on each call preserves the
relation between the two consoles.

[`WholeSparse.lower`](../crates/exact/proofs/WholeSparse.antt) transfers
a lower bound on this smaller alphabet to every finite sequence of
legal pad pairs from the same console with valid ports. The proof
also works at a cut where the timer is already running. The replay
matches every vblank event and all RAM. Its first Start may move later
or disappear. At the winning sample the replay has paid at most the
original cost, even if Start comes on the last cycle of a frame.
An optimization that needs a prescribed first press must retain the
more detailed alphabet above. This reduction alone supplies no numeric
bound or finite limit on waiting.

### Certifying independence of initial shift registers

One released-input trajectory can suffice for all 65,536 initial
controller register pairs. [`Cold.Wakes`](../crates/exact/specs/Cold.antt)
requires that it reaches a high external strobe with both output
enables clear at the end of every preceding cycle, including the
one on which the strobe went high. A trajectory which reads first
does not pass this sufficient test.

[`ColdTrace.all`](../crates/exact/proofs/ColdTrace.antt) establishes
a relation between any two such launches. Prior to the high strobe
there is no controller read on any input trajectory. At high strobe
the earlier serial contents cease to affect future reads. From that
point the usual two-controller simulation applies.
[`WholeSparse.unchanged`](../crates/exact/proofs/WholeSparse.antt)
then gives the identical bill and closing RAM test on the same legal
sequence of pad pairs. It includes any earlier Start on either pad.
This argument requires no instruction monitor.

### Checking a single closing frame

[`silent::exclude`](../crates/exact/src/silent.rt) takes a checkpoint,
the number of silent cycles before the first possible button observation
and a limit on cycles after that observation. A true result excludes the
conjunction of RAM goals at the next vblank for every legal sequence of
two controller bytes per CPU cycle. The starting ports must be valid.
Reset stays released.

The checker follows released cycles, branches over the entire reduced
alphabet once and checks RAM when each branch closes. A bad hint, a
second observation, an insufficient limit or an actual hit can all give
false. A false result does not settle reachability. Its console and output
arguments are scratch. The result concerns this checkpoint. Using it for
a game-wide lower bound requires a proof covering all relevant checkpoints.

### Which prefixes a checkpoint excludes

[`image::after`](../crates/exact/src/image.rt) starts from an image,
checks the RAM goal after each complete frame of the held prefix and
checks the validity of the ports at the endpoint. A successful exclusion
also rules out the next frame, allowing the two controller bytes to
change on every CPU cycle. [`CheckpointCost.two-bytes`](../crates/exact/proofs/CheckpointCost.antt)
therefore puts any victory at least `n - i + 2` charged frames from
Start if a button pair at index `i` of the `n`-frame prefix holds Start
on either controller. Both endpoints count. An earlier Start can only
add frames.

[`CheckpointTrace.Compatible`](../crates/exact/proofs/CheckpointTrace.antt)
allows other prefixes too. Compare inputs on the trajectory of the
held recording. On a falling edge, require both complete bytes to
match. On a high read, require just the A bit of the pad being read.
On every silent cycle allow any pair of bytes. The proof carries the
console relation through the actual calls of each frame, preserving
the first vblank and the RAM test. It assumes no outcome for the
alternate trajectory.

[`CheckpointMatch.lower`](../crates/exact/proofs/CheckpointMatch.antt)
gives the same lower bound for any such prefix with a Start press in
frame `i`, measured on the alternate controller inputs. After its
last frame there are no matching constraints. These theorems cover
the specified inputs. A global lower bound still needs coverage of
the other prefixes.

[`ColdMatch.observed`](../crates/exact/proofs/ColdMatch.antt) combines
the shift-register and checkpoint checks for the same image, region
and power settings. The resulting prefix and continuation bound hold
for **all 65,536 initial register pairs** and every tape agreeing on
the observed buttons. The clock still starts at the first press on
either pad, including an earlier pulse the program missed.

For example, a prefix of 3,427 frames with Start latched in frame 40 gives
`3427 − 40 + 2 = 3389` as the earliest possible bill in this family
when the next closing sample is excluded. Controllers can vary on
every cycle after the prefix. An earlier difference on an observed
button can take the console outside this family.

### Merging paths between controller observations

The internal checker in [`dag.rt`](../crates/exact/src/dag.rt) starts
at a concrete console and tests a finite horizon of completed frames.
Each entry owns a console and its remaining frame count. Every branch
takes a physical CPU cycle. It then follows released buttons through
the next stretch of silent cycles, stopping at the next observation
or a work limit. The caller can set that limit to zero for cycle steps.

The search also checks for a discarded latch. A released-input
lookahead must see both /OE lines inactive on the latch cycle and
through the next high strobe. The lookahead stops after 64 further
cycles for cost reasons. Its failure leaves the full split intact.
[ColdTrace](../crates/exact/proofs/ColdTrace.antt) relates all possible
pairs of serial registers through those cycles. Every RAM test is
preserved even when a vblank precedes the high strobe. A successful
check lets one released pair cover all 65,536 values at that latch.
Controller reads by DMA and repeated reads on a halt count too.

A frame closes on a change of the vblank counter, including a wrap.
The checker tests RAM at **every** close before dropping a finished
entry. Within the next layer, a hash supplies a possible duplicate.
Reuse requires structural equality of both consoles, including the
cartridge and counters, and the same remaining count. A stale hint
can consume capacity. It cannot justify dropping a different state.
The two working layers replace the complete history.

Both layers share the immutable ROM via the root. Entries omit the
PRG, CHR and trainer buffers. Each expansion restores the exact image
from the same root. Cartridge RAM and mapper state remain per entry.
On a trainer-free image with 32 KiB PRG and 8 KiB CHR this reduces
the retained payload by 40 KiB per slot, or 2.5 GiB per 65,536 slots.

A positive answer excludes the RAM goal through the requested number
of closes for every sequence of standard controller pairs. It assumes
valid port state and no Reset.
[DagFacts](../crates/exact/proofs/DagFacts.antt) projects arbitrary
per-cycle inputs onto the enumerated choices, and uses the fact that
output buffers cannot affect the console. [DagCost](../crates/exact/proofs/DagCost.antt)
converts an exclusion of `h` frames after Start into a lower bound of
`h + 1` paid frames on every successful continuation. An exhausted
capacity, insufficient rounds or an observed hit all return false.

This bound is conditional on the starting console. A global proof
still needs coverage of every possible prefix that reaches a cut.
Full latches can have 65,536 distinct successors. Two states that join
after a particular fixed input may differ under other continuations.

### Cycles in which no button can be seen

[`silent.rt`](../crates/exact/src/silent.rt) uses the first row of that table
alone. While the external strobe is low, new buttons change nothing. A run with
both pads released then stands for **every** input, with no choices to
enumerate. `wait` runs the console and stops before the first cycle in
which `sample` reports anything but `Silent`, in which the CPU observer reports
an instruction that it does not cover, or before which the goal holds.

[`Calm`](../crates/exact/specs/Silent.antt) is what it establishes, for the
model with the CPU's own clock function (`machine cpu_clock_fn`). Take any list
of pad pairs, one pair for each CPU cycle, with legal bytes and no reset. If the
goal holds at its end, then the list has at least `cycles` entries and at least
`frames` vblanks have begun since the start. The goal is tested in every
cycle, not only at frame ends. `exact::image::opening` states the same from the
image bytes, the region and the power-on settings (`Closed`).

[The proof](../crates/exact/proofs/Silent.antt) has three parts. `follow` and
`late` use [`simulate`](../crates/exact/proofs/TwoPorts.antt) once for each
cycle: the released run and the other one stay equal except for port shift
registers that no one can observe. `next` turns the receipt of an observed
cycle into a step of the model. `mute` removes the picture and sound buffers
that the console started with.

The program's counters wrap at 2^64 and the model's do not. The invariant
`Track` therefore compares the two machines without their counters, and counts
the frames separately.

### When one pair per frame suffices for a lower bound

[`Runs`](../crates/exact/specs/Held.antt) partitions an arbitrary two-pad
trace into completed first-vblank frames. Require that in each frame the
probe reports only silent cycles and **at most one** latch. In particular,
there must be no high-strobe A sample. Reads of either pad while the
external strobe is low are allowed, including reads of an earlier frame's
latch. This condition needs to hold on the source traces to be covered.

With the port equations proved, [`hold`](../crates/exact/proofs/Held.antt)
chooses the pair at that latch or two released pads if there is none.
Holding it for the frame preserves the exact frame lengths and the RAM at
every boundary, including the root. A selected Start was held at some
point in the original frame. The replay can lose an unobserved Start,
so its number of charged frames can only decrease. A frame counts from
the first one with either Start held, inclusive.

`lower-bound` therefore transfers any lower bound on **all** held-pair
winners to every such source trace, for any test of the boundary RAM log.
The hypothesis must cover a win without Start as a zero-cost win. A game
proof can instead exclude such wins. This is separate from the one-pad CLI.
`Wiring.held` instantiates the port hypotheses for the NES cycle.
Neither `Single` nor `Runs` is checked for the game. The
[whole-game route](optimality.md) uses the lifted machine. Restrictions
on reachable behavior used there must follow from its simulation and
checked certificate obligations. A pattern seen in a movie or a
successful eight-move search cannot supply these hypotheses.

### A measurement on the published movie

The optional driver in [the search tests](../tests/test_search.py) compared
the first 600 frames of publication #1715 with their reduced cycle inputs
at default power-on. Frame 0 is the first normalized FM2 input and runs from
power-on to the first vblank. Frame `k` starts after `k` completed frames.
The endpoint of frame 194 is therefore the 195-frame root of the pixel query.

Of 17,865,923 CPU cycles, 593 latched the two pads and none required a
high-strobe A choice. On each of 593 frames the program latched once and
read each pad eight times. Frames 0, 1, 2, 3, 5, 6 and 42 had neither
latches nor reads. The first held Start was on frame 40. Frame 41 polled
normally. Both executions agreed on each pad's ever-held Start bit and the joint
clock on every cycle. They agreed on
the whole console at every frame end, comparing shift registers only when
OUT0 was low. These are measurements on one trace. They cannot justify a
restriction on any other input.

With the existing private test fixtures mounted, the following optional
command prints zero-based frame, elapsed cycles, latch count, high-read
choices, active cycles for each /OE and the cumulative Start bit.

```sh
tools/builder.sh run env PYTHONPATH=tests python3 -B -c 'import games_smb,tempfile,test_search
with tempfile.TemporaryDirectory() as d:
    p = test_search.run_beam_unit_driver(d, games_smb._game_files())
    print(p.stdout,end="")
    raise SystemExit(p.returncode)'
```

## Checking the proof boundary

The ordinary suite uses synthetic programs in
[`test_search.py`](../tests/test_search.py). It compares small searches
with enumeration, forces distinct keys to collide, rejects incomplete
graphs and checks the output movie by replay. The driver also checks
the input selector with all 65,536 pairs for all four prior Start masks and each
of the four sampling modes. A separate program exercises controller
reads during high strobe and DMA. The commercial movie is optional.

The driver supplies a closed graph with invented avoided outcomes and
one with the wrong target. Both must fail the independent replay. It
checks 24 single-field changes, the six board variants and a run starting
at `u64::MAX` for both sets of frame counters. That run crosses zero
with different video and audio buffers and has to take the same number
of CPU cycles as an ordinary run, with the same remaining state. It also
checks both verdicts across wrap. Omitting the port's `polled` flag or
skipping an existing target comparison fails the driver.

Each row describes one proof run with a deliberate change. All changes
were reverted before the final run.
The tests involving a target key, a `Cut` or a removed call used the
earlier byte-key replay pass.

| Change | Result of `tools/prove.sh search-sound` |
|---|---|
| Accept a hash hit without comparing to the requested bytes | Three failures in [`TableFunctional.antt`](../crates/search/proofs/TableFunctional.antt). The collision test failed too. |
| Weaken `NoWin` from lengths `≤ d` to `< d` | [`no-winning-prefix`](../crates/exact/proofs/Soundness.antt) and [`sampled-lower-bound`](../crates/exact/proofs/Sampling.antt) could no longer cover the endpoint. At depth zero the weaker statement says nothing about the root. |
| Skip the target-key comparison for an existing node | `audit-destination` cannot establish `target`. The runtime driver also rejected the change. |
| Permit any state on a `Cut` | [`Interpret`](../crates/exact/proofs/Interpret.antt) lacks evidence of an avoided state. |
| Remove the frame call from the checker | `audit-run` cannot establish `observed`. |
| Replace `nes.run_frame(input, out)` with a wrapping increment of `counters.vblanks` | The earlier summary (count changes, region and ROM preserved) still holds. `audit-run` fails `invariant_of-result` because the `played` proof is missing. |

The prefix code has a separate negative control. A single run with
three changes to [`prefix.rt`](../crates/exact/src/prefix.rt) failed at
three distinct obligations. Asserting Reset on missing frames broke
`entry`'s default input proof. Always selecting frame zero broke the
receipt index in [`PlayProof`](../crates/exact/proofs/PlayProof.antt).
Setting `ports.polled` after every frame broke `step`'s `played`
postcondition. A separate run changed a power command to copy the
current state in place of the boot state. That also failed `played`,
even though the copy contract and the frame receipt still held.

A weakened result can still be provable. The second rejection depends on
downstream theorems independently demanding the inclusive conclusion.
