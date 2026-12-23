# ratnes

<img src="ratnes-logo.jpg" alt="ratnes: we have nintendo at home" width="320">

A complete, cycle-accurate formal model of the NES — written in [Rattle](https://github.com/anthropics/rattle) for x86-64 Linux — built so we can prove optimal lower bounds on speedruns.

## Why this exists

Speedrunners and tool-assisted speedrun (TAS) authors have spent decades pushing classic NES records down to individual frames. A recorded movie, however, only ever gives an **upper bound**: it proves a completion time is possible, never that it is optimal.

Proving a **lower bound** — that no sequence of button presses, no undiscovered glitch, and no obscure hardware quirk can beat a given time — requires treating the console itself as a mathematical object. Ordinary emulators aren't built for that: they approximate timing, hide hardware nondeterminism behind defaults, and tangle machine state with host IO. Hand-written simplifications of a game aren't enough either; if a model misses one edge case in the 6502, the PPU, or the game's own memory, the proof is silently wrong.

At this point, **`ratnes` is effectively a complete, working formal model of the NES**. Every part of the machine — CPU, PPU, APU, DMA, bus, controller ports, cartridge boards, Famicom Disk System, and Vs. System — is written as one pure transition function (`Nes::cycle`), stepped one CPU cycle and one PPU dot at a time, formally specified and machine-checked in CI, and pinned to real silicon by hardware test suites and commercial games:

- **One pure transition function.** `Nes::cycle` operates over plain data with no IO and no hidden randomness. Anything real consoles leave to chance (power-on RAM, clock alignment, GET/PUT phase, chip revisions) is an explicit parameter.
- **Checked and working on real software.** Every function across the machine is formally verified, and the compiled emulator passes AccuracyCoin (`147/147`), 2.56 million per-cycle 6502 traces, all `156/156` TASVideos NESAccuracyTests, every judged hardware test ROM, and boots 1,697 of 1,702 commercial games with zero crashes across `607` mapper numbers (including MMC5, FDS, Vs. System, and five expansion sound chips).
- **Untrusted search, proved verification.** Searching for routes, glitches, or lower-bound proofs can be done by any untrusted tool in any language. Accepting a lower bound is done by small, formally verified checkers proved sound against the console itself.

The console stays strictly game-independent so the same replay, timing, search, and verification tools work on any NES game ([docs/design.md](docs/design.md), [docs/game-analysis.md](docs/game-analysis.md)).

## The NES as equations

![How the NES works: the processor, picture, sound, bus and cartridges as equations](docs/media/nes-formal-spec.png)

*How the NES works, on one 36 × 24 in page ([print PDF](docs/media/nes-formal-spec.pdf) · [HTML](docs/media/nes-formal-spec.html) · [generator](tools/poster)). Every equation on the sheet is drawn from our formal specifications (`lean/RatnesModel/Cpu/*.lean` and `crates/*/specs/*.antt`), the emulator source, and published 6502 bus traces.*

## Hardware accuracy

Every test-ROM verdict is recorded under [`tests/expected/`](tests/expected) and enforced in CI so accuracy can only improve. Agreement with other emulators is used only to find leads, never as hardware ground truth.

| Benchmark | Result | Notes |
| --- | --- | --- |
| **AccuracyCoin** | **147 / 147** | All CPU, PPU, APU, DMA, and controller sub-tests ([accuracycoin.txt](tests/expected/accuracycoin.txt)) |
| **SingleStepTests (`nes6502`)** | **2,560,000 / 2,560,000** | Every bus cycle of all 256 opcodes ([test_cpu.py](tests/test_cpu.py)) |
| **`nestest`** | **8,991 / 8,991** | Official and unofficial opcodes, flags, and exact cycle counts |
| **TASVideos NESAccuracyTests** | **156 / 156** (`100.0%` of 156 judged) | `0` failures, `0` unsupported mappers, `0` unjudged ([docs/comparison.md](docs/comparison.md)) |
| **`nes-test-roms`** | **201 / 201** judged + **5 / 5** audio | `114` blargg · `72` onscreen · `15` picture · `5` audio (`0` failures, `0` unsupported; [docs/test-roms.md](docs/test-roms.md)) |
| **`holy-mapperel` + `saxtest` + `full_nes_palette`** | **40 / 40** + **1 / 1** + **1 / 1** | Plus `6` Tengen RAMBO-1 ROMs; `49` board modules cover `607` mapper numbers (`472` documented, `135` experimental; [docs/boards.md](docs/boards.md)) |

Cartridge and system support includes MMC5 (with PPU reads and vertical split), the [Famicom Disk System](docs/disk-system.md) (`.fds`), the [Vs. System](docs/vs-system.md), and five expansion sound chips (Namco 163, VRC6, VRC7, Sunsoft 5B, and MMC5). In a 600-frame boot sweep across 16 mappers, **1,697 of 1,702** commercial ROMs booted cleanly with zero crashes ([docs/compare-sweep.md](docs/compare-sweep.md)). Constants not yet pinned by a hardware test are explicitly marked `UNPINNED` in the source and tracked in [docs/pinning.md](docs/pinning.md).

## First target: proving optimal *Super Mario Bros.*

Our first major attempt at a complete speedrun proof is *Super Mario Bros.* (World, NROM, NTSC): find the fastest possible completion from the first frame Start is held on either controller to Bowser's axe in World 8-4, and prove no input sequence (arbitrary buttons on both controllers on every CPU cycle, Reset off, power-on CPU RAM zero) can finish sooner.

Brute-force search on the full console explodes within a handful of frames, so the proof splits into two pieces: a one-time proved reduction from the NTSC console to a smaller lifted machine (keeping only what game logic can observe across frames), and a proved certificate checker (`liftcheck`) that checks lower-bound proofs against it. Earlier in the project, two unproved C checkers were caught accepting false bounds during review and withdrawn ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) — a concrete demonstration of why the checker itself has to be formally verified.

![Super Mario Bros. optimality progress: bounds, potential, attack campaign, BFS frontier, and stage splits](docs/media/smb-lower-bound.svg)

Where the *Super Mario Bros.* effort stands:

- **Upper bound (replay-verified):** `17,826` frames (`17,809` L-steps, `0:04:56.611` on the master clock) from TASVideos #1715, matching Mesen 2.1.1 bit-for-bit across all 36,593,664 RAM bytes ([docs/timing.md](docs/timing.md)), with its `1-1, 1-2, 4-1, 4-2, 8-1..8-4` route verified via `witness --visits`. All 15 full SMB TASVideos publications finish (`13` match Mesen at default start; the `2` warpless runs `#1962` and `#3728` finish at power-on phase `get-first 0`, `dot-offset 2`), and 21 of 22 NTSC NROM `UNPINNED` constants were insensitive across 74 full-run replays ([docs/pinning.md](docs/pinning.md)).
- **Lower bound (proved on the console):** `358` frames from Start for **all 65,536 initial controller shift-register pairs** (`--expect-shifts any`), accepted by CI's proof-checked `liftcheck` across arbitrary per-cycle two-controller input (gap `17,468` frames). Only its beginning comes from enumeration: a `161,186`-member certificate for the first `152` frames, continued by one symbolic contract book (`803,285` rows, no assumption left open) for the next `206`, from the start of World 1-1 to the point where the screen has moved two pages, checked in `199.6 s`. The enumerated certificate before it gave `168` (`15,718,281` members, `17,484.2 s`; joint `[165, 17826]` bracket checked end-to-end).
- **Local lower bound (proved on the console):** `6` frames to move one pixel right from frame 195 of World 1-1 over 8 single-frame moves on controller 1 (`15,902` states checked exhaustively via `crates/exact`, with no CPU premise).
- **Potential & attack campaign (measured, not proved):** an executable potential worth `16,398` L-steps (`92.1%` of the record) survived `1.0 × 10⁹` transitions without dropping faster than one per step ([docs/lift-gap.md](docs/lift-gap.md)). Across `3.99 × 10⁹` adversarial steps, no faster run and no R1 violation was found, while 6 real console-confirmed SMB anomalies turned up (springboard scroll leaks, loopback and object-scan overflows, display-buffer overflows, vine L+R jumps, and wrong warps; [docs/lift-attack.md](docs/lift-attack.md)).
- **Next step:** state-enumerating certificates roughly double per frame entering active play (`15.72M` members at `168` frames), so this is where enumeration stopped. The step to `358` is symbolic, and so is the way on: routine contracts and gameplay invariants checked by the proved book-of-contracts / `--joint` checker and composed at proved checkpoints toward the `16,398`-step potential and `T*`.

Full statement, trusted base, and milestone logs: [docs/optimality.md](docs/optimality.md) · [docs/mario-proofs.md](docs/mario-proofs.md).

### Live gameplay & proof overlays

Each clip overlays live `ratnes` telemetry and bounds onto the TASVideos #1715 replay:

![Exhaustive BFS lower bound on World 1-1 frames 194-200](docs/media/smb-1-1-bound.gif)
*Local exhaustive lower bound in World 1-1 (`≥ 6` frames to advance one pixel from frame 195 over 8 single-frame pad-1 moves, avoiding death; [docs/search.md](docs/search.md)).*

![Live physics envelope, Sprite-0 split, 21-frame rule dial, and 2 KiB RAM heatmap on World 1-1](docs/media/smb-1-1-physics.gif)
*Where console and game invariants touch live play: forward speed cone, Sprite-0 scanline split, 21-frame-rule bus dial, and live 2 KiB RAM activity.*

![World 8-4 Bowser's Axe victory predicate and exact master clock](docs/media/smb-8-4-axe.gif)
*Upper-bound witness: Bowser's axe in World 8-4 at `17,826` frames (`296 + 12,039,893 / 19,687,500 s`, `6,370,407,156` master ticks).*

## Using `ratnes` for speedrun research

`ratnes` runs headless for scripting, exact timing, search, and certificate verification, and pairs with desktop (`ratnes serve`) or browser (`ratnes pipe`, with 48 kHz Web Audio and gamepad input) front ends:

```sh
# Exact master-clock timing between named input / RAM / PC splits
ratnes run game.nes --movie run.fm2 \
  --split start=press-any:T --split end=ram:eq:0770:02,eq:075F:07 \
  --interval start..end --time

# Judge a run by a category file (ROM, region, events, input rules, claimed time)
python3 tools/speedrun verify game.nes run.fm2 --category any.json --claim 4:56.611

# Verified local exhaustive search (or add --beam N --score ... for heuristic search)
ratnes search game.nes --start-movie prefix.rnm --start-frames 195 \
  --buttons -,R,RB,RA,RBA,A,B,L --goal ge:006D+0086:0029 --avoid eq:000E:0B \
  --max-depth 6 --write-movie winner.rnm

# Check an RLFT lower-bound certificate with the proved checker (NTSC NROM)
liftcheck game.nes cert.rlft --expect-clock from-start --expect-shifts any --expect-bound 168

# Interactive play, frame-stepping, savestates, and .rnm recording
python3 tools/play/play.py game.nes                # desktop (ratnes serve)
python3 tools/play/play.py game.nes --port 8080    # browser + Web Audio (ratnes pipe)
```

If you want to use `ratnes` for speedrun research on *Super Mario Bros.* or another NES game, read **[CONTRIBUTING.md](CONTRIBUTING.md)** and **[docs/game-analysis.md](docs/game-analysis.md)**.

## Building

The Rattle compiler runs on x86-64-v3 Linux. It is an unaudited preview binary, so keep it in a sandbox (`tools/sandbox.sh`).

```sh
tools/preview-toolchain.sh ../rattle     # pinned Rattle source & compiler, checked by hash
make dev RATTLE=../rattle/rattle         # fast unproved build, for iteration only
make test RATTLE=../rattle/rattle        # Python test suite against the unproved build
make check                               # Bazel: check every proof, then optimize
```

To verify the independent Lean 4 CPU model locally: `python3 tools/lean/export.py --check && (cd lean && lake build)`. From machines that cannot run the compiler, `tools/builder.sh dev` and `tools/builder.sh test` run on a Linux builder over SSH.

## Documentation

- **Model & hardware:** [design.md](docs/design.md) · [properties.md](docs/properties.md) · [nondeterminism.md](docs/nondeterminism.md) · [boards.md](docs/boards.md) · [disk-system.md](docs/disk-system.md) · [vs-system.md](docs/vs-system.md) · [game-analysis.md](docs/game-analysis.md)
- **Speedrun research & tools:** [timing.md](docs/timing.md) · [speedrun.md](docs/speedrun.md) · [search.md](docs/search.md) · [movie-format.md](docs/movie-format.md) · [savestate-format.md](docs/savestate-format.md) · [serve.md](docs/serve.md) · [tools/play](tools/play/README.md)
- ***Super Mario Bros.*:** [optimality.md](docs/optimality.md) · [mario-proofs.md](docs/mario-proofs.md) · [lift-gap.md](docs/lift-gap.md) · [lift-attack.md](docs/lift-attack.md) · [mario-coverage.md](docs/mario-coverage.md)
- **Accuracy & benchmarks:** [comparison.md](docs/comparison.md) · [compare-sweep.md](docs/compare-sweep.md) · [test-roms.md](docs/test-roms.md) · [pinning.md](docs/pinning.md) · [corpus.md](docs/corpus.md)
- **Proofs & specs:** [proving.md](docs/proving.md) · [semantics.md](docs/semantics.md) · [semantics-r1.md](docs/semantics-r1.md) · [semantics-lift.md](docs/semantics-lift.md) · [semantics-search.md](docs/semantics-search.md) · [lean.md](docs/lean.md)

## ROMs & License

`ratnes` ships no ROM images and none belong in this repository. Tests fetch freely licensed test ROMs by hash (`tools/fetch-test-roms.sh`). To run a commercial game, dump a cartridge you own.

Licensed under the [MIT License](LICENSE). Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

---

*Note on formal verification: every function across all nine machine crates (`3,977` functions, `0 #[partial]`, `0` axioms, `0 unsafe`) is proved total in CI — `Nes::cycle` never panics and `Nes::run_frame` always terminates — and tied to `196,273` lines of AnTT specifications and proofs covering the chips (all `256 / 256` 6502 opcodes and `606` cartridge mapper numbers), console, movie formats, exact BFS checker, lifted console reduction (`R1`), and certificate/contract-book checker (`R3`), alongside a standalone zero-Mathlib Lean 4 export of all `256 / 256` 6502 opcodes (`51,200 / 51,200` SingleStepTests cases passing). See [docs/properties.md](docs/properties.md) and [docs/lean.md](docs/lean.md) for the crate-by-crate breakdown, what is proved versus only tested, and what remains open.*

*The logo was drawn by an image model. Nintendo and NES are trademarks of Nintendo, which has nothing to do with this project.*
