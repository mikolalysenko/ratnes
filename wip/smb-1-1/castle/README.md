# Piece F: from the flagpole of level 1-1 to the loading of 1-2 (not finished)

One piece of a machine-checked lower bound for level 1-1 of Super Mario Bros. (NES). Addresses and values are hex, frames and bytes decimal. A "book" is a file for ratnes' proved checker: tables, contracts of the game's routines, rows (sets of values, pairs of bytes, limits on sums) and a price (docs/semantics-lift.md). The "writer" is the search program that makes books; it is not trusted, the checker decides.
Status words: **RUN** seen on the emulator; **READ** in the game's program; **CALCULATED**; **WRITER** the book closes in the writer; **CHECKER** accepted by the proved checker. **Nothing of F is CHECKER yet.**

## What F claims
- **Start**: the waiting loop 8057 at the end of a frame in which Mario holds the pole or walks to the castle: 000E = 04 or 05, 001D = 03, 0746 = 00, 06CB = 00, 0772 = 03, 0770 = 01, 00B5 = 01, 00CE 00-B0, 009F 00-05 or FB-FF, 001B = 30 or 31, the level loader behind column 204 (the castle), any clock.
- **Ends**: 8057 at the end of the frame in which B2FD asks for the next level: 0772 = 00, 0746 = 05, 000E = 05, clock 000, 0750 = 29, 075C = 0760 = 01. No other way out: no lost life, no ending of the game.
- **Price** (at most 24 a frame): 2400(9-[07F8]) + 240(9-[07F9]) + 24(9-[07FA]); 0746: 0, 0, 0, 24, 48, 72 for 00-05; 0772: 0 for 03, else 24. So F takes at least **(clock units left at the touch) + 4 frames**, whatever the buttons. Our runs need about 280 more (walk, flag, a timer); the book doesn't claim those.

## Closed in the writer
**c17** (settings/c17.cfg): 469,037 rows, 4,193 contracts, 144 exits, 97 s, under 3,000 MB, unchanged ROM. c14 is the same with 727,190 rows (a needless split by 0014). Assumed there, **not proved**, and the checker would refuse both books for it:
1. list 1 (0300) is at most 97 long and no store reaches 0398 (word `cutto`; it cuts the stores at 863F, 89A2, 8F4A, 8F5B);
2. 0340 is small enough at 92B0 (word `assume`);
3. the castle's flag (object kind 31) sits in object place 0; in the game it can be any place 0-5;
4. the pole was touched when the loader had already drawn column 204.
The exits of c14, written by hand as start rows, were accepted by the checker in front of the next piece (loading of 1-2 up to the first control), so that seam fits.

## The limit on list 1, and why it is needed
0300 is the length of the list of tile records that the next interrupt sends to the picture; the records follow from 0301. Payments append to it: score numbers 14 bytes, colours 7, a countdown step of the clock or a firework 15. The interrupt empties it only if 0773 is not 06, so up to four frames pile up. Beyond 0340 it writes over list 2, from 0398 over a vine's byte, **from 03E4 over the blocks waiting to be put back, which would write any map cell**. Hence 0300 <= 226 always (then the list ends at 03E3).
Sum S = G(0300) + 14 for each floating number that comes due before the list is emptied + 7 if colours are due + 14 while 000E = 04; G(0) = 10, else G(v) = v. r = frames after this one until the list is emptied, told by the loader's phase 071F: 3 -> 3; 2, 7 -> 2; 1, 6 -> 1; 0, 4, 5, 8 -> 0. [CALCULATED; holds in the writer as far as the runs got]

| castle stage 0746 | r = 3 | 2 | 1 | 0 |
|---|---|---|---|---|
| 0, 1 | 152 | 152 | 152 | 152 |
| 2 and later, until the list is emptied for the first time (family casA), before / behind the flag's turn | 152/152 | 152/167 | 167/182 | 182/197 |
| 2 from then on (casB), before / behind the flag's turn | 101/106 | 106/121 | 121/136 | 136/151 |
| 3 to 5 (casB): S + 15 for each place 0-4 whose speed byte 0058+X is FE FF 00 01 02 (a firework that can still pay) + 15 if 078F lets one more be made | 226 | 226 | 226 | 226 |

226 = 136 + 6 x 15. In stage 2 one flag pays 15 bytes a frame: S rises by 15 while r falls by 1. Inside the loop over the six places (AF03-AF0E) S also has 15 for a place with kind 31 that hasn't had its turn, so nobody has to know where the flag is. Side families: `flags` (at most one 31 in 0016-001B), `fwk0-4` (a firework's speed byte is 00, 01 or 02), `rec301` (a list that isn't empty has a first byte). Place 5 must hold 30 or 31: with a sixth place for fireworks the sum would be 241.

## What the later runs showed (none of them closed)
- **c18** (no assumption left, limit for a flag in place 0): out of memory at 1.3 million rows; an enemy that is hit (E064) got a speed byte without the row knowing that it is no firework.
- **c19**: the loop over the six objects came in 56 versions (Mario's 000E, 001D, 070A times seven phases). It reads none of that: leave his classes out there.
- **c20**: the same loss at E064, then casB lost in place 1 at D2BC: the flag's turn has to be known. That led to the flag in any place (option `flag=any`, runs u1 to u4).
- **u1, u2**: rows "flag had its turn" still allowed a second flag in a later place; cured by the sum above and by splitting the six kinds into 31 | rest at AF01.
- **u3**: no limit lost and no table broken in 2.75 million steps, 647,000 rows; but the price fell by up to 96 in a frame, 24 for every place too many: "has paid" and "still to pay" were one row.
- **u4** (generator and writer as in this folder): the flag's place stays apart in the loop from stage 2 on. Again no lost limit; stopped after 2.8 million steps, 594,000 rows, 72 s, because the price still falls by 48 in one frame at stage 2: one false second payment is left, cause not found yet.

## What is open
1. The false second payment of u4, then the run to its end, without assumptions. Expected 1.0 to 1.5 million rows, up to 5,000 MB, 5 to 15 minutes.
2. Start rows in the form in which the pole piece leaves: phase of 071F x pages of 0725 ({0B, 0C} {0D, 0E} {0F} {10}), not 153 exact loader places; for pages 0B, 0C (pole touched before column 204 is drawn) the book needs the column of 06A0 beside the castle's cells, and "no kind 31 before column 204".
3. Every start row twice, interrupt pending and not pending; layout format 3; cut at 8057 with `frames 32855`, so that every start row is a gate row.
4. The pole piece has to promise: list 1 at most 138 (000E = 04) or 152 (05) while 0773 = 06, else at most A5; 001B in {30, 31}; 00CE at most B0; ground (54) in map rows 11 and 12; 03E4, 03E5 not B0.
5. The checker: F in front of the next piece; then false versions (wrong start, changed image, one frame more) that it must refuse.

## Next steps I would take
Print the rows at AF05, AF08, AF0B, AF10 of u4 with their price (`SAYPC`) and see where a row that has paid gets a second flag; ask the writer (`BWWHY`) at the first lost limit or falling price, not at the last; then point 2 with the pole piece's own exits as start rows; then the checker. If the price costs too many rows, first make the book without the clock's terms (4 frames instead of units + 4).

## Traps
- **A return joins all callers of a version.** Bytes that the routine may write come back as the union over all of them. Give the routine a version (`class` at its entry plus `variant`) for whatever the caller must not forget: height, kind, place, stage.
- A split must cover the whole way: a class ends where its address range ends, and small routines followed inside their caller (DFA1) lie outside it.
- Two rows with the same limit number are joined. Rows that must stay apart need different numbers, or a class.
- Two counters in one frame: 0746 can go 0 -> 1 (Mario, B2EE) -> 2 (flag, D30E) in the same frame. Only 0 and 1 kept apart at AF01 keep 000E = 04 away from stage 2.
- D365 ends the flag's turn, but is also called in its middle (D396, D3A2): a rule "behind the turn" at D395 is wrong for those returns.
- With sets of loader states as start rows the loader 93FC runs through all combinations (280,000 rows a version); one start row for each state: 75,000 in all.
- 009F creeps up one a frame if the pair (009F, 0433) is lost; then false hits and false deaths appear.

## Make a book
```
clang++ -std=c++20 -O3 -march=native -w -DNPS=32 -o bwc writer/bwc.cpp          # c17; writer/bwe.cpp for the newest settings
BWPACK=1 BWLONG=1 BWEXITOWN=1 BWPAIRS=ok BWLOST=9 BWSTEPS=60000000 ./bwc settings/c17.cfg $ROM c17.rltj      # about 80 to 100 s
cd generator && ./make-newest.sh u.cfg $ROM                                      # 8 s, 50 MB; then ./bwe u.cfg $ROM u.rltj
```
Set a memory limit of your own (c17 3,000 MB, the newest 5,000 MB). $ROM: Super Mario Bros. (World), 40,976 bytes, SHA-256 0b3d9e1f01ed1668205bab34d6c82b0e281456e137352e4f36a9b2cfa3b66dea. Questions to the writer: `BWWHY="PC CELL=values"`, `SAYPC=pcs` prints rows; words of the settings are read in one block of the source (search for `w=="class"`). generator/vers.py shows which class makes the versions of a routine.
**Files that are not here** (they hold recorded RAM): `loader-states.txt` and `loader-late.txt`, needed by make-newest.sh. Form: first line `step mode 71F 720 ..` (the cells in the order that generator/loadertab.py and coarse.py use: 71F-721 725-738 741-745 74E 0E7 0E8 75D 6A0-6AD), then one line a frame with their values at 8057. The first: the level loader driven through 1-1 from column 24 on; the second: the loader behind the castle with 073D held at 40, twice round all 256 pages.

## The pole in ten lines (from the neighbouring lane, for the start rows)
1. The award (B8A5) needs 00CE >= A2; tiles 24/25 are touched at the lower side point, 00CE 08-A7 [READ].
2. Longest list 1 at the award: 131 bytes if 0747 <= EF is known there; at the end of a frame 138 [CALCULATED over all orders of all payers].
3. In the castle: 136 before a clock record, 151 at the end of a frame, if at most one place holds kind 31 [CALCULATED]; with several flags digits reach 0398 [RUN from planted states].
4. No coin and no block can be hit in the frame of the award: map rows 8 and 9 hold no such tile [READ, RUN].
5. Mario's colour change (7 bytes) never meets the pole: with 000E = 04, 05 always 0747 <= EF [READ].
6. Kind 31 is made at 9866 only, when the loader draws column 204, in the first free place 0-4, or in place 5 if none is free [READ].
7. One firework at a time: 078F >= 08 + 8(2 - [0058+X]) + [00A0+X] while it lives [READ].
8. Stages: 0746 0 -> 1 (door), 1 -> 2 in the flag's turn of the same frame, first clock record a frame later.
9. Frames from a low touch to B2FD in our runs: 647 with 367 clock units (126 walk, 368 clock, 32 flag, about 120 timer) [RUN].
10. Passing over the pole isn't excluded; behind the castle the loader is a ring, so an end at page 1F is cheap (the price there is above the bound) [CALCULATED].
