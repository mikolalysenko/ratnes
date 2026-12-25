# Joining the pieces of level 1-1: the chain, its short pieces and the tools

This folder holds one part of an unfinished proof: a lower bound for Super Mario Bros. from power-on through level 1-1. The public bound is 372 frames. With all pieces in place the chain is worth 767 frames, and about 1,683 when the game's own clock is priced too. Both numbers are calculated, nothing here proves them yet. The long outdoor pieces, the side room and the castle have folders of their own; this one has everything that connects them.

Words: a **book** is a file of format `RLTJ` with contracts (see "books" in `docs/semantics-lift.md`). A **gate** is the set of rows at which a book may be entered at the start of a frame; a book promises a number of steps from each gate row. One step is one frame. The **loader** is the game's column loader: page `0725`, column `0726`, phase `071F`. Its position is the measure of progress, written 04/02/07. "Accepted" always means: by the proved checker, the public `liftcheck` of hosted run 51712393736. "Closed" means only that the search program (the **writer**) finished; that proves nothing.

## The chain

| piece | from | to | counts | state | rows | check |
|---|---|---|---|---|---|---|
| opening (not here) | power-on | first step of play | 152 steps | accepted | | |
| way back (not here) | lost life, title, menu, demo | start of play | 0, but every way returns | accepted | | 2,534 s |
| `start/` s00n s00p | start of play, page 0 | first outdoor piece | 1 step | accepted | 3,732 | in `chain-s0m.json` |
| `start/` s05n s05p | start of play, page 5 | second outdoor piece | 1 step | accepted | 3,790 | in `chain-s0m.json` |
| first outdoor piece | loader 01/08/00 | 04/02/07 | loader | open (own folder); stand-in `standin/f7h` closed | 349,175 | |
| second outdoor piece | 04/02/07, page 5, page 10 | flagpole | loader | open (own folder) | about 2.6 million | |
| `sink/` sk3 | side pipe touched | pipe entered | 48 steps | accepted, but made from the stand-in | 196,022 | 48 s, 440 MB |
| `load/s3` A, L, F | pipe entered | control in the side room | 42 steps | accepted | 15,427 + 100,846 + 104,288 | 36 to 46 s, 399 MB each |
| side room | control | side pipe entered | at least 50 steps | open (own folder); stand-in `standin/k5` accepted on a trial image | 34,689 | 36 s |
| `entrance/` e00, e05 | as `load/s3`, as plain members | control | 42 steps | accepted | 10,278 members | 34 s |
| `load/u3` A, L | side pipe entered | outside again, page 0B | 24 steps | accepted | 17,927 + 107,979 | 36 to 46 s |
| `up/` v27, v27c | rising out of the pipe | control outside | 97 steps | accepted, v27c with the clock | 412,469 / 442,558 | 56 s, 491 MB |
| castle | flagpole touched | next level loads | | open (own folder) | | |
| `intro/` A P T U W Q L F | next level loads | control there | 528 steps | accepted as one chain | 9,769 to 352,554 | 57 s, 502 MB |
| `after-touch/` | first step of dying or falling | loader at rest | nothing needed | **open, being made** | about 650,000 | |
| `dying/` F4, K4 | loader at rest, Mario falls or dies | life lost | 86 steps | accepted | 306,076 / 353,977 | in the true chain |
| `hand/` | life lost | way back | 0 | accepted | few | |

`chains/chain-s0m.json` (opening, way back, the four start books) is accepted, 153. The **true chain** (`chains/chain-true5.json`: opening, way back, start, dying, hand-over, entrance, `u3`, v27) is accepted as a whole: 152 + 1 = 153, 182 s, 1.6 GB. Its number is worthless, because no outdoor piece is in it; it shows that the short pieces fit each other. `chains/chain3.json` is the whole chain with the clock and stand-ins for the open pieces. It passes a build of the checker without the proof. `chains/chain1.json` is the same without the clock; its file still names the sinking and `load` pieces in their old form (members), so take `chain3.json` as the pattern.

`BOOKS.txt` lists every book with size, SHA-256, rows, image and state.

## How to make a book

Everything runs on the unmodified cartridge image; bring your own dump (hash in `BOOKS.txt`). First put in your folders: `WORK=$PWD BOOKS=.. ROM=.. REPO=.. TMP=.. sh fill.sh` (it also unpacks the `.xz` files). Then, for example:

    c++ -O2 -std=c++20 -w -o bw writers/bw-start.cpp
    BWPACK=1 BWLONG=1 BWEXITOWN=1 BWPAIRS=ok BWSTEPS=60000000 ./bw start/s00n.cfg $ROM s00n.rltj

It writes `s00n.rltj` (one contract for the whole piece), `s00n-frames.rltj` where the settings ask for gates (the book to use in a chain), and `a-gate.rltj` in the current folder (the ways out as rows). This recipe was tried for s00n, K4 and sk3; s00n and K4 came out bit for bit the same. Use `BWFORM=compact` runs only if your runner supports them; the listed sk3 is the compact form of the same rows. A writer needs 1 to 3 GB and seconds to three minutes.

| book | writer | settings | made by |
|---|---|---|---|
| start | `bw-start.cpp` | `start/*.cfg` | `s0map.py` |
| dying | `bw96g.cpp` | `dying/F4.cfg`, `K4.cfg` | `dgen.py` (from `d0.cfg`), `edrops.py`, `edkeep.py`, then `dying.py` for the price |
| loadings | `bw-load.cpp` | `load/s3`, `load/u3` | `mkload.py`; parts L and F start from the ways out of the part before: `BWSTARTROWS=1 BWSEED=A-gate.rltj` |
| way up | `bw96g.cpp` | `up/*.cfg` | `rise.py`, then `clock/clockprice.py` |
| sinking | `bw-first.cpp` | `sink/sk3.cfg` | `sink.py LANE.cfg LANE-frames.rltj OUT.cfg laps=3-4` |
| intro | `bw96i.cpp` | `intro/*.cfg` | `mk.py`; each part starts from the ways out of the one before, order A P T U W Q L F |
| after the touch | `bw-die.cpp` | `after-touch/ke.cfg` | `mkdie.py LANE.cfg LANE-frames.rltj OUT.cfg K gate=1 bits=0` |

`mkload.py` and `mk.py` also want value sets that were collected by running the game many thousand times. Those programs and their data are not here (they follow the game's code too closely); the finished settings are, and they are all you need.

**Clock.** `clock/clockprice.py LANE.cfg OUT.cfg scale=725,726,71F class` adds the price of the game's clock to a closed piece: hundreds 2400(9-v), tens 240(9-v), ones 24(9-v), the counter `0787` between two ticks 24-v; all other prices times 23/24. `class` keeps 0400 to 0401 apart from 0399 and below in every row. `seedclock.py` turns the old loop values into start values for the new run. It costs about 5 % more rows.

## How to check

`liftcheck` is in the repository (`tools/liftcheck`), it needs Linux on x86-64. Make a check with controls and run it:

    python3 sink/gate1s.py sk3-frames.rltj $ROM out sink      # also clock/gate1c.py BOOK ROM OUT up, load/gate1l.py BOOK ROM OUT first|first0|load|fall
    python3 runcases.py out path/to/liftcheck
    python3 tools/join.py chains/chain3.json look             # borders only: which way out fits which row, and the number
    python3 tools/join.py chains/chain3.json build            # writes the chain and its controls, for runcases.py

One case is `liftcheck IMAGE` with the opening, `--via .. --via-delay 152 --segment .. --remaining N`, the books, and the `--expect-*` tests that pin goal, clock, flags and cartridge. Each of these scripts also writes **false versions** (a claim one step higher, one false start byte, one changed game byte). Every one has to be refused; a check without them is worth little.

## What is missing

1. The two outdoor pieces, the side room without its trial image, the castle's last gates.
2. The piece after the touch. The outdoor pieces end at the first step with `000E` = 0B (dying) or `00B5` = 02 (falling), while the loader still works. `dying/` begins when it rests, at most 55 steps later. `mkdie.py` takes the settings of an outdoor piece (real loader, limits on the lists), adds the dying piece's classes and its price for his height, and takes the outdoor book's own ways out as start rows. State: 650,000 rows, the limits on the drawing list and on his height hold, not closed. An outdoor setting (`sharpif` at `BFEB`) made the sum of his height unknown and had to go; now it stops because the falling speed isn't limited to 04 in every row.
3. Sinking has to be made again from the real outdoor pieces (one command each), and once more for a pipe entered with the loader on page 4 or 5.
4. A joining run of the whole chain, first without the clock, then with it, and its controls.

Next steps I would take: the limit of the falling speed (`0002` at `C004`); then `mkdie.py` for dying and falling on each closed outdoor book; replace the stand-ins in `chain3.json` one by one, with `join.py .. look` after each; only then the long check (about 45 minutes with the way back, 2 GB).

## Traps

- A way out into a **gate** may use sets, table, links and limits. Into a plain **member** only known bits count: split there, or put a small hand-over book in between (`hand/`).
- The price may rise by at most 24 units a step, and it may fall freely. With the clock one unit goes to the clock, so scale the others by 23/24. All prices as multiples of 24.
- Prices of two pieces are compared value by value over the sets. Give values outside the table the highest price, or a wide row looks better than it is.
- Start rows have to carry the relations of the piece before them **whole**, not cut to the row's sets.
- `widen CELL n SET..` does nothing for a set that isn't inside one of the named sets. Name all 256 values as the last one.
- As soon as the settings have one `keep` line, every carried pair needs one, else it is lost without a word.
- A byte needs a `top` and an `own` or `track` line, or the ways out say nothing about it.
- The start value of a sum (`pfirst`) reaches rows given by `alsofirst` only in `bw96g.cpp` and `bw-die.cpp`.
- Limits on the drawing list (`famrule`) name routines by their entry. `inline` for one of them takes the limit away.
- A control that is byte for byte the accepted file is accepted, of course. The tools that write controls stop in that case (changed sets, links and limits have to be packed anew, a copied row keeps the old ones).
- Never take `assume`, `assumeif` or `cutto` from trial settings into a real run. One such line removed page FF from the dying Mario, who really gets there.
- He can bounce off an enemy in the step in which he leaves the picture (`00B5` = 02 with `009F` = FC). That is play that goes on, not a fall.
- A row in the middle of the interrupt (`8181`) needs a tick limit of 100, one at the idle loop 20,000.
- Stand-in rows lose part of a price at a border (128 to 508 steps in `chain3.json`, listed under `bridge` as `gain`). That is a loss of the stand-ins, not of the chain.

**Trial image of the side room** (only for `standin/k5`): the two stores of the drawing list's length `0300` jump to two small routines that never store more than 89 hex. `863F` (store A in `0300`) becomes a jump to `A410`, `8F5B` (store X in `0300`) a jump to `A400`; each routine is 10 bytes: compare with 8A, if not lower load 89, the old store, return. They overwrite level data that this piece never reads. A proof must not use this image.
