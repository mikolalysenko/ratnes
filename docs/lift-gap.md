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

---

## 7. Raising the Bound: Stage-by-Stage Progression (`s0` → `s5`)

Every stage below passes on the published run and on all 20 runs, the 256-input sweeps, the
beam attacks and the random walks, with no violation of (a) or (b):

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

*\*Round 1's `16,945` rested on five assumptions that the 20 runs and the random walks
falsified (`502` steps in all); without them it would be near `16,443`. `s5` reaches
**`16,398`** as one total executable potential with no violation. †Round 1 split levels at a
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
