# Super Mario Bros. 1-1: the lower-bound proof and what is still open

The question: how many frames after the first Start press does *Super Mario Bros.* (World, NTSC)
need at least until it shows its ending, whatever both players press in every CPU cycle?

As the ending counts the moment when the game enters its final mode in world 8 (`$0770 = 02` together with
`$075F = 07`), on any level. The closing text comes later. The console starts with cleared memory, has standard
controllers and is never reset ([the exact statement](../../docs/optimality.md#the-statement)).

Updated 2 January 2027.

- **Checked: at least 2,329 frames** ([what was checked](../../docs/optimality.md#the-2329-frame-check)).
  The proof follows everything the game can do from the first Start press through all of World 1-1
  and on into 1-2, until Mario is at x 623 there, including play, the pipe and the bonus room,
  lost lives, falling, the restart half way, game over, the title screen, the flagpole, the castle and
  the screens before 1-2. It counts the game clock and how far Mario is: until x 1,088
  of 1-1, in the bonus room and behind the pipe for those who take it, and again in 1-2.
- **Fastest known finish: 3,389 frames**, [Elián’s replay](../../docs/optimality.md#the-3389-frame-replay).
  That leaves 1,060 frames between the two.
- **Checked: no ending before frame 5,839 unless 1-1 was finished before**
  ([what was checked](../../docs/optimality.md#no-ending-before-world-1-1-is-finished-for-5839-frames)).
  So a shortcut out of 1-1, known or not, can't beat the fastest known finish. This was checked on a
  copy of the game in which 1-1 can't be finished; a short argument carries it over to the real game.
- **Not proved:** that the ending can't be shown in 1-1 at all, however long one plays there. For
  "never" two things are missing: falls deeper than 126 screens, and a theorem that speaks of all
  frames and not only of the first N.

If you find a mistake, or want to take one of the open parts, please say so in
[issue #25](https://github.com/mikolalysenko/ratnes/issues/25) or open a pull request.

## How it goes on

| Chain | From the first Start press to | Counts | Frames | State |
| --- | --- | --- | ---: | --- |
| 1 | the flagpole’s column has been drawn | the drawing of the level | 769 | **accepted** |
| 2 | control in 1-2 | the same, the castle and the screens before 1-2 | 1,421 | **accepted** |
| 3 | control in 1-2 | the same and the game clock | 1,803 | **accepted** |
| 4 | column 32 of 1-2 | the same, Mario’s position until column 66 of 1-1, and for most touches of the pole the flag on the castle | 1,965 | **accepted** |
| 5 | column 32 of 1-2 | the same, with Mario’s position until column 76 of 1-1 | 2,020 | **accepted** |
| 6 | column 32 of 1-2 | the same and Mario’s position in 1-2 | 2,051 | **accepted** |
| 7 | column 42 of 1-2 | the same, four sections further | 2,115 | **accepted** |
| 8 | x 512 in 1-2 | the same, two sections further, and the way back from the title screen | 2,192 | **accepted** |
| 9 | x 512 in 1-2 | the same, with Mario’s position until x 1,024 on the ground, and on the way through the pipe also in the fall into the bonus room and behind the pipe | 2,214 | **accepted** |
| 10 | x 512 in 1-2 | the same, with Mario’s position until x 1,088 on the ground | 2,239 | **accepted** |
| 11 | x 512 in 1-2 | the same, and that Mario starts from rest in 1-1 | 2,251 | **accepted** |
| 12 | x 512 in 1-2 | the same, and that he starts from rest in 1-2 as well | 2,275 | **accepted** |
| 13 | x 623 in 1-2 | follow the first two goombas and the lost lives farther | 2,319 | **accepted** |
| 14 | x 623 in 1-2 | charge the first moves more precisely and count the wait for the next interrupt | 2,321 | **accepted** |
| 15 | x 623 in 1-2 | charge a little more for horizontal movement in eight sections of 1-1 | 2,322 | **accepted** |
| 16 | x 623 in 1-2 | charge idle time in eleven sections and use whole-frame obligations | 2,329 | **accepted** |
| 17 | farther over the ground in 1-1 | use Mario's position past x 1,088 | up to about 110 more | in progress |

The first 16 bounds are proved. The amount in the last row is an estimate.

There are two ways through 1-1, over the ground and through the pipe. The proof lets the flagpole be
touched after 1,048 frames on the first and after 1,154 on the second. The bound follows the way that ends
sooner, so it only rises when both do. Now it waits for the way over the ground.

**The way through the pipe: in the proof.** Mario’s position counts now in the fall into the bonus room, on
the walk to its side pipe, and behind the pipe up to the flagpole. In the pipes and while the game loads,
its own counters set the price. This way alone would allow a bound of about 2,390.

**The way over the ground: in a new form.** Until x 1,088 his position counts already. Behind it a block
that he hits can make the picture jump ahead, and when he stands at its left edge then, it takes him
along. In the form that we had used so far our own program could close the first section with such jumps.
But for the rest of the way we have given that form up. It doesn’t say exactly where the blocks are. So he
could hit one anywhere, and the picture could run far ahead of the drawing of the level. That way the last
section can’t be joined to the flagpole, and the files get too large for the checker.

In the new form three things are known from the first section on: the exact map, the kind, height and
speed of the enemies, and that he is never below the ground. The sections have even become a little
smaller, and it no longer matters how many enemies there are. The checker has accepted the first ten, each
on its own, up to column 76 (1 January). Every way out of one fits into the next, except for some in front
of the tenth, where he is behind x 1,024 already. The pits, the stairs and the blocks behind column 76 are
still open. This is the hardest open part of 1-1.

**Simpler, and begun this morning: a flat 3 pixels a frame.** Before the flagpole, and unless a block
pushes the picture ahead, Mario never moves more than 3 pixels in a frame. If the proof counts only that, it
has to know nothing about heights, blocks, pits or enemies, only where he, the picture and the drawing are. That is less exact than
2.5 pixels, but it would do for the whole way to the flagpole. The checker has accepted two sections in
this form, each on its own (1 January). But they can’t be joined to the older sections behind them yet: in
this form the drawing of the level may fall far behind the picture, and the older ones don’t allow that. So
the sections will be cut at other places.

**The start from rest: in the proof for both levels.** In 1-1 a small section for the first 21 frames
after Mario gets control knows how fast he can be by then. That brought nearly 12 frames. In 1-2 he falls from
the top of the picture first and can hardly speed up before he lands; there the same step brought about 24.

**Farther into 1-2.** The proof now reaches x 623 on the first life. The next
work is to continue play from there and follow the cases where Mario loses a life early.
See the [page on 1-2](../smb-1-2/).

**From the flagpole into the castle: accepted on their own, but not counting yet.** The slide takes 48
frames at least, the walk to the castle 57. But the books in front of them still allow a touch near the
foot of the pole, and from there the way into the castle begins after 2 frames. So the sections in front
of the pole have to know how high up he is. On the way through the pipe the first five of them do and are
accepted. Two are missing, and they also have to show that he can’t get past the pole.

## How the 2,275-frame proof is put together

**The pieces.** One table that is true for the whole level would say too little about any single
moment. So the way is cut into pieces. In front stand two lists of situations:
161,186 from power-on until the level begins, 152 frames after the first Start press, and 112,347 for
the title screen, the start of the level and the black screens after a lost life. Behind them
come 107 **books of contracts** with 59 million rows. A book says for every instruction that the
game can reach in its stretch which values each byte can have, whatever is pressed on the two
controllers.

| Stretch | Books | Rows |
| --- | ---: | ---: |
| loading the level, at its beginning and at the halfway point, and where play begins again after a lost life | 7 | 21,805 |
| outdoors, map columns 24 to 56 | 9 | 6,605,548 |
| outdoors, columns 56 to 66, where the pipe stands | 1 | 553,859 |
| outdoors, columns 66 to 198 | 8 | 7,735,217 |
| outdoors, column 198 and later: the flagpole and the ground behind it | 3 | 4,248,007 |
| the pipe, the bonus room and the way back up | 11 | 2,842,452 |
| behind the pipe up to the flagpole | 5 | 7,516,557 |
| lost lives in 1-1: enemies, the clock and falling | 14 | 6,929,572 |
| the flagpole and the castle | 15 | 8,108,804 |
| the screens and the short scene before 1-2 | 8 | 1,022,490 |
| 1-2 until Mario is at x 512, and lost lives there | 18 | 12,397,942 |
| the screens after a lost life in 1-2, until control again | 8 | 760,915 |

**The price.** Every book also carries a price: the number of frames that are still needed at
least. No frame can lower it by more than one. Until x 1,088 of 1-1, in the bonus room, behind the
pipe and again in 1-2, it follows from Mario’s own position: he runs at most 2.5 pixels a frame. In the rest of 1-1 it follows from the drawing
of the level: the game draws at most one column of 16 pixels in four frames, however fast Mario is. In the pipe, the
bonus room, the castle and on the screens before 1-2 it follows from what the game waits for there. The
game clock is a part of it: every unit that is still on the clock costs one frame behind the castle, and
a unit that is gone took 24 frames.

**The borders.** Where one book ends, others begin. Each of the 1,492,747 ways out has to fit a start
row of the next book as a whole: the values of every byte, the values that belong together, and
every limit on a sum. The next book must also promise at least as many frames as the price at the
border still counts on. The checker compares all of them and assumes nothing. A way may lead back,
after a lost life for example. That is no circle, because every frame on it counts.

**The ends.** In four places a way may end without a further promise: where Mario is at x 512 in 1-2;
where the player controls him again after a life lost in 1-2, at least 271 frames after the hit; where
the fall after a hit in 1-2 isn’t over 254 frames after it; and in a fall in 1-1 more than a hundred
screens deep. Such a fall takes thousands of frames, so it has no influence on the number.

**Who checks.** The programs that write the books prove nothing. Only `liftcheck` counts, whose
correctness is proved in this repository. It reads the finished files and accepts them only if no
instruction leads out of the tables and no frame pays more than the price allows. The format is
described in [docs/semantics-lift.md](../../docs/semantics-lift.md): "Several books that share a
table", "Sums" and "Gates".

**False versions.** A mistake in making the books can only lead to a refusal. But a file could still
claim something other than we think. So the checker also gets copies with one deliberate mistake
each, and has to refuse them at the place of the mistake. For the joined file of 2,214 frames
there were 49: the whole claim one frame higher, 20 books that promise one frame too many, 21 wrong bytes
in start rows, four games with one changed instruction, one of them three times with other books in front,
and a situation behind the title screen that assumes too much. For the file of 2,239 frames nine more were
made: the whole claim one frame higher, a changed starting fact, and seven for the new book and its borders.
For the file of 2,251 frames there are eight more, made in the same way, and for the one of 2,275 seven. The
checker refused all 73, 68 of them at the place that we had predicted and five at another place of the same
kind. Most books had such tests of their own before they were joined, from 2 to 57.

## Where the 2,275 frames come from

The cheapest way that the books can’t rule out:

| Frames | Sum | Part |
| ---: | ---: | --- |
| 152 | 152 | first Start press to the start of the level |
| 2 | 154 | first pictures of the level |
| 22 | 176 | the start from rest: one picture until he gets control, then 21 in which the books know how fast he can be by then |
| 312 | 488 | outdoors until column 76 has been drawn; Mario’s position counts here |
| 89 | 577 | on over the ground until Mario is at x 1,088; his position counts here too. Column 85 is the last one that can be drawn by then |
| 223 | 800 | over the ground until column 142 has been drawn; from x 1,088 on only the drawing counts |
| 225 | 1,025 | the same until the flagpole’s column has been drawn |
| 23 | 1,048 | until the touch of the pole, at a place where the books don’t know how high the castle’s flag stands |
| 367 | 1,415 | the clock counts down to zero, 363 units are left on this way; the slide and the walk into the castle are hardly counted yet |
| 106 | 1,521 | the wait in the castle |
| 147 | 1,668 | the black screen with the name of the level |
| 17 | 1,685 | loading the short scene before 1-2 |
| 335 | 2,020 | the short scene: Mario walks to the pipe and goes in |
| 24 | 2,044 | loading the map of 1-2 |
| 18 | 2,062 | first pictures of 1-2, until the player controls Mario |
| 33 | 2,095 | the start from rest in 1-2: he falls from the top of the picture, and the books know how fast he can be by then. New in this proof |
| 180 | 2,275 | 1-2 until Mario is at x 512; his position counts here |

New in this proof is the line before the last. Before, Mario could run at his highest speed from the
first picture of 1-2 on. But there he starts from rest at the top of the picture and falls, whatever is
pressed, and in the air he can hardly speed up. Now a book of its own knows that: in the first 33 frames
he comes at most 21 pixels forward, before it was 82. That is worth a little more than 24 frames.

Up to x 1,088 every pixel that he still has to go costs three eighths of a frame; at his highest speed
he needs two fifths. Behind it the books don’t use his position on the ground yet. A column costs four
frames there, and at his highest speed he needs more than six. Until the flagpole’s column 113 more
columns have to appear. The last one is there after the first of its four frames, and all sums are
rounded down, so that makes 448. On the way through the pipe his position counts in the bonus room and
behind the pipe up to the flagpole; there the earliest touch of the pole is frame 1,154. In the fastest
known run the pole is touched in frame 1,376 and control in 1-2 comes in frame 2,567.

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

1. **A price on Mario’s position behind x 1,088.** The drawing allows 4 pixels a frame, Mario runs
   2.5 at most. This is where most of the missing frames before the flagpole are.
2. **World 1-2.** The current proof ends at x 623 on the first life. Early falls and the return
   to play after a lost life also need continuations. The [page](../smb-1-2/) says what is known.
3. **A critical look at the [facts](facts/).** Statements are marked: *READ* (from the program), *RUN*
   (seen in play), *PLANTED* (tried from an altered state), *CALCULATED*, *ARGUED*, *CHECKER*
   (accepted by `liftcheck`).
4. **A faster run.** The gap closes from both sides.

## Checking

You need your own dump of the cartridge: `Super Mario Bros. (World).nes`, an iNES file. Its program part, the
32,768 bytes behind the header of 16 bytes, has the SHA-256
`5374abb64cfb9b5d961856c60166cedc55859164cf2b8867730e144fa2bdd594`. No ROM data is in this folder
or in the releases.

The [newer records](checkpoints/) identify privately held files.
The [record of the 2,275-frame check](checkpoints/2275.json) has the names, sizes and SHA-256 of all
files, the commands and the results. The files themselves are in the release
[`smb-proof-2275`](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2275), together with
the proved checker. Load both archives into one folder; unpacked they take about 6 GB. On Linux on x86-64 with Python 3.9, `zstd` and 6 GB of memory for the checker (with 6 threads; more need more):

```sh
tar --zstd -xf checker-2275.tar.zst && tar --zstd -xf proof-2275.tar.zst
cd checker-2275
python3 -B replay.py 2275 --packet ../proof-2275 --checker ./liftcheck --image /path/to/your.nes --threads 6
```

This compares every file with the record. Then it checks the claim, the claim one frame higher and
a changed starting fact; the last two have to be refused. The first took 35 minutes and the second 2 seconds,
with 6 threads on a small server. At the end stands `Claim and both controls matched`. Without `--threads` the
tool uses all cores, at most 14; that is faster and needs more memory.

The statement about 1-1 has its own [record](checkpoints/unfinished/5839.json) and its own release,
[`smb-proof-1-1-5839`](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-1-1-5839). It is checked in the same way, with `5839 --unfinished` in place of
`2275` and the `liftcheck` from that release. The tool makes the changed copy from your own file.

The release [`smb-1-1-wip-2026-12-25`](https://github.com/mikolalysenko/ratnes/releases/tag/smb-1-1-wip-2026-12-25)
has the books as they were on 25 December, together with the `liftcheck` that accepted them (Linux,
x86-64). Most books of the 2,275-frame proof are newer. To check one of those older pieces:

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
bound holds for a finish on any level, and not only for one in 8-4.

## What is in the folder

| Folder | What |
| --- | --- |
| [checkpoints](checkpoints/) | the records of the checked bounds, and a tool that compares and replays them |
| [facts](facts/) | what the game’s program does, byte by byte, as far as the pieces need it |
| [castle/pole-to-1-2.md](castle/pole-to-1-2.md) | from the flagpole to control in 1-2 |
| [notes](notes/), [outdoors-1](outdoors-1/), [outdoors-2](outdoors-2/), [bonus-room](bonus-room/), [castle](castle/), [joints](joints/) | plan, settings, writers and open questions **as they were on 25 December**. All of the pieces in them that belong to chains 1 to 12 have been closed since then |

The facts and notes are working notes, copied as they are. In them and in the scripts `$WORK`,
`$BOOKS`, `$TOOLS`, `$ROM` and `$TMP` stand for folders on our own machines. Not everything they
name is here: programs that follow the game’s own code closely, recorded RAM and other people’s
files were left out, and the folders say where that matters. The finished settings don’t need
them. Licence: as the repository.
