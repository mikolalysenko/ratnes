# FACTS (piece "camera"): camera, loader, 073D, exits. For lane O2 and main

24 December 2026. Labels: RUN, PLANTED, CALCULATED, READ, ARGUED. Cells and values hex, px, columns and sums decimal.
L = 16*0725 + 0726. g = 0, 16, 32 for 071F = 0, 1-4, 5-8.

**18:36, for main and lane O2: DONE, the ways out know the loader [WRITER, x7p, closed: 847,959 rows, 7,349 contracts, 174 s, 1,632 MB, on e83 with main's price; nothing broken except the known 0398 = 01 at 89A2 and ASSUMED C0 at BCED].**
| End of the step (rows at AF92) | 0725 | lowest 0726 | Q at least, by the sets of the row | Steps from control (Q = 96), 23/24 of the way |
|---|---|---|---|---|
| 000E = 04 or 05 (pole) | 0C, 0D-0E, 0F, 10 | 06 | 794 | 669 |
| 000E = 03 (pipe) | 03, 04, 05-06 and up | 09 | 230 | 129 |
Before (e83, main's p6) both ends stood with every page from 01 on, so they were worth nothing. The clock's units come on top (price terms of 07F8-07FA, 0787).
**The start row must not allow 000E = 03**: e83's start set E = 0,3,6-C has it, and then "pipe touched" is true on page 01 in the start row itself. In the real chain 000E = 00 there.
- **To take it over: `python3 w/apply_exits.py YOUR-coarse.py NEW-coarse.py`, then option `exits=1`** (with a2 below 2 also `sets=75:0|4,5|3|1-2,6-FF`). It fits e83's generator and lane O2's of 18:10 [tried with a2=3 and cut=66: without `exits=1` byte for byte his settings; with it 2.5 million steps on the Mini, 210,712 rows, nothing broken, no row at DE75; not run to the end].
- What it does: (1) hits only on the 103 cells that ever hold a tile that can be hit, that tile apart from the others in the head test, 03E4/03E5 exact at BEDD-BEF4: no 10 11 24 25 is ever remembered or put back (p11's break at BD41 is gone). (2) The pole's cells 0506-0596 and the pipe's 064A stay in the rows, 00 until drawn; they must be taken out of BOTH `forget` lines (e0.cfg has one of its own). (3) versions by the list position 072C (00-11 | 12-5F | 60-FF) for B04A B069 B0E9 B233 B245 B269 B273 DC64 E3E8 E3E9 E3EC E3F0. (4) E007 (an enemy on a bumped block, tile 23, clears the cell) is kept off these eleven cells: classes for 0006 {06 | DA | rest} and 0002 from the tile read of test 15 to E007, tile 23 apart at E1B5. (5) for a2 below 2: versions by 000E (03 | 04, 05 | rest) for C047 C8E0 BC85 D853 AF01 B855, which run behind Mario's part and may write 000E.
- Every fact it uses, tested at the end of every step [RUN and PLANTED, src/exits.cpp, 149 recordings and random buttons]: 2,044,618 states with real buttons and 2,174,823 with 17,296 planted pushes and 3,581 hurts: 24/25 with 072C below 60: never; 11 in 064A with 072C below 12: never; 23 in the eleven cells or outside the 103: never; a waiting block outside the 103 or with a tile 10 11 24 25: never; pole touched 606 times, lowest 072C 62; pipe 140 times, lowest 16.
- Cost: + 265,000 rows on e83 (582,492), of these C047 about + 75,000 (versions by 000E, which lane O2's newer books pay anyway) and E3F0 about + 125,000. In E3F0 four older forms of the entry row stay side by side; why is not clear to me, a cure there would save about 90,000 rows.
- The book: $BOOKS/cam-one-one/x7p.rltj (and -gate); settings again with `w/mk.sh x7 exits=1 "sets=75:0|4,5|3|1-2,6-FF"` and `python3 w/addprice.py w/x7.cfg w/x7p.cfg clock`.
- For the cut at column 66: O2 (from 66 on) needs only the pole's cells and the class 60; the pipe's touch there has Q >= 264 anyway. O1 needs 064A and the class 12, and there the pole can't be touched.

## S3c. The loader relation with at most one stray push before column 65 (for lane O2, NEWS 17:40) [ARGUED + RUN]

Statement (decimal unless marked): as long as at most ONE block hit has left 03A1 = y with y at most 128 (80 hex) and that push has counted once, then at the end of every step, whatever 071F and the buttons are,
256*071A + 071C - 073D - 256*0725 - 16*0726 - g = -384 exactly (g = 0, 16, 32 for 071F = 0, 1-4, 5-8),
073D + 3*071F <= 151 for 071F = 1-8 and 073D <= 159 (9F hex) for 071F = 0; 073D never runs over at AFCC.
So the camera at 89A2 is at most 672 + 156 = 828 as you say, and the loader goes on at every step (it rests only for 073D = 00-1F and A0-FF, sign test at AF80).

Reason, all writers of 071A 071C 073D 0725 0726 071F:
1. AFC4-AFD8 adds the same number w (06FF + 03A1) to 073D and to 071C/071A. The relation can only break by a carry at AFCC (073D has no page) [READ].
2. AF87 takes 32 off 073D when 071F goes 0 -> 8 (g 0 -> 32); 92E5/92E8 count the column up when 071F goes 5 -> 4 and 1 -> 0 (g falls by 16 each time) [READ, list of writers complete, made from the closed book].
3. Sum h = 073D + 3*071F (071F = 1-8), 073D - 8 (071F = 0). Without a push h <= 23 (statement S3a). In one step the loader does one task: 071F p -> p-1 takes 3 off h, 1 -> 0 takes 11, and 0 -> 8 -> 7 (one step, only from 073D >= 32) takes 32 - 21 - 8 = 3; the camera adds at most 3 before it (AF93 runs before AF6F). If the loader rests (071F = 0 and 073D <= 31 at AF7E) h is at most 23 there. So h never rises above the greater of 23 and its old value, except by the push itself: h <= 23 + 128 = 151. At 071F = 0 that is 073D <= 159 < A0 hex: the loader never rests while 073D >= 32, and 159 + 3 never carries.
4. A second push or a repeated one (a hurt in the same step, 0755 >= 50 hex) would break step 3. Your points 1 to 5 exclude both; that part is yours.

Tested [RUN + PLANTED]: src/s3.cpp with PLANT = 2: 2,457 runs of random buttons on both sides of column 65 from 21,315 states of 47 recordings, in 1,202 of them one push of 01-80 hex planted at a random early step: 853,745 early and 969,894 late states, the relation holds in all of them; greatest h 147 at the end of a step, greatest 073D right after AFCC 158 (at 071F = 0, so h = 150); no carry.

## L1. The exits have to know the loader, or the price is worth nothing there (17:38, for main and lane O2)
**What is missing in the book [READ in start-s1.rltj, closed]:** the rows at DF01 (000E := 03, pipe) and DE75 (000E := 04, pole) have 0725 = 01-10 and 0726 = 00-10. So in the
book the pole can be touched in the first step, and the price (loader and clock) of that exit row is the same as at the start: the outdoor part would count 0 instead of 697 (pole) or 137 (pipe) steps. (A column is stored at 071F = 07 or 03, 92DB counts L up three steps later.)
**The facts [ARGUED through all writers, list made with counts/src/bookstores from start-s1.rltj]:**
| Cells | Tile | Only while | In 0725 alone |
|---|---|---|---|
| 0649 (row 70, column pointer D9) | 10 | L = 57 (071F = 01-03) to 89 | 03, 04, 05 |
| 064A (row 70, DA) | 11 | L = 58 (071F = 05-07) to 90 | 03, 04, 05 |
| 0506; 0516 0526 .. 0596 (column pointer 06, rows 00; 10 to 90) | 24; 25 | L = 198 (071F = 05-07) or more | 0C to 10 |
| every other cell of 0500-069F | never 10, 11, 24, 25 | | |
- DEE8 sets 000E = 03 only with 11 at one foot (0000) and 10 at the other (0001), both read in this step at E41B: so **pipe touched => L >= 58** (0725 >= 03).
- DE75 sets 000E = 04 only with 24 or 25 in A from E41B: so **pole touched => L >= 198** (0725 >= 0C).
**Why:** writers of 0500-069F in the book: 94F7 (loader, the column record: 10 and 11 only in columns 57 and 58, 24 and 25 only in 198), BD4B (23 into the hit cell), BEF4 (put-back), E007 (00).
None of the 12 cells ever holds a tile that can be hit (table tiles.txt: 00 10 61; 00 11 61; 00 24; 00 25; 0586 also 12, 0596 also 14), so BCED never runs on them (DF8F at DCD5
lets only tiles below 10/61/88/C4 through), and nothing is put back there. **And a tile that is put back is always one that could be hit (51 52 54 57 58 60 C0 C1) or C4: never 10-15, 23, 25, 61.**
**Why the book doesn't see it:** 06 and 02 (column and row of the tile that was read) are two separate sets after E41B. So BD0D may read cell 0649 or 0576 again, 03E8 gets 10-15, 25,
and BEF4 puts them anywhere. **Smallest cure:** keep the pair (0002,0006) from E41B to BD0A (a hit is possible at 103 cells: row 30: columns 00-03 0D D0-D7 D9-DE; row 60: 00;
row 70: 01 02 04 05 08 09 0A 0B 0D-0F D0 D4-D8 DE; row A0: 0D; rows B0, C0: all 32), and the pair (03E4,03E6) from BD0A to BEF4, which is there already.
Then the table of each cell = its map tiles, for the 103 cells also 23, C4 and what can be hit. After that: table pairs (0725, cell) for the 12 cells, 0725 split at E41B for A = 10, 11, 24, 25, and 0725 handed back (`readback 1829`).

**Q = 256*071A + 071C - 073D - 256*0725 - 16*0726 - g**

## S3a. As long as the loader is at column 65 or before (ready, 17:30)
**Rows:** 0725 = 01-03 any 0726; 0725 = 04 with 0726 = 00 or 01, or 0726 = 02 with 071F = 00. Only for play that began on page 0 (071A = 00).
**Needs one fact from outside: 03A1 = 00 at AF97 in these rows** (no stray column record so far). 03A1 only gets another value from a record that starts with
0340 = 43 to 60 (88B5, 898D) or from D62A (kinds 28, 2A: not in the level). That is the piece "counts": at most three payers at the blocks 16 to 24, four are needed; between column 25 and 63 there is no block.
Then, at every waiting loop (8057):
| | Statement | Form |
|---|---|---|
| a | 06FF in {00-03, FD-FF} | set; from 0057 in {00-28, D8-FF} at BF09, X = 00 (closed in `play`) |
| b | 073D + f(071F) <= 23, f(0) = -8, f(k) = 3k for k = 1 to 8 | limit on two cells. So 073D <= 1F at 071F = 00, <= 02 at 07, 05 at 06, 08 at 05, 0B at 04, 0E at 03, 11 at 02, 14 at 01 |
| c | Q = -384 | two limits, Q <= -384 and -Q <= 384 |
**So 073D never runs over there:** the greatest value stored at AFCC is 22 (= 31 + 3).

**Why (all writers, READ with stores.py):** 073D: AFCC (+y), AF87 (-20), the clearing 90DC. 071A/071C: AFDF, AFD4 (+y, the same y), 8FFE and 90DC (loading), C0A2 (castle loops). 0725/0726: 92E8, 92DB, 92E5; 9001, C099 (loading, castle loops). 071F: 92B7, 92BF.
- y is 06FF or 06FF - 1 with 06FF = 01 to 80 (AFB1-AFC1), so at most 3 by (a). An old 06FF (B33E leaves before BF09 while 070B is not 0) is one of the same values.
- AF7E/AF80: a new pair starts only with 073D = 20 to 9F. Then 073D loses exactly 20 and 071F becomes 08 in the same step: g rises by 32, Q stays.
- 071F 5 -> 4 and 1 -> 0 come with one INC 0726 (92DB): 16 more in S, 16 less in g. The other counts change nothing. 0726 = 10 becomes 00 with 0725 + 1.
- (b): a step adds at most 3 to 073D and takes one from 071F; at 071F = 00 the pair starts as soon as 073D reaches 20: 34 - 32 + 21 = 23.
- AF6F (0773 = 06: the loader rests) can't happen above the ground: 0773 is set to 06 by the loader itself (89BF), which comes later in the step, and by 8A5D (a coin in the map, bonus room); the interrupt clears it first (80DB).

**Values inside the step (for `pat`), everything else as at 8057:**
| From .. to | Q | 073D + f(071F) |
|---|---|---|
| behind AFCC .. AFD4 | -384 - y | <= 26 from here on to 92BF |
| behind AFD4 with carry .. AFDF | -384 - 256 | |
| behind AF87 .. 92B7 | -352 | 073D <= 02 |
| behind 92DB .. 92BF | -400 (at 071F = 05 and 01) | |
| behind 92E5 .. 92E8 | -144 | |
| behind 92BF | -384 | <= 23 |

**Tested:** src/s3.cpp, 47 recordings (one-one-play, gaps/s4/pads, runs/*/finished, camera_jump, left239) and random play from their states: 128,799 states with the loader at 65 or before: Q = -384 in all, (b) at most 23 (reached), 073D at most 22 behind AFCC, 03A1 = 00 at 155,119 passes of AF97 [RUN]. Once more with pushes and hurts planted behind column 65: 155,070 states, the same. Newer list (18:27, 149 recordings, random play from them): 339,320 early and 473,858 later states with real buttons only: Q = -384 in all, (b) at most 23, 073D at most 22 behind AFCC.

## S3b. Behind column 65: only one direction holds (ready, 17:30)
- **Q >= -384 in every state, whatever happens, without any other fact** [ARGUED from the same writers: 073D is written modulo 256, so a carry at AFCC only makes Q greater by 256]. Exactly: Q = -384 + 256*k, k = how often 073D has run over since the loading.
  In words: the camera is never behind the place that the loader's cells say. This is the direction that a price needs.
- **Q <= -384 is false as a general statement** [PLANTED: lane facts, rep.c; my s3.cpp with planted pushes: 1,121 of 217,091 states with k = 1; never anything but 0 and 1 there].
  It breaks when 073D is A0 or more at the start of a step and the camera goes on: the loader rests (AF80), 073D climbs to FF and runs over.
  073D gets there by two pushes less than about 53 steps apart, or by one push that is repeated (a hurt in the same step: 070B not 0, B33E keeps 06FF, AF93 adds it again while 0755 >= 50).
- What would rule it out: "never 073D + (what the next push can add) above 9F". I have no fact for that which holds in every state; the ways into it are counted, not excluded (NOTES.md). Please don't use Q <= -384 in rows behind column 65.
- Real play: one push seen (camera_jump_1-1.pad, 03A1 = 27, 073D up to 2F behind AFCC): Q = -384 all the time [RUN].

## P. The price of the whole level (Part 2 of the task, 18:03)

### P1. The simple price (loader and clock, main's, d = 24) holds in every state [ARGUED through all writers; WRITER p5, p6 (main) and x7p with exits that know the loader; RUN + PLANTED]
Q = 4*(16*0725 + 0726) + phi, phi = 0, 0, 1, 2, 3, 0, 1, 2, 3 for 071F = 0, 8, 7, 6, 5, 4, 3, 2, 1 (that is (8 - 071F) mod 4). R = 23*Q - 24*(100*07F8 + 10*07F9 + 07FA) - 0787.
**In every step of play on 1-1 up to the touch of the pole Q rises at most 1 and R at most 24.** So a step pays 24 and a stretch from Q1 to Q2 with u clock units used up takes at least (23*(Q2 - Q1) + 24*u)/24 steps.
| Cell | All writers | What they do to Q or R |
|---|---|---|
| 071F | 92B7 (:= 08), 92BF (- 1) | one task a step: 0 -> 8 -> 7, 7 -> 6, 6 -> 5: + 1 each; 5 -> 4 and 1 -> 0: phi falls by 3, the column counts + 1: together + 1; 4 -> 3 .. 2 -> 1: + 1 |
| 0726, 0725 | 92DB, 92E5, 92E8 | the column, only in the tasks 5 -> 4 and 1 -> 0; 0726 = 0F -> 00 goes with 0725 + 1 |
| 07F8 07F9 07FA | 8F75 (digits; the clock's one only from B797), 9185 918A 918E (entrance: 401) | - 1 unit (+ 24 in R) |
| 0787 | 8113 (- 1), B788 (:= 18 hex) | - 1 a step (+ 1 in R), 00 -> 18 (- 24 in R) only in the step in which a unit goes |
| digit modifiers 0133-0139 | 84FA 8F80 8F87 8F91 B78F B8A2 BC00 BC24 BE15 | cleared at 8F80 after each use, only B78F puts FF into 0139 with Y = 23 (the clock) |
AF6F calls the loader at most once a step (one caller besides the loading, 86E9). No fact about Mario, the camera or a push is used: a push only makes 073D greater, that is the loader begins the next column without waiting, and that is what the price takes for granted anyway.
**Behind the pole it does NOT hold:** in the castle the clock pays one unit a step (24) while the loader may still draw (23): R rises up to 47 a step [RUN]. Piece F must leave Q out (clock alone: 24 a step).

### P2. Tests (src/price.cpp) [RUN, PLANTED]
| States | Q a step | R a step (claim 24) |
|---|---|---|
| 47 recordings (one-one-play, s4/pads, runs): 106,565 states | at most 1 | at most 24 |
| random buttons from their states: 568,939 states | at most 1 | at most 24 |
| the same with 10,043 planted pushes (01-7F) and 2,179 planted hurts | at most 1 | at most 24 |
| newer list, 18:27: 149 recordings (also lists-check, edge_pole, plants of the other lanes), 302,750 states | at most 1 | at most 24 |
| random buttons from their states, 1,147,609 states | at most 1 | at most 24 |
Both limits are reached, so the price is as sharp as it can be. Lowest Q seen at a touch: pipe 290 (needed 233), pole 819 (edge_pole.pad; needed 793). R = 47 behind the pole also comes with real buttons (edge_pole.pad, step 2551).

### P3. The camera (a), pushes (b), the two ways (c)
**(a) Greatest camera speed [ARGUED in notes/CAMERA.md; tested by price.cpp].** Fresh 06FF: at most 2.5 px a step over any stretch (0057 at most 28 hex, 640/256; single steps 2 or 3 px), the same in jumps, in the water state, at walls and with 0785. Hurt (000E = 0A), 0747 = EF to C9: 06FF is old, at most 3 px a step for at most 39 steps, paid by the 16 steps before in which nothing moves (F0-FF). Pipe sinking 000E = 03: old 06FF too, at most 3 px a step, 48 steps, behind the touch.
**(b) Pushes (03A1 = y).** One push moves the camera by at most 128 px in one step (w = 06FF + 03A1 = 1 to 80 hex) and is repeated only with a hurt in the same step and 0755 >= 50 hex. In P1 a push is worth NOTHING. In a price on x a push is worth at most what it carries Mario along: max(0, w - d) px with d = x - camera, at most 29 px with the bytes that a real hit can leave [CALCULATED, push_all.py: ground row 11, columns 148/149/164/165], 48 px with any byte.
Two pushes are at least 19 steps apart; 62 waiting bytes need at least four payments of 14 bytes, so at most 19 pushes in the whole level, none before the pipe (camera below 561: at most three payers there) [ARGUED, counts]. A price on the camera's place itself would lose up to 128 px a push: don't use it.
**(c) The ways.** Pipe at column 57, room, page 10, pole; or straight on. In P1 the straight way costs 697 loader steps, the way through the pipe 137 + 57 + about 440 = 634. In x, counted from the pipe (x = 916) on: 858 steps straight on against 643 through the room and up, **215 more**. To make up for them pushes would have to carry Mario 561 px (2.5 px a step at 23/24); 19 pushes of at most 29 px are 551 px: not enough even if all of them were possible [CALCULATED]. So the pipe is the shorter way in both prices; only the x price needs the count of pushes.

### P4. The sum (d), every number a least number of steps
| Stretch | P1 (loader) | x price | Status |
|---|---|---|---|
| Start press -> control (P) | 152 | 152 | CHECKER |
| control -> pipe touched (Q 96 -> 233; needs both tiles 10 and 11, 11 only from Q = 233) | 137 (the book x7p shows 129 + clock) | 350 | loader: WRITER (x7p), ARGUED (L1, P1), RUN; x: CALCULATED |
| sinking 48 + loading the room 42 | 90 | 90 | sinking CALCULATED (000E = 03, 06DE = 30 hex), loading CHECKER (42) |
| room to the side pipe | 68 | 68 | CALCULATED (ROOM.md) |
| side pipe | 160 | 160 | CALCULATED (ROOM.md) |
| loading page 10 (25) + rising (96) | 121 | 121 | CALCULATED (ROOM.md) |
| page 10 -> pole touched (Q 736 -> 793) | 57 (book: 55 + clock) | 216 | loader: WRITER (x7p, page 0C, 0726 >= 06), ARGUED, RUN; x: CALCULATED, only without pushes |
| touch -> countdown | 1 (63 seen with buttons, NEWS 17:52) | 1 | ARGUED by the pole piece |
| countdown, one step a unit: 400 - (units used before, at most steps/24) | about 374 | about 360 | WRITER to come (F) |
| flag + waits to B2FD | 130 | 130 | CALCULATED (pole) |
| B2FD -> first step of control in 1-2 | 529 + p | 529 + p | CALCULATED (intro) |
| **sum** | **about 1,820** (1,880 with 63) | **about 2,180** | CALCULATED |
Straight on instead of the pipe: P1 697 instead of 634 steps from control to the pole, x 1,208 instead of 993. A lost life leads back to page 0 or 5 and costs at least the fall and the reloading (piece D).

### P5. What the x price needs in the book (second version, unit 15,360 = 24 * 640 a step)
X = 23*(256*x + 0400 + 256*(1 while x = camera - 1)) - 15360*clock - 640*0787, x = 256*006D + 0086. Eight tables: 006D 0086 0400 0787 07F8 07F9 07FA and 03AD = FF for x = camera - 1. Real buttons: at most 15,360 a step in 675,504 states (limit reached) [RUN]. With planted pushes it fails (up to 46 px in a push step, up to 123 px a step while an old push is repeated after a hurt) [PLANTED], so it can only be used where a push is excluded, that is up to column 65 (S3a/S3c): there it is worth 350 instead of 137 steps, **+ 213**.
The clamp at the left edge (B01A) needs the limit C <= x + 1 for the cells 071A 071C 006D 0086 (book-x/README.md has the tables, accepted by the checker for x up to 768: 292 frames).

## X. The 2.5 px law for Mario's place, through all writers (for the second version; 18:17) [ARGUED; RUN: 675,504 states with real buttons, limit reached]
V = 256*(256*006D + 0086) + 0400. **In every step of play before the loader has passed column 65 (no push possible, S3a/S3c) V rises by at most 640, and by at most 640 + 256 in a step that begins with x = camera - 1.**
All stores into 006D 0086 0400 and 0057, taken from a closed outdoor book (main's p11, `counts/src/bookstores`), so the list is complete for every state of piece O:
| Store | What it does | Rise of V |
|---|---|---|
| BF34 BF40 BF46 | adds 16 x 0057 (signed) | at most 640, as 0057 is at most 28 hex |
| B5ED B5F7 B60B B615 | 0057 + or - the step 0701/0702, then cut to 0456 (28, 18 or 0C) and 0450 | keeps 0057 at most 28 |
| B02C B5C0 D958 DE8E DF6D | 0057 := 00 | - |
| DF79 DF7F | push out of a wall: - 1 px, or + 1 px. + 1 only with 0057 = 00 or 80-FF (DF60) | + 1 px: at most 256, because BF09 has moved him by 0 or backwards in the same step |
| B01A B021 | edge of the picture: left x := camera, right x := camera + 240 | left: + 256 only from x = camera - 1. Mario is never further out: the camera moves only with 0755 >= 50 hex (x - camera >= 80), and a wall takes one px a step; right: V falls |
| B410 B417 | climbing (001D = 03) | not in play outdoors: 001D := 03 only at DE8x (tiles 24, 25, 26), 24/25 end piece O, 26 isn't in the map |
| DEAD DEBA | puts him beside the pole | only with 000E := 04, the end of piece O |
| 9134 9168 | beginning of the level | not in play |
What it gives: the pipe's two tiles stand in columns 57 and 58, his feet at x + 3 and x + 12, so x is 916 to 924 at the touch: (916 - 40) * 256 / 640 = 350.4, **at least 351 steps from control to the pipe** instead of 137.
What the exit row must know for that: x itself, not only the cell 0649 (x = 404 reads the same cell). x = 404 to 412 with column 57 drawn is impossible because of S3a: L >= 58 means camera = 16*L + g + 073D - 384 >= 544, and x is at least camera - 1. So the row needs the limit camera - x <= 1 (bytes 071A 071C 006D 0086) and S3 as pair or limit.
In the writer that is what `gen/book-x` already does for the four routines BF09 AF93 F1F6 DF4B (sums S, U, V, W; accepted by the checker for x up to 768 in 292 steps, but with a made-up caller, so it isn't a statement about the game yet [CHECKER for the routines only]).
