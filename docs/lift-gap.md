# Measuring the Potential-to-Record Gap in Super Mario Bros.

> **Status: measurement and falsification only — nothing in this document is proved.**
> Every bound, phase duration, write-site table, and candidate invariant below is measured from
> console RAM traces of nine published runs and from adversarial beam search on the lifted
> machine **L** ([optimality.md](optimality.md)). A fact counts as proved only when a Rattle
> proof or checked certificate establishes it.
>
> **Correction, 2026-12-23: the potential `s5` (`16,398`) is refuted as it stands.** It passed
> the campaign of section 6, but inputs saved since then break it in real play, by up to
> `1,496` in a single step and mostly after the player has died
> ([what broke it](#what-has-broken-s5-since)). No faster run follows from that. The figures of
> `s0` to `s5` stay here as a record; they are neither a bound nor an estimate of one.

This study answers the sizing question for issue #25: how close does a coarse potential built
from simple invariants ("screen left edge advances at most *v* per step", "level changes wait
for the 21-step counter", "loading and animation stretches ignore the controller") come to the
fastest known run (TASVideos 1715, **17,826 frames** on the project's clock), and where — level
by level and stretch by stretch — does the remaining gap live?

## Method and Clock Definitions

### Exact lifted interpreter with write-PC tracing (`tools/lift/gap`)

`tools/lift/gap` implements a self-contained, game-agnostic lifted-machine interpreter
(`lifted.c`, `io.c`, `main.c`, `windows.py`) for any NROM (mapper 0) NES image whose work
happens in its NMI handler. It records:

- bit-for-bit validation against console `ramtrace-1` traces (`verify`),
- per-step backward-live RAM decision-step sweeps across all 256 P1 inputs and 256 P2 inputs
  (`decisions --live --both`),
- exact 6502 PC write sites for any watched RAM addresses (`writes --watch ... --summary-pos`),
- multi-trace window maxima for *k* = 1..256 (`windows`, `windows.py`),
- multi-threaded beam-search attacks against candidate speed limits (`attack`), and
- title-screen pre-Start sweeps (`title-sweep`).

Validated bit-for-bit against all nine console `ratnes` RAM traces (zero RAM mismatches across
all 296,000+ NMI steps):

| Run | Category | Console frames | Init frame | L-steps | Lag frames | Status |
|---|---|---:|---:|---:|---:|---|
| 1715 | warps (HappyLee) | 17,868 | 3 | 17,845 | 19 | MATCH |
| 1330 | warps (klmz) | 17,868 | 3 | 17,845 | 19 | MATCH |
| 1331 | warpless | 67,579 | 3 | 67,527 | 48 | MATCH |
| 1332 | warps, walkathon | 24,471 | 3 | 24,448 | 19 | MATCH |
| 4444 | minimum A presses | 37,524 | 3 | 37,499 | 21 | MATCH |
| 6313 | minimum presses | 20,916 | 3 | 20,893 | 19 | MATCH |
| 6555 | maximum score | 65,123 | 3 | 65,090 | 29 | MATCH |
| 6785 | minimum presses | 20,894 | 3 | 20,871 | 19 | MATCH |
| 6972 | warps, walkathon | 24,428 | 3 | 24,405 | 19 | MATCH |

*Re-verified 2026-12-20 with the fixed `tools/lift/gap/lift-gap` and `tools/lift/exact/lift-exact`
(both now report `INCOMPLETE` rather than `MATCH` or lag when a trace's final frame never
matches): all nine rows above stay `MATCH`.*

### Project clock: console frames vs. L-steps

Per [optimality.md](optimality.md), the project clock starts on the first frame/step that sees
Start and ends on the first frame/step reaching the end condition (victory mode in World 8),
**counting both ends inclusively**:

- **Console frames (run 1715):** Start first held on frame 40, victory reached at end of frame
  17,865 → `17,865 − 40 + 1 = 17,826` frames.
- **L-steps (NMI handler executions in L):** Start first seen on step 34 (0-based), victory
  reached on step 17,842 → `17,842 − 34 + 1 = 17,809` L-steps.
- **Difference (`17,826 − 17,809 = 17` lag frames):** Every single one of the 17 console lag
  frames after Start (numbered here by the RAM trace record, which is sampled at the vertical
  blank that ends a frame, before that blank's handler runs; in the movie's own zero-based
  frame numbers, used by [smb-tricks.md](smb-tricks.md) and
  [semantics-search.md](semantics-search.md), each is one higher: 42, 612, 926, ...; records
  41, 611, 925, 1943, 2442, 3813, 6041, 6540, 7219, 7770, 10812, 12955, 15056, 15794, 16231,
  16596, 17466) occurs on an area-load transition (1 lag frame per area load, 0 lag frames
  during gameplay). Because a lower bound on L-steps is also a sound lower bound on console
  frames (`console_frames = L_steps + lag_frames ≥ L_steps`), Section 3 reports gaps against
  **both** 17,809 L-steps and 17,826 console frames.

> **Clarification on [timing.md](timing.md):** `timing.md` observes that level-to-level console
> frame counts between area-init splits are not `0 (mod 21)` (e.g. `1 mod 21` and `12 mod 21`).
> Measurement explains both discrepancies completely: (1) area initialization occurs *before*
> the interim screen snaps to the 21-step grid, whereas active area-load completion lands at
> the exact same phase of the 21-step counter on **every** level of the route, making every
> load-to-load level duration in L-steps an **exact multiple of 21**; and (2) console frame
> counts add the 1–3 area-load lag frames inside each level.

---

## 1. Anatomy of the Fastest Run (TASVideos 1715)

### 1.1 Decision steps (controller 1 and controller 2)

On every step where the NMI handler polls controllers, it shifts `$4016` and `$4017` into four
raw joypad buffer bytes in RAM. On loading steps, those four buffer bytes are the *only* bytes
in RAM that differ across all 256 inputs on P1 or P2. Measuring distinct next states over
**backward-live RAM** along the trace (`lift-gap decisions --live --both`, ignoring those four
raw port buffers) gives exact branching:

- **Controller 2 (`$4017`):** matters on **only 9 steps** in the entire 17,845-step run —
  steps 26..34 (the interactive title screen, where P2 Start/Select mirrors P1, giving 3 total
  joint `(P1, P2)` outcomes: idle / Select / Start). On every step from step 35 through victory
  (step 17,842), **0 steps** depend on controller 2 (`p2_distinct == 1`).
- **Controller 1 (`$4016`), all 256 inputs vs. non-Pause (128 inputs with Start = 0):**
  During active non-play animations (pipes, post-goal animations, timer tally, grid wait), all
  movement buttons are ignored, *except* Start toggles Pause, freezing the 21-step counter
  while the seven-byte RNG continues stepping. We therefore report both strictly dead steps
  (`distinct == 1` across all 256 P1 inputs) and Pause-only steps (`distinct == 2` with Start,
  `distinct == 1` without Start).

| Level | Step range (init) | L-steps | Lags | Console frms | Dead (all 256) | Decision (all 256) | Pause-only | Dead (no Start) | Active play | P2 > 1 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| pre-Start | 0..33 | 34 | 2 | 36 | 26 | 8 | 0 | 26 | 8 | 8 |
| **1-1** | 34..1932 | 1,899 | 3 | 1,902 | 199 | 1,700 | 980 | 1,179 | 720 | 1 |
| **1-2** | 1933..3800 | 1,868 | 2 | 1,870 | 187 | 1,681 | 401 | 588 | 1,280 | 0 |
| **4-1** | 3801..6027 | 2,227 | 1 | 2,228 | 164 | 2,063 | 620 | 784 | 1,443 | 0 |
| **4-2** | 6028..7753 | 1,726 | 3 | 1,729 | 211 | 1,515 | 451 | 662 | 1,064 | 0 |
| **8-1** | 7754..10794 | 3,041 | 1 | 3,042 | 159 | 2,882 | 471 | 630 | 2,411 | 0 |
| **8-2** | 10795..12936 | 2,142 | 1 | 2,143 | 163 | 1,979 | 483 | 646 | 1,496 | 0 |
| **8-3** | 12937..15036 | 2,100 | 1 | 2,101 | 163 | 1,937 | 570 | 733 | 1,367 | 0 |
| **8-4** | 15037..17842 | 2,806 | 5 | 2,811 | 259 | 2,547 | 587 | 846 | 1,960 | 0 |
| **Total (Start..End)** | **34..17842** | **17,809** | **17** | **17,826** | **1,505** | **16,304** | **4,563** | **6,068** | **11,741** | **1** |

Of the 17,809 L-steps from Start to victory: **8.45% (1,505)** are completely dead, **25.62%
(4,563)** respond only to Pause, and **65.93% (11,741)** are active player-control decision
steps.

**Distribution of distinct live-RAM successors on decision steps (steps 34..17,842, all 256 P1 inputs):**

| Distinct successors | Count | Typical cause |
|---:|---:|---|
| 2 | 4,563 | Pause-only (non-play animations, tally, waits, spawn) |
| 3 | 53 | Title Start step (step 34: idle/Select/Start) + restricted play states |
| 4 | 4,460 | Midair (`{none/L+R, R, L}` + Pause) when the button edge-latch is overwritten |
| 5, 7, 8 | 128 | Midair/transition frames with extra jump/duck/B branch |
| 9 | 2,190 | Ground control (directions × B/A + Pause) |
| 10, 11 | 71 | Ground/pipe/turnaround frames |
| 13 | 4,120 | Midair with live A/B previous-button latch (`3 × 4 + 1`) |
| 14, 15, 16, 17, 18 | 719 | Ground/water active control with live previous-button latch (`12..16 + 1`) |

(Without Start/Pause, every count `k ≥ 2` shifts down by 1 except step 34.)

### 1.2 Phases per level

Behaviour is selected by five measured RAM bytes (addresses and exact selector values are kept
in the private work folder): the byte that selects the game's top-level mode (title, active
game, victory), the task byte within that mode (area init, screen load / interim wait, load
done, active), the screen-routine step counter, the player-state byte (spawn, horizontal pipe,
vertical pipe, flagpole slide, end-of-level walk, entrance, active player control), and the
end-of-level sub-task byte (post-flagpole walk, timer tally, post-tally / fireworks, grid wait,
advance to next level).

Summary of every phase kind observed in run 1715:

| Phase | Typical L-steps | Input matters? | What determines length |
|---|---:|---|---|
| Interim screen (initial / after warp) | 150..170 (+1L) | No (dead) | Phase of the 21-step counter (`150 + ((counter − 7) mod 21)`) |
| Interim screen (after flagpole) | 162 (+1L) | No (dead) | Fixed (post-flagpole wait always enters area init at one fixed phase) |
| Sub-area load (pipe/room switch) | 25 (+1L) | No (dead) | Fixed (`1 + 22 + 1 + 1`) |
| Level/pipe entrance | 1 / 17 / 96 / 334 | Pause only | Fixed per entrance type (`1` ground, `17` drop-in, `96` pipe rise, `334` underground walk-in) |
| Active gameplay | varies | Yes (active) | Player control + physics |
| Vertical pipe descent | 48 | 1st step + Pause | Fixed 48 L-steps |
| Horizontal pipe entry | 52 / 160 | 1st step + Pause | Fixed per pipe (`160` in the first level's bonus room, `52` in the last level's water room) |
| Flagpole slide | 0 (skip) / 61 | Pause only | Grab height (0 when the slide is skipped) |
| Post-flagpole walk | 126 (`1` with skip) | Pause only | Distance from goal to exit (`1` with the one-step skip; `112` after a full slide) |
| Game-timer tally | `T_rem + 1` (201..371) | Pause only | Leftover three-digit decimal game timer (`T_start − floor(play_steps / 24)`) |
| Post-tally / fireworks | 32 | Pause only | Fixed 32 when last timer digit avoids fireworks (0 fireworks in all 5 flagpole levels of 1715) |
| Grid wait | 106..126 | Pause only | Phase of the 21-step counter (`106 + counter_at_entry`, waiting for 6 wraps) |

Detailed per-level phase breakdown for run 1715 (from area init to next area init):

- **1-1** (`34..1932`, 1,899 L-steps + 3 lags): interim `150` (+1L) → spawn `2` → play#1 `368`
  → pipe down `48` → sub-load `25` (+1L) → drop-in `17` → bonus-room play#2 `111` → horiz pipe
  `160` → sub-load `25` (+1L) → pipe rise `96` → play#3 `240` → post-flagpole walk `126` →
  tally `371` (`T=370`) → post-tally `32` → grid wait `126` → level end `1`.
- **1-2** (`1933..3800`, 1,868 L-steps + 2 lags): interim `162` (+1L) → spawn `1` → walk-in
  `334` → sub-load `25` (+1L) → drop-in `17` → play `1,280` → warp pipe down `48` → `1` init.
- **4-1** (`3801..6027`, 2,227 L-steps + 1 lag): interim `163` (+1L) → spawn `2` → play `1,443`
  → post-flagpole walk `126` → tally `341` (`T=340`) → post-tally `32` → grid wait `118` → end
  `1`.
- **4-2** (`6028..7753`, 1,726 L-steps + 3 lags): interim `162` (+1L) → spawn `1` → walk-in
  `334` → sub-load `25` (+1L) → drop-in `17` → underground play#1 `588` → wrong-warp pipe down
  `48` → sub-load `25` (+1L) → entrance `1` → warp-zone play#2 `476` → warp pipe down `48`.
- **8-1** (`7754..10794`, 3,041 L-steps + 1 lag): interim `158` (+1L) → spawn `2` → play
  `2,411` → post-flagpole walk `126` → tally `201` (`T=200`) → post-tally `32` → grid wait
  `109` → end `1`.
- **8-2** (`10795..12936`, 2,142 L-steps + 1 lag): interim `162` (+1L) → spawn `2` → play
  `1,496` → one-step skip `1` → tally `339` (`T=338`) → post-tally `32` → grid wait `108` →
  end `1`.
- **8-3** (`12937..15036`, 2,100 L-steps + 1 lag): interim `162` (+1L) → spawn `2` → play
  `1,367` → flagpole slide `61` → post-flagpole walk `112` → tally `245` (`T=244`) → post-tally
  `32` → grid wait `117` → end `1`.
- **8-4** (`15037..17842`, 2,806 L-steps + 5 lags): interim `162` (+1L) → spawn `2` → first
  room play `524` (includes 1 castle loop) → pipe `48` + sub-load `25` (+1L) + rise `96` →
  second room play `267` → pipe `48` + sub-load `25` (+1L) + rise `96` → third room play `195`
  → pipe `48` + sub-load `25` (+1L) + rise `96` → fourth (underwater) room play `696` → horiz
  pipe `52` + sub-load `25` (+1L) + rise `96` → final room play `278` → victory `1`.

### 1.3 The 21-step grid ("frame rule")

Measured across all nine traces (~296,000 steps):

- **Master counter:** One countdown byte counts strictly `20, 19, ..., 1, 0, 20` with **0
  anomalies** across all 17,845 unpaused steps of 1715 (849 wraps `0 → 20`, every consecutive
  pair separated by exactly **21 L-steps**).
- **Dependent timer bank:** Twenty-one single-step timers decrement every step, while a
  fourteen-byte slow-timer bank decrements **exclusively** on steps where the 21-step counter
  wraps `0 → 20`.
- **Level-change gating:**
  - **Flagpole levels (`1-1`, `4-1`, `8-1`, `8-2`, `8-3`):** On entering the grid-wait stage,
    the game loads `6` into a slot of the slow-timer bank. That timer expires on the 6th wrap
    of the 21-step counter, taking `106 + counter_at_entry` steps (minimum `106`, maximum
    `126`). One step later area initialization starts, and the subsequent interim screen takes
    a fixed `161` L-steps, landing area-load completion at one fixed phase of the 21-step
    counter on every level.
  - **Warp-pipe levels (`1-2`, `4-2`) and title Start (`1-1`):** There is no post-goal grid
    wait; instead, the interim screen loads `7` into the screen-hold slow timer, which expires
    on the 7th wrap (`127 + counter_at_load` steps, minimum `127`), followed by 16 fixed draw
    steps — again landing area-load completion at the **exact same phase** of the 21-step
    counter on every level.
  - **8-4:** Touching the axe enters victory mode immediately (no grid wait).

| Transition | Goal touched (step) | Grid timer loaded (step, counter phase, count) | Next init (step) | Next load-done (step) | Wasted phase steps (of 0..20) |
|---|---:|---|---:|---:|---:|
| Title → 1-1 | 34 (Start) | s=41, phase 0, count 7 | 34 | 184 | **0** |
| 1-1 → 1-2 | 1,277 (flag) | s=1806, phase 20, count 6 | 1,933 | 2,095 | **20** |
| 1-2 → 4-1 | 3,753 (warp) | s=3808, phase 13, count 7 | 3,801 | 3,964 | **13** |
| 4-1 → 4-2 | 5,410 (flag) | s=5909, phase 12, count 6 | 6,028 | 6,190 | **12** |
| 4-2 → 8-1 | 7,706 (warp) | s=7761, phase 8, count 7 | 7,754 | 7,912 | **8** |
| 8-1 → 8-2 | 10,326 (flag) | s=10685, phase 3, count 6 | 10,795 | 10,957 | **3** |
| 8-2 → 8-3 | 12,456 (flag) | s=12828, phase 2, count 6 | 12,937 | 13,099 | **2** |
| 8-3 → 8-4 | 14,469 (flag) | s=14919, phase 11, count 6 | 15,037 | 15,199 | **11** |
| 8-4 → Victory | 17,842 (axe) | none (immediate) | — | — | **0** |

Total wasted phase steps across the 7 grid-gated level ends: `20 + 13 + 12 + 8 + 3 + 2 + 11 = 69` L-steps.

---

## 2. The Speed Limit: Measured and Attacked

### 2.1 Area kinds and window maxima (*k* = 1..256 across all 9 traces)

Two RAM bytes partition area physics across all nine traces: the area-type byte (water,
overworld, underground, castle) and the swimming flag (land vs. underwater). The signed
horizontal speed byte (4.4 fixed point, 1/16 px/step) depends solely on the swimming flag:
`[−40, +40]` (`±2.5 px/step`) on land, and `[−5, +24]` (`≤ 1.5 px/step`) underwater.

**A. Active play (same area) — screen left edge (`scr`) vs. player horizontal position (`px`):**

| Area kind | L-steps | `scr` k=1 | `scr` k=2 | `scr` k=21 | `scr` k=32 | `scr` k=256 | `max(scr − v·k)` | `px` k=1 | `px` k=32 | `px` k=256 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Underwater | 12,968 | 2 | 3 | 32 | 48 | 384 | +0.50 (v=1.5) | **3** | **64** | **405** |
| Overworld | 153,786 | 3 | 5 | 53 | 80 | 640 | +0.50 (v=2.5) | **145** | **179** | **714** |
| Underground | 23,421 | 3 | 5 | 53 | 80 | 640 | +0.50 (v=2.5) | **18** | 80 | 640 |
| Castle | 25,185 | 3 | 5 | 53 | 80 | 640 | +0.50 (v=2.5) | 3 | 80 | 640 |

**B. All active-task steps (including pipe descent, post-goal, and entrance animations) — two naive beliefs falsified:**

1. **Counterexample 1 (screen left edge CAN exceed `2.5 px/step` for 28 consecutive steps!):**
   In run `4444` (frames `23431..23459`), the screen left edge advances by **`+84 px` in 28
   steps (`3.0000 px/step`, +14.0 px above `2.5·k`)**, `+93 px` in 32 steps, and `+173 px` in 64
   steps. When the player enters a vertical pipe while well ahead of the scroll threshold with a
   per-step scroll amount of `3`, pipe descent skips horizontal movement so the scroll amount
   stays stale at `3` while the screen-scroll routine keeps adding `3` pixels per step until the
   camera catches up. Because the player's horizontal position is frozen during pipe descent,
   scrolling only consumes existing slack, so for `k ≥ 128` the maximum over all 9 traces
   returns to `320` (`k=128`) and `640` (`k=256`).
2. **Counterexample 2 (screen left edge CAN decrease within an area!):**
   In looping castle mazes (9 occurrences across the 9 runs), the maze-loop check subtracts 4
   pages (`−1,024` px) from both screen and player page bytes, giving `Δscr ∈ {−1022, −1021}`
   inside the same area.

### 2.2 Complete write-site audit (all 9 runs, 296,000+ steps)

Exact 6502 PC signatures are kept in the private work folder; summarized by distinct code
mechanisms:

**Screen left edge — only 3 distinct write mechanisms in all 9 runs:**

| Mechanism | Count | Step Δ range |
|---|---:|---|
| Normal rightward screen scroll | 159,732 | `[+1, +3]` |
| Looping castle maze (subtracts 4 pages) | 9 | `[−1022, −1021]` |
| Area load / RAM clear | 203 | `[−5977, +3200]` |

**Player horizontal position — every distinct cause of non-speed change:**

| Mechanism (beyond normal speed integration) | Steps | Δ vs. speed | Largest total Δ |
|---|---:|---:|---:|
| Standard 4.4 speed + subpixel integration only | 250,597 | `[0, +1]`* | `[−3, +3]` |
| Solid-block wall ejection / brick-clip pushback | 5,008 | `[−2, +2]` | `[−2, +2]` |
| Left screen-edge clamp | 4,425 | `[−3, +2]` | `[−3, +2]` |
| Flagpole (`+6`) and vine horizontal snap (`+18`) | 3,767 | `[−14, +18]` | `+18` |
| Underwater whirlpool pull left | 285 | `−1` | `[0, +1]` |
| Underwater whirlpool pull right (`2.0 px/step` over 32 steps) | 154 | `+1` | **`+3`** |
| Flagpole side-flip (`+4`) and vine side-swap/wrap (`+145`, `−243`) | 119 | `[−243, +145]` | **`+145`** |
| Platform / horizontal collision adjustment | 25 | `[−1, 0]` | `[+1, +3]` |
| Looping castle maze (subtracts 4 pages) | 9 | `−1024` | `[−1022, −1021]` |
| Area entrance spawn | 199 | `[+24, +4152]` | `+4152` |
| Area load RAM clear | 203 | `[−6114, 0]` | `0` |

*\*The `+1` residual on normal integration occurs only when speed is updated in the same step
after subpixel integration.*

### 2.3 Beam-search attacks

We ran multi-threaded beam-search attacks (`lift-gap attack`) from:

1. **134 sampled states** covering every unique level and sub-area across 6 runs (`1715`,
   `1331`, `6555`, `6313`, `4444`, `1332`), `H = 32`, `W = 64`, all 64 directional/action input
   combinations (including `Left+Right` and `Up+Down`).
2. **Targeted 256-input attacks** (`--all-inputs`, `W = 128`, `H = 24..32`) on full-speed states
   across all 4 area kinds (optimizing horizontal speed directly, and optimizing screen scroll
   at odd horizon `H = 31`), vine teleports, underwater whirlpools, wall-clip zip states, and
   pipe-entry stale-scroll states (`H = 28` and `H = 32`).

**Attack results (write PCs and winning counterexample pad files are in the private work folder):**

| Area kind | Target | Best found (beam search) | Trace max (same `H`) | Beat `v·k + 0.5`? |
|---|---|---|---:|---|
| Overworld (active play) | `scr` | `80` in 32 (`max1=3`), `78` in 31 | `80` / `78` | No |
| Overworld (pipe descent) | `scr` | **`84` in 28 (`3.00/step`), `92` in 32** | `84` / `93` | **YES (+14 px!)** |
| Underground (active play) | `scr` | `80` in 32 (`max1=3`), `77` in 31 | `80` / `78` | No |
| Castle (active play) | `scr` | `80` in 32 (`max1=3`), `78` in 31 | `80` / `78` | No |
| Underwater (incl. whirlpool) | `scr` | `48` in 32 (`max1=2`), `46` in 31 | `48` / `47` | No |
| Land (all three types) | speed | `40` (`2.5 px/step`, +0 above cap) | `40` | No |
| Underwater | speed | `24` (`1.5 px/step`, +0 above cap) | `24` | No |
| Underwater whirlpool | `px` | `58` in 32 (`max1=3`) | `64` in 32 | **YES (whirlpool)** |

### 2.4 Candidate facts for the static analyser (`tools/lift/vsa`)

Each statement is a *candidate* invariant supported by all 9 traces and surviving every attack
above:

> **Update, 2026-12-20: F1 and F3 are false as stated.** A fuzzing campaign over the lifted
> machine found a state in which the screen advances 4 pixels in one active-play step, and 16
> in five, while the player stands still on a springboard; the console reproduces it at the
> same frame ([lift-attack.md](lift-attack.md), mechanism 6). The level table of Section 3 is
> assembled from F3, so until F3 is restated (the springboard excluded, or progress measured
> by the player and not by the screen) and attacked again, that table is not a lower bound
> even conditionally. The same campaign shows the page counter is not monotonic in the looping
> castles.

- **F1 (1-step screen advance):** In every active-task step staying in the same area, `scr`
  changes by at most **`+3`** on land and at most **`+2`** underwater. *Evidence:* 159,741
  scrolling steps across 9 runs; survived 134 sub-area + 256-input targeted attacks. *(Falsified
  on springboards above.)*
- **F2 (1-step signed speed bound):** In every active-task step, signed horizontal speed is at
  most `40` (2.5 px/step) on land and `24` (1.5 px/step) underwater. *Evidence:* 272,250 trace
  frames; survived 256-input direct speed beam search (`W=128, H=24`, including `Left+Right`).
- **F3 (Amortized active-play screen advance):** Over any contiguous `k`-step window of active
  player control in one area, `scr(t+k) − scr(t) ≤ floor((5k + 1)/2)` on land and
  `≤ floor((3k + 1)/2)` underwater. *Evidence:* all `k = 1..256` over 215,360 active-play steps
  across 9 runs; survived 134 `H=32` and 256-input `H=31` attacks. **Falsified if active-play
  state is dropped** (Counterexample 1: pipe catchup gives `+84` in 28 steps) **and on
  springboards** (update above).
- **F4 (Amortized player-X advance without teleports/whirlpools):** In any active-play step
  when not climbing a vine and with no active whirlpool, player position plus subpixel advances
  by at most `2.5 px` on land and `1.5 px` underwater — up to a `+2 px` wall-ejection
  adjustment which zeroes speed. *Warning:* falsified on vines (`+145 px`), whirlpools (`2.0
  px/step`), moving platforms, and flagpole grab (`+6 px`).
- **F5 (21-step grid counter):** On every unpaused step, the grid counter transitions `n → n − 1`
  (for `n > 0`) or `0 → 20`; the slow-timer bank decrements only on `0 → 20`. Every level
  transition except the last castle's axe snaps area-load completion to the same fixed phase of
  the counter, making load-to-load level durations multiples of 21 L-steps. *Evidence:* 0
  anomalies across 296,000+ steps of 9 runs.

---

## 3. Level-by-Level Lower Bound and Gap Table

### Assumptions assembled into the bound

For each level of run 1715's route, we assemble a lower bound **using only** Section 2's
candidate speed facts (`F3` for `LB_scr`, and `F4` for `LB_px`) plus Section 1's fixed
stretches:

- **Grid alignment:** Each of the first seven levels of the route is measured from load
  completion to the next level's load completion, preceded by the initial `Start → load`
  stretch (`150` L-steps actual, `150` L-steps minimum, `0` gap). Every load-to-load interval
  for those seven levels must be a multiple of 21 L-steps (`LB_grid = ceil(LB / 21) * 21`).
  The final level (`8-4`) ends immediately on victory (no grid rounding).
- **Play-time lower bound:** `ceil((2·D − 1)/5)` on land and `ceil((2·D − 1)/3)` underwater,
  summed over the level's active-play segments (taking the route's sub-area sequence; skipping
  the first level's bonus pipe would require `3,046` px of overworld scrolling = `1,219` steps
  vs. `1715`'s `1,090` total steps through the pipe, so a route-agnostic bound must use the
  pipe route).
- **Game-timer tally adjustment:** Because the game timer ticks down 1 unit per 24 play steps,
  `play + (T_start − floor(play / 24))` is monotone in `play`, so substituting `play = LB_play`
  yields a sound lower bound on `play + timer_tally`.
- **Post-flagpole walk caveat:** Round 1 used `126` steps (with slide skip) for four flagpole
  levels and `1` step (with projectile-assisted skip) for one level. Section 6 later falsified
  that assumption in two more levels.
- **Alternative routes in the other 8 published runs:** No published run beats 1715 on any
  individual level along the warps route (`1330`, `1331`, `6555` tie 1715 on individual levels;
  `6555` finishes the fourth level of the route in `1,659` L-steps vs. `1,722`, 3 frame rules
  faster, **only because it warps to World 6 instead of World 8**).

### The table (L-steps and console frames, project clock Start..End)

| Level | Run (L-steps) | Lags | Run (frames) | `LB_scr` | Raw gap | `LB_scr` (grid) | Grid gap | Ticks | `LB_px` | Raw gap (`px`) | `LB_px` (grid) | Grid gap (`px`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Pre-1-1 (Start→load) | 150 | 1 | 151 | 150 | 0 | 150 | 0 | 0 | 150 | 0 | 150 | 0 |
| **1-1** | 1,911 | 3 | 1,914 | 1,697 | 214 | 1,701 | **210** | 10 | 1,811 | 100 | 1,827 | **84** (4t) |
| **1-2** | 1,869 | 2 | 1,871 | 1,703 | 166 | 1,722 | **147** | 7 | 1,705 | 164 | 1,722 | **147** (7t) |
| **4-1** | 2,226 | 1 | 2,227 | 2,165 | 61 | 2,184 | **42** | 2 | 2,192 | 34 | 2,205 | **21** (1t) |
| **4-2** | 1,722 | 3 | 1,725 | 1,445 | 277 | 1,449 | **273** | 13 | 1,489 | 233 | 1,491 | **231** (11t) |
| **8-1** | 3,045 | 1 | 3,046 | 2,991 | 54 | 3,003 | **42** | 2 | 3,019 | 26 | 3,024 | **21** (1t) |
| **8-2** | 2,142 | 1 | 2,143 | 1,984 | 158 | 1,995 | **147** | 7 | 2,011 | 131 | 2,016 | **126** (6t) |
| **8-3** | 2,100 | 1 | 2,101 | 1,996 | 104 | 2,016 | **84** | 4 | 2,024 | 76 | 2,037 | **63** (3t) |
| **8-4** | 2,644 | 4 | 2,648 | 2,270 | 374 | 2,270 | **374** | — | 2,473 | 171 | 2,473 | **171** |
| **Total** | **17,809** | **17** | **17,826** | **16,401** | **1,408** | **16,490** | **1,319** | **45t + 374** | **16,874** | **935** | **16,945** | **864** |

- **Against 17,826 console frames:** the grid-rounded screen-scroll bound gives **16,490**
  (**92.5% of 17,826**, gap = **1,336 frames** = 1,319 L-steps + 17 lags); the grid-rounded
  player-X bound gives **16,945** (**95.1% of 17,826**, gap = **881 frames** = 864 L-steps + 17
  lags). *(Note: both figures were later superseded by the hardened executable potential `s5 =
  16,398` in Sections 5–7 after five Round 1 assumptions were falsified.)*
- **Note on `4-1` and `8-1`:** Under `LB_px`, raw gaps are only **34** (`4-1`) and **26**
  (`8-1`) L-steps, mostly from accelerating from rest (~16 L-steps) and grid phase waste.

### Stretch-by-stretch loss decomposition (every level with gap ≥ 1 tick)

*(All counts in L-steps. "Dead scroll" is `scr`-bound loss where the player advances while the
screen does not: initial scroll threshold, non-scrolling bonus room, or end-of-area scroll
lock.)*

1. **8-4 (gap: 374 `scr` / 171 `px`, no grid):**
   - Non-scrolling start/end zones across five rooms (`146` start + `118` end → **203 steps**
     of `scr`-vs-`px` gap).
   - Five accelerations from rest: **~82 steps** (`21`, `16`, `16`, `17` underwater, `18` final
     room — three of the five rooms have *0* slowdown after initial acceleration).
   - Third-room pipe-load & enemy-clearance turnaround: running past the pipe to trigger its
     load while waiting for an obstacle to clear, then turning back (**~67 steps** beyond
     accel).
   - Second-room high-pipe wall-jump (**~16 steps** beyond accel).
2. **4-2 (gap: 273 `scr` [13t] / 231 `px` [11t]):**
   - Non-scrolling start/end zones (`45 + 40` start, `115` end): **44 steps** of `scr`-vs-`px`
     gap.
   - Warp-zone turnaround (`115` zero-scroll steps past the destination pipe to trigger the warp
     zone, then running back): **~144 steps** beyond accel.
   - Underground brick wall-clip pushback: **~48 steps** beyond accel.
   - 2 accelerations from rest: **~33 steps**.
   - Grid-wait phase waste: **8 steps**.
3. **1-1 (gap: 210 `scr` [10t] / 84 `px` [4t]):**
   - Non-scrolling underground bonus room (`111` steps) + 2 overworld start dead-scroll zones:
     **114 steps** of `scr`-vs-`px` gap.
   - 3 accelerations from rest (`18`, `43`, `23`, net of `+4` timer-tally offset): **~80 steps**.
   - Grid-wait phase waste: **20 steps** (1 step shy of saving a frame rule).
4. **1-2 (gap: 147 `scr` [7t] / 147 `px` [7t]):**
   - Wall-clip pushback (`29` zero-scroll steps) + warp-zone scroll/turnaround (`45` zero-scroll
     steps): **~133 steps** beyond accel.
   - Acceleration from rest: **~18 steps**.
   - Grid-wait phase waste: **13 steps**.
5. **8-2 (gap: 147 `scr` [7t] / 126 `px` [6t]):**
   - Start dead-scroll zone (`33` steps): **27 steps** of `scr`-vs-`px` gap.
   - Waiting before the flagpole for a cannon projectile (`83` zero-scroll steps + spacing
     jumps) to execute the one-step post-flagpole skip (which saves 125 steps of post-flagpole
     walk): **~117 steps** beyond accel.
   - Acceleration from rest: **~18 steps**.
   - Grid-wait phase waste: **2 steps** (net of `−6` timer-tally offset).
6. **8-3 (gap: 84 `scr` [4t] / 63 `px` [3t]):**
   - Start dead-scroll zone (`33` steps): **28 steps** of `scr`-vs-`px` gap.
   - Normal flagpole slide (`61` + `112` = `173` vs. `126` slide-skip bound): **47 steps**.
   - Acceleration from rest: **~18 steps**.
   - Grid-wait phase waste: **11 steps**.
7. **4-1 (gap: 42 `scr` [2t] / 21 `px` [1t]):**
   - Start/end dead-scroll zone (`33` start, `5` end): **27 steps** of `scr`-vs-`px` gap.
   - Acceleration from rest (`~18` steps) + minor jump/pipe slowdowns (`~5` steps) + grid-wait
     phase waste (`12` steps, net of `−1` tally offset) = **34 raw `px` steps** (1 tick).
8. **8-1 (gap: 42 `scr` [2t] / 21 `px` [1t]):**
   - Start/end dead-scroll zone (`33` start, `5` end): **28 steps** of `scr`-vs-`px` gap.
   - Acceleration from rest (`~18` steps) + minor jump slowdowns (`~6` steps) + grid-wait phase
     waste (`3` steps, net of `−1` tally offset) = **26 raw `px` steps** (1 tick).

---

## 4. What the Project Clock's Pre-Start Freedom Allows

### 4.1 Which RAM bytes depend on pre-Start activity

Sweeping idle waits `w = 0..3,500` (pre-demo title `w = 26..503`, demo `w = 504..1,649`,
post-demo title `w ≥ 1,650`), Select presses, P2 Start, and holding all non-Start/Select
buttons (`A, B, U, D, L, R`) on both controllers before Start:

- **Title screen timeline:** Start is ignored for `w = 0..25` (title loading), accepted for
  `w = 26..503` (478 steps), triggers a title-screen reset during the demo (`w = 504..1,649`),
  and is accepted again once the title screen reloads (`w ≥ 1,650`).
- **Bytes that vary at the Start step (`w = 26..503`):** 34 bytes — the frame counter, the
  21-step grid counter, the 7-byte shift-register RNG, plus 25 transient sound/VRAM/OAM queue
  bytes.
- **Bytes that vary when `1-1` finishes loading (`w = 26..503`):** **only 9 bytes** — one
  scratch temporary, the frame counter, and the 7-byte RNG. Because pressing Start resets the
  frame counter to `0`, its value at load completion depends *only* on the `Start → load`
  duration (fixed whenever Start is pressed at the optimal grid phase). For that fixed phase,
  **only the 7-byte RNG (and one scratch byte) vary at load completion**.
- **After the Demo finishes (`w ≥ 1,650` vs. `w = 34`):** At load completion, the demo leaves
  **zero live gameplay state** — only 4 dead stack bytes below `SP` and two transient bytes
  that are overwritten before active play begins.
- **Select:** Changes only the 1-player/2-player selection byte.
- **P2 Start vs. P1 Start:** **0 bytes differ** at `1-1` load completion.
- **Holding `A, B, U, D, L, R` on both controllers before Start:** **0 bytes differ** at `1-1`
  load completion.

### 4.2 Value of free grid phase at Start, level by level

Across all `w = 26..3,500`, the duration from Start to `1-1` load completion is an exact
function of the 21-step counter at the Start step:

```text
steps(Start -> 1-1 load done) = 150 + ((counter_at_Start - 7) mod 21)   ∈ [150, 170]
```

- **Minimum (`150` L-steps / `151` console frames):** achieved at counter phase `7`
  (`w = 34 + 21k`, first occurring at `w = 34` = console frame 40).
- **Earliest accepted Start (`w = 26`, console frame 32, counter phase `15`):** takes `158`
  L-steps (**8 steps slower** on the project's clock; runs `1330`, `1331`, `6313`, `6785` all
  press Start on frame 32).
- **Worst phase (`w = 35`, console frame 41, counter phase `6`):** takes `170` L-steps (**20
  steps slower**).

**Key finding — run 1715 already uses the optimal Start phase:**
Because console frames 32..40 all reach `1-1` load completion on the exact same power-on frame
(191), run 1715 delayed Start by 8 frames from frame 32 to **frame 40 (`w = 34`)**. Thus:

| Stretch | Savings from free grid phase vs. frame-32 Start (`1330`) | Savings vs. run 1715 (`w = 34`) |
|---|---:|---:|
| `Start → 1-1 load done` | **8 frames** (`158 → 150` L-steps) | **0 frames** (already at minimum `150`) |
| `1-1` play..end through `8-4` | **0 frames** (interim screen synchronizes the grid phase and Start resets the frame counter) | **0 frames** |

### 4.3 Can RNG freedom (`w = 34 + 21k`) beat 17,826?

The 7-byte shift-register RNG has period **`32,767 = 7 × 31 × 151`** (after a 38-step transient
from reset). Since `gcd(21, 32767) = 7`, waiting `w = 34 + 21k` at the optimal grid phase
accesses `4,681` distinct RNG seeds (plus the `k = 0` transient). Testing those seeds on run
1715:

- `1-1`, `1-2`, `4-1`, `4-2`, `8-1`: 100% RNG-independent along 1715's route (all `k = 0..22`
  reach `8-2` with identical inputs).
- `8-2`: The cannon projectile spawn is RNG-sensitive, and `1715` waits 83 steps for it while
  missing the next frame rule by 3 steps (phase waste = 2). Across `k = 0..1,000` (347
  surviving trajectories to the wait point), the earliest projectile position reached was at
  most **+3 pixels (~2 steps)** earlier, 1 step short of saving a frame rule without re-routing
  the level.
- `8-4`: Three of the five rooms already have zero enemy slowdowns in 1715, the second room's
  wall-jump is geometry-only, and the third room's pipe obstacle was verified 100%
  RNG-independent across 5 distinct RNG seeds.

Accordingly, we did **not** find a delayed-Start + re-timed movie faster than 17,826 frames;
17,826 remains the tightest upper bound verified by this repository for a finish at the axe of 8-4
(for a finish of any kind it is 3,416 since 25 December 2026, [runs/README.md](../runs/README.md)).

---

## 5. Executable Potential Function (`phi`)

> **Measurement vs. Proof:** Everything in Sections 5–8 is **measurement and falsification
> (all of it)**; **none of it is proved**. A zero-violation campaign over `10^9` transitions
> hardens `phi` and exposes every concrete mechanism the static analyser and proved checker
> must handle, but only a checked proof over abstract states establishes property (b) for all
> reachable states.

Sections 1–4 computed per-level lower bounds offline (`16,490` grid-rounded screen bound;
`16,945` grid-rounded player-X bound). To hand `tools/lift/vsa` and the future proved checker
an executable target, we turned the bound into a total, single-step **potential**
`phi: State -> int32` satisfying:

- **(a) Goal zero:** `phi(s) == 0` on every state where the end condition of
  [optimality.md](optimality.md) holds;
- **(b) Single-step soundness:** `phi(s) <= 1 + phi(s')` on every lifted-machine step `s -> s'`
  under all `256 × 256` `(P1, P2)` controller inputs (per [semantics-search.md](semantics-search.md),
  arbitrary per-cycle inputs on both pads reduce to one `(P1, P2)` pair per latch).

### 5.1 Generic evaluator and checker (`tools/lift/gap`)

`tools/lift/gap/phi.{h,c}` and `tools/lift/gap/phi_check.{h,c}` implement a completely
game-agnostic potential evaluator and multi-threaded transition falsifier (zero game
addresses, level tables, or physics constants in the repository):

- **Parameter file format (`.phi`):**
  - `[machine]` binds RAM addresses for the end predicate (`end`), player/screen coordinates
    (`pos_px`, `pos_scr`), signed velocity + fractional byte (`vel`), master grid counter +
    period + pause byte (`grid`), grid-freeze timer (`freeze_timer`), decimal game timer +
    sub-counter (`game_timer`), optional enemy slots (`enemies`), and 1- or 2-byte O(1)
    dispatch bucket keys (`dispatch`).
  - `node NAME` blocks declare ordered state predicates (`when_eq`, `when_ne`, `when_in`,
    `when_bit`, `when_eq16`, `when_px`, `when_scr`), canonical entry coordinates (`entry_px`,
    `entry_v`, `entry_timer`, `entry_g`), and one or more weighted edges to successor nodes
    (or `END`), taking the **minimum** over all outgoing edges.
  - Generic edge primitives: `const`, `timer`, `sub_timer`, `add_timer` (positive multiplier or
    negative divisor), `screen_load`, `interim`, `tally`, `pos_fwd`, `pos_rev`, `pos_pwl`
    (piecewise-linear velocity segments), `turnaround` (two-phase trigger-then-reverse),
    `enemy_flight` (`max(t_player, min(t_existing_enemy, t_spawner_load + t_flight))`),
    `enemy_y_timer`, and `enemy_slot_timer`, with composable modifiers `sub` (sub-pixel),
    `tally` / `tally_raw` (game-timer countdown accounting), `grid` (ceiling snap to the grid
    counter, with continuous `freeze_timer` decay when frozen), and `loop` (periodic loopback
    unwrapping).
  - At load time, `phi_finalize()` runs Bellman-Ford shortest paths over the route graph to
    compute every node's `entry_phi`, builds O(1) dispatch buckets on `dispatch`, and
    automatically constructs the 2048-bit `watch_mask` of every RAM address read by `phi`.
- **Subcommands (`lift-gap`):**
  - `phi-eval <rom> --phi <spec> --pad <step.pad> [--print-nodes]` evaluates `phi` along a run,
    verifies (a) and (b), reports `phi(Start)`, and prints exact `GapWatch` write PCs for any
    violating step.
  - `phi-check <rom> --phi <spec> --pads <dir> --threads N ...` runs a 4-phase campaign using
    the register-cached `gap_step_fast` interpreter (~600k–1.0M transitions/sec on 4 cores):
    1. **Phase 1 (all runs):** replays every `.step.pad` file in `<dir>` (all 20 published
       runs, `1,030,359` steps) and harvests seed states on every node change and every
       `--seed-stride` steps.
    2. **Phase 2 (`all256`):** tests all 256 P1 inputs (`P2 = 0`) plus 64 P2/joint `(P1, P2)`
       inputs from sampled seeds.
    3. **Phase 3 (`beam`):** adversarial beam search maximizing `phi(root) - phi(s) - depth`
       over movement + `L+R` + Start/Select/P2 input classes.
    4. **Phase 4 (`walks`):** multi-style random walks (uniform P1/P2, movement/L+R biased,
       held-input bursts, P1-only) probing far off-trace states (deaths, Game Over, bonus rooms,
       wrong pipes, vines, platforms, pauses).
    Every violation is deduplicated by `(node_before, node_after, write_pcs)` via `GapWatch`.

### 5.2 Total coverage on this game

The parameter files for this game are generated by a private script and live only in the
private work folder, with the full version of this section and of sections 6 to 8 (node
definitions, positions, speed limits, write sites). What they cover, in words: a node for the
title screen and demo, for game over (by world), for each castle's victory sequence, and for
play in each of the 32 levels with its interim screens, halfway restarts, bonus rooms, pipes,
vines, warp zones, flagpole sequence, water areas, moving-platform areas and the rooms of the
last castle, plus the degenerate cases (a world number past the eighth, the death handlers,
a pipe that leads back). Every machine state, reachable or not, maps to a node; a state that
matches none has potential 0. Every level off the warp route carries an edge for dying and
starting again from the first level, so that route can never violate (b).

---

## 6. Scale Verification and Violation Log

Testing (b) across all **20 published runs** (`1,030,359` trace steps) plus exhaustive 256-input
sweeps, adversarial beam search, and `> 10^9` random-walk transitions exposed **21 distinct real
game mechanisms** alongside modelling and parameter mistakes. The first potential encoded
Round 1's beliefs directly, and the checker fired **444 violations in 72 classes** within ten
seconds. A 52.4M-transition stress test exposed five subtler mechanisms away from the published
runs, and the first campaign of 10⁹ transitions passed its first three phases (63.8M
transitions) clean before its random walks found **98 violations in 48 classes**, which
reduced to five rare cases.

### The mechanisms, in words

Each of these is a real behaviour of the game that made an earlier potential unsound, with a
sample run and step, the size of the drop, the write sites, and how the potential now prices
it, in the private log. None is a defect of the lifted machine.

1. **The flagpole wait can be skipped in one step** in two more levels than Round 1 believed,
   in one of them with no enemy involved. Round 1's bound for both levels was unsound.
2. **The last castle is not a line.** Its first room loops back four pages; the room can be
   walked through without its pipe; a later room has a second pipe forward; a wrong pipe can
   be re-entered from the last room; and taking damage while descending a wrong pipe cancels
   the descent (found only in the 10⁹ campaign).
3. **Moving platforms and whirlpools carry the player faster than the walking limit.**
4. **Vines teleport.** Grabbing one snaps the position; climbing wraps vertically; in a warp
   zone a vine that is not drawn wraps the horizontal position across the screen.
5. **Dying is a route.** Game over followed by the continue code, a death shortcut at one
   level's exit, an enemy knocking the player into a pit, and the levels that have no halfway
   point all reach states with fewer steps left than a potential that ignores them says.
6. **The 21-step grid freezes** while a pause-like timer runs, and a pipe's own countdown
   runs concurrently with that freeze (found in the second 10⁹ campaign, five hits).
7. **Small arithmetic**: ejection from a wall at zero speed moves the player a pixel; leftward
   speed rounds the other way; skidding and holding both directions accelerate half again as
   fast as walking; a cannon's projectile inherits stale state from the slot it spawns in.


### Large-scale transition verification campaign (`smb_s5.phi`, `phi(Start) = 16,398`)

After resolving all 21 mechanisms above across two earlier `10^9`-transition campaigns (`98`
violations → `5` violations), the final hardened `smb_s5.phi` survived **`1,008,844,299`
transitions** (`454,647` end-state checks) on 4 cores with **zero violations and zero errors**
(`s5_1b.log` in the work folder; cumulative `> 3.1 × 10^9` transitions checked across all
hardening iterations):

| Phase | Workload | Transitions | End checks (`end_viols`) | Step violations | Wall time (4 cores) |
|---|---|---:|---:|---:|---:|
| **Phase 1** (20 published runs) | All 20 `.step.pad` runs (`58,032` seeds) | 1,030,359 | 44 (`0`) | **0** | 11.26 s |
| **Phase 2** (`all256` + P2) | All `58,032` seeds × `(256 P1 + 64 P2)` | 18,570,240 | — | **0** | 37.71 s |
| **Phase 3** (adversarial beam) | `6,000` seeds, `W = 16`, `H = 24` | 44,243,700 | — | **0** | 111.35 s |
| **Phase 4** (random walks) | `3,150,000` walks × `300` steps (4 input styles) | 945,000,000 | — | **0** | 1,790.60 s |
| **Total (`smb_s5.phi`)** | **`phi-check` final clean campaign** | **1,008,844,299** | **454,647 (`0`)** | **0** | **1,950.92 s (517k st/s)** |

### What has broken `s5` since

On 2026-12-23 both forms (`s5` and `s5 --all-fpg`) were run against every input saved since
the campaign, about 27.8 million steps from power-on, and against the saved steps that had
broken later versions. An input with two players was added the same day. The 20 published runs
still pass. Eleven kinds of step do not, in either form. The drop is the same in both, except
for the two-player step (258 in `s5 --all-fpg`). A valid potential may fall by at most 1:

| Level | Step | Drop | Checked |
|---|---|---:|---|
| 4-1 | restart at the halfway point after a death | 1,496 | whole run |
| 4-2 | start of the level after a death | 734 | whole run |
| 8-4 | start of the first room after a death | 385 | whole run |
| 1-1 | restart at the halfway point after a death | 336 | whole run |
| 1-2 | start of the level after a death | 314 | whole run |
| 8-4 | first room, second time round: one step back, no death | 272 | the state only |
| 1-1 | two players: the second has lost a life and the first restarts at the halfway point | 257 | whole run |
| 1-2 | restart at the halfway point after a death | 84 | whole run |
| 1-1 | black screen before the level after a death | 22 | the state only |
| 8-4 | from the second room into the third over the top, no death | 11 | whole run |
| 8-4 | in the water room, no death | 2 | whole run |

"Whole run" means that the input was replayed from power-on through `lift-gap phi-eval`, with
the tool as it is in this repository, and gave the drop at that step.

- **Why the campaign missed them** (argued from these inputs, not measured): its random walks
  were 300 steps long and began in states of the 20 published runs, in which nobody dies and
  nobody plays with a second player. In the inputs with one player it takes 363 to 420 steps
  from the death to the broken step.
- **What it means:** `s5` does not bound anything, not even under the assumptions listed in
  this document. In five of the six whole runs with one player and a death it is too high during
  the death, so lowering it there may not change the value at Start. The two-player step has not
  been examined in this way. The steps without a death have no
  such way out. None of these inputs finishes the game faster than the published run.
- **What comes next:** a new version with fewer pieces is being built level by level. No figure
  for the whole game will be given until every level has passed inputs with deaths and
  restarts too.

---

## 7. Raising the Bound: Stage-by-Stage Progression (`s0` → `s5`)

Every stage below passes on the published run and on all 20 runs, the 256-input sweeps, the
beam attacks and the random walks of that campaign, with no violation of (a) or (b). Real play
has [broken `s5` since](#what-has-broken-s5-since):

- **`s0` (`15,344`):** the hardened baseline: prices every mechanism of section 6.
- **`s1` (`15,444`, `+100`):** the time it takes to accelerate from rest.
- **`s2` (`16,242`, `+798`):** rooms that do not scroll and animations that cannot be
  shortened: the walk-in at the start of two underground levels, a bonus room, and the timers
  before the walk to the castle.
- **`s3` (`16,305`, `+63`):** the turn-around a warp zone forces (the trigger column is past
  the pipe) in two levels.
- **`s4` (`16,368`, `+63`):** in one level, the flight time of the projectile that the fast
  flagpole trick needs.
- **`s5` (`16,398`, `+30`):** the two ways through one room of the last castle.
- **`s5 --all-fpg` (`16,167`):** the same without assuming that the one-step flagpole skip
  is impossible where no enemy can help (`-231` steps over three levels).


### Per-level comparison table (L-steps, `1715` Start step `34` → Victory step `17,843`)

| Level | `1715` (L-steps) | Round 1 `LB_px` (grid)* | `s0` | `s1` (+accel) | `s2` (+rooms/intro) | `s3` (+warp turn) | `s4` (+projectile) | **`s5` (+last rooms)** | `s5 --all-fpg` | `s5` gap |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Start → `1-1` init | 1 | 0 | 1 | 1 | 1 | 1 | 1 | **1** | 1 | 0 |
| **1-1** | 1,899 | 1,977† | 1,656 | 1,677 | 1,782 | 1,782 | 1,782 | **1,782** | 1,698 | 117 |
| **1-2** | 1,868 | 1,722 | 1,342 | 1,342 | 1,678 | 1,699 | 1,699 | **1,699** | 1,699 | 169 |
| **4-1** | 2,227 | 2,205* | 2,076 | 2,076 | 2,076 | 2,076 | 2,076 | **2,076** | 2,076 | 151 |
| **4-2** | 1,726 | 1,491* | 838 | 859 | 1,174 | 1,216 | 1,216 | **1,216** | 1,216 | 510 |
| **8-1** | 3,041 | 3,024 | 2,958 | 2,958 | 3,000 | 3,000 | 3,000 | **3,000** | 2,916 | **41** |
| **8-2** | 2,142 | 2,016 | 2,013 | 2,034 | 2,034 | 2,034 | 2,097 | **2,097** | 2,034 | **45** |
| **8-3** | 2,100 | 2,037* | 1,908 | 1,908 | 1,908 | 1,908 | 1,908 | **1,908** | 1,908 | 192 |
| **8-4** | 2,805 | 2,473*† | 2,552 | 2,589 | 2,589 | 2,589 | 2,589 | **2,619** | 2,619 | 186 |
| **Total (L-steps)** | **17,809** | **16,945*** | **15,344** | **15,444** | **16,242** | **16,305** | **16,368** | **16,398** | **16,167** | **1,411** |
| **Gap vs. 17,809 (L)** | 0 | 864* | 2,465 | 2,365 | 1,567 | 1,504 | 1,441 | **1,411** | 1,642 | — |
| **Gap vs. 17,826 (frm)** | 17 | 881* | 2,482 | 2,382 | 1,584 | 1,521 | 1,458 | **1,428** | 1,659 | — |

*\*Round 1's `16,945` rested on five assumptions that the 20 runs and the random walks
falsified (`502` steps in all); without them it would be near `16,443`. `s5` reaches
**`16,398`** as one total executable potential with no violation in the campaign of section 6
([refuted since](#what-has-broken-s5-since)). †Round 1 split levels at a
different point of the interim screen, which moves `161` steps between two rows and leaves
the total unchanged.*

`s5` is within two periods of the 21-step grid of the published run on two levels (`41` and
`45` steps); the largest remaining gap is `510` steps on one level with a vine route.

---

## 8. Proof Work Order: What `phi` Needs from a Checker

Every term of `phi` is an obligation on the lifted machine. Ranked by the steps of
`phi(Start)` at stake, measured by removing the term from `s5`. The code sites, the exact
invariants and their status against [lift-invariant.md](lift-invariant.md) are in the private
log.

| Rank | Term | Steps at stake | What has to be proved, in words |
|---:|---|---:|---|
| 1 | Route closure and memory safety | 16,398 (all) | From power-on, the world, level and mode change only at the few places the route graph has edges for; the two reachable buffer overflows and the slot overflow do not write those bytes; a world number past the eighth cannot reach the end condition sooner |
| 2 | Horizontal speed limit on land, and every other write to the position | ~8,440 | The speed is clamped; the position advances by the speed; every write to the position that is not that advance is one of a short list, each bounded |
| 3 | Screens between levels and the waits after the flagpole | ~2,250 | Each runs a fixed number of steps |
| 4 | Rooms that do not scroll, walk-ins, pipe animations | ~1,630 | Each counter counts down by one per step from a fixed start |
| 5 | The game timer's countdown and its tally at the flagpole | ~1,630 | The timer falls at most once per fixed number of steps and is tallied one unit per step |
| 6 | The 21-step grid and its freeze | ~850 | The grid counter falls by at most one per step, and a freeze only delays it |
| 7 | Underwater speed limit in one room of the last castle | ~680 | The lower clamp holds there and nothing in that room carries the player |
| 8 | No one-step flagpole skip without an enemy, three levels | 231 | Optional: dropping it leaves 16,167 |
| 9 | Acceleration from rest | 100 | The speed rises by at most a fixed amount per step |
| 10 | Turn-arounds at warp zones and in the last castle | 93 | The trigger is reached before the pipe can be used |
| 11 | A projectile's flight in one level | 63 | It spawns only past a point and flies at a fixed speed |

Ranks 1 to 7 are about 97.5% of `phi(Start)`. The last line of the private log's analysis
carries over: rank 8 can be deferred or settled by exact search near three flagpoles, and
ranks 1 to 7 need only coarse invariants per level once the overflows of rank 1 are bounded.

---

## 9. Coarse Bit-Masked Potential Family (`psi_0`–`psi_3`)

> **Measurement, not proof:** Every number in Sections 9–11 is **measurement and
> falsification** on the lifted machine; **none of it is proved**. Zero violations across
> `10^8`–`10^9` transitions hardens each `psi_k`, and one-step abstract closure measures how
> much of the resulting candidate certificate already closes under the existing known-bits
> abstract interpreter (`tools/lift/abs`), but only the proved Rattle checker establishes
> soundness.

The full arithmetic potential `phi` (`16,398` steps) computes divisions, piecewise-linear
velocity terms, sub-pixel carries, and multi-slot enemy distances. By contrast, the proved
certificate checker (`RLFT` v1) represents each **member** as a single bit-mask cube — one
`(val, mask)` constraint per RAM byte and CPU register — with **one constant `h`** on the
member. To bridge `phi` to the checker, we extended `tools/lift/gap/phi.{h,c}` with a
bit-masked position-bucket mode (`bucket <shift>`, reading only the page byte and the top
`8 - shift` bits of the low coordinate via mask `0xFF << shift`) and exact per-node and global
read-mask reporting (`phi_node_read_mask`, `phi_global_read_mask`).

From coarsest to finest, we generated and hardened eight bit-masked potentials `psi_k` (all
game-specific parameter files, address tables, and logs live only in the private work folder):

- **`psi_0` (route alone):** reads only the bytes that identify where in the route graph the
  machine is (mode, task, world, level, sub-area, screen-load step, player state). Because any
  class with a self-loop can drop by at most `1` on exit under `psi(s) <= 1 + psi(s')`, `psi_0`
  gives the exact shortest route-hop count across the game (`180` steps, zero timers, zero
  grid, zero position).
- **`psi_1` (route + self-decrementing timers + 21-step grid — recommended first target):** adds
  the countdown timers that advance by themselves (screen loads, interim timers, pipe and
  post-flagpole animations, final victory countdown) and the 21-step grid counter with its
  freeze timer and pause flag. Still reads **zero** position, velocity, sub-pixel, or
  game-timer bytes.
- **`psi_1t` (`psi_1` + decimal game timer):** adds the three decimal game-timer digits and
  their sub-counter (`+4` bytes) so each flagpole level charges the unavoidable game-timer
  tally (`+1,785` steps over `psi_1`, still zero position or velocity).
- **`psi_2a`, `psi_2b`, `psi_2c`, `psi_2` (`psi_1` + bit-masked position buckets):** adds the
  horizontal page byte and progressively more top bits of the low coordinate (`shift = 8`
  page-only, `shift = 6` top 2 bits / 64 px per step, `shift = 4` top 4 bits / 16 px per step,
  and `shift = 2` land / `shift = 1` underwater = 4 px/step land and 2 px/step water). A
  power-of-two bucket step of 4 px/step on land automatically bounds walking, running, moving
  platforms, and wall ejection in a single mask, with zero velocity or sub-pixel bytes.
- **`psi_3` (`psi_2` + decimal game timer + non-scrolling rooms + bucketed turnarounds):**
  combines the finest bit-masked position buckets with the game-timer tally, non-scrolling
  walk-in and bonus rooms, and bucketed warp-zone / final-castle turnarounds (`11,944` steps,
  **67.1% of 17,809**, still reading zero velocity, acceleration, sub-pixel, or enemy-flight
  state).

### 9.1 Family summary (measured, `1715` Start → Victory = `17,809` L-steps)

| Variant | `psi(Start)` | `% of 17,809` | `% of phi (16,398)` | Nodes | Bytes read | Bits read | Distinct masks | Transitions checked | End checks (`viols`) | Step viols |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`psi_0`** | **180** | 1.0% | 1.1% | 1,229 | 18 | 144 | 1 | 107,601,359 | 61,326 (`0`) | **0** |
| **`psi_1`** *(rec.)* | **2,863** | 16.1% | 17.5% | 998 | 44 | 352 | 1 | **1,059,997,795** | 779,601 (`0`) | **0** |
| **`psi_1t`** | **4,648** | 26.1% | 28.3% | 998 | 48 | 384 | 1 | 107,599,559 | 97,505 (`0`) | **0** |
| `psi_2a` (page only) | 2,902 | 16.3% | 17.7% | 1,041 | 45 | 360 | 1 | 107,600,459 | 85,489 (`0`) | **0** |
| `psi_2b` (top 2 bits) | 3,242 | 18.2% | 19.8% | 1,041 | 46 | 362 | 2 | 107,600,159 | 85,489 (`0`) | **0** |
| `psi_2c` (top 4 bits) | 4,588 | 25.8% | 28.0% | 1,041 | 46 | 364 | 2 | 107,600,159 | 85,489 (`0`) | **0** |
| **`psi_2`** (4 / 2 px) | **10,140** | 56.9% | 61.8% | 1,041 | 46 | 367 | 2 | 107,600,159 | 85,489 (`0`) | **0** |
| **`psi_3`** | **11,944** | 67.1% | 72.8% | 1,041 | 50 | 399 | 2 | 107,600,159 | 85,489 (`0`) | **0** |

*All eight variants read every byte through a single exact mask (`0xFF`) except the low
position coordinate in `psi_2b`–`psi_3`, which adds one partial mask (distinct non-zero masks
`= 2`). The 44 bytes of `psi_1` comprise the 18 route bytes, 3 grid/pause/freeze bytes, 4
countdown/load timers, 4 animation/interim counters, and 15 bytes for the five enemy-slot
entries that carry the final-castle victory timer.*

### 9.2 Per-level breakdown (`1715`, L-steps, same level boundaries as Section 7)

| Level | `1715` | `psi_0` | **`psi_1`** | `psi_1t` | `psi_2a` | `psi_2b` | `psi_2c` | `psi_2` | **`psi_3`** | Full `phi` (`s5`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Start → `1-1` | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| **1-1** | 1,899 | 19 | 300 | 699 | 303 | 340 | 486 | 990 | 1,412 | 1,782 |
| **1-2** | 1,868 | 30 | 396 | 396 | 390 | 423 | 555 | 1,084 | 1,154 | 1,699 |
| **4-1** | 2,227 | 19 | 313 | 712 | 318 | 360 | 526 | 1,190 | 1,553 | 2,076 |
| **4-2** | 1,726 | 30 | 422 | 422 | 418 | 436 | 507 | 792 | 864 | 1,216 |
| **8-1** | 3,041 | 19 | 308 | 602 | 322 | 392 | 672 | 1,789 | 2,026 | 3,000 |
| **8-2** | 2,142 | 19 | 312 | 711 | 316 | 356 | 515 | 1,152 | 1,516 | 2,097 |
| **8-3** | 2,100 | 19 | 312 | 606 | 316 | 356 | 513 | 1,144 | 1,408 | 1,908 |
| **8-4** | 2,805 | 24 | 499 | 499 | 518 | 578 | 813 | 1,998 | 2,010 | 2,619 |
| **Total (L-steps)** | **17,809** | **180** | **2,863** | **4,648** | **2,902** | **3,242** | **4,588** | **10,140** | **11,944** | **16,398** |
| **Gap vs. 17,809** | 0 | 17,629 | 14,946 | 13,161 | 14,907 | 14,567 | 13,221 | 7,669 | 5,865 | 1,411 |

### 9.3 Violations found while building `psi_0`–`psi_3` and how each was priced

Every violation surfaced by `phi-check` on the coarse family was a real game transition or an
interaction between discretization and an already-known mechanism (full violation logs are in
the private work folder):

1. **Underground warp-level pipe exit and halfway respawn (`psi_0`):** exiting a horizontal
   pipe in the second warp level passes through the generic sub-area reload state, and
   re-entering after a halfway respawn clears the halfway flag into the underground drop node;
   both edges were added to the route-only graph.
2. **Wrong-pipe descent and reload in the final castle (`psi_0`):** descending any non-forward
   pipe in the looping castle rooms reloads into the first room regardless of the destination
   page, and taking damage mid-descent returns to the originating room; adding room-scoped
   wrong-pipe nodes and a catch-all first-room reload resolved all violations without lowering
   `psi_0(Start)`.
3. **Discrete bucket drop vs. grid freeze during wall ejection (`psi_2a`–`psi_3`):** unlike
   continuous position (where a 1-pixel wall ejection costs `0.4` steps, so `0.4 + 0.5 <= 1.0`
   when a grid-freeze timer decays concurrently), crossing a discrete bucket boundary drops the
   bucket term by a full `1.0` step, producing a `1.5`-step (rounded to `2`) drop when combined
   with grid rounding during a freeze. Dropping grid-ceiling rounding on bucketed play and
   pre-play edges (while retaining it on interim screens, post-flagpole stages, and warp
   transitions) eliminated the violation cleanly across all five bucketed variants.
4. **Coarse-bucket walk-through shortcut in the final castle (`psi_2a`):** under page-only
   buckets (256 px/step), walking through the looping rooms without using the forward pipe
   costs fewer bucket steps than the pipe's fixed load animation, so wrong-pipe reload nodes
   also had to carry the walk-through edge.
5. **Off-route halfway respawn missing level tail (`psi_1`, found at 347M transitions):** in
   the first `10^9`-scale campaign on `psi_1`, two random-walk pit deaths in an off-route world
   dropped by 158 and 164 steps because halfway-respawn load nodes off the warp route bypassed
   the level's own post-flagpole sequence. Routing every non-warp halfway respawn through its
   own play node fixed both `psi_1` and `psi_1t` with zero effect on `psi(Start)`, after which
   `psi_1` survived `1,059,997,795` transitions (`5` independent RNG shards, `779,601` end
   checks) with zero violations.

**Recommendation:** **`psi_1` (`2,863` steps)** is our recommended first whole-game
certificate target. It delivers `15.9x` the bound of `psi_0` without requiring any position,
velocity, or speed-limit invariant, uses a single full-byte mask across 44 bytes, and keeps the
sampled class table under 45,000 members (~952 MB plain text). `psi_1t` (`4,648` steps) adds
`+1,785` steps for only four extra bytes, but multiplying active play by ~400 decimal timer
states inflates the unsplit class table by roughly an order of magnitude; it becomes the clear
second target once timer states are handled relationally or by a compact split. `psi_3`
(`11,944` steps) shows that coarse power-of-two position buckets alone recover **72.8%** of the
full arithmetic `phi` without touching velocity or sub-pixel physics.

---

## 10. Sample-Driven Member Hulls, Concrete Fixpoint, and `RLFT` Mapping

### 10.1 Construction (`lift-gap members`)

`tools/lift/gap/members.{h,c}` implements a generic candidate-certificate generator:

1. **Equivalence class key:** For each concrete state at handler entry, evaluate `psi` to find
   its matched route node `n` and extract the values of all bytes in `phi_node_read_mask(n)`
   masked by their per-node bit masks (plus the `started` bit for pre-Start vs. post-Start
   separation). By construction, `psi` is constant on every class (`constancy_viols` is
   checked on every observation).
2. **Bit-hull accumulation:** Across all four sampling phases (all 20 published runs,
   exhaustive 256-input P1 + 64 P2/joint sweeps, adversarial beam search, and multi-style
   random walks), each class maintains the bitwise meet (exact known-bits hull `(val, mask)`)
   over all 2,048 RAM bytes, all 7 byte-sized registers (`A, X, Y, S, P, shift0, shift1`), and
   all `TriBool` control flags, along with a reservoir of concrete samples.
3. **Concrete fixpoint widening:** Using a multi-threaded worker pool (`--threads`), every
   stored concrete sample in every class is stepped across all 256 controller-1 inputs plus 64
   controller-2 / joint inputs. Every concrete successor is checked for `psi(c') >= psi(c) - 1`,
   recorded in the class successor graph, and folded into its class hull (adding any newly
   discovered class). Rounds repeat until a fixpoint is reached (`0` new classes and `0` bits
   dropped across all stored samples).

### 10.2 Plain-text format and field-for-field `RLFT` v1 mapping

`lift-gap members` writes two plain-text files in the private work folder:

- **Member file (`# rlft-members-v1`):** header lines `# rlft-members-v1`, `# goals
  ADDR:VAL:MASK ...`, `# count N`, followed by one line per class:
  ```text
  id=<u32> h=<i32> kind=<KIND_*> pc=<HEX4|*> started=<0|1|2> \
    a=<V:M> x=<V:M> y=<V:M> s=<V:M> p=<V:M> sh0=<V:M> sh1=<V:M> \
    nmi=<0|1|2> vb=<0|1|2> np=<0|1|2> ni=<0|1|2> str=<0|1|2> dmc=<0|1|2> mut=<u32> \
    node=<NAME> samples=<u64> ram=<ADDR4:VAL2:MASK2,...|->
  ```
- **Successor graph (`# rlft-graph-v1`):** header lines `# rlft-graph-v1`, `# edges E`,
  followed by one line `<src_id> <dst_id> <observed_count>` per directed edge (sorted).

Every line maps field-for-field onto the binary `RLFT` v1 tables:

| Text field | `RLFT` v1 table & field | Size / encoding |
|---|---|---|
| `# goals ADDR:VAL:MASK` | `GoalRec.{addr, val, mask}` | 4 B each; `(val & !mask) == 0` |
| `id` | Index in `MemberRec[]` | `0 .. member_count - 1` |
| `h` | `MemberRec.h` | `u32` (non-negative lower bound) |
| `kind` | `MemberRec.kind` | `0=KIND_ZERO` (`h==0`), `2=KIND_UNTIL_RTI` (`h>0`) |
| `pc` (`HEX4` vs. `*`) | `MemberRec.{pc_known, pc}` | `1` + `u16` if exact; `0` + `0` if `*` |
| `started` | `MemberRec.started` | `TriBool` (`0=False, 1=True, 2=Any`) |
| `a, x, y, s, p, sh0, sh1` | `MemberRec.{a..shift1}_{val, mask}` | `2` B each (`AbsByte`, canonical) |
| `nmi, vb, np, ni, str, dmc` | `MemberRec.{nmi_enabled..dmc_active}` | `TriBool` (`1` B each; `dmc=0` supports `require_dmc_silent`) |
| `mut` | `MemberRec.min_until_tick` | `u32` |
| `ram=ADDR:VAL:MASK,...` | Contiguous slice `RamRec[ram_start .. +ram_len]` | 4 B each, strictly ascending `addr`, `mask != 0` |
| Graph edges `(src, dst)` | Contiguous slice `TargetRec[start .. +len]` | `u32` target member index |
| `node`, `samples` | Diagnostic metadata only | Omitted in binary `RLFT` |

**What the text format cannot yet supply for a complete `RLFT` binary:**

1. **`InputNodeRec[]` input-partition DAG:** the graph file gives the flat union of observed
   successor classes per member (equivalent to a single `INPUT_LEAF` with no bit-splits). Dead
   steps and steps whose single abstract exit covers all inputs need no split, but decision
   steps that branch to different `h` values on a specific button (e.g., pressing Start on the
   title screen) require `INPUT_SPLIT` nodes partitioning the 16 `(pad0, pad1)` bits.
2. **Boundary boilerplate:** `Header.init_member` (a `KIND_UNTIL_NMI` member stepping from
   power-on through the reset sequence to the first NMI) and `Header.all_states_member`
   (`KIND_ZERO`, `h=0`, all fields unconstrained, `ram_len=0`), plus `Header.{flags, bound_t,
   max_nodes, prg_len}`.
3. **`KIND_SPLIT` and mid-frame cutpoints:** `KIND_SPLIT` intermediate nodes (strictly ordered
   `i < child_zero, child_one`) and `KIND_UNTIL_PC` / `KIND_UNTIL_NMI` cutpoints (needed to
   merge normal frames with `$2002`-loop overrun frames).

**Format-expressiveness findings (`RLFT` v1 vs. bit-masked potentials):**

1. **Non-cube predicates create overlapping hulls:** because `RLFT` members are single bitwise
   cubes `(val, mask)` per byte, non-power-of-two ranges and ordered fallback predicates widen
   into cubes that can intersect sibling classes. Among the `903` `psi_0` hulls, we measured
   **36 overlapping pairs** (`16` with *different* `h` values and `20` with the same `h`).
   Overlapping members are still sound in `RLFT` (a concrete state in two members satisfies
   both bounds), provided each member's own cube is closed under its own `h`; where the widened
   cube admits an out-of-range value (such as the 3 `UNSAFE` jump-table members below), a
   `KIND_SPLIT` DAG is required to partition the non-convex set into exact cubes.
2. **Carry across bit-mask bucket boundaries (`psi_2`–`psi_3`):** in a bit-cube domain without
   relational constraints, adding a small constant (`+2` or `+3`) to a bucketed coordinate
   whose low bits are unknown (`mask = 0xFC`) smears carry uncertainty into bit 2 (`mask =
   0xF8`), straddling two adjacent buckets in a single abstract exit. Closing bucketed
   potentials in `RLFT` therefore requires either pre-step `KIND_SPLIT` down to exact low bits
   (a `4x` member factor) or a domain extension (intervals / octagons).

### 10.3 Member statistics (`psi_0` and recommended `psi_1`, measured)

| Metric | `psi_0` (`h(Start) = 180`) | **`psi_1` (`h(Start) = 2,863`)** |
|---|---:|---:|
| Total classes (members) | **903** | **44,342** |
| Directed edges in successor graph | 1,520 | 76,769 |
| Plain-text member file size | 19.8 MB (`19,820,037` B) | 951.9 MB (`998,124,314` B) |
| Concrete fixpoint rounds to convergence | 3 | 61 (`0` new classes / `0` bits at round 61) |
| Classes added during concrete fixpoint | 0 | 1,338 |
| Hull bits dropped during concrete fixpoint | 921 | 2,567,101 |
| `psi` constancy violations / step violations | **0 / 0** | **0 / 0** |
| Total known bits across all members | 13,502,727 | 702,472,061 |
| Avg fully-known RAM bytes / member (of 2,048) | 1,732.6 (84.6%) | 1,898.6 (92.7%) |
| Avg partly-known RAM bytes / member | 246.2 (12.0%) | 130.8 (6.4%) |
| Avg fully-unknown RAM bytes / member | 69.2 (3.4%) | 18.6 (0.9%) |
| Classes with `< 10` samples | 0 (0.0%) | 397 (0.9%) |
| Classes with `< 100` samples | **9** (1.0%) | **433** (1.0%) |
| Classes with `100 .. 999` samples | 37 (4.1%) | 2,237 (5.0%) |
| Classes with `>= 1,000` samples | 857 (94.9%) | 41,672 (94.0%) |

**Three largest class families (what drives class count):**

- In **`psi_0` (`903` classes):** route-only nodes split only on sub-mode, screen-load counter,
  or page bucket inside the looping final castle (`12` classes in the largest single node; `6`
  in sub-area warp-reload and level-entry nodes).
- In **`psi_1` (`44,336` classes):** class count is dominated by **Cartesian products of two
  independent counters/timers** read simultaneously on the same node:
  1. **Active-play nodes (`1,353` / `1,243` / `1,011` classes in the top three levels):**
     product of the 21-step grid counter (`21` phases) × the grid-freeze timer (which takes
     dozens of values during power-up/damage animations) × the pause flag.
  2. **Pipe-animation nodes (`1,280` classes in the largest bonus-exit pipe):** product of the
     pipe-animation countdown timer (~60 steps) × the 21-step grid counter (`21` phases).
  3. **Post-flagpole sequence nodes (`1,209` / `1,177` / `1,010` / `965` classes in the top
     stages):** product of the post-flagpole sub-timer × the 21-step grid counter (× freeze
     timer).

---

## 11. One-Step Abstract Closure (`lift-gap abs-close`)

> **Provisional (2026-12-20).** Every verdict in this section comes from the abstract step of
> `tools/lift/abs`, which an independent review has since shown to be unsound
> ([#32](https://github.com/mikolalysenko/ratnes/issues/32)): it can drop paths, unsafe ones
> included. `CLOSED` and the absence of `UNSAFE` therefore say less than they read until the
> section is rerun on the repaired step. The potentials of sections 5 to 9 and the concrete
> fixpoint of section 10 do not use that step.

To measure how close these concrete hulls already are to a machine-checked invariant, we linked
`tools/lift/abs/{rom.c,step.c}` (read-only) into `lift-gap abs-close`. Each non-zero member's
hull is converted to an `AbsState` and stepped once through `abs_step_nmi` (`KIND_UNTIL_RTI`)
with **both controller inputs completely unknown (`top`)** and full R1 safety and
side-condition checks enabled. Each stepped member is classified as:

- **`CLOSED`:** the abstract step completed with zero safety violations, and every abstract exit
  is a subset of some member with `h' >= h - 1`.
- **`ESCAPE`:** the abstract step completed safely, but at least one exit fell outside all
  members with `h' >= h - 1`. We record which bytes escaped and whether weakening only
  *non-key* bits of the closest valid target (`--widen-rounds`) absorbs the escape without
  violating any key bit or lowering `h`.
- **`GIVEUP`:** the abstract step hit an internal budget (`path_limit = 2,048`,
  `write_limit`, `jump_limit`, or `total_instr_limit = 2,000,000`).
- **`UNSAFE`:** the abstract step reported a possible R1 safety violation (such as an indirect
  jump target leaving ROM).

### 11.1 Closure results on `psi_0` (`903` total, `2` zero, `901` stepped, all 65,536 inputs unknown)

| Pass | Closed | `% closed` | Escape (`widenable`) | Give-up | Unsafe |
|---|---:|---:|---:|---:|---:|
| **Round 0** (raw concrete sample hulls) | 124 / 901 | **13.8%** | 324 (`324` — 100%) | 450 | 3 |
| Round 1 (after 1 non-key hull widening) | 342 / 901 | 38.0% | 106 (`106`) | 450 | 3 |
| Round 2 | 401 / 901 | 44.5% | 47 (`47`) | 450 | 3 |
| Round 3 | 418 / 901 | 46.4% | 30 (`30`) | 450 | 3 |
| Round 4 | 420 / 901 | 46.6% | 28 (`28`) | 450 | 3 |
| Round 7 | 429 / 901 | 47.6% | 19 (`19`) | 450 | 3 |
| **Round 8 (fixpoint, `0` bits changed)** | **448 / 901** | **49.7%** | **0 (`0`)** | **450** | **3** |

**Key finding:** Every single `psi_0` member whose abstract step completed without hitting a
budget or safety limit closed **100% (`448 / 448`)** after weakening only non-key bits across
169 non-key RAM addresses (sound-channel counters, the unkeyed 21-step grid counter, the frame
counter, VRAM/music buffer pointers, and scratchpad bytes; **zero** registers and **zero**
route-key bits escaped). Furthermore, widening non-key bits did **not** create a single new
`GIVEUP` or `UNSAFE` (`450` and `3` remained invariant from Round 0 through Round 8).

By game phase (after Round 8):
- **Loading and interim screens:** **`446 / 582` (76.6%) CLOSED**, `133` give-up, `3` unsafe.
- **Title, death, and game over:** **`2 / 21` (9.5%) CLOSED**, `19` give-up.
- **Active play (`0 / 106`), flagpole/victory (`0 / 151`), pipes/vines/intros (`0 / 29`),
  other (`0 / 12`):** **0% closed** — every single member hits an abstract-step `GIVEUP` before
  reaching `RTI`.

### 11.2 Ranked obstacles and what each needs from the abstract domain

All `453` non-closed `psi_0` members (`450` `GIVEUP` + `3` `UNSAFE`) cluster tightly into five
distinct causes (exact PCs and per-address escape counts are in the private work folder):

| Rank | Outcome & cause | Members | Share of non-closed | What happens in the handler | What the abstract domain needs |
|---:|---|---:|---:|---|---|
| **1** | `GIVEUP` (`path_limit`) — VRAM transfer loop | **323** | **71.3%** | A tight loop copies bytes from the VRAM update buffer to the PPU data port while decrementing a length counter; because the length byte is unknown, each iteration forks on the loop branch until `path_limit = 2,048`. | **Loop-head widening / PPU-write loop summary:** collapse loops that only stream to the write-only PPU data port and advance a pointer/counter. Eliminating this single site unlocks >70% of all remaining members. |
| **2** | `GIVEUP` (`total_instr_limit`) — clear, scroll, and engine loops | **68** | **15.0%** | Loops with unknown trip counts (memory clears, attribute/scroll updates, engine sweeps) exhaust the `2,000,000`-instruction budget across forked paths. | **Loop invariant / widening at backward branches** instead of unrolling unknown trip counts. |
| **3** | `GIVEUP` (`write_limit`) — tile-buffer and OAM sprite shadow writes | **51** | **11.3%** | Indirect indexed stores to the metatile block buffer (`31`) and indexed stores to the 256-byte OAM sprite shadow page (`20` across three sites) fan out past the scatter-write cap when the index has unknown bits. | **Write-only region abstraction for OAM shadow RAM** (never read back by gameplay logic) plus coarse sound widening over bounded buffer ranges instead of aborting on `write_limit`. |
| **4** | `GIVEUP` (`jump_limit`, `5`) + `UNSAFE` (`pc_out_of_rom`, `3`) — indirect jump-table dispatch | **8** | **1.8%** | The indirect jump-table helper loads a handler address from a table indexed by a partially unknown byte; either the index fans out past `jump_limit`, or a non-convex hull includes an out-of-range index pointing outside ROM (all 3 `UNSAFE` hits occur on level-entry setup frames). | **`KIND_SPLIT` on the jump-table index byte** (or an interval/value-set bound keeping the index inside the table). |
| **5** | `GIVEUP` (`path_limit`) — audio engine and NMI exit fan-out | **4** | **0.9%** | Path explosion inside audio-channel updates (`3`) and NMI epilogue (`1`). | **Dead-region / audio-RAM abstraction** (audio state does not feed back into gameplay or route bytes). |

*Note: one member may hit a loop-budget `GIVEUP` before reaching later sites (e.g., an active
play member blocked at Rank 1 may subsequently encounter Rank 3 once Rank 1 is summarized);
solving Rank 1 first is therefore the highest-leverage next step for `tools/lift/abs`.*

---

## 12. Member Refinement, Pre-Start Clock, Separate Checker, and `psi_1` Closure at Scale

> **Provisional (2026-12-20), and nothing here is a checked bound.** Everything below on the
> target game is measurement. The closure verdicts (`CLOSED`, `ESCAPE`, `GIVEUP`, `UNSAFE`)
> of 12.1, 12.2 and 12.4, including the stepping of sampled states with free inputs in 12.1,
> come from the abstract step of `tools/lift/abs`, and the acceptance in 12.3 from its checker
> `lift_abs_check`. An independent review has shown both to be unsound
> ([#32](https://github.com/mikolalysenko/ratnes/issues/32)): the step can drop paths, unsafe
> ones included, and the checker links the same step, image loader and decoder as the
> generator, so it is not an independent check. In particular the conclusion of 12.1, that
> the flagged members are an artefact of merging and not a path on which the program
> counter leaves the program, is plausible but not established: 3 members of `psi_0` and
> 212 of `psi_1` stay flagged until that is settled on a sound step. Only the pre-Start
> measurement in 12.3 uses this tool's own exact interpreter.

### 12.1 Resolution of the three `UNSAFE` members in `psi_0`

All three `UNSAFE` reports (`pc_out_of_rom`) on `psi_0` were investigated before any further
refinement:

- **Concrete reachability check:** replaying all 20 published runs yielded **12,966** concrete
  states landing in those three level-entry nodes (`4,929`, `4,230`, and `3,807`). Stepping
  every one of those 12,966 concrete states through `abs_step_nmi` with all 65,536 two-controller
  inputs free produced **0 unsafe steps and 0 give-ups**.
- **Cause:** each of those three level-entry nodes merged exactly **two** distinct valid
  sub-area ROM pointer pairs into a single bit-cube hull. Widening the high pointer byte
  across two valid ROM pages spanned non-data ROM bytes, causing an indirect jump-table
  lookup to read an out-of-ROM address.
- **Fix via refinement (`--refine-key`):** adding those four pointer bytes to the partition
  key (`R1` below) multiplied `psi_0` by only **1.06×** (`903 → 957` classes) and dropped
  `UNSAFE` from **3 to 0**.

### 12.2 Member refinement vs. abstract-step capabilities on `psi_0`

We extended `lift-gap members` and `lift-gap abs-close` with a generic `--refine-key FILE`
option and ran both a cumulative RAM-group ablation across all `901` `psi_0` members and live
member-refinement + widening runs (`R1`: 4 ROM-pointer bytes; `R2`: 8 loading/mode/display-control
bytes), alongside measuring exact class-multiplication factors across all 20 runs (`1,030,359`
steps, base `840` trace classes):

**Closure table (before and after member refinement on `psi_0`):**

| Configuration | Stepped members | Factor | Raw closed (R0) | Final closed | Escape | Give-up | Unsafe |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline `psi_0` (R8 fixpoint) | 901 | 1.00× | 124 (13.8%) | **448 (49.7%)** | 0 | 450 (49.9%) | 3 (0.3%) |
| `R1`: +4 ROM-pointer bytes (R8 fixpoint) | 956 | 1.06× | 131 (13.7%) | **464 (48.5%)** | 0 | 492 (51.5%) | **0 (0.0%)** |
| `R2`: +8 load/display-ctrl bytes (R10) | 4,834 | 5.36× | **1,416 (29.3%)** | **2,584 (53.5%)** | 185 (`177` widen.) | 2,063 (42.7%) | 2 (0.04%) |

**Why member refinement alone cannot close the remaining give-ups (per-family verdict):**

Peeling back the top blocker in ablation showed that the five give-up families are **nested**:
pinning the entire display buffer clears all 323 display-loop give-ups (`323 → 0`), yet moves
safe-completing members only from `448` to `449` (`+1`), because those same members
immediately hit pure-RAM indexed/indirect writes (`51 → 244`) and indirect jump tables
(`5 → 125`) later in the same NMI handler. Even pinning over 630 bytes of RAM simultaneously
still leaves 151 members giving up on object/block arrays. Measured multiplication factors
over the 20 runs settle which families belong to refinement vs. the abstract step:

| Give-up family | Baseline / post-display-loop members | Refinement factor (all / active play) | Can refinement close it? |
|---|---:|---:|---|
| 1. `UNSAFE` ROM-pointer merge | 3 / 0 | **1.06×** / 1.1× | **Yes** (`R1` eliminates all 3) |
| 2. Loading/mode dispatch selectors | 133 loading give-ups | **2.4×** / 3.4× | **Partially** (`R2` raises loading closure to 79.3% and title/death to 43.1%) |
| 3. Multi-slot object jump tables (`jump_limit`) | 5 / **125** | **15.9×** / 48.6× | **Expensive** — loop-head join across slots avoids `k^5` fan-out |
| 4. Display-buffer streaming loop (`path_limit`) | **323** / 0 | **282.8×** / 897.3× | **No** — needs loop-head widening / PPU-write loop summary |
| 5. Sprite-shadow & indirect tile-buffer writes (`write_limit`) | 51 / **244** | **494×–547×** / 1,532×–1,757× | **No** — needs bounded pure-RAM weak updates above `write_limit = 32` |
| 6. Clear/carry/audio loops (`total_instr_limit` + audio `path_limit`) | 71 / 75+ | **606.2×** / 1,924.6× | **No** — needs general loop-head widening + `< N` unsigned intervals |

Each uncloseable pattern (with member counts and minimal synthetic 6502 reproducers) was
recorded as a concrete request to the `tools/lift/abs` owner.

### 12.3 Pre-Start clock and standalone checker (`RATABS01` / `lift_abs_check`)

- **Pre-Start minimum across all sampled states:** Sweeping all idle waits `w = 0..4,000`
  (boot, interactive title, demonstration, post-demonstration title) plus 100 random
  2,500-step trajectories with arbitrary non-Start inputs on both controllers (**254,001**
  pre-Start states total, testing both P1 Start and P2 Start) showed that every `psi_k` is
  **strictly constant** across every reachable pre-Start state:
  - `psi_0`: `min = max = 180` (`179` immediately after P1 Start or P2 Start, `0` violations);
  - `psi_1`: `min = max = 2,863` (`2,862` immediately after P1 Start or P2 Start, `0` violations);
  - `psi_1t`: `4,648`, `psi_2`: `10,140`, `psi_3`: `11,944` (all `0` violations).
- **How pre-Start enters a `RATABS01` certificate:** Under `CERT_CLOCK_AFTER_START`, every
  pre-Start (`phase == 0`) member carries `h = T` (`180` for `psi_0`, `2,863` for `psi_1`),
  stays in `phase == 0` with `cost = 0, h' = T >= h` whenever neither controller holds Start,
  and transitions to `phase == 1` with `cost = 1, h' >= T - 1` whenever Start is held on
  either controller. A closure of the pre-Start phase (the withdrawn 83,389-member one of
  [lift-abstract.md](lift-abstract.md) was of this shape) would therefore plug into any
  `psi_k` certificate as its `phase == 0` component with constant `h = T`, once a sound
  checker accepts one.
- **Standalone checker compatibility (`tools/lift/abs/cert.h` & `cert_check.c`):**
  **`RATABS01` and `lift_abs_check` already support cyclic potential certificates with zero
  required format or checker changes.** Because a self-loop `m -> m` in `phase == 1` satisfies
  `h' = h >= h - 1`, arbitrary potential graphs without a step counter satisfy conditions 1–5.
  We added `--export-cert FILE` to `lift-gap abs-close` and tested end-to-end on our
  synthetic NROM image (`tests/test_lift_gap.py`) that `lift_abs_check` accepts
  the exported 5-member cyclic `psi_0` certificate; with the checker as it stands this pins
  the file format and the plumbing, not the bound (`CERT_OK bound=3 members=5
  checked_steps=6 checked_exits=11 unsafes=0 giveups=0`).

### 12.4 Sharded `abs-close` across all 44,342 `psi_1` members (`h(Start) = 2,863`, measured)

Adding `--start-idx S --end-idx E` and 64-bit word-accelerated early-abort escape scanning to
`lift-gap abs-close` allowed all **44,342** `psi_1` members (`44,341` stepped, `1` zero) to be
evaluated across 8 resumable shards of ~5,543 members (1.4–5.1 min per shard, 4 cores, Round 0
raw hulls before widening):

- **Overall `psi_1` (Round 0 raw):** **`8,795` closed (`19.8%`)**, **`14,047` escape
  (`31.7%`; `12,169` = `86.6%` widenable → `20,964` = `47.3%` closed + widenable)**,
  **`21,287` give-up (`48.0%`)**, **`212` unsafe (`0.5%`, all the same unsplit ROM-pointer
  over-approximation)**.

**`psi_1` closure by game-phase family (Round 0 raw hulls):**

| Family | Total | Raw closed | `% closed` | Escape | Widenable | Closed + widenable | Give-up | Unsafe |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Loading & interim screens | 6,980 | 3,823 | **54.8%** | 2,885 | 2,885 | **96.1%** | 270 | 2 |
| Active play | 10,629 | 3,362 | **31.6%** | 1,896 | 1,896 | **49.5%** | 5,161 | 210 |
| Pipe, vine & intro animations | 5,882 | 36 | 0.6% | 1,989 | 1,989 | 34.4% | 3,857 | 0 |
| Post-flagpole & victory | 20,782 | 1,574 | 7.6% | 7,275 | 5,397 | 33.5% | 11,933 | 0 |
| Title, death & game over | 20 | 0 | 0.0% | 2 | 2 | 10.0% | 18 | 0 |
| Other | 49 | 0 | 0.0% | 0 | 0 | 0.0% | 48 | 0 |
| **Total (`44,341` stepped + `1` zero)** | **44,342** | **8,795** | **19.8%** | **14,047** | **12,169** | **47.3%** | **21,287** | **212** |

**`psi_1` blockers by obstacle category (`21,499` give-ups + unsafes — obstacle shift vs. `psi_0`):**

| Rank | Obstacle category | Count | Share of `psi_1` blockers | Share in `psi_0` |
|---:|---|---:|---:|---:|
| **1** | `GIVEUP` (`total_instr_limit`) — clear, scroll, carry & engine loops | **10,406** | **48.4%** | 15.0% |
| **2** | `GIVEUP` (`write_limit`) — pure-RAM stores (tile buffer `3,091`, sprite shadow `1,014`, display/attr buffer `646`, other `4`) | **4,755** | **22.1%** | 11.3% |
| **3** | `GIVEUP` (`path_limit`) — display-buffer PPU streaming loop | **3,041** | **14.1%** | 71.3% |
| **4** | `GIVEUP` (`path_limit`) — audio-channel & NMI epilogue loops (`1,539` + `225`) | **1,764** | **8.2%** | 0.9% |
| **5** | `GIVEUP` (`jump_limit`) — indirect jump-table dispatch | **1,321** | **6.1%** | 1.1% |
| **6** | `UNSAFE` (`pc_out_of_rom`) — unsplit sub-area ROM pointers | **212** | **1.0%** | 0.7% |

Two structural lessons emerge at 2,863 steps: (1) tighter timer/grid hulls already lift active
play from **0.0%** (`psi_0`) to **31.6% raw / 49.5% closed+widenable** (`psi_1`) and loading
screens to **96.1% closed+widenable**; and (2) **loop widening** (`total_instr_limit` +
streaming/audio `path_limit` = **70.7%**) plus **bounded pure-RAM weak updates** (**22.1%**)
together cover **92.8%** of all `psi_1` blockers.
