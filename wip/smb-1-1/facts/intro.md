# Facts about the intro piece: from B2FD (the game asks for 1-2) to the first step of control in 1-2

State: 24 December 2026, 19:55. Cells and their values hex, steps decimal unless marked. Labels as in the brief. "Step" = one run of the picture interrupt. The diary is NOTES.md.

## Short answer
1. **[CHECKER] From every state of the start row (a), no ending of the game (075F = 07 with 0770 = 02) comes within fewer than 528 + p steps**, p as in (c); and every way on leaves through the exits (b). Proved executable 36a1aba72f07, untouched game (sha256 5374abb6..), exit 0, 69 s, 497 MB, one thread. 88 start members cover the start row: each value 00 to 14 of 077F by itself and all 256 together, with and without a pending interrupt, all open cells, registers and shift registers open.
2. **[CHECKER] It is exact for our run**: from its own state (077F = 13 hex) 540 is accepted and 541 refused (gate 7, row 20, exit 2: the price); in the brief's count, with the step of B2FD itself, 541.
3. All 73 false versions are refused at the places named before (section Controls).
4. **What the checker doesn't say by itself**: that the exits (b) stand at the first step with 000E = 08 in area C0. That is how the last book was cut (`endat 32855 1 14 {08}`) and what its exit rows hold [WRITER]; the next piece reads these rows, so it needs no more than (b).

## (a) The start row: files lists/start-A.sets (2048 x 32 bytes, little endian, form of T15q.sets) and lists/start-A.pairs.txt (empty: no pairs), readable in lists/start-A.txt
Idle loop 8057 after the step in which B2FD ran. S = FF, bit 2 of P = 1 (interrupts of the processor off), A, X, Y, the other flags and both shift registers open; picture interrupt switched on, DMC silent; vblank flag and strobe open. Two rows that differ only in the interrupt: row 6 not pending, row 0 pending.
| cells | value | what for |
|---|---|---|
| 0000-0721, 0723-074B, 074F, 0751, 0755, 075A, 075D, 075E, 0761, 0762, 0764, 0765, 0774, 0775, 0777-0779, **077F**-07CF, 07D7-07FF (2,004 cells) | **open** | the first step clears most of them; 0300 and 0301 may name any list; 0747 open |
| 0772 = 00, 0750 = 29, 0760 = 01, 075C = 01, 075F = 00, 0770 = 01 | exact | what B2FD asks for |
| **0757 = 01** | exact | the clock is loaded in F's first step |
| **0759 = 00** | exact | else 8693 shows TIME UP first (longer way, no book for it) |
| 0752 = 00, 0769 = 00 | exact | screen WORLD 1-2 with its wait (T, 127 + p steps) |
| 0773 = 00, 0722 = 00 | exact | no second list, no waiting for sprite 0 and no shuffling in the first step |
| 0758 = 00, 075B = 00, 0771 = 00 | exact | walking by itself, no halfway page |
| 074C 074D 0763 0766-0768 076A-076F 077B-077E 07D0-07D6 = 00, 074E = 01 | exact | as our run has them; I have NOT looked into which of these could be open |
| 0753, 0754, 077A in {00, 01}; 0756 in {00, 01, 02}; 0776 in {00, 80} | small sets | player, size, strength, pause |

## (b) The last row: files lists/end-F.sets, readable in lists/end-F.txt [WRITER; accepted as exits by the checker]
Idle loop after the first step with 000E = 08 in area C0. 4 exits with the same cells (interrupt pending or not, from two rows). 1,528 cells exact, 504 open, 16 in between. The main ones:
- 000E = 08, 0760 = 02, 0750 = C0, 0772 = 03, 0770 = 01, 075C = 01, 075F = 00, 074E = 02, 0752 = 00, 0757-0759 = 00, 0774 = 00, 0747 = 00.
- Mario: 0086 = 28, 006D = 00, 00CE = 30, 0433 = 58, 009F = 02, 0416 = 68, 001D = 02, 0057 = 0705 = 0700 = 00, 0490 = FF; camera 071A = 071C = 00.
- Clock 07F8 07F9 07FA = 04 00 00; 0787 = 18, 0789 = 17, **077F = 04**, all other timers 00; loader 0725 = 01, 0726 = 08, 071F = 00, 06A0 = 18.
- Open: 00F0-00F9, 00FB, 00FC, 0160-01EA, 0200-02FF, 06FC, 06FD, 074A, 074B, 0751, 075A, 075D, 075E, 0761, 0762, 0764, 0765, 0777, **07A2-07CF (with the random numbers 07A7-07AD)**, 07D7-07F7, 07FB-07FF. In between: 0753, 0754, 0756, 0776, 077A as at the start, 0001, 00FA, 01FC, 01FD, 0499, 04AC-04AE, 06D5, 0778, 0779.

## (c) Steps as a function of 077F = q (at the idle loop after B2FD's step)
| q (hex) | 0747 = 00, 01 | 0747 = 02 or more | **promise of the books** |
|---|---|---|---|
| 07 to 80 | 528 + q - 7 | 528 + q - 6 | 528 + q - 7 |
| 06 | 548 | 528 | **528** |
| 00 to 05 | 542 + q | 543 + q | 542 + q |
| 81 to FF | 542 | 543 | 542 |
- With the step of B2FD itself (as the brief counts): one more. With the interrupt pending: one less.
- Steps [PLANTED, steps2.c]: 1,293 cases, compared by the program, 0 differ. Promise [CHECKER]: each value 00 to 14, and 528 for any value.
- The second column exists because 0747 above 01 stops the interval timer for the first step. 0747 = 00-01 as a table would change only q = 06.
- Parts: A 1, P 6, T 127 + wait, U 17, W 177, Q 158, L 24, F 18.
- **As a price**: d = 24, gate 0 has one term, f[077F] = 24 x (121 - p(q)), rows g = 0 (not pending) and 24 (pending). A piece in front whose exit knows 077F = 13 gets 540; one that leaves 077F open gets 528.

## (d) What the pole piece has to hand over at B2FD
Every cell of (a) that isn't open. Test: `python3 fit.py BOOK.rltj` (the rule of the gates in Python, seconds). **f6 of the pole lane: 0 of 108 exits fit, and only two cells are in the way: 0757 (open there, must be 01) and 0759 (open there, must be 00).** All others fit, 0300 = 00-97 and 0747 = 00-EC included.

## Controls [CHECKER]
| set | cases | result |
|---|---|---|
| CHAIN.json (our exact state) | the chain; one step more; a wrong start; 8 changed games; 42 false gate rows (registers, bits, set, table, price, next row too wide, at each of 7 joints); a book left out; a false set and a false price inside each of 8 books | 1 accepted, 69 refused, all where expected |
| CHAIN-wide.json (the whole start row) | the chain; one step more; one single start raised by one step (any 077F to 529, 077F = 07 to 529, pending to 528) | 1 accepted, 4 refused, all where expected |

## No ending inside (brief, point 2)
lists/all.sets = union of the eight tables: every state of the stretch, in the middle of a step too, lies in it; 0770 = {01}, 075F = {00}; no pairs needed (lists/all.pairs.txt is empty). It is a union: each stage is closed for its own table, the union alone is not claimed to be closed.

## Files
`$BOOKS/intro-1224/`: `checker/` (exactly what was accepted: book-0 to book-7.rltj, wide.rlg + wide.rlft, ours.rlg + ours.rlft, cases, answers), `books/` (X-frames.rltj, X = A P T U W Q L F, for chain.py), `cfg/` (settings, my writer bw96i.cpp with its program bw, scripts, states at the borders). To make it again: `./chain.sh A P T U W Q L F`, then `python3 chain_i.py CHAIN-wide.json look | build | run 51495057550`.
For a longer chain: d = 24, gates of format 3 (word `fmt3` in the settings of the writer), no sums, no pairs; the tables of neighbours may differ, only d must be the same.
