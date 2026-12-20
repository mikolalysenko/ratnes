# Measuring the Potential-to-Record Gap in Super Mario Bros.

> **Status: measurement and falsification only — nothing in this document is proved.**
> Every bound, phase duration, write-site table, and candidate invariant below is measured from
> console RAM traces of nine published runs and from adversarial beam search on the lifted
> machine **L** ([optimality.md](optimality.md)). A fact counts as proved only when a Rattle
> proof or checked certificate establishes it.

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

### Project clock: console frames vs. L-steps

Per [optimality.md](optimality.md), the project clock starts on the first frame/step that sees
Start and ends on the first frame/step reaching victory mode in World 8 (`$0770 == 2` and
`$075F == 7`), **counting both ends inclusively**:

- **Console frames (run 1715):** Start first held on frame 40, victory reached at end of frame
  17,865 → `17,865 − 40 + 1 = 17,826` frames.
- **L-steps (NMI handler executions in L):** Start first seen on step 34 (0-based), victory
  reached on step 17,842 → `17,842 − 34 + 1 = 17,809` L-steps.
- **Difference (`17,826 − 17,809 = 17` lag frames):** Every single one of the 17 console lag
  frames after Start (numbered here by the RAM trace record, which is sampled at the vertical blank that ends a frame, before that blank's handler runs; in the movie's own zero-based frame numbers, used by [smb-tricks.md](smb-tricks.md) and [semantics-search.md](semantics-search.md), each is one higher: 42, 612, 926, ...; records 41, 611, 925, 1943, 2442, 3813, 6041, 6540, 7219, 7770, 10812,
  12955, 15056, 15794, 16231, 16596, 17466) occurs on an area-load transition (`$0772: 0 → 1`,
  1 lag frame per area load, 0 lag frames during gameplay). Because a lower bound on L-steps is
  also a sound lower bound on console frames (`console_frames = L_steps + lag_frames ≥ L_steps`),
  Section 3 reports gaps against **both** 17,809 L-steps and 17,826 console frames.

> **Clarification on [timing.md](timing.md):** `timing.md` observes that level-to-level console
> frame counts between `$0772 == 0` splits are not `0 (mod 21)` (e.g. `1-2 → 4-1` is `1 mod 21`,
> `1-1 → 1-2` is `12 mod 21`). Measurement explains both discrepancies completely:
> (1) `$0772 == 0` occurs *before* the interim screen (`$0772 == 1`) snaps to the 21-step grid,
> whereas `$0772 == 2` (active area load completion) lands at `$077F == 4` on **every** level
> (`1-1` through `8-4`), making every `task=2 → task=2` level duration in L-steps an **exact
> multiple of 21**; and (2) console frame counts add the 1–3 area-load lag frames inside each
> level.

---

## 1. Anatomy of the Fastest Run (TASVideos 1715)

### 1.1 Decision steps (controller 1 and controller 2)

On every step where the NMI handler polls controllers, it shifts `$4016/$4017` into four raw
joypad buffer bytes (`$06FC`, `$06FD`, `$074A`, `$074B`) using read-modify-write `ROL`
instructions. On loading steps, those four bytes are the *only* bytes in RAM that differ across
all 256 inputs on P1 or P2. Measuring distinct next states over **backward-live RAM** along the
trace (`lift-gap decisions --live --ignore 06FC,06FD,074A,074B --both`) gives exact branching:

- **Controller 2 (`$4017`):** matters on **only 9 steps** in the entire 17,845-step run —
  steps 26..34 (the interactive title screen, where P2 Start/Select mirrors P1, giving 3 total
  joint `(P1, P2)` outcomes: idle / Select / Start). On every step from step 35 through victory
  (step 17,842), **0 steps** depend on controller 2 (`p2_distinct == 1`).
- **Controller 1 (`$4016`), all 256 inputs vs. non-Pause (128 inputs with Start = 0):**
  During `task=3` animations (pipes, flagpole slide, castle walk, timer countdown, frame-rule
  wait), all movement buttons are ignored, *except* Start toggles Pause (`$0776`), freezing
  `$077F` while `$07A7..$07AD` continues stepping. We therefore report both strictly dead steps
  (`distinct == 1` across all 256 P1 inputs) and Pause-only steps (`distinct == 2` with Start,
  `distinct == 1` without Start).

| Level | Step range (t0) | L-steps | Lags | Console frms | Dead (all 256) | Decision (all 256) | Pause-only | Dead (no Start) | Active play | P2 > 1 |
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
| 2 | 4,563 | Pause-only (`sub != 08` animations, tally, waits, spawn) |
| 3 | 53 | Title Start step (step 34: idle/Select/Start) + restricted play states |
| 4 | 4,460 | Midair (`{none/L+R, R, L}` + Pause) when `$000D` edge-latch is overwritten |
| 5, 7, 8 | 128 | Midair/transition frames with extra jump/duck/B branch |
| 9 | 2,190 | Ground control (directions × B/A + Pause) |
| 10, 11 | 71 | Ground/pipe/turnaround frames |
| 13 | 4,120 | Midair with live `$000D` A/B previous-button latch (`3 × 4 + 1`) |
| 14, 15, 16, 17, 18 | 719 | Ground/water active control with live `$000D` (`12..16 + 1`) |

(Without Start/Pause, every count `k ≥ 2` shifts down by 1 except step 34.)

### 1.2 Phases per level

Behaviour is selected by five measured RAM bytes: `$0770` (`OperMode`: 0 title, 1 game, 2
victory), `$0772` (`OperMode_Task`: 0 area init, 1 screen load / interim wait, 2 load done, 3
active), `$073C` (`ScreenRoutineTask`: `07` holds the interim wait on `$07A0`), `$000E`
(`Player_State`: `00` spawn, `02` horizontal pipe, `03` vertical pipe, `04` flagpole slide,
`05` castle walk / end-of-level, `07` entrance, `08` player control), and `$0746`
(`StarFlagTaskControl`: `0` castle walk, `2` timer tally, `3` post-tally / fireworks, `4`
frame-rule wait, `5` advance to next level).

Summary of every phase kind observed in run 1715:

| Phase | Selector bytes | Typical L-steps | Input matters? | What determines length |
|---|---|---:|---|---|
| Interim screen (`1-1` / after warp) | `t=0..2`, `73C=07` | 150..170 (+1L) | No (dead) | `$077F` phase (`150 + ((77F − 7) mod 21)`) |
| Interim screen (after flagpole) | `t=0..2`, `73C=07` | 162 (+1L) | No (dead) | Fixed (flagpole always enters `t=0` at `$077F=19`) |
| Sub-area load (pipe/room switch) | `t=0..2`, `sub=00` | 25 (+1L) | No (dead) | Fixed (`1 + 22 + 1 + 1`) |
| Level/pipe entrance | `t=3, sub=07` | 1 / 17 / 96 / 334 | Pause only | Fixed per entrance type (`1` ground, `17` drop-in, `96` pipe rise, `334` `1-2`/`4-2` intro walk) |
| Active gameplay | `t=3, sub=08` | varies | Yes (active) | Player control + physics |
| Vertical pipe descent | `t=3, sub=03` | 48 | 1st step + Pause | Fixed 48 L-steps |
| Horizontal pipe entry | `t=3, sub=02` | 52 / 160 | 1st step + Pause | Fixed per pipe (`160` in `1-1` coin room, `52` in `8-4` water) |
| Flagpole slide | `t=3, sub=04` | 0 (FPG) / 61 (`8-3`) | Pause only | Flagpole grab height `$00CE` (0 with Flagpole Glitch) |
| Castle walk | `t=3, sub=05, 746=0` | 126 (`1` in `8-2`) | Pause only | Distance from flagpole to castle door (`1` with Bullet Bill FPG in `8-2`; `112` after `sub=04` in `8-3`) |
| Game-timer tally | `t=3, sub=05, 746=2` | `T_rem + 1` (201..371) | Pause only | Leftover game timer `$07F8:$07F9:$07FA` (`T_start − floor(play_steps / 24)`) |
| Post-tally / fireworks | `t=3, sub=05, 746=3` | 32 | Pause only | Fixed 32 when `T_rem mod 10 ∉ {1,3,6}` (0 fireworks in all 5 flagpole levels of 1715) |
| Frame-rule wait | `t=3, sub=05, 746=4` | 106..126 | Pause only | `$077F` phase (`106 + 77F_at_entry`, since `$0795+X = 6` counts 6 wraps of `$077F`) |

Detailed per-level phase breakdown for run 1715 (from `task=0` to next `task=0`):

- **1-1** (`34..1932`, 1,899 L-steps + 3 lags): interim `150` (+1L) → spawn `2` → play#1 `368`
  → pipe down `48` → sub-load `25` (+1L) → drop-in `17` → coin-room play#2 `111` → horiz pipe
  `160` → sub-load `25` (+1L) → pipe rise `96` → play#3 `240` → FPG castle walk `126` → tally
  `371` (`T=370`) → post-tally `32` → rule wait `126` → flag end `1`.
- **1-2** (`1933..3800`, 1,868 L-steps + 2 lags): interim `162` (+1L) → spawn `1` → intro walk
  `334` → sub-load `25` (+1L) → drop-in `17` → play `1,280` → warp pipe down `48` → `1` init.
- **4-1** (`3801..6027`, 2,227 L-steps + 1 lag): interim `163` (+1L) → spawn `2` → play `1,443`
  → FPG castle walk `126` → tally `341` (`T=340`) → post-tally `32` → rule wait `118` → end `1`.
- **4-2** (`6028..7753`, 1,726 L-steps + 3 lags): interim `162` (+1L) → spawn `1` → intro walk
  `334` → sub-load `25` (+1L) → drop-in `17` → underground play#1 `588` → wrong-warp pipe down
  `48` → sub-load `25` (+1L) → entrance `1` → warp-zone play#2 `476` → warp pipe down `48`.
- **8-1** (`7754..10794`, 3,041 L-steps + 1 lag): interim `158` (+1L) → spawn `2` → play `2,411`
  → FPG castle walk `126` → tally `201` (`T=200`) → post-tally `32` → rule wait `109` → end `1`.
- **8-2** (`10795..12936`, 2,142 L-steps + 1 lag): interim `162` (+1L) → spawn `2` → play
  `1,496` → Bullet Bill FPG `1` → tally `339` (`T=338`) → post-tally `32` → rule wait `108` →
  end `1`.
- **8-3** (`12937..15036`, 2,100 L-steps + 1 lag): interim `162` (+1L) → spawn `2` → play `1,367`
  → flagpole slide `61` → castle walk `112` → tally `245` (`T=244`) → post-tally `32` → rule
  wait `117` → end `1`.
- **8-4** (`15037..17842`, 2,806 L-steps + 5 lags): interim `162` (+1L) → spawn `2` → room 1
  play `524` (includes 1 castle loop) → pipe `48` + sub-load `25` (+1L) + rise `96` → room 2
  play `267` → pipe `48` + sub-load `25` (+1L) + rise `96` → room 3 play `195` → pipe `48` +
  sub-load `25` (+1L) + rise `96` → room 4 underwater play `696` → horiz pipe `52` + sub-load
  `25` (+1L) + rise `96` → room 5 play `278` → victory `1`.

### 1.3 The 21-step grid ("frame rule")

Measured across all nine traces (~296,000 steps):

- **Master counter:** `$077F` (`IntervalTimerControl`) counts strictly `20, 19, ..., 1, 0, 20`
  with **0 anomalies** across all 17,845 unpaused steps of 1715 (849 wraps `0 → 20`, every
  consecutive pair separated by exactly **21 L-steps**).
- **Dependent timer bank:** Timers `$0780..$0794` decrement every step; timers **`$0795..$07A2`**
  decrement **exclusively** on steps where `$077F` wraps `0 → 20` (observed active: `$0795–$079A`,
  `$079D–$079E`, `$07A0–$07A2`).
- **Level-change gating:**
  - **Flagpole levels (`1-1`, `4-1`, `8-1`, `8-2`, `8-3`):** On entering `$0746 = 4`, the game
    loads `6` into the flagpole enemy slot's interval timer (`$0795 + X`: `$0796` in `1-1/8-1/8-3`,
    `$0798` in `4-1`, `$0799` in `8-2`). The timer expires on the 6th wrap of `$077F`
    (`$077F = 20`), taking `106 + 77F_at_entry` steps (minimum `106` when `$077F = 0`, maximum
    `126` when `$077F = 20`). One step later (`$077F = 19`), `$0772` becomes `0`, and the
    subsequent interim screen takes a fixed `161` L-steps, landing `$0772 = 2` at `$077F = 4`.
  - **Warp-pipe levels (`1-2`, `4-2`) and title Start (`1-1`):** There is no `$0746 = 4` wait;
    instead, `$0772 = 1` (`$073C = 7`) loads `$07A0 = 7`, which expires on the 7th wrap of
    `$077F` (`127 + 77F_at_load` steps, minimum `127` when `$077F = 0`), followed by 16 fixed
    draw steps — again landing `$0772 = 2` at **`$077F = 4`** on every single level!
  - **8-4:** Touching the axe sets `$0770 = 2` immediately (no grid wait).

| Transition | Goal touched (step) | Grid timer loaded (step, `$077F`, timer) | Next `task=0` (step) | Next `task=2` (step, `$077F`) | Wasted phase steps (of 0..20) |
|---|---:|---|---:|---|---:|
| Title → 1-1 | 34 (Start) | s=41, `77F=0`, `$07A0=7` | 34 | 184 (`77F=4`) | **0** |
| 1-1 → 1-2 | 1,277 (flag) | s=1806, `77F=20`, `$0796=6` | 1,933 | 2,095 (`77F=4`) | **20** |
| 1-2 → 4-1 | 3,753 (warp) | s=3808, `77F=13`, `$07A0=7` | 3,801 | 3,964 (`77F=4`) | **13** |
| 4-1 → 4-2 | 5,410 (flag) | s=5909, `77F=12`, `$0798=6` | 6,028 | 6,190 (`77F=4`) | **12** |
| 4-2 → 8-1 | 7,706 (warp) | s=7761, `77F=8`, `$07A0=7` | 7,754 | 7,912 (`77F=4`) | **8** |
| 8-1 → 8-2 | 10,326 (flag) | s=10685, `77F=3`, `$0796=6` | 10,795 | 10,957 (`77F=4`) | **3** |
| 8-2 → 8-3 | 12,456 (flag) | s=12828, `77F=2`, `$0799=6` | 12,937 | 13,099 (`77F=4`) | **2** |
| 8-3 → 8-4 | 14,469 (flag) | s=14919, `77F=11`, `$0796=6` | 15,037 | 15,199 (`77F=4`) | **11** |
| 8-4 → Victory | 17,842 (axe) | none (immediate) | — | — | **0** |

Total wasted phase steps across the 7 grid-gated level ends: `20 + 13 + 12 + 8 + 3 + 2 + 11 = 69` L-steps.

---

## 2. The Speed Limit: Measured and Attacked

### 2.1 Area kinds and window maxima (*k* = 1..256 across all 9 traces)

Two RAM bytes partition area physics across all nine traces: `$074E` (`AreaType`: 0 water, 1
overworld, 2 underground, 3 castle) and `$0704` (`SwimmingFlag`: 0 land, 1 underwater). The
horizontal speed cap `$0057` (signed 4.4 fixed point, 1/16 px/step) depends solely on `$0704`:
`$0057 ∈ [−40, +40]` (`±2.5 px/step`) on land (`$0704 == 0`), and `$0057 ∈ [−5, +24]` (`≤ 1.5
px/step`) underwater (`$0704 == 1`).

**A. Active play (`$000E == 08`, same area) — screen left edge `$071A:$071C` vs. player X `$006D:$0086`:**

| Area kind (`$074E, $0704`) | L-steps | `scr` k=1 | `scr` k=2 | `scr` k=21 | `scr` k=32 | `scr` k=256 | `max(scr − v·k)` | `px` k=1 | `px` k=32 | `px` k=256 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Underwater `(0, 1)` | 12,968 | 2 | 3 | 32 | 48 | 384 | +0.50 (v=1.5) | **3** | **64** | **405** |
| Overworld `(1, 0)` | 153,786 | 3 | 5 | 53 | 80 | 640 | +0.50 (v=2.5) | **145** | **179** | **714** |
| Underground `(2, 0)` | 23,421 | 3 | 5 | 53 | 80 | 640 | +0.50 (v=2.5) | **18** | 80 | 640 |
| Castle `(3, 0)` | 25,185 | 3 | 5 | 53 | 80 | 640 | +0.50 (v=2.5) | 3 | 80 | 640 |

**B. All `task=3` steps (including `sub=03` pipe descent, `sub=04/05`, `sub=07`) — two naive beliefs falsified:**

1. **Counterexample 1 (screen left edge CAN exceed `2.5 px/step` for 28 consecutive steps!):**
   In run `4444` (World 8-2, frames `23431..23459`), `$071A:$071C` advances by **`+84 px` in 28
   steps (`3.0000 px/step`, +14.0 px above `2.5·k`)**, `+93 px` in 32 steps, and `+173 px` in 64
   steps! Why: Mario enters a vertical pipe (`$000E: 08 → 03` at PC `$DF01`) while `px − scr =
   190` and `$06FF` (`ScrollAmount`) is `3`. Because `$000E == 03` skips player horizontal
   movement (`$B369`), `$06FF` stays stale at `3`, while `ScrollHandler` (`$AF9A → $AFD4`)
   keeps adding `3` to `$071C` every step until `px − scr` drops below `112`. The same
   mechanism occurs for 2 steps (`+6 px`) in `1715` 8-4 Room 1 (`f=15745..15746`). Because
   `px` is frozen during `sub=03`, `scr` only closes existing slack `(px − scr − 80)_+`, so for
   `k ≥ 128` the maximum over all 9 traces returns to `320` (`k=128`) and `640` (`k=256`).
2. **Counterexample 2 (screen left edge CAN decrease within an area!):**
   In castle maze loops (`1715@15720` in 8-4 Room 1; `1332@21893` in 8-4; 9 occurrences across
   the 9 runs), PC `$C0A2` subtracts 4 pages (`−1024`) from `$071A`, giving `Δscr ∈ {−1022,
   −1021}` inside the same area.

### 2.2 Complete PC write-site audit (all 9 runs, 296,000+ steps)

**Screen left edge (`$071A:$071C`) — only 4 distinct PC signatures in all 9 runs:**

| Write PCs | Count | Step Δ range | Mechanism |
|---|---:|---|---|
| `AFD4:071C; AFDF:071A` | 159,732 | `[+1, +3]` | Normal rightward screen scroll (`ScrollScreen`) |
| `AFD4:071C; AFDF:071A; C0A2:071A` | 9 | `[−1022, −1021]` | Castle maze loop (subtracts 4 pages) |
| `90DC:071C; 90DC:071A; 8FFE:071A` (+ reset variant) | 203 | `[−5977, +3200]` | Area load / RAM clear (`task=1`) |

**Player horizontal position (`$006D:$0086`) — every distinct cause of non-speed change:**

| Write PCs (beyond normal `BF40:0086; BF46:006D`) | Steps | Δ vs. speed | Largest total Δ | Cause |
|---|---:|---:|---:|---|
| `BF40; BF46` only (normal velocity integration) | 250,597 | `[0, +1]`* | `[−3, +3]` | Standard 4.4 speed integration (`$0057`, `$0400`) |
| `DF79:0086; DF7F:006D` | 5,008 | `[−2, +2]` | `[−2, +2]` | Solid-block wall ejection / brick clip pushback |
| `B01A:0086; B021:006D` | 4,425 | `[−3, +2]` | `[−3, +2]` | Left screen-edge clamp (`ScrollHandler`) |
| `DEAD:0086` (+ `DEBA:006D` on vine) | 3,767 | `[−14, +18]` | `+18` (`6313@8519`) | Flagpole (`+6` in `1715@12456`) and vine horizontal snap (`+18`) |
| `B81F:0086; B839:006D` | 285 | `−1` | `[0, +1]` | Underwater whirlpool pull left |
| `B833:0086; B839:006D` | 154 | `+1` | **`+3`** (`1331@11216`) | Underwater whirlpool pull right (`2.0 px/step` over 32 steps!) |
| `B410:0086; B417:006D` (+ `DEAD` / clamp) | 119 | `[−243, +145]` | **`+145`** (`1331@8697`) | Flagpole side-flip (`+4`) and vine side-swap/wrap (`+145`, `−243`) |
| `D619:0086; D628:006D` | 25 | `[−1, 0]` | `[+1, +3]` | Platform/horizontal collision adjustment (`4444@31983`) |
| `C091:006D` | 9 | `−1024` | `[−1022, −1021]` | Castle maze loop (subtracts 4 pages) |
| `9134:006D; 9168:0086` | 199 | `[+24, +4152]` | `+4152` | Area entrance spawn (`sub: 00 → 07`) |
| `90DC:0086; 90DC:006D` | 203 | `[−6114, 0]` | `0` | Area load RAM clear (`task=1`) |

*\*The `+1` residual on `BF40;BF46` occurs only when speed is updated in the same step after
subpixel integration.*

### 2.3 Beam-search attacks

We ran multi-threaded beam-search attacks (`lift-gap attack`) from:

1. **134 sampled states** covering every unique level and sub-area across 6 runs (`1715`,
   `1331`, `6555`, `6313`, `4444`, `1332`), `H = 32`, `W = 64`, all 64 `{R,L,D,U,B,A}` input
   combinations (including `Left+Right` and `Up+Down`).
2. **Targeted 256-input attacks** (`--all-inputs`, `W = 128`, `H = 24..32`) on:
   - full-speed states across all 4 area kinds (optimizing `$0057` directly, and optimizing
     `$071A:$071C` at odd horizon `H = 31`),
   - 2-1 vine teleport (`1331@8695..8698`, where `px − scr = 239`),
   - 2-2 underwater whirlpools (`1331@11212, 11216, 11900`, where `B833;B839` fires),
   - 1-2 and 4-2 wall-clip zip states (`1715@3555, 3560, 6765, 6775`, where `DF79` fires),
   - 8-2 pipe-entry stale-`$06FF` state (`4444@23411..23416`, `H = 28` and `H = 32`).

**Attack results:**

| Area kind | Target | Best found (beam search) | Trace max (same `H`) | Write PCs | Beat `v·k + 0.5`? |
|---|---|---|---:|---|---|
| Overworld `(1,0)` (`sub=08`) | `scr` | `80` in 32 (`max1=3`), `78` in 31 | `80` / `78` | `BF40;BF46;AFD4;AFDF` | No |
| Overworld `(1,0)` (`task=3`) | `scr` | **`84` in 28 (`3.00/step`), `92` in 32** | `84` / `93` | `B369;AF9A;AFD4;DF01` | **YES (+14 px!)** |
| Underground `(2,0)` | `scr` | `80` in 32 (`max1=3`), `77` in 31 | `80` / `78` | `BF40;BF46;AFD4;AFDF` | No |
| Castle `(3,0)` | `scr` | `80` in 32 (`max1=3`), `78` in 31 | `80` / `78` | `BF40;BF46;AFD4;AFDF` | No |
| Underwater `(0,1)` (incl. whirlpool) | `scr` | `48` in 32 (`max1=2`), `46` in 31 | `48` / `47` | `BF40;BF46;AFD4;AFDF;B833` | No |
| Land `(1/2/3, 0)` | `$0057` | `40` (`0x28`, +0 above cap) | `40` | `B5ED;B5F7` | No |
| Underwater `(0, 1)` | `$0057` | `24` (`0x18`, +0 above cap) | `24` | `B5ED;B5F7` | No |
| Underwater `(0, 1)` whirlpool | `px` | `58` in 32 (`max1=3`) | `64` in 32 | `BF40;BF46;B833;B839` | **YES (whirlpool)** |

The winning counterexample pad files (`attack_s23415_k28_d84.step.pad` and
`attack_s23415_k32_d92.step.pad`) are saved in the work folder (`~/.cache/ratnes/work/lift/gap/attacks/`).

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

- **F1 (1-step screen advance):** In every step from a state with `$0770 == 1, $0772 == 3`
  staying in the same area, `scr = $071A:$071C` changes by at most **`+3`** when `$0704 == 0`
  (land) and at most **`+2`** when `$0704 == 1` (underwater). *Evidence:* 159,741 scrolling
  steps across 9 runs; survived 134 sub-area + 256-input targeted attacks.
- **F2 (1-step signed speed bound):** In every step from a state with `$0770 == 1, $0772 == 3`,
  signed `$0057 ≤ 40` (`$28`, 2.5 px/step) when `$0704 == 0`, and `$0057 ≤ 24` (`$18`, 1.5
  px/step) when `$0704 == 1`. *Evidence:* 272,250 trace frames; survived 256-input direct
  `$0057` beam search (`W=128, H=24`, including `Left+Right`).
- **F3 (Amortized active-play screen advance):** Over any contiguous `k`-step window with
  `$0770 == 1, $0772 == 3, $000E == 08` in one area, `scr(t+k) − scr(t) ≤ floor((5k + 1)/2)`
  when `$0704 == 0`, and `≤ floor((3k + 1)/2)` when `$0704 == 1`. *Evidence:* all `k = 1..256`
  over 215,360 active-play steps across 9 runs; survived 134 `H=32` and 256-input `H=31`
  attacks (including inside underwater whirlpools and after `+145` vine snaps). **Falsified if
  `$000E == 08` is dropped** (Counterexample 1: `sub=03` pipe catchup gives `+84` in 28 steps).
- **F4 (Amortized player-X advance without teleports/whirlpools):** In any step with
  `$0770 == 1, $0772 == 3, $000E == 08`, `$001D ≠ 3` (not climbing a vine), and no active
  whirlpool (`$B833` not executed), `256·px + ram[$0400]` advances by at most `640` (`2.5 px`)
  on land and `384` (`1.5 px`) underwater — up to a `+2 px` wall-ejection adjustment (`$DF79`)
  which zeroes `$0057`. *Warning:* falsified on vines (`+145 px`, `$B410;$DEAD`), whirlpools
  (`2.0 px/step`, `$B833`), and flagpole grab (`+6 px`, `$DEAD`).
- **F5 (21-step grid counter):** On every unpaused step, `$077F` transitions `n → n − 1` (for
  `n > 0`) or `0 → 20`; timers `$0795..$07A2` decrement only on `0 → 20`. Every level transition
  except 8-4 axe snaps `$0772 == 2` to `$077F == 4`, making `task=2 → task=2` durations
  multiples of 21 L-steps. *Evidence:* 0 anomalies across 296,000+ steps of 9 runs.

---

## 3. Level-by-Level Lower Bound and Gap Table

### Assumptions assembled into the bound

For each level of run 1715's route, we assemble a lower bound **using only** Section 2's
candidate speed facts (`F3` for `LB_scr`, and `F4` for `LB_px`) plus Section 1's fixed
stretches:

- **Grid alignment:** Each level `1-1`..`8-3` is measured from `task=2` (`$077F == 4`) to the
  next level's `task=2` (`$077F == 4`), preceded by the initial `Start → 1-1 task=2` load
  (`150` L-steps actual, `150` L-steps minimum, `0` gap). Every `task=2 → task=2` interval of
  `1-1`..`8-3` must be a multiple of 21 L-steps (`LB_grid = ceil(LB / 21) * 21`). `8-4` ends
  immediately on victory (no grid rounding).
- **Play-time lower bound:** `ceil((2·D − 1)/5)` on land and `ceil((2·D − 1)/3)` underwater,
  summed over the level's sub-area `play(sub=08)` segments (taking the route's sub-area
  sequence, e.g., `1-1`'s bonus pipe shortcut — note that skipping the `1-1` bonus pipe would
  require `3,046` px of overworld scrolling = `1,219` steps vs. `1715`'s `1,090` total steps
  through the pipe, so a route-agnostic bound on `1-1` *must* use the pipe route).
- **Game-timer tally adjustment:** Because the game timer ticks down 1 unit per 24 play steps,
  `play + (T_start − floor(play / 24))` is monotone in `play`, so substituting `play = LB_play`
  yields a sound lower bound on `play + timer_tally`.
- **Castle-walk caveat:** We use `castle_walk = 126` (Flagpole Glitch) for `1-1`, `4-1`, `8-1`,
  `8-3` and `1` (Bullet Bill FPG) for `8-2`. *Note:* if a proof has not yet ruled out a 1-step
  `castle_walk` glitch in `1-1`/`4-1`/`8-1`/`8-3`, each of those four levels loses another 125
  L-steps (`~6` frame rules) until that is ruled out.
- **Alternative routes in the other 8 published runs:** No published run beats 1715 on any
  individual level along the warps route (`1330`, `1331`, `6555` tie 1715 on individual levels;
  `6555` finishes `4-2` in `1,659` L-steps vs. `1,722`, 3 frame rules faster, **only because it
  warps to World 6 (`6-1`) instead of World 8 (`8-1`)**).

### The table (L-steps and console frames, project clock Start..End)

| Level | Run (L-steps) | Lags | Run (frames) | `LB_scr` | Raw gap | `LB_scr` (grid) | Grid gap | Ticks | `LB_px` | Raw gap (`px`) | `LB_px` (grid) | Grid gap (`px`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Pre-1-1 (`Start→t2`) | 150 | 1 | 151 | 150 | 0 | 150 | 0 | 0 | 150 | 0 | 150 | 0 |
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
  lags).
- **Note on `4-1` and `8-1`:** Under `LB_px`, raw gaps are only **34** (`4-1`) and **26**
  (`8-1`) L-steps. Adding just an acceleration-from-rest bound (~16 L-steps lost accelerating
  from `$0057 = 0` to `40` at level start) drops both raw gaps below 21 (`~18` and `~10`
  L-steps), **completely settling both `4-1` and `8-1` (0 ticks gap, no exact search needed!)**.

### Stretch-by-stretch loss decomposition (every level with gap ≥ 1 tick)

*(All counts in L-steps. "Dead scroll" is `scr`-bound loss where `px` advances while `scr` does
not: initial `px < 112` threshold, non-scrolling bonus room, or end-of-area scroll lock.)*

1. **8-4 (gap: 374 `scr` / 171 `px`, no grid):**
   - Non-scrolling start/end zones across 5 rooms (`zStart = 146`, `zEnd = 118` → **203 steps**
     of `scr`-vs-`px` gap).
   - 5 accelerations from rest (Rooms 1–5): **~82 steps** (`21` Room 1, `16` Room 2, `16` Room
     3, `17` Room 4 water, `18` Room 5 Bowser — note Rooms 1, 4, and 5 have *0* slowdown after
     initial acceleration!).
   - Room 3 pipe-load & Piranha Plant turnaround (`s=16461..16525`): Mario runs past the pipe
     to `px=3457` to scroll `scr=3345` while waiting for the Piranha Plant (`y: 58 → 70`), then
     turns around and jumps back onto the pipe at `px=3404` (**~67 steps** beyond accel).
   - Room 2 high-pipe wall-jump (`s=16135..16161`): hits pipe wall, wall-jumps onto pipe top,
     walks across (**~16 steps** beyond accel).
2. **4-2 (gap: 273 `scr` [13t] / 231 `px` [11t]):**
   - Non-scrolling start/end zones (`zStart = 45 + 40`, `zEnd = 115`): **44 steps** of
     `scr`-vs-`px` gap.
   - Warp-zone turnaround (`play#2`, `s=7591..7705`, `115` zero-scroll steps): runs past 8-1
     pipe to `px=884` (`scr=770`) to load warp zone, then runs back to `px=813` (**~144 steps**
     beyond accel).
   - Underground brick wall-clip zip (`play#1`, `s=6770..6802`, `DF79` pushback): **~48 steps**
     beyond accel.
   - 2 accelerations from rest: **~33 steps**.
   - Frame-rule wait phase waste: **8 steps**.
3. **1-1 (gap: 210 `scr` [10t] / 84 `px` [4t]):**
   - Non-scrolling underground coin room (`play#2`, `scr = 0`, 111 steps) + 2 overworld start
     dead-scroll zones: **114 steps** of `scr`-vs-`px` gap.
   - 3 accelerations from rest (overworld #1: `18`, coin-room drop/run: `43`, overworld #2:
     `23`, net of `+4` timer-tally offset): **~80 steps**.
   - Frame-rule wait phase waste: **20 steps** (1 step shy of saving a frame rule!).
4. **1-2 (gap: 147 `scr` [7t] / 147 `px` [7t]):**
   - Wall-clip zip (`s=3559..3587`, `29` zero-scroll steps) + warp-zone scroll/turnaround
     (`s=3708..3752`, `45` zero-scroll steps, `px: 2943 → 2863`): **~133 steps** beyond accel.
   - Acceleration from rest (`s=2473..2521`): **~18 steps**.
   - Frame-rule wait phase waste: **13 steps**.
5. **8-2 (gap: 147 `scr` [7t] / 126 `px` [6t]):**
   - Start dead-scroll zone (`zStart = 33`): **27 steps** of `scr`-vs-`px` gap.
   - Waiting before the flagpole for the Bullet Bill (`s=12283..12379`, `83` zero-scroll steps
     + spacing jumps, `submax = 205`) to execute the Bullet Bill FPG (which saves 125 steps of
     castle walk): **~117 steps** beyond accel.
   - Acceleration from rest: **~18 steps**.
   - Frame-rule wait phase waste: **2 steps** (net of `−6` timer-tally offset).
6. **8-3 (gap: 84 `scr` [4t] / 63 `px` [3t]):**
   - Start dead-scroll zone (`zStart = 33`): **28 steps** of `scr`-vs-`px` gap.
   - Normal flagpole slide instead of FPG (`flag_slide = 61`, `castle_walk = 112` → `173` vs.
     `126` FPG bound): **47 steps**.
   - Acceleration from rest: **~18 steps**.
   - Frame-rule wait phase waste: **11 steps**.
7. **4-1 (gap: 42 `scr` [2t] / 21 `px` [1t]):**
   - Start/end dead-scroll zone (`zStart = 33, zEnd = 5`): **27 steps** of `scr`-vs-`px` gap.
   - Acceleration from rest (`~18` steps) + minor jump/pipe slowdowns (`~5` steps) + frame-rule
     wait phase waste (`12` steps, net of `−1` tally offset) = **34 raw `px` steps** (1 tick).
8. **8-1 (gap: 42 `scr` [2t] / 21 `px` [1t]):**
   - Start/end dead-scroll zone (`zStart = 33, zEnd = 5`): **28 steps** of `scr`-vs-`px` gap.
   - Acceleration from rest (`~18` steps) + minor jump slowdowns (`~6` steps) + frame-rule wait
     phase waste (`3` steps, net of `−1` tally offset) = **26 raw `px` steps** (1 tick).

---

## 4. What the Project Clock's Pre-Start Freedom Allows

### 4.1 Which RAM bytes depend on pre-Start activity

Sweeping idle waits `w = 0..3,500` (pre-demo title `w = 26..503`, demo `w = 504..1,649`,
post-demo title `w ≥ 1,650`), Select presses, P2 Start, and holding all non-Start/Select
buttons (`A, B, U, D, L, R`) on both controllers before Start:

- **Title screen timeline:** Start is ignored for `w = 0..25` (title loading), accepted for
  `w = 26..503` (478 steps), triggers a title-screen reset (`mode=0, task=0`) during the demo
  (`w = 504..1,649`), and is accepted again once the title screen reloads (`w ≥ 1,650`).
- **Bytes that vary at the Start step (`task=0`, `w = 26..503`):** 34 bytes — `$0009`
  (`FrameCounter`), `$077F` (21-step counter), `$07A7..$07AD` (7-byte RNG), plus transient
  sound/VRAM/OAM queue bytes (`$0305, $06D4, $06E0, $06E5–$06FB`).
- **Bytes that vary when `1-1` loads (`task=2`, `w = 26..503`):** **only 9 bytes** — `$0000`
  (temp), `$0009` (`FrameCounter`), and `$07A7..$07AD` (RNG). Because pressing Start resets
  `$0009` to `0`, `$0009` at `task=2` depends *only* on the `Start → task=2` duration (fixed at
  `0x95` whenever `$077F == 7` at Start!). For fixed `$077F == 7` at Start, **only `$07A7..$07AD`
  (and temp `$0000`) vary at `1-1` `task=2`**.
- **After the Demo finishes (`w ≥ 1,650` vs. `w = 34`):** At `1-1` `task=2`, the demo leaves
  **zero live gameplay state** — only 4 dead stack bytes below `SP` (`$01E9..$01EC`) and two
  transient bytes (`$0755, $0757`) that are overwritten before `sub=08`.
- **Select:** Changes only `$077A` (`NumberOfPlayers`: `0` = 1P, `1` = 2P).
- **P2 Start vs. P1 Start:** **0 bytes differ** at `1-1` `task=2`.
- **Holding `A, B, U, D, L, R` on both controllers before Start:** **0 bytes differ** at `1-1`
  `task=2`.

### 4.2 Value of free `$077F` phase at Start, level by level

Across all `w = 26..3,500`, the duration from Start (`task=0`) to `1-1` `task=2` is an exact
function of `$077F` at the Start step:

```text
steps(Start -> 1-1 task=2) = 150 + ((ram[$077F]_at_Start - 7) mod 21)   ∈ [150, 170]
```

- **Minimum (`150` L-steps / `151` console frames):** achieved at `$077F == 7` (`w = 34 + 21k`,
  first occurring at `w = 34` = console frame 40).
- **Earliest accepted Start (`w = 26`, console frame 32, `$077F == 15`):** takes `158` L-steps
  (**8 steps slower** on the project's clock; runs `1330`, `1331`, `6313`, `6785` all press
  Start on frame 32).
- **Worst phase (`w = 35`, console frame 41, `$077F == 6`):** takes `170` L-steps (**20 steps
  slower**).

**Key finding — run 1715 already uses the optimal Start phase:**
Because console frames 32..40 all reach `1-1` `task=2` on the exact same power-on frame (191),
HappyLee delayed Start in run 1715 by 8 frames from frame 32 to **frame 40 (`w = 34`, `$077F =
7`)**. Thus:

| Stretch | Savings from free `$077F` phase vs. frame-32 Start (`1330`) | Savings vs. run 1715 (`w = 34`) |
|---|---:|---:|
| `Start → 1-1 task=2` | **8 frames** (`158 → 150` L-steps) | **0 frames** (already at minimum `150`) |
| `1-1` play..end through `8-4` | **0 frames** (`task=1` synchronizes `$077F = 4` and Start resets `$0009 = 0`) | **0 frames** |

### 4.3 Can RNG freedom (`w = 34 + 21k`) beat 17,826?

The 7-byte shift register `$07A7..$07AD` has period **`32,767 = 7 × 31 × 151`** (after a
38-step transient from reset). Since `gcd(21, 32767) = 7`, waiting `w = 34 + 21k` at optimal
`$077F = 7` accesses `4,681` distinct RNG seeds (plus the `k = 0` transient). Testing those
seeds on run 1715:

- `1-1`, `1-2`, `4-1`, `4-2`, `8-1`: 100% RNG-independent along 1715's route (all `k = 0..22`
  reach `8-2` with identical inputs).
- `8-2`: The Bullet Bill spawn (`t = 0x33`) is RNG-sensitive, and `1715` waits 83 steps for it
  while missing the next frame rule by 3 steps (`rule_wait` waste = 2). Across `k = 0..1,000`
  (347 surviving trajectories to `s = 12283`), the earliest Bullet Bill position reached was
  `x = 3176` (`k = 33, 285, 318`) vs. `3173` in 1715 — at most **+3 pixels (~2 steps)**
  earlier, 1 step short of saving a frame rule without re-routing 8-2.
- `8-4`: Rooms 1, 4, and 5 already have zero enemy slowdowns in 1715, Room 2's wall-jump is
  geometry-only, and Room 3's Piranha Plant (`y = 0x58 → 0x70`) was verified 100%
  RNG-independent across 5 distinct RNG seeds.

Accordingly, we did **not** find a delayed-Start + re-timed movie faster than 17,826 frames;
17,826 remains the tightest upper bound verified by this repository.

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

- **(a) Goal zero:** `phi(s) == 0` on every state where the end condition holds
  (`$0770 == 2 && $075F == 7`);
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

### 5.2 Total coverage on Super Mario Bros.

The SMB `.phi` parameter files are generated by a private script in the work folder
(`~/.cache/ratnes/work/lift/gap/scripts/gen_smb_phi.py`) and live exclusively in the work
folder (`~/.cache/ratnes/work/lift/gap/smb_*.phi`). Every reachable and unreachable machine
state maps to a well-defined node (default fallback `0`):

- **Mode 0 (Title / Demo):** `Title_HardMode` (`$07FC != 0` → `0`), `Title_W1..Title_W8`
  dispatched on `$07FD` (`ContinueWorld`), plus `Title_Other`.
- **Mode 3 (Game Over):** `GameOver_W1..GameOver_W8` dispatched on `$075F` (copied to `$07FD`
  by `$9254` on `3 → 0` exit).
- **Mode 2 (Castle Victory):** `Victory_W1..Victory_W7` → next world `t0` (and `END` at
  `$075F == 7`).
- **Mode 1 (Gameplay):** Minus World (`$075F >= 8`, capped at `Title_W1`), Warp Pipe descent
  (`$06D6 != 0`), death handlers (`sub == 11` before/after halfway, `sub == 6` pit death),
  all 32 levels `1-1`..`8-4` (with interim screens `t0/t1/t2`, halfway loads, bonus rooms,
  pipes, vines, warp zones, flagpole tails `flagslide`/`f46=0..5`, water/whirlpool areas,
  moving-platform areas, and `8-4` Rooms 1–5 + wrong pipes). Every non-warp-route level carries
  a death-warp edge to `Title_W1` so dying to Game Over and restarting World 1-1 can never
  violate (b).

---

## 6. Scale Verification and Violation Log

Testing (b) across all **20 published runs** (`1,030,359` trace steps) plus exhaustive 256-input
sweeps, adversarial beam search, and `> 10^9` random-walk transitions exposed **21 distinct real
game mechanisms** alongside modeling/parameter bugs. Starting from `smb_naive.phi` (which
encoded Round 1's beliefs directly: `cw = 126` on `1-1`/`4-1`/`8-1`/`8-3`, `vmax = 40`
everywhere, no loopback unwrap, no vine/whirlpool/Continue/death-warp pricing), `phi-check`
immediately fired **444 violations in 72 classes** in 10 seconds; a 52.4M-transition stress
test exposed 5 subtler off-trace mechanisms; and our first **`1,008,838,619`-transition**
campaign passed Phases 1–3 (`63.8M` transitions) with `0` violations before Phase 4 random
walks uncovered **98 violations in 48 classes** collapsing into 5 final rare edge cases
(entries #18–#21 below + death/halfway splits).

### Complete violation log (mechanisms exposed and priced)

| # | Mechanism / Finding | Sample (run, step, drop) | Write PCs (`GapWatch`) | Real mech or Param? | Resolution in `phi` |
|---:|---|---|---|---|---|
| 1 | **1-step Full FPG in `4-1` (floor-clip, no enemy!)** | `4444` s=12651, `2676` s=34750 (`-64`) | `B410->0086; B021->006D; DF79->0086; B2EE->0746; D30E->0746` | **Real** | Falsified Round 1's `cw=126` on `4-1`; priced `4-1` `f46=0` at `cw=1` (`-126` steps) |
| 2 | **1-step Full FPG in `8-3` (Bullet Bill stomp)** | `1332` s=20504, `2676`, `6972`, `1895` (`-85`) | `DF79->0086; B2EE->0746; D30E->0746` | **Real** | Falsified Round 1's `cw=126` on `8-3`; priced `8-3` `f46=0` at `cw=1` (`-126` steps) |
| 3 | **8-4 Room 1 four-page loopback (`-1024` px)** | `1715` s=15726, `1330`, `1895` (`-409`) | `DEFC->06DE; DF01->000E` (after `C091->006D`) | **Real** | Added `loop 0751 7 512 1024` unwrapping on `W8_4_R1_play` |
| 4 | **8-4 Room 1 walk-through (skipping R1 pipe)** | `2977` s=84712..91795 (`-189`, then `-23`) | `AFD4->071C; AFDF->071A` | **Real** | Added direct `W8_4_R3_play` edges (`2434` & `3128`) on `W8_4_R1_play` (seamless across `scr=1792`) |
| 5 | **8-4 Room 1 & 3-4 horizontal moving platforms (`+3.5 px/step`)** | `rand:3665` s=65073 (`-2`, 52M); `rand:2676` s=31494 (`-2`, 1B) | `B5E5->0705; BF40->0086; D619->0086` | **Real** | Priced `W8_4_R1_play` via `pos_pwl` (`vmax=56` on `[850..1220]`, `-42` steps); set `vmax=56` on all off-route castles (`1-4..7-4`) |
| 6 | **8-4 Room 3 second forward water pipe (`px=3652`)** | `6313` s=19367, `6785` s=19351 (`-109`) | `DEFC->06DE; DF01->000E` | **Real** | Added parallel `pos_fwd 3648` edge alongside `turnaround 3425->3408` on `W8_4_R3_play` (`0` loss at entry) |
| 7 | **8-4 Room 5 re-entering entry pipe (wrong pipe)** | `rand:1330` s=17679 (`-215`, found at 52M) | `DEFC->06DE; DF01->000E` | **Real** | Extended `W8_4_wrong_pipe` across all rooms (wrong pipes return to Room 1 `>= 2417`) |
| 8 | **4-2 vine grab snap (`+21` px), `sub=1` entry at `y < 32`, & Y wrap (`0->255->227`)** | `6313` s=8519 (`-22`), s=8599 (`-232`), `rand:6313` s=8582/8589/8604 (`-22`, 1B) | `B410->0086; DEAD->0086; DE86->000E; B1DF->0752; B218->0772` | **Real** | Lowered `4-2` vine target to `1004` (pre-hitbox `1009`) and `post_ug42_vine` to `29` (`y < 32` at `$DE80`); split `W4_2_vine_climb` at `y <= 200` vs `>= 201` (`-21` steps) |
| 9 | **4-2 Warp Zone phantom-vine X-wrap teleport (`px: 8->248`)** | `rand:6313` s=8995, s=9040 (`-64`, found at 52M) | `B410->0086; DEAD->0086` | **Real** | Priced `W4_2_warp_play_vine` flat across `px ∈ [0..256]` (`amax=0`, `-66` steps) |
| 10 | **Underwater whirlpools (`+2.5 px/step`)** | `1331` s=51032, `1895`, `3648`, `4313` (`-2`) | `BF40->0086; B833->0086` | **Real** | Raised `vmax` to `40` on whirlpool water levels (`2-2`, `7-2`; absent in `8-4 R4`) |
| 11 | **Death-warp to World 1-1 & `1-2` exit overworld death-shortcut** | `1962` s=28776 (`-3000`); `rand:3728` s=4025 (`-1783`, 1B) | `D948->000E` | **Real** | Added `Title_W1` cap on non-warp-route nodes; added `W1_2_hw_t0`/`W4_2_hw_t0` death-shortcut edge on `1-2`/`4-2` exit overworlds |
| 12 | **`$07FD` (`ContinueWorld` `A+Start`) vs `$075F` (`WorldNumber`)** | `rand:3728` s=64230; `rand:1331` s=32326 (`4-4 -> Title_W4`, `-3481`, 1B) | `830E->075F`, `D948->000E` | **Real** | Dispatched `Title_W*` on `$07FD` and `GameOver_W*` on `$075F`; added `Title_W{w}` cap on off-route worlds and `4-2 exit`/`4-3`/`4-4` |
| 13 | **Frozen grid (`$0747 != 0`) while `scr`, `$DF79`, or `$06DE` moves** | `6313` s=10080, `3648` s=27402, `rand:3648` s=62160 (`-21`) | `80FB->0747; AFD4->071C` / `DF79->0086` / `B20B->06DE` | **Real** | Added continuous `freeze_timer 0747 205` (`+0.5·max(0, t-205)`) in `apply_grid_dbl` across all grid edges |
| 14 | **Wall ejection (`$DF79`) at `v=0` & simultaneous `$B5E5 + $DF79`** | `4444` s=33765 (`-2`), `rand:1331` s=66604 (`-2`) | `B5E5->0705; DF79->0086` | **Real** | Capped `kinematic_steps` by `min(T_kin, dist_px)` (exact against `+1 px/step` at `v=0`) and raised `amax_water = 700` |
| 15 | **Leftward 6502 two's-complement rounding (`$BF34/$BF40`)** | `4444` s=34033, `6555` s=63764 (`-2`) | `B603->0705; B60B->0057; BF34->0400; BF40->0086` | **Real** | Added `+255` ceiling offset for `dir < 0` in `read_vel_f` (preserves exact `+amax` increments while bounding `(-v)*16`) |
| 16 | **8-2 Bullet Bill: stale `$0058` on spawn (`$001E==0`), Cannon 1 (`2800`), stomped bullet (`$001E==$20`)** | `4444` s=23920 (`-64`), `3648` s=66017 (`-106`), `rand:6785` s=14821 (`-43`) | `B9FB->0089; BA15->0018`, `9722->000F`, `BF34->0403` | **Real** | Added `enemy_sub_base ($0401)`, `enemy_vx_base ($0058)`, `enemy_state_base ($001E)` to `enemy_flight`; takes `min` over all active rightward bullets and rightmost cannon `3056` |
| 17 | **Off-phase `f46=5`, Half FPG `$0782`, & `$B410` double flip** | `6555` s=27099 (`-13`), `1330` s=1301/1325 (`-22`) | `B2FD->075C`, `8113->0782; B410->0086` | **Real** | Priced `f46=5` via `interim 151 8`; split `f46=0` at `flag_px + 25` (`sub_timer 0782` before flip, `f46_0_walk` after) |
| 18 | **Damage-cancelling a pipe descent (`$D948->000E = 10` during `$000E == 3`)** | `rand:1895` s=91747, `rand:1332` s=24330 (`-2144`, found at 1B!) | `B203->00CE; B20B->06DE; D948->000E; D94E->0747` | **Real** | Big/Fire Mario hit by Bowser/enemy while descending a wrong pipe cancels the pipe back into the current room; split `W8_4_wrong_pipe` per room with current-room `play` edges (`0` cost to `phi(Start)`) |
| 19 | **`f46=0` castle walk `$B5E5` skid/`L+R` acceleration (`+456 > +304`)** | `rand:1715` s=12681, `rand:6555` s=60037 (`-22`, found at 1B!) | `8102->077F; B5E5->0705; B5ED->0057; BF34->0400` | **Real** | Raised `cw_amax` in `f46_0_walk` from `304` to `456` (`amax_land`, `0` cost to `phi(Start)`) |
| 20 | **Enemy death (`sub=11`) falling into pit (`$B1B8->000E = 6`) & zero-halfway-page levels** | `rand:6313` s=20090 (`8-4`, `-2619`), `rand:1715` s=12397 (`8-2`, `-2247`, 1B) | `80FB->0747; BFED->00CE; B1B8->000E` | **Real + Param** | Added exact `HalfwayPageNybbles` (`$91BD`: all World 8 & all castles = `0`); split `death_start`/`death_pit` at `hw_px` and added full `hw_t0..hw_t1..halfway_load` interim chain (`0` cost to `phi(Start)`) |
| 21 | **Pipe descent (`$06DE`) running concurrently with frozen `$0747 > 205`** | `rand:3648` s=62230..62238 (`-2`, 5 hits in 1B #2) | `80FB->0747; B203->00CE; AFD4->071C; B20B->06DE` | **Real** | Active countdown timers (`sub_timer`/`add_timer` with `p2 != 0`) already decrement `1/step` during `$0747 > 0`; dropped `+0.5·ft` on active timers when `$0747 > 0` (`0` cost to `phi(Start)`) |
| — | **Parameter/model fixes** (`apply_tally` wrap continuity, `AD7B` multi-page bonus coords, `1-2`/`4-2` `$DDED` intro trigger at `px=147`, `t_scr` integer jitter) | Various during `s0..s5` iteration | `8113->0787`, `920F->075B`, `DDED->06DE`, `AFD4->071C` | **Param** | Fixed exact tally reduction `(r + P - 1 - c)/P`, per-level `AD7B` pages, `px=147` intro, and `px`-based smooth turnarounds |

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

---

## 7. Raising the Bound: Stage-by-Stage Progression (`s0` → `s5`)

Every stage below satisfies `phi(Start)` on `1715.step.pad` with `end_viols == 0` and
`step_viols == 0` across all 20 published runs, exhaustive 256-input sweeps, beam attacks, and
random walks:

- **`s0` (`15,344`):** Hardened baseline — prices every real mechanism exposed by `naive.phi`
  and our stress campaigns (Full FPG on `4-1` and `8-3`, `4-2` vine route + pre-snap + warp-zone
  vine X-wrap, `8-4 R1` loopback + walk-through + moving platform, `1-1` bonus pipe, `$07FD`,
  death-warps, halfway respawns, damage-cancel wrong pipes, frozen-grid `$0747`, whirlpools).
- **`s1` (`15,444`, `+100`):** Adds exact kinetic-energy acceleration-from-rest deficit
  (`amax = 456` land, `700` water, capped by `min(T_kin, dist_px)` against `$DF79` wall
  ejection).
- **`s2` (`16,242`, `+798`):** Adds non-scrolling rooms and dead animation timers — `1-2` and
  `4-2` `$A834` intro walk (`px 40 -> 147` at `v = 12`) + `$06DE = 160` + sub-area load
  (`+336` on `1-2`, `+315` on `4-2`), `1-1` coin room (`px 24 -> 193`) + drop-in (`+63`), and
  `1-1`/`8-1` pre-walk flagpole timers (`$0782` Half FPG / `$00D4` flag slide, `+42` each).
- **`s3` (`16,305`, `+63`):** Adds two-phase warp-zone turnarounds in `1-2` (`$06D6 == 4`,
  `2896 -> 2864`, `+21`) and `4-2` (`$06D6 == 6`, `850 -> 814`, `+42`).
- **`s4` (`16,368`, `+63`):** Adds `8-2` Bullet Bill cannon flight (`min(Path A: normal/Half-FPG
  castle walk, Path B: enemy_flight from x=3056 to 3396 at +1.5 px/step)`, `+63` = 3 frame
  rules on `8-2`, closing `8-2` to within `45` steps of `1715`).
- **`s5` (`16,398`, `+30`):** Adds `8-4` Room 3 dual-route turnaround
  `min(turnaround 3425->3408, pos_fwd 3648)` (`+30` on `8-4`).
- **`s5 --all-fpg` (`16,167`):** Conservative variant that also drops the "no enemy-free Full
  FPG" assumption on `1-1`, `8-1`, and `8-2` (`-231` steps total: `-84` on `1-1`, `-84` on
  `8-1`, `-63` on `8-2`).

### Per-level comparison table (L-steps, `1715` Start step `34` → Victory step `17,843`)

| Level | `1715` (L-steps) | Round 1 `LB_px` (grid)* | `s0` | `s1` (+accel) | `s2` (+rooms/intro) | `s3` (+warp turn) | `s4` (+8-2 BB) | **`s5` (+8-4 R3)** | `s5 --all-fpg` | `s5` gap |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Start → `1-1 t0` | 1 | 0 | 1 | 1 | 1 | 1 | 1 | **1** | 1 | 0 |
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

*\*Round 1's `16,945` assumed no Full FPG on `4-1` (`-126`) or `8-3` (`-126`), no `4-2` vine
route (`-142`) or warp-zone vine X-wrap (`-66`), and no `8-4 R1` moving platform (`-42`) —
`502` steps of assumptions subsequently falsified by the 20 runs and random-walk attacks!
Subtracting those falsified terms puts Round 1's sound equivalent near `~16,443`, whereas `s5`
reaches **`16,398`** (`+1,054` above `s0`) as a single total executable potential with zero
violations. †Round 1 split levels at `task=2` rather than `task=0` (shifting `161` interim
steps between `1-1`/`8-4` boundaries while keeping the total unchanged).*

**Why `s1` did not close `4-1` and `8-1` outright:**
- On `4-1`, `4444` demonstrated a genuine enemy-free 1-step Full FPG, widening `4-1`'s sound
  gap from `21` to `151` steps (proving enemy-free Full FPG impossible in `4-1` is **false**!).
- On `8-1`, `s5` brings the gap down to **`41` L-steps (< 2 frame rules)** (`3,000` vs `3,041`);
  the remaining `41` steps come from Mario jumping over pits/enemies plus `15` steps of
  post-flip stand-still before `flag_px + 25` (`s=1310..1325`).
- On `8-2`, `s4`/`s5` brings the gap down to **`45` L-steps (~2 frame rules)** (`2,097` vs
  `2,142`) — strictly **tighter than Round 1's `2,016` (`+81` steps higher)**!

---

## 8. Proof Work Order: What `phi` Needs from VSA and the Proved Checker

Every term in `phi` (`s5 = 16,398`) corresponds to a concrete code-level obligation on the
lifted machine **L**. Ranked by frames of `phi(Start)` at stake (measured by exact ablation
against `s5`), cross-referenced against [lift-invariant.md](lift-invariant.md) (`certified`,
`static`, or `missing`) and [smb-tricks.md](smb-tricks.md):

| Rank | Term in `phi` | Frames at stake | Code-level obligation & program points | `lift-invariant.md` status | Obstacles & dangerous tricks that break it |
|---:|---|---:|---|---|---|
| **1** | **Route-graph closure & memory safety** (all transitions) | **16,398** (all) | From power-on all-`$00` RAM (`$07FC=0, $07FD=0`), `$075F` is written only at `$830E`, `$8478`, `$DF26` (via `$87F2`), `$075C` at `$90CC`, `$B2FD`, `$8472`, `$DF2F`, `$0770` at `$8316`, `$8478`, `$9279`, `$B387`/`$846B`, Minus World (`$075F >= 8`) cannot reach `$075F == 7`, and no OOB write/jump corrupts `$0750..$077F` or PC. | **Certified** on Title & `8-4` Bowser; **static** write-site audit; **missing** whole-game cert | **SO #1** (`VRAM_Buffer1` `$0300->$0340->$03E4->$06CB/$0016`), **SO #2** (`StaircaseObject` `$9AC1`), **SO #3** (`Setup_Vine` `$B941`), `DuplicateEnemyObj` (`$C575`), Wrong Warp (`$0750/$0751`), Minus World (`$06D6 & 3 == 1`), damage-cancelled pipes (`$D948`) |
| **2** | **Land horizontal speed cap & X-write completeness** (`pos_fwd`, `pos_pwl`) | **~8,440** | In land gameplay (`$0704 == 0`), `$B5F7`/`$B615` clamp `$0057 ∈ [-40, +40]`, `$BF34/$BF40/$BF46` integrates `($006D:$0086:$0400) += $0057·16`, and every non-speed write to `$006D:$0086` is one of `$B01A/$B021` (clamp), `$DF79/$DF7F` (`±1`, zeroes `$57`), `$D619/$D628` (platform `≤ +1`, priced in `8-4 R1` & castles), `$DEAD/$B410` (vine/flagpole, priced), or `$C091` (`-1024` loopback, unwrapped). | **`$0057 ∈ [-40,40]` certified** in `8-4`; write sites **certified** in `8-4` / **static** elsewhere; **missing** whole-level cert | Vine L+R teleport (`$DEA1`/`$B410`, up to `+240` px), horizontal platforms (`$D619`), wall ejection (`$DF79`), 4-page loopback (`$C091`), **SO #1–#3** |
| **3** | **Interim screens (`t0/t1/t2`) & post-flagpole waits (`f46 = 3, 4, 5`)** | **~2,250** | Inter-level loads (`$0769=0, $0752=0`) run `ScreenRoutine` (`$86A2..$88B4`), loading `$07A0 = 7` (`$88A7`) and drawing 12 column sets (`$071E: 11->0`); flagpole exits run Star Flag rise (`$0746=3`, `enemy_y[0x31]: 144->112`) and `$0746=4` waiting 6 wraps on `$0796+X` (`$D39B/$D3A5`); `HalfwayPageNybbles` (`$91BD`) is `0` on all of World 8 and all castles. | **Static** (§4 S4; `$073C/$071E` partitioned on Title); **missing** gameplay cert | Sub-area skip `$0769`/`$0752`, post-death `$073C==5`, `$B1B8` enemy-to-pit death, variable Star Flag slot `X ∈ 0..4`, **SO #1** |
| **4** | **Fixed non-scrolling room, intro & pipe animations** (`s2` + `8-4`/`1-1` pipes) | **~1,630** (`+798` in `s2`) | Pipe descent/entry (`$000E ∈ {2,3}`) decrements `$06DE` (`$B20B`) `48/160 -> 0`; pipe rise (`$000E=7`) decrements `$00CE` (`$B203`) `240 -> 144`; `1-2`/`4-2` `$A834` intro auto-walks `px: 40->147` at `v ≤ 12` then sets `$06DE = 160` (`$DDED`); `1-1`/`8-1` flagpole pre-walk decrements `$0782` (`30->0`) or slides `$00D4` (`49->171` at `+2/step`). | **Missing** (PCs audited here) | Wrong Warp (`$0750/$0751`), `8-4` wrong pipes + `$D948` damage-cancel, Full FPG on `1-1`/`8-1` (Rank 8), **SO #1–#2** |
| **5** | **Game-timer countdown & `f46=2` tally** (`apply_tally`) | **~1,630** | In flagpole levels, `$07F8:$07F9:$07FA` initializes to `400/300`, decrements at most once per 24 active-play steps (`$8113` `$0787: 24->0`, `$B788/$8F75`), freezes during pipes/flagpole, and tallies at `1` unit/step during `$0746 == 2` (`$B2C4..$B2F5`). | **Missing** (`$8113` loop static; relational tally bound absent) | Pause (`$0776`) & `$0747` (freeze `$0787`, sound), **SO #1** (HUD score/timer VRAM writes) |
| **6** | **21-step master grid counter (`$077F`) & frozen-grid decay (`$0747`)** | **~850** | `$8102` decrements `$077F` by at most 1/step (`0 -> 20` at `$8109`), clocking `$0795..$07A2` only on wraps; `$0776 != 0` or `$0747 != 0` (`$80FB..$80FE`) only freezes `$077F` (never accelerates it), and `$0747` decays at `1/step` from `255` before exiting at `<= 201`. | **Static** (§4 S4); **missing** certificate | Pause (`$0776`), `$0747` transformation freeze during stale `$06FF` scroll / `$DF79` / `$06DE` (priced via `freeze_timer 0747 205`) |
| **7** | **Underwater speed cap in `8-4` Room 4 (`$AEC2`, no whirlpool)** | **~680** | In `$AEC2` (`$0704 == 1`), `$B5F7` clamps `$0057 <= 24` (`1.5 px/step`) and no whirlpool object triggers `$B833`, so `256·px + $0400` advances by at most `384/step` (`$DF79` adds `≤ 256 <= 384`). | **Static** (`$B5F7`, `$B833`); **missing** `$AEC2` cert | Whirlpools (`$B833`, absent from `$AEC2`), simultaneous `$B5E5 + $DF79` (priced via `amax_water = 700`) |
| **8** | **No enemy-free Full FPG on `1-1`, `8-1`, and `8-2` Path A** | **231** (`s5` vs `s5 --all-fpg`) | In `1-1` (`$A690`) and `8-1` (`$AA01`), no reachable state enters `$000E=5, $0746=0` at `$00CE == $A5` (`165`); in `8-2` (`$AB07`), doing so requires a Bullet Bill stomp near `x >= 3396`. Without `$00CE == $A5`, `$0746=0` walks `flag_px + 27 -> castle_px` at `v <= 24`. | **Missing** (hardest gameplay reachability obligation; **optional** — dropping it leaves `16,167`) | Floor-clip / enemy-bounce / screen-wrap Full FPG (**already falsified on `4-1` and `8-3`**!). Dropping this obligation costs only `231` frames. |
| **9** | **Acceleration-from-rest kinetic-energy bound (`s1`)** | **100** | In land gameplay, `FrictionData` (`$B447`) shifted by at most 1 (`$B585`) increases signed velocity `($0057:$0705)` by at most `456/step` (`$01C8`, including `L+R` and `f46=0` skid), and `min(T_kin, dist_px)` bounds `$DF79` wall ejection at `v = 0`. | **Missing** (only range of `$0057` is certified, not `Δ($0057:$0705)`) | `L+R` double acceleration (`$B585`, priced at `456`), simultaneous `$B5E5 + $DF79`, leftward two's-complement rounding (`$BF34/$BF40`, fixed in `read_vel_f`) |
| **10** | **Warp-zone & `8-4` R3 turnarounds (`s3` + `s5`)** | **93** (`+63` `s3`, `+30` `s5`) | Setting `$06D6 = 4` (`1-2`, `px >= 2896`), `$06D6 = 6` (`4-2`, `px >= 850`), or `$0750 = 2` (`8-4 R3`, `px >= 3425`) via `AreaParser`/`WarpZoneObject` requires reaching the trigger column before reversing to the pipe (or continuing to `px = 3648` in `8-4 R3`). | **Static** (`$C242`, `$87F2`); **missing** per-column `(area, page, col)` cert | Wrong Warp (`8-4 R3` second pipe `3652`, priced), `4-2` Warp Zone vine X-wrap (`px <= 256`, priced), **SO #2** (`AreaParser` column tracking) |
| **11** | **`8-2` Bullet Bill cannon flight (`s4`)** | **63** | In `8-2` (`$AB07`), the rightmost cannon (`x = 3056`) only activates rightward flight (`$001E+i != 0, $0058+i == +24`) once `px >= 3056`, and active Bullet Bills advance horizontally by exact `+1.5 px/step` (`$BF34/$BF40` on `$006E/$0087/$0401`). | **Missing** | Inherited enemy-slot state (`$0058+i` stale on `$001E+i == 0`, fixed), earlier cannon `x=2800` (priced via `min`), enemy-free Full FPG (Rank 8) |

**Strategic takeaway for the proof team:** Ranks **1–7** account for **`16,000+` frames (~97.5%
of `phi(Start)`)** and require *only* coarse per-level invariance (memory safety + speed caps +
timers + fixed animations), with **zero** subtle enemy/clip reachability proofs. Rank **8**
(ruling out Full FPG on `1-1`/`8-1`/`8-2`) is worth only **231 frames** and can be deferred or
settled locally by exact search near the three flagpoles. Resolving **SO #1–#3** in
`tools/lift/vsa` (via per-column `(area, page, col)` indexing, 1-bit linear vine/coin flags,
and a bounded `VRAM_Buffer1` sum invariant) immediately unlocks Ranks **1–7** and closes >90%
of the whole game without exact search.
