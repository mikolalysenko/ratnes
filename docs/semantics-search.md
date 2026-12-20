# What an exact search establishes

[`ratnes search`](search.md) answers a question about **one starting console**,
a finite list of controller-1 moves and a depth limit. The game, its revision,
the contents of RAM and every power-on choice are fixed by the time search begins.
The caller supplies the starting state. Nothing here asserts that the starting
state is reachable from every power-on configuration.

[`exact::solve`](../crates/exact/src/lib.rt) has three checked postconditions.
The graph is structurally sufficient for the verdict (`checked`). Under a named
connection to the NES, the verdict holds in the console model (`sound`).
For a win the RAM returned by a fresh replay meets the goal and avoidance tests
(`final_ram`). The proof covers the one-frame exhaustive path. It does not cover
the CLI parser, movie loading or printing, `--beam` or `--hold K` for K > 1.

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

| Verdict of `solve` | Conclusion under `ConsoleBridge` |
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
depends on both `search` and `nes` and contains no IO. It stores only two
layers of snapshots, one layer of keys, a predecessor tree and a graph.
No ROM or snapshot is embedded in that graph. A row number denotes a node
and the row records its depth. Edge `j` stores the actual pad byte in column
`j` and one outcome, `Cut`, `Hit` or `Next(id)`.

1. [`intern_with_hash`](../crates/search/src/table.rt) returns the index of
   the matching **whole key** in insertion order, including when a hash
   collides. Its checked postcondition names the exact byte slice at the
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
4. [`replay`](../crates/exact/src/check.rt) executes that list on the
   original console without restoring a snapshot, merging keys or using
   the graph. It rejects an avoided prefix, an earlier win and a final
   non-win. [`Solve.antt`](../crates/exact/proofs/Solve.antt) proves this
   extra check can only withdraw a claim. The final RAM check alone
   cannot prove that the emulator performed the correct transitions.

The checker proves a **one-way** property. An inefficient producer may give up.
It need not enumerate states in a particular order or reach the cap to make
the theorem true. Failing the checks always leaves the question open.

## The remaining console obligation

The full type of [`Sound`](../crates/exact/specs/Console.antt) is a universal
statement over the console's `CycleHooks h`. Its single named hypothesis is
`ConsoleBridge h q root rows`. It contains real obligations. Passing a graph
to `certify` does **not** establish them. A graph that labels every edge
`Cut` can be structurally closed even if none of the corresponding states
is avoided.

* `key` describes the full encoding and the domain of valid states. `Same`
  requires two valid states with identical cartridge ROMs and equal key
  **bytes**. No hash is part of this relation.
* `laws.ram` makes the 2 KiB observations equal. `laws.sync` says that from
  any two such states, one `cycle_spec` step on the same permitted input
  gives another related pair. They must agree on whether that step changes
  the vblank count, even starting with different outputs. The numeric
  counter values need not be equal.
* `node` interprets a row number as a representative console. `initial`
  relates row zero to the specified start.
* `observed` must account for **every stored edge**. Starting at its
  representative, the recorded pad must yield a concrete first-vblank
  execution. The endpoint must be avoided for `Cut`, winning for `Hit`, or
  live and related to the target representative for `Next`. Coverage,
  absence of shorter wins and a path to a goal are all derived.

[`Frames.antt`](../crates/exact/proofs/Frames.antt) lifts synchronization
of individual cycles to complete frames by induction, including the first
stopping event. From a representative's frame it constructs a matching
frame from the equivalent state. Conversely, any two completed frames
from equivalent starts agree on the resulting key. This is why sharing
a row is safe under these hypotheses.

### What would discharge it?

1. Connect the executable `Nes::cycle` to the actual `CycleHooks.step_core`,
   including output independence. The [console specification](../crates/nes/specs/MemoryMap.antt)
   uses mathematical counters. The executable increments `u64` counters
   with wrap. Prove agreement on changes of vblank count, including rollover,
   and on all state that influences the next cycle. Absolute unbounded and
   wrapped counts cannot be assumed equal forever.
2. Give `Nes::run_frame` the first-change execution contract. Its current
   public functional postcondition in this checkout only preserves the ROM.
   Transfer totality and the stopping rule across that correspondence.
3. Connect `Nes::key` to the composite encoding and prove section framing
   and byte decoding recover the live fields. The APU, CPU and cartridge
   codec results alone leave the PPU and console composition to do.
   Prove that the [omitted fields](savestate-format.md#fields-in-save-but-omitted-from-key)
   do not affect RAM, event timing or future keys. This includes the old PPU
   counters, `ports.polled` and the power-on copies of OAM and palette.
4. Prove the save/restore round trip for the fixed ROM, then carry through
   the producer a correspondence between snapshots, table indices, row
   numbers and the actual source and destination of each edge. The index
   and `Tagged` postconditions are local. The link from `work.key` to the
   post-step console, the contents of each snapshot and preservation of
   that correspondence across iterations are still needed for `observed`.

These are model and implementation obligations even on a fully checked
build. Matching another emulator, passing hardware tests or replaying one
witness cannot establish them for all reachable states.

## Controller timing

The port proofs use the console's [actual port specifications](../crates/nes/specs/Ports.antt).
The [standard pad](https://www.nesdev.org/wiki/Standard_controller) reloads while
the external strobe OUT0 is high. A high read can see A directly. After OUT0
falls, reads see the latched serial data. [Controller reading](https://www.nesdev.org/wiki/Controller_reading)
and [DMA](https://www.nesdev.org/wiki/DMA) matter even when there is no explicit
controller instruction. A stall or a DMA access can expose a port.

The common hypothesis [`Wiring h`](../crates/exact/specs/Sampling.antt) says that
the cycle factors through a physical bus request, the specified port action,
the release of the /OE lines and the GET/PUT tick. The request is determined
by the rest of the console. Completion receives that state and the returned
bit. Raw pad values and hidden port registers cannot reach any other part of
the console by a second path. The two-port results also require `Lines w`.
Each effective read must assert the corresponding /OE mask, 1 or 2. The
executable bus arbitrator still needs a proof of those facts.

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
at most the queried length under `ConsoleBridge` and `Wiring`. This is a
bound from a fixed root. It does not preserve the first held Start. The
no-read condition on port 2 already fails in the measured movie below.

### An exact alphabet for arbitrary changes on both pads

[`inputs.rt`](../crates/exact/src/inputs.rt) supplies a different primitive
for future cycle-level searches. It allows all 256 bytes on each pad, including
opposite directions. It makes **no** one-poll assumption. Use the current
external strobe. If it is high, run a trial cycle on a copy with both pads
released. Read the resulting strobe and /OE from that copy. Choose the branch
on the original state, using a separate bit for whether either pad has ever
held Start. Never advance the original for the trial.

| Observation of new inputs in this cycle | Before first Start | Once started |
|---|---:|---:|
| OUT0 was low, or remained high with no read | 2 | 1 |
| OUT0 remains high and one port is read | 4 | 2 |
| OUT0 falls, even during a read | 65,536 | 65,536 |

A nonstandard active /OE mask while OUT0 stays high conservatively keeps the
entire pair. A silent cycle can always represent the first held Start with
a single pulse. A high read can use a pulse on the **other** pad while
preserving the observed A bit. A falling edge can carry the entire pair.

For a sample mode `m` and clock bit `b`, enumerate `0..count(m,b)`.
Cast each index to `u16` **after** choosing it. The count itself is `u32`.
`input(m,b,j)` decodes the representative and `started` updates the bit.
For a given source pair `x`, `index(m,b,x)` selects an in-range representative
preserving the observation and the clock bit. The executable contracts refer
to the same functions as the proof.

[`exact-reduction`](../crates/exact/proofs/Normalize.antt) gives an equivalence.
For **any predicate on the entire history** of RAM, vblank count and the
ever-held Start bit, including the initial sample and every CPU cycle,
a legal input trace satisfies it if and only if a legal trace over the
reduced choices does. The reverse inclusion holds because the generated
choices are ordinary inputs. In the forward direction
[`simulate`](../crates/exact/proofs/TwoPorts.antt) preserves equality of the
rest of the machine and both port shift registers whenever OUT0 is low.
While high those registers may differ, since a high read reloads them and
a falling edge overwrites them. This is also why a trial run can choose
the correct alphabet without knowing the source buttons.

Taking the first boundary with a true Start bit and the first winning
boundary from that log preserves the inclusive frame duration exactly.
Any arbitrary waiting time before Start is allowed in a finite trace.
This theorem removes irrelevant input choices. It does not bound the
number of reachable states or limit how long the player can wait.

### When one pair per frame suffices for a lower bound

[`Runs`](../crates/exact/specs/Held.antt) partitions an arbitrary two-pad
trace into completed first-vblank frames. Require that in each frame the
probe reports only silent cycles and **at most one** latch. In particular,
there must be no high-strobe A sample. Reads of either pad while the
external strobe is low are allowed, including reads of an earlier frame's
latch. This condition needs to hold on the source traces to be covered.

Under `Wiring` and `Lines`, [`hold`](../crates/exact/proofs/Held.antt)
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
No proof here asserts that all runs of any given game poll this way.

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
normally. Both executions agreed on the clock bit on every cycle and on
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
the input selector with all 65,536 pairs for both clock states and each
of the four sampling modes. A separate program exercises controller
reads during high strobe and DMA. The commercial movie is optional.

Two deliberate changes were tried separately, then reverted.

| Change | Result of `tools/prove.sh search-sound` |
|---|---|
| Accept a hash hit without comparing to the requested bytes | Three failures in [`TableFunctional.antt`](../crates/search/proofs/TableFunctional.antt). The collision test failed too. |
| Weaken `NoWin` from lengths `≤ d` to `< d` | [`no-winning-prefix`](../crates/exact/proofs/Soundness.antt) and [`sampled-lower-bound`](../crates/exact/proofs/Sampling.antt) could no longer cover the endpoint. At depth zero the weaker statement says nothing about the root. |

A weakened result can still be provable. The second rejection depends on
downstream theorems independently demanding the inclusive conclusion.
