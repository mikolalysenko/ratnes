# Facts about the enemy places in 1-1, ready to be read in (for lane O2)

State 18:56, final. Cells and values hex, x, camera, px and counts decimal. "Turn of X" = the call AF05 JSR C047 with that X. "Right edge" = 256*071B + 071D = camera + 255.
Labels as in the task. Tests and diary in NOTES.md, programs in src/. "Early" = 0739 at most 0B.

## 0. Your claims of 17:40 (tested with src/claims.cpp: 11,023 planted pile-ups, 98 hits with 62 waiting, 138 runs behind them, 3,424 planted hurts; everything after the planting is the game's own code)
| Claim | Verdict | Exact form |
|---|---|---|
| 1 | **True only if no item is being paid** | At BCED with 0300 = 3E, 0784 = 00, 000E = 08 and **0131 not in 27-2A**: at least four of 012C-0130 are in 27-2A (58 of 58). With 0131 in 27-2A three are enough: 29 of 40 planted cases |
| 2 | True, but U alone doesn't give it | see below |
| 3 | **False as written** (1,328 of 34,625 steps) | **For X = 0-4: 0110+X = 00 or 012C+X <= 20 + 0784** (at the end of a step; one more between DA16 and 84DB). Greatest difference seen 1F. It does the same job: at the next hit (0784 = 00) nothing in 27-2A that still pays |
| 4 | follows from 1, 2 and the corrected 3 | no second hit with 62 waiting in 8,575 planted hits behind the first |
| 5 | **False as written** if a frozen timer is there | **0110+X = 00 or 012C+X <= 0747 - CF** (0 of 188,320 steps above it) |

**Why 1 needs 0131.** 62 = 4 x 14 + 6 is the only sum, that is right. But the payer may be the item: D800/D803 set 0131 := 30, and there is NO freeze for 0039 = 02 (star, D816), 0039 = 03 (1-up, D83A) and for any item with 0756 = 02 (D827 -> D84C). Your rows at BCED allow all of it: 0131 {00-30}, 0039 {00-03}, 0756 {00-02} [WRITER, u2].
In the real map it can't happen before the first push [CALCULATED from the map cells, src/blocks.cpp]: up to column 65 there are only blocks at 16, 20-24 (row 7), 22 (row 3) and the hidden 1-up at column 64 (row 6); the only item among 16-24 is column 21 (0039 = 00; 0756 = 02 needs two items). The 1-up at x = 1024 needs the camera at 784 or more, but without a push it is at most 672 + 1F = 703 while the loader is at 65 or before.
Cheapest way for the book: tile 60 only from loader page 04 on, and "0039 = 02, 03 or 0756 = 02 only with 0725 >= 04" (main is adding pairs (0725, map cell) anyway), or count 0131 as a fifth payer in rows with 0725 <= 04.

**Why 3 and 5 are false: a cleared place keeps its timer.** C998 clears 0110+X but not 012C+X, and 84C6 leaves at once when 0110+X is 00: the timer stands still for good, for instance at 28. This is exactly what the push does: the four dead ones are suddenly more than 72 px behind the camera and D6D2 clears them.
Before the first push it can't happen [ARGUED]: a place is cleared at CAF5 (stomped goomba, 0796 = 0E: at least 22 steps after the stomp), D6D2 (72 px left of the picture: at least 19 steps at 3 px) or EBA6 (fallen out below). RUN: 1,778 clearings in 1.67 million states, none with a timer of 27 or more.
**Why 1A is too small in 3: a dead goomba can be paid for twice.** DFC1 leaves only for states with bit 20. A stomped one (state 04) on the block that is hit in this step sees tile 23, E18E/D7BC/E018 pay again, its state becomes 22 [READ, PLANTED 515 steps]. Always in the step of the hit itself, so 30 stands against 0784 = 10. Not seen in play: of 282 payments 10 were for one that was dead before the step, all of them koopa shells late in the level.

**Claim 2.** While 0739 <= 0B: 4 timers in 27-2A, each on a place in use and dead -> U gives r = 0 (0739 = 09 or 0B) and the fifth place free. It needs "none of the four was cleared since its payment", true before the first push (above) but the book doesn't see it. If you don't get it for nothing: rows where C998 meets 012C+X >= 27 can be kept apart by the pair (0110+X = 00, 012C+X = 27-30).

## 1. Short answer to the first question
1. For C21B you need **U** (count of the places in use), not S1. S1 as written is true early, but it gives no free place: a dead enemy counts 0 there although it still fills its place (five in use, one dead with an old timer = 4).
2. **S4** is true, one line of a table (section 4).
3. **V: with 0398 = 01, X at C21B is 0 to 4**, never 5. X = 5 comes to C21B at all only with 0739 = 1D (end of the list).

## 2. Who can fill a place 0 to 4 [READ; CHECKER on the test image e67: list made by src/bookstores from the accepted book]
| at | cells | value |
|---|---|---|
| C20C (one enemy of the list) | 0F-13 | 01, old value always 00 |
| C77A (a pair of the list, loop with 06D3 = 02, 01) | 0F-13 | 01, old value always 00 |
| C99A (clear; C99C C99E clear kind and state) | 0F-14 | 00 |
| 985E (the castle's flag, loader column 204) | 0F-14 | 01 |
| BC64 (item) | 14 only | 01 |
| 99CD (pole) | 14 only | 01, 02 |
On the real image C224/B924 (vine) come on top if 0398 is 01. 06D3 is written only at C74D (:= 02) and C77F (DEC).

## 3. U, the count of places in use [ARGUED, inductive; RUN: 5.4 million early states over all runs, never above 4]
Plain form: **[000F not 0] + [0010 not 0] + [0011 not 0] + [0012 not 0] + [0013 not 0] + r(0739) + 06D3 <= 4 while 0739 <= 0B**, at AF01 and at every waiting loop.
r = 4 for 0739 = 00-04, 3 for 05-06, 2 for 07-08, 0 for 09-0C, -3 from 0D on (there the bound holds from the sets alone: 5 - 3 + 2).
- Start of play: 0F-14, 16-1B, 0739-073B, 06D3, 0110-0115, 012C-0131, 0398, 03A1 all 00 [RUN: entH.bin].
- C20C: +1, then 0739 03 -> 05, 05 -> 07 or 0B -> 0D: -1 or less. C74D (06D3 := 02): at most +2. C77A +1 and C77F -1. After the pair 07 -> 09: -2. Entries passed over (C1C8 -> C250): only r falls. C99A: -1.
- Inside C047 the bound is 5 between C20C and C261, 7 between C77A and C77F, 6 up to C261.

### U*, the form for the book (18:22; four trials with the plain form lost the bound, each for a reason you would meet too)
**Sum over X = 0-4 of ([0F+X not 0] - [16+X = 31 or 2F]) + r(0739) + 06D3 <= 4 in EVERY row at AF01, on every loader page.** It counts the places held by an enemy of the list; the castle's flag and a vine don't count.
It needs five carried pairs (0F+X, 16+X): **a free place never has kind 2F or 31**. No more than that: "a free place has kind 00" is broken for a moment at C208, C75D, C99A.
**Declare them with `canon` + `carry` + `keep`, NOT with `pair`.** `pair` is a promise: the writer prints "pair broken" and then narrows what it reads by it, so rows get lost without the book failing to close. That happened in my runs o1a and o1c (goombas in places 0 to 3 lost: worth nothing) and o1e (only the vine's rows behind C224 lost).
Four more traps on the way [WRITER, runs u1 to o1f]:
1. `psum NAME n GRID ..`: the third number has to be 0. With 1 every bound is rounded up to 255 and silently gone, and the book closes all the same.
2. Without 06D3 the writer sees a third load in the pair loop (C750-C782).
3. The plain count goes to 5 when 985E puts the castle's flag into a free place (page 0C). C047 is one contract for all pages, so that 5 comes back to page 01. A term on 0725 doesn't help, for the same reason. The kind does.
4. `pcarry` has to name EVERY routine that can reach a store to one of the cells, or the bound is lost at its return. With the kinds in the sum that includes E02D (reached through DFC1, E18E, D795, E01B). List: src/callers.py (44 routines) + 8057 AEDC AF01 C8E0 92DB 93FC.
A closed book doesn't tell you that a sum is lost: look at `used<=` in the rows (SAYPC=AF01).
All lines: w/mk.py. State in the writer: see section 8.

## 4. S4: least right edge for each place in the enemy list [ARGUED, inductive; RUN: 6.6 million states, least values seen are exactly these]
| 0739 | 00 03 | 05 | 07 | 09 0B | 0D | 0F | 11 | 13 | 15 | 17 | 19 1B | 1D |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| right edge at least (hex) | 00FF | 0130 | 0250 | 0330 | **04D0** | 04F0 | 0610 | 0680 | 0720 | 07C0 | 0800 | 0AE0 |
| camera at least | 0 | 49 | 337 | 561 | **977** | 1009 | 1297 | 1409 | 1569 | 1729 | 1793 | 2529 |
An entry at x is left behind only if x <= (right edge + 48) AND FFF0 (C1D5 on) or if x < right edge (C1C8). The camera never goes back (071A-071D only at AFD4 AFDF B03E B046, upwards).
Triples 0739/073A/073B between steps: 00/00/00 03/01/00 05/02/01 07/03/01 0B/05/01 0D/05/00 0F/06/01 11/06/00 13/07/01 15/07/00 17/07/00 17/08/01 19/08/00 1B/0B/01 1D/0B/00; inside C047 also 05/01/00 07/02/00 09/03/00 0F/05/00 13/06/00.

## 5. V: with 0398 = 01, X at C21B is 0 to 4
1. X = 5 leaves at C163 unless the list byte is FF or its row is E: 0739 = 1D or 00 (at 00 the entry is always in range and never comes to C216) [READ].
2. 0398 becomes 01 only at 89A2 with 0725/0726/071F = 04/02/00 (your READ; the book doesn't know it and writes 01 at every record). There camera = 672 + 073D **if 073D has not run over**: this is camera's S3a (needs 03A1 = 00) or your claims 1 to 4 in the corrected form. Then camera <= 828 < 977, 0739 <= 0B, U holds.
3. Nothing touches the places before the next AF01. One of 0-4 is free there; its turn: 071F = 00, entry 0B out of range below camera 977, so C1D3 -> C216 -> C21B with this X, kind 2F, 0398 = 02, in that step. If 0739 were still 03 to 09, the enemies of the list would take their turns first and the vine would come a step later. At the record it is **exactly 0B** [RUN: 3,686 of 3,686 step ends with 04/02/00, camera 690 to 703, one to three places in use; ARGUED: the camera is at 672 or more, the last entry before 0B comes into range below 561, and U leaves a free place].
PLANTED test (0398 := 01 after 2,952 real records, also with a push in the next step and with Start): always gone in the first step of play (2,949; the other 3 had no step of play), always in place 0 to 3.
Smallest form for the book: rows with 0398 = 01 live only from 89A2 to the next AF01-AF0E; split 0F-13 into {00} and the rest there; the case "all five in use" dies by U.
A vine in place 0-4 makes the count one greater from then on: keep "up to the record" and "behind it" apart, or add the term - [0398 = 02].

## 6. S1 as you wrote it
r(0739) + sum over X = 0-4 of ([000F+X not 0] - [001E+X >= 02] + [012C+X >= 27]) <= 4 early: RUN 3.05 million early states, never above 4. ARGUED before the first push: there a timer of 27 or more always stands on a place in use and dead, so S1 <= U.
For the writer it is hard: a dead one paid a second time and a frozen timer both raise it. U doesn't have these problems.

## 7. End of the list: can 0-4 all be in use when 0739 = 1D? No [ARGUED; RUN: at most 2 in use whenever 0739 was 1D, in runs of 5.3 million states in all]
0739 becomes 1D only at camera 2529 or more. Whatever was loaded before (all at x <= 2120) would have to be at x >= 2457; the stairs at column 134 (x 2144) stop everything that walks. Only a kicked shell can get past them, and only while they aren't drawn yet: at most 1 + 2 (last pair) + 1 (castle flag, 985E) = 4. So one of 0-4 is free, and X = 5 still doesn't take the vine: the first free place gets it earlier in the same loop.
All five in use does happen in real play, at 0739 = 15, 17 and 19. Not needed as long as 0398 = 01 only comes from the record of columns 64/65.

## 8. State in the writer (piece O1 = my copy of e83 + your cut 66)
Last run **o1j**: `python3 mk.py o1j.cfg cut=66 vine=1 promise=1 rec=1 list=B` in w/ (mk-o1j.py is the frozen copy), `cutto 398` is gone. Closed: 373,199 rows, 5,983 contracts, 76 s, 977 MB. Book: $BOOKS/scouts/counts/o1j.rltj.

| What | Status |
|---|---|
| U* <= 4 at every row of AF01 (155 rows), no loss anywhere | WRITER o1j (also o1e, o1h, o1i) |
| C21B with 0398 = 01: only X = 0 to 4 (5 kinds of rows, one per place) | WRITER o1j; follows from assumption 1 and the list in the ROM, without U |
| No turn on a free place 0 to 4 leaves C047 with 0398 = 01: the first free place takes the vine. Checked at every way out (C06A C0CB C163 C215 C22D C26B): only C163 has rows with 01, all with X = 5 and all in the one version of AF01 that starts with five places in use | WRITER o1j |
| 0398 is no longer 01 behind the six turns (AF10) | **OPEN, one kind of row left**: all five places in use AND place 4 already of kind 2F. U* can't exclude it, because 2F counts 0 |

**Named assumptions in o1j** (all for 0398 = 01 only):
1. AF01: 0739 = 0B. Upper side from S4 + Q + D (camera below 977), lower side see section 5.
2. C1C0, C1D5: the entry at 0B is out of range (camera below 977).
3. AF01: 0725/0726/071F = 04/02/00 (only the record of columns 64/65 writes 01).
4. The promise `pair` (a free place never has kind 2F or 31). It is broken only at C224 and B920, where a vine is being started; those rows are lost from there on. That is harmless for the lines above, since a straight line leads from C224 to INC 0398 (B941) [READ], but the book is NOT finished with it.
As in e83: row C0 at BCED.

**The row that is left** is not real: before the record nothing writes 2F into a place. In the book the 2F in place 4 comes back to pages 01 to 03 through the shared versions of AF01/C047 for 0398 = 02-FF (89A2 may write any value there). Ways out, cheapest first: (a) let 89A2 write 01 and 02-FF only at 04/02 (pair with 0725/0726, or your loader split exact there), then 2F never gets to other pages; (b) carry "2F in 16-1A only with 0398 not 00, 01": true in O1, because the next record comes behind the cut.

**What is still missing for a book that the checker takes**
- `canon` instead of the promise. Tried in o1f and o1g: 520,000 to 654,000 rows after 190 to 210 s and still growing, bound 4 not lost up to there. Try it again after (a): most of the growth came with vines on pages where there are none.
- 1,608 kinds of refused pairs (0F+X,16+X), because there is no `canon` line in the promise form.
- S4, Q, D and "one push only" as writer sums: not started. Assumptions 1 and 2 hang on them.
- The start row needs `alsofirst 0 920 {00}` as soon as `cutto 398` goes [RUN: 00 at the first step].

**Withdrawn:** o1a and o1c (promise "free place = kind 00" loses the goombas in places 0 to 3), u1 (grid 1).

## 9. Seen on the way
E01B is reached from E018 (JSR DA11) with A = 03AE, the enemy's x in the picture, not its kind [READ]. So an enemy hit by a bumped block with 03AE = 09 or 0D to 10 gets kind := 03AE AND 1 (E02B/E02D): a goomba (06) would become a koopa, 00 or 01. In 2.8 million states of play E02D was never reached [RUN], so nobody has seen it. The kinds {00, 01, 06} in your table cover it.
