# Per-Step Abstract Interpreter and Certificates for L (`tools/lift/abs`)

`tools/lift/abs` is an untrusted C abstract interpreter, automated forget-set finder,
certificate generator, and standalone certificate checker for the lifted NES machine **L**
([docs/optimality.md](optimality.md), issue #25). It reads any NROM (mapper 0) iNES image
at run time and contains no game-specific addresses, tables, names, or physics rules. All
target-specific inputs, parameter files, address lists, and outputs live under the private
work folder (`~/.cache/ratnes/work/lift/abs/`); binaries build into `build/lift-abs/`.

**Withdrawn, 2026-12-20: nothing on this page is a certified bound.** Read every "certified",
"proved" and "checked" below as "accepted by `lift_abs_check`", and the next section for why
that is not enough.

## The checker is unsound (review, 2026-12-20)

A read-only review of `step.c` and `cert_check.c`
([#32](https://github.com/mikolalysenko/ratnes/issues/32)) built thirteen small synthetic
NROM programs on which `lift_abs_check` prints `CERT_OK` for a statement that is false.
Each was rerun at intake on a clean build of this folder, with the same output.

Shown by a concrete run that the step given unknown inputs does not cover (the run reaches
the goal, executes `BRK`, clears I, or returns with NMI disabled):

1. **Pruning ignores relations.** A path is dropped when a recorded state covers its
   registers and memory, but the recorded path was explored under relations between a
   register and a byte of RAM that the dropped path does not satisfy. What only the dropped
   path can do is lost, unsafe instructions included.
2. **A pull with an unknown stack pointer reads too few addresses**: the count is taken
   before the increment that can widen the set.
3. **A read through an indexed address stops early** once the joined value is fully unknown
   and skips the register side effects of the addresses it did not visit.
4. **A write that only may hit `$2000`** is taken as having enabled NMI.

Accepted by the checker, and false by the reviewer's reading of **L** (each is being checked
against the proved definition in `crates/lift/specs`):

5. A controller is assumed to hold one value for a whole step; with two strobes in a step,
   Start can be held for the first and released for the second.
6. A read-modify-write performs one write; the hardware and L write the old value first,
   which matters for `$2000` and the other registers.
7. An interrupt taken after the reset code enables NMI and before it reaches its idle loop
   is not modelled; the step counts those instructions and the checker ignores the count.
   **On the game's own image that window is two instructions long.** Nor is an interrupt
   taken inside the handler before the handler disables NMI.
8. The dummy reads of indexed addressing modes are not performed, so their side effects on
   the controller ports and the PPU registers are missed.
9. `$2007` is answered from the image's CHR ROM; L returns an arbitrary byte there, so a
   certificate that leans on such a read is about a machine that is not L. The model of
   those reads also has errors of its own (`$2000` between two `$2006` writes, `$4014`).
10. A goal that already holds at power-on, before the reset code's first write, is not seen.
11. The verdict line does not name the goal, the clock or the RAM fill, which are read from
    the certificate and not checked against anything.

The checker links the generator's whole step (`step.c`, the domain, the decoder, the image
loader). It re-derives the generator's search and its labels, nothing else, so calling it
independent was wrong. Its tests never ran the checker on an unsafe or a give-up step, and
the opcode tests never had an unknown stack pointer or a register address.

**What this does and does not say.** It does not show that the 156 below is false. It shows
that nothing certifies it: the tool that accepted it accepts false statements. The repair is
in progress, with each program above as a test built from bytes and a differential test
(every concrete input covered by the unknown-input step); the old certificate will then be
checked again and the verdict recorded here. Bounds on the game are to be claimed from the
proved checker in `crates/lift` ([semantics-lift.md](semantics-lift.md)), whose step is proved
against L.

## Summary in brief

What the abstract interpreter has proved and measured so far, in words; every address and
per-game breakdown is kept in the private work folder.

- **Withdrawn (see above): a 156-step certificate on the theorem's own clock.** From
  power-on with all internal RAM zeroed, both controllers free on every step, and no Reset,
  `lift_abs_check` accepts a 221,639-member certificate stating that every run of **L**
  reaching the end condition of [docs/optimality.md](optimality.md) takes at least **156**
  steps counted from the first step on which Start is held on either controller (that step
  included), and that before the bound is reached every step satisfies Theorem R1's safety
  check, the section 2 frame-counting side conditions, and the absence of DMC sample-channel
  enables (`$4015` bit 4). The certificate covers the unbounded title and demonstration loop
  (83,389 pre-Start members), the fixed loading stretch after Start (152 steps), and two
  steps of active play. Verification took 515.5 s on four host threads (zero give-ups, zero
  unsafe steps).
- **What this bound is conditional on.** It is conditional on (1) Theorem R1
  ([docs/optimality.md](optimality.md) §1), that the executable NTSC console projects to **L**
  (not yet discharged for `crates/nes`), and (2) the soundness of the C abstract step and
  standalone C checker (extensively tested against `tools/lift/exact` and synthetic images,
  not yet proved in Rattle).
- **Earlier exact milestone on power-on clock: 27 steps.** Before introducing the
  Start-gated clock, the checker accepted a 28-member certificate (0.012 s) proving that at
  least 27 steps pass from power-on before the mode byte can leave the opening screen under
  any two-controller input sequence, matching the concrete sweep in
  [docs/lift-gap.md](lift-gap.md) with zero gap.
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

An `AbsState` (fixed 4,120 bytes, explicit zeroed padding, `_Static_assert` verified)
represents a set of states of **L** at a step boundary (in the idle loop, between NMI
handlers):

- **Known-bits domain (`Ab`):** every byte of the 2 KiB internal RAM (`$0000..$07FF`,
  stored in 64-bit-aligned Structure-of-Arrays layout for 256-word bitwise subset, join,
  and mask operations), every CPU register (`A, X, Y, S, P`), and both controller shift
  registers is a pair `(val, mask)` with invariant `(val & ~mask) == 0` (`mask` bit 1 =
  known value from `val`; bit 0 = unknown).
- **Flags (`P`):** stored directly as an `Ab` with bit 5 fixed 1 and bit 4 fixed 0; each of
  `N, V, D, I, Z, C` is independently 0, 1, or unknown (`{0, 1}`).
- **Controller strobe:** 2-bit set `{0}`, `{1}`, or `{0, 1}`.
- **Program counter (`pc`) and universal set (`is_top`):** concrete 16-bit `pc` for non-Top
  states; `is_top == 1` represents **Top** (the universal set of all states of **L**).

### Abstract step (`step.c`)

One abstract step runs the NMI handler from a step-boundary `AbsState` under abstract
two-controller inputs `(pad0, pad1)`:

- **Transfer functions:** exact known-bits transfer functions for all 151 official 2A03
  opcodes (binary-mode arithmetic with carry propagation, exact overflow flag `V`, exact
  compares, shifts/rotates, bitwise ops, NMOS 6502 indirect-jump page wrap, zero-page wrap).
- **Transient flag provenance and branch refinement:** tracks simple register-to-RAM
  correspondences inside a step (cleared at join) so conditional branches refine both
  registers and backing RAM bytes on taken and untaken paths (compare range hull on carry
  branches, single-bit refinement on masked zero tests and shifts, exact complement when
  one unknown bit remains).
- **Abstract memory and I/O:**
  - Reads through partly unknown addresses join up to `read_limit` concrete addresses
    (default 64), returning Top above the limit.
  - Writes through partly unknown addresses weak-update up to `write_limit` concrete
    addresses (default 32), giving up above the limit.
  - Controller ports (`$4016`/`$4017`) shift out abstract `(pad0, pad1)` bits (bit 0
    shifted, bits 1–4 known 0, bits 5–7 unknown open bus).
  - Status reads (`$2002`) return Top and clear the `$2005/$2006` write toggle.
  - A transient 2C02 `$2006/$2007` CHR-ROM read slice (initialized all-unknown at NMI
    entry) returns exact CHR-ROM bytes only when rendering is definitely disabled
    (`$2001` bits 3–4 clear) and the VRAM address is known below `$2000`.
- **Control flow and loop termination:** branches on unknown flags fork; indirect jumps and
  unknown returns fork up to `jump_limit` (default 32), else give up. A hash-bucketed seen
  table prunes states subsumed by an earlier visit at forked targets, backward jumps, and
  returns, terminating `$2002` polling loops cleanly. Exit states at `RTI` are deduplicated
  by subsumption and lossless one-byte cube merging.

### Separate accounting: R1 safety violations vs. precision give-ups

Following [docs/optimality.md](optimality.md) §1–§2, **unsafe states** and **give-ups** are
tracked and reported separately:

- **Unsafe states (`UnsafeReason`)** — violate Theorem R1's safety check, DMC exclusion, or
  §2's frame-counting side conditions; any certificate hitting one is rejected:
  1. `pc_out_of_rom`: PC outside `$8000..$FFFD` or instruction bytes wrapping past `$FFFF`.
  2. `i_flag_clear`: CPU `I` flag is 0 or unknown at any instruction boundary or `RTI`.
  3. `unofficial_opcode`: opcode outside the 151 official 2A03 opcodes.
  4. `brk`: `BRK` (`$00`) instruction.
  5. `double_write_4016`: read-modify-write instruction whose target set includes `$4016`.
  6. `dmc_enable_4015`: write or read-modify-write targeting `$4015` whose value can have
     bit 4 (`$10`, DMC sample channel enable) set.
  7. `side_condition`: NMI not disabled on entry, `$2002` not read between disabling and
     enabling NMI, NMI enabled with unknown `$2000` bit 7, any instruction other than `RTI`
     executing after re-enabling NMI, or `RTI` returning with wrong stack pointer or wrong
     idle PC.
- **Give-ups (`GiveUpReason`)** — abstract precision or resource cap exhausted; successor
  soundly becomes `{ Top }`:
  `input_top`, `write_limit`, `jump_limit`, `unknown_sp`, `path_limit`, `step_limit`,
  `total_instr_limit` (default 2,000,000 instructions across all paths in one step).

---

## 2. Soundness Verification (Bounded)

1. **Single-instruction transfer functions (`test-ops`, 0.3 s):** all 6,561 (`3^8`) abstract
   byte values verified exact for unary increment, decrement, shift, and rotate ops (across
   all 3 carry-in values); 200,000 random abstract pairs for binary logic, arithmetic, and
   compare ops; 100,000 random triples for range refinement; 604,000 randomized checks across
   all 151 official 2A03 opcodes against a concrete 6502 reference (`TEST_OPS_OK`).
2. **Whole-run all-bits-known replay against `tools/lift/exact` (`replay-exact`, 1.8 s):**
   all 17,845 steps (82,028,002 instructions) of the reference published run matched
   `tools/lift/exact` bit-for-bit on all 2,048 RAM bytes, PC, stack pointer, and flags,
   with zero unknown RAM bits, zero give-ups, and zero unsafe steps. Across the run, 1,262
   RAM bytes are read before written in at least one step and 786 bytes are never read
   before written.
3. **Bounded 5-minute randomized property test against `tools/lift/exact` (`prop-test`,
   300.0 s on 4 threads):** sampling 2,001 base states across the full run, forgetting
   1–12 random RAM bits and 1–3 random controller bits per abstract step, and testing 16
   distinct concrete states and inputs per abstract step checked **39,618,976** concrete
   `(state, input)` transitions across 2,529,616 abstract steps with **zero soundness
   failures** (97.75% non-trivial safe steps averaging 1.71 exits/step; 1.56% give-ups;
   0.69% unsafe states caught on corrupted states).
4. **Automated unit suite (`tests/test_lift_abs.py`, 5.8 s with `test_rules.py`):** builds
   via `harness.need_c()` into a temporary directory and checks `test-ops`, a 15,000-case
   synthetic property test against `tools/lift/exact`, all R1 and `$4015` safety-check
   rejections, counting-ROM certificate generation and tamper rejection, Start-gated clock
   properties (wait-before-Start invariance, Controller-2-only Start, one tampered
   certificate per checker condition 1–5, and automatic key refinement), plus an optional
   private-image replay driven by a parameter file outside the repository.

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
16-bit two-controller input sequences (`--clock all`, cost 1 per step) produced a minimal
**28-member** certificate (115 KiB, generated in 0.008 s, verified by `lift_abs_check` in
**0.012 s**, 27 checked steps, 29 exits, 0 give-ups, 0 unsafes) certifying **27 steps** —
matching [docs/lift-gap.md](lift-gap.md) with zero gap. Naively joining whole layers failed
at step 26 because mixing distinct program modes triggers an immediate give-up.

### 4.2 Theorem-clock certificates via partitioned search (`B = 1`, `153`, `156`)

`part-cert` replaces whole-layer joining with key-partitioned joining (partitioning by PC,
selected RAM bytes with per-byte bitmasks, and the started phase bit) and automatic
binary-search + bit-minimized key refinement (`AUTO_KEY`) whenever a joined member hits a
give-up or unsafe step.

Starting from the `jump_limit` / `write_limit` forcers found by `forget-find` plus four
opening-screen timer/mode selectors so the demonstration timer stays exact across menu
button presses, one automatic refinement retry isolated a single bit of the frame counter
(2× instead of 256×), yielding a **28-byte partition key** (27 full bytes plus 1 single-bit
byte). With this key:

- **Phase 0 (not yet started, no-Start inputs, cost 0)** closed completely over power-on
  boot, the interactive opening screen, the entire demonstration loop, and its return to
  the opening screen in **83,389 members** (0 give-ups, 0 unsafes).
- **Phase 1 (started, all inputs free, cost 1)** closed pre-Start-key self-loops (Start
  pressed while ignored) in a 50,408-member chaotic fixpoint, collapsed the post-Start
  transition layer (71,936 members) through RAM initialization to a steady **42 members per
  layer** across 145 deterministic loading steps (`max_br = 1`, 0.97 s total), and then
  entered active play with a safe post-step forget mask on 274 dead sprite/scratch/stack
  bytes (applied after `abs_step_nmi(..., keep=NULL)` so every raw exit seen by the checker
  is covered).

Independently checked theorem-clock certificates (`lift_abs_check`, 4 threads):

| Milestone | Certified `B` | Members (Phase 0 / Phase 1 / Top) | Checked steps | Checked exits | Unsafes | Give-ups | Check time |
|---|---:|---:|---:|---:|---:|---:|---:|
| Phase-0 closure alone | **1** | 83,390 (83,389 / 0 / 1) | 250,167 | 1,180,569 | **0** | **0** | 255.6 s |
| Through initial loading | **153** | 221,412 (83,389 / 138,022 / 1) | 388,189 | 1,613,428 | **0** | **0** | 337.3 s |
| **Two steps into active play** | **156** | **221,639** (83,389 / 138,249 / 1) | **388,416** | **1,630,117** | **0** | **0** | **515.5 s** |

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

## 6. Certificate Format (`RATABS01`), Checker Conditions, and Generic Parameter Files

### 6.1 Binary certificate format (`tools/lift/abs/cert.h`)

Fixed-record-size little-endian binary format with explicit zeroed padding and
`_Static_assert` size checks:

1. **Header (`AbsCertHeader`, 2,200 bytes):** magic `"RATABS01"`, version `1`, claimed
   `bound_T`, `n_members` (`1..1,000,000`), `init_index`, `clock_mode`
   (`0 = CERT_CLOCK_ALL_STEPS`, `1 = CERT_CLOCK_AFTER_START`), `ram_fill`, full-file and
   32 KiB PRG SHA-1 hashes, step limits (`read_limit`, `write_limit`, `jump_limit`,
   `max_paths`, `max_instrs`, `max_exits`, `max_total_instrs`), up to 8 conjunctive RAM
   goal clauses (`eq`/`ne`/`ge`/`le`), and generator forget-mask metadata (ignored by the
   checker, which always steps with `keep = NULL`).
2. **Member table (`n_members × AbsCertRecord`, 4,128 bytes each):** canonical `AbsState`
   (4,120 bytes), `uint32_t h`, and `uint8_t phase` (`0` = not yet started, `1` = started)
   plus 3 zero padding bytes.

### 6.2 Standalone checker conditions (`tools/lift/abs/cert_check.c`)

`lift_abs_check` links only `cert_check.o`, `rom.o`, and `step.o` (no generator or search
code) and builds a game-agnostic greedy subset index over always-known RAM bytes to audit
five conditions:

1. **Power-on:** reset from `ram_fill` completes with zero unsafes, zero give-ups, and no
   mid-reset goal (if `bound_T > 0`); every post-reset exit is covered by a `phase == 0`
   non-Top member with `h >= bound_T`.
2. **Not-yet-started transitions (`phase == 0` in `CERT_CLOCK_AFTER_START`):** stepping with
   `keep = NULL` across the three input cubes partitioning `{0..255}²`:
   - neither controller holds Start (`cost = 0`): every exit is covered by a `phase == 0`
     member with `h' >= h`;
   - Controller 1 holds Start (`cost = 1`) or Controller 2 holds Start (`cost = 1`): every
     exit is covered by a `phase == 1` member with `h' >= max(0, h - 1)`.
3. **Started transitions (`phase == 1`, or `phase == 0` in `CERT_CLOCK_ALL_STEPS`):**
   stepping with `keep = NULL` under `(Top, Top)` (`cost = 1`), every exit is covered by a
   started member with `h' >= max(0, h - 1)`.
4. **End condition:** no member with `h > 0` may satisfy the goal, and no step from a
   member with `h > cost` may satisfy the goal at any instruction boundary.
5. **Safety and no give-ups:** every non-Top member is stepped (even at `h == 0`) with zero
   unsafe steps (R1 + `$4015` bit 4 + §2 side conditions) and zero give-ups; `Top` is
   allowed only with `h == 0` in the started phase.

### 6.3 Comparison with `tools/lift/vsa/cert.h`

The two tools solve different parts of [docs/optimality.md](optimality.md) and keep
separate state and certificate formats:

- **Granularity and claim:** `RATABS01` certifies idle-loop step boundaries with a step
  distance `h` and re-executes full NMI handlers during checking; `RATVSA01` certifies
  per-PC CFG invariants across individual instructions and jump dispatches.
- **Per-byte domain:** `tools/lift/abs` uses 2-byte known-bits pairs (4,120 B fixed-size
  state records for fast bitwise operations and direct indexed access); `tools/lift/vsa`
  uses 32-byte 256-bit value-sets (~66 KiB in-memory states, tagged variable-length stream)
  that represent sparse non-contiguous sets exactly.
- **Transient vs. persisted metadata:** `tools/lift/abs` persists controller shift/strobe
  state and keeps PPU CHR-ROM, side-condition flags, and simple provenance transient inside
  each step; `tools/lift/vsa` persists side-condition flags, paired 16-bit pointers, and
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
