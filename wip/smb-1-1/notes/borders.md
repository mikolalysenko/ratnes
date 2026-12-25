# Borders of the 1-1 chain: does the end of each piece fit the start of the next one?
24 December 2026, 22:02 (lane joints). Compared with the checker's own rules in Python (fit.py, borders.py: `gates.crosses` for exit -> row, `lacks` for exit -> member), on the pieces that exist today; stand-ins are marked *. [CALCULATED] throughout: nothing here was given to the checker. Full lists, byte by byte: `b/NUMBER.txt`. "Exit side" = the end of the piece in front has to say more; "start side" = the start row (and table) of the next piece has to allow more. Cells hex, steps decimal.

| # | Border | Fits | What doesn't fit | Side that changes, whose job |
|---|---|---|---|---|
| 1 | p152 -> starts of play (way7) | yes [CHECKER, start lane] | - | - |
| 2 | starts of play -> S0 | 18 of 18 | **done [CHECKER]**: four books in the common form (`joint/s0/s00n s00p s05n s05p`), pending and not pending | - |
| 3a | S0 page 0 -> O1* (o1j) | 0 of 2 | 0300 = 07/0E with 0301 = 3F; 0739 = 03; the bytes of note A; interrupt pending | start side: **lane O1** |
| 3b | S0 page 5 -> O2* (x7p) | 0 of 2, no such start yet | loader 06/08/00, map of page 5 (0530-069F), as 3a | start side: **lane O2** |
| 4 | O1* -> O2* at loader 04/02/07 | 0 of 12 | map: O1's sets of the block buffers aren't tied to the loader (10-15, 25 everywhere), O2 knows most columns exactly; 0398 = 01 in 4 exits; 001A = 2F; 0300/0301 (limit 1, exits up to 2); 000E = 03-05 | exit side **lane O1**: map cells as loaded by columns 0-65, 0398 not 01, end after list 1 is written out (0300 = 0301 = 00 or the limit). Start side **lane O2**: 001A with 2F, 000E 00 and 02-0C as O1 ends |
| 5 | pipe -> loading of the room and fall to control (`entry/e00.rlft`, `e05.rlft`, one per value of 0762) | 0 of 168 (o1j), 0 of 6 (x7p) | piece behind it **done [CHECKER]**. The exit has to say `entry/hand-rows.txt`, rows 32 to 35: 0750 = C2, 0751 = 00, 0752 = 01, 0772 = 00, 0757 = 07A2 = 07FC = 07FD = 075B = 00, 0762 one value per row, digits at most 0F. x7p stops at the touch (0772 = 03): the 48 steps of sinking (06DE 30 -> 00) have to be counted in O1 | exit side **lane O1** (and **lane O2** if O2 has a pipe exit) |
| 7 | D -> way7 | **384 of 384** | **done [CHECKER]**: falling and dying (`joint/dying/F4-frames, K4-frames`: lane falling's books with a price that also rises below the picture, and 39 bytes from before play opened) through my hand-over book into way7 | - |
| 7a | falling / dying in O1, O2 -> D | not there yet | what D asks: `b/D-start.txt`. **00B5 = 02 (at most 03) when falling, 00-01 when dying**: each page lower costs 43 steps of the promise | exit side **lane O1**, **lane O2** |
| 7b | lost life in the room and in the side pipe -> way7/way8 | p15: 4 of 16 as delivered; **32 of 32** with start at control and `entry/exitclass.py` | ways out apart by 075B and 0762 (six lines, 229 rows more); the lost lives with 0752 = 01 are gone since the room starts at control | room book of **lane room** (coinlimit): paste both scripts of `entry/` |
| 9 | pole touched -> F (chk-f6f, lane F's c1/c2) | 0 of 14 looked at | the file has one entry only, for ONE loader place (0C/0C/07, 0721 = 98; note E); 0752 0757 0759 open in the exits; 0750 = C2; 001B: exits 00-01, 2E, 30, 31; 000F and 0014 also 00; 009F also 06-FA, 00CE also C0-CE, 00B5 open; map cells also 12, 13, 57, 58, 60, C1; 0340, 0300 up to A5; interrupt pending | start side **lane F**: all loader places at once (or one row each), pending too. Exit side **lane O2**: 0750 {C2}, 0757 = 0759 = 0752 = 00, 00B5 = 01, 00CE and 009F as at a touch, 001B = 30 from the pole's column on |
| 10 | first step of control -> room | **64 of 64** (p15 with `entry/startcontrol.py`) | second start row for the clock at 000 (000E = 0B); table of 00EB and 06D5 a little wider | **lane room** |
| 11 | side pipe -> u3 (two versions, 0762 = 00 / 05) | **16 of 16** (p15, same changes) | u3 now also holds 0757 = 07A2 = 07FC = 07FD = 075B = 00 and digits at most 0F [CHECKER, alone and in the true chain] | - |
| 12 | u3 -> way up (`rise/v27-frames.rltj`) | **4 of 4** | **done [CHECKER, true chain]**. v27 = the lane's v25 with 29 more bytes held | - |
| 13 | way up -> O2* at page 10 | no such start yet | exits exact: loader 0B/08, 000E = 08, both walkers, timers (proof/coins/FACTS.md C7). Second way out, clock at 000 -> dying: **2 of 2 rows of K4, done [CHECKER, true chain]** | start side **lane O2**: page 10 row |
| 14 | B2FD, F -> I | **108 of 108** (chk-f6f) | (but note A) | - |
| 15 | F: exits dying, loader page 10 | gone | lane F, 22:20: neither will be in the final F (6,785 planted runs never die; one lap holds all 256 pages) | - |
| 16 | game over -> title -> start of play (way8) | members 0-34 as in way7 | **done [CHECKER 51712393736, main]**: one file, 2,534.5 s; in the chain with stand-ins it passes the program without contracts in 38 minutes on one thread | - |

## A. Bytes that nobody writes run through ALL pieces (new)
S0 hands on what the start of play leaves open: **074C 074D 075D 0764 0777 07A3-07A6 07D7-07DC open, 0779 = 1E with any of the three top bits, 07DD-07F4 = 00-0F.** Every later piece has to take them, not only the first one. Today they want less: O1, O2, F (all of them); r24, u09, s3, u3 (074C 074D 075D 0764 0777 0779 07A3-07A6; s3 also 07D7-07DC); **I: 074C and 074D = 00 in its start row**, so F -> I will stop fitting as soon as F allows them. Cure: these bytes open in every table and start row; nobody reads them (start/FACTS.md part 1).

## B. An exit into a MEMBER counts only known bits, not sets
Read in typed_serve.rt (`home`). The pieces' exits know 1 byte by bits, the entrances of s3, u3, way7 ask for 65 to 100. **The lanes need not do anything about it:** I put a small hand-over book in between (one instruction at 8057, start row by sets, exit by bits, splits 075B 0762 0751). What it needs from the piece in front: the SETS have to be right, as in the table above.

## C. The clock can't pass through members (new, decides which number we get)
Behind a member the price starts anew: at the exit into s3 the clock counts at the lowest price its listed sets allow, at the row behind s3 at the highest. So with s3 and u3 as members the units of the clock are lost on the way through the pipe, and F gives only 4 steps there instead of about 375.
| Chain | needs | about |
|---|---|---|
| 1, to the touch of the pole | no clock at all. With the price for the loader alone (0725: 1536 v, 0726: 96 v, 071F: 24 phi) 134 + 58 instead of 129 + 57 | **784** (778 with the clock's terms) |
| 2, with F and I, s3 and u3 as they are | no clock either (F counts 4 steps, I 528 + p) | **about 1,315** |
| 3, the clock counted | s3 and u3 as books with gates (24 steps each, like I's loading parts), clock terms in O1, O2, room, side pipe, way up; at lost lives rows with 07F8 = 04 only together with 07F9 = 00, 07FA = 00-01 | **about 1,690** |

## D. Price at the exits
| Gate | carries | should |
|---|---|---|
| O2* (x7p), loader part, from Q = 96 | pole touched 668.9 steps; pipe touched from loader 03/09/02 on 128.4; past the pole 889; lost life from 0 on (rows join 0726 = 00-0F: 30 steps below the start) | 669, 129; lost life: any value from -151 on is enough |
| the same, clock part | falls back by up to 599 steps in every exit row: 07F8 07F9 07FA are 00-09 there. Harmless between two gates with the same terms, lost at a member | note C |
| 6 pipe exits of x7p at the very start (loader 01/08/00) | 0 | gone as soon as the start row has 000E = 00 only |
| F (f6, chk-f6f) | B2FD: units of the clock + 4 | as planned |
| O1*, S0 | no price (d = 1) | O1: loader terms, and 48 steps of sinking in the pipe (06DE while 000E = 03). d = 24 |
| Room (p15) | side pipe 162 | **a price on x (0086) as well: at least 50 steps from control (x = 18) to 000E = 02 (x = C3)**. Without it chain 1 gives 717, with 50 or more 767; for the full 784 later 67 [CALCULATED, plan.py with ROUTE = 373 + walk] |
| s3 with the fall, u3, way up | 42, 24, 97 | done |
| I | 528 + p | as planned |

## E. Form of the books, so that they can stand in a chain
- **d = 24 and format 3 with the table of sums** (word `fmt3`), also where a piece has no sums. r24 and u09 are format 2, S0, O1, r24, u09 have d = 1.
- **Every start row has to be a row of the gate.** A book in one piece has one entry (contract 0); the rows of `alsofirst` lie inside it and nobody can lead to them. Cut it at 8057 (`frames 32855`, as lane F did for I): then every row at 8057 is a gate row, start rows included.
- **Every start row twice, interrupt pending and not pending.** S0 ends both ways; o1j, x7p, f6 and chk-f6f take only "not pending". A pending start row gets the 24 units of one step (start/pendpay.py).

## F. State at 00:00: what is joined, and what the number will be
- **[CHECKER 51712393736] The chain of true pieces only is accepted: 152 + 1 = 153** (`chain-true5.json`, 182 s, 1,535 MB): p152, way7 with its 18 starts, S0 x 4, falling F4, dying K4, hand-over book (40 rows), loading of the room with the fall to control x 2, u3 x 2, way up v27. One step more, a false claim of F4 and a false hand-over row are refused. The number is worth nothing; the form is what counts.
- **[BORDERS-ONLY, no proof] The whole chain 1 with way8 and stand-ins passes** (r8, 23:13 to 23:51, 113,405 members, 38 minutes on one thread, 1,849 MB).
- **`chain1.json` = whole chain 1 with every finished piece in its place.** Stand-ins left: O1, O2 (o1j, x7p and their bridges) and the room (a test book on the image with 0300 held).
- **The number** [CALCULATED, `plan.py`]: 767, if O1 counts the 48 steps of sinking and the room at least 50 steps of walking; 717 without the walk. What limits it at 767 is D (86 steps counted) together with the swap of 075B and 0762 in a game for two; the 17 steps up to 784 need O1's deaths apart by 0762, a price on 0762 = 05 in S0 and O1, and a second start row in D. Left for later.
- **Still open for chain 1:** O1 (lane O1), O2 with starts at column 66, on page 5 and on page 10 (lane O2), the room without its assumption on 0300 and with a price on x (lane room).

## G. How to put a real piece in (for whoever does it)
1. In `chain1.json` (way8, all finished pieces in place) set the piece's path under `books`, or add it, and delete the `bridge` lines that name it. A book in one piece or cut into frames, old or compact, d = 1 without counted steps or d = 24: all are read.
2. `python3 join.py chain1.json look` (22 s): size, where every exit goes, what fits NOWHERE and why, the rest in steps at each border, the number. `build` writes the files, the case with one step more and two false versions.
3. `python3 chkend.py OUT --bin 51712393736 --mb 5000 --sec 12000 --nice 10 --cpu` with `CHK_HOST` set (this is the newest hosted checker, the one that has to accept the final chain). A chain needs `--via`, and with that only `--jobs 1` is allowed: with way8 38 minutes in the program without contracts, so about 45 minutes. `python3 survey.py OUT K` lists all refused contracts of book K (diagnosis, proves nothing).
4. A run counts only without any `bridge` in the chain.
