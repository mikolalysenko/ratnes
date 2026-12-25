# Super Mario Bros. 1-1: the unfinished part of the lower-bound proof

State: 25 December 2026. **This is work in progress. Nothing in this folder is a result yet.**
The proved public bound is still [`372` frames](../../docs/optimality.md). The fastest run we know
needs [`3,416`](../../runs/README.md).

It is here so that others can go on with it. If you close one of the open pieces, or find a
mistake in a closed one, please say so in
[issue #25](https://github.com/mikolalysenko/ratnes/issues/25) or open a pull request.

## What it is for

The question: how many frames after the first Start press does *Super Mario Bros.* (World, NTSC)
need at least until it shows its ending, whatever both players press in every CPU cycle?

`372` covers the first screens of 1-1. The pieces here cover the whole of 1-1 up to the first step
of control in 1-2. Joined, they should give

| Chain | Reaches | Counts | Bound |
| --- | --- | --- | ---: |
| 1 | the touch of the flagpole | the level loader | about `767` |
| 2 | control in 1-2 | the level loader, the castle, the screens before 1-2 | about `1,315` |
| 3 | control in 1-2 | the same, and the game clock | about `1,683` |

These three numbers are **calculated, not proved**. Chain 3 is the aim. Chain 1 is what is left if
the clock turns out to be harder than it looks.

## How it works

Each piece is a **book of contracts**: a table of what every byte of RAM can hold at every
instruction the game can reach in that stretch, for every possible input. `liftcheck`, whose
soundness is proved in this repository, reads a book and accepts it only if no instruction leads
out of the table and no step pays more than the price allows. The format is described in
[docs/semantics-lift.md](../../docs/semantics-lift.md): "Several books that share a table",
"Sums" and "Gates".

- **Price.** The level loader draws at most one column in four steps, whatever Mario does. So the
  loader's place alone (`0725`, `0726`, `071F`) is a clock that no player can speed up. The game
  clock (`07F8` to `07FA`, `0787`) falls at most one unit in 24 steps, and in the castle every unit
  that is left costs a step. Every piece uses the same price list with 24 units a step.
- **Gates.** Two books meet at a gate: every way out of the first must be a row of the second.
- **Where the difficulty is.** The game keeps a list of bytes to be drawn, `0300`-`033F`. If the
  list gets too long it runs over other bytes. For most of 1-1 the proof has to show that this
  can't happen, or that what is overwritten doesn't matter. That is what the open pieces are about.

The programs that write the books are ordinary C++ and Python and prove nothing. Whatever they
write counts only when `liftcheck` has accepted it.

## The pieces

"Accepted" means: accepted by `liftcheck` of hosted run
[`51712393736`](https://github.com/mikolalysenko/ratnes/actions/runs/51712393736) (SHA-256
`5356febc3f44…`) on the untouched game, alone or in a chain, and versions with a false claim were
refused. Where an older `liftcheck` did it, the folder says so. "Closed" means only that the
writer found no way out of its table; that proves nothing.

| Piece | From → to | State | Where |
| --- | --- | --- | --- |
| `p152` | first Start press → control in 1-1 | accepted, 152 steps (part of the public 372) | release |
| `S0` | first step of control, on page 0 and on page 5, with the interrupt pending or not | accepted, four books | release |
| **`O1`** | play outdoors until the loader has drawn column 66 | **open** | [outdoors-1](outdoors-1/) |
| **`O2`** | play outdoors from there to the pipe, the pole or a lost life; also the restart on page 5 and the way back from the bonus room on page 10 | **open.** One page of flat ground (loader page `0A`) is accepted, from one planted start | [outdoors-2](outdoors-2/) |
| `sink` | the pipe is touched → it is entered, 48 steps | accepted, but made from a stand-in for `O1` | [joints](joints/) |
| `s3` | loading the bonus room and the fall to control | accepted, three books | [joints](joints/) |
| **`room`** | the bonus room | the limit on the draw list is **accepted** (25 December, 03:16) for the main start. **Open:** a price for the way through the room, the second start (clock at 000), the joining | [bonus-room](bonus-room/) |
| `u3` | the side pipe, loading page 10 | accepted, two books | [joints](joints/) |
| `up` | the way up out of the pipe | accepted, 97 steps | [joints](joints/) |
| **`F`** | the pole is touched → the game asks for 1-2 | **open.** Closed only with four assumptions, named there | [castle](castle/) |
| `I` | from there to control in 1-2 | accepted, 528 steps or more | [joints](joints/) |
| `fall`, `die`, `hand` | falling below the picture, dying, the hand-over to the next start of play | accepted | [joints](joints/) |
| **`die` with the loader at work** | the first step of dying or falling → the books above | **open**, being written | [joints](joints/) |
| `way7`, `way8` | lost life, game over, title (`way8`: and its demo) → every start of play | accepted | release |

A rehearsal of chain 3 with stand-ins for the open pieces passes in a program that skips the
contracts. That shows that the pieces fit together, and nothing else.

## What would help most

1. **`O1`**: close the stretch in five parts. The cuts, the camera's values at each cut and what
   went wrong so far are in [outdoors-1](outdoors-1/).
2. **`O2`**: the full run. One known loss stops it: in the first frames after the start rows the
   length of the draw list is no longer known well enough. See "What the first full runs showed" in
   [outdoors-2](outdoors-2/).
3. **`F`**: the limit on the draw list while the clock is counted down and the flag goes up.
4. **`room`**: a price on Mario's `x` (at least 50 steps of walking), and the small book for the
   second start.
5. Reading the [facts](facts/) with a critical eye. Statements are marked: *READ* (from the
   program), *RUN* (seen in play), *PLANTED* (tried from an altered state), *CALCULATED*,
   *ARGUED*, *CHECKER* (accepted by `liftcheck`).
6. A better price. The loader allows 4 pixels a step, Mario runs 2.5. A price on his place or on
   the camera would gain several hundred frames in 1-1 and again in 1-2.

## Checking a piece

You need your own dump of the cartridge: `Super Mario Bros. (World).nes`, PRG SHA-256
`5374abb64cfb9b5d961856c60166cedc55859164cf2b8867730e144fa2bdd594`. No ROM data is in this folder
or in the release.

The finished books are files of the release
[`smb-1-1-wip-2026-12-25`](https://github.com/mikolalysenko/ratnes/releases/tag/smb-1-1-wip-2026-12-25),
together with the `liftcheck` that accepted them (Linux, x86-64):

```sh
tar --zstd -xf checker.tar.zst; tar --zstd -xf checks-pieces.tar.zst
cd ratnes-1-1/way-up && ./check.sh /path/to/your.nes
```

That checks the piece, then the false versions, which have to be refused. `books.tar.zst` has all
the books by name, also the ones that prove nothing. One check looks like this:

```sh
liftcheck smb.nes p152/p152-meta.rlft --blocks p152/p152-pages.rblk --jobs 1 \
  --via '0770&FF=01,0772&FF=02,075F&FF=00,075C&FF=00' --via-delay 152 \
  --segment PIECE/opening.rlft --remaining 1 --gates 0 PIECE/gate.rlg \
  --gate-joint PIECE/book.rltj \
  --expect-shifts any --expect-clock from-start --expect-flags 3 --expect-dmc-silent 1 \
  --expect-prg-len 32768 --expect-goals '075F&FF=07,0770&FF=02' \
  --expect-prg-sha256 5374abb64cfb9b5d961856c60166cedc55859164cf2b8867730e144fa2bdd594
# the same with a claim that is one step too high (more.rlg) has to be refused
```

The goal in these checks is game mode 2 (`0770`) in world 8 (`075F` = 7), at any level. So the
bound will hold for every kind of finish.

## What is in the folder

| Folder | What |
| --- | --- |
| [facts](facts/) | what the game's program does, byte by byte, as far as the pieces need it |
| [notes](notes/) | the working plan and the table of borders between the pieces, as they are |
| [outdoors-1](outdoors-1/), [outdoors-2](outdoors-2/), [bonus-room](bonus-room/), [castle](castle/), [joints](joints/) | per piece: state, open questions, writer, settings, scripts |

The facts and notes are working notes, copied as they are. In them and in the scripts `$WORK`,
`$BOOKS`, `$TOOLS`, `$ROM` and `$TMP` stand for folders on our own machines. Not everything they
name is here: programs that follow the game's own code closely, recorded RAM and other people's
files were left out, and the folders say where that matters. The finished settings don't need
them. Licence: as the repository.
