# The route planner (`tools/route`)

`tools/route` looks for the inputs that reach a goal in a game in the fewest frames. It is a beam search over
states of the console, on all cores of a processor or on a graphics card. Every run that it writes has first been
played from power-on on the whole machine, one instruction after another.

```sh
python3 tools/route/route.py search QUESTION [-o OUT.fm2] [--gpu]
```

It needs Python 3.9, a C compiler and nothing else; `--gpu` needs a driver with OpenCL 1.2. No game comes with it.
What it makes from a game (its translated code) stays in a private folder, `~/.cache/ratnes-route` or `$ROUTE_CACHE`.

The planner's machine is written in C and is not proved. [Tests](../tests/test_route.py) compare it with `ratnes`.
To be sure of a run, play it on `ratnes`: `ratnes run GAME.nes --movie OUT.fm2`.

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

| Line | Meaning |
|---|---|
| `rom`, `start`, `inputs` | The game; a movie (`.fm2`, `.rnm`, or two hexadecimal numbers a line); the inputs to try in every frame |
| `score` | The states with the highest score go on. It decides what the search finds: see below |
| `goal`, `dead` | When the search has arrived, and which states are given up |
| `stage` | A place to come by before the goal. There may be up to 30 such lines, and their order counts: see below |
| `niche`, `quota` | At most `quota` states (3) of a layer are in the same niche, as long as other niches have some. A niche is a number below 65,536, or several things with commas, which must all agree, or `auto`: see below |
| `ignore` | Memory in which two states may differ and still count as the same: addresses and ranges, and `auto` |
| `lift` | `no`, `plain`, or the name of a C file: how a frame is played, below |
| `reduce` | `no`, `safe` or `bold`: leave out calls of the game that the question doesn't need, below |
| `learn` | Movies from the same start that show more of the game, for `ignore = auto`, `reduce` and the translation |
| `width` | How many states of a layer go on (10,000) |
| `time` | Seconds. As long as they last, the search begins again with a beam four times as wide and looks for something shorter |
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
random inputs for 24 frames and looks whether the score comes out differently. It does so with every byte that `ignore` leaves.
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
| *Super Mario Bros. 3* | MMC3 | – | – | 1,039 | 968 |
| *Batman* | MMC3 | – | – | 701 | 707 |
| *Mega Man 2* | MMC1 | – | – | 653 | 654 |
| *Ninja Gaiden* | MMC1 | – | – | – | 796 |
| *Castlevania* | UxROM | 650 | 650 | 650 | 650 |
| *Contra* | UxROM | 1,369 | not measured | 1,369 | not measured |

So a niche is worth more than 30 times the width where there is something in the way. A wider beam isn't always better: with a niche it
keeps other states, not only more of them. The searches at 100,000 took 1 to 5 minutes on a GeForce RTX 5090, with everything around them.

**The score has to look ahead.** Place alone rewards a jump into a wall. Place plus some frames' worth of speed is a
good beginning.

**A detour needs stages.** If the way leads through a pipe that lies behind, or up before it goes on, the score alone keeps the
beam away from it. `stage = FORMULA` lines name what has to happen on the way, one after another. A state that has passed
more of them always ranks before one that has passed fewer, and the goal only counts after the last. In formulas `stage` is
the number passed so far, so that the score can point somewhere else after each: `score = -x if stage == 0 else x`.

**Give it time.** `time = 600` begins at the given width, keeps the best way so far and tries wider beams for a
shorter one until the time is over or nothing was left out.

`ignore = auto` plays random inputs and finds the bytes in which a frame leaves something that a later frame reads. All
others can't make a difference, as far as these tries show. In one game that leaves 531 of 2,048 bytes.

## Lifts: less work for a frame

The whole machine plays every cycle of processor, picture and sound. Most questions don't need that.

**`lift = plain`** plays only the program: from the interrupt of the vertical blank until the program waits for the next
one. There is no clock, no picture and no sound. A hit of sprite 0 comes when the program waits for it. Cycles are still
counted, and a frame whose work would not fit into a frame is given up. Some games can't be played like that, such as those
that draw random numbers from a loop that runs until the interrupt; the planner says so. It first plays 16 random
runs of 240 frames on both machines, prints how many frames have the same memory, and stops if most of them differ.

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

Frames of the whole game per second, on *Super Mario Bros.*, World 1-1, ten inputs, measured on 30 December 2026. The PC has
a GeForce RTX 5090 and a Ryzen 7 9850X3D (8 cores, 16 threads) and did nothing else. The question is the way to the first pipe, 180 inputs.

| Machine | PC, graphics card | Width | PC, processor | Width |
|---|---:|---:|---:|---:|
| whole machine, every cycle | 11.2 million | 300,000 | 4.9 million | 60,000 |
| `lift = plain` | 40.4 million | 1,000,000 | not measured | |
| `lift = plain`, `reduce = bold` | 88.1 million | 1,000,000 | 15.8 million | 200,000 |

The whole level, 1,262 inputs to the flagpole, with `lift = plain` and `reduce = bold`:

| Width | PC, graphics card | PC, processor |
|---:|---:|---:|
| 20,000 | 276 million frames in 10 seconds | 21 seconds |
| 100,000 | not measured | 1.38 billion frames in 104 seconds |
| 1,000,000 | 13.8 billion frames in 175 seconds | not measured |

All of these find the flagpole after the same 1,262 inputs. On the way to the pipe every layer was compared between the card and the
processor, at width 20,011, for the whole machine and for the reduced one: the same number of states, of equal children and the
same best score in all 179. The same holds for 110 layers of *Super Mario Bros. 3*, *Batman*, *Castlevania* and *Mega Man 2*, at width 3,001.
The test suite has no graphics card, so such a comparison is worth repeating after a change to the machine or to the card's code.

Seven games on the same card, with `niche = auto`, a width of 100,000 and the first 160 layers. `lift = auto` takes the program alone
where it agrees with the whole machine:

| Game | Machine | Frames per second |
|---|---|---:|
| *Super Mario Bros.* | plain | 55.7 million (74.7 million at a width of 1,000,000) |
| *Batman* | plain | 35.5 million (52.1 million at a width of 1,000,000) |
| *Ninja Gaiden* | plain | 29.3 million |
| *Super Mario Bros. 3* | plain | 18.0 million |
| *Mega Man 2* | whole | 10.5 million |
| *Castlevania* | whole | 9.7 million |
| *Contra* | whole | 7.0 million |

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
- **Two passes.** A layer first gives 16 bytes for each child: a hash, the score, the niche. The best are chosen, and only
  those are played again for their full state. With `reduce` the second pass is played by the whole program.
- **Choosing on the card.** Equal children are found with a table that many lanes fill at once, and the edge of the beam with
  histograms of the score. Children with equal scores at the edge go out together, so the result doesn't depend on the order
  of the work, on the number of threads, or on whether a processor or a card did it.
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
- **Waiting loops** are skipped after a check at run time that a turn changes nothing, or nothing but the register in which a
  program counts how long it has waited.

The ideas come from the literature on beam search and on emulators for graphics cards:
[beam-stack search](https://cdn.aaai.org/ICAPS/2005/ICAPS05-010.pdf),
[rectangle search](https://arxiv.org/pdf/2312.12554),
[monotonic beam search](https://ar5iv.labs.arxiv.org/html/2204.02929),
[CuLE](https://arxiv.org/abs/1907.08467) and [NeSLE](https://github.com/hbofz/NeSLE).

## Tests

`python3 -m unittest tests.test_route` makes its own games. It compares the machine with `ratnes` in every frame,
interpreted, translated and forked: the clock, sprite 0 and too many sprites, the interrupts of the sound chip and of the MMC3,
addresses where nothing answers, and reads of video memory in the middle of the picture. The sound chip's counters are also held against 308 programs whose results a simulation
of the chip's netlist has recorded. It searches a small game whose shortest run a model in Python knows, on
one and on several threads, with every kind of lift, with a reduction that is wrong at first and with a lift that is wrong. A
reduced search has to agree with a whole one in every layer, in a game where memory changes whatever the input is.
Every run found there is played on `ratnes`. The hosted machines have no graphics card. The translated code in its form for a
card runs there on the processor: it is compared with `ratnes` in every frame too, and a search with it has to find the same
layers. The kernels around it have no test there.
