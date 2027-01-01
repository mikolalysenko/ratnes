# Sweep: ratnes against Mesen (and all-games boot sweep)

> **Another emulator is not hardware.** Agreement with Mesen 2.1.1, FCEUmm, or Nestopia pins
> nothing and removes no `UNPINNED` mark. Disagreements are leads; hardware test ROMs and hardware
> documentation settle who is right.

> **Newest results.** [Section 0.9](#09-both-clocks-matched-107-published-runs-and-41-other-movies-2026-12-23)
> for published movies with both clocks matched to the dot, and
> [Section 0.12](#012-the-whole-library-in-pictures-2026-12-31) for the pictures of 2,168 games. Section 0.11 is the boot
> sweep before that. It counted games as booted that only showed a grey screen. The earlier tables of Section 0 and Section 4 stay for their analyses.

> **Scope.** Section 0 is sweep 3 (December 2026): all 64 published runs, the 7 commercial
> rechecks, the 25 long publications and the 2 skipped publications that turned out runnable,
> run against Mesen 2.1.1 with isolated Mesen homes, at Mesen's own start and at the start that
> matches ratnes's power-on, and a boot sweep of the mappers the earlier rounds left out. The
> ratnes side ran first on `9a59ac2` (emulator code as on `main` at `e5e7651`), then on `main` at
> `283293c` for the power-on phase runs and everything after; 13 runs repeated on both builds gave
> byte-identical RAM traces. `main`'s later commits, to `2b60016`, change no emulator code (only
> `crates/lift` and `tools/liftcheck`, which the `ratnes` executable does not link). Sections 1 to 5 are earlier work
> (round 2, and Section 2's power-on phase runs), kept for their analyses; where they disagree
> with Section 0, Section 0 holds. Their own scope note follows.
>
> **Scope note (partly rerun on current `main`).** The published TASVideos sweep, all seven
> commercial leads from [compare-leads.md](compare-leads.md), the round-2 1,702-ROM boot sweep
> (Section 4), and the targeted World 3-1 lag investigation of *Super Mario Bros.* `#1962` and
> `#3728` (Section 2, rerun on `cf0d25e` after the pre-render dot-1 warm-up fix, then swept over the
> clock-phase parameters `power-on.get-first` and `power-on.dot-offset`) have been run on
> current `main` against **Mesen 2.1.1** with `--nes.autoConfigureInput=false` and explicit
> `--timeout=<N>`. This note remains because the historical 120-ROM comparison batch against
> Mesen, the FCEUmm and Nestopia references, and 25 long (`>62k`-frame) cached publications plus
> 2 duplicate `>100k`-frame mapper-23 publications were **not** rerun in this pass. Per-game raw
> traces and JSON summaries live under `~/.cache/ratnes/work/tassweep/`.

No private ROM filenames, hashes, or commercial-game RAM/ROM addresses or disassembly appear in
this document: published runs are identified by TASVideos publication ID and game title only.

## 0. Sweep 3: every published difference classified (current)

Each difference between ratnes and Mesen 2.1.1 on a published movie ends in one of four classes:

- **(a) match**: every RAM sample equal, or equal outside the stack page `$0100-$01FF`, or
  equal but for single-frame blips that come from the one-dot difference in sample point
  (Mesen samples at scanline 241 dot 0, ratnes at dot 1).
- **(b) power-on phase**: different from Mesen's own start, but class (a) at every pairing in
  which both emulators start in the same CPU/PPU state: Mesen at the start of ratnes's default
  power-on (`--mesen-start ratnes`, `19/8`, Section 0.1 item 3) and, for the runs of Section 0.2,
  ratnes at `power-on.get-first 1`, `power-on.dot-offset 0` (item 12) against Mesen at `19/7`. The
  parameters are the CPU/PPU clock phase and the GET/PUT parity at power-on, which NESdev gives as
  random ([PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_clock_alignment),
  [DMA](https://www.nesdev.org/wiki/DMA)).
- **(c) harness**: a fault in how the harness drove one of the emulators, now fixed, after which
  the movie is in class (a) or (b).
- **(d) lead**: still different with both emulators in the same start state; listed with the
  first differing instruction and what NESdev says.
- **(x) unfinished**: still different, and the first differing instruction was not found; the
  row says what stopped it. All three are settled in Section 0.9.

The first split is found at the matched start (`19/8`): a trace of every instruction from
power-on, or a window of a few frames placed where block digests of both runs first differ
(Section 0.1 items 8 and 9), lined up at the conventions' constant offset (`cyc +1`, `dots -2`).
A window that starts at that offset after digests that agree up to it shows the first
differing instruction.

<!-- SWEEP3-RESULTS -->

### Results

**The 64 published runs and the 7 commercial rechecks:** 20 in (a), 8 in (b), 5 in (c), 36 in (d), 2 in (x). Every lead that is a first
split is found at the matched start (`19/8`). N1 is the first split of 32 of the 36 lead
runs, and NESdev sides with ratnes on it; the others are D1 (`#4543`, since fixed), V1 (`#4940`), S1
(`#4610`) and R1 (`#1719`). "Frames" in the two start columns counts the differing samples
outside the stack page. Class (b) needs every same-start pairing (Section 0.2); a run marked
"(b), `19/8` only" matches at `19/8` but its `19/7` pairing was not run (only the runs of
Section 0.2 had one).

| Run | Game | Frames | Mesen's own start (`25/7`) | Matched start (`19/8`) | Class | First split | Evidence |
|---|---|---:|---|---|:-:|---|---|
| `#1330` | Super Mario Bros. | 17,868 | identical | identical | (a) | — |  |
| `#1331` | Super Mario Bros. | 67,579 | blip only (4 frames) | blip only (2 frames) | (a) | — |  |
| `#1332` | Super Mario Bros. | 24,471 | identical | identical | (a) | — |  |
| `#1337` | Kid Dracula | 71,464 | differs from 5 (71,436 frames) | differs from 13 (71,290 frames) | (d) | frame 154, N1 | full digests equal to frame 153, window from 152 |
| `#1349` | Super Mario Bros. | 67,412 | blip only (2 frames) | blip only (1 frame) | (a) | — |  |
| `#1546` | Gimmick! | 27,912 | differs from 10 (25,572 frames) | differs from 31 (19,903 frames) | (d) | frame 4, N1 | trace from power-on |
| `#1715` | Super Mario Bros. | 17,867 | identical | identical | (a) | — |  |
| `#1719` | Linus Spacehead's Cosmic Crusade | 103,585 | differs from 18 (97,409 frames) | differs from 18 (97,409 frames) | (d) | frame 18 (its reset), R1 | follows Mesen's `disablePpuReset` run to 6,270; later split not traced (Section 0.4) |
| `#1834` | Wizardry III: Legacy of Llylgamyn | 772 | differs from 13 (725 frames) | differs from 20 (724 frames) | (d) | frame 28, N1 | trace from power-on |
| `#1915` | Indiana Jones and the Last Crusade (Taito) | 10,670 | differs from 43 (10,623 frames) | differs from 1,550 (8,102 frames) | (d) | frame 6, N1 | trace from power-on |
| `#1962` | Super Mario Bros. | 67,203 | differs from 17,428 (49,775 frames) | identical | (b) | — |  |
| `#2313` | Spelunker | 16,140 | stack only | stack only | (a) | — |  |
| `#2539` | River City Ransom | 21,440 | differs from 481 (20,959 frames) | differs from 481 (20,959 frames) | (d) | frame 8, N1 | trace from power-on |
| `#2601` | Mega Man | 1,929 | differs from 1,595 (6 frames), final equal | differs from 1,184 (14 frames), final equal | (d) | frame 9, N1 | trace from power-on |
| `#2717` | Silent Assault | 19,646 | differs from 9 (19,548 frames) | differs from 10 (19,609 frames) | (d) | frame 14, N1 | trace from power-on |
| `#2732` | Mario Bros. | 25,660 | differs from 6 (25,337 frames) | differs from 6 (20,540 frames) | (d) | frame 34, N1 | trace from power-on |
| `#3050` | Super Mario Bros. 3 | 29,822 | differs from 3,302 (18,224 frames) | differs from 916 (18,222 frames) | (d) | frame 11, N1 | trace from power-on |
| `#3080` | The Adventures of Captain Comic | 27,061 | blip only (1 frame) | blip only (1 frame) | (a) | — |  |
| `#3135` | Cosmo Police: Galivan | 11,031 | differs from 6 (10,817 frames) | differs from 19 (4,637 frames) | (x) | after the reset on line 7,077 | before the reset on line 7,077 the RAM differs only in one counter byte, one count ahead in ratnes's later sample (684 frames); the trace from power-on is identical to frame 22; after the reset not traced (Section 0.4). Settled since: no frame differs in Section 0.9 |
| `#3212` | Bible Buffet | 12,818 | differs from 3 (12,815 frames) | stack only | (b) | — |  |
| `#3282` | Cybernoid: The Fighting Machine | 16,729 | differs from 39 (16,690 frames) | differs from 256 (15,688 frames) | (d) | frame 122, N1 | full digests equal to frame 121, window from 120 |
| `#3347` | Cobra Triangle | 60,323 | differs from 11 (3,793 frames), final equal | differs from 20 (2,270 frames), final equal | (d) | frame 22, N1 | trace from power-on |
| `#3421` | Adventures of Lolo 2 | 7,212 | differs from 636 (11 frames), final equal | differs from 636 (18 frames), final equal | (d) | frame 4, N1 | trace from power-on |
| `#3528` | Battletoads | 3,345 | differs from 15 (3,330 frames) | differs from 416 (1,516 frames) | (d) | frame 415, N1 | full digests equal to frame 414, window from 413 |
| `#3648` | Super Mario Bros. | 71,519 | blip only (1 frame) | blip only (1 frame) | (a) | — |  |
| `#3665` | Super Mario Bros. | 67,157 | blip only (2 frames) | identical | (a) | — |  |
| `#3728` | Super Mario Bros. | 67,116 | differs from 17,407 (49,709 frames) | blip only (1 frame) | (b) | — |  |
| `#3896` | Lizard | 65,145 | differs from 1,134 (34 frames), final equal | differs from 106 (35 frames), final equal | (d) | frame 12, N1 | trace from power-on |
| `#3922` | Super Mario Bros. 3 | 37,521 | differs from 4,409 (17 frames), final equal | differs from 1,715 (20,661 frames) | (d) | frame 11, N1 | trace from power-on |
| `#3930` | Shadowgate | 15,451 | differs from 430 (13,894 frames) | differs from 476 (14,310 frames) | (d) | frame 3, N1 | trace from power-on |
| `#3944` | Indiana Jones and the Last Crusade (UBI Soft) | 29,432 | differs from 8 (28,273 frames) | differs from 8 (28,276 frames) | (d) | frame 15, N1 | full digests equal to frame 14, window from 13 |
| `#4211` | Rollerblade Racer | 15,308 | stack only | stack only | (a) | — |  |
| `#4234` | Zelda II: The Adventure of Link | 19,946 | differs from 690 (46 frames), final equal | differs from 256 (45 frames), final equal | (d) | frame 4, N1 | trace from power-on |
| `#4271` | Battletoads | 38,500 | differs from 15 (38,485 frames) | differs from 416 (36,270 frames) | (d) | frame 416, N1 | PC digests equal to frame 414, window from 414 |
| `#4313` | Super Mario Bros. | 71,437 | blip only (3 frames) | blip only (2 frames) | (a) | — |  |
| `#4344` | River City Ransom | 18,897 | differs from 466 (509 frames), final equal | differs from 445 (479 frames), final equal | (d) | frame 8, N1 | full digests equal to frame 7, window from 6 |
| `#4349` | Marble Madness | 9,739 | differs from 15 (9,724 frames) | blip only (3 frames) | (b) | — |  |
| `#4444` | Super Mario Bros. | 37,524 | identical | identical | (a) | — |  |
| `#4468` | Final Fantasy | 5,798 | blip only (2 frames) | blip only (2 frames) | (c) | — | reset placement (Section 0.4); 2 frames differ, none lasting |
| `#4512` | Wally Bear and the NO! Gang | 22,935 | differs from 382 (101 frames), final equal | differs from 382 (35 frames), final equal | (d) | frame 16, N1 | trace from power-on |
| `#4521` | Final Fantasy II | 16,759 | differs from 225 (10,425 frames), final equal | differs from 225 (10,425 frames), final equal | (c) | — | reset cycle (Section 0.4): 4 frames differ with `/RST` where Mesen resets |
| `#4523` | Final Fantasy III | 21,315 | differs from 136 (6 frames), final equal | differs from 136 (6 frames), final equal | (c) | — | reset placement (Section 0.4); 6 frames differ, none lasting |
| `#4543` | Teenage Mutant Ninja Turtles | 56,264 | differs from 2 (55,972 frames) | differs from 24 (55,706 frames) | (d) | frame 264, D1 | full digests equal to frame 262, window from 262 |
| `#4546` | Hokuto no Ken 3: Shinseiki Souzou: Seiken Retsuden | 4,523 | differs from 6 (6 frames), final equal | stack only | (b) | — |  |
| `#4610` | Time Lord | 35,273 | differs from 3 (34,238 frames) | differs from 20 (34,233 frames) | (d) | frame 694, S1: `$2002` bit 5 (sprite overflow) set in Mesen, clear in ratnes | full digests equal to frame 693, window from 692 |
| `#4612` | Low G Man: The Low Gravity Man | 36,649 | differs from 2 (36,257 frames) | differs from 19 (36,625 frames) | (d) | frame 23, N1 | trace from power-on to frame 22 identical, window from 21 |
| `#4839` | Ironsword: Wizards & Warriors II | 25,786 | stack only | stack only | (a) | — |  |
| `#4850` | Balloon Fight | 8,794 | stack only | stack only | (a) | — |  |
| `#4890` | Spot: The Video Game | 1,547 | differs from 7 (1,536 frames) | differs from 372 (47 frames), final equal | (d) | frame 11, N1 | trace from power-on |
| `#4940` | Konami Wai Wai World | 109,218 | differs from 12 (109,014 frames) | differs from 12 (109,020 frames) | (d) | frame 3, V1 | trace from power-on |
| `#6017` | Mario Bros. | 27,632 | differs from 6 (26,666 frames) | differs from 6 (4,661 frames), final equal | (d) | frame 104, N1 | PC digests equal to frame 103, window from 102 |
| `#6313` | Super Mario Bros. | 20,916 | identical | identical | (a) | — |  |
| `#6341` | Micro Machines | 103,107 | differs from 6 (77,933 frames) | differs from 1,963 (77,876 frames) | (d) | frame 10, N1 | trace from power-on |
| `#6389` | Kirby's Adventure | 2,044 | differs from 237 (27 frames), final equal | differs from 237 (27 frames), final equal | (x) | not found | 27 frames differ, none lasting; not traced (Section 0.4). Settled since: no frame differs in Section 0.9 |
| `#6460` | Hokuto no Ken 4: Shichisei Haken Den — Hokuto Shinken no Kanata e | 26,114 | differs from 11 (25,457 frames) | differs from 11 (25,428 frames) | (d) | frame 4, N1 | trace from power-on |
| `#6555` | Super Mario Bros. | 65,123 | identical | identical | (a) | — |  |
| `#6782` | Demon Sword | 22,069 | differs from 40 (21,983 frames) | differs from 10 (21,901 frames) | (d) | frame 28, N1 | trace from power-on |
| `#6785` | Super Mario Bros. | 20,894 | identical | identical | (a) | — |  |
| `#6892` | Super Mario Bros. 3 | 45,802 | differs from 1,665 (49 frames), final equal | differs from 1,665 (31,631 frames) | (d) | frame 11, N1 | trace from power-on |
| `#6972` | Super Mario Bros. | 24,428 | identical | identical | (a) | — |  |
| `#7070` | Gimmick! | 14,263 | differs from 110 (11,053 frames) | differs from 110 (1,245 frames), final equal | (d) | frame 4, N1 | trace from power-on |
| `#7246` | The Young Indiana Jones Chronicles | 38,455 | stack only | differs from 4,899 (39 frames), final equal | (d) | frame 8, N1 | trace from power-on |
| `#7461` | Solar Jetman: Hunt for the Golden Warpship | 3,325 | stack only | stack only | (c) | — | reset placement (Section 0.4); 5 frames differ, none lasting |
| `#7467` | Solar Jetman: Hunt for the Golden Warpship | 10,686 | stack only | stack only | (c) | — | reset placement (Section 0.4); 5 frames differ, none lasting |
| commercial | 3-D WorldRunner (USA) | 600 | differs from 17 (291 frames) | identical | (b) | — |  |
| commercial | 720 Degrees (USA) | 600 | differs from 8 (312 frames) | differs from 8 (592 frames) | (d) | frame 6, N1 | trace from power-on |
| commercial | A Nightmare on Elm Street (USA) | 600 | blip only (1 frame) | blip only (1 frame) | (a) | — |  |
| commercial | Arkanoid (USA) | 600 | stack only | identical | (a) | — |  |
| commercial | DuckTales (USA) | 600 | differs from 4 (596 frames) | stack only | (b) | — |  |
| commercial | Mega Man 3 (USA) | 600 | differs from 6 (433 frames) | differs from 35 (11 frames), final equal | (d) | frame 34, N1 | trace from power-on |
| commercial | StarTropics (USA) | 600 | differs from 5 (2 frames), final equal | stack only | (b) | — |  |

**The 25 long publications and the 2 formerly skipped ones that run (Section 0.5):**
7 in (a), 2 in (c), 17 in (d), 1 in (x).

| Run | Game | Frames | Mesen's own start (`25/7`) | Matched start (`19/8`) | Class | First split | Evidence |
|---|---|---:|---|---|:-:|---|---|
| `#1895` | Super Mario Bros. | 91,953 | blip only (4 frames) | blip only (2 frames) | (a) | — |  |
| `#1939` | Puzznic | 104,736 | stack only | differs from 3,988 (34 frames), final equal | (x) | not found | 31 isolated runs of 1 or 2 frames, final equal; the window at the first difference (3,988) is identical (the sample point); the 2-frame runs (from 62,278) not traced. Settled since: no frame differs in Section 0.9 |
| `#1997` | Crystalis | 146,666 | differs from 11,947 (46 frames), final equal | differs from 9,748 (47 frames), final equal | (d) | frame 15, N1 | trace from power-on; later only isolated single frames (46, one 2-frame run), at either reset cycle |
| `#2015` | Final Fantasy | 276,307 | differs from 1,317 (32,594 frames), final equal | differs from 21,068 (32,593 frames), final equal | (c) | — | reset cycle (Section 0.4): identical to its first reset; with `/RST` at `239,305` 2 frames of the first 64,000 differ (both resets), at `240,0` it parts after each reset |
| `#2079` | Final Fantasy | 252,276 | differs from 18,939 (13,456 frames), final equal | differs from 18,939 (13,456 frames), final equal | (c) | — | reset cycle (Section 0.4): identical to its first reset; with `/RST` at `239,305` 1 frame of the first 60,000 differs (3 of its 8 resets), at `240,0` it parts after a reset; the later 5 resets not run at `239,305` |
| `#2676` | Super Mario Bros. | 91,303 | blip only (2 frames) | identical | (a) | — |  |
| `#2835` | Super Mario Bros. 3 | 232,996 | differs from 3,121 (23 frames), final equal | differs from 916 (49 frames), final equal | (d) | frame 11, N1 | trace from power-on |
| `#2867` | Wizards & Warriors III: Kuros: Visions of Power | 62,839 | differs from 10 (131 frames) | differs from 2,521 (141 frames) | (d) | frame 1,003, N1 | trace from power-on identical to frame 50; PC digests equal to frame 1,002, window from 1,001; at the RAM differences (2,521, 3,635) the windows are identical (the sample point) |
| `#2878` | Jurassic Park | 86,113 | differs from 9 (86,104 frames) | differs from 437 (83,066 frames) | (d) | frame 23, N1 | trace from power-on |
| `#2977` | Super Mario Bros. | 94,369 | blip only (1 frame) | blip only (2 frames) | (a) | — |  |
| `#3028` | Super Mario Bros. 3 | 167,092 | differs from 4,168 (38 frames), final equal | differs from 916 (68 frames), final equal | (d) | frame 11, N1 | trace from power-on |
| `#3124` | Battletoads | 78,030 | differs from 15 (78,015 frames) | differs from 416 (75,618 frames) | (d) | frame 415, N1 | RAM equal to frame 415; window from 414 (as `#4267`, same game and split) |
| `#3232` | The Legend of Zelda | 80,383 | differs from 4 (43,556 frames) | differs from 11 (43,551 frames) | (d) | frame 2,569, D1 | trace from power-on identical to frame 50; window from 2,568 in step (no digests); permanent split from 36,854 not traced |
| `#3254` | Zelda II: The Adventure of Link | 163,831 | differs from 18 (110 frames), final equal | differs from 455 (108 frames), final equal | (d) | frame 4, N1 | trace from power-on |
| `#3289` | The Legend of Zelda | 88,928 | differs from 4 (16 frames), final equal | blip only (16 frames) | (a) | — | 16 isolated single frames at each start, final equal; trace from power-on identical to frame 50 |
| `#3747` | Adventures of Lolo 2 | 83,865 | differs from 1,096 (78,917 frames) | differs from 2,166 (32,329 frames) | (d) | frame 4, N1 | trace from power-on |
| `#3992` | EarthBound Beginnings | 82,930 | differs from 2,543 (78,870 frames) | differs from 2,543 (78,870 frames) | (d) | frame 8, N1 | trace from power-on |
| `#4151` | The Magic of Scheherazade | 173,006 | differs from 3,574 (156,888 frames) | differs from 2,620 (170,016 frames) | (d) | frame 16, N1 | trace from power-on |
| `#4267` | Battletoads | 69,421 | differs from 15 (69,406 frames) | differs from 416 (67,331 frames) | (d) | frame 415, N1 | trace from power-on identical to frame 50; PC digests equal to frame 414, window from 414 |
| `#4367` | Zelda II: The Adventure of Link | 126,132 | stack only | stack only | (a) | — | an N1 split at frame 4 changes no RAM sample |
| `#4425` | Zelda II: The Adventure of Link | 226,022 | differs from 455 (127 frames), final equal | differs from 2,443 (107 frames), final equal | (d) | frame 4, N1 | trace from power-on |
| `#4715` | The Legend of Zelda | 89,471 | differs from 4 (21 frames), final equal | differs from 11 (15 frames), final equal | (d) | frame 1,934, D1 | trace from power-on identical to frame 50; PC digests equal to frame 1,933, window from 1,932 in step |
| `#4767` | The Legend of Zelda | 114,912 | differs from 4 (28 frames), final equal | differs from 11 (18 frames), final equal | (d) | frame 2,570, D1 | trace from power-on identical to frame 50; PC digests equal to frame 2,569, window from 2,568 in step |
| `#5187` | The Legend of Zelda | 136,742 | differs from 4 (29 frames), final equal | blip only (20 frames) | (a) | — | isolated frames at both starts (at `19/8` 20 single frames, one byte each; at `25/7` none longer than 2 frames); trace from power-on identical to frame 50 |
| `#5294` | Ivan "Ironman" Stewart's Super Off Road | 182,180 | differs from 3,030 (127 frames), final equal | differs from 5,309 (54 frames), final equal | (a) | — | 54 isolated single frames, final equal; PC digests equal to frame 5,310 and the window at the first difference (5,309) identical: the sample point |
| `#6038` | Batman | 33,159 | differs from 73 (29,972 frames) | differs from 73 (20,991 frames) | (d) | frame 9, N1 | trace from power-on; the window at its lasting split (12,170) opens out of step |
| `#7172` | Space Shuttle Project | 194,042 | differs from 983 (562 frames), final equal | differs from 299 (551 frames), final equal | (d) | frame 5, N1 | trace from power-on |

### 0.1 Harness changes

1. **Every Mesen run starts from a new, empty home folder** (`tools/compare/mesen_home.py`).
   Mesen 2.1.1 keeps saves in `<home>/Saves/<rom name>.sav`, where `<home>` is the folder of the
   executable when a `settings.json` sits beside it (portable install) and otherwise the per-user
   application-data folder (on macOS it ignores `$HOME`). A switch cannot move the save folder: the
   command-line parser accepts no `/` in a value. The harness therefore clones the executable into
   a fresh temporary folder with its own `settings.json` (an APFS clone costs no space), runs it
   there, and deletes the folder afterwards, whether the run succeeds or not. `mesen_trace.py`,
   `tracediff/runner.py`, `probes/runner.py` and `public/mesen2.py` all run Mesen this way;
   `public/mesen2.py` no longer writes a `settings.json` beside the user's Mesen. The user's own
   Mesen folder is never touched. Live test: a battery cartridge that copies `$6000` to `$00` and
   then writes `$42` to `$6000` reads `$00` in two runs in a row.
2. **Mesen resets where the movie's emulator reset, and a reset adds no sample**
   (`mesen/trace.lua`, `tracediff/mesen_exec.lua`, `--reset-lead`). `emu.reset()` is latched at
   the next input poll and applied at the end of that frame (start of scanline 240);
   `Emulator::Reset` then refreshes the controllers and fires `inputPolled` once more, at the top
   of the picture, before the reset event. Both scripts counted that poll as a frame (one extra
   RAM sample, and every later pad line applied a frame early) and requested the reset on the pad
   line itself, so Mesen reset at the end of frame *k*+1. They now recognise the extra poll (a poll
   away from the first poll's scanline while a requested reset is outstanding), put the frame's
   input back, and request each reset early by a lead chosen from the pad's format: 2 for `.fm2`,
   so Mesen resets at the start of scanline 240 of frame *k*−1, exactly where FCEUX starts its
   frame *k*; 1 for `.bk2`, so Mesen resets at scanline 240 of frame *k*, one scanline before
   BizHawk applies it (Section 0.3). A reset that must be requested before the first poll is
   requested at the first instruction (Mesen refuses `emu.reset()` while a script loads); one on a
   line before the lead is counted as `resets_too_early`. Live test: with a reset on line 4 the
   reset handler's first write shows at frame 5, 4 and 3 at leads 0, 1 and 2 (frame 6 before the
   fix); a reset on line 2 at lead 2 shows at frame 1, and one on line 1 is counted. Mocked test:
   a `.bk2` pad gets lead 1, any other lead 2.
3. **`--mesen-start DOT/CYCLES[/BITS/TIMER]` or `ratnes`** sets Mesen's PPU dot and CPU cycle count
   once, at the first reset-vector instruction (`19/8` = the start that matched ratnes's default
   power-on instruction for instruction on *Super Mario Bros.*; Mesen's own is `25/7`), and with
   four numbers the DMC's bits left and timer too. `ratnes` is `24/8/8/1016` now and was `19/8/8/1016`; in the tables below,
   made before D1 was explained, it was `19/8`. It is a measured correspondence, not a hardware
   value. **ratnes's start has moved twice since this section was measured**: the picture starts six
   dots further on (`25/8`), and reads of `$2002` look one dot sooner (`24/8`). What this file
   calls `power-on.dot-offset 0` is `dot-offset 1` in ratnes today, 1 is 2, and 2 is 0 with the
   other `power-on.get-first`.
4. **Strict *Super Mario Bros.* end** (`compare_multi.check_smb_ending`, `published.py`): the
   three-byte clock end of [optimality.md](optimality.md) (mode, world and level in one sample); the
   old mode-and-world pair is reported separately as `smb_end_pair` / `legacy_pair`.
5. **One mapper list** (`common.SUPPORTED_MAPPERS`), checked against `build_board` in
   `crates/cart/src/lib.rt`; the sweep, commercial and corpus tools all use it, so mappers
   `5, 9, 10, 28, 78, 118, 180` are no longer left out. `boot_sweep.py --mappers` sweeps a subset.
6. **`--reset-wiring front-loader|ignored`** (`mesen_trace.py`, `tracediff/runner.py`): whether
   Mesen's reset restarts the PPU at the top of the picture (its NES-001 setting, the default) or
   leaves it running (`nes.disablePpuReset`, the Famicom / NES-101 wiring). ratnes had only the
   second when this sweep ran; it now has the same switch with the same default (issue #36), and
   `ratnes_trace.py` passes it on. Test: the switch reaches Mesen's command line.
7. **ratnes resets where the movie's emulator reset** (`ratnes_trace.py --reset-point`, default
   `auto`). The tool sent `reset` on the pad line's frame: `/RST` low from the start of that
   frame, which in ratnes is the start of vblank, just after the VBL flag has set and the PPU has
   raised NMI. FCEUX and BizHawk reset before that point (Section 0.3), and in ratnes the NMI edge
   latched one cycle before the reset survives the reset sequence: the game's NMI handler runs
   right after the reset handler's first instruction (seen in *Kirby's Adventure* `#6389`,
   *Final Fantasy II* `#4521` and *Final Fantasy III* `#4523`). The tool now steps to the start
   of scanline 240 with `step_cycles` and pulls `/RST` low for one CPU cycle there: in the frame
   before the line for `.fm2` (FCEUX), in the line's own frame for `.bk2` (BizHawk; one scanline
   early, where Mesen can reset too). `vblank` keeps the old placement. Unit test of the plan;
   live test (on the builder): a reset handler that increments a counter shows its write at frame
   3 for `fm2` and at frame 4 for `bk2` and `vblank` when line 4 resets. A two-cycle `/RST` and a
   whole-frame one gave byte-identical RAM on all nine reset movies, because ratnes's CPU starts
   its reset sequence on the falling edge of `/RST` (Section 0.6, lead R2), so the tool does not
   model the hold length.

8. **Block digests** (`tracediff/blocks.py`; `mesen_exec.lua` `RATNES_TRACE_BLOCKS_OUT`;
   `tracediff mesen --blocks-out`; a `block_insns` job in `tracediff batch-ratnes`). A window
   that starts after the streams have already parted (the aligner reports an offset other than
   the conventions' constant `cyc +1, dots -2`) cannot show the first split, and full traces of
   thousands of frames do not fit on disk. Both sides now digest every 4,096 instructions from
   power-on over PC, A, X, Y, P (bits 4 and 5 ignored), SP and the cycles each instruction took,
   none of which depends on how the emulator numbers cycles or dots; the first block whose
   digests differ holds the first differing instruction, and a window there shows it. Tests: the
   digest ignores the cycle numbering and P bits 4/5 and finds a one-cycle drift in the right
   block; the Mesen run receives the output path. Checked live: Mesen's Lua digest equals the
   Python digest of the same Mesen trace, and against ratnes on *Demon Sword* `#6782` it parts in
   the block holding the split the aligner finds.

9. **Block digests of the PC alone** (`--block-fields pc`; a `block_fields` job key). With the
   full digest Mesen calls `emu.getState()` on every instruction and runs at 1 to 3 frames a
   second; digesting only the address its exec callback already receives runs about 70 times
   faster (447 frames of *River City Ransom* `#4344` in 4.5 s against 323 s). The first differing
   PC block is the first change of control flow, which a timing split reaches at once when an
   interrupt is entered one instruction apart and otherwise at the next polling loop; a full
   window there shows the instruction. Test: the PC digest ignores registers and cycles and
   finds a changed PC in the right block; checked live: Mesen's PC digest equals the Python one of
   the same run.
10. **The odd-frame skipped dot is not a drift** (`tracediff/classify.py`). On NTSC with rendering
    on, the pre-render line skips its last dot on odd frames. The aligner flattens positions at
    341 dots a line, so when one emulator's instruction starts just after the skip (`0, 0`) and
    the other's just before it (`-1, 338`), it counted one dot too many and stopped with a
    "one-dot drift" although both had skipped. Three windows ended there (*Wizardry III*
    `#1834` frame 26, *Mega Man* `#2601` frame 1184, *Battletoads* `#4271` frame 416); with the
    fix the first is identical and the other two reach their real split. A pair that straddles
    the skip is now taken as aligned; the next pair still shows a real one-dot drift. Tests: two
    streams that both skip are a constant offset; a stream that does not skip is still a one-dot
    drift.
11. **`tracediff` passes the movie's region to `ratnes run`** (`--region`). ratnes refuses a movie
    whose region differs from the ROM header's unless the region is given, so a PAL-header ROM
    traced as NTSC (as Mesen runs it) gave an empty ratnes trace (*Eric Cantona Football
    Challenge*). Test: a fake `ratnes` sees `--region ntsc` and the batch writes its trace.
12. **`ratnes_trace.py --power-on-get-first 0|1 --power-on-dot-offset N`** write the clock-phase
    keys into the movie header (only when given, so builds without them still read the header),
    to run ratnes at the start Mesen used (Section 0.2). Test: the header carries them only when
    asked; a bad value is refused.
13. **`ratnes_trace.py --reset-at SCANLINE,DOT`** (default `240,0`) moves the `/RST` cycle of item 7,
    to check whether a difference after a reset depends on where within the frame the reset falls
    (Mesen's reset lands about 12 CPU cycles before scanline 240; Section 0.4). Test: against a
    simulated pipe, the reset lands on the first cycle at or after the requested dot, from either
    side of the frame boundary, and the frame still ends at `(241, 1)`.
14. **Windows that start an instruction apart are lined up** (`tracediff/classify.py`). Each
    emulator cuts a window at its own frame boundary, and the two boundaries fall a few dots
    apart, so one window can begin with an instruction the other left in the frame before. The
    aligner paired the windows' first records regardless and reported "PC diverged at insn 0" at
    an odd offset, which read as a window that started after the split. When the first PCs
    differ it now drops up to 8 leading records of either window, keeping the skew whose PCs
    agree longest, and reports it (`skip_a`, `skip_b`). Of the windows run in this sweep it
    changed *River City Ransom* `#4344` at frame 8 from "drifted" to lead N1 at the standard
    offset. Tests: a window one instruction early is lined up and found identical; a split after
    the skew is found at the right index; equal windows are not skewed.

### 0.2 The power-on phase runs, from both sides

The 29 runs whose round-2 difference was put down to the power-on phase (the "phase" classes of
Section 3 and the commercial rechecks that matched only at `19/8`) were run four ways, all to
their last frame: ratnes at its default power-on against Mesen at its own start (`25/7`) and at
the start that matches ratnes (`19/8`); and ratnes at `power-on.get-first 1`,
`power-on.dot-offset 0` (a build of `main` at `283293c`, which added the two keys) against Mesen
at `25/7` and at `19/7`. Mesen's `25/7` is the orbit `(dot class 1, A)` of Section 2, which those
keys select (dot-offset `d` is dot class `(d + 1) mod 3`, get-first `0` is `B`).

The orbit does not fix Mesen's start. `19/7` and `25/7` are in the same orbit, but at the CPU's
first instruction the PPU is 6 dots (2 CPU cycles) further on in `25/7`, and ratnes cannot follow:
`crates/nes` reduces `dot-offset` modulo the dots in one CPU cycle (`clock::lead_dots`). *Bible Buffet*
`#3212`, *StarTropics*, *3-D WorldRunner* and *DuckTales* match Mesen at `19/7` and differ from it
at `25/7` within 3 to 17 frames, so the two are different machine states, although Section 2 saw
them agree on *Super Mario Bros.*'s ending. A run is put in class (b) only when it matches at
every pairing in which both emulators start in the same state (here `19/8` against ratnes's
default and `19/7` against `get-first 1`, `dot-offset 0`).

| Run | Game | Frames | ratnes default vs Mesen `25/7` | ratnes default vs Mesen `19/8` | `get-first 1`, `dot-offset 0` vs Mesen `25/7` | the same vs Mesen `19/7` |
|---|---|---:|---|---|---|---|
| `#4940` | Konami Wai Wai World | 109,218 | from 12 | from 12 | from 22 | from 22 |
| `#1337` | Kid Dracula | 71,464 | from 5 | from 13 | from 5 | from 11 |
| `#1962` | Super Mario Bros. | 67,203 | from 17,428 | `identical` | `identical` | `identical` |
| `#3728` | Super Mario Bros. | 67,116 | from 17,407 | `blip_only` | `identical` | `identical` |
| `#3347` | Cobra Triangle | 60,323 | from 11, final equal | from 20, final equal | from 4, final equal | from 6, final equal |
| `#4543` | Teenage Mutant Ninja Turtles | 56,264 | from 2 | from 24 | from 2 | from 5 |
| `#4612` | Low G Man: The Low Gravity Man | 36,649 | from 2 | from 19 | from 2 | from 4 |
| `#4610` | Time Lord | 35,273 | from 3 | from 20 | from 3 | from 18 |
| `#3944` | Indiana Jones and the Last Crusade (UBI Soft) | 29,432 | from 8 | from 8 | from 8, final equal | from 8, final equal |
| `#1546` | Gimmick! | 27,912 | from 10 | from 31 | from 10 | from 1,006 |
| `#6017` | Mario Bros. | 27,632 | from 6 | from 6, final equal | from 73 | from 73 |
| `#6460` | Hokuto no Ken 4: Shichisei Haken Den — Hokuto Shinken no Kanata e | 26,114 | from 11 | from 11 | from 11 | from 35 |
| `#4512` | Wally Bear and the NO! Gang | 22,935 | from 382, final equal | from 382, final equal | `stack_only` | `stack_only` |
| `#4234` | Zelda II: The Adventure of Link | 19,946 | from 690, final equal | from 256, final equal | from 19, final equal | from 19, final equal |
| `#2717` | Silent Assault | 19,646 | from 9 | from 10 | from 9 | from 9 |
| `#3282` | Cybernoid: The Fighting Machine | 16,729 | from 39 | from 256 | from 39 | from 72 |
| `#3930` | Shadowgate | 15,451 | from 430 | from 476 | from 430 | from 420 |
| `#7070` | Gimmick! | 14,263 | from 110 | from 110, final equal | from 28 | from 1,488 |
| `#3212` | Bible Buffet | 12,818 | from 3 | `stack_only` | from 3 | `stack_only` |
| `#3135` | Cosmo Police: Galivan | 11,031 | from 6 | from 19 | from 6 | from 40 |
| `#1915` | Indiana Jones and the Last Crusade (Taito) | 10,670 | from 43 | from 1,550 | from 399, final equal | from 517, final equal |
| `#4349` | Marble Madness | 9,739 | from 15 | `blip_only` | `stack_only` | `stack_only` |
| `#3421` | Adventures of Lolo 2 | 7,212 | from 636, final equal | from 636, final equal | from 636, final equal | from 636, final equal |
| `#4546` | Hokuto no Ken 3: Shinseiki Souzou: Seiken Retsuden | 4,523 | from 6, final equal | `stack_only` | `stack_only` | `stack_only` |
| `#3528` | Battletoads | 3,345 | from 15 | from 416 | from 15 | from 172 |
| `#4890` | Spot: The Video Game | 1,547 | from 7 | from 372, final equal | from 7 | from 371, final equal |
| commercial | StarTropics (USA) | 600 | from 5, final equal | `stack_only` | from 5, final equal | `stack_only` |
| commercial | 3-D WorldRunner (USA) | 600 | from 17 | `identical` | from 17 | `identical` |
| commercial | DuckTales (USA) | 600 | from 4 | `stack_only` | from 4 | `stack_only` |

- **Class (b), matching Mesen's own start once ratnes is put in its orbit:** *Super Mario Bros.*
  `#1962` and `#3728`, *Marble Madness* `#4349`, *Hokuto no Ken 3* `#4546`.
- **Class (b), matching at both same-start pairings but not at `25/7`, which ratnes cannot
  reach:** `#3212`, *StarTropics*, *3-D WorldRunner*, *DuckTales*.
- ***Wally Bear and the NO! Gang* `#4512`** matches with ratnes in Mesen's orbit (at `25/7` and
  `19/7`) but not at `19/8`, where the trace from power-on parts at frame 16 on an N1 instance:
  a lead (Section 0.6).
- **The other 20 still differ at every pairing**; their first differing instructions, all found at
  `19/8`, are in the results table above and the leads of Section 0.6.

### 0.3 How each side applies a movie's soft reset

| | When the reset takes effect | How long `/RST` is low | PPU at the CPU's first instruction | Source |
|---|---|---|---|---|
| FCEUX (`.fm2`) | `FCEUI_Emulate` reads the frame's input, and with it the reset command (`ResetNES`: sound, PPU registers, CPU), before `FCEUPPU_Loop` runs the frame; the frame starts with one scanline of CPU time (scanline 240) before the VBL flag is set. So the reset falls at the start of scanline 240, before frame *k*'s VBL flag and NMI | instant | where it was (the frame loop is the PPU's timing) | [FM2 format](https://fceux.com/web/help/fm2.html); FCEUX `fceu.cpp`, `movie.cpp`, `ppu.cpp` |
| BizHawk NesHawk (`.bk2`) | `Reset` held on frame *k* is latched at the end of `FrameAdvance` and applied at the start of the next one (frame *k*+1), whose first phase is vblank, before the VBL flag | instant | where it was | BizHawk `NES.Core.cs` (`FrameAdvance`) |
| ratnes harness, before sweep 3 (`reset`) | `/RST` low from the frame boundary that starts frame *k* (start of vblank, just after the VBL flag sets and NMI is raised) to the next one | one frame, but the CPU starts its reset sequence on the falling edge and runs the handler while `/RST` is low | where it was; `Ppu::reset` clears the registers, keeps the position and the VBL flag, and re-arms the write lockout, which ends at pre-render dot 1 | `src/pipe.rt` (`reset`), `crates/nes/src/lib.rt` (`cycle`), `crates/cpu/src/lib.rt`, `crates/ppu/src/lib.rt` (`reset`) |
| ratnes harness, sweep 3 (`--reset-point auto`) | one CPU cycle of `/RST` at the start of scanline 240: of frame *k*−1 for `.fm2` (as FCEUX), of frame *k* for `.bk2` (one scanline before BizHawk) | one CPU cycle | as above | `tools/compare/ratnes_trace.py` |
| Mesen 2.1.1 (harness) | `emu.reset()` latched at the next input poll; the console resets at the end of that frame (start of scanline 240). Requested 2 frames early for `.fm2` and 1 for `.bk2`, it resets where the ratnes harness does | none: 8 CPU cycles, then the reset vector | NES-001 setting: top of the picture (first instruction at scanline 0, dot 25), CPU/PPU alignment back to Mesen's power-on default, writes locked out until the pre-render line; with `nes.disablePpuReset` the PPU keeps running | `NesConsole::Reset`, `NesPpu::Reset`, `NesCpu::Reset` |

NESdev ([PPU power-up state](https://www.nesdev.org/wiki/PPU_power_up_state)): on the NES-001 the
Reset button resets CPU and PPU together, "the PPU comes out of power and reset at the top of the
picture", and `$2000`/`$2001`/`$2005`/`$2006` writes are ignored for about 29,658 CPU cycles after
reset; on the Famicom and the NES-101 only the CPU is reset. [CPU power-up
state](https://www.nesdev.org/wiki/CPU_power_up_state) gives the CPU and APU state after reset but
says nothing about how long the line is held. [CPU pinout](https://www.nesdev.org/wiki/CPU_pinout):
`/RST` "When low, holds CPU in reset state ... When released, CPU starts executing code (read
$FFFC, read $FFFD, ...) after 6 M2 clocks." The [CIC](https://www.nesdev.org/wiki/CIC_lockout_chip)
page says the lock chip drives the CPU and PPU reset line but not for how long after a press.
No page says how long a person holds the button.

### 0.4 The reset runs

Nine published runs press Reset: the seven of the brief's reset set, *Cosmo Police: Galivan*
`#3135` and *Wizardry III* `#1834`. Each was run with the old placement (`vblank`), at
`--reset-point auto` (`/RST` at the start of scanline 240, Section 0.1 item 7), and at
`--reset-at 239,305` and `239,315`, against Mesen at the format's lead with its NES-001 PPU reset
and with `nes.disablePpuReset`, all at the matched start (`19/8`). "From *n*": a difference that
lasts 30 frames or more begins at frame *n*. "Frames, none lasting": that many frames differ,
none for 30 frames in a row, and the final state is equal. The `239,x` runs of `#1719` cover its
first 8,000 frames.

| Run | Game | Frames | Format | Old placement, NES-001 | `240,0`, NES-001 | `240,0`, `disablePpuReset` | `239,305`, NES-001 | `239,315`, NES-001 | `239,315`, `disablePpuReset` |
|---|---|---:|---|---|---|---|---|---|---|
| `#7461` | Solar Jetman: Hunt for the Golden Warpship | 3,325 | `.fm2` | 7 frames, none lasting | 5 frames, none lasting | from 4 | 7 frames, none lasting | from 4 | 4 frames, none lasting |
| `#7467` | Solar Jetman: Hunt for the Golden Warpship | 10,686 | `.fm2` | 7 frames, none lasting | 5 frames, none lasting | from 4 | — | — | — |
| `#4468` | Final Fantasy | 5,798 | `.bk2` | from 2 | 2 frames, none lasting | 2 frames, none lasting | 2 frames, none lasting | 2 frames, none lasting | 1 frame, none lasting |
| `#4523` | Final Fantasy III | 21,315 | `.fm2` | 6 frames, none lasting | 6 frames, none lasting | 1 frame, none lasting | 6 frames, none lasting | 6 frames, none lasting | 1 frame, none lasting |
| `#6389` | Kirby's Adventure | 2,044 | `.bk2` | — | 27 frames, none lasting | 27 frames, none lasting | 27 frames, none lasting | 27 frames, none lasting | 27 frames, none lasting |
| `#4521` | Final Fantasy II | 16,759 | `.fm2` | from 5,025 | from 5,459 | from 5,459 | 4 frames, none lasting | 4 frames, none lasting | from 6,899 |
| `#3135` | Cosmo Police: Galivan | 11,031 | `.fm2` | from 7,074 | from 7,078 | from 7,078 | from 7,083 | from 7,113 | from 7,122 |
| `#1719` | Linus Spacehead's Cosmic Crusade | 103,585 | `.fm2` | from 18 | from 18 | from 6,270 | from 18 | from 18 | from 6,270 |
| `#1834` | Wizardry III: Legacy of Llylgamyn | 772 | `.fm2` | from 46 | from 46 | from 46 | — | — | — |

- **The old placement was a harness fault (class c).** With `/RST` from the start of vblank,
  ratnes's reset handler took the NMI latched just before it (lead R3) after its first
  instruction; *Final Fantasy* `#4468` parted from Mesen at frame 2. At scanline 240 it matches
  on all but 2 frames, and the Solar Jetman runs `#7461` and `#7467`, *Final Fantasy III* `#4523`
  and *Kirby's Adventure* `#6389` have no lasting difference at any placement. `#6389`'s 27
  frames include runs of up to 8; they were not traced (the `tracediff` ratnes side replays a
  movie's resets with `ratnes run`, which still uses the old placement), so it is listed as
  unfinished rather than as class (a).
- **Where in the frame the reset falls decides some runs, and no movie records it.** ratnes's
  PPU keeps running through a reset (`crates/nes` applies the legacy `Ppu::reset`), so the reset
  handler's first VBL-wait loop polls `$2002` at a dot set by the reset cycle, and a poll on the
  dot the flag sets suppresses it and costs a frame. *Final Fantasy II* `#4521` follows Mesen's
  NES-001 run on all but 4 isolated frames of 16,759 when `/RST` falls 12 to 22 CPU cycles
  before scanline 240 (Mesen's own reset lands about there: the reset vector is read after an
  instruction that began at dot 326 or 334 of scanline 239), and parts from it 6 frames after its
  reset on line 5,453 when it falls at scanline 240 (where FCEUX resets). `#7461` flips between
  matching Mesen's NES-001 run and its `disablePpuReset` run as the cycle moves by 3 to 30 CPU
  cycles. Classed (c): the difference is the reset cycle, which neither movie format records and
  which on a console is wherever the press falls. With the NES-001 wiring NESdev describes, the
  PPU restarts at the top of the picture and the race is gone (lead R1). The two long *Final Fantasy*
  runs behave the same way: with `/RST` at `239,305`, `#2015` differs from Mesen on 2 of its
  first 64,000 frames (both its resets) and `#2079` on 1 of its first 60,000 (3 of its 8
  resets), where at `240,0` each parts after a reset for 11,000 frames or more; class (c) as well.
  *Crystalis* `#1997` differs only on isolated frames after its reset at either placement.
- **The PPU wiring decides *Linus Spacehead's Cosmic Crusade* `#1719`.** It follows Mesen's
  `disablePpuReset` run (the wiring ratnes has) for 6,270 frames after its reset on line 19, and
  parts from Mesen's NES-001 run at that reset, at every reset cycle tried: lead R1. The later
  split at frame 6,270 was not traced (same `ratnes run` limit) and is unfinished.
- ***Cosmo Police: Galivan* `#3135`** matches Mesen to its reset on line 7,077 and parts within
  a few frames after it at all eleven placements tried, from `239,305` to `240,9` (the dots where
  Mesen resets among them), under both wirings; at `240,0` ratnes runs one frame behind Mesen
  after the reset. Unfinished: no instruction trace of ratnes after a movie reset at the new placement.
- ***Wizardry III* `#1834`** parts at frame 46 at every placement, long before its reset; its
  first split is in the results table.

**The same nine since ratnes restarts the PPU** (issue #36, `--reset-wiring front-loader`, now the
default), at `240,0` against Mesen's NES-001 run at the format's lead:

| Run | Game | Frames that differ | Before | Final state |
|---|---|---:|---|---|
| `#7461` | Solar Jetman: Hunt for the Golden Warpship | 2 of 3,325 | 5 | equal |
| `#7467` | Solar Jetman: Hunt for the Golden Warpship | 7 of 10,686 | 5 | equal |
| `#4468` | Final Fantasy | 2 of 5,798 | 2 | equal |
| `#4523` | Final Fantasy III | 4 of 21,315 | 6 | equal |
| `#6389` | Kirby's Adventure | 21 of 2,044 | 27 | equal |
| `#4521` | Final Fantasy II | 2 of 16,759 | from 5,459 | equal |
| `#1719` | Linus Spacehead's Cosmic Crusade | from 44,672 | from 18 | differs |
| `#3135` | Cosmo Police: Galivan | from 7,082 | from 7,078 | differs |
| `#1834` | Wizardry III: Legacy of Llylgamyn | from 46 | from 46 | differs |

In the first six no difference lasts more than two frames. *Final Fantasy II* no longer depends on
the cycle that the reset falls on, and *Linus Spacehead* passes its reset and follows Mesen for
44,671 frames. The later splits of the last three are not traced.


### 0.5 The 22 skipped publications

Two are runnable after all and were run with the others:

| Pub | Game | Why it was skipped | What changed |
|---:|---|---|---|
| `#4151` | The Magic of Scheherazade (mapper 1, 173,006 frames) | binary `.fm3` not decoded | `tools/movie` decodes it; the ROM digest in the movie matches the library ROM |
| `#6038` | Batman: The Video Game (mapper 4, 33,159 frames) | "wrong version" | the movie's ROM digest matches the library's *Batman - The Video Game (USA)*; the earlier name match was right |

The other 20 still cannot be compared; each needs one thing:

| Pub(s) | Needs |
|---|---|
| `#4064` | *Dragon Warrior* PRG0; the library has only Rev 1 (the movie's MD5 names PRG0) |
| `#3230` | the *Bible Adventures* revision the movie was made on (its MD5 matches no library ROM) |
| `#2193` | *Spiritual Warfare* V6.1; the library has V5.1 (the movie's "FDS" flag is spurious) |
| `#2189` | a Zapper on port 2 in both emulators' harness |
| `#2197` | a Four Score in both harnesses |
| `#503`, `#905`, `#1087` | a decoder for FCEU's binary `.fcm` format in `tools/movie` |
| `#2655` | a decoder for BizHawk's older `.bkm` format in `tools/movie` |
| `#2671`, `#6622` | the PAL ROMs (*Mario Bros. Classic* (Europe), *Super Mario Bros.* (Europe)); neither is in the library |
| `#4032`, `#4554`, `#4567`, `#5273`, `#5765`, `#5780`, `#6260`, `#7280`, `#6012` | sub-frame input (SubNESHawk: several controller latches per frame, resets at a given cycle). `ratnes` replays them through `tools/compare/subframe` (another lane); Mesen would need a sub-frame Lua driver that sets the pads per latch and resets at a cycle, which does not exist |

### 0.6 Leads (class d): first differing instruction and what NESdev says

**N1. An NMI raised during a taken branch.** The PPU raises NMI at scanline 241, dot 1. When that
dot falls in the opcode or operand fetch of a taken branch that does not cross a page (the
opcode fetch begins at dot 338–340 of scanline 240 in ratnes's numbering), Mesen enters the NMI
handler right after the branch; ratnes runs one more instruction first and enters it 3 to 6
cycles later. [CPU interrupts](https://www.nesdev.org/wiki/CPU_interrupts): the edge detector
samples `/NMI` in φ2 of each cycle and "the internal signal goes high during φ1 of the cycle that
follows the one where the edge is detected"; interrupts "are always polled before the second CPU
cycle (the operand fetch)" and not "before the third CPU cycle on a taken branch". An edge first
seen in the opcode or operand fetch is therefore not visible at the branch's only polling point,
and the next instruction runs first: **NESdev supports ratnes.** Mesen 2's `BranchRelative` applies the
skipped poll to IRQ only (`_runIrq`), not to NMI, although its own comment quotes "ignores
IRQ/NMI during its last clock". Pinned for IRQ by blargg `cpu_interrupts_v2/5-branch_delays_irq`
(passes).

**Settled for the NMI since, by the chip's own transistors.** In a switch-level simulation of the
[Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03) netlist, `/NMI` or `/IRQ` falls at every
half clock of an instruction, and the return address that the CPU pushes shows after which
instruction it was served. The last edge served right after the instruction itself falls at the
end of M2 in cycle 2 for a load of 3 cycles, in cycle 1 for a branch not taken (2 cycles), in
cycle 3 for a taken branch into another page (4), and in **cycle 1 for a taken branch within its
page (3)**; NMI and IRQ give the same figures. From an NMI at any point of a loop to the handler's
first cycle, `JMP` to itself takes 202 to 273 half clocks and `BCS` to itself 226 to 297: one CPU
cycle longer at both ends. ratnes does the same (`tests/test_console.py`,
`TakenBranchInterruptTests`); Mesen does not. So the runs whose first split is N1 part from Mesen
where Mesen parts from the chip. The netlist is that of one 2A03 die, simulated and not measured
on a console.

**What others say of the NMI.** blargg's readme to `cpu_interrupts_v2` describes the delay for a taken branch
and adds that the same occurs for NMI, though his ROM doesn't test it. So no test ROM decides the case, and
ratnes rests on the page, that readme and the netlist. Mesen's successor MesenCE has the same IRQ-only rule in its
source on 2026-12-22.

**How much of the difference it causes** was measured on 2026-12-21, on pictures rather than runs.
`tools/compare/sweep/pictures.py` compared 416 games on 49 of the newer mapper numbers, sixteen
pictures each, and 50 of them did not match Mesen. A throwaway build of ratnes with this one
behaviour changed to Mesen's (never committed) was then run on those 50. With nothing else changed,
28 matched in every pixel, 4 more came within the tool's tolerance, none got worse, and 18 still
differed. So N1 is what separated those 32, and the 18 need another explanation. Section 0.8 has the
published runs in that build.

This is the first split of most runs that still differ at the matched start: in every instance
the branch is taken, does not cross a page (3 cycles), and its opcode fetch begins at dot 338–340
of scanline 240 in ratnes's numbering (336–338 in Mesen's); most are a wait loop branching back
on itself or a few bytes back, some branch forward by 1 to 9 bytes. The first split is N1 in
these published runs (frame of the split): *Shadowgate* `#3930` (3), *Gimmick!* `#1546` and
`#7070` (4), *Hokuto no Ken 4* `#6460` (4), *Adventures of Lolo 2* `#3421` (4), *Zelda II*
`#4234` (4), *Indiana Jones and the Last Crusade* (Taito) `#1915` (6), *River City Ransom* `#2539`
and `#4344` (8), *The Young Indiana Jones Chronicles* `#7246` (8), *Micro Machines* `#6341` (10),
*Super Mario Bros. 3* `#3050`, `#3922` and `#6892` (11), *Spot* `#4890` (11), *Lizard* `#3896`
(12), *Silent Assault* `#2717` (14), *Indiana Jones and the Last Crusade* (UBI Soft) `#3944`
(15), *Wally Bear and the NO! Gang* `#4512` (16), *Cobra Triangle* `#3347` (22), *Low G Man*
`#4612` (23), *Wizardry III* `#1834` (28), *Demon Sword* `#6782` (28), *Mario Bros.* `#2732` (34),
*Cybernoid* `#3282` (122), *Kid Dracula* `#1337` (154), *Battletoads* `#3528` (415) and `#4271`
(416), *Mega Man* `#2601` (9) and *Mario Bros.* `#6017` (104); in the long publications *Zelda II*
`#3254`, `#4367` and `#4425` (4), *Adventures of Lolo 2* `#3747` (4), *Space Shuttle Project*
`#7172` (5), *EarthBound Beginnings* `#3992` (8), *Batman* `#6038` (9), *Super Mario Bros. 3*
`#2835` and `#3028` (11), *Crystalis* `#1997` (15), *The Magic of Scheherazade* `#4151` (16),
*Jurassic Park* `#2878` (23), *Battletoads* `#4267` and `#3124` (415) and *Wizards & Warriors III*
`#2867` (1,003); in the commercial rechecks *720 Degrees* (6) and *Mega Man 3* (34); and in the boot sweep
*Dragon Warrior III* (2), *Suikoden: Tenmei no Chikai* (3), *Ishin no Arashi* (4), *Sangokushi
II* (6), *Dragon Quest IV* and *Nobunaga no Yabou: Sengoku Gunyuuden* (8), *Mike Tyson's
Punch-Out!!* Rev 1 (14), *Dragon Warrior IV* and *Nobunaga's Ambition II* (15), *Nobunaga no Yabou: Bushou Fuuun Roku* (16), *Aoki Ookami to
Shiroki Mejika: Genchou Hishi* and *Pro Sport Hockey* (23), *Romance of the Three Kingdoms II*
(52), *Punch-Out!!* (55), *Punch-Out!!* Gold Edition (120), *Ninjara Hoi!* (123) and *NES Play
Action Football* (265).
Each was found by a trace from power-on, or by a window placed after digests that agree up to it
(the results table says which). ratnes's behaviour here is the one NESdev describes, so these
runs are a lead against Mesen, not against ratnes.

**The newest boards.** The same comparison on 2026-12-21 of the 27 games on mappers 80, 82, 112,
156, 190, 193, 207, 246 and 552 and the 33 on 19, 24, 26, 68 and 85, started as a Famicom: 55 match.
Two of the other five match in the throwaway build, so they are N1. One (mapper 82) reads the chip's RAM
while it is locked: ratnes returns 0, because the X1-017
[pulls the bus down](https://www.nesdev.org/wiki/Taito_X1-017), and Mesen returns open bus. The last two
are images of one mapper 19 game, which for a moment shows pattern pages whose bank registers it has not
written yet: Mesen leaves them unmapped, ratnes starts them at page 0, and on hardware they are
undefined.

The 16 games on mappers 64, 77, 96, 105, 155 and 185 were compared both ways, started as an NES and
as a Famicom. Fourteen match in every picture, three of them (mapper 185) with a blank screen in both
emulators on the NES start. The other two are on mapper 64 and differ on both starts: *Hard Drivin'*
slightly (up to 593 pixels) and *Skull & Crossbones* by 5,000 to 13,000, because each of its raster
splits comes one line later in ratnes. [The wiki](https://www.nesdev.org/wiki/RAMBO-1) says that most
emulators glitch a scanline of the second. The test ROMs of the
[hardware study](https://github.com/teaguecl/nes_tengen_rambo1_research) that ratnes follows there
decide between the two emulators; no picture of either game from a console has been compared.

The games on the boards of Bandai (mappers 16, 153, 157 and 159), on the boards with registers around an
MMC3 and on the multicart boards were compared the same way on 2026-12-21, 16 pictures each:

- Bandai: 23 of 26 match on both starts. *Famicom Jump II* is black in both emulators. *Crayon Shin-chan:
  Ora to Poi Poi* differs from the ninth picture on, and one *Knight Gundam* image in two pictures;
  neither has been looked into.
- Around an MMC3: 13 of 13 match, one of them with the PAL border left out, which ratnes draws and Mesen
  does not.
- Multicarts: 16 of 20 match. In the other four both emulators show the same tiles in the same places, and
  what differs is how far the game has come: *Caltron 6-in-1* (mapper 41) leaves a title screen a little
  earlier in ratnes, *Asder 20-in-1* (290) has its demo and its blinking stars at another point, and
  *Magical Mathematics* (143) draws another character in the last picture. *Shang Gu Shen Jian* (177)
  differs in at most 34 pixels. The first differing instruction has not been looked for, so the cause
  is open.

The four games on mapper 30 and the one on 111 match on both starts, within 45 pixels.

**Later RAM differences of the N1 runs.** A run whose first split is N1 can first differ in RAM
many frames later, and an N1 need not change RAM at all (*Zelda II* `#4367` differs only on the
stack). Windows were placed at the first RAM difference, and at the first lasting one, of 31 N1
runs. In 3 the runs are in step there and the instructions identical, so the RAM difference is
the sample point (*Zelda II* `#4425` at 2,443, *Mario Bros.* `#2732` at 387, *Wizards & Warriors
III* `#2867` at 2,521 and 3,635); in 2 the window finds N1 again (*Mario Bros.* `#6017` at 247,
*Demon Sword* `#6782` at 151); in the other 26 the runs are already apart when the window opens: 1 to 4 CPU cycles out of step, or returning from
an interrupt to different instructions. A window cannot show where those runs parted after the
first N1, and the digests cannot either, because an N1 shifts the instruction count for the rest
of the run. So N1 is the first differing instruction of each; that their later RAM differences
all descend from it was believed, not shown; Section 0.8 tests it.

**D1. The DMC's first sample fetch after a restart: the timer's phase at power-on.** *Teenage
Mutant Ninja Turtles* `#4543`, frame 264: the game stops the DMC (`$4015`), sets rate 15 (`$4010`,
54 CPU cycles a bit), address and length, and starts it again (`$4015 = $1F`). The streams stay
identical through the writes; the next DMC DMA landed 54 to 57 CPU cycles (one bit period) earlier
in ratnes than in Mesen, and every later fetch kept the offset until the PCs parted. Three long
*The Legend of Zelda* runs, `#4715` (frame 1,934), `#3232` (2,569) and `#4767` (2,570), part the
same way after a restart at rate 15.

[APU DMC](https://www.nesdev.org/wiki/APU_DMC): the output unit runs whether or not a sample
plays, so the first fetch after a restart waits for the count in progress, and when it comes
depends on where the timer has stood since power-on. The two emulators started that timer
differently, and neither start was the chip's: ratnes at 1 CPU cycle before the first tick, Mesen
at 427. The 2A03's timer is a 9-bit shift register that reset empties
([`DPCM_FreqLFSR`](https://github.com/emu-russia/breaks/blob/master/HDL/APU/dpcm.v)); from there
it takes 512 APU cycles, 1,024 CPU cycles, to its first tick, and it then gives all 16 rates of
the published table. BizHawk's source uses 1,020, "confirmed in VisualNES". ratnes now starts at
1,023 (`DMC_RESET_TIMER`, [nondeterminism.md](nondeterminism.md)).

**Cause shown.** With the new phase, and Mesen started at the same one (`--mesen-start ratnes`,
Section 0.1 item 3), windows of four frames around the four splits have no differing
instruction: `#4543` 37,654 instructions, `#3232` 37,508, `#4767` 37,476, and `#4715` 37,513, where
ratnes's stream ends. With Mesen's own DMC phase (`19/8`) all four windows part again. The results
table still gives the figures of the old phase; Section 0.8 compares the runs again with the new one.

**V1. `$6000-$6FFF` on a VRC2 board without RAM.** *Konami Wai Wai World* (mapper 23, iNES 1.0
header) reads `$6000`: ratnes returns `$00`, Mesen `$60`. With a plain iNES header ratnes cannot
tell VRC2b from VRC4 and takes its mapper-23 compatibility variant with 8 KiB of PRG RAM, so the
read returns RAM. [VRC2 and VRC4](https://www.nesdev.org/wiki/VRC2_and_VRC4): VRC2 boards have no
RAM except 351948 (mapper 25); on the others `$6000-$6FFF` is a 1-bit latch whose reads "return
open bus in the top 7 bits", and `$7000-$7FFF` is open bus. Mesen's `$60` is open bus (the high
byte of the address) with the latch bit 0: **NESdev supports Mesen.** Separately, ratnes's VRC2
latch read returns the latch as the whole byte (top bits 0), not open bus in bits 7–1, which
NESdev also contradicts. Both are in `crates/cart` (not this lane).

**S1. The sprite overflow flag on one frame of *Time Lord*.** `#4610`, frame 694: the game
reads `$2002` in vblank (scanline 241, dot 125) and gets bit 5 (sprite overflow) set in Mesen,
clear in ratnes; the digests of both runs, which cover every register after every instruction,
are equal up to the frame before, so the program wrote the same values to OAM in both.
[PPU sprite evaluation](https://www.nesdev.org/wiki/PPU_sprite_evaluation) describes how the flag
is set, including the hardware bug that makes the evaluation step through OAM diagonally after
eight sprites on a line. ratnes passes all five of blargg's `sprite_overflow_tests`
(`tests/test_host.py`, verdicts in `tests/expected/onscreen.txt`) and so does Mesen
(`tests/expected/compare-mesen2.txt`), so the frame exercises something those tests do not. The
traces do not hold the frame's OAM, and which emulator follows the page here was not worked out then.
*Since then* ratnes
has changed in what such a frame depends on: the game turns rendering off in the middle of a line and starts an OAM DMA
without a write to `$2003`, and ratnes now leaves OAMADDR where the 2C02's netlist does
([semantics-ppu.md](semantics-ppu.md), `tests/test_ppu_eval_stop.py`). In Section 0.8 the run no longer parts from
Mesen for more than three frames in a row. Frame 694 itself has not been traced again.

**M1. The MMC5 "in frame" flag at the top of the picture.** *Royal Blood* (boot, frame 17),
*Gemfire* (boot, frame 19) and *Nobunaga's Ambition II* (boot, after its N1 split) read `$5204`
at the end of the pre-render line; the read lands about 5 to 7 dots into scanline 0. ratnes returns bit 6 set (in
frame), Mesen clear, and the game's next branch goes the other way. [MMC5](https://www.nesdev.org/wiki/MMC5):
after three reads of one nametable address (the two dummy fetches at the end of the line and
the first fetch of the next) "the next PPU read, regardless of address, is the point at which the
scanline is detected", which is "the attribute table byte read, which is at PPU cycle 4", and
then "if the 'in-frame' flag (register `$5204`) was clear, it becomes set". Mesen 2 sets a
`_needInFrame` there and sets the flag only at the next nametable fetch (dot 9), so a read between
dot 4 and dot 9 sees it clear. **NESdev supports ratnes**, by a few dots: the result turns on the
CPU/PPU phase. No test ROM in the library pins the dot. A [traced die](https://github.com/benboldtumd/mmc5-decap)
shows the flag set by the read at dot 4 as well.

**M2. The MMC5 scanline IRQ, one instruction apart.** *Castlevania III* (USA, boot, frame 13):
Mesen takes the scanline IRQ for line 8 after a 4-cycle load whose opcode fetch begins at dot 337
of line 7 (ratnes's numbering), ratnes one instruction later. [MMC5](https://www.nesdev.org/wiki/MMC5):
"The MMC5's scanline IRQ occurs at PPU cycle 4", which falls in the load's third cycle;
[CPU interrupts](https://www.nesdev.org/wiki/CPU_interrupts): an interrupt asserted in time to be
seen in the second-to-last cycle is taken after the instruction. Whether dot 4 is early enough
in that cycle depends on where the CPU cycle's φ2 falls against the PPU dots, which NESdev does
not give to the dot. *Castlevania III* (World, Konami Collector's Series) shows the same at the same place: its boot
parts at frame 13 on the IRQ, taken one instruction later in ratnes after the same 4-cycle
load at dot 337 of line 7. *Settled since, for ratnes.* The two differ in the dot of the read: Mesen fetches
the attribute byte at dot 3, ratnes at dot 4, as the page says. In a switch-level simulation of the
2C02 and the 2A03 the PPU's `/RD` falls exactly as its dot counter reaches 4, in all four phases of the
dividers, and `/INT` exactly as it reaches 1 on line 241: both sit at the same place in their dot. In this
frame dot 4 is the last of the three dots of the load's second-to-last cycle. In the phase of both
emulators' start that dot begins half a master clock before φ2 ends, and there both take an NMI for too late. The
chip's own delay can only make its IRQ later still. **NESdev supports ratnes.** Not measured: that delay, which
decides whether the last dot counts in the other three phases (1.5 to 3.5 master clocks before the end), where
ratnes lets it.

**M3. MMC5 PRG-RAM banks 4–7 with 8 KiB of RAM.** *Fixed since: ratnes has the page's chip selects, and 64 KiB for an
iNES 1.0 header.* *SimCity* (prototype, boot, frame 5) has an
iNES 1.0 header with byte 8 = 0. The game selects RAM bank 4 at `$6000` (`$5113`), fills it, then
reads through `$8000` with RAM bank 0 selected (`$5114`): ratnes returns the byte it wrote
(`$90`), Mesen `$00`. ratnes takes 8 KiB of PRG RAM from the header and reduces the bank number
modulo the RAM size, so banks 0 and 4 are the same 8 KiB; Mesen gives an iNES 1.0 MMC5 image a
64 KiB superset, eight distinct banks. [MMC5](https://www.nesdev.org/wiki/MMC5): "bits 0 and 1
select pages within an SRAM chip, and bit 2 selects between two separate SRAMs"; "8K and 32K games
have a single SRAM chip that will only be active when bit 2 is clear" (banks 4–7 open bus), and
"emulating the PRG-RAM as 64K at all times can be used as a compatible superset for all games".
In no configuration on the page do banks 0 and 4 share memory. **NESdev supports Mesen.** Making
Mesen's RAM 8 KiB too (a NES 2.0 copy of the header, run privately) does not make the two agree,
since Mesen then makes bank 4 open bus. The bank decode is in `crates/cart` (not this lane).

**M4. The third tile of line 0 with 8x16 sprites.** Of 24 MMC5 images, compared in fourteen pictures each,
21 are the same in every pixel. *Gun Sight*, *Laser Invasion* and the *SimCity* prototype show 4 to 8 other pixels at
the top left, on line 0 in the third tile, and nothing else. There ratnes takes
the tile's pattern from the sprites' banks and Mesen from the set of registers written last. [A measurement at the
chip's pins](https://forums.nesdev.org/viewtopic.php?p=229375#p229375) gives the sprites' banks for reads 2, 3 and
4 of line 0, and [a raw capture](https://forums.nesdev.org/viewtopic.php?p=233136#p233136) of *Just Breed* shows that
the change of banks comes after the third tile. **The measurements support ratnes.**

**R1. The PPU on a reset.** *Fixed since (issue #36): `--reset-wiring`, by default the front
loader's.* When this sweep ran, ratnes's `crates/nes` cleared the PPU's registers and kept its
position, which no console does.
[PPU power-up state](https://www.nesdev.org/wiki/PPU_power_up_state): on the NES-001 the PPU is
reset with the CPU and comes out "at the top of the picture". **NESdev supports Mesen's NES-001
setting** for front-loader verifications.

**R2. The CPU while `/RST` is low.** ratnes's CPU starts its 7-cycle reset sequence on the falling
edge of `/RST` and runs the handler while the line is still low. [CPU
pinout](https://www.nesdev.org/wiki/CPU_pinout): "When low, holds CPU in reset state ... When
released, CPU starts executing code (read $FFFC, read $FFFD, ...) after 6 M2 clocks." **NESdev
contradicts ratnes**; it matters only when `/RST` is held for more than a few cycles (the old
harness held it for a frame; a real button press holds it for much longer, for a time no movie
records). **Resolved since (issue #36):** `Nes::hold_reset` is a cycle
with the line low, in which the CPU stands still and a Famicom's PPU goes on; `ratnes run --reset-hold N`
puts `N` of them after a movie's reset. The default is none, as in Mesen.

**R3. An NMI latched just before a reset.** In ratnes an NMI edge latched in the cycle before
`/RST` falls survives the reset sequence and is taken after the reset handler's first
instruction. NESdev's [CPU interrupts](https://www.nesdev.org/wiki/CPU_interrupts) says only that
"a reset also goes through the same sequence, but suppresses writes"; it does not say whether a
reset clears a pending NMI. With the reset point of Section 0.1 item 7 no movie in this sweep
reaches it. **Resolved since (issue #36): the reset uses the NMI up.** Measured on a switch-level
simulation of the [Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03) netlist, half a master
clock at a time: `/NMI` falls some time before or during a reset, and the vector fetches are
listed. An NMI latched before `/RST` falls never runs, whether `/NMI` stays low or not and whether
`/RST` is held for 2 cycles or 40. Nor does one that falls after the release, up to 33 half clocks
before M2 rises for the read of `$FFFC`; one half clock later it runs after the handler's first
instruction. `BRK` in the same simulation changes from the NMI's vector to its own at the same 33.
That is the end of M2 in the cycle of the third push, so a reset takes the NMI at the step where
the other sequences are hijacked, and keeps its own vector.

**I1. An iNES 1.0 header with 0 PRG banks (1 boot ROM, mapper 0).** The image is 16,400 bytes: a
16-byte header with PRG count `0` and CHR count `1`, then 8 KiB of PRG and 8 KiB of CHR. iNES 1.0
counts PRG in 16 KiB units and cannot express 8 KiB; [INES](https://www.nesdev.org/wiki/INES)
gives byte 4 only as "size of PRG ROM in 16 KB units" and says nothing about `0`, and
[NES 2.0](https://www.nesdev.org/wiki/NES_2.0) expresses sizes that are not multiples of 16 KiB
with its exponent-multiplier form. ratnes refuses the image (`RomError::NoPrg`). Mesen 2.1.1 takes PRG and CHR sizes from its game
database whenever the image's CRC is listed there, ignoring the header (`iNesLoader`,
`GameDatabase::GetDbRomSize`); this image is listed, so Mesen loads and runs it (RAM changes on 599
of 600 frames). Without the entry it would read `0` as 256 banks (`NesHeader::GetPrgSize`) and
refuse the file as too short. Judgment: the header is malformed, NESdev defines no
meaning for `0`, and Mesen's success comes from a database, not from the header, so ratnes's
refusal follows the documented format. Inferring PRG size from the file length (file size − 16 −
CHR) would load it; whether ratnes should is a loader policy, not a hardware question.

*Settled since:* the [NROM page](https://www.nesdev.org/wiki/NROM) says that *Galaxian* has 8 KiB of
PRG ROM and that only NES 2.0 can say so. The host ([`src/image.rt`](../src/image.rt)) now reads a
plain iNES 1.0 image with 0 PRG banks as if it had that NES 2.0 header, if the file's length leaves
exactly 8 KiB, and the game starts and plays. `cart::parse` still follows the format and refuses it.

<!-- SWEEP3-LEADS-END -->

### 0.8 The published runs with N1 taken out (2026-12-22)

N1 is the first split of most runs, and after it nothing else can be seen. So the runs were compared
once more with a throwaway build of ratnes that takes an NMI in a taken branch where Mesen does. **That
build is wrong on purpose and is not in the repository.** Agreement in it says that N1 (and what is
named below) is all that separates the two emulators on a run, not that either is right.

Both emulators start in the same CPU/PPU state and with the DMC's timer at the same count, and resets go
to the PPU too, as on a front loader. The stack page is left out. *Isolated* means that no more than five
samples in a row differ, which is what the one-dot difference in the sample point gives.

Of the 64 published runs, 28 had no N1 split to remove; they were identical, isolated, or
settled as (b), (c) or a reset run before. The other 36, the 7 commercial rechecks and 16 long
publications went through the build:

- **26 of the 36 are identical or isolated**, and so are all 7 rechecks and 15 of the 16 long ones. The
  sixteenth, *Space Shuttle Project* `#7172`, has one stretch of 34 frames at 3,327 in 194,042 and ends
  equal; a window there shows the same instructions on both sides.
- **4 more are isolated with a DMC setting changed as well.** They part where a sample's first byte arrives
  just as the DMC's output cycle ends. On late RP2A03G and RP2A03H chips a second DMA follows at once,
  which is ratnes's default; on earlier chips it does not ([DMA](https://www.nesdev.org/wiki/DMA)), and
  Mesen behaves like those. With `power-on.unexpected-dmc-reload 0`:

  | Run | Game | Lasting difference before | After |
  |---|---|---|---|
  | `#1337` | Kid Dracula | from 2,255, and apart at the end | at most 5 frames in a row |
  | `#4543` | Teenage Mutant Ninja Turtles | from 8,169 | at most 4 |
  | `#4940` | Konami Wai Wai World | from 2,999, and apart at the end | at most 3 |
  | `#4610` | Time Lord | from 1,178, and apart at the end | at most 3, with the next item |

- `#4610` needed a **fault in ratnes** mended too: the CPU saw the interrupt at a sample's end one cycle
  early ([pinning.md](pinning.md)). That change alone moves its split from 1,178 to 1,640, and has no
  effect on the other three.
- **6 remain apart:**

  | Run | Game | From | What is known |
  |---|---|---:|---|
  | `#1546` | Gimmick! | 5,548 | two ties around the DMC, in which the chip's netlist agrees with ratnes: below |
  | `#1834` | Wizardry III | 450 | where the PPU stands when the CPU starts after the reset: below |
  | `#2539` | River City Ransom | 1,228 | a `$2004` read during sprite evaluation, where the chips' netlists agree with ratnes |
  | `#3135` | Cosmo Police: Galivan | 7,082 | a run with a reset; **open** |
  | `#3282` | Cybernoid | 1,312 | an input falls on the edge between two frames of the movie; given one frame's input at the other side of it, no sample differs |
  | `#6460` | Hokuto no Ken 4 | 24,924 | the second of *Gimmick!*'s ties, and an input on the edge between two frames as in *Cybernoid*: below |

*Gimmick!* `#1546` was followed further with the setting for earlier chips, block by block. All 12,896
blocks of 4,096 instructions agree up to frame 3,849 but for six single ones, and two ties explain these
and the lasting split. Both were put to a switch-level simulation of the Visual 2A03's netlist:

- **An interrupt during a DMC fetch that stalls a taken branch** (the single blocks;
  windows at frames 514 and 3,335 show it, and the other four were not opened). A taken branch that stays in its page looks for interrupts in its second cycle only. The DMC's
  fetch holds the CPU in the third, and the mapper's interrupt arrives while it does. Mesen takes it at
  once, ratnes after the next instruction. In the netlist too the next instruction comes first, for `/IRQ`
  and for `/NMI`, at whichever cycle of the stall the line falls.
- **A write to `$4010` on the cycle on which the DMC's timer reloads** (frame 3,849, from rate 14 to
  rate 12). ratnes reloads with the new period, Mesen with the old one, and from there on every fetch is
  106 - 72 = 34 cycles apart. The write was moved across a reload one cycle at a time, over 88 cycles: the
  netlist's fetches come where ratnes's do at every one, with the new period at the tie.

*Hokuto no Ken 4* `#6460` has that second tie at frame 20,034, 4,890 frames before its RAM first differs in a sample.
With Mesen's rule for the tie put into ratnes for the test, the first 51,576 blocks of 4,096 instructions agree, up to frame
21,018. There the game reads the pad on line 240, where Mesen's script already gives the movie's next frame and ratnes still
gives this one, and one press of a button lasts a poll longer. In every window opened after that the two run the same
instructions with the same registers, a constant cycle apart: at frames 22,000, 24,915 to 24,944, 25,200, 25,500 and 26,095.

*Wizardry III* `#1834` parts after the reset on line 433. The trace tool had put that reset at the start
of the line's frame and Mesen puts it at the start of vertical blank; `tracediff` now does so as well.
With that the two run the same instructions to frame 449, but Mesen starts the CPU one cycle and one dot
later against the PPU. That offset is a matter of chance on a console, and at frame 449 it decides whether
an NMI comes before or after an instruction.

So 58 of the 64 agree with Mesen but for N1, the chip revision and the sample point. The setting for
earlier chips is not finished: on the netlist of such a chip the late byte also plays one output cycle
later, which neither emulator does ([nondeterminism.md](nondeterminism.md)).

### 0.9 Both clocks matched: 107 published runs and 41 other movies (2026-12-23)

Since Section 0.8 ratnes has the place of every register access within the CPU's cycle
([semantics-nes.md](semantics-nes.md)), and the start that matches Mesen's is known to the dot. So all
runs were compared again with `beside.py`: the 71 of Section 0, the 25 long publications, the 2 formerly skipped
ones and 9 more, among them two PAL movies and three that corrupt a save by a reset in the middle of it.
The stack page is held to the same test as the rest, but only above the stack pointer. A frame counts as different when
its RAM equals Mesen's neither at the same sample point nor at the one a dot earlier.

**The matching start.** Mesen at `25/8/8/1016` (`--mesen-start`) is ratnes at `power-on.dot-offset 1`, and ratnes's own
default start is Mesen's `24/8/8/1016`. Four numbers are needed: the CPU's and the PPU's clock, the half of the APU's
cycle, and the count of the DMC's timer. On PAL the picture of Mesen begins elsewhere, and the pair is `27/8/8/1016` and
`power-on.alignment 3` with `power-on.dot-offset 1` (Section 0.12). On the Dendy it is `25/8/8/1016` and ratnes's default start.

**A soft reset** puts both of Mesen's clocks back to its own start, whatever the start was. For ratnes that is
`--reset-dot-offset 1` with the reset in the first half of an APU cycle. On a console both are chance.

**The next input** reaches the game at line 241 dot 0 in Mesen and a dot later in ratnes. `beside.py` has
`early_input` for it. A reset asked for in a movie's very first record never happens in Mesen.

ratnes itself still differs on most runs with N1. To see what else there is, the runs were played on a
**throwaway build that copies Mesen where NESdev or a chip's netlist contradicts it**. That build is wrong on
purpose and is not in the repository. What it copies, and why ratnes does not:

| | What Mesen 2.1.1 does | What supports ratnes |
|---|---|---|
| N1 | takes an NMI at the end of a taken branch that stays in its page | [CPU interrupts](https://www.nesdev.org/wiki/CPU_interrupts), `nmi_sync`, the 2A03's netlist (Sections 0.6 and 0.8) |
| DMC tie | a write to `$4010` on the cycle on which the DMC's timer reloads comes too late | the 2A03's netlist (Section 0.8) |
| DMC after a reset | the timer's first tick comes 425 or 426 CPU cycles after it | the 2A03's netlist: 512 APU cycles ([nondeterminism.md](nondeterminism.md)) |
| DMC reload | no second DMA after a sample byte that arrives as the output cycle ends | a chip revision: `power-on.unexpected-dmc-reload 0` |
| MMC3 | takes every write to `$C001`; ratnes loses one that comes when the counter's last clock was such a reload already | [MMC3](https://www.nesdev.org/wiki/MMC3#IRQ_Specifics) and [a picture from a console](https://forums.nesdev.org/viewtopic.php?p=260948#p260948) with [its cause](https://forums.nesdev.org/viewtopic.php?p=261236#p261236) |
| MMC3, A12 (not in that build, since later than it) | clocks the counter when A12 was low for more than 10 dots; ratnes when it was low for three falls of M2, which can be 8 dots | [MMC3](https://www.nesdev.org/wiki/MMC3#IRQ_Specifics) and [the chip's circuit](https://github.com/furrtek/SiliconRE/tree/master/Nintendo/MMC3C) ([pinning.md](pinning.md#the-mmc3s-filter-on-a12-a12_low_threshold)) |
| MMC5 | shows the start of a frame in `$5204` 8 dots late | [MMC5](https://www.nesdev.org/wiki/MMC5) and the traced die (Section 0.6) |

**The published runs.** On that build, before the accesses had their places in the cycle, 97 of the 107 runs had no
frame that differs, in 5,830,401 frames. On the build with them 76 runs have been repeated so far (1,866,365 frames), and
71 have none. The third round, below, has the longest ones as well. All that is left in the first two:

| Run | Game | Frames that differ | Why |
|---|---|---:|---|
| `#3050` | Super Mario Bros. 3 | 18,220, from 11,602 | The movie runs code from the PPU's registers. An `RTS` there lands on an open bus, and its last cycle reads at the return address, so the next opcode is that address's own byte, `$40`. Mesen 2.1.1 reads at the old address and runs `$7F`. The 2A03's netlist does as ratnes; Mesen's successor does so too now |
| `#2539` | River City Ransom | 20,012 | a `$2004` read during sprite evaluation: the 2C02's netlist agrees with ratnes (Section 0.8) |
| `#1997` | Crystalis | 43,514, from 22,447 | a reset sets the DMC's rate back to 0 in Mesen and clears its loop and interrupt bits. The 2A03's netlist keeps `$4010`, `$4012`, `$4013` and bit 0 of `$4011` |
| `#7172` | Space Shuttle Project | 396, in 12 stretches of 33 | the low bits of `$2002` are the PPU's I/O latch. ratnes holds it for about 600 ms, 36 frames; Mesen for 3, "a very conservative estimate" by its own comment. `UNPINNED` |
| `#3282` | Cybernoid | 14 | the moment of the next input, above: the game reads the pad on line 240 |
| `#6341` | Micro Machines | 6, each alone | a `$2004` read at the end of the sprite fetches. ratnes gives the byte of the last dot that ended before M2 falls, as the 2C02's netlist does in all four positions of the clocks; Mesen looks one or two dots earlier |
| `#6260` | Wizardry | 1 | the frame of a reset: below |
| `#2867` | Wizards & Warriors III | 1 | the movie's last frame: below |

**The third round (2026-12-31).** The 100 longest published runs, 5,826,201 frames, with ratnes as it is now and a new build that copies
Mesen's way with N1, the DMC tie, the sample channel's reset, the MMC3's `$C001` and the interrupt of mapper 18. Four runs also got
`power-on.unexpected-dmc-reload 0`. 91 have no frame that differs, among them *Final Fantasy* `#2015` with 276,307 frames and *Crystalis*
`#1997`, whose 43,514 frames of the table above are gone since that build resets the channel as Mesen does. The other nine:

| Run | Game | Frames that differ | Why |
|---|---|---:|---|
| `#1337` | Kid Dracula | 60,040, from 11,412 | The game stops the sample channel with `$4015` a few cycles before a fetch, which still takes place, and starts it again 42 cycles later. ratnes keeps the byte and has no need of another fetch; Mesen drops it and fetches again. The 2A03's netlist keeps it: a stop 3 to 6 cycles before the fetch, and no new fetch at the restart |
| `#2539` | River City Ransom | 20,012 | as above |
| `#3050` | Super Mario Bros. 3 | 18,220 | as above |
| `#4065` | L'Empereur | 671 | an MMC5 game. This build has the MMC5's `$5204` as ratnes has it; the first one copied Mesen's and had no frame that differs. Not traced |
| `#7172` | Space Shuttle Project | 396, in 12 stretches of 33 | as above |
| `#3282` | Cybernoid | 14 | as above |
| `#2878` | Jurassic Park | 1 | a second fetch of the sample channel: below |
| `#2867` | Wizards & Warriors III | 1 | the PPU's latch after a read of `$2004`: below |
| `#6260` | Wizardry | 1 | an instruction that a reset cuts off: below |

These three were then traced instruction by instruction:

- ***Jurassic Park*, frame 3,812.** At frame 3,808 the game starts a sample anew with `$4015`, and its first byte arrives just as the
  output unit ends a cycle. ratnes fetches the next byte at once, as chips from about mid-1990 on do
  (`power-on.unexpected-dmc-reload`, [nondeterminism.md](nondeterminism.md)); Mesen does so only for a sample of a single byte. The
  CPU is 4 cycles later from there on, for four frames. In the last of them a fetch falls on a read of `$4016` in Mesen, which costs the
  game a button, and one cycle before it in ratnes. The game reads the controller twice and compares, so that only its stack and a few
  work bytes show it. Two other blocks of the run's 8,731 (4,096 instructions each) differ as well, at frames 2,136 and 3,707: the
  interrupt during a fetch that holds up a taken branch, of Section 0.8, in which the netlist agrees with ratnes.
- ***Wizards & Warriors III*, frame 62,838.** The game takes `$281D` for the address of a table and so reads the PPU's registers, on
  line 39 while the PPU renders. `$2004` gives both emulators `$27`. The next read is of `$2005`, which can't be read and gives what the
  PPU's own latch holds. In Mesen that is `$27` again; in ratnes it is `$99`, the byte of the dot after, for the latch closes later than
  the CPU takes its byte ([semantics-ppu.md](semantics-ppu.md)). That is so in the 2C02's netlist in all four positions of the clocks,
  and for `$2004` on a console as well.
- ***Wizardry*, frame 970.** The game counts in `$40` while it waits. The reset comes two cycles into an `INC $40`: Mesen ends the
  instruction first, ratnes cuts it off.

*Cosmo Police: Galivan* `#3135`, *Kirby's Adventure* `#6389`, *Wizardry III* `#1834` and *Puzznic* `#1939`, which were unfinished
or open above, have no frame that differs. What had parted the first three was the place of the PPU after the reset.

**Movies from GitHub.** TASVideos asks automated readers to stay out, so more movies came from public repositories on GitHub, with
other games. 41 were compared, 1,159,517 frames, from ratnes's default start; 39 have no frame that differs. They are movies of *Back to
the Future*, *Batman*, *Battle Chess*, *BattleCity* (2), *Battletoads*, *Bugs Bunny Crazy Castle* (2), *Déjà Vu*, *Double Dragon II*,
*Dragon Warrior*, *Dragon Warrior IV*, *Fist of the North Star*, *G.I. Joe: The Atlantis Factor* (2), *Galaga*, *Heavy Barrel*, *Ice Climber*,
*The Little Mermaid* (3), *Mappy*, *Mike Tyson's Punch-Out!!* (2), *Monopoly* (2), *Nuts & Milk* (2), *Paperboy*, *R.C. Pro-Am*,
*Rockman* (2), *Star Wars*, *Tetris* (2), *Uninvited* (2) and *Yie Ar Kung-Fu* (2). The same frames in Mesen and ratnes do not say
that a movie still plays as its author saw it: many were made on older emulators.

The other two are movies of ***Double Dragon***. The game writes `$2000` while the PPU copies the vertical bits of `t` into `v`, and in one
position of the clocks the last copy, in dot 304 of the pre-render line, takes the nametable bit that is on the bus before the CPU's
byte. The simulated chips do the same (`tests/test_clock_edges.py`, group `v304`). NESdev has the race for
[dot 257](https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition), and Mesen has it there alone and as an option. The first of the two was
traced to it; the second was not opened.

### 0.10 Input files made for real consoles (2026-12-23)

An `.r08` file holds the input that a replay device feeds to a console's controller ports. Most kinds have a record for
each frame in which the game reads the pads and nothing for the others, so such a file stays in step only while
ratnes needs a second frame just where the console did. `tools/compare/console_replay.py` played 78 of them, found in
public GitHub repositories, 3,539,850 records in all, from the default power-on state. The end was judged by eye,
from pictures after a third, two thirds and nine tenths of the file and 900 frames after its last record.

**18 files get to their game's own ending:**

| Game | Files | Records |
|---|---:|---|
| The Legend of Zelda | 1 | 174,919 |
| Rockman 3 | 1 | 116,559 |
| Mike Tyson's Punch-Out!! | 1 | 68,106 |
| Chip 'n Dale: Rescue Rangers | 2 | 42,851 (one player), 33,917 (two) |
| Super Mario Bros. 3 | 3 | 41,442, 38,277, 37,076 |
| Batman | 1 | 38,503 |
| Zelda II | 2 | 25,470, 20,066 |
| Super Mario Bros., with warps | 1 | 18,177 |
| Tetris: 999,999 points, a high score twice, game B at level 19 | 4 | 17,656; 17,146; 9,079; 2,563 |
| Monopoly | 2 | 9,998, 3,220 |

**The other 60 don't, and that is not a verdict on either side.** The game goes on, but the input no longer fits it. The
repositories rarely say whether a file ever worked on a console, or on which revision of the game; for some games we have
only a later revision than the file's; and each file was tried from one power-on state, while a console starts in any.
Several files are attempts at the same run.

### 0.11 All-games boot sweep (2026-12-29: 2,182 ROMs across 132 mappers)

> Counts only — no commercial game names, filenames, hashes, or internals appear in this
> section. Private per-game JSONL results and Mesen triage live under `~/.cache/ratnes/work/sweep4_boot/`.

Using `tools/compare/sweep/boot_sweep.py` and `tools/compare/sweep/builder_boot.py`
(`ratnes-fast` built on `58243094`, `max_workers=2`, 600 frames per ROM: 300 idle then Start held
1 frame every 60 frames), every ROM in `index.tsv` across all **132** mappers present in the
library (out of 607 supported mapper numbers) was swept with the same startup-refusal, crash,
timeout (`60 s`), pipe-error, and `ram_changes_after_frame2` checks as round 2 (Section 4). All
`14` ROMs whose internal RAM did not change after frame 2 were triaged locally against Mesen 2.1.1
(exact SHA-1 check on frames 2 and 599): `13` were genuinely static in both emulators (matching
Mesen bit-for-bit on both frames 2 and 599), and `1` was stuck in `ratnes` only.

| Subset | Mappers | Total | Booted | Active RAM | Static (both) | Stuck (ratnes) | Refused | Crash | Timeout | Error |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Round-2 16-mapper set (`0–4, 7, 11, 13, 21–25, 34, 66, 69, 71`) | 16 | 1,702 | **1,702** | 1,697 | 5 | 0 | 0 | 0 | 0 | 0 |
| Additional mappers added since round 2 | 116 | 480 | **479** | 471 | 8 | 1 | 0 | 0 | 0 | 0 |
| **All library ROMs** | **132** | **2,182** | **2,181** | **2,168** | **13** | **1** | **0** | **0** | **0** | **0** |

Summary: **2,182 / 2,182** exited cleanly after 600 frames (`0` refused, `0` crashes / `SIGILL`,
`0` timeouts, `0` pipe errors), and **2,181 / 2,182** (`99.95%`) booted cleanly (`2,168` active +
`13` static-in-both matching Mesen 2.1.1 bit-for-bit on frames 2 and 599).

- **Round-2 16-mapper set: 1,702 / 1,702 (`100%`) booted.** All five round-2 failures (1 refused
  iNES 1.0 0-PRG image on mapper 0, 2 stuck on pre-render dot-1 warm-up across mappers 0 and 3,
  and 2 stuck 512 KiB MMC1/SUROM images on mapper 1) now boot with active RAM (`0` refused, `0`
  stuck; the 5 remaining static ROMs — 2 on mapper 0, 1 on mapper 1, 1 on mapper 3, 1 on mapper 4
  — match Mesen 2.1.1 bit-for-bit on frames 2 and 599).
- **116 additional mappers: 479 / 480 booted (`0` refused, `0` crashes).** All `104` mappers with
  no static or stuck entries booted `100%` active, including all `25 / 25` mapper-5 (MMC5) ROMs.
  The `8` static-in-both ROMs (2 on mapper 19, 1 on mapper 139, 3 on mapper 185, 2 on mapper 206)
  match Mesen 2.1.1 bit-for-bit on frames 2 and 599.
- **1 boot lead (mapper 206), explained since:** `1` of `37` mapper-206 ROMs has static RAM after frame 2 in
  `ratnes` while Mesen 2.1.1 shows active RAM at both its default start and `--mesen-start ratnes`. The board is not
  at fault. The game, made for the Famicom, writes `$2006` before the end of the first picture, and an NES-001's PPU
  ignores that ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)), so it waits for a value that
  never got there. A Famicom's PPU starts before its CPU and takes the write: with `--console famicom` the game's
  picture comes and moves. The sweep ran with the default console, and its counts stay as they were.
- **"Static in both" was not "booted" (found on 2026-12-30).** All `13` static ROMs are games of the same
  kind: they stood on a grey screen in ratnes and in Mesen alike, because the harness gave both the start of an
  NES-001. Agreement hid it. They start on a Famicom, which ratnes now takes for them: Section 0.12.

### 0.12 The whole library in pictures (2026-12-31)

`tools/compare/sweep/library.py` plays every game of the library for 30 seconds in Mesen 2.1.1 and in ratnes, with buttons that
get most of them past their menus and into the game, and compares the picture at 18 times. The boot sweep above only asked
whether RAM moves. This asks whether the two show the same.

| Games | |
|---|---:|
| in the library, 132 mappers | 2,182 |
| that Mesen can't open (12 on the boards 355, 389, 512, 515, 517, 533, 547, 553 and 555, and two Korean collections whose header says mapper 4) | 14 |
| compared | 2,168 |
| **the same in every picture, at once** | **1,869** |
| the same once ratnes does three things as Mesen does (below) | 206 |
| the same from another state at power-on as well (below) | 42 |
| no more than two colours in any picture, in both (below) | 12 |
| **not the same** | **39** |

Of 37,110 pictures with more than one colour, 36,823 are the same (99.2 %).

**Three things that ratnes does otherwise on purpose.** Each has a source better than another emulator, and each shifts the moment at
which a game first looks at something by a few cycles. A game that draws its random numbers from that goes another way.

1. A taken branch that stays in its page doesn't look at /NMI in its last cycle, as on the 6502
   ([CPU interrupts](https://www.nesdev.org/wiki/CPU_interrupts#Branch_instructions_and_interrupts)).
2. On an MMC3, two writes to `$C001` with one clock of the counter between them ask for one reload and not two
   ([the thread](https://forums.nesdev.org/viewtopic.php?p=261236#p261236)).
3. The sample channel of an RP2A03G fetches once more than asked when a short sample ends just as it is started
   ([DMA](https://www.nesdev.org/wiki/DMA)). Earlier chips don't, and Mesen plays those.

**Other states at power-on.** A console doesn't start the same way twice: the CPU's clock stands in one of four places to the PPU's, the
first cycle can be one that reads or one that writes for the DMA, and the palette holds chance values. Mesen has one fixed start. Games that take
their random numbers from timing go another way from another start, so each game that was left played again from each of those
states of ratnes, one after another. 42 show Mesen's pictures from one of them (*Street Gangs* only with the buttons one frame later).

**The 39 that are left.** None of them has pointed to a fault in ratnes so far. For 33 the cause is known:

| Games | Why the pictures differ |
|---|---|
| *Karaoke Studio* and its two cassettes (188), *Puzzle* (79) | They write the palette with the picture off, and the PPU shows the colour that is being written. On the simulated 2C02 that colour appears 2 to 3 dots later than in Mesen. ratnes agrees with the chip to the dot in all four places of the clock (`tests/test_palette_hack.py`) |
| *Mick & Mack as the Global Gladiators* (4) | Turns the picture off while the PPU fetches sprites, and so loses a row of sprite memory: two digits of its status line. The simulated 2C02 loses the same row ([game-bugs.md](game-bugs.md)); Mesen does with an option that is off by default |
| *Megami Tensei II*, both versions (19) | Shows its logo before it has written the board's pattern registers. What they hold at power-on is not known: 0 in ratnes, nothing in Mesen |
| *Raid 2020* (11, a beta), *Bao Xiao San Guo* (15), *AV Kyuukyoku Mahjong 2* (116), *Xing He Zhan Shi* (176) | Mesen shows one colour from beginning to end, and ratnes plays the game |
| *BB Car* (152), *SD Gundam Gaiden* (16) | Mesen shows letters where the level should be, or no hit points; ratnes shows both as they should be |
| *Hard Drivin'*, *Skull & Crossbones*, *Xybots* (64) | Their split comes a line earlier or later. Four test ROMs for Tengen's RAMBO-1 that were checked on a cartridge pass in ratnes, and fail in Mesen |
| *Journey to Silius* (1), *Crazy Climber* (180), *De Block* (3), *Base Wars*, *Teenage Mutant Ninja Turtles III* (4) | They write a new rate to `$4010` in the cycle before the sample channel's timer starts again. The next step has the new length on both simulated 2A03s, and in ratnes, Nestopia and FCEUmm; in Mesen it has the old one. From there on the samples' fetches fall on other cycles (`tools/hwtests`, `DMC/RATE F TO …`). With Mesen's rule in ratnes all five show Mesen's pictures |
| *The Lord of King*, *Moe Pro! Saikyou Hen* (18) | The Jaleco chip asks for its interrupt when the counter goes *past* 0, by the [wiki's](https://www.nesdev.org/wiki/INES_Mapper_018) example and by the Verilog on its [talk page](https://www.nesdev.org/wiki/Talk:INES_Mapper_018), which was tested on hardware. Mesen asks at 0, a cycle sooner. With that in ratnes both show Mesen's pictures |
| *Creatom* (132) | It checks its copy protection with a read of `$4105`. The chip answers there, since its reads are decoded with the [mask `$E100`](https://www.nesdev.org/wiki/INES_Mapper_132), and the check passes in ratnes. In Mesen nothing answers and it fails |
| *NARC* (7) | Adds `$4015` to its random number and never writes `$4017`, so the frame counter's interrupt flag still counts from the reset. Mesen's counter begins a few cycles later than the netlist has it ([pinning.md](pinning.md), "What a reset leaves of the APU"). Begun 2 to 4 cycles sooner, Mesen gives the same random numbers as ratnes in all 1,700 frames |
| *Kick Master* (4) | Starts a sample in the cycle in which the output unit is due. A 2A03 from after the middle of 1990 then fetches twice, an older one doesn't ([nondeterminism.md](nondeterminism.md)). With `power-on.unexpected-dmc-reload 0` ratnes shows Mesen's pictures |
| *Snake's Revenge* (1) | The late rate again, and another place of the two clocks at power-on: with both as in Mesen it shows Mesen's pictures |
| *Bugs Bunny Birthday Bash*, a beta (4) | Its program runs away in both emulators, into addresses where nothing is mapped. There it comes to `RLA $2F2F`, which reads and writes `$2007` in the middle of the picture |
| *Journey to the West* (34) | It switches the picture off in dot 94 of the line before the picture. Mesen then counts OAMADDR up, as it does in a line of the picture, and every sprite DMA from there on lands one byte off. The game misses the hit of its sprite 0 and waits a frame longer. On the simulated 2C02 OAMADDR stays, in all four places of the clocks (`tools/hwtests`, `OAM WRITES/OFF BEFORE …`), since the chip doesn't look for sprites on that line. With the address put back, Mesen's memory is that of ratnes |
| *Shang Gu Shen Jian* (177) | Our own setup, and no difference of the machines: on a Dendy a frame of ratnes ends where the vertical blank starts, in line 291, and Mesen asks for the buttons in line 241. The game reads the pad all the time, so it sees Start 50 lines sooner. One picture of 18 differs, while it loads |
| *RacerMate Challenge II* (168) | ratnes has the board's timer and its second kind of memory as documented |
| *Venice Beach Volleyball* (3) | The old header names another board, and Mesen plays it on that one |
| *Mahjang Companion* (136) | A bad dump: garbage in both |

Six are PAL games: *Parasol Stars* (two versions), *Rainbow Islands*, *Parodius*, *Probotector II* and *Teenage Mutant Hero Turtles: Tournament
Fighters*. An interrupt comes one instruction earlier or later in them. This run started Mesen's PAL console in a place that no start of ratnes goes with, so all
PAL games have been played again since:

**The PAL games, again (1 January 2027).** 83 games, 18 pictures of each, Mesen from the start `27/8/8/1016` and ratnes from the one that goes with it
(`alignment 3`, `dot-offset 1`; five games run the same instructions from there for 1,500 frames). *Same* means all 18 pictures.

| ratnes | Same | What changed |
|---|---|---|
| before | 61 | |
| with DMA that halts a 2A07 only where it fetches an opcode | 63 | A [trace of the chip's bus](https://forums.nesdev.org/viewtopic.php?p=300927) has this rule, and so has Mesen. The demo "Years Behind", which plays samples while it draws, was torn in ratnes before |
| and with the 2C07's own registers ([pinning.md](pinning.md#pal-and-the-dendy)) | 65 | Greyscale and the NMI's enable bit come at the end of a write, and the other instants moved back to where NTSC's put them |
| the same with Mesen's instants and the habits of Mesen named above put into ratnes | 82 | One game more has no colours in either |

So every difference has a cause that we know. Most of them come from one number: how long after the vertical blank flag could last be read as 0
the processor sees the interrupt. It is 9 master clocks in Mesen and 6 in ratnes. On NTSC consoles test ROMs pin the two ends of this time in
all four places of the clocks; carried over to the 2A07's clock in nanoseconds they give 6 or 7. No program that somebody ran on a PAL console shows it, so it
is **believed and not measured**. In *Banana Prince*, *Elite*, *Parasol Stars*, *Street Gangs* and others, which count in a loop
until the interrupt comes, one turn of the loop more or less gives other random numbers.

**The Dendy's games (1 January 2027).** 19 games whose header names the Dendy, 18 pictures of each, Mesen from `25/8/8/1016` and ratnes from its
default start, with the UA6538's registers as read from the chip's drawings. 16 are the same in all pictures. The other three are *Shang Gu Shen Jian*
(above, our own setup) and *Wang Zi Fu Chou Ji* and *Gardman*. Their traces are the same for the first 216,822 and 98,082 instructions. Then a
vertical blank begins in the last cycle of a taken branch that stays in its page, and Mesen takes the NMI right after the branch: N1 of
[Section 0.6](#06-leads-class-d-first-differing-instruction-and-what-nesdev-says), which the simulated 2A03 decides for ratnes. No console stands behind the
Dendy's instants yet. `tools/hwtests/regions.py` makes a ROM that shows them on one.

In *Parodius* it is also the same cycle as in *Kick Master*: a 2A03 from after the middle of 1990 fetches twice there. The wiki says that
nobody knows whether [the 2A07 does](https://www.nesdev.org/wiki/DMA).

Most of these pictures show the same place with enemies, stars or dice elsewhere. Such a game counts in a loop while it waits for the next interrupt and
takes the count as a random number, so one cycle more or less anywhere before is enough.

**The ones without colours.** Two emulators that agree on an empty screen say nothing, so each of these was looked at by itself:

- *Family BASIC* 2.1 and 3.0 and *Playbox BASIC* showed nothing in either, because neither had their keyboard plugged in: a missing one looks
  like one with every key held down, and the program waits until they are let go. ratnes now has the keyboard and plugs it in for the
  cartridges that were sold with one (`src/keyboard.rt`, `tests/test_keyboard.py`), and so does this comparison on Mesen's side.
- *Kid Dracula* from the Castlevania Anniversary Collection can't run by itself. It takes its text from cartridge RAM at `$6943`, where nothing in
  the image ever writes: that collection's own emulator has to fill it. The original cartridge has the text in ROM, and runs.
- *Famicom Jump II* stops in a loop of its own in frame 25 when its battery RAM holds zeros. *Pro Action Replay* without a cartridge in it
  has vectors of zeros, so there is no program to start.
- The other six show text in one colour on another for the whole 30 seconds, the same in both.

**What the comparison found in ratnes.** All of it is fixed, with tests:

- **18 images (17 games) showed only a grey screen**, and five more ran differently, because they start on nothing but a Famicom: they
  write to the PPU at once, and an NES's PPU doesn't listen yet. `tools/compare/sweep/consoles.py` found them by playing each game on both
  consoles. ratnes now takes a Famicom for them (`tools/boards/famicom.txt`, `src/known.rt`). The earlier sweeps had counted them as "static in both"
  and as booted, since the harness gave Mesen the start of an NES too. **Both emulators agreed on a grey screen.**
- **81 games read a place where their cartridge has nothing**, and got the RAM that an old header promises. *Friday the 13th* went another
  way because of it. `tools/compare/sweep/no_ram.py` finds such games (`tools/boards/no_ram.txt`).
- Three games for PAL and Dendy whose header doesn't say so, and *Venice Beach Volleyball*, whose old header names another board's mapper.

**What it can't show.** The same picture is not the same machine: sound isn't compared, and 30 seconds with fixed buttons see little of a
game. Agreement pins nothing, and the grey screens above are the proof. RAM starts at zero in both.

### 0.7 Boot sweep: the mappers left out before, and the earlier boot leads

58 cartridge images, 600 frames each with no input, at both starts: every library image on
mappers 5, 9, 10, 78, 118 and 180 (the library has none on mapper 28), and the images the brief
named from round 2 (*Lot Lot*, *Mickey Mousecapade*, the 512 KiB MMC1 games, *Galaxian*, and the
mapper-1 and mapper-5 images round 2 had left diverging).
Classes, by the same rules as the movies (no input, so the class is the boot's):
27 in (a), 7 in (b) (on the `19/8` pairing alone), 1 in (c), 23 in (d). "(b), `19/8` only" is as in the results table: the `19/7` pairing was not run
for the boot sweep.

- **Pre-render dot 1 warm-up end (round 2 finding 2): confirmed.** *Lot Lot* and *Mickey
  Mousecapade*, which deadlocked in round 2, now differ from Mesen only on the stack page.
- **SUROM PRG A18 (round 2 finding 3): confirmed.** *Final Fantasy I+II* (512 KiB MMC1) is
  identical to Mesen at both starts. The other three 512 KiB MMC1 images (*Dragon Warrior III*,
  *Dragon Quest IV*, *Dragon Warrior IV*) run their full start-up in both emulators; each parts
  from Mesen at an N1 split, not at a bank switch.
- **iNES 0-PRG (*Galaxian*):** lead I1.
- **Mappers 9, 10, 78, 118 and 180** run the same as Mesen except at N1 splits, apart from
  *Eric Cantona Football Challenge*, which the plan had run on Mesen as NTSC though its header
  says PAL (class c; identical as PAL at `19/8`).
- **Mapper 5 (MMC5)** adds three leads: the "in frame" flag (M1), the scanline IRQ one
  instruction apart (M2), and the PRG-RAM bank decode with 8 KiB (M3).

| Mapper | Game | Mesen's own start | Matched start (`19/8`) | Class | First split | Evidence |
|---:|---|---|---|:-:|---|---|
| 0 | F-1 Race (Japan) (Beta) | identical | identical | (a) | — |  |
| 0 | F1 Race (Japan) | identical | identical | (a) | — |  |
| 0 | Galaxian (Japan) (Rev A) | not run | not run | (d) | load, I1 | ratnes refused the iNES header (0 PRG banks); it loads now |
| 0 | Lot Lot (Japan) | stack_only | stack_only | (a) | — |  |
| 1 | Dragon Quest IV - Michibikareshi Monotachi (Japan) (Rev 1) | differs from 3 | differs from 22, final equal | (d) | frame 8, N1 | full digests equal to frame 7 |
| 1 | Dragon Warrior III (USA) | differs from 3 | differs from 3 | (d) | frame 2, N1 | PC digests equal to frame 1, window from frame 1 |
| 1 | Dragon Warrior IV (USA) | differs from 3 | differs from 16, final equal | (d) | frame 15, N1 | full digests equal to frame 14 |
| 1 | Eggerland - Meikyuu no Fukkatsu (Japan) | identical | identical | (a) | — |  |
| 1 | Final Fantasy I, II (Japan) | identical | identical | (a) | — |  |
| 1 | Jumbo Ozaki no Hole in One Professional (Japan) | identical | identical | (a) | — |  |
| 1 | Ninjara Hoi! (Japan) | differs from 35, final equal | differs from 54, final equal | (d) | frame 123, N1 | PC digests equal to frame 122, window from 121 |
| 3 | Mickey Mousecapade (USA) | stack_only | stack_only | (a) | — |  |
| 3 | Sansuu 4 Nen - Keisan Game (Japan) | identical | identical | (a) | — |  |
| 4 | Cosmic Epsilon (Japan) | identical | identical | (a) | — |  |
| 5 | Aoki Ookami to Shiroki Mejika - Genchou Hishi (Japan) | differs from 20, final equal | differs from 26, final equal | (d) | frame 23, N1 | full digests equal to frame 22 |
| 5 | Bandit Kings of Ancient China (USA) | differs from 15 | stack_only | (b, `19/8` only) | — |  |
| 5 | Castlevania III - Dracula's Curse (USA) | differs from 3 | differs from 9 | (d) | frame 13, M2: MMC5 IRQ one instruction later in ratnes | trace from power-on |
| 5 | Castlevania III - Dracula's Curse (World) (Konami Collector's Series) (Unl) | differs from 3 | differs from 9 | (d) | frame 13, M2 | PC digests equal to frame 12, window from 11 |
| 5 | Daikoukai Jidai (Japan) | stack_only | stack_only | (a) | — |  |
| 5 | Empereur, L' (USA) | differs from 54, final equal | stack_only | (b, `19/8` only) | — |  |
| 5 | Gemfire (USA) | differs from 30, final equal | differs from 30, final equal | (d) | frame 19, M1: `$5204` bit 6 | trace from power-on |
| 5 | Gun Sight (Japan) | identical | identical | (a) | — |  |
| 5 | Ishin no Arashi (Japan) | differs from 260, final equal | differs from 244, final equal | (d) | frame 4, N1 | trace from power-on |
| 5 | Just Breed (Japan) | stack_only | stack_only | (a) | — |  |
| 5 | Just Breed (Japan) (English translation) | stack_only | stack_only | (a) | — |  |
| 5 | Laser Invasion (USA) | identical | identical | (a) | — |  |
| 5 | Metal Slader Glory (Japan) | stack_only | stack_only | (a) | — |  |
| 5 | Metal Slader Glory (Japan) (English translation) | stack_only | stack_only | (a) | — |  |
| 5 | Nobunaga no Yabou - Bushou Fuuun Roku (Japan) (Rev 1) | differs from 36, final equal | differs from 36, final equal | (d) | frame 16, N1 | trace from power-on |
| 5 | Nobunaga no Yabou - Sengoku Gunyuuden (Japan) (Rev 1) | differs from 36, final equal | differs from 36, final equal | (d) | frame 8, N1 | full digests equal to frame 7 |
| 5 | Nobunaga's Ambition II (USA) | differs from 46, final equal | differs from 45, final equal | (d) | frame 15, N1 | full digests equal to frame 14 |
| 5 | Romance of the Three Kingdoms II (USA) | stack_only | differs from 54, final equal | (d) | frame 52, N1 | full digests equal to frame 51 |
| 5 | Royal Blood (Japan) | differs from 71, final equal | differs from 40, final equal | (d) | frame 17, M1: `$5204` bit 6 | full digests equal to frame 16 |
| 5 | Sangokushi II (Japan) (Rev 1) | differs from 47, final equal | differs from 40, final equal | (d) | frame 6, N1 | full digests equal to frame 5 |
| 5 | Shin 4 Nin Uchi Mahjong - Yakuman Tengoku (Japan) | differs from 15 | stack_only | (b, `19/8` only) | — |  |
| 5 | SimCity (USA) (Proto) | differs from 1 | differs from 5 | (d) | frame 5, M3: PRG-RAM bank 4 aliases bank 0 in ratnes | window from frame 3; the game's own writes |
| 5 | Suikoden - Tenmei no Chikai (Japan) | differs from 29, final equal | differs from 9, final equal | (d) | frame 3, N1 | trace from power-on |
| 5 | Uchuu Keibitai SDF (Japan) | stack_only | stack_only | (a) | — |  |
| 5 | Uncharted Waters (USA) | stack_only | stack_only | (a) | — |  |
| 9 | Mike Tyson's Punch-Out!! (Japan, USA) (Rev 1) | differs from 5, final equal | differs from 6, final equal | (d) | frame 14, N1 | PC digests equal to frame 13, window from 12 |
| 9 | Punch-Out!! (Japan) (Gold Edition) | differs from 17, final equal | differs from 6, final equal | (d) | frame 120, N1 | PC digests equal to frame 119, window from 118 |
| 9 | Punch-Out!! (USA) | differs from 9, final equal | differs from 5, final equal | (d) | frame 55, N1 | full digests equal to frame 54 |
| 10 | Famicom Wars (Japan) | identical | blip_only | (a) | — |  |
| 10 | Famicom Wars (Japan) (English translation) | identical | blip_only | (a) | — |  |
| 10 | Fire Emblem - Ankoku Ryuu to Hikari no Tsurugi (Japan) | differs from 566 | stack_only | (b, `19/8` only) | — |  |
| 10 | Fire Emblem - Shadow Dragon and the Blade of Light (Japan) (English translation) | differs from 566 | stack_only | (b, `19/8` only) | — |  |
| 10 | Fire Emblem Gaiden (Japan) | identical | identical | (a) | — |  |
| 10 | Fire Emblem Gaiden (Japan) (English translation) | identical | identical | (a) | — |  |
| 78 | Holy Diver (Japan) | identical | identical | (a) | — |  |
| 78 | Uchuusen Cosmo Carrier (Japan) | stack_only | stack_only | (a) | — |  |
| 118 | Armadillo (Japan) | differs from 9 | stack_only | (b, `19/8` only) | — |  |
| 118 | Eric Cantona Football Challenge - Goal! 2 (Europe) | blip_only | identical | (c) | — | region: the plan ran Mesen as NTSC, the header says PAL; as PAL identical at `19/8` |
| 118 | Goal! Two (USA) | differs from 21 | identical | (b, `19/8` only) | — |  |
| 118 | NES Play Action Football (USA) | differs from 3 | differs from 7 | (d) | frame 265, N1 | full digests equal to frame 264 |
| 118 | Pro Sport Hockey (USA) | differs from 221 | differs from 323 | (d) | frame 23, N1 | full digests equal to frame 22 |
| 118 | RPG Jinsei Game (Japan) | stack_only | stack_only | (a) | — |  |
| 118 | Ys III - Wanderers from Ys (Japan) | stack_only | stack_only | (a) | — |  |
| 180 | Crazy Climber (Japan) | differs from 9 | differs from 5 | (a) | — | PC digests equal through frame 600; each differing frame is one counter byte one count ahead in ratnes's later sample |

## 1. Round-2 published sweep summary (historical; superseded by Section 0)

- **Runs completed**: **71** (`64` full published TASVideos runs totaling **2,064,370 frames**
  with zero truncation — `38` `.fm2` and `26` `.bk2` — plus `7` commercial 600-frame lead
  rechecks totaling **4,200 frames**).
- **Zero crashes / zero freezes / zero job errors**: `71 / 71` runs had active RAM changes after
  frame 2 in both `ratnes` and Mesen (`ratnes-fast` on the builder, `3` builder runs total;
  `ratnes` ran at `power-on.alignment=0`, `ram=fill:00`, `input_offset=0`; Mesen ran with
  `--nes.autoConfigureInput=false`, two standard pads, `AllZeros`, fixed alignment, and explicit
  `--timeout=<N>`).
- **Zero new confirmed `ratnes` hardware defects**: the single defect from the earlier sweep
  (**StarTropics / MMC6 RAM protection**) is **confirmed fixed** (`598/600` non-stack equal,
  final frame equal; the 72-byte cartridge PRG-RAM open-bus failure at frame 15 / instruction
  26,474 is gone).
- **BK2 import check (`tools/movie/bk2_to_rnm.py`)**: agreed with `tools/compare/corpus/movies.py`
  with **0 diffs** across all 27 convertible cached `.bk2` movies and all 5 newly fetched
  mapper-11/23/69/71 `.bk2` movies. Two valid NesHawk `.bk2` edge cases discovered during the
  sweep (`#4367` empty `LogKey:`; `#4543` localized Chinese `LogKey:`) were subsequently fixed on
  `main`.
- **Harness fixes**: `tools/compare/mesen_trace.py` and `tools/compare/tracediff/runner.py` now
  pass `--timeout=<N>` to Mesen `--testrunner` (avoiding its 100 s exit-255 default);
  `SUPPORTED_MAPPERS` in `tools/compare/sweep/published.py`, `commercial.py`, and
  `tools/compare/corpus/build_manifests.py` lists all 16 supported mappers (`0, 1, 2, 3, 4, 7,
  11, 13, 21, 22, 23, 25, 34, 66, 69, 71`); `published.py` resolves `hard_cases:<game>` keys and
  `build_manifests.py` refuses cross-region name fallbacks.
- **Harness defect (fixed in sweep 3, Section 0.1)**: Mesen 2.1.1 loaded and kept battery
  saves in its user folder (on macOS it ignores `$HOME`), so the round-2 Mesen runs of
  battery-backed games did not start from empty SaveRAM. Rerun from a new, empty Mesen home, the
  save changed Mesen's own trace in three of the eleven flagged runs (`#1834` *Wizardry III* from
  frame 3, `#4234` frames 2–21 and 143, `#6460` from frame 51); `#3930`, `#4546` and
  *StarTropics* came out byte-for-byte the same, and the other five also carry resets, whose
  handling changed too.

### Corpus accounting

| Corpus slice | Total | Ran (full) | Skipped | Not run (`>62k` / dup) | Notes |
|---|---:|---:|---:|---:|---|
| Cached (`smb` + `extreme` + `hard_cases`) | 92 | 53 | 14 | 25 | Skipped: 9 `SubNESHawk`/`subframe_input` (incl. `#6012`), 2 binary `.fm3` (`#4064`, `#4151`), 2 PAL vs missing PAL ROM (`#2671`, `#6622`), 1 Four Score (`#2197`) |
| Newly supported mappers (`11, 13, 21, 22, 23, 25, 34, 66, 69, 71`) | 21 | 11 | 8 | 2 | Skipped: 5 legacy (`.fcm`/`.bkm`/`.fm3`: `#503`, `#905`, `#1087`, `#2655`, `#3230`), 1 Zapper (`#2189`), 2 wrong-version name matches (`#2193`, `#6038`); not run: `#7463`, `#7475` (2p twins of `#4940`) |
| **Published total** | **113** | **64** | **22** | **27** | Mappers `13, 21, 22, 25` have 0 matching current TASVideos publications; `66` has only Zapper `#2189` |

Not run in this pass (25 cached publications `>62k` frames): `#2867` (62,839), `#4267` (69,421),
`#3124` (78,030), `#3232` (80,383), `#3992` (82,930), `#3747` (83,865), `#2878` (86,113),
`#3289` (88,928), `#4715` (89,471), `#2676` (91,303), `#1895` (91,953), `#2977` (94,369),
`#1939` (104,736), `#4767` (114,912), `#4367` (126,132), `#5187` (136,742), `#1997` (146,666),
`#3254` (163,831), `#3028` (167,092), `#5294` (182,180), `#7172` (194,042), `#4425` (226,022),
`#2835` (232,996), `#2079` (252,276), `#2015` (276,307).

### Counts per mapper and per class (64 published runs)

| Mapper | Runs | `identical` | `stack_only` | `blip_only` | `diverges` | Phase / NMI / `$2002` / DMA | Phase + stale `.sav` | Harness: stale `.sav` | Harness: reset | Unresolved (no split in prefix) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 19 | 8 | 2 | 5 | 4 | 3 | 0 | 0 | 0 | 1 |
| 1 | 10 | 0 | 0 | 0 | 10 | 3 | 4 | 0 | 2 | 1 |
| 2 | 2 | 0 | 0 | 0 | 2 | 1 | 0 | 0 | 0 | 1 |
| 3 | 1 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| 4 | 13 | 0 | 2 | 0 | 11 | 2 | 1 | 1 | 2 | 5 |
| 7 | 8 | 0 | 1 | 0 | 7 | 4 | 0 | 0 | 2 | 1 |
| 11 | 4 | 0 | 0 | 1 | 3 | 3 | 0 | 0 | 0 | 0 |
| 23 | 2 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 |
| 34 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| 69 | 2 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 |
| 71 | 2 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 1 | 1 |
| **Total** | **64** | **8** | **5** | **6** | **45** | **21** | **5** | **1** | **7** | **11** |

*(Also 7 commercial lead rechecks: `2` match [`stack_only`/`blip_only`], `3` phase / NMI /
`$2002`, `1` phase + stale `.sav` [*StarTropics*], `1` unresolved past 60,000-instruction prefix
[*3-D WorldRunner*, previously traced to startup NMI in [compare-leads.md](compare-leads.md)].)*

**`power-on.alignment` probes (`0..3` on `ratnes`)**: 17 non-reset divergences were probed
directly. Seven moved with `alignment` (marked `*` in Section 3); in particular, `#4349`
(*Marble Madness*) flips from `diverges@15` (`al=0,1`) to **`stack_only` (`20/20`)** at `al=2,3`,
and `#2601` (*Mega Man*) flips from `blip@1595` (`al=0`) to **`stack_only` (`1600/1600`)** at
`al=1,2,3`.

## 2. Super Mario Bros. endings (15 full runs) and `#1962`/`#3728` World 3-1 lag analysis

- **8 / 15 `identical`** (`#1330`, `#1332`, `#1715`, `#4444`, `#6313`, `#6555`, `#6785`, `#6972`):
  all 6 runs that reach the World 8-4 ending do so on the exact same frame in both emulators;
  `#6313` and `#6785` stop identically in World 8-4 (movie ends before the ending sequence).
- **5 / 15 `blip_only`** (`#1331`, `#1349`, `#3648`, `#3665`, `#4313`): every non-stack blip
  across all 5 runs (12 single-frame, single-byte blips in 340,770 frames) is a sample-point race
  (`scanline 241 dot 0` vs `dot 1`) on one OAM-buffer byte. All 5 reach the World 8-4 ending on
  the exact same frame as Mesen.
- **2 / 15 `diverges`** (`#1962`, `#3728`, warpless): bit-for-bit identical (including stack)
  between `ratnes` (`al=0`) and Mesen baseline through World 3-1 (`f = 17,427` and `17,406`),
  where a single lag frame flips in opposite directions (`ratnes` lags in `#1962`; Mesen lags in
  `#3728`). That comparison is at `ratnes`'s default clock phase. Both runs end in `ratnes` at
  `power-on.get-first 0`, `power-on.dot-offset 2` (item 2 below).

Below, what `ratnes`, NESdev, and TASVideos establish on their own is separated from Mesen 2.1.1
probe leads.

### What `ratnes`, NESdev, and TASVideos establish

1. **`ratnes` power-on sweep on `cf0d25e` (after the `630bb33` pre-render dot-1 warm-up fix)**:
   replaying `#1962` (`67,203` frames) and `#3728` (`67,116` frames) across all four exposed
   `power-on.alignment` values (`0..3`, default `ram=fill:00` and `palette=zero`) yields **0 / 8**
   completions — and **every lag count, CPU cycle count, master clock count, and final state is
   bit-for-bit identical to `192cb6f`** (before `630bb33`), because the game polls `$2002` through
   two VBlanks before writing `$2000`/`$2001`/`$2005`/`$2006`, well past pre-render dot 1 of
   frame 0. These are the `get-first 0`, `dot-offset 0` rows of item 2, which sweeps the clock
   phases added since:

| Pub | `alignment` | Frames | Lag | CPU cycles (`cf0d25e`) | Changed vs `192cb6f`? | Reaches World 8-4 ending? |
|---:|---:|---:|---:|---:|---|---|
| `#1962` | `0`, `1` | 67,203 | 60 | 2,001,336,713 | no (exact match) | no (lags at World 3-1) |
| `#1962` | `2`, `3` | 67,203 | 86 | 2,001,336,751 | no (exact match) | no (startup VBL suppressed) |
| `#3728` | `0`, `1` | 67,116 | 69 | 1,998,745,843 | no (exact match) | no (passes 3-1; lags at World 4-3) |
| `#3728` | `2`, `3` | 67,116 | 68 | 1,998,745,806 | no (exact match) | no (startup VBL suppressed) |

   Earlier runs on `192cb6f` also tested `ram=stripes` (`al=0..3`), `ram=fill:ff` (`al=0`), and
   `palette=blargg-nes` (`al=0`) — all 12 additional runs produced identical cycle/lag counts and
   likewise did not finish (`0 / 20`). At `al=2, 3`, `ratnes` places the startup `$2002` poll on
   `(241, 1)` (`CYC: 27,391`), suppressing the first VBlank flag and shifting startup by a frame.

2. **`ratnes` clock-phase sweep (after `power-on.get-first` and `power-on.dot-offset` were
   added; [nondeterminism.md](nondeterminism.md))**: both runs replayed at every `alignment`
   (`0..3`), `get-first` (`0, 1`) and `dot-offset` (`0..2`), with `ram=fill:00` and
   `palette=zero`. "Ends" means the run reaches the World 8-4 victory sequence before its last
   frame; the frame given is the first frame at whose end the game is in that sequence in World 8
   (`ratnes run --split`). Lag is the lag-frame count over the whole movie. The last column names
   the Mesen 2.1.1 probe orbit (table below) that corresponds to the row's `get-first` and
   `dot-offset`; at `alignment 0` and `1` each row's finish or failure of both runs is that
   orbit's in Mesen (ending frames were not compared).

| `alignment` | `get-first` | `dot-offset` | `#1962` lag | `#1962` ends | `#3728` lag | `#3728` ends | Mesen orbit |
|---:|---:|---:|---:|---|---:|---|---|
| 0 | 0 | 0 | 60 | no | 69 | no | (1, B) |
| 0 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 0 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 0 | 1 | 0 | 55 | yes, frame 67,201 | 77 | no | (1, A) |
| 0 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 0 | 1 | 2 | 60 | no | 77 | no | (0, A) |
| 1 | 0 | 0 | 60 | no | 69 | no | (1, B) |
| 1 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 1 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 1 | 1 | 0 | 55 | yes, frame 67,201 | 77 | no | (1, A) |
| 1 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 1 | 1 | 2 | 60 | no | 77 | no | (0, A) |
| 2 | 0 | 0 | 86 | no | 68 | no | (1, B) |
| 2 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 2 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 2 | 1 | 0 | 86 | no | 68 | no | (1, A) |
| 2 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 2 | 1 | 2 | 60 | no | 77 | no | (0, A) |
| 3 | 0 | 0 | 86 | no | 68 | no | (1, B) |
| 3 | 0 | 1 | 60 | no | 52 | yes, frame 67,114 | (2, B) |
| 3 | 0 | 2 | 55 | yes, frame 67,201 | 52 | yes, frame 67,114 | (0, B) |
| 3 | 1 | 0 | 86 | no | 68 | no | (1, A) |
| 3 | 1 | 1 | 60 | no | 77 | no | (2, A) |
| 3 | 1 | 2 | 60 | no | 77 | no | (0, A) |

   - **Both runs end at `get-first 0`, `dot-offset 2`, at every `alignment` `0..3`**: `#1962`
     on frame `67,201` of `67,203` and `#3728` on frame `67,114` of `67,116`. `#1962` also ends at
     `get-first 1`, `dot-offset 0` (alignments `0` and `1`), and `#3728` at `get-first 0`,
     `dot-offset 1` (every alignment). Every other setting fails.
   - **The defaults change nothing**: `alignment 0`, `get-first 0`, `dot-offset 0` reproduces item
     1's lag and CPU cycle counts exactly (`60` / `2,001,336,713` and `69` / `1,998,745,843`).
     `ratnes`'s default stays at that phase: the sweep shows which phases finish, not which phase
     a console starts in.
   - **The evidence is the console verification**: each run finished on a real console (item 4),
     so some console phase finishes each run. That a single `ratnes` phase finishes both, and that
     it is this one, is shown only by this sweep; no hardware test pins it.
   - **Alignment is a parameter in its own right**: in every row measured, `alignment 1` gives the
     same lag and outcome as `alignment 0`, and `alignment 3` the same as `alignment 2` (the CPU
     cycle totals of `alignment 0` and `1` differ by one cycle in a few rows). At the dot level
     `alignment 2` moves the CPU one dot against the PPU: `#1715`'s near-vblank `$2002` read
     at `alignment 2` with `dot-offset 1` and `2` lands on the same dots as at `alignment 0` with
     `dot-offset 0` and `1` (table below). The movie outcomes do not follow that one-dot shift:
     `#1962` ends at `alignment 2`, `dot-offset 2` but not at `alignment 0`, `dot-offset 1`. At
     `alignment 2` or `3` with `dot-offset 0`, both runs suppress the first vblank flag at startup
     (item 1) and fail; `#1715` fails there too (`10` lag frames, cause not traced).
   - **`#1715` (warps, `17,867` frames)** ends at every setting except `alignment 2` or `3` with
     `dot-offset 0`, always with `23` lag frames (ending split on frame `17,865` of `17,867` where it
     was run). Its one `$2002` read near the vblank-set dot moves with the phase. The vblank
     flag is set at `(241, 1)`; a read one or two dots later
     returns the flag, clears it and suppresses that frame's NMI in `ratnes`, and a read three
     dots later suppresses nothing:

| `alignment` | `get-first` | `dot-offset` | `#1715` lag | ends | near-vblank `$2002` read | NMI suppressed |
|---:|---:|---:|---:|---|---|---:|
| 0 | 0 | 0 | 23 | yes | `(241, 2)` | 1 |
| 0 | 0 | 1 | 23 | yes | `(241, 3)` | 1 |
| 0 | 0 | 2 | 23 | yes | `(241, 4)` | 0 |
| 0 | 1 | 0 | 23 | yes | `(241, 2)` | 1 |
| 0 | 1 | 1 | 23 | yes | `(241, 3)` | 1 |
| 0 | 1 | 2 | 23 | yes | `(241, 4)` | 0 |
| 1 | 0 | 0 | 23 | yes | `(241, 2)` | 1 |
| 1 | 0 | 1 | 23 | yes | `(241, 3)` | 1 |
| 1 | 0 | 2 | 23 | yes | `(241, 4)` | 0 |
| 1 | 1 | 0 | 23 | yes | `(241, 2)` | 1 |
| 1 | 1 | 1 | 23 | yes | `(241, 3)` | 1 |
| 1 | 1 | 2 | 23 | yes | `(241, 4)` | 0 |
| 2 | 0 | 0 | 10 | no | — | — |
| 2 | 0 | 1 | 23 | yes | `(241, 2)` | 1 |
| 2 | 0 | 2 | 23 | yes | `(241, 3)` | 1 |
| 2 | 1 | 0 | 10 | no | — | — |
| 2 | 1 | 1 | 23 | yes | `(241, 2)` | 1 |
| 2 | 1 | 2 | 23 | yes | `(241, 3)` | 1 |
| 3 | 0 | 0 | 10 | no | — | — |
| 3 | 0 | 1 | 23 | yes | `(241, 2)` | 1 |
| 3 | 0 | 2 | 23 | yes | `(241, 3)` | 1 |
| 3 | 1 | 0 | 10 | no | — | — |
| 3 | 1 | 1 | 23 | yes | `(241, 2)` | 1 |
| 3 | 1 | 2 | 23 | yes | `(241, 3)` | 1 |

3. **Power-on phase parameters (previously unexposed; NESdev rules)**:
   - **GET/PUT parity**: `Apu::power_on` (`crates/apu/src/lib.rt`) starts with
     `odd_cycle = false`, and until this change nothing else was possible. Per
     [NESdev DMA](https://www.nesdev.org/wiki/DMA), *"At power-on, whether the first CPU cycle is
     get or put is random"*; that parity decides whether an OAM DMA write (`$4014`) stalls for
     `513` or `514` CPU cycles (`3` PPU dots difference). It is now `PowerOn::get_first`.
   - **Whole-dot CPU-PPU clock phase**: `Clock::power_on` (`crates/nes/src/clock.rt`)
     reduces `alignment` mod 4 (`ppu_div = 4`), a phase within one dot, and `PowerOn` exposed no
     `0..2` whole-dot CPU-PPU startup offset. It is now `PowerOn::dot_offset`
     ([nondeterminism.md](nondeterminism.md)). Per
     [PPU frame timing](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_clock_alignment) and
     [PPU power up state](https://www.nesdev.org/wiki/PPU_power_up_state), CPU-PPU clock alignment
     is random at power-on/reset; because every NTSC CPU cycle is 3 PPU dots and every even+odd
     rendering frame pair is `178,683 = 59,561 × 3` dots (`0 mod 3`), the `(dot mod 3)` phase
     remains fixed across rendering frames, partitioning steady-state execution into **6
     `(dot mod 3, GET/PUT parity)` classes**.
   - Neither NESdev nor existing hardware test ROMs fix a single cold-power-on `(dot mod 3,
     GET/PUT)` pair; a hardware test ROM measuring `(OAM DMA parity, sprite-0 hit dot mod 3,
     $2002 VBL-suppression dot)` across power cycles and NES-001 resets is required to pin which
     of the 6 classes real front-loading consoles reach.

4. **What the TASVideos `Verified` flag asserts on `#1962` and `#3728`**:
   - TASVideos defines the `Verified` flag (`https://tasvideos.org/Movies`,
     `https://tasvideos.org/ConsoleVerification`, `https://tasvideos.org/Glossary`) simply as
     *"Console-verified TASes - movies played back on a real console"* — *"(Specifically, if it
     finishes without desyncing then it's considered verified.)"* Its requirements page
     (`https://tasvideos.org/ConsoleVerification/Recording`) is an unfinished `TODO` stub and
     codifies no rule on cold power-on vs hardware reset, console revision, or single-attempt
     determinism.
   - Both publications' actual verification records confirm that multiple attempts and non-cold
     starts are permitted:
     - `#1962` (`https://tasvideos.org/1962M`): the original 2015 verification (Forum Topic 12324,
       post `#399151`) synced on **1 of 3 attempts** (*"the second time I ran the movie it desynced
       on 2-1, and the third time it desynced 3-3"*), and the 2021 re-recording (YouTube
       `ZM8g0Ezq6yk`) explicitly started from **the console's reset pin** rather than cold power-on.
     - `#3728` (`https://tasvideos.org/3728M`): the 2018 verification (Forum Topic 20204, post
       `#470231`, YouTube `nj16Dt5hAvQ`) was played back on a **Super Mario Bros. + Duck Hunt
       multicart** (booting through a selection menu before starting the game).
   - Therefore, `Verified` on `#1962` and `#3728` means **some** real-hardware startup or reset
     alignment finishes each run — not that both necessarily share one fixed cold-power-on state,
     and not that every power-on of an unmodified NES-001 finishes either run.

### Mesen 2.1.1 probe leads (another emulator pins nothing)

The findings below rest on `tracediff` and state-edit probes in Mesen 2.1.1; treat them as leads
for the hardware test above, not as hardware truth.

- **Exact parity match on World 3-1**: flipping only Mesen's initial GET/PUT parity
  (`cpu.cycleCount = 8` instead of `7`) matches `ratnes` (`al=0`) on **all `56,782 / 56,782`
  traced World 3-1 instructions** in `#1962` (`f = 17,424..17,430`) and **all `56,254 / 56,254`**
  in `#3728` (`f = 17,403..17,409`) modulo a pure reporting offset (`cyc -1`, `dots -2`), and
  reproduces `ratnes`'s full-run cycle counts and final state. Additionally aligning the reset dot
  (`ppu.cycle = 19, cpu.cycleCount = 8`) matches all `46,566 / 46,566` startup instructions
  (`f = 0..5`). This indicates no NMI, `$2002` suppression, sprite-0 hit, OAM DMA, or controller
  strobe discrepancy between `ratnes` and Mesen on these frames once initial phase is matched.
- **First bus split and lag-flip mechanism**: with reset dots aligned, the streams first diverge
  at instruction `36,621` (frame 4) on the game's per-frame OAM DMA write (`$4014`), where
  opposite GET/PUT parity gives a `513`- against a `514`-cycle DMA (`3` PPU dots earlier in
  `ratnes` than in Mesen baseline). On World 3-1:
  - In `#1962`, being `3` dots earlier makes the sprite-0 poll (`$2002`) miss sprite 0 hit
    (`scanline 30, dot 91`) by 2 dots, forcing an extra 27-dot poll iteration that pushes the
    end-of-NMI `$2002` read past `(241, 1)` (clearing VBL and dropping NMI → lag frame).
  - In `#3728`, Mesen baseline's `3` dots later puts the end-of-NMI `$2002` read directly on
    `(241, 0)` (the 1-dot VBL-suppression edge, dropping NMI → lag frame), while `ratnes` clears
    World 3-1 and later misses the sprite-0 poll edge by 1 dot in World 4-3 (`f = 28,155`).
- **6-orbit probe table (Mesen 2.1.1 lead only)**: sweeping all six `(dot mod 3, GET/PUT parity)`
  classes via one-shot reset-entry state edits in Mesen 2.1.1 produces:

| Orbit (`dot mod 3`, GET/PUT parity) | Mesen 2.1.1 probe | `#1962` (67,203f) | `#3728` (67,116f) |
|---|---|---|---|
| `(0, A)` | `ppu.cycle=21, cpu.cycleCount=7` | fails | fails |
| `(0, B)` | `ppu.cycle=21, cpu.cycleCount=8` | finishes | finishes |
| `(1, A)` | default `25/7` (`19/7`) | finishes | fails (World 3-1 lag) |
| `(1, B)` | `25/8` (`19/8`; matches `ratnes al=0,1`) | fails (World 3-1 lag) | fails (World 4-3 lag) |
| `(2, A)` | `ppu.cycle=20, cpu.cycleCount=7` | fails | fails |
| `(2, B)` | `ppu.cycle=20, cpu.cycleCount=8` | fails | finishes |

- **Agreement with the `ratnes` phase sweep (item 2)**: at `alignment 0`, `ratnes`'s six
  `(get-first, dot-offset)` settings reproduce all 12 cells of this table, with `get-first 0` as
  `B`, `get-first 1` as `A`, and `dot-offset d` as Mesen's `dot mod 3` class `(d + 1) mod 3`.
  Two emulators agreeing is a lead, not a pin: the evidence that some phase finishes both runs is
  the console verification in item 4.

## 3. Full per-run results (published sweep vs Mesen 2.1.1)

Asterisk (`*`) marks runs where changing `ratnes`'s `power-on.alignment` (`0..3`) altered the
first differing frame or match count.

### Published TASVideos runs (64)

| Pub | Game | M | Fmt | Frames | Verdict | Equal (ns) | 1st ns | Fin | First diff (`tracediff`) | Class |
|---:|---|---:|---|---:|---|---:|---:|---|---|---|
| `#4850` | Balloon Fight | 0 | `.bk2` | 8,794 | `stack_only` | 8,793/8,794 | 8088 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#2313` | Spelunker | 0 | `.fm2` | 16,140 | `stack_only` | 16,140/16,140 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1715` | Super Mario Bros. (warps) | 0 | `.fm2` | 17,867 | `identical` | 17,867/17,867 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1330` | Super Mario Bros. (warps) | 0 | `.fm2` | 17,868 | `identical` | 17,868/17,868 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6785` | Super Mario Bros. (minimum presses) | 0 | `.fm2` | 20,894 | `identical` | 20,894/20,894 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6313` | Super Mario Bros. (minimum presses) | 0 | `.fm2` | 20,916 | `identical` | 20,916/20,916 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6972` | Super Mario Bros. (warps, walkathon) | 0 | `.fm2` | 24,428 | `identical` | 24,428/24,428 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1332` | Super Mario Bros. (warps, walkathon) | 0 | `.fm2` | 24,471 | `identical` | 24,471/24,471 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#2732` | Mario Bros. | 0 | `.fm2` | 25,660 | `diverges` | 323/25,660 | 6 | no | — | Unresolved (no split in prefix) |
| `#6017` | Mario Bros. | 0 | `.fm2` | 27,632 | `diverges` | 966/27,632 | 6 | no | `interrupt` @ `26316` | Power-on phase / NMI / `$2002` |
| `#4444` | Super Mario Bros. (minimum A presses) | 0 | `.fm2` | 37,524 | `identical` | 37,524/37,524 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6555` | Super Mario Bros. (maximum score) | 0 | `.fm2` | 65,123 | `identical` | 65,123/65,123 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#3728` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,116 | `diverges` | 17,407/67,116 | 17407 | no | `timing_drift` @ `36621` (`$4014` DMA) / W3-1 `$2002` | Power-on GET/PUT & dot phase (see §2) |
| `#3665` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,157 | `blip_only` | 67,155/67,157 | 24339 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1962` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,203 | `diverges` | 17,428/67,203 | 17428 | no | `timing_drift` @ `36621` (`$4014` DMA) / W3-1 S0H | Power-on GET/PUT & dot phase (see §2) |
| `#1349` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,412 | `blip_only` | 67,410/67,412 | 32850 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1331` | Super Mario Bros. (warpless) | 0 | `.fm2` | 67,579 | `blip_only` | 67,575/67,579 | 17216 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#4313` | Super Mario Bros. (all items) | 0 | `.fm2` | 71,437 | `blip_only` | 71,434/71,437 | 18096 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#3648` | Super Mario Bros. (all items) | 0 | `.fm2` | 71,519 | `blip_only` | 71,518/71,519 | 51498 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#4890` | Spot: The Video Game | 1 | `.bk2` | 1,547 | `diverges` | 11/1,547 | 7 | no | `bus_read` @ `50377` | Power-on phase / NMI / `$2002` |
| `#4546` | Hokuto no Ken 3: Shinseiki Souzou: Seiken Retsuden | 1 | `.bk2` | 4,523 | `diverges` | 4,517/4,523 | 6 | yes | `timing_drift` @ `7834` | Phase + stale `.sav` * |
| `#4468` | Final Fantasy | 1 | `.bk2` | 5,798 | `diverges` | 2/5,798 | 2 | no | — | Harness: soft-reset timing |
| `#1915` | Indiana Jones and the Last Crusade (Taito) | 1 | `.fm2` | 10,670 | `diverges` | 47/10,670 | 43 | no | `interrupt` @ `42537` | Power-on phase / NMI / `$2002` * |
| `#3135` | Cosmo Police: Galivan | 1 | `.fm2` | 11,031 | `diverges` | 214/11,031 | 6 | no | `timing_drift` @ `27985` | Phase + stale `.sav` |
| `#4521` | Final Fantasy II | 1 | `.fm2` | 16,759 | `diverges` | 4/16,759 | 4 | no | — | Harness: soft-reset timing |
| `#4234` | Zelda II: The Adventure of Link | 1 | `.bk2` | 19,946 | `diverges` | 19,879/19,946 | 2 | yes | — | Phase + stale `.sav` |
| `#6782` | Demon Sword | 1 | `.bk2` | 22,069 | `diverges` | 86/22,069 | 40 | no | — | Unresolved (no split in prefix) |
| `#6460` | Hokuto no Ken 4: Shichisei Haken Den — Hokuto Shinken no Kanata e | 1 | `.bk2` | 26,114 | `diverges` | 632/26,114 | 11 | no | `bus_read` @ `9126` | Phase + stale `.sav` |
| `#4543` | Teenage Mutant Ninja Turtles | 1 | `.bk2` | 56,264 | `diverges` | 292/56,264 | 2 | no | `bus_read` @ `16338` | Power-on phase / NMI / `$2002` |
| `#2601` | Mega Man | 2 | `.fm2` | 1,929 | `diverges` | 1,923/1,929 | 1595 | yes | prefix ok (30,000) | Unresolved (no split in prefix) * |
| `#3944` | Indiana Jones and the Last Crusade (UBI Soft) | 2 | `.bk2` | 29,432 | `diverges` | 1,159/29,432 | 8 | no | `interrupt` @ `35514` | Power-on phase / NMI / `$2002` |
| `#3282` | Cybernoid: The Fighting Machine | 3 | `.bk2` | 16,729 | `diverges` | 39/16,729 | 39 | no | `bus_read` @ `24753` | Power-on phase / NMI / `$2002` * |
| `#1834` | Wizardry III: Legacy of Llylgamyn | 4 | `.fm2` | 772 | `diverges` | 3/772 | 3 | no | `bus_read` @ `26835` | Harness: stale `.sav` |
| `#6389` | Kirby's Adventure | 4 | `.bk2` | 2,044 | `diverges` | 3/2,044 | 3 | no | — | Harness: soft-reset timing |
| `#3421` | Adventures of Lolo 2 | 4 | `.bk2` | 7,212 | `diverges` | 7,201/7,212 | 636 | yes | `bus_read` @ `16335` | Power-on phase / NMI / `$2002` * |
| `#4211` | Rollerblade Racer | 4 | `.bk2` | 15,308 | `stack_only` | 15,308/15,308 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| `#3930` | Shadowgate | 4 | `.bk2` | 15,451 | `diverges` | 1,557/15,451 | 430 | no | — | Phase + stale `.sav` |
| `#4344` | River City Ransom | 4 | `.fm2` | 18,897 | `diverges` | 18,388/18,897 | 466 | yes | — | Unresolved (no split in prefix) |
| `#4523` | Final Fantasy III | 4 | `.fm2` | 21,315 | `diverges` | 4/21,315 | 4 | no | — | Harness: soft-reset timing |
| `#2539` | River City Ransom | 4 | `.fm2` | 21,440 | `diverges` | 481/21,440 | 481 | no | — | Unresolved (no split in prefix) |
| `#3050` | Super Mario Bros. 3 | 4 | `.fm2` | 29,822 | `diverges` | 11,598/29,822 | 3302 | no | — | Unresolved (no split in prefix) |
| `#4612` | Low G Man: The Low Gravity Man | 4 | `.bk2` | 36,649 | `diverges` | 392/36,649 | 2 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` |
| `#3922` | Super Mario Bros. 3 | 4 | `.fm2` | 37,521 | `diverges` | 37,504/37,521 | 4409 | yes | — | Unresolved (no split in prefix) |
| `#7246` | The Young Indiana Jones Chronicles | 4 | `.bk2` | 38,455 | `stack_only` | 38,449/38,455 | 8318 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#6892` | Super Mario Bros. 3 | 4 | `.fm2` | 45,802 | `diverges` | 45,753/45,802 | 1665 | yes | — | Unresolved (no split in prefix) |
| `#7461` | Solar Jetman: Hunt for the Golden Warpship | 7 | `.fm2` | 3,325 | `diverges` | 4/3,325 | 4 | no | — | Harness: soft-reset timing |
| `#3528` | Battletoads | 7 | `.bk2` | 3,345 | `diverges` | 15/3,345 | 15 | no | `timing_drift` @ `16351` | Power-on phase / NMI / `$2002` |
| `#4349` | Marble Madness | 7 | `.fm2` | 9,739 | `diverges` | 15/9,739 | 15 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` * |
| `#7467` | Solar Jetman: Hunt for the Golden Warpship | 7 | `.fm2` | 10,686 | `diverges` | 4/10,686 | 4 | no | — | Harness: soft-reset timing |
| `#4839` | Ironsword: Wizards & Warriors II | 7 | `.bk2` | 25,786 | `stack_only` | 25,785/25,786 | 7976 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#4610` | Time Lord | 7 | `.bk2` | 35,273 | `diverges` | 1,035/35,273 | 3 | no | `timing_drift` @ `16348` | Power-on phase / NMI / `$2002` |
| `#4271` | Battletoads | 7 | `.bk2` | 38,500 | `diverges` | 15/38,500 | 15 | no | — | Unresolved (no split in prefix) |
| `#3347` | Cobra Triangle | 7 | `.bk2` | 60,323 | `diverges` | 56,530/60,323 | 11 | yes | `timing_drift` @ `16352` | Power-on phase / NMI / `$2002` |
| `#3212` | Bible Buffet | 11 | `.bk2` | 12,818 | `diverges` | 3/12,818 | 3 | no | `bus_read` @ `24778` | Power-on phase / NMI / `$2002` |
| `#2717` | Silent Assault | 11 | `.fm2` | 19,646 | `diverges` | 98/19,646 | 9 | no | `timing_drift` @ `37800` | Power-on phase / NMI / `$2002` |
| `#4512` | Wally Bear and the NO! Gang | 11 | `.bk2` | 22,935 | `diverges` | 22,834/22,935 | 382 | yes | `bus_read` @ `18268` | Power-on phase / NMI / `$2002` |
| `#3080` | The Adventures of Captain Comic | 11 | `.fm2` | 27,061 | `blip_only` | 27,060/27,061 | 13441 | yes | — | Match (`identical`/`stack`/`blip`) |
| `#1337` | Kid Dracula | 23 | `.fm2` | 71,464 | `diverges` | 28/71,464 | 5 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` |
| `#4940` | Konami Wai Wai World | 23 | `.bk2` | 109,218 | `diverges` | 204/109,218 | 12 | no | `interrupt` @ `23825` | Power-on phase / NMI / `$2002` |
| `#3896` | Lizard | 34 | `.fm2` | 65,145 | `diverges` | 65,111/65,145 | 1134 | yes | prefix ok (50,000) | Unresolved (no split in prefix) |
| `#7070` | Gimmick! | 69 | `.bk2` | 14,263 | `diverges` | 3,210/14,263 | 110 | no | `bus_read` @ `16336` | Power-on phase / NMI / `$2002` |
| `#1546` | Gimmick! | 69 | `.fm2` | 27,912 | `diverges` | 2,340/27,912 | 10 | no | `bus_read` @ `16336` | Power-on phase / NMI / `$2002` |
| `#6341` | Micro Machines | 71 | `.bk2` | 103,107 | `diverges` | 25,174/103,107 | 6 | no | prefix ok (50,000) | Unresolved (no split in prefix) |
| `#1719` | Linus Spacehead's Cosmic Crusade | 71 | `.fm2` | 103,585 | `diverges` | 19/103,585 | 19 | no | prefix ok (50,000) | Harness: soft-reset timing |

*(Twin notes: `#2732` *Mario Bros.* shares the exact `fd=6` split of `#6017` [`interrupt` @
`26,316`]; `#4271` *Battletoads* shares the exact `fd=15` split of `#3528` [`timing_drift` @
`16,351`].)*

### Commercial lead rechecks (7, 600 frames each)

| Game | M | Frames | Verdict | Equal (ns) | 1st ns | Fin | First diff (`tracediff`) | Class |
|---|---:|---:|---|---:|---:|---|---|---|
| 720 Degrees (USA) | 1 | 600 | `diverges` | 288/600 | 8 | no | `timing_drift` @ `52296` | Power-on phase / NMI / `$2002` * |
| 3-D WorldRunner (USA) | 2 | 600 | `diverges` | 309/600 | 17 | no | prefix ok (60,000) | Unresolved (no split in prefix) |
| DuckTales (USA) | 2 | 600 | `diverges` | 4/600 | 4 | no | `bus_read` @ `7827` | Power-on phase / NMI / `$2002` |
| Arkanoid (USA) | 3 | 600 | `stack_only` | 600/600 | — | yes | — | Match (`identical`/`stack`/`blip`) |
| Mega Man 3 (USA) | 4 | 600 | `diverges` | 167/600 | 6 | no | `interrupt` @ `53495` | Power-on phase / NMI / `$2002` |
| StarTropics (USA) | 4 | 600 | `diverges` | 598/600 | 5 | yes | `interrupt` @ `25351` | Phase + stale `.sav` |
| A Nightmare on Elm Street (USA) | 7 | 600 | `blip_only` | 599/600 | 518 | yes | — | Match (`identical`/`stack`/`blip`) |

## 4. All-games boot sweep (round 2: 1,702 ROMs across 16 supported mappers; historical, superseded by Section 0.11)

> Counts only — no commercial game names, filenames, hashes, or internals appear in this
> section. Private per-game JSONL results live under `~/.cache/ratnes/work/sweep2/`.

Using `tools/compare/sweep/boot_sweep.py` and `tools/compare/sweep/builder_boot.py`
(`ratnes-fast` built on current `main`, `max_workers=2`, 3 builder runs), every ROM in
`index.tsv` on all 16 supported mappers (`0, 1, 2, 3, 4, 7, 11, 13, 21, 22, 23, 25, 34,
66, 69, 71`) was run for **600 frames** (300 idle then Start held 1 frame every 60 frames)
with the same startup refusal, signal/crash, hang/timeout (`60 s` per ROM), pipe-error,
and `ram_changes_after_frame2` checks as round 1. All `10` ROMs whose internal RAM did not
change after frame 2 were then triaged locally against Mesen 2.1.1 (exact SHA-1 check on
frames 2 and 599): `6` were genuinely static in both emulators, and `4` were stuck in
`ratnes` only.

| Mapper | Board | Total | Booted | Active RAM | Static (both) | Stuck (ratnes) | Refused | Crash | Timeout | Error |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | NROM | 182 | 178 | 178 | 2 | 1 | 1 | 0 | 0 | 0 |
| 1 | MMC1 | 536 | 532 | 532 | 2 | 2 | 0 | 0 | 0 | 0 |
| 2 | UxROM | 211 | 211 | 211 | 0 | 0 | 0 | 0 | 0 | 0 |
| 3 | CNROM | 146 | 144 | 144 | 1 | 1 | 0 | 0 | 0 | 0 |
| 4 | MMC3/6 | 471 | 470 | 470 | 1 | 0 | 0 | 0 | 0 | 0 |
| 7 | AxROM | 37 | 37 | 37 | 0 | 0 | 0 | 0 | 0 | 0 |
| 11 | Color Dreams | 36 | 36 | 36 | 0 | 0 | 0 | 0 | 0 | 0 |
| 13 | CPROM | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| 21 | VRC4a/c | 4 | 4 | 4 | 0 | 0 | 0 | 0 | 0 | 0 |
| 22 | VRC2a | 3 | 3 | 3 | 0 | 0 | 0 | 0 | 0 | 0 |
| 23 | VRC2b/4e/f | 13 | 13 | 13 | 0 | 0 | 0 | 0 | 0 | 0 |
| 25 | VRC2c/4b/d | 7 | 7 | 7 | 0 | 0 | 0 | 0 | 0 | 0 |
| 34 | BNROM/NINA-001 | 6 | 6 | 6 | 0 | 0 | 0 | 0 | 0 | 0 |
| 66 | GxROM | 15 | 15 | 15 | 0 | 0 | 0 | 0 | 0 | 0 |
| 69 | FME-7 | 11 | 11 | 11 | 0 | 0 | 0 | 0 | 0 | 0 |
| 71 | Camerica | 23 | 23 | 23 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Total** | | **1,702** | **1,691** | **1,691** | **6** | **4** | **1** | **0** | **0** | **0** |

Summary: **1,701 / 1,702** exited cleanly after 600 frames (`0` crashes / `SIGILL`, `0`
timeouts, `0` pipe errors), **1,697 / 1,702** booted cleanly (`1,691` active + `6`
static-in-both matching Mesen 2.1.1 frame-2 and frame-599 RAM), and **119 / 119** ROMs on
the 10 newly supported mappers (`11, 13, 21, 22, 23, 25, 34, 66, 69, 71`) booted with
changing RAM and `0` errors.

*(Booted column shows active RAM; adding the 6 static-in-both ROMs gives **1,697 / 1,702**
non-stuck, non-refused ROMs.)*

### Round 2 findings (no emulator code changed in this lane)

1. **iNES 1.0 8 KiB PRG ROM refused (`1` ROM, mapper `0`)**
   - Component: `crates/cart/src/ines.rt` (`parse`, `RomError::NoPrg`) and `src/pipe.rt`
     (`init_session`).
   - Mechanism: iNES 1.0 header byte 4 counts PRG ROM in 16 KiB units, so an 8 KiB PRG
     ROM encodes byte 4 as `0` (per <https://www.nesdev.org/wiki/INES>, NES 2.0
     exponent-multiplier notation is required for PRG sizes under 16 KiB). `cart::parse`
     rejects `prg_len == 0` with `RomError::NoPrg`, and `ratnes pipe` prints
     `ratnes: not a ROM image that ratnes can read` and exits `1`.
   - Synthetic reproduction: 16-byte iNES 1.0 header `NES\x1a\x00\x01\x00\x00` followed
     by 8 zero bytes, 8,192 bytes of `$EA`, and 8,192 zero bytes (16,400 bytes total).

2. **PPU `warming_up` cleared at `finish_frame` instead of pre-render dot 1 (`2` ROMs: `1` mapper `0`, `1` mapper `3`)**
   - Component: `crates/ppu/src/timing.rt` (`finish_frame`, already marked `UNPINNED`).
   - Mechanism: per <https://www.nesdev.org/wiki/PPU_power_up_state>, the internal reset
     signal clears at the end of VBlank (pre-render scanline dot 1). `ratnes` clears
     `ppu.warming_up` at `finish_frame` (end of the pre-render line), so writes to
     `$2000`/`$2001`/`$2005`/`$2006` during pre-render dots `1..340` are ignored. Both
     affected ROMs write `$2000` (enabling NMI) during the pre-render scanline after dot 1
     and then spin waiting for NMI to set a zero-page flag, deadlocking permanently.
   - Synthetic reproduction: mapper 0, 16 KiB PRG (`tests/harness.py: ines(prg, mapper=0)`):
     poll `$2002` bit 7 until the first VBlank, delay ~2,350 CPU cycles to land on the
     pre-render scanline after dot 1, write `$80` to `$2000`, and spin until the NMI
     handler increments `$00`. Mesen advances `$00` every frame (`[0, 0, 1, 2, 3, 4]`);
     `ratnes` ignores the `$2000` write while `warming_up` is still `true`.

3. **512 KiB MMC1 (SUROM) missing PRG A18 banking (`2` stuck ROMs, mapper `1`; `3` other 512 KiB mapper-`1` ROMs also diverged when checked against Mesen)**
   - Component: `crates/cart/src/board/mmc1.rt` (`Mmc1::cpu_read`).
   - Mechanism: per <https://www.nesdev.org/wiki/MMC1#SUROM>, on 512 KiB MMC1 cartridges
     bit 4 of the CHR bank register (`$A000-$BFFF`, and `$C000-$DFFF` in 4 KiB CHR mode)
     selects the upper or lower 256 KiB PRG-ROM half for both the switchable and fixed
     16 KiB banks. `Mmc1::cpu_read` masks `prg_bank` to 4 bits and never applies PRG A18,
     so the two 256 KiB halves cannot be selected properly (in mode 3, `$8000` stays in
     the lower half while fixed `$C000` stays at bank 31 in the upper half).
   - Synthetic reproduction: mapper 1, 512 KiB PRG (`32 × 16 KiB` banks), 0 KiB CHR.
     Place distinct markers in banks 1 and 17 at `$8000`, and in banks 15 and 31 at
     `$C100` (with identical reset code in both banks 15 and 31). Select mode 3 (`$0E`),
     write `$10` to `$A000` and `$01` to `$E000`, copy `$8000` and `$C100` to `$00/$01`,
     then write `$00` to `$A000` and copy `$8000` and `$C100` to `$02/$03`. Mesen reads
     `[$22, $BB, $11, $AA]` across both halves; `mmc1.rt` ignores bit 4 of `$A000`.

### Round 1 comparison batch (historical, 120 / 1,583 ROMs on mappers 0, 1, 2, 3, 4, 7)

First resumable batch (`commercial.py`, 600 frames each, `ratnes` vs Mesen 2.1.1; per-ROM
JSON results remain under `~/.cache/ratnes/work/harness/sweep/commercial_all/`):

| Mapper | Board | Done | Identical | Blip only | Stack only | Diverges (non-stack) | Errors | Broken in ratnes only |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | NROM | 8 | 0 | 0 | 4 | 4 | 0 | 0 |
| 1 | MMC1 | 49 | 2 | 1 | 17 | 29 | 0 | 0 |
| 2 | UxROM | 19 | 4 | 0 | 6 | 9 | 0 | 0 |
| 3 | CNROM | 15 | 1 | 0 | 4 | 10 | 0 | 0 |
| 4 | MMC3/6 | 27 | 0 | 1 | 14 | 12 | 0 | 0 |
| 7 | AxROM | 2 | 0 | 0 | 1 | 1 | 0 | 0 |
| **Total** | | **120** | **7** | **2** | **46** | **65** | **0** | **0** |

Zero ROMs in that 120-ROM batch were refused by `ratnes`, zero errored, and zero had RAM
stuck after frame 2 in `ratnes` while advancing in Mesen.

## 5. Verified 3-against-1 leads (earliest first)

Cross-checking the 15 diverging commercial ROMs from `docs/compare.md` against Mesen 2.1.1,
FCEUmm, and Nestopia filtered **8 into the reference noise floor** (`Dragon Warrior IV`,
`Battletoads`, `Battletoads-Double Dragon`, `BurgerTime`, `Bomberman`, `Zelda II`, `Arch Rivals`,
`Time Lord`), leaving **7 verified 3-against-1 leads** plus **4 from the published sweeps** (**11
total**).

### Top 10 earliest narrowed leads

All byte transitions show `ratnes / mesen / fceumm / nestopia` at aligned frame index.

1. **`Arkanoid (USA)`** (mapper 3, `docs/compare.md` commercial batch; `refs_agree = 599/599`)
   - Frame `4`, 1 byte (`n600 = 595`): one zero-page byte is `0x00` vs `0x10` in all three
     references (stays `0x00` vs `0x10` on frames 4–6).
   - Suspect: CNROM startup / bus-conflict or power-on vblank timing (`crates/cart/src/board/cnrom.rt`
     `UNPINNED` submapper 0 default; `crates/nes/src/clock.rt` `UNPINNED` access/NMI timing).

2. **`Final Fantasy II`** (mapper 1, extreme `#4521`; `refs_agree = 6/16,756`)
   - Frame `4`, 1 byte (`n600 = 2`): the game's PPUCTRL (`$2000`) shadow byte in zero page is
     `0x88, 0x88, 0x00, 0x88` on frames 2–5 in `ratnes` vs `0x88, 0x88, 0x88, 0x88` in all three references.
   - Suspect: `crates/cart/src/board/mmc1.rt` (`UNPINNED` power-on control register) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

3. **`Final Fantasy III`** (mapper 4, extreme `#4523`; `refs_agree = 10/21,312`)
   - Frame `4`, 1 byte (`n600 = 6`): one zero-page byte transitions `0x00, 0x9E, 0x9E, 0x00, 0x9E`
     on frames 2–6 in `ratnes` vs `0x00, 0x9E, 0x81, 0x8E, 0x96` in all three references.
   - Suspect: MMC3 startup/PRG-RAM or scanline-counter timing (`crates/cart/src/board/mmc3.rt`
     `UNPINNED`; `mmc3_test_2/4-scanline_timing.nes` `fail 0C` in `tests/expected/blargg.txt`).

4. **`Rollerblade Racer`** (mapper 4, hard case `#4211`; `refs_agree = 138/15,307`)
   - Frame `4`, 3 bytes (`n600 = 134`): two zero-page bytes read `0x00/0x10` and a third reads
     `0xFE/0x30`. `ratnes` is 1 frame behind all three references on frames 3–6 (`0x30` arrives at `f=5` instead of
     `f=4`).
   - Game note: sprite-only status bar with background disabled (`docs/corpus.md`).
   - Suspect: `crates/cart/src/board/mmc3.rt` (`mmc3_test_2/4-scanline_timing.nes` `fail 0C`) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

5. **`A Nightmare on Elm Street (USA)`** (mapper 7, commercial batch; `refs_agree = 573/599`)
   - Frame `5`, 5 bytes (`n600 = 568`): five zero-page bytes read `0xFF/0x00`, `0xFF/0x00`,
     `0xFF/0x10`, `0xFF/0x20`, and `0x00/0x30`. Persists identically on frames 5–7.
   - Suspect: AxROM submapper default (`crates/cart/src/board/axrom.rt` `UNPINNED`),
     controller/open-bus bits, or `Ppu::latch_decay_dots` (`UNPINNED`).

6. **`720 Degrees (USA)`** (mapper 1, commercial batch; `refs_agree = 290/598`)
   - Frame `8`, 5 bytes (`n600 = 12`): two zero-page bytes read `0x06/0xFF`, and three others read
     `0x90/0x00`, `0x08/0x00`, and `0x20/0xA0`. `ratnes` runs **1 frame behind** all three references
     (at `f=9` `ratnes` matches the refs' `f=8`).
   - Suspect: `crates/cart/src/board/mmc1.rt` (`UNPINNED` power-on control register) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

7. **`StarTropics (USA)`** (mapper 4 / MMC6, commercial batch; `refs_agree = 589/599`)
   - Frame `15`, 72 bytes (`n600 = 584`): one zero-page byte reads `0x60/0x80`, and an 8-byte
     zero-page run is zero in `ratnes` vs populated (`0x60, 0xD0, 0x80, 0xD0, ...`) in all three references.
   - Suspect: **MMC6 WRAM protection** — directly matches `mmc3_test/6-MMC6.nes` `fail 03` in
     `tests/expected/blargg.txt`.

8. **`Mega Man 3 (USA)`** (mapper 4, commercial batch; `refs_agree = 54/599`)
   - Frame `18`, 1 byte (`n600 = 34`): one zero-page byte reads `0xBE/0xBC` (steps
     `BD, BB, BE, BA, BD` vs `BB, B9, BC, B7, BB` on frames 16–20).
   - Suspect: MMC3 IRQ timing (`mmc3_test_2/4-scanline_timing.nes` `fail 0C`) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

9. **`DuckTales (USA)`** (mapper 2, commercial batch; `refs_agree = 595/599`)
   - Frame `299`, 95 bytes (`n600 = 296`): two zero-page bytes are cleared 1 frame early (`f=299` in
     `ratnes` vs `f=300` in all three refs); the next two remain `0xC9/0x95` vs `0x23/0x8E`.
   - Suspect: `crates/cart/src/board/uxrom.rt` (`UNPINNED` submapper 0) or
     `crates/nes/src/clock.rt` (`UNPINNED`).

10. **`3-D WorldRunner (USA)`** (mapper 2, commercial batch; `refs_agree = 582/599`)
    - Frame `312`, 110 bytes (`n600 = 286`): after the frame-300 Start press, `ratnes` is **1 frame
      behind** all three references (`f=313` in `ratnes` equals `f=312` in all three refs on
      the four reported zero-page bytes: `0x08`, `0x7E`, `0xFF`, `0x01`).
    - Suspect: `crates/nes/src/clock.rt` (`UNPINNED` access/NMI sample timing) or
      `crates/cart/src/board/uxrom.rt` (`UNPINNED`).

*(11th verified lead, beyond top 10: **`Marble Madness`**, mapper 7, hard case `#4349`,
`refs_agree = 4,241/9,736`, frame `3756`, 11 bytes — `ratnes` is 1 frame behind all three
references: `f=3757` matches `f=3756` on the four reported zero-page bytes: `0x88`, `0x00`, `0x09`, `0x0B`.)*
