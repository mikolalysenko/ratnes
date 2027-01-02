# Find a route with `ratnes search`

`ratnes search` starts from a fixed console state and looks for a sequence
of inputs that satisfies a RAM test. Its default mode checks
a graph of all shorter admissible paths and replays a proposed winner from
the original start. Its [theorem and assumptions](semantics-search.md) cover
one frame per move. A beam search can supply a candidate movie. It gives
no lower bound.

## Command

```sh
ratnes search ROM [--start-movie FILE] [--start-frames N] \
    [--region ntsc|pal|dendy] [--board-revision NAME] [--power-on-palette zero|blargg-nes] \
    --buttons SET[,SET...] --goal COND [--goal COND ...] [--avoid COND ...] \
    --max-depth D [--max-states N] \
    [--beam N --score ADDR[+ADDR...] [--score-min] [--threads N]] [--hold K] [--hint SET[,SET...]] \
    [--write-movie OUT.rnm]
```

| Option | Meaning |
|---|---|
| `ROM` | Path to the iNES / NES 2.0 ROM image. |
| `--start-movie FILE` | `.fm2` or `.rnm` movie whose power-on parameters and prefix define the root state. Required for exhaustive search. With `--beam` you can omit the file to start from power-on with default settings and the cartridge's region. Any supplied ROM hashes are verified. |
| `--board-revision NAME` | Use `sharp-b`, `alt`, `nec-a`, `nec-b`, `mmc6` or `mc-acc` for an ambiguous mapper 4 image, as in `run`. An explicit NES 2.0 submapper takes precedence. |
| `--power-on-palette NAME` | Use `zero` (default) or `blargg-nes` for initial PPU palette RAM, overriding the start movie's `power-on.palette` header; written to `--write-movie`. |
| `--start-frames N` | Number of frames to play before starting the search. Defaults to the whole movie, or zero without a movie. Missing frames have both pads released. |
| `--region ntsc\|pal\|dendy` | Same rule as `run`. This option overrides the movie and ROM. Otherwise the movie selects the region and a conflicting explicit ROM region is an error. |
| `--buttons SET[,SET...]` | Allowed inputs. Each set is `-` (no buttons) or characters from `RLDUTSBA` (Right, Left, Down, Up, Start, Select, B, A). A single set controls pad 1 and releases pad 2. With `--beam`, use `SET/SET` to control both together. |
| `--goal COND` | Repeatable. A state is a goal when **every** `--goal` condition holds (and no `--avoid` condition holds). |
| `--avoid COND` | Repeatable. A state where **any** `--avoid` condition holds is discarded and never expanded. |
| `--max-depth D` | Maximum number of moves. A move normally lasts one frame. |
| `--max-states N` | Maximum number of distinct states permitted in a single frontier layer (default `20000`). In beam mode, this limit still applies **before** selection. If adding a state would exceed `N`, the search stops immediately (exit code `2`). |
| `--beam N` | Enable heuristic beam search: after each layer is built and deduplicated, keep only the `N` states with the best score and drop the rest. Requires `--score`; `N` must be `>= 1`. Without `--beam`, the exhaustive mode is unchanged. |
| `--threads N` | Set the maximum number of CPU workers for a beam, including the calling thread. Accepts 1 to 64. The default uses the available processors up to 16. Choose 1 for serial expansion. |
| `--score ADDR[+ADDR...]` | Score expression for `--beam`: 1 to 8 hexadecimal console RAM addresses (`0000`–`07FF`), combined **most significant byte first** as an unsigned `u64`. Larger is better unless `--score-min` is given. Required with `--beam` and refused without it. |
| `--score-min` | With `--beam --score`, prefer smaller scores instead of larger ones. Refused without `--beam`. |
| `--hint SET[,SET...]` | Try the proposed final step first at its depth. Requires one-frame exact search. See [trying a proposed route](#trying-a-proposed-route). |
| `--hold K` | Hold each move for `K` consecutive frames (default `1`, works in both exhaustive and beam modes; `K` must be `>= 1`). Goal and avoid conditions are checked after every frame of the `K`; reaching a goal part-way counts with the frames actually used. |
| `--write-movie OUT.rnm` | Write the prefix and all winning frames with the effective region. Replay with `ratnes run ROM --movie OUT.rnm`. Repeat the same `--board-revision` and any `--region` needed to override a conflicting ROM header. |

The start movie can supply both pads, reset and power. Power takes effect
before its frame and restores a copy of the configured power-on console,
including the resolved region and board revision. RNM stores the region.
The board override stays a command-line option. If `N` exceeds the
frame count, the rest is played with both pads and reset released.
The root is the state **after** that prefix, including its precise
clock phase. Avoid rules apply from there onward.

The beam uses the cartridge loader and console wiring of `ratnes run`,
including games identified as requiring a Famicom and supported OneBus
boards. Exhaustive search refuses those two cases because its model
assumes the standard console. Both modes require cartridge images and
standard pad inputs. Vs. System, FDS and peripheral controls such as the
Zapper are outside this search. Check your image with `ratnes info ROM`.

Search refuses raw input in
the prefix, unsupported commands, savestate starts, unsupported devices
and unknown RNM or FM2 header extensions. The replayable extension
`binary 0` is allowed.
It also refuses a whole movie with cycle events. With an explicit prefix it
can ignore events from the first unplayed cycle onward unless a power command
in the prefix makes the cycle numbering ambiguous. Explicit `--start-frames 0`
uses power-on parameters alone and strips unused extensions from the
output. A written witness retains both pads throughout the prefix. Each
move in the suffix supplies pad 1 and, in a two-controller beam, pad 2.
Omitting the second pad from a move releases it for that move.

### Condition syntax

`COND` has the form `OP:ADDR[+ADDR...]:VALUE`:

- `OP`: `eq` (`==`), `ne` (`!=`), `ge` (`>=`), or `le` (`<=`).
- `ADDR[+ADDR...]`: 1 to 8 hexadecimal console RAM addresses (`0000`–`07FF`),
  combined **most significant byte first**. RAM is read directly with no bus
  side effects.
- `VALUE`: unsigned hexadecimal integer (`u64`).

Example: `ge:0010+0011:0050` holds when `(ram[0x0010] << 8) | ram[0x0011] >= 0x0050`.

## How the search checks its answer

For `--hold 1` without `--beam`, the CLI prints which inputs
the proof starts from. With zero-filled CPU RAM, no explicit board
override and no cycle events it uses
[`exact::from_image`](../crates/exact/src/image.rt). That call
parses the image, selects the supplied region, powers on the console,
replays the supplied movie commands and searches the resulting state.
A power command in the prefix restores that same console.

In other configurations the host supplies the configured console
to [`prefix::inspect`](../crates/exact/src/prefix.rt). Both paths use
[`exact::solve`](../crates/exact/src/lib.rt) at the end of the
prefix. The cartridge is part of the console.

1. Test the root. Avoid takes precedence over goal, here and at every later
   frame boundary. An avoided root rules out every path. An admissible goal
   at the root wins with an empty list of moves.
2. Expand live states breadth first. For each edge, the
   [checker](../crates/exact/src/audit.rt) copies its own representative
   and runs one frame with `[pad, 0]` and reset off. The producer proposes
   a target ID using the full `Nes::save` bytes as the key, counters
   included. A 128-bit hash selects candidates. Every hit compares the
   entire byte string. Clearing the table at the next layer lets the
   search expand a later return to an earlier state again.
3. Record the pad byte and outcome for each expanded edge. An independent
   [checker](../crates/exact/src/check.rt) requires the root and a correctly
   labelled edge for each allowed move at every row below the cutoff. Each
   such edge must be avoided or lead to a row at the next depth. For
   `none` the cutoff is the requested depth. For `found` it is the winning
   length minus one, and a legal graph walk must end at a goal. The final
   layer of a successful search can therefore be partial.
4. Check each avoid, goal or live outcome **before** adding the edge.
   The checker compares every field of a live target with its
   representative, even on a duplicate. It stores copies for the
   current and next frontiers, omitting the fixed root ROM. Once a
   row is complete its copy can be released. This shares one checked
   frame per edge between construction and validation. External graphs
   can still be checked separately with `audit::review`.
5. Replay a winner from the original console without using any savestates or
   search keys. Check every proper prefix is live and the final state wins.
   The report includes its final RAM. A failed check gives no verdict.

Keeping the graph and predecessor tree costs space across **all** layers.
`--max-states` caps distinct live states per new frontier. It does not bound
total memory. Exceeding it stops the search immediately. No unvisited move
is counted as a loss.

The graph proof uses the console's
[cycle specification](../crates/nes/specs/MemoryMap.antt). It checks
the first vblank change and derives independence from prior output.
The checker also observes the CPU on the prefix and on **all** recorded
edges, including losing moves. Read the clock line with the verdict.

* **CPU clock checked** means the monitor established agreement with
  the same function `cpu_clock_fn` on both parts. This discharges the
  CPU premise of the search theorem for this model. The
  [direct proof](semantics-search.md#comparing-other-executions-of-the-same-input)
  also excludes every shorter qualifying replay allowed by the
  public frame contract.
* **CPU clock agreement remains conditional** names the part that
  failed the guard. A Reset command, a jammed CPU or an unofficial
  instruction can trigger this message. The raw search can still find
  a movie, but using its lower bound would require proving agreement
  on those calls separately.

[The prefix proof](semantics-search.md#from-a-movie-prefix-to-the-root)
uses that same clock. **Boot checked from image bytes** means the
[image proof](semantics-search.md#from-image-bytes-to-a-search-verdict)
also fixes the boot state from the image and settings. The host chooses
the region, settings, decoded commands, count and query in either case.
No correctness assumption
about the whole-console codec or the search table is needed.
A bad producer can still prevent a verdict. A checked negative result concerns
this one start, move alphabet and set of avoid rules. Correct movie loading
and hardware fidelity are separate obligations.

### Trying a proposed route

For one-frame exact search, `--hint R,R` proposes two Right presses.
The hint is a sequence of moves from `--buttons`. Each pad byte must be
allowed. The flag cannot be combined with beam search or a longer hold.

Suppose the proposal has length `k`. The search still expands all
shorter layers, including every edge into depth `k - 1`. A shorter win
wins immediately. At depth `k`, it follows the stored edges for the first
`k - 1` inputs, then tries one speculative frame from the corresponding
state. This probe contributes no evidence and is excluded from the
`expanded` column. On a miss the search continues in the usual order.

On a hit the search expands that parent first, recording its ordinary
columns through the first winning move. Its path can differ from the
hint when two prefixes reach the same state or several moves win at
once. The checker still requires complete coverage at every shorter
depth, verifies the winning path against the allowed moves and replays
every stored edge. A bad proposal cannot change the rules or supply
a missing edge. All replay checks still apply, and so does the state cap:

- Shorter layers stop at the cap as they do without a proposal.
- At depth `k` the hint is only used if `--max-states` is at least the number of moves. Then the one parent that is
  expanded first can't reach the cap, so a hint never turns a find into `stopped`.
- The other way round it can happen: a hint finds a route in a layer that would reach the cap before the
  search comes to that route. The route is checked like any other.

### Beam and longer holds

These modes use the host search. With `--beam N`, after generating a layer
and enforcing the state cap, [`beam::select`](../crates/search/src/beam.rt)
retains the best `N` scores. Ties favor the earlier entry. Selected entries
stay in discovery order.

The beam runs its movie prefix through the same accelerated frame operation as
its children. Workers take consecutive ranges of parent and input pairs. They
can share the part of a frame before the game can sample input. Each worker
returns complete keys and saved states. The calling thread compares full keys,
applies the state limit and resolves ties in serial order. The reported
`expanded` count is the number of logical frame steps in that order. The
workers can share a step or speculate beyond a winning move. The same
prefix sharing works with one thread. If two adjacent candidates have
identical key bytes, the second reuses the first record and counts as a
duplicate. Layers with fewer than 16 edges and holds longer than 64 frames
stay serial. Long holds play the inputs independently.

For two players, give just the combinations worth trying. For example,
`--buttons "-,R,-/R,R/R,RA/R,R/RA"` tries six moves, including a jump by
either player while both run right. The slash separates the two pads. A
comma starts a new move. The saved movie includes both inputs in each
frame, including a final partial hold. On a wired Famicom, the second pad's
`T` operates the microphone and `S` has no effect. These searches run the
two-pad moves independently since the game can hear the microphone before
it latches buttons. Exhaustive search and `--hint` accept single sets only.

For the [generated example](quickstart.md), this also works with the installed
commands in PowerShell after replacing `./ratnes` with `.\ratnes.exe`.

```sh
./ratnes search example/dots.nes --start-frames 7 --buttons "-,R,L,U,D,B,RB,LB,UB,DB,RA,LA,UA,DA,AB,A" --goal eq:0000:01 --max-depth 2 --beam 8 --score 0000 --threads 2 --write-movie example/beam.rnm
```

The answer is `found depth 1 frames 1 moves A`. Try `--threads 1` to check
the same result. For a larger search choose a score that measures progress
toward your goal and raise the width gradually. To allow an entire layer of
new states, set `--max-states` to at least the width times the number of
allowed inputs. Memory use depends on the cartridge's writable memory.

With `--hold K` the search tests avoid and goal after **each** frame.
A hit on frame `h` of move `d` takes `(d - 1) * K + h` frames. Other moves
in that layer are still tried for up to `h - 1` frames to find a shorter
finish. Both host modes replay any winning path from a copy of the
starting state, testing the actual number of frames in the last hold.
A failed replay produces no verdict. The one-frame theorem covers
neither beam search nor longer holds.

## Output Format and Exit Codes

One summary line is printed per layer explored.

Exhaustive mode (without `--beam`):

```text
depth 1 states 6 expanded 6 duplicates 0 avoided 0
depth 2 states 12 expanded 36 duplicates 20 avoided 4
```

Beam mode (with `--beam N`):

```text
depth 12 states 800 kept 64 best 0000A3 expanded 512 duplicates 3 avoided 1
```

- `states`: distinct non-avoided, non-goal states found in layer `d` (before beam selection).
- `kept` (beam mode only): states retained after beam selection (at most `N`).
- `best` (beam mode only): best score among the deduplicated states of layer `d`, formatted as uppercase hexadecimal zero-padded to `2 * byte_count` digits (or `-` when `states` is `0`).
- `expanded` counts recorded frame transitions in layer `d` for a
  conclusive exact search. This excludes the prefix, the optional
  one-frame hint probe and the fresh replay of a winner.
- `duplicates`: non-avoided, non-goal transitions matching an entry already
  in layer `d`. Exact mode uses the complete save. The two host modes use
  the smaller `Nes::key`.
- `avoided`: transitions discarded because an `--avoid` condition held.

Verdict lines and exit codes:

| Mode | Outcome | Final verdict line | Exit code |
|---|---|---|---|
| Exhaustive (`--hold 1`) | Goal reached | `found depth D moves M1,M2,...` | `0` |
| Exhaustive (`--hold K`, `K > 1`) | Goal reached | `found depth D frames F moves M1,M2,...` | `0` |
| Exhaustive (`--hold 1`) | No goal within depth limit | `none within depth D` | `1` |
| Exhaustive (`--hold K`, `K > 1`) | No goal within depth limit | `none within depth D (hold K, unproved)` | `1` |
| Beam | Goal reached | `found depth D frames F moves M1,M2,...` | `0` |
| Beam | No goal within depth limit | `not found within depth D` | `1` |
| Either | Layer limit reached | `stopped at depth d: layer exceeds N states` | `2` |

If the root matches an avoid rule, the requested depth still appears on
the verdict line. `Root avoided` explains why the program expanded no
moves, even when the depth was positive. The empty path fails too.

Exit code `3` means **no verdict**. Check stderr for an unsupported prefix,
a failed restore or inconsistent evidence. Invalid arguments and input or
output errors can also exit with `1`. Check for an explicit verdict line.
A beam miss says nothing about the existence of an admissible solution.
The summary counts frames expanded by search, excluding setup and replay.

## The opening, before any button can be seen (`ratnes opening`)

Most games run for a while before they look at a controller. Those frames are
the first part of any lower bound, and they need no search:

```sh
ratnes opening ROM --goal COND [--goal COND ...] [--cycles N] \
    [--region ntsc|pal|dendy] [--power-on-get-first 0|1] [--power-on-dot-offset N]
```

The program runs once from power-on with every button released. Before each
cycle it tests the goal. After each cycle it checks that no button could have
been seen in it, on either controller. It stops at the first cycle that fails
either test, or after `--cycles` cycles (100,000,000 by default):

```text
opening cycles 41 frames 0: a button could be seen in the next cycle
No input on either controller, changed in any cycle, meets the goal in fewer cycles,
nor before 0 frames have ended. Zero-filled RAM, no reset, get first 0, dot offset 0.
```

The statement holds whatever the reason for stopping, and it covers inputs that
change within a frame. If the goal itself ends the run, the number of cycles is
exact. [Its proof](semantics-search.md#cycles-in-which-no-button-can-be-seen)
covers one power-on phase at a time, so run it for each phase that your claim
includes: on NTSC, dot offsets 0 to 2 with either value of `--power-on-get-first`.
Rejected settings exit with `3`, other errors with `1`.

### Initial controller contents

```sh
ratnes opening ROM --initial-shifts [--cycles LIMIT]
```

This [test](semantics-search.md#certifying-independence-of-initial-shift-registers)
checks whether a single boot covers all 65,536 pairs of initial
controller shift registers. It allows new buttons on both controllers
on every cycle, with reset released. Use the same power parameters
and region for the comparison.

On exit 0 the command prints `independent`. For identical input sequences
the frame-end RAM goals and elapsed charge from Start agree across all
these initial states. If the game reads a controller before the first
high strobe, or the cycle limit expires first, the check is inconclusive
and exits 3. Supply no goal or prefix for this mode.

### The next frame after a fixed prefix

```sh
ratnes opening ROM --after-pairs prefix.raw --silent HINT --cycles LIMIT \
    --goal COND [--goal COND ...]
```

Supply two bytes per complete frame, one per port in order. Bit 0
is A, followed by B, Select, Start, Up, Down, Left and Right. Each
pair is held throughout its frame. An empty file starts at power-on.
The console starts with zero-filled RAM and never receives Reset.

After the prefix, both bytes may change on every CPU cycle. The
[checkpoint checker](semantics-search.md#checking-a-single-closing-frame)
uses `HINT` silent cycles before its one branch point and allows at most
`LIMIT` further cycles per branch. It can finish early if vblank comes
first. To obtain a useful hint, count the cycles from this checkpoint
before the first non-silent sample with both pads released.

On exit 0 the command prints `excluded`, the zero-based frame under
test, the cycle count modulo 2⁶⁴ at its start and the search settings.
No continuation from that checkpoint meets all goals at this frame's
end. Exit 3 is inconclusive and exit 1 reports an input error. The
goal must also have been absent at every frame end of the fixed prefix.

## Worked example

[`test_avoid_trap_finds_longer_path_and_deduplicates`](../tests/test_search.py)
builds a small grid in memory. After three blank prefix frames the player
is at (1, 0). Moving right twice reaches (3, 0) through the trap at (2, 0).
Avoiding the trap requires a detour through the lower row.

```sh
ratnes search grid.nes --start-movie start.rnm --start-frames 3 \
    --buttons -,B,R,L,D,U \
    --goal eq:0010:03 --goal eq:0011:00 --avoid eq:0012:01 \
    --max-depth 6 --write-movie safe.rnm
ratnes run grid.nes --movie safe.rnm --peek 0010,0011,0012
```

The first layer reports `states 3 expanded 6 duplicates 2 avoided 1`.
The verdict is `found depth 4 moves D,R,R,U`. Replaying all seven frames
yields `03`, `00`, `00`. Omitting the avoid rule yields `R,R` in two moves.

## What the first search shows

The Super Mario Bros. experiment starts at one state, after 195 frames
of TASVideos #1715, at horizontal coordinate `$0028`. Each move holds
one of `-,R,RB,RA,RBA,A,B,L` for a whole frame on controller 1 with
controller 2 released and Reset off. Test only at the root and frame
ends. The rule requires the player state byte not to hold the dying value at **every**
such boundary, including the root and the goal (horizontal coordinate at least `$0029`).
The first five complete layers contain the following states.

| Depth | Distinct states | Growth |
|---:|---:|---:|
| 1 | 8 | |
| 2 | 48 | 6.0 |
| 3 | 271 | 5.6 |
| 4 | 1,404 | 5.2 |
| 5 | 6,217 | 4.4 |

The search reproduced these five layers. It found and replayed
`R,R,R,RB,R,R` at depth six. The final layer was partial. The run expanded
28,186 transitions and retained 15,902 distinct states over the layers.
In the earlier two-pass implementation, independently replaying every
edge raised the development build's search time from 283.19 seconds to
535.81 seconds (1.89×).
A repeat after integrating the console contracts took 535.56 seconds
with the same layers and witness. Those development runs used 137,996
and 137,920 KiB respectively. Times vary with builder load.

The same search ran on two proof-checked executables. Both returned
the same witness, layer sizes and counts. The table measures the exact
search alone. The game tests also replayed the recorded movie at the
root and at all six successive boundaries. The last column gives peak
resident memory of the largest child process.

| Hosted build and commit | Executable SHA-256 | Search time | Peak (KiB) |
|---|---|---:|---:|
| [50610344778](https://github.com/mikolalysenko/ratnes/actions/runs/50610344778) · [`3027b846`](https://github.com/mikolalysenko/ratnes/commit/3027b846acdd8f4e89adb9a5118b26914da605c8) | `e1e53122afd98ce2cadf735b44b7324e405ba2634be9fb96718af09b03f38266` | 331.42 s | 132,104 |
| [50612857397](https://github.com/mikolalysenko/ratnes/actions/runs/50612857397) · [`f5f946ae`](https://github.com/mikolalysenko/ratnes/commit/f5f946ae6304182534f256924876c94c5271c1d5) | `e1988ac51d0065a8741759ba5cf08c396c09933cf6fe20b3acc77d8f9e90bf50` | 329.01 s | 137,176 |

These are observations about the named binaries. In both builds the
solver theorem starts at the supplied state. Host code loaded the image
and movie, selected power-on settings and played the 195 frames. Those
steps lie outside the theorem for these measurements. The solver's
remaining machine hypothesis for those binaries is pointwise CPU clock agreement.

Assuming every recorded CPU step agrees with the same CPU clock
function, no shorter admissible sequence in this alphabet reaches the
target. Holding `RB` for six frames is another witness. The earlier
search for a more distant target ran past the 20,000-state layer cap at
depth six.

To repeat with the private game fixtures available, after `tools/builder.sh dev` run

```sh
RATNES_TIMEOUT=1200 tools/builder.sh run env RATNES=/work/build/ratnes-dev PYTHONPATH=tests python3 -B -m unittest -v games_search.SmbSearch.test_search_beats_or_matches_published_run
```

**The move alphabet matters even here.** The published movie also takes
six frames to cross the pixel, but begins this segment with `RL`, outside
the eight moves. A shorter test with the new search checks the three-byte
horizontal coordinate (page, pixel, and fractional subpixel). A dot below
separates whole pixels and 256ths, both in hex.

| Inputs from the same root | After four frames | After six frames |
|---|---|---|
| Published `RL,RA,R,R,R,R` | `0028.A0` | `0029.60` |
| Hold `RB` | `0028.80` | `0029.10` |
| Hold `R` | `0028.60` | `0028.D0` |

With the goal set to reach at least `0028.A0`, the eight-move search exhausted
depth four, reproducing the first four layer sizes above. Allowing
`--buttons RL,RA,R` found `RL,RA,RL,RL` at depth four. The written
movie replayed to `0028.A0`. The equal whole-pixel times do not imply
that the best fractional positions agree.

The earlier experiment also counted how many keys would remain under
several projections.

| Distinct at depth | 2 | 3 |
|---|---:|---:|
| Whole key | 48 | 271 |
| Without the APU | 48 | 271 |
| RAM, CPU, data bus and cartridge only | 47 | 269 |
| RAM only | 47 | 267 |

Even retaining only RAM leaves 267 of 271 states distinct at depth three.
Discarding the rest of the console would also need a proof that it cannot
change future RAM observations. The counts alone say nothing about that.

## Can the full game be searched exactly?

A short fixed-start search can certify a local bound given the console
assumptions. This experiment gives little reason to expect full-state BFS
to finish a level. The [two-port reduction](semantics-search.md) below the
frame scale can remove irrelevant cycle inputs, but a single latch can still
introduce 65,536 distinct pad pairs.

For a global optimum, a replay supplies an upper bound. A lower bound needs
coverage of every permitted start, wait and controller schedule. One route
is a [checked certificate](optimality.md) covering sets of states, with
exact search for small windows where the abstraction loses precision.
Proving progress limits or dominance between states could reduce the work.
Each reduction needs its own proof before it can exclude a faster run.
