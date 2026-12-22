# Timing Runs Between Events

`ratnes run` can mark named events during a run and report the exact elapsed
frames, master clocks, and rational time between any two of them.
[speedrun.md](speedrun.md) describes a tool that judges whole runs with it.

## Command

```sh
ratnes run ROM --movie FILE --split NAME=EVENT [--split NAME=EVENT ...] \
    [--interval A..B ...] [--splits FILE ...] [--time]
```

`--split`, `--interval`, and `--splits` are all repeatable and may be mixed
freely; an interval defined in one source may reference splits defined in
another. Split names must be non-empty, unique across all sources, and must not
contain whitespace, `=`, or `..`. Every name referenced by `--interval` (or an
interval line in a splits file) must be defined by some split. None of these
flags may be used with `--blargg`.

### Splits file (`--splits FILE`)

A splits file is UTF-8 text containing one split or interval per line in the
same syntax as the command-line options:

- Leading and trailing ASCII spaces and tabs (and trailing `\r` in CRLF lines)
  are ignored.
- Blank lines are skipped.
- Lines starting with `#` (after trimming leading whitespace) are comments, as
  is an inline comment starting with `#` preceded by a space or tab.
- A non-empty line containing `=` is parsed as a split (`NAME=EVENT`).
- A non-empty line containing `..` (and no `=`) is parsed as an interval
  (`A..B`).
- Any other non-empty line is a parse error reporting `FILE:LINE`.

```text
# Timing splits and intervals
start=press-any:T          # first Start press on either controller
boss=pc=C200               # first frame fetching $C200
last=last-input            # last frame where effective input changed
end=ram:eq:0001:01,ge:0002:03

start..boss
start..last
start..end
```

## Events

An `EVENT` has one of five forms. All except `last-input` accept an optional `@N`.

- **`press:BUTTONS`** — the frame whose controller-1 input holds every listed
  button simultaneously. `BUTTONS` is a non-empty string of characters from
  `RLDUTSBA` (Right, Left, Down, Up, Start, Select, B, A), the same letters
  used by `ratnes search --buttons`. For example, `press:T` matches any frame
  holding Start, and `press:RA` matches any frame holding both Right and A.
  When cycle-stamped events (`e` lines) modify input during a frame, the frame
  matches if controller-1 input holds all listed buttons simultaneously on **at
  least one executed cycle** of that frame. A one-cycle pulse counts even
  when the program never reads the controller.
  Events overwritten at the same cycle before that cycle executes do not count.
  Rising-edge detection (`@N`) still operates per frame: frame `k` is a rising
  edge when it matches and frame `k - 1` did not (starting from false before
  frame `0`), and the split's instant remains the start of frame `k` (`at=start`,
  frame boundary `k`, `start_master`).
- **`press-any:BUTTONS`** uses the same rule on either controller. One
  controller must hold the entire combination on a single executed cycle.
  Right on controller 1 and A on controller 2 do not satisfy `press-any:RA`.
  Alternating Start from controller 2 to controller 1 on consecutive frames
  produces one rising edge. Use `--split start=press-any:T` for the
  [optimality statement's clock](optimality.md). The controller 1 split
  `press:T` is useful for checking a particular movie.
- **`ram:COND[,COND...]`** — the frame at whose end every listed condition on
  console RAM (`$0000`–`$07FF`) holds. Each `COND` uses the exact syntax of
  `ratnes search --goal`: `OP:ADDR[+ADDR...]:VALUE`, where `OP` is one of
  `eq`, `ne`, `ge`, `le`, `ADDR` is 1–8 hexadecimal addresses joined by `+`
  (combined MSB first), and `VALUE` is an unsigned hexadecimal integer. RAM is
  read directly with no bus side effects.
- **`pc=HEX`** — the frame in which the CPU fetches an instruction opcode at the
  16-bit hexadecimal address `HEX` (`0000`–`FFFF`, case-insensitive). Fetches
  are observed on `cpu.sync()` (matching `--trace`, so a DMA-held fetch is
  counted once on the cycle it is first attempted, and after any `--pc` entry
  override).
- **`last-input`** — the last completed frame in which the effective input
  (controller 1/2 buttons, reset line, or a power cycle flag) changed from the
  previous executed cycle. Starting from empty input (`pads = [0, 0]`,
  `reset = false`) before frame `0`:
  - A frame with a button held on frame `0` counts as a change on frame `0`.
  - Holding a constant input across consecutive frames does not count again;
    releasing a button back to empty **does** count as a change.
  - A cycle-stamped event (`e` line) overwritten at the same cycle before that
    cycle executes does not count.
  - If the input never changes during the run (an all-blank movie with no reset
    or power cycle), the split does not occur and `ratnes` reports it as
    missing.
  - `last-input` does not accept `@N`.
- **`@N`** (optional, default `1`, must be `>= 1`) — selects the `N`-th rising
  edge: the `N`-th executed frame where the event evaluates to true after
  having been false. State starts as false before frame `0`, so an event that
  already holds on frame `0` counts as rising edge `@1`. For `ram:` with
  multiple comma-separated conditions, edge detection applies to their
  conjunction (all conditions holding together).

## Definition of an Interval

In `ratnes` (see [design.md](design.md) and [movie-format.md](movie-format.md)),
frame `k` runs from frame boundary `k` (power-on for `k = 0`, otherwise the
start of vertical blank `k`) to frame boundary `k + 1` (the start of vertical
blank `k + 1`). A frame-only movie holds one input through the frame.
Cycle events can change that input. A button split counts a matching cycle
even on a frame when the game never reads the controller.

Accordingly, each event kind attaches to one end of the frame in which it
occurs:

- Both **`press:`** and **`press-any:`** mark the **start** of frame `k`
  (`at=start`, frame boundary `k`, `start_master`). This charges the
  whole frame even if the first matching cycle occurs late in the frame.
- A **`ram:`**, **`pc=`**, or **`last-input`** event has its instant at the
  **end** of frame `k` (`at=end`, frame boundary `k + 1`, `end_master`). RAM
  is inspected once per completed frame, and `pc=` / `last-input` are finalized
  at the end of the completed frame, so boundary `k + 1` is the earliest
  instant the event is complete.

An interval `A..B` measures from split `A`'s instant to split `B`'s instant:

```text
frames = end_boundary - start_boundary
master = end_master   - start_master
```

where either kind of button split on frame `k` has boundary `k` and master count
`start_master`, and a `ram:`, `pc=`, or `last-input` split on frame `k` has
boundary `k + 1` and master count `end_master`. Thus:

- `press:` on frame `a` to `ram:` on frame `b` covers `(b + 1) - a` complete
  frames (frames `a` through `b` inclusive). For example, `press:T` on frame
  `10` to `ram:...` on frame `10` is `1` frame.
- `ram:` on frame `a` to `ram:` on frame `b` covers `(b + 1) - (a + 1) = b - a`
  complete frames.
- `press:` on frame `a` to `press:` on frame `b` covers `b - a` complete
  frames.

Elapsed time is computed from `master` using exact rational arithmetic with the
region's crystal frequency (`crates/movie/src/time.rt`), formatted as
`h:mm:ss.mmm` (truncated, never rounded) alongside `seconds + rem_num/rem_den s`.

Master clock counts accumulate across any mid-movie power cycle from initial
power-on (`state.total_master`).

## Lag Frames

A lag frame is a completed frame in which neither controller port (`$4016` or
`$4017`) was read, tracked directly from `nes.ports.polled`
([Standard controller](https://www.nesdev.org/wiki/Standard_controller)).
Writing the strobe latch (`$4016`) without reading either port still counts as
a lag frame.

- `--time` reports the total lag-frame count for the run as `lag: <N>`.
- Each interval also reports the number of lag frames within its half-open
  frame-boundary span (`end_lag - start_lag`), so lag counts are additive
  across contiguous intervals (`lag(A..B) + lag(B..C) == lag(A..C)`) and match
  the same frame inclusion rule as `frames`.

## Output Format and Errors

When all splits occur, `ratnes` prints one line per split (in the order given),
followed by each interval and its lag count (in the order given):

```text
split <NAME> at=<start|end> frame=<F> start_master=<MS> end_master=<ME> master=<M> time=<H:MM:SS.mmm> exact=<S> + <N>/<D> s
interval <A>..<B> from=<A>:<start|end>@<F_A> to=<B>:<start|end>@<F_B> frames=<DF> master=<DM> time=<H:MM:SS.mmm> exact=<S> + <N>/<D> s
interval-lag interval=<A>..<B> lag=<DL>
```

The per-interval lag count is emitted on its own `interval-lag` line immediately
following each `interval` line (keyed by `interval=<A>..<B>`) so the existing
`interval` line format and `toks[1]` keys remain unchanged for callers that
parse them.

- `frame` is the 0-based frame index.
- `start_master` and `end_master` are the total master clock counts at the
  start and end of that frame.
- `master`, `time`, and `exact` on a `split` line refer to the split's event
  instant (`start_master` for `at=start`, `end_master` for `at=end`) since
  power-on.
- `frames`, `master`, `time`, and `exact` on an `interval` line refer to the
  span from split `A`'s instant to split `B`'s instant; `lag` on the following
  `interval-lag` line counts lag frames across that same span.

If any split does not occur before the run ends (or if a button split starts
on a frame cut short by `--cycles`), `ratnes` prints nothing for splits/intervals
on stdout, reports every missing split on stderr
(`ratnes: split '<NAME>' did not occur during the run`), and exits with a
non-zero status. If an interval's end precedes its start, `ratnes` reports
`ratnes: interval '<A>..<B>' ends before it starts` on stderr and exits with a
non-zero status.

## Super Mario Bros. (`smb-warps-happylee.fm2`)

> **Caveat:** The numbers below are `ratnes`'s replay of TASVideos publication
> 1715 (`smb-warps-happylee.fm2`), a movie originally recorded on another
> emulator (FCEUX, with its initial two dead frames removed on import as
> described in [movie-format.md](movie-format.md)). They measure this movie on
> this project's clock, not a run created on `ratnes` or verified against real
> console hardware.

Reproduced by `RATNES_TIMEOUT=2400 tools/builder.sh games TESTFLAGS='-k Timing'`
([tests/games_timing.py](../tests/games_timing.py)) for controller 1.
The [search regression](../tests/games_search.py) measures both
`press:T` and `press-any:T` over the first 195 frames and requires
identical first splits at frame 40 on this movie.

### Level-entry detection

The four bytes used by [tests/games_timing.py](../tests/games_timing.py) are:
- World number (0-based: `00` = World 1, `03` = World 4, `07` = World 8).
- Displayed level number (0-based). The internal area index is **not** used
  because it advances a second time inside `1-2` and `4-2` (`360` frames after
  the pipe-intro overworld area) when Mario enters the underground area.
- Game mode (`01` = gameplay, `02` = victory).
- Mode task (`00` = area load/init, `03` = active gameplay).
  `00` is used rather than `03` because during the warp-pipe transitions in
  `1-2` and `4-2`, SMB updates the world and level bytes **48 frames before**
  the mode task resets to `00` to load the destination world:
  - Using active gameplay (`03`): `4-1` triggers at frame `3764` (vs. `3812`
    with `00`) and `8-1` triggers at frame `7721` (vs. `7769` with `00`).
  - For every non-warp transition (`1-2`, `4-2`, `8-2`, `8-3`, `8-4`), active
    gameplay starts exactly `164` frames after load/init (`1-1` takes `152`
    frames from frame `40` to frame `192`).

### Measured splits

| Split | Event | At | Frame | Start master | End master | Time since power-on | Exact (s) |
|---|---|---|---:|---:|---:|---|---|
| `start` | `press-any:T` | start | 40 | 14,266,068 | 14,623,440 | `0:00:00.664` | `0 + 13077229/19687500` |
| `1-1` | `ram:` world 0, level 0, mode 1, task 0 | end | 40 | 14,266,068 | 14,623,440 | `0:00:00.680` | `0 + 670241/984375` |
| `1-2` | `ram:` world 0, level 1, mode 1, task 0 | end | 1942 | 693,976,344 | 694,333,704 | `0:00:32.328` | `32 + 3236281/9843750` |
| `4-1` | `ram:` world 3, level 0, mode 1, task 0 | end | 3812 | 1,362,250,860 | 1,362,608,232 | `0:01:03.444` | `63 + 4372523/9843750` |
| `4-2` | `ram:` world 3, level 1, mode 1, task 0 | end | 6040 | 2,158,462,356 | 2,158,819,728 | `0:01:40.516` | `100 + 2542021/4921875` |
| `8-1` | `ram:` world 7, level 0, mode 1, task 0 | end | 7769 | 2,776,348,320 | 2,776,705,692 | `0:02:09.285` | `129 + 5626051/19687500` |
| `8-2` | `ram:` world 7, level 1, mode 1, task 0 | end | 10811 | 3,863,455,740 | 3,863,813,112 | `0:02:59.902` | `179 + 2961031/3281250` |
| `8-3` | `ram:` world 7, level 2, mode 1, task 0 | end | 12954 | 4,629,291,132 | 4,629,648,492 | `0:03:35.560` | `215 + 525331/937500` |
| `8-4` | `ram:` world 7, level 3, mode 1, task 0 | end | 15055 | 5,380,117,140 | 5,380,474,512 | `0:04:10.519` | `250 + 365237/703125` |
| `end` | end condition of [optimality.md](optimality.md) | end | 17865 | 6,384,315,852 | 6,384,673,224 | `0:04:57.275` | `297 + 904937/3281250` |

### Interval `start..end`

From the start of frame `40` (first press of Start) to the end of frame `17865`
(victory mode in World 8):

- **Frames:** `17826`
- **Master clocks:** `6370407156`
- **Time:** `0:04:56.611`
- **Exact:** `296 + 12039893/19687500 s`

(The full movie is `17867` frames / `0:04:57.292` from power-on.)

### Level durations and modulo 21

| Interval | Frames | `mod 21` | Master clocks | Time |
|---|---:|---:|---:|---|
| `1-1 -> 1-2` | 1902 | 12 | 679,710,264 | `0:00:31.647` |
| `1-2 -> 4-1` | 1870 | 1 | 668,274,528 | `0:00:31.115` |
| `4-1 -> 4-2` | 2228 | 2 | 796,211,496 | `0:00:37.072` |
| `4-2 -> 8-1` | 1729 | 7 | 617,885,964 | `0:00:28.769` |
| `8-1 -> 8-2` | 3042 | 18 | 1,087,107,420 | `0:00:50.616` |
| `8-2 -> 8-3` | 2143 | 1 | 765,835,380 | `0:00:35.657` |
| `8-3 -> 8-4` | 2101 | 1 | 750,826,020 | `0:00:34.959` |
| `8-4 -> end` | 2810 | 17 | 1,004,198,712 | `0:00:46.756` |

None of the level-to-level frame counts are `0 (mod 21)`. Three transitions
(`1-2 -> 4-1`, `8-2 -> 8-3`, and `8-3 -> 8-4`) are `1 (mod 21)`, while the
remaining four (`1-1 -> 1-2`, `4-1 -> 4-2`, `4-2 -> 8-1`, and `8-1 -> 8-2`)
have remainders `12`, `2`, `7`, and `18`. (`8-4 -> end` is triggered by touching
the axe rather than the level-change timer.)
