# Facts for the start of the book (for lane O2). Newest part last. Clock at the first version: 24 December 2026, 17:20
Labels: RUN, PLANTED, CALCULATED, READ, ARGUED, WRITER, CHECKER. Hex for cells and values.

## 1. The table is narrower than both ways in, in 41 cells (43 after a lost life), not in eight
Compared with `startcmp.py CFG` (this folder): table, start row 0 (`alsofirst`) and pairs (`alsopair`) of a config against entH, the two last rows of p152 and the two ends of the way back. On e98: start row and all 33 pairs fit; outside the TABLE are
074C 074D 0777 0779 07A3 07A4 07A5 07A6, all digits 07D7-07F4, 07F8 07F9 07FA, and after a lost life also 075D and 0764.
(entrycheck.py doesn't show it: it looks for the word `first`, the configs say `alsofirst`. claim.py hides eight of them with NARROW, because e67's table had the digits open.)

**Cheapest cure: open the table there. No row has to know any of these bytes, except 07F8-07FA.**

| Cells | Table may be | What they really are | Why it does no harm |
|---|---|---|---|
| 074C 074D 07A4 07A5 07A6 | 00-FF | 00 always | only writer: the clearing loop 90DC (value 00). Nobody reads them: no instruction names them; the indexed ones that start below would need an index they never have (8E81 AND 074A,X with X = 00/01 only) [READ, readers.py] |
| 07A3 | 00-FF | 00 always | read only by the last lap of the timer loop (8112 LDA 0780,X / BEQ / DEC, X = 23). Both ways meet at 8116. Only writers: that DEC and the clearing loop [READ] |
| 0777 | 00-FF | 00-2B | read only at 8194 (BEQ) in the pause routine 8182-81C5, then DEC or, with Start, := 2B. Both ways are in the book already. After a lost life it may be left over (01-2B) [READ] |
| 0779 | 00-FF | 06 at the first step of control, 1E in play, bits 5-7 always 0 | 808F, 8099, 80DE: AND/ORA, then to 2001. No branch, no other reader [READ] |
| 075D 0764 | 00-FF | 00, 01 | the loader and the hidden 1UP block only ask zero or not (BEQ); both ways are in the book already [READ] |
| 07DD-07F4 | 00-0F | 00-09 | the way back knows bits only, so 00-0F is the best it can promise. 8F5F-8F94 keeps digits inside 00-0F for ever: sum negative -> 09, sum 0A or more -> less 0A (0F + 0A = 19 -> 0F), else unchanged. All of 00-0F are harmless values for 0340 [CALCULATED] |
| 07D7-07DC (top score) | 00-FF | 00-09 | in play only compared and overwritten (8F97-8FBB), never drawn before the title [READ] |
| 07F8 07F9 07FA | 00-FF, and rows carry 00-0F | see right | a start in the very first menu step reaches control without anybody having written them. The first step of control sets them to 04 00 01 (9178-9194) IF 0715 is not 0 and 0757 is not 0 [READ] |

**The start row needs in addition 0757 = 01-02 and 0715 = 01** (all ways in have both). But opening 07F8-07FA in the big book does NOT work (run s3: the rows 8082-80F3 join a pause in the first step with all others, and the clock stays open everywhere; 0340 comes back at 92B0). **Use part 5 instead: the book of the first step.**

## 2. A second start row: restart on page 5 (halfway page)
The way back after a lost life can end on page 5 (075B = 05). It is start row 0 with exactly ten cells changed:
**0720 = 20, 0725 = 06, 072A = 06, 072C = 28, 072E = 22, 072F = 26, 0732 = FF, 06A0 = 08, 06A8 = 00, 06AB = 00**
(all other loader cells as in row 0; together they are state 320 of chain2.txt for 075D = 01 and state 2721 for 00, so the loader needs no new table). The 33 pairs are the same.
- `python3 page5row.py IN.cfg OUT.cfg` adds it as `alsofirst 1` / `alsopair 1` lines.
- CALCULATED with page5.py from the exact runs in room/lb1.txt; RUN: 19 of 19 real restarts (first short test, begin.cpp) differ from row 0 in these ten cells and in no others.
- Not only the loader: at such a start the list position 0739 is 00 while the loader is already at 06:08, and Mario's page 071A = 05. Where the book ties 0739 to the loader's column this combination is new.

## 3. Correction to part 1: the start row needs 0715 = 01 as well (17:32; the hope at the end of this part was wrong, see part 5)
Run s1/s2 (your e83 on the real image with my table) closed with 582,607 / 583,059 rows (e83: 582,492), but 0340 at 92B0 came back: your table allows 0715 = 00, and then 917B skips the clock and 07F8-07FA stay open. Both ways in have 0715 = 01. So the start row gets **0757 = 01-02 and 0715 = 01**, and rows follow 0715 0757 07F8 07F9 07FA (`track`). Run s3 with that is under way.
The second start row (page 5) cost 452 rows of 583,000 and 6 rows of the idle loop.

## 4. The way back with the halfway page is ACCEPTED by the proved checker (17:32) [CHECKER, untouched ROM]
`way/way5.cpp` (= way.cpp with 075B and 0762 kept apart), `way/run-way5.sh`, `way/pack5.py`; certificate $BOOKS/start-way5/solo/x/way5.rlft (26,318 members, 79 MB), liftcheck 36a1aba72f07, 65 s.
- **From** 8057 with 0772 = 00 after a lost life (0770 = 01) or a game over (0770 = 03), for each of 075B = 00/05 and 0762 = 00/05 (the other player's halfway page), one or two players, the interrupt pending or not,
- **to** one of five starts of play: (0757, 075B, 0762) = (01,00,00) (02,00,00) (01,00,05) on page 0 and (01,05,00) (01,05,05) on page 5, or to the demo; at least 31 steps after a death, 39 after a game over.
- All five lie in start row 0 (page 0) or start row 1 (page 5) of s3.cfg at once: sets, table and pairs (`python3 startall.py CFG -v`).
- The old way.rlft had only 075B = 0762 = 00: with it an exit "lost life" of the outdoor book with 075B = 05 had no member to go to.
- Also new: a game over of ONE of two players leads straight on with the other one, without title. So 075B/0762 have to be exact at the game over exit too.

## 5. NEW, USE THIS: the first step of control is a tiny book of its own, and the outdoor book starts after it (17:58) [CHECKER + RUN]
**The clock (07F8-07FA), 0757, 0752, 0779 and the page 5 restart are settled by it, and it is the piece "first step" that the price needs** (the clock goes from unknown to 401 there).
- Book: s0p0.cfg (page 0) and s0p5.cfg (page 5), real image; s0c.cfg has both starts in one. Closed in 0.7 s, 3,732 / 3,790 rows, no alarm of any kind, nothing ASSUMED [WRITER].
- **Accepted by the proved checker** (liftcheck 36a1aba72f07, untouched ROM) from each of the nine starts of play that the way back way6 has: (0757, 075B, 0762, 0751) = (01,00,00,00) (02,00,00,00) (01,00,05,00) (01,00,00,0A) (01,00,05,0A) with s0p0; (01,05,00,00) (01,05,05,00) (01,05,00,0A) (01,05,05,0A) with s0p5. Refused as it should be: the page 5 start with the page 0 book; a start with 0757 = 00. (way/first.chk; files in $BOOKS/start-way5/solo/x: s0p0.rltj s0p5.rltj claim-k0..8.rlft)
- It ends at the first idle loop with 000E not 00 (pauses in the first step stay inside). **Exit: 4 rows** (page 0/5, interrupt pending or not), each with 000E = 07, 0772 = 03, 0770 = 01, and
  07F8 07F9 07FA = 04 00 01, 0757 = 00, 0752 = 00, 0715 = 01, 00B5 = 01, 00CE = B0, 070A = 28, 07A0 = 07, 0300 = 07 or 0E, 0301 = 3F, 07A2 07FC 07FD = 00, no enemy, no block, and all 75 pairs of e83. 812 cells are narrower than your table.
- Page 5 differs from page 0 in 6A0{08} 6A8{00} 6AB{00} 71A{05} 71B{05} 720{20} 725{06} 72A{06} 72C{28} 72E{22} 72F{26} 732{FF} and in nothing else.
- RUN, recording pause-first-step.pad (controller 1, one byte a step, power-on with memory 00): Start in step 27 -> control in step 186 with 0757 = 02 and 07F8-07FA = 00 00 00; a pause in that first step keeps 000E = 00 and the unwritten clock for 600 steps (as long as one likes); the step after it sets 04 00 01.
- RUN: 269 of 269 real states after the first step (memory 00 at power-on; menu, waits, lost lives, page 5, game over) lie in these rows, sets and pairs at once (events.cpp, evfit.py).
- Books for the checker: s0p0.cfg.gz, s0p5.cfg.gz (one start each), s0c.cfg (both).
- **18:30: use s0u0.cfg.gz / s0u5.cfg.gz instead (word `beginpe 2`): start row for both states of the interrupt.** 3,733 / 3,791 rows, 89 contracts; ACCEPTED by the checker from all 18 starts of play (the nine, each with the interrupt pending or not; way/both.chk); s0p0/s0p5 are refused from the pending ones (way/pend.chk). Refused as it should be: page 5 start, pending, with the page 0 book; and a book made for a program with the clock 402 (inside the book, at 9188). Files: solo/x/s0u0.rltj, s0u5.rltj, claim-k0..8.rlft, claim-k0p..8p.rlft. These claims promise 0 steps: what is checked is that the list of rows is closed and holds the start.
- **How to use it**: `python3 after1.py IN.cfg OUT.cfg rows/after-first-step-gate.rltj s0c.cfg` puts the exit rows in as start rows 0 and 1 of any of your configs (`alsofirst`, `alsopair`) and opens the 40 cells below. Or read them in directly: BWFROM=rows/after-first-step-gate.rltj BWSTARTROWS=1 (then the pending ones too). It can be made again in one second with `./here.sh s0c 100 1500`.
- **Still outside your table after it: 40 cells**, all from before play: 074C 074D 07A3-07A6 (true: 00), 0777 (00-2B), 0779 (1E), 075D 0764 (00, 01), 07D7-07DC (00-09), 07DD-07F4 (00-09, promised 00-0F). None of them matters (part 1; run s1-s3: opening them costs nothing and gives no alarm). after1.py opens them.
- 0752 = 00 and 0757 = 00 hold from here to every end of your book if it ends at 000E = 03, 04, 0B or 00B5 >= 02 [READ: 0752 is written in play only at B0DC (00), B1DF B1C3 B210 (pipe, cloud: after 000E = 02, 03 or above the picture with 0743) and DF41 (warp pipe, needs 06D6, which is 00); 0757 only at 9191 (00), 926C (lost life), B31B 847E (level finished) and DF47 (warp pipe)]. So your table can say 00 for both, and 07A2 07FC 07FD = 00 as well.

## 6. Way back with 0751 = 0A too (17:44) [CHECKER]
way6 (way/way6.cpp, run-way6.sh, pack6.py; $BOOKS/start-way5/solo/x/way6.rlft, 30,190 members, 98 MB, 95 s): as part 4, and 0751 = 00 or 0A. 0751 = 0A stays behind when Mario has been in the bonus room and dies afterwards; way.rlft and way5.rlft had no member for that. 8 entrances after a lost life, 8 after a game over, 9 starts of play. One step more: refused.

## 7. The way back takes at least 151 steps, and the checker has accepted it (18:12) [CHECKER, untouched ROM]
way7 = way6 with the screen WORLD 1-1 counted (07A0 and 077F followed while it stands): `PHASE=1 way/run-way6.sh`, pack6.py; $BOOKS/start-way5/solo/x/way7.rlft, 49,414 members, 240 MB, 121.5 s, liftcheck 36a1aba72f07. **From 8057 with 0772 = 00: at least 151 steps after a lost life, 159 after a game over, until 8057 with 0772 = 03, 000E = 00** (way6: 31 and 39, because it doesn't follow that wait). RUN: 300 of 300 lost lives took 151 to 171 steps. The nine starts of play are the same byte for byte as in way6, so the first-step books of part 5 fit behind it.
For the test with a promise at the start of play use HE=.. as in run-way.sh; with HE=0 the promise is the way back alone.
**For the price (ASSEMBLY.md section 4) [CALCULATED]: piece D needs no price to make up for a restart on page 5.** The greatest win there is 34 columns x 92 / 24 = 130 steps, the way back alone is 151 + 1 (first step of control). A price on 00B5/00CE is needed only to end an endless fall (the music 07B1 isn't known).
Caution: that holds if the loader is at column 70 or later whenever the camera is on page 5. If the outdoor row doesn't know this (071A = 05 with 0725 = 01 as sets), a restart could win 104 - 24 = 80 columns = 307 steps. So the exit rows "00B5 = 02" and "000E = 0B" should carry a pair (071A, 0725): 071A 05 or more only with 0725 04 or more.

## 7b. The opening p152 runs into the same starts (18:26) [CHECKER, untouched ROM]
`p152link.py`: the two last rows of p152 (first Start press + 152) run into the starts of play (0757, 075B, 0762, 0751) = (01,00,00,00) and (02,00,00,00) of way7; exchanged targets refused. For that all nine starts now say only what all of them know: the start with 0757 = 02 had known 34 cells better (from the game over before it: 0753 0755 075A 075D 0761 0764 07DD-07F4 ..), and p152 doesn't know them. way7.rlft was packed again with these starts at 18:26 and accepted at 18:28 (89.2 s, way/w7b.chk); the first-step book is accepted from all nine as they are now, interrupt pending or not (part 5).
So **first Start press -> 152 -> start of play -> first-step book -> outdoor book (rows/after-first-step), and lost life / game over -> 151 / 159 -> start of play fit together byte by byte; every joint before the outdoor book is CHECKER, each in a file of its own, not yet in one file with gates.**

## 8. What the end of the outdoor book has to say, byte by byte (18:15)
The entrance of way7 after a lost life asks for 69 bytes. 57 follow from your table. The others:
| Byte | Asked | Where it comes from |
|---|---|---|
| 0722 0754 0756 0770 0772 000E 0747 | 00 01 00 01 00 00 00 | written by the code of the lost life itself (91CD-9281) [READ] |
| 0750 | 25 | written there (9264 calls 9C03, 075F = 0760 = 0) [READ] |
| 0757 | 01 | 926C counts it up, so it has to be **00** before: true from the end of the first step on (part 5) |
| 0752 | 00 | nobody writes it there: has to be **00** before: true from the end of the first step on, until a pipe |
| 07A2 07FC 07FD | 00 | nobody writes them in play: table {00} (07A2 is the demo's timer, 07FC the hard mode, 07FD the world kept for "continue") |
| 075B 0762 0751 | exact, 00/05, 00/05, 00/0A | rows with a set of two values have no member to go to: they must be split at the latest where 0772 becomes 00 |
After a game over (0770 = 03): the same without 0750 0754 0756, and 0757 = 00.
At the end "00B5 = 02" your rows should also say 009F = 00-05, (009F,0433): 04 with 00-7F, 05 with 00-0F, (009F,070A): 05 with 90 only. Without them a falling Mario comes back into the picture in piece D (run d2: 902,468 rows and still growing).

## 9. A gap that the bound of about 1,950 will meet: after a GAME OVER the title's demo starts, and there every certificate stops (18:25)
READ in the members of way7 (7 of its 49,395 generated pieces lead to member 0, all at 0770 = 00, 0772 = 03, 07A2 = 00, 077F = 14, 000E = 08) and in pack3.py / CHAIN-461.md line 318 for way-309 and way594: a game over (0770 = 03) leads to the title; whoever presses Start is back at the start of play after at least 159 steps; whoever waits gets the demo, and the start of the demo goes to member 0 ("all states", promise 0) after about 493 steps. **So no chain can promise more than (steps until the first game over) + 493.** The outdoor book doesn't count lives (075A), so for it the first lost life can be a game over: 152 + about 100 + 493 = about 750 steps.
Ways to close it, cheapest first:
1. One pass of the demo as certificate: it needs no fact about play in general, only this one play. [RUN, demo.cpp: 946 demos with random numbers 07A7-07AD, 0009 and 077F at its start: it always comes back to the title (0770 = 00, 0772 = 00), after 1070, 1094, 1100 or 1119 steps; 449 times Mario dies on the way, 497 times the list of buttons ends; the mode never changes.] 493 + 1,070 steps after a game over are more than the claim needs, so the title after it may go to "all states".
2. Lives in the price: 075A = 02 at the start, each lost life costs at least 100 + 152 steps and takes one: the first game over is then at 152 + 3 x 100 + 2 x 152 = 756 steps at the earliest, + 493 = 1,249. Not enough alone.
The closed lists demo1, demo2, titledemo in one-one-gaps/s4 say what the demo can reach, but no accepted certificate contains it.

## 10. Files for direct reading (18:25)
`rows/after-first-step-N.sets` (2048 x 32 bytes like T15q.sets) and `.pairs.txt` (`P Q VALUE SETHEX`; only (0739,073B) says more than the sets): N = 0 page 0, 1 page 5 (interrupt not pending), 2 and 3 the same with it pending. The same four rows as gate file with all 75 pairs: `rows/after-first-step-gate.rltj` (BWFROM=.. BWSTARTROWS=1). For the cut at column 66: row 0 (and 2) is the start of O1, row 1 (and 3) one start of O2.
For (d) lost life until control and (e) loading before control no rows are needed: both are accepted as members (way7), and the gate behind them is the start of the first-step book.

## 11. Piece D (from 00B5 = 02 or 000E = 0B to 0772 = 00) as a book of its own: NOT closed; what is ready, what stops it (18:38)
**Ready:** `python3 dbuild.py BASE.cfg SEED SEEDCFG OUT.cfg STARTROWS.rltj`, then `python3 dprice.py IN.cfg OUT.cfg` (price: 4 units a pixel of height, 24 a step, 00B5 up to page 30) and `python3 pendpay.py IN.rltj OUT.rltj`. Tables, pairs and splits come from lane O2's newest config (tried with e101), the start rows from the idle rows of a closed outdoor book cut down to the two ends:
- falling: 00B5 = 02, 00CE = 00-05, 000E = 08-0A 0C, 009F = 00-05, 04 only with 0433 = 00-7F, 05 only with 0433 = 00-0F and 070A = 90, 001D = 01-02, 0712 = 0723 = 01;
- dying: 000E = 0B, 00B5 = 00-02, 009F = FC, 001D = 01, 0747 = FF, 0057 = 0712 = 0756 = 00;
- both: 0757 = 0752 = 07A2 = 07FC = 07FD = 00.
RUN: 192 of 192 real ends (155 dying, 37 falling, memory 00 at power-on) lie in these rows, sets and pairs at once (evfit.py). The dying Mario falls with the force 28 whatever 070A says (B3B9-B3C1), so his 009F never gets to 05 [READ; seen 04 with 0433 = 00 20 28 48 50 70 78 7A].
**Ends:** 0772 = 00-02 (wanted), 00B5 = 30-7F (used up: at least 1,961 steps later [CALCULATED]); alarms for 0725 = 10, 000E = 03-05, and back in the picture alive.
**Runs** (builder A, all WRITER, all not closed): d2 902,468 rows (start rows too wide: he came back into the picture), d3 212,711, d4 593,573 (stop at BFF3: carry open for the dying Mario), d5 = d6 571,323 (pending rows without the 24 units of the step already paid), d7 = d8 598,395 rows in 64 s (stop: 1,040 units lost in one step in BFD7: at BFF3 the rows `page stays` and `page + 1` are joined, because ADC 07 at BFF1 leaves carry 0 in both; cure: A exact at BFF3 for X = 00, now in dprice.py), d10 with the cure: see the last line of this part. No unexpected end was seen in d3-d8.
**For everybody who puts 00B5/00CE into a price:** exact in BFD7 for X = 00 have to be 009F (in A) at BFEB, 00CE at BFEB-BFED, 00B5 at BFEF-BFF3 AND A at BFF3.
**So: it is not a small piece** (about 600,000 rows, as large as the outdoor book, because enemies and loader go on), and in all of them 0340 at 92B0 is ASSUMED for dying rows: the limit of 0300 is 7 too high at 80F4 -> 811B when it is counted anew from the start rows' sets. The checker would refuse a book with that.
**Warning for every gate with a price:** start rows whose interrupt is already pending need the 24 units of that step in the price (pendpay.py), or take the price of the exit row as it is.
**What it has to say [RUN, 1,115 lost lives]:** least steps from 00B5 = 02 to 0772 = 00: 243; from 000E = 0B: 207; [CALCULATED from the price alone] 169 from 0205 to 0600, 84 to 0400. It needs no price for the restart (part 7), if the outdoor rows carry the pair (071A, 0725).
**Last run d10 (18:43): 627,591 rows, not closed.** The cure at BFF3 works; now the dying Mario rises without end in the rows (00B5 = FE -> FD, 1,020 units lost), because dbuild.py leaves out lane O2's sum "rise". True: from 009F = FC with the force 28 he rises about 51 px [CALCULATED]. **What piece D needs next, in this order:** (1) the sum "rise" kept, with its value at the start rows; (2) the limit of 0300 for the dying rows (7 too high, else 0340 stays ASSUMED at 92B0); (3) then closing, size and exits. Files: d10.cfg and start-d7-in.rltj in $BOOKS/start-way5/files.
