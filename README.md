# ratnes

<img src="ratnes-logo.jpg" alt="ratnes: we have nintendo at home" width="320">

A hardware-accurate NES emulator in [Rattle](https://github.com/anthropics/rattle), for x86-64 Linux. Research experiment, built in the open.

The goal is an emulator that doubles as a formal semantics of the console: one deterministic step function over an explicit machine state, pinned to real hardware by test ROMs and, in time, tied by proofs to a specification that tools can reason about. That is what it takes to ask questions of a game and get answers you can trust: whether a room is reachable, whether a glitch can run arbitrary code, whether a tool-assisted run really does what it claims.

* [Design](docs/design.md) says how the machine is modelled and where each part lives.
* [Claims](docs/properties.md) separates what is proved from what is tested, and says what is not claimed.
* [Optimality proof plan](docs/optimality.md) and [formal statements & proof visualizations](docs/mario-proofs.md): what is proved, how the lifted machine (`R1`) and certificate checker (`R3`) reach $T^*$, and how proofs map onto live gameplay.
* [Comparison](docs/comparison.md), [multi-emulator sweep](docs/compare-sweep.md) and [corpus](docs/corpus.md): what other emulators score, 4-way sweeps across published TAS runs and commercial ROMs, and the benchmark corpus.
* [Interactive `serve` protocol](docs/serve.md): framed binary protocol for external front ends such as `tools/play/play.py`.
* [Speedrun verifier](docs/speedrun.md): replays an input movie, judges it by a category file and writes a receipt that anyone with the same files can check.

**Where it is going.** One result first: the fastest possible completion of Super Mario Bros., from the first press of Start to the end of the last castle, found and proved. That needs an emulator that is right and formally verified, so that comes first; [the gate](docs/properties.md#where-this-is-going-and-the-gate-before-it) says what is left. The [local search below](#1-a-local-lower-bound-on-the-first-pixel-of-world-1-1) covers one short segment with a restricted set of moves. For the whole game the plan is a certificate that a small proved checker accepts. See [what is to be proved, what it trusts, and how](docs/optimality.md).

**Status.** Early, and moving. Every chip is written and stepped one CPU cycle and one PPU dot at a time. The CPU matches 2.56 million recorded hardware traces, every opcode included. Of the hardware test ROMs with a verdict on supported boards, 201 of 201 pass (`156 / 156` on TASVideos NESAccuracyTests, `100.0%` of 156 judged — zero failures, zero unsupported mappers), and **all 147 of 147 AccuracyCoin tests pass**; [each outcome is recorded](tests/expected) and may only improve, and [how other emulators score on the same tests](docs/comparison.md) is set beside it. 13 of 15 full *Super Mario Bros.* TASVideos publications through 71,519 frames match Mesen 2.1.1 with zero hardware defects (`8` identical, `5` sample-point blips; the `2` remaining warpless runs, `#1962` and `#3728`, both finish at the power-on phase `get-first 0`, `dot-offset 2`, which is now a parameter; [docs/compare-sweep.md](docs/compare-sweep.md)); TASVideos #1715 (`17,868` frames) matches Mesen 2.1.1 bit-for-bit across all 36,593,664 RAM bytes and takes `17,826` frames (`0:04:56.611`) from Start to the axe by [the project's clock](docs/timing.md). The program writes pictures, sound, movies, savestates and exact run times, can be [watched and played in a browser](tools/play), and can search input sequences exhaustively a few frames deep or heuristically further. Forty-nine board modules (including MMC5) cover 607 mapper numbers: 472 with a description of the board, and 135 [experimental](docs/boards.md#experimental-boards-cratescartsrcboardexprt), known only from other emulators and not verified against any hardware; and the sound chips of the Namco 163, VRC6, VRC7, Sunsoft 5B and MMC5 are heard.

**Proved.** Every function of all nine machine crates (`3,697` functions, `0 #[partial]`) returns and does not panic, for every state, cartridge and input: one step of the console is total, and a frame always ends. The sound unit (`69` methods + unconditional codec + 55/101-field observability), cartridge boards (`54` board modules including MMC5 + `Cart::new` + codec + NROM immutability), PPU (`90/90` specified functions: `71` machine + `19` codec + `20+` theorem groups covering frame lengths, VBlank/NMI timing, warm-up lock, and all-board ROM invariance), CPU (**all `256 / 256` opcodes** — 151 official + 105 unofficial including `JAM`/unstable — specified & proved with 256-entry decode, exact bus pins, `CPU7/8` clock function, sequencer monitor, codec, core ranges, plus an independent zero-Mathlib **Lean 4** spec export passing `51,200 / 51,200` SingleStepTests cases across all `256 / 256` opcodes; R1 still restricts safe execution to official opcodes), movie `.rnm`/FM2 round-trips, console clock/DMA/ports/memory map (`70` theorems) and `NES9`/`cycle_sem`/`exec_sem`/`watch::frame` (including non-MMC5 PPU snoop isolation), exact search (`SeenTable` + edge-replaying BFS checker + `Direct.Answer` with no CPU premise), and the lifted-machine pipeline (`crates/lift`: **Theorem `R1` discharged on `main`** via `R1Console.lower`/`.exact`, `R1Boundary` separate goal/first-exit pricing, `R1Seeded` over all 65,536 initial shift-register pairs, all whole-dot CPU/PPU phases `0..2` and GET/PUT parity, 3-byte finish, and route itineraries / deadline bands / necessary console checkpoints `R257`–`R333` with no `Chips` premise; plus **Theorem `R3`** across **RLFT v1, v2, and v3** — `verify_certificate_claim`, `verify_certificate_v2_claim`, and `verify_certificate_v3_claim` with 24-bit slots, rational slopes, `COMB_ADD`/`COMB_MAX`, `GridTrack`, `GF_FREEZE`, conservative `KIND_ZERO` boundary cuts, `RBLK v2` packed storage past 2³² RAM records, `--observe` conditional event bounds, and `witness --visits`) are specified and proved in `199,012` lines of AnTT with zero axioms and zero `unsafe`. Using the hosted job's proof-checked `liftcheck` binary (SHA-256 `7c565ded…`, hosted run `50776528171`), the end-to-end `R1 + R3` pipeline has accepted **`168` frames on the theorem's `from-start` clock for *Super Mario Bros.* with no shift-register assumption** (`R314`, `--expect-shifts any`: `17,484.2 s`, `2,869,572 KiB` peak; packed V1, `1,532,138,368` bytes, `15,718,281` members; bracket `[168, 17826]`, gap `17,658` frames). Before that, the binary of hosted run `50731302032` (SHA-256 `184bd9bd…`) accepted `166` frames under empty initial shift registers (`R250`: `12,268.2 s`, `2,304,732 KiB` peak; packed V1, `1,160,090,832` bytes, `11,968,521` members; bracket `[166, 17826]`, gap `17,660` frames; joint bracket `[165, 17826]` checked in one run by `R230`, and TAS #1715's route `1-1, 1-2, 4-1, 4-2, 8-1..8-4` checked with `witness --visits` by `R344`), and `159` frames with no shift-register assumption (`R292`, `--expect-shifts any` across all 65,536 initial shift pairs; hosted run `50772671796`, `216,127` members, `52.2 s`). These certificates enumerate states, and their size roughly doubles per frame (`11.97M` members at `166`, `15.72M` at `168` with any shift registers), so this is where that method stops. The next step is symbolic: routine contracts and gameplay invariants checked by the same proved checker, composed at proved checkpoints, towards the measured `16,398`-step potential. [Claims](docs/properties.md), [semantics-r1.md](docs/semantics-r1.md), and [optimality.md](docs/optimality.md) have the full status, and work is tracked in [the issues](https://github.com/mikolalysenko/ratnes/issues).

## Progress & Data at a Glance

![ratnes verification and hardware accuracy dashboard](docs/media/progress-dashboard.svg)

![ratnes formal proof architecture and verification progress](docs/media/proof-architecture.svg)

![Super Mario Bros. optimality progress, potential, attack campaign, BFS frontier, and stage splits](docs/media/smb-lower-bound.svg)

### Verification & Hardware Accuracy

| Benchmark / Suite | Result | Details |
| --- | --- | --- |
| **AccuracyCoin** | **147 / 147** (`100%`) | All 147 hardware sub-tests pass ([accuracycoin.txt](tests/expected/accuracycoin.txt)) |
| **SingleStepTests `nes6502`** | **2,560,000 / 2,560,000** (`100%`) | Every bus cycle of all 256 opcodes ([test_cpu.py](tests/test_cpu.py)) |
| **Lean 4 independent CPU model** | **51,200 / 51,200** (`256 / 256` opcodes, `100%`) | Zero-Mathlib Lean 4 kernel export of `crates/cpu/specs/` vs SingleStepTests ([docs/lean.md](docs/lean.md)) |
| **`nestest` golden log** | **8,991 / 8,991** (`100%`) | Official + unofficial opcodes, flags & exact cycle counts |
| **TASVideos NESAccuracyTests** | **156 / 156** (`100.0%` of 156 judged) | Ahead of FCEUX (`84`), QuickNES (`108`), Nintendulator (`133`), MyNes (`137`); `0` failures, `0` unsupported mappers ([docs/comparison.md](docs/comparison.md)) |
| **Hardware verdict test ROMs** | **201 / 201** judged (`114` blargg · `72` onscreen · `15` picture) | `0` additional ROMs need unsupported mappers, `1` unreadable ([tests/expected](tests/expected)) |
| **SMB TASVideos sweep** | **13 / 15** full runs match Mesen 2.1.1, **0 hardware defects** | `8` identical, `5` sample-point blips; `2` warpless runs (`#1962`, `#3728`) finish at power-on `get-first 0`, `dot-offset 2` ([docs/compare-sweep.md](docs/compare-sweep.md)) |
| **Commercial ROM sweep** | **1,697 / 1,702** booted, **1** refused, **0** crashes | All 16 sweep mappers (`119 / 119` on newly added boards; `20` total boards incl. MMC5); `4` stuck, `0` SIGILL/timeouts ([docs/compare-sweep.md](docs/compare-sweep.md)) |

### Codebase & Formal Proofs by Crate

Built across `711` commits (`399,143` total lines: `93,934` Rattle `.rt`, `199,012` AnTT specs & proofs, `82,057` Python tests & comparison harness, `24,140` docs):

| Crate | Rattle (`.rt`) | AnTT Specs | AnTT Proofs | Total Fns (`#[partial]`) | Formal Semantics Status |
| --- | ---: | ---: | ---: | ---: | --- |
| `crates/apu` | 2,070 | 1,642 | 710 | 95 (`0`) | **100%** (68 methods + unconditional codec + 55/101 `ObsEq`) |
| `crates/cart` | 40,386 | 30,053 | 6,744 | 2261 (`0`) | **100%** (49 board modules incl. MMC5 + `Cart::new` + codec + NROM immutability) |
| `crates/cpu` | 6,402 | 18,275 | 17,255 | 89 (`0`) | **All 256/256 opcodes** specified & proved (`151` official + `105` unofficial/JAM), **exact bus pins**, **`CPU7/8` clock fn**, exact codec, `monitor.rt`, **Lean 4 export (`51,200/51,200`)** |
| `crates/exact` | 1,533 | 1,046 | 3,424 | 87 (`0`) | Verified BFS search, edge-replaying checker, prefix inspect, and **`Direct.Answer` (no CPU premise)** ([semantics-search.md](docs/semantics-search.md)) |
| `crates/lift` | 21,115 | 6,472 | 69,784 | 825 (`0`) | **Theorem `R1` discharged** (`R1Console`, `R1Boundary`, `R1Seeded`, whole-dot phases `0..2`, itineraries/bands/checkpoints `R257`–`R333`, no `Chips` premise) + **Theorem `R3` RLFT v1/v2/v3** (24-bit slots, `RBLK v2`, `--observe`, `--visits`; **CI accepted `166f` packed**, **`159f` for any power-on shift registers**; [semantics-r1.md](docs/semantics-r1.md), [semantics-lift.md](docs/semantics-lift.md)) |
| `crates/nes` | 2,748 | 6,746 | 2,519 | 108 (`0`) | **`NES9` devices/power-on** (`get_first`, `dot_offset`), clock, DMA (`513/514`), ports, bus & non-MMC5 snoop isolation; `cycle_sem`, `exec_sem`, `watch::frame`; `69` exported theorems |
| `crates/search` | 723 | 0 | 2,587 | 31 (`0`) | **Exact `SeenTable` key-dedup**, `SearchTree`, and beam heap proved |
| `crates/movie` | 2,964 | 2,512 | 10,885 | 102 (`0`) | Total parsers (`.rnm`, FM2), **both formats' round trips proved**, SHA-256/MD5, reduced rational clock |
| `crates/ppu` | 3,233 | 9,059 | 8,961 | 99 (`0`) | **90/90** fns specified (`71` machine + `19` codec) + **20+** theorem groups (VBlank/NMI/warmup + all-board ROM invariance; [semantics-ppu.md](docs/semantics-ppu.md)) |
| **Total (`crates/`)** | **81,174** | **75,805** | **122,869** | **3697 (`0`)** | `+ 9,101` host `src/*.rt`, `3,659` `tools/*.rt`, `338` tool proof lines *(+ `33.6k` untrusted C measurement/attack tools in `tools/lift/`)* |

## Live Gameplay & Proof Debug Overlays

Each clip below overlays live `ratnes` RAM telemetry, hardware-proof indicators, and search bounds onto the 17,868-frame TASVideos #1715 replay of *Super Mario Bros.* (36,593,664 RAM bytes verified bit-for-bit identical against Mesen 2.1.1; see [docs/compare.md](docs/compare.md)).

### 1. A local lower bound on the first pixel of World 1-1

![Exhaustive BFS lower bound on World 1-1 frames 194-200](docs/media/smb-1-1-bound.gif)

From the single state after 195 frames of TASVideos #1715, the sequence
`R,R,R,RB,R,R` reaches horizontal coordinate `$0029` from `$0028` in six
frames on replay. The search allows only `-,R,RB,RA,RBA,A,B,L`, each
held on controller 1 for a whole frame, with controller 2 released and
Reset off. Test RAM only at the root and each frame end. Require the
player state byte not to hold the dying value at every one of those boundaries, including the goal.

**No shorter sequence in that search reaches `X ≥ $0029`**, assuming
each CPU step in the [checker](docs/semantics-search.md) agrees with
the same CPU clock function on the data and lines it receives. The checker replays
all recorded transitions. The five complete layers have 8, 48, 271, 1,404
and 6,217 distinct states. The other 248 button combinations and changes
within a frame remain outside this bound. The published movie uses Left
and Right together here. [That changes even a four-frame search](docs/search.md).

[Two proof-checked binaries](docs/search.md#what-the-first-search-shows)
from `3027b846` and `f5f946ae` reproduced the six-frame result. The latter
had SHA-256 `e1988ac51d0065a8741759ba5cf08c396c09933cf6fe20b3acc77d8f9e90bf50`.
For both runs the theorem starts at the supplied state. Host code loaded
the image and movie, selected power-on settings and ran the 195-frame
prefix outside that theorem.

### 2. Live Proof × Game Interface (Speed Envelope, 21-Frame Bus & 2 KiB RAM Heatmap)

![Live physics envelope, Sprite-0 split, 21-frame rule dial, and 2 KiB RAM heatmap on World 1-1](docs/media/smb-1-1-physics.gif)

Visualizes where formal console and game properties touch live gameplay: the horizontal speed ceiling (`≤ +40`, i.e. `2.5 px/frame`) projecting a 20-frame forward reachability cone ahead of Mario, PPU scanline 31's Sprite-0 split (`$2002`), the 21-frame-rule bus countdown, and a live `64×32` heatmap of all 2,048 internal RAM bytes alongside proved hardware invariants (`NROM` ROM immutability, `55/101` APU fields masked by `ObsEq`, `3` PPU dots/cycle, and `513/514`-cycle OAM DMA).

### 3. Upper-Bound Certificate (`17,826 frames` · World 8-4 Bowser's Axe)

![World 8-4 Bowser's Axe victory predicate and exact master clock](docs/media/smb-8-4-axe.gif)

Tracks the end condition of [docs/optimality.md](docs/optimality.md) firing at frame `17,865` on `ratnes`'s exact master clock: **`17,826 frames`** from first Start press to the axe = **`296 + 12,039,893 / 19,687,500 s`** (`0:04:56.611`, `6,370,407,156` master ticks; [docs/timing.md](docs/timing.md)).

## Formal Statements About *Super Mario Bros.*

A selection of proved, search-established, and target statements over `ratnes`'s transition system — full definitions, AnTT sketches, and six ways to visualize proofs interacting with gameplay live in [docs/mario-proofs.md](docs/mario-proofs.md):

| Statement | Formal claim (abbreviated) | Status |
| --- | --- | --- |
| **Machine totality** | `∀ s, ∀ u*, run(s, u*) ↓` (`cycle` never panics; `run_frame` always terminates) | **Proved** (9/9 crates, 3697 fns) |
| **NROM immutability** | `∀ ops, ∀ a ≥ $8000, prg_read(run(c, ops), a) ≡ prg_read(c, a)` (SMB cannot rewrite its code) | **Proved** ([Theorems.antt](crates/cart/proofs/Theorems.antt)) |
| **APU non-interference** | `ObsEq(a, b) ⇒ irq/dmc/$4015` identical forever (**55 of 101** sound fields invisible to CPU) | **Proved** on APU ([Observability.antt](crates/apu/proofs/Observability.antt)); console lift open |
| **Controller & DMA isolation** | Buttons enter only via `$4016/$4017`; OAM DMA takes strictly `513/514` cycles; counters never steer | **Proved** ([Theorems.antt](crates/nes/proofs/Theorems.antt)) |
| **PPU frame, VBlank & NMI** | NTSC `89,342`/`89,341`-dot frames; VBlank rises strictly at `(241, 1)`; NMI rise/fall & warm-up lock; ROM/board invariance | **Proved** (`90/90` fns: `71` machine + `19` codec, `20+` theorem groups; [semantics-ppu.md](docs/semantics-ppu.md)) |
| **Exact dedup & codecs** | `SeenTable` compares full keys; APU (unconditional), cart & CPU codecs and `.rnm`/FM2 movies round-trip | **Proved** ([TableFunctional.antt](crates/search/proofs/TableFunctional.antt), `StateCodec.antt`, `crates/movie/proofs/`) |
| **Lifted machine (`R1`)** | Every Reset-free NTSC console run projects to **L** (`≤` console ticks) or fails `safe_instr`; `R1Boundary` gives `min(safe, first exit)`; `R1Required`/`R1Checkpoint` extract necessary checkpoints | **Proved & discharged on `main`** (`R1Console.lower`/`.exact`, `R1Choices.span` incl. whole-dot phases `0..2` & GET/PUT, `R1Seeded` over all 65,536 shift pairs, `R1Boundary`, 3-byte finish `R235`, itineraries/deadline bands/necessary checkpoints `R257`–`R333`, **no `Chips` premise**; scope: NTSC NROM, CPU RAM `$00`, US NES pads; [semantics-r1.md](docs/semantics-r1.md)) |
| **Certificate checker (`R3`: RLFT v1/v2/v3) & `168f` bound** | `verify_certificate_v{1,2,3}_claim(prg, bytes) = Ok(T) ⇒ GameBoundSafe(L, T)` + `R1Console.lower` (and `R1Seeded.lower` for any shifts) | **Proved on `main`** ([semantics-lift.md](docs/semantics-lift.md)): **RLFT v3** (`verify_certificate_v3_claim`, 24-bit `BinTrack24`, rational slopes, `COMB_ADD`/`COMB_MAX`, `GridTrack`, `GF_FREEZE`, `KIND_ZERO` boundary cuts), **`RBLK v2`** (past 2³² RAM records), `--observe` conditional event bounds (`R315`), and `witness --visits` (`R333`) proved sound; CI proof-checked `liftcheck` of run `50776528171` (`593b71c`, SHA-256 `7c565ded…`) **accepted `168` frames for all 65,536 initial shift pairs** (`R314`, `--expect-shifts any`, packed V1, `--jobs 2`, `17,484.2 s`, `2,869,572 KiB`; `1.53 GB`, `15,718,281` members; held privately; bracket `[168, 17826]`, gap `17,658`); before that, run `50731302032` (`9f6159d`, SHA-256 `184bd9bd…`) accepted `166` frames (fixed zero shifts, `R250`, packed V1, `--jobs 2`, `12,268.2 s`, `2,304,732 KiB`; `1.16 GB`, `11,968,521` members; held privately; bracket `[166, 17826]`, gap `17,660`), and run `50772671796` (`8b86b86`, SHA-256 `c47751a4…`) accepted `159` frames for all 65,536 initial shift pairs (`R292`, `--expect-shifts any`, `216,127` members, `52.2 s`). Earlier: joint bracket `[165, 17826]` (`R230`, rechecked `a937e9d`), `164` (`R220`), `163`, joint `[162, 17826]` (`R214`), `[160, 17826]` (`R207`), `[158, 17826]` (`R193`) |
| **Local lower bound (+1 px)** | From the single state after #1715's first 195 frames, no path shorter than six reaches horizontal coordinate `≥ $0029` over `-,R,RB,RA,RBA,A,B,L` held one frame each on pad 1 with pad 2 released and Reset off. Check only the root and each frame end, requiring the player state byte not to hold the dying value throughout those checks including the goal. | **Search-established (no CPU premise)** via `Direct.Answer` & sequencer monitor (`CI run 50644058349`, `15,902` states, `365 s`). The [host supplied the root](docs/search.md#what-the-first-search-shows). |
| **Full-run upper bound** | `∃ u_1715` from `press-any:T` (f40) to `Victory` (`$0770=2, $075F=7, $075C=3`, f17,865) in `17,826` frames (`17,809` L-steps, `4:56.611`) | **Replay-verified** ([docs/timing.md](docs/timing.md)); route `0000, 0001, 0300, 0301, 0700, 0701, 0702, 0703` (`1-1, 1-2, 4-1, 4-2, 8-1..8-4`) checked with `witness --visits` (`R344`, run `50805908755`, `153.8 s`; property of this witness only) |
| **Potential & attack campaign** | `16,398`-step executable potential survives `1.008×10⁹` transitions; `3.99×10⁹` attack steps (`0` R1 safety violations, `0` faster runs, `6` console-confirmed anomalies) | **Measured (not proved)** ([lift-gap.md](docs/lift-gap.md), [lift-attack.md](docs/lift-attack.md)); earlier untrusted C checkers (`156`/`173`) withdrawn ([#32](https://github.com/mikolalysenko/ratnes/issues/32)), all 26 `#32` + round-2 & round-6 attacks pinned in `test_liftcheck*.py` |
| **State-key bisimulation** | `key(s₁) ≡ key(s₂) ⇒ ∀ u*, key(run(s₁, u*)) ≡ key(run(s₂, u*))` | **Target** (optional search pruning; `R1`/`R3` and `Direct.Answer` do not depend on it) |
| **Global optimality (`T*`)** | `∃ u*` reaching victory in `T*` ∧ `∀ u` reaching victory, `elapsed(u) ≥ T*` | **Ultimate goal** (`168f` proved for any power-on shift registers → `16,398` measured → `17,826f` upper bound; gap `17,658f`) |

**Where optimality stands.** The console proof foundation and modular checker (`R1`, `RLFT v3`, `RBLK v2`, `--observe`, `witness --visits`, and necessary console checkpoints `R257`–`R333`) are in place, while the proved bound (`168f`) is `0.94%` of `17,826f` and packed V1 roughly doubles per frame entering active World 1-1 play (`11.97M` members, `3.4 h` at `166f`). Bridging `168f → T*` has three remaining technical steps: (1) an **RLFT v3 play-phase certificate generator** overcoming the VRAM/clear-loop widening bottlenecks ([lift-gap.md §11.2](docs/lift-gap.md)); (2) **relational memory-safety bounds** (or `KIND_ZERO` + `R1Boundary` post-exit cuts) for the two real reachable overflows—display buffer and 5-slot object scan—that rule out any per-byte bit-mask whole-game invariant ([lift-invariant.md](docs/lift-invariant.md)); and (3) closing the final `~1,411` L-step gap between the `16,398`-step coarse potential and `17,826f` (`510` steps in World 4-2 alone).

## Building

The compiler runs on x86-64-v3 Linux. It is a third-party build of an unaudited preview, so keep it in a sandbox.

```sh
tools/preview-toolchain.sh ../rattle     # pinned Rattle source and compiler, checked by hash
make dev RATTLE=../rattle/rattle         # seconds, proves nothing: for iteration only
make test RATTLE=../rattle/rattle        # the test suite, against the unproved build
make check                               # Bazel: prove every goal, then optimize
```

`tools/sandbox.sh` runs a command beside the compiler with no network, no capabilities and a memory limit. From a machine that can't run the compiler, `tools/builder.sh dev` and `tools/builder.sh test` do the same on a Linux builder over ssh. The [hosted job](.github/workflows/check.yml) proves the build on each push and runs the test suite against the checked executable.

## ROMs

ratnes ships no ROM images and none belong in this repository. The tests fetch freely distributed test ROMs by hash. To run a game, dump a cartridge that you own.

The logo was drawn by an image model. Nintendo and NES are trademarks of Nintendo, which has nothing to do with this project.
