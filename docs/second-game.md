# What a second game asks of the method

The lower-bound work was built on one game, Super Mario Bros. This page records what another
one, The Legend of Zelda (NTSC, MMC1), demands of the same method. It states no bound for Zelda.
Facts about the machine are here; facts about the game's code are not.

## What Mario allowed us to assume

| Assumption | Mario | Zelda | What replaces it |
|---|---|---|---|
| One flat 32 KiB program | yes | no: eight 16 KiB banks | The bank becomes part of the state |
| The CPU only runs ROM | yes | no: about 4.7 KiB of code is copied to cartridge RAM and runs there | Instruction bytes come from the state, ROM or cartridge RAM |
| One handler at a time | yes, NMI is off inside it | no: NMI comes back on two instructions before the return, and the next one sometimes arrives there | A step ends at the next NMI, not at the return |
| Power-on memory is 2 KiB | yes | no: 8 KiB more, with a battery | The statement fixes the cartridge RAM too, or a save beside the ending makes any bound worthless |
| Progress has a direction | yes, the camera | no: rooms are revisited and items matter | A price on a graph of rooms and missing items |
| A mode number says the game is won | yes | no: a mode can be entered and hang | The end condition has to include that the ending moves on |

The nested handlers are not a theoretical case. A published run has three of them in its first
6,000 frames.

## Where the bank belongs

On paper, the bank goes into the state, as one more cell that a contract can know, leave open or
list as written. Putting it into the key fails on real code: the routine that switches banks runs
in the fixed bank, so its key is the same before and after, and a return address names no bank.
Contracts then need a rule that what they don't write stays as it was, for the bank as well as for
RAM. Contracts of this kind are not built.

What is built and proved is a way without contracts, a [table of
places](semantics-r1.md#tables-of-places). A place says what is known of the registers, the
console's RAM, the cartridge RAM, and the MMC1 with its banks, so it always says which bank is in
view. The program may run code from cartridge RAM, and a handler may start inside another one.
`liftcheck places` checks such a table. The bound holds for an NTSC console without a reset, with
the console's RAM and the cartridge RAM all zero at power-on. So a cartridge with a saved game is not
covered.

## A tool for both games

`tools/banked` steps an NROM or MMC1 game from one vertical blank to the next. It is untrusted: it
finds and measures things and proves nothing. It keeps cartridge RAM, banks and cycles, and it can
end a step inside a handler. `tests/test_banked.py` checks it on images made in the test.

With a RAM trace from `ratnes` beside it, the tool compares all 2,048 bytes after every step. The
trace also corrects the length of a step where the tool's own cycle count is wrong.

| Input | Steps compared | Different | Step lengths taken from the trace |
|---|---|---|---|
| Zelda, one published run | 79,585 | 0 | 1, and 3 nested handlers |
| Super Mario Bros., 15 published runs | 707,903 | 0 | 2 |

The three wrong lengths have two causes. In Zelda it is the DMA of the sample channel, which the
tool leaves out. In Mario, the handler's last read of `$2002` falls within a few cycles of the next
vertical blank. On a console such a read can
[cancel the interrupt](https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing), and one frame
passes in which no byte of RAM changes. The tool doesn't place a read that finely. The two steps are
in runs 1962 (frame 17,428) and 3728 (frame 28,156), the two that end or fail with the power-on
clock phase, and frame 17,428 is where `ratnes` and Mesen part in run 1962
([compare-sweep.md](compare-sweep.md#2-super-mario-bros-endings-15-full-runs-and-19623728-world-3-1-lag-analysis)).
That section traces the same read in both runs.

A second comparison is with the interpreter that the Mario work uses for its own experiments: 3,000
cases of 500 steps each, from all 32 levels, with random input on both controllers, 1,000 of them
started from states that no run contains. All 1,500,000 steps agree, except for one byte of the
stack where that program writes 0 instead of the processor status.

The tool runs about 100,000 Zelda steps a second on one core of an M-series Mac, and more than four
times as many with the game's program translated:

- `tools/banked/translate.py` turns the parts of a program that a run has used into C, one function for
  each block of instructions, with the bank as part of a block's place. `make CODE=FILE.inc` builds the
  tools with it. The output is made from the game, so it stays out of this repository.
- Nothing depends on that list being complete or right: at a place without a translation the
  interpreter goes on, and code in cartridge RAM is compared with the translated copy at every step.
- The Zelda run above gives the same 2,048 bytes after every step that way too. The test does the
  same with small programs, among them one that changes its own code in cartridge RAM.

## A published run that depends on the clock phase

TASVideos movie 3232 completes Zelda in the emulator it was made for. Whether it does so on `ratnes`
depends on how the clocks stand to each other at power-on. NTSC has six such phases there
(`--power-on-get-first` 0 or 1, `--power-on-dot-offset` 0 to 2):

- **At two of the six (1 and 0, 1 and 1) the movie reaches the ending without any change,** both times
  80,353 frames after the first press of Start.
- **At the other four, the default (0 and 0) among them, it never gets to level 9.** The default was
  looked at closely, on two versions of December 23, before and after `ratnes` moved the picture
  chip's start by six dots, with the same outcome: in step for 55,009 frames, and in the next one the
  DMA of the sample channel hits two reads of the controller. The game reads the controller until two
  passes agree, so it reads again, overruns the frame, and every later input arrives one step early.
  Mesen 2.1.1 loses the same run in the same room. One input frame inserted at that point repairs it:
  `ratnes` then reaches the ending at this phase too. Where the other three first go wrong has not
  been looked at.

So nothing here says that the movie fails on a console: a console can power on in any phase. All of
this was tested with RAM filled with zeros at power-on and with the Collector's Edition image, not
with the one that the movie names.

Earlier versions of this page gave other counts. "None of the six" was wrong: that sweep stopped with
the movie's last frame, and the ending comes seven frames later. "One of the six" was right for
`ratnes` as it was then; since the change of the start, a second phase gets there.

## Looking for a faster run

Two more tools in `tools/banked` search for input. Both take the game's bytes on the command line, so
they know nothing about a game.

- `walk` takes the game's objects out and lets the game's own code move the player in every possible
  way through a few rooms. Counted back from the goal, that gives the number of steps still to go
  from each state of the player.
- `layers` runs the whole game, objects included, from a saved state. It goes step by step, keeps
  one state for each value of the player's bytes, and uses that table to drop what comes too late.
  What it finds is replayed from the start. What it doesn't find proves nothing.

Some lessons from using them on room after room:

- A table without the game's objects is no lower bound. An enemy's hit pushes the player four pixels a
  step, where walking makes one and a half: some hits are worth their price.
- The time of arrival decides what the enemies do. So a search has to start from many arrival times at
  once and must not take two of them for the same (`--apart`), even where the player stands alike.
- It pays to allow little lost time first and more only if nothing is found. The search then covers all
  states within that limit, instead of guessing which ones to keep.
- What a fight costs only a game's own rules can estimate. They come from a file that `layers` is built
  with (`-DGAME`), and that is not part of this repository.
- An object leaves bytes behind when it is gone. If they are part of a state, a few rooms have ten times
  as many states. So `walk` and `layers` can count a byte only while another one has a given value.

The first stretches tried are at the start of movie 3232. Replayed from power-on, `ratnes` enters the
third dungeon at frame 1,455, and the movie at 1,465. In the model the lead is still 9 frames when the
dungeon's first three rooms are crossed and their key is taken. That is not a faster run yet:
everything after it would have to be played again, because the game's random numbers depend on the
time. It also shows how good the movie is: without enemies those three rooms take at least 920 steps
in the model, and the movie needs 922.

## Looking for glitches

`tools/banked/fuzz.c` goes on with random input from states of a recorded run. It keeps each state in
which something is new: two instructions that never ran one after the other before, or a new value of
bytes named on the command line. It reports

- an instruction outside a given list, for example the list that `tools/writers` makes,
- a step that the interpreter can't finish,
- a state in which no input changes anything any more,
- and what a game's own rules call odd. They are a file as well (`make RULES=FILE`), and not part of
  this repository.

An example can be replayed and made shorter. What it finds is true of the model, so `ratnes` has to
confirm it. That it finds nothing proves nothing.

## Every store of a game

`tools/writers` follows the code of an NROM or MMC1 image from its vectors along every path, with the
bank as part of the place, and lists each instruction that can write memory and the addresses it can
reach. The checker's facts about a byte need such a list: what can write it?

| | Zelda | Mario |
|---|---|---|
| Instructions found | 18,955 | 10,691 |
| Stores | 3,611 | 1,956 |
| ... whose addresses are known or proved | 2,832 | 1,406 |
| ... with an index that can be anything | 723 | 547 |
| ... through a pointer that can be anything | 56 | 3 |
| Paths that were not followed | 10 | 0 |

No instruction and no store that ran in a recorded or perturbed run is missing from the lists. That
is a test, not a proof, and the tool prints what it takes for granted, such as the length of some jump
tables.

## A third game, and a tool that counts every cycle

Contra (NTSC, US cartridge) is the third game. Its board is UNROM: eight banks of
16 KB, one of them switched, and no protection from
[bus conflicts](https://www.nesdev.org/wiki/UxROM). Two of its habits are new here. While it waits for
the vertical blank it keeps stirring a random number, so the number depends on how many cycles every
earlier frame took. And it leaves NMI on while a frame's work is done, so a long frame is interrupted
by the next NMI in the middle of anything.

`tools/banked` steps from handler to handler with average frame lengths, which can't follow such a
game. `tools/clocked` counts cycles instead. It places the vertical blank flag to the dot, leaves out
the dot that an odd frame skips, takes an NMI after the instruction whose poll sees it, and stops the
processor for sprite DMA and for the sample channel, with the controller bits that this can swallow.
There is no picture and no sound in it. It is untrusted, like `tools/banked`.

A game with a split screen may wait for sprite 0 instead of counting, and then the length of a frame
depends on the picture. For such games on [AxROM](https://www.nesdev.org/wiki/AxROM), 32 KB banks with
character RAM, the tool is built with `-DCK_PICTURE`. It then keeps video memory and follows the
picture chip's address down to the last line of sprite 0. What it doesn't know it refuses: a program
that uses video memory further down the picture stops with an error instead of a guess.

One thing it does guess: the sprite overflow flag always reads as 0. A program that uses this bit has to
be checked on `ratnes`.

With `--open-bus` a program may also run code at an address where the cartridge has nothing. The
processor then executes [whatever the bus still carries](https://www.nesdev.org/wiki/Open_bus_behavior),
so the tool follows every single access there, the idle ones of an instruction too.

Two options of `ckrun` answer the questions that come up first with an unknown game. `--watch LO-HI`
prints each instruction that changes a part of RAM, and `--reach BANK:ADDR` the first frame in which a
place of the program is run.

| Input | Frames compared | Different |
|---|---|---|
| Contra without input, and random input for one and for two players | 25,000 | 0 |
| 162 programs made by `tests/test_clocked.py`, over all six power-on clock phases | 64,800 | 0 |
| 12 AxROM programs of the same test, with sprite 0 and code in RAM, over all six phases | 4,800 | 0 |
| 60 programs that run where nothing is connected, each up to an opcode that stops the processor or that the tool refuses, over all six phases | 681 | 0 |

Compared are all 2,048 bytes of RAM at the start of every vertical blank, with those of `ratnes`. The
suite repeats twelve of the 162 programs, and all the others. The tool runs about 40,000 Contra frames a second on one
core of an M-series Mac, because it does the waiting loop in one go.

### Contra credits warp

The [two-player movie](../runs/contra-4598.rnm) takes the game from power-on to the last
input in 4,598 frames (`1:16.51`). It reaches the credits from the Stage 1 boss door.
The [replay instructions](../runs/README.md#4-contra) give the required power-on phase.
Changing the clock phase changes how often the game updates its random number while
waiting for vertical blank.

On frame 4,598 the door's destruction triggers a bank switch. The game saves the current
bank in `$07ED` at `$C152` (cycle 29,717 in the trace). An NMI at cycle 29,780 lets
the sound driver overwrite `$07ED`. When execution reaches `$C161` at cycle 32,238,
the game restores bank 1 in place of bank 0.
A soldier still alive in slot 6 now uses the wrong table and jumps to `$0AE7`, a mirror
of sprite data at `$02E7`.

The CPU executes 43 instructions in RAM. The last one comes from three bullets whose
horizontal positions at `$033A`–`$033C` are `6C 55 C2`. Those bytes encode `JMP ($C255)`.
The pointer in the fixed bank leads to `$C2F4`, which advances the game mode at `$18`
from 5 to 6. The ending then runs for 5,900 frames without further input.

This replay gives an upper bound for the recorded settings. Proving optimality remains
open, including how to handle bank switching and nested interrupt handlers.

### Karnov: a jump to the ending

Karnov (NTSC, US cartridge, [mapper 206](https://www.nesdev.org/wiki/INES_Mapper_206)) is the fourth game.
The [movie](../runs/karnov-1485.rnm) goes from stage 3 to the ending, 1,485 frames after Start
(`0:24.709`). The [replay instructions](../runs/README.md#5-karnov) say where it works and where it doesn't.

The interrupt handler switches the bank at `$A000` and doesn't switch it back. That does no harm as long as a
frame's work is done before the next interrupt. In frame 1,547 it isn't:

- The player has been hit once already and is touched again, which would normally cost a life. The game moves
  the figure up by 32 pixels. That starts an upward scroll and the upload of a large picture.
- Two large creatures and three shots are on the screen. The second creature comes when the player uses an item with Select.
- A shot has just hit one of the creatures and left a palette upload in the display queue. It is done in this frame, and
  takes 440 cycles more than the entry that is usually there.

The next interrupt arrives when the program has got to `$C835`, in the middle of a table jump. The jump then reads its
target from the wrong bank. The program goes on in the stack page, which holds zeros there, and from it into the sprite
table at `$0200`: 182 instructions in RAM in all, some of them unofficial. Two shots, one of the creatures, the player
and the buttons held on the first controller do the work:

| Bytes | Where they come from | Instruction | Effect |
|---|---|---|---|
| `77 00` | tile and colours of one shot | `RRA $00,X` (unofficial) | `$0000` holds the buttons of the first controller, `$65`. They are rotated and added: A goes from `$04` to `$B7` |
| `77 00` | tile and colours of another shot | `RRA $00,X` (unofficial) | the same once more: A becomes `$10` |
| `0A` | horizontal position of that shot | `ASL A` | A becomes `$20` |
| `6A` | height of a creature's first sprite | `ROR A` | A is `$10` again |
| `81 41` | tile and colours of the same sprite | `STA ($41,X)` | `$0041` points to `$0010`, so the mode becomes `$10`, the ending |
| `60` | height of one of the player's sprites | `RTS` | back to the main loop |

The bytes in between do no harm. The slower runs that we found first, of 2,855, 2,743 and 1,943 frames, get `$10` into A
in other ways.

The ending then runs up to its last text in frame 1,618. The jump leaves something wrong in the sound driver, though:
in frame 1,804 the music reads a command that doesn't exist, and the program stops there. The text stays on the
screen. After the ordinary ending the game keeps running.

For the method this is a warning. A [bound of 3,639 frames](../games/karnov/README.md) for the ordinary way through
the last stage stood before this run was found, and the run is 2,154 frames below it. The bound isn't wrong: it says
that it only covers that way, and this run never enters the last stage. But a bound for all inputs has to show of
every frame that its work ends before the next interrupt, or follow the interrupt wherever it comes. The bound of
222 frames does the first, and refuses a state whose work could last too long. To get past the frames in which a jump
like this one is possible, it would have to do the second. Both bounds come from tested tools. Nothing about Karnov is
proved by machine yet.
