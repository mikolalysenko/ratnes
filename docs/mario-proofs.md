# Formal Statements About Super Mario Bros. & Proof Visualizations

This note connects the formally verified emulator (`crates/*/specs/`, `crates/*/proofs/`)
to the end goal stated in [properties.md](properties.md#where-this-is-going-and-the-gate-before-it)
and the certificate-based reduction plan in [optimality.md](optimality.md):
finding and proving the fastest possible completion of *Super Mario Bros.* (World, NROM, NTSC).

The published interval comes from [`liftcheck bracket`](semantics-r1.md#what-the-bracket-means).
It checks the lower certificate and replays the winning movie against
the same image, clock and ending condition. [`R1Console`](../crates/lift/proofs/R1Console.antt)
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
| `Victory(s)` | End condition of [optimality.md](optimality.md) | Bowser's axe hit in World 8-4 |

---

## 2. Formal Statements About *Super Mario Bros.*

### A. Already Proved on the Machine

**Theorem 1 — Well-Defined Execution (`Proved` across [all machine crates](../README.md#codebase--formal-proofs-by-crate))**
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
- All 63/63 non-codec PPU functions match their AnTT specification (`crates/ppu/specs/`, [semantics-ppu.md](semantics-ppu.md)), with 20 proved theorem groups: NTSC frames take exactly `89,342` dots (`89,341` on odd skip), VBlank sets strictly at `(241, 1)` once per frame, NMI rises/falls only through the documented hardware paths, and warm-up locks `$2000`.
- `crates/cpu` proves exact bus pins for all 256 opcodes, interrupt polling and vector hijacking, stalled-run grant equivalence, and core byte-range preservation (`crates/nes` lifts byte-range preservation across `cycle_spec` on NROM).

**Theorem 6 — End-to-End Console Reduction (`R1`) & Proved Checker (`R3`) (`Proved` on `main`: `crates/lift/proofs/{R1Console,CertCheckProofs}.antt`, [semantics-r1.md](semantics-r1.md), [semantics-lift.md](semantics-lift.md))**
- **Theorem R3 (Executable byte-level verifier):** `verify_certificate_claim(prg, bytes)` and `verify_certificate_bytes(prg, bytes)` tie the raw little-endian file bytes directly to the theorem's bound, flags, clock mode, PRG length, and strictly ascending goal addresses, proving:

$$\text{verify\_certificate\_bytes}(\text{prg}, \text{bytes}) \equiv \text{Ok}(T) \implies \text{GameBoundSafe}(\text{safe\_instr}, \text{prg}, \text{goals}(\text{bytes}), T, \text{wait}(\text{bytes}))$$

(plus `DmcSilentBound` when `require_dmc_silent = true`, and `safe_instr_progress` guaranteeing no safe state gets stuck). Zero-copy raw RAM tables, exact+wild worklist bucketing, masked indexed RAM writes, and straight-line stepping are all proved sound; all 26 Audit `#32` synthetic attacks + 4 round-2 attacks are pinned in `tests/test_liftcheck.py`.
- **Theorem R1 (`R1Console.lower`, `R1Console.exact`, `R1Choices.span`, `R1Interval.checked`/`tight`, discharged on `main`):** all chip facts (`Chips`) are discharged directly from the CPU (`CPU7/8`, `cpu_clock_eq_fn`), PPU (`20` theorem groups, board-generic), cartridge (`Cart::new`, NROM immutability), and console (`NES9`) contracts. `R1Console.lower` carries **no `Chips` premise**: any accepted certificate yields `BoundOnCalls` directly over arbitrary per-cycle controller inputs on the NTSC console (`Nes::cycle`), including mid-instruction frame-end checks, delayed strobes, DMA stalls, and `2^64` counter rollover. `R1Choices.span` covers every `Choice` (APU parity `get`, `alignment`, magic constants, DMC reload, open bus; CPU RAM still filled with `0`) and every `Picture` (both initial PPU status flags `vblank` and `overflow`, arbitrary CIRAM/nametable RAM, OAM, and palette bytes). `R1Interval.checked` and `R1Interval.tight` prove two-sided bounds on the same program and clock. *Scope:* NTSC NROM, CPU RAM `$00`, standard US NES controllers, and unproved host CLI wrapper.

---

### B. Established & Measured on *Super Mario Bros.* Today

**Statement 7 — Machine-Checked Full-Console Lower Bound (`≥ 168` Frames from Start for Any Shift Registers, Packed V1 Form) (`Proved` in `R1Console` + CI-checked `liftcheck`: [semantics-lift.md](semantics-lift.md), [semantics-r1.md](semantics-r1.md))**
Using the hosted job's **proof-checked** `liftcheck` of hosted run `50776528171` (tested tree `593b71c`, `main` commit `a3e7451`, SHA-256 `7c565ded0d38f26e1c3204476becd142cc5e3811eb55051384937d5dae430676`), **`liftcheck --jobs 2 --expect-shifts any` accepted `168` frames for every initial shift-register pair** (`R314`, `17,484.2 s`, `2,869,572 KiB` peak; controls with a corrupted `AllStates` member and a non-zero shift mask rejected; `1,532,138,368` B, `15,718,281` members; held privately, meta SHA-256 `b9ef7e3d5fb4947217cda3b4e9de6edf0af801f7670830e8e05f85fce5853351`, pages SHA-256 `86fe5ccaa2eb438e8614f2daedf2347e569d9c22449dccc9fe0842b50b81bb35`). Before that, the proof-checked `liftcheck` of hosted run `50731302032` (`main` commit `9f6159d`, SHA-256 `184bd9bd343ff958904aaf6ff6aa043fc7235c434e764dc1b6160eca1103a79f`) accepted `166` frames for empty shift registers on the `from-start` clock in packed V1 form with the same goal and flags (`--jobs 2`, `12,268.2 s`, `2,304,732 KiB` peak; control with one corrupted `AllStates` member rejected in `29.3 s`; run by the R1 owner as `R250`; `1,160,090,832` B, `11,968,521` members; held privately, meta SHA-256 `25f739376a8090c546554c92452134850155e8d979dee02b097be6674d65bc50`, pages SHA-256 `f04b66b20a9ada67f4766056244c354d51db0670ed67bbc3a190943a78786e82`). Upper bound stays `17,826` frames; gap: **`17,660` frames**; `166` was checked alone, not as a joint bracket. **Earlier `165`-frame milestone (history):** using the **proof-checked `liftcheck` binary** from `main` commit `afb05a0` (hosted run `50703506984`, SHA-256 `d4cacc53afb0d694e5ee645b4f42341802a47ad43c6337ca29daf746b0643bac`), **`liftcheck` accepted the joint bracket `[165, 17826]`** in one run (`R230`, run `50706982549`, `11,295.3 s`, `1,319,408 KiB`, same `liftcheck` SHA-256; `6,678,768` members, `663,326,120` bytes, held privately, meta SHA-256 `403c4bcb3ed65cc25fdbb4b0dc26a9947e9998d9340b01f83c0c30daa1af33cf`, pages SHA-256 `85090f4c30aa5be412c6d4eae6406289a99ab8d5054e87663bf1633573077aae`; gap `17,661` frames). Before that, **`liftcheck --jobs 2` accepted `164` frames** on the `from-start` clock in packed V1 form with the same goal and flags in **`3,383.1 s`** (`1,081,156 KiB` peak); a control certificate with one corrupted `AllStates` index was rejected in `10.0 s`. The R1 owner ran this check (`R220`). The owner's direct packed generator produced the certificate with **`3,542,883` members** (`367,452,588` bytes). It is derived from the game's ROM and **held privately** (meta SHA-256 `5f5ef81615269f4abff902bbf7c7da40b6b75d9bfa21426bf14ed098242eae23`, pages SHA-256 `3dc6f990d4f060c3b1e4d701dd38db910b8ed2f52588aade6c82d375a121b47e`). Upper bound stays `17,826` frames; gap: **`17,662` frames**; `164` was not checked as a joint bracket. **Earlier `163`-frame milestone (history):** the same binary **accepted `163` frames** on the `from-start` clock in packed V1 form with the same goal and flags in **`1,819.9 s`** (`1,003,460 KiB` peak); a control certificate with one corrupted `AllStates` index was rejected in `22.3 s`. The R1 owner's proof-checked `R212` build (hosted run `50700048943`, SHA-256 `019aecb50f4c9d5ddc8ea653bfc482c4421a2d00984cd206dcac3a1e53a12339`) accepted the same certificate in **`1,586.5 s`** (`1,003,600 KiB`; `R216`). The v3 generator produced it with **`1,785,804` members** (`8,604,779,176` bytes, SHA-256 `48e1339354cc6b0dcd11fa6a3ab5892b1b5a1a003208d1e57846785fbb783f35`; accepted by the reference v3 checker in `545.7 s`), and the owner froze that exact file into packed V1 (`383,954,512` bytes). The certificate is derived from the game's ROM and **held privately** (meta SHA-256 `2a3a868417d3553bc5a38056641c0e17d8fdd4a080d82dc1ced871f5e6d2872c`, pages SHA-256 `0f3b506917eb3e6dd556a2fcfab6087ec087728e2163f097a770a3f4f1d62de2`). Upper bound stays `17,826` frames; gap: **`17,663` frames**; no joint bracket run covers `163` yet. **Earlier `162`-frame milestone (history):** the proof-checked `liftcheck` from `main` commit `6679e89` (hosted run `50699248605`, SHA-256 `79c79ef47c39ce30b4c85096cb66d26c5ee359c9a1fd3e72adca7caa8a7f8916`), **`liftcheck --jobs 2` accepted `162` frames** on the `from-start` clock in packed V1 form with the same goal and flags in **`774.3 s`** (`765,616 KiB` peak); a control certificate with one corrupted `AllStates` index was rejected in `9.4 s`. The R1 owner's proof-checked `R199` build (hosted run `50695945496`) accepted the same certificate in **`720.6 s`** (`765,648 KiB`). The v3 generator produced it with **`866,714` members** (accepted by the reference v3 checker in `218.2 s`), and the owner froze it exactly into packed V1 (`190,600,496` bytes, every byte round-tripped). The certificate is derived from the game's ROM and **held privately** (meta SHA-256 `d342d69b183bc259ead8797e9b0956c4309c39abe7d3340e0d9c1b092e8116bc`, pages SHA-256 `90a06ad2d128e9f2471e81d151fe553ff86a06776b434df6b1a8ae3e8b706b34`). Upper bound stays `17,826` frames; gap: **`17,664` frames** (joint bracket `[162, 17826]` checked in one run by `R214` (owner's `R199` build, run `50695945496`, `1,517.4 s`, `547,488 KiB`)). **Earlier `160`-frame milestone (history):** `main` commit `5a24caf` (run `50697389757`, SHA-256 `752f602dd40554336dcefd993fb97c572551b13f0fc7e5df316b8bf958ac78a4`, `--jobs 2`) accepted `160` in `183.9 s` (`602,672 KiB`; control rejected `2.9 s`), and the owner's `R191` build (run `50693178374`, SHA-256 `d959fe11f33ba3c066f14715fdd14236ed81b9fe1681c87abc0c53dcb067428b`) accepted the same `58,060,912`-byte certificate (`239,625` members; reference v3 checker `83.8 s`; first `T160` attempt rejected by both checkers for exceeding the per-member work budget; held privately, meta SHA-256 `9ecea45c0a0e8df83db34c4be866409573e6fd7d842d789acfce71701a2f2975`, pages SHA-256 `cdc1a22810ca51f24d518cfffd249c9261ae477c0abc3e6499b4deff7e4a8a90`) in `187.3 s` (`602,832 KiB`); `R207` checked the joint bracket `[160, 17826]`. On the owner's `R191` build, the same packed V1 path checks the old `158` certificate in `169.1 s`, down from `741 s` (reported separately; not combined with other speedups). On checked `R189`, the packed bracket `[158, 17826]` (`R193`) still passes unchanged in `1,446.9 s`, `440,016 KiB` (both input decoders agree on all `17,867` controller pairs), and in `R198` checked `ratnes` matched the full 2 KiB RAM digest at all `60` probe points across `17` branch cases (`5,142` branch steps, `0` mismatches). Earlier `from-start` milestones: `152` frames (`225.059 s`, `738,192 KiB`, run `50640968824`), `155` frames (`577 s`, `782 MiB`, run `50652512381`, `6354c58d`), `157` frames (`17d11a6`, run `50661436034`: raw bracket `[157, 17826]` in `417.1 s`, `900,884 KiB`; packed `157` in `339.2 s`, `286,356 KiB`), and `158` frames (`17d11a6`, run `50661436034`, digest `f70cef1e…`: packed `56,548,192` B in `1,446.8 s`, `439,700 KiB`, reconstructing `917,268,116` B SHA-256 `7f79cd10…`; raw `[158, 17826]` bracket in `1,705.8 s`, `1,280,148 KiB`, witness `17,866` frames, Start `40`, last `17,865`, billed `17,826`, `532,056,102` CPU cycles, both decoders agreeing on all `17,867` pairs). **Indicative checking-cost measurements** for `157`/`158` from adjacent runs on a shared builder (proof-checked carry split mode R138b `6d93121` and in-place step R148 `6c6f1cf`; R155 / BG `fff024f` later extended in-place to jumps and known branches; `--jobs 2` except the serial raw bracket `O`; compare each improvement against its own plain baseline, **never multiply them together**, and note that **in-place adds no robust gain on top of carry folding** — full table in [semantics-lift.md](semantics-lift.md)): packed bracket R142 (`158`, R138b: `1,508.2 s`, `439,880 KiB`; `[158, 17826]`, `equal=false`, both decoders agree on `17,867` pairs); for `157` against plain paired R151 (`268.5 s`, `504,904 KiB`), in-place R153 took `189.1 s` (`504,908 KiB`, `−29.6%`), plain paired R155 (R155 / BG `fff024f`) took `144.1 s` (`504,780 KiB`, `−124.4 s`, `−46.3%`), folded R141 took `158.5 s` (`500,808 KiB`, `−41.0%`; `146,825` rows, `15,255` reachable carry rows removed by `2,340` parent rewrites), and folded+in-place R158 took `206.6 s` (`500,812 KiB`, `−23.1%`); for `158` against plain paired R149 (`1,016.8 s`, `808,980 KiB`), in-place R154 took `882.3 s` (`808,988 KiB`, `−13.2%`), folded R143 took `752.0 s` (`797,588 KiB`, `−26.0%`; `190,359` vs `258,107` entries, `48,372,456` vs `56,548,192` packed bytes), and folded R159 (R148) took `748.8 s` (`797,516 KiB`, `−26.4%`). By `verify_certificate_claim`, `R1Console.lower`, and `R1Choices.span`, the lower bound holds for every Reset-free NTSC run from power-on CPU RAM zero (across every `Choice` and `Picture`: both initial PPU status flags, arbitrary CIRAM, OAM, palette, APU parity, and the PPU's whole-dot lead of `0`–`2` dots (`R264`); standard US NES controllers) with **arbitrary 256-byte inputs on both controllers on every CPU cycle**. (On the `from-power-on` clock, the `26`-tick boot certificate also checks in `1.252 s` on the proof-checked binary.)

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

**Observations 10 — Executable Potential & `3.99 × 10⁹`-Step Attack Campaign (`Measured — NOT proved`: [lift-gap.md](lift-gap.md), [lift-attack.md](lift-attack.md))**
- **Exact lifted interpreter:** matches console RAM bit-for-bit across **1,030,359 steps** of 20 published runs.
- **Executable potential:** an executable potential worth **`16,398` L-steps** at the first Start press (`92.1%` of the `17,809`-step record; `16,167` without one optional assumption) survived **`1.0 × 10⁹`** transitions of **L** without falling by more than 1 per step, after adversarial testing broke 21 earlier candidate mechanisms (the earlier `16,945` estimate was withdrawn).
- **Adversarial attack campaign:** **`3,993,115,992` concrete L-steps** explored (`3.48 × 10⁹` R1 safety-checked): **0** faster completions and **0** R1 safety or control-flow violations; **6 concrete anomalies** were uncovered and independently confirmed on `ratnes-fast` (springboard `+4 px` scroll leak, W4-4 page-255 loopback underflow, W4-4 5-slot object-scan overflow, W1-2/4-1/4-2 display-buffer overflows up to 79 bytes, W4-2 vine `Left+Right` `+1,937 px` clamped teleport, and W1-2 wrong warps).
- **Withdrawn untrusted C checkers ([#32](https://github.com/mikolalysenko/ratnes/issues/32)):** two earlier C abstract-interpreter certificates (`156` and `173` steps on the Start clock) were **withdrawn** after independent audits found synthetic counterexamples accepted by both C checkers — reinforcing why only the formally verified Rattle checker (`crates/lift`) counts as proof.

---

### C. Target Theorems Needed to Reach a Full-Game Lower Bound

**Target 11 — State-Key Bisimulation (`Target` for optional search pruning)**

$$\forall\, s_1, s_2 : \text{Nes},\ \forall\, \vec{u} : \text{Input}^*,\quad s_1.\text{rom} \equiv s_2.\text{rom} \;\wedge\; \text{key}(s_1) \equiv \text{key}(s_2) \implies \text{key}(\text{run}(s_1, \vec{u})) \equiv \text{key}(\text{run}(s_2, \vec{u}))$$

A proof could justify skipping transitions on equal keys when the
observations of interest also agree. Statement 7 already follows from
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

**Target 14 — Scaling from `T = 168` to a Full-Game Certificate (`Proved` pipeline; `Target` play-phase certificate: [optimality.md](optimality.md), [semantics-r1.md](semantics-r1.md), [semantics-lift.md](semantics-lift.md))**
The reduction pipeline itself is now **proved and discharged on `main`**:

- **Theorem R1 (`R1Console.lower`, `R1Console.exact`, `R1Choices.span`, `R1Interval.checked`/`tight`, `R1Boundary` — `Proved` on `main`, zero `Chips` premise):**
  discharged from `crates/{cpu,ppu,cart,nes}` contracts; `R1Choices.span` covers both initial PPU status flags, arbitrary CIRAM/nametable RAM, OAM, palette, the APU's GET/PUT phase and the PPU's whole-dot lead (`CPU` RAM remains filled with `0`; `struct PowerOn` in `crates/nes/src/lib.rt` carries the GET/PUT phase and the dot lead as `get_first` and `dot_offset`, but not yet the PPU flags or memories). `R1Boundary` (`R233`) further separates ordinary progress pricing (`Within`) from first-exit pricing (`Distance`) to give unconditional `GameBoundSafe` + `DmcSilentBound` at $\min(T_{\text{safe}}, T_{\text{exit}})$ with no obligations past the exit — and conservative `KIND_ZERO` boundary cuts (`R232`) allow the certificate to stop at an unproved corruption boundary or combine it with a post-exit bound $T_{\text{exit}} + T_{\text{post}}(E \to \text{Victory})$ (proving unexploitability when $T_{\text{post}} = \infty$ or $T_{\text{exit}} + T_{\text{post}} \ge 17{,}826$).
- **Theorem R3 (`RLFT v1`, `v2`, and `v3`: `verify_certificate_claim`, `verify_certificate_v2_claim`, `verify_certificate_v3_claim` — `Proved` on `main`, byte-level parser contracts closed):**
  **RLFT v3** (`e98f6a5`, `PotV3Thm.antt`) is now proved sound on `main` with rational slopes, two-slot `COMB_ADD`/`COMB_MAX`, periodic 21-frame `GridTrack` rounding, and freeze-aware `GF_FREEZE` rounding, alongside fast in-place stepping (`R148`–`R229`) and a Lean 4 export of the CPU spec. In packed V1 form, CI proof-checked `liftcheck` (run `50731302032`) has already accepted **`T = 168` frames on the `from-start` clock for any initial shift registers** (`R314`, run `50776528171`, `17,484.2 s`, `15,718,281` members; gap `17,658` frames to `17,826`), and before that `T = 166` for empty shift registers (`R250`, `12,268.2 s`, `2,304,732 KiB`; `1,160,090,832` B, `11,968,521` members; held privately; gap `17,660` frames to `17,826`; earlier joint bracket `[165, 17826]` with `afb05a0`, run `50703506984`, `R230`, run `50706982549`, `11,295.3 s`, `1,319,408 KiB`; earlier `164`: `--jobs 2`, `3,383.1 s`, `1,081,156 KiB`; control rejected in `10.0 s`; `R220`; `367,452,588` B, `3,542,883` members; held privately; gap `17,662` frames to `17,826`; earlier `163`, joint `[162, 17826]` via `R214`, `[160, 17826]` via `R207`, `[158, 17826]` via `R193`). Remaining work for play-phase certificates (`166 → 16,398+ → T*`): generate a whole-game RLFT v3 certificate encoding the `1.0B`-tested potential plus relational memory-safety / boundary-exit bounds.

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
        T1["All 9 crates total (1,236 fns, 0 partial) ✓"]
        T2["APU 67/67 + Codec + 55/101 ObsEq ✓"]
        T3["Cart 22 board modules + Cart::new + NROM Immut ✓"]
        T4["Movie .rnm/FM2 + Search SeenTable ✓"]
        T5["CPU Ops, 256-op Pins, CPU7/8 ClockFn & Lean 4 Export ✓"]
        T6["PPU 90/90 Fns (71 Machine + 19 Codec) + 20+ Thms ✓"]
    end

    subgraph Console["Layer 2 · Whole-Console & Exact Search (crates/nes, exact)"]
        C1["NES9 Devices, DMA 513/514, Ports, Bus, 66 Thms ✓"]
        C2["cycle_sem, exec_sem, ok_state, watch::frame ✓"]
        R["crates/exact Direct.Answer (NO CPU premise) ✓"]
    end

    subgraph Game["Layer 3 · Discharged R1, Verified R3 (v1/v2/v3, T=168) & Potential"]
        G1["+1px W1-1 local bound (6f, CI binary, no CPU hyp) ✓"]
        G2["Theorem R1: R1Console & R1Boundary ✓\n(Discharged on main; min(safe, first exit)!)"]
        G4["Theorem R3: liftcheck RLFT v1/v2/v3 ✓\n(CI liftcheck 7c565ded ACCEPTED 168, any shifts; bound [168, 17826]; GridTrack + GF_FREEZE proved)"]
        G3["Play-Phase Potential & Attacks (Measured)\n16,398 potential · 3.99B attack steps"]
        Certificate["Full-game RLFT v3 play certificate\n(168 → 16,398+ → T*)"]
        U1["Upper Bound Witness\nTAS #1715: 17,826f / 17,809 L-steps ✓"]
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
