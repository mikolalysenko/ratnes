# Analysing any NES game

The tools under `tools/` that look at a game share one base, `tools/kit`: one table of opcodes, one reader of ROM
images, one description of the boards, one reader of movies, one file format for what is known about a game, and one
machine that runs a program on sets of bytes. A new tool starts from these parts, and what one tool finds out can be
handed to the next.

None of this is part of the proof. `ratnes` and the checkers in `crates/` are proved; the tools here are tested
against them. A result that has to be certain is replayed on `ratnes` or goes through a checker.

## Which tool answers which question

| Question | Tool | Boards |
|---|---|---|
| What is in this image? Where does the program wait? | `python3 -m tools.kit info` | [those of the kit](#boards) |
| What does the code look like? | `python3 -m tools.kit list` | those of the kit |
| Which instructions touch this byte? | `python3 -m tools.kit refs` | those of the kit |
| Which addresses can each store reach, whatever is pressed? | `tools/writers/writers.py` | those of the kit |
| What does the RAM hold in each frame of a run, to the cycle? | `tools/clocked` (C, about 19,000 frames a second) | NROM, UxROM, CNROM, AxROM, MMC2 (PxROM), MMC5 (without its sound and its RAM) |
| What can be reached by trying very many inputs? | `tools/banked` (C, translated programs) | NROM, MMC1 |
| Which inputs get from here to there in the fewest frames? | `tools/route` ([route.md](route.md); C and OpenCL, millions of frames a second) | mappers 0 to 4, 7, 11, 34, 66 |
| Is there a shorter way from here to there? | `ratnes search` ([search.md](search.md)) | every board of `ratnes` |
| When does a run reach a goal? | `python3 -m tools.kit when` | any trace |
| How many frames does it take at least? | `tools/kit/console.py` with `explore.py` | those of the kit |
| What can one call of this routine change, and how long does it take? | `tools/kit/local.py` | those of the kit |
| Does all that was found out about a game still hold? | `python3 -m tools.kit check` ([games](../games/README.md)) | those of the kit |
| The same, as a proof that is checked | `tools/lift`, `crates/lift` ([lift.md](lift.md), [optimality.md](optimality.md)) | NROM, MMC1 |

## A new game, step by step

1. **Look at it.** `python3 -m tools.kit info game.nes` prints the board, the sizes and the vectors, and the loops
   that look like waits: for the vertical blank, or for a byte that the interrupt handler changes.

2. **Read the code.** `python3 -m tools.kit list game.nes --out game.lst` follows the program from its vectors, also
   through jump tables. On a board with banks much stays open at first, because the listing doesn't guess which bank is
   switched in. Give it places that are known to be code: `--from BB:AAAA`, or `--cover FILE` with what a run has shown,
   which `tools/clocked/ckrun game.nes run.pads --cover FILE` and `tools/banked` write. On one game with 256 KiB, a run of
   a minute took the listing from 561 instructions to 14,880.

3. **Write a profile**, one JSON file with what is known about the game. Every key but `bytes` is optional.

   ```json
   {"title": "Example",
    "sha256": "the checksum that `info` prints",
    "movie": "to-level.rnm", "frame": 120,
    "bytes": {"x": "0086+0071", "mode": "0012", "lives": "0032"},
    "goals": {"end of the level": ["ge:x:0B40", "eq:mode:05"]},
    "avoid": ["eq:mode:0B"],
    "same": ["mode", "x"],
    "score": "x", "buttons": "-,R,RA,RB,RAB",
    "places": {"00:8123": "read the controllers"},
    "writers": {"nmi": "known"}}
   ```

   `python3 -m tools.kit game example.json game.nes` checks it against the image and prints the matching options of
   `ratnes search`. `list` and `refs` take it with `--profile` and then print the names. [Game analysis](game-analysis.md)
   says how to keep an observation, a goal and a guess apart. Names of a published game's own routines and variables
   don't belong in this repository.

4. **Ask who changes a byte.** `python3 -m tools.kit refs game.nes 0032` lists the instructions that name it and those
   that may reach it with an index. For the ones that go through a pointer, run `tools/writers/writers.py game.nes --save
   stores.json` first and add `--stores stores.json`.

5. **Replay a run and check the goals.** Convert the movie with `python3 -m tools.kit pads run.fm2 run.pads`, then

   ```sh
   make -C tools/clocked
   tools/clocked/ckrun game.nes run.pads --trace run.ram
   python3 -m tools.kit when example.json run.ram --show mode,lives
   ```

6. **Find a lower bound** for the frames that something takes, as below.

7. **Keep what was found as a check**, with the profile in one folder, as [`games/example`](../games/example/) does.
   `python3 -m tools.kit check FOLDER game.nes` then runs all of it again. [games/README.md](../games/README.md) describes
   the form. [`games/karnov`](../games/karnov/README.md) is one for a real game with banks: a bound for all inputs, one for
   the ordinary way, and three runs.

## A lower bound in frames

`tools/kit/lift.py` runs a program on sets: one state stands for every machine whose bytes lie in its sets, and a
branch that can go both ways makes two states. It fails closed: an address, a bank or a port that it can't follow is an
error. So when every path has come to its end, every real run is covered. `console.py` adds the rules for the ports and
for vertical blanks.

This is the whole analysis of a made-up game that waits in a loop and does its work in the NMI handler. Holding
Right speeds the player up to 5 pixels a frame, and the goal is a position of 200 in `$20`.

```python
from tools.kit import console, explore, image, sets
from tools.kit.lift import Program, mark

program = Program(image.read("game.nes"))
waits = console.loops(program)          # {address: "flag", "byte" or "idle"}
m = console.Console(program)            # at reset
while waits.get(m.pc) != "idle":        # the program waits for two blanks, then jumps to itself
    if m.pc in waits:
        m.wait_for_blank()
    if m.pc not in waits:
        assert m.run(mark(waits)) is None

def step(m):
    before = m.frames                   # `blank` uses m up
    for t in m.blank():                 # every way through the handler, with any buttons
        t.cut()                         # what lies below the stack doesn't matter here
        t.ram[0x10] = t.ram[0x1A] = sets.ANY      # nor do the buttons and a counter
        yield t.frames - before, t

known, bound = explore.cheapest([(m.frames, m)], step, 1000, lambda m: m.ram[0x20] >> 200)
print(bound, "frames at least")
```

Forgetting a byte is always allowed. It can make the bound lower, never wrong, and it lets states meet, which is what
ends the search. `tests/test_kit_console.py` runs this example and compares the bound with the fastest run on `ratnes`.

For a real game write a subclass of `Console`:

- `traps` and `instruction` for places with a rule of their own, for instance a wait that another handler ends;
- `guard` and `store` for bytes that need more than a set, for instance one that a proof keeps exact;
- `button` to rule buttons out, or to tell cases apart;
- `mute` for ports that don't matter, which keeps the C engine running over them;
- `group` for what must agree before two states are joined.

A rule that takes the place of a piece of the program is only right for that piece: `program.expect(state, address, "A5 08
F0 FC")` checks that it still stands there.

`explore.py` has the ways to follow the paths: `paths` one by one, `sweep` with joins at chosen places, `settle` for an
invariant of a loop, `cheapest` for a bound, `through` for a short loop like the one that reads a controller. `apart` does
the work for several starts side by side.

## One routine alone

Often the question is smaller: by how much can this counter change in one call? `tools/kit/local.py` starts at any
address, with every byte of RAM unknown but those that you give, and follows every way to the routine's end. Writes to the
bytes in `keep` are noted, and one that you don't expect is an error.

```python
class Move(Local):
    keep = {0x20, 0x21}

for t in ways(Move(program, 0xD100, program.board.start, {0x21: BYTE[3]}), may={0x20}):
    print(sets.show(t.ram[0x20]), t.lo, t.hi)       # what $20 can be now, and the least and the most cycles
```

What comes out holds for every call. How often the program calls the routine, and whether an interrupt changes these
bytes meanwhile, is another question. Routines in `assumed` aren't followed: that they return and leave the kept bytes
alone is then a premise, and the result has to name it.

The C engine (`engine.c`) runs the plain instructions, about 50 million a second against 0.2 million in Python, and hands
the others back. It is built when it is first needed. `KIT_NATIVE=0` turns it off; the results are the same.

## The parts of tools/kit

| File | What it holds |
|---|---|
| `cpu.py`, `cpu6502.h` | All 256 opcodes: mode, length, cycles, what they read and write. The header is for C and is written by `python3 -m tools.kit header`. |
| `image.py`, `ines.h`, `known.h` | iNES and NES 2.0 images, also from a zip, by the rules of `ratnes`. That includes the games whose old header can't name their board: `known.h` is written from `src/known.rt` by `python3 -m tools.kit header`. |
| `boards.py` | Where each bank stands after each write, also when a register isn't known |
| `pads.py` | Movies: `.rnm`, `.fm2`, `.bk2` and four plain forms. What a form can't say is an error. |
| `game.py` | The profile of a game |
| `sets.py` | Sets of bytes as numbers of 256 bits, and arithmetic on them that keeps track of where a value came from |
| `lift.py`, `engine.c`, `native.py` | The machine on sets, its fast half, and how that is built |
| `console.py` | Rules for the ports, NMI, sprite DMA and the controllers |
| `explore.py` | Ways to follow all paths |
| `local.py` | A routine or a stretch of code looked at alone |
| `checks.py` | The runner for the checks in a game's folder |
| `listing.py` | The listing and the finder for who touches a byte |

### Boards

93 mapper numbers, among them NROM, MMC1 to MMC5, UxROM, CNROM, AxROM, the VRC chips, Namco 108 and 163, FME-7,
Bandai's, Jaleco's, Irem's, Taito's and Sunsoft's chips. Nearly every one is a row of the table `ROWS` in `boards.py`: which
register each window shows, and which write sets it. To add one, write its row; `tests/test_kit.py` plays random
writes on every row and on `crates/cart` and compares every window after each. A board that isn't there, or a
submapper that is known to be wired differently, is an error. `tools/writers` refuses boards with registers below $8000.

### What is tested against what

| Part | Compared with |
|---|---|
| Opcodes, cycles, writes at the end of an instruction | bus traces recorded from the chip |
| Images, movies | `ratnes info`, `ratnes movie convert` |
| Boards | the cartridges of `crates/cart`, on random writes |
| The machine on sets | the same bus traces, and single runs that the sets must cover |
| `engine.c` | `lift.py`, on random programs, every field |
| `console.py` | `ratnes`, on made-up games with random buttons |
| `local.py` | every single start of a small routine |
| `tools/clocked`, `tools/banked` | `ratnes`, on made-up games, every frame |
| `tools/route` | `ratnes`, on made-up games, every frame; the sound chip's counters also with its netlist |

`UNPINNED` in `console.py` marks the times that no test pins; they are rounded so that a bound can only get lower.
