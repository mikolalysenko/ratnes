# Super Mario Bros. 1-1: the lower-bound proof and what is still open

The question: how many frames after the first Start press does *Super Mario Bros.* (World, NTSC)
need at least until it shows its ending, whatever both players press in every CPU cycle?

State of 30 December 2026:

- **Checked: at least 1,803 frames** ([what was checked](../../docs/optimality.md#the-1803-frame-check)).
  The proof follows everything the game can do from the first Start press through all of World 1-1
  until the player controls Mario in 1-2: play, the pipe and the bonus room, lost lives, falling, the
  restart half way, game over, the title screen, the flagpole, the castle and the screens before 1-2.
  It counts the game clock as well.
- **Fastest known finish: 3,389 frames**, [Elián’s replay](../../docs/optimality.md#the-3389-frame-replay).
  That leaves 1,586 frames between the two.
- **Proved on their own, not yet part of the 1,803:** [the first two sections of 1-2](../smb-1-2/), at
  least 32 frames, for every size of Mario.
- **Not proved:** that the ending can't be shown in 1-1 at all, however long one plays there. In the
  first 1,803 frames it can't.

If you find a mistake, or want to take one of the open parts, please say so in
[issue #25](https://github.com/mikolalysenko/ratnes/issues/25) or open a pull request.

## How it goes on

| Chain | From the first Start press to | Counts | Frames | State |
| --- | --- | --- | ---: | --- |
| 1 | the flagpole’s column has been drawn | the drawing of the level | 769 | **accepted** |
| 2 | control in 1-2 | the same, the castle and the screens before 1-2 | 1,421 | **accepted** |
| 3 | control in 1-2 | the same and the game clock | 1,803 | **accepted** |
| 4 | control in 1-2 | the same and Mario’s position until the pipe is behind him (columns 24 to 78) | about 2,000 | calculated; the first four of ten outdoor sections are accepted one by one, two more are written |
| 5 | control in 1-2 | the same and Mario’s position in all of 1-1 | about 2,200 | calculated; behind column 78 the camera can jump ahead of him, and that isn’t solved yet |
| 6 | the middle of 1-2 | Mario’s position in 1-2 as well | up to about 360 more | calculated; the first sections are being written |

Only the first three numbers are proved. The others are calculated from the books that exist or are
planned, and can still change. Behind control in 1-2 the same work starts again for 1-2.

## How the proof is put together

**The pieces.** One table that is true for the whole level would say too little about any single
moment. So the way is cut into pieces. In front stands a list of 112,347 situations: from power-on
through the title to the first moment of play, and the black screens after a lost life. Behind it
come 58 **books of contracts** with 27 million rows. A book says for every instruction that the
game can reach in its stretch which values each byte can have, whatever is pressed on the two
controllers.

| Stretch | Books | Rows |
| --- | ---: | ---: |
| loading the level, at its beginning and at the halfway point | 4 | 14,552 |
| outdoors, map columns 24 to 56 | 7 | 4,206,636 |
| outdoors, columns 56 to 66, where the pipe stands | 1 | 420,812 |
| outdoors, columns 66 to 198 | 6 | 5,559,269 |
| outdoors, column 198 and later: the flagpole and the ground behind it | 3 | 4,248,007 |
| the pipe, the bonus room and the way back up | 10 | 2,350,168 |
| lost lives: enemies, the clock, falling, and where play begins again | 11 | 5,449,935 |
| the flagpole and the castle | 8 | 4,172,116 |
| the screens and the short scene before 1-2 | 8 | 1,022,490 |

**The price.** Every book also carries a price: the number of frames that are still needed at
least. No frame can lower it by more than one. Outdoors it follows from the drawing of the level: the
game draws at most one column of 16 pixels in four frames, however fast Mario is. In the pipe, the
bonus room, the castle and on the screens before 1-2 it follows from what the game waits for there. The
game clock is a part of it: every unit that is still on the clock costs one frame behind the castle, and
a unit that is gone took 24 frames.

**The borders.** Where one book ends, others begin. Each of the 777,661 ways out has to fit a start
row of the next book as a whole: the values of every byte, the values that belong together, and
every limit on a sum. The next book must also promise at least as many frames as the price at the
border still counts on. The checker compares all of them and assumes nothing. A way may lead back,
after a lost life for example. That is no circle, because every frame on it counts.

**The ends.** In two places a way may end without a further promise. The first is the moment at
which the player controls Mario in 1-2. The second is a fall more than a hundred screens deep. Such a
fall takes thousands of frames, so it has no influence on the number.

**Who checks.** The programs that write the books prove nothing. Only `liftcheck` counts, whose
correctness is proved in this repository. It reads the finished files and accepts them only if no
instruction leads out of the tables and no frame pays more than the price allows. The format is
described in [docs/semantics-lift.md](../../docs/semantics-lift.md): "Several books that share a
table", "Sums" and "Gates".

**False versions.** A mistake in making the books can only lead to a refusal. But a file could still
claim something other than we think. So the checker also gets copies with one deliberate mistake
each, and has to refuse them at the place of the mistake. For the joined file these were nine: the
whole claim one frame higher, two books that promise one frame too many, three wrong bytes in start
rows, and three games with one changed instruction. The checker refused every one at the place of
the mistake. Most books had such tests of their own before they were joined, from 2 to 57.

## Where the 1,803 frames come from

The cheapest way that the books can’t rule out:

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of the level |
| 2 | 154 | first pictures of the level |
| 130 | 284 | outdoors until column 56 has been drawn |
| 47 | 331 | sinking into the pipe |
| 41 | 372 | loading the bonus room |
| 210 | 582 | bonus room, until he is through the side pipe |
| 25 | 607 | loading the part of the level behind the pipe |
| 96 | 703 | coming up out of the pipe |
| 57 | 760 | outdoors until the flagpole’s column has been drawn |
| 3 | 763 | the touch of the pole, the slide and the walk into the castle: hardly counted yet |
| 392 | 1,155 | the clock counts down to zero, 391 units are left on this way |
| 107 | 1,262 | the wait in the castle |
| 147 | 1,409 | the black screen with the name of the level |
| 17 | 1,426 | loading the short scene before 1-2 |
| 335 | 1,761 | the short scene: Mario walks to the pipe and goes in |
| 24 | 1,785 | loading the map of 1-2 |
| 18 | 1,803 | first pictures of 1-2, until the player controls Mario |

The parts before the castle count a little less than in the 1,421-frame proof, because there one part
in 24 of every frame goes to the clock. The books don’t use how far Mario really is, so this way goes
"at once" into the pipe when column 56 has been drawn. In the fastest known run the pole is touched
in frame 1,376 and control in 1-2 comes in frame 2,567.

## The two hard places

**The drawing list.** The game keeps a list of bytes to be drawn. Scores, coins, hit blocks and the
clock add to it. If it gets too long it runs over other bytes, and the game could leave its normal
course. So the books have to know how much can wait at any moment. That is why they are cut into so
many pieces, and why they carry limits on sums.

**Blocks that are put back late.** A block that was hit is written back into the map a moment later.
The map holds only 32 columns. If a block came back after its place had been drawn anew, a brick
would hang in the air where the level has none. [This page](outdoors-1/put-back.md) shows why that
can’t happen.

## What would help most

1. **A price on Mario’s position.** The drawing allows 4 pixels a frame, Mario runs 2.5 at most. This
   is where most of the missing frames before the flagpole are.
2. **World 1-2.** The first two sections are done for every size of Mario. Everything behind column
   32 is open. The [page](../smb-1-2/) says what is known.
3. **A critical look at the [facts](facts/).** Statements are marked: *READ* (from the program), *RUN*
   (seen in play), *PLANTED* (tried from an altered state), *CALCULATED*, *ARGUED*, *CHECKER*
   (accepted by `liftcheck`).
4. **A faster run.** The gap closes from both sides.

## Checking

You need your own dump of the cartridge: `Super Mario Bros. (World).nes`, PRG SHA-256
`5374abb64cfb9b5d961856c60166cedc55859164cf2b8867730e144fa2bdd594`. No ROM data is in this folder
or in the release.

The [record of the 1,803-frame check](checkpoints/1803.json) has the names, sizes and SHA-256 of all
files, the commands and the results. The files themselves are kept privately so far.

The release [`smb-1-1-wip-2026-12-25`](https://github.com/mikolalysenko/ratnes/releases/tag/smb-1-1-wip-2026-12-25)
has the books as they were on 25 December, together with the `liftcheck` that accepted them (Linux,
x86-64). Most books of the 1,803-frame proof are newer. To check a piece from the release:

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
bound holds for every kind of finish.

## What is in the folder

| Folder | What |
| --- | --- |
| [checkpoints](checkpoints/) | the records of the checked bounds, and a tool that compares and replays them |
| [facts](facts/) | what the game’s program does, byte by byte, as far as the pieces need it |
| [castle/pole-to-1-2.md](castle/pole-to-1-2.md) | from the flagpole to control in 1-2 |
| [notes](notes/), [outdoors-1](outdoors-1/), [outdoors-2](outdoors-2/), [bonus-room](bonus-room/), [castle](castle/), [joints](joints/) | plan, settings, writers and open questions **as they were on 25 December**. All of the pieces in them that belong to chains 1 to 3 have been closed since then |

The facts and notes are working notes, copied as they are. In them and in the scripts `$WORK`,
`$BOOKS`, `$TOOLS`, `$ROM` and `$TMP` stand for folders on our own machines. Not everything they
name is here: programs that follow the game’s own code closely, recorded RAM and other people’s
files were left out, and the folders say where that matters. The finished settings don’t need
them. Licence: as the repository.
