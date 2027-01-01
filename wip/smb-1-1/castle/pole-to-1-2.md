# From the flagpole of 1-1 to control in 1-2: at least 900 frames

Checked on 30 December 2026 by the proved `liftcheck` of hosted run
[`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736)
(SHA-256 `5356febc3f44…`).

This is a section on its own, for three touches of the pole. The bound for the whole game,
[2,239 frames](../../../docs/optimality.md#the-2239-frame-check), has the same way for every touch
that the sections before it allow, with the clock and, for most of them, the flag on the castle. There
this part counts 1,017 frames, because on the cheapest way that the books can’t rule out yet the clock still has
366 units at the touch.

## What is proved

Take the game exactly as it stands in the frame in which Mario has just touched the flagpole, in
one of the three states listed below. Whatever is pressed on both controllers from then on:

- the game does not reach its ending within the next 899 frames;
- it takes at least 900 frames until the player controls Mario in 1-2.

| Start | Touch of the pole | Control in 1-2 | Frames between |
|---|---:|---:|---:|
| Our run of 3,416 frames | 1,408 | 2,595 | 1,187 |
| Elián's run of 3,389 frames | 1,406 | 2,595 | 1,189 |
| A made-up state: the pole is touched while the game still draws the screen before the castle | – | – | – |

Frames are updates of the game here, about 60 a second, counted from power-on, the first one is
number 0. Both runs reach 1-2 in the same frame, because the game moves on only at certain
moments. The clock shows 367 at the touch in both runs, and 370 in the made-up state.

## The exact statement

- **Start.** All 2,048 bytes of memory as they are after that frame. The processor waits for the
  next picture.
- **Claim.** For every sequence of inputs on both controllers, no frame among the next 899 shows
  the ending of the game (`$075F = 07` with `$0770 = 02`).
- **The way out.** The proof is a list of situations and of every step from one to the next. It
  has a single exit: Mario stands in 1-2 and obeys the controller. The list promises nothing for
  what follows, so the checker accepts it only if every way to that exit takes at least 900
  frames.

The same files with a claim of 901 frames were refused. So 900 is what this proof carries, and not
what the game needs.

## Where the 900 come from

| Part | Proved | In our run |
|---|---:|---:|
| Down the pole, to the castle door, the flag on the castle, the wait after it | 5 | 279 |
| The clock counts down to zero, one unit a frame | 367 | 368 |
| From the request for 1-2 to control: dark screens, loading, the walk into the pipe | 528 | 540 |
| Together | 900 | 1,187 |

The first line is where the proof is still far from the game. The next versions work on it.

## How it was checked

The proof is ten files of contracts, joined end to end. Together they hold 33,057 contracts (one
contract: a routine of the game, for one kind of situation in which it is called) and 3,208,733
rows (one row: everything that is known at one instruction). From each row the checker follows the
instruction for all values that the row allows, and refuses the file if the result isn't covered by
a next row. It took 188 seconds for the three starts together.

To see that the checker looks at what matters, false versions were sent as well. All 37 were refused,
each at the place that had been made false:

| Kind of false version | How many |
|---|---:|
| One frame more than the files carry | 1 |
| A fact or a price at the border between two files that the file before it doesn't give | 18 |
| One false fact in the middle of a file | 7 |
| One changed instruction of the game, once for each file | 10 |
| One of the ten files left out | 1 |

## What is not covered

- **Other touches of the pole.** The checker has confirmed the three starts above and no others. The
  files are written for many more: other heights, other enemies in other places, every stage of
  the drawing that belongs to this place, any clock, as long as there is solid ground below
  Mario. For each of them they should carry "clock + 533 frames". That is a calculation and not yet an
  answer of the checker.
- **Touches without ground below.** There Mario could fall out of the picture and lose a life. A
  second form of the files allows this, but gives no useful number for this section alone.
- **"Nowhere earlier."** The checker says that the exit isn't reached in fewer than 900 frames. That
  no other row of the files shows Mario under control in 1-2 was found by a search through all
  rows, and not by the checker.
- **What comes before.** This page says nothing about how early the pole can be touched.
- **Other versions of the game.** The proof is for one program only (SHA-256 of its 32 KB of
  code: `5374abb64cfb9b5d961856c60166cedc55859164cf2b8867730e144fa2bdd594`).

## Words

- **Row**: a set of states at one instruction, given by the values that each byte may have, by links
  between two bytes, and by upper limits for sums.
- **Price**: a number that belongs to a state. It may rise by at most one unit of time a frame. If
  the price has to rise by 900 units between start and exit, 900 frames must pass.
- **Exit**: a state in which the list ends.

The format is described in [docs/semantics-lift.md](../../../docs/semantics-lift.md#gates).
