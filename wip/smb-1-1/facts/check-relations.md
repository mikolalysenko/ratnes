# Check of "counts" and "camera" (for lane O2, main and the helper in `proof/first`)

Final, 24 December 2026, 21:50. Labels as in the task; own programs in src/, diary in NOTES.md. Cells and values hex; px, columns, steps and counts decimal. O1 = 1-1 up to loader 04/02/07.

**Short.** What the proof needs from both pieces holds: S3a, S3b, S3c, P1, L1 and the exits (camera), U*, S4, "0739 = 0B at the record", "the first free place takes the vine", claims 1 and 3 in the corrected form (counts). No reachable state of O1 breaks one of them. Two sentences are false as written (1.1, 1.2), one comparison is not decided (1.3), one label is too much (1.4). Nothing built so far uses these four, and what to take instead stands beside them. All files can be read in, also with the generator of 19:47.

## 1. What is wrong, and what to take instead
**1.1 counts, section 0, claim 5** ("in the freeze after a hurt 0110+X = 00 or 012C+X <= 0747 - CF"): **false** once an enemy is on the block that is hit IN the freeze: it gets 012C+X = 30 there. State [PLANTED, mine2.txt: 71,545 steps above, by up to 47]: 000E 0A, 0747 EE, 0784 10, place 4 = 01, kind 06, state 22, 0110/012C = 01/2F; the limit is 1F. In real play up to column 65 only the map excludes it (blocks in rows 3 and 7 of columns 16-24, the goombas walk on the ground) [ARGUED], and lane O2 asked for a form without the map: the line would break at DA16.
What it was for ("no second hit with 62 waiting in the freeze") is true, for two other reasons; either is enough:
- **By U (cheapest in O1):** 62 needs four dead ones in places 0-4 with r(0739) = 0. The one that hurt him is alive and in a place too: that would be 5, U allows 4. That enemy can't be cleared in the freeze (117 px of camera at most, 140 needed). (As in claim 1: 0131 not paying.) [ARGUED]
- **By the clock:** at BCED with 000E = 0A 0300 is never 3E. 0787 is not 00 at any step end of the freeze: a hurt needs 00B5 = 01, B74F runs in the same step with 000E = 0A and turns 00 into 18, then 0787 stands still while 0747 runs. So no clock record comes in, and neither 62 nor 62 - 10 (put-back) is a multiple of 7. As a pair: (0747 not 00, 000E = 0A) -> 0787 = 01-18. [ARGUED; PLANTED: 23,383 hits in the freeze, 0300 = 00 or 07 in all, 0787 never 00]

**1.2 camera, P3 (b), "48 px with any byte"**: **false**, 49 px while 079E runs (at odd 0009 the drawing is left out, so 0755 is one step old) [PLANTED, 667,000 pushes with byte 80]. Safe: 50. **"At most 29 px" holds**: a hit can only leave bytes up to 6A (106) or from 9A on (all 485 records x 16 values, stray.txt), and with those it is 25 px, 28 while 079E runs.

**1.3 camera, P3 (c), "19 pushes of at most 29 px are 551 px: not enough"**: **not decided.** It leaves out a push that is repeated in the freeze after a hurt: + 57 px seen in one step [PLANTED], up to about 109 px for each hurt that he survives. So "the pipe is also shorter in x" isn't shown. P1 doesn't need it.

**1.4 camera, P4, line "page 10 -> pole", label "WRITER (x7p)"**: too much. x7p has one start row, on page 00; of 338 states behind the room 1 lies in its rows. The 57 columns are ARGUED (L1, P1) until a start row on page 0A is in.

## 2. Good to know when you build
- **Start row of the priced book:** x7p's start row wants 07F8-07FA = 04 00 01, but in 106 of 149 recordings 1-1 begins (000E = 00) with 00 00 00; the entrance step (9185-918E) writes 401. Let the priced piece begin one step later (000E = 07) or give the first step a row of its own. o1j takes both.
- **D behind the first push:** the exact greatest value of 073D + f(071F) is 148 for any w = 06FF + 03A1 up to 80 hex [CALCULATED, complete]. The "140" in FROM-A1958.md and VERDICT.md needs w <= 120; with the bytes that a hit really leaves (w <= 109) it is 129. A book that allows every byte up to 80 has to take 148 or 151.
- **For "0739 at most 0B" at the record** it is enough that 073D has not run over: camera = 672 + 073D <= 927 < 977.
- **Claim 1 in real play:** all 14 hits with 62 waiting that recordings of 1-1 contain (one push and its variants, column 123) are the exception "three places and the item": 012C-0131 = 2A 2A 2A 00 00 2A. "Four of 012C-0130" alone would be wrong there [RUN, realpush.txt].
- **"Two pushes at least 19 steps apart" holds, but only because of the clock:** 62 needs the clock's 6 bytes, so 0787 = 16-18 before both hits, so the hits are at least 22 steps apart; least distance of the pushes seen: 20 [PLANTED]. Without the clock 15 are possible.
- **When a second push makes 073D run over** (S3b, "about 53 steps"): up to 56 steps apart with w = 109; in a book that knows only 06FF <= 03 up to 80, with any byte 120 [CALCULATED, model2.txt].
- **X law (only for a price on x):** at x = 0 with the camera at 0 a wall at his side pushes him to x = FFFF. Not in play before column 65 [PLANTED only], but keep 006D = FF out of the rows or allow it.
- **P1 and the pole:** in the step of a low touch (000E 08 -> 05 at once) V may rise by 784; behind the pole R rises by up to 47, as the piece says. P4's last line is 528 + p now, not 529 + p (intro, CHECKER).
- **o1j is not a book for the checker yet**, as its author says: it stands on four named assumptions and the promise `pair`. S4, Q, D and "one push only" as sums are not started.

## 3. The files
| File | Test | Result |
|---|---|---|
| counts/w/mk-o1j.py | run in a copy | o1j.cfg byte for byte; also works on top of e118.cfg (settings only) |
| camera/w/apply_exits.py | on lane O2's coarse.py of 19:33 and of 19:47 | without `exits=1` byte for byte his settings, with it 237 lines more (19:47); with `cut=66` too. Writer, 170 s on the 19:33 version: no stop, no row at DE75, not closed |
| o1j.rltj | 29,753 steps of play, 119 million instructions | none outside a row, no store outside the table; U* <= 4 follows from all 155 rows of AF01 and all 110 of 8057 |
| x7p.rltj | 19,879 steps, 73 million instructions | none outside a row; ends at AF92 as in FACTS.md; price terms = P1's formula |

## 4. Statement by statement
| Piece | Statement | Holds | How I tried to break it |
|---|---|---|---|
| counts | U* <= 4 | yes | 330 million steps of random play from 94,184 recorded states (wait, walk back, second player, clock 1-3 units, pushes, hurts, Mario put anywhere); rows of o1j |
| counts | S4 (least right edge for each 0739) | yes | same; enemy list decoded from the ROM by myself gives the same table |
| counts | 0739 = 0B at 04/02/00 | yes | same, 1.3 million times; needs "at most one push, counted once" |
| counts | with 0398 = 01 only X = 0-4 at C21B; first free place takes the vine | yes | 463,032 plantings, every pattern of places, freeze, push, pause: 448,300 of 448,300; with five in use 01 stays |
| counts | S1 <= 4 early | yes | same play; breaks only with timers put on living enemies by hand |
| counts | claim 1 (0131 not in 27-2A), claim 3 (<= 20 + 0784) | yes | 231 planted hits with 62 waiting, 773 later ones; greatest difference 31 of 32 |
| counts | claim 5 | **no** | 1.1 |
| counts | one of 0-4 free at 0739 = 1D | yes | never more than 2 in use |
| counts | kind := 03AE AND 1 (E02D) | yes | happens with real buttons (camera 1214); state 22, so that enemy is dead |
| camera | S3a, S3c, values inside the step | yes | complete small model from the listing; 1.06 million steps with the values read inside the step |
| camera | S3b (Q >= -384 always) | yes | up to two run-overs seen, never below |
| camera | P1 (Q + 1, R + 24 a step before the pole) | yes | all of the play above |
| camera | L1, exits, the facts behind `exits=1` | yes | all of the play above |
| camera | X law up to column 65 | yes | see 2 for x = 0 |
| camera | 128 px a push, 29 px with real bytes, 19 steps apart, 19 pushes | yes | the number 19 of pushes is ARGUED, recounted, not tested |
| camera | 48 px with any byte | **no** | 1.2 |
| camera | P3 (c) | **not decided** | 1.3 |

Not tested by me: the parts of P4 that come from other pieces (room, pole, castle), and whether the promise `pair` in o1j can be replaced by `canon`.
