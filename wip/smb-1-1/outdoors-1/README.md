# O1: the first 66 columns of level 1-1 (unfinished)

State of 25 December 2026. **Nothing in this folder is proved.** There are four books that the writer has closed, all with named assumptions. One of them (f6) was given to the proved checker and refused, as it should be; the other three were not given to it. "Closed", "rows", "price", "checker" are meant as in `docs/semantics-lift.md`. Words used below: RUN = seen with real buttons, CALCULATED = by a small program, READ = read in the game's code, ARGUED, WRITER = closed by the (untrusted) writer, CHECKER = accepted by `liftcheck`.

## What O1 is meant to say
From the first step of play in 1-1, with any buttons on both controllers, every run stays inside the rows of a book until one of these ends:
- the level loader reaches column 66 (0725/0726/071F = 04/02/07), and then **0398 is not 01** (this is what the next book needs);
- Mario touches a pipe that he can enter (000E = 03), or dies (000E = 0B).

Price: only the loader counts, 24 a step: 0725 x 1536 + 0726 x 96 + 24 x ((8 - 071F) mod 4). From 01/08/00 to 04/02/07 that is 169 steps.
Start: two rows (interrupt pending or not) with loader 01/08/00, camera 0, Mario not yet placed (000E = 00). f6 and f7 start one step of play later from one row that was set by hand, not yet from the rows of the book before.

## Why 0398 is hard
0398 becomes 01 at 89A2 only if a column record of the loader is written behind too many waiting bytes: 0300 = 62 at 04/02/00, together with a block hit in row 3, 7 or B at a column that is 4 mod 16 [CALCULATED]. Up to column 65 that is only map cell 0644, a brick at column 20. So a book has to know: how many bytes can wait (score records of enemies, coins, the item), which blocks can still be hit (the camera), and when a hit block is put back.

## The plan: cuts
One book for all of O1 gets too large, so it is cut where a gate has few states. All cuts are at the end of a step (row at 8057).

| column/071F | 0725/0726/071F | 06A0 | camera | piece that starts here |
|---|---|---|---|---|
| 24/0 | 01/08/00 | 18 | 000 | a1: at most one enemy |
| 32/7 | 02/00/07 | 00 | 0A0-0A2 | b1 |
| 38/7 | 02/06/07 | 06 | 100-102 | b2: at most two enemies |
| 48/7 | 03/00/07 | 10 | 1A0-1A2 | n: no block can be hit from here on |
| 56/7 | 03/08/07 | 18 | 220-222 | c |
| 66/7 | 04/02/07 | 02 | 2C0-2C2 | end |

## What the writer has closed
f5, f6s, f6, f7 (`BOOKS.txt`): all of O1 in one book, coarse, good for trying out the joins only. Three named assumptions really cut something away in them:
1. 0398 is never 01 (`cutto 398`; it does come up at 89A2). **This is the statement itself, so these books say nothing about it.**
2. BCED (head hits a block) never with ground row B0 or C0 (0002).
3. 00B5 is not FF while Mario rises (BFF5). The checker refuses f6 here first: table 0, row 64, address BFF3.

Two more lines (0340 at 92B0, the columns 0006 at BCED) stand in the settings, but nothing was cut there in f6 and f7.

## Piece c (columns 56 to 66), not closed: what c2 to c6 showed
Here no block is in reach any more; then BCED and 0398 = 01 cannot happen at all. One named assumption is left (0340 at 92B0), and `cutto 398` as a guard.
- c2: heights of Mario in coarse groups for the enemy routines: 712,716 rows after 304 s. Head hits in the ground rows.
- c3: sums for the camera: 256 x 071A + 071C - 073D - 16 x column - g = -384 with g = 0/16/32 for 071F = 0 / 1-4 / 5-8, and 073D + f(071F) <= 23 with f(0) = -8, f(k) = 3k [READ, ARGUED]. 774,942 rows, stopped by the clock.
- c4: exact gate state as start. Stopped at AF92 ("split too large"), 646,207 rows. Mario's place (006D, 0086) was no longer tied to the camera, so the hidden block at map cell 0560 (row 60, column 00) could be hit.
- c5: that tie now survives the whole step, in one form at the end of every step (006D = 02 with 0086 = 1F-FF, 03 with 00-CD). Seen in the first 9 million steps, no full run yet.
- c6 (`settings/c6.cfg.gz`, newest): c5 plus a limit on Mario's speed below the first ground row, 256 x 009F + 0433 <= V(00CE), table in `generator/sinkv.py`. By calculation he then always lands on the second ground row (00CE = C0), and no head reaches row B0 while rising. In the run some rows at 8057 still break the limit after 9 million steps (heights B1-BD with 009F up to 05). Not understood yet.

Falling through the ground needs exactly 00CE = AF, 0416 = F8, 009F = 05, 0433 = 08. A small program that follows his height and speed finds 1,114,931 states, and this one is not among them [CALCULATED], but no invariant that a book can carry excludes it. Hence the limit above, which allows the fall and shows that it is harmless.

## Next steps
1. c6: ask the writer where the limit is lost (`BWWHY`), then a full run. Remove the assumption at 92B0.
2. Start rows of c for a Mario who is below the ground at the gate are missing; the piece before it has to show that they aren't needed, or deliver them.
3. n, b2, b1, a1 in this order. There the camera changes its page (0200 at 54/7, 0100 at the end of b1), so the camera tables need pairs (071A,071C) and (071B,071D); the generator stops with an `assert` until that is done.
4. Hits in b2 and b1: at most two enemies, so at most 51 bytes wait and 0398 is safe [CALCULATED], except if the block at 0644 is put back late. First as a named assumption, then proved with the timer 0784.
5. Final books: one run from the real gate rows, then `liftcheck`, with three controls that must fail: wrong start row, changed image, one step more.

## Traps
- `pair` in the settings is a promise that silently loses rows. `canon` + `carry` + `keep` is a relation that the writer checks.
- A relation goes over a call or a return only under the same common form. Two forms arriving at one call = no relation at all.
- A routine with one version for two groups of callers hands both groups back to everybody: `variant`.
- Third number of `psum`: 0, or every bound is rounded up to 255. A sum stays only in routines named in `pcarry`. Terms of two sums are matched by position.
- Two `sharpif` lines for one address add up as "and".
- An addition with an unknown carry, or with more than `limit` cases, gives an unknown result, and nothing warns you.
- `bondto 1 2` must be in the settings, or a wrong start is accepted too.
- Bytes that count down (0747, 0787, 012C-0131) need a `widen` line, or they cost more than half of the time.
- `closed` alone means little: look for `ASSUMED`, `table broken`, refused entries, and at the value of the sums in the rows.

## Making a book from these files
`$ROM` is your own image of the game (SHA-256 in `BOOKS.txt`). The writer runs on one core.
```sh
clang++ -std=c++20 -O3 -w -DNPS=32 -o bw writer/bw.cpp
gzip -dk settings/f7.cfg.gz settings/f6.seed.gz settings/c6.cfg.gz
BWPACK=1 BWEXITOWN=1 BWPAIRS=ok BWSTEPS=60000000 BWSEED=settings/f6.seed ./bw settings/f7.cfg "$ROM" f7.rltj
```
f7: 28 s and 811 MB on an x86-64 machine. Tried again with exactly these files on an ARM Mac: closed in 21.5 s with 337,487 rows, one more than the book in `BOOKS.txt`, so its hash is another one; the gate rows are identical. (The writer got a speed patch after f7 was made; that is probably the reason.) `f6.seed` holds the values at the main loop that f6 ended with; without start values f6 did not settle. Set your own memory limit (`ulimit -v`): a bad setting can take everything. c6: the same line with `settings/c6.cfg` and no `BWSEED`; it does not close; expect 1.4 GB after 9 million steps.
Questions to the writer: `BWWHY="8057 9F=00-04"` (why is it not known there), `BWFIND="CE:C5 0E:08"` (first row with that), `BWSAYPC=8057 BWSAYN=400` (print rows).

`generator/` is for reading: it does not run from these files alone, because it also needs the level's map, the loader's state list and value sets from other books. Change the `.cfg` by hand, or build your own lists. `$WORK` and `$BOOKS` in the scripts stand for your folders. The start rows are inside the settings (`first`, `alsofirst`). `tools/` has small programs that read the printed rows, and the calculations about the fall (`fallen*.py`, `vmax.py`).
