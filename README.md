# ratnes

<img src="ratnes-logo.jpg" alt="ratnes: we have nintendo at home" width="320">

A formally verified, cycle-accurate NES emulator written in [Rattle](https://github.com/anthropics/rattle) (x86-64 Linux), built to find optimal speedruns and **prove** that no input sequence can finish faster.

- **Pure, verified console.** The entire machine — CPU, PPU, APU, DMA, bus, controllers, `609` cartridge mappers, Famicom Disk System, and Vs. System — is one pure function (`Nes::cycle`) stepped one CPU cycle and one PPU dot at a time, proved total and memory-safe in CI with zero `unsafe` and zero axioms. Every hardware chance variable (power-on RAM, clock alignment, chip revision) is an explicit parameter.
- **Pinned to real silicon.** `ratnes` matches real consoles across every judged hardware test suite, passes `2.56M` per-cycle 6502 traces, matches Visual 2A03/2C02 transistor netlists across all four NTSC power-on clock alignments, and runs all `2,182` commercial images of our library, across 132 mappers, without a crash.
- **Untrusted search, proved verification.** Any tool in any language can search for routes or lower bounds; small machine-checked verifiers proved sound against `Nes::cycle` decide whether a claim holds.

| What you want to do | Tool | Guide |
|---|---|---|
| Play, replay, or time a run to the master clock | `ratnes run` / `tools/play` | [timing.md](docs/timing.md) · [tools/play](tools/play/README.md) |
| Search for a faster route (GPU / CPU / exact BFS) | `tools/route` · `ratnes search` · `tools/kit` | [route.md](docs/route.md) · [search.md](docs/search.md) · [games/](games/README.md) |
| Verify a lower-bound proof certificate | `liftcheck` | [optimality.md](docs/optimality.md) · [semantics-lift.md](docs/semantics-lift.md) |
| Reconstruct controller inputs from a video | `tools/sentar` | [tools/sentar](tools/sentar/README.md) · [Walkthrough](tools/docs/sentar/README.md) |

---

## Quick start

### Run the example

Download the [release archive](https://github.com/mikolalysenko/ratnes/releases) for Linux x86-64,
Windows x64, Apple silicon or Intel Mac. Check its SHA-256 and extract the entire folder.
Open **guide.html** in the extracted folder for an interactive walkthrough.
The [text guide](docs/quickstart.md) includes PowerShell commands and expected results.
You can generate your first game and recording locally with no external downloads.

```sh
./sentar demo example
./sentar example/dots.nes example/clip.rgb --raw --start 7 --pads all --exhaustive 0 -o example/guess.rnm --review example/review.html
./ratnes run example/dots.nes --movie example/guess.rnm --time --hash --png example/last.png
```

Open `example/review.html` to compare all twelve pictures. For route planning on any
supported standard-controller cartridge, start with [`ratnes search`](docs/search.md).
Use `./ratnes-route probe game.nes` to find RAM bytes that change with input
and `--beam` and `--score` in `ratnes search` for a multi-core search. On supported NTSC boards,
[`ratnes-route`](docs/route.md) uses a local C compiler to translate the game for faster
searches. [Check a game](docs/route.md#check-your-game) with
`./ratnes-route check game.nes`. To search the example, run
`./ratnes-route search example/press.txt -o example/translated.fm2`.

The checked Rattle emulator and `liftcheck` ship in the Linux archive. The native Mac and Windows
emulators use the same sources with an **unverified** Rust build. On every platform, sentar
and the translated planner are outside the proof. See [release builds and cross-platform tests](tools/release/README.md).

### Building from source

The Rattle compiler runs on x86-64-v3 Linux. Keep the unaudited preview compiler inside a sandbox (`tools/sandbox.sh`).

```sh
tools/preview-toolchain.sh ../rattle   # fetch hash-pinned Rattle source & compiler
make dev RATTLE=../rattle/rattle       # fast unproved build (for iteration only)
make test RATTLE=../rattle/rattle      # Python test suite against the unproved build
make check                             # Bazel: prove every goal, then optimize
```

From macOS or another host using the shared Linux builder and GitHub Actions:

```sh
tools/builder.sh dev                   # unproved build over SSH
tools/builder.sh test                  # run test suite on the unproved build
tools/builder.sh trial lift            # fast cached single-crate proof trial (not a verdict)
tools/prove.sh [--test] NAME           # full hosted proof run (and optional test suite)
```

Unproved builds (`make dev`, `make fast`) check no proofs and are not byte-identical to proved builds. To check the standalone Lean 4 CPU model locally: `python3 tools/lean/export.py --check && (cd lean && lake build)`.

### Common commands

```sh
# 1. Play interactively (desktop via `ratnes serve`, or browser + Web Audio via `ratnes pipe`)
python3 tools/play/play.py game.nes
python3 tools/play/play.py game.nes --port 8080

# 2. Exact master-clock timing between input / RAM / PC splits
ratnes run game.nes --movie run.fm2 \
  --split start=press-any:T --split end=ram:eq:0770:02,eq:075F:07 \
  --interval start..end --time

# 3. Search for or shorten a route (GPU/multi-core beam search, or verified local BFS)
python3 tools/route/route.py search question.txt -o run.fm2
python3 tools/route/route.py improve question.txt run.fm2 -o shorter.fm2
ratnes search game.nes --start-movie prefix.rnm --start-frames 195 \
  --buttons -,R,RB,RA,RBA,A,B,L --goal ge:006D+0086:0029 --avoid eq:000E:0B \
  --max-depth 6 --write-movie winner.rnm

# 4. Check a lower-bound certificate with the proved verifier (NTSC NROM)
liftcheck game.nes cert.rlft --expect-clock from-start --expect-shifts any --expect-bound 168

# 5. Reconstruct controller inputs from a recording (sentar)
python3 tools/sentar 'Super Mario Bros. (World).nes' stream.webm --preset smb \
  --frames 600 -o run.rnm --review run.html

# 6. Export a video clip (MP4, Shorts, GIF, WebM) with live pad/RAM HUD
./tools/clip.sh export game.nes -m run.rnm --from-start --hud frame,time,pad1
```

### Route search throughput (`tools/route`)

[`tools/route`](docs/route.md) translates a game's ROM to run beam searches across all CPU cores or an OpenCL GPU, then replays every winning movie from power-on on the full machine before writing it.

Frames per second on *Super Mario Bros.* 1-1 with ten inputs (GeForce RTX 5090 vs. Ryzen 7 9850X3D, 30 December 2026):

| What is simulated | GPU (RTX 5090) | CPU (9850X3D) |
|---|---:|---:|
| Whole machine, every cycle | `54.6M` | `5.2M` |
| Game program without PPU & clock | `120M` | `9.3M` |
| Without calls unneeded for the goal | `201M` | `18.0M` |

On the RTX 5090, *Batman* runs at `62.8M` fps, *Ninja Gaiden* `34.6M`, *Super Mario Bros. 3* `32.5M`, *Mega Man 2* `20.3M`, *Castlevania* `15.7M`, and *Contra* `11.3M`. Want to analyze a new game? See **[CONTRIBUTING.md](CONTRIBUTING.md)**, **[games/](games/README.md)**, and **[docs/toolkit.md](docs/toolkit.md)**.

---

## Best runs

Elián’s [3,389-frame *Super Mario Bros.* replay](docs/optimality.md#the-3389-frame-replay) sets the current SMB upper bound (private file); the downloadable Mario movie below takes `3,416` frames. Use `.fm2` for whole-frame inputs and native `.rnm` for sub-frame timing or a specific power-on clock phase.

<table>
  <tr>
    <td align="center" width="25%">
      <a href="runs/README.md#1-super-mario-bros--mario-3416fm2-3416-frames-056839"><img src="runs/media/mario-3416.gif" alt="Super Mario Bros. 3,416 frames" width="210"></a><br>
      <b>Super Mario Bros.</b> — <code>3,416</code>f (<code>0:56.839</code>)<br>
      <a href="runs/mario-3416.fm2"><code>runs/mario-3416.fm2</code></a>
    </td>
    <td align="center" width="25%">
      <a href="runs/README.md#2-the-legend-of-zelda--zelda-160rnm-zelda-161rnm-zelda-181rnm-zelda-191rnm"><img src="runs/media/zelda-181.gif" alt="The Legend of Zelda 181 frames" width="210"></a><br>
      <b>The Legend of Zelda</b> — <code>160</code>–<code>191</code>f (<code>2.66–3.18 s</code>)<br>
      <a href="runs/zelda-160.rnm"><code>160</code></a> · <a href="runs/zelda-161.rnm"><code>161</code></a> · <a href="runs/zelda-181.rnm"><code>181</code></a> · <a href="runs/zelda-191.rnm"><code>191</code></a> (<code>.rnm</code>)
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
      <a href="runs/README.md#5-karnov"><img src="runs/media/karnov-1485.gif" alt="Karnov, from stage 3 to the ending in 1,485 frames" width="210"></a><br>
      <b>Karnov</b> — <code>1,485</code>f (<code>0:24.709</code>)<br>
      <a href="runs/karnov-1485.rnm"><code>runs/karnov-1485.rnm</code></a>
    </td>
    <td align="center" width="25%">
      <a href="runs/README.md#6-mike-tysons-punch-out"><img src="runs/media/punchout-926.gif" alt="Mike Tyson's Punch-Out!!, staff credits in 926 frames" width="210"></a><br>
      <b>Punch-Out!!, credits</b> — <code>926</code>f (<code>0:15.408</code>), proved to be the fastest<br>
      <a href="runs/punchout-926.rnm"><code>runs/punchout-926.rnm</code></a>
    </td>
    <td align="center" width="25%">
      <a href="runs/README.md#7-castlevania-iii-draculas-curse"><img src="runs/media/castlevania3-13758.gif" alt="Castlevania III, from the Clock Tower to the staff credits in 13,758 frames" width="210"></a><br>
      <b>Castlevania III</b> — <code>13,758</code>f (<code>3:48.923</code>)<br>
      <a href="runs/castlevania3-13758.rnm"><code>runs/castlevania3-13758.rnm</code></a>
    </td>
  </tr>
</table>

| Game | Movie | Time (NTSC) | Verified on | Notes |
| --- | --- | ---: | --- | --- |
| **Super Mario Bros.** | [`runs/mario-3416.fm2`](runs/mario-3416.fm2) | `0:56.839` (`3,416f`) | `ratnes`, Mesen, FCEUX, `26/26` power-on states | Full closing text inside World 1-2 |
| **The Legend of Zelda** | [`160`](runs/zelda-160.rnm) · [`161`](runs/zelda-161.rnm) · [`181`](runs/zelda-181.rnm) · [`191`](runs/zelda-191.rnm) | `2.66` / `2.68` / `3.01` / `3.18 s` | `ratnes`, Mesen 2.1.1 | Sub-frame `.rnm`: staff credits (`160` at `0/0/1`, `161` at default `0/0/0`), whole ending (`181`), clean main-loop return (`191`) |
| **Battletoads** | [`runs/battletoads-3349.rnm`](runs/battletoads-3349.rnm) | `0:55.708` (`3,348f`) | proof-checked `ratnes`, `tools/clocked` | Needs `dot-offset 1` (set in `.rnm`); builds on [TASVideos #3528](https://tasvideos.org/3528M) |
| **Contra** | [`runs/contra-4598.rnm`](runs/contra-4598.rnm) | `1:16.51` (`4,598f`) | `ratnes`, `tools/clocked`, Mesen 2.1.1 | 2-player Stage 1 warp; requires `dot-offset 0`, `get-first 0` (set in `.rnm`; use `--frames 10500` for credits) |
| **Karnov** | [`runs/karnov-1485.rnm`](runs/karnov-1485.rnm) | `0:24.709` (`1,485f`) | `ratnes`, Mesen 2.1.1 | Stage select to stage 3, then a jump to the real ending. Works in 20 of 24 power-on phases. [Bounds](games/karnov/README.md): at least 222 frames for any input (tested, not proved) |
| **Mike Tyson's Punch-Out!!** | [`runs/punchout-926.rnm`](runs/punchout-926.rnm) | `0:15.408` (`926f`) | `ratnes`, Mesen 2.1.1, all 24 power-on phases | Staff credits by their password, [proved](games/punchout/README.md) to be the fastest for any input |
| **Castlevania III** | [`runs/castlevania3-13758.rnm`](runs/castlevania3-13758.rnm) | `3:48.923` (`13,758f`) | `ratnes` | Clock Tower to the staff credits, by throwing a weapon that doesn't exist. Works in 1 of 24 power-on phases; [a run of 15,889 frames](runs/castlevania3-15889.rnm) works in 4. [Still being shortened](games/castlevania3/README.md), no lower bound so far |

See **[runs/README.md](runs/README.md)** for contact sheets, ROM hashes, caveats, and exact replay commands.

### TAS research and credits

These movies build on decades of work by runners, researchers, judges, console verifiers, and archivists at [TASVideos](https://tasvideos.org/) and [toolAssisted.run](https://toolassisted.run/):

- ***Super Mario Bros.* (`3,416`f):** follows [HappyLee’s route](https://tasvideos.org/1715M) through the 1-1 bonus room, uses [MrWint’s `smb-opt`](https://github.com/MrWint/smb-opt) for the 1-2 mushroom pickup, and adapts a 1-1 side-pipe-to-flag segment whose author's name we are still missing — if you recognize it, [please help us credit them](https://github.com/mikolalysenko/ratnes/issues/new). Earlier SMB research includes [klmz](https://tasvideos.org/1330M), [MrWint](https://tasvideos.org/3665M), [HappyLee & Mars608](https://tasvideos.org/3728M), [OnehundredthCoin](https://tasvideos.org/6012M), [the FDS run](https://tasvideos.org/7167M) (threecreepio, OnehundredthCoin, HappyLee, Simplistic6502, Kosmic), doppelganger’s SMBDIS, and [−7’s SMB1 Explained](https://negative-seven.github.io/smb1explained/).
- ***Super Mario Bros.* (`3,389`f):** replayed from **Elián’s** run ([AIOvernight](https://x.com/AIOvernight/status/2136655086684352544) and [LazyChillZone](https://x.com/LazyChillZone/status/2137457794722738686) also reported 3,389-frame results; [Alyosha](https://www.youtube.com/watch?v=Vf9L45ai1jU) and [GameLiveJP](https://x.com/GameLiveJP/status/2136812797719916593) shared console playbacks).
- ***Battletoads*:** builds on [MESHUGGAH, feos, and Koh1fds’ movie](https://tasvideos.org/3528M) through the Level 3 restart; the new search covers the final 30 frames.
- ***Karnov*:** uses no published movie; if this jump to the ending was known before, [please tell us](https://github.com/mikolalysenko/ratnes/issues/new).
- ***Mike Tyson's Punch-Out!!*:** uses no published movie; if someone was faster, [please tell us](https://github.com/mikolalysenko/ratnes/issues/new).
- ***Castlevania III*:** uses no published movie; if this jump to the credits was known before, [please tell us](https://github.com/mikolalysenko/ratnes/issues/new).

Full credits: [publication credits](runs/README.md#publication-credits) (50 SMB movies + Zelda, Battletoads, Contra) · [hardware test credits](docs/test-roms.md#benchmark-credits).

---

## Proving optimal *Super Mario Bros.*

A recorded movie only proves an **upper bound** (a time is achievable). Proving a **lower bound** (no button sequence on either controller, even changing every CPU cycle, can finish sooner) splits into two machine-checked pieces:

1. **Theorem `R1` (proved once):** reduces the full NTSC console (`Nes::cycle`) to a smaller lifted machine that keeps only what game logic can observe across frames, spanning power-on clock/PPU/APU choices and all 65,536 initial controller shift-register pairs (`R1Shifted`).
2. **Theorem `R3` (`liftcheck`):** a small proved verifier that checks lower-bound certificates and rely-guarantee contract books against the lifted machine.

![Super Mario Bros. from Start, 2,275 frames proved and 3,389 replayed by Elián, with a gap of 1,114 frames](docs/media/smb-lower-bound.svg)

- **Proved lower bound (whole game):** **[2,275 frames from Start](docs/optimality.md#the-2275-frame-check)**, for any input on both controllers and all 65,536 initial shift-register pairs. It counts up to the frame in which the game enters its final mode in world 8, on a console that starts with cleared memory and is never reset ([the exact statement](docs/optimality.md#the-statement)). The first 152 frames come from enumeration, the other 2,123 from 107 books of contracts that cover all of World 1-1, the way from its flagpole into World 1-2 and the first nine sections there. That leaves **1,114 frames** to Elián’s 3,389-frame finish. All proof files are in the [release](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-2275), so anyone with a copy of the game can repeat the check.
- **No shortcut out of World 1-1 can beat the fastest known finish:** as long as the game hasn’t counted 1-1 as finished, its ending can’t come before frame [5,839](docs/optimality.md#no-ending-before-world-1-1-is-finished-for-5839-frames), whatever is pressed ([files](https://github.com/mikolalysenko/ratnes/releases/tag/smb-proof-1-1-5839)). This is a statement about World 1-1, not a bound for the whole game. It was checked on a copy of the game in which 1-1 can’t be finished; a short argument carries it over to the real one.
- **Replay-verified upper bounds:** **`3,389` frames** (`0:56.390`) for any finish (Elián’s World 1-2 replay), and **`17,826` frames** (`0:04:56.611`) for Bowser’s axe in World 8-4 ([HappyLee’s TASVideos #1715](https://tasvideos.org/1715M), matching Mesen across all 36.6M RAM bytes).
- **Local exact bound on the console:** `≥ 6` frames to move 1 px right from frame 195 of World 1-1 over 8 pad-1 moves (`15,902` states checked exhaustively via `crates/exact`, with no CPU premise).
- **In work:** Mario’s position in the second half of [World 1-1](wip/smb-1-1/README.md#how-it-goes-on), where the proof still counts only how fast the level can be drawn, and more of [World 1-2](wip/smb-1-2/).
- **Unfinished, open for anyone:** the way from there to a finish. How the proof is put together, what is open and what would help most is in [`wip/smb-1-1`](wip/smb-1-1/README.md), [docs/optimality.md](docs/optimality.md) and [docs/mario-proofs.md](docs/mario-proofs.md).

<details>
<summary>Live gameplay &amp; proof overlays (on HappyLee’s TASVideos #1715, CC BY 2.0)</summary>

![Exhaustive BFS lower bound on World 1-1 frames 194-200](docs/media/smb-1-1-bound.gif)
*Local exhaustive lower bound in World 1-1 (`≥ 6` frames to advance 1 px from frame 195; [docs/search.md](docs/search.md)).*

![Live physics envelope, Sprite-0 split, 21-frame rule dial, and 2 KiB RAM heatmap on World 1-1](docs/media/smb-1-1-physics.gif)
*Forward speed cone, Sprite-0 scanline split, 21-frame-rule bus dial, and live 2 KiB RAM activity.*

![World 8-4 Bowser's Axe victory predicate and exact master clock](docs/media/smb-8-4-axe.gif)
*Upper-bound witness: Bowser’s axe in World 8-4 at `17,826` frames (`6,370,407,156` master ticks).*

</details>

---

## Reconstructing inputs from video (`sentar`)

[`sentar`](tools/sentar/README.md) runs `ratnes` backwards: given a video recording and a matching ROM, it searches for controller inputs, writes a playable [`.rnm`](docs/movie-format.md), replays it from power-on, and reports clock gaps, timing checks, and alternative inputs. It also supports untrimmed streams, paired 30 fps captures, slow-motion/cut detection, and TAS matching.

- **Demos & guides:** [56-second tutorial](https://raw.githubusercontent.com/mikolalysenko/ratnes/main/tools/docs/sentar/sentar.mp4) · [Walkthrough](tools/docs/sentar/README.md) · [Command reference](tools/sentar/README.md) · [Badabun side-by-side (8:50)](https://raw.githubusercontent.com/mikolalysenko/ratnes/main/tools/docs/sentar/badabun.mp4) · [Split frames (1:00)](https://raw.githubusercontent.com/mikolalysenko/ratnes/main/tools/docs/sentar/badabun-evidence.mp4) · [Evidence](tools/docs/sentar/badabun.md)

| Recording | What `sentar` found |
| --- | --- |
| [Niftski’s 4:54.299](https://www.youtube.com/watch?v=gWerwfLe-MU&t=25s) | Blind recovery of an [18,332-row RNM](tools/sentar/examples/niftski-run.rnm) through the axe with the HUD hidden; replay time **4:54.299** vs video timestamps **4:54.317** ([clock chart](tools/sentar/examples/niftski-clock.svg)) |
| [Kryisu’s 4:57.976](https://archive.org/details/4-57_20261130) | Blind [19,487-row RNM](tools/sentar/examples/kryisu-hidden.rnm) with display hidden matched **195/197 A presses** and timed **4:57.976**, while only **53%** of full pad readings matched — showing how unseen holds remain ambiguous ([comparison chart](tools/sentar/examples/kryisu-run.svg)) |
| [LeKukie’s 4:54.365](https://www.youtube.com/watch?v=c8mZMi1FyU0&t=22s) | [Opening movie](tools/sentar/examples/lekukie-opening.rnm); [release examples](https://github.com/mikolalysenko/ratnes/releases/tag/sentar-examples-2026-12-27) show two distinct input sequences giving identical video and audio |
| [Kosmic’s April Fools video](https://www.youtube.com/watch?v=hDitYMLZ1QU&t=11s) | [CRT camera](tools/sentar/examples/kosmic-crt.rnm) and [direct capture](tools/sentar/examples/kosmic-direct.rnm) aligned within one frame |
| [Badabun’s disputed run](https://www.youtube.com/watch?v=OWn0XgBJuLI&t=14s) | At 6:39, status bar tracks [klmz’s #1080](https://tasvideos.org/1080M) (CC BY 2.0) while fish track [darbian](https://www.youtube.com/watch?v=j8CHsUFsi1A); [coin-room audit](tools/sentar/recordings.md#count-the-coins) |
| [Ghosts ’n Goblins](https://www.youtube.com/watch?v=vaUaaefKrTY&t=326s) | [Slow-motion repeat](tools/sentar/recordings.md#a-slow-motion-repeat): 245 pictures matched an earlier passage at half speed |

> A replay shows one input sequence that explains the pixels — **video alone cannot establish who supplied the inputs or whether someone cheated.**

---

## Hardware accuracy & formal model

Other emulators (Mesen, Nestopia, FCEUmm, QuickNES) are used only as differential fuzzers; hardware test ROMs, pin captures, and switch-level **Visual 2A03 / Visual 2C02** transistor netlists settle who is right.

![How the NES works: the processor, picture, sound, bus and cartridges as equations](docs/media/nes-formal-spec.png)
*The whole NES as equations on one 36 × 24 in sheet ([print PDF](docs/media/nes-formal-spec.pdf) · [HTML](docs/media/nes-formal-spec.html) · [generator](tools/poster)).*

### Silicon netlists & all four NTSC clock alignments

`ratnes` models all **four NTSC quarter-dot CPU–PPU power-on alignments** against the Visual 2A03 and Visual 2C02 netlists (plus [Breaking NES](https://github.com/emu-russia/breaks) schematics and hardware captures for MMC3B, MMC5, VRC7, FDS, and Vs. System). Across 22 random register-stress suites in all four alignments, **`113,080 / 113,124` bytes (`99.96%`) match the netlists identically**, with `201` exact-match programs pinned in CI ([test_clock_edges.py](tests/test_clock_edges.py)).

<details>
<summary>Silicon die references &amp; sub-dot clock-edge timing diagrams</summary>

![Decapped RP2A03 and RP2C02G silicon dies and 2C02 OAM DRAM transistor netlist](docs/media/silicon-references.jpg)
*Decapped RP2A03 and RP2C02G dies alongside the delayered 2C02 OAM DRAM mask stack (raw netlists are not redistributed; see [docs/semantics-ppu.md](docs/semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks)).*

![Sub-dot NTSC 2A03/2C02 clock-edge timing across all four power-on alignments and netlist cross-check results](docs/media/hardware-clock-edges.svg)

</details>

### Test-ROM matrix

`ratnes` gives **the console's result in every judged hardware test suite** (passing all but two tests — `cpu_dummy_writes_oam.nes` and one sub-test of `test_ppu_read_buffer.nes` — that [fail on real consoles too](docs/test-roms.md#two-tests-that-consoles-fail)). Thank you to the [test authors and hardware testers](docs/test-roms.md#benchmark-credits).

| Benchmark | Result | Notes |
| --- | --- | --- |
| **[SingleStepTests (`nes6502`)](https://github.com/SingleStepTests/65x02)** | **2,560,000 / 2,560,000** | Every bus cycle of all 256 opcodes ([test_cpu.py](tests/test_cpu.py)) |
| **[`nestest`](https://github.com/christopherpow/nes-test-roms/blob/95d8f621ae55cee0d09b91519a8989ae0e64753b/other/nestest.txt)** by Kevin Horton | **8,991 / 8,991** | Official and unofficial opcodes, flags, and cycle counts |
| **[TASVideos NESAccuracyTests](https://tasvideos.org/EmulatorResources/NESAccuracyTests)** | **155 / 156** (`99.4%` of 156 judged) | `1` failure ([a console fails it too](docs/test-roms.md#two-tests-that-consoles-fail)), `0` unsupported mappers, `0` unjudged ([docs/comparison.md](docs/comparison.md)) |
| **[`nes-test-roms`](https://github.com/christopherpow/nes-test-roms)** | **200 / 202** judged + **5 / 5** audio | `112` using blargg’s protocol · `73` onscreen · `15` picture · `5` audio ([one unreadable, 82 unjudged](docs/test-roms.md#overall-summary)) |
| **[External hardware suites](docs/test-roms.md#test-programs-of-many-authors)** | **111 / 111** judged | Expansion audio, submappers, VRC2/4/6/7, MMC1A, MMC3B, MMC5, N163, `INC $2007` across 4 clock phases |
| **Netlist clock-edge suite** | **201 / 201** × 4 phases | Switch-level 2A03/2C02 register & OAM timing ([test_clock_edges.py](tests/test_clock_edges.py), [test_ppu_eval_stop.py](tests/test_ppu_eval_stop.py)) |
| **[Our own test ROMs](docs/test-roms.md#test-roms-from-the-chips-themselves)** | **4,636 / 4,636** × 4 phases | Five ROMs whose expected bytes come from simulated 2A03/2C02 chips across CPU, PPU, OAM, bus, and CHR-ROM ([test_hwtests.py](tests/test_hwtests.py), [other emulators](docs/test-roms.md#other-emulators)) |
| **[`holy-mapperel`](https://github.com/pinobatch/holy-mapperel) + [`saxtest`](https://github.com/HeeminTV/Famicom-Tests) + [`full_nes_palette`](https://forums.nesdev.org/viewtopic.php?t=1209)** | **40 / 40** + **1 / 1** + **1 / 1** | Plus `6` [RAMBO-1 ROMs](https://github.com/teaguecl/nes_tengen_rambo1_research). `ratnes info` names `609` mapper numbers and flags `137` as experimental with submapper 0 ([docs/boards.md](docs/boards.md)). |

All `2,182` commercial images of our library, across 132 mappers, run without a crash. For the `2,168` that Mesen can play we compared both emulators' pictures over 30 seconds: **`2,117`** games show the same (`206` of them once ratnes does three things as Mesen does, `42` from another state at power-on), `12` have at most two colours in either, and `39` differ. [Each of those is listed with its cause, or as open](docs/compare-sweep.md#012-the-whole-library-in-pictures-2026-12-31).

### Known limits

- **Sub-dot edges ([#14](https://github.com/mikolalysenko/ratnes/issues/14)):** `44` bytes still differ from the netlists across the 22 stress suites ([details](docs/semantics-ppu.md#known-differences)); APU and cartridge half-cycle edges are still being closed.
- **PAL, Dendy & analog:** PAL/Dendy sub-dot edges lack a published transistor netlist and stay marked `UNPINNED` ([docs/pinning.md](docs/pinning.md)); analog effects beyond optional `--ntsc` composite decoding and expansion audio mixing sit outside the digital core.
- **Breadth**. `137` of `609` mapper numbers are experimental with submapper 0. Synthetic tests cover the FDS and Vs. System, including [two linked CPUs and screens on mapper 99](docs/vs-system.md#dualsystem). The [controller guide](docs/controllers.md) lists the supported devices, including the Power Pad, Family Trainer, Jissen Mahjong controller and other expansion devices, with their hardware limits.

---

## Documentation

- **Model & hardware:** [design.md](docs/design.md) · [properties.md](docs/properties.md) · [nondeterminism.md](docs/nondeterminism.md) · [boards.md](docs/boards.md) · [disk-system.md](docs/disk-system.md) · [vs-system.md](docs/vs-system.md) · [game-analysis.md](docs/game-analysis.md) · [second-game.md](docs/second-game.md) · [toolkit.md](docs/toolkit.md)
- **Speedrun tools:** [runs/](runs/README.md) · [games/](games/README.md) · [route.md](docs/route.md) · [search.md](docs/search.md) · [timing.md](docs/timing.md) · [speedrun.md](docs/speedrun.md) · [video.md](docs/video.md) · [movie-format.md](docs/movie-format.md) · [savestate-format.md](docs/savestate-format.md) · [serve.md](docs/serve.md) · [pipe-protocol.md](docs/pipe-protocol.md) · [tools/play](tools/play/README.md) · [tools/video](tools/video/README.md) · [tools/sentar](tools/sentar/README.md)
- ***Super Mario Bros.*:** [optimality.md](docs/optimality.md) · [mario-proofs.md](docs/mario-proofs.md) · [lift.md](docs/lift.md) · [lift-gap.md](docs/lift-gap.md) · [lift-attack.md](docs/lift-attack.md) · [smb-tricks.md](docs/smb-tricks.md) · [mario-coverage.md](docs/mario-coverage.md) · [wip/smb-1-1](wip/smb-1-1/README.md) · [wip/smb-1-2](wip/smb-1-2/README.md)
- **Accuracy & benchmarks:** [comparison.md](docs/comparison.md) · [compare-sweep.md](docs/compare-sweep.md) · [compare-breaknes.md](docs/compare-breaknes.md) · [compare-libretro.md](docs/compare-libretro.md) · [compare-ace.md](docs/compare-ace.md) · [test-roms.md](docs/test-roms.md) · [game-bugs.md](docs/game-bugs.md) · [pinning.md](docs/pinning.md) · [corpus.md](docs/corpus.md)
- **Proofs & CI:** [proving.md](docs/proving.md) · [semantics.md](docs/semantics.md) · [semantics-r1.md](docs/semantics-r1.md) · [semantics-lift.md](docs/semantics-lift.md) · [semantics-search.md](docs/semantics-search.md) · [lean.md](docs/lean.md) · [check.yml](.github/workflows/check.yml) · [compare.yml](.github/workflows/compare.yml) · [lean.yml](.github/workflows/lean.yml)

## ROMs & License

`ratnes` ships no ROM images and none belong in this repository. [`tools/fetch-test-roms.sh`](tools/fetch-test-roms.sh) fetches pinned test programs ([authors and terms](docs/test-roms.md#benchmark-credits)). To run a commercial game, dump a cartridge you own.

Code is licensed under the [MIT License](LICENSE). Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

---

*Note on formal verification: every function across all eleven machine crates (`5,972` functions, `0 #[partial]`, `0` axioms, `0 unsafe`) is proved total in CI — `Nes::cycle` never panics and `Nes::run_frame` always terminates — and tied to `469,612` lines of AnTT specifications and proofs covering the chips (all `256 / 256` 6502 opcodes and `609` cartridge mapper numbers), console, movie formats, exact BFS checker, lifted console reduction (`R1`), and certificate/contract-book checker (`R3`), alongside a standalone zero-Mathlib Lean 4 export of all `256 / 256` 6502 opcodes (`51,200 / 51,200` SingleStepTests cases passing). See [docs/properties.md](docs/properties.md) and [docs/lean.md](docs/lean.md) for the crate-by-crate breakdown, what is proved versus only tested, and what remains open.*

*The logo was drawn by an image model. Nintendo and NES are trademarks of Nintendo, which has nothing to do with this project.*
