# ratnes

<img src="ratnes-logo.jpg" alt="ratnes: we have nintendo at home" width="320">

A complete, cycle-accurate formal model of the NES — written in [Rattle](https://github.com/anthropics/rattle) for x86-64 Linux — built so we can prove optimal lower bounds on speedruns.

## Why this exists

Speedrunners and tool-assisted speedrun (TAS) authors have spent decades pushing classic NES records down to individual frames. A recorded movie, however, only ever gives an **upper bound**: it proves a completion time is possible, never that it is optimal.

Proving a **lower bound** — that no sequence of button presses, no undiscovered glitch, and no obscure hardware quirk can beat a given time — requires treating the console itself as a mathematical object. Ordinary emulators aren't built for that: they approximate timing, hide hardware nondeterminism behind defaults, and tangle machine state with host IO. Hand-written simplifications of a game aren't enough either; if a model misses one edge case in the 6502, the PPU, or the game's own memory, the proof is silently wrong.

At this point, **`ratnes` is effectively a complete, working formal model of the NES**. Every part of the machine — CPU, PPU, APU, DMA, bus, controller ports, cartridge boards, Famicom Disk System, and Vs. System — is written as one pure transition function (`Nes::cycle`), stepped one CPU cycle and one PPU dot at a time, formally specified and machine-checked in CI, and pinned to real silicon by hardware test suites and commercial games:

- **One pure transition function.** `Nes::cycle` operates over plain data with no IO and no hidden randomness. Anything real consoles leave to chance (power-on RAM, clock alignment, GET/PUT phase, chip revisions) is an explicit parameter.
- **Checked and working on real software.** Every function across the machine is formally verified, and the compiled emulator passes Chris Siebert’s [AccuracyCoin](https://github.com/100thCoin/AccuracyCoin) (`147/147` at [`df7b38b3`](https://github.com/100thCoin/AccuracyCoin/tree/df7b38b3cdd68c6af34c898960e18c58094d6a39)), 2.56 million per-cycle 6502 traces, all `156/156` TASVideos NESAccuracyTests, every judged hardware test ROM, and boots 2,181 of 2,182 commercial games across 132 mappers with zero crashes (supporting `607` mapper numbers, including MMC5, FDS, Vs. System, and five expansion sound chips).
- **Untrusted search, proved verification.** Searching for routes, glitches, or lower-bound proofs can be done by any untrusted tool in any language. Accepting a lower bound is done by small, formally verified checkers proved sound against the console itself.

The console stays strictly game-independent so the same replay, timing, search, and verification tools work on any NES game ([docs/design.md](docs/design.md), [docs/game-analysis.md](docs/game-analysis.md)).

## Best runs

Elián’s [3,389-frame Super Mario Bros. replay](docs/optimality.md#the-3389-frame-replay)
sets the current upper bound. The downloadable Mario movie below takes 3,416 frames.

These [tool-assisted runs](runs/README.md) build on years of work by the
[TAS community](#tas-research-and-credits). The [movie credits](runs/README.md#publication-credits)
list the authors and link to the original publications. Use `.fm2` for whole-frame
inputs and native `.rnm` for sub-frame timing or a specific power-on clock phase.

<table>
  <tr>
    <td align="center" width="25%">
      <a href="runs/README.md#1-super-mario-bros--mario-3416fm2-3416-frames-056839"><img src="runs/media/mario-3416.gif" alt="Super Mario Bros. 3,416 frames" width="210"></a><br>
      <b>Super Mario Bros.</b> — <code>3,416</code>f (<code>0:56.839</code>)<br>
      <a href="runs/mario-3416.fm2"><code>runs/mario-3416.fm2</code></a>
    </td>
    <td align="center" width="25%">
      <a href="runs/README.md#2-the-legend-of-zelda--zelda-162rnm-zelda-181rnm-zelda-191rnm"><img src="runs/media/zelda-181.gif" alt="The Legend of Zelda 181 frames" width="210"></a><br>
      <b>The Legend of Zelda</b> — <code>162</code> / <code>181</code> / <code>191</code>f (<code>2.7–3.2 s</code>)<br>
      <a href="runs/zelda-162.rnm"><code>162</code></a> · <a href="runs/zelda-181.rnm"><code>181</code></a> · <a href="runs/zelda-191.rnm"><code>191</code></a> (<code>.rnm</code>)
    </td>
    <td align="center" width="25%">
      <a href="runs/README.md#3-battletoads--battletoads-3349rnm-3348-frames-055708"><img src="runs/media/battletoads-3349.gif" alt="Battletoads 3,348 frames" width="210"></a><br>
      <b>Battletoads</b> — <code>3,348</code>f (<code>0:55.708</code>)<br>
      <a href="runs/battletoads-3349.rnm"><code>runs/battletoads-3349.rnm</code></a>
    </td>
    <td align="center" width="25%">
      <a href="runs/README.md#4-contra"><img src="runs/media/contra-4598.gif" alt="Contra, two-player Stage 1 credits warp in 4,598 frames" width="210"></a><br>
      <b>Contra</b> — <code>4,598</code>f (<code>1:16.51</code>)<br>
      <a href="runs/contra-4598.rnm"><code>runs/contra-4598.rnm</code></a>
    </td>
  </tr>
  <tr>
    <td align="center" width="25%">
      <a href="runs/README.md#5-karnov"><img src="runs/media/karnov-2743.gif" alt="Karnov, from stage 3 to the ending in 2,743 frames" width="210"></a><br>
      <b>Karnov</b> — <code>2,743</code>f (<code>0:45.641</code>)<br>
      <a href="runs/karnov-2743.rnm"><code>runs/karnov-2743.rnm</code></a>
    </td>
  </tr>
</table>

| Game | Best run | Time (NTSC) | Verified on | Notes |
| --- | --- | ---: | --- | --- |
| **Super Mario Bros.** | [`runs/mario-3416.fm2`](runs/mario-3416.fm2) | `0:56.839` (`3,416f`) | `ratnes`, Mesen, FCEUX, `26/26` power-on states | Full closing text inside World 1-2 |
| **The Legend of Zelda** | [`runs/zelda-162.rnm`](runs/zelda-162.rnm) · [`181`](runs/zelda-181.rnm) · [`191`](runs/zelda-191.rnm) | `2.70` / `3.01` / `3.18 s` | `ratnes`, Mesen 2.1.1 | Sub-frame `.rnm`: staff credits (`162`), whole ending (`181`), main-loop whole ending (`191`) |
| **Battletoads** | [`runs/battletoads-3349.rnm`](runs/battletoads-3349.rnm) | `0:55.708` (`3,348f`) | proof-checked `ratnes`, `tools/clocked` | Requires `dot-offset 1` (set in `.rnm`); builds on [MESHUGGAH, feos and Koh1fds’ route](https://tasvideos.org/3528M) |
| **Contra** | [`runs/contra-4598.rnm`](runs/contra-4598.rnm) | `1:16.51` (`4,598f`) | `ratnes`, `tools/clocked`, Mesen 2.1.1 with matching clocks | Two players warp from Stage 1 to the full credits. **Requires a specific power-on phase.** |
| **Karnov** | [`runs/karnov-2743.rnm`](runs/karnov-2743.rnm) | `0:45.641` (`2,743f`) | `ratnes`, Mesen 2.1.1 | Stage select to stage 3, then a jump to the real ending. **Works in 18 of 24 power-on phases.** [Bounds](games/karnov/README.md): at least 222 frames for any input (tested, not proved) |

**[Contra replay settings](runs/README.md#4-contra)** · The warp requires NTSC with
`dot-offset 0` and `get-first 0`. The movie applies both automatically in `ratnes`.
All four sub-dot alignments worked with that pair, including the recorded `alignment 0`.
Use `--frames 10500` to play through the credits and the return to Stage 1.

See **[runs/README.md](runs/README.md)** for full keyframe contact sheets, ROM hashes, caveats, and exact `ratnes run` / `./tools/clip.sh` commands.

## TAS research and credits

The people who made these movies worked out routes, published their inputs and explained
how to time them. That work gave us both a starting point for new runs and a way to
check the emulator frame by frame. Thank you to the runners, researchers, judges,
encoders, console verifiers and archivists at [TASVideos](https://tasvideos.org/),
[toolAssisted.run](https://toolassisted.run/) and the wider speedrunning community.

- **Our 3,416-frame Mario movie** follows [HappyLee’s route](https://tasvideos.org/1715M)
  through the World 1-1 bonus room. We used [MrWint’s `smb-opt`](https://github.com/MrWint/smb-opt)
  to find the mushroom pickup in 1-2. The stretch from the 1-1 side pipe to the flag
  comes from someone else’s movie based on an earlier run of ours. **We’re missing that
  author’s name.** If you recognize it, [please help us credit them](https://github.com/mikolalysenko/ratnes/issues/new).
- **Earlier Mario research** includes [klmz’s warps movie](https://tasvideos.org/1330M),
  [MrWint’s warpless run](https://tasvideos.org/3665M) and
  [HappyLee and Mars608’s improvement](https://tasvideos.org/3728M).
  [OnehundredthCoin’s NES publication](https://tasvideos.org/6012M) and
  [the Famicom Disk System run](https://tasvideos.org/7167M) by threecreepio,
  OnehundredthCoin, HappyLee, Simplistic6502 and Kosmic explored other ways to end
  the game under different rules. Our [mechanics references](docs/smb-tricks.md#sources-surveyed)
  include doppelganger’s SMBDIS, [−7’s explanations](https://negative-seven.github.io/smb1explained/)
  and the TASVideos and speedrun.com guides.
- **The 3,389-frame result** we [replayed](docs/optimality.md#the-3389-frame-replay)
  is **Elián’s**. [AIOvernight](https://x.com/AIOvernight/status/2136655086684352544)
  and [LazyChillZone](https://x.com/LazyChillZone/status/2137457794722738686) also
  reported 3,389-frame results separately.
- **Console playback.** [Alyosha](https://www.youtube.com/watch?v=Vf9L45ai1jU)
  shared a successful hardware test and [GameLiveJP](https://x.com/GameLiveJP/status/2136812797719916593)
  reported a Famicom playback. We haven’t matched those reports to either timed file.
- **Battletoads** builds on [MESHUGGAH, feos and Koh1fds’ movie](https://tasvideos.org/3528M)
  through the Level 3 restart. The new search covers the final 30 frames.
- **Karnov** uses no published movie. We don’t know whether its jump to the ending was
  known before. If you do, [please tell us](https://github.com/mikolalysenko/ratnes/issues/new).

See the [publication credits](runs/README.md#publication-credits) for all 50 *Super Mario Bros.*
movies in our catalog, plus the *Zelda*, *Battletoads* and *Contra* authors. The
[hardware test credits](docs/test-roms.md#benchmark-credits) cover the people who
made it possible to check the model against the console.

## The NES as equations

![How the NES works: the processor, picture, sound, bus and cartridges as equations](docs/media/nes-formal-spec.png)

*How the NES works, on one 36 × 24 in page ([print PDF](docs/media/nes-formal-spec.pdf) · [HTML](docs/media/nes-formal-spec.html) · [generator](tools/poster)). Every equation on the sheet is drawn from our formal specifications (`lean/RatnesModel/Cpu/*.lean` and `crates/*/specs/*.antt`), the emulator source, and published 6502 bus traces.*

## Hardware accuracy

A lower-bound proof is only as trustworthy as the console underneath it, so `ratnes` pins its behaviour directly to real silicon — **never** treating agreement with another emulator as ground truth. Other emulators (Mesen, Nestopia, FCEUmm, QuickNES) are used strictly as differential fuzzers to surface leads; hardware test ROMs, pin/audio recordings, and switch-level transistor netlists settle who is right.

For cycle-level NTSC emulation, **`ratnes` now sits in the top tier of NES emulators**: it gives **the console's result in every judged hardware test suite** (AccuracyCoin, TASVideos NESAccuracyTests, `nes-test-roms`, `holy-mapperel`, SingleStepTests, and the [community tests](docs/test-roms.md#benchmark-credits)). That is a pass in all but two: `cpu_dummy_writes_oam.nes` and one of the 79 tests in `test_ppu_read_buffer.nes` [fail on consoles](docs/test-roms.md#two-tests-that-consoles-fail), and so they do here. `ratnes` also models **all four NTSC CPU–PPU power-on clock alignments** against the Visual 2A03 and Visual 2C02 transistor netlists, and matches real silicon on several edge cases where mainstream reference emulators such as Mesen diverge.

### Verified against silicon netlists & all four clock alignments

On an NTSC NES, the CPU divides the `21.477 MHz` crystal by `12` and the PPU divides it by `4`. Because both dividers wake in random states at power-on, a CPU bus access (ending when `M2` falls) can land in any of **four quarter-dot alignments** relative to the PPU's half-dot cycle. `ratnes` derives sub-dot register timing (`$2000`–`$2007`), `$2003` OAM row corruption, mid-evaluation sprite stops, `$4017`/DMC/noise phases, and cartridge M2-fall writes directly from switch-level simulations of the **Visual 2A03** and **Visual 2C02** transistor netlists (alongside die-traced schematics from [Breaking NES](https://github.com/emu-russia/breaks) and hardware pin/audio captures for MMC3B, MMC5, VRC7, FDS, and the Vs. System).

![Decapped RP2A03 and RP2C02G silicon dies and 2C02 OAM DRAM transistor netlist](docs/media/silicon-references.jpg)

*Hardware references behind the model: decapped Ricoh RP2A03 (CPU/APU/DMA) and RP2C02G (PPU) dies alongside the delayered 2C02 OAM DRAM mask stack and extracted 4-transistor NMOS dynamic cell. Raw netlists are not redistributed in this repository; see [docs/semantics-ppu.md](docs/semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks) for every rule and known analog race.*

![Sub-dot NTSC 2A03/2C02 clock-edge timing across all four power-on alignments and netlist cross-check results](docs/media/hardware-clock-edges.svg)

Across 22 random register-stress suites run in all four clock positions against the switch-level 2A03/2C02 netlists, **`113,080` of `113,124` bytes (`99.96%`) match identically** — including `17` suites with `0 / 93,012` differing bytes — with `201` exact-match programs pinned in CI ([test_clock_edges.py](tests/test_clock_edges.py)) and every remaining gate/charge race documented openly. Where TAS differential sweeps disagreed with Mesen 2.1.1 — NMI delay in taken branches, interrupts during DMC-stalled branches, `$4010` writes coinciding with DMC timer reloads, `$2004` reads during sprite evaluation, and MMC5 dot-4 attribute fetches / line-0 8×16 sprite banks — the transistor netlists and pin captures sided with `ratnes` ([docs/compare-sweep.md](docs/compare-sweep.md)).

### Test-ROM matrix & hardware coverage

Thank you to the [test authors and hardware testers](docs/test-roms.md#benchmark-credits)
who made these measurements possible. CI checks the recorded [test-ROM verdicts](tests/expected).

| Benchmark | Result | Notes |
| --- | --- | --- |
| **[AccuracyCoin](https://github.com/100thCoin/AccuracyCoin)** by [100thCoin](https://github.com/100thCoin) | **147 / 147** | CPU, PPU, APU, DMA and controller tests at [`df7b38b3`](https://github.com/100thCoin/AccuracyCoin/tree/df7b38b3cdd68c6af34c898960e18c58094d6a39) ([accuracycoin.txt](tests/expected/accuracycoin.txt)) |
| **[SingleStepTests (`nes6502`)](https://github.com/SingleStepTests/65x02)** | **2,560,000 / 2,560,000** | Every bus cycle of all 256 opcodes ([test_cpu.py](tests/test_cpu.py)) |
| **[`nestest`](https://github.com/christopherpow/nes-test-roms/blob/95d8f621ae55cee0d09b91519a8989ae0e64753b/other/nestest.txt)** by Kevin Horton | **8,991 / 8,991** | Official and unofficial opcodes, flags, and exact cycle counts |
| **[TASVideos NESAccuracyTests](https://tasvideos.org/EmulatorResources/NESAccuracyTests)** | **155 / 156** (`99.4%` of 156 judged) | `1` failure ([a console fails it too](docs/test-roms.md#two-tests-that-consoles-fail)), `0` unsupported mappers, `0` unjudged ([docs/comparison.md](docs/comparison.md)) |
| **[`nes-test-roms`](https://github.com/christopherpow/nes-test-roms)** | **199 / 201** judged + **5 / 5** audio | `112` using blargg’s protocol · `72` onscreen · `15` picture · `5` audio ([one unreadable, 83 unjudged](docs/test-roms.md#overall-summary)) |
| **[External hardware suites](docs/test-roms.md#test-programs-of-many-authors)** | **111 / 111** judged | Expansion audio, submappers, VRC2/4/6/7, MMC1A, MMC3B reload, MMC5, N163, `INC $2007` across all 4 clock phases ([suites.txt](tests/expected/suites.txt), [suites_audio.txt](tests/expected/suites_audio.txt), [suites_dma.txt](tests/expected/suites_dma.txt)) |
| **Netlist clock-edge suite** | **201 / 201** × 4 phases | 2A03/2C02 switch-level register & OAM timing programs ([test_clock_edges.py](tests/test_clock_edges.py), [test_ppu_eval_stop.py](tests/test_ppu_eval_stop.py)) |
| **[Our own test ROMs](docs/test-roms.md#test-roms-from-the-chips-themselves)** | **4,094 / 4,096** × 4 phases | Five ROMs whose expected values come from the simulated chips, with every AccuracyCoin subject in them; the `2` failures are [known](docs/semantics-ppu.md#known-differences) and come in one phase ([test_hwtests.py](tests/test_hwtests.py), [other emulators](docs/test-roms.md#other-emulators)) |
| **[`holy-mapperel`](https://github.com/pinobatch/holy-mapperel) + [`saxtest`](https://github.com/HeeminTV/Famicom-Tests) + [`full_nes_palette`](https://forums.nesdev.org/viewtopic.php?t=1209)** | **40 / 40** + **1 / 1** + **1 / 1** | Plus `6` [Tengen RAMBO-1 ROMs](https://github.com/teaguecl/nes_tengen_rambo1_research). `49` board modules cover `607` mapper numbers (`472` documented, `135` experimental; [docs/boards.md](docs/boards.md)) |

Cartridge and system support includes MMC5 (with PPU reads and vertical split), the [Famicom Disk System](docs/disk-system.md) (`.fds`), the [Vs. System](docs/vs-system.md), selectable PPU revisions (`--ppu 2C02G|2C02E|2C03`), selectable MMC3 revisions (`sharp-b`, `alt`, `mmc6`, `nec-a`, `nec-b`), and five expansion sound chips (Namco 163, VRC6, VRC7, Sunsoft 5B, and MMC5). In a 600-frame boot sweep across 132 mappers, **2,181 of 2,182** commercial ROMs booted cleanly with zero crashes — including **1,702 of 1,702** on the earlier 16-mapper set after fixing all five round-2 failures, with one remaining mapper-206 ROM stuck ([docs/compare-sweep.md](docs/compare-sweep.md#011-all-games-boot-sweep-2026-12-29-2182-roms-across-132-mappers)).

### Explicit nondeterminism & open hardware limits

Real consoles differ by revision and power-on state, so every known hardware chance variable is exposed as a parameter ([docs/nondeterminism.md](docs/nondeterminism.md)) and every unpinned timing constant stays marked `UNPINNED` in the source ([docs/pinning.md](docs/pinning.md)). Known limits compared with full gate-level simulators (Visual 2A03/2C02, BreakNES) or broader multi-peripheral emulators:

- **Remaining sub-dot edges ([#14](https://github.com/mikolalysenko/ratnes/issues/14)):** `44` bytes that still differ from the netlists across the 22 stress suites, most of them a race on the carry of coarse X when rendering is switched in mid-line ([listed here](docs/semantics-ppu.md#known-differences)), and `2` of the 4,096 tests of our own ROMs: a write to `$2004` with another access right behind it at the start of the pre-render line. APU and cartridge half-cycle edges are still being closed.
- **PAL, Dendy & analog:** PAL and Dendy sub-dot edges have no published transistor netlist and remain `UNPINNED`; analog effects (beyond optional `--ntsc` composite decoding and expansion audio mixing) sit outside the digital core semantics.
- **Breadth caveats:** `135` of the `607` mappers are marked experimental (derived from other emulators, not verified on hardware); FDS and Vs. System are covered by synthetic hardware tests rather than commercial disk/arcade dumps (and Vs. dual-CPU is not implemented yet); peripherals beyond standard pads, four-player adapters, the light gun, Arkanoid Vaus, and the Vs. control panel are not modelled.

## First target: proving optimal *Super Mario Bros.*

Our first major attempt at a complete speedrun proof is *Super Mario Bros.* (World, NROM, NTSC): find the fastest possible completion from the first frame Start is held on either controller to the game's ending (in ordinary play Bowser's axe in World 8-4), and prove no input sequence (arbitrary buttons on both controllers on every CPU cycle, Reset off, power-on CPU RAM zero) can finish sooner.

Brute-force search on the full console explodes within a handful of frames, so the proof splits into two pieces: a one-time proved reduction from the NTSC console to a smaller lifted machine (keeping only what game logic can observe across frames), and a proved certificate checker (`liftcheck`) that checks lower-bound proofs against it. Earlier in the project, two unproved C checkers were caught accepting false bounds during review and withdrawn ([#32](https://github.com/mikolalysenko/ratnes/issues/32)) — a concrete demonstration of why the checker itself has to be formally verified.

![Super Mario Bros. from Start, 2,051 frames proved and 3,389 replayed by Elián, with a gap of 1,338 frames](docs/media/smb-lower-bound.svg)

Where the *Super Mario Bros.* effort stands:

- **Upper bound for any finish** — [Elián’s 3,389-frame replay](docs/optimality.md#the-3389-frame-replay) (`0:56.390`) reaches the ending from World 1-2. Ratnes, QuickNES and FCEUmm agree on the timing at default power-on.
- **Axe finish** — [HappyLee’s TASVideos #1715](https://tasvideos.org/1715M) takes `17,826` frames (`17,809` L-steps, `0:04:56.611` on the master clock), matching Mesen 2.1.1 bit-for-bit across all 36,593,664 RAM bytes ([docs/timing.md](docs/timing.md)), with its `1-1, 1-2, 4-1, 4-2, 8-1..8-4` route verified via `witness --visits`. All 15 full SMB TASVideos publications finish (`13` match Mesen at default start; the `2` warpless runs `#1962` and `#3728` finish at power-on phase `get-first 0`, `dot-offset 2`), and 21 of 22 NTSC NROM `UNPINNED` constants were insensitive across 74 full-run replays ([docs/pinning.md](docs/pinning.md)).
- **The checked lower bound is [2,051 frames from Start](docs/optimality.md#the-2051-frame-check).** It holds for arbitrary input on both controllers and all 65,536 initial shift-register pairs under the stated console model. The first 152 frames come from enumeration. The other 1,899 come from 78 books of contracts that cover all of World 1-1, the way from its flagpole into World 1-2 and the first two sections there, with the pipe, the bonus room, lost lives, restarts and the game clock. That leaves **1,338 frames** to Elián’s 3,389-frame finish. All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2051), so anyone with a copy of the game can repeat the check.
- **No shortcut out of World 1-1 can beat the fastest known finish.** As long as the game hasn’t counted 1-1 as finished, its ending can’t come in the first [5,839 frames](docs/optimality.md#no-ending-before-world-1-1-is-finished-for-5839-frames), whatever is pressed. This isn’t a bound for the whole game: the fastest known run finishes 1-1 and ends in 1-2. It was checked on a copy of the game with one changed instruction, and a short argument carries it over to the real game. The proof files are in a [release of their own](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-1-1-5839).
- **Local lower bound (proved on the console):** `6` frames to move one pixel right from frame 195 of World 1-1 over 8 single-frame moves on controller 1 (`15,902` states checked exhaustively via `crates/exact`, with no CPU premise).
- **Potential & attack campaign (measured, not proved):** an executable potential worth `16,398` L-steps (`92.1%` of the record) survived `1.0 × 10⁹` transitions without dropping faster than one per step, but **inputs saved since then break it in real play**, mostly after a death, so that figure is withdrawn until a repaired version exists ([docs/lift-gap.md](docs/lift-gap.md#what-has-broken-s5-since)). Across `3.99 × 10⁹` adversarial steps, no faster run and no R1 violation was found, while 6 real console-confirmed SMB anomalies turned up (springboard scroll leaks, loopback and object-scan overflows, display-buffer overflows, vine L+R jumps, and wrong warps; [docs/lift-attack.md](docs/lift-attack.md)).
- **The next step is Mario’s position in the rest of 1-1.** Until column 76, and again in 1-2, the price follows Mario himself, at most 2.5 pixels a frame. In between the proof still counts how far the game has drawn the level, 4 pixels a frame at most. With his position all the way to the flagpole it comes to about 2,200 frames by calculation. After that comes the rest of [World 1-2](wip/smb-1-2/). The [gate checker](docs/semantics-lift.md#gates) checks how the sections fit together.
- **Unfinished, open for anyone:** the way from there to a finish. How the proof is put together, what is open and what would help most is in [`wip/smb-1-1`](wip/smb-1-1/). The complete proof files are in the [release of 30 December](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2051).

Full statement, trusted base, and milestone logs: [docs/optimality.md](docs/optimality.md) · [docs/mario-proofs.md](docs/mario-proofs.md).

### Live gameplay & proof overlays

These clips add `ratnes` telemetry and bounds to
[HappyLee’s *Super Mario Bros.* warps movie, TASVideos #1715](https://tasvideos.org/1715M)
([CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)).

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

### Searching for a faster route

[`tools/route`](docs/route.md) is a beam search for the inputs that reach a goal in the fewest frames, on all cores or on a graphics card. It translates the game's program first. Every run it writes is played from power-on on the whole machine before it counts. It also makes a run shorter that you already have.

```sh
python3 tools/route/route.py search question.txt -o run.fm2
python3 tools/route/route.py improve question.txt run.fm2 -o shorter.fm2
```

Frames per second in a search of *Super Mario Bros.* 1-1 with ten inputs, on a GeForce RTX 5090 and a Ryzen 7 9850X3D (30 December 2026):

| What is played | Graphics card | Processor |
|---|---:|---:|
| the whole machine, every cycle | 54.6 million | 5.2 million |
| the program without the picture and the clock | 120 million | 9.3 million |
| also without the calls that the goal doesn't need | 201 million | 18.0 million |

On the card, *Batman* plays 62.8 million frames per second, *Ninja Gaiden* 34.6, *Super Mario Bros. 3* 32.5, *Mega Man 2* 20.3, *Castlevania* 15.7 and *Contra* 11.3.

## sentar

[**Watch the Badabun recording alongside candidate inputs** · 8:50](https://raw.githubusercontent.com/mikolalysenko/ratnes/main/tools/docs/sentar/badabun.mp4) · [See the two split frames · 1:00](https://raw.githubusercontent.com/mikolalysenko/ratnes/main/tools/docs/sentar/badabun-evidence.mp4)

[Evidence, inputs and replays](tools/docs/sentar/badabun.md) · [56-second tutorial](https://raw.githubusercontent.com/mikolalysenko/ratnes/main/tools/docs/sentar/sentar.mp4) · [Walkthrough](tools/docs/sentar/README.md) · [Command reference](tools/sentar/README.md)

[`sentar`](tools/sentar/README.md) takes a recording and a matching ROM, searches for
controller inputs and replays the resulting [`.rnm`](docs/movie-format.md) from power-on.
It can also synchronize an untrimmed stream, compare two videos, or look for pieces
of a known TAS after cuts, compression and dropped frames.

In the [Badabun recording](https://www.youtube.com/watch?v=OWn0XgBJuLI) demo, pause at **6:39**.
The status bar follows [klmz’s TASVideos #1080](https://tasvideos.org/1080M) while
the two fish below it follow [darbian’s recording](https://www.youtube.com/watch?v=j8CHsUFsi1A).
We converted klmz’s inputs to RNM and adapted them under
[CC BY 2.0](https://creativecommons.org/licenses/by/2.0/).
The [room-by-room checks](tools/docs/sentar/badabun.md) distinguish that reference
from the six sequences Sentar searched for.

Thanks to [Niftski](https://www.youtube.com/watch?v=gWerwfLe-MU&t=25s) and
[LeKukie](https://www.youtube.com/watch?v=VuWItDgjX5I&t=30s) for the runs we studied.
The [LeKukie example](https://github.com/mikolalysenko/ratnes/releases/tag/sentar-examples-2026-12-27)
shows why the distinction matters. Two different input sequences gave identical
emulator video and audio. The original button presses remain unknown.

For a 60 Hz recording of the standalone NTSC game, try the
[Mario preset](tools/sentar/README.md#mario-recording-presets). This searches the
intro, checks 600 gameplay pictures and makes a local side-by-side review.

```sh
python3 tools/sentar 'Super Mario Bros. (World).nes' stream.webm --preset smb \
    --frames 600 -o run.rnm --review run.html
```

On [Niftski’s 4:54.299](https://www.youtube.com/watch?v=gWerwfLe-MU&t=25s),
the two-game stream preset found the game rectangle and timed the menu. We hid the
top 64 rows of the screen. Starting with a menu script and **no gameplay
inputs**, sentar recovered an [18,332-row RNM](tools/sentar/examples/niftski-run.rnm)
that replays from power-on through the axe. [Cues from a different
run](tools/sentar/README.md#stop-at-a-finish-cue) found both events without
manual timestamps. The
[video timestamps](tools/sentar/recordings.md#from-the-stream-to-the-axe)
give **4:54.317** and the replay gives **4:54.299**. The chart counts each
extra or missing picture along the way.

![Replay alignment for Niftski’s stream. 171 unsampled steps and 143 repeated pictures leave a net difference of 28.](tools/sentar/examples/niftski-clock.svg)

We hid the controller and frame counter in [Kryisu’s 4:57.976](https://archive.org/details/4-57_20261130).
Starting with a menu script and the two-game cartridge, sentar found a
[19,487-row movie](tools/sentar/examples/kryisu-hidden.rnm) that tracks the game
through the ending. The [two marked events](tools/sentar/recordings.md#check-the-time-independently)
landed 17,908 console frames apart, **4:57.976**. After replay we checked the
display. **195 of 197 A presses** lined up on the same video picture. Only
**53% of whole pad readings** agreed.

One [alternative Start timing](tools/sentar/recordings.md#could-start-have-been-21-frames-later)
matched the next **11,426 rows** before failing. A short clip can leave
several possible starts even when the jumps line up.

![Controller display vs hidden-display reconstruction. 195 A presses and 146 releases agree.](tools/sentar/examples/kryisu-run.svg)

Try the [comparison](tools/sentar/README.md#compare-two-recovered-movies) with the included
movies. It needs only Python. The [display-assisted movie](tools/sentar/examples/kryisu-reconstruction.rnm)
also survived a [noisy half-size transcode](tools/sentar/recordings.md#degrade-the-complete-recording)
byte for byte.

```sh
python3 tools/sentar inputs tools/sentar/examples/kryisu-reconstruction.rnm tools/sentar/examples/kryisu-hidden.rnm
```

For short ambiguous clips, [`--lift`](tools/sentar/README.md#reduce-the-search-with-lifted-controller-reads)
uses the emulator's lifted controller model to group inputs. On two Mario title
screen frames, [`--game-lift smb`](tools/sentar/README.md#add-a-game-specific-lift)
reduced 65,792 frame trials to 1,280 trials plus 1,025 observer checks.
Both searches found the same **65,536 matching input histories**.
The [press audit](tools/sentar/recordings.md#what-happens-if-we-remove-the-extra-jump)
asks a different question. Can you delete a whole button hold and still
explain every recorded picture?

| Watch the recording | Try the reconstruction |
| --- | --- |
| [Niftski’s 4:54.299](https://www.youtube.com/watch?v=gWerwfLe-MU&t=25s) | [Full run](tools/sentar/examples/niftski-run.rnm) · [timing check](tools/sentar/examples/niftski-run.json) · first inferred A press at picture 1,616 |
| [LeKukie’s 4:54.365](https://www.youtube.com/watch?v=c8mZMi1FyU0&t=22s) | [Opening movie](tools/sentar/examples/lekukie-opening.rnm) · first inferred A press at video frame 1,418 |
| [Kosmic’s April Fools video](https://www.youtube.com/watch?v=hDitYMLZ1QU&t=11s) | [CRT camera](tools/sentar/examples/kosmic-crt.rnm) and [direct capture](tools/sentar/examples/kosmic-direct.rnm) · three A presses within one frame, assuming Right+B |
| [Badabun’s disputed run](https://www.youtube.com/watch?v=OWn0XgBJuLI&t=14s) | [Check the coin room](tools/sentar/recordings.md#count-the-coins) · 11 coins disappeared while both counters changed together 12 times |
| [Ghosts ’n Goblins jumps](https://www.youtube.com/watch?v=vaUaaefKrTY&t=326s) | [Slow-motion replay](tools/sentar/recordings.md#a-slow-motion-repeat) · 245 pictures matched an earlier passage at half speed |

The [timing experiment](tools/sentar/recordings.md#transfer-the-start-and-finish)
found the same start and finish cues in two other streams, within 18 ms of the
posted times on the video clocks. The [disputed run](tools/sentar/recordings.md#a-disputed-speedrun)
shows how a small shift can change the evidence for Left+Right.
A replay shows one way to explain the pictures. **Video alone
cannot establish who supplied the inputs or whether someone cheated.**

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

- **Model & hardware:** [design.md](docs/design.md) · [properties.md](docs/properties.md) · [nondeterminism.md](docs/nondeterminism.md) · [boards.md](docs/boards.md) · [disk-system.md](docs/disk-system.md) · [vs-system.md](docs/vs-system.md) · [game-analysis.md](docs/game-analysis.md) · [toolkit.md](docs/toolkit.md)
- **Speedrun research & tools:** [runs/](runs/README.md) · [games/](games/README.md) · [timing.md](docs/timing.md) · [speedrun.md](docs/speedrun.md) · [search.md](docs/search.md) · [route.md](docs/route.md) · [video.md](docs/video.md) · [movie-format.md](docs/movie-format.md) · [savestate-format.md](docs/savestate-format.md) · [serve.md](docs/serve.md) · [tools/play](tools/play/README.md) · [tools/video](tools/video/README.md)
- ***Super Mario Bros.*:** [optimality.md](docs/optimality.md) · [mario-proofs.md](docs/mario-proofs.md) · [lift-gap.md](docs/lift-gap.md) · [lift-attack.md](docs/lift-attack.md) · [mario-coverage.md](docs/mario-coverage.md)
- **Accuracy & benchmarks:** [comparison.md](docs/comparison.md) · [compare-sweep.md](docs/compare-sweep.md) · [test-roms.md](docs/test-roms.md) · [game-bugs.md](docs/game-bugs.md) · [pinning.md](docs/pinning.md) · [corpus.md](docs/corpus.md)
- **Proofs & specs:** [proving.md](docs/proving.md) · [semantics.md](docs/semantics.md) · [semantics-r1.md](docs/semantics-r1.md) · [semantics-lift.md](docs/semantics-lift.md) · [semantics-search.md](docs/semantics-search.md) · [lean.md](docs/lean.md)

## ROMs & License

`ratnes` ships no ROM images and none belong in this repository. [`tools/fetch-test-roms.sh`](tools/fetch-test-roms.sh) fetches pinned test programs. See the [authors, sources and individual terms](docs/test-roms.md#benchmark-credits). To run a commercial game, dump a cartridge you own.

The `ratnes` code is licensed under the [MIT License](LICENSE). Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

---

*Note on formal verification: every function across all ten machine crates (`5,211` functions, `0 #[partial]`, `0` axioms, `0 unsafe`) is proved total in CI — `Nes::cycle` never panics and `Nes::run_frame` always terminates — and tied to `346,211` lines of AnTT specifications and proofs covering the chips (all `256 / 256` 6502 opcodes and `607` cartridge mapper numbers), console, movie formats, exact BFS checker, lifted console reduction (`R1`), and certificate/contract-book checker (`R3`), alongside a standalone zero-Mathlib Lean 4 export of all `256 / 256` 6502 opcodes (`51,200 / 51,200` SingleStepTests cases passing). See [docs/properties.md](docs/properties.md) and [docs/lean.md](docs/lean.md) for the crate-by-crate breakdown, what is proved versus only tested, and what remains open.*

*The logo was drawn by an image model. Nintendo and NES are trademarks of Nintendo, which has nothing to do with this project.*
