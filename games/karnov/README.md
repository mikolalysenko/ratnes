# Karnov (USA, NES)

The US cartridge, SHA-256 `226ab55b61cfa56beb9e707e9aeebf7f8306bcd4f5466e194240a2917bbc015e`, mapper 206. The image isn't
part of the repository.

## The question

How many frames does it take from the first frame that holds Start, on either controller, to the first one that ends
with `$10` in the byte at `$0010`? Both frames count. The game then goes on to its last text, `CONGRATULATIONS!! THE END`;
the US version has no staff credits. The buttons of both controllers may change in every cycle. The RAM is zero at
power-on, and there is no reset.

## Results

| Result | Frames | Holds for |
|---|---:|---|
| The run in [`runs/karnov-1485.rnm`](../../runs/karnov-1485.rnm) | 1,485 | a jump from stage 3 to the ending; replayed on `ratnes` and on Mesen; it works in 20 of 24 power-on phases |
| The run in `ordinary.rnm` | 4,889 | stage 9 played to its end; replayed on `ratnes`, FCEUmm and QuickNES |
| The run in `win.rnm` | 6,199 | an older one through stage 9, which `trace` follows cycle by cycle; replayed on the same three |
| Lower bound, `prefix` | 222 | every input, on each of the nine stages that the title screen can select |
| Lower bound, `route` | 3,639 | only the ordinary way through stage 9, under the premises below |

With both controllers the title screen selects a stage: stage 3 for the first run, stage 9 for the other two. The fastest
run is not known to be the best one. Between 222 and 1,485 frames everything is open.

**Nothing here is proved.** Both bounds come from tested tools in Python and C, and the runs are replays.

### What `prefix` covers

`rules.py` cuts the game's frame at its two waits: for the interrupt, and for sprite zero. An interrupt can come at each of
them, and both ways are followed. Anywhere else it would come too early for the frame's work, as it does in the run of 1,485
frames. The rules show that this can't happen within the 222 frames, and refuse a state in which it could. They round every
time so that a bound can only get lower. They check the code of each waiting loop that they stand for. Two routines are
looked at alone (`calls.py`): the display queue is summed up over all that it can hold, and the states of the sound driver
are kept apart one by one. An ending that came within 222 frames would show as a write of `$10` or more to `$0010`, by any
path; there is none.

### What `route` takes for granted

- Play begins at the position (0, 12), and the position changes at most once a frame and never wraps around.
- The boss is set up by the ordinary routine, and its handler runs at most once a frame.
- The interrupt handler and the rest of the game leave the bytes in `block.KEPT` alone.
- The routines in `Block.assumed` return, and do so too.
- 209 frames pass before play starts, which `prefix` shows.

So 3,639 is no bound for all inputs, and the run of 1,485 frames shows it: that one never enters stage 9. The check `trace`
tests the premises, but only on `win.rnm`: position, boss, writers and times, in every cycle.

## The ways to the ending

`$C1C7` sets the mode. The ordinary route calls it with `$10` at `$ACAF`, in bank C, once `$06CF` is `$8F` and the timer
has run out; a call with `$11` at `$DF3A` leads to the last text. The program has 22 calls of `$C1C7`. That count says
nothing about stores through a pointer, about code that runs in the wrong place, or about a wrong return address.

The run of 1,485 frames uses none of them. An interrupt comes in the middle of the table jump at `$C835`, the handler leaves
another bank at `$A000`, and the program goes on in the sprite table, where the bytes of two shots and of one of
the creatures store `$10` in `$0010`. [docs/second-game.md](../../docs/second-game.md#karnov-a-jump-to-the-ending)
has it instruction by instruction. What it takes:

- the first frame of an upward scroll in stage 3, started by the second touch of a creature;
- 29,779 to 29,786 cycles from one interrupt to the jump at `$C835` in all endings found so far;
- three shots in the air. Each makes the frame longer, by about 50 to 90 cycles in the ways that were looked at. With
  fewer of them the program is past the table jump when the next interrupt comes;
- sprites whose bytes make the right instructions. How often random arrangements of the shots set the mode differs a lot from
  one place to another: about 1 in 80,000 in the first run that we found, and 1 in 80 in a later one;
- for the last few cycles, the buttons themselves: the routine that reads them takes a little longer for some than for others.

So the power-on phase matters. Of the 24 ways for the clocks to stand, 20 reach the ending with this movie: all but the four with
`get-first` 1 and `dot-offset` 0. The check `phases` tries them all.

The second of the two creatures comes when the player uses an item with Select, from a certain place in the stage on.
Which item is offered changes every 64 frames of play, and two of the ten in the cycle bring the creature. The run uses the
window from 889 to 953 frames of play; the older runs only had the next one, from 1,081 on.

A second jump of this kind, into the table of the first creature, would be faster. It works in a simulator with the creature
put in place by hand, but we have no inputs for it. [RESULTS.md](RESULTS.md#a-second-jump-not-finished) says how far that got.

## The files

| File | Contents |
|---|---|
| `checks.py` | The table of checks |
| `rules.py`, `calls.py` | The frame loop, the display queue and the sound driver |
| `prefix.py` | The bound for all inputs: power-on, title screen, start of play |
| `block.py`, `boss.py`, `route.py` | The route through stage 9, piece by piece |
| `movie.py`, `movie.rt`, `openings.rt` | Checks on the console code of `ratnes` |
| `ordinary.rnm`, `win.rnm` | The two runs through stage 9 |
| [`RESULTS.md`](RESULTS.md) | What was run, with its output |

```sh
python3 -m tools.kit check games/karnov 'Karnov (USA).zip'             # the route, some seconds
python3 -m tools.kit check games/karnov 'Karnov (USA).zip' prefix      # some minutes
tools/builder.sh run python3 -B -m tools.kit check games/karnov '/games/nes-zips/Karnov (USA).zip' --all
```
