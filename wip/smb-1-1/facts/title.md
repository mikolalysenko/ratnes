# T0: the title, its menu and its demo after a game over. Facts
Labels: RUN (real buttons from power-on), PLANTED, CALCULATED, READ, ARGUED, WRITER (closed list made by my own program with the checker's rules for known bits), CHECKER (proved checker, liftcheck 36a1aba72f07). Cells and values in hex, member numbers and steps decimal.
**What the proved checker has said and what not: part 4. It is the last word on the status.** Folder N = $BOOKS/title. Certificates are private, never publish.

## 1. The title is closed: no ending, and no count of steps needed
From the title's second step on (0770 = 00, 0772 = 01, 073C = 00, 07A2 = 18: way7's head 241) every step, whatever is pressed on both controllers, leads
- to another state of the table: first step of the title (4 heads), loading (325), menu (1,134), demo (26,412); 27,875 heads, 84,764 members, or
- out of it by Start in the menu only: 0770 = 01, 0772 = 00 with 0757 = 01 (1,684 members lead there), or with 0757 = 02 if Start comes in the very first step of the menu (49 members).
0770 = 00 and 075F = 00 in every one of the 84,764 members. The demo leads only to the demo or to the first step of the title.
Why [READ]: 8245-82D7. In the menu and the demo 06FC | 06FD = 10 or 90 goes to 82D8, 20 to 8276; with 07A2 = 00 (demo) both end at 82C9, which sets 0770 = 0772 = 0722 = 00; so do Mario's death (000E = 06 at 82C5) and the end of the list of buttons (carry from 836B). All other buttons are thrown away: 836B writes 06FC from the list (index 0717, counter 0718). Only 82D8 with 07A2 not 00 starts the play.
What the demo depends on: 0717 = 01, 0718 = 9A, 000E = 08, 077F = 14 at its start in every case; the random numbers 07A7-07AD have no effect; Mario's course depends on 0009 mod 4 alone: 1 -> dead after 1,070 steps, 3 -> dead after 1,094, 0 and 2 -> the list ends after 1,119.

## 2. How it was tested
- [RUN] real1.txt: 40 games, memory 00 or random at power-on, 5 ways to play, 120 game overs back to the title (71 with two players), 299 demos (243 whole), 110 Starts after a game over; 504,915 steps of title, menu and demo compared with the table: 0 outside. Every Start arrived at one of the two ways out.
- [RUN] sweep1, sweep2, sweep3.txt: after real game overs (one player, standing still and running right) at every step of title, menu and demo all 256 values on controller 1 and all 256 on controller 2 for one step: 20,386,304 single steps, 0 outside, no ending; the play starts only from the menu and only with 10 or 90. 0009 mod 4 at the starts of these demos: 1, 2, 3. The value 0 has not come up in the sweeps; table and PLANTED passes cover it.
- [RUN] two passes with the same 0009 mod 8 and 06E0, all 2,048 cells compared: they differ only in 0000 0004, 0009 (upper bits), 0160-01EC, sprites 0206-02E6, 0305 0309-030F 0316-0318 031D, 03C4, 06D4, 06FD, 074A 074B, 0776 0777 077A 0780, 07A7-07AD, 07DA-07DC 07E0-07E2 07E6-07E8 07EE 07F4.
- [PLANTED] course.cpp: demo's start with 0009 = 00-FF, three states of the sprite shuffler, random 07A7-07AD: 768 passes, the three lengths above, always back to the title.

## 3. The joint
- N/solo/x/way8.rlft (pack8.py, 112,344 members, 323 MB) = way7 with its title replaced. Members 0-34 have the same numbers, and the 9 starts of play (1-18) and the 16 entrances (19-34) the same cells and values as in way7 [CALCULATED, same.py]. Whatever is joined to way7 there can be joined to way8.
- **way7.rlft: member 4402 (program counter 8173, 0770 = 0772 = 00: the title's first step, head 232) leads to member 4547 (the title's second step, head 241). That target has to be T0's first member.** In way8.rlft: 4602 -> 27580 [READ in the files, joint7.py].
- way7's members 49398 49401 49406 49409 49411 49412 49413 (0770 = 00, 0772 = 03, 07A2 = 00, 077F = 14) led to `all states`. In way8 nobody does but the 18 starts of play.
- T0's ways out: member 67 (0757 = 01, way7's head 32) and member 99 (0757 = 02). way7's own head 593 for 0757 = 02 is NOT enough: it knows 21 cells more than the title after a demo leaves behind (0009, 01ED-01F5, 021E, 0222, 06D4, 0780 ..). way8 has its own head there.
- They lead to the starts of play (0757, 075B, 0762, 0751) = (01,00,00,00) and (02,00,00,00). No start is missing.
- With a promise K at the starts of play (pack8.py .. OUT cap=100000 he=K) every lost life promises K + 151, every game over K + 159, every state of the title at least K + 152, for any K [CALCULATED, arith.py, looked through for K = 0 and 2,000: no promise too high].
- 432 members have no way to a start of play at all: 0776 bit 0 = 1 (pause) with 0772 = 00. 8182-81C5 changes the pause only at 0772 = 03, so the game stands still there [READ].

## 4. What the proved checker says (24 December, 22:20)
**Accepted: the whole table, cut into 17 slices. Not accepted yet: the same table as ONE file.**
- way8.rlft in one file: the only try with the final members ran 1,800 s on builder A and was ended by my own time limit, WITHOUT a verdict (w8.chk). Earlier tries were refused and led to two repairs: a split stood behind its children; the way out with 0757 = 02 had lost facts. Expect about 1.5 hours: `HOST=41 SEC=9000 ./check.sh w8.chk way8`.
- **17 slices (part9.py, N/solo/x/sw.rlft, sd00 .. sd15.rlft; strong-1.chk, strong-2.chk; sha.txt): all accepted** on the untouched ROM. Together they hold every member of way8 but 0 and the 18 starts of play. Around each slice stand two more layers of whole heads, so every whole step inside promises 3 or more and is compared with the facts of what it leads to. Goal 0770 = 02 ALONE, a stronger claim than way7's (075F = 07 AND 0770 = 02 together).
- 075F = 07 alone: accepted for every single step of all members (world.chk, 17 slices, prefix v). That run doesn't say where the steps lead; the one above does.
- That the slices fit together is NOT the checker's word but that of joined.py [CALCULATED]: it reads the 17 files back from disk; 112,317 different states, 151,673 targets, 0 open ends; each target is, byte for byte, a member that is checked inside one of the slices, or a start of play.
- Controls, all refused: one whole step leads to a wrong member (sd01x1, sd09x1), one step more (sd01x2, sd09x2), a wrong value in what a whole step leads to (sd01x3, sd09x3), and in the older slices of ctl1.chk wrong facts 000E, 0718, 06E1, 0772, 0770 = 02, 0770 bit 1 open, wrong target, changed image (836B does nothing, twice).
- **Trap, found with two wrong files that were ACCEPTED (k.chk): a path that uses up all promised steps is compared with nothing.** A whole step with promise 1 may lead anywhere, and a step with two ticks needs a promise of 3. So accepted files whose members promise 1 (sub1, ctl1's a0 b0 c0 m0, parts-weak.chk) say nothing about where whole steps lead. The same holds in way7 and way8 alone for arrivals at a start of play with the interrupt pending (members 10-18, promise 0); any K above 0 has them compared.
- Those pending arrivals, tried with one step of play behind the starts (pend.py, image with AEEA stubbed): NOT accepted as a file. The checker got through all members of the way back with these arrivals compared and refused only my first helper member (work limit); with a higher limit it gave no verdict in 400 s. Two controls with wrong starts were refused.

## 5. Files
| What | Where |
|---|---|
| generator of title, menu, demo; the same with -DTEST = real play and sweeps | t0.cpp, ait.h, common.h, run0.sh; N/t0c.bin, .heads, .exits |
| way back that stops at the title's second step | way8.cpp, run-way8.sh; N/q0.bin, q0.heads |
| one file; slices; do they join; promises; joint | pack8.py; part9.py; joined.py (joined.txt); arith.py; joint7.py, same.py |
| checker call | check.sh OUT CASE.. (HOST=41 = builder B, CASES=strong.json) |
