# Piece D: falling out of the picture and dying, up to the reload. Facts for the other pieces
Hex for cells and values, decimal for steps. A "step" is one pass from 8057 to 8057 (one NMI). Labels: RUN, PLANTED, CALCULATED, READ, ARGUED, WRITER, CHECKER.

**State on 24 December, 22:50: both books of D are closed and accepted by the proved checker, and their ends lie inside way7's entrances (part 2). Take the pair F3, K3 (`joint/dying/`, the same files in `fall-1224/high/`). O's ends have to be made as in parts 1 and 3.**
**Careful:** F.cfg, K.cfg, F-frames and K-frames in fall-1224 were replaced under the same names at 22:34 to 22:36 (open bytes, price 1). What was built from them before that (lane joints's F2, K2 of 22:28) comes from the older ones: same rows and exits, but the bytes of BORDERS.md A not open.

## Part 1. Where D begins, and with which lines O1 and O2 end there (24 December, 19:08; corrected 22:50)

**The two start rows of D** (at 8057, 0770 = 01, 0772 = 03):
- F, falling: 00B5 = 02-2F, 000E = 08, 09, 0A or 0C (a dying Mario below the picture belongs to K), 0723 = 01, 071F = 00, 073D in 00-1F or A0-FF, 0773 = 00.
- K, dying: 000E = 0B, 00B5 = 00-2F (009F = FC-FF only on 00B5 = 00-01), 06FF = 00, 03A1 = 00, 071F = 00, 073D in 00-1F or A0-FF, 0773 = 00.

As lines for the outdoor configs (cells in decimal, sets as 64 hex digits; the same words as in `endat`):

    endgate 32855 6 14 {08-0A,0C} 181 {02-2F} 1827 {01} 1823 {00} 1853 {00-1F,A0-FF} 1907 {00}
    endgate 32855 6 14 {0B} 1791 {00} 929 {00} 1823 {00} 1853 {00-1F,A0-FF} 1907 {00}

The sets are exactly those of D's start rows: a row with 000E = 06 must not end here, because D has no start row for it (that also holds for the 108 castle exits of BORDERS.md, row 15). An end counts only for a row that lies inside it as a whole, so O needs main classes that cut exactly there (000E, 00B5, 071F, 073D, 0773). If O loses the height while the loader still works, its rows can also reach 000E = 06 and 0772 = 00 inside O; then O needs a third end `endgate 32855 1 1906 {00}` into way7, with the facts of part 3.

073D = A0-FF belongs to it: the comparison at AF7E/AF80 is signed, so the loader rests there as well (this is the case "073D ran over"). With 00-1F alone a row with 073D = A0-FF would fall for ever in O.

**From such a state on, until 0772 = 00** [READ, and RUN/PLANTED with `rest.cpp`: 3,141 trials, 9.4 million steps, 1,738 falls and deaths, half of them with a PLANTED late loader, planted 03A1, 06FF, 0755, 0785; no exception; rest1.txt, rest2.txt]:
- 92B0 (loader), BCED (block hit), D92C D946 D958 (touch) and B764 (clock) are never reached; 071F 073D 0725 0726 071A 071C never change.
- 0773 = 00 at the end of every step, so list 1 (0300) is written out and emptied in every step. D needs no limit on 0300 over several steps (greatest value seen 0E).
- Why nothing scrolls: falling, 0723 = 01 (written by B181 in the same step in which 00B5 became 02, after the scroll of that step); the only writers of 00 are the loader's own start and object 34. AF9D-AFA0 then leaves before any scroll. Dying: 0057 = 00 since D958, so BF09 moves by 0 and B3B6 writes 06FF = 00 from 0747 = EF on.
- An old 03A1 can still push ONCE while he dies: 0747 = FF down to F0 does nothing at all (B269 returns), then in the step with 0747 = EF AF93 adds 03A1 one time, and B030 empties it. That is why 03A1 = 00 and 06FF = 00 are part of K, and why O has to keep a dying Mario until about 0747 = EE.
- If 070B is not 00, B33E leaves before 06FF is written new. Dying does not clear 070B; so "06FF = 00" has to be asked for, it does not follow from 000E = 0B.

**How long until the loader rests** (from the first step with 00B5 = 02, or from the touch) [CALCULATED: 073D = 9F with 071F = 07 needs 7 + 4 x 8 + 1 = 40 steps; dying 17 steps more, because an old push comes only at 0747 = EF]. RUN: falling 0 to 8 steps, dying 0 to 16; PLANTED falling at most 40, dying at most 55.
So he is at most 40 steps below the picture before D begins. O needs no price for this: these steps are paid by nothing and cost nothing, if O does not count them.

**Correction to the task:** "no enemy can touch him" does NOT follow from 00B5 alone. DC41 comes back with the carry clear for 00B5 = 02 when 03D0 is below F0, and D853 then goes on. While he falls it is 03D0 that stops it: F180 writes it anew in every step, and for 00B5 = 02-81 F239 gives 0F, so 03D0 = F0-FF [CALCULATED from the listing F180-F26C]. While he dies, D862 leaves for every 000E other than 08.

**What the rows of O have to know at these two ends** (so that they fit into D's start rows):
- 0757 = 0752 = 07A2 = 07FC = 07FD = 00; 0770 = 01; 0772 = 03.
- for the restart on page 5 one of the two facts in part 2 ("Is that enough?"): the page 00B5, or the loader's place.
- F: 03D0 = F0-FF; 009F = 00-05 (04 only with 0433 = 00-7F, 05 only with 0433 = 00-0F and 070A = 90); 001D = 01-02; 070A = 28, 60, 70 or 90. (0712 = 01 holds for 000E other than 0B only, and D doesn't need it.)
- K: 0057 = 00, 0756 = 00, 001D = 01, 009F = 00-04 or FC-FF (04 only with 0433 = 00-7F). No limit on a sum has to come from O.
- Inside O the falling and dying rows need 073D told apart as 00-1F | 20-3F | 40-5F | 60-7F | 80-9F | A0-FF, or a row can go round without the loader coming to rest.

## Part 2. The two books of D (22:50)

**[CHECKER, 36a1aba72f07, untouched game 5374abb6] From every state of the start rows F and K, with any buttons on both controllers, every step leads into a row of the same book again (075F = 00 there, so the game's end isn't reached), with the price never more than 24 higher, or out through one of the exit rows below.** What the accepted files do NOT say by themselves: their ends lead to a member that promises nothing, so alone they promise 1 step at the most; the numbers below come only with way7 behind them. **That join has been accepted once** [CHECKER, lane joints's chain t1, `proof/joint/t1-check.out`, 22:38]: prefix, way7, first step of play, F2, K2, hand-over book, way up. In it nothing leads into D yet, and I haven't read D's own numbers out of it; with F3, K3 I know of no joined run. F: 306,076 rows, 2,446 contracts, accepted in 72 s and again in 93 s; K: 353,977 rows, 2,765 contracts, accepted in 50 s and again in 64 s.

**The ends** [the exit rows are part of what the checker accepted; that they fit way7's members was compared only with the joint lane's Python copy of the rule, ends2.py; made by the lines `endat 32855 1 1906 {00}` and `endat 32855 1 181 {80}`]:
- 0772 = 00: 192 ends in each book. All 192 + 192 lie inside way7's entrances after a lost life (0770 = 01, members 19 to 26) or after a game over (0770 = 03, members 27 to 34), twelve at each of the sixteen; 075B, 0762, 0751 exact, all bits known that a member asks for.
- 00B5 = 80 (he has been falling for at least 80 pages): 4 ends in each book. This can't be left out: with the pause button a falling Mario stays below the picture much longer (00B5 = 2E seen, NEWS 19:16), and B179 would leave him alone from 82 on. The music (07B1) isn't needed.

**The price** (d = 24). Two versions with the same rows, exits and start rows; only the price differs:
- price 1, files F-frames, K-frames in fall-1224 (as main asked at 21:50 and 22:01): 00CE: 2 v. 00B5 in F: 02 0, 03 512, 04 1024, 05 1536, 06-2F 2048, then 512 more a page up to 80. In K: FF 0, 00 512, 01 1024, 02 1536, 03 2048, 04-2F 2560, then 512 more a page up to 80.
- price 2, files **F3-frames, K3-frames** (price by lane joints, `proof/joint/dying.py`): everything twice as high: 00CE: 4 v, a page 1024. This is the most that 24 a step allows, because he falls at most 6 lines a step.
B179-B1BA let a dying Mario go from page 04 on, a falling one from 06 on; that is why the price is level from there.
F3, K3 [CHECKER, 22:44]: accepted alone in 67 s and 52 s, all seven controls of each refused at their own places, 192 of 192 ends each fit way7, all 985 + 753 recorded starts inside the start rows. My build and lane joints's are the same files byte for byte (sha256 F3-frames 54d3c1d3398c9074.., K3-frames 64dbac802654fb71..).
Why it is level between 06 and 2F and not 24 a step all the way, as the task had it: a price costs what it may be higher at the start than at the end. A start on page 2F with an end on page 06 would lose 41 pages, about 1,750 steps, and D would promise nothing.

**What D promises** [CALCULATED from the books with the rule of the gates; the joint file has to confirm it]. h = steps that the entrance of way7 promises (alone: 151 after a lost life, 159 after a game over). Interrupt not pending; one step less if it is pending. All as long as the sum is at most 1,707 for F, K and 3,413 for F3, K3 (page 80).

| 00B5 that O's exit row allows | F | F3 | K | K3 |
|---|---|---|---|---|
| 00 | - | - | h + 65 | h + 129 |
| up to 01 | - | - | h + 43 | **h + 86** |
| up to 02 | h + 65 | **h + 129** | h + 22 | h + 43 |
| up to 03 | h + 43 | h + 86 | h + 1 | h + 1 |
| up to 04 | h + 22 | h + 43 | h - 21 | h - 42 |
| up to 05 | h + 1 | h + 1 | h - 21 | h - 42 |
| up to 2F | h - 21 | h - 42 | h - 21 | h - 42 |

So F3, K3 are the better pair as soon as O knows the page (F up to 05, K up to 03); F, K are the better one only for unknown pages. lane joints's diary has 87 where this table has 86: by the rule of the gates it is 86.5, so 86 whole steps.
Claim of the gate: F 24 (h + 1) + 2048, K 24 (h + 1) + 2560 (at most 43,532 and 44,046, for the ends at page 80); F3 24 (h + 1) + 4096, K3 24 (h + 1) + 5120 (at most 87,040 and 88,068). In all 1,738 recorded starts a falling Mario begins D on page 02 and a dying one on 01 [RUN, PLANTED]; from there he really needs at least 203 and 159 steps to 0772 = 00.

**Is that enough?** [CALCULATED, price 0725: 1536 v, 0726: 96 v] Restart on page 0: yes, with more than 100 steps to spare. Restart on page 5 (loader column 104 at the first step of play): it needs h + 1 if the loader stands at column L = 66, and O has the choice between two facts, one is enough:
1. **the page**: F with 00B5 up to 05, K with 00B5 up to 03. O's sets alone give up to one page a step. Told apart by groups of 10 hex lines of 00CE while the loader still works, a falling Mario passes at most one group a step (he falls at most 6 lines), 16 steps a page, so after 40 steps he is on page 04 at most. For the dying one groups of 8 lines: page 03 at most. Not built.
2. **the loader's place**: 071A = 05 or more only with L of 72 or more for F, K (0725 = 05 and more, or 04 with 0726 = 08 and more), 77 or more for F3, K3 (04 only with 0726 = 0D and more). This is true with a wide margin where D starts, because the loader rests there: with camera = 16 L + g + 073D - 384 (main, 21:51) and 073D up to 148 it has to be at about column 94 or later; in the recorded starts of D with 071A = 05 or more it was always at 104 or later [RUN, PLANTED]. O would carry it as one limit on a sum of 071A, 071C, 0725, 0726, 073D.

**Why the books close** (for whoever has the same rows in O):
- 03D0 = F0-FF needs: 00B5 exact at F245-F249 for X = 00, the carry known at F241, Y exact at F23D-F26A and A exact at F249-F255 for 0004 = 00.
- list 1 (0300) needs: BC27 BC30 BC36 8F06 8F5F with one version for each place (0008), and 8F11 followed inside 8F06.
- as soon as the config has one line `keep`, every carried pair needs one of its own (000E, 06E0, 0739), or it is lost without a word.
- page 80 has to be a main class of its own.
- K, the limit "rise" at BFE4-C002 for X = 00 and 009F = FC-FF: 0000 exact, 0433 in groups at most 10 hex wide with cuts at 28 (= the force) and D8 (where the carry changes), A exact at BFF3. In wider groups the sum grows by up to 43 x width a step, but falls only by 43 x 28 hex = 1,720 against 1,024 for the way up. With one group 28-D7 it grew by 9,472 a step.
- digits 0133-0139 and 07D7-07F4: X and Y exact at 8F9E-8FBB; the start row says 0133-0139 = 00 (8F7C clears them after every use).
- exits to a member count known bits only: `endbits` lines at each of 8178, 817B, 817C, 817E, 8181 (if one of the five is missing, the bits are forgotten again); 24 digits are too many for a split, so `known c 0 240` for 07DD-07F4. (lane joints puts a hand-over book in front of way7 that doesn't need the bits; they do no harm there.)

**Controls** [CHECKER], all refused, each at its own place: claim one higher (F gate=0 row=2 exit=1, K row=9 exit=1, "the price does not leave enough of the claim"); a start row with 071F = 01, 0773 = 06 or 0752 = 02 (gate=0 row=0, that byte); changed game at C00F (no limit on the falling speed), BFF3 (his page never written), 91E3 (0770 := 02).
**Real states** (states-R.bin, 1,738 starts of D from rest.cpp, half of them PLANTED): all 985 falling and all 753 dying ones lie inside the start rows [real.py].

## Part 3. The complete list of what O's rows have to say at D's two starts

Everything else fits: D's table allows at least what lane O2's outdoor table p3.cfg (22:17) allows [cmptop.py].
- open or wide, as `proof/joint/BORDERS.md` A asks: 074C 074D 075D 0764 0777 07A3-07A6 07D7-07DC 072D 072E open, 0779 = 1E with any of the three top bits, 07DD-07F4 = 00-0F.
- both: 0770 = 01, 0772 = 03, 0773 = 00, 071F = 00, 073D = 00-1F or A0-FF, 0757 = 0752 = 07A2 = 07FC = 07FD = 00, 0722 = 01, 000C = 00, 0133-0139 = 00, 0300 = 00-8A, 0030-0032 = 00-2F, 06D3 = 00-02, the pair (000E, 0747), the pairs of the sprite places 06E5-06F3 with 06E0 and of 073B with 0739.
- F: 000E = 08, 09, 0A, 0C; 00B5 = 02-2F; 009F = 00-05 with its pairs; 001D = 01-02; 0723 = 01; 03D0 = F0-FF; 070A = 28, 60, 70, 90.
- K: 000E = 0B; 00B5 = 00-2F with 009F = 00-04, or 00B5 = 00-01 with 009F = FC-FF (page FF excluded: O's own limit); 001D = 01; 0057 = 06FF = 03A1 = 0756 = 00.
- for each row whether the interrupt is pending; the row "pending" has g 24 higher.
- 00B5 at most 2F: O needs no price for that. The loader rests after at most 40 (dying 55) steps [CALCULATED, PLANTED], and he needs at least 51 steps for a page. In sets, one page a step gives 02 + 28 hex = 2A at most for the falling one; for the dying one count the pages only from the moment when he falls.

## Part 4. Lives [READ, CALCULATED]

91D9 DEC 075A: 075A was 00: game over, 0770 = 03, 0772 = 00 (91DE-91E8). Otherwise a lost life, 0770 = 01 and 075B = 05 if 071A is 05 or more, else 00 (91E9-9281). 075A is open in both books.
The number of lives needs no price: the title piece T0 has closed the title, its menu and its demo after a game over (`proof/title/FACTS.md`; the status at the checker is in its part 4). The only way out of there is Start in the menu, so a game over leads back to a start of play, like a lost life. My earlier warning (that a term on 075A can't lift the way through a game over to 1,700) holds only for a chain with way7 in place of way8, whose demo promises nothing.

## Files

$BOOKS/fall-1224/:
- high/: F3-frames.rltj, K3-frames.rltj (price 2, the same files as in `joint/dying/`), F3.cfg, K3.cfg, F3-gate, K3-gate (exit rows), check-F/x, check-K/x (what the checker accepted, with controls: `python3 $TOOLS/gen-fast/chk/chk.py $BOOKS/fall-1224/high/check-F --mb 2500`)
- F-frames.rltj, K-frames.rltj, F-ends, K-ends, F.cfg, K.cfg, check-F, check-K: the same with price 1
- states-R.bin, and copies of the programs in `g/` here: dgen.py (makes the config: `./mk.sh NAME F gate=1`), bw96g.cpp (writer, three small changes marked "fall"), solo.py (packs one book with controls), ends2.py (ends against way7), real.py (recorded states against the start rows).
