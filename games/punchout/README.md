# Mike Tyson's Punch-Out!! (Japan, USA) (Rev 1)

The US and Japanese cartridge, second edition, SHA-256 `e1e7ea03309e370240e90ad80815b484e1c537107d8620e2479f8169cf237c8f`,
mapper 9 (MMC2). The image isn't part of the repository.

## The questions

How many frames does it take from power-on

1. to the staff credits, by any way there is?
2. to a win over Mike Tyson, and to `THE END` behind it?

Frames are counted from 0, as `ratnes` does: frame 0 runs from power-on to the first vertical blank. The buttons of both
controllers may change in every cycle. The RAM is zero at power-on, and there is no reset.

## Results

| Result | Frame | Holds for |
|---|---:|---|
| The credits in [`runs/punchout-926.rnm`](../../runs/punchout-926.rnm) | 926 | all 24 ways for the clocks to stand at power-on, on `ratnes`; and on Mesen 2.1.1 |
| Lower bound for the credits | 926 | every input, under the premises below |
| The win in [`runs/punchout-5856.rnm`](../../runs/punchout-5856.rnm) | 5,856 | the same 24 ways, and Mesen |
| `THE END` in the same run | 9,779 | the same |
| Lower bound for the win | none proved yet; 5,856 by computation | three knockdowns in round 1, see below |

### The credits

The password screen has a code for the staff credits: a password and then A, B and Select together. The run enters it as
soon as the screen takes buttons, one step of a digit every four frames. The last buttons go down in frame 695. In frame
926 the program asks for the text of the credits: `$04B0` is `$F6` at the end of that frame.

**No input gets there sooner.** At the end of no frame before 926 does `$04B0` hold `$F6`, whatever is pressed and however
the clocks stand at power-on. So the run is as fast as can be, by any glitch too.

This comes from a table of 3,867,592 places in the program, with what is known of the registers, the RAM and the time at
each of them. `liftcheck places` goes through it: power-on lies in the first place, and every way on from a place, with
any buttons and with an NMI wherever one can come, leads to another place of the table or past the 926 frames. That the
checker only accepts what is true of the console is proved, in
[`crates/lift/proofs/WalkBounded.antt`](../../crates/lift/proofs/WalkBounded.antt) (`accepted-from-mmc2-file`). The
executable that the hosted job built from the proved source (run 53075972876, commit `9dab01af`) accepted the whole table
in 111 seconds.

What it takes for granted:

- the NTSC console as `ratnes` models it, with the RAM zero at power-on and without a reset;
- the flag of the vertical blank down at power-on, as in `ratnes`. On a console it is
  [often set](https://www.nesdev.org/wiki/PPU_power_up_state), and then everything, the run too, may come a frame earlier;
- the value of `$04B0` at the ends of the frames, which is where the program leaves it. The same table also holds for
  `$76`, the value that the byte takes once the request has been seen. A picture of the credits that came about without
  this byte isn't covered.

The table has 611 MB (SHA-256 `0d70488093037d527c8dc1e559d503e36ef70833acbd90b81b615043ea8c0098`) and isn't part of the
repository.

### The fight

The password 007 373 5963 leads to Tyson. He is knocked down three times in round 1, which ends the fight. What
makes the run fast:

- Of two punches into one opening, the second takes more energy if it lands in the very frame in which his stun would end.
- Up near the end of a dodge ends the dodge sooner, so the next punch does, too.
- Start and Select do nothing in the fight, but the random numbers depend on them. The run presses them to choose his
  attacks.
- The win falls on a frame that is divisible by 16, whenever the third knockdown comes before it. So the 5,856 stand for a
  whole group of knockdowns, and the next better time would be 5,840.

In frame 5,856 the program notes the win; from there on, the run only presses Start.

**Is it the fastest?** By a computation, yes, for three knockdowns in round 1. It isn't proved. The computation follows the
fight frame by frame, with any buttons and any random numbers, until no new state turns up (2.4 million states), and looks for
the shortest ways through them:

| | At the soonest, by the computation | In the run |
|---|---:|---:|
| First knockdown | 2,708 | 2,709 |
| Second knockdown | 3,942 | 3,946 |
| Third knockdown | 5,210 | 5,216 |
| Win | 5,856 | 5,856 |

For a win in 5,840, the third knockdown would have to come by frame 5,200. Every step of our runs up to the change of his
attacks at 1:30 turns up among these states, as it must. What is missing for a proof: that the bell can't come sooner than
in frame 1,603, that it doesn't help to be knocked down oneself, and a checker that is itself proved.

An earlier version of this page gave 5,872 as the least. That came from a model with openings measured by hand, each of them
a frame too long.

### Looked for and not found

A way to the credits or to the ending without the code or the fight. For the credits the proof rules it out up to frame 926.
Behind that only some things were tried: controller 2, ducking at the wrong moment, stars, and the moves in which one punch is
enough. The first of those comes at 1:30 in round 2, which is later than the win above.

## The files

| File | Contents |
|---|---|
| `checks.py` | The table of checks |
| `runs.py` | The two runs in each of the 24 ways |
| `profile.json` | The image, and the bytes that the results are about |

`python3 -m tools.kit check games/punchout punchout.nes --all` runs the checks. The slow ones need `ratnes`.
