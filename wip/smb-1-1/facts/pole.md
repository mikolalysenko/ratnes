# Facts about the pole and the castle of 1-1, ready to be read in (for lane O2)

Cells and values hex, bytes / steps / columns / x decimal. Status words as in the task. Tests: src/poletest.cpp (12 recordings that finish 1-1, 3 that wait on the last stairs, random play from 22,413 of their states), src/count.py (all orders of all payers, with the true order inside a step). Newest state 24 December 2026, 18:54.

## Short answer
1. **At the award (B8A5) 0300 is at most 131, not 138**, if your limit knows one thing: 0747 is at most EF there. So nothing of the award can reach 0398 (138 would be needed, and then only the last digit, 00 or 05).
2. **In the castle 0300 is at most 136 before a clock record (D327), 137 before a number (84FD), 136 before an explosion (D2BD), 151 at the end of a step.** 0398 can only get the end mark 00. That holds with all SIX places paying a number, so nothing about shells or older numbers is needed. **It does need "at most one place holds kind 31" (F6, new at 18:26): with several of them the list runs to 255 and digits land on 0398** [PLANTED: poletest setting 2, 58,055 of 4.7 million steps].
3. 07E2 and 07E8 are only ever 00 or 05.
4. **Piece F (touch of the pole to B2FD) closes in the writer on the real image** (W), with 0300 <= 97 (hex) as a named assumption. **With the price it promises "clock units left + 4" steps** for the flag in place 0 (W2). Neither has been given to the checker.
5. **Past the pole untouched can't be excluded** in cells and values; it is cheap to close instead (X).

## C1. The count [CALCULATED, count.py, complete over all orders inside a pile-up of at most four steps; RUN + PLANTED: greatest seen 116 before a number, 108 before a clock record, 130 at the end]
| place in the step | 000E = 08 | 04 | 05, 0746 = 0-1 | 05, 0746 = 2 | 05, 0746 = 3-5 |
|---|---|---|---|---|---|
| before a hit BCED | 114 | - | - | - | - |
| before a number 84FD | 124 | 117 | 131 | 137 | 137 |
| before a clock record D327 / an explosion D2BD | - | - | - | 136 | 136 |
| before the award B8A5 | - | 131 | - | - | - |
| before the clock B792 | 132 | - | - | - | - |
| end of the step | 138 | 131 | 145 | 151 | 151 |
Four facts make it so (F1 to F3 and F6); without F1 it is 160 at the end of a step and digits reach 0398, without F2 157, without F3 more.

## F1. No hit in the step of the award: at B8A5 0784 is not 10 [ARGUED from heights; RUN]
- The award in the step of the touch needs 00CE >= A2 (B855: the flag's own way, 00D4 >= AA, takes more than 60 steps). The touch needs tile 24/25 at the LOWER side point, row (00CE + 18 - 20) / 10 = 0 to 9, so 00CE = 08 to A7. A landing in the same step makes 00CE = x0, so it isn't one.
- For 00CE = A2 to A7 the head point is in row 8 (big, + 04; swimming, + 02) or row 9 (small or crouching, + 12). No cell of rows 8 and 9 ever holds a tile that can be hit (your tiles.txt: tiles that can be hit stand in rows 3, 6, 7, 10, 11, 12 only).
- With the award in a LATER step than the touch: 000E = 04 at the start of the step, so B2A4 gives the buttons 04 or 00, B44A/B470 the speed 009F = 01 or 00 (001D = 03), and DCCD leaves without a hit for 009F >= 0. If the touch isn't seen again (001D = 02) he falls, 009F > 0 as well.

## F2. Mario's colours (85F1, 7 bytes) are never in the same pile-up as the pole [READ; RUN]
85F1 in play comes from D830 and D941 only, both go to D948, which sets 0747 := FF and 000E := 0C / 0A. He can touch the pole again only from B0E9, that is with 000E = 08 (0747 = 00, B273) or 000E = 0A with 0747 = C9 to EF (B24A). So with 000E = 04 or 05: **0747 = 00 to EF**, and 0747 only falls. As a table for the pair (000E, 0747): 04, 05 -> 00-EF.
In your limit the term h(0747) = 7 is then still unused at B8A5, so g(0300) <= 138 - 7.

## F3. Only one firework (kind 16) lives at a time [READ; RUN: 078F - (steps to its explosion) = 8 in every state]
C63D-C689: a new one only with 078F = 00, sets 078F := 20, 58+X := 00, A0+X := 08; it explodes in the 24th turn after that (D295-D2BD). 078F stands still while 0747 counts, the firework doesn't: so always **078F >= 08 + 8 x (2 - [58+X]) + [A0+X]** while [0F+X] = 01 and [16+X] = 16. As pairs (078F, 58+X): 00 -> 19-20, 01 -> 11-18, 02 -> 09-10 with 0747 = 00.

## F4. Order of the stages [READ; RUN]
Award in step n (000E := 05 after the loop) or 04 -> 05 at B2BF without award. 0746: 0 -> 1 in B04A of step n + 1 at the earliest (B2EE), 1 -> 2 in the turn of the place with kind 31 of the same step (D30E), first clock record in step n + 2. In a step with a clock record there is no put-back (BED8 looks at 0301, and the record was written before). No clock tick and no hit with 000E = 04 or 05 (B74F needs 000E >= 08; DC64 is still called, but see F1).

## F5. Last digits of the score [READ]
8F5F adds 0134-0139 to 07DD-07E2 (Y = 0B) or 07E3-07E8 (Y = 11). Every payment sets 0139 = 00 or 05: 0139 is written at B78F and BC00 (01, only with Y = 23 and 17/1D), BE15 (05), D32B (FF, only with Y = 23), D333 (05), 8F80 (00). So {00, 05} is closed under it: 05 + 05 = 0A -> 00 and a carry.

## F6. At most one place holds kind 31, and none before the loader has drawn column 204 [READ; RUN and PLANTED clocks: never two in 4,900 runs to B2FD]
- The value 31 comes into 16-1B at 9866 only (9864 LDA #31 is the only place in the code that loads it; the lists of enemies of 1-1 and 06CB don't hold it). 9833 leaves for 0725 = 00 (the castle at the start), 9847 lets only the third column of the castle through (0730 = 02). In 1-1 that is column 204 = 0C/0C, drawn by the core with 071F 00 -> 07, once in a run through the level.
- 994A takes the first free place of 0 to 4; **with none free it returns X = 05** (READ, not seen): then the flag takes the pole's place, 1B becomes 31, B2A8 goes on without the award, and the countdown works from place 5.
- Why it matters: every place of kind 31 pays a clock record of 15 bytes in every step of 0746 = 2. My tables below have 31 in every place at once, so the book of section W does NOT know this fact. As a sum: over X = 0 to 5 of ([0F+X] not 00 and [16+X] = 31) at most 1; as rows: loader before column 204 -> no 31 in 16-1B.

## X. Past the pole without touching it (0725 = 10): not excluded, but cheap to close
I can't exclude it in cells and values: over the top he is about 50 px too low [RUN measurements of one-one-play], but with a camera push he may be carried over the column (he is put on the left edge, DC64 sees no pole tile), and with a loader that is 160 to 256 px late the pole isn't drawn yet. What the book needs instead:
- **X1. The loader behind the castle is a ring** [CALCULATED from chain2.txt, pages 0D to 27: 3,330 states]: between two steps every loader cell depends only on (phase of 071F, 06A0), except 0725 (any page of the same parity) and the scenery 06A1 06A2 06A3 06A9 06AA 06AB (at most 3 values each). That is 128 keys in all. Tried in my copy of coarse.py [WRITER, runs pole7, pole8]: ONE lap for all pages makes the traced loader 93FC blow up (800,000 rows: it takes every combination of the scenery bytes); **six laps by page mod 6** keep the scenery exact and work: `LAP=[..]+[tuple(range(16+q,31,6)) for q in range(6)]+[(31,)]`, `LS` with 0725 <= 1E, `endat 32855 1 1829 {1F}`, T[0725] up to 1F. The main rows then get 96 columns more, not 240.
- **X2. Page 1F is dear enough to be an end** [CALCULATED, price of ASSEMBLY.md, 4 steps a column]: straight on 152 + 4 x (496 - 24) = 2,040; through the pipe 152 + 136 + 90 + 70 + 160 + 121 + 4 x (496 - 184) = 1,977; after a lost life more. Page 1E would give 1,913 on the way through the pipe, so take 1F.
- **X3. What stands there** [CALCULATED]: from loader column 238 on (page 0E, column 0E) the map holds 54 in rows 11 and 12 and nothing else: no pole (column 198 is overwritten by column 230), no brick (205 by 237). So with 0725 >= 0F the pole can't be touched, 000E = 04 can't begin, and nothing can be hit but ground row 11 / 12.
- **X4. Closed sets for all pages, 10 to FF and round again** [ANALYSIS]: one-one-gaps/s4/Tplay.sets and pairsplay.txt (same form as T15q.sets / pairs15q.txt; partners of the pairs: `pp` in w/pairs.json). From page 83 on the picture table is read past its end (tile 1A in rows 2 and 6, 06B0-06B2 written, 17 colour records with 01 at byte 3): only needed for a book without an end at page 1F.
- **X5. The endless walk** [PLANTED by others, READ]: pole touched from its right side, brick broken: 000E = 05, 0746 stays 00, the clock stands still. It leaves through the same end at page 1F; nothing can be asked for on the way (B2F6 needs 0746 = 05).

## P. The steps from the touch to B2FD (for the price of piece F, ASSEMBLY.md)
Measured [RUN, src/stages.cpp, 7 runs that touch at the bottom, clock 367]: touch -> 0746 = 2: 126 steps (x 3,161 -> 3,266) | clock: 368 | flag up (0746 = 3, [CF+X] 90 -> 71): 32 | 0796+X 6 -> 0 (0746 = 4): 108 to 120 | B2FD one step later: **647 together**. Touched 4 px higher: 673.
What a price can carry, stage by stage [READ + ARGUED]:
| stage | why it takes time | least steps |
|---|---|---|
| walk, 0746 = 0 | nothing that a book can use: **the countdown can begin 1 step after the touch** (PLANTED by lane facts: touch while rising at height A5 to A7), with real buttons 63 steps after it (RUN, edge_pole.pad: touched at x - camera = 242, the clamp at B000 puts him at the left edge into the last stairs and that contact clears bit 0 of 0490) | **0** |
| 0746 = 1, 2 | D312 takes one unit of the clock a step | units left + 1 |
| 0746 = 3 | D354 lowers [CF+X] by 1 a step from 90 (985E) to 71, X = place of kind 31 | 32 |
| 0746 = 4 | D39B sets 0796+X := 6; it falls once in 21 steps (077F), D3A5 waits for 00 | 106 (5 x 21 + 1) |
| 0746 = 5 | B2F6 in the next step | 1 |
**The number for piece F** (asked for in NEWS 17:52): (a) any touch: clock units left + 4 steps to B2FD [WRITER for the flag in place 0, see W2], + 140 with version 1b [ARGUED]; (b) touched while falling or standing: the least seen with real buttons is 63 steps to the countdown, but I have no statement in cells that gives more than (a). My earlier "about 40 to 120 with a price on x" is withdrawn.
**The end of the castle** (asked for in NEWS 17:35) [PLANTED: src/last.cpp, 4,937 runs from 11 recorded touches with clocks 0 to 401 and 077F 0 to 20]:
- 077F at the end of B2FD's own step is 19 (decimal) whenever the timer 0796+X is the last thing waited for. It is NOT always so: if the clock was short, the music 07B1 ends later and 077F can be anything from 0 to 20. The greatest clock at the touch with which that happened is 274; above it always 19. In the range of our sum (touch before frame 1,950, so more than 300 units left) all 541 steps count in play, but a book would have to know how long the music plays; without that the 529 stay.
- For short clocks the music is a floor of its own: never less than 392 steps from the touch to B2FD. Not needed for the price.
- Exit row after B2FD, all 4,937 runs: 0752 = 00, 0769 = 00, 0758 = 00, 075F = 00, 0760 = 01, 0770 = 01, 0772 = 00, bit 0 of 0776 = 0.
**Two warnings for the sum:**
1. In the castle the price of ASSEMBLY.md (23 Q - 24 x clock) can rise by 47 in one step: the countdown takes a unit (24) while a late loader still draws (23). In the recordings the loader rests there; with 073D from 40 on it doesn't. So piece F needs a price list WITHOUT the loader's terms (the gate at the touch may drop them), and the way out at page 1F (X2) a second one with the loader's terms only. Same rows, two price lists: each exit gets the better of the two.
2. [CF+X] and 0796+X belong to the flag only in ONE place X (985E takes the first free one of 0 to 4), other objects move theirs freely. So stages 3 and 4 need a gate at 0746 2 -> 3 and 3 -> 4 and a small book for each X (start row 16+X = 31), or the terms stay out: then the least number is units left + 4 instead of units left + 140.

## W. Piece F as a book of its own [WRITER, REAL image, REAL loader]
**pole14 (18:30) is closed**: 6,621 contracts, 566,732 rows, 167 s, 2,151 MB on 140 (pole12, 18:16: 361,886 rows, 68 s, wider start row). Not yet given to the checker. To make it again: my copy of your generator, `w/coarse.py` with `piece=pole`; all settings are in `w/pr.sh NAME`.
- **Start row** (idle loop 8057, end of the step in which the pole is touched): 000E = 04 or 05, 001D = 03, 0746 = 00, 06CB = 00, 001B = 30, 0014 = 01 or 02, 00B5 = 01, 00CE = 00 to BF, 009F = 00 to 05 or FB to FF, 0057 = 0705 = 00, 0722 = 01, 075C = 0760 = 0752 = 00, 0750 = 25, 0300 = 00 to 91, loader: every state of your chain from "column 198 drawn" to the end of page 0F, one start row for each of the 231 states. All else = the tables of `play` (s4/Tplay.sets, pairsplay.txt). Your exit rows at 000E = 04/05 have to lie inside it.
- **Ends**: 0772 = 00 (B2FD), 0725 = 10 (walks on for ever, see X5), 00B5 from 02 on, 000E = 0B.
- **Exit at B2FD**: 0752 = 0769 = 0758 = 075F = 00 are tables with one value in this book and nothing breaks them; 0772 = 00, 0770 = 01.
- **Assumed by name** (not proved there): (1) 0300 at most 97 and no store into 0398 (`cutto=300,398`; stores that would break it: 863F, 8F5B, 8F4A, 89A2). C1 with F1, F2, F3, F6 is the reason, section L the way to put it in; (2) 0340 at 92B0 as in your e83; (3) 00B5 not FF at BFF5.
- **Known to be loose**: rows with 009F = 80 to FF get into the walk, so the book sees hits at BCED that don't exist (F1), and through them the broken tables at BD04, BD4B, BEF4 and assumption (3). One cause is found [READ in the dump]: B2A4 and B0E6 had one version for both signs of 009F, so 001D = 03 (touch) was mixed with 00, 02 (walk); cured by `variant` lines. The second way [READ in the dumps of f2 and f6, cure NOT run]: the falling speed 009F creeps past 05 one a step up to 7F and then to 80, because the pair (009F, 0433 / 070A) is lost at C046 for 009F = 05 (the writer says NARROW there); I had left out your height splits KB, KH, KN for this piece, they or a split of BFD7 for Mario by 009F = 04 / 05 have to come back. Broken as well: 92A2, 920F, B2FD, B315 (075C, 0760 one too high): the lost life 000E = 06 ran on inside the piece and 075C, 0760 were not kept exact; both cured in coarse.py after pole14 (`endat` for 06, `track`), not run on the whole piece yet.
- **F6 is needed for the price too** [WRITER, run p15]: with 31 allowed in every place the countdown takes up to six units a step, and the price falls without end at D311. So F has to be cut into **one small book for each place X of the flag** (16+X = 31, 0F+X = 01, no 31 in any other place, loader behind column 204), plus one for "touched before the loader has drawn column 204" (loader 160 px or more late), whose exits lead into the others. `w/f0.sh` makes the one for place 0, the only place seen in recordings.
- **For your own book** [WRITER, three lessons]: (a) start rows with SETS of loader states let the traced loader 93FC run through all combinations (280,000 rows a version); one start row for each state: 75,000 in all. (b) 0746 exact everywhere costs 1.1 million rows; exact in D2D9 only (with the drawing part D365-D395 left out) is enough. (c) C047 split by 0746 for free places: 565,000 rows; only for places in use: 19,000.

## W2. The price of piece F: **clock units left + 4 steps** [WRITER, REAL image, flag in place 0, run f6, 18:47]
Closed: 5,172 contracts, 475,517 rows, 90 s, 1,468 MB on 140; price nowhere lost. Made by `PRICE=clock ./f0.sh NAME late=1` (f0.sh, addpole.py, coarse.py in w/).
- **Price list**, d = 24: 2400 x (9 - [07F8]) + 240 x (9 - [07F9]) + 24 x (9 - [07FA]); 0746: 0, 0, 0, 24, 48, 72 for 00 to 05; 0772: 24 for 00 to 02, 0 for 03. No terms of the loader, none of 0787.
- **All 108 exit rows at B2FD** say: 0772 = 00, 0746 = 05, 07F8 = 07F9 = 07FA = 00, 075C = 0760 = 01, 0770 = 01, 0750 = 29. The start row has 0746 = 00 and 0772 = 03, so the way costs at least units + 4 steps, whatever the buttons.
- What had to be kept apart for it: 0746 as {0-2} | {3, 4} | {5} in the main rows and in C047 for the flag's place only; the digits of the clock as 0 | 1-9 in 8F5F (Y = 1E to 23), B769-B797, D312-D349 (`variant` for 8F5F and D312). Without the first the steps 0 -> 1 -> 2 (B2EE and D30E) and B2FD are counted twice.
- **What it does NOT say yet**: (1) the flag in places 1 to 4, the same book with another X, and place 5 (994A gives X = 05 when 0 to 4 are all in use); (2) touched before column 204 is drawn; (3) the three named assumptions of W; (4) the checker would refuse 4 of the 5,172 entries (all at BE02 with 03E4 / 03E5 = C0, from the false hits) and 47 kinds of pairs: those at BD83 and BE02 have the same cause, those of 03E4 / 03E5 with 26 / 27 at 8082 and 8138 I have not looked into.
- Version 1b: the 31 steps of the flag's height need X known at E01B (E037 DEC CF,X, an enemy that turns; run f1 stopped there); the 106 steps of 0796+X need a book of their own for 0746 = 4, because 077F counts there and nowhere else.

## L. How the count of C1 can become a limit in the book (design, NOT run yet)
Phases r = RHO[071F] and places as in l6/lim300.py; n = steps of the pile-up whose turn is still to come (E N1 N2 N3 P0: r + 1; behind the loop P3 P4: r).
1. **From a new pile-up on (list just emptied, 000E = 05)**: g(0300) + the six numbers + 7 for the coin colours + D <= **151**, with no terms for clock, hit and Mario's colours. D = 15 x (clock records still to come) = 15 n for 0746 = 2 before the turn of the flag's place, 15 (n - 1) behind it; 15 (n - 1) for 0746 = 0, 1; for 0746 >= 3 15 while 078F is 08 to 08 + n (F3: an explosion only comes with 078F = 08, or later if 0747 counted), else 0. g(00) = 10 (put-back), but 0 for 0746 = 2 before the flag's turn. Every start value is <= 151: 60 + 84 + 7; 10 + 45 + 84 + 7 = 146; 10 + 15 + 84 + 7 = 116.
   Needed for it: F6 as a sum in the rows (at most one 31) and which place holds it (split of 16+X into 31 | rest for X = 0 to 5 while 0746 is 1 or 2), and 0746 exact in C047 for a place in use.
2. **The pile-up in which he touches the pole** is the hard one: your 138 doesn't imply 151 with the records that may follow (it lets hit, put-back and clock stand side by side, count.py knows their order). Two ways: (a) a second limit with the tables of 1. from two steps before the touch on; (b) a looser one that needs no order at all: 138 - 7 + 14 + 3 x 15 = **190** for that one pile-up. Then digits can reach 0398 to 03CC for a moment. That does no harm IF 0398 to 03CC may hold anything with 000E = 04/05: 0341-03E3 are open in your tables already (stray column record); 03A1 is NOT harmless (it moves the camera), but with 000E = 04/05 the camera has no price any more; 0398 = 01 would start a vine object in a place 0 to 4, whose routine does nothing (B94B leaves for X other than 05).
