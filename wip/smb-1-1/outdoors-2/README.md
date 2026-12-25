# Level 1-1: a book that says the game keeps to its ordinary course (unfinished)

A *book* is a list of rows (sets of values for the 2 KB of RAM at one address) and contracts (called routines) that covers every way the program can go. An untrusted *writer* makes it; the proved checker `liftcheck` accepts or refuses it (`docs/semantics-lift.md`, joint books). Labels used here: **CHECKED** = accepted by `liftcheck`; **WRITER** = the writer closed it, no proof; **READ** = read in the program or in printed rows; **CALCULATED** = arithmetic.

Claim aimed at: from the first step of control in 1-1, with any buttons on both controllers, every jump goes to one of the game's own routines, 075F never becomes 07 and 0770 never becomes 02 while Mario is outdoors in 1-1. The way out of 1-1 is then only the flagpole, the pipe or a lost life.

## Where it stands (25 December 2026)
| piece | what | state |
|---|---|---|
| p89 | loader page 0A (flat ground), start rows as wide as the tables: every height, speed, size, enemies of 1-1 in any place, hurt, growing, dying | **CHECKED**: nothing assumed, nothing cut; untouched game; 1,084,966 rows; 25.6 s |
| p89, two falsified games | block timer ignored; size change needs eleven counts | refused by the checker at DCDF and F0BA, as predicted |
| g2 | loader page 04, columns 64 and 65; makes the start rows of O2 | WRITER; one known cut (`cutto 398`) and one kind of refused pair left, so not for the checker yet |
| O2 | everything from column 66 to the flagpole | **does not close yet** |
| e83 | all of outdoors, older settings | WRITER, with two facts assumed (0398, 0340) |

What p89's acceptance says exactly: from the one state in its claim file (`tools/claim1.py`, a state written into memory, not one reached by play), for any input, the claim holds until the book ends. Every other row is checked too: from any state inside a row the next step stays inside the book. It is the test that the hard part, everything about Mario's height, holds without assumptions; it is not a statement about the whole level.

## What O2 claims
- **Start rows:** (1) 78 rows at loader position 0725/0726/071F = 04/02/07 (`rows/g2s-gate.rltj.xz`), all states Mario can be in there; (2) restart on page 5 after a lost life, one step after control (`gen/start-page5.txt`); (3) page 10 (loader 0B/08/00) after the bonus room (`gen/start-page10.txt`). Each with the interrupt waiting and not waiting. The pieces before O2 have to end inside these rows byte by byte; asked of them besides: page 5: 0739 = 09 only with 073B = 00, 03F9-03FF = 00; page 10: 00E7 = 90, 00E8 = A6.
- **Ends:** 000E = 03 (pipe touched), 000E = 04 or 05 (pole touched), 000E = 0B or 00B5 = 02-7F (dying, fallen below the picture), 0772 other than 3, 0725 = 10 hex.
- **Price:** only the level loader pays, 24 a frame: 1536 x [0725] + 96 x [0726] + 24 x ((8 - [071F]) mod 4). It draws one column in four frames at best, so columns can be turned into frames.

## Lists that get too long, and why they do no harm
- List 1 (length 0300, bytes from 0301) can reach A5 in the tables and then writes over 0340 and list 2 (length 0340, bytes from 0341). Bytes 0341-03DC may therefore hold anything; the tables allow it. What must stay exact is 0340 itself and 0398.
- 0340 is spoilt only by a block hit whose record starts at 0300 = 39 or 3E and whose address bytes are those of ground row 12 (at BCED: 0002 = C0). Then 0340 = 86-BE and the next column record lands on 03D0, 03E4 and further.
- Row 12 can only be hit at 00CE = CE exactly, rising, with a head test and no movement before it: just after a power-up or a bounce, in the last frame of a standstill, or hurt while the size changes. No clock record can wait then, so 0300 is 7k or 10 + 7k: never 39 or 3E. In p89 every such hit is of the harmless kind [CHECKED as part of the book].
- This needs: the size change is over before the standstill ends (0747 + 4 x [070D] + [0009] mod 4 stays at F1 or more: 40 frames, ten counts), and a second hit is impossible because 0784 stands still at 10 hex.
- 0398 = 01 (a vine) could only come from a colour record. With the colour bytes 03F9-03FF followed exactly, only three loader calls bring a 01 at all: one at column 64, before O2 begins, and two that would need 0340 = 3C, which the rows there never hold.

## What the first full runs showed
| run | stopped by | cause (READ) | cure (built in) |
|---|---|---|---|
| o2a | too many cases at B0E6 | all ends of g2 had become start rows, also those at the pole | `tools/gatesel.py` keeps the 78 rows of the border |
| o2b | jump to 20F1, 98 broken table lines | start row 2 joined 0739 = 09 with 073B = 01 (two page marks in a row), so an enemy list byte was read as a kind | start pairs cut to the widest common form (`gen/o2rows.py`) |
| o2d | 5.4 million rows in 93FC | page 10 left the map pointer 00E7/00E8 open | start rows take the loader's own bytes from `gen/chain3.txt` |
| o2e to o2j | about 1 million rows, then broken colour bytes at 88FD | **open:** 0340 up to BE at 92B0 again, because a hurt Mario (000E = 0A, 070B = 01, 0784 = 00) and a playing one reach row 12 with 0300 outside {7k, 10 + 7k} in the first frames after the start rows. The same rows are harmless in p89 | next thing to look for |

Newest settings: `settings/o2-0303.cfg.xz`. Expected size when it closes [CALCULATED]: 2.6 million rows, 6 GB, 9 minutes.

## Next steps
1. Find where O2's first frames lose "0300 is 7k or 10 + 7k" (search words below), close O2, give it to `liftcheck` with its start rows as a gate.
2. Column 0 to 65 with the same classes, ending inside O2's start rows; then drop `cutto` in g2 as well.
3. Exact ends at pipe and pole (which map cell was touched, at most one castle flag), then join the pieces through gates.
4. If O2 is too large, cut it at page borders into two or three books joined by gates.

## Making a book
```sh
clang++ -std=c++20 -O3 -march=native -w -DNPS=8 -o bw writer/bw96i.cpp      # NPS = number of psum lines, rounded up to 8
xz -dk settings/p89.cfg.xz
BWPACK=1 BWLONG=1 BWEXITOWN=1 BWPAIRS=ok BWSTEPS=60000000 ./bw settings/p89.cfg "$ROM" p89.rltj > p89.out      # 218 s, 2.6 GB
RATNES=/path/to/ratnes python3 tools/claim1.py settings/p89.cfg p89.rlft
liftcheck "$ROM" p89.rlft --joint p89.rltj                                    # 26 s
python3 tools/falsify.py "$ROM" false-a.nes a                                 # then the same book must be refused
```
- `gen/gen.sh OUT.cfg OPTIONS` (inside `gen/`, `ROM` set) makes settings. p89: `a2=3 page0=sum assume= meas=0 lpage=A lean=1 settle=1 edge=1 rb=1 col=1`; g2: the same with `lpage=4 cut=66 gate=1 o2=1 price=1`; O2: without `lpage` and `cut`, `gate=1 o2=2 price=1`. The options changed a little after p89 was made, so use its stored settings to get the same file.
- O2 also needs `BWSEED=rows/g2s-gate.rltj BWSTARTROWS=1 BWCAPTRUST=1` (unpack it first) and 8 GB; about 1 million rows are reached after 150 s.
- Look at the end of the output: `closed`, no `table broken`, no refused pairs or entries. Everything else is a failure, also when a file was written.

## Traps
- `BWSAYPC=BCED,8057` prints the rows at these addresses, but only if the writer ends by itself. `BWFIND="2:C0 300:39"` prints the first row where all words hold and that was made from a row where they did not (`c:v` can be v, `c=v` is v, `c!v` is not v); `BWFINDPC` is hexadecimal; without it the first line shows the origin.
- At the first return of a routine the caller's old set of a byte passes through until the writer has seen the routine store it, and stays in the row. Cures: `seedw`, `settle`, `readback`.
- A limit (`psum`) is lost at the return of a routine that writes one of its bytes and isn't in `pcarry`; a join takes the weaker limit.
- Small shared routines join all their callers: a class at one height also needs a version in each of them (`variant`).
- Joining Mario dying (000E = 0B) with Mario hurt lost the count of the size change; joining 0784 = 00 with 10 lost "no second hit"; joining 000E = 07 with 08 lost the height limit.
- A byte that isn't in a start row is as wide as the table. Give start rows the loader's own bytes and cut them to the carried pairs.
- A row made by `cutto` or `assume` is refused by the checker: these words are for finding out what is missing, never for a finished book.
