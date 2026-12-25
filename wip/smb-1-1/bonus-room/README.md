# The bonus room of level 1-1: a limit for the list of picture updates

State: unfinished. One book is accepted by the proved checker, but for a changed game image. The book for the untouched ROM closes in the writer with 42 facts still broken.
Background: `docs/semantics-lift.md` (the lifted machine, the checker). A **book** is a certificate made of contracts, one per routine and case. A **writer** makes it from a settings file; only `liftcheck` decides whether it is right. All numbers for cells and addresses are hexadecimal, limits and lengths are decimal.
Labels: [CHECKER] accepted by the proved checker, [WRITER] computed by the writer and not checked, [READ] read in the game's code, [CALCULATED] on paper.

## What the book claims
The list of pending picture updates starts at 0301, its length is cell 0300. Every coin adds 14 bytes, a hit block 10, a broken one 14 more, the clock 6, the colours 7. The interrupt empties the list, except after a step with a coin (0773 = 06): then it stays. So coins in steps that follow each other let it grow. Behind it lie cells that the game needs, from 03E4 on the state of the hit blocks.
- **Limit:** 0300 never exceeds 226.
- **Start:** first step of control in the room: 000E = 08, 0752 = 00, x (0086) = 18, all 19 coins there, 000F-0014 = 00, 0398 = 00; the program waits at 8057, with the interrupt pending or not. The exact sets are the `alsofirst` lines of the settings.
- **Ways out:** (1) the side pipe: 0752 = 02, 0750 = A5, 0751 = 0A, 0757 = 0759 = 075B = 00, 0772 = 00; (2) a lost life: 0772 = 00, 0757 = 01 (00 if it was the last one), 0750 = 25 or A5.
- **Price** (24 units are one step): side pipe at least 158 steps after the start (3,792 units), a lost life at least 1 [CALCULATED from the prices in v4; the checker has only accepted the smaller of the two as a claim]. All of it comes from the sinking into the pipe (06DE). Way through the room: not priced yet.
- A second start, clock at 000 at the first step (000E = 0B), leaves the room after one step. It belongs in a book of its own, because with it the claim of the section alone is 0.

## What is accepted: v4 [CHECKER]
The image differs from the ROM in one instruction: at C21B the load of cell 0398 is replaced by a load of the constant 00 and a no-operation. So a digit of the list that lands on 0398 has no effect. **v4 therefore says nothing yet about the untouched ROM.**
`liftcheck` accepted it as a section alone: 184,807 rows, 2,782 contracts, 158 rows at the gate, claim 24 units, 80 s, 77 MB, no broken facts. Seven controls were refused: claim one higher, two false facts in a start row (06DE = 50, 0752 = 02), and four changes of the game (no sinking, another play state, a taken coin stays on the map, one digit more in the coin's record).
**Correction (25 December, 03:12):** there is no control for the limits yet. An earlier version of this page said that the checker had accepted limits lowered by one because they had room to spare. That was wrong. Our script changed the limit in memory but wrote the unchanged row, so those files were the accepted gate again, and the checker was right to accept them. They say nothing about the limits. The seven controls above are not affected: they change bytes, the claim or the image, which the script does write.

## The sums
A limit on 0300 alone can't be proved step by step, so the settings contain sums of table values (`psum`, `pfn`), each with a limit.
- **S_b** (b = 4..8; W_b = coins in columns b, b+1, b+2) = 4·[0300] + 68·(coins of W_b left) + (96 − 6·[0784]) + (24 − [0787]) + 4·(([0009] − 1) mod 8). Limit 68·|W_b| + 148 = 692 or 760. The timers pay for hits, clock and colours; a coin pays 56 for its bytes and 12 for the time.
- A run of coins never covers more than three columns, so one window always stays valid. Which ones do is the **kind of the run** (`ptagat`): rows of different kinds stay apart, worked out anew at 80DB, DE22 and BE37.
- **Z_a, Y_b** tie his x to the coins that are left, in 1/16 px (0086, top bit of 0400, timer 0784). A step moves him 40 units at most, a coin is worth 41, a push of 1 px after a hit is paid by 0784.
- **0398 on the untouched ROM:** a digit 01 there makes C21B put an object of kind 2F into the first empty of the places 0 to 5. In places 0 to 4 it does nothing; in place 5 the game could leave its normal course. Four more families exclude place 5:
  - **P_b** = S_b without the five coins of row 3 (0535-0539), limit 556: a run without a coin of row 3 never reaches 0398.
  - **V** = 4·[0300] + the three timer terms, for steps without a coin: at most 256.
  - **U** = taken places 0-4 + [0398 = 01] + coins of row 3 left + [0300 < 98] ≤ 6, and ≤ 5 once the run has taken a coin of row 3.
  - **R_i** = [000F+i is not 00] + [0016+i is not 2F] ≤ 1: a taken place holds kind 2F.
- Each sum over 0300 has helpers for the addresses where the length stands in X, Y, A, 01 or 02.

## What the runs on the untouched ROM showed [WRITER]
| run | new | result |
|---|---|---|
| cl13 | S, Z, Y; 0398 = 00 assumed | closed, 235,946 rows; the limit holds |
| u1, u2 | U, R, P; 0398 open | not closed (a class at the entry of B94B, then too slow); B91E, which puts the object there, didn't carry the sums |
| u3 | B91E carries them | closed, 614,985 rows, 233 broken facts: the place (X) was not exact in C26C and B91E; two blocks put back in one step had not been counted |
| u4 | V; X exact | closed, 410,058 rows, 45 broken: U was lost by an off-by-one |
| u5 | the shifted term [length ≤ 98] | closed; **U ≤ 6 and ≤ 5 at every address** |
| u6 | B94B exact, C047 ends at the event, fireball routines carry the sums | closed, 350,473 rows, 122 s; **place 5 excluded**; 42 broken facts |

## Open
1. The 42 broken facts of u6: 39 come from the test of a fireball against the new object (D6D9, D73E). The kind 2F is known before the call at D71C and forgotten after it. The other 3 are the table of scratch cell 0006, which lacks the values 1E and 4B.
2. The checker has not seen any book for the untouched ROM.
3. A price for the way from x = 18 to the pipe at x = C3: at least 50 steps are wanted. 8 units a pixel give 57 [CALCULATED].
4. The small book for the second start; controls that lower a limit, now with files that really differ (see the correction above).

## Next steps
Split 000F+i and 0016+i again behind D71F, so that R_i gives the kind back (or carry the two cells as a pair); widen the table of 0006; close with 0 broken facts; then `liftcheck` with all controls; then the price on 0086 as a run of its own.

## Traps
- "Closed" is not enough: broken facts and refused entries (`entrychk`) must both be 0.
- The checker never hands a limit on a sum that contains A, X or Y over at a call or a return. Read such small routines in place (`inline`, here 8A97).
- A linear term follows a number that is moved by one, a threshold term doesn't: shift the threshold too.
- Every routine that writes a byte of a sum, and every routine above it, needs `pcarry` and `ptagged`; targets of the jump routine 8E04 are contracts of their own.
- If two kinds of rows are joined that a later branch tells apart, a fact is lost far away from the cause (000E = 06 and 0B at B04C; steps to the left and right in BF0F).
- A store with an open index is split by index and by value. Setting one index apart (X = 94 in the loop 8F47-8F51) made that step 160 times faster.
- One change at a time, with a prediction written down first.

## Making a book
```sh
cd scripts
python3 mk.py ../settings/base-control.cfg $WORK/u6.cfg A B C D E G V H U   # v4: without H and U
python3 edrops.py $WORK/u6.cfg $ROM 71F --temp 0EB | python3 edkeep.py $WORK/u6.cfg >> $WORK/u6.cfg
clang++ -std=c++20 -O3 -march=native -w -DNPS=104 ../writer/writer.cpp -o $WORK/writer   # NPS: at least the number of sums
cd $WORK && BWFORM=compact BWLONG=1 BWEXITOWN=1 BWPAIRS=ok BWLOST=9 ./writer u6.cfg $ROM u6.rltj
```
One thread of a desktop processor: v4 46 s, u6 122 s and 1 GB. It writes the book, `-frames.rltj` (the form with a gate at 8057) and a text listing for `view.py`, `crow.py`, `utag.py` and the others. `settings/v4.cfg` and `settings/u6.cfg` are the finished files. v4 was made with `writer-v4.cpp`; `writer.cpp` adds one speed change. `gate_controls.py` prepares the checker's arguments and controls; it needs the tools of the joining work (see its first lines).
