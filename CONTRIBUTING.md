# Contributing & Speedrun Research Guide

`ratnes` is built for people who want answers about NES games that hold up under scrutiny:
exact run timing, deterministic replay, glitch investigation, local shortest-path search, and
machine-checked lower bounds. Contributions are welcome both on the emulator/proof side and on
game-specific speedrun research.

Before changing code, read [docs/design.md](docs/design.md) and [AGENTS.md](AGENTS.md). Every
contribution to this repository is licensed under the [MIT License](LICENSE).

---

## 1. Using `ratnes` for Speedrun & TAS Research

### Rule zero: keep copyrighted assets out of the repository

Never commit ROM images (`.nes`, `.fds`, `.unf`, `.unif`), commercial game disassemblies,
copyrighted level tables, or private save dumps. Dump your own cartridges locally.

What **does** belong in the repository:
- Small synthetic test ROMs built in Python with `tests/harness.py`.
- Clean game-independent tooling (`src/`, `crates/`, `tools/`).
- Documented game analyses, memory-observation definitions, category/clock specifications,
  and reproducible experiments (see [docs/game-analysis.md](docs/game-analysis.md)). New analysis tools
  start from `tools/kit` ([docs/toolkit.md](docs/toolkit.md)) instead of their own opcode table, image reader or
  movie reader. What is found out about one game goes into its folder in [games/](games/README.md), as checks that
  anybody with the cartridge can run again. [tools/README.md](tools/README.md) says what each tool is for.

### Start by pinning down the exact question

Two speedrun claims that look similar often disagree on hardware parameters or timing rules.
Before running a search or publishing a bound, write down every parameter explicitly:

- **ROM & region:** exact ROM revision (by SHA-256), TV system (`ntsc`, `pal`, `dendy`), and
  board revision (`--board-revision sharp-b|alt|nec-a|nec-b|mmc6|mc-acc` for ambiguous MMC3 headers).
- **Power-on state:** initial RAM (`fill:00`, `stripes`, etc.), CPU–PPU clock alignment,
  APU GET/PUT parity (`--power-on get-first=0|1`), PPU whole-dot lead
  (`--power-on dot-offset=0|1|2`), PPU warm-up lockout (`--ppu-warmup on|off`), initial
  palette (`--power-on-palette zero|blargg-nes`), and DMC revision (`unexpected_dmc_reload`).
  See [docs/nondeterminism.md](docs/nondeterminism.md).
- **Allowed inputs & reset policy:** one controller or two, whether opposite directions
  (`L+R`, `U+D`) are allowed, per-frame vs sub-frame (`e` cycle events), and whether soft reset
  or power-cycling is permitted.
- **Clock & end condition:** exact start event (e.g. `press-any:T`), exact finish predicate
  (RAM bytes, PC fetch, or `last-input`), sampling boundary (frame end vs mid-frame), and
  endpoint convention. See [docs/timing.md](docs/timing.md).

Keep **observations** (what a RAM byte means), **objectives** (what counts as a win or
category rule), and **conjectures** (candidate invariants or route assumptions) separate.
Never hardcode game addresses or physics assumptions into `crates/nes`, `Nes::cycle`,
savestates, or `Nes::key` ([docs/game-analysis.md](docs/game-analysis.md)).

### Core research workflows

1. **Replay, inspect, and time runs exactly**
   - Replay `.rnm` or `.fm2` movies deterministically (convert BizHawk `.bk2` movies with
     `tools/movie/bk2_to_rnm.py`):
     ```sh
     ratnes run game.nes --movie run.fm2 \
       --split start=press-any:T \
       --split end=ram:eq:0770:02,eq:075F:07 \
       --interval start..end --time
     ```
   - Inspect live RAM (`--peek`), generate a full hardware-feature coverage report
     (`--coverage out.json`), dump frame hashes (`--hash`), screenshots (`--png`), WAV audio
     (`--wav`), or canonical savestates (`--save-state`, `--save-key`).
   - Play or step frame-by-frame interactively using the desktop or browser front end, or
     record and export crisp social-media clips (MP4, vertical Shorts, sharp GIFs, WebM) with
     an optional live controller + frame/time + RAM-watch HUD:
     ```sh
     python3 tools/play/play.py game.nes                    # tkinter via `ratnes serve`
     python3 tools/play/play.py game.nes --port 8080        # browser + Web Audio via `ratnes pipe`
     ./tools/clip.sh export game.nes -m run.rnm --from-start --hud frame,time,pad1
     ./tools/clip.sh record game.nes --last 15s --save-movie highlight.rnm
     ```
     See [tools/play/README.md](tools/play/README.md), [docs/serve.md](docs/serve.md), and
     [docs/video.md](docs/video.md).

2. **Check hardware coverage before trusting a result on a new game**
   - Check whether your game's mapper is supported in [docs/boards.md](docs/boards.md) (`49`
     board modules cover `606` mapper numbers: `471` documented plus `135` experimental,
     including MMC5, the [Famicom Disk System](docs/disk-system.md), the
     [Vs. System](docs/vs-system.md), and five expansion sound chips).
   - Run `ratnes run game.nes --movie run.rnm --coverage cov.json` to see which CPU opcodes,
     PPU registers, DMA modes, and timing edges your game exercises, and compare against
     [docs/pinning.md](docs/pinning.md) and [docs/properties.md](docs/properties.md).
   - If your run depends on an `UNPINNED` constant or a board quirk, note it alongside your
     result — or write a hardware/synthetic pin test first.

3. **Run local exhaustive or heuristic search (`ratnes search`)**
   - For short segments from a fixed movie prefix, `ratnes search` runs a verified
     breadth-first search (`crates/exact`) that replays every edge on the console and checks
     full states:
     ```sh
     ratnes search game.nes --start-movie prefix.rnm --start-frames 195 \
       --buttons -,R,RB,RA,RBA,A,B,L \
       --goal ge:006D+0086:0029 \
       --avoid eq:000E:0B \
       --max-depth 6 --write-movie winner.rnm
     ```
   - Exhaustive `--hold 1` mode (without `--beam`) goes through `crates/exact`'s proved
     `Direct.Answer` theorem (quantifying over frame executions with no CPU premise when the
     sequencer monitor passes; see [docs/semantics-search.md](docs/semantics-search.md)).
   - `--beam N --score ...` and `--hold K` (for `K > 1`) are heuristic discovery modes: they
     can find candidate movies (always replay-verified on the console), never lower bounds.

4. **Search for glitches, potentials, and global lower bounds (`crates/lift` & `tools/lift`)**
   - The key design principle of `ratnes` is **untrusted discovery, proved verification**.
     You can write a search, fuzzer, abstract interpreter, or potential generator in any
     language (C, Python, Rust, SAT/SMT) — it does not need to be trusted.
   - Any global lower-bound claim must be packaged as an RLFT certificate (v1, v2, or v3,
     optionally backed by proved contract books / `--joint` rely-guarantee tables) and
     accepted by the proof-checked `liftcheck` binary (`crates/lift`), whose soundness is
     proved end-to-end against `Nes::cycle` via Theorems `R1` and `R3`
     ([docs/optimality.md](docs/optimality.md), [docs/semantics-r1.md](docs/semantics-r1.md),
     [docs/semantics-lift.md](docs/semantics-lift.md)).
   - **Current `R1` scope:** NTSC, NROM (mapper 0), power-on CPU RAM filled with `$00`
     (quantifying over arbitrary initial PPU flags/CIRAM/OAM/palette, whole-dot lead `0..2`,
     APU GET/PUT parity, and all 65,536 initial shift-register pairs via `R1Choices.span` and
     `R1Seeded`), Reset released, two standard US NES controllers with arbitrary per-cycle
     inputs. For [cartridges that switch program
     banks](docs/semantics-r1.md#a-cartridge-that-switches-program-banks) (UNROM, AxROM, MMC1)
     there is a theorem of its own. For an MMC1 with 8 KB of cartridge RAM, `liftcheck places`
     checks [tables of places](docs/semantics-r1.md#tables-of-places), and the program may run
     code from that RAM, as *The Legend of Zelda* does. Open and welcome research directions: a
     program that checks certificates for UNROM and AxROM, code in the console's own RAM, and RAM
     that isn't zero at power-on.

5. **Separate proved, replay-verified, and measured results**
   - Always label claims clearly using the categories in [docs/properties.md](docs/properties.md)
     and [docs/mario-proofs.md](docs/mario-proofs.md):
     - **Proved:** accepted by a proof-checked binary built with `make check` / CI.
     - **Replay-verified:** witnessed by a deterministic movie replayed on `ratnes`.
     - **Measured (not proved):** fuzzing, beam search, unproved C/Python prototypes, or
       `make dev` / `make fast` runs.
   - Never cite an unproved build (`make dev`, `make fast`) or agreement with another emulator
     as proof. Agreement with Mesen, Nestopia, or BizHawk is a useful debugging lead, never a
     hardware pin.

---

## 2. Contributing Code, Hardware Accuracy & Proofs

### Building and testing

The Rattle compiler runs on x86-64-v3 Linux. Keep the preview toolchain inside a sandbox:

```sh
tools/preview-toolchain.sh ../rattle   # fetch hash-pinned Rattle source & compiler
make dev RATTLE=../rattle/rattle       # fast unproved build for iteration
make test RATTLE=../rattle/rattle      # run the Python test suite against the unproved build
make check                             # Bazel: prove every goal, then optimize
```

To fetch the freely licensed hardware test ROM suites (`nes-test-roms`, `SingleStepTests`,
`AccuracyCoin`, `holy-mapperel`, `Famicom-Tests/saxtest`) by pinned hash:

```sh
tools/fetch-test-roms.sh /path/to/roms
RATNES_ROMS=/path/to/roms make test RATTLE=../rattle/rattle
```

To check the standalone Lean 4 CPU model (requires Lean 4 via `elan`; see [docs/lean.md](docs/lean.md)):

```sh
python3 tools/lean/export.py --check
(cd lean && lake build)
python3 -m unittest tests/test_lean_cpu.py
```

### Rules the codebase enforces

Every machine crate under `crates/` is written to remain formally verifiable. `tests/test_rules.py`
and CI enforce these invariants automatically:

- **Plain data, no IO in `crates/`.** No files, clocks, randomness, `std::fs`/`std::io`,
  `unsafe`, `dyn`, `Rc`, `RefCell`, or mutable statics inside `crates/`. All IO lives in `src/`
  and `tools/`.
- **Small functions, plain control flow.** Keep function bodies short (aim for ≤ 60 lines;
  `test_rules.py` enforces ≤ 100), use `for`/`while`/`if`/`match` without guards or `&mut`
  capturing closures, and use explicit `wrapping_add` / `wrapping_sub` / bitmasks where
  hardware wraps (unchecked overflow aborts with `SIGILL` in Rattle's Rust dialect).
- **Proved code stays proved.** All 10 machine crates carry `#![total]` with `0 #[partial]` and
  `0` axioms. Do not remove contracts, weaken postconditions, add axioms, or mark functions
  `#[partial]` to work around a proof failure. See [docs/proving.md](docs/proving.md) and
  [docs/semantics.md](docs/semantics.md).
- **Hardware behaviour needs a source and a pin.** Cite the relevant
  [NESdev wiki](https://www.nesdev.org/wiki/) page beside the code, add a synthetic or test-ROM
  pin, and mark any timing constant not yet pinned by a test with `UNPINNED`.
- **Expectation files only improve.** `tests/expected/*.txt` ratchets every hardware test ROM
  verdict; regressions fail CI. Never weaken or delete an existing test to make a change pass.

### High-impact areas to contribute

- **Speedrun research on SMB and other games:**
  - Generating symbolic **RLFT v3** certificates and **`--joint`** routine-contract books for
    *Super Mario Bros.* to scale the proved lower bound past `2,115` frames, from column 42 of World 1-2 on
    ([wip/smb-1-1/](wip/smb-1-1/README.md)),
    toward a repaired whole-game potential ([lift-gap.md](docs/lift-gap.md#what-has-broken-s5-since))
    and `T*`.
  - Designing relational invariants or boundary-exit bounds (`R1Boundary`, `KIND_ZERO`) for
    SMB's display-buffer and object-slot overflows.
  - Applying `ratnes` to a second game (e.g. a *Zelda* dungeon question as outlined in
    [docs/game-analysis.md](docs/game-analysis.md)) and proposing shared observation/objective
    tooling.
- **Hardware accuracy & mappers:**
  - Pinning remaining `UNPINNED` constants on real NES-001 / PAL / Dendy hardware (see the open
    measurement questions at the end of [docs/pinning.md](docs/pinning.md)), and verifying
    [experimental boards](docs/boards.md#experimental-boards-cratescartsrcboardexprt) against
    real cartridges.
  - Exposing remaining chip-level power-on parameters (`Ppu::power_on_vblank`,
    `power_on_sprite_overflow`, `ResetWiring`) on `nes::PowerOn` and CLI.
- **Formal verification & Lean 4 export:**
  - Extending the standalone Lean 4 export (`tools/lean/export.py`, which already covers all
    `256 / 256` 6502 opcodes) to PPU, APU, cart, and console specs.
  - Proving state-key bisimulation (`key(s₁) ≡ key(s₂) ⇒ equal futures`) and lifting APU
    `ObsEq` non-interference to `Nes::cycle`.

### Before opening a pull request

1. Run `python3 -m unittest tests/test_rules.py tests/test_status.py` (and the full `make test`
   / `make check` suite when modifying `.rt` or `.antt` files).
2. If you changed any crate spec, run `python3 tools/lean/export.py --check`.
3. If you changed metrics, tests, or status pages, run `python3 tools/status.py --check` to
   verify the documentation numbers match the source tree.
4. In your PR description, state clearly what is **proved**, what is **tested**, and what is
   **measured or unpinned**.
