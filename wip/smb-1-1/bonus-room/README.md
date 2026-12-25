# The bonus room of level 1-1: a limit for the list of picture updates

State (25 December, 03:16): the limit is accepted by the proved checker on the untouched ROM, for this section alone (book u7). Not done: joining it with the books before and after it, a price for the way through the room, a second start.
Background: `docs/semantics-lift.md` (the lifted machine, the checker). A **book** is a certificate made of contracts, one per routine and case. A **writer** makes it from a settings file; only `liftcheck` decides whether it is right. All numbers for cells and addresses are hexadecimal, limits and lengths are decimal.
Labels: [CHECKER] accepted by the proved checker, [WRITER] computed by the writer and not checked, [READ] read in the game's code, [CALCULATED] on paper.

## What the book claims
The list of pending picture updates starts at 0301, its length is cell 0300. Every coin adds 14 bytes, a hit block 10, a broken one 14 more, the clock 6, the colours 7. The interrupt empties the list, except after a step with a coin (0773 = 06): then it stays. So coins in steps that follow each other let it grow. Behind it lie cells that the game needs, from 03E4 on the state of the hit blocks.
- **Limit:** 0300 never exceeds 226.
- **Start:** first step of control in the room: 000E = 08, 0752 = 00, x (0086) = 18, all 19 coins there, 000F-0014 = 00, 0398 = 00; the program waits at 8057, with the interrupt pending or not. The exact sets are the `alsofirst` lines of the settings.
- **Ways out:** (1) the side pipe: 0752 = 02, 0750 = A5, 0751 = 0A, 0757 = 0759 = 075B = 00, 0772 = 00; (2) a lost life: 0772 = 00, 0757 = 01 (00 if it was the last one), 0750 = 25 or A5.
- **Price** (24 units are one step): side pipe at least 158 steps after the start (3,792 units), a lost life at least 1 [CALCULATED from the prices in v4; the checker has only accepted the smaller of the two as a claim]. All of it comes from the sinking into the pipe (06DE). Way through the room: not priced yet.
- A second start, clock at 000 at the first step (000E = 0B), leaves the room after one step. It belongs in a book of its own, because with it the claim of the section alone is 0.

## What is accepted [CHECKER]
- **u7, untouched ROM, nothing assumed.** `liftcheck` accepted it as a section alone: 350,219 rows, 5,042 contracts, 302 rows at the gate, claim 24 units, 189 s, 142 MB. That means: every contract is right, every row at the gate fits its contract, and every way out fits a row of the gate or leaves the section. It does not mean that the ways out fit the next books; only the joining checks that. The claim is that small because it is the smallest over all ways out, a lost life included.
- Four controls were refused: the claim one higher, a false fact in the start row (06DE = 50), and two changed games (a taken coin stays on the map; one byte more in the coin's record).
- **v4, a trial image**, the step before u7: at C21B the load of cell 0398 is replaced by a load of the constant 00 and a no-operation, so a digit of the list that lands on 0398 has no effect. 184,807 rows, 158 rows at the gate, 80 s. Refused there: the four controls above, 0752 = 02 at the start, no sinking into the pipe, another play state, the limits of Z_5 and Y_9 one lower, and the set of 0300 without 226.
- The limits of S_5 and S_7 one lower are accepted in v4, and rightly so: they follow from the limits on other sums. `gate_controls.py` works that out and leaves such sums out.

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
| u7 | the place (01) stays exact in the box test E329-E387 for fireballs; 1E and 4B in the table of cell 0006 | **closed, 350,219 rows, 138 s, 0 broken facts; accepted by the checker** |

## Open
1. Joining: the ways out have the form that the next books ask for in v4 [CALCULATED]; for u7 this has not been compared yet.
2. A price for the way from x = 18 to the pipe at x = C3: at least 50 steps are wanted.
3. The second start (clock at 000).

## Next steps
A price on 0086 and 0400: 9 units a pixel and 4 for 0400 >= 80, counted from x = 18 to C3. A step moves him 2.5 px at most, so it costs at most 23 of 24 units, and the way costs 64 steps [CALCULATED, not run]. A push out of a wall to the right happens only if his speed is not to the right, so the rows with 0057 in 01-7F have to stay apart from the others between BF0F and DF4B.

## Traps
- A control can be void. An earlier version of this page said that limits lowered by one had been accepted because they had room to spare. That was wrong: the script had written the accepted file again, without the change. It now stops if a control equals the accepted file.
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
python3 mk.py ../settings/base-control.cfg $WORK/u7.cfg A B C D E G V H U   # v4: without H and U
python3 edrops.py $WORK/u7.cfg $ROM 71F --temp 0EB | python3 edkeep.py $WORK/u7.cfg >> $WORK/u7.cfg
clang++ -std=c++20 -O3 -march=native -w -DNPS=104 ../writer/writer.cpp -o $WORK/writer   # NPS: at least the number of sums
cd $WORK && BWFORM=compact BWLONG=1 BWEXITOWN=1 BWPAIRS=ok BWLOST=9 ./writer u7.cfg $ROM u7.rltj
```
One thread of a desktop processor: v4 46 s, u7 138 s and 1 GB. It writes the book, `-frames.rltj` (the form with a gate at 8057) and a text listing for `view.py`, `crow.py`, `utag.py` and the others. `settings/v4.cfg` and `settings/u7.cfg` are the finished files. v4 was made with `writer-v4.cpp`; `writer.cpp` adds one speed change. `gate_controls.py` prepares the checker's arguments and controls; it needs the tools of the joining work (see its first lines).
