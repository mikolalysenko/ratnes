# The route planner (`tools/route`)

`tools/route` looks for the inputs that reach a goal in a game in the fewest frames. It is a beam search over
states of the console, on all cores of a processor or on a graphics card. Every run that it writes has first been
played from power-on on the whole machine, one instruction after another.

```sh
python3 tools/route/route.py search QUESTION [-o OUT.fm2] [--gpu]
python3 tools/route/route.py improve QUESTION MOVIE [-o OUT.fm2]
```

The second makes a run shorter that you have already: [searches within a run](#searches-within-a-run).

In a [release archive](quickstart.md#translate-a-game-for-faster-search)
use `./ratnes-route` or `.\ratnes-route.exe` in place of `python3 tools/route/route.py`.
The release includes Python. From source, use Python 3.9 or newer.
Use Clang or GCC on Linux and macOS, or x64 Clang with Visual Studio C++ build
tools and the Windows SDK on Windows. `--gpu` needs a driver with OpenCL 1.2.
Use a trusted question file. A custom lift can run C code on your computer.
What it makes from a game (its translated code) stays in a private folder, `~/.cache/ratnes-route` or `$ROUTE_CACHE`.

For a game outside [the supported NTSC boards](#which-games), use
[`ratnes search`](search.md#beam-and-longer-holds) in the release archive.
It expands a beam on the full emulator for supported cartridge images, including
PAL and Dendy. It takes one or two gamepads, RAM conditions and a score made
from RAM bytes. The two tools have different input formats. There is a
[worked example](quickstart.md#search-for-a-button-press) with a generated cartridge.
The `sentar route` command fits a recording of Super Mario Bros. to a route.

The planner's machine is written in C and is not proved. [Tests](../tests/test_route.py) compare it with `ratnes`.
To be sure of a run, play it on `ratnes`: `ratnes run GAME.nes --movie OUT.fm2`.

## Find a goal

`ratnes-route probe` uses the full emulator. It works without a C compiler,
including on boards outside the translator's list. Start from a movie that
gets you past the title screen, then try the following in the release folder.

```sh
./ratnes-route probe game.nes --start-movie intro.rnm --buttons "R,L,A,RA" --hold 12
./ratnes-route probe game.nes --start-movie intro.rnm --buttons "R,L,A,RA" --hold 12 --after 5
./ratnes-route probe game.nes --start-frames 0 --buttons "T,A" --hold 4 --scan 600
```

The probe replays the intro once and saves a snapshot. From there it tries
idle and each listed move for the same number of frames. It shows only the
CPU RAM bytes that differ across these trials. The second command adds five
idle frames to each trial to help filter out copies of the current input.
The third command looks for an input response during the opening. It tries
Start and A separately at frames 0, 4, 8 and so on, through frame 600.
It stops at the first window with a RAM difference. Only idle input
advances the starting state between windows.

- Use `--start-frames N` to play the first N movie frames or wait that long
  without a movie. The default is the entire movie or 60 idle frames.
- `--scan N` allows up to N **additional** idle frames before the last
  trial. Successive starting frames are spaced by `--hold` plus `--after`.
  A game can respond and then clear the byte within one window. To inspect
  every frame, use `--hold 1 --after 0`.
- Buttons use the [full emulator's syntax](search.md). For example,
  `--buttons "R,-/R,R/R"` compares Right on either or both gamepads.
- The first 32 rows appear in order of decreasing number of distinct
  values, then by address. Use `--limit 2048` for all changes. Add `--json`
  for a column list and numeric values keyed by hexadecimal address.

A difference might reflect position, animation, a sound effect or a scratch
byte. Check the same address at several places in a movie before using it
as a score or goal. The [example](quickstart.md#search-for-a-button-press)
shows how to turn a row into a search.

## Check your game

Before a long search, try a sample from power-on and then a movie that reaches
the area you care about. For example, in an extracted release, run

```sh
./ratnes-route check game.nes
./ratnes-route check game.nes --movie start.fm2
./ratnes-route check game.nes --movie finish.fm2 --frames 600
```

With no movie, the command waits 32 frames, presses Start and tries a
repeatable mix of directions and buttons over 1,200 frames. With a movie it
uses both gamepads and the specified console phase. `--frames N` sets the
length of the sample or limits the check to the first N inputs in the movie.
The maximum is 1,048,576 frames. Allow 2 KiB of temporary disk space per
frame plus room for compilation. The temporary files are removed on exit.
Use `--ratnes PATH` to choose the reference executable when working from source.

The command compares all 2,048 bytes of CPU RAM after **every frame** with
`ratnes`. It checks the interpreter first, then compiles the code reached by
the movie and checks the translated CPU. Use `--interpret` to skip the second
pass. Both modes require a C compiler.

| Exit | Meaning | Next step |
| --- | --- | --- |
| 0 | RAM matches for this sequence | Try a search. Replay its result on `ratnes`. |
| 1 | A RAM byte differs or the planner stopped early | Check the first failing frame, numbered from zero. Use `ratnes search` for this game. |
| 2 | Unsupported board, invalid input or setup error | Read the diagnostic. Check your files and compiler or use `ratnes search`. |

On a difference, each entry gives the address, planner byte and reference
byte in hexadecimal. For example, `002A=04/05` means the planner has 4
where ratnes has 5. This check covers CPU RAM along one path. It cannot
establish correctness of other inputs, the graphics or audio, the GPU
kernel or a custom lift.

## A question

A question is a text file. This one asks for the fastest way to a pipe:

```
rom    = game.nes
start  = start.fm2                 # the inputs from power-on to where the search begins
inputs = R+B R+A+B R+A R -         # what may be pressed in a frame; "-" is nothing, R/A is pad 1 and pad 2
let x  = word(0x86, 0x6D)          # a name for later lines
score  = x * 256 + ram[0x400] + s8(ram[0x57]) * 64
goal   = x >= 430
dead   = ram[0x0E] == 11
niche  = x, ram[0x57], ram[0xCE]
quota  = 3
ignore = auto
lift   = plain
width  = 3000
```

Formulas have Python's grammar and 32-bit whole numbers. They know `ram[a]`, `wram[a]`, `word(low, high)`, `s8(v)`,
`bit(v, n)`, `min`, `max`, `abs`, `pad` and the names from `let` lines.
The low byte of `pad` holds controller 1, the next byte holds controller 2.
Within a byte A is bit 0, B is bit 1, Select is bit 2, Start is bit 3,
and Up, Down, Left and Right are bits 4 through 7. For example,
`goal = bit(pad, 9)` asks for B on controller 2. The planner checks these
conditions even on a frame when the game never samples the controllers.

| Line | Meaning |
|---|---|
| `rom`, `start`, `inputs` | The game; a movie (`.fm2`, `.rnm`, or two hexadecimal numbers a line); the inputs to try in every frame |
| `score` | The states with the highest score go on. It decides what the search finds: see below |
| `goal`, `dead` | When the search has arrived, and which states are given up |
| `stage` | A place to come by before the goal. There may be up to 30 such lines, and their order counts: see below |
| `niche`, `quota` | At most `quota` states (3) of a layer are in the same niche, as long as other niches have some. A niche is a number below 65,536, or several things with commas, which must all agree, or `auto` or `learn`: see below |
| `share` | With a niche: count its states over all layers too, and let a niche that has had this many go behind newer ones (0: off). Only 30 was measured: see below |
| `ignore` | Memory in which two states may differ and still count as the same: addresses and ranges, and `auto` |
| `lift` | `no`, `plain`, `clock`, or the name of a C file: how a frame is played, below |
| `reduce` | `no`, `safe` or `bold`: leave out calls of the game that the question doesn't need, below |
| `learn` | Movies from the same start that show more of the game, for `ignore = auto`, `reduce` and the translation |
| `width` | How many states of a layer go on (10,000) |
| `time` | Seconds. As long as they last, the planner looks for something shorter: within its best run, and with wider beams |
| `budget` | The same in million frames instead of seconds, so that every machine finds the same |
| `seed` | Another number gives other searches within a run (1) |
| `memory` | Megabytes that a search with `time` may take for its states (4,096) |
| `frames`, `more` | When to give up (1,000 inputs), and how many layers to go on after the first arrival |
| `hold` | How many frames each input is held (1) |
| `seen` | Megabytes for remembering the states of earlier layers (256) |
| `picture` | 1 if states also differ by their video memory (0) |

Those from `width` on can also be given as options, for example `--width 100000`.

### What makes a search good

**Variety matters more than width.** Many states of a layer are nearly the same: same place, same speed, and some
timer that differs. They push out the others. On a whole level of a platform game, width 1,000 with at most three states
for each place, speed and height found a run of 1,262 inputs. Without that limit the best was 1,322 inputs, and at width
3,000 still 1,315.

**`niche = auto` finds the niche.** It stops at 128 places on the way, makes one byte of memory 1 larger or smaller, plays
random inputs for 24 frames and looks whether the score comes out differently. It does so with every byte that `ignore` leaves,
except those that are the same at all these places.
Those that change the score in at least 8 % of the tries make the niche. First the places come from random inputs, then from a
narrow search. On that level it finds the place, the speed and the height, each with its fraction, and a few more, 15 bytes in all.

Inputs from the start of World 1-1 of *Super Mario Bros.* to the flagpole, with `reduce = bold`, and frames played in the last search:

| Width | No niche | `niche = auto` | Frames |
|---:|---:|---:|---:|
| 300 | 1,345 | 1,283 | 4 million |
| 500 | | 1,262 | 7 million |
| 1,000 | 1,320 | 1,262 | 14 million |
| 3,000 | 1,313 | | 43 million |
| 10,000 | 1,262 | | 138 million |

A niche of place, speed and height written by hand has the 1,262 at width 300 already.

Seven games, each from the start of a level to a place further on, with a score that is no more than the place, for the first two
with some speed. Inputs to the goal; a dash means that the search got stuck before it:

| Game | Board | No niche, width 3,000 | No niche, 100,000 | `niche = auto`, 3,000 | `niche = auto`, 100,000 |
|---|---|---:|---:|---:|---:|
| *Super Mario Bros.* | NROM | 1,322 | 1,262 | 1,262 | 1,262 |
| *Super Mario Bros. 3* | MMC3 | – | – | refused | 968 |
| *Batman* | MMC3 | – | – | 701 | 707 |
| *Mega Man 2* | MMC1 | – | – | 653 | 654 |
| *Ninja Gaiden* | MMC1 | – | – | – | 796 |
| *Castlevania* | UxROM | 650 | 650 | 650 | 650 |
| *Contra* | UxROM | 1,369 | not measured | 1,369 | not measured |

*Refused*: the planner found 1,039 inputs with `lift = plain`, but the whole machine goes another way with them. There the place jumps to
8,192 for a moment, and as the goal was only `x >= 2600`, this passed for an arrival at first. A goal should say how far is too far
as well: `goal = x >= 2600 and x < 4096`. The 968 were found and checked with that goal.

So a niche is worth more than 30 times the width where there is something in the way. A wider beam isn't always better: with a niche it
keeps other states, not only more of them. The searches at 100,000 took 1 to 5 minutes on a GeForce RTX 5090, with everything around them.

**`niche = learn` picks from what `auto` finds.** A search at width 300 or less goes first, with the bytes from random inputs as
its niche, and ends when the score hasn't risen for 200 layers. For each state it notes how far behind the best of its layer the state was, and how far
behind its best descendant is up to 32 layers later. [`learn.c`](../tools/route/learn.c) fits small regression trees to the difference
([gradient boosting](https://doi.org/10.1214/aos/1013203451)), only between states of one layer. The bytes that explain
90 % of what the trees explain make the niche, without those that the score reads, and with the score in steps of four layers'
progress. A fifth of the layers is held out, 32 layers apart from the others. If the trees explain less than 5 % there, or no byte is left, the
search goes on as with `auto`.

Inputs to the goal, and in brackets million frames of all searches of a run, the narrow one included. A dash: no goal.

| Game | `auto`, width 300 | 1,000 | 3,000 | `learn`, width 300 | 1,000 | 3,000 |
|---|---:|---:|---:|---:|---:|---:|
| *Batman* | - (5.9) | - (13.3) | 701 (17.4) | 785 (3.3) | 727 (6.8) | 725 (16.8) |
| *Mega Man 2* | - (6.1) | - (13.1) | 653 (16.6) | 658 (2.8) | 660 (6.0) | 658 (15.1) |
| *Ninja Gaiden* | - (6.3) | - (13.6) | - | - (4.9) | refused | - (33.2) |
| *Castlevania* | 650 | 650 | 650 | 650 | 650 | 650 |
| *Contra* | 1,369 | 1,369 | 1,369 | 1,369 | 1,369 | 1,369 |

*Refused*: the lift found a way that the whole machine plays otherwise. In *Super Mario Bros.* and *Super Mario Bros. 3* the trees explain nothing of what is
held out, so there `learn` is `auto`. It is for a first way with few frames; for the shortest one `auto` at width 3,000 was better in both games in
which the two differ. The limits of 5 %, 90 % and four layers were chosen on these same games, so another game may do worse.

With `budget = 12` the narrow search comes after the [searches within the run](#searches-within-a-run), if frames are left. With seeds 1, 2 and 3 `learn` came
to 671, 659 and 661 inputs in *Mega Man 2*, `auto` to 671, 693 and 661. In *Batman* it was 682, 689 and 695 against 686, 685 and 695, and in *Super Mario
Bros. 3* 812, 812 and 796 against 809, 812 and 796.

A learned score in place of the question's, and a table of the layers still to go on a known way, were tried as well. They helped in one
game and did harm in others, so they are not in the planner. To learn from the states of a beam is the idea of
[Learning Beam Search](https://www.ac.tuwien.ac.at/files/pub/huber-21.pdf). It learns a score, from small searches that begin at such states.


**`share` helps where the beam stands still.** The score alone drives all states to the same place in front of an obstacle, and
those a little behind, which could still go round it, are pushed out. `share = 30` counts how many states each niche has given to
all layers so far. A niche that has had its share goes behind those that haven't. After a while the places at the obstacle are
full, and the beam goes back and tries others. With `share`, `niche = auto` looks for another kind of niche, few and wide: the
score in steps of what a good run gains in 8 frames, and one byte that differs between states with the same score, changes by
small steps and has a wide range. In a game seen from the side that is the height.

Six searches for each game and rule, at widths 310 to 313, 1,010 and 1,011, because a single search is partly luck: how many reached the
goal, and with how many inputs. The last column is the niche of `share` without the counting. Only ways that hold on the whole
machine count.

| Game | `niche = auto` | with `share = 30` | that niche alone |
|---|---:|---:|---:|
| Ninja Gaiden | 0 | 4: 822 to 825 | 0 |
| Batman | 0 | 5: 712 to 845 | 3: 1,166 to 1,492 |
| Super Mario Bros. 3 | 0 | 4: 917 to 1,051 | 6: 1,113 to 1,218 |
| Contra | 6: 1,369 | 6: 1,363 to 1,378 | |
| Castlevania | 6: 650 | 6: 650 | |
| Super Mario Bros. | 6: 1,262 to 1,335 | 6: 1,263 to 1,317 | |
| Mega Man 2 | 0 | 0 | |

The six searches took about the same number of frames with and without it, or fewer with it; only in Super Mario Bros. 3 they took 25 million
instead of 10, since all states of the other beam were soon lost.

It doesn't always help. In Super Mario Bros. three of the six found 1,262 without it and none with it. In Mega Man 2 all states still
fall into a gap. In Super Mario Bros. 3 the present rule finds 1,220 to 1,427 in four of six with the niche of its first, narrow search, so
much of the gain there comes from the niche. The rule was worked out on these seven games, though not at these widths; others may
behave differently.

**The score has to look ahead.** Place alone rewards a jump into a wall. Place plus some frames' worth of speed is a
good beginning.

**A detour needs stages.** If the way leads through a pipe that lies behind, or up before it goes on, the score alone keeps the
beam away from it. `stage = FORMULA` lines name what has to happen on the way, one after another. A state that has passed
more of them always ranks before one that has passed fewer, and the goal only counts after the last. In formulas `stage` is
the number passed so far, so that the score can point somewhere else after each: `score = -x if stage == 0 else x`.

**Give it time.** `time = 600`, or `budget = 12` for 12 million frames, keeps the best way so far and looks for a shorter one until
the time is over or nothing was left out. It begins with a quick beam, 300 states wide, whose states keep an input for eight
frames (with `hold = N`, for eight times N). Then come [searches within the run](#searches-within-a-run), until they have found nothing for as long as they
took for the best. From then on they take turns with beams over the whole way, the first as wide as the question says and each
later one four times as wide. A beam gets as many seconds as the searches after it, or as many frames, and the first at most half of
what is left of the budget.

`ignore = auto` plays random inputs and finds the bytes in which a frame leaves something that a later frame reads. All
others can't make a difference, as far as these tries show. In one game that leaves 531 of 2,048 bytes.

**When nothing was left out.** If no layer was wider than the beam, the search says that no way with these inputs is shorter. That rests
on something it doesn't check: that two states go on alike if their memory, their banks and their place in the program are the same, whatever the
processor's registers, the sprites and the board's counter hold.

## Searches within a run

A wide beam spends as many frames where nothing can be gained as at the one place that matters.
`route.py improve QUESTION MOVIE` keeps what is good in a run and works on one place after another. The movie has to begin with the
question's start. It may come from this planner, from another program or from a person. If it doesn't reach the goal, it is
made longer first. Without `time` or `budget` it takes 600 seconds. What it finds goes to OUT, or beside the question, and never over the movie.

1. It plays the run and looks how fast the score rises over 32 frames. Where that is slower than in the fastest tenth of the run,
   something may be lost.
2. A little before such a place a short search begins, with a beam of 10 to 160 states. When the run is played, a state is kept after every
   32 inputs, so a search doesn't begin at power-on again.
3. A state is *ahead* of the run by L frames if its score is at least the highest that the run has had L frames later. Behind up to
   16 of these states, each from another niche, it plays the rest of the run: without its next L inputs, or one or two fewer, and as it is.
4. If the goal comes sooner, or at the same time with a higher score, this is the new run, once the whole machine has played it
   from power-on. If the rest doesn't fit, because a timer or an enemy is elsewhere, other searches begin where it was last ahead.

So the memory of two states is not compared: a counter of frames alone makes them different. A state is as good as
another if the score says so and the rest of the run arrives from it.

Which search will do can't be known, so much is left to chance: how far before the place it begins, its width, its niches (by a
few of the bytes that `niche = auto` finds), and for how many frames each state keeps its input, 1 to 32. More searches go where more
is lost, and fewer where many have been. Another `seed` gives others. With `budget` the result is the same on any
number of threads. They run on the processor, also with `--gpu`.

### What it brings

Seven questions, each about one level: from its start to a place in it, with `niche = auto`. The numbers are inputs to the goal,
and a dash means that it wasn't reached. A beam of width 300 plays 3 to 9 million frames together with the search before it, width 1,000
plays 7 to 18 million. The states of these beams choose an input in every frame. The last three columns are one search with
`budget = 12`, after 2, 6 and 12 million frames: the median of five seeds, and the best and the worst.

| Level | Width 300 | Width 1,000 | Best up to width 3,000 | 2 million | 6 million | 12 million |
|---|---:|---:|---:|---:|---:|---:|
| *Super Mario Bros.* | 1,324 | 1,262 | 1,262 | 1,263 | 1,263 | 1,262 (1,262 to 1,263) |
| *Super Mario Bros. 3* | 1,458 | 1,458 | 927 | 934 | 815 | 809 (796 to 813) |
| *Batman* | - | - | 701 | 707 | 699 | 691 (685 to 695) |
| *Mega Man 2* | - | - | 653 | 776 | 709 | 671 (661 to 706) |
| *Contra* | 1,369 | 1,369 | 1,369 | 1,356 | 1,356 | 1,356 |
| *Castlevania* | 650 | 650 | 650 | 650 | 650 | 650 |
| *Ninja Gaiden* | - | - | - | - | - | - (824 and 839 with two of five seeds) |

Much wider beams find a way on *Ninja Gaiden* too: [796 inputs at width 100,000](#what-makes-a-search-good), with several hundred million frames.
The best beams up to width 3,000 were 500 wide for *Super Mario Bros.* (11 million frames), 2,000 for *Super Mario Bros. 3* (18 million) and 3,000 for *Batman* and
*Mega Man 2* (17 million each).

`improve` with `budget = 4`, from runs that beams had found, with seeds 1 and 2:

| Run | Inputs | After 1 million | After 2 million | After 4 million |
|---|---:|---:|---:|---:|
| *Super Mario Bros.*, width 300 | 1,324 | 1,263, 1,264 | 1,263, 1,263 | 1,263, 1,262 |
| *Super Mario Bros.*, width 1,000 | 1,262 | 1,262, 1,262 | 1,262, 1,262 | 1,262, 1,262 |
| *Super Mario Bros. 3*, width 300 | 1,458 | 867, 1,067 | 855, 814 | 833, 814 |
| *Super Mario Bros. 3*, width 2,000 | 927 | 927, 850 | 861, 816 | 813, 802 |
| *Batman*, width 3,000 | 701 | 691, 692 | 689, 691 | 689, 690 |
| *Mega Man 2*, width 3,000 | 653 | 653, 653 | 653, 653 | 653, 653 |
| *Contra*, width 300 | 1,369 | 1,359, 1,369 | 1,356, 1,358 | 1,356, 1,358 |
| *Castlevania*, width 300 | 650 | 650, 650 | 650, 650 | 650, 650 |

What speaks against it:

- It gets stuck. On *Super Mario Bros.* it comes to 1,263 within 2 million frames, and two of five seeds stay there. In the others a
  beam over the whole way found the 1,262. A beam of width 500 alone has them after 11 million.
- On *Mega Man 2* a beam of width 3,000 found a shorter run in 17 million frames than any seed in 12 million, and `improve` makes nothing of that run.
- A run that is nowhere slower than at its best gives it no place to begin at. That is so on *Castlevania*, where `improve` ends at once.
- Much of the gain is due to states that keep their input. A beam of width 300 that chooses only in every eighth frame
  has a run of 1,288 inputs on *Super Mario Bros.* after 0.8 million frames, 748 on *Batman* after 0.3 and 650 on *Castlevania* after 0.3. Therefore a
  search with `budget` begins with it. It doesn't get much better when it is wider: at width 3,000 it has 1,288, 704 on *Batman*,
  and nothing on *Mega Man 2* and *Ninja Gaiden*. The rest comes from the searches within the run.
- A frame costs more here: such a search plays 0.1 to 0.5 million frames in a second of processor time, because states that keep their input
  have no siblings to share work with.
- Finding the bytes on which the score hangs takes 3 to 7 million frames more. A search with `niche = auto` does it once or twice, with or without
  `budget`, and `improve` once. The numbers of frames in these tables don't include them. On the Mac mini with other work it took 1 to 35
  seconds each time, and `time` does include it.
- `lift = plain` doesn't see every frame that is too long for the console. On *Super Mario Bros. 3* this makes some runs others on the whole
  machine. Then the run is used only up to there, and new ones of that kind are given up.

- Each of these searches plays the known run once more. With runs of up to 1,500 inputs that is a tenth to a fifth of all frames; with much longer ones
  it would be most of them. Such a run is better improved level by level, each with a question of its own.

With `reduce` the wide beams play the reduced program, but the searches within a run never do. A reduction is only right on the ways that it
has learned from, and it learns from its mistakes in a wide beam. A narrow search would only stop at them: with `reduce = bold` and a
run of 701 inputs on *Batman*, `improve` found nothing at first, where it finds 689 without the reduction.

The idea of making a plan better by searching around it is from [Nakhost and Müller 2010](https://cdn.aaai.org/ojs/13402/13402-40-16920-1-2-20201228.pdf),
that of windows from [Siddiqui and Haslum 2015](https://jair.org/index.php/jair/article/view/10966). Both are kinds of large neighbourhood
search ([Shaw 1998](https://doi.org/10.1007/3-540-49481-2_30)). To keep the best state of each part of the way and to go on from there is
the idea of [Go-Explore](https://arxiv.org/abs/2004.12919), and what it changes to keep an input for some frames was measured by
[Braylan and others 2015](https://cdn.aaai.org/ocs/ws/ws0098/10156-45978-1-PB.pdf).

## Lifts: less work for a frame

The whole machine plays every cycle of processor, picture and sound. Most questions don't need that.

**`lift = plain`** plays only the program: from the interrupt of the vertical blank until the program waits for the next
one. There is no clock, no picture and no sound. A hit of sprite 0 comes when the program waits for it. Cycles are still
counted, and a frame whose work would not fit into a frame is given up. The planner first plays 16 random runs of 240 frames
on both machines, prints how many frames have the same memory, and stops if most of them differ.

**With a clock.** In some games the memory depends on the time to the cycle. One draws random numbers in a loop that runs until the
interrupt; another plays samples, whose DMA disturbs the reading of the pads. If a byte differs in the first comparison, `lift = plain`
makes a second one with the console's clock, and keeps the clock if that fits better. It then prints "lift with a clock".
The cycles, the vertical blank, the interrupts and the sample channel are those of the whole machine; only the picture is
left out. `lift = clock` always takes the clock. A frame may then take longer than a frame, as on the console. Without the clock
such frames are given up, and random runs may not show that there are any: the search says at its end how many it dropped.

- Sprite 0 is taken to be hit always at the same distance from its corner, where the whole machine saw it last on the way
  to the start. That is right for a status bar that stands still. If the start has no hit yet, there never is one.
- There is no clock for the MMC3, whose counter follows the picture.
- With `reduce` only calls are left out, no single instructions, because every one takes time.
- `niche = auto` may choose other bytes than with `lift = no`: it tries states that the game never makes.

What a frame costs, in thousands of processor cycles, on one thread of a Mac mini, in the first 100 or 120 layers at width 300:

| Game | `lift = no` | Without the clock | With the clock |
|---|---:|---:|---:|
| adds up a number while it waits | 19.1 | impossible | 14.2 |
| the same, and counts while it waits for sprite 0 | 8.5 | impossible | 7.0 |
| plays samples | 42.6 | 5.8, but wrong pads in some frames | 33.1 |
| has work that is longer than a frame | 21.2 | 11.6, but gives such frames up | 14.4 |

So the clock saves a sixth to a third of the work, but costs much more than a lift without it. In whole searches at width 300,
with 1,368, 649, 1,500 and 1,500 layers, every layer had the same number of states, of equal children and the same best score as
with `lift = no`.

**`reduce`** leaves out parts of the game. First come calls: those for sound, for drawing, for enemies far away. It replaces one call after
another by nothing and plays some runs again. With `safe` all memory that isn't ignored has to stay the same, with `bold`
only the score, the goal, `dead` and the niche. It learns from

1. random runs;
2. a narrow search on the whole program, which goes first and shows what matters later in the level;
3. its own mistakes, as described next.

The reduced program only ranks the children of a state. Those that are chosen are played by the whole program, from a state
that the whole program has made. So a mistake can't grow from frame to frame, and a state whose work doesn't fit into a frame is
given up. If a child comes out differently than the reduced program said, the whole program is right, and another child
takes a place that became free. If more than about 1 in 256 come out differently, the search stops, the reduction learns from
them, and the search begins again.

The reduced program can also hang where the whole one goes on, because it waits for something that was left out. Then its children
would all be lost, and with them perhaps the fastest way. So when children fail, the whole program plays up to 64 of them. If
one goes on there, the reduction learns from it in the same way. Children that fail in small numbers are looked at again
after 16 layers at the earliest.

With `lift = plain` and `bold`, single instructions go as well. The recorded runs are followed backwards from the bytes that
the question looks at: an instruction stays if one that stays needs its result, or if it decides whether one that stays is
run. The rest is left out and the shorter program tried in the same way. In World 1-1 of *Super Mario Bros.*, on the
way to the first pipe, that leaves 1,405 of 3,874 instructions a frame, where leaving out calls alone leaves 1,979. This is
known as program slicing ([Weiser 1984](https://doi.org/10.1109/TSE.1984.5010248), [Korel and Laski 1988](https://doi.org/10.1016/0020-0190(88)90054-3)).

All of that is a test and no proof. A run is always right, since the whole program has made it. But a reduced program can rank a
child too low and so hide a faster way that nothing in these runs hints at.

We also tried a still shorter program that only has to be right for one input from a right state, and may be wrong in one case of
a hundred. It isn't in the planner. Where it was much shorter it had left out memory that changes in every frame whatever the
input is, so that children of two states looked equal, and a search missed a goal. With that put right it gained little.

**A lift of your own.** If you know a game well, write its frame yourself: `lift = step.h` names a C file with this function.

```c
/* one frame: the routine that moves the player, and the frame counter */
FN u32 lift_step(Ctx *c) {
    c->s->ram[0x04] = c->pad[0];         /* what the game's own pad routine would leave there */
    c->s->ram[0x1A]++;
    return rt_call(c, 0xD02Bu);          /* a routine of the game, until it returns */
}
```

`c->s->ram` is the console's memory and `c->pad[0]`, `c->pad[1]` are the pads, A in bit 0 to Right in bit 7. `rt_call` runs a
routine of the game and returns 0 (`RT_OK`) if all went well; pass on anything else. Between calls the file may compute
in C whatever it likes, so a lift can begin as one call of the game's frame routine and lose its parts one by one. The file is
compiled for the processor and for the card, so it has to keep to what both know: no libraries, no pointers to
functions, no `static` data.

The planner compares your step with the whole machine on the same 16 random runs, in the memory that the question doesn't
ignore, and tells you where the first difference is. That is the way to work: run, look at the address, add what is
missing. Even a wrong lift can't give you a wrong run, only no run or a slower one, because the whole machine has
the last word.

## What a result means

"goal after N inputs" is the shortest way that this search found. With a beam, states were dropped, and a shorter one may
exist. If nothing was dropped the planner says so, and then no way with these inputs from this start is shorter, provided that

- the memory in `ignore` really makes no difference, and
- the lift is right, if there is one.

A proof is something else: [optimality.md](optimality.md).

## How fast it is

Start with the CPU for short searches. It reuses a team of workers across
layers. Set `--threads N` to limit the team. The choice of worker count keeps
the same search order. Use `--every 1` to see the states and best score at
each layer. Compare identical questions with warm caches and include the
first compilation when measuring time to the first answer.

The CPU planner skips GPU translation. One set of trial runs records both
the instructions used and the memory that carries information across frames.
On repeat searches the planner checks the contents of its inputs and saved
files before reusing those results or the translated program. Changing a
learning movie in place makes the planner try the new inputs. A missing or
damaged profile gets rebuilt. The planner still replays a route from power-on
before writing a movie. Keep the cache private because it contains game data.

On Apple silicon, the OpenCL driver can spend many minutes optimizing the full
picture model or a large translation. The planner requests a quick compilation
in those cases. Small lifts keep driver optimization enabled. Set
`ROUTE_APPLE_OPT=1` to try driver optimization for a long job. Changing the
compiler options selects a separate cached kernel.

Frames of the whole game per second, on *Super Mario Bros.*, World 1-1, ten inputs, measured on 30 December 2026. The PC has
a GeForce RTX 5090 and a Ryzen 7 9850X3D (8 cores, 16 threads) and little else to do. The question is the way to the first pipe, 180 inputs.

| Machine | PC, graphics card | Width | PC, processor | Width |
|---|---:|---:|---:|---:|
| whole machine, every cycle | 54.6 million | 300,000 | 5.2 million | 60,000 |
| `lift = plain` | 120 million | 1,000,000 | 9.3 million | 60,000 |
| `lift = plain`, `reduce = bold` | 201 million | 1,000,000 | 18.0 million | 200,000 |

The whole level, 1,262 inputs to the flagpole, with `lift = plain` and `reduce = bold`:

| Width | PC, graphics card | PC, processor |
|---:|---:|---:|
| 20,000 | 276 million frames in 10 seconds | 21 seconds |
| 100,000 | not measured | 1.38 billion frames in 104 seconds |
| 1,000,000 | 13.8 billion frames in 175 seconds | not measured |

All of these find the flagpole after the same 1,262 inputs. On the way to the pipe every layer was compared between the card and the
processor, at width 20,011, for the whole machine and for the reduced one: the same number of states, of equal children and the
same best score in all 179. The same holds for 110 layers of *Super Mario Bros. 3*, *Batman*, *Castlevania* and *Mega Man 2*, at width 3,001, and for 150 layers
of *Contra*, *Mega Man 2* and *Castlevania* on the whole machine, at width 2,000.
The test suite has no graphics card, so such a comparison is worth repeating after a change to the machine or to the card's code.

Seven games on the same card, with `niche = auto`, a width of 100,000 and the first 160 layers. `lift = auto` takes the program alone
where it agrees with the whole machine:

| Game | Machine | Frames per second |
|---|---|---:|
| *Super Mario Bros.* | plain | 78.9 million (114 million at a width of 1,000,000) |
| *Batman* | plain | 43.9 million (62.8 million at a width of 1,000,000) |
| *Ninja Gaiden* | plain | 34.6 million |
| *Super Mario Bros. 3* | plain | 26.5 million (32.5 million at a width of 500,000) |
| *Mega Man 2* | whole | 20.3 million |
| *Castlevania* | whole | 15.7 million |
| *Contra* | whole | 11.3 million |

A Mac mini (Apple M6, 8 threads) with other work at the same time reaches 1.3 to 1.8 million frames a second for the whole machine,
2.5 to 2.8 million with `lift = plain` and 2.8 to 4.5 million with `reduce = bold` as well; its graphics card up to 6.9 million.

A hosted runner with 4 threads (EPYC 9V74), on a question whose goal lies at frame 110:

| Machine | Frames per second |
|---|---:|
| whole machine | 2.0 million |
| `lift = plain` | 5.9 to 6.5 million |
| `lift = plain`, `reduce = bold` | 6.8 to 7.6 million |

A search begins with work of its own: the game is translated and compiled, and `reduce` tries its calls. The card's compiler
takes the longest, about half a minute for a long search. All of that is kept for the next search with the same files.

## Which games

NTSC games on these boards: NROM (mapper 0), MMC1 (1), UxROM (2), CNROM (3), MMC3 (4), AxROM (7), Color Dreams (11),
BNROM (34) and GxROM (66). If the header names RAM on the cartridge, the machine gets it as soon as the program uses it.

The machine was compared with `ratnes` on 51 commercial games, over the first 1,200 frames of each, with Start pressed on
the way. It refuses two of them because of their boards. In the other 49 every byte of the RAM is the same in every frame.

The planner stops with a message where it doesn't know what the console does:

- a write to `$2007` while the picture is drawn;
- a read of it there while sprite 0 can still be hit (but for dots 265 to 320 of a line), two within one tile's fetches,
  one in the line in which the picture was switched on, and some dots of the line before the picture;
- a read of `$2004`, or of a register of the picture chip that can only be written;
- `INC`, `DEC` or a shift on a register;
- the MMC6 and the MMC3 made by Acclaim;
- on an MMC3, 16-row sprites from both tables while rendering is switched on in the middle of a line.

One thing it does not notice: if the picture is switched on in the middle of a line, that line can't set the flag for too
many sprites.

`lift = plain` knows the MMC3's interrupts as well. It lets them come one after another while the program waits. Some games
read `$2007` in the middle of the picture only to move the chip's address, and don't use the byte. Such reads are left out of the lift.
The clock lift does not support MMC3.

## How it works

- **One machine in one file.** [`machine.h`](../tools/route/machine.h) is C and OpenCL C at once. The processor and the
  card run the same source and find the same layers.
- **Translated code.** [`translate.py`](../tools/route/translate.py) turns the places that the game runs into C, with
  the cycle counts of a whole block added up. What it hasn't seen is interpreted. A bank switch ends the block, and the next one
  is looked up. Writes that a lift leaves out cost nothing. On a card all other writes to registers have one place in the code, and
  only few reads and the interrupts are left to the interpreter: 20 instructions a frame in *Super Mario Bros. 3*, where it was 500.
- **A game is compiled once.** Its code is by far the largest part and doesn't depend on the question. So it becomes object files
  of its own ([`engine.c`](../tools/route/engine.c)), made by up to nine compilers side by side. Another score, a niche or another
  goal in the same game compiles only the search itself again.
- **Forks.** The pads don't matter until the program reads them. The machine runs up to that point once and goes on
  from there for each input.
- **Two passes.** A layer first gives 16 bytes for each child: a hash, the score, the niche. With `share` it is 20. The best are chosen, and only
  those are played again for their full state. With `reduce` the second pass is played by the whole program.
- **Choosing on the card.** Equal children are found with a table that many lanes fill at once, and the edge of the beam with
  histograms of the score. Children with equal scores at the edge go out together, so the result doesn't depend on the order
  of the work, on the number of threads, or on whether a processor or a card did it.
- **Niches over all layers.** With `share` a niche offers its best states in levels: up to level *k* at most `quota` · 2^*k* in this
  layer and `share` · 2^*k* in all layers together. The levels are taken one after another until the layer is full, and within the
  last one the score decides. So a full niche is not shut, it only waits longer. One table counts up to 2 million niches. When it is
  full, new niches are no longer noted and stay new.
- **Keeping the card busy.** It gets as many states at once as its number of compute units asks for, always a multiple of 256 but
  for a small rest: with a prime number of them it ran ten times slower. Its lanes meet again where the pads are latched. Between
  siblings only those lines of RAM are put back that a child has written. Siblings stay side by side in the next layer; in the
  order of their inputs instead, the whole machine took 1.6 times as long.
- **Lanes that wait for each other.** 32 lanes of a card share one program counter. A lane that takes one turn more than its
  neighbours in some loop of the game would stay a block behind them to the end of the frame, and the card would do the work of
  both: two to six times as much as the longest lane alone. So the translator looks for blocks that every frame passes exactly
  once, chooses up to 32 of them, spread over the frame, and no lane goes past one before all have come there or are through. In
  real layers of four games this leaves 1.05 to 1.45 times the work of the longest lane, and an RTX 5090 plays 1.2 to 2.2 times
  as many frames a second.
- **Straight on to the next block.** On a card all blocks are cases of one `switch`, and the driver makes a tree of comparisons of
  it, eight deep for a thousand blocks. So a block jumps to the next one at once where the translator knows it. Only jumps that
  close a loop, jumps to a computed address and the places to wait at go through the `switch`, where the lanes meet: 1.2 to 1.4
  times as many frames a second in six of seven games, and *Contra* 0.9 times.
- **Fewer registers for a lane.** With at most 64 registers more lanes of an NVIDIA card run at the same time. That makes whole
  machines 1.1 to 1.4 times as fast, and is left out for `lift = plain`, where it can cost more than it brings. `ROUTE_REGISTERS`
  sets another limit, 0 none.
- **Waiting loops** are skipped after a check at run time that a turn changes nothing. A loop may also count its turns in a
  register, or change one byte of memory. Such a byte comes back to a value that it had before, and from then on whole
  rounds are left out ([Brent 1980](https://doi.org/10.1007/BF01933190)).

The ideas come from the literature on beam search and on emulators for graphics cards:
[beam-stack search](https://cdn.aaai.org/ICAPS/2005/ICAPS05-010.pdf),
[rectangle search](https://arxiv.org/pdf/2312.12554),
[monotonic beam search](https://ar5iv.labs.arxiv.org/html/2204.02929),
[CuLE](https://arxiv.org/abs/1907.08467) and [NeSLE](https://github.com/hbofz/NeSLE).
Putting what is new first comes from [planning with novelty on Atari games](https://ijcai.org/proceedings/2015/230) and
[best-first width search](https://doi.org/10.1609/aaai.v31i1.11027), and coarse cells that count visits from
[Go-Explore](https://arxiv.org/abs/2004.12919). The levels are our own.

## Tests

`python3 -m unittest tests.test_route` makes its own games. It compares the machine with `ratnes` in every frame,
interpreted, translated and forked: the clock, sprite 0 and too many sprites, the interrupts of the sound chip and of the MMC3,
addresses where nothing answers, and reads of video memory in the middle of the picture. The sound chip's counters are also held against 308 programs whose results a simulation
of the chip's netlist has recorded. It searches a small game whose shortest run a model in Python knows, on
one and on several threads, with every kind of lift, with a reduction that is wrong at first and with a lift that is wrong. It
makes a slow run of that game as short as possible, goes on with one that ends before the pit, and begins with none. The
lift with a clock is compared in games with samples, with work longer than a frame, and with eleven loops that change memory. A
reduced search has to agree with a whole one in every layer, in a game where memory changes whatever the input is.
With `share` the choice is held against the same rule in Python, and in a small game with a wall a narrow beam has to go back 20 places.
Every run found there is played on `ratnes`. The hosted machines have no graphics card. The translated code in its form for a
card runs there on the processor: it is compared with `ratnes` in every frame too, and a search with it has to find the same
layers. The kernels around it have no test there.
A learned niche has to be the same on any number of threads, and that of `auto` where nothing can be learned.
