# Formal Statements About Super Mario Bros. & Proof Visualizations

This note connects the formally verified emulator (`crates/*/specs/`, `crates/*/proofs/`)
to the end goal stated in [properties.md](properties.md#where-this-is-going-and-the-gate-before-it)
and the certificate-based reduction plan in [optimality.md](optimality.md):
finding and proving the fastest possible completion of *Super Mario Bros.* (World, NROM, NTSC).

The lower end of the published interval comes from `liftcheck`, which checks the proof files of the
[release](optimality.md#the-2251-frame-check). The upper end is a recorded run that `ratnes` replays. Both
use the same image, the same clock and the same ending condition. For an older pair,
[`liftcheck bracket`](semantics-r1.md#what-the-bracket-means) checked both ends in one go. [`R1Console`](../crates/lift/proofs/R1Console.antt)
transfers the lower bound to the console. A strict gap between the
two endpoints leaves optimality open.

Every statement below is tagged with its exact status:

- **Proved** — machine-checked by Rattle/AnTT in CI with zero axioms and zero `unsafe`.
- **Proved (conditional)** — machine-checked implication in AnTT whose component hypotheses are still being discharged.
- **Search-established** — established exhaustively on `ratnes`'s model by `ratnes search` (`crates/exact`).
- **Replay-verified** — witnessed by a concrete deterministic movie replayed on `ratnes`.
- **Measured (not proved)** — empirical observation on the lifted machine **L** (`tools/lift/*`) and console replays; never a proof.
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

| Observable | Representation | Meaning in *Super Mario Bros.* |
| --- | --- | --- |
| `World(s)` | 1 RAM byte | 0-based world (0 = World 1, 3 = World 4, 7 = World 8) |
| `Stage(s)` | 1 RAM byte | 0-based displayed stage (`0`–`3`) |
| `Mode(s)` | 1 RAM byte | `0` title, `1` gameplay, `2` victory |
| `Task(s)` | 1 RAM byte | `0` area load/init, `3` active gameplay |
| `Alive(s)` | 1 RAM byte | Player state is not the dying value |
| `X(s)` | 2 RAM bytes | 16-bit horizontal pixel coordinate (page, pixel) |
| `X_sub(s)` | 3 RAM bytes | 16.8 fixed-point horizontal position (`1/256` px) |
| `Vx(s)` | 1 signed RAM byte | Signed horizontal velocity (`vx / 16` px/frame) |
| `Rule(s)` | 1 RAM byte | 21-frame-rule interval countdown (`20 → 0 → 20`) |
| `Start(u)` | Either pad holds bit 3 for at least one executed cycle of the frame | `press-any:T`. With pad 2 released this equals the controller 1 split `press:T`. |
| `Victory(s)` | End condition of [optimality.md](optimality.md) | Final game mode in world 8, on any level; the axe in 8-4 is one way to it |

---

## 2. Formal Statements About *Super Mario Bros.*

### A. Already Proved on the Machine

**Theorem 1 — Well-Defined Execution (`Proved` across [all eleven machine crates](properties.md#proved))**
For every console state $s$, cartridge, and input sequence $\vec{u} \in \text{Input}^*$:

$$\forall\, s : \text{Nes},\ \forall\, \vec{u} : \text{Input}^*,\quad \text{run}(s, \vec{u})\downarrow$$

`Nes::cycle` never panics and always returns; `Ppu::tick` strictly decreases the distance to
vertical blank (`crates/ppu/specs/Lib.antt`), so `Nes::run_frame` always terminates. Every
quantification $\forall \vec{u}$ below ranges over a total mathematical function.

**Theorem 2 — NROM Code & Graphics Immutability (`Proved`: `crates/cart/proofs/Theorems.antt`, `crates/ppu`, `crates/nes`)**
For any NROM cartridge $c$ (including $\text{ROM}_{\text{SMB}}$) and any finite sequence of
CPU/PPU bus accesses $\vec{a}$:

$$\forall\, \vec{a},\ \forall\, \text{addr} \in [\texttt{\$8000}, \texttt{\$FFFF}],\quad \text{cart\_cpu\_read}(\text{run\_accesses}(c, \vec{a}), \text{addr}) \equiv \text{cart\_cpu\_read}(c, \text{addr})$$

*(and identically for CHR ROM at PPU `$0000–$1FFF`, `Cart::new` board selection and ROM
preservation, PPU tick/register ROM and board invariance, and `s'.cart.rom ≡ s.cart.rom` on
every `Nes::cycle` and `Nes::run_frame`).*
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

**Theorem 5 — Search Deduplication, Codecs & PPU Timing (`Proved`: `crates/{search,apu,cart,cpu,ppu,movie}/proofs/`)**
- `SeenTable::insert` compares full canonical byte keys on every hash hit (`crates/search/proofs/TableFunctional.antt`); a MurmurHash3 collision can never merge two distinct machine keys.
- The savestate codecs (`save`, `key`, `load`) of the APU (unconditional on every reachable state), cartridge, and CPU are proved to round-trip with injective keys; `.rnm` and FM2 movie formats both carry proved round-trip theorems (`crates/movie/proofs/`).
- All `93` specified PPU functions (`74` machine + `19` codec) match their AnTT specification (`crates/ppu/specs/`, [semantics-ppu.md](semantics-ppu.md)), with `20+` proved theorem groups: NTSC frames take exactly `89,342` dots (`89,341` on odd skip), VBlank sets strictly at `(241, 1)` once per frame, NMI rises/falls only through the documented hardware paths, and warm-up locks `$2000`.
- `crates/cpu` specifies and proves all **256 / 256 opcodes** (151 official + 105 unofficial/JAM/unstable), exact bus pins for all 256 opcodes, interrupt polling and vector hijacking, stalled-run grant equivalence (what a held read changes included), and core byte-range preservation (`crates/nes` lifts byte-range preservation across `cycle_spec` on NROM), alongside a standalone zero-Mathlib Lean 4 export passing `51,200 / 51,200` SingleStepTests cases ([lean.md](lean.md)).

**Theorem 6 — End-to-End Console Reduction (`R1`) & Proved Checker (`R3`) (`Proved` on `main`: `crates/lift/proofs/{R1Console,CertCheckProofs}.antt`, [semantics-r1.md](semantics-r1.md), [semantics-lift.md](semantics-lift.md))**
- **Theorem R3 (Executable byte-level verifier):** `verify_certificate_claim(prg, bytes)` and `verify_certificate_bytes(prg, bytes)` tie the raw little-endian file bytes directly to the theorem's bound, flags, clock mode, PRG length, and strictly ascending goal addresses, proving:

$$\text{verify\_certificate\_bytes}(\text{prg}, \text{bytes}) \equiv \text{Ok}(T) \implies \text{GameBoundSafe}(\text{safe\_instr}, \text{prg}, \text{goals}(\text{bytes}), T, \text{wait}(\text{bytes}))$$

(plus `DmcSilentBound` when `require_dmc_silent = true`, and `safe_instr_progress` guaranteeing no safe state gets stuck). Zero-copy raw RAM tables, exact+wild worklist bucketing, masked indexed RAM writes, and straight-line stepping are all proved sound; all 26 Audit `#32` synthetic attacks + 4 round-2 attacks are pinned in `tests/test_liftcheck.py`.
- **Theorem R1 (`R1Console.lower`, `R1Console.exact`, `R1Choices.span`, `R1Interval.checked`/`tight`, discharged on `main`):** all chip facts (`Chips`) are discharged directly from the CPU (`CPU7/8`, `cpu_clock_eq_fn`), PPU (`20` theorem groups, board-generic), cartridge (`Cart::new`, NROM immutability), and console (`NES9`) contracts. `R1Console.lower` carries **no `Chips` premise**: any accepted certificate yields `BoundOnCalls` directly over arbitrary per-cycle controller inputs on the NTSC console (`Nes::cycle`), including mid-instruction frame-end checks, delayed strobes, DMA stalls, and `2^64` counter rollover. `R1Choices.span` covers every `Choice` (APU parity `get`, `alignment`, magic constants, DMC reload, open bus; CPU RAM still filled with `0`) and every `Picture` (both initial PPU status flags `vblank` and `overflow`, arbitrary CIRAM/nametable RAM, OAM, and palette bytes). `R1Interval.checked` and `R1Interval.tight` prove two-sided bounds on the same program and clock. *Scope:* NTSC NROM, CPU RAM `$00`, standard US NES controllers, and unproved host CLI wrapper.

---

### B. Established & Measured on *Super Mario Bros.* Today

**Statement 7 — Machine-Checked Full-Console Lower Bound (`≥ 2,251` Frames from Start for Any Shift Registers) (`Proved` in `R1Console` and `R1Shifted` + CI-checked `liftcheck`: [semantics-lift.md](semantics-lift.md), [semantics-r1.md](semantics-r1.md))**
The [2,251-frame check](optimality.md#the-2251-frame-check) combines 152 frames
of enumeration and a further 2,099 frames of contracts, which cover all of World 1-1 and the first eight sections of 1-2. The proof-checked
`liftcheck` accepted it for all 65,536 initial shift-register pairs.
That leaves **1,138 frames** to [Elián’s replay](optimality.md#the-3389-frame-replay)
and **15,575 frames** to the axe finish.
The step from the certificate to a console with any shift registers is
`R1Shifted.lower`, proved on 29 December 2026. The theorem cited here before,
`R1Segment.lower`, has that step only for a finish at the axe. No
certificate and no figure changed.

The earlier 372-frame bound used a `161,186`-member certificate for the first `152` frames, continued by one symbolic contract book (`1,028,602` rows, no assumption left open) for the next `220`, from the start of World 1-1 to the point where the screen has moved 544 pixels, with two small books beside it for the time after a lost life and after game over, which lead back into it. The proof-checked `liftcheck` of hosted run `51530700725` (tree of `main` commit `1469692`, SHA-256 `cc1cd4e9ccc27a6849e29633e96dfd56daf0cde8b29d6880b200189dec91b568`) accepted it with `--expect-shifts any` in `95.8 s`, and by `R1Shifted.lower` it holds for the console from every initial shift-register pair (gap `17,454` frames to the axe). It says that no input finishes the game in fewer than `372` frames, counted from the first Start press. Before it, enumeration alone gave `168` frames, in packed V1 form.

Using the hosted job's **proof-checked** `liftcheck` of hosted run `50776528171` (tested tree `593b71c`, `main` commit `a3e7451`, SHA-256 `7c565ded0d38f26e1c3204476becd142cc5e3811eb55051384937d5dae430676`), **`liftcheck --jobs 2 --expect-shifts any` accepted `168` frames for every initial shift-register pair** (`R314`, `17,484.2 s`, `2,869,572 KiB` peak; controls with a corrupted `AllStates` member and a non-zero shift mask rejected; `1,532,138,368` B, `15,718,281` members; held privately, meta SHA-256 `b9ef7e3d5fb4947217cda3b4e9de6edf0af801f7670830e8e05f85fce5853351`, pages SHA-256 `86fe5ccaa2eb438e8614f2daedf2347e569d9c22449dccc9fe0842b50b81bb35`). By `verify_certificate_claim`, `R1Console.lower`, `R1Choices.span`, and `R1Seeded.lower`, this lower bound (`gap 17,658` frames to `17,826`) holds for every Reset-free NTSC run from power-on CPU RAM zero across every `Choice` and `Picture` (both initial PPU status flags, arbitrary CIRAM, OAM, palette, APU parity, whole-dot lead `0..2`, and all 65,536 initial shift-register pairs; standard US NES controllers) with **arbitrary 256-byte inputs on both controllers on every CPU cycle**. Earlier checked milestones (`152` → `158` → `159` any shifts → `[160/162/165, 17826]` joint brackets → `166` empty shifts) and their binary/certificate digests are logged in [optimality.md](optimality.md#checked-lower-bound-milestone-log-from-start-clock-packed-v1). (On the `from-power-on` clock, the `26`-tick boot certificate also checks in `1.252 s` on the proof-checked binary.)

**Statement 8 — Exhaustive Local Lower Bound (`+1 px` in World 1-1) (`Search-established`, no CPU premise: [search.md](search.md), [semantics-search.md](semantics-search.md))**
Let $s_{195}$ be the state after 195 prefix frames of TASVideos #1715 (World 1-1 standstill
at `X = 0x0028 = 40 px`) and $\Sigma_8 = \{\texttt{-}, \texttt{R}, \texttt{RB}, \texttt{RA}, \texttt{RBA}, \texttt{A}, \texttt{B}, \texttt{L}\}$.
Each move holds the chosen byte on controller 1 for one whole frame.
Controller 2 is released and Reset is off. Observe only the root and frame
ends. `AllAlive` requires the player state byte not to hold the dying value
at **every** such boundary, including the root and the final state. This restricts the paths
covered by the bound. It is no claim that all paths stay alive.

With `crates/cpu/src/monitor.rt` and `nes::watch::frame`, `Direct.Answer` in `crates/exact`
quantifies over arbitrary raw `nes_run_frame_post` competitors with **no CPU premise**
whenever the monitor flag passes on the prefix and every replayed edge. The proof-checked CI
binary (`run 50644058349`, `games_search`: OK in `365 s`) covers 8, 48, 271, 1,404 and 6,217
distinct states at depths 1 through 5 (`15,902` total states, `28,186` edges), giving:

$$\forall\, \vec{u} \in \Sigma_8^*,\quad |\vec{u}| < 6 \;\wedge\; \text{AllAlive}(s_{195}, \vec{u}) \implies X(\text{run}(s_{195}, \vec{u})) < \texttt{0x0029}$$

The separate replay of `R,R,R,RB,R,R` reaches horizontal coordinate `$0029` at depth 6.

**Statement 9 — Replay-Verified Upper Bound (`Replay-verified`: [timing.md](timing.md))**
The movie $\vec{u}_{1715}$ (TASVideos #1715, 17,867 frames) satisfies:

$$\text{Start}(u_{40}) \;\wedge\; \text{Victory}(\text{run}(s_0, \vec{u}_{1715}[0..17865]))$$

yielding an exact master-clock upper bound of **`17,826 frames`** (`17,809` L-steps + `17` area-load lag frames) =
**`296 + 12,039,893 / 19,687,500 s`** (`0:04:56.611`, `6,370,407,156` master ticks). All
`17,868` frames (`36,593,664` RAM bytes) match Mesen 2.1.1 with `0` diffs ([compare.md](compare.md)).

This is the bound for a finish at the axe of 8-4. For any finish,
[Elián’s replay](optimality.md#the-3389-frame-replay) gives **3,389 frames**
(`0:56.390`). Start occurs on picture 40 and victory on picture 3,428.
The ending begins in World 1-2 and the closing text follows.

**Observations 10 — Executable Potential & `3.99 × 10⁹`-Step Attack Campaign (`Measured — NOT proved`: [lift-gap.md](lift-gap.md), [lift-attack.md](lift-attack.md))**
- **Exact lifted interpreter:** matches console RAM bit-for-bit across **1,030,359 steps** of 20 published runs.
- **Executable potential:** an executable potential worth **`16,398` L-steps** at the first Start press (`92.1%` of the `17,809`-step record; `16,167` without one optional assumption) survived **`1.0 × 10⁹`** transitions of **L** without falling by more than 1 per step, after adversarial testing broke 21 earlier candidate mechanisms. **Refuted on 2026-12-23:** inputs saved since then make it fall by up to `1,496` in one step in real play, mostly after a death ([lift-gap.md](lift-gap.md#what-has-broken-s5-since)), so the figure is withdrawn, like the earlier `16,945`, until a repaired version exists.
- **Adversarial attack campaign:** **`3,993,115,992` concrete L-steps** explored (`3.48 × 10⁹` R1 safety-checked): **0** faster completions and **0** R1 safety or control-flow violations; **6 concrete anomalies** were uncovered and independently confirmed on `ratnes-fast` (springboard `+4 px` scroll leak, W4-4 page-255 loopback underflow, W4-4 5-slot object-scan overflow, W1-2/4-1/4-2 display-buffer overflows up to 79 bytes, W4-2 vine `Left+Right` `+1,937 px` clamped teleport, and W1-2 wrong warps).
- **Withdrawn untrusted C checkers ([#32](https://github.com/mikolalysenko/ratnes/issues/32)):** two earlier C abstract-interpreter certificates (`156` and `173` steps on the Start clock) were **withdrawn** after independent audits found synthetic counterexamples accepted by both C checkers — reinforcing why only the formally verified Rattle checker (`crates/lift`) counts as proof.

---

### C. Target Theorems Needed to Reach a Full-Game Lower Bound

**Target 11 — State-Key Bisimulation (`Target` for optional search pruning)**

$$\forall\, s_1, s_2 : \text{Nes},\ \forall\, \vec{u} : \text{Input}^*,\quad s_1.\text{rom} \equiv s_2.\text{rom} \;\wedge\; \text{key}(s_1) \equiv \text{key}(s_2) \implies \text{key}(\text{run}(s_1, \vec{u})) \equiv \text{key}(\text{run}(s_2, \vec{u}))$$

A proof could justify skipping transitions on equal keys when the
observations of interest also agree. Statement 8 already follows from
the checked graph. The checker compares full states and replays each
recorded edge, so it needs no correctness assumption on the producer's
key, hash function or table.

**Target 12 — Horizontal Speed Envelope & Collision Case-Split (`Target` — SMB Physics)**
Across active gameplay (`Mode = 1 ∧ Task = 3`), every frame transition $s \to s'$
satisfies one of three exhaustive cases:

1. *Normal physics step:* $-40 \le \text{Vx}(s') \le +40$ and
   $X_{\text{sub}}(s') - X_{\text{sub}}(s) \le \texttt{0x0280}$ (`2.50` px/frame).
2. *Collision wall-ejection / springboard / vine edge cases:* SMB's collision, springboard scroll,
   and vine routines can jump horizontal position or scroll `+4 px` on a single step (confirmed by the
   `3.99B`-step attack campaign), so any sound progress measure must be amortized or case-split.
3. *Area/pipe transition:* the mode task leaves active gameplay and resets the horizontal position to a destination entry.

*Why the case split matters:* a naive speed bound `ΔX ≤ 2.5 px/f` is **false** (directly
falsified in World 3-1 and on wall-clips). Encoding the sound potential (`lift-gap.md`) as
certificate members for `liftcheck` avoids ever trusting hand-written physics assumptions.

**Target 13 — 21-Frame-Rule Bus Quantization (`Target` — SMB Global Clock)**
In non-lag frames, `Rule(s') = (Rule(s) + 20) mod 21`, and stage-exit transitions fire only on
`Rule(s) = 0`. Therefore any continuous physics lower bound $\Delta f_{\text{phys}}$ for a
stage entered at phase $\phi_0 = \text{Rule}(s_{\text{enter}})$ rounds **up** to the next
frame-rule bus:

$$\Delta f_{\text{stage}} \;\ge\; \Delta f_{\text{phys}} + \big((\phi_0 - \Delta f_{\text{phys}}) \bmod 21\big)$$

*(In `8-4`, touching the axe enters victory mode directly without waiting for the 21-frame bus;
pipes within a level also bypass the 21-step wait.)*

**Target 14 — Scaling from `T = 2251` to a Full-Game Certificate (`Proved` pipeline; `Target` play-phase certificate: [optimality.md](optimality.md), [semantics-r1.md](semantics-r1.md), [semantics-lift.md](semantics-lift.md))**
The reduction pipeline itself is now **proved and discharged on `main`**:

- **Theorem R1 (`R1Console.lower`, `R1Console.exact`, `R1Choices.span`, `R1Interval.checked`/`tight`, `R1Boundary` — `Proved` on `main`, zero `Chips` premise):**
  discharged from `crates/{cpu,ppu,cart,nes}` contracts; `R1Choices.span` covers both initial PPU status flags, arbitrary CIRAM/nametable RAM, OAM, palette, the APU's GET/PUT phase and the PPU's whole-dot lead (`CPU` RAM remains filled with `0`; `struct PowerOn` in `crates/nes/src/lib.rt` carries the GET/PUT phase and the dot lead as `get_first` and `dot_offset`, but not yet the PPU flags or memories). `R1Boundary` (`R233`) further separates ordinary progress pricing (`Within`) from first-exit pricing (`Distance`) to give unconditional `GameBoundSafe` + `DmcSilentBound` at $\min(T_{\text{safe}}, T_{\text{exit}})$ with no obligations past the exit — and conservative `KIND_ZERO` boundary cuts (`R232`) allow the certificate to stop at an unproved corruption boundary or combine it with a post-exit bound $T_{\text{exit}} + T_{\text{post}}(E \to \text{Victory})$ (proving unexploitability when $T_{\text{post}} = \infty$ or $T_{\text{exit}} + T_{\text{post}} \ge 17{,}826$).
- **Theorem R3 (`RLFT v1`, `v2`, and `v3`, plus proved contract books / `--joint` — `Proved` on `main`, byte-level parser contracts closed):**
  **RLFT v3** (`e98f6a5`, `PotV3Thm.antt`) is proved sound on `main` with rational slopes, two-slot `COMB_ADD`/`COMB_MAX`, periodic 21-frame `GridTrack` rounding, and freeze-aware `GF_FREEZE` rounding, alongside proved **book-of-contracts** and **`--joint`** multi-book rely-guarantee verification (`TypedJoint.antt`, `TypedPass.antt`, [semantics-lift.md](semantics-lift.md)), and proved **gates** between files of books (`TypedGate.antt`, `RingGate.antt`: by induction on the length of the run). In packed V1 form, CI proof-checked `liftcheck` (run `50776528171`) has accepted **`T = 168` frames on the `from-start` clock for any initial shift registers** (`R314`, `17,484.2 s`, `15,718,281` members; gap `17,658` frames to `17,826`; full milestone log in [optimality.md](optimality.md)); a [composed certificate](optimality.md#the-2251-frame-check) has since given **`T = 2251`**. Remaining work for play-phase certificates (`2251 → T*`): encode routine contracts and gameplay invariants for the proved `--joint` / RLFT v3 checker, composed at proved checkpoints, alongside relational memory-safety / boundary-exit bounds.

**Target 15 — Global Optimality of *Super Mario Bros.* (`Ultimate Goal`)**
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
| [smb-1-1-bound.gif](media/smb-1-1-bound.gif) | 6× pixel loupe on `X = 0x0028 → 0x0029`, subpixel accumulator, live BFS layer counts (`8 → 6,217`) | Exhaustive lower bound (`≥ 6f` for `+1 px`) colliding with the `>20k` frontier cap |
| [smb-1-1-physics.gif](media/smb-1-1-physics.gif) | Max-speed forward cone (`vx ≤ +40`), Sprite-0 scanline `31`, 21-frame bus dial, live `64×32` 2 KiB RAM heatmap | How physics invariants, hardware proofs (`ObsEq`, `NROM`, `DMA`), and RAM activity meet on every frame |
| [smb-8-4-axe.gif](media/smb-8-4-axe.gif) | Axe hitbox end condition ([optimality.md](optimality.md)), exact master-clock counter, 8-stage warp profile | Concrete upper-bound witness (`17,826 frames` / `6,370,407,156` master ticks) |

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
   - **Emerald** — variables appearing in the goal or invariant predicate (velocity, horizontal page/pixel/subpixel, frame-rule countdown, mode, and world).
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
   Pair the spinning interval-timer (`20 → 0`) phase wheel with a stage-by-stage bar chart comparing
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

![ratnes formal proof architecture and verification progress](media/proof-architecture.svg)

```mermaid
flowchart BT
    subgraph Silicon["Layer 1 · Chip Totality & Specs (crates/)"]
        T1["All 11 crates total (5,712 fns, 0 partial) ✓"]
        T2["APU 69/69 sem + 26 codec + 55/101 ObsEq ✓"]
        T3["Cart 49 board modules (607 mappers) + NROM Immut ✓"]
        T4["Movie .rnm/FM2 + Search SeenTable ✓"]
        T5["CPU 256/256 Ops, Pins, CPU7/8 & Lean 4 (51.2k/51.2k) ✓"]
        T6["PPU 93 Spec+Codec Fns + 20+ Thms ✓"]
    end

    subgraph Console["Layer 2 · Whole-Console & Exact Search (crates/nes, exact)"]
        C1["NES9 Devices, DMA 513/514, Ports, Bus, 70 Thms ✓"]
        C2["cycle_sem, exec_sem, ok_state, watch::frame ✓"]
        R["crates/exact Direct.Answer (NO CPU premise) ✓"]
    end

    subgraph Game["Layer 3 · Discharged R1, Verified R3 (v1–v3 + --joint Books, T=2251) & Potential"]
        G1["+1px W1-1 local bound (6f, CI binary, no CPU hyp) ✓"]
        G2["Theorem R1: R1Console & R1Boundary ✓\n(Discharged on main; all 65,536 shifts + checkpoints)"]
        G4["Theorem R3: liftcheck RLFT v1–v3 + --joint Books ✓\n(liftcheck 6e6385a5 accepted 2251f for all shifts\nany finish [2251, 3389], axe [2251, 17826])"]
        G3["Play-Phase Potential & Attacks (Measured)\nold potential refuted, in repair · 3.99B attack steps"]
        Certificate["Symbolic --joint / RLFT v3 play certificate\n(2251 → T*)"]
        U1["Upper Bound Witnesses\nany finish · Elián, 3,389f ✓\naxe: TAS #1715, 17,826f / 17,809 L-steps ✓"]
    end

    Star["T* · Provably Optimal Super Mario Bros."]

    T1 & T2 & T3 & T5 & T6 & C1 --> C2
    C2 & T4 --> R
    R --> G1
    T3 & C2 --> G2
    G3 --> Certificate
    G4 --> Certificate
    G2 & G4 & Certificate & U1 --> Star
```
