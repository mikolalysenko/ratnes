# Formal Statements About Super Mario Bros. & Proof Visualizations

This note connects the formally verified emulator (`crates/*/specs/`, `crates/*/proofs/`)
to the end goal stated in [properties.md](properties.md#where-this-is-going-and-the-gate-before-it)
and the certificate-based reduction plan in [optimality.md](optimality.md):
finding and proving the fastest possible completion of *Super Mario Bros.* (World, NROM, NTSC).

Every statement below is tagged with its exact status:

- **Proved** — machine-checked by Rattle/AnTT in CI with zero axioms and zero `unsafe`.
- **Search-established** — established exhaustively on `ratnes`'s model by `ratnes search`.
- **Replay-verified** — witnessed by a concrete deterministic movie replayed on `ratnes`.
- **Target** — not yet proved; stated here to pin down the chain of lemmas needed to reach $T^*$.

---

## 1. Formal Setup

The console is a pure transition system ([design.md](design.md)):

```text
power_on : Rom × PowerOn → Nes
cycle    : Nes × Input   → Nes × Output
```

Let $\text{ROM}_{\text{SMB}}$ be the NROM image of *Super Mario Bros.* (World), $p_0$ be a
fixed `PowerOn` parameter record ([nondeterminism.md](nondeterminism.md)), and
$s_0 = \text{power\_on}(\text{ROM}_{\text{SMB}}, p_0)$. Frame-level stepping iterates
`Nes::cycle` from one vertical-blank boundary to the next (`Nes::run_frame`):

```text
step_F(s, u)           = run_frame(s, Input { pads = [u, 0], reset = false })
run(s, [])             = s
run(s, u :: us)        = run(step_F(s, u), us)
```

Console RAM observables used by the game (verified against the 17,868-frame trace in
[timing.md](timing.md) and [mario-coverage.md](mario-coverage.md)):

| Observable | RAM address(es) | Meaning in *Super Mario Bros.* |
| --- | --- | --- |
| `World(s)` | `$075F` | 0-based world (`0x00` = World 1, `0x03` = World 4, `0x07` = World 8) |
| `Stage(s)` | `$075C` | 0-based displayed stage (`0x00`–`0x03`) |
| `OperMode(s)` | `$0770` | `0x00` title, `0x01` gameplay, `0x02` victory |
| `OperTask(s)` | `$0772` | `0x00` area load/init, `0x03` active gameplay |
| `Alive(s)` | `$000E ≠ 0x0B` | `Player_State` is not dying (`0x0B`) |
| `X(s)` | `($006D << 8) \| $0086` | 16-bit horizontal pixel coordinate |
| `X_sub(s)` | `($006D << 16) \| ($0086 << 8) \| $0400` | 16.8 fixed-point horizontal position (`1/256` px) |
| `Vx(s)` | `signed8($0057)` | Signed horizontal velocity (`vx / 16` px/frame) |
| `Rule(s)` | `$077F` | `IntervalTimerControl`: 21-frame-rule countdown (`20 → 0 → 20`) |
| `Start(u)` | Either pad holds bit 3 for at least one executed cycle of the frame | `press-any:T`. With pad 2 released this equals the controller 1 split `press:T`. |
| `Victory(s)` | `OperMode(s) = 0x02 ∧ World(s) = 0x07` | Bowser's axe hit in World 8-4 |

---

## 2. Formal Statements About *Super Mario Bros.*

### A. Already Proved on the Machine

**Theorem 1 — Well-Defined Execution (`Proved` across [all machine crates](../README.md#codebase--formal-proofs-by-crate))**
For every console state $s$, cartridge, and input sequence $\vec{u} \in \text{Input}^*$:

$$\forall\, s : \text{Nes},\ \forall\, \vec{u} : \text{Input}^*,\quad \text{run}(s, \vec{u})\downarrow$$

`Nes::cycle` never panics and always returns; `Ppu::tick` strictly decreases the distance to
vertical blank (`crates/ppu/specs/Lib.antt`), so `Nes::run_frame` always terminates. Every
quantification $\forall \vec{u}$ below ranges over a total mathematical function.

**Theorem 2 — NROM Code & Graphics Immutability (`Proved`: `crates/cart/proofs/Theorems.antt`, `crates/nes`)**
For any NROM cartridge $c$ (including $\text{ROM}_{\text{SMB}}$) and any finite sequence of
CPU/PPU bus accesses $\vec{a}$:

$$\forall\, \vec{a},\ \forall\, \text{addr} \in [\texttt{\$8000}, \texttt{\$FFFF}],\quad \text{cart\_cpu\_read}(\text{run\_accesses}(c, \vec{a}), \text{addr}) \equiv \text{cart\_cpu\_read}(c, \text{addr})$$

*(and identically for CHR ROM at PPU `$0000–$1FFF`, and `s'.cart.rom ≡ s.cart.rom` on every
`Nes::cycle` and `Nes::run_frame`).*
*Role in the Mario proof:* SMB's 32 KiB 6502 program and 8 KiB tile graphics are permanently
immutable; no input sequence can self-modify cartridge ROM.

**Theorem 3 — APU Non-Interference (`Proved` on APU: `crates/apu/proofs/Observability.antt`; console lift `Target`)**
Define `ObsEq(a, b)` to equate only the 45 CPU-observable APU fields plus `is_some(dmc.sample_buffer)`,
discarding **55 of 101** fields (pulse duty/timers/envelopes/sweeps, triangle timer/linear
counter/sequencer, noise LFSR/envelope, DMC DAC/shift/sample byte). Then for any finite
sequence of APU events $\vec{e}$:

$$\text{ObsEq}(a, b) \implies \text{obs}(\text{run\_events}(a, \vec{e})) \equiv \text{obs}(\text{run\_events}(b, \vec{e}))$$

where $\text{obs}(a) = (\text{apu\_irq}(a),\ \text{apu\_dmc\_request}(a),\ \text{read\_status\_byte}(a))$.
*Role in the Mario proof:* Audio state diverges rapidly under different inputs, yet 55 of 101
APU fields can never influence CPU execution. Once lifted across `Nes::cycle`, search and
invariants can quotient them away with zero soundness loss.

**Theorem 4 — Controller & DMA Channel Isolation (`Proved`: `crates/nes/proofs/Theorems.antt`)**
- *Inputs enter only at `$4016/$4017` (`PadsOnlyViaPortsRead`, `PadsOnlyViaPortsWrite`):*
  every other CPU read and every CPU write produces the identical state and bus byte regardless
  of controller buttons.
- *OAM DMA duration (`OamDmaPut513`, `OamDmaGet514`):* with idle DMC (SMB executes `0` DMC
  DMAs across the entire run, [mario-coverage.md](mario-coverage.md)), writing `$4014` takes
  strictly `513` or `514` CPU cycles and copies the 256-byte page in order.
- *Counters do not steer (`CountersDoNotSteer`):* host frame/cycle/master counters never
  affect the machine's next state or outputs.

**Theorem 5 — Search Deduplication & State-Codec Exactness (`Proved`: `crates/{search,apu,cart,cpu}/proofs/`)**
`SeenTable::insert` compares full canonical byte keys on every hash hit (`crates/search/proofs/TableFunctional.antt`); a MurmurHash3 collision can never merge two distinct machine keys. The savestate codecs (`save`, `key`, `load`) of the APU (unconditional on every reachable state), cartridge, and CPU are proved to round-trip with injective keys.

---

### B. Established on *Super Mario Bros.* Today

**Statement 6 — First Exhaustive Local Lower Bound (`Search-established`: [search.md](search.md))**
Let $s_{195}$ be the state after 195 prefix frames of TASVideos #1715 (World 1-1 standstill
at `X = 0x0028 = 40 px`) and $\Sigma_8 = \{\texttt{-}, \texttt{R}, \texttt{RB}, \texttt{RA}, \texttt{RBA}, \texttt{A}, \texttt{B}, \texttt{L}\}$.
Each move holds the chosen byte on controller 1 for one whole frame.
Controller 2 is released and Reset is off. Observe only the root and frame
ends. `AllAlive` requires `$000E ≠ $0B` at **every** such boundary, including
the root and the final state (`--avoid eq:000E:0B`). This restricts the paths
covered by the bound. It is no claim that all paths stay alive.

Use $h =$ `nes_cycle_hooks (machine clock)`. Write $\text{run}_h$
for the iteration above with each frame defined by $h$ through the
first change of the wrapping vblank counter. Use those same boundaries
for `AllAlive`. Assume `Clocked clock b log` for the checker receipts.
Every CPU step must agree with the same clock function on its data
and lines. The first change in vblank count and independence from
prior output are proved. The [checked search](semantics-search.md)
covers 8, 48, 271, 1,404 and 6,217 distinct states at depths 1 through 5 and
gives this bound for that one state.

$$\forall\, \vec{u} \in \Sigma_8^*,\quad |\vec{u}| < 6 \;\wedge\; \text{AllAlive}(s_{195}, \vec{u}) \implies X(\text{run}_h(s_{195}, \vec{u})) < \texttt{0x0029}$$

The separate replay of `R,R,R,RB,R,R` reaches `$006D:$0086 = $0029`
at depth 6. The bound leaves open the other 248 combinations and
changes inside a frame. TASVideos #1715 starts this segment with
Left and Right together, outside $\Sigma_8$.

[Two checked executables](search.md#what-the-first-search-shows)
reproduced this result, including the build of `f5f946ae` with SHA-256
`e1988ac51d0065a8741759ba5cf08c396c09933cf6fe20b3acc77d8f9e90bf50`.
For both builds the proof begins at $s_{195}$. Host code loaded the
image and movie, selected power-on settings and ran the first 195
frames outside the theorem.

**Statement 7 — Replay-Verified Upper Bound (`Replay-verified`: [timing.md](timing.md))**
The movie $\vec{u}_{1715}$ (TASVideos #1715, 17,867 frames) satisfies:

$$\text{Start}(u_{40}) \;\wedge\; \text{Victory}(\text{run}(s_0, \vec{u}_{1715}[0..17865]))$$

yielding an exact master-clock upper bound of **`17,826 frames`** =
**`296 + 12,039,893 / 19,687,500 s`** (`0:04:56.611`, `6,370,407,156` master ticks). All
`17,868` frames (`36,593,664` RAM bytes) match Mesen 2.1.1 with `0` diffs ([compare.md](compare.md)).

---

### C. Target Theorems Needed to Reach a Full-Game Lower Bound

**Target 8 — State-Key Bisimulation (`Target` for optional search pruning)**

$$\forall\, s_1, s_2 : \text{Nes},\ \forall\, \vec{u} : \text{Input}^*,\quad s_1.\text{rom} \equiv s_2.\text{rom} \;\wedge\; \text{key}(s_1) \equiv \text{key}(s_2) \implies \text{key}(\text{run}(s_1, \vec{u})) \equiv \text{key}(\text{run}(s_2, \vec{u}))$$

A proof could justify skipping transitions on equal keys when the
observations of interest also agree. Statement 6 already follows from
the checked graph. The checker compares full states and replays each
recorded edge, so it needs no correctness assumption on the producer's
key, hash function or table.

**Target 9 — Horizontal Speed Envelope & Collision Case-Split (`Target` — SMB Physics)**
Across active gameplay (`OperMode = 1 ∧ OperTask = 3`), every frame transition $s \to s'$
satisfies one of three exhaustive cases:

1. *Normal physics step:* $-40 \le \text{Vx}(s') \le +40$ and
   $X_{\text{sub}}(s') - X_{\text{sub}}(s) \le \texttt{0x0280}$ (`2.50` px/frame).
2. *Collision wall-ejection:* SMB's horizontal collision routine adjusts `$0086` directly
   (the exact mechanism behind `1-2` / `4-2` wall-clips), bounded per frame by the ejection table.
3. *Area/pipe transition:* `OperTask` leaves `0x03` and resets `$006D/$0086` to a destination entry.

*Why the case split matters:* a naive speed bound `ΔX ≤ 2.5 px/f` is **false** if it ignores
wall-clipping ejections. Proving the exact three-way transition invariant from SMB's fixed
NROM bytes gives a sound, glitch-aware distance lower bound across every level.

**Target 10 — 21-Frame-Rule Bus Quantization (`Target` — SMB Global Clock)**
In non-lag frames, `Rule(s') = (Rule(s) + 20) mod 21`, and stage-exit transitions fire only on
`Rule(s) = 0`. Therefore any continuous physics lower bound $\Delta f_{\text{phys}}$ for a
stage entered at phase $\phi_0 = \text{Rule}(s_{\text{enter}})$ rounds **up** to the next
frame-rule bus:

$$\Delta f_{\text{stage}} \;\ge\; \Delta f_{\text{phys}} + \big((\phi_0 - \Delta f_{\text{phys}}) \bmod 21\big)$$

*(In `8-4`, touching the axe sets `OperMode = 2` directly without waiting for the 21-frame bus.)*

**Target 11 — Lifted Machine `L` & Proved Certificate Checker (`Target`: [optimality.md](optimality.md))**
Rather than hand-proving Mario's game logic directly in AnTT, [optimality.md](optimality.md)
factors the full-game lower bound into two machine-checked reductions:

- **Theorem R1 (Lifted machine `L`):** every Reset-free console run projects to an
  instruction-level over-approximation `L` (CPU regs, 2 KiB RAM, immutable NROM, two PPU NMI
  bits, controller shift registers; non-RAM/ROM/port reads are oracle) with one tick per frame.
- **Theorem R3 (Certificate checker):** an untrusted search produces a finite set of abstract
  states of `L` (known/interval/unknown RAM bytes) labelled with lower bounds `h`; a small
  proved Rattle checker checks that `power_on` is covered with `h ≥ T`, every abstract
  successor satisfies `h(a) ≤ h(a') + c`, victory states have `h = 0`, and `⊤` has `h = 0`.

Equivalently, any sound dominance preorder $s_1 \preceq s_2$ or invariant envelope (Targets 9–10)
can be used by the untrusted search to keep the certificate compact without ever entering the
trusted computing base.

**Target 12 — Global Optimality of *Super Mario Bros.* (`Ultimate Goal`)**
In AnTT-style notation over the completed console specification:

```antt
-- Ultimate theorem: T* is both achievable (upper bound) and unbeatable (lower bound).
SmbOptimal : (p0 : PowerOn) → (T_star : ℕ) → Type 0
SmbOptimal p0 T_star =
  (u_star : List Input)
  × (ReachesVictory (power_on rom_smb p0) u_star)
  × (ElapsedStartToVictory p0 u_star ≡ T_star)
  × ((u : List Input) → ReachesVictory (power_on rom_smb p0) u
      → T_star ≤ ElapsedStartToVictory p0 u)
```

---

## 3. Visualizing How a Proof Interacts With the Game

A formal proof over an NES emulator is abstract unless you can **see where each theorem
touches pixels, scanlines, and RAM bytes**. Below are six complementary visualizations —
three already demonstrated in the live debug overlays under `docs/media/`, and three designed
for interactive proof-guided search.

### Live Debug-Overlay Recordings (`docs/media/`)

| Recording | What is overlaid on live gameplay | Proof interaction shown |
| --- | --- | --- |
| [smb-1-1-bound.gif](media/smb-1-1-bound.gif) | 6× pixel loupe on `X = 0x0028 → 0x0029`, subpixel accumulator `$0400`, live BFS layer counts (`8 → 6,217`) | Exhaustive lower bound (`≥ 6f` for `+1 px`) colliding with the `>20k` frontier cap |
| [smb-1-1-physics.gif](media/smb-1-1-physics.gif) | Max-speed forward cone (`vx ≤ +40`), Sprite-0 scanline `31`, 21-frame bus dial (`$077F`), live `64×32` 2 KiB RAM heatmap | How physics invariants, hardware proofs (`ObsEq`, `NROM`, `DMA`), and RAM activity meet on every frame |
| [smb-8-4-axe.gif](media/smb-8-4-axe.gif) | Axe hitbox goal predicate (`$0770 = 0x02 ∧ $075F = 0x07`), exact master-clock counter, 8-stage warp profile | Concrete upper-bound witness (`17,826 frames` / `6,370,407,156` master ticks) |

### Six Ways to Visualize Proof Structure on a Running Game

1. **Reachability Light-Cones & Invariant Envelopes (Spatial Level Overlay)**
   Project the proved horizontal envelope $[X_{\min}(t+\Delta), X_{\max}(t+\Delta)]$ directly
   onto the 256×240 scrolling playfield. Translucent cyan marks reachable space-time; a red
   vertical horizon marks coordinates **provably unreachable** in $\Delta$ frames under
   `vx ≤ +40`. Whenever a wall-ejection or pipe-warp branch fires, the cone visibly widens at
   the exact pixel where the invariant's case split activates. *(Shown in `smb-1-1-physics.gif`.)*

2. **2 KiB RAM & 13 KiB State-Key Proof Heatmap (Observability & Taint View)**
   Render internal RAM (`$0000–$07FF`) as a `64×32` byte grid beside a chip-state strip,
   color-coded by proof role:
   - **Emerald** — variables appearing in the goal or invariant predicate (`$0057`, `$006D`, `$0086`, `$0400`, `$077F`, `$0770`, `$075F`).
   - **Amber / Cyan** — hot bytes mutating this frame / causally reachable from `$4016` inputs.
   - **Masked / Dim** — state **proved irrelevant** by non-interference theorems (`55 / 101` APU fields via `Observability.antt`, host counters via `CountersDoNotSteer`, and 40 KiB immutable NROM).
   Watching the masked region grow as new non-interference theorems land makes state-space
   reduction immediately visible. *(Shown in `smb-1-1-physics.gif`.)*

3. **Proof-Guided Quotient Frontier Graph (Interactive Search Tree)**
   Display BFS layers beside the NES screen with edges colored by *why* branches collapse:
   exact-key merges (`SeenTable`), bisimulation merges (`ObsEq`), sound dominance pruning arcs
   ($s_1 \preceq s_2$), and `--avoid` death leaves. Hovering any node restores its 13 KiB
   savestate into the viewport so you can inspect the exact game frame that witnesses a merge
   or a frontier survivor.

4. **21-Frame-Rule Phase Wheel & Time-to-Bus Waterfall**
   Pair the spinning `$077F` (`20 → 0`) phase wheel with a stage-by-stage bar chart comparing
   each stage's **continuous physics lower bound** against its **bus-quantized lower bound**
   (highlighting the `0..20` waiting frames at the flagpole/pipe bus). This immediately shows
   which stages have slack inside a frame rule versus which are tight to the single frame.

5. **Scanline-to-Theorem Hardware Bridge (CRT Pin Overlay)**
   Annotate the 262-scanline NTSC frame directly with the hardware theorems governing each
   region: scanline `31` (SMB's Sprite-0 split, `2.89M` `$2002` polls), scanlines `241–261`
   (VBlank NMI + `513/514`-cycle OAM DMA + `$4016` controller shift), colored green where both
   **formally proved** and **hardware-pinned**, and amber where an `UNPINNED` constant or open
   spec remains.

6. **Proof-Obligation Dependency DAG (Silicon → Console → Game → `T*`)**
   Track end-to-end soundness from low-level silicon theorems up to global Mario optimality:

```mermaid
flowchart BT
    subgraph Silicon["Layer 1 · Chip Totality & Specs (crates/)"]
        T1["Machine crates total ✓"]
        T2["APU Spec + Codec + 55/101 ObsEq ✓"]
        T3["Cart Spec + Codec + NROM Immutable ✓"]
        T4["Producer SeenTable exact ✓"]
        T5["CPU Ops, Decode & Codec ✓\n(cycle-step in progress)"]
        T6["PPU tick and register contracts ✓"]
    end

    subgraph Console["Layer 2 · Whole-Console Semantics (crates/nes)"]
        C1["Clock, DMA, ports and bus contracts ✓"]
        C2["Nes::cycle model\nCPU clock agreement required"]
        C3["Optional key-based pruning\nState-key bisimulation"]
        R["solve checks full-state transitions ✓\nAssume Clocked on all checker calls"]
    end

    subgraph Game["Layer 3 · Super Mario Bros. Invariants & Search"]
        G1["+1px local bound from supplied root\n≥ 6 frames for eight moves ✓"]
        Certificate["Accepted full-game certificate\nmatching the upper bound"]
        G2["Theorem R1: Lifted Machine L\n(instruction-level over-approx)"]
        G3["Abstract Certificate Search\n(speed, 21f bus, coarse states)"]
        G4["Theorem R3: Proved Checker\n(h(a) ≤ h(a') + c in Rattle)"]
        U1["Upper Bound Witness\nTAS #1715: 17,826f (4:56.611) ✓"]
    end

    Star["T* · Provably Optimal Super Mario Bros."]

    T1 & T2 & T3 & T5 & T6 & C1 --> C2
    C2 & T4 --> C3
    C2 --> R
    R --> G1
    T3 & C2 --> G2
    G2 --> G3
    G3 --> Certificate
    G2 & G4 & Certificate & U1 --> Star
```
