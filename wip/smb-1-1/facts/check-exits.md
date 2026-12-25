# Independent check of start, pole, room: what does NOT hold, and the cure (for lane O2)

Cells and values hex; steps, bytes, columns decimal. Own programs in src/ here. State 24 December 2026, 21:48, final (section 3 corrected at 21:48, see there).
Numbers: S1-S13 (start), P1-P12 (pole), R1-R11 (room) count the facts in the order in which the helpers returned them. "room's R5" etc. means the number in room/FACTS.md, which is a different one.

## 1. The start rows of the pole piece miss EVERY real touch of the pole [RUN] -> repair needed (pole14, f6)
Tested with src/touch2.cpp: all start rows of a config against the state at the end of the step in which the pole is really touched.
| config | start rows | real touches tried | inside a start row |
|---|---|---|---|
| pole14 | 231 | 983 (4 recordings, 979 by random play from in front of the pole) | **0** |
| f6 (with price) | 207 | 686 (4 + 682) | **0** |

Two causes, nothing else (all other cells and all pairs of the start rows held in every one of these touches):
- **a. 0750 = 25 is wrong there; it is C2** at every touch (15 recordings, with and without the room, and all random ones). Reason [READ]: the enemy list of area 25 begins at 9F01 with `1E C2 00`. A record with low half E writes 0750 := C2 and 0751 := 00 (C242, C24A) in the first turn of the enemy loader. So 0750 = 25 lives only until the first step of play, and after the way up through the pipe (0750 = A5 until then) it is C2 again. **Cure: 0750 = C2 in the start row** (25 and A5 may stay in as well). After B2FD 0750 = 29 comes from 9C06, that does not change.
- **b. 072D and 072E on the way through the pipe and the room: 00 and 00, not 38 and 36** (13 of 15 recordings, for example runs/3496 step 1408). **Cure: allow both pairs (38,36) and (00,00).** See 2.
"Closed" of pole14 and "units + 4" of f6 are therefore statements about start rows that never occur. **Both survive the cure: run again with the right rows, see 1b.**

### 1b. The pole piece with start rows that real touches lie in [WRITER, my runs on builder A, untouched ROM, bw96g.cpp, 19:33 to 19:44]
`w/patch.py IN.cfg OUT.cfg [room] [next]` (IN = pole14 or f6 from $BOOKS/pole-1224) changes only the causes above: 0750 = C2 in all start rows; `room`: also 072D = 072E = 00 in the start rows and in the loader's `strict` lines (20 + 20 lines); `next`: also 0757 = 00 (table 00-01, followed) and 0759 = 00.
| Run | What | Result |
|---|---|---|
| chk-pole14r | all places of the flag, way through the pipe and the room | **closed**, 6,621 contracts, 566,732 rows (exactly as pole14), 125 s, 2,005 MB |
| chk-pole14c | the same, way without the room (38 36) | **closed**, same size, 108 s |
| chk-f6r | with price, flag in place 0, way through the room | **closed**, 5,172 contracts, 475,517 rows (exactly as f6), 109 s, 1,529 MB, no price lost |
| chk-f6c | the same, way without the room | **closed**, same size, 88 s |
| **chk-f6f** | chk-f6r with option `next` | **closed**, 475,500 rows, 88 s. **All 108 exit rows at B2FD lie in the start row of the next piece (`intro/fit.py`: 108 of 108; f6 and chk-f6r: 0 of 108, because of 0757 and 0759)** |
All 108 exit rows of f6r and f6f: 0772 = 00, 0746 = 05, clock 00 00 00, 075C = 0760 = 01, 0770 = 01, 0750 = 29, 0752 0769 0758 075F = 00, 0776 = 00 or 80. So **"units left + 4" holds for rows that real touches lie in** (flag in place 0). The assumptions are the same as before: 0340 at 92B0, 00B5 at BFF5, 0300 at most 97 without a store into 0398. None of these runs has been given to the checker.
RUN: every one of 8,385 further touches by random play lies in the start rows of chk-pole14r (00 00) or of chk-pole14c (38 36). 0757 = 0759 = 00 in all 10,873 steps with 000E = 04/05 of 17 recordings. So the piece needs BOTH versions, or one with the two cells open from page 0B on.
Files: settings (.cfg.zst), books and gates (.rltj) in $BOOKS/check-exits-1224/.

## 2. After the way through the room TWO loader cells differ from your chain, and only these two [RUN, READ] -> cure in the outdoor book too
src/ring1.cpp compares all 46 cells of chain2.txt with real outdoor play, key (071F, 0725, 0726), whole rows:
- without the room: 2,303,007 states of random play (785 different keys) and all recordings: every one is exactly a row of the chain.
- after the room (from page 10, column 0B/08, on): 305,164 + 2,970 states, **all with 072D = 00 and 072E = 00 where the chain has 38 and 36; no other cell ever differs.**
Your book e110 (18:55) allows at 06A0 = 18 from 0725 = 09 on only 072D = 38 and 072E = 36 (`strict` lines), so the start row of page 10 (room/lists/start-page10.txt, 072D = 072E = 00) does not lie inside it, though each single cell lies inside the table (that is what "all its cells lie inside the table of e99 and e100" means).
**Cure:** 072D and 072E are read only for an object place in use (959A behind BMI at 9598, 96C5 and 9BBB right after 9659 has written it), and from page 0B on 0730 = 0731 = FF. So they can hold anything there: `strict` for 1837 and 1838 from 0725 = 0B on with 00 added.
The sentence P10 of pole ("on pages 0D to 27 every loader cell but the page and six scenery cells depends only on phase and 06A0") is false for these two cells, and true for all others.

## 3. Start fact 9 (restart on page 5): the pair "071A = 05 only with 0725 >= 04" is too weak by about one step [CALCULATED]
With exactly this pair the loader may stand at column 64: 104 - 64 = 40 columns x 92/24 = 153.3 steps, but the way back is only 151 + 1. From column 65 on it is right (149.5). Cure: "071A >= 05 only with 0725 >= 05 or (0725 = 04 and 0726 >= 01)", or count at least 2 steps of piece D (it takes 84 or more). The result (a lost life never pays) is not in danger.
**WITHDRAWN at 21:48: "071A = 05 or more only with 0725 = 05 or more". From 19:45 on this file called it the simplest true pair. Please don't use it; the pair with column 65 above is the one.** It was never broken in my tests (least loader column with the camera on page 5: 102 in real play, 95 with 073D planted, 90 with up to 60 planted camera pushes a run, src/late1.cpp and late2.cpp, 3.7 million steps), but no argument carries it: behind column 65 the loader can fall 256 px behind for good, because 073D runs over FF (camera/FACTS.md: Q = -384 + 256 k, "counted, not excluded"; it happened in 56,866 of my planted steps). With one such overrun the relation allows column 71 = 04/07 while the camera is on page 5 [CALCULATED]. The pair with column 65 holds for any number of them, as long as no push comes before column 65 (camera's S3a), because the column never goes back.

## 4. room/lists/start-page10.txt: three cells hold only SEEN values, so real states lie outside [RUN] -> cure is one line
The mask was taken from the 41,803 ways out that were run. Cells 0304, 0305, 0306 are the clock's digits in the waiting list (0300 = 0D: 20 7A 03 h t u, then the seven colour bytes). The file allows 0304 = 00 03 0F, 0305 = 00-02 04-08 27, 0306 = 00-09 17. With real buttons (src/ends2.cpp) 19 of 321 ways out are outside: 0304 = 02, 0305 = 03, 0305 = 09 (for example runs/3496 replayed to step 700, then a detour in the room).
**Cure: 0304, 0305 00-0F, 0306 00-17 (simplest: 0301-030F open; nobody but the interrupt reads them).** All other 1,328 cells held in every one of the 321 (big, small, two players, clock 000, pauses).
Together with 2 (072D, 072E): the row is right in itself there (00 00), your loader pairs have to allow it.

## 5. What held in real play from strange states (no failure found) [RUN, src/ends1.cpp and src/ends2.cpp]
4.0 million steps from 30 recordings (inside the ground, in the wall, right edge, camera push, 239 px, late loader, stray columns, hidden 1UP, lost life) and own starts with one and two players; styles: right, left, waiting for minutes, down, pauses, jumps.
- S11: 319 falls (000E = 08) and 550 deaths (1 above the picture with 00B5 = 00, 131 by the clock) all in the rows as written. Not seen: falling with 000E = 09, 0A, 0C.
- S8: 0757 07A2 07FC 07FD = 00 always; 0752 = 00 always EXCEPT the way up on page 10: 0752 = 02 as long as 000E = 07 (B0DC clears it with the step to control). So a start row "one step before control" (000E = 07, 00CE = 91, advice in room R10) needs 0752 = 02 in the table; the row at control has 00.
- S7: all 390 + 61 + 1 lost lives (one and two players, page 5 too, in the room, game over) lie in the matching entrance of way7, all 70 facts. One sentence is wrong and harmless: after a GAME OVER 000E is 06 and 0747 can be 1F to 30 (not 00 and 00); the entrance doesn't ask for either.
- R3: 251,796 steps of the room inside Troom.sets, all steps of the way up inside T7factsriseq.sets. R9: 299 times exactly 121 steps from 0772 = 00 to control; with a pause longer (167 to 247 seen), never shorter. R11: 0750 = C2, 0751 = 00, 06D6 = 00 at all pipe entries; 184 of 184 inside s3's entrance, 24 steps to the first step in the room.

## 6. The other facts, tried with my own programs: no failure (19:42)
**Pole**
- P1 (0300 in the castle) [PLANTED, src/castle1.cpp, 1.05 million steps from recorded castles, numbers in all six places about to pay, late loader, short clock]: the greatest values are EXACTLY 151 at the end of a step, 136 before a clock record, 137 before a number; 0398 got only 00 (8F55). So the count is right and has one byte to spare, not more: whatever adds a record there (a second flag, a hit, Mario's colours) breaks it. None of these three was seen, and by reading none can come (P2, P6, P7).
- P2 [READ, all writers of 16-1B]: 31 is loaded at 9864 only; the enemy list of area 25 holds kinds 06 00 37, the tables D736, C69A and the constants at BA13 B91E 99C9 9AEA 991E other values. 994A returns X = 05 when places 0 to 4 are taken.
- P6, P7, P8, P9: read again and planted (27,888 firework states, 078F never below the sum; last digits 00/05 in 6 million steps; the award never in the step of a hit).
- Strange touches [PLANTED, src/touch4.cpp: big, hurt with 0747 running, star, enemies on him, late loader, short clock]: with 0750 072D 072E left out 8,127 of 8,127 lie in pole14's start rows. f6 (flag in place 0) has 8,585 of 9,270: the rest has the flag in place 1 or 2 or a loader before column 204, both named by the helper as open.
- pole14 is weaker than f6 at its end: its rows at 0772 = 00 have 0746 = 00-05, any clock, 075C 0760 = 00-01, and 108 of 324 say 0770 = 03. "0746 = 05, clock 000, 0770 = 01" is f6 only, that is, for the flag in place 0.
**Room**
- R4 (coins) [CALCULATED, src/coins1.cpp, chains of intervals, no inertia, any place]: with at most 3 px sideways and 5 px up or down a step the longest run is 6. It rests on "no step of 6 px": with 6 px it would be 9 coins and 163 bytes. RUN (src/six.cpp, 1.1 million steps): never more than 5 px down, 5 up, 3 sideways, 18 down and 20 up in four steps. By arithmetic 6 px need 009F = 05, 0433 = 08 and 0416 = F8 in one step; even then four steps give 20 at most, and row 3 to row 7 takes 21.
- R1, R2 and room's R5, R7 (tile of a hit block, ways out) [RUN + PLANTED, src/room1.cpp, 1.75 million steps]: 92B0, 88B5, 898D never called; the tile at BD0F is 52 only; places 0 to 5 empty, 0750/0751 = A5/0A. R3 with its pairs: 361,701 steps, 25.7 million pair tests, no failure.
- R9/R10 [RUN, src/pipe1.cpp, 15 recordings and 246 pipe entries]: 48 + 24 + 18 = 90, 160 + 24 + 97 = 281, always; control to 000E = 02: 77 the least seen (half of the starts with full speed planted; promised 69).
**Start**
- S1 [RUN, reads counted by address]: 074C 074D 07A4-07A6 never read in play; 07A3 only at 810E, 0777 at 8194 and 8199, 0779 at 808F 8099 80DE. As written.
- S2, S5, S6: 224 real restarts on page 0 and 94 on page 5 all lie in rows/after-first-step-0 and -1.sets.
- S10: these are least values SEEN, no bounds: planted I got 242 (from 00B5 = 02) and 189 (from 000E = 0B: he dies lower in the picture). Only 169 and 84 may go into a sum.
- S11: 1,000 planted hurts and items over the pits as well: no row outside. A fall with 000E = 0A never came (agrees with NEWS 18:54).
- S13 [RUN, src/over1.cpp]: game over to the start of the demo 909 to 928 steps without buttons; with Start at the GAME OVER screen about 512 (added up from two measured parts, 8 + 504, not run as one); one demo 1,094; with Start to play again at least 187. All above what is promised (493, 159).
**Not decided by me (21:48)**
- S2, the count: the cells named are 8 + 30 + 3 = 41, with 075D and 0764 43, so the sum is right. Whether the list is complete depends on what way7 and p152 promise, not on real play; I did not compare that again.
- S12: the reason is right by my reading (at BFF1 the carry comes out 0 both for "page stays" and for "page + 1" when 009F is not negative, 1 for both when it is negative, so only A tells them apart at BFF3), and in the gates of my five runs every row with the interrupt pending stands exactly 24 higher. That the writer needs just these four exact bytes I did not try.
