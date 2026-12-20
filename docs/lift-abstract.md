# Per-Step Abstract Interpreter and Certificates for L (`tools/lift/abs`)

`tools/lift/abs` is an untrusted C abstract interpreter, automated forget-set finder,
certificate generator, and standalone certificate checker for the lifted NES machine **L**
([docs/optimality.md](optimality.md), issue #25). It reads any NROM (mapper 0) iNES image
at run time and contains no game-specific addresses, tables, names, or physics rules. All
target-specific inputs, parameter files, address lists, and outputs live under the private
work folder (`~/.cache/ratnes/work/lift/abs/`); binaries build into `build/lift-abs/`.

Every certified bound reported below was checked by `lift_abs_check`; uncertified numbers
are labelled as measurements. `lift_abs_check` is **not** independent of the abstract
interpreter: it links `cert_check.o`, `rom.o`, and `step.o` (sharing `step.c`, `rom.c`,
`domain.h`, `decode.h`, `state.h`, and `cert.h` with the generator), while sharing none of
the search, joining, widening, or Bellman-Ford code (`cert_gen.c`, `part_cert.c`,
`region.c`, `main.c`).

## Soundness review and remediation (2026-12-20)

An independent read-only review of `step.c` and `cert_check.c`
([#32](https://github.com/mikolalysenko/ratnes/issues/32)) built thirteen synthetic NROM
programs on which the previous version of `lift_abs_check` printed `CERT_OK` for false
statements, invalidating the earlier 156-step certificate. Every argued finding was checked
against the proved specification of **L** in `crates/lift/specs/Machine.antt`,
`crates/lift/specs/Safety.antt`, and `crates/cpu/specs/Cycles.antt`; **all eight findings
were confirmed and fixed** in `step.c`, `cert.h`, `cert_check.c`, `cert_gen.c`, and
`part_cert.c`:

1. **Relation-aware `seen` pruning:** `ctx_check_or_add_seen` clears provenance whenever a
   state is recorded so the recorded entry explores the full unrefined `AbsState`; forward
   edges carrying non-empty provenance check subsumption without inserting themselves.
2. **Unknown stack pointer pulls (`stack_pull`):** enumerates the pre-increment `S` once
   before updating `S`, reading every address `(S_i + 1) & 0xFF` (all 16 `ab_enumerate`/
   `ab_count` sites in `step.c` audited).
3. **Per-instruction `Pads` and multi-strobe Start (`Machine.antt` `EvInstr` / `frames_after_start`):**
   replaced the three-cube Start cover with a sound two-cube cover (`(no-Start, no-Start)`
   at cost 0 staying in phase 0; `(Top, Top)` at cost 1 landing in phase 0 or phase 1).
4. **Memory read-modify-write dummy write (`Cycles.antt` `access_tail`):** emits both
   writes in hardware order (`Read`, dummy `Write old_val`, `Write new_val`) on all
   addresses including I/O registers.
5. **Frame model (`Machine.antt` `last_enables_nmi` / `MIN_TICK_GAP = 20,000`):**
   (a) `abs_run_reset` emits every uninhibited premature-NMI boundary after reset enables
   NMI in addition to the idle loop, and `abs_step_nmi` handles bounded post-`RTI` resume
   until the idle loop; (b) pre-disable CPU cycles (including 514 cycles for `$4014` OAM
   DMA) are bounded against `MIN_TICK_GAP = 20,000` with `seen` pruning disabled before
   `$2000.7 = 0`.
6. **I/O matching `MemAgrees` and `Cycles.antt`:** removed the CHR-ROM `$2007` read model
   from execution so all reads of `$2000..$3FFF` return `Top` (an unconstrained oracle byte
   `< 256`); added NMOS 6502 indexed dummy reads (`abs,X`, `abs,Y`, `(ind),Y`); widened
   both controller shift registers on `read_limit` overflow; and rejected any non-definite
   write whose target set includes `$2000` as unsafe (`SC_WEAK_WRITE_2000`).
7. **Power-on goal before the first write (`Machine.antt` `GameBound` `run_nil`):**
   `abs_run_reset` checks the goal on the power-on state before executing the reset routine.
8. **Self-describing verdict line:** `lift_abs_check` requires explicit `--clock`,
   `--ram-fill`, and `--goal`/`--goal-file` arguments, rejects any header mismatch, and
   prints the canonical 32 KiB PRG SHA-1, clock mode, RAM fill byte, and goal on `CERT_OK`.

### Verdict and audit counts on the earlier 156-step certificate

Re-checking the earlier 221,639-member certificate (221,638 non-Top members plus `Top`)
with the repaired `lift_abs_check` **rejects** it immediately at Condition 1 because the
post-reset premature-NMI boundary exit is not covered by any member of the old certificate
(every member in the old certificate sits at the idle loop). **Smallest bound at which the
old certificate still accepts: none** (rejected even at bound 0).

Auditing all 221,638 non-Top members (305,027 checked steps across two complete shards,
847.4 s total on 4 threads) measures which repaired mechanisms the game actually exercises
and how many members fail:

- **Member-level verdict:** `0` unsafe members, `0` goal violations, `104` give-up members,
  `5,920` uncovered members (driven by `$2007` now returning `Top` on the opening-screen
  buffer load, widening bytes that the old certificate stored concretely).
- **Repaired-mechanism counts over all 221,638 non-Top members (305,027 steps):**

| Mechanism | Count on old certificate |
|---|---:|
| Reset post-enable exits / uncovered | 2 exits / 1 uncovered (6 polling-path encounters) |
| Paths pruned while carrying a relation | 7,419,547 |
| Paths recorded into `seen` with relations cleared | 3,567,081 |
| Stack pulls with an unknown stack pointer | 0 |
| Steps before Start with >1 controller strobe (after Start) | 0 (0) |
| Memory RMWs landing on an I/O register | 0 |
| Indexed dummy reads landing on an I/O register | 124 |
| Non-definite (weak) writes targeting `$2000` | 0 |
| `$2007` reads answered from the image in the old model (total `$2007` reads) | 317,520 (317,520) |
| Max instructions / upper-bound CPU cycles in NMI before `$2000.7 = 0` | 5 instrs / 16 cycles (limit: 20,000) |

## Summary in brief

What the repaired abstract interpreter has checked and measured so far, in words; every
address and per-game breakdown is kept in the private work folder.

- **Previous 156-step certificate: withdrawn and rejected.** Rejected by the repaired
  `lift_abs_check` at Condition 1 (missing premature-NMI reset exit), plus 104 give-up
  members and 5,920 uncovered members under pure **L** (`$2007 = Top`), with 0 unsafe
  members.
- **Repaired theorem-clock bound under pure L: 161 steps.** Regenerating with the repaired
  pure-**L** step (`$2007 = Top`, premature-NMI reset boundary covered, sound two-cube
  Start clock, reduced-product intervals, and intra-step worklist joining) yields a
  **182,569-member** `RATABS02` certificate (83,148 Phase 0 + 99,420 Phase 1 + Top)
  checked by `lift_abs_check` in **114.6 s** (265,716 checked steps, 548,046 checked exits,
  0 unsafes, 0 give-ups), certifying **161 steps** from the first Start press on either
  controller to the endgame condition.
- **Repaired power-on opening-screen bound under pure L: 27 steps.** With `$2007 = Top`,
  premature-NMI reset coverage, and call-stack-aware back-edge widening, `lift_abs_check`
  accepts an 84-member `RATABS02` certificate (0.038 s, 83 checked steps, 139 exits, 0
  unsafes, 0 give-ups) certifying 27 steps from power-on to leaving the opening mode under
  all two-controller input sequences, matching [docs/lift-gap.md](lift-gap.md) with zero
  gap.
- **What any bound from this C tool is conditional on.** Bounds from `tools/lift/abs` are
  conditional on (1) Theorem R1 ([docs/optimality.md](optimality.md) §1), that the
  executable NTSC console projects to **L** (not yet discharged for `crates/nes`), and (2)
  the soundness of the untrusted C abstract step `step.c` shared by generator and checker
  (extensively tested against `tools/lift/exact`, concrete pad sweeps, and synthetic
  programs, not proved in Rattle). Proved bounds on **L** are to come from `crates/lift`.
- **Why layer-by-layer search stops two steps into play.** With a step counter attached to
  every post-Start member, states never merge across time, and active player control
  multiplies members roughly 8× to 14× per step. Profiling active gameplay shows two
  causes: (1) 86.3% of intra-step forks on active play frames come from a single range
  comparison against a six-entry table where the known-bits hull of zero-through-five leaks
  two out-of-bounds indices (six and seven), spawning a phantom branch inside a six-step
  loop; and (2) 92.5% of frontier members share the exact same 28-byte partition key and
  differ only in timers, sub-pixel motion accumulators, and facing/input latches.
- **Both real RAM-corrupting overflows are sound to cover.** Replaying all three concrete
  overflow witnesses from [docs/lift-attack.md](lift-attack.md) with all bits known matches
  `tools/lift/exact` bit-for-bit with zero give-ups and zero unsafe steps. Under all 16
  controller bits unknown, keeping the overflowing buffer's index byte in the partition key
  yields sound abstract members that carry the corrupted bytes (and can even join damaged
  target bytes with zero); widening the index byte itself fails safe as a give-up rather
  than an unsafe step.

---

## 1. The Abstract Machine and Domain

### State representation (`state.h`, `domain.h`)

An `AbsState` (fixed 8,224 bytes, explicit zeroed padding, `_Static_assert` verified)
represents a set of states of **L** at a step boundary (in the idle loop, or at an
uninhibited premature-NMI boundary during power-on reset):

- **Reduced-product known-bits + unsigned interval domain (`Ab`):** every byte of the
  2 KiB internal RAM (`$0000..$07FF`, stored in 64-bit-aligned Structure-of-Arrays planes
  for fast bitwise subset, join, and mask operations), every CPU register (`A, X, Y, S, P`),
  and both controller shift registers is a canonical 4-byte tuple `(val, mask, lo, hi)`
  representing `{ c ∈ [lo, hi] : (c & mask) == val }` with mutual reduction between
  known bits and interval bounds (`(val & ~mask) == 0`, `(lo & mask) == val`,
  `(hi & mask) == val`, and every bit strictly above `msb(lo ^ hi)` set in `mask`).
- **Flags (`P`):** stored directly as an `Ab` with bit 5 fixed 1 and bit 4 fixed 0; each of
  `N, V, D, I, Z, C` is independently 0, 1, or unknown (`{0, 1}`).
- **Controller strobe:** 2-bit set `{0}`, `{1}`, or `{0, 1}`.
- **Program counter (`pc`) and universal set (`is_top`):** concrete 16-bit `pc` for non-Top
  states; `is_top == 1` represents **Top** (the universal set of all states of **L**).

### Abstract step (`step.c`)

One abstract step runs the NMI handler from a step-boundary `AbsState` under abstract
two-controller inputs `(pad0, pad1)` matching the formal specification of **L** in
`crates/lift/specs/Machine.antt`, `crates/lift/specs/Safety.antt`, and
`crates/cpu/specs/Cycles.antt`:

- **Transfer functions:** sound transfer functions over `Ab` for all 151 official 2A03
  opcodes (binary-mode arithmetic with carry propagation, overflow flag `V`, unsigned
  compares, shifts/rotates, bitwise ops, NMOS 6502 indirect-jump page wrap, zero-page wrap,
  and unknown-`S` stack pushes/pulls enumerating all addresses implied by the pre-increment
  or pre-decrement `S`).
- **Transient flag provenance and branch refinement:** tracks simple register-to-RAM
  correspondences and exact 256-bit value-sets inside a step so conditional branches refine
  both registers and backing RAM bytes on taken and untaken paths (exact interval range
  refinement on carry branches, single-bit refinement on masked zero tests and shifts).
  Every entry recorded into the `seen` table clears provenance before continuing so that
  a recorded state always explores the full unrefined `AbsState`; forward edges carrying
  non-empty provenance check subsumption against already-recorded unrefined entries without
  inserting themselves. Intra-step worklist joins clear flag/RAM provenance while taking
  the union of valid exact value-sets.
- **Abstract memory and I/O (matching `Machine.antt` `MemAgrees` and `Cycles.antt`):**
  - Reads through partly unknown addresses join up to `read_limit` concrete addresses
    (default 64); above the limit the read returns Top and conservatively widens both
    controller shift registers to Top.
  - Writes through partly unknown addresses weak-update up to `write_limit` concrete
    addresses (default 32), giving up above the limit. Any non-definite write whose target
    set includes `$2000` (or mirrors) is rejected as unsafe (`SC_WEAK_WRITE_2000`).
  - Indexed modes (`abs,X`, `abs,Y`, `(ind),Y`) execute the NMOS 6502 dummy read at the
    unfixed address `(base & $FF00) | ((base + idx) & $FF)` on all stores, all RMWs, and
    page-crossing reads before the effective access.
  - Memory read-modify-write instructions execute both writes in hardware order (`Read`,
    dummy `Write old_val`, `Write new_val`) on all addresses including I/O registers.
  - Controller ports (`$4016`/`$4017`) shift out abstract `(pad0, pad1)` bits (bit 0
    shifted, bits 1–4 known 0, bits 5–7 unknown open bus).
  - All reads of `$2000..$3FFF` (including `$2002` and `$2007`) and non-RAM/non-ROM/non-port
    addresses return Top (unconstrained oracle byte `< 256`), matching `MemAgrees` in
    `Machine.antt`. No CHR-ROM read model is used in execution (optional read-only shadow
    tracking exists only under `--audit` to count reads that would have been answered from
    the image).
- **Frame model, premature NMI boundaries, and loop termination:**
  - During power-on reset (`abs_run_reset`), every instruction boundary where NMI is enabled
    and not inhibited by the one-instruction `last_enables_nmi` delay before the idle loop
    is emitted as a reset exit (in addition to the idle loop), and the power-on state is
    checked against the goal before the first instruction executes.
  - Inside `abs_step_nmi`, instructions executed before `$2000.7 = 0` are counted with an
    upper bound on CPU cycles (including 514 cycles for `$4014` OAM DMA); `seen` pruning is
    disabled before NMI is disabled, and any path reaching `MIN_TICK_GAP = 20,000` cycles
    before disabling NMI is rejected as unsafe (`SC_PRE_DISABLE_CYCLE_LIMIT`).
  - When `RTI` returns to a non-idle PC (an NMI taken at a premature boundary during
    reset), the step resumes post-`RTI` execution until the idle loop (bounded at 64
    post-`RTI` instructions, rejecting `$2000` writes or nested `RTI`), emitting any
    intermediate boundary where a new `StepTick` is possible under `Machine.antt`
    (omitting intermediate non-idle emissions only when `$2002` was definitely read, no
    loop cycle was pruned/widened in the step, and total upper-bound CPU cycles since
    NMI entry remain strictly below `MIN_TICK_GAP = 20,000`).
  - Branches on unknown flags fork; indirect jumps and unknown returns fork up to
    `jump_limit` (default 32), else give up. A hash-bucketed `seen` table prunes subsumed
    states after NMI is disabled, and repeating loop back-edges with matching call-stack
    return addresses widen strictly growing non-singleton intervals after 12 visits so
    unbounded loops over unknown oracle bytes converge soundly. Exit states are deduplicated
    by subsumption and lossless one-byte cube merging.

### Separate accounting: R1 safety violations vs. precision give-ups

Following [docs/optimality.md](optimality.md) §1–§2 and `crates/lift/specs/Safety.antt`,
**unsafe states** and **give-ups** are tracked and reported separately:

- **Unsafe states (`UnsafeReason`)** — violate Theorem R1's safety check, DMC exclusion, or
  §2's frame-counting side conditions; any certificate hitting one is rejected:
  1. `pc_out_of_rom`: PC outside `$8000..$FFFD` or instruction bytes wrapping past `$FFFF`.
  2. `i_flag_clear`: CPU `I` flag is 0 or unknown at any instruction boundary or `RTI`.
  3. `unofficial_opcode`: opcode outside the 151 official 2A03 opcodes.
  4. `brk`: `BRK` (`$00`) instruction.
  5. `double_write_4016`: read-modify-write instruction whose target set includes `$4016`.
  6. `dmc_enable_4015`: write or read-modify-write targeting `$4015` whose value can have
     bit 4 (`$10`, DMC sample channel enable) set.
  7. `side_condition`: pre-disable cycles reaching `MIN_TICK_GAP = 20,000` before
     `$2000.7 = 0`, `$2002` not read between disabling and enabling NMI, NMI enabled with
     unknown `$2000` bit 7, any non-definite write that may target `$2000`, any instruction
     other than `RTI` executing after re-enabling NMI, post-`RTI` resume exceeding its
     instruction cap or touching `$2000`, or `RTI` returning with wrong stack pointer.
- **Give-ups (`GiveUpReason`)** — abstract precision or resource cap exhausted; successor
  soundly becomes `{ Top }`:
  `input_top`, `write_limit`, `jump_limit`, `unknown_sp`, `path_limit`, `step_limit`,
  `total_instr_limit` (default 2,000,000 instructions across all paths in one step).

---

## 2. Soundness Verification (Bounded)

1. **Single-instruction transfer functions (`test-ops`, 0.4 s):** all 6,561 (`3^8`) abstract
   byte values verified exact and canonical for unary increment, decrement, shift, and
   rotate ops across all 3 carry-in values; 200,000 random abstract pairs for binary logic,
   arithmetic, and compare ops (**196,546** checked exhaustively over every pair plus
   **3,454** checked on 256 sampled pairs each, zero skipped); 100,000 random triples for
   exact interval range refinement; **602,500** randomized checks across all 151 official
   2A03 opcodes (**131,400** with unknown stack pointer `S`), **88** exhaustive unknown-`S`
   stack-opcode checks (`PHA`/`PHP`/`PLA`/`PLP` including carry-widening and wraparound
   sets), and dedicated I/O checks (`$2000..$3FFF` reads returning Top, `$4016/$4017`
   strobe/shift, indexed dummy reads on `$4016`, RMW dummy writes on `$2000`/`$4016`, and
   weak writes to `$2000,X`) (`TEST_OPS_OK`).
2. **Whole-run sound replay against `tools/lift/exact` (`replay-exact --allow-unk`, 4.8 s):**
   all 17,845 steps (186,782,640 abstract instructions) of the reference published run
   replayed under the pure-**L** `$2007 = Top` model with **zero give-ups, zero unsafe
   steps, and 100% sound containment** of `tools/lift/exact` on all 2,048 RAM bytes, PC,
   stack pointer, shift registers, and flags (peaking at 314 unknown RAM bytes when the
   display buffer is loaded via `$2007`, then dropping back as the buffer is cleared).
3. **Differential concrete-pad vs. unknown-pad check (`diff-pad`):** on 4,000 states
   sampled evenly across the published run × 16 concrete two-controller inputs each
   (**64,000** transitions, 6.9 s on 4 threads) and on 2,000 members sampled evenly from
   the repaired 161-step certificate × 16 concrete `(s ∈ γ(M), pad0, pad1)` samples each
   (**32,000** transitions, 5.9 s on 4 threads, using the certificate's exact `intra_join`
   configuration), every concrete exit and unsafe flag was covered by the `(Top, Top)`
   abstract step with **0 failures** and **0 unsafe steps** (96,000 private checks total).
   The same differential check runs across all 256 Controller-1 pad values on five
   synthetic branching pad-reading programs in the unit suite.
4. **Bounded 5-minute randomized property test against `tools/lift/exact` (`prop-test`):**
   39,618,976 concrete transitions tested in Round 2 (0 failures) and 15,000 synthetic
   cases run on every `test_lift_abs.py` invocation.
5. **Automated unit suite (`tests/test_lift_abs.py`, ~9.5 s including optional private
   tests, ~8.2 s without):** builds via `harness.need_c()` into a temporary directory and
   verifies `test-ops`, the 15,000-case synthetic property test, all 11 R1/`$4015`/side-condition
   safety rejections, counting-ROM and Start-clock certificate generation and tamper
   rejection (including wait-before-Start invariance, Controller-2-only Start and its
   tamper rejection, automatic key refinement, and scoped region closure with widening),
   every adversarial repro program from the soundness review (Findings 1–8), the 256-pad
   differential sweep on synthetic branching programs, and direct `lift_abs_check`
   rejection of unsafe steps, give-ups, mid-step goal, mid-reset goal, reset failure,
   post-reset subset mismatch, and every header/canonicality check. Optional private-image
   replay and differential tests read arguments from external files and skip when absent.

---

## 3. Branching Factor, Automated Forget Set, and Structural Obstacles

> **Measurements, not proofs.** The sweeps and automated forget-set discovery below measure
> behavior along recorded runs; only checker-verified certificates are proofs over all
> inputs.

### 3.1 Single-step branching factor with all 16 controller bits unknown

Across 38 step boundaries sampled over the full reference run (opening boot, loading
screens, interactive opening screen, active play, transitions, sub-areas, water segments,
and endgame rooms), setting all RAM exact and all 16 controller bits unknown produced zero
give-ups and zero unsafe steps on all 38 samples (8.4 s on 4 threads):

| Phase of play | Concrete 65,536-input outcomes (full RAM) | Concrete 65,536-input outcomes (projected) | Abstract exits (raw) | Abstract exits (with global forget set) |
|---|---:|---:|---:|---:|
| Loading and transition frames | 1 to 65,536 | 1 to 16 | **1** | **1** |
| Interactive opening screen | 65,536 | 22 | **3** | **3** |
| Non-interactive animations and tallies | 65,536 | 16 | **2** | **2** |
| Active play frames | 65,536 | 104 to 200 | 5 to 193 | **5 to 13** (median **7**) |

Dead controller bits remain unknown inside a single abstract exit without forking, giving
up to a 27.6× reduction from raw abstract exits to projected exits on frames where button
presses trigger audio or sprite-buffer differences.

### 3.2 Automated forget-set discovery

`forget-find` seeds from bytes never read before written across the full run (786 bytes),
grows byte-by-byte and then bit-by-bit, and repairs via binary search against both chained
steps and all-16-bit-free sampled boundaries:

| Forget set | Fully forgotten RAM bytes | Partially forgotten RAM bytes | Fully kept RAM bytes | Forgotten RAM bits (/ 16,384) | Verified on all 17,845 chained steps? | Verified on sampled free-pad steps? |
|---|---:|---:|---:|---:|---|---|
| Never-read-before-write seed | 786 | 0 | 1,262 | 6,288 (38.4%) | Yes (0 give-ups, 0 unsafes) | Yes (34/34) |
| Global chained forget set | **810** | **13** | **1,225** | **6,521 (39.8%)** | **Yes — 17,845/17,845** (1 exit/step) | **Yes — 38/38** (max 13 exits) |
| Sampled-boundary maximal set | **1,449** | **192** | **407** | **12,354 (75.4%)** | No (fails on unvisited tile/VRAM steps) | **Yes — 34/34** (max <= 128 exits) |

In words: the global forget set drops scratch zero-page slots, the unused portion of the
stack page, 252 of 256 bytes of the sprite buffer, inactive object/tilemap slots, raw
controller buffers, and dead bits in 13 partially kept bytes (including automatically
keeping only the two menu/pause bits of each controller's latched input byte). Bytes that
could *not* be globally forgotten include the seven-byte shift-register RNG (forgetting it
forks enemy decisions), active audio-engine timers (which feed into level-end timing and
fork audio loops), active sprite-offset tables (indexed writes hit `write_limit`), display
buffer offsets and active tilemap cells, and jump-table dispatch selectors (forgetting a
pointer byte caused an out-of-ROM unsafe jump during discovery).

### 3.3 Behavior at the three structural obstacles ([docs/lift-invariant.md](lift-invariant.md))

Probing the three unguarded mutating operations identified by whole-program value-set
analysis (the overflowing display buffer, the unguarded staircase counter, and the
unguarded vine counter) shows a sharp contrast with whole-program analysis:

- When the index/counter bytes remain concrete at step boundaries, the per-step abstract
  machine steps through every real-hardware occurrence (including the real display-buffer
  overflows present in the reference run) with 1 exit, zero give-ups, and zero unsafe steps.
- The instant any of those four index/counter bytes is widened (even a single unknown bit on
  the staircase counter), the per-step machine fails safe as a **`write_limit` give-up** at
  the unguarded indexed store before corruption can cascade into an unsafe jump (`unsafe =
  0` on all three obstacles).

---

## 4. Certificates, Partitioned Search, and What Blocks Further Progress

### 4.1 Exact opening-screen bound (power-on clock: 27 steps)

Proving a lower bound from power-on (RAM all `$00`) to leaving the opening mode under all
16-bit two-controller input sequences (`--clock all`, cost 1 per step) on the repaired
pure-**L** step (`$2007 = Top`, premature-NMI reset exit covered, back-edge widening)
produced an **84-member** `RATABS02` certificate (generated in 0.097 s, checked by
`lift_abs_check` in **0.038 s**, 83 checked steps, 139 exits, 0 give-ups, 0 unsafes)
certifying **27 steps** — matching [docs/lift-gap.md](lift-gap.md) with zero gap. Naively
joining whole layers failed at step 26 because mixing distinct program modes triggers an
immediate give-up.

### 4.2 Theorem-clock certificates via partitioned search (`B = 161` repaired vs. `156` withdrawn)

`part-cert` replaces whole-layer joining with key-partitioned joining (partitioning by PC,
selected RAM bytes with per-byte bitmasks, and the started phase bit) and automatic
binary-search + bit-minimized key refinement (`AUTO_KEY`) whenever a joined member hits a
give-up or unsafe step.

Starting from the 28-byte Phase-0 partition key (27 full bytes plus 1 single-bit frame-counter
byte) plus 1 single-bit Phase-1 key byte (`29` bytes in Phase 1), with reduced-product
intervals and intra-step worklist joining (`intra_join = 1`, stored in the `RATABS02`
header and replayed by `lift_abs_check`):

- **Phase 0 (not yet started, no-Start inputs, cost 0)** closed completely over power-on
  boot (including the premature-NMI reset exit, which returns to the idle loop in one step
  under `MIN_TICK_GAP = 20,000`), the interactive opening screen, the entire demonstration
  loop, and its return to the opening screen in **83,148 members** (130.2 s, 0 give-ups,
  0 unsafes).
- **Phase 1 (started, all inputs free, cost 1)** closed pre-Start-key self-loops in 83,049
  members (total Phase-0 + pre-Start checkpoint 382.5 s), collapsed the post-Start
  transition layer (6,125 members) through RAM initialization to a steady **42 members per
  layer** across 145 deterministic loading steps (`max_br = 1`), and pushed **seven steps
  into active play** (layers 154–160, 12.2 s from the Phase-0 checkpoint; hitting 28
  `write_limit` give-ups at layer 161) using a post-step forget mask on 274 dead
  sprite/scratch/stack bytes (applied only by the generator; `lift_abs_check` always steps
  with `keep = NULL`).

Theorem-clock certificates (`lift_abs_check`, 4 threads; note `lift_abs_check` shares
`step.c` with the generator and shares none of the search/joining code):

| Certificate | Status under repaired `lift_abs_check` | Bound `B` | Members (Phase 0 / Phase 1 / Top) | Checked steps | Checked exits | Unsafes | Give-ups | Check time |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Earlier `RATABS01` (withdrawn) | **REJECTED** (Cond. 1 + 104 gu + 5,920 uncov.) | ~~156~~ | 221,639 (83,389 / 138,249 / 1) | 305,027 (audit) | — | 0 | 104 | 847.4 s (audit) |
| **Repaired `RATABS02` (pure L)** | **`CERT_OK`** | **161** | **182,569** (83,148 / 99,420 / 1) | **265,716** | **548,046** | **0** | **0** | **114.6 s** |

### 4.3 Growth curve entering play and what blocks further layers

- Loading layers (steps 7–151 after Start): constant 42 members/layer (`max_br = 1`).
- Transition to play (steps 152–153): 46 and 52 members (`max_br = 3`, pause and control
  split).
- First controllable step (step 154): 52 → **144** members (`max_br = 23`, 2.9 s).
- Second controllable step (step 155): 144 → **2,034** members (`max_br = 57`, 76.6 s,
  **14.1×** growth; forms the frontier of the `B = 156` certificate).
- Third controllable step probe (step 156): 348 → **2,880** members (`max_br = 39`,
  151.1 s, 12 `total_instr_limit` give-ups).

Two bottlenecks stop layered known-bits search at step 156:
1. **Six-entry range-check interval leak (86.3% of forks on failing active-play states):**
   3,750 of 4,347 forks come from a single carry branch reading unknown RNG bytes masked to
   four bits and compared against six. The known-bits hull of zero-through-five is
   zero-through-seven, leaking two out-of-bounds table indices into adjacent non-zero RAM
   and spawning a phantom branch inside a six-iteration loop (20–48M instructions per
   step). An unsigned interval domain eliminates both leaked indices immediately.
2. **Same-key timer and sub-pixel proliferation (92.5% of frontier states):** at depth 157,
   2,664 of 2,880 members share an identical 28-byte partition key with another member
   (170 groups of size > 1, largest group 187 members), differing only in animation/skid
   timers (up to 61% of pairs), horizontal/vertical sub-pixel accumulators and force bytes
   (up to 58%), and facing/direction/input latches (up to 53%). Without a fixpoint that
   merges across time and widens timers/sub-pixels to intervals or unknown, layered BFS
   cannot cover a level.

### 4.4 Unbounded-time frontier growth from concrete active-play checkpoints (`bfs-abs`)

Earlier abstract BFS measurements from two active-play checkpoints confirmed the same
pattern: applying the global forget set shrinks the frontier by 72× vs. exact search with
dead button bits dropped (757 vs. 54,748 at depth 5) and >20,000× vs. exact all-RAM BFS,
yet the frontier still multiplies 2.0×–4.5× per step from genuine horizontal/vertical
control choices, pause toggles, and sprite/tile calculations.

### 4.5 Scoped active-play region closure on the repaired step (`close-region`)

`close-region` replaces breadth-first layers with a timeless fixpoint (`h = 0`) over
partition-keyed members, widening non-key bytes to intervals after `k` joins and to `Top`
after `k2` joins while peeling off named level-exit predicates (mode change, task change,
area change, contact defeat, pit defeat, sub-area entry, stage-end contact, and stage
completion).

Running the first playable stage through `close-region` on the repaired pure-**L** step
(starting at the first controllable step, both controllers free) produced three findings:

1. **Zero unsafe states across all widened active-play probes.** Across all ten full-stage
   and sub-region probes (spanning >50,000 widened active-play members, all eight exit
   predicates, and up to 1,185 non-constant RAM bytes out of 2,048), the repaired step
   recorded **`unsafe = 0` everywhere** — no state of active play was flagged unsafe.
2. **Effect of the soundness repairs vs. the earlier step.** On the identical 18-byte
   partition key with default `write_limit = 64`, passes 1–4 match identically
   (`1 → 6 → 9 → 9 → 9` members, 0.01 s), while pass 5 now stops earlier at a tilemap
   weak-write give-up (`write_limit`, 128 target addresses) rather than continuing to
   pass 6 (238 members before a stack-return `jump_limit`), because clearing provenance on
   `seen` insertion (Finding 1) and `$2007 = Top` (Finding 6a) retain the wider write
   branch instead of pruning it.
3. **Ranked barriers preventing finite closure (and memory footprint of the overflows):**
   - *Tilemap and sprite-buffer weak-write width (`write_limit` = 64):* widening player
     coordinates widens indirect stores across the 416-byte tilemap and 256-byte sprite
     buffers (`128..512` addresses, pure RAM). Raising `write_limit` to 512 clears pass 5
     completely (`51` members, 12 exits, `gu = 0, un = 0`).
   - *Level-data stream offset widening (`jump_limit`, 64 targets):* widening the object
     stream offset lets the object loader read past the current stage's table and feed 64
     masked values into a 6-entry object jump table. Adding the stream offsets, page
     counters, and object-type slots (29-byte key) clears this barrier completely (pass 6
     reaches **1,781 members** and **2,530 exits**, `un = 0`).
   - *Audio score-pointer widening (`step_limit`, 100,000 instructions):* widening the six
     zero-page audio score pointers lets a music-fetch loop spin repeatedly. Adding those
     six pointer bytes (35-byte key) clears this barrier completely (pass 6 reaches
     **4,488 members** and **4,952 exits**, with 75 of 76 pass-6 members succeeding and
     `1,184` of `2,048` RAM bytes non-constant: `431` Top, `753` bounded intervals, `864`
     constant; `un = 0`).
   - *Non-exact key-byte leakage into the shared unknown bucket and both structural
     overflows:* whenever a carry or merge turns a key or exit byte non-exact (for example
     a page counter becoming `{0, 1}`), it fails definite exit matching, lands in the
     shared unknown bucket, and widens to `[00..FF]`. Once widened, (a) the tilemap
     pointer's high byte loses its 2-value invariant and hits `write_limit` (`6,864`
     combinations on the 76th pass-6 member), (b) the display-buffer offset widens across
     its overflow range (up to 192 bytes of adjacent RAM past the buffer, never touching
     the stack page or `$2000`), and (c) with `write_limit = 1024`, widened object-slot
     indices at the stack-page score-popup stores weakly write across all 256 bytes of
     `$0100..$01FF` (versus 24 bytes when bounded to the 6 slots), clobbering the live
     return address and failing safe as `jump_limit` (`65,536` targets) at `RTS`.
   - *Multiplicative key growth when keeping coordinates/timers concrete:* letting
     `AUTO_KEY` add position, speed, sub-pixel, and timer bytes (35–37 bytes) multiplies
     members 3×–5× per pass and hits the 50,000-member cap by pass 7 (19.9 s, `un = 0`).

Closing the stage therefore requires two additions to the generator/domain beyond
per-byte intervals: (1) splitting non-exact exits along exit predicates and bounded key
bytes at step boundaries so carries do not leak into the shared unknown bucket, and (2)
keeping paired 16-bit tilemap pointers and 6-slot object indices relational across
subroutine-return merges.

---

## 5. Behavior on the Two Concrete Overflow Witnesses ([docs/lift-attack.md](lift-attack.md))

1. **Exact agreement:** replaying all three concrete witnesses (two display-buffer overflow
   runs of 3,398 and 30,887 steps, and one object-slot scan overflow run of 32,434 steps)
   with all bits known matched `tools/lift/exact` on all 2,048 RAM bytes at every step with
   zero give-ups and zero unsafe steps (including the `$4015` bit-4 check).
2. **Abstract members covering the overflows:** probing each overflow step and its
   immediate successors with all 16 controller bits unknown gave **`unsafe = 0` in every
   case**. Keeping the overflowing index bytes concrete in the partition key produces sound
   abstract members carrying the corrupted RAM bytes (5–13 exits), and even joining the
   corrupted target bytes with zero stays sound. Joining across the index bytes themselves
   fails safe as a `write_limit` or `jump_limit` give-up, which automatic key refinement
   prevents by placing those bytes in the key. Partitioned certificates can therefore cover
   both overflow paths rather than excluding them.

---

## 6. Certificate Format (`RATABS02`), Checker Conditions, and Generic Parameter Files

### 6.1 Binary certificate format (`tools/lift/abs/cert.h`)

Fixed-record-size little-endian binary format (`RATABS02`, with streaming backward-compatible
upgrade of legacy `RATABS01` files on read) with explicit zeroed padding and
`_Static_assert` size checks:

1. **Header (`AbsCertHeader`, 2,720 bytes):** magic `"RATABS02"`, version `2`, claimed
   `bound_T`, `n_members` (`1..1,000,000`), `init_index`, `clock_mode`
   (`0 = CERT_CLOCK_ALL_STEPS`, `1 = CERT_CLOCK_AFTER_START`, `2 = CERT_CLOCK_REGION`),
   `ram_fill`, full-file and 32 KiB PRG SHA-1 hashes, step limits (`read_limit`,
   `write_limit`, `jump_limit`, `max_paths`, `max_instrs`, `max_exits`, `max_total_instrs`),
   up to 8 conjunctive RAM goal clauses (`eq`/`ne`/`ge`/`le`), up to 8 region exit specs,
   `intra_join` and `join_key` configuration, and generator forget-mask metadata (ignored
   by the checker, which always steps with `keep = NULL`).
2. **Member table (`n_members × AbsCertRecord`, 8,232 bytes each):** canonical `AbsState`
   (8,224 bytes), `uint32_t h`, and `uint8_t phase` (`0` = not yet started / single-phase,
   `1` = started) plus 3 zero padding bytes.

### 6.2 Checker conditions (`tools/lift/abs/cert_check.c`)

`lift_abs_check` links `cert_check.o`, `rom.o`, and `step.o` (sharing the abstract step,
domain, decoder, ROM loader, and certificate header definitions with the generator, and
sharing none of the generator search/joining/widening code). It requires explicit `--clock`,
`--ram-fill`, and `--goal`/`--goal-file` arguments (for `all` and `start` clocks), refuses
any header mismatch against those arguments or the ROM hashes, and prints the canonical
32 KiB PRG SHA-1 digest, clock mode, RAM fill byte, and goal predicate on the `CERT_OK`
line. It audits five conditions:

1. **Power-on:** reset from `ram_fill` completes with zero unsafes, zero give-ups, and no
   goal satisfaction at power-on (before the first write) or during reset (if `bound_T > 0`);
   every post-reset exit (the idle loop plus every uninhibited premature-NMI boundary) is
   covered by a `phase == 0` non-Top member with `h >= bound_T`.
2. **Not-yet-started transitions (`phase == 0` in `CERT_CLOCK_AFTER_START`):** stepping with
   `keep = NULL` across two input cubes covering per-instruction `Pads` (`Machine.antt`
   `EvInstr`):
   - **Cube 0** (`(no-Start, no-Start)`, bit 3 known 0 on both controllers, `cost = 0`):
     covers every step in which no instruction sees Start held on either controller; every
     exit must be covered by a `phase == 0` member with `h' >= h`.
   - **Cube 1** (`(Top, Top)`, all 16 bits unknown, `cost = 1`): covers every step in which
     at least one instruction sees Start held (including steps that strobe twice and toggle
     Start mid-step); every exit must be covered by a `phase == 0` or `phase == 1` member
     with `h' >= max(0, h - 1)`. (Induction on `H(s, false) = max { h(M) : M phase 0, s ∈ M }`
     and `H(s, true) = max { h(M) : M phase 0 or 1, s ∈ M }` establishes the bound because
     every `phase == 0` member is itself checked under `(Top, Top)` with `cost = 1`.)
3. **Started transitions (`phase == 1`, or `phase == 0` in `CERT_CLOCK_ALL_STEPS`):**
   stepping with `keep = NULL` under `(Top, Top)` (`cost = 1`), every exit is covered by a
   member (`phase == 0` or `phase == 1` in `AFTER_START`; `phase == 0` in `ALL_STEPS`) with
   `h' >= max(0, h - 1)`.
4. **End condition:** no member with `h > 0` may satisfy the goal, and no step from a
   member with `h > cost` may satisfy the goal at any instruction boundary.
5. **Safety and no give-ups:** every non-Top member (all `n_members - 1` concrete/abstract
   members; `Top` itself is not stepped) is stepped with zero unsafe steps (R1 + `$4015`
   bit 4 + §2 side conditions) and zero give-ups; `Top` is allowed only with `h == 0` in
   the started phase.

### 6.3 Comparison with `tools/lift/vsa/cert.h`

The two tools solve different parts of [docs/optimality.md](optimality.md) and keep
separate state and certificate formats:

- **Granularity and claim:** `RATABS02` certifies step boundaries with a step distance `h`
  and re-executes full NMI handlers during checking; `RATVSA01` certifies per-PC CFG
  invariants across individual instructions and jump dispatches.
- **Per-byte domain:** `tools/lift/abs` uses 4-byte reduced-product known-bits + unsigned
  interval tuples (8,224 B fixed-size state records); `tools/lift/vsa` uses 32-byte 256-bit
  value-sets (~66 KiB in-memory states, tagged variable-length stream) that represent
  sparse non-contiguous sets exactly.
- **Transient vs. persisted metadata:** `tools/lift/abs` persists controller shift/strobe
  state and keeps side-condition flags and provenance/value-sets transient inside each
  step; `tools/lift/vsa` persists side-condition flags, paired 16-bit pointers, and
  relational/provenance data in every CFG node.

### 6.4 Generic parameter files (`--watch` and `probe-state --spec`)

Target-specific addresses and experiments are supplied at run time via plain-text files
outside the repository:

- **`--watch FILE`:** optional list of hexadecimal internal RAM addresses (one per line,
  `#` comments ignored) accepted by `branch-sweep`, `bfs-abs`, `part-cert`, and
  `probe-state` to print watched byte values alongside generic diagnostics.
- **`probe-state --spec FILE`:** one perturbation case per line (`#` comments ignored): a
  label, a decimal step index in the step-pad, `free` (all 16 controller bits unknown) or
  `conc` (recorded controller bytes), and zero or more perturbation tokens — setting a RAM
  byte unknown (`top`), forcing a constant (`set`), joining a byte or address range with a
  constant (`join`, `join-range`), joining with another step's concrete state
  (`join-step`), or chaining multiple consecutive steps (`chain`).
