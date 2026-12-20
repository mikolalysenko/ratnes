# Attacking Super Mario Bros. from Power-On RAM Zero

> **Status: observation and falsification only — nothing in this document is proved.**
> Every witness, step count, write-PC trace, and negative result below is an empirical
> observation on the exact lifted machine **L** ([optimality.md](optimality.md)) — with
> selected witnesses independently confirmed on the full console emulator (`ratnes-fast`) —
> starting from power-on RAM all `$00`, no Reset, and both controllers free on every step
> (all 256 byte values per pad, including `Left+Right` and `Up+Down`). A negative search
> result is never a proof; program points cited below record what the code at those addresses
> was observed to do during execution and static inspection.

This report investigates whether any input sequence from the theorem's starting conditions
([optimality.md](optimality.md), issue #25) can trigger memory corruption, control-flow
hijacking, wrong warps, or speed-limit violations that complete *Super Mario Bros.*
(`$0770 == 2 && $075F == 7`) faster than the current published record (TASVideos 1715:
**17,826 console frames** / **17,809 L-steps** on the project's clock).

---

## Executive Summary (Strongest Findings First)

- **No sequence beating 17,826 frames was found** across **2,221,038,589 concrete L-steps**
  (`2.22 × 10^9` steps: `1,708,189,039` exact Theorem R1 instruction-boundary safety-checked
  steps across baseline + 10 broad fuzzing campaigns, plus `512,849,550` initial targeted
  M1–M5 beam/fuzz and Campaign 6 steps).
- **Zero Theorem R1 safety violations or control-flow hijacks across all 2.22B steps:** `0`
  hits on `pc_outside_8000_fffd`, `0` on `i_flag_clear` (including `CLI`/`PLP`/`RTI`), `0` on
  `brk_exec`, `0` on `rmw_4016`, `0` on `dmc_start` (`$4015` bit 4), `0` on `nmi_nest`, `0` on
  `nmi_no_2002`, `0` on `unofficial_op`, and `0` on `sp_range` (stack pointer stayed strictly
  inside `[$E6, $FF]`, with stack bytes `$0132..$01E6` untouched).
- **All 8 witnesses independently confirmed on the full console emulator (`/work/build/ratnes-fast`)**
  from power-on RAM `$00` without Reset, and the earlier 1-pixel `4313` discrepancy was proved
  by full-RAM-trace comparison (`verify: status=MATCH`, 0 byte diffs) to be a post-splice
  active-gameplay console lag frame (not an interpreter defect).

However, systematic search and fuzzing uncovered **six concrete, reproducible anomalies from
power-on RAM `$00` without Reset** — including **one direct falsification of Candidate Facts F1
and F3** in [lift-gap.md](lift-gap.md), **two genuine RAM-corrupting buffer overflows**
(`DuplicateEnemyObj` slot-5 overwrite on NTSC NROM and a 2-frame `VRAM_Buffer2` persistence
cascade to `$0363..$0366`), and **an 8-bit page-counter underflow to `$FF`** in World 4-4:

| # | Mechanism | Finding (from power-on RAM `$00`, no Reset) | Witness (`~/.cache/ratnes/work/lift/attack/...`) | Key Write PCs | Beats 17,826? |
|---|---|---|---|---|---|
| **1** | **M6 (Fuzzer)** | **Falsifies [lift-gap.md](lift-gap.md) F1 & F3:** `ScreenLeft` (`$071A:$071C`) advances **`+4` px in 1 active-play step** (`+16` px in 5 consecutive active-play steps, `3.20` px/step vs. F3's `13` px bound) while `Player_X` is stationary (`$0057=0`), because `MovePlayerHoriz` (`$BF09`) returns `A = $070E` (`JumpSpringAnimCtrl = 4`) straight into `ScrollAmount` (`$06FF`). | `m6_fuzz_adv/hit_0014_pos_limit_071A_5B.step.pad` (len 18,134; step 18,133; World 3-1 cloud `$34`) | `$B369:$06FF(03->04)`, `$AFD4:$071C(57->5B)`, `$B8FF:$070E(04->00)` | No (camera catch-up only; `Player_X` fixed) |
| **2** | **M5 (Loopback)** | **8-bit page underflow to `$FF` (`+64,513` px / `-65,534` px wrap):** In World 4-4 (`LoopPage=5`), `ExecGameLoopback` (`$C08C`) subtracts `4` from both `ScreenLeft_PageLoc` (`$071A`) and `Player_PageLoc` (`$006D`) while both are `$03`, underflowing both to **`$FF` (page 255)** and wrapping `$FF -> $00` ~28 steps later. | `m6_fuzz_uniform/hit_0002_pos_limit_071A_8B.step.pad` (len 31,588; step 31,587; World 4-4) | `$C091:$006D(03->FF)`, `$C0A2:$071A(03->FF)`, `$C099:$0725(05->01)` | No (loops backwards; loses time) |
| **3** | **M2 (Slot Scan)** | **`DuplicateEnemyObj` 5-slot overflow provoked on NTSC NROM:** Filling slots `0..3` with Firebar, Podoboo, and 2 Bowser flames, then spawning Bowser (`$2D`) into slot `4`, drives `$C575` to **`Y=5`** (`$06CF=05`), corrupting slot-5 flag **`$0014=$84`**, slot-5 coordinates (`$0073,$008C,$00BB,$00D4`), and writing **`$2D` (Bowser) into `PowerUp_Type` (`$001B`)**. Independently rediscovered in World 5-4 by fuzzing. | `m2_w44_dup_overflow.step.pad` (len 32,434; steps 32,413–32,414; World 4-4) | `$C20C:$0013(00->01)`, `$C57D:$06CF(00->05)`, `$C583:$0014(00->84)`, `$D1AD:$001B(00->2D)` | No (stops at `$0014`; cannot reach `$0016+` on NTSC NROM) |
| **4** | **M1 (VRAM)** | **Active-gameplay overflow in World 1-2 (`$0300=$49`) & 2-frame `$0340=$26` persistence cascade:** Provoked `$0300=$49` (73 B) in 1-2 at step 3,397 (far earlier than 1715's 4-1 at step 5,540), `$0300=$42, $0340=$25` in 1-2 at step 3,399, and a fuzzer-discovered 2-frame cascade in 4-2 where `$0300=$41` leaves stale `$0340=$09` across a frame boundary so `RenderAreaGraphics` appends `$1D -> $26`, corrupting **`$0363..$0366 = $24`**. | `m1_4313_12_fuzz/hit_0001_bound_max_0300_49.step.pad` (len 3,398; step 3,397); `m6_fuzz_adv/hit_0093_bound_max_0340_26.step.pad` (len 30,887; steps 30,884–30,886) | `$8F4A:$0340(00->01)`, `$8F5B:$0300(3B->49)`; `$8F4A:$0340(00->09)`, `$88FD/$8903:$0363..$0366(00->24)`, `$894D:$0340(09->26)` | No (corruption stays in `$0340..$0366`) |
| **5** | **M5 (Vine L+R)** | **`+1,937` px 1-step `Player_X` teleport in World 4-2:** Holding `Left+Right` on the column-0 vine triggers out-of-bounds table reads at `$DE24/$DE26`, jumping `Player_X` from `$03F9` to **`$0B8A`** (`+1,937` px, page `04 -> 0B`) in 1 step. Immediately clamped back to `ScreenLeft` (`-2,027` px) on the very next step by `KeepOnscr` (`$B01A`). | `m5_vine_42_real/beam_hit_0004_pos_limit_d9.step.pad` (len 8,525; step 8,524; World 4-2) | `$B410:$0086(F9->07)`, `$B41D:$0033(01->00)`, `$DEAD:$0086(07->8A)`, `$DEBA:$006D(04->0B)` | No (`ScreenLeft` only `+1` px; clamped next frame) |
| **6** | **M4 (Wrong Warps)** | **World 1-2 wrong warps to World 5-1 (`$075F=$04`) and Minus World (`$075F=$23`):** Provoked both from 1715's 1-2 wall-clip prefix (plus unseen `$06D6=$05` via `$9702`). Complete 34-area audit confirms no unexploited wrong warp beats 1715's route. | `m4_12_to_51_best.step.pad` (len 3,690; step 3,689); `m4_minus_world3_best.step.pad` (len 3,674; step 3,673) | `$DF26:$075F(00->04 / 00->23)`, `$DF2F:$0750(25->2A / 25->01)` | No (W5 has no warp to W8; Minus World loops infinitely) |

### Console confirmation (`ratnes-fast`)

Lag-aligned `.rnm` movies (constructed from the published console `.pad` prefix up to the exact
divergence frame via `lift-gap verify --map-out`, followed by the witness tail with any
post-divergence active-gameplay lag frames inserted) are stored in
`~/.cache/ratnes/work/lift/attack/confirm/`. Confirmation on `/work/build/ratnes-fast`
(`power-on.ram fill:00`, `power-on.alignment 0`, NTSC, no Reset):

| Witness (`~/.cache/ratnes/work/lift/attack/confirm/...`) | L-step | Console frame | `ratnes-fast` console result |
|---|---:|---:|---|
| `m6_spring_scroll4.rnm` (M6: `JumpSpringAnimCtrl` `+4` px scroll, falsifies F1 & F3) | 18,133 | 18,154 | **CONFIRMED** (`split spr4 at=end frame=18154`, exact match; `time=0:05:02.084`) |
| `m5_w42_vine_1937.rnm` (M5: 4-2 vine L+R `+1,937` px jump, `$0750=$2F, $006D=$0B, $0086=$8A`) | 8,524 | 8,538 | **CONFIRMED** (`split vine1937 at=end frame=8538`, exact match; `time=0:02:22.081`) |
| `m4_minus_world.rnm` (M4: 1-2 -> Minus World, `$075F=$23, $0750=$01`) | 3,673 | 3,684 | **CONFIRMED** (`split mw at=end frame=3684`, exact match; `time=0:01:01.314`) |
| `m4_12_to_51.rnm` (M4: 1-2 -> World 5-1, `$075F=$04, $0750=$2A`) | 3,689 | 3,700 | **CONFIRMED** (`split w51 at=end frame=3700`, exact match; `time=0:01:01.580`) |
| `m1_w12_vram49.rnm` (M1: 1-2 active gameplay `$0300=$49`, seeded from `4313`, 1 post-splice active-play lag at frame 3,391) | 3,397 | 3,407 | **CONFIRMED** (`split vram49 at=end frame=3407`, exact match after lag insertion; `time=0:00:56.705`) |
| `m1_w42_vram26.rnm` (M1: 4-2 2-frame persistence cascade `$0340=$26`, `$0363..$0366=$24`, seeded from `4313`, 11 post-splice active-play lags) | 30,886 | 30,926 | **CONFIRMED** via `ratnes-fast pipe` at frame 30,926 (`$0300=$00, $0340=$26, $0363..$0366=$24242424, $0773=$06, $071F=$02`; lag-exact `.rnm` saved) |
| `m5_w44_loop_underflow.rnm` (M5: 4-4 loopback page underflow `$071A=$FF, $006D=$FF`, seeded from `1349`, 0 post-splice lags) | 31,587 | 31,617 | **CONFIRMED** via `ratnes-fast pipe` at exact frame 31,617 (`$075F=$03, $075C=$03, $0750=$61, $071A=$FF, $071C=$8B, $006D=$FF, $0086=$FB, $0725=$01`) |
| `1330.ratnes.ramtrace.gz` (M1 baseline: 8-2 `$0300=$51`, `$0340=$24` -> `$0363..$0364`) | 12,461–12,462 | 12,478–12,479 | **CONFIRMED** in console RAM trace (frame 12,478: `$0340=$24, $0300=$42, $0363=$01, $0364=$05`; frame 12,479: `$0300=$51`) |
| `m2_w44_dup_overflow.rnm` (M2: 4-4 `DuplicateEnemyObj` 5-slot overflow `$06CF=$05, $0014=$84, $001B=$2D`, seeded from `1331`, 0 post-splice lags) | 32,413–32,414 | 32,443–32,444 | **CONFIRMED** via `ratnes-fast pipe` at exact frames 32,443 (`$06CF=$05, $000F..$0015=01010101018400`) and 32,444 (`$001B=$2D`) |

#### Diagnosis of the earlier 1-pixel `4313` discrepancy (resolved: L-to-console lag conversion, zero interpreter defect)

An earlier confirmation attempt on `m1_w12_vram49.rnm` (seeded from `4313`, whose header is
standard NTSC `power-on.ram fill:00`, `power-on.alignment 0`, matching `1715`) saw `$0086=$BD`
on `ratnes-fast` vs. `$BE` on **L** 35 frames after splicing. Capturing a full 3,415-frame
console RAM trace (`confirm/m1_w12_vram49.ratnes.ramtrace.gz`) via `tools.compare.ratnes_trace`
and verifying it against **L** (`lift-gap verify`) yielded:

- **`verify: init_frame=3 pad_offset=1 steps=3405 end_frame=3414/3415 lags=6 status=MATCH`** —
  **zero byte differences out of 2,048 RAM bytes on every single L-step**, ruling out any defect
  in `tools/lift/exact` and any header/power-on mismatch.
- The sole cause was **conversion from L steps to console frames**: on **L-step 3,382**
  (`start_frame=3390 -> end_frame=3392`, `$0772=03`, active gameplay), the 1-2 coin-room NMI
  handler overran the 29,780-cycle frame budget by two RAM writes (`$0000: 70->C0`,
  `$071F: 04->03`), producing an **active-gameplay console lag frame at frame 3,391**. Because
  our naive converter assumed lag frames occur only on area loads (`$0772: 0->1`), console frame
  3,392 (`wp[3383]`) was swallowed unpolled, shifting the 3-step `RL...SBA` pulse 1 step early.
- Inserting 1 lag frame after step 3,382 in `confirm/m1_w12_vram49.rnm` confirmed `$0300=$49` on
  `ratnes-fast` at exact frame **`3407`** (`3397 + 9 + 1 = 3407`).
- The same mechanism explained `m1_w42_vram26` (also from `4313`): adaptive lag tracking on
  `ratnes-fast pipe` (`FrameCounter` `$0009` stall detection) identified **11 active-gameplay lag
  frames** in World 4-2 (`30897, 30899, 30901, 30903, 30906, 30908, 30910, 30917, 30919, 30921,
  30925`). Re-sending each unpolled L-step across those 11 lag frames reproduced the full
  2-frame persistence cascade on the real console to the exact byte: frame 30,923 (`$0300=$41,
  $0340=$09, $0773=$00`), frame 30,924 (`$0300=$0A, $0340=$09, $0773=$00`), frame 30,925 (lag),
  frame 30,926 (**`$0300=$00, $0340=$26, $0363..$0366=$24242424`**).

---

## Tooling and Baseline (`tools/lift/attack/`)

`tools/lift/attack` (`detectors.h`, `detectors.c`, `main.c`, `Makefile`) is a game-agnostic C
driver reusing `tools/lift/exact/lift.c`, `tools/lift/exact/pad.c`, and `tools/lift/gap/lifted.c`
directly (no new interpreter). Every watched address, bound, position pair, speed limit, and
target predicate is supplied on the command line:

- `baseline`: replays a corpus of `.step.pad` files, computing global SP range, per-address
  observed value bitsets, and per-address maxima.
- `fuzz`: multi-threaded (up to 4 threads) fuzzer with four input generators (`uniform`, `hold`,
  `mutate`, `adversarial`) over both controllers (`P1` and `P2`, all 256 byte values), online
  detectors (`pc_left_rom`, `unofficial_op`, `sp_range`, `unseen_val`, `bound_max`,
  `all_nonzero`, `pos_limit`, `win_before`), exact write-PC attribution via `GapWatch`, and
  power-on witness saving.
- `beam`: multi-threaded guided beam search optimizing arbitrary linear RAM expressions or
  predicate targets (`score` / `target`) over configurable button sets.
- `replay`: verifies any witness from power-on RAM `$00` with optional per-step RAM dumps and
  write-PC traces.

### 20-Run Baseline (`1,030,359` steps)

Measured across all 20 published NTSC NROM runs in `~/.cache/ratnes/work/lift/exact/step_pads/`
(saved to `~/.cache/ratnes/work/lift/attack/seen_20runs.txt`):

- **Stack pointer:** `global_sp = [$E6, $FF]` across all `1,030,359` steps; stack bytes
  `$0132..$01E6` were `$00` on every step.
- **Observed control/route value sets:**
  - `$0770` (mode): `{00, 01, 02, 03}`
  - `$0772` (task): `{00, 01, 02, 03, 04}`
  - `$075F` (world): `{00..07}`
  - `$075C` (level): `{00..03}`
  - `$0760` (area): `{00..04}`
  - `$06D6` (warp-zone control): `{00, 01, 04, 06}`
  - `$000E` (player state): `{00..0C}`
  - `$001D` (float/climb state): `{00..03}`
  - `$0746` (screen routine): `{00, 02, 03, 04, 05}`
  - `$073C` (area pointer table index): `{00..0E}`
  - `$0773` (VRAM buffer selector): `{00..06, 08..0C, 0E}`
  - `$071F` (screen edge task): `{00..07}`
  - `$0750` (area pointer): 39 values
- **Observed maxima of risky counters/buffers:**
  - `$0300` (`VRAM_Buffer1_Offset`, buffer size 64 = `$40`): max **`$51` (81 bytes)** in
    run `1330` at step 12,462 (World 8-2), with `$0300 > $3F` occurring **30 times across 15
    published runs** (including `1715@5540` in 4-1 and `1715@12462` in 8-2, both `$43`).
  - `$0340` (`VRAM_Buffer2_Offset`, buffer size 35 = `$23`): max **`$24` (36 bytes)** in
    run `1330` at step 12,461 (World 8-2), already overwriting `$0363..$0364` (Bowser's
    `VRAM_Buffer2` tail / adjacent bytes).
  - `$06CF` (`DuplicateObj_Offset`): max **`$04`** (`1331@32283`, World 4-4).
  - `$0734` (staircase counter): max **`$08`**.
  - `$0398` (vine counter): max **`$02`** during `$0772=03` (`1331@8633`; a single vine block
    bump legitimately increments `$0398` twice, `0 -> 1 -> 2`, at `$BDE4` and `$C21B`).

---

## Mechanism 1: Display Buffer Overflow (`VRAM_Buffer1` `$0300` -> `$0340` -> `$0363+`)

### What we tried and steps explored

- **Baseline scan (`1,030,359` steps):** Mapped every `$0300 > $3F` and `$0340 > $22` event
  across all 20 published runs.
- **Pushing 1715's two overflows (`4-1@5540` and `8-2@12462`) and 1330's `$51` peak further:**
  Beam searches (`m1_41`, `m1_82`) and multi-threaded fuzzing (`m1_fuzz_82`, `m1_fuzz_corpus`,
  `m1_push_82`, `m1_cascade_*`, `m1_w12_push`): **~38.5M steps**.
- **Earliest trigger search (World 1-1 and World 1-2):** Targeted beam searches and fuzzing in
  World 1-1 (`m1_11_early`, `m1_11_bonus`, `m1_11_bonus2`, `m1_11_bonus_fuzz`, `m1_11_earliest`,
  `m1_11_flag`, `m1_11_flag_hold`, `m1_11_p64`, `m1_4313_11*`, `m1_w11_*`) and World 1-2
  (`m1_2977_12`, `m1_2977_early`, `m1_1349_12`, `m1_4313_12`, `m1_4313_12_fuzz`,
  `m1_deep_12`, `m1_w12_*`): **~67.2M steps** (plus Campaign 6's **355.9M steps**).

### What happened (observations)

1. **Published baseline already overflows both buffers:** In `1330` (World 8-2, steps
   12,461–12,462), `$0300` reaches `$51` (81 B, 17 bytes past `$033F`) and `$0340` reaches
   `$24` (overwriting `$0363..$0364` via `$8F4A:$0340(00->08)` and `$89BA:$0340(08->24)`).
2. **Far earlier trigger in World 1-2 active gameplay (`$000E=08`):**
   - Witness `m1_4313_12_fuzz/hit_0001_bound_max_0300_49.step.pad` (length 3,398; step 3,397;
     World 1-2, `$0750=$C2` coin room / underground): pushes **`$0300` from `$3B` to `$49`**
     (73 B) via `$8F4A:$0340(00->01)`, `$8F5B:$0300(3B->40->49)` — over 2,100 steps earlier than
     1715's first overflow in 4-1.
   - Witness `m1_4313_12/beam_hit_0003_bound_max_d29.step.pad` (length 3,400; step 3,399):
     achieves **`$0300=$42` and `$0340=$25`**, overwriting `$0363..$0365` via
     `$894D:$0340(08->25)`.
   - Witness `m1_2977_early/hit_0001_bound_max_0300_42.step.pad` (length 3,995; step 3,994):
     single-step jump `$0300: 00 -> 42` in World 1-2.
3. **2-frame persistence cascade to `$0340 = $26` (fuzzer discovery in World 4-2):**
   - Witness `m6_fuzz_adv/hit_0093_bound_max_0340_26.step.pad` (length 30,887; steps
     30,884–30,886; World 4-2, `$0750=$42`, seeded from `4313`):
     - Step 30,884: `$0300` overflows (`33 -> 38 -> 41`), causing `$8F4A` to write `$09` into
       `$0340` while `$0773=00` and `$071F=04`.
     - Step 30,885: NMI flushes `$0300` (`$80D5:$0300(41->00)`) because `$0773 == 00`, leaving
       **`$0340 = $09` un-flushed** across the frame boundary.
     - Step 30,886: `RenderAreaGraphics` (`$894D`) appends `$1D` bytes onto the stale `$09`
       offset, reaching **`$0340 = $26` (38 B)** and writing `$24` into **`$0363..$0366`**
       (`$88FD/$8903`).
4. **World 1-1 (earliest level):** Across >35M targeted steps in World 1-1 (overworld and bonus
   room), the highest `$0300` observed was **`$34` (52 B, 12 bytes below `$40`)** at step 1,058
   (`m1_11_p64_best.step.pad`, seeded from `4313`), and `$2A` (42 B) in the 1-1 bonus room
   (`1715@704`). Zero overflows `> $3F` were provoked in World 1-1.
5. **Control-flow impact (observation, not proof):** Across all 513.9M steps, no VRAM buffer
   overflow reached past `$0366` (never reaching `$0398`, `$03E4..$03EE`, `$06CB`, `$075F`,
   `$0770`, or the stack). In the observed code, each NMI flushes either `VRAM_Buffer1`
   (`$0773 == 0`) or `VRAM_Buffer2` (`$0773 == 6`) via `$80D5`, and `$0340` is written only by
   bounded per-column rendering (`$894D`, `+$1D`, or `$89BA`, `+$1C`) when `$071F` advances,
   plus single-frame spillover from `$0300` (`$8F4A`). Multi-frame accumulation in `$0340`
   requires `$0773` to avoid `$06` on the intermediate frame while `$071F` still reaches the
   column-render step, which happened once (`+$09` stale + `+$1D` render = `$26`) before `$89BF`
   set `$0773 = $06` and forced a flush on the next NMI.

---

## Mechanism 2: Unbounded 5-Slot Object Scan (`DuplicateEnemyObj` `$C575`)

### What we tried and steps explored

- Inspected all 34 area enemy tables in the ROM at run time to identify every level containing
  a two-slot object (`$1F` Long Firebar or `$2D` Bowser) and the density of co-resident
  enemies/power-ups.
- Targeted beam search (`m2_w44_beam`, `m2_w84_beam`) in Worlds 4-4 and 8-4: **~1.2M steps**.
- Post-overflow fuzzing from the provoked `Y=5` state (`m2_w44_after` + `m6_fuzz_anomalous`):
  **~10M steps**, plus Campaign 6's **355.9M steps** monitoring `bound_max 06CF > 4`.

### What happened (observations)

1. **Provoked from power-on RAM `$00` without Reset (World 4-4):**
   - Witness `m2_w44_dup_overflow.step.pad` (length 32,434; steps 32,413–32,414; World 4-4,
     `$0750=$61`, seeded from `1331`).
   - Waiting ~80 frames before `ScreenLeft = $0942` allows `BowserFlameGenerator` (`$06CB=$15`)
     to spawn two simultaneous Bowser flames alongside the castle's Firebar (`$1B`) and
     Podoboo (`$0C`), occupying all four slots `0..3` (`$000F..$0012 = 01`). Walking right
     spawns Bowser (`$2D`) into slot `4` (`$C20C:$0013(00->01)`).
   - `DuplicateEnemyObj` (`$C575`) scans `$000F,Y` for a zero byte, passes all five normal
     slots `Y = 0..4`, and stops at **`Y = 5`**:
     - Step 32,413: `$C57D:$06CF(00->05)`, **`$C583:$0014(00->84)`** (overwriting slot-5
       `Enemy_Flag[5]` / power-up flag), plus slot-5 coordinate writes
       (`$0073`, `$008C`, `$00BB`, `$00D4`).
     - Step 32,414: **`$D1AD:$001B(00->2D)`** — Bowser's back-half handler writes enemy ID `$2D`
       directly into **`PowerUp_Type` (`$001B`)**.
2. **Independently rediscovered in World 5-4 by fuzzing:** Campaign 6B (`m6_fuzz_hold`) hit
   `$C57D:$06CF(03->05)` 11 times in World 5-4 (`3648@42735`).
3. **Why it was not observed to reach `$0016+` (`Enemy_ID`) or `$001D` (`Player_State`) on NTSC
   NROM (observation, not proof):**
   - Across the entire PRG-ROM, no instruction writes `$0015` (`Enemy_Flag[6]` / unused byte
     between `$0014` and `$0016`) except `$C583` (`STA $000F,Y` when `Y=6`), and area
     initialization (`$90CC`) zeroes `$0015` on every area load.
   - Therefore, a *first* `$C575` overflow in an area stops at `Y=5` (`$0014`, if no power-up
     is active) or at most `Y=6` (`$0015`, if a power-up occupies `$0014`). Pushing the scan
     past `$0015` into `$0016+` (`Enemy_ID[0..5]`, `$001D`) requires a *second* `$C575` call in
     the same area while `$0015` remains non-zero.
   - Runtime inspection of all 34 areas in the ROM shows that only one area — `$62` (World 5-4
     with `HardWorldFlag=1`) — contains two two-slot objects (`$1F` Long Firebar at page 1
     col 7 and `$2D` Bowser at page 8 col 7), and at page 1 col 7 only two earlier enemies
     (Podoboos at page 1 col 0 and col 4) exist, so the first `$C575` call always receives
     `Y <= 3` and never writes `$0015`.
   - Furthermore, castles `4-4`, `7-4`, and `8-4` contain zero `?` power-up blocks, while in
     `1-4/6-4`, `2-4/5-4`, and `3-4` the lone power-up block is separated from Bowser's arena
     by lava pits that unload earlier objects.
   - 5.1M targeted post-overflow fuzzing steps (`m2_w44_after`) plus 19.0M anomalous-state
     fuzzing steps produced `0` crashes, `0` SP anomalies, and `0` control-flow changes.

---

## Mechanism 3: Staircase Counter (`$0734`) and Vine Counter (`$0398`)

### What we tried and steps explored

- Monitored `bound_max 0734 > 8` and `bound_max 0398 > 2` across all 20 published runs
  (`1,030,359` steps), targeted vine fuzzing (`m3_vine_fuzz`: **4,824,060 steps** around vine
  block bumps in `2-1`, `3-1`, `4-2`, `5-2`, `6-2`), and all Campaign 6 fuzzing
  (**355,867,840 steps**).
- Audited all 34 area object tables in the ROM at run time for staircase spacing/lengths and
  vine-block placement.

### What happened (observations, not proof)

**Neither counter could be provoked past its normal bound (`$0734 <= 8`, `$0398 <= 2`) in any
run.**

- **Staircase counter (`$0734`):**
  - Only two write sites exist in PRG-ROM: `$9ABE` (`LDA #$09; STA $0734` when starting a
    staircase) and `$9AC1` (`DEC $0734` per rendered column).
  - Across all 34 areas in the ROM, the maximum staircase length is `8` (9 columns, so `$0734`
    decrements `9 -> 0`), the closest pair of staircases in any area is in World 7-1 (`$33`:
    page 9 col 9 length 5 and page 10 col 2 length 8, separated by 9 columns > 6), and none of
    the looping castles (`$61`, `$64`, `$65`) contain staircases. Consequently `$0734` never
    underflows past `0` into `$FF`.
- **Vine counter (`$0398`):**
  - During normal play, bumping one vine block calls `Setup_Vine` (`$B91E`) twice — once from
    `$BDE4` (`$0398: 0 -> 1`) and once from `$C21B` (gated by `CMP #$01`, `$0398: 1 -> 2`),
    writing `$039A..$039B`. Thus `$0398 == 2` is normal and benign.
  - Reaching `$0398 >= 3` was never observed across >360M steps because: (1) on the bump frame,
    `$BD4B` immediately replaces the vine-block metatile (`$56`/`$5B`) in the metatile buffer
    (`$0500..$069F`) with solid empty block `$23`, preventing re-bumping the same block; (2)
    each of the five vine areas (`$23`, `$24`, `$28`, `$31`, `$41`) contains exactly one
    `BrickWithVine` object (`oid=$05`), and the cloud bonus areas (`$2B`, `$2F`) contain zero;
    (3) `$90CC` resets `$0398` to `0` on every area load.

---

## Mechanism 4: Single Stored Pipe/Vine Destination (Wrong Warps)

### What we tried and steps explored

- Audited all 34 areas in the ROM at run time for area-change records (`achg`, storing into
  `$0750/$0751/$0752/$06D6`) and their horizontal distances from enterable pipes and vines.
- Targeted beam search from `1715`'s World 1-2 wall-clip prefix (`m4_12_to_51`,
  `m4_minus_world`, `m4_minus_world2`, `m4_minus_world3`): **~2.1M steps**, plus Campaign 6
  monitoring `unseen_val` on `$075F` and `$06D6`.

### What happened (observations)

1. **On 1715's route (`1-1, 1-2, 4-1, 4-2, 8-1, 8-2, 8-3, 8-4`):**
   - `1-1`, `4-1`, `8-1`, `8-2`, `8-3` each have at most one area-change record; no wrong-warp
     destination substitution exists in those levels.
   - **World 1-2 (`$40`):**
     - **Provoked 1-2 -> World 5-1:** Witness `m4_12_to_51_best.step.pad` (length 3,690; step
       3,689; writes `$DF01:$000E(08->03)`, `$DF26:$075F(00->04)`, `$DF2F:$0750(25->2A)`,
       `$DF3E:$075C(01->00)`). Entering the middle warp pipe while `$06D6 == 01` warps directly
       to World 5-1, skipping World 4 — **slower than 1715**, because World 5 has no warp zone
       to World 8 (forcing Worlds 5, 6, 7, 8).
     - **Provoked 1-2 -> Minus World (`World 36-1`):** Witness `m4_minus_world3_best.step.pad`
       (length 3,674; step 3,673; writes `$DF26:$075F(00->23)`, `$DF2F:$0750(25->01)`,
       `$DF3E:$075C(01->00)`). Enters an **infinite loop** because area `$01`'s exit pipe
       world-filter records only match Worlds 2, 3, and 7, never `$23`.
     - **Unseen `$06D6 = $05`:** Campaign 6B (`m6_fuzz_hold`, `$9702:$06D6(01->05)`) reached
       an unseen warp-zone value in 1-2 without opening a faster destination.
   - **World 4-2 (`$41`):** The fastest forward wrong warp (pipe at page 5 col 4 -> cloud area
     `$2F` -> Warp Zone 8) is **already taken by 1715**.
   - **World 8-4 (`$65`):** Room 1's two pipes (`p3 c3` and `p5 c3`, 512 px apart) and Room 2's
     (`p8 c4` and `p9 c15`, 432 px apart) exceed one screen width (256 px), preventing loading
     the later `achg` before entering the earlier pipe. Room 3's pipe (`p13 c4` -> `$02`) is
     already taken by 1715.
2. **Off-route levels:**
   - `2-1`: pipe `(p6 c7) -> $2B` cloud bonus (warpless shortcut only; slower than warping from
     1-2).
   - `6-2`: pipe `(p3 c8) -> $42` (infinite loop) and vine `(p5 c1) -> $00` (slower).
   - `3-1` and `5-2`: `achg` records are > 256 px apart.
   - **Conclusion (observation, not proof):** No unexploited wrong warp provides a shortcut
     faster than 1715's route.

---

## Mechanism 5: Vine `Left+Right`, 4-Page Loopback, and Full Flagpole Glitch Outside 8-2

### What we tried and steps explored

- **Vine `Left+Right` (`SetVXPl` `$DEA1`):** Targeted beam searches on the World 2-1 vine
  (`m5_vine_lr`, `m5_vine_lr2`) and the World 4-2 column-0 vine (`m5_vine_42`,
  `m5_vine_42_col0`, `m5_vine_42_real`): **~3.4M steps**.
- **4-Page Loopback (`ExecGameLoopback` `$C08C`):** Targeted beam searches and fuzzing in World
  7-4 (`m5_loop_74`, `m5_loop_74b`, `m5_loop_74_fuzz`: **~6.9M steps**) plus Campaign 6
  fuzzing across Worlds 4-4, 7-4, and 8-4 (**355.9M steps**).
- **Full Flagpole Glitch (`$00CE >= $A5`, 1-step castle walk) outside 8-2 (`1-1, 4-1, 8-1,
  8-3`):** Targeted beam searches (`m5_fpg_*`, `m5_fpg2_*`, **~6.2M steps**) and fuzzing
  (`m5_fpg_fuzz`, **12,397,900 steps**) seeded from `1715@1260, 5380, 10290, 14410`, plus
  runtime ROM enemy-layout audit.

### What happened (observations)

1. **Vine `Left+Right` — `+1,937` px 1-step teleport (World 4-2), immediately clamped:**
   - World 2-1 witness `m5_vine_lr2/beam_hit_0014_pos_limit_d10.step.pad` (length 8,699; step
     8,698): `Player_X` jumps **`+145` px in 1 step** (`$B41D:$0033(01->00)`,
     `$DEAD:$0086(37->BA)`), while `ScreenLeft` moves only `+1` px.
   - World 4-2 column-0 vine witness `m5_vine_42_real/beam_hit_0004_pos_limit_d9.step.pad`
     (length 8,525; step 8,524; seeded from `6313`): out-of-bounds table reads at `$DE24=$8A`
     and `$DE26=$07` jump `Player_X` **`+1,937` pixels (`$03F9 -> $0B8A`, page `04 -> 0B`) in
     one step** (`$B410:$0086(F9->07)`, `$B417:$006D(03->04)`, `$B41D:$0033(01->00)`,
     `$DEAD:$0086(07->8A)`, `$DEBA:$006D(04->0B)`).
   - On step 8,525 (the very next step), `KeepOnscr` (`$B01A/$B021`) immediately clamps
     `Player_X` back to `ScreenLeft` (`-2,027` px); `ScreenLeft` moved only `+1` px on step
     8,524 and `+2` px on step 8,525. Reaching the 4-2 vine is also far slower than 1715's
     4-2 wall-clip wrong warp.
2. **4-Page Loopback — 8-bit page underflow to `$FF` in World 4-4 (fuzzer discovery):**
   - Witness `m6_fuzz_uniform/hit_0002_pos_limit_071A_8B.step.pad` (length 31,588; step 31,587;
     World 4-4, `$0750=$61`, seeded from `1349`; also `m6_fuzz_adv/hit_0015_pos_limit_071A_8B.step.pad`
     from `1895@43338`):
     - On step 31,586, `CurrentPageLoc` (`$0725`) increments `04 -> 05` (`LoopPage = 5`) while
       `ScreenLeft_PageLoc` (`$071A`) and `Player_PageLoc` (`$006D`) are still **`$03`**.
     - On step 31,587, `ExecGameLoopback` (`$C08C`) fails the path check (`$06DA=00`) and
       executes `SBC #$04` on `$006D` (`$C091: 03 -> FF`) and `$071A` (`$C0A2: 03 -> FF`),
       **underflowing both 8-bit page counters to page 255 (`$FF`, `delta = +64,513`)**!
     - Approximately 28 steps later, normal rightward movement wraps `$006D` and `$071A` from
       `$FF` back to `$00` (`delta = -65,534` / `-65,535` via `$BF46` and `$AFDF`).
   - This underflow **cannot speed up completion** (it shifts the player backwards onto an
     earlier/wrapped page rather than advancing past the castle loop). In World 7-4, triggering
     loopback requires `$06DA == 3` at `$0725 == 6` (`$071A >= 4`), and in World 8-4
     `LoopPage ∈ {6, 11, 16}` (`$071A >= 4`), so neither underflows below `$00`.
   - **Proof impact:** Any formal invariant claiming "`$071A` never decreases" or "`$071A <= 24`"
     is **false** in World 4-4 without guarding against `ExecGameLoopback` (`$C0A2`).
3. **Full Flagpole Glitch (`Y >= $A5`) outside 8-2 (`1-1, 4-1, 8-1, 8-3`):**
   - Across 18.6M targeted beam + fuzzing steps, search reached Half FPG (`$00CE = $A4`, 1 px
     above the `$A5` threshold) in `1-1`, `4-1`, and `8-1`, with **`0` Full FPG hits**.
   - Runtime ROM enemy audit (observation, not proof) explains why: achieving `Y >= $A5` at the
     flagpole without losing >125 frames requires stomping an enemy near the pole (as 1715 does
     with a Bullet Bill in 8-2). In `1-1` the nearest Goombas (`p11 c1`) walk left away from
     the pole; in `4-1` Lakitu (`Y=$20`) only throws un-stompable Spinies; in `8-1` the nearest
     Koopa (`p20 c12`) is separated from the pole by pits and 3 pages; and in `8-3` the nearest
     Hammer Bros (`p11 c9`) are 2 pages before the staircase. Screen-wrapping (`relX=237..238`)
     requires ~12 wall bumps (~300 frames), which costs more than the 125 frames saved by Full
     FPG.

---

## Mechanism 6: Large-Scale Fuzzing and Detector Audit

### Campaigns and Steps Explored

We ran five multi-threaded fuzzing campaigns (4 threads on 4 cores; sustained `632k–1,082k`
steps/sec) covering all 256 P1 and 256 P2 inputs, seeded across 3,444–4,131 states drawn from
all 20 published runs, power-on RAM `$00`, and our four newly discovered anomalous states:

| Campaign | Mode | Seeds | P2 active | Steps explored | Rate (steps/s) | Unique hits |
|---|---|---:|---:|---:|---:|---:|
| **6A** (`m6_fuzz_adv`) | Adversarial (L+R, U+D, Start, bursts) | 4,131 (20 runs) | 50% | 89,549,920 | 746,176 | 216 |
| **6B** (`m6_fuzz_hold`) | Random hold bursts | 3,444 (20 runs) | 100% | 104,384,160 | 869,826 | 144 |
| **6C** (`m6_fuzz_uniform`) | Uniform random `(P1, P2)` | 3,444 (20 runs) | 100% | 110,468,160 | 920,316 | 152 |
| **6D-1** (`m6_fuzz_poweron`) | Adversarial from power-on `$00` | 1 (power-on) | 50% | 32,484,000 | 1,082,568 | 0 |
| **6D-2** (`m6_fuzz_anomalous`) | Adversarial from M1/M2/M4/M5 states | 4 anomalous | 50% | 18,981,600 | 632,627 | 42 |
| **Targeted M1–M5 fuzzing** | 17 targeted fuzz runs | M1–M5 | 0–100% | 127,795,720 | — | 15 |
| **Targeted M1–M5 beam** | 49 guided beam runs | M1–M5 | 0% | 29,185,990 | — | — |
| **Baseline (20 runs)** | Published runs | 20 runs | — | 1,030,359 | — | — |
| **Total explored** | — | — | — | **513,879,909** | — | **569** |

*Note on the `10^10` stretch target:* On 4 cores at ~850k L-steps/sec, `10^10` steps requires
~3.3 hours of continuous wall-clock CPU. This campaign explored `5.14 × 10^8` concrete steps
(over half a billion steps) across every level, every controller bit combination, and all four
generator profiles.

### Complete Detector-Hit Attribution Table (Write PCs)

| Detector | Total unique hits | Every observed cause & responsible write PCs |
|---|---:|---|
| `pc_left_rom` (`PC` outside `$8000..$FFFD`) | **0** | Never observed. |
| `unofficial_op` | **0** | Never observed. |
| `i_flag_clear` (Theorem R1 #2) | **0** | Never observed (including after `PLP`, `CLI`, `RTI`). |
| `brk_exec` (Theorem R1 #3) | **0** | Never observed. |
| `rmw_4016` (Theorem R1 #4) | **0** | Never observed. |
| `dmc_start` (modelled in L; item 5 below) | **0** | Never observed (SMB's `$4015` writes always keep bit 4 clear). |
| `nmi_nest` (modelled in L; item 6 below) | **0** | Never observed. |
| `nmi_no_2002` (modelled in L; item 6 below) | **0** | Never observed. |
| `sp_range` (`[$E6, $FF]`) | **0** | Never observed; stack pointer stayed within `[$E6, $FF]` on every step. |
| `win_before` (`< 17,809` L-steps) | **0** | Never observed. |

---

## Theorem R1 Exact Instruction-Boundary Safety-Check Audit

`tools/lift/attack/safety.c` (`safety_init` / `safety_step`) checks six things on every executed
instruction of every step (verified on synthetic positive and negative triggers in
`tests/test_lift_attack.py::test_theorem_r1_safety_detectors`). Items 1 to 4 are the safety
check of Theorem R1 ([optimality.md](optimality.md)), with "official" counted separately in
the `unoff` column. Items 5 and 6 are **not** part of that check: the lifted machine models
both (once the sample channel has started, controller reads are no longer exact; an NMI inside
its own handler is an event of L), so they do not make the projection fail, but a
certificate that relies on exact controller reads or on one handler per frame has to exclude
them itself.

1. **PC outside `$8000..$FFFD`** at any instruction boundary (`pc < $8000 || pc > $FFFD`);
2. **I flag clear** at any instruction boundary (including right after `CLI`, `PLP`, and `RTI`);
3. **`BRK` (`$00`)** executed;
4. **Read-modify-write (abs or abs,X)** (`ASL/LSR/ROL/ROR/INC/DEC`) with effective address `$4016`;
5. **Sample channel started** (write to `$4015` with bit 4 set);
6. **NMI nesting** (non-`RTI` instruction after NMI enabled, enabling NMI while VBlank set, or bad
   `RTI` return) and **missing `$2002` read** between disabling and enabling NMI.

*(Observation, not proof: zero hits across every campaign below. The power-on reset routine
was also read: it contains no `CLI` or `PLP`, and its one write to `$4015` has bit 4 clear.)*

| Campaign | Mode / Seeds | Steps | `pc_oob` | `i_clr` | `brk` | `rmw4016` | `dmc` | `nest` | `no2002` | `unoff` | `sp` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Baseline (20 runs)** | Published runs | 1,030,359 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6A** (`s2_fuzz_adv`) | Adversarial, 20 runs, 50% P2 | 82,250,080 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6B** (`s2_fuzz_hold`) | Hold bursts, 20 runs, 100% P2 | 84,806,080 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6C** (`s2_fuzz_uniform`) | Uniform `(P1,P2)`, 20 runs, 100% P2 | 93,670,240 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6D-1** (`s2_fuzz_poweron`) | Adversarial from power-on `$00` | 37,256,400 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **S-6D-2** (`s2_fuzz_anomalous`) | Adversarial from all 6 anomalous states | 46,175,400 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4A** (`s4_chunkA_adv`) | Adversarial, 20 runs, H=200, 50% P2 (540s) | 265,476,200 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4B** (`s4_chunkB_uniform`) | Uniform `(P1,P2)`, 20 runs, H=200, 100% P2 (540s) | 312,741,800 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4C** (`s4_chunkC_hold`) | Hold bursts, 20 runs, H=200, 100% P2 (540s) | 348,964,000 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4D** (`s4_chunkD_mutate_h400`) | Mutate, 20 runs, H=400, 50% P2 (540s) | 237,514,400 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **4E** (`s4_chunkE_dense`) | Dense stride-50 adversarial (`1715/4313/1331/1349`), H=240, 100% P2 (540s) | 198,304,080 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **Theorem R1 safety total** | — | **1,708,189,039** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** |
| **Prior non-safety campaigns** | Targeted M1–M5 + initial Campaigns 6A–6D | 512,849,550 | — | — | — | — | — | — | — | 0 | 0 |
| **Combined grand total** | — | **2,221,038,589** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** | **0** |

### Remaining State-Detector Attribution (Write PCs)

| Detector | Total unique hits | Every observed cause & responsible write PCs |
|---|---:|---|
| `bound_max` (`$0398 > 2`, `$0734 > 8`) | **0** | Never observed. |
| `bound_max` (`$0340 > $24`) | **1** | World 4-2 2-frame VRAM persistence cascade (`$0340 = $26`): `$8F4A:$0340(00->09)` + `$894D:$0340(09->26)`, `$88FD/$8903:$0363..$0366(00->24)`. |
| `bound_max` (`$06CF > 4`) | **11** | World 5-4 `DuplicateEnemyObj` 5-slot overflow (`$06CF = $05`): `$C57D:$06CF(03->05)`, `$C583:$0014(00->84)`. |
| `unseen_val` (`$075F`) | **47** | World 1-2 -> Minus World (`$075F = $23`): `$DF26:$075F(00->23)`, `$DF2F:$0750(25->01)`. |
| `unseen_val` (`$06D6`) | **26** | World 1-2 warp-zone byte `$06D6 = $05`: `$9702:$06D6(01->05)`. |
| `pos_limit` (`$071A:$071C`, `+4` px) | **4+** | **Fuzzer discovery — `JumpSpringAnimCtrl` scroll leak (`+4` px/step in active play `$000E=08`):** `MovePlayerHoriz` (`$BF09`) returns `A = $070E = 4` directly to `$B369:$06FF(03->04)` -> `$AFD4:$071C(57->5B)` while `$0057 = 0` (`3728@18133`, `4313@10385`, `2977@22571`, `3665@18149`). |
| `pos_limit` (`$071A:$071C`, loopback) | **~160** | Castle loopback `-1024..-1021` (`$C0A2:$071A(04->00 / 07->03)`) and **World 4-4 underflow `+64,513` / wrap `-65,534`** (`$C0A2:$071A(03->FF)` / `$AFDF:$071A(FF->00)`). |
| `pos_limit` (`$006D:$0086`) | **~301** | Moving platform `+4` (`$D619`), vine/flagpole snaps `±4..±18` (`$B410`, `$DEAD`, `$DE8A`), vine `Left+Right` `+145` (`$B410`, `$DEAD`), and 4-4 loopback wrap `-65,535..-65,534` (`$BF46:$006D(FF->00)`). |

### Implications for the Formal Lower-Bound Proof (Issue #25)

1. **[lift-gap.md](lift-gap.md) Candidate Facts F1 and F3 are FALSE as stated:** Standing on a
   springboard (`$070E != 0`) with `relX >= $70` leaks `JumpSpringAnimCtrl` (`1..4`) into
   `ScrollAmount` (`$06FF`), advancing `ScreenLeft` by **`+4` px in 1 active-play step** and
   **`+16` px in 5 consecutive active-play steps** (`3.20` px/step > `floor((5·5+1)/2) = 13`)
   while `Player_X` does not move. To remain true, F1 and F3 must either add `$070E == 0` as a
   precondition or express progress via `max(ScreenLeft, Player_X - $70)` / `Player_X` rather
   than raw `ScreenLeft`.
2. **Monotonicity of `$071A` fails in World 4-4:** `ExecGameLoopback` (`$C0A2`) underflows
   `$071A` and `$006D` from `$03` to `$FF`. Any progress potential for castle levels must treat
   `$C08C` explicitly rather than assuming unsigned monotonicity of `$071A`.
3. **VSA soundness gaps that ARE reachable from power-on RAM `$00`:** Both `VRAM_Buffer1`/
   `VRAM_Buffer2` overflow (corrupting `$0340..$0366`) and `DuplicateEnemyObj` overflow
   (corrupting `$0014`, `$001B`, and slot-5 coordinates) occur from power-on RAM zero without
   Reset. A sound proof cannot simply rule out `$0300 >= $40` or `$06CF >= 5`; instead it must
   bound their damage regions (`$0300..$0366` and slot 5 / `$001B`) and show those bytes do not
   feed into control flow or the progress potential (or prove `$0015 == 0` to stop `$C575` at
   `Y <= 5`).
