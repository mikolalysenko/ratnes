# Facts about the bonus room and the way up, ready to be read in (for lane O2)

24 December 2026. Cells and values hex, px and steps decimal. Labels as in the task. Newest state of each fact; tests, programs and runs in NOTES.md and PREDICT.md.
"In the room" = 0770 = 01, 0772 = 03, 074E = 02, 0750 = C2 in the first step, A5 from then on (entry of the enemy list, C242).

## R1. The loader rests in the whole room (ready, 17:35)
**In every step of play in the room, at every place in the step: 0723 = 01, 071F = 00, 073D = 00, 071A = 071B = 071C = 00, 071D = FF.** So 92B0 is never called and no column record is written.
Why (all writers, stores.py, READ):
| Cell | Writers | In the room |
|---|---|---|
| 071F | 92B7, 92BF | both inside 92B0. 92B0 has two callers (search for the bytes 20 B0 92, 4C B0 92 and the word B0 92): 86E9 (loading, 0772 = 01) and AF8F |
| 073D | AF87, AFCC | AF87 needs 073D >= 20 at AF7E; AFCC stands behind AF9D (LDA 0723, BNE AFFB) |
| 0723 | B181 | writes 01 |
| | B2E0 | 000E = 05 (walk behind the pole): 000E is 00 02 06 07 08 0B in the room |
| | B7AF | object of kind 34: places 0 to 5 are empty (000F-0014 = 00) |
| | DE4B | tile 24 or 25 in the map: none in 0500-05CF |
| | 9712 | object of the loader, below 92B0 |
| 071A-071D | AFD4 AFDF B03E B046 | behind AF9D as well |
| all | 90DC (clearing) | 0772 = 00 only, i.e. after the exit |
Start: 0723 = 01, 071F = 00, 073D = 00 at the end of the loading (CHECKER: member "loading-room", 42 steps, ratnes-book-2026-12-23/loading-room).
So per step: AF6F (0773 = 06: leave), else AF74 with 071F = 00, else AF80 with 073D = 00 < 20: leave.

## R2. 0340 may be anything in the room (ready, 17:35)
**No rule for 0340 is needed in the room's rows: set 00-FF.** It is read at two places only, 88B5 and 898D (search for the word 40 03; 894D, 89BA, AF8C write), both below 92B0, so never in the room (R1).
The bytes behind it (0341 on) are sent as a picture list by the interrupt behind a coin (0773 = 06); that only touches the picture.
**It can't be carried out:** every way out goes through 8FE4 (LDY #4B, JSR 90CC), which writes 00 to 0000-074B except 0160-01FF: side pipe (0772 = 00, 0752 = 02) and lost life (0772 = 00).
Behind the last life (0770 = 03) no loader runs (9218 .. 9237: the screen steps end before 86E6), and the title clears again (8FCF).

## R3. Sets and pairs to read in (ready, 17:35) [ANALYSIS, ctlc, closed; RUN: 1.6 million states inside, 0 outside]
Folder `lists/` (copies of gaps/s4; form as T15q.sets: 32 bytes a cell, little endian; pairs: cell, partner value, mask):
| Part | Sets | Pairs | Partner cells |
|---|---|---|---|
| step with 8FE4 behind the pipe, 0752 = 01 | Tpipe-down.sets | pairspipe-down.txt | t-pipe.txt, lines PAIR |
| loading and play in the room, side pipe | Troom.sets | pairsroom.txt | t-room.txt |
| step with 8FE4 behind the side pipe, 0752 = 02 | Tpipeup-up.sets | pairspipeup-up.txt | t-pipeup.txt |
| loading page 10, way up | T7factsriseq.sets | pairs7factsriseq.txt | t-snd.txt |
Partner cells in one file: w/pairs-room.json (`rm` room, `up` way up). For play take the partner value 0772 = 03, 073C = 0C.
Read in like regions of coarse.py: w/mkrc.py makes w/rc.py from your coarse.py (regions `rm`, `up`; every change has to fit exactly once).
**0300 in Troom.sets goes up to D8. That is the margin of the list, not a limit: see R4.**

## R4. The waiting list in the room: 0300 <= 79 hex (121) at every place in the step (ready, 18:10) [ARGUED; tests below]
| Place in the step | 0300 at most (decimal) |
|---|---|
| 8057 to 80D5, no coin in the last step (0773 = 00) | 37 = hit 24 (big; 10 small) + clock 6 + colours 7; 80D5 then makes 00 |
| 8057 to Mario's part, coin in the last step (0773 = 06) | 121 = 6 x 14 + 37 |
| before the record of a coin (8F1D from BBFE) | **107** = 5 x 14 + 37. So the last byte goes to 0301 + 107 + 14 = 037A; 0398 and 03E4-03EE are never reached |
| behind Mario's part, BED4, B74F, 89E1, AF6F | 121 |
| before the put-back 8A61 (BEF6) | 00 (BED8 asks for 0301 = 00) |
What the proof needs is much less: 0398 gets a digit only with 0300 >= 138 before a record, a block cell only from 227 on. **8 coins in a row would still be harmless, 6 are possible.**

**Lemma: at most 6 coins in steps that follow each other.** Coins (tile C2) stand in row 3 (columns 5-9), rows 5 and 7 (columns 4-A), 19 in all, and none is ever added. A coin of column c is touched only with 16c-13 <= x <= 16c+13; row 3 only with 00CE = 48 to 91, row 5 with 80 to 123, row 7 with 112 to 155 (up to 173 through a hit from below). In a step he moves at most 3 px sideways, and in four steps at most 20 px up or 18 px down (009F at least FB; 009F = 05 lasts one step, BFD7).
Take the first coin that breaks "three neighbouring columns and two neighbouring rows". Before it there are at most 3 x 2 = 6 coins.
- A coin three columns from an earlier one: 22 px in at most 6 steps, but 6 x 3 = 18.
- Row 7 behind row 3 (or the other way round): since the last coin of row 3 only coins of row 5 came, at most 3, so at most 4 steps for 21 px, but at most 20.
So neither happens. The extras come once at most in 7 steps: clock (0787 = 18 behind it), colours (0009 a multiple of 8, and only with 0300 < 31), one hit (0784 = 10 behind it). The put-back needs an empty list.
**Tested:** PLANTED (src/coinrun.c): 200,000 starts anywhere in the coin area, inside the ledge too, any speed, size, fraction, some coins missing, then all sequences of six button states: 47 million steps, longest run 4 (small) and 5 (big), greatest 0300 at the end of a step 69 and 83. COUNTED by earlier lanes: gen/room/sec/argue3.py. RUN: 26.8 million steps of random play from recordings.
**Not in the book:** the memory of a run (where it began) is not in the game's cells. In the book this is one named assumption, "0300 at most 89 hex" (R6). It leaves 16 bytes of room above the lemma.

## R5. The tile of a hit block (BD0F) is 52 or 54, never a coin (ready, 18:10) [READ]
E41B reads the tile under his head at (06),Y with Y = 0002. DCC4 leaves with 00, DFA1 with C2 or C3, DF8F with everything solid (14, 15, 1C-21, 23 are >= 10). Of the room's tiles only 52 and 54 are left. From there to BD0D nobody writes 0002, 0006, 0007 or a map cell (8A6B-8B07 writes 0000, 0001, 0003-0005 and list 1; 863F 0300; BCFA, BD04, BD0A the block's cells). So BD0D reads the same tile.
You can do without it: allow every tile of the room in 03E8/9 and in every map cell (option loosemap=1). Then the mouth of the side pipe (tile 1F) may stand anywhere, and the book has no bound on the walk.

## R6. The closed book of the room (ready, 18:10) [WRITER, builder A, untouched ROM, bw96g.cpp]
From the first step of play in the room to 0772 = 00: every coin, every block (hit, broken, put back), both controllers, pause, clock running out, falling out of the picture, the side pipe.
| Run | Assumptions | Rows | Contracts | Time | Book |
|---|---|---|---|---|---|
| r13 (map exact) | 0300 <= 89 hex; BD0F tile 00 52 54 | 27,821 | 761 | 3.9 s | 2.2 MB |
| **r15** (any tile put back anywhere) | **only 0300 <= 89 hex** (word `cutto`, used at 863F and 8F5B) | 27,874 | 761 | 3.3 s | 2.2 MB |
Entry check: 0 refused, no broken pair, all table jumps inside their tables, 0 rows without a way on. Not given to the proved checker: it refuses a book with `cutto`.
Settings: w/r13.cfg, w/r15.cfg; made by w/base.sh (options) and w/mkrc.py (changes to your coarse.py). Main rows by 0739, 073A, 073B; pairs only 06E0 with 06E5-06FB.
**Start row:** 0770 = 01, 0772 = 03, 000E = 00, 0739 = 073A = 073B = 00, 0300 = 0301 = 0747 = 00, 0722 = 01, 06E0 = 00-02, the rest the table. In the cells that 8FE4 does not clear (0160-01FF, 074C-07FF) it takes everything that the table of your e100 allows, except 074F (02 here) and 0770 = 00 (kept.py: compared cell by cell).
**After the first step 0739 = 0B, 073A = 03, 073B = 01, 0750 = A5, 0751 = 0A for good**, places 0 to 5 stay empty.

## R7. Ways out (ready, 18:10)
| Way out | Cells | Leads to |
|---|---|---|
| side pipe | 0772 = 00, 0752 = 02, 0750 = A5, 0751 = 0A, 0770 = 01, 000E = 02, 06DE = 00 | lists/exit-room-pipe.sets, then 8FE4, loading page 10, way up |
| lost life (clock 000 or fallen out) | 0772 = 00, 0770 = 01 or 03 | your piece D / "start" |
Nothing else leaves: 000E is 00 02 06 07 08 0B in the room, so no pole (04, 05), no vine (01), no top pipe (03), and 0770 = 02 can't come up.

## R8. The way up is one line of play (ready, 18:10) [RUN: 41,803 ways out, src/exitup.c; 797,169 states with random timers, src/risepairs.c. CHECKER for the exact chain: 226 heads, 6,770 pieces, gen/room/rel]
- **From the first step with 0772 = 00 to control always exactly 121 steps**, whatever the buttons, the timers and the clock do.
- Every cell below 074C (cleared by 8FE4) has one value at control, except list 1 (0300-030E), 06D5, the sprites 0200-02FF, sound and button cells, and 000E 001D 009F 0747 if the clock stands at 000 (then 000E = 0B). Loader: 0725 = 0B, 0726 = 08, 071F = 00, 06A0 = 18, 072A = 0C, 072C = 5E; camera 0A00, x = 0A38, 00CE = 90.
- **Two walkers (kind 06) are there:** made when 00CE = EE, places 0 and 1, at control x = 0AD0 and 0AE8, height B8, speed F8. 0739 = 1D, 073A = 0B. They can't touch him before: D853 leaves for 000E other than 08.
- During the way up their cells are a function of 00CE, one value each: w/rise.txt (cell, 00CE, values).
- **Start row for your page 10: lists/start-page10.txt** (cell, mask). All its cells lie inside the table of e99 and e100. 0300 is 07 or 0D there and 0301 is 20 or 3F, so the start row must not say "list empty".

## R9. Steps for the price (d = 24 a step) (ready, 18:10)
| Piece | Steps at least | Why, in cells | Status |
|---|---|---|---|
| S, pipe touched to control in the room | **90** with 075B = 00, else 73 (R11) | 06DE 30 -> 00, one a step at B20B: 48. 0772 = 00: 1. Loading 23. First step 000E = 00: 1. Drop-in 17 | CHECKER for 48 and 42 (o19, loading-room); RUN: 27 recordings, always 48 1 23 1 |
| R, control to 000E = 02 | **69**, or 0 with r15 | x from 18 hex to C3 hex on the ground (tile 1F stands only in 05AD), at most 2.5 px a step | ARGUED; CHECKER for 69 + 160 = 229 on an image with three stubs (p-8s) |
| U, side pipe to control outside | **281** = 160 + 121 | 06DE A0 -> 00, one a step at B20B; then R8 | READ, RUN; 121 CHECKER |
| together | **440** (075B = 00) | | |
**06DE at the side pipe:** DDDC-DDED sets it to A0 only if 0086 is no multiple of 16. If it is one, 06DE stays what it was, 00 in the room (8FE4), and B20B counts 00 -> FF -> .. -> 00: 256 steps instead of 160. So 160 is the least in every case. A price on 06DE has to give 00 with 000E = 02 no more than A0 is worth.

## R10. Books and loading chains accepted by the proved checker, end to start (ready, 18:30) [CHECKER: liftcheck 36a1aba72f07, builder A]
| Piece | From | To | Image | Size, checker's time | Refused, as they should be |
|---|---|---|---|---|---|
| s3, loading the room | 0772 = 00 behind the pipe: 0750 = C2, 0751 = 00, 0752 = 01, 0759 = 00 or open, else only what the table of your e100 says of the cells that 8FE4 keeps, timers open | first step: 0772 = 03, 000E = 00 (load/s3.end) | **untouched ROM** | 527 pieces, 1.8 s | one step more |
| **r24, the room** | the end of s3 (chk/x/end-s3.rlft) | 0772 = 00 (side pipe or lost life) | 0300 held at 89 hex: the two stores 863F and 8F5B go through a small routine at A400 / A410 (data of 8-4, never read here); **every other byte untouched, no `cutto`, no `assume`** | 27,963 rows, 761 contracts, 1.1 s | the untouched ROM |
| u3, loading page 10 | 0772 = 00 behind the side pipe: 0750 = A5, 0751 = 0A, 0752 = 02, else r24's table, timers open | first step (load/u3.end) | **untouched ROM** | 527 pieces, 1.4 s | one step more |
| **u09, the way up** | the end of u3 (chk/x/end-u3.rlft) | one step before control: 000E = 07, 00CE = 91 | **untouched ROM, no assumption** | 51,544 rows, 937 contracts, 1.2 s | the end of s3 as start |
**Everything together, checked once more at 18:31 (nine cases, all as expected, chk/final.chk): $BOOKS/room/one-one-room/x** (cases.json; s3, u3 .rlft; r24, u09, r15 .rltj; the two images).
**What your exit row at the pipe (000E = 03) has to deliver for s3: 0750 = C2 and 0751 = 00** (written at C242 and C24A by the enemy list's entry for this pipe) **and 06D6 = 00** (B1EF: with 06D6 not 00 the pipe writes 0752 = 00 instead of 01). If the list were still in front of that entry, 0750 would be 25 and the pipe would lead to the start of 1-1: no ending, but not covered by s3.
Files: load/ent-s3.txt, ent-u3.txt (entrances), chk/x/r24.rltj, u09.rltj (books), w/r24.cfg, u09.cfg (settings), results of 18:25 in PREDICT.md (round 2). Earlier versions with a narrower start (u06, r21): five and three wrong starts refused, one changed image refused.
- **The only thing in the room that the checker has not seen is the lemma of R4** (0300 never above 89 hex, really 79). As long as it holds, that image and the untouched ROM play alike. On the untouched ROM the room is WRITER with one named assumption (r15).
- **The joints.** Books: the checker itself has seen that load/s3.end lies inside the start of r24 and load/u3.end inside the start of u09. Chains: that s3 and u3 really end in these states was NOT compared in the accepted files (their end has bound 0; a wrong cell there was accepted). For page 10 a longer version (load/ent-u5.txt, tool load/rise1.cpp) shows it: right cells pass that place (row 527), a wrong 0752 or 0086 is refused exactly there; but that file is not accepted as a whole, because a member behind it is too large (row 558). For the room the longer version did not close in the tool. So: end of u3 = checked in part, end of s3 = CALCULATED by the tool.
- The claims say "no ending before the way out" (goals 075F = 07, 0770 = 02) and count no steps, except the chains: at least 24 steps each.
- **Start the outdoor book of page 10 one step before control** (000E = 07, 00CE = 91), or at control with lists/start-page10.txt. In the last step 000E becomes 08 and the two walkers could touch him: the book doesn't know that they stand 150 px away.
- **For your own settings:** without the word `bondto 1 2` the checker accepts a book from ANY start, because the start is then not tied to the book. Test: change one cell of the start; it has to be refused.

## R11. With 075B not 00 he does not drop into the room (18:30) [READ; the chain s3 shows both values]
Halfway page set (075B not 00): the loading overwrites 0710 with 02, and he stands at 00CE = B0 at once. With 075B = 00: 0710 = 01, start at the top, 17 steps to control. r24 covers both (0710 = 00-03).
**For the price: S = 90 only with 075B = 00 at the pipe; in every state only 48 + 1 + 23 + 1 = 73.** 075B = 05 at the pipe needs the pipe at column 89 (your NEWS of 17:52) or a life lost behind page 5; both cost far more than 17 steps [ARGUED].

## R12. R1 is in the book too (18:30) [CHECKER on the image with 0300 held; WRITER on the untouched ROM]
In the whole room 0723 = 01, 071F = 00, 073D = 00, 071A = 071C = 00, 0398 = 00: these are the table of r24 (and r15), which every row keeps. 0340 may be 00-FF there and nothing happens.
