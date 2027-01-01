# Design

ratnes is two things at once: an emulator you can run, and a definition of what the console does
that tools and proofs can reason about. Every decision below follows from wanting the second
without giving up the first.

Read [properties.md](properties.md) for what is and isn't claimed. This file says how the machine
is modelled and where each part lives.

## The machine is a transition system

```
power_on : Rom × PowerOn → Nes
cycle    : Nes × Input → Nes × Output
```

- **`Nes` is plain data.** Registers, latches, counters, RAM and the cartridge's memory, in structs,
  fixed arrays and byte vectors. No pointers between parts, no callbacks, no host handles, no
  clocks other than its own counters. A savestate is this value, written out. Two machines are
  equal when these values are equal.
- **`cycle` is a function.** It does no IO and reads nothing but its arguments. The same ROM,
  power-on parameters and inputs always give the same states and outputs, bit for bit. Movies,
  replay verification, state hashing, rewind and speedrun timing all rest on this and on nothing
  else.
- **`Input` is what the outside world does during one cycle**: the buttons held on each controller
  and the reset line. A movie is a sequence of inputs. Frame-based formats hold the buttons
  constant across a frame, which is a special case.
- **`Output` is what leaves the machine**: one palette index and emphasis bits for each visible dot,
  and the five DAC input levels of the sound channels on each CPU cycle. Output is never read back,
  so it is not part of the state. Turning it into RGB or PCM (palettes, NTSC decoding, filters,
  resampling) is presentation and lives in the host program, outside the semantics.

### One step is one CPU cycle

The 6502 performs exactly one bus access, a read or a write, on every cycle, including the "dummy"
accesses that a simpler emulator skips. Those accesses are visible: they clear flags in the PPU and
APU, clock mapper counters and are repeated when DMA halts the CPU. So the unit of the semantics is
the CPU cycle, and the CPU is an explicit state machine that is stepped one cycle at a time. It is
not an interpreter that runs a whole instruction and calls back into the bus.

Within one cycle the other chips advance on the master clock, in a fixed order:

1. Decide who drives the bus: the CPU, or the DMA unit if it has halted the CPU.
2. Advance the master clock to the point where the access takes effect, running each PPU dot that
   falls due.
3. Perform the access. Reads see the PPU and APU as they are at that moment. A write to the
   cartridge waits until step 4, since a board takes it when M2 falls.
4. Advance the master clock to the point where the CPU samples its NMI and IRQ inputs, which is
   late in the cycle but before its end, and note the levels that the PPU and the cartridge drive.
5. Advance the master clock to the end of the cycle, running the remaining PPU dots.
6. Clock the APU and the cartridge (M2).
7. Step the CPU with the byte that was on the data bus, the levels from step 4, and RDY.

The master clock divides differently by region (NTSC 12:4, PAL 16:5, Dendy 15:5 for CPU:PPU), so
PAL's 3.2 dots per cycle is ordinary integer arithmetic on the master count. The offsets in steps 2
and 4, and the CPU/PPU alignment at power-on, are named constants in `crates/nes/src/clock.rt`, each
with the test that pins it.

Coarser steps are derived, never primitive: an instruction step is `cycle` until the next opcode
fetch, and `run_frame` is `cycle` until the next frame begins. A frame, for movies, timing and
search, runs from one start of vertical blank to the next, and frame 0 from power-on to the first:
that boundary is where a game's NMI handler is about to read the controllers.

Inside the machine, time is relative. Nothing that decides behaviour reads a count of how long the
machine has run: what is due later is kept as a distance. The counts that exist (master clocks,
cycles, frames) sit together in `Nes::counters` for the host to read, and are not part of a
state's identity.

### Nothing is random; everything unknown is a parameter

Real consoles differ from each other and from one power-on to the next. Each such difference is a
field of `PowerOn`, with a documented default, never a hidden constant and never host randomness:

- the contents of RAM at power-on,
- the alignment of the CPU and PPU clock dividers,
- the "magic" constants of the unstable opcodes,
- anything else that hardware leaves to analog effects, as we meet it.

A claim about a game then says plainly what it quantifies over: "for every power-on RAM state", or
"for the default one". [nondeterminism.md](nondeterminism.md) lists the parameters.

### Open bus is state

Reading an address that nothing drives returns the last value left on the data bus. The CPU data
bus latch and the PPU's register latch are fields of the state and are updated on every access.

## Crates

Each crate is small enough to check quickly (about a thousand lines), has no IO, and depends only on
the ones listed.

| Crate | What it models | Depends on |
|---|---|---|
| `crates/cart` | ROM image formats (iNES, NES 2.0) and the cartridge boards (mappers): PRG/CHR banking, cartridge RAM, mirroring, IRQ counters | |
| `crates/cpu` | The 6502 core of the 2A03, one bus cycle at a time, all 256 opcodes | |
| `crates/ppu` | The 2C02 picture unit and its relatives, one dot at a time | `cart` |
| `crates/apu` | The 2A03's sound channels, frame counter and DMC | |
| `crates/nes` | The console: clocks, bus decoding, open bus, RAM, DMA, controller ports, and `cycle` | all of the above |
| `crates/quick` | `run_frame` once more, by whole blocks of instructions, with the picture and sound chips catching up later: proved to be the one of `crates/nes` | `cart`, `cpu`, `ppu`, `apu`, `nes` |
| `crates/hash` | SHA-256 and MD5, which name files, and MurmurHash3, which names states in a table | |
| `crates/movie` | Input movies (`.rnm` and FM2) and exact rational time arithmetic | |
| `crates/search` | What a search needs beyond the machine: full-key state deduplication (`SeenTable`), search trees, beam heaps | `hash` |
| `crates/exact` | Verified single-frame exhaustive BFS solver, edge-replaying certificate checker, prefix replay, and per-cycle input reduction | `cart`, `cpu`, `ppu`, `apu`, `nes`, `hash`, `search` |
| `crates/lift` | The lifted machine **L**, proved abstract interpreter, Theorem `R1` console reduction, RLFT v1/v2/v3 certificate checker (`R3`), and `--joint` contract-book verifier | `cart`, `cpu`, `ppu`, `apu`, `nes`, `movie` |
| `src/` | The `ratnes` program: files, the command line, traces, pictures, sound, movies, search, `pipe`, `serve` | `cart`, `nes`, `quick`, `hash`, `movie`, `search`, `exact` |

Standalone verification harnesses and tools live under `tools/` (including `tools/liftcheck`,
which drives `crates/lift`, and the untrusted C exploration/measurement tools under `tools/lift/`).

Chips talk through values, the way the hardware talks through pins:

- **CPU.** `cpu.pins()` is the access it wants this cycle (address, data, read or write).
  `cpu.clock(data, lines)` completes the cycle with the byte on the bus and the levels of IRQ, NMI,
  RDY and RESET. The CPU never sees memory.
- **PPU.** `ppu.tick(cart, video)` runs one dot. `ppu.read(reg, cart)` and `ppu.write(reg, data,
  cart)` are the CPU's eight registers. `ppu.nmi()` is the level of its NMI output.
- **APU.** `apu.clock()` runs one CPU cycle. `apu.read_status()` and `apu.write(addr, data)` are its
  registers. `apu.irq()` is its interrupt output, `apu.dmc_request()` asks the console for a sample
  byte, and `apu.levels()` is what the DACs see.
- **Cartridge.** `cart.cpu_read`, `cart.cpu_write`, `cart.ppu_read`, `cart.ppu_write`, plus
  `cart.cpu_clock()` once per CPU cycle and `cart.irq()`. A board is a variant of one enum, never a
  trait object.

## What search needs

The long-term use of this project is to search for optimal runs of games and to prove claims about
them, not only to replay runs that people found. That is a search over input sequences, and it is
why the rules above are strict:

- **Fork.** A state is copied millions of times. The ROM never changes, so it must be shared and
  not copied with the state, and the mutable part should stay small and flat. Today `Nes` is a
  plain value and `clone` copies the ROM with it; a search instead keeps states as saved bytes
  (13 KiB for a game without cartridge RAM) and restores them into one machine.
- **Identity.** Two states that are equal must hash equal, so that a search can merge them. Output
  buffers, counters that only the host reads, and anything else that does not feed back into
  `cycle` must stay out of the state or be excluded from its identity. `Nes::key` is that
  identity: two machines with the same ROM and equal keys behave identically from then on
  ([savestate format](savestate-format.md)).
- **Speed without output.** Search runs with no picture and no sound. Producing them must cost
  nothing when nobody asks.
- **One semantics.** Search steps the same `cycle` that the hardware tests pin. A faster path is
  only allowed as a function proved equal to it, as `quick::run_frame` is.

## Where game knowledge lives

Keep the console independent of the game. Adding a new objective, naming a RAM byte or
discovering a shortcut must leave `Nes::cycle`, savestates and machine identity unchanged.
Read observations from state without issuing bus transactions. Keep any history needed to
score a run alongside the machine in the analysis, and account for it when merging paths.

Put game addresses, route assumptions, timing rules and candidate invariants in the game's
analysis. Give shared tools explicit inputs for the properties they check. A restriction such
as NROM, a particular interrupt pattern or a fixed set of moves belongs to the method or
query that needs it. Report that restriction with the result. See [Game analysis](game-analysis.md)
for the proposed organization and a second-game test using Zelda.

## Why Rattle, and how the proofs attach

Rattle code is checked against contracts written in AnTT. Verification is structured in three
layers:

1. **The Rust dialect, memory-safe and tested.** Every file starts with `#![dialect(Rust)]`, so a
   bad index or an overflow aborts instead of corrupting memory, and the checked build proves the
   program memory safe. Hardware behaviour is pinned by test ROMs and per-cycle CPU traces
   ([properties.md](properties.md)).
2. **Totality.** Every function across all eleven machine crates is proved `#![total]` (`0 #[partial]`,
   `0` axioms): `cycle` never panics and always returns for every state, cartridge, and input, and
   `run_frame` always terminates.
3. **Functional specifications and game reductions.** Each crate's `specs/` folder writes its
   transition function in AnTT, with the implementation proved equal to it (`ensures sem`).
   System-level properties — NROM immutability, APU observability, verified exact search
   (`crates/exact`), and the lifted console reduction, certificate checker, and contract-book
   verifier (`crates/lift`) — are proved directly against those specifications, with all 256
   6502 opcodes also mechanically exported to standalone Lean 4 ([lean.md](lean.md)).

The code is shaped for this from the start: small functions, plain `match` arms, `for` loops,
explicit `wrapping_*` arithmetic, enums instead of `dyn`, and no closures that capture `&mut`.

## The host program

`ratnes` runs headless. It reads a ROM and an optional movie, steps the machine, and writes what was
asked for: a CPU trace, frame hashes, pictures, sound, a savestate, timing. An interactive front end
is a separate process that feeds inputs and shows frames over a pipe, since the verified program
cannot link a windowing library.

Time is always counted, never measured: a run's length is its master clock count divided by the
crystal frequency, exactly.
