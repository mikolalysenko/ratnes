# Judging Speedruns

`tools/speedrun` replays input movies with the `ratnes` executable and says whether a run does
what its category asks, how long it took, and what is pressed in it. It has four commands:

```sh
python3 tools/speedrun verify ROM MOVIE --category FILE [--claim TIME] [--tolerance FRAMES]
                              [--receipt FILE | --check-receipt FILE]
python3 tools/speedrun phases ROM MOVIE --category FILE [--jobs N] [--all]
python3 tools/speedrun compare ROM MOVIE MOVIE... --category FILE
python3 tools/speedrun inputs MOVIE [--category FILE]
```

It needs Python 3.9 or later and nothing outside the standard library. The executable comes from
`--ratnes PATH` or from the environment variable `RATNES`. Each command takes `--json`, and
`--timeout SECONDS`, after which a single replay is given up (3600 by default). Movies are `.rnm`
or `.fm2` files; `tools/movie/bk2_to_rnm.py` converts `.bk2` ([movie-format.md](movie-format.md)).

## Category files

A category is a JSON file. This one is for a game that does not exist:

```json
{
  "name": "Example Quest, any%",
  "region": "ntsc",
  "rom-sha256": ["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"],
  "splits": {
    "start": "press-any:T",
    "castle": "ram:eq:0123:04",
    "end": "ram:eq:0123:08,ge:0124:01"
  },
  "interval": "start..end",
  "input-rules": {
    "opposite-directions": false,
    "controller-2": false,
    "reset": false,
    "input-inside-frame": false,
    "max-presses-per-second": {"A": 15, "B": 15}
  }
}
```

| Key | Meaning |
|---|---|
| `name` | Any text |
| `region` | `ntsc`, `pal` or `dendy`. A movie for a console of another region is rejected |
| `rom-sha256` | Optional. The SHA-256 of each ROM file that is accepted, header included. Without it any ROM is, and the verdict has a note that says so |
| `splits` | Names, each with an event as in [timing.md](timing.md#events) |
| `interval` | The two splits between which the run is timed. [timing.md](timing.md#definition-of-an-interval) defines the instants |
| `input-rules` | Optional, and so is each rule in it. A rule that is left out is not checked |

An unknown key is an error, and so is a key that is there twice.

An event counts the first time it happens, also if that is before the run starts, for instance in
a title screen's demo. Write `@2` for the second time, or ask for more in the condition.

The input rules are about the whole movie, also before the start and after the end of the interval:

- `opposite-directions`: `false` forbids Left with Right, and Up with Down, on one controller.
- `controller-2`: `false` forbids any button on controller 2.
- `reset`: `false` forbids resets and power cycles. A power cycle on frame 0 is the power-on itself.
- `input-inside-frame`: `false` forbids a change of input after a frame has begun, which only `e`
  lines can make. One that restates the input is not a change.
- `max-presses-per-second`: for each button (letters as in the movie format, `T` is Start and `S`
  Select), how often it may go down within one second on one controller. A second is 60 consecutive
  frames, or 50 on PAL and Dendy: the most that fit in one.

## `verify`

`verify` replays the movie and prints `VERIFIED`, `REJECTED` or `INCONCLUSIVE`, and every reason.
The exit code is 0, 1 or 2. These are the checks:

| Check | Passes if |
|---|---|
| `rom` | The category accepts the ROM |
| `region` | The movie is for the category's region |
| `movie` | `ratnes` finds that the movie belongs to the ROM: the hashes in the movie, if it has any, are the ROM's, and the ROM's header does not state another region. `--force` is never used |
| `events` | Both ends of the interval happen |
| `order` | The end comes after the start. The same instant is not after |
| `claim` | The claimed time is within the tolerance, if there is a claim |
| `input-rules` | No input rule is broken, if there are any |

`REJECTED` means that a check failed. `INCONCLUSIVE` means that none failed and that at least one
could not be made: the movie uses something that `ratnes` does not replay, the cartridge board is
not supported, the executable crashed, ran out of time, or printed something that this tool does
not know or that does not add up. If one check fails and another can't be made, the run is
`REJECTED`, and both are listed. A bad argument or category file gives exit code 2 and no verdict.

A claim is `m:ss.mmm` (or `h:mm:ss.mmm`), seconds, or a number of frames as in `1234f`. The
tolerance is in frames and is 1 unless `--tolerance` says otherwise. Times are compared to the
millisecond, since a written time is cut or rounded there: a claim passes if it is off by less than
the tolerance plus a millisecond. A claim with fewer digits gets no more room, so write all three.

A split that is not an end of the interval and does not happen is a note, not a failure.

### Receipts

`--receipt FILE` writes what was judged and what came out as JSON, whatever the verdict. `--json`
prints the same. It has:

- the SHA-256 of the ROM, the movie, the category file and the executable, and the version that
  the executable prints
- the region and the whole power-on state of the movie
- the claim and the tolerance
- for each split its frame and its master clocks, and for the interval its frames, lag frames and
  master clocks; exact seconds are a numerator and a denominator
- the length of the whole replay, and the SHA-256 of the machine's state at its end
  ([savestate-format.md](savestate-format.md))
- the verdict, the reasons, the notes, the result of each check and each broken input rule

It has no file names, dates or names of people or machines. The name of the category is in it as
the category file gives it.

`--check-receipt FILE` takes the claim and the tolerance from a receipt, judges the run again and
compares every value. The exit code is 1 if anything differs. If all is the same it is that of the
verdict, so 0 still means `VERIFIED`. If the new replay is `INCONCLUSIVE` it is 2.
Another build of `ratnes` has another hash, and so doesn't match; the output says so if that is
the only difference. Read the claim and the tolerance in a receipt that somebody gives you: a
receipt for a tolerance of 1000 frames is a true receipt.

## `phases`

Two consoles do not power on in the same state ([nondeterminism.md](nondeterminism.md)), and a
movie names one. `phases` replays it in others and says in which of them the goal is still reached,
and in what time. It tries

- each clock phase, with the RAM that the movie names: every value of `power-on.alignment`,
  `power-on.dot-offset` and `power-on.get-first` that differs, which makes 24 on NTSC, 40 on PAL
  and 30 on Dendy
- the RAM fills `fill:00`, `fill:ff` and `stripes`, in the movie's own clock phase, or in each of
  them with `--all`

`--jobs N` runs N replays at a time. The exit code is 0 if the goal is reached in every state, 1 if
not, and 2 if any replay could not be judged.

This is an estimate of whether a run would work on a console, not a proof. RAM can hold anything at
power-on, and three fills are three examples. The other parameters in nondeterminism.md keep the
movie's values. How likely each state is on a real console is not known here, so
"20 of 26" is not a probability. The movie gives its input by frames or, in `e` lines, by CPU
cycles, and keeps to them in every state; a device that plays input back to a console each time the
game reads the controllers does something else.

Like `compare`, `phases` does not apply the category's list of ROMs or its input rules.

## `compare`

`compare` prints when each split happened in each movie, counted from the start of the interval,
and the difference to the first movie. Then it names the first frame whose input differs from the
first movie's. The exit code is 2 if a movie could not be replayed, and 0 otherwise. It does not
apply the category's list of ROMs or its input rules.

## `inputs`

`inputs` lists how often each button goes down and the most presses within one second, opposite
directions, use of controller 2, resets, changes inside a frame, and the last frame on which the
input changes. With a category it also lists what breaks its input rules, and then the exit code is
1 if anything does. The movie is not replayed. If it has `e` lines, only a replay would show in
which frame each falls: their frames are estimates here, and the output says so. `verify` has them
exactly.

## What a verdict means

`VERIFIED` is a statement about a computation: this executable, given this ROM, this movie and the
power-on state that the movie names, reaches the category's events in this time and with input
that keeps its rules. Anyone with the same files can repeat it.

It does not say any of these:

- **That a person played the run.** A movie is a list of buttons. One recorded from a controller,
  one made frame by frame with an editor, and one found by a search look the same. The input rules
  can catch input that a standard controller hardly allows, and nothing more.
- **That the run works on a console.** `ratnes` is an emulator. Its known differences and the
  behaviour that no test checks are marked `UNPINNED` in the source and in
  [nondeterminism.md](nondeterminism.md), and a run may depend on one of them. A console also powers
  on in a state of its own; `phases` looks at some of those.
- **That the category is right.** The tool checks the events in the file. If the end condition also
  holds somewhere else in the game, a run that gets there is verified.
- **That the ROM is a good copy**, or which game it is, beyond its hash.
- **That the executable is a good one.** The tool believes what the executable prints, after
  checking that it adds up. The hash in the receipt says which one it was. Build it yourself if that
  matters, and see [proving.md](proving.md) for what the proofs of a checked build cover.

The verdict is for the console of [nondeterminism.md](nondeterminism.md#modeled-console-revision)
and the movie's header. The options of `ratnes run` that change the rest can't be given: the board
revision, the PPU's warm-up, the reset wiring, save RAM, the Arkanoid controller, a disk system's
BIOS and a Vs. System's panel. A run from a saved game is therefore replayed without the save, and
most likely rejected. A run of a disk game is `INCONCLUSIVE`.
