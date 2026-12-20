# Exact Lifted Machine (`tools/lift/exact`)

`tools/lift/exact` is an untrusted C interpreter and measurement toolkit for the lifted NES
machine **L** defined in [docs/optimality.md](optimality.md). It loads any NROM (mapper 0)
iNES image at run time, runs its reset routine to the idle loop (step 0) and one NMI handler
per step thereafter, enforces the reduction's side conditions, and provides instrumentation for
console equivalence, oracle-policy invariance, speed, live-in/taint flow, button equivalence,
and breadth-first search.

Nothing about any specific game is hardcoded in `tools/lift/exact`: ROM paths, traces, seed
addresses, key masks, and progress-coordinate addresses are passed via CLI flags or
environment variables (`RATNES_SMB_ROM`, `RATNES_CORPUS`, `RATNES_LIFT_WORK`,
`RATNES_SMB_TRACE`, with `~`-relative defaults).

Every number in the tables below is **measured** on `Super Mario Bros. (W) [!]` (SHA-1 in
`tools/compare/corpus/smb_runs.json`) on an Apple Silicon arm64 host (12 cores, 32 GiB RAM,
Apple clang `-O3`), compared against console traces from `ratnes` (`ratnes-fast`).

---

## Building and Running

```sh
make -C tools/lift/exact
```

This builds `tools/lift/exact/liblift.a` (C library API in `lift.h`: `lift_load_rom`,
`lift_init`, `lift_step`, `lift_step_fast`, `lift_state_hash`, `lift_state_eq`) and the CLI
`tools/lift/exact/lift-exact`:

```sh
# Compare against a console ramtrace-1 file and emit lag-aligned per-step pad inputs
tools/lift/exact/lift-exact run ROM --pad RUN.pad --compare TRACE.ramtrace.gz \
    --write-step-pads RUN.step.pad

# Check RAM invariance across 5 oracle policies (alt1, delay5, random, alt1_inv, delay13)
tools/lift/exact/lift-exact policy-check ROM RUN.step.pad

# Benchmark 1-core speed (with and without state copies) and instructions per step
tools/lift/exact/lift-exact bench ROM RUN.step.pad --iters 20

# Measure live-in RAM bytes and dynamic taint closure R from seed addresses
tools/lift/exact/lift-exact analyze ROM --seeds 0770,075F,071A,071C \
    --write-R R.txt RUN1.step.pad [RUN2.step.pad ...]

# Sweep all 65,536 (pad1, pad2) combinations at every step of a run
tools/lift/exact/lift-exact buttons ROM RUN.step.pad --key @R.txt \
    --mask2-byte 074A:30 --mask2-byte 000D:00 --threads 12

# Exact or budget-pruned BFS (256 controller-1 inputs, controller 2 released)
tools/lift/exact/lift-exact bfs ROM RUN.step.pad --start-step 188 \
    --key @R.txt --mask-byte 074A:30 --mask-byte 000D:00 --max-depth 20 --max-mem-mb 2048
```

Python batch drivers live alongside the C sources:
- `tools/lift/exact/fetch_traces.py` / `builder_trace_worker.py` — batch-captures `ratnes`
  console RAM traces on the remote builder.
- `tools/lift/exact/run_experiments.py` — runs `compare`, `policy`, and `analyze` across the
  full corpus.
- `tools/lift/exact/run_bfs_suite.py` — runs the exact and budgeted BFS suites.

---

## 1. Machine Model, Oracle Policies, and Side Conditions

### State and step definition

`LiftState` is a flat 2,070-byte plain-data struct (`ram[2048]`, `a/x/y/s/p`, `pc`, `idle_pc`,
`idle_s`, `nmi_enabled`, `vblank`, `strobe`, `shift[2]`, plus 6 bytes of optional `$2006`/`$2007`
CHR-ROM read state described below) that can be copied with `memcpy`, compared with `memcmp`,
and hashed directly.

- **Step 0 (`lift_init`)**: power-on 2A03 state (`A=X=Y=0`, `S=$FD`, `P=$24`, `PC=($FFFC)`),
  running instructions until execution closes a loop in ROM while `nmi_enabled == 1`.
- **Step k (`lift_step`)**: from `idle_pc`, injects one vertical-blank tick (`vblank = 1`),
  performs NMI entry through `($FFFA)`, and executes official 2A03 instructions until `RTI`
  returns to `idle_pc` with `S == idle_s`.

### Side conditions checked (stop and report on violation)

1. **Unofficial opcode** (`unofficial_opcode`): any opcode outside the 151 official 2A03 opcodes.
2. **Jump or return into RAM** (`jump_or_return_into_ram`): `JMP`, `JMP (ind)`, `JSR`, `RTS`,
   `RTI`, `BRK`, or RESET/NMI vector targeting `$0000-$1FFF`.
3. **Execution outside PRG-ROM** (`pc_outside_rom`): any instruction fetch or control transfer
   targeting `$2000-$7FFF`.
4. **Stack pointer out of declared range / wraparound** (`sp_out_of_range`, `sp_wraparound`):
   `S < sp_min` or `S > sp_max` (configurable via `--sp-min`/`--sp-max`), or push at `$00` /
   pull at `$FF`. Across all 20 runs measured below, SP remained strictly inside `[$E6, $FF]`.
5. **NMI enabled before last write prior to `RTI`** (`nmi_enabled_before_last_write`): any
   memory or MMIO write after `$2000.7` transitions to 1 before `RTI`, or enabling NMI twice.
6. **Missing `$2002` read between disabling and enabling NMI**
   (`no_2002_read_between_nmi_disable_and_enable`): handler must write `$2000.7 = 0`, read
   `$2002` (clearing `vblank`), and only then write `$2000.7 = 1` before `RTI`.
7. **Write to `$2000` inside the idle loop** (`write_2000_in_idle_loop`): any write to `$2000`
   (or its `$2000-$3FFF` mirrors) between entering and closing the post-reset idle loop.
8. **Bad `RTI` return or NMI left disabled** (`rti_bad_return_target`, `nmi_disabled_at_rti`,
   `nmi_not_enabled_for_step`).

### Oracle policies and key finding: CHR-ROM reads through `$2007`

To make `$2002` polling loops exit (reset VBlank waits and sprite-0-hit wait loops for bit 6
clear then set), the weakest game-agnostic policy is **`alt1`**, which toggles the low 7 bits
of `$2002` on every poll (`0x00`, `0x7F`, `0x00`, `0x7F`, ...) and injects a VBlank tick on
`$2002` polls during reset. We tested 5 distinct policies across all 20 runs:
- `alt1`: toggle every 1 poll, joypad open-bus bits 5–7 = `0x00`, other oracle reads `0x00`
- `delay5`: 5 polls low then 5 polls high, joypad open-bus = `0x40`
- `random`: xorshift64 random byte on every oracle read and joypad open-bus bits 5–7
- `alt1_inv`: opposite phase of `alt1`, other oracle reads `0xFF`, joypad open-bus = `0xE0`
- `delay13`: 13 polls low then 13 polls high, other oracle reads `0x55`, joypad open-bus = `0x40`

**Finding (important for `docs/optimality.md` and Theorem R1):**
Super Mario Bros. reads **CHR-ROM (`$1EC0-$1FF9`, 314 bytes)** through `$2006`/`$2007`
(`PPUADDR`/`PPUDATA`) on the title screen (step 23, console frame 27 -> 28, copying the title
screen nametable packets into RAM `$0300-$0439`, leaving pointer high byte `$0001 = $04`).
Every other PPU/APU read in the entire game is `$2002`.

| Mode (measured across 5 policies) | Runs checked | Total steps | Policy-dependent steps | Policy-dependent RAM addresses |
|---|---:|---:|---:|---|
| Pure **L** (`--no-chr-2007`, `$2007` is oracle) | `1715`, `1331`, `2977` | 179,640 | 2 per run (steps 23–24) | 315 bytes: `$0001`, `$0300-$0439` |
| Pure **L** (`--no-chr-2007`, runs returning to title) | `1962`, `idle40k`, `select5k` | 112,169 | 38 / 52 / 14 | 317 bytes: `$0001`, `$01FC`, `$0300-$0439`, `$0778` |
| **L + CHR-ROM `$2007` read** (default `chr_2007=1`) | **All 20 runs** | **1,030,359** | **0** | **None (0 bytes)** |

Diagnosis of pure **L** (`--no-chr-2007`):
- On step 23, `$2007` fills `$0300-$0439` with oracle bytes (on console: CHR-ROM `$1EC0-$1FF9`).
- On step 24, the VRAM buffer flusher parses `$0300-$0439` as VRAM update packets until a `$00`
  terminator, updating `$0001` (pointer high byte), `$0778` bit 2 (PPU increment +1/+32 flag),
  and stack slot `$01FC`.
- Theorem R1 still holds for pure **L** (the CHR-ROM bytes are one valid oracle sequence), but
  an abstract interpreter treating `$2007` as unknown would make `$0300-$0439` unknown on step
  23 and then branch on unknown packet headers/lengths on step 24 (potentially walking past
  `$0439` if no terminator is guaranteed). Adding the game-agnostic 6-byte `$2006`/`$2007`
  CHR-ROM read path (`v`, `t`, `w`, `ppu_buf`, `vram_inc32` from `$2000.2`, reading read-only
  CHR-ROM for `v < $2000`) eliminates all 317 policy-dependent bytes and achieves **0 differing
  bytes across all 5 policies on all 1,030,359 steps**.

---

## 2. Equivalence Against the Console (`ratnes`, Theorem R1 Experiment)

Console traces (`ramtrace-1`, power-on RAM `$00`) were captured with `ratnes-fast` via
`tools/compare/ratnes_trace.py`. Record `f` is sampled at the start of VBlank at the end of
console frame `f` (immediately before frame `f+1`'s NMI fires). Step 0 (reset) matches console
frame **3** on all 2,048 RAM bytes on every run. Each subsequent step transitioning from record
`f` to `f+1` sees pad line **`f + 1`** (`pad_offset = +1` relative to pre-step record `f`, i.e.
the pad held during frame `f+1`). When an NMI handler overruns VBlank (e.g. nametable clearing
during `InitializeGame` / area transitions), intermediate records have no new NMI (**lag
frames**) and the completed step's RAM matches record `f + 1 + lag`.

Published runs excluded per `lift-common.md`: `1365` and `7167` (FDS), `6622` (European PAL),
and `6012` (mid-frame hardware Reset / ACE).

### Measured console comparison across all 18 eligible published runs + idle & Select runs

| Run | Category | Frames | Init frame | Steps | Pad offset | Lag frames | First lag frame numbers | SP range | Result (all 2,048 B, every step) |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| `1330` | warps | 17,868 | 3 | 17,845 | +1 | 19 | 4, 5, 33, 611, 925, 1943, 2442, 3817 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `1331` | warpless | 67,579 | 3 | 67,527 | +1 | 48 | 4, 5, 33, 611, 926, 1943, 2442, 3710 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `1332` | warps, walkathon | 24,471 | 3 | 24,448 | +1 | 19 | 4, 5, 41, 837, 1182, 2342, 2841, 4975 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `1349` | warpless | 67,412 | 3 | 67,359 | +1 | 49 | 4, 5, 41, 611, 926, 1943, 2442, 3707 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `1715` | warps (record) | 17,868 | 3 | 17,845 | +1 | 19 | 4, 5, 41, 611, 925, 1943, 2442, 3813 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `1895` | warpless, walkathon | 91,953 | 3 | 91,899 | +1 | 50 | 4, 5, 40, 837, 1182, 2342, 2841, 4694 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `1962` | warpless (uses pad2) | 67,203 | 3 | 67,143 | +1 | 56 | 4, 5, 41, 611, 925, 1943, 2442, 3708 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `2676` | warpless, walkathon | 91,303 | 3 | 91,247 | +1 | 52 | 4, 5, 40, 838, 1183, 2342, 2841, 4698 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `2977` | maximum coins | 94,369 | 3 | 94,268 | +1 | 97 | 4, 5, 41, 2588, 3087, 4640, 5160, 5671 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `3648` | all items | 71,519 | 3 | 71,463 | +1 | 52 | 4, 5, 33, 2399, 2898, 4285, 5153, 6918 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `3665` | warpless | 67,157 | 3 | 67,105 | +1 | 48 | 4, 5, 34, 611, 925, 1943, 2442, 3609 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `3728` | warpless | 67,116 | 3 | 67,047 | +1 | 65 | 4, 5, 41, 611, 940, 1943, 2442, 3611 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `4313` | all items | 71,437 | 3 | 71,379 | +1 | 54 | 4, 5, 33, 2399, 2898, 4282, 5153, 6918 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `4444` | minimum A presses | 37,524 | 3 | 37,499 | +1 | 21 | 4, 5, 40, 762, 1097, 2464, 2963, 5223 | `[$E9,$FF]` | **MATCH (0 diffs)** |
| `6313` | minimum presses | 20,916 | 3 | 20,893 | +1 | 19 | 4, 5, 33, 815, 1187, 2443, 2942, 5081 | `[$E9,$FF]` | **MATCH (0 diffs)** |
| `6555` | maximum score | 65,123 | 3 | 65,090 | +1 | 29 | 4, 5, 40, 611, 938, 1943, 2442, 3906 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `6785` | minimum presses | 20,894 | 3 | 20,871 | +1 | 19 | 4, 5, 33, 815, 1187, 2443, 2942, 5081 | `[$E9,$FF]` | **MATCH (0 diffs)** |
| `6972` | warps, walkathon | 24,428 | 3 | 24,405 | +1 | 19 | 4, 5, 41, 840, 1185, 2342, 2841, 4980 | `[$E6,$FF]` | **MATCH (0 diffs)** |
| `idle40k` | no input (title+demo) | 40,100 | 3 | 40,044 | n/a (0s) | 52 | 4, 5, 1630, 1631, 3196, 3197, 4808, 4809 | `[$E8,$FF]` | **MATCH (0 diffs)** |
| `select5k` | periodic Select | 5,000 | 3 | 4,982 | +1 | 14 | 4, 5, 1001, 1002, 1501, 1502, 2501, 2502 | `[$EC,$FF]` | **MATCH (0 diffs)** |
| **Total** | **20 runs** | **1,031,240** | 3 | **1,030,359** | **+1** | **821** | | `[$E6,$FF]` | **20/20 MATCH (0 diffs)** |

*(With `--no-chr-2007` on `1715`, the first difference is step 23, frame 27 -> 28, address `$0300`,
`L=$00` vs `console=$20`, 312 bytes in `$0300-$0439`, followed by step 24 `$0001` `L=$03` vs
`console=$04`, and then 0 differences across all remaining 17,821 steps.)*

### 2b. Power-on RAM (measured)

Confirmed directly from the cartridge reset routine (`$8014-$802B`):
- The reset routine defaults to clearing `$0000-$07FE` (`LDY #$FE`).
- It tests `$07D7-$07DC` (6 bytes, each `< 10`) and `$07FF == $A5`. If all 7 bytes pass, it
  lowers the clear limit to `$07D6` (`LDY #$D6`), preserving `$07D7-$07FE`.

Exhaustive single-byte probing of `$07D7-$07FE` with `lift-exact --init-ram` under title-screen
inputs (`Start`, `A+Start`, `B+Start`, `Select+Start`) measured exactly **two** gameplay-altering
bytes in the preserved range (the top-score digits `$07D7-$07DC` affect only the displayed top
score; `$07DD-$07FA` are cleared on game start):

| Power-on RAM (others `$00`) | Title-screen input | Measured effect on reachable game states |
|---|---|---|
| `$07FF=$A5`, `$07FC=v` (`v != 0`) | `B` (0–7×, debounced) + `Start` | Unlocks world select on title screen: cycles `$075F` through Worlds 1–8 (`0..7`); also enables hard mode (`$076A = v`, `$06CC = 1`). |
| `$07FF=$A5`, `$07FD=w` (`w != 0`) | `A + Start` on very first Start press | Starts **immediately in World `w+1`** (`$075F = w`, e.g. `$07FD=$07` -> World 8-1; `$07FD=$FF` -> World 256) in **normal mode (`$076A = 0`)**. |

- **Smallest set of power-on bytes that changes reachability**: relative to all-`$00` RAM (which
  already satisfies `$07D7-$07DC < 10`), just **2 non-zero bytes** — `{$07FF=$A5, $07FC!=0}` or
  `{$07FF=$A5, $07FD!=0}` — suffice to start directly in World 8-1. Against arbitrary unknown
  power-on RAM, **8 bytes** (`$07D7-$07DC < 10`, `$07FF=$A5`, and either `$07FC!=0` or
  `$07FD!=0`) suffice.
- **Implication for `docs/optimality.md`**: the theorem **must** fix power-on RAM (or require
  that the warm-boot test fails / `$07FC == $07FD == 0`). Notably, `docs/optimality.md` mentions
  `$07FC` (world select) but should also note **`$07FD`** (continue world via `A+Start`), which
  reaches World 8-1 (and glitch worlds `$08..$FF`) on the first Start press in normal mode.

---

## 3. Speed (Measured, 1 Core, Run `1715`)

Measured over 20 full iterations of lag-aligned `1715` (17,845 steps × 20 = 356,900 steps;
`sizeof(LiftState) = 2,070` bytes):

| Metric (measured, 1 core) | Value |
|---|---|
| Steps/sec (no state copy, in-place) | **186,153 steps/sec** (854.7 M 6502 instrs/sec) |
| Steps/sec (copying 2,070 B `LiftState` into fresh arena slot each step) | **186,451 steps/sec** (856.0 M 6502 instrs/sec) |
| Instructions per step — min | **591** |
| Instructions per step — 25th percentile | **3,508** |
| Instructions per step — median | **4,658** |
| Instructions per step — mean | **4,591.2** |
| Instructions per step — 75th percentile | **5,802** |
| Instructions per step — max | **24,375** |
| Total instructions over 17,845 steps | **81,929,136** |

**What limits speed**: switch-dispatch branch misprediction and instruction decode latency
(~4.5 host cycles per 6502 instruction, ~5.37 µs/step). Copying 2,070 bytes of `LiftState` takes
~20 ns (<0.4% of a step), so copying adds essentially zero overhead on one core.

---

## 4. What the Game Reads (Measurement of S1 and S2)

> **Measurement, not a proof.** All live-in, taint-closure `R`, and button-equivalence numbers
> below are measured on the observed runs; they identify candidates for the abstract machine and
> do not constitute a proof over all input sequences.

### Seed verification against `1715` console trace

Checked against `smb.ratnes.ramtrace.gz`:
- End condition: `$0770 == 2` and `$075F == 7` first holds at frame **17,865** (frames 17,865–17,867).
- Screen scroll left edge: `$071A:$071C` (page, x) starts at `0` in 1-1, increases monotonically
  within each area (`0 -> 837` before bonus pipe, `2560 -> 3128` after, `4096 -> 4588` in 8-4).
- Seeds used for dynamic taint closure: **`$0770, $075F, $071A, $071C`** (4 bytes).

### Live-in RAM and conservative dynamic taint closure `R`

Dynamic taint propagation tracks a 2,048-bit taint bitset per RAM byte, register (`A, X, Y, S`),
and status flag, including index/pointer address taints on all indexed/indirect loads and stores.
Control-flow taint is conservative: any conditional branch on a tainted flag pushes a control
frame onto a stack whose union taints every write until execution reaches the branch's static
intra-procedural immediate post-dominator (IPDOM, computed via post-dominators treating `RTS`,
`RTI`, `BRK`, `JMP (ind)`, and non-normal `JSR` as `EXIT`) at the same `S`, or—when no
intra-procedural IPDOM exists—until `RTS` returns above `saved_sp`. Indirect jumps (`JMP (ind)`)
and stack-computed `RTS` targets push return-scoped control taint from their target address bytes.

| Quantity (measured over all 20 runs, 1,030,359 steps) | Bytes | Share of 2,048 B |
|---|---:|---:|
| `live_in` (read before written in at least one step) | **1,380** | 67.4% |
| Complement of `live_in` (never read before written) | **668** | 32.6% |
| `ever_read` | 1,619 | 79.1% |
| `ever_written` | 1,891 | 92.3% |
| CPU registers live-in across NMI boundary (`A/X/Y/P`) | **0** (`0x00`) | — |
| Dynamic taint closure `|R|` (with IPDOM) | **976** | 47.7% |
| `live_in` outside `R` (candidates for unknown in abstract machine) | **404** | 19.7% |
| Total RAM outside `R` (`complement + live_in_outside_R`) | **1,072** | 52.3% |
| Sensitivity check on `1715`: `|R|` with IPDOM vs `--no-ipdom` | **780** vs **868** | +88 B without IPDOM |

**Complement of `live_in` (668 bytes, never read before written across all 20 runs):**
`$0000-$0007, $000B, $001C, $0028-$0029, $0041-$0044, $004C-$0056, $00EB-$00EE, $0100-$010C,
$0116, $011D, $0124, $012A-$012B, $0132, $013A-$01A8, $01AA-$0206, $0208-$0225, $0227-$02A8,
$02AA-$02FF, $0431-$0432, $0449-$0469, $0485-$048F, $0497-$0499, $04AB, $04AD, $04AF,
$04C4-$04CF, $04F4-$04FF, $06B7-$06BB, $06BD-$06C2, $06C4, $06C6-$06C8, $06CA, $06D0,
$06D2-$06D3, $06D5, $06D8, $06DF, $06F3-$06FE, $0701-$0702, $0707, $0724, $0729, $0735,
$073E, $074C-$074D, $074F, $0761-$0763, $0765-$0767, $076B-$076F, $0771, $077B-$077E,
$07A4-$07A6, $07AE-$07AF, $07BC, $07C2-$07C3, $07C8-$07C9, $07CB-$07D6, $07EF-$07F4, $07FB,
$07FD-$07FF`.

**`live_in` outside `R` (404 bytes, candidates for unknown):**
`$0008, $0060-$0063, $0076-$0079, $0083-$0085, $008F-$0092, $009C-$009E, $00AA-$00AB,
$00C0-$00C1, $00CB-$00CD, $00D9-$00DA, $00E4-$00E6, $00F3, $00F8-$00F9, $00FD, $010D-$010E,
$0117-$011C, $011E-$0123, $0133-$0135, $01A9, $0226, $02A9, $0302-$033F, $0341-$0362,
$036B-$0387, $038D-$0397, $039C-$039F, $03A7-$03C3, $03C5-$03CF, $03D1-$03D5, $03D7,
$03DD-$03E3, $03EA-$03EB, $03EF-$03FB, $03FD-$03FE, $0409-$040C, $0421-$0422, $042C-$0430,
$043E-$043F, $0496, $04A2-$04AA, $04D0-$04F3, $06A1-$06A2, $06A5-$06A6, $06A9, $06C3, $06C5,
$06D4, $06D9-$06DA, $06E0-$06E3, $06E5-$06F2, $070F, $0722, $073F-$0740, $074B, $0764,
$0774, $0778-$0779, $0788, $0790, $0792-$0795, $079B-$079C, $07A3, $07B0, $07B5-$07BA,
$07BF-$07C1, $07CA, $07D7-$07DE, $07E3-$07EE, $07F5-$07F7`.

### Stability of `R` across runs (measured)

| Run added | Steps | `live_in` | `|R_run|` | Cumulative `|R_cum|` |
|---|---:|---:|---:|---:|
| `1330` (warps) | 17,845 | 1,254 | 772 | 772 |
| `1331` (warpless) | 67,527 | 1,362 | 937 | 938 |
| `1332` (warps walkathon) | 24,448 | 1,279 | 794 | 941 |
| `1349` (warpless) | 67,359 | 1,363 | 931 | 946 |
| `1715` (warps record) | 17,845 | 1,261 | 780 | 946 |
| `1895` (warpless walkathon) | 91,899 | 1,347 | 897 | 954 |
| `1962` (warpless, pad2) | 67,143 | 1,246 | 781 | 959 |
| `2676` (warpless walkathon) | 91,247 | 1,342 | 906 | 961 |
| `2977` (maximum coins) | 94,268 | 1,365 | 958 | 967 |
| `3648` (all items) | 71,463 | 1,367 | 948 | 967 |
| `3665` (warpless) | 67,105 | 1,362 | 941 | 968 |
| `3728` (warpless) | 67,047 | 1,272 | 819 | 969 |
| `4313` (all items) | 71,379 | 1,367 | 949 | 970 |
| `4444` (min A presses) | 37,499 | 1,347 | 904 | 975 |
| `6313` (min presses) | 20,893 | 1,271 | 806 | 975 |
| `6555` (max score) | 65,090 | 1,358 | 918 | 975 |
| `6785` (min presses) | 20,871 | 1,274 | 812 | 975 |
| `6972` (warps walkathon) | 24,405 | 1,273 | 796 | 975 |
| `idle40k` (title + demo) | 40,044 | 839 | 285 | 975 |
| `select5k` (Select 1P/2P) | 4,982 | 522 | 13 | 976 |

`R` stabilizes sharply: a single warpless run (`1331`) already captures 937 of the 976 bytes,
and the last 6 runs add only 1 byte total (`select5k`, 2P selection).

**Three surprising real dependencies discovered in `R` (important for S1):**
1. **Event-music sound engine flows into level-end timing**: `$00FE -> $07B4 -> $07B1 -> $0746 -> $000D -> $071A`. At flagpole/castle completion (`$D3AA`), the game polls event-music state `$07B1` to wait for the victory fanfare to end before advancing `$0746`. Thus the sound engine **cannot** be dropped wholesale under S1; only non-event channels/buffers outside `R` can.
2. **OAM sprite read-back**: `$0207` (Sprite 1 X coordinate) is explicitly read (`$CE46: LDA $0207`) and flows into `$000D -> $071A`.
3. **VRAM buffer occupancy gate**: `$0301` (`VRAM_Buffer1`) is tested (`$BED8: LDA $0301`) to defer updates, coupling `$0300-$0301` and `$0340` into gameplay state (`$03A1`, `$0643`).

### Button-holding bytes and 65,536-button sweep (measured on all 17,845 steps of `1715`)

Inspection of the joypad routine (`$8E5C-$8E95`) and player control (`$AF67`, `$B104`) reveals:
- `$06FC`/`$06FD` (`SavedJoypad1/2Bits`) and `$000B` (`Up_Down_Buttons`) are overwritten before
  read every step (already absent from `live_in` and `R`).
- **`$074A` (`JoypadBitMask`)** stores **all 8 bits** of controller 1 (`$8E8E: STA $074A,X`),
  yet is **only ever read through `AND #$30`** (Start and Select edge detection at `$8E81`).
  Bits `$CF` (A, B, Up, Down, Left, Right) in `$074A` are completely dead across steps, while
  bits `$30` (Start, Select) are genuinely live.
- **`$000A` (`A_B_Buttons`)** IS genuinely live across steps (copied into `$000D` at `$AF67`
  for jump/fireball rising-edge detection), whereas **`$000D` (`PreviousA_B_Buttons`)** is
  overwritten from `$000A` at `$AF67` on every active gameplay step.

Testing **all 65,536 `(pad1, pad2)` combinations** at every one of the 17,845 steps of `1715`
(1,169,489,920 step executions, 950.4s on 12 cores):

| Key restriction (measured, 17,845 steps × 65,536 inputs) | Min | P25 | Median | P75 | P90 | P99 | Max | Mean | Steps where pad2 matters |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Byte-level `R` (full `$074A` included) | 1 | 256 | 256 | 256 | 256 | 256 | 262 | 255.75 | 9 (0.05%, title only) |
| `R` with `$074A & $30`, `$000D` dropped (`R_nobtn`) | **1** | **4** | **26** | **26** | **30** | **34** | **50** | **19.32** | 9 (0.05%, title only) |

Exact distribution of distinct `RAM[R_nobtn]` across all 65,536 inputs (17,845 steps of `1715`):

| Distinct outcomes | Steps | Share | Typical game phase |
|---:|---:|---:|---|
| 1 | 18 | 0.10% | Loading / initialization (joypads not polled) |
| 4 | 6,078 | 34.06% | Transitions, pipes, flagpole, title/demo (Start/Select latch only) |
| 8 | 9 | 0.05% | Active title screen (pad1 Start/Select + pad2 Start) |
| 18 | 1 | 0.01% | Area entry |
| 26 | 8,782 | 49.21% | Standard gameplay (L/R/D/A/B/Start/Select combinations) |
| 30 | 2,165 | 12.13% | Gameplay with additional A/B/direction branches |
| 31–38 | 767 | 4.30% | Ground/air/duck/skid transitions (34: 753 steps) |
| 42 | 16 | 0.09% | Multi-action frames |
| 50 | 5 | 0.03% | Peak input sensitivity frames |

Controller 2 affects `RAM[R]` on **only 9 steps** (all on the title screen before Start); after
Start is pressed, controller 2 has zero effect on all 17,810 gameplay steps.

---

## 5. Breadth-First Search Width (Measured, 2 GiB Cap)

All BFS runs expand all **256 controller-1 inputs** (controller 2 released) per state, using
exact key comparison on hash hits. Start states from `1715`:
- **`start188`**: step 188 (console frame 194), the first step at which the player can move in
  1-1 (`screen_left = 0`, `player_x = 40`, `vx = 0`).
- **`start344`**: step 344 (console frame 350), mid-1-1 at full running speed
  (`screen_left = 276`, `player_x = 388`, `vx = $28`).

### Exact BFS (no pruning, 2 GiB cap, 20-run union `R` = 976 bytes)

| Depth | `start188` All RAM (2048 B) | `start188` `R` (976 B) | `start188` `R_nobtn` (`$074A&$30`, no `$000D`) | `start344` All RAM (2048 B) | `start344` `R` (976 B) | `start344` `R_nobtn` (`$074A&$30`, no `$000D`) |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 1 | 1 | 1 | 1 | 1 | 1 |
| 1 | 256 | 256 | **34** | 256 | 256 | **26** |
| 2 | 30,824 | 4,340 | **314** | 31,232 | 2,800 | **76** |
| 3 | 937,333 | 42,750 | **2,142** | OOM (≥998k) | 9,184 | **212** |
| 4 | OOM (≥82k) | 300,230 | **11,874** | — | 23,520 | **500** |
| 5 | — | OOM (≥655k) | **54,748** | — | 53,920 | **1,092** |
| 6 | — | — | **212,612** | — | 114,336 | **2,220** |
| 7 | — | — | OOM (≥655k) | — | 225,232 | **4,252** |
| 8 | — | — | — | — | 418,224 | **7,716** |
| 9 | — | — | — | — | OOM (≥615k) | **21,620** |
| 10 | — | — | — | — | — | **96,752** |
| 11 | — | — | — | — | — | **480,968** |
| 12 | — | — | — | — | — | OOM (≥552k) |

Masking the 6 dead bits of `$074A` and dropping `$000D` (`R_nobtn`) shrinks depth 3 by **438×**
at `start188` and by **>4,700×** at `start344` compared to all of RAM, pushing exact BFS from
depth 2–3 out to depth 6 (`start188`) and depth 11 (`start344`) within 2 GiB.

### Budgeted BFS (**measurement with an unproved assumption**)

> **UNPROVED ASSUMPTION:** The runs below discard any state at depth `d` whose horizontal
> position is more than `W` pixels behind the published run `1715` at depth `d`. This pruning
> is **not proved sound** and yields no lower bound; it only measures whether an exact corridor
> around the record stays bounded.

Key used: `R_nobtn` (`R_1715` with `$074A & $30`, `$000D` dropped; identical on depths 0–9 of
`start344` to `R_union`). Tested for both `screen_left` (`$071A:$071C`) and `player_x`
(`$006D:$0086`) at `W = 4, 16, 64` (plus a `W = 0` diagnostic at `start344`):

| Depth | `start188` `screen_left` `W=4,16,64` | `start188` `player_x` `W=4` | `start344` `screen_left` / `player_x` `W=4` | `start344` `screen_left` / `player_x` `W=16` | `start344` `screen_left` / `player_x` `W=64` | `start344` `player_x` `W=0` (diagnostic) |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 34 | 34 | 26 | 26 | 26 | 24 |
| 2 | 314 | 314 | 72 | 76 | 76 | 48 |
| 3 | 1,946 | 1,946 | 160 | 212 | 212 | 112 |
| 4 | 9,930 | 9,930 | 352 | 500 | 500 | 112 |
| 5 | 41,970 | 41,970 | 720 | 1,092 | 1,092 | 200 |
| 6 | 149,206 | 149,206 | 1,368 | 2,220 | 2,220 | 160 |
| 7 | 455,206 | 455,206 | 2,440 | 4,248 | 4,252 | 280 |
| 8 | OOM (≥578k) | OOM (≥578k) | 4,128 | 7,664 | 7,716 | 208 |
| 9 | — | — | 14,928 | 21,472 | 21,620 | 700 |
| 10 | — | — | 82,252 | 96,180 | 96,552 | 916 |
| 11 | — | — | 386,424 | 458,716 | 459,568 | 4,108 |
| 12 | — | — | OOM (≥647k) | OOM (≥575k) | OOM (≥574k) | 6,020 |
| 15 | — | — | — | — | — | 78,164 |
| 18 | — | — | — | — | — | 217,428 |
| 21 | — | — | — | — | — | 225,684 |
| 23 | — | — | — | — | — | 252,028 |

*(At `start344`, `screen_left` and `player_x` produce identical layer counts at `W = 4, 16, 64`
because Mario is pinned to the scroll boundary `player_x - screen_left = 112` throughout; at
`start188`, `screen_left` stays `0` for the first ~50 frames and `player_x` advances only 1 px
by depth 7, so no horizontal budget `W >= 4` prunes before OOM at depth 8.)*

**Answer to Section 5's question:** **No.** Even with a 4-pixel horizontal budget (`W = 4`, an
unproved assumption) around the world record at full running speed, the exact state corridor
explodes past 647,000 states and 2 GiB in **12 frames** (0.2 s). Only at `W = 0` (literally zero
pixels behind the record at every frame) does the exact frontier plateau, and even then at
~130k–250k states (~1 GiB/layer). Within a 4-pixel horizontal window, Mario's vertical position,
jump/duck/facing state, subpixel velocity, and enemy/block states still vary exponentially.

---

## 6. Implications for `docs/optimality.md`

### Theorem statement and L (R1)
1. **Power-on RAM must stay fixed** (Section 2b): leaving power-on RAM arbitrary admits starting
   in World 8-1 on the very first Start press via **`$07FD`** (`A+Start`, normal mode, not yet
   noted in `docs/optimality.md`) as well as via **`$07FC`** (`B` + `Start`, hard mode).
2. **`$2006`/`$2007` CHR-ROM read** (Section 1 & 2): pure **L** satisfies R1 because CHR-ROM
   bytes are one valid oracle sequence, but SMB reads 314 bytes of CHR-ROM via `$2007` on step
   23 and parses them as VRAM packets on step 24. Adding the 6-byte `$2006`/`$2007` CHR-ROM
   read path to **L** (or fixing step 23's `$2007` reads from CHR-ROM) keeps **L** game-agnostic
   and eliminates all 317 policy-dependent bytes.
3. **Side conditions of R1 & frame counting**: all 7 side conditions hold on all 1,030,359
   steps across 20 runs (`SP in [$E6, $FF]`, zero unofficial opcodes, zero RAM jumps, `$2002`
   always read between disabling and enabling NMI, NMI enabled only on the last write before
   `RTI`, zero writes to `$2000` in the `$8057` idle loop).

### Simplifications table (S1–S7)

| # | Simplification in `docs/optimality.md` | What our measurements show |
|---|---|---|
| **S1** | Unknown state not read by play | **Confirmed in part, with real caveats.** 1,072 of 2,048 RAM bytes (52.3%: 668 never live-in + 404 live-in outside `R`) do not flow to end/scroll across 20 runs, and 0 CPU registers are live-in. **Caveat:** the sound engine's event-music state (`$00FE`, `$07B1`, `$07B4`), OAM byte `$0207`, and VRAM-buffer gates (`$0300-$0301`, `$0340`) **do** genuinely flow to play and cannot be made unknown wholesale. |
| **S2** | Unknown ignored input | **Strongly confirmed, requires bit-level `$074A`.** Masking `$074A`'s 6 dead bits (`$074A & $30`) and dropping `$000D` collapses 65,536 two-controller inputs to **median 26, mean 19.32, max 50** distinct `RAM[R]` outcomes (and 4 on 34% of steps); controller 2 has zero effect after Start is pressed. Without bit-masking `$074A`, branching stays stuck at 256. |
| **S3** | RNG factored out | Still needed; `$07A7-$07AD` is in `R` (7 bytes) and steps every frame. |
| **S4** | 21-frame rule (`$077F`) | Confirmed in trace (`$077F` counts `20 -> 0` every 21 steps; level transitions align to reloads). |
| **S5** | Coarse abstract states with bounded progress | **Mandatory.** Exact state enumeration fails even inside a 4-pixel corridor around the record (Section 5). Merging states over Y, subpixel velocity, animation, and enemy positions via coarse abstract invariants is required to span a level. |
| **S6** | Per-level route graph | Confirmed: every area transition in all 18 runs is a clean reset of `screen_left` / `player_x` via `mode=1, task=0..3` aligned to lag frames. |
| **S7** | Exact corridor around fastest runs | **Refuted as a standalone exact enumeration.** Even with an unproved `W = 4` pixel budget around `1715`, exact states exceed 647k (>2 GiB) in 12 frames. S7 only works if combined with aggressive abstraction/merging (S5) inside the corridor. |
