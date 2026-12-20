# Per-Step Abstract Interpreter and Certificates for L (`tools/lift/abs`)

`tools/lift/abs` is an untrusted C abstract interpreter, forget-set finder, certificate
generator, and standalone certificate checker for the lifted NES machine **L**
([docs/optimality.md](optimality.md), issue #25). It reads any NROM (mapper 0) iNES image
at run time and contains no game-specific tables, disassembly, level data, or physics model.
All private inputs and working files live under `~/.cache/ratnes/work/lift/abs/` (configurable
via flags and `RATNES_SMB_ROM`); binaries build into `build/lift-abs/`.

All experiments below were measured on `Super Mario Bros. (W) [!]` (SHA-1 in
`tools/compare/corpus/smb_runs.json`) on an Apple Silicon arm64 host (`cc -O3`, at most
4 threads), using `tools/lift/exact` ([docs/lift.md](lift.md)) as the concrete oracle.
Every certified bound comes out of the standalone checker `lift_abs_check`; uncertified
numbers are labelled as measurements.

---

## 1. The Abstract Machine and Domain

### State representation (`state.h`, `domain.h`)

An `AbsState` (fixed 4,120 bytes, explicit zeroed padding, `_Static_assert` verified)
represents a set of states of **L** at a step boundary (in the idle loop, between NMI
handlers):

- **Known-bits domain (`Ab`)**: every byte of the 2 KiB RAM (`ram_val[2048]`, `ram_mask[2048]`
  stored in 64-bit-aligned Structure-of-Arrays layout for 256-word bitwise subset/join/mask
  operations), every CPU register (`A, X, Y, S, P`), and both controller shift registers
  (`shift[0..1]`) is a pair `(val, mask)` with canonical invariant `(val & ~mask) == 0`
  (`mask` bit 1 = known with value from `val`; bit 0 = unknown).
- **Flags (`P`)**: stored directly as an `Ab` with bit 5 (`U`) fixed known 1 and bit 4 (`B`)
  fixed known 0; each of `N, V, D, I, Z, C` is independently 0, 1, or unknown (`{0, 1}`).
- **Controller strobe (`strobe`)**: 2-bit set `{0}`, `{1}`, or `{0, 1}`.
- **Program counter (`pc`) and universal set (`is_top`)**: concrete `uint16_t pc` for
  non-Top states; `is_top == 1` represents **Top** (the universal set of all states of **L**).

### Abstract step (`step.c`)

One abstract step `abs_step_nmi(rom, in, pad0, pad1, keep, cfg)` runs the NMI handler from
a step-boundary `AbsState` under abstract two-controller inputs `(pad0, pad1)`:

- **Transfer functions**: exact known-bits transfer functions for all 151 official 2A03
  opcodes (binary-mode `ADC`/`SBC`, carry propagation via `sum_min`/`sum_max`, exact `V` over
  `(a7, b7, c7)`, exact `CMP`/`CPX`/`CPY`, `INC`/`DEC`, shifts/rotates, bitwise ops, NMOS
  6502 `JMP (ind)` page-wrap bug, zero-page wrap).
- **Cheap flag provenance & branch refinement** (transient inside a step, cleared at join):
  tracks whether `A/X/Y` holds `RAM[a]` or `RAM[a] & k`, and what produced `Z, N, C, V`
  (`LDA`/`AND`/`CMP`/`BIT`/`INC`/`DEC`/`LSR`/`ASL`). Conditional branches refine both
  registers and their backing RAM bytes on taken and untaken paths (exact known-bits range
  hull on `CMP` + `BCC`/`BCS`, exact `!= c` when 1 unknown bit remains, single-bit refinement
  on `AND #mask; BEQ/BNE` and `LSR A; BCC/BCS`).
- **Abstract memory & I/O**:
  - Reads through partly unknown addresses enumerate up to `read_limit` concrete addresses
    (default 64) and join their values, or return Top above the limit.
  - Writes through partly unknown addresses weak-update up to `write_limit` concrete
    addresses (default 32), or give up (`GIVEUP_WRITE_LIMIT`) above the limit.
  - `$4016`/`$4017` shift out abstract `(pad0, pad1)` bits (bit 0 shifted, bits 1–4 known 0,
    bits 5–7 unknown open bus).
  - `$2002` returns Top (all bits unknown) and clears the `$2005/$2006` toggle `w`.
  - Transient 2C02 `$2006`/`$2007` CHR-ROM read state (initialized all-unknown at NMI entry,
    exact only when rendering is definitely off via `$2001 & $18 == 0` and `v < $2000`, as
    required by SMB's title-screen CHR-ROM read at `$8719`, matching `docs/lift.md` §1).
- **Control flow & loop termination**:
  - Branches on unknown flags fork; indirect jumps (`JMP (ind)`) and unknown returns
    (`RTS`/`RTI`) fork up to `jump_limit` (default 32), else give up (`GIVEUP_JUMP_LIMIT`).
  - A hash-bucketed `SeenAtPc` table deduplicates/prunes states covered (`state_subset`) by
    an earlier visit at forked branch targets, backward `JMP`s, and `RTS`, terminating
    `$2002` polling loops cleanly in 2 iterations.
  - Exit states at `RTI` are deduplicated by subsumption and optional lossless 1-byte cube
    merging (`|a ∪ b| == |join(a, b)|`).

### Separate accounting: R1 safety violations vs. precision give-ups

Following the rewritten [docs/optimality.md](optimality.md) §1–§2, **unsafe states** and
**give-ups** are tracked and reported separately:

- **Unsafe states (`UnsafeReason`)** — violate Theorem R1's safety check or §2's
  frame-counting side conditions; any certificate hitting one is rejected:
  1. `pc_out_of_rom`: PC outside `$8000..$FFFD` or instruction bytes wrapping past `$FFFF`.
  2. `i_flag_clear`: CPU `I` flag is 0 or unknown at any instruction boundary (including `RTI`).
  3. `unofficial_opcode`: opcode outside the 151 official 2A03 opcodes.
  4. `brk`: `BRK` (`$00`) instruction.
  5. `double_write_4016`: memory RMW instruction (`INC`/`DEC`/`ASL`/`LSR`/`ROL`/`ROR`) whose
     resolved target set includes `$4016` (writes `$4016` twice in one instruction).
  6. `dmc_enable_4015`: any write (or RMW) targeting `$4015` whose value can have bit 4
     (`$10`, DMC sample channel enable) set, preserving `dmc_active = false` so controller
     reads remain exact in **L**.
  7. `side_condition`: NMI not disabled on entry, `$2002` not read between disabling and
     enabling NMI, NMI enabled with unknown `$2000.7`, any instruction other than `RTI`
     executing after re-enabling NMI, or `RTI` returning with wrong `S` or wrong `PC`.
- **Give-ups (`GiveUpReason`)** — abstract precision or resource cap exhausted; successor
  soundly becomes `{ Top }`:
  `input_top`, `write_limit`, `jump_limit`, `unknown_sp`, `path_limit`, `step_limit`,
  `total_instr_limit` (default 2,000,000 total instructions across all paths in one step).

---

## 2. Soundness Verification (Bounded)

### 2.1 Single-instruction transfer functions

Command:
```sh
timeout 600 build/lift-abs/lift_abs test-ops
```
Result (0.3 s):
- All **6,561** (`3^8`) abstract byte values verified **exact** for `INC`, `DEC`, `ASL`,
  `LSR`, `ROL`, and `ROR` (across all 3 carry-in abstract values).
- **200,000** random abstract pairs verified for `AND`, `ORA`, `EOR`, `ADC`, `SBC`, `CMP`;
  **100,000** random `(ab, L, U)` triples verified **exact** for `ab_refine_range`.
- All **151** official 2A03 opcodes passed **604,000** randomized single-instruction soundness
  checks against a concrete 6502 reference (`TEST_OPS_OK`).

### 2.2 All-bits-known replay against `tools/lift/exact`

Command:
```sh
timeout 600 build/lift-abs/lift_abs replay-exact \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad
```
Result (**1.656 s**):
- Reset (`step 0`) matched `tools/lift/exact` (`lift_init`) on all 2,048 RAM bytes and idle
  `PC = $8057`, `S = $FF`, `P = $A5`.
- All **17,845 / 17,845** steps of TASVideos `1715` (`82,028,002` instructions) matched
  `tools/lift/exact` (`lift_step`) bit-for-bit on all 2,048 RAM bytes, `PC`, `S`, and `P`,
  with **`max_unk_ram = 0`**, **`giveups = 0`**, and **`unsafes = 0`**.
- Read-before-write profile across the full run: `1,262` RAM bytes read before written in at
  least one step, `786` bytes never read before written.

### 2.3 Bounded 5-minute randomized property test against `tools/lift/exact`

At each iteration, pick a concrete base state sampled evenly across all 17,845 steps of
`1715` (2,001 distinct base states), forget 1–12 random RAM bits (plus occasional `A/X/Y` bits)
and 1–3 random controller bits, run `abs_step_nmi` once (`max_total_instrs = 400,000`), then
draw 16 random concrete states strictly inside the abstract state (forced distinct from the
starting concrete state) and random concrete inputs inside the abstract input, step each with
`tools/lift/exact`'s `lift_step`, and verify that every concrete successor is contained in at
least one abstract exit (and that any non-step-limit `lift_step` error was caught as unsafe or
give-up).

Command (4 threads, strictly bounded to 300 s):
```sh
timeout 360 build/lift-abs/lift_abs prop-test \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad \
    --max-seconds 300 --threads 4 --sample-steps 2000 \
    --forget-bits 12 --samples-per-step 16
```
Result (**300.01 s**, 0 soundness failures):

| Metric | Count | Share / Notes |
|---|---:|---|
| Base states sampled from `1715` | 2,001 | Evenly spread across steps `0..17,844` |
| Concrete `(state, input)` cases checked vs. `lift_step` | **39,618,976** | **0 soundness failures** (~132,059 cases/s on 4 cores) |
| Distinct abstract NMI steps executed | 2,529,616 | 100% |
| Non-trivial safe abstract steps | 2,472,624 | 97.75% (mean **1.71** abstract exits/step) |
| Give-ups (total) | **39,476** | 1.56%: `total_instr_limit=14,830`, `jump_limit=13,144`, `path_limit=5,272`, `write_limit=3,299`, `step_limit=2,931` |
| Unsafe states (total) | **17,516** | 0.69%: `pc_out_of_rom=11,256`, `unofficial_opcode=6,158`, `i_flag_clear=63`, `brk=28`, `side_condition=11` |

### 2.4 Synthetic test suite (`tests/test_lift_abs.py`)

Command:
```sh
python3 -B -m unittest tests/test_lift_abs.py tests/test_rules.py
```
Result (**5.85 s** total for `test_lift_abs.py` + `test_rules.py`, 12 tests): compiles via
`harness.need_c()` into a temporary directory, runs `test-ops`, 15,000-case property test on
a synthetic NROM image vs. `tools/lift/exact`, all R1 safety-check rejections including
`$4015` bit-4 DMC enable, synthetic counting-ROM certificate generation + independent
checking (`bound=10`) + tampering rejections, `CERT_CLOCK_AFTER_START` synthetic tests
(wait-before-Start invariance, Controller-2-only Start, one tampered certificate per
condition 1–5, and `part-cert` `AUTO_KEY` refinement), and (when the private SMB image is
present) a 500-step `replay-exact` check.

---

## 3. Branching Factor, Forget Set, and the Three Structural Obstacles

> **Measurement, not a proof.** The branching-factor sweep and automated forget-set discovery
> below measure behavior along sampled step boundaries and the full 17,845-step run `1715`.
> Only verified certificates (Section 4.1) constitute proofs over all inputs.

### 3.1 Branching Factor: All 16 Controller Bits Unknown vs. Exact 65,536-Button Sweep

At 38 sampled step boundaries of `1715.step.pad` (covering boot/title loading, interactive
title screen, Level 1-1 start/play/pipe/coin-room/flagpole/tally, 1-2 intro/play/warp, 4-1
play/overflow, 4-2 play/vine/warp, 8-1, 8-2 play/overflow, 8-3, and 8-4 rooms/underwater/
Bowser/Axe), every RAM byte and CPU register is set exact while all 16 controller bits
`(pad0 = Top, pad1 = Top)` are unknown. We compare:
- **`Exact 65536 (full RAM)`**: distinct concrete RAM states produced by `tools/lift/exact`
  (`lift_step_fast`) across all 65,536 `(pad1, pad2)` inputs.
- **`Exact 65536 (proj)`**: distinct concrete RAM states after projecting to our globally
  verified forget set (`best_keep.bin`, Section 3.2).
- **`Abs exits (raw)`**: number of abstract exits from one `abs_step_nmi` call with all
  2,048 RAM bytes kept (`keep = NULL`).
- **`Abs exits (proj)`**: number of abstract exits from one `abs_step_nmi` call with
  `best_keep.bin` applied at exit.

Command (**8.42 s** on 4 threads, **0 give-ups, 0 unsafes across all 38 steps**):
```sh
timeout 300 build/lift-abs/lift_abs branch-sweep \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad \
    --keep ~/.cache/ratnes/work/lift/abs/best_keep.bin --threads 4 \
    --steps 0,10,23,24,26,34,100,188,195,250,344,555,600,750,935,1277,1500,1820,2150,2600,3560,3753,4500,5540,6780,7023,7500,8500,12300,12462,13800,15300,15720,16140,17000,17150,17750,17841
```

| Step | W-L | Mode/Task/Sub | Scr | Exact 65,536 (full RAM) | Exact 65,536 (proj) | Abs exits (raw) | Abs exits (proj) | Abs ms | Status |
|---:|---|---|---:|---:|---:|---:|---:|---:|---|
| 0 | 1-1 | `0/0/00` (boot) | 0 | 1 | 1 | **1** | **1** | 0.28 | OK |
| 10 | 1-1 | `0/1/00` (title load) | 0 | 65,536 | 16 | **1** | **1** | 0.10 | OK |
| 23 | 1-1 | `0/1/00` (CHR `$2007`) | 0 | 65,536 | 16 | **1** | **1** | 0.12 | OK |
| 24 | 1-1 | `0/1/00` (VRAM flush) | 0 | 65,536 | 16 | **1** | **1** | 0.02 | OK |
| 26 | 1-1 | `0/3/00` (1st Start) | 0 | 65,536 | 22 | **3** | **3** | 0.12 | OK |
| 34 | 1-1 | `0/3/08` (`1715` Start) | 0 | 65,536 | 22 | **3** | **3** | 0.26 | OK |
| 100 | 1-1 | `1/1/00` (interim) | 0 | 65,536 | 16 | **1** | **1** | 0.02 | OK |
| 188 | 1-1 | `1/3/08` (1st control) | 0 | 65,536 | 136 | 56 | **8** | 7.23 | OK |
| 195 | 1-1 | `1/3/08` (play) | 0 | 65,536 | 104 | 7 | **7** | 1.24 | OK |
| 250 | 1-1 | `1/3/08` (ground) | 44 | 65,536 | 120 | 71 | **8** | 5.29 | OK |
| 344 | 1-1 | `1/3/08` (full speed) | 276 | 65,536 | 104 | 7 | **7** | 1.80 | OK |
| 555 | 1-1 | `1/3/08` (pipe area) | 802 | 65,536 | 120 | 104 | **12** | 14.65 | OK |
| 600 | 1-1 | `1/3/03` (pipe down) | 837 | 65,536 | 16 | **2** | **2** | 0.10 | OK |
| 750 | 1-1 | `1/3/08` (coin room) | 0 | 65,536 | 104 | 7 | **7** | 1.38 | OK |
| 935 | 1-1 | `1/1/00` (sub-load) | 2,560 | 65,536 | 16 | **1** | **1** | 0.08 | OK |
| 1,277 | 1-1 | `1/3/08` (flagpole) | 3,046 | 65,536 | 104 | 7 | **7** | 1.13 | OK |
| 1,500 | 1-1 | `1/3/05` (tally) | 3,128 | 65,536 | 16 | **2** | **2** | 0.10 | OK |
| 1,820 | 1-1 | `1/3/05` (rule wait) | 3,128 | 65,536 | 16 | **2** | **2** | 0.07 | OK |
| 2,150 | 1-2 | `1/3/07` (intro walk) | 0 | 65,536 | 16 | **2** | **2** | 0.07 | OK |
| 2,600 | 1-2 | `1/3/08` (play) | 170 | 65,536 | 104 | 7 | **7** | 3.72 | OK |
| 3,560 | 1-2 | `1/3/08` (wall-clip) | 2,563 | 65,536 | 104 | 5 | **5** | 1.46 | OK |
| 3,753 | 1-2 | `1/3/08` (warp pipe) | 2,816 | 65,536 | 200 | 13 | **13** | 3.38 | OK |
| 4,500 | 4-1 | `1/3/08` (ground) | 1,216 | 65,536 | 120 | 71 | **10** | 8.46 | OK |
| 5,540 | 4-1 | `1/3/05` (SO #1 ovf) | 3,559 | 65,536 | 16 | **2** | **2** | 0.17 | OK |
| 6,780 | 4-2 | `1/3/08` (play) | 357 | 65,536 | 104 | 7 | **7** | 1.71 | OK |
| 7,023 | 4-2 | `1/3/08` (SO #3 vine) | 889 | 65,536 | 104 | 7 | **7** | 4.05 | OK |
| 7,500 | 4-2 | `1/3/08` (warp zone) | 542 | 65,536 | 104 | 7 | **7** | 1.72 | OK |
| 8,500 | 8-1 | `1/3/08` (play) | 1,345 | 65,536 | 104 | 7 | **7** | 2.15 | OK |
| 12,300 | 8-2 | `1/3/08` (play) | 3,158 | 65,536 | 104 | 7 | **7** | 4.20 | OK |
| 12,462 | 8-2 | `1/3/05` (SO #1 ovf) | 3,334 | 65,536 | 16 | **2** | **2** | 0.10 | OK |
| 13,800 | 8-3 | `1/3/08` (ground) | 1,628 | 65,536 | 120 | 70 | **7** | 7.25 | OK |
| 15,300 | 8-4 | `1/3/08` (room 1) | 120 | 65,536 | 104 | 7 | **7** | 2.53 | OK |
| 15,720 | 8-4 | `1/3/08` (room 2) | 1,170 | 65,536 | 104 | 7 | **7** | 2.38 | OK |
| 16,140 | 8-4 | `1/3/08` (room 3) | 2,303 | 65,536 | 104 | 7 | **7** | 2.59 | OK |
| 17,000 | 8-4 | `1/3/08` (water) | 376 | 65,536 | 136 | 193 | **7** | 49.00 | OK |
| 17,150 | 8-4 | `1/3/08` (water) | 601 | 65,536 | 136 | 97 | **7** | 28.26 | OK |
| 17,750 | 8-4 | `1/3/08` (Bowser) | 4,460 | 65,536 | 120 | 71 | **8** | 15.22 | OK |
| 17,841 | 8-4 | `1/3/08` (pre-Axe) | 4,588 | 65,536 | 104 | 7 | **7** | 3.42 | OK |

**Summary of the true 1-step abstract branching factor (all 16 controller bits unknown):**
- **Loading / interim screens (`0, 10, 23, 24, 100, 935`):** **1** abstract exit (vs. 65,536 full / 16 projected exact outcomes — dead button bits remain unknown inside a single abstract state without forking!).
- **Interactive title screen (`26, 34`):** **3** abstract exits (idle / Select / Start).
- **Pipes, flagpole, tally, castle walk, intro walk (`600, 1500, 1820, 2150, 5540, 12462`):** **2** abstract exits (unpaused vs. Pause).
- **Active gameplay (projected with `best_keep.bin`):** **5–13** abstract exits (median **7**, max **13** at 1-2 warp pipe entry step 3,753), compared with 104–200 concrete projected states and 65,536 concrete full-RAM states. On ground/swim/Bowser frames where pressing A triggers sound/OAM differences (`188, 250, 555, 4500, 13800, 17000, 17150, 17750`), applying `best_keep.bin` collapses **56–193** raw exits down to **7–12** (up to **27.6×** reduction at 8-4 underwater step 17,000).

### 3.2 Automated Forget-Set Discovery

`forget-find` automatically discovers the largest safe `KeepMask` via four phases:
1. **Seed:** run a full 17,845-step read-before-write pass on `1715` and forget `A, X, Y`,
   `shift[0..1]`, `strobe`, non-`I` flags (`P` kept at `$34`), and all **786** RAM bytes
   never read before written across the entire run.
2. **Repair seed:** verify the seed on diverse sampled step boundaries under both concrete
   2-step and all-16-bit-free inputs (**0 repairs needed**).
3. **Grow (whole-byte, then bit-by-bit):** greedily forget every remaining RAM byte/bit that
   does not trigger a give-up, unsafe state, or extra concrete exits (`max_exits = 1`).
4. **Verify & repair:** repair via binary search against (a) **all 17,845 chained steps** of
   `1715` (applying the forget mask at every single step boundary, `0` give-ups, `0` unsafes,
   `1` exit/step), and (b) **all sampled step boundaries with all 16 controller bits unknown**
   (`0` give-ups, `0` unsafes, `max_exits <= 128`).

We report **both** resulting forget sets because they expose the exact difference between
a **global whole-run forget set** (safe across every single step of the 17,845-step run) and
a **local sampled-boundary forget set** (forgetting bytes that happen not to be touched on the
34 sampled steps, such as inactive tilemap cells in `$0500..$069F`):

Commands:
```sh
# Global whole-run chained forget set (best_keep.bin, 489.77 s, 4 threads)
# Sampled-boundary maximal forget set (best_keep_v4.bin, 397.05 s, 4 threads)
timeout 480 build/lift-abs/lift_abs forget-find \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad \
    --samples 36 --threads 4 \
    --out-keep ~/.cache/ratnes/work/lift/abs/best_keep_v4.bin
```

#### Forget-set counts table

| Forget set | Fully forgotten RAM bytes | Partially forgotten RAM bytes | Fully kept RAM bytes | Forgotten RAM bits (/ 16,384) | Forgotten regs/ports | Verified on all 17,845 chained steps? | Verified on all sampled free-pad steps? |
|---|---:|---:|---:|---:|---|---|---|
| **Phase 1 seed (`never_rbw`, `1715`)** | 786 | 0 | 1,262 | 6,288 (38.4%) | `A,X,Y,NVZC`, ports | Yes (0 give-ups, 0 unsafes) | Yes (34/34, 0 repairs) |
| **Global chained (`best_keep.bin`)** | **810** | **13** | **1,225** | **6,521 (39.8%)** | `A,X,Y`, ports (`S,P` kept) | **Yes — 17,845/17,845** (0 give-ups, 0 unsafes, 1 exit/step) | **Yes — 38/38** (`branch-sweep`, max 13 exits) |
| **34-sample maximal (`best_keep_v4.bin`)** | **1,449** | **192** | **407** | **12,354 (75.4%)** | `A,X,Y,NVZC`, ports | No (fails on unvisited tiles/VRAM steps) | **Yes — 34/34** (max <= 128 exits, 0 give-ups, 0 unsafes) |

#### What the globally verified forget set contains (`best_keep.bin`, 810 full + 13 partial bytes)

The full list of address ranges is tool output about one game and is not kept in this
repository; `forget-find` regenerates it from the cartridge image and a recorded run.
In summary, the 810 fully forgotten bytes are: zero-page temporaries and slots the run
never reads before writing; the unused part of the stack page; 252 of the 256 bytes of
the sprite buffer; object, bounding-box and tile-map slots the run never reads; the raw
controller buffers; and scattered bytes of the game's status area.

- **Partially forgotten RAM bytes in `best_keep.bin` (13 bytes, with forcing PC):**

| Address | Keep mask | Forgotten bits | Role / Forcing instruction |
|---|---:|---:|---|
| **`$074A`** | **`$30`** | `$CF` (6 bits) | P1 joypad latch: **automatically rediscovered** `$074A & $30` (Start/Select only), forced by `$8E84` (`BEQ`, `path_limit`) |
| **`$074B`** | **`$30`** | `$CF` (6 bits) | P2 joypad latch: keeps Start/Select only, forced by `$BA1A` (`total_instr_limit`) |
| **`$0776`** | **`$81`** | `$7E` (6 bits) | Pause status: keeps bit 0 (paused) & bit 7 (debounce) only, forced by `$80F4` (`BCS`, `path_limit`) |
| `$073C` | `$7F` | `$80` (1 bit) | Screen routine task: bit 7 unused, forced by `$8E16` (`JMP ($0006)`, `jump_limit`) |
| `$0750` | `$7F` | `$80` (1 bit) | Area pointer: bit 7 unused, forced by `$9C61` (`BCC`, `path_limit`) |
| `$0755` | `$F0` | `$0F` (4 bits) | Player size/position flag: forced by `$AFA7` (`BCC`, `path_limit`) |
| `$06EE, $06EF` | `$F8, $BC` | `$07, $43` | Sprite data offsets: forced by `$EDF3` (`STA $0200,Y`, `write_limit`) |
| `$06F1, $06F2` | `$E8, $E8` | `$17, $17` | Sprite data offsets: forced by `$F2BE` (`ADC`, `total_instr_limit`) |
| `$0706, $0727, $0747` | `$FE, $7F, $FE` | `$01, $80, $01` | Forced by `$B38B`, `$8181`, `$80F9` (`path_limit`) |

#### Major forcing instructions for kept RAM bytes (`forget_find_v4.log` & `forget_find_v2.log`)

| Forcing PC (opcode) | Failure kind | Bytes forced | Representative addresses | Meaning |
|---|---|---:|---|---|
| `$8E16` (`$6C`, `JMP ($0006)`) | `GIVEUP:jump_limit` | 20–22 | `$000E, $0016-$001A, $0730-$0732, $073C, $0770, $0772` | `JumpEngine` state/enemy/screen dispatch selectors |
| **`$4A07`** (`$00`) | **`UNSAFE:pc_out_of_rom`** | **3** | **`$00E9, $00EA, $0739`** | `EnemyData` pointer bytes — unknown pointer dispatches out of ROM! |
| `$8EBF` / `$8EE4` (`$D0`, `BNE`) | `GIVEUP:path_limit` | 46–59 | `$0300-$0303, $0306-$0333, $0340` | VRAM buffer packet parser (`UpdateScreen`) |
| `$F288` / `$F24E` / `$F20C` | `GIVEUP:path_limit` | 45–53 | `$005C, $006D-$0082, $00A1-$00BB` | Object coordinates & relative sprite positioning |
| `$F28A` / `$F296` / `$E5C1` / `$EDF3` (`$99`, `STA abs,Y`) | `GIVEUP:write_limit` | 15–21 | `$03EE, $06E0-$06F0` | OAM sprite-table offset writes (`$0200,Y`) |
| `$DE20` / `$E007` / `$9448` (`$91`/`$99`) | `GIVEUP:write_limit` | 10–11 | `$0086-$008B, $03A1, $0400, $071C, $0725-$0726` | Block/tilemap buffer indexed writes |
| `$DFA3` / `$DFF5` / `$DD13` / `$DCC4` / `$E115` (`$F0`/`$D0`) | `GIVEUP:path_limit` | 35–71 | `$053B-$066D` | Active level tilemap `$0500-$069F` collision checks |
| `$8111` / `$8197` (`$F0`, `BEQ`) | `GIVEUP:path_limit` | 10–14 | `$0781-$07A0, $07A8-$07AA` | Frame-timer decrement bank & RNG shift register |
| `$F7AC` / `$F378` / `$F375` / `$F5A8` (`$F0`/`$90`) | `GIVEUP:path_limit` | 20–37 | `$07B1, $07B4, $07B6, $07B8-$07BF, $07D7-$07E6` | Sound engine / event-music & score-display branches |
| `$84CA` / `$84D5` (`$90`/`$D0`) | `GIVEUP:path_limit` | 10 | `$0110-$0115, $012C-$0130` | Floatey-number score slots (`$0110..$0130`) |

#### What we expected to forget and could NOT (with exact forcing instructions)

1. **RNG (`$07A7..$07AD`):** Expected all 7 bytes to be forgettable since the shift register
   steps on its own. Locally on 34 samples, 3 bytes (`$07AB..$07AD`) and high bits of
   `$07A7..$07AA` could be forgotten, but across the full 17,845-step run all 7 bytes were
   forced back by `$8111`/`$812E`, `$8F73` (step 187), `$F7AC` (steps 11,413 / 11,474 / 13,445),
   and `$F378` (step 16,535): forgetting RNG forks every enemy spawn/decision that reads it.
2. **Sound engine (`$00FE..$00FF`, `$07B0..$07CA`):** Expected to drop the whole sound bank;
   instead `$00FE-$00FF, $07B0-$07B1, $07B3-$07B4, $07B6, $07B8-$07BB, $07BD-$07BF, $07C1,
   $07C4, $07C6-$07C7, $07CA` were forced by `$F7AC`, `$F73D`, `$F378`, `$F5A8`, `$90DC`
   (matching `docs/lift.md` §4: event-music state flows into level-end timing `$0746`, and
   unknown audio timers fork inside the sound engine).
3. **OAM sprite buffer `$0207` and sprite shuffle/offsets `$06E0..$06F2`:** 252 of 256 OAM
   bytes in `$0200..$02FF` *were* forgotten, but `$0207` (Sprite 1 X, forced by `$BBF5`,
   matching `docs/lift.md` §4's `$CE46: LDA $0207`), `$0226`, `$02A9`, and OAM offset tables
   `$06E0..$06F2` (forced by `STA $0200,Y` `write_limit` at `$F296`/`$F28A`/`$E5C1`/`$EDF3`)
   had to be kept.
4. **VRAM buffers (`$0300-$0301, $0340, $03EC-$03ED`) and active tilemap (`$0500..$069F`):**
   Forced by `UpdateScreen` (`$8EBF`/`$8EE4`), `PrintStatusBarNumbers` (`$8F28`),
   `RenderAreaGraphics` (`$88BD`), and collision branches (`$DFA3`/`$DFF5`/`$DD13`).
5. **Button latch bytes (`$074A`, `$074B`):** Whole bytes cannot be forgotten, but bit-level
   growth automatically dropped the 6 dead bits (`$CF`), keeping only `$30` (Start/Select).

### 3.3 Behavior at the Three Structural Obstacles (`docs/lift-invariant.md`)

[docs/lift-invariant.md](lift-invariant.md) identified three unguarded mutating operations that
block a whole-game per-byte VSA invariant. Probing each obstacle directly in our per-step
abstract machine (`probe-obstacles` on `1715.step.pad` and warpless `1331.step.pad`):

Command:
```sh
timeout 120 build/lift-abs/lift_abs probe-obstacles \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad
timeout 120 build/lift-abs/lift_abs probe-obstacles \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1331.step.pad
```

| Obstacle (`docs/lift-invariant.md`) | Concrete run step(s) probed | Exact abstract step | Perturbed abstract state | Per-step result | Cause / PC |
|---|---|---|---|---|---|
| **SO #1:** `VRAM_Buffer1` (`$0300`) overflowing into `$0340` | `1715` step 5540 (W4-1, `$0300: $34 -> $43`, `$0340 -> $02`); `1715` step 12462 (W8-2, `$0300: $34 -> $43`, `$0340 -> $07`); `1331` step 62143 (W8-2, `$0300: $33 -> $42`) | **Pass** (`exits=1, gave_up=0, unsafe=0`) | `$0300 = Top` | **Give-up** (`write_limit`), `unsafe=0` | `$8F28` (`STA $0301,X`, `op=$9D`) |
| **SO #1b:** Corrupted `$0340` (`VRAM_Buffer2_Offset`) in `RenderAreaGraphics` | `1715` steps 242 (`$071F=$07`) & 246 (`$071F=$03`); `1331` steps 243 & 247 (W1-1 active column render) | **Pass** (`exits=1, gave_up=0, unsafe=0`) | `$0340 = Top` | **Give-up** (`write_limit`), `unsafe=0` | `$88BD` (`STA $0341,Y`, `op=$99`); passes on `$071F ∈ {0,1,2,4,5,6}` |
| **SO #2:** `StaircaseObject` unguarded `DEC $0734` | `1715` step 935 / `1331` step 936 (W1-1, `$0734=$08`, `$0725:$0726=$0B:$06`) | **Pass** (`exits=1, gave_up=0, unsafe=0`) | `$0734 = Top` **or** `join(0, $08)` (1 unknown bit) | **Give-up** (`write_limit`) at step `+1`, `unsafe=0` | `$9B9D` (`STA $06A1,X`, `op=$9D`) |
| **SO #3:** `Setup_Vine` unguarded `INC $0398` | `1715` step 7023 (W4-2, `$0398: $00 -> $02`); `1331` step 8633 (W2-1, `$0398: $00 -> $02`) | **Pass** (`exits=1, gave_up=0, unsafe=0`) | `$0398 = Top` | **Give-up** (`write_limit`), `unsafe=0` | `$B93E` (`STA $039A,Y`, `op=$99`) |

**Key contrast with whole-program VSA:** When `$0300`, `$0340`, `$0734`, and `$0398` remain
concrete at step boundaries, the per-step machine steps through every real-hardware event
(including both real `$0300 -> $43` overflows in `1715`!) without loss of precision. The
instant any of those four bytes becomes unknown (even a single unknown bit on `$0734`), the
per-step machine fails safe as a **`GIVEUP:write_limit`** right at the unguarded indexed
store (`$8F28`, `$88BD`, `$9B9D`, `$B93E`) before RAM corruption can cascade into an R1
unsafe jump (`unsafe = 0` on all three obstacles). Thus none of `$0300`, `$0340`, `$0734`, or
`$0398` can be merged or forgotten across active columns/bumps without relational invariants.

---

## 4. End-to-End Title-Screen Certificate and What Blocks Level 1-1

### 4.1 Certified lower bound: Power-on (`RAM = $00`) to leaving the title screen (`$0770 != $00`)

Target: prove a lower bound on the number of **L**-steps from power-on (all 2,048 RAM bytes
`$00`) to the first step at which `$0770` (`OperMode`) leaves the title screen (`$0770 != $00`),
over **every** 16-bit `(P1, P2)` controller input sequence (`--clock all`, cost `1` per step,
all 16 controller bits unknown on every step).

Commands:
```sh
timeout 120 build/lift-abs/lift_abs gen-cert \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --goal ne:0770:00 --clock all \
    --max-members 5000 --max-depth 27 \
    --out ~/.cache/ratnes/work/lift/abs/smb_title.cert

timeout 120 build/lift-abs/lift_abs_check \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --cert ~/.cache/ratnes/work/lift/abs/smb_title.cert
```

Result (both unjoined and `--join-layer` produce the identical minimal 28-member certificate;
also tested with `--max-depth 60` without `--join-layer`):

| Variant | Certified bound (`lift_abs_check`) | Members | File size | Gen time | Check time | Checked steps / exits | Give-ups | Unsafes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Minimal (`--max-depth 27`, unjoined or `--join-layer`) | **27 steps** | **28** (`Top` + steps `0..26`) | 117,784 B (115 KiB) | 0.008 s | **0.012 s** | 27 / 29 | **0** | **0** |
| Extended exploration (`--max-depth 60`, unjoined) | **27 steps** | 988 | 4,080,664 B (3.9 MiB) | 0.273 s | **0.264 s** | 987 / 2,210 | **0** | **0** |

**Why the bound is 27 and how it compares to [docs/lift-gap.md](lift-gap.md):**
- `lift_abs_check` independently replays reset (verifying post-reset idle state `PC = $8057`,
  `S = $FF` is covered by member 1 with `h = 27` and `$0770 == $00` throughout reset) and then
  re-runs `abs_step_nmi` with `keep = NULL` and `(pad0 = Top, pad1 = Top)` from every member
  with `h > 0`.
- On steps `0..25` (26 steps, `h = 27` down to `h = 2`), all 65,536 two-controller inputs
  collapse to **exactly 1 abstract exit** per step with `$0770 == $00` throughout (26 exits).
- On step `26` (`h = 1`), the handler forks into **3 abstract exits** (no Start/Select, Select
  toggling `$077A`, and P1/P2 Start setting `$0770 = $01` mid-step and at exit). Because
  `h(step 26) = 1`, `h - c = 0`, so all 3 exits are covered by member 0 (`Top, h = 0`), and
  condition 3 (`h <= c = 1` when goal is reachable mid-step) holds cleanly.
- **Comparison with `docs/lift-gap.md` §4.1:** `docs/lift-gap.md` measured via concrete sweeps
  that Start is ignored for `w = 0..25` (26 steps) and first accepted on step `w = 26` (the
  27th NMI step from post-reset, after which `$0770 == $01`). Our independently verified
  certificate proves **`bound = 27` — exact, zero gap**, for **every** 16-bit `(P1, P2)` input
  sequence. (Generating with `--keep best_keep.bin` yields the exact same 28-member
  `bound = 27` certificate, verified by `lift_abs_check` with `keep = NULL` in 0.017 s.)
- **Probing past the title screen toward 1-1 player control (`$0770==1 && $0772==3 && $000E==8`):**
  Running `gen-cert` with `--keep best_keep.bin --max-members 5000` certifies `bound = 29`
  (5,000 members, `lift_abs_check`: `CERT_OK bound=29`, 1.936 s, 0 give-ups, 0 unsafes) before
  hitting the member cap: once step 26 enters interactive polling, `$074A/$074B` bit-4/5 edge
  latches fork across consecutive steps without cross-step merging. Conversely, naively joining
  all exits per layer (`--join-layer`) merges `$0770 = 0` (title) with `$0770 = 1` (game start)
  on step 26 and hits `giveups = 1` on step 27 (`CERT_OK bound=27`), reproducing VSA's PL #2:
  mode bytes `$0770/$0772` must stay partitioned.

### 4.2 What Stops the Same Method from Covering Level 1-1

We ran abstract BFS (`bfs-abs`, all 16 controller bits unknown on every step, 30 s cap per
run) from the same two Level 1-1 checkpoints of `1715` benchmarked in [docs/lift.md](lift.md) §5:
- **`start188`** (step 188, first controllable step in 1-1, `scr = 0`, `vx = 0`), and
- **`start344`** (step 344, mid-1-1 at full running speed `vx = $28`, `scr = 276`).

Commands:
```sh
timeout 180 build/lift-abs/lift_abs bfs-abs \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad \
    --start-step 188 --keep ~/.cache/ratnes/work/lift/abs/best_keep.bin \
    --max-depth 12 --max-states 25000 --max-seconds 30

timeout 180 build/lift-abs/lift_abs bfs-abs \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad \
    --start-step 344 --keep ~/.cache/ratnes/work/lift/abs/best_keep.bin \
    --max-depth 12 --max-states 25000 --max-seconds 30
```

#### Per-step abstract-state growth in Level 1-1 vs. exact BFS (`docs/lift.md` §5)

| Depth | `start188` Exact All RAM (`docs/lift.md`) | `start188` Exact `R_nobtn` (`docs/lift.md`) | **`start188` Abs (`best_keep.bin`)** | `start188` Abs (`keep=ALL`) | `start344` Exact `R_nobtn` (`docs/lift.md`) | **`start344` Abs (`best_keep.bin`)** | **`start344` Abs (`keep=ALL`)** |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 1 | 1 | **1** | 1 | 1 | **1** | **1** |
| 1 | 256 | 34 | **8** (`8.00x`, 0 gu) | 56 (0 gu) | 26 | **7** (`7.00x`, 0 gu) | **7** (`7.00x`, 0 gu) |
| 2 | 30,824 | 314 | **10** (`1.25x`, 6 gu) | 807 (8 gu) | 76 | **21** (`3.00x`, 0 gu) | **19** (`2.71x`, 0 gu) |
| 3 | 937,333 | 2,142 | **45** (`4.50x`, 3 gu) | 1,048+ (16 gu) | 212 | **79** (`3.76x`, 0 gu) | **47** (`2.47x`, 0 gu) |
| 4 | OOM | 11,874 | **201** (`4.47x`, 0 gu) | — | 500 | **199** (`2.52x`, 18 gu) | **107** (`2.28x`, 0 gu) |
| 5 | — | 54,748 | **757** (`3.77x`, 18 gu) | — | 1,092 | **459** (`2.31x`, 54 gu) | **227** (`2.12x`, 0 gu) |
| 6 | — | 212,612 | **277+** (30 s cap) | — | 2,220 | **428+** (22 gu, 30 s) | **471** (`2.07x`, 0 gu) |
| 7 | — | OOM | — | — | 4,252 | — | **859** (`1.82x`, 0 gu) |
| 8 | — | — | — | — | 7,716 | — | **1,541** (`1.79x`, 0 gu) |
| 9 | — | — | — | — | 21,620 | — | **18+** (30 gu, 30 s) |

*(Every run above recorded **`unsafes = 0`**. All give-ups (`gu`) were `GIVEUP:total_instr_limit`
at 2,000,000 instructions/step: 27 on `start188` with `best_keep.bin`, 94 on `start344` with
`best_keep.bin`, and 30 on `start344` depth 9 with `keep = ALL`.)*

#### Ranked diagnosis of what blocks covering Level 1-1

1. **Exponential physics/control divergence (`~2.0×–4.5×` states/step even after collapsing
   all 65,536 inputs):**
   On `start188`, `best_keep.bin` shrinks the frontier by **72×** vs. exact `R_nobtn` at depth
   5 (`757` vs. `54,748`) and by **>20,000×** vs. exact all-RAM (`45` vs. `937,333` at depth 3).
   Even on `start344` with `keep = ALL`, the known-bits domain shrinks depth 8 by **5.0×** vs.
   exact `R_nobtn` (`1,541` vs. `7,716`) because dead button bits stay unknown inside a single
   abstract state. Nevertheless, the frontier still grows **`3.8×–4.5×` per step** on ground
   (`start188`) and **`1.8×–2.7×` per step** in midair/running (`start344`), driven by genuine
   player-control forks that produce distinct `(x, y, vx, vy, subpixel)` bytes:

   | Rank | Fork PC (op) | Unknown source byte (`val/mask`) | Forks (`start188` `best_keep`) | Forks (`start344` `keep=ALL`) | Cause / What would prevent state explosion |
   |---:|---|---|---:|---:|---|
   | 1 | `$F905` (`$B9`, `LDA abs,Y`) | Forgotten sound index (`best_keep` only) | 81,920 spawned (`320` read-limit hits) | 0 | Sound-engine read through forgotten audio RAM (`$07B2/$07B5/$07B7/$07C0`); eliminated by S1 sound removal |
   | 2 | `$B5D1 / $B5DC / $B3AE` (`$D0/$90/$F0`) | `$000C` Left/Right (`00/FC`) | 117,269 | 71,798 | Horizontal movement/acceleration (`$0057`, `$0400`, `$0086`); needs interval/box hull on `(x, vx)` |
   | 3 | `$DEEC` (`$F0`, `BEQ`) | `$000B` Up/Down (`00/FB`) | 1,610 | 51,044 | Pipe/duck/climb check on Down/Up button bits |
   | 4 | `$F288` (`$90`, `BCC`) | Sprite/OAM calc (`00/00`) | 22,965 | 33,966 | Sprite relative-coordinate / OAM loop across diverged X/Y positions |
   | 5 | `$B482` (`$F0`, `BEQ`) | `$000A` A/B (`00/7F`) | 19,647 | 12,336 | Jump/airborne physics (`$001D`, `$009F`, `$00CE`); needs interval hull on `(y, vy)` |
   | 6 | `$8111 / $8197 / $80F9` (`$F0`) | `$0794`, `$0777`, `$0747` (`best_keep` only) | 23,732 | 0 | Unused timers forgotten by `best_keep.bin` fork 2× every step inside the timer loop! |
   | 7 | `$B11B` (`$F0`, `BEQ`) | `$06FC` B-button (`00/FB`) | 9,792 | 6,087 | Run-speed / fireball check |
   | 8 | `$8E84` (`$F0`, `BEQ`) | `$074A & $30` (`00/CF`) | 1,745 | 5,339 | Pause (`$0776`) toggle on Start — forks a paused shadow state on every single step! |

2. **Known-bits give-ups (`total_instr_limit` and `write_limit`) when forgetting or widening
   control/timer bytes:**
   - Look at why `start344` had *fewer* states and *zero* give-ups with `keep = ALL` (`471`
     states, `0` give-ups at depth 6) than with `best_keep.bin` (`459` states at depth 5, `94`
     give-ups): forgetting unused timers (`$0794`, `$0777`, bit 0 of `$0747`) and audio bytes
     (`$07B2/$07B5/$07B7`) that were always zero in `1715` caused the timer/sound loops
     (`$8111`, `$8197`, `$80F9`, `$F905`) to fork on every step and hit `total_instr_limit`.
   - Even with `keep = ALL`, depth 9 of `start344` hit 30 `total_instr_limit` give-ups inside
     `JumpEngine`/`AreaParser` (`$8E04`, `$94EA`, `$94F9`, `$9501`) as diverged horizontal
     positions crossed a 16-pixel column boundary.
   - And as Section 3.3 proved, any coarse state that forgets `$0300`, `$0340`, `$0734`, or
     `$0398` hits immediate `GIVEUP:write_limit` at `$8F28`, `$88BD`, `$9B9D`, or `$B93E`.
3. **What the domain needs next to certify Level 1-1:**
   To close a level with bounded member count (`h(a)` decreasing by `<= 1` per step), states
   at the same `(area = $0750, page = $0725, col = $0726, mode = $0770, task = $0772)` must
   merge via **intervals + exact small value-sets** on `(player_x, player_y, vx, vy, subpixel)`
   (keeping `AreaParser` concrete per column to avoid SO #2, factoring out Pause `$0776` as a
   non-advancing self-loop, and handling S1 audio/OAM removal soundly instead of via trace-only
   forgetting).

---

## 5. Certificate Format (`RATABS01`) and Comparison with `tools/lift/vsa/cert.h`

### 5.1 Binary certificate format (`tools/lift/abs/cert.h`)

A certificate file is a flat, fixed-record-size binary stream (little-endian host integers,
explicit zeroed padding, `_Static_assert` verified for macOS arm64 / x86-64 Linux parity and
simple parsing by a proved Rattle checker in `crates/lift/`):

1. **Header (`AbsCertHeader`, 2,200 bytes):**
   - `magic[8]`: `"RATABS01"`, `version = 1`.
   - `bound_T` (`uint32_t`): claimed lower bound `T`.
   - `n_members` (`uint32_t`): number of `AbsCertRecord` entries following the header (`1..1,000,000`).
   - `init_index` (`uint32_t`): member index covering post-reset idle state(s) with `phase == 0` and `h >= bound_T`.
   - `clock_mode` (`uint32_t`): `0 = CERT_CLOCK_ALL_STEPS` (every step costs `1`),
     `1 = CERT_CLOCK_AFTER_START` (before Start costs `0`, on/after Start costs `1`, partitioning
     `{0..255}^2` into 3 input cubes on bit 3 `0x08`).
   - `ram_fill` (`uint8_t`, default `0x00`) + 3 zero padding bytes.
   - `rom_sha1[20]` and `prg_sha1[20]`: SHA-1 of the full iNES file and canonical 32 KiB PRG-ROM.
   - Step limits (`read_limit`, `write_limit`, `jump_limit`, `max_paths`, `max_instrs`,
     `max_exits`, `max_total_instrs`).
   - `goal` (`GoalSpec`, 36 bytes): up to 8 conjunctive clauses `RAM[addr] op val` (`eq/ne/ge/le`).
   - `keep` (`KeepMask`, 2,056 bytes): generator metadata recording the forget set used during
     search (ignored by the checker, which always steps with `keep = NULL`).
2. **Member table (`n_members × AbsCertRecord`, 4,128 bytes each):**
   - `state` (`AbsState`, 4,120 bytes): canonical known-bits state (`is_top ∈ {0,1}`, `pc`,
     `A/X/Y/S/P`, `shift[0..1]`, `strobe`, 64-bit-aligned `ram_val[2048]` and `ram_mask[2048]`,
     zeroed padding).
   - `h` (`uint32_t`): claimed lower bound on remaining steps from every concrete state in `state`.
   - `phase` (`uint8_t`, `0` or `1`) + 3 zero padding bytes.

**Standalone verification (`tools/lift/abs/cert_check.c` -> `lift_abs_check`):**
Links only `cert_check.o`, `rom.o`, and `step.o` (zero generator/worklist/search-loop code).
Builds a game-agnostic exact subset index over the always-known RAM bytes of each phase's
non-Top members directly from the loaded file, and audits five conditions:
1. **Power-on:** `abs_run_reset(rom, ram_fill)` succeeds with zero unsafes, zero give-ups,
   and no mid-step goal (if `bound_T > 0`); every post-reset exit is covered by a
   not-yet-started (`phase == 0`) non-Top member with `h >= bound_T`.
2. **Not-yet-started transitions (`phase == 0` in `CERT_CLOCK_AFTER_START`):** stepping with
   `keep = NULL` under the three input cubes covering `{0..255}²`:
   - neither controller holds Start (`pad0 = 00/08, pad1 = 00/08`, `cost = 0`): every exit
     is covered by a `phase == 0` member with `h' >= h`;
   - Controller 1 holds Start (`08/08, Top`, `cost = 1`) or Controller 2 holds Start
     (`Top, 08/08`, `cost = 1`): every exit is covered by a `phase == 1` (started) member
     with `h' >= max(0, h - 1)`.
3. **Started transitions (`phase == 1`, or `phase == 0` in `CERT_CLOCK_ALL_STEPS`):**
   stepping with `keep = NULL` under `(Top, Top)` (`cost = 1`): every exit is covered by a
   started member with `h' >= max(0, h - 1)`.
4. **End condition:** no member with `h > 0` contains a state satisfying the end condition
   (`goal_may_hold`), and no step from a member with `h > cost` may make the end condition
   hold at any instruction boundary (`may_hit_goal_mid_step`).
5. **Safety and no give-ups:** every non-Top member is stepped (regardless of `h`) and must
   produce zero unsafes (R1 safety check + `$4015` bit-4 DMC check + §2 side conditions) and
   zero give-ups; `Top` (`is_top == 1`) is permitted only with `h == 0` and `phase == top_phase`
   (`1` in `AFTER_START`, `0` in `ALL_STEPS`).

Every condition (1–5) plus `$4015` bit-4 rejection, wait-before-Start invariance, and
Controller-2-only Start is pinned by synthetic ROM tests in `tests/test_lift_abs.py`.

### 5.2 How `tools/lift/abs`'s `AbsState` differs from `tools/lift/vsa/cert.h`

The two tools solve different subproblems of [docs/optimality.md](optimality.md) and intentionally
keep separate abstract states and certificate formats:

| Aspect | `tools/lift/abs` (`RATABS01`, `state.h`/`cert.h`) | `tools/lift/vsa` (`RATVSA01`, `abs_step.h`/`cert.h`) |
|---|---|---|
| **What a certificate proves** | **Step-count lower bound `T`** ([docs/optimality.md](optimality.md) §3): closed set of step-boundary states with distance `h(a)` and R1 safety. | **Reachable CFG invariant `I`** ([docs/lift-invariant.md](lift-invariant.md)): per-PC inductive invariant over reset + NMI body proving safety & S3–S6 properties. |
| **Granularity of certified nodes** | **Idle-loop step boundaries only** (checker re-executes the entire NMI handler via `abs_step_nmi`). | **Per-PC CFG nodes** inside reset and NMI body (checker replays straight-line runs + single terminal instruction/JumpEngine + explicit partition splits). |
| **Per-byte abstract domain** | **Known-bits** `Ab = (val, mask)` — **2 bytes/RAM byte** (4,120 B total state), fast 256-word bitmask ops; cannot represent arbitrary sparse sets without over-approximating to bit hull. | **Exact 256-bit value-set** `Val = uint64_t[4]` — **32 bytes/RAM byte** (~66 KiB in-memory state), exact on sparse non-contiguous sets (metatiles, enemy IDs, jump tables). |
| **Flags (`P`)** | Stored directly as an `Ab` (`(val, mask)` with `U=1, B=0`). | Dual bitmasks `(p_can0, p_can1)`. |
| **Controller & PPU state** | Persists `shift[0..1]` (`Ab`) and `strobe` (2-bit set) in `AbsState`; transient `$2006/$2007` CHR-ROM state lives only inside `ExecPath` (initialized unknown each NMI). | Controllers modeled as unknown oracle inputs; no `shift`/`strobe` or CHR-ROM state in `AbsState`. |
| **Side-condition tracking** | Transient `SideCond` inside `ExecPath` (`disabled`, `read_2002`, `enabled`, `entry_s`, `idle_pc`), verified on every path of each NMI step. | Persisted in every CFG node's `AbsState` (`nmi_en`, `nmi_disabled`, `vbl_cleared`, `in_reset`) because edges cross individual instructions. |
| **Provenance & paired pointers** | Small transient `Provenance` inside `ExecPath` (dropped at join & never serialized); no `Ptr16Slot`. | Rich persisted `Provenance` (affine RAM aliases, ROM-table inverse, spilled `srom_*`, carry-split) + up to 8 `Ptr16Slot`s serialized in every CFG node. |
| **On-disk layout** | **Fixed-size records** (`2,200 B` header + `n × 4,128 B` records, zero-padded, `_Static_assert` checked) — direct O(1) indexed access, trivial binary reader in Rattle. | **Variable-length tagged stream** (`cert_write_val` tags `0..4`, variable `Ptr16` lists, explicit CFG edges & split addresses). |
| **ROM identity check** | Full file SHA-1 (`rom_sha1[20]`) + canonical 32 KiB PRG SHA-1 (`prg_sha1[20]`). | 64-bit FNV-1a hash of PRG + reset/NMI vectors (`rom_hash`). |

---

## 6. First Lower Bound on the Theorem's Own Clock

### 6.1 Exact statement proved by the certificate

For the cartridge image `Super Mario Bros. (W) [!]` (checked by full-file and 32 KiB PRG
SHA-1 in the certificate header), power-on RAM all `$00`, both controllers free on every
step (`{0..255}²`), no Reset:

> **Every** run of **L** that reaches the end condition (`$0770 == 2` and `$075F == 7`)
> takes at least **`B`** steps counted from the first step in which Start is held on either
> controller, that step included; and on every such run, at every state before the bound is
> reached, Theorem R1's safety check holds (program counter and instruction bytes in
> `$8000..$FFFF`, `I` set, official opcodes only, no `BRK`, no read-modify-write on
> `$4016`), the §2 frame-counting side conditions hold, and no write to `$4015` has bit 4
> (`$10`, DMC sample channel enable) set.

**What this bound is conditional on:**
1. That the NTSC console projects to the lifted machine **L** (**Theorem R1** in
   [docs/optimality.md](optimality.md) §1, currently proved conditionally from seventeen
   component hypotheses and not yet discharged for the executable console in `crates/nes`).
2. That our C abstract step (`tools/lift/abs/step.c`) and standalone checker
   (`tools/lift/abs/cert_check.c`) are sound (they are extensively tested against
   `tools/lift/exact` and synthetic ROMs, not yet formally proved in Rattle).

### 6.2 Partition key selection and Phase-0 closure

Naive whole-layer joining failed at step 26 because merging Title Screen (`$0770 = 0`) with
Game Start (`$0770 = 1`) causes immediate give-ups. `part-cert` instead partitions members
by a key (`pc` + selected RAM bytes with per-byte bitmasks, plus the `started` phase bit)
and joins only within a key. Whenever a join causes a give-up or unsafe step, `part-cert`
binary-searches the widened bytes to isolate the culprit(s), minimizes each culprit's
bitmask to the exact bits needed, logs the retry (`AUTO_KEY`), and restarts.

Starting from the `jump_limit` / `write_limit` forcers discovered by `forget-find` and
adding the Title/Demo timer selectors (`$077F`, `$07A2`, `$077A`, `$0780`) so `DemoTimer`
remains exact across Title Screen `Select` presses (preventing the 21× Demo duplication that
otherwise arises when `$07A2` widens across `$077F`), one automatic refinement retry
(`AUTO_KEY retry=1`, `total_instr_limit @ $95E9 op=$29`) isolated a single bit of the frame
counter (`$0009:02`, 2× instead of 256×). With the resulting 28-byte key (27 full bytes +
1 single-bit byte), Phase 0 (`no-Start`, `cost = 0`) closed completely over boot, the
interactive title screen, the entire 1,500-frame demo, and its return to the title screen
with **`0` give-ups and `0` unsafes** (`83,389` Phase-0 members, `286,316` chaotic-fixpoint
steps).

Independently checked milestone 1 (Phase-0 closure alone, proving at least 1 step after
Start with R1 safety and `$4015` bit-4 exclusion across all reachable pre-Start states):
```sh
timeout 360 build/lift-abs/lift_abs_check \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --cert ~/.cache/ratnes/work/lift/abs/smb_stage1.cert --threads 4
# CERT_OK bound=1 members=83390 checked_steps=250167 checked_exits=1180569 unsafes=0 giveups=0 time=255.556s
```

### 6.3 Stage 3.1: Power-on through Start to Level 1-1 loading (`B = 153`)

Pressing Start on a pre-Start state has two outcomes:
- During boot/title loading, Start is ignored and the successor stays in a Phase-0 key;
  `part-cert` closes those `phase == 1` states in a chaotic fixpoint (`p1_loop`, `50,408`
  members) so they never expand into BFS layers.
- On the title screen or during the demo, Start immediately sets `$0770 = 1, $0772 = 0`
  (leaving demo RAM intact for one step before `InitializeGame` clears `$0000..$076F` on
  step `d = 2`). Layer 1 (`71,936` demo/title Start states) therefore collapses to `9,230`
  at `d = 2`, `74` at `d = 3`, and exactly **`42` members per layer** (`21` values of
  `$077F` × `2` values of `$077A`) from `d = 7` through `d = 151` (`0.21 s` for all 145
  loading layers, `max_br = 1`, `0` give-ups, `0` unsafes).

Every layer where branching exceeds 1 in Stage 3.1 (`part_stage31.log`, `53.232 s` from
the saved Phase-0 + `p1_loop` checkpoint; `332.000 s` to build `p1_loop` + Layer 1 from
Phase 0):

| Depth `d` | `in` | `raw_exits` | `max_br` | `out` | `reused` | Why branching > 1 |
|---:|---:|---:|---:|---:|---:|---|
| 1 | 71,936 | 273,216 | 41 | 9,230 | 255,516 | Demo/title Start exits clearing RAM (`InitializeGame`) or re-entering `p1_loop` |
| 2–6 | 9,230→55 | 9,280→65 | 5 | 74→48 | 9,172→17 | Remaining pre-load frames settling into `p1_loop` and `InitializeGame` |
| 7–151 | 42 | 42 | **1** | 42 | 0 | Deterministic Level 1-1 interim/loading (`21` `$077F` phases × `2` `$077A` values) |
| 152 | 42 | 46 | 3 | 42 | 0 | First interactive frame on fastest `$077F` phase (Pause `$0776` & control fork) |
| 153 | 42 | 42 | 2 | 42 | 0 | `gu = 2` on the fastest `$077F` phase where `$0776` (Pause) was joined |

Independently checked Stage 3.1 certificate:
```sh
timeout 580 build/lift-abs/lift_abs_check \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --cert ~/.cache/ratnes/work/lift/abs/smb_stage31.cert --threads 4
# CERT_OK bound=153 members=221412 checked_steps=388189 checked_exits=1613428 unsafes=0 giveups=0 time=337.301s
```

### 6.4 Stage 3.2: Pushing `B` into Level 1-1 (`B = 156`, certified) and what blocks `d = 157`

Applying a safe post-step forget mask (`oam_zp_keep.bin`: 274 dead OAM/ZP-scratch/unused-stack
bytes forgotten from `d >= 152` onward, applied *after* `abs_step_nmi(..., keep=NULL)` so
every raw exit checked by `lift_abs_check` is strictly covered regardless of
`try_lossless_one_byte_merge` pairing order) and raising the per-step instruction/exit caps
in the certificate header (`max_total_instrs = 48,000,000`, `max_exits = 4,096`) pushes the
independently checked lower bound two full controllable gameplay steps into Level 1-1:

**Certified lower bound on the theorem's own clock: `B = 156` steps** (vs. `154` steps from
Start to the first controllable frame in `1715`, and `17,826` steps for the full run).

Commands:
```sh
timeout 90 build/lift-abs/lift_abs part-cert \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --goal eq:0770:02 --goal eq:075F:07 --clock start \
    --load-p0 ~/.cache/ratnes/work/lift/abs/smb_d7.ckpt \
    --keep ~/.cache/ratnes/work/lift/abs/oam_zp_keep.bin --keep-from-depth 152 \
    --no-p1-join --max-total-instrs 48000000 --max-exits 4096 --max-retries 0 \
    --max-members 350000 --max-depth 155 --max-seconds 75 --threads 4 \
    --out ~/.cache/ratnes/work/lift/abs/smb_B156.cert
# PART_CERT_DONE bound=156 unreachable=0 members=221639 (p0=83389 p1=138249 total_explored=223673) depth=155 key_len=28 bf_iters=4 gu=0 un=0 hit_limit=0 time=81.031s

timeout 580 build/lift-abs/lift_abs_check \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --cert ~/.cache/ratnes/work/lift/abs/smb_B156.cert --threads 4
# CERT_OK bound=156 members=221639 checked_steps=388416 checked_exits=1630117 unsafes=0 giveups=0 time=515.482s
```

#### Growth curve entering Level 1-1

| Depth `d` | `in` (post-step `keep`, `B=156` cert) | `raw_exits` | `max_br` | `out` | `gu` / `un` | Step time | Phase / Event |
|---:|---:|---:|---:|---:|---:|---:|---|
| 7–151 | 48→42 | 48→42 | 1 | 47→42 | 0 / 0 | 0.97 s total | Deterministic 1-1 loading (`21 × 2`) |
| 152 | 42 | 46 | 3 | 46 | 0 / 0 | 0.01 s | Fastest `$077F` phase enters pre-control/Pause |
| 153 | 46 | 52 | 2 | 52 | 0 / 0 | 0.05 s | Pre-control + Pause shadow states |
| 154 | 52 | 144 | 23 | 144 | 0 / 0 | 2.91 s | **1st controllable step in 1-1** (`1715` step 188) |
| 155 | 144 | 2,322 | 57 | 2,034 | 0 / 0 | 76.56 s | **2nd controllable step in 1-1** (14.1× jump!) |
| 156 *(probe)* | 348 *(in-step keep)* | 4,196 | 39 | 2,880 | 12 / 0 | 151.13 s | **3rd controllable step** (`8.3×` growth, 12 `total_instr_limit` give-ups) |

*(Note on checker validation: an earlier attempt applying `oam_zp_keep.bin` *inside*
`abs_step_nmi` before `try_lossless_one_byte_merge` was caught and rejected by
`lift_abs_check` at member 221,460 because `try_lossless_one_byte_merge` is order-dependent
when OAM bytes are cleared vs. kept; applying `state_apply_keep` *after*
`abs_step_nmi(..., keep=NULL)` resolved the mismatch and passed `lift_abs_check` with
`CERT_OK bound=156`.)*

#### What dominates and blocks `d = 156 -> 157` (measurements, no new domain added)

1. **Known-bits interval loss on a 6-slot RNG check (`$B9D2..$B9DA`) — 86.3% of all forks on
   active Level 1-1 states:**
   Profiling the failing `d = 156` state (`FAIL_FORKS`, 500k instructions) shows
   **3,750 of 4,347 forks (86.3%)** occur at a single `BCS` (`$B9D4`) reading unknown RNG
   bytes (`$07A8..$07AD`, which genuinely reach all values after arbitrary title-screen wait).
   The code masks an RNG byte to `[0..15]` (`00/F0`), compares `CMP #$06; BCS`, and indexes
   a 6-byte table (`$046B,Y`) on the `< 6` branch. In a pure known-bits domain, the hull of
   `[0..5]` is `00/F8 = {0..7}`, leaking the two out-of-bounds indices `Y = 6, 7` into
   non-zero RAM (`$0471/$0472`) and spawning a phantom branch (`$B9DA: BEQ`) inside a
   6-iteration loop (`~0.5 s` / `20–48M` instructions per active Level 1-1 state).
   - **Exact fact needed:** an **unsigned interval `[0..5]`** on `A`/`Y` across `$B9D2..$B9D7`
     (which keeps `LDA $046B,Y` strictly inside `$046B..$0470 = $00`, eliminating the phantom
     branch and collapsing the 6-iteration loop).
2. **Same-key physics/subpixel/timer proliferation (`2,664` same-key pairs at `d = 157`):**
   At `d = 157` (`2,880` members, `part_B_max.log`), **`2,664` of `2,880` members (92.5%)**
   share the exact same 28-byte partition key as another member (`170` groups of size `> 1`,
   largest group **`187` members with identical key**). The top non-key bytes differing
   between members with the **same key** are:
   - Animation / skid / jump timers: **`$0781`** (`61.0%` of pairs, `[$00..$07]`),
     **`$0783`** (`40.1%`, `[$00..$0A]`), **`$0701`** (`41.1%`, `[$00..$01]`),
     **`$06D5`** (`27.6%`, `[$00..$B8]`).
   - Horizontal & vertical subpixel accumulators / force tables: **`$0400`** (`57.5%`,
     `[$00..$F0]`), **`$0702`** (`49.5%`, `[$00..$E4]`), **`$0705`** (`44.9%`, `[$00..$F8]`),
     **`$06FF`** (`15.8%`), **`$0450/$0456`** (`15.4%`), **`$0433/$0709`** (`10.0%`).
   - Facing / moving direction & joypad latches: **`$06FC`** (`52.9%`), **`$0033`** (`45.9%`,
     `[$00..$02]`), **`$000A/$000D`** (`30.2%`), **`$0045`** (`11.4%`, `[$00..$02]`).
   - **Exact domain/relations needed next:** joining these same-key states in pure known-bits
     widens subpixel velocity and facing/jump flags to bit-hulls that hit `path_limit` /
     `total_instr_limit` on the next step (`d = 155` in `part_11_probe.log`). Merging them
     requires **intervals** on horizontal motion `($0086, $0057, $0400, $0705)` and vertical
     motion `($00CE, $009F, $0433, $0709)` plus **relational invariants** tying `sign($0057)`
     to `$0045` (moving direction) and `$00CE` to `$001D` (airborne/ground state).

---

### 6.5 Summary of independently checked theorem-clock certificates

| Certificate | Certified `B` (`lift_abs_check`) | Members (`p0` / `p1` / `Top`) | Checked steps | Checked exits | Unsafes | Give-ups | Check time |
|---|---:|---:|---:|---:|---:|---:|---:|
| Phase-0 closure (`smb_stage1.cert`) | **1** | 83,390 (`83,389 / 0 / 1`) | 250,167 | 1,180,569 | **0** | **0** | 255.556 s |
| Stage 3.1: 1-1 load (`smb_stage31.cert`) | **153** | 221,412 (`83,389 / 138,022 / 1`) | 388,189 | 1,613,428 | **0** | **0** | 337.301 s |
| **Stage 3.2: into 1-1 (`smb_B156.cert`)** | **156** | **221,639** (`83,389 / 138,249 / 1`) | **388,416** | **1,630,117** | **0** | **0** | **515.482 s** |

---

## 7. Behavior on the Two Attack Overflows (`docs/lift-attack.md`)

[docs/lift-attack.md](lift-attack.md) established two concrete RAM-corrupting overflows
reachable from power-on RAM `$00` without Reset: the display buffer (`$0300 -> $0340 ->
$0363..$0366`) and the 5-slot object scan (`$06CF -> $0014, $001B`).

### 7.1 All-bits-known replay against `tools/lift/exact`

Commands (run with the `$4015` bit-4 DMC check active):
```sh
timeout 60 build/lift-abs/lift_abs replay-exact \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/attack/m1_4313_12_fuzz/hit_0001_bound_max_0300_49.step.pad
timeout 60 build/lift-abs/lift_abs replay-exact \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/attack/m6_fuzz_adv/hit_0093_bound_max_0340_26.step.pad
timeout 60 build/lift-abs/lift_abs replay-exact \
    --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/attack/m2_w44_dup_overflow.step.pad
```

| Attack witness (`~/.cache/ratnes/work/lift/attack/...`) | Steps | RAM match vs `tools/lift/exact` | Give-ups | Unsafes (incl. `$4015`) | Time |
|---|---:|---|---:|---:|---:|
| M1a: `m1_4313_12_fuzz/hit_0001_bound_max_0300_49.step.pad` (`$0300=$49`, `$0340=$01`) | 3,398 / 3,398 | **Exact (2,048/2,048 B)** | 0 | 0 | 0.485 s |
| M1b: `m6_fuzz_adv/hit_0093_bound_max_0340_26.step.pad` (`$0340=$26`, `$0363..$0366=$24`) | 30,887 / 30,887 | **Exact (2,048/2,048 B)** | 0 | 0 | 5.564 s |
| M2: `m2_w44_dup_overflow.step.pad` (`$06CF=$05`, `$0014=$84`, `$001B=$2D`) | 32,434 / 32,434 | **Exact (2,048/2,048 B)** | 0 | 0 | 5.793 s |

### 7.2 What abstract members containing each overflow do (`probe-attack`)

Command (all 16 controller bits free on every probed step):
```sh
timeout 60 build/lift-abs/lift_abs probe-attack --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/attack/m1_4313_12_fuzz/hit_0001_bound_max_0300_49.step.pad --step 3397 --kind m1a
timeout 60 build/lift-abs/lift_abs probe-attack --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/attack/m6_fuzz_adv/hit_0093_bound_max_0340_26.step.pad --step 30885 --kind m1b
timeout 60 build/lift-abs/lift_abs probe-attack --rom ~/.cache/ratnes/work/lift/rom/smb.nes \
    --step-pad ~/.cache/ratnes/work/lift/attack/m2_w44_dup_overflow.step.pad --step 32413 --kind m2
```

| Overflow scenario (all 16 controller bits unknown) | Outcome | Exits | PC / reason if give-up |
|---|---|---:|---|
| M1a exact pre / post+1 (`$0300=$49, $0340=$01`) / post+2 | **Sound member (includes damage)** | 13 | none (`unsafe=0`) |
| M1a post+1 joined (`$0300=join(0,$49), $0340=join(0,$01)`) | **Sound member (includes damage `$0340=$00/FE`)** | 13 | none (`unsafe=0`) |
| M1b exact pre / post+1 (`$0340=$09`) / post+2 (`$0340=$26, $0363..$0366=$24`) | **Sound member (includes damage)** | 13 | none (`unsafe=0`) |
| M1b pre-cascade joined (`$0340=join(0,$09)` during column render) | **Give-up (`write_limit`)** | 1 | `$88FD` (`STA $0344,X`), `unsafe=0` |
| M1b post-cascade joined (`$0363..$0366=join(0,$24)`) | **Sound member (includes damage `$0363..$0366=$00/DB`)** | 13 | none (`unsafe=0`) |
| M2 exact pre / post+1 (`$06CF=$05, $0014=$84`) / post+2 (`$001B=$2D`) | **Sound member (includes damage)** | 5 | none (`unsafe=0`) |
| M2 post+1 joined (`$06CF=join(0,$05), $0014=join(0,$84)`) or `join(pre, post+1)` | **Give-up (`jump_limit`)** | 1 | `$8E16` (`JMP ($0006)`), `unsafe=0` |
| M2 post+2 joined (`$0014=join(0,$84), $001B=join(0,$2D)`) | **Sound member (includes damage `$0014=$00/7B, $001B=$00/D2`)** | 9 | none (`unsafe=0`) |
| M2 post+2 exact `$0014`, joined (`$001B=join(0,$2D)`) | **Sound member (includes damage `$001B=$00/D2`)** | 5 | none (`unsafe=0`) |

**Conclusion:** Neither overflow ever produces an unsafe step (`unsafe = 0` throughout).
Whenever the indexing offset bytes (`$0300`, `$0340`, `$06CF`) stay in the partition key,
our abstract step covers both overflow paths cleanly as **sound members that carry the
corrupted bytes (`$0363..$0366`, `$0014`, `$001B`)**, and the damaged target bytes can even
be joined with undamaged `$00` without triggering a give-up. Joining across the index bytes
themselves (`$0340` or `$06CF`) fails safe as a give-up (`write_limit` at `$88FD` or
`jump_limit` at `$8E16`), which partitioned auto-key refinement prevents by keeping those
index bytes in the partition key. Thus the partitioned certificate method **can** cover both
overflow paths without excluding them.

