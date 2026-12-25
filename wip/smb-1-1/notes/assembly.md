# How the pieces of the 1-1 proof become one bound (main, 24 December 2026, 17:22)

Goal, first version: **no ending of the game within about 1,950 frames of the first Start press** (372 proved today; best run 3,496). The end of the chain is the first step of control in 1-2. Everything the player can speed up is priced so simply that no fact about Mario's speed, the camera or camera pushes is needed. A second version (camera law, 2.5 px a step) adds about 350 frames later and changes only the outdoor book.

## 1. The price outdoors: the loader and the clock, nothing else
READ: AF6F runs at most one loader task a step (071F), eight tasks make two columns (raised at 071F 5 -> 4 and 1 -> 0). So the loader draws **at most one column in four steps, whatever Mario, the camera or a camera push does.** The clock falls by at most one unit in 24 steps (0787 = 18 hex at each tick), and in the castle every unit that is left costs one step.

    phi(p) = (8 - p) mod 4                                     for p = 071F
    Q = 4 * (16 * 0725 + 0726) + phi(071F)                     rises by at most 1 a step
    R = 23 * Q - 24 * (100 * 07F8 + 10 * 07F9 + 07FA) - 0787   rises by at most 24 a step

RUN: checked in 11 recordings, 7 of them different (corrected 17:42, "12" was wrong), with the complete processor (`task6/loadprice.c`), among them the ground, the wall, x - camera = 240 and the camera jumps: Q never more than 1, R never more than 24.
As terms of a price (all tables >= 0), **d = 24, seven terms**: 0725: 1472 v; 0726: 92 v; 071F: 23 phi(v); 07F8: 2400 (9 - v); 07F9: 240 (9 - v); 07FA: 24 (9 - v); 0787: 24 - v (v up to 18 hex). Splits are needed only where these bytes are written: 92DB to 92E8, 92B7, 92BF, 8F5F to 8F9D for the clock's digits, B788, the timer loop at 8119 for 0787. Between the stores `g` carries the difference (0726 = 10 before the wrap, low digit before high digit).
Every file and gate of the chain needs the same d, so: **d = 24 everywhere.**

## 2. The pieces
| Piece | From -> to | Least steps | Who |
|---|---|---|---|
| P | first Start press -> control in 1-1 | 152 [CHECKER, part of 372] | done; start row to be compared (piece "start") |
| O | outdoor play, three ways in: page 0 (after P or a lost life), page 5 (after a lost life), page 10 (after the pipe) | loader from 24 to 58 for the pipe: 136; from 184 to 199 for the pole: 60; from 24 to 199 straight: 700 | lane O2 |
| S | pipe touched (000E = 03, 06DE = 30) -> control in the bonus room | 90 | room (old sinking book o19 is CHECKER) |
| R | bonus room -> side pipe (000E = 02) | about 70, or 0 at first | room |
| U | side pipe, loading of page 10, way up -> O at page 10 | 160 + 121 | room |
| F | pole touched (000E = 04) -> B2FD | about 110 + clock units left + 130 | pole |
| I | B2FD -> control in 1-2 | 541 | intro |
| D | lost life (Mario below the picture or 000E = 0B) -> back to O at page 0 or 5, or title | see 4 | start (way back is CHECKER) |
| X | past the pole (0725 = 10 hex) | - | pole: exclude it or close it |

Between two pieces stands a **gate** (docs/semantics-lift.md, "Gates"): a table with sets, pairs and sums, the price list, d, a claim and rows. A piece delivers: its books; for each way out one row with everything that holds there (set per cell, pairs, limit on 0300); and it accepts as its start the row of the piece before. **An exit row must lie inside the start row of the next piece, byte by byte.** Please write your start and exit rows in the form of `gen/room/T15q.sets` and `pairs15q.txt`, and compare with the neighbour's as soon as both exist.

## 3. The sum
152 + 136 + 90 + 70 + 160 + 121 + 60 + 110 + (400 - units used) + 130 + 541 = about 1,950 [CALCULATED]. The way through the pipe is the shortest one in this price (637 steps before the pole against 700 straight on), so camera pushes give nothing in version 1.
Second version: 2.5 px a step up to the pipe (+ about 190), and in the last stretch if no push is possible there (+ about 150).

## 4. A lost life
It leads back to page 0 or, if the camera was on page 5 or more, to page 5 with the loader at column 104. The loader may have been late before (073D up to FF, in a freak case more), so the restart can win up to about 34 columns = 125 steps in this price. Falling out of the picture costs more than that: he has to pass 00B5 = 06 (04 with 000E = 0B) at 5 px a step at most (at least about 110 steps from the lower edge), then 31 steps of way back. So piece D gets its own small book with a price on 00B5 and 00CE.
**For O this means: the book may end as soon as Mario is below the picture (00B5 = 02) or 000E = 0B.** Nothing that happens further down has to be followed there.

## 5. Order
1. O closes with nothing assumed (lane O2; S1, S2, S3, start cells). 2. Each other piece closes with its own table. 3. O gets the price of section 1. 4. Gates, whole chain on the proved checker here. 5. Hosted job, then the public bound.

## Corrections, 17:52
- **F**: "about 110 steps from the touch to B2FD" is wrong: 63 [RUN, `edge_pole.pad`, x - camera = 242], 1 to 2 [PLANTED, touch while rising at height A5 to A7]. Version 1 counts F with 1 step until its own book proves more: the sum falls from about 1,950 to about 1,840 [CALCULATED].
- **O** ends at 000E = 03 too (the pipe is touched); the 48 steps of sinking belong to piece S.
- **I**: 529 + p steps from B2FD to control in 1-2, p = (077F - 7) mod 21 (lane F) [CALCULATED, 252 planted cases exact].
- **D** (falling out of the picture): no fact about the music is needed. He falls at most 5.06 px a step, so 00B5 and 00CE go into the price; forty pages more cost 2,000 steps.

## State and changes, 18:51 (main). This section wins over the older ones where they differ.

**1. The outdoor book is two books with a gate between them.** O1: first step of 1-1 to the first step end with 0725/0726/071F = 04/02/07 (loader column 66), counts lane. O2: from there on, plus the starts on page 5 and page 10, lane O2. O1 needs the facts about enemy places, camera and pushes; O2 needs none of them.

**2. Exits carry the loader's place** (`camera/w/apply_exits.py`, option exits=1) [WRITER on e83]: pipe touched only with Q at least 230, so 129 steps from control; pole touched only with Q at least 794, so 669 steps from control. O starts with 000E = 00, never with 03.

**3. What is accepted by the proved checker, each file for itself:**
| Piece | File | Steps |
|---|---|---|
| P: first Start press to control | p152 | 152 |
| P runs into the starts of play | `start/p152link.py` | - |
| first step of control (S0) | s0u0, s0u5; four rows at the end, clock 401 known, 0757 = 0752 = 00 | - |
| way back after a lost life / game over | way7, nine starts of play | 151 / 159 |
| loading the room / loading page 10 | s3, u3 | 24 / 24 |
| way up behind the pipe | u09 (ends one step before control) | none yet |
| screen WORLD 1-2, the wait | T | 139 |
| the room | r24, on an image that holds 0300 at 89 hex: one assumption left | none yet |

**4. Piece D gets smaller.** As a book of its own from 00B5 = 02 / 000E = 0B on it has about 600,000 rows, because it carries the whole loader (324,000 rows) and all enemies again. But the loader soon rests: below the picture B0xx sets 0723 = 01 (no scrolling), and a dying Mario has speed 0, so he doesn't scroll [from memory, to be READ before it is used]. So:
- O1 and O2 go on until 000E = 0B or 00B5 = 02 or more AND 071F = 00 AND 073D = 00-1F. Those few steps share all loader and enemy versions of the outdoor book.
- D starts there, with a resting loader: 92B0 is never called any more, no loader rows. In D no block can be hit (DC64 leaves at once for 00B5 not 01 and for 000E = 0B) and no enemy can touch him.
- D keeps the price on 00B5/00CE and the sum "rise" (start lane, d7 to d10: 009F exact at BFEB, 00CE exact at BFEB-BFED, 00B5 exact at BFEF-BFF3, A exact at BFF3).
- Out of D: 0772 = 00 with 0757 = 0752 = 07A2 = 07FC = 07FD = 00 and 075B, 0762, 0751 each exact (nine starts of way7).
- The restart on page 5 wins at most 104 - 66 = 38 columns = 146 steps, less than the way back (151 + 1): page 5 is reached only in O2, which begins at loader column 66, so no pair (071A, 0725) is needed (corrected 21:51). D has to count at least 15 steps more than its price loses at the start.

**5. New piece T0: the title and its demo after a game over.** After a game over the title starts its demo about 493 steps later (0770 = 00, 0772 = 03), and today every certificate ends there ("all states", promise 0). Without this piece no chain can promise more than "first game over + 493". Wanted: from the title after a game over, for every button and every phase of the timers, no ending for one whole pass of the demo (1,070 to 1,119 steps in the runs) and back to the title; Start on the title leads to a start of play as after the first Start press.
Until it is there, the bound can count the lives: a term on 075A, 151 steps for each life lost.

**6. The room's assumption** (0300 at most 89 hex; true is 79 hex: at most 6 coins in steps that follow each other) has to become a fact of the book.

**7. The sum now** [CALCULATED]: 152 + 129 + 440 (sinking 48, loading 42, room 69, side pipe 160, page 10 and way up 121) + 57 (page 10 to the pole) + 1 + about 375 (units of the clock) + 5 (or 140 with the flag's stages) + 529 = **about 1,690, or 1,825 with the flag's stages.** With 63 steps from the touch to the countdown: + 62. Straight on instead of the pipe: 669 instead of 626, dearer.


## 24 December, 22:03 (main): order of the chains, one price (WINS over the sections above where they differ)
From `joint/BORDERS.md` (lane joints): the clock can't pass through members, so the clock's price brings nothing until s3 and u3 are books with gates.
1. **Chain 1**, to the touch of the pole: p152, S0, O1, O2, s3, r24, u3, u09, D, way7, T0 (way8). About 784 [CALCULATED].
2. **Chain 2**, with F (4 steps) and I (528 + p) behind it: about 1,315 [CALCULATED].
3. **Chain 3**, the clock counted: s3 and u3 as gate books (lane F after F), clock terms as a switch in O1, O2, room, side pipe, way up, F: about 1,690 [CALCULATED].

**Price for chains 1 and 2 (d = 24):** 0725: 1536 v; 0726: 96 v; 071F: 24 phi(v), phi = (8 - v) mod 4. No digits, no 0787. The version with the clock (1472, 92, 23 phi, digits, 0787) stays as a switch for chain 3.
**Lost life:** restart on page 0 has 151 steps to spare. Restart on page 5 (only from O2, loader column at least 66): 4 x 38 = 152 against 151, so D has to count at least 1 step more than it loses at its start.
**Bytes from before play that nobody writes** (074C 074D 075D 0764 0777 0779 07A3-07A6 07D7-07F4) stay open in every table and start row, in I too (one more run).
