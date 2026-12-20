# ratnes

<img src="ratnes-logo.jpg" alt="ratnes: we have nintendo at home" width="320">

A hardware-accurate NES emulator in [Rattle](https://github.com/anthropics/rattle), for x86-64 Linux. Research experiment, built in the open.

The goal is an emulator that doubles as a formal semantics of the console: one deterministic step function over an explicit machine state, pinned to real hardware by test ROMs and, in time, tied by proofs to a specification that tools can reason about. That is what it takes to ask questions of a game and get answers you can trust: whether a room is reachable, whether a glitch can run arbitrary code, whether a tool-assisted run really does what it claims.

* [Design](docs/design.md) says how the machine is modelled and where each part lives.
* [Claims](docs/properties.md) separates what is proved from what is tested, and says what is not claimed.
* [Formal statements & proof visualizations](docs/mario-proofs.md): what is proved, what is targeted for *Super Mario Bros.*, and how proofs map onto live gameplay.
* [Comparison](docs/comparison.md) and [corpus](docs/corpus.md): what other emulators score, and the published runs, hard cases and benchmark ROMs it is being run against.

**Where it is going.** One result first: the fastest possible completion of Super Mario Bros., from the first press of Start to the end of the last castle, found and proved. That needs an emulator that is right and formally verified, so that comes first; [the gate](docs/properties.md#where-this-is-going-and-the-gate-before-it) says what is left. Searching every input sequence reaches about six frames, so the bound will be a certificate that a small proved checker accepts: [what is to be proved, what it trusts, and how](docs/optimality.md).

**Status.** Early, and moving. Every chip is written and stepped one CPU cycle and one PPU dot at a time. The CPU matches 2.56 million recorded hardware traces, every opcode included. Of the hardware test ROMs that give a verdict, 178 of 193 pass, and all 147 of AccuracyCoin's tests pass; [each outcome is recorded](tests/expected) and may only improve, and [how other emulators score on the same tests](docs/comparison.md) is set beside it. A published 17,868-frame tool-assisted run of Super Mario Bros. replays from power-on to the ending, and takes 17,826 frames from the first press of Start to the axe by [the project's clock](docs/timing.md). The program writes pictures, sound, movies, savestates and exact run times, can be [watched and played in a browser](tools/play), and can search input sequences exhaustively a few frames deep or heuristically further. Six cartridge boards are written.

**Proved.** Every function of the machine returns and does not panic, for every state, cartridge and input: one step of the console is total, and a frame always ends. The sound unit, the cartridge boards and the processor's arithmetic are proved equal to specifications written from the hardware's documentation; the processor's cycles, the PPU and the console as a whole are not yet. [Claims](docs/properties.md) has the list, and work is tracked in [the issues](https://github.com/mikolalysenko/ratnes/issues).

## Live Gameplay & Proof Debug Overlays

Each clip below overlays live `ratnes` RAM telemetry, hardware-proof indicators, and search bounds onto the 17,868-frame TASVideos #1715 replay of *Super Mario Bros.* (36,593,664 RAM bytes verified bit-for-bit identical against Mesen 2.1.1; see [docs/compare.md](docs/compare.md)).

### 1. First Proved Local Lower Bound (`+1 pixel ≥ 6 frames`)

![Exhaustive BFS lower bound on World 1-1 frames 194-200](docs/media/smb-1-1-bound.gif)

Starting from World 1-1 standstill (`X = 0x0028` at frame 195), `ratnes search` exhaustively expands all 8 controller moves (`-, R, RB, RA, RBA, A, B, L`) with exact 13 KiB key deduplication (`8 → 48 → 271 → 1,404 → 6,217` states across depths 1–5) and establishes that **no sequence shorter than 6 frames reaches `X = 0x0029`**, matching TASVideos #1715 (`0x0028.00 → .10 → .30 → .60 → .A0 → .F0 → 0x0029.60`). Depth 6 passes the 20,000-state cap — showing why full-game lower bounds require formal invariants rather than pure enumeration ([docs/search.md](docs/search.md)).

### 2. Live Proof × Game Interface (Speed Envelope, 21-Frame Bus & 2 KiB RAM Heatmap)

![Live physics envelope, Sprite-0 split, 21-frame rule dial, and 2 KiB RAM heatmap on World 1-1](docs/media/smb-1-1-physics.gif)

Visualizes where formal console and game properties touch live gameplay: the horizontal speed ceiling (`$0057 ≤ +40`, i.e. `2.5 px/frame`) projecting a 20-frame forward reachability cone ahead of Mario, PPU scanline 31's Sprite-0 split (`$2002`), the 21-frame-rule bus countdown (`$077F`), and a live `64×32` heatmap of all 2,048 internal RAM bytes alongside proved hardware invariants (`NROM` ROM immutability, `55/101` APU fields masked by `ObsEq`, `3` PPU dots/cycle, and `513/514`-cycle OAM DMA).

### 3. Upper-Bound Certificate (`17,826 frames` · World 8-4 Bowser's Axe)

![World 8-4 Bowser's Axe victory predicate and exact master clock](docs/media/smb-8-4-axe.gif)

Tracks the victory predicate (`ram[$075F] = 0x07 ∧ ram[$075C] = 0x03 ∧ ram[$0770] = 0x02`) firing at frame `17,865` on `ratnes`'s exact master clock: **`17,826 frames`** from first Start press to the axe = **`296 + 12,039,893 / 19,687,500 s`** (`0:04:56.611`, `6,370,407,156` master ticks; [docs/timing.md](docs/timing.md)).

## Formal Statements About *Super Mario Bros.*

A selection of proved, search-established, and target statements over `ratnes`'s transition system — full definitions, AnTT sketches, and six ways to visualize proofs interacting with gameplay live in [docs/mario-proofs.md](docs/mario-proofs.md):

| Statement | Formal claim (abbreviated) | Status |
| --- | --- | --- |
| **Machine totality** | `∀ s, ∀ u*, run(s, u*) ↓` (`cycle` never panics; `run_frame` always terminates) | **Proved** (7/7 crates, 523 fns) |
| **NROM immutability** | `∀ ops, ∀ a ≥ $8000, prg_read(run(c, ops), a) ≡ prg_read(c, a)` (SMB cannot rewrite its code) | **Proved** ([Theorems.antt](crates/cart/proofs/Theorems.antt)) |
| **APU non-interference** | `ObsEq(a, b) ⇒ irq/dmc/$4015` identical forever (**55 of 101** sound fields invisible to CPU) | **Proved** on APU ([Observability.antt](crates/apu/proofs/Observability.antt)); console lift open |
| **Controller & DMA isolation** | Buttons enter only via `$4016/$4017`; OAM DMA takes strictly `513/514` cycles; counters never steer | **Proved** ([Theorems.antt](crates/nes/proofs/Theorems.antt)) |
| **Exact search dedup** | `SeenTable` compares full canonical keys on hash hits (never merges distinct states) | **Proved** ([TableFunctional.antt](crates/search/proofs/TableFunctional.antt)) |
| **Local lower bound (+1 px)** | `∀ u ∈ Σ₈^{<6}, alive ⇒ X(run(s_195, u)) < 0x0029` (tight: depth 6 hits `0x0029`) | **Search-established** ([docs/search.md](docs/search.md)) |
| **Full-run upper bound** | `∃ u_1715` from `press:T` (f40) to `Victory` (f17,865) in `17,826` frames (`4:56.611`) | **Replay-verified** ([docs/timing.md](docs/timing.md)) |
| **State-key bisimulation** | `key(s₁) ≡ key(s₂) ⇒ ∀ u*, key(run(s₁, u*)) ≡ key(run(s₂, u*))` | **Target** (awaits CPU cycles + PPU spec) |
| **Speed & bus invariants** | `vx ∈ [-40, +40]` + wall-eject case split + `$077F` 21-frame bus quantization + dominance `s₁ ⪯ s₂` | **Target** ([docs/mario-proofs.md](docs/mario-proofs.md)) |
| **Global optimality (`T*`)** | `∃ u*` reaching victory in `T*` ∧ `∀ u` reaching victory, `elapsed(u) ≥ T*` | **Ultimate goal** |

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
