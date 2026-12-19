# Exhaustive Breadth-First Search (`ratnes search`)

`ratnes search` finds a shortest per-frame controller-1 input sequence from a
fixed start state to a goal condition, or proves none exists within the
searched depth.

## Command

```sh
ratnes search ROM --start-movie FILE [--start-frames N] \
    --buttons SET[,SET...] --goal COND [--goal COND ...] [--avoid COND ...] \
    --max-depth D [--max-states N] \
    [--beam N --score ADDR[+ADDR...] [--score-min]] [--hold K] \
    [--write-movie OUT.rnm]
```

| Option | Meaning |
|---|---|
| `ROM` | Path to the iNES / NES 2.0 ROM image. |
| `--start-movie FILE` | `.fm2` or `.rnm` movie whose power-on parameters and prefix define the root state. ROM hashes are verified. |
| `--start-frames N` | Number of frames of `--start-movie` to play before starting the search (defaults to the entire movie). `0` starts at power-on. |
| `--buttons SET[,SET...]` | Allowed controller-1 button sets, one held for each frame. Each `SET` is `-` (no buttons) or characters from `RLDUTSBA` (Right, Left, Down, Up, Start, Select, B, A). Controller 2 is released. |
| `--goal COND` | Repeatable. A state is a goal when **every** `--goal` condition holds (and no `--avoid` condition holds). |
| `--avoid COND` | Repeatable. A state where **any** `--avoid` condition holds is discarded and never expanded. |
| `--max-depth D` | Maximum number of move frames to search. |
| `--max-states N` | Maximum number of distinct states permitted in a single frontier layer (default `20000`). In beam mode, this limit still applies **before** selection. If adding a state would exceed `N`, the search stops immediately (exit code `2`). |
| `--beam N` | Enable heuristic beam search: after each layer is built and deduplicated, keep only the `N` states with the best score and drop the rest. Requires `--score`; `N` must be `>= 1`. Without `--beam`, the exhaustive mode is unchanged. |
| `--score ADDR[+ADDR...]` | Score expression for `--beam`: 1 to 8 hexadecimal console RAM addresses (`0000`–`07FF`), combined **most significant byte first** as an unsigned `u64`. Larger is better unless `--score-min` is given. Required with `--beam` and refused without it. |
| `--score-min` | With `--beam --score`, prefer smaller scores instead of larger ones. Refused without `--beam`. |
| `--hold K` | Hold each move for `K` consecutive frames (default `1`, works in both exhaustive and beam modes; `K` must be `>= 1`). Goal and avoid conditions are checked after every frame of the `K`; reaching a goal part-way counts with the frames actually used. |
| `--write-movie OUT.rnm` | When a goal is found, write a `.rnm` file containing the start prefix followed by the winning frame sequence (every frame actually run), replayable with `ratnes run ROM --movie OUT.rnm`. |

### Condition syntax

`COND` has the form `OP:ADDR[+ADDR...]:VALUE`:

- `OP`: `eq` (`==`), `ne` (`!=`), `ge` (`>=`), or `le` (`<=`).
- `ADDR[+ADDR...]`: 1 to 8 hexadecimal console RAM addresses (`0000`–`07FF`),
  combined **most significant byte first**. RAM is read directly with no bus
  side effects.
- `VALUE`: unsigned hexadecimal integer (`u64`).

Example: `ge:006D+0086:0050` holds when `(ram[0x006D] << 8) | ram[0x0086] >= 0x0050`.

## Algorithm and Soundness

The search expands layer by layer (breadth-first):

- Layer `0` is the root state (after playing `--start-frames` frames of
  `--start-movie`).
- Layer `d` holds every distinct non-avoided state reachable from layer `d - 1`
  in one frame (`Nes::run_frame`) using one move from `--buttons`.
- States are expanded by storing their canonical savestate bytes in a flat
  layer arena and restoring them in place with `Nes::restore` (the ROM image is
  never copied).
- **Exact deduplication within a layer:** Two states in the same layer are
  treated as identical **only** when their full `Nes::key` byte slices are
  equal. `search::hash128` (`MurmurHash3_x64_128`) is used only to pick a
  candidate bucket in `search::table::SeenTable`; every hash hit compares the
  full key bytes. Hash collisions never merge distinct states.
- **No cross-layer deduplication (yet):** This version deduplicates only within
  each layer `d`, clearing the seen table before starting layer `d + 1`. That
  is always sound for BFS shortest-path search: deduplicating within a layer
  can only collapse two states reached at the exact same depth `d` that have
  identical future behaviour forever (`docs/savestate-format.md`). Not
  deduplicating across layers means states that cycle back to an earlier layer
  (e.g. pressing Left then Right, or standing still across identical frames)
  are re-expanded at deeper depths, costing extra memory and time in exchange
  for a simpler, smaller seen table.
- **No lossy pruning (exhaustive mode):** Without `--beam`, the search never
  drops a state to save memory. If a layer would exceed `--max-states`, it
  stops and reports exit code `2`.
- **Beam selection (`--beam N`):** Implemented in `crates/search/src/beam.rt`
  (`beam::select` and `beam::best_score`). After layer `d` is built and
  deduplicated (still subject to `--max-states`), `beam::select` keeps the `N`
  states with the best score (`Order::Max`, or `Order::Min` with `--score-min`).
  Ties keep the state that was found first (smaller index), so runs are
  reproducible. Kept states remain in found order.
- **Move holding (`--hold K`):** Each transition holds its move for up to `K`
  frames, checking `--avoid` and then `--goal` after every frame. If `--avoid`
  holds on frame `h`, the transition is discarded without stepping further. If
  `--goal` holds on frame `h < K`, the goal counts with `(d - 1) * K + h`
  frames; the remaining transitions in layer `d` are still checked for fewer
  than `h` frames (without adding to the next layer) so the shortest frame count
  within layer `d` is reported.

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
- `expanded`: frames stepped (`Nes::run_frame`) while building layer `d`.
- `duplicates`: non-avoided, non-goal transitions whose `Nes::key` matched an
  entry already in layer `d`.
- `avoided`: transitions discarded because an `--avoid` condition held.

Verdict lines and exit codes:

| Mode | Outcome | Final verdict line | Exit code |
|---|---|---|---|
| Exhaustive (`--hold 1`) | Goal reached | `found depth D moves M1,M2,...` | `0` |
| Exhaustive (`--hold K`, `K > 1`) | Goal reached | `found depth D frames F moves M1,M2,...` | `0` |
| Exhaustive | No goal within depth limit | `none within depth D` | `1` |
| Beam | Goal reached | `found depth D frames F moves M1,M2,...` | `0` |
| Beam | No goal within depth limit | `not found within depth D` | `1` |
| Either | Layer limit reached | `stopped at depth d: layer exceeds N states` | `2` |

Exit code `3` means the search itself failed (a state it saved did not load): a bug to report,
with no verdict.

After `found` or `none` in exhaustive mode with `--hold 1`, `ratnes search` prints a fixed scope statement:

> Every sequence of the given moves shorter than depth D was tried from this start state.
> This claim holds only for ratnes's model of the console (see docs/properties.md)
> and these moves (one per frame, controller 1 only), and says nothing about other start states.

With `--hold K` (`K > 1`) in exhaustive mode, the statement specifies that only sequences of moves held `K` frames each were tried (and that a goal reached part-way through a step counts with the frames actually used).

After `found` in beam mode, `ratnes search` prints:

> This movie reaches the goal, which replaying it confirms.
> Because beam search discarded states after each layer, a faster run may exist
> and nothing is shown about shorter sequences.

After `not found` in beam mode, `ratnes search` prints:

> Beam search discarded states after each layer, so not finding a goal shows nothing either way:
> a solution may still exist within depth D.

The exhaustive mode's paragraphs are never printed in beam mode, and beam mode's paragraphs are never printed in exhaustive mode.

## Worked Example

Suppose a small test game moves a player byte at `$0010` from `0x05` rightward
with `R` (+1 per frame) or leftward with `L` (-1 per frame), sets `$0011 = 1`
when touching a trap at `0x07`, and wins at `0x09`:

```sh
ratnes search game.nes --start-movie start.rnm --start-frames 2 \
    --buttons -,R,L,B \
    --goal eq:0010:09 \
    --avoid eq:0011:01 \
    --max-depth 10 \
    --write-movie win.rnm
```

- Layer 1 expands `-`, `R`, `L`, `B` from `x=05`. Because `B` does nothing, it
  produces the exact same `Nes::key` as `-`, so layer 1 reports `duplicates 1`
  and keeps only 3 states (`05`, `06`, `04`).
- The winning movie `win.rnm` contains the 2 prefix frames followed by the
  shortest winning move sequence, and can be verified with:
  ```sh
  ratnes run game.nes --movie win.rnm --peek 0010,0011
  ```

## What the first search shows

Super Mario Bros., from the frame before the published run's first input, with the eight moves
`-,R,RB,RA,RBA,A,B,L` and death avoided:

| Depth | Distinct states | Growth |
|---:|---:|---:|
| 1 | 8 | |
| 2 | 48 | 6.0 |
| 3 | 271 | 5.6 |
| 4 | 1,404 | 5.2 |
| 5 | 6,217 | 4.4 |

No sequence of fewer than 6 of these moves takes Mario one pixel to the right, and the published
run also takes 6. Twelve pixels is out of reach: the layer after depth 5 passes 20,000 states.
The builder expands about 200 states a second, which is the speed of the emulator: a state costs
one frame.

Why do the layers grow? Comparing the keys of the states in a layer, part by part:

| Distinct at depth | 2 | 3 |
|---|---:|---:|
| Whole key | 48 | 271 |
| Without the APU | 48 | 271 |
| RAM, CPU, data bus and cartridge only | 47 | 269 |
| RAM only | 47 | 267 |

So the states differ in the game's own memory, not in the machine around it. The machine does
add differences that a game never sees (the phase of the sound channels, how long ago each bit
of the PPU's bus was driven, which of three cycles of the game's idle loop the NMI interrupts),
and pressing B alone takes twenty frames to wash out. But removing all of that would merge 4
states of 271. The game remembers what was pressed, where Mario is to a 256th of a pixel, how
fast he moves and a handful of timers, and different input gives different values of those.

What follows from that:

- **Exact search is the sound baseline and will not reach the end of a level.** It answers
  questions a few frames deep, exhaustively, and it is the reference that anything faster has
  to agree with.
- **A fastest run needs two bounds that meet.** An upper bound is a movie: however it was
  found (by a person, by beam search, by guessing), replaying it proves that the time is
  achievable. A lower bound is a claim about every input sequence, and for a whole level that
  takes reasoning about the game rather than enumeration: an invariant such as a limit on
  Mario's speed, proved to hold for every state the game can reach, bounds how soon any run can
  arrive. That is the use of the formal semantics that this project is built for.
- **Equal keys are not the only sound way to merge.** Two states can be merged when one can be
  shown never to do worse than the other, or when they differ only in state that can be shown
  not to reach the goal. Both are theorems about a game and neither exists yet.

