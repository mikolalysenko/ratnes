# Castlevania III: Dracula's Curse (USA)

The US cartridge, SHA-256 `085ec6395681c7ebfda19c2986069c21a3d27738cc61ada76249de70a07ed7d3`, mapper 5 (MMC5). The image
isn't part of the repository.

## The question

How many frames does it take from the first frame that holds Start, on either controller, to the first one that ends with
the game in its staff credits, `$0D` in the byte `$0018`? Both frames count. The RAM is zero at power-on, and there is no reset.

## Results

| Result | Frames | Holds for |
|---|---:|---|
| The run in [`runs/castlevania3-13758.rnm`](../../runs/castlevania3-13758.rnm) | 13,758 | a jump from the Clock Tower to the staff credits; replayed on `ratnes`; it works in 1 of 24 power-on phases |
| The run in [`runs/castlevania3-15889.rnm`](../../runs/castlevania3-15889.rnm) | 15,889 | the same jump, with the clock instead of hearts; it works in 4 of 24 power-on phases |
| Intro model | 289 updates | first play or ending admitted by the model below |
| Short menu replay | 292 frames | from the first Start to play on ratnes, both frames included |

**Nothing here is proved.** The run is a replay, and it can be shorter: most of it is a climb through rooms that the
game never made, and 1,700 frames are a wait for the music.

## How soon can play begin?

The `title` check taps Select at frame 4 and Start at frames 10, 175 and 300. All other input is
neutral. Frames count from zero. The first frame ending with `$04` at `$0018` is 301.

The [intro search](prefix.py) allows an arbitrary wait before Start on either pad. It joins
possible states of the same menu step and discards states already covered at an earlier step.
It first admits play or an ending after 289 completed updates (46,422 states). The replay has
three extra frames during screen draws when the game stays busy.

The [rules](rules.py) assume that the idle loop, nested interrupts, sound, sprite construction
and menu validation have only the effects described there. They abstract input reads and
ignore time spent between completed updates. The result depends on those assumptions.
It gives no certificate of a fastest replay or of a lower bound on the complete game.

## What the run uses

1. The game's own password for a game with ten lives starts in the Clock Tower, at block 1-3.
2. Above the picture, the program goes on into rooms that don't exist. What it takes for their lists of enemies writes over
   low memory. One of the lists puts `$70` into `$0086`, the weapon of the second character, whom the run plays.
3. The routine of a weapon comes from a table with no entry for `$70`. The program goes to `$041C` in RAM, with A = `$04`,
   X = `$14` and Y = `$01`, in every frame while the weapon is out. The heights of the player and of the objects are
   there: `$041C` is the player's, `$041D` and `$041E` are those of the first two objects.
4. Player at `$4C`, first object at `$F0`, no second object: `JMP $00F0`. From `$F0` to `$F7` there are zeros, each pair of
   which is a `BRK` that comes back. At `$F8` are copies of the buttons: newly pressed on controller 1 and 2, held on
   controller 1 and 2.
5. What can be pressed there without opposite directions, and what it does to the state of the game, which is 4:

   | Buttons as bytes | Instructions | State |
   |---|---|---|
   | `05 08 85 18` | `ORA $08`, `STA $18` | `$0C`, the scene before the credits, if `$08` holds 8 at that moment; `$0D`, the credits, if it holds 9 |
   | `06 18 C6 18` | `ASL $18`, `DEC $18` | 7, a stage select that the makers left in the program |

   `$08` holds the last number that the status bar has drawn. In one frame of four that is the clock's low digits, in
   another one the hearts.
6. Behind the buttons the program runs on through the sound driver's bytes at `$0100`. It has to find a `RTS` or something
   that works as one. That depends on the notes that are playing, and it is rare: most moments end in a crash.
7. Hearts last through the whole climb. Four candles in the first room bring them from 5 to 13; the throw costs 4, and `$08`
   holds 9 in one frame of four. The run then waits for a note whose count at `$0101` is `$60`, the code of `RTS`.
   With the clock instead, a pause helps: it goes down in the frames in which `$001A` is a multiple of 64, and a pause over
   such a frame skips that step, while the music stands still only for the length of the pause.

The credits and the stage select have both been reached on `ratnes` with buttons alone, and the program went on from there
as usual. From the stage select, play was started in the last stage, block E-0. The state `$0C` has not been reached with
buttons so far.

## Checks

```sh
python3 -m tools.kit check games/castlevania3                     # lists the checks
python3 -m tools.kit check games/castlevania3 castlevania3.nes title
python3 -m tools.kit check games/castlevania3 castlevania3.nes prefix
python3 -m tools.kit check games/castlevania3 castlevania3.nes credits
```

`title`, `credits` and `phases` use `ratnes`. Set `RATNES` to its path or use
[`tools/builder.sh`](../../tools/builder.sh). The slower `prefix` check uses the kit's C engine.
