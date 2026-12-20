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
