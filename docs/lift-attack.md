# Attacking Super Mario Bros. from Power-On RAM Zero

> **Status: observation and falsification only — nothing in this document is proved.**
> Every witness, step count, attribution trace, and negative result below is an empirical
> observation on the exact lifted machine **L** ([optimality.md](optimality.md)) — with
> selected witnesses independently confirmed on the full console emulator (`ratnes-fast`) —
> starting from power-on RAM all zero, no Reset, and both controllers free on every step (all
> 256 byte values per pad, including `Left+Right` and `Up+Down`). A negative search result is
> never a proof; observations of the game's code record what was seen during execution and
> static inspection. All game-specific RAM/ROM addresses, byte values, write-PC traces,
> parameter files, and witness paths are kept in the private notes
> (`~/.cache/ratnes/work/lift/attack/page-with-details.private.md` and `round3_details.md`).

This report investigates whether any input sequence from the theorem's starting conditions
([optimality.md](optimality.md), issue #25) can trigger memory corruption, control-flow
hijacking, wrong warps, or speed-limit violations that complete *Super Mario Bros.* (reaching
the game-ending mode in World 8) faster than the current published record (TASVideos 1715:
**17,826 console frames** / **17,809 L-steps** on the project's clock).

---

## Executive Summary (Strongest Findings First)

- **No sequence beating 17,826 frames was found** across **2,221,038,589 concrete L-steps** in
  Rounds 1–2 (`2.22 × 10^9` steps: `1,708,189,039` exact Theorem R1 instruction-boundary
  safety-checked steps across the baseline and ten broad fuzzing campaigns, plus `512,849,550`
  initial targeted beam/fuzz steps), extended in Round 3 by **`1,772,077,403`** additional
  coverage-guided novelty and targeted beam steps to a combined grand total of
  **`3,993,115,992` steps** (`3,480,266,442` Theorem R1 safety-checked).
- **Zero Theorem R1 safety violations or control-flow hijacks across all 3.99B steps:** `0`
  hits on program counter outside `$8000..$FFFD`, `0` on the interrupt flag clear (including
  after `CLI`, `PLP`, and `RTI`), `0` on `BRK`, `0` on read-modify-write at `$4016`, `0` on
  starting the sample channel (`$4015` bit 4), `0` on NMI nesting, `0` on missing `$2002` read
  between disabling and enabling NMI, `0` on unofficial opcodes, `0` on unmatched return
  addresses, and `0` on stack-pointer range violations (the stack pointer stayed inside the top
  26 bytes of page 1, `$0100..$01FF`, with the middle region between the lower-page-1 arrays
  and the live stack untouched).
- **All 8 Round 1–2 witnesses and all 4 Round 3 witnesses (the two value-set analysis witnesses
  and two new active-play display-buffer peaks) were independently confirmed on the full console
  emulator (`/work/build/ratnes-fast`)** from power-on RAM all zero without Reset. An earlier
  1-pixel discrepancy on a 1-2 witness was proved by full-RAM-trace comparison
  (`verify: status=MATCH`, 0 byte diffs; re-verified 2026-12-20 with fixed
  `tools/lift/gap/lift-gap` and `tools/lift/exact/lift-exact`, `status=MATCH`) to be a post-splice active-gameplay console lag frame,
  not an interpreter defect.

Systematic search and fuzzing uncovered **six concrete, reproducible anomalies from power-on
RAM zero without Reset** — including **one direct falsification of Candidate Facts F1 and F3**
in [lift-gap.md](lift-gap.md), **two genuine RAM-corrupting buffer overflows** (the five-slot
object-scan overwrite past slot 4 and multi-frame display-buffer spillover through the second
buffer), and **an 8-bit page-counter underflow to page 255** in World 4-4 (witness paths and
exact write-PC traces are in the private notes):

| # | Mechanism | Finding (from power-on RAM zero, no Reset) | Location & length (private witness) | Beats 17,826? |
|---|---|---|---|---|
| **1** | **Fuzzer (scroll leak)** | **Falsifies [lift-gap.md](lift-gap.md) F1 & F3:** The screen left edge advances **`+4` px in 1 active-play step** (`+16` px in 5 consecutive active-play steps, `3.20` px/step vs. F3's `13` px bound) while the player's horizontal position is stationary, because the horizontal-movement helper returns the active springboard animation counter straight into the horizontal scroll amount. | World 3-1 cloud bonus (len 18,134; step 18,133) | No (camera catch-up only; player fixed) |
| **2** | **Loopback** | **8-bit page underflow to page 255 (`+64,513` px / `-65,534` px wrap):** In World 4-4, the castle loopback subtracts 4 pages from both the screen-left page counter and the player page counter while both are at page 3, underflowing both to **page 255** and wrapping `255 -> 0` about 28 steps later. | World 4-4 (len 31,588; step 31,587) | No (loops backwards; loses time) |
| **3** | **Object-slot scan** | **Five-slot object-scan overflow provoked on NTSC NROM:** Filling slots 0..3 with a firebar, a lava fireball, and two boss flames, then spawning the castle boss into slot 4, drives the unbounded scan to **slot index 5**, corrupting the sixth active-flag byte, slot-5 coordinates, and writing the boss enemy type into the power-up type byte on the next step. Independently rediscovered in World 5-4 by fuzzing. | World 4-4 (len 32,434; steps 32,413–32,414) | No (stops at slot 5; never reached slot 6+) |
| **4** | **Display buffer** | **Active-gameplay overflow in World 1-2 (73 bytes; later 79 bytes in Round 3) & multi-frame second-buffer spillover:** Provoked a 73-byte first-buffer offset in 1-2 at step 3,397 (over 2,100 steps earlier than 1715's first overflow in 4-1), a 2-frame persistence cascade in 4-2 leaving a stale 9-byte second-buffer offset across a frame boundary so column rendering appends 29 bytes to reach 38 bytes (corrupting 4 bytes past the 35-byte second buffer), and in Round 3 a console-confirmed 65-byte active-play second-buffer offset in 4-1 writing 66 bytes past the offset. | World 1-2 (len 3,398; step 3,397); World 4-2 (len 30,887; steps 30,884–30,886); World 4-1 (len 5,079; step 5,078) | No (corruption stays below safety-critical bytes) |
| **5** | **Vine `Left+Right`** | **`+1,937` px 1-step player teleport in World 4-2:** Holding `Left+Right` on the column-0 vine triggers out-of-bounds table reads, jumping the player's horizontal position by **`+1,937` px** (7 pages forward) in 1 step. Immediately clamped back to the screen left edge (`-2,027` px) on the very next step by the on-screen clamp. | World 4-2 (len 8,525; step 8,524) | No (screen left only `+1` px; clamped next frame) |
| **6** | **Wrong warps** | **World 1-2 wrong warps to World 5-1 and Minus World:** Provoked both from 1715's 1-2 wall-clip prefix (plus an unseen warp-control value). Complete 34-area audit confirms no unexploited wrong warp beats 1715's route. | World 1-2 (len 3,690; step 3,689 and len 3,674; step 3,673) | No (World 5 has no warp to World 8; Minus World loops infinitely) |

### Console confirmation (`ratnes-fast`)

Lag-aligned `.rnm` movies (constructed from the published console `.pad` prefix up to the exact
divergence frame via `lift-gap verify --map-out`, followed by the witness tail with any
post-divergence active-gameplay lag frames inserted) are stored in the private folder
(`~/.cache/ratnes/work/lift/attack/confirm/`, indexed in the private notes). Confirmation on
`/work/build/ratnes-fast` (`power-on.ram fill:00`, `power-on.alignment 0`, NTSC, no Reset):

| Witness (private `confirm/` folder) | L-step | Console frame | `ratnes-fast` console result |
|---|---:|---:|---|
| Springboard `+4` px scroll leak (falsifies F1 & F3) | 18,133 | 18,154 | **CONFIRMED** (`at=end frame=18154`, exact match; `time=0:05:02.084`) |
| World 4-2 vine `Left+Right` `+1,937` px jump | 8,524 | 8,538 | **CONFIRMED** (`at=end frame=8538`, exact match; `time=0:02:22.081`) |
| World 1-2 to Minus World wrong warp | 3,673 | 3,684 | **CONFIRMED** (`at=end frame=3684`, exact match; `time=0:01:01.314`) |
| World 1-2 to World 5-1 wrong warp | 3,689 | 3,700 | **CONFIRMED** (`at=end frame=3700`, exact match; `time=0:01:01.580`) |
| World 1-2 active-gameplay 73-byte display-buffer overflow (1 post-splice active-play lag at frame 3,391) | 3,397 | 3,407 | **CONFIRMED** (`at=end frame=3407`, exact match after lag insertion; `time=0:00:56.705`) |
| World 4-2 2-frame second-buffer persistence cascade to 38 bytes (11 post-splice active-play lags) | 30,886 | 30,926 | **CONFIRMED** via `ratnes-fast pipe` at frame 30,926 (exact match on the 4 overwritten bytes past the second buffer; lag-exact `.rnm` saved) |
| World 4-4 loopback page underflow to page 255 (0 post-splice lags) | 31,587 | 31,617 | **CONFIRMED** via `ratnes-fast pipe` at exact frame 31,617 (exact match on both page counters at 255 and the screen-left pixel) |
| Published run 1330 baseline (World 8-2 81-byte first buffer, 36-byte second buffer) | 12,461–12,462 | 12,478–12,479 | **CONFIRMED** in console RAM trace (frame 12,478: 36-byte second buffer, 2 bytes overwritten past the second buffer; frame 12,479: 81-byte first buffer) |
| World 4-4 five-slot object-scan overflow to slot 5 (0 post-splice lags) | 32,413–32,414 | 32,443–32,444 | **CONFIRMED** via `ratnes-fast pipe` at exact frames 32,443 (slot counter 5 and sixth flag byte) and 32,444 (boss type written to power-up type byte) |

#### Diagnosis of the earlier 1-pixel discrepancy (resolved: L-to-console lag conversion, zero interpreter defect)

An earlier confirmation attempt on the World 1-2 active-gameplay display-buffer witness (seeded
from published run 4313, whose header is standard NTSC `power-on.ram fill:00`,
`power-on.alignment 0`, matching 1715) saw the player's horizontal position 1 pixel behind **L**
35 frames after splicing. Capturing a full 3,415-frame console RAM trace via
`tools.compare.ratnes_trace` and verifying it against **L** (`lift-gap verify`) yielded:

- **`verify: init_frame=3 pad_offset=1 steps=3405 end_frame=3414/3415 lags=6 status=MATCH`** —
  **zero byte differences out of 2,048 RAM bytes on every single L-step**, ruling out any defect
  in `tools/lift/exact` and any header or power-on mismatch. (Re-verified 2026-12-20 with both
  fixed `tools/lift/gap/lift-gap` and fixed `tools/lift/exact/lift-exact`, which report
  `INCOMPLETE` rather than `MATCH` or lag when the final frame never matches: stays
  `status=MATCH` with exit code `0`, `lags=6`.)
- The sole cause was **conversion from L steps to console frames**: on **L-step 3,382**
  (`start_frame=3390 -> end_frame=3392`, during active gameplay), the NMI handler in the 1-2
  coin room overran the 29,780-cycle frame budget by two RAM writes, producing an
  **active-gameplay console lag frame at frame 3,391**. Because the naive converter assumed lag
  frames occur only on area loads, console frame 3,392 was swallowed unpolled, shifting a
  3-step input pulse 1 step early.
- Inserting 1 lag frame after step 3,382 confirmed the 73-byte display-buffer overflow on
  `ratnes-fast` at exact frame **`3407`** (`3397 + 9 + 1 = 3407`).
- The same mechanism explained the World 4-2 persistence witness (also from 4313): adaptive lag
  tracking on `ratnes-fast pipe` (frame-counter stall detection) identified **11 active-gameplay
  lag frames** in World 4-2. Re-sending each unpolled L-step across those 11 lag frames
  reproduced the full 2-frame persistence cascade on the real console to the exact byte at
  frame 30,926 (38-byte second-buffer offset and 4 bytes overwritten past the second buffer).

---

## Tooling and Baseline (`tools/lift/attack/`)

`tools/lift/attack` (`detectors.h`, `detectors.c`, `safety.h`, `safety.c`, `novelty.h`,
`novelty.c`, `novel_driver.h`, `novel_driver.c`, `main.c`, `Makefile`) is a game-agnostic C
driver reusing `tools/lift/exact/lift.c`, `tools/lift/exact/pad.c`, and
`tools/lift/gap/lifted.c` directly (no new interpreter). Every watched address, bound, position
pair, speed limit, and target predicate is supplied via CLI flags or parameter files in the
private folder:

- `baseline`: replays a corpus of `.step.pad` files, computing global stack-pointer range,
  per-address observed value bitsets, and per-address maxima.
- `fuzz`: multi-threaded (up to 4 threads) fuzzer with four input generators (`uniform`, `hold`,
  `mutate`, `adversarial`) over both controllers (`P1` and `P2`, all 256 byte values), online
  detectors (`pc_left_rom`, `unofficial_op`, `sp_range`, `unseen_val`, `bound_max`,
  `all_nonzero`, `pos_limit`, `win_before`), exact write-PC attribution, and power-on witness
  saving.
- `beam`: multi-threaded guided beam search optimizing arbitrary linear RAM expressions or
  predicate targets (`score` / `target`) over configurable button sets.
- `replay`: verifies any witness from power-on RAM zero with optional per-step RAM dumps and
  write-PC traces.
- `novel`: coverage-guided novelty and damage search with corpus writer-byte baselines,
  indexed-write ranges, dispatch coverage, damage measures, and Theorem R1 / memory-safety
  oracles (added in Round 3).

### 20-Run Baseline (`1,030,359` steps)

Measured across all 20 published NTSC NROM runs in the private corpus (exact per-address value
sets are saved in the private folder):

- **Stack pointer:** stayed inside the top 26 bytes of page 1 across all `1,030,359` steps; the
  181-byte middle region between the lower-page-1 arrays and the live stack was zero on every
  step.
- **Observed control/route value-set sizes:** mode (4 values), mode task (5 values), world
  (8 values), level (4 values), area (5 values), warp-zone control (4 values), player state
  (13 values), float/climb state (4 values), screen routine (5 values), area-pointer table
  index (15 values), display-buffer selector (13 values), screen-edge rendering task (8 values),
  and area selector (39 values).
- **Observed end-of-step maxima of risky counters and buffers:**
  - First display-buffer offset (buffer size 64 bytes): max **`81` bytes** in run 1330 at step
    12,462 (World 8-2), with overflows past 63 bytes occurring **30 times across 15 published
    runs** (including 1715 at step 5,540 in World 4-1 and step 12,462 in World 8-2, both 67
    bytes).
  - Second display-buffer offset (active-play buffer size 35 bytes): end-of-step max **`36`
    bytes** in run 1330 at step 12,461 (World 8-2), already overwriting 2 bytes past the
    35-byte buffer. (Mid-step tracking in Round 3 additionally observed normal area-load
    initialization writing 144 bytes into the second buffer while rendering is disabled.)
  - Two-slot object scan offset: max **`4`** (run 1331 at step 32,283, World 4-4).
  - Staircase counter: max **`8`**.
  - Vine counter during active gameplay: max **`2`** (run 1331 at step 8,633; a single vine
    block bump legitimately increments the counter twice, `0 -> 1 -> 2`).

---

## Mechanism 1: Display Buffer Overflow (First Buffer into Second Buffer and Beyond)

### What we tried and steps explored (Rounds 1–2)

- **Baseline scan (`1,030,359` steps):** Mapped every overflow past the 64-byte first buffer
  and 35-byte second buffer across all 20 published runs.
- **Pushing 1715's two overflows (4-1 at step 5,540 and 8-2 at step 12,462) and 1330's 81-byte
  peak further:** Guided beam searches and multi-threaded fuzzing: **~38.5M steps**.
- **Earliest trigger search (World 1-1 and World 1-2):** Targeted beam searches and fuzzing in
  World 1-1 (overworld and bonus room) and World 1-2: **~67.2M steps** (plus Campaign 6's
  **355.9M steps**; extended by **1.57B steps** in Round 3 below).

### What happened (observations)

1. **Published baseline already overflows both buffers:** In run 1330 (World 8-2, steps
   12,461–12,462), the first-buffer offset reaches **81 bytes** (17 bytes past the 64-byte
   buffer) and the second-buffer offset reaches **36 bytes** (overwriting 2 bytes past the
   35-byte second buffer).
2. **Far earlier trigger in World 1-2 active gameplay:**
   - A World 1-2 coin-room witness (length 3,398; step 3,397; seeded from 4313) pushes the
     first-buffer offset from **59 to 73 bytes** — over 2,100 steps earlier than 1715's first
     overflow in World 4-1.
   - A related World 1-2 beam witness (length 3,400; step 3,399) reaches a 66-byte first-buffer
     offset and a 37-byte second-buffer offset, overwriting 3 bytes past the second buffer.
   - A World 1-2 witness seeded from run 2977 (length 3,995; step 3,994) produces a single-step
     jump from 0 to 66 bytes in the first buffer.
3. **2-frame persistence cascade to 38 bytes (fuzzer discovery in World 4-2):**
   - A World 4-2 witness (length 30,887; steps 30,884–30,886; seeded from 4313):
     - Step 30,884: the first buffer overflows to 65 bytes, spilling a digit value of 9 into the
       second-buffer offset while the buffer selector still points to the first buffer and the
       screen-edge task is at step 4.
     - Step 30,885: NMI flushes the first buffer because the selector points to the first
       buffer, leaving the **9-byte second-buffer offset un-flushed** across the frame boundary.
     - Step 30,886: the area column renderer appends 29 bytes onto the stale 9-byte offset,
       reaching **38 bytes** and overwriting **4 bytes past the second buffer**.
4. **World 1-1 (earliest level):** Across >35M targeted steps in World 1-1 (overworld and bonus
   room; expanded by another 167.8M steps in Round 3), the highest first-buffer offset observed
   was **52 bytes** (12 bytes below overflowing) at step 1,058 (seeded from 4313), and 42 bytes
   in the 1-1 bonus room (1715 at step 704). Zero overflows past 63 bytes were provoked in
   World 1-1 by those searches. **Corrected on 2026-12-22:** the first buffer does overflow in
   World 1-1 with ordinary input. Two independent searches that aim for several score popups, a
   timer tick and a block in the same few frames reached 66 to 72 bytes. The spill was gone
   within a few frames and saved no time, but an invariant for World 1-1 has to allow it.
5. **Control-flow impact (observation, not proof):** Across all 513.9M Round 1 steps, no
   display-buffer overflow reached past 4 bytes beyond the 35-byte second buffer (never
   reaching the vine counter, the metatile/block-bump offsets, the enemy dispatch selector, the
   world or mode bytes, or the stack). In the observed code, each NMI flushes whichever of the
   two buffers the selector names, and the second buffer's offset is incremented only by
   bounded per-column rendering (+29 bytes for tile columns or +28 bytes for attributes) when
   the screen-edge task advances, plus single-frame spillover from the first buffer.
   Multi-frame accumulation in the second buffer requires the buffer selector to stay off the
   second buffer on the intermediate frame while the screen-edge task still reaches the
   column-render step, which happened once (`9` stale + `29` render = `38`) before the renderer
   selected the second buffer and forced a flush on the next NMI. (See Round 3 below for the
   further active-play extension to 65 bytes / 66 bytes past the offset, still 22 bytes shy of
   the first safety-critical byte.)

---

## Mechanism 2: Unbounded 5-Slot Object Scan

### What we tried and steps explored

- Inspected all 34 area enemy tables in the image at run time to identify every level
  containing a two-slot object (long firebar or castle boss) and the density of co-resident
  enemies and power-ups.
- Targeted beam search in Worlds 4-4 and 8-4: **~1.2M steps**.
- Post-overflow fuzzing from the provoked slot-5 state: **~10M steps**, plus Campaign 6's
  **355.9M steps** monitoring the scan offset past slot 4 (extended by **102.5M dedicated
  castle steps** in Round 3).

### What happened (observations)

1. **Provoked from power-on RAM zero without Reset (World 4-4):**
   - Witness in the private folder (length 32,434; steps 32,413–32,414; World 4-4, seeded from
     run 1331).
   - Waiting ~80 frames before the boss trigger allows the flame generator to spawn two
     simultaneous boss flames alongside the castle's firebar and lava fireball, occupying all
     four slots 0..3. Walking right spawns the castle boss into slot 4.
   - The object-slot scan searches the active-flag array for a zero byte, passes all five
     normal slots 0..4, and stops at **slot index 5**:
     - Step 32,413: stores 5 in the duplicate-object offset, writes the overflowed active flag
       into the **sixth flag byte** (normally used for the power-up slot), and writes slot-5
       coordinates into the adjacent coordinate entries.
     - Step 32,414: the boss back-half handler writes the boss enemy type directly into the
       **power-up type byte**.
2. **Independently rediscovered in World 5-4 by fuzzing:** Campaign 6B hit the slot-5 overflow
   11 times in World 5-4 (seeded from run 3648 around step 42,735).
3. **Why it was not observed to reach the enemy-type array or player state on NTSC NROM
   (observation, not proof):**
   - Across the entire program ROM, no instruction writes the unused gap byte between slot 5
     and the enemy-type array except the unbounded slot scan itself at index 6, and area
     initialization zeroes that gap byte on every area load.
   - Therefore, a *first* overflow in an area stops at slot 5 (if no power-up is active) or at
     most slot 6 (the gap byte, if a power-up occupies slot 5). Pushing the scan past the gap
     byte into the enemy-type array or player state requires a *second* two-slot scan overflow
     in the same area while the gap byte remains non-zero.
   - Runtime inspection of all 34 areas in the image shows that only one area (World 5-4 on the
     hard-mode layout) contains two two-slot objects (a long firebar near the start and the
     castle boss near the end), and at the first two-slot object only two earlier enemies
     exist, so the first scan always stops at index 3 or lower and never writes the gap byte.
   - Furthermore, castles 4-4, 7-4, and 8-4 contain zero power-up blocks, while in 1-4/6-4,
     2-4/5-4, and 3-4 the lone power-up block is separated from the boss arena by lava pits
     that unload earlier objects.
   - 5.1M targeted post-overflow fuzzing steps plus 19.0M anomalous-state fuzzing steps (and
     102.5M dedicated castle steps in Round 3) produced `0` crashes, `0` stack-pointer
     anomalies, `0` writes to the gap byte, and `0` control-flow changes.

---

## Mechanism 3: Staircase Counter and Vine Counter

### What we tried and steps explored

- Monitored both counters past their baseline bounds (`> 8` and `> 2`) across all 20 published
  runs (`1,030,359` steps), targeted vine fuzzing (**4,824,060 steps** around vine block bumps
  in Worlds 2-1, 3-1, 4-2, 5-2, 6-2), and all Campaign 6 fuzzing (**355,867,840 steps**).
- Audited all 34 area object tables in the image at run time for staircase spacing/lengths and
  vine-block placement.

### What happened (observations, not proof)

**Neither counter could be provoked past its normal bound (`<= 8` and `<= 2`) in any run.**

- **Staircase counter:**
  - Only two write sites exist in program ROM: one initializes the counter to 9 when starting a
    staircase, and the other decrements it once per rendered column.
  - Across all 34 areas in the image, the maximum staircase length is 8 (9 columns, so the
    counter decrements cleanly `9 -> 0`), the closest pair of staircases in any area is in
    World 7-1 (separated by 9 columns, greater than the shorter staircase's length), and none
    of the looping castles contain staircases. Consequently the counter never underflows past 0
    to 255.
- **Vine counter:**
  - During normal play, bumping one vine block calls the vine setup twice — once on the bump
    (`0 -> 1`) and once when spawning the vine object (gated on equality to 1, advancing
    `1 -> 2`) — writing two vine-offset entries. Thus a value of 2 is normal and benign.
  - Reaching 3 or higher was never observed across >360M steps because: (1) on the bump frame,
    the block-bump routine immediately replaces the vine-block metatile in the level metatile
    buffer with a solid empty block, preventing re-bumping the same block; (2) each of the five
    vine areas contains exactly one vine-bearing brick object, and the cloud bonus areas
    contain zero; (3) area initialization resets the vine counter to 0 on every area load.

---

## Mechanism 4: Single Stored Pipe/Vine Destination (Wrong Warps)

### What we tried and steps explored

- Audited all 34 areas in the image at run time for area-change records (which overwrite the
  stored destination and warp-zone control) and their horizontal distances from enterable pipes
  and vines.
- Targeted beam search from 1715's World 1-2 wall-clip prefix: **~2.1M steps**, plus Campaign 6
  monitoring unseen values on the world byte and warp-zone control byte.

### What happened (observations)

1. **On 1715's route (1-1, 1-2, 4-1, 4-2, 8-1, 8-2, 8-3, 8-4):**
   - Worlds 1-1, 4-1, 8-1, 8-2, and 8-3 each have at most one area-change record; no wrong-warp
     destination substitution exists in those levels.
   - **World 1-2:**
     - **Provoked 1-2 to World 5-1:** Witness in the private folder (length 3,690; step 3,689).
       Entering the middle warp pipe while the first warp-zone trigger is active warps directly
       to World 5-1, skipping World 4 — **slower than 1715**, because World 5 has no warp zone
       to World 8 (forcing Worlds 5, 6, 7, and 8).
     - **Provoked 1-2 to Minus World (World 36-1):** Witness in the private folder (length
       3,674; step 3,673). Enters an **infinite loop** because the water area's exit-pipe
       world-filter records only match Worlds 2, 3, and 7, never the Minus World number.
     - **Unseen warp-zone control value:** Campaign 6B reached one unseen warp-control value in
       World 1-2 without opening a faster destination.
   - **World 4-2:** The fastest forward wrong warp (pipe to the cloud bonus area leading to
     Warp Zone 8) is **already taken by 1715**.
   - **World 8-4:** In Room 1 (512 px apart) and Room 2 (432 px apart), the pairs of pipes
     exceed one screen width (256 px), preventing loading the later area-change record before
     entering the earlier pipe. Room 3's pipe is already taken by 1715.
2. **Off-route levels:**
   - World 2-1 has a pipe wrong warp to its cloud bonus (a warpless shortcut only; slower than
     warping from 1-2).
   - World 6-2 has a pipe wrong warp into an infinite loop and a vine wrong warp backwards
     (slower).
   - In Worlds 3-1 and 5-2, area-change records are more than 256 px apart.
   - **Conclusion (observation, not proof):** No unexploited wrong warp provides a shortcut
     faster than 1715's route.

---

## Mechanism 5: Vine `Left+Right`, 4-Page Loopback, and Full Flagpole Glitch Outside 8-2

### What we tried and steps explored

- **Vine `Left+Right`:** Targeted beam searches on the World 2-1 vine and the World 4-2
  column-0 vine: **~3.4M steps**.
- **4-Page Loopback:** Targeted beam searches and fuzzing in World 7-4 (**~6.9M steps**) plus
  Campaign 6 fuzzing across Worlds 4-4, 7-4, and 8-4 (**355.9M steps**).
- **One-step flagpole finish outside 8-2 (1-1, 4-1, 8-1, 8-3):** Targeted beam searches
  (**~6.2M steps**) and fuzzing (**12,397,900 steps**) seeded from 1715 at steps 1,260, 5,380,
  10,290, and 14,410, plus runtime ROM enemy-layout audit.

### What happened (observations)

1. **Vine `Left+Right` — `+1,937` px 1-step teleport (World 4-2), immediately clamped:**
   - World 2-1 witness (length 8,699; step 8,698): player horizontal position jumps **`+145` px
     in 1 step**, while the screen left edge moves only `+1` px.
   - World 4-2 column-0 vine witness (length 8,525; step 8,524; seeded from run 6313):
     out-of-bounds table reads jump the player's horizontal position **`+1,937` pixels** (7
     pages forward) **in one step**.
   - On step 8,525 (the very next step), the on-screen position clamp immediately pulls the
     player back to the screen left edge (`-2,027` px); the screen left edge moved only `+1` px
     on step 8,524 and `+2` px on step 8,525. Reaching the 4-2 vine is also far slower than
     1715's 4-2 wall-clip wrong warp.
2. **4-Page Loopback — 8-bit page underflow to page 255 in World 4-4 (fuzzer discovery):**
   - Witness in the private folder (length 31,588; step 31,587; World 4-4, seeded from run
     1349; also independently hit from run 1895 around step 43,338):
     - On step 31,586, the area loader's page counter increments `4 -> 5` (matching World
       4-4's loop trigger page) while both the screen-left page counter and the player page
       counter are still at **page 3**.
     - On step 31,587, the loopback routine fails the path check and subtracts 4 from both the
       player page counter and the screen-left page counter, **underflowing both 8-bit page
       counters to page 255 (`delta = +64,513` px)**!
     - Approximately 28 steps later, normal rightward movement wraps both page counters from
       255 back to 0 (`delta = -65,534` / `-65,535` px).
   - This underflow **cannot speed up completion** (it shifts the player backwards onto an
     earlier/wrapped page rather than advancing past the castle loop). In World 7-4 and World
     8-4, the loopback trigger pages occur only when the screen-left page counter is at least
     4, so neither underflows below 0.
   - **Proof impact:** Any formal invariant claiming "the screen-left page counter never
     decreases" or stays below 25 is **false** in World 4-4 without guarding against the
     loopback subtraction.
3. **One-step flagpole finish outside 8-2 (1-1, 4-1, 8-1, 8-3):**
   - Across 18.6M targeted beam and fuzzing steps, search reached 1 pixel above the one-step
     vertical threshold in 1-1, 4-1, and 8-1, with **`0` full one-step finishes**.
   - Runtime ROM enemy audit (observation, not proof) explains why: reaching the required
     vertical position at the flagpole without losing >125 frames requires stomping an enemy
     near the pole (as 1715 does with a projectile enemy in 8-2). In 1-1 the nearest walking
     enemies move away from the pole; in 4-1 the cloud enemy throws un-stompable projectiles;
     in 8-1 the nearest stompable enemy is separated from the pole by pits and 3 pages; and in
     8-3 the nearest enemies are 2 pages before the staircase. Screen-wrapping requires ~12
     wall bumps (~300 frames), which costs more than the 125 frames saved.

---

## Mechanism 6: Large-Scale Fuzzing and Detector Audit (Rounds 1–2)

### Campaigns and Steps Explored

We ran five multi-threaded fuzzing campaigns in Round 1 (4 threads on 4 cores; sustained
`632k–1,082k` steps/sec) covering all 256 P1 and 256 P2 inputs, seeded across 3,444–4,131
states drawn from all 20 published runs, power-on RAM zero, and our four newly discovered
anomalous states:

| Campaign | Mode | Seeds | P2 active | Steps explored | Rate (steps/s) | Unique hits |
|---|---|---:|---:|---:|---:|---:|
| **6A** | Adversarial (L+R, U+D, Start, bursts) | 4,131 (20 runs) | 50% | 89,549,920 | 746,176 | 216 |
| **6B** | Random hold bursts | 3,444 (20 runs) | 100% | 104,384,160 | 869,826 | 144 |
| **6C** | Uniform random `(P1, P2)` | 3,444 (20 runs) | 100% | 110,468,160 | 920,316 | 152 |
| **6D-1** | Adversarial from power-on zero | 1 (power-on) | 50% | 32,484,000 | 1,082,568 | 0 |
| **6D-2** | Adversarial from M1/M2/M4/M5 states | 4 anomalous | 50% | 18,981,600 | 632,627 | 42 |
| **Targeted M1–M5 fuzzing** | 17 targeted fuzz runs | M1–M5 | 0–100% | 127,795,720 | — | 15 |
| **Targeted M1–M5 beam** | 49 guided beam runs | M1–M5 | 0% | 29,185,990 | — | — |
| **Baseline (20 runs)** | Published runs | 20 runs | — | 1,030,359 | — | — |
| **Total explored (Round 1)** | — | — | — | **513,879,909** | — | **569** |

*Note on the `10^10` stretch target:* On 4 cores at ~850k L-steps/sec, `10^10` steps requires
~3.3 hours of continuous wall-clock CPU. Across Rounds 1–3, total concrete steps reached
`3.99 × 10^9` across every level, every controller bit combination, and all generator profiles.

### Complete Safety-Detector Summary (Rounds 1–2)

| Detector | Total unique hits | Every observed cause |
|---|---:|---|
| `pc_left_rom` (`PC` outside `$8000..$FFFD`) | **0** | Never observed. |
| `unofficial_op` | **0** | Never observed. |
| `i_flag_clear` (Theorem R1 #2) | **0** | Never observed (including after `PLP`, `CLI`, `RTI`). |
| `brk_exec` (Theorem R1 #3) | **0** | Never observed. |
| `rmw_4016` (Theorem R1 #4) | **0** | Never observed. |
| `dmc_start` (modelled in L; item 5 below) | **0** | Never observed (writes to `$4015` always keep bit 4 clear). |
| `nmi_nest` (modelled in L; item 6 below) | **0** | Never observed. |
| `nmi_no_2002` (modelled in L; item 6 below) | **0** | Never observed. |
| `sp_range` (top 26 bytes of page 1) | **0** | Never observed; stack pointer stayed within the baseline 26-byte band on every step. |
| `win_before` (`< 17,809` L-steps) | **0** | Never observed. |

---

## Theorem R1 Exact Instruction-Boundary Safety-Check Audit (Round 2)

`tools/lift/attack/safety.c` (`safety_init` / `safety_step`) checks six things on every
executed instruction of every step (verified on synthetic positive and negative triggers in
`tests/test_lift_attack.py::test_theorem_r1_safety_detectors`). Items 1 to 4 are the safety
check of Theorem R1 ([optimality.md](optimality.md)), with "official" counted separately in
the `unoff` column. Items 5 and 6 are **not** part of that check: the lifted machine models
both (once the sample channel has started, controller reads are no longer exact; an NMI inside
its own handler is an event of L), so they do not make the projection fail, but a certificate
that relies on exact controller reads or on one handler per frame has to exclude them itself.

1. **PC outside `$8000..$FFFD`** at any instruction boundary;
2. **I flag clear** at any instruction boundary (including right after `CLI`, `PLP`, and `RTI`);
3. **`BRK`** executed;
4. **Read-modify-write (abs or abs,X)** (`ASL/LSR/ROL/ROR/INC/DEC`) with effective address
   `$4016`;
5. **Sample channel started** (write to `$4015` with bit 4 set);
6. **NMI nesting** (non-`RTI` instruction after NMI enabled, enabling NMI while VBlank set, or
   bad `RTI` return) and **missing `$2002` read** between disabling and enabling NMI.

*(Observation, not proof: zero hits across every campaign below. The power-on reset routine
was also read: it contains no `CLI` or `PLP`, and its one write to `$4015` has bit 4 clear.)*

| Campaign | Mode / Seeds | Steps | `pc_oob` | `i_clr` | `brk` | `rmw4016` | `dmc` | `nest` | `no2002` | `unoff` | `sp` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Baseline (20 runs)** | Published runs | 1,030,359 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6A** | Adversarial, 20 runs, 50% P2 | 82,250,080 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6B** | Hold bursts, 20 runs, 100% P2 | 84,806,080 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6C** | Uniform `(P1,P2)`, 20 runs, 100% P2 | 93,670,240 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6D-1** | Adversarial from power-on zero | 37,256,400 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6D-2** | Adversarial from all 6 anomalous states | 46,175,400 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4A** | Adversarial, 20 runs, H=200, 50% P2 (540s) | 265,476,200 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4B** | Uniform `(P1,P2)`, 20 runs, H=200, 100% P2 (540s) | 312,741,800 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4C** | Hold bursts, 20 runs, H=200, 100% P2 (540s) | 348,964,000 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4D** | Mutate, 20 runs, H=400, 50% P2 (540s) | 237,514,400 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4E** | Dense stride-50 adversarial (4 runs), H=240, 100% P2 (540s) | 198,304,080 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Round 2 R1 safety total** | — | **1,708,189,039** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** |
| **Round 1 non-safety campaigns** | Targeted M1–M5 + initial Campaigns 6A–6D | 512,849,550 | — | — | — | — | — | — | — | 0 | 0 |
| **Rounds 1–2 subtotal** | — | **2,221,038,589** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** |

### Remaining State-Detector Attribution (Round 1; exact write PCs in private notes)

| Detector (configured via parameters in the private folder) | Total unique hits | Every observed cause |
|---|---:|---|
| Counter bounds (vine counter `> 2`, staircase counter `> 8`) | **0** | Never observed. |
| Second display-buffer offset bound (`> 36` bytes) | **1** | World 4-2 2-frame persistence cascade (38 bytes, overwriting 4 bytes past the second buffer). |
| Object-slot scan offset bound (`> 4`) | **11** | World 5-4 five-slot object-scan overflow to slot 5 (writing the sixth flag byte). |
| Unseen world value | **47** | World 1-2 to Minus World wrong warp. |
| Unseen warp-zone control value | **26** | World 1-2 unseen warp-zone state. |
| Screen-left speed limit (`+4` px in active play) | **4+** | **Fuzzer discovery — springboard scroll leak (`+4` px/step in active play):** the horizontal-movement helper returns the active springboard animation counter (`4`) directly into the horizontal scroll amount while the player's velocity is zero (hit from runs 3728, 4313, 2977, and 3665). |
| Screen-left speed limit (castle loopback) | **~160** | Castle loopback `-1,024..-1,021` px and **World 4-4 underflow `+64,513` px / wrap `-65,534` px** (page `3 -> 255 -> 0`). |
| Player horizontal speed limit | **~301** | Moving platform `+4` px, vine/flagpole snaps `±4..±18` px, vine `Left+Right` `+145` px, and World 4-4 loopback wrap `-65,535..-65,534` px. |

### Implications for the Formal Lower-Bound Proof (Issue #25)

1. **[lift-gap.md](lift-gap.md) Candidate Facts F1 and F3 are FALSE as stated:** Standing on a
   springboard near the scroll threshold leaks the springboard animation counter (`1..4`) into
   the horizontal scroll amount, advancing the screen left edge by **`+4` px in 1 active-play
   step** and **`+16` px in 5 consecutive active-play steps** (`3.20` px/step > `floor((5·5+1)/2)
   = 13`) while the player does not move. To remain true, F1 and F3 must either require the
   springboard animation counter to be zero or express progress via the player's position
   rather than the raw screen left edge.
2. **Monotonicity of the screen-left page counter fails in World 4-4:** The castle loopback
   underflows both page counters from 3 to 255. Any progress potential for castle levels must
   treat the loopback explicitly rather than assuming unsigned monotonicity of the screen-left
   page counter.
3. **VSA soundness gaps that ARE reachable from power-on RAM zero:** Both the display-buffer
   overflow (reaching 66 bytes past the second-buffer offset in active play; see Round 3) and
   the five-slot object-scan overflow (corrupting the sixth flag byte, slot-5 coordinates, and
   the power-up type byte) occur from power-on RAM zero without Reset. A sound proof cannot
   simply rule out first-buffer offsets >= 64 or slot-scan indices >= 5; instead it must bound
   their damage regions and show those bytes do not feed into control flow or the progress
   potential (for example, proving the unused gap byte stays zero stops the slot scan at index
   5).

---

## Round 3: Console Replays of VSA Witnesses, Coverage-Guided Damage Search, and Chain Driving

*(Observation and falsification only — nothing below is proved. All game-specific addresses,
byte values, parameter files, witness paths, and per-chain logs live in the private notes under
`~/.cache/ratnes/work/lift/attack/`.)*

### Console replays of the two value-set analysis witnesses (and two new Round 3 peaks)

Both step-input witnesses produced by the value-set analysis tool — along with the two new
active-play display-buffer peaks discovered in Round 3 — were converted to lag-aligned console
movies (saved in the private `confirm/` folder) and replayed from power-on RAM all zero without
Reset on `/work/build/ratnes-fast`:

| Witness (private folder) | L-steps | Console movie frames | Post-splice lags | Console frame | Result |
|---|---:|---:|---:|---:|---|
| VSA display-buffer overflow witness (`witness_vram_overflow.pad`) | 5,042 | 5,074 | 0 | 5,036 (L-step 5,024) | **CONFIRMED** — exact byte match on the first-buffer offset (`69`), the second-buffer offset (`64`), and the full 28-byte region written through the second buffer (up to 65 bytes past the offset). |
| VSA object-slot scan witness (`witness_dup_enemy.pad`) | 39,744 | 39,798 | 0 | 39,767–39,768 (L-steps 39,733–39,734) | **CONFIRMED** — exact byte match on the overflowed slot counter (`5`), the overwritten sixth flag byte past the five-slot table, and the adjacent power-up type byte written on the next step. |
| Round 3 World 4-1 active-play second-buffer peak | 5,079 | 5,111 | 0 | 5,091 (L-step 5,078) | **CONFIRMED** — extends the active-play second-buffer offset by 1 byte (to `65`) and active-play second-buffer writes by 1 byte (to `66` bytes past the offset). |
| Round 3 World 1-2 active-play second-buffer peak | 3,466 | 3,495 | 0 | 3,475 (L-step 3,465) | **CONFIRMED** — first-buffer status-header high byte spills into the second-buffer offset in World 1-2, reaching second-buffer offset `61` in active play. |

### Coverage-guided novelty and damage search (`tools/lift/attack/novelty.{h,c}`, `novel_driver.{h,c}`)

A game-agnostic subcommand (`lift-attack novel`) replays a corpus of step-input files to record
every `(writer PC, RAM byte)` pair, every indexed/indirect write effective-address range, and
every indirect jump or return-based table dispatch `(site, target)` pair and index value. All
watched bytes, goal predicates, damage measures, and target address ranges are passed on the
command line or read from parameter files in the private folder.

During multi-threaded evolutionary search (hold bursts, base-suffix bit flips, cross-run corpus
splices, and adversarial opposing-direction/second-pad inputs), the driver keeps states that
add new coverage or advance configured measures, and enforces the following oracles on every
executed instruction:

1. **Theorem R1's four safety conditions:** program counter outside `$8000..$FFFD`, interrupt
   flag clear at an instruction boundary, `BRK` executed, or a read-modify-write instruction
   (absolute or absolute indexed) at effective address `$4016`; plus unofficial opcodes.
2. **Non-push writes into page 1 (`$0100..$01FF`):** any non-push store onto the live CPU stack
   above the stack pointer, or any `(writer PC, page 1 byte)` pair below the stack pointer not
   seen in the corpus (with an optional strict mode firing on every non-push page-1 store).
3. **Unmatched return addresses:** a shadow call stack verifies every return instruction (`RTS`
   and `RTI`) against call-pushed return addresses (with automatic detection of corpus
   return-dispatch sites; zero such sites exist in the thirty-run corpus).
4. **Watched control/route bytes from novel writers:** any write to a watched byte (the end
   condition's two bytes, mode, task, world, level, area, area selector, and warp control) by a
   writer PC outside the corpus.

Verified on synthetic images in `tests/test_lift_attack.py::test_novelty_and_oracles` (testing
novel write pairs, extended indexed ranges, indirect-jump coverage, damage measures, non-push
page-1 writes below the stack pointer, unmatched return addresses, watched bytes written by a
new writer, and all four Theorem R1 conditions).

### Measured damage envelope (observation, not proof)

Across the thirty-run corpus (twenty published runs plus ten witnesses, `1,207,475` steps;
`11,809` writer-byte pairs, `771` indexed writers, `167` dispatch targets, `131` dispatch
indices, `0` return-based dispatch sites) and `1,772,077,403` Round 3 steps (`1,754,088,293`
coverage-guided novelty steps across eleven campaigns plus `17,989,110` targeted beam steps;
combined Rounds 1–3 grand total `3,993,115,992` steps, of which `3,480,266,442` ran exact
instruction-boundary Theorem R1 checks):

- **First display-buffer largest offset:** `81` bytes overall (17 bytes past the 64-byte
  buffer, already present in a published run); in active play of the first world, search pushed
  World 1-2 to `79` bytes (a 58-byte single-step burst in a coin/brick corridor), while World
  1-1 never exceeded `52` bytes (`0` overflows observed in World 1-1).
- **Values seen landing in the second-buffer offset byte:** `28` distinct values across all
  modes (`23` in active play, including `8` newly discovered active-play values beyond the
  thirty-run corpus, plus `5` values written only during normal screen/area initialization when
  rendering is disabled). Coverage-guided search raised the active-play maximum from `64` to
  `65` (confirmed on the console at frame 5,091) and also reached `61` in World 1-2 via a
  status-header high-byte spill (confirmed on the console at frame 3,475 — one byte short of
  aligning the status-header low byte onto the second-buffer offset).
- **Highest address written through the second buffer:** in active play, `66` bytes past the
  second-buffer offset byte (confirmed on the console at frame 5,091, remaining `22` bytes shy
  of the first control-flow/memory-safety-critical byte in the value-set analysis's chain table
  and `108` bytes shy of the zero-page index byte); during normal screen/area initialization,
  `145` bytes past the offset byte, unchanged across all search steps.
- **Object-slot scan (highest slot index written and what was written):** slot index `5` (one
  slot past the five-slot table), writing the overflowed active flag into the adjacent sixth
  flag byte, slot-5 coordinates into the adjacent coordinate entries, and the boss enemy type
  into the power-up type byte on the following step (confirmed on the console in two levels).
  Slot index `6` and the unused gap byte between slot 5 and the enemy-type array remained zero
  on every step (`0` writes observed).

### Chain-by-chain results (value-set analysis chains and object-slot scan)

*(Every step count below is Round 3 search effort on L; per-chain addresses, parameter files,
and campaign logs are in the private notes.)*

| Chain | Mechanism (in words) | Steps spent | Result | Best reached / observation |
|---|---|---:|---|---|
| **Chain 1** | Display-buffer overflow into second-buffer offset, overwriting the vine counter/offset to write onto the live CPU stack in page 1 | 1,569,089,977 | **Partly realised** (Link 1 only) | Active-play second-buffer offset reached `65` (writes reaching `66` bytes past the offset, confirmed on console), `22` bytes short of the vine counter; never aligned a status-header low byte or block-write low byte onto the second-buffer offset, and zero live-stack writes occurred. |
| **Chain 2** | Display-buffer overflow into second-buffer offset, overwriting the block-bump slot index to wrap zero-page writes into object/engine dispatch indices and jump outside ROM | 1,569,089,977 | **Partly realised** (Link 1 only) | Same shared root as Chain 1: active-play writes stopped `108` bytes short of the block-bump slot index; the slot index never exceeded its normal bound (`1`) and zero out-of-ROM dispatches occurred. |
| **Chain 3** | Display-buffer overflow into second-buffer offset, overwriting the metatile-write pointer/offset to corrupt warp-zone control or an enemy dispatch table index | 1,569,089,977 | **Partly realised** (Link 1 only) | Same shared root: active-play writes stopped `98` bytes short of the metatile-write fields; zero novel writes to warp control or enemy dispatch indices from this mechanism. |
| **Chain 4** | Display-buffer overflow into second-buffer offset, overwriting the extra horizontal scroll byte to exceed the scroll speed bound | 1,569,089,977 | **Partly realised** (Link 1 only) | Same shared root: active-play writes stopped `31` bytes short of the extra scroll byte; never overwritten by either display buffer. |
| **Chain 5** | Display-buffer overflow in castle levels, overwriting the boss slot index to trigger an early mode-task advance during bridge collapse | 100,500,392 | **Not reached** | Dedicated search across all eight castles pushed the castle first-buffer offset from `41` to `42` bytes — still `22` bytes short of spilling into the second-buffer offset; zero active-play spillover occurred in any castle. |
| **World 1-1 addendum recipe** | Aligning simultaneous score popups, block-bounce finishes, and the three-frame scrolling window in World 1-1 to trigger Chains 1–4 | 167,807,503 | **Not reached** | Guided beam and coverage-guided search reached three simultaneous active score-popup slots in World 1-1, but because they spawned on different frames the first-buffer offset never exceeded `52` bytes (`12` bytes short of overflowing into the second buffer). |
| **Object-slot scan** | Unbounded scan past all five occupied enemy slots when a two-slot object spawns, aiming past slot 5 into the enemy-type array or player state | 102,487,034 | **Partly realised** (slot 5 only) | Slot 5 overwrite (sixth flag byte, slot-5 coordinates, and power-up type byte) confirmed on the console in two castles; dedicated search across all castles with power-up blocks never reached slot 6 (the gap byte stayed zero on every step). |

*(Note: Chains 1–4 share the same Link 0/1 root and were targeted jointly across Campaigns
N1-A, N1-B, C1–4-B, C1–4-FLAG, C1–4-W11, N4-Broad, N5, N6, N7, and targeted beam/phase sweeps;
the step count above sums the campaigns covering Chains 1–4.)*

### Round 3 oracle and detector counts (`1,772,077,403` steps)

| Oracle / detector | Round 3 hits | Notes |
|---|---:|---|
| Theorem R1: PC outside `$8000..$FFFD` | **0** | Zero across all `3,480,266,442` R1-checked steps (Rounds 2–3). |
| Theorem R1: I flag clear | **0** | Zero across all `3,480,266,442` R1-checked steps. |
| Theorem R1: `BRK` executed | **0** | Zero across all `3,480,266,442` R1-checked steps. |
| Theorem R1: RMW at `$4016` | **0** | Zero across all `3,480,266,442` R1-checked steps. |
| Unofficial opcode | **0** | Zero across all `3,993,115,992` steps (Rounds 1–3). |
| Unmatched return address (`RTS`/`RTI`) | **0** | Every return matched a call-pushed frame across all `1,754,088,293` novelty steps. |
| Live CPU stack write (above stack pointer / upper page 1) | **0** | Zero non-push writes above the stack pointer or in the upper 160 bytes of page 1. |
| Non-push page-1 write below stack pointer outside corpus | **13,700** (2 sites) | Benign normal lower-page-1 array writers hitting two array slots (>210 bytes below stack pointer) absent from the speedrun corpus (Campaign N4-Broad). |
| Watched byte from writer outside corpus | **1,538** (1 site) | Benign normal game-over/title-reset writer zeroing the world byte (speedruns never lose all lives; Campaigns N4-Broad and N7). |
| End condition faster than record (`< 17,826` frames) | **0** | `7,002` `goal` hits in N4-Broad were legitimate endings far past the record. |
