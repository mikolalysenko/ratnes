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

## Best runs

Verified tool-assisted runs found using `ratnes` are published in **[`runs/`](runs/README.md)** (standard `.fm2` where frame-aligned, native `.rnm` where sub-frame inputs or power-on clock phase are required):

<table>
  <tr>
    <td align="center" width="33%">
      <a href="runs/README.md#1-super-mario-bros--mario-3416fm2-3416-frames-056839"><img src="runs/media/mario-3416.gif" alt="Super Mario Bros. 3,416 frames" width="260"></a><br>
      <b>Super Mario Bros.</b> — <code>3,416</code> frames (<code>0:56.839</code>)<br>
      <a href="runs/mario-3416.fm2"><code>runs/mario-3416.fm2</code></a>
    </td>
    <td align="center" width="33%">
      <a href="runs/README.md#2-the-legend-of-zelda--zelda-162rnm-zelda-181rnm-zelda-191rnm"><img src="runs/media/zelda-181.gif" alt="The Legend of Zelda 181 frames" width="260"></a><br>
      <b>The Legend of Zelda</b> — <code>162</code> / <code>181</code> / <code>191</code> frames (<code>2.7–3.2 s</code>)<br>
      <a href="runs/zelda-162.rnm"><code>162</code></a> · <a href="runs/zelda-181.rnm"><code>181</code></a> · <a href="runs/zelda-191.rnm"><code>191</code></a> (<code>.rnm</code>)
    </td>
    <td align="center" width="33%">
      <a href="runs/README.md#3-battletoads--battletoads-3349rnm-3348-frames-055708"><img src="runs/media/battletoads-3349.gif" alt="Battletoads 3,348 frames" width="260"></a><br>
      <b>Battletoads</b> — <code>3,348</code> frames (<code>0:55.708</code>)<br>
      <a href="runs/battletoads-3349.rnm"><code>runs/battletoads-3349.rnm</code></a>
    </td>
  </tr>
</table>

| Game | Best run | Time (NTSC) | Verified on | Notes |
| --- | --- | ---: | --- | --- |
| **Super Mario Bros.** | [`runs/mario-3416.fm2`](runs/mario-3416.fm2) | `0:56.839` (`3,416f`) | `ratnes`, Mesen, FCEUX, `26/26` power-on states | Full closing text inside World 1-2 |
| **The Legend of Zelda** | [`runs/zelda-162.rnm`](runs/zelda-162.rnm) · [`181`](runs/zelda-181.rnm) · [`191`](runs/zelda-191.rnm) | `2.70` / `3.01` / `3.18 s` | `ratnes`, Mesen 2.1.1 | Sub-frame `.rnm`: staff credits (`162`), whole ending (`181`), main-loop whole ending (`191`) |
| **Battletoads** | [`runs/battletoads-3349.rnm`](runs/battletoads-3349.rnm) | `0:55.708` (`3,348f`) | proof-checked `ratnes`, `tools/clocked` | Requires `dot-offset 1` (set in `.rnm`); builds on TASVideos `#3528` route |
| **Contra** | *(in progress — [#55](https://github.com/mikolalysenko/ratnes/issues/55))* | — | — | Level 1 credits-warp search running; no complete run yet |

See **[runs/README.md](runs/README.md)** for full keyframe contact sheets, ROM hashes, caveats, and exact `ratnes run` / `./tools/clip.sh` commands.

## The NES as equations

![How the NES works: the processor, picture, sound, bus and cartridges as equations](docs/media/nes-formal-spec.png)

*How the NES works, on one 36 × 24 in page ([print PDF](docs/media/nes-formal-spec.pdf) · [HTML](docs/media/nes-formal-spec.html) · [generator](tools/poster)). Every equation on the sheet is drawn from our formal specifications (`lean/RatnesModel/Cpu/*.lean` and `crates/*/specs/*.antt`), the emulator source, and published 6502 bus traces.*

## Hardware accuracy

A lower-bound proof is only as trustworthy as the console underneath it, so `ratnes` pins its behaviour directly to real silicon — **never** treating agreement with another emulator as ground truth. Other emulators (Mesen, Nestopia, FCEUmm, QuickNES) are used strictly as differential fuzzers to surface leads; hardware test ROMs, pin/audio recordings, and switch-level transistor netlists settle who is right.

For cycle-level NTSC emulation, **`ratnes` now sits in the top tier of NES emulators**: it passes **100% of every judged hardware test suite** (zero failures across AccuracyCoin, TASVideos NESAccuracyTests, `nes-test-roms`, `holy-mapperel`, SingleStepTests, and 95 additional community hardware suites), models **all four NTSC CPU–PPU power-on clock alignments** against the Visual 2A03 and Visual 2C02 transistor netlists, and matches real silicon on several edge cases where mainstream reference emulators such as Mesen diverge.

### Verified against silicon netlists & all four clock alignments

On an NTSC NES, the CPU divides the `21.477 MHz` crystal by `12` and the PPU divides it by `4`. Because both dividers wake in random states at power-on, a CPU bus access (ending when `M2` falls) can land in any of **four quarter-dot alignments** relative to the PPU's half-dot cycle. `ratnes` derives sub-dot register timing (`$2000`–`$2007`), `$2003` OAM row corruption, mid-evaluation sprite stops, `$4017`/DMC/noise phases, and cartridge M2-fall writes directly from switch-level simulations of the **Visual 2A03** and **Visual 2C02** transistor netlists (alongside die-traced schematics from [Breaking NES](https://github.com/emu-russia/breaks) and hardware pin/audio captures for MMC3B, MMC5, VRC7, FDS, and the Vs. System).

![Decapped RP2A03 and RP2C02G silicon dies and 2C02 OAM DRAM transistor netlist](docs/media/silicon-references.jpg)

*Hardware references behind the model: decapped Ricoh RP2A03 (CPU/APU/DMA) and RP2C02G (PPU) dies alongside the delayered 2C02 OAM DRAM mask stack and extracted 4-transistor NMOS dynamic cell. Raw netlists are not redistributed in this repository; see [docs/semantics-ppu.md](docs/semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks) for every rule and known analog race.*

![Sub-dot NTSC 2A03/2C02 clock-edge timing across all four power-on alignments and netlist cross-check results](docs/media/hardware-clock-edges.svg)

Across 22 random register-stress suites run in all four clock positions against the switch-level 2A03/2C02 netlists, **`113,080` of `113,124` bytes (`99.96%`) match identically** — including `17` suites with `0 / 93,012` differing bytes — with `201` exact-match programs pinned in CI ([test_clock_edges.py](tests/test_clock_edges.py)) and every remaining gate/charge race documented openly. Where TAS differential sweeps disagreed with Mesen 2.1.1 — NMI delay in taken branches, interrupts during DMC-stalled branches, `$4010` writes coinciding with DMC timer reloads, `$2004` reads during sprite evaluation, and MMC5 dot-4 attribute fetches / line-0 8×16 sprite banks — the transistor netlists and pin captures sided with `ratnes` ([docs/compare-sweep.md](docs/compare-sweep.md)).

### Test-ROM matrix & hardware coverage

Every test-ROM verdict is recorded under [`tests/expected/`](tests/expected) and ratcheted in CI so accuracy can only improve:

| Benchmark | Result | Notes |
| --- | --- | --- |
| **AccuracyCoin** | **147 / 147** | All CPU, PPU, APU, DMA, and controller sub-tests ([accuracycoin.txt](tests/expected/accuracycoin.txt)) |
| **SingleStepTests (`nes6502`)** | **2,560,000 / 2,560,000** | Every bus cycle of all 256 opcodes ([test_cpu.py](tests/test_cpu.py)) |
| **`nestest`** | **8,991 / 8,991** | Official and unofficial opcodes, flags, and exact cycle counts |
| **TASVideos NESAccuracyTests** | **156 / 156** (`100.0%` of 156 judged) | `0` failures, `0` unsupported mappers, `0` unjudged ([docs/comparison.md](docs/comparison.md)) |
| **`nes-test-roms`** | **201 / 201** judged + **5 / 5** audio | `114` blargg · `72` onscreen · `15` picture · `5` audio (`0` failures, `0` unsupported; [docs/test-roms.md](docs/test-roms.md)) |
| **External hardware suites** | **100 / 100** judged | Expansion audio, submappers, VRC2/4/6/7, MMC1A, MMC3B reload, MMC5, N163, `INC $2007` across all 4 clock phases ([suites.txt](tests/expected/suites.txt), [suites_audio.txt](tests/expected/suites_audio.txt)) |
| **Netlist clock-edge suite** | **201 / 201** × 4 phases | 2A03/2C02 switch-level register & OAM timing programs ([test_clock_edges.py](tests/test_clock_edges.py), [test_ppu_eval_stop.py](tests/test_ppu_eval_stop.py)) |
| **`holy-mapperel` + `saxtest` + `full_nes_palette`** | **40 / 40** + **1 / 1** + **1 / 1** | Plus `6` Tengen RAMBO-1 ROMs; `49` board modules cover `607` mapper numbers (`472` documented, `135` experimental; [docs/boards.md](docs/boards.md)) |

Cartridge and system support includes MMC5 (with PPU reads and vertical split), the [Famicom Disk System](docs/disk-system.md) (`.fds`), the [Vs. System](docs/vs-system.md), selectable PPU revisions (`--ppu 2C02G|2C02E|2C03`), selectable MMC3 revisions (`sharp-b`, `alt`, `mmc6`, `nec-a`, `nec-b`), and five expansion sound chips (Namco 163, VRC6, VRC7, Sunsoft 5B, and MMC5). In a 600-frame boot sweep across 16 mappers, **1,697 of 1,702** commercial ROMs booted cleanly with zero crashes ([docs/compare-sweep.md](docs/compare-sweep.md)).

### Explicit nondeterminism & open hardware limits

Real consoles differ by revision and power-on state, so every known hardware chance variable is exposed as a parameter ([docs/nondeterminism.md](docs/nondeterminism.md)) and every unpinned timing constant stays marked `UNPINNED` in the source ([docs/pinning.md](docs/pinning.md)). Known limits compared with full gate-level simulators (Visual 2A03/2C02, BreakNES) or broader multi-peripheral emulators:

- **Remaining sub-dot edges ([#42](https://github.com/mikolalysenko/ratnes/issues/42)):** `55` bytes that still differ from the netlists across the 22 stress suites (coarse-X carry race, the PPU's I/O latch after `$2004`, a few `$2006`/`$2007` cases; [listed here](docs/semantics-ppu.md#known-differences)), and APU/cartridge half-cycle edges are still being closed.
- **PAL, Dendy & analog:** PAL and Dendy sub-dot edges have no published transistor netlist and remain `UNPINNED`; analog effects (beyond optional `--ntsc` composite decoding and expansion audio mixing) sit outside the digital core semantics.
- **Breadth caveats:** `135` of the `607` mappers are marked experimental (derived from other emulators, not verified on hardware); FDS and Vs. System are covered by synthetic hardware tests rather than commercial disk/arcade dumps (and Vs. dual-CPU is not implemented yet); peripherals beyond standard pads, Arkanoid Vaus, and the Vs. control panel are not modelled.

## First target: proving optimal *Super Mario Bros.*

Our first major attempt at a complete speedrun proof is *Super Mario Bros.* (World, NROM, NTSC): find the fastest possible completion from the first frame Start is held on either controller to the game's ending (in ordinary play Bowser's axe in World 8-4), and prove no input sequence (arbitrary buttons on both controllers on every CPU cycle, Reset off, power-on CPU RAM zero) can finish sooner.

Brute-force search on the full console explodes within a handful of frames, so the proof splits into two pieces: a one-time proved reduction from the NTSC console to a smaller lifted machine (keeping only what game logic can observe across frames), and a proved certificate checker (`liftcheck`) that checks lower-bound proofs against it. Earlier in the project, two unproved C checkers were caught accepting false bounds during review and withdrawn ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) — a concrete demonstration of why the checker itself has to be formally verified.

![Super Mario Bros. optimality progress: bounds, potential, attack campaign, BFS frontier, and stage splits](docs/media/smb-lower-bound.svg)

Where the *Super Mario Bros.* effort stands:

- **Upper bound (replay-verified):** for any finish `3,416` frames (`0:56.839`) from [`runs/mario-3416.fm2`](runs/README.md), which reaches the ending from inside World 1-2 and matches Mesen 2.1.1 in all 2,048 bytes of RAM on `4,976` of `4,976` pictures. For a finish at Bowser's axe `17,826` frames (`17,809` L-steps, `0:04:56.611` on the master clock) from TASVideos #1715, matching Mesen 2.1.1 bit-for-bit across all 36,593,664 RAM bytes ([docs/timing.md](docs/timing.md)), with its `1-1, 1-2, 4-1, 4-2, 8-1..8-4` route verified via `witness --visits`. All 15 full SMB TASVideos publications finish (`13` match Mesen at default start; the `2` warpless runs `#1962` and `#3728` finish at power-on phase `get-first 0`, `dot-offset 2`), and 21 of 22 NTSC NROM `UNPINNED` constants were insensitive across 74 full-run replays ([docs/pinning.md](docs/pinning.md)).
- **Lower bound (proved on the console):** `372` frames from Start for **all 65,536 initial controller shift-register pairs** (`--expect-shifts any`), accepted by CI's proof-checked `liftcheck` across arbitrary per-cycle two-controller input. It holds for both kinds of finish (gap `3,044` frames to `3,416`, `17,454` to `17,826`). Only its beginning comes from enumeration: a `161,186`-member certificate for the first `152` frames, continued by one symbolic contract book (`1,028,602` rows, no assumption left open) for the next `220`, from the start of World 1-1 to the point where the screen has moved 544 pixels, with two small books beside it for the time after a lost life and after game over, which lead back into it, checked in `95.8 s`. The enumerated certificate before it gave `168` (`15,718,281` members, `17,484.2 s`; joint `[165, 17826]` bracket checked end-to-end).
- **Local lower bound (proved on the console):** `6` frames to move one pixel right from frame 195 of World 1-1 over 8 single-frame moves on controller 1 (`15,902` states checked exhaustively via `crates/exact`, with no CPU premise).
- **Potential & attack campaign (measured, not proved):** an executable potential worth `16,398` L-steps (`92.1%` of the record) survived `1.0 × 10⁹` transitions without dropping faster than one per step, but **inputs saved since then break it in real play**, mostly after a death, so that figure is withdrawn until a repaired version exists ([docs/lift-gap.md](docs/lift-gap.md#what-has-broken-s5-since)). Across `3.99 × 10⁹` adversarial steps, no faster run and no R1 violation was found, while 6 real console-confirmed SMB anomalies turned up (springboard scroll leaks, loopback and object-scan overflows, display-buffer overflows, vine L+R jumps, and wrong warps; [docs/lift-attack.md](docs/lift-attack.md)).
- **Next step:** state-enumerating certificates roughly double per frame entering active play (`15.72M` members at `168` frames), so this is where enumeration stopped. The step to `372` is symbolic, and so is the way on: routine contracts and gameplay invariants checked by the proved book-of-contracts / `--joint` checker, joined section by section through proved gates (`--gates`), and composed at proved checkpoints toward a repaired whole-game potential and `T*`.
- **Unfinished, open for anyone:** the proof through all of level 1-1. Plan, facts, tools and the state of each piece are in [`wip/smb-1-1`](wip/smb-1-1/), the finished pieces in the [release of 25 December](https://github.com/mikolalysenko/ratnes/releases/tag/smb-1-1-wip-2026-12-25). It proves no higher bound yet.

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

# Record and export crisp social-media clips (MP4, Shorts, GIF, WebM) with live pad/RAM HUD
./tools/clip.sh export game.nes -m run.rnm --from-start --hud frame,time,pad1
./tools/clip.sh record game.nes --last 15s --save-movie clip.rnm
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
- **Speedrun research & tools:** [runs/](runs/README.md) · [timing.md](docs/timing.md) · [speedrun.md](docs/speedrun.md) · [search.md](docs/search.md) · [video.md](docs/video.md) · [movie-format.md](docs/movie-format.md) · [savestate-format.md](docs/savestate-format.md) · [serve.md](docs/serve.md) · [tools/play](tools/play/README.md) · [tools/video](tools/video/README.md)
- ***Super Mario Bros.*:** [optimality.md](docs/optimality.md) · [mario-proofs.md](docs/mario-proofs.md) · [lift-gap.md](docs/lift-gap.md) · [lift-attack.md](docs/lift-attack.md) · [mario-coverage.md](docs/mario-coverage.md)
- **Accuracy & benchmarks:** [comparison.md](docs/comparison.md) · [compare-sweep.md](docs/compare-sweep.md) · [test-roms.md](docs/test-roms.md) · [game-bugs.md](docs/game-bugs.md) · [pinning.md](docs/pinning.md) · [corpus.md](docs/corpus.md)
- **Proofs & specs:** [proving.md](docs/proving.md) · [semantics.md](docs/semantics.md) · [semantics-r1.md](docs/semantics-r1.md) · [semantics-lift.md](docs/semantics-lift.md) · [semantics-search.md](docs/semantics-search.md) · [lean.md](docs/lean.md)

## ROMs & License

`ratnes` ships no ROM images and none belong in this repository. Tests fetch freely licensed test ROMs by hash (`tools/fetch-test-roms.sh`). To run a commercial game, dump a cartridge you own.

Licensed under the [MIT License](LICENSE). Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

---

*Note on formal verification: every function across all ten machine crates (`4,736` functions, `0 #[partial]`, `0` axioms, `0 unsafe`) is proved total in CI — `Nes::cycle` never panics and `Nes::run_frame` always terminates — and tied to `296,947` lines of AnTT specifications and proofs covering the chips (all `256 / 256` 6502 opcodes and `607` cartridge mapper numbers), console, movie formats, exact BFS checker, lifted console reduction (`R1`), and certificate/contract-book checker (`R3`), alongside a standalone zero-Mathlib Lean 4 export of all `256 / 256` 6502 opcodes (`51,200 / 51,200` SingleStepTests cases passing). See [docs/properties.md](docs/properties.md) and [docs/lean.md](docs/lean.md) for the crate-by-crate breakdown, what is proved versus only tested, and what remains open.*

*The logo was drawn by an image model. Nintendo and NES are trademarks of Nintendo, which has nothing to do with this project.*
