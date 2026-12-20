# Comparing ratnes with MAME and other reference systems

> **Hardware rule:** another emulator is not hardware. Agreement with Mesen, MAME,
> or FCEUX pins nothing and removes no `UNPINNED` mark. A disagreement is a lead
> that points to a hardware test ROM or the hardware's documentation to settle.

## Status on this machine

> **Not run against a real MAME.** This adapter (`tools/compare/mame/`) has
> never been executed against a real MAME binary: Homebrew's MAME install hangs
> in its extraction step on this machine (tried three times and abandoned).
> For working second and third reference emulators on this machine, see
> [compare-libretro.md](compare-libretro.md).

- **Mesen 2.1.1** is installed and produced `ramtrace-1` traces for all 10
  selected public test ROMs (0.49–0.98 s per 120-frame run) and the full
  17,867-frame `smb-warps-happylee.pad` run.
- **MAME 0.289** cannot be installed via Homebrew on this machine (hangs during
  bottle extraction). `tools/compare/mame/` is kept as written against
  upstream `mamedev/mame` source and mock-tested, but has **never run against
  a real MAME**.
- **`smb-warps-happylee.fm2`**: fetched from `/games/smb-warps-happylee.fm2`
  (17,868 movie frames; MD5 `8e3630186e35d477231bf8fd50e54cdd` matches
  `Super Mario Bros. (World).zip`), converted to `.pad` (17,867 lines after
  dropping frame 0), and verified end-to-end in Mesen 2.1.1.

## The MAME adapter (`tools/compare/mame/`)

### How to run

```sh
python3 tools/compare/mame/trace.py ROM.nes [INPUT.pad] -o OUT_BASE \
    [--frames N] [--input-offset D] [--region ntsc|pal] \
    [--mame PATH] [--seconds-to-run S] [--work-dir DIR] [--verbose]
```

- Uses Python 3 standard library only (tested with Python 3.9.6).
- Locates MAME via `--mame`, `$RATNES_REF_MAME`, or `mame` on `PATH`.
- Unzips `.zip` ROMs into the scratch directory because MAME needs a `.nes` file.
- Runs MAME from a dedicated scratch directory (temporary by default, or
  `--work-dir`) so `cfg/`, `nvram/`, etc. do not pollute the working directory.
- Emits `<out>.ramtrace.gz` (N × 2048-byte records of `$0000-$07FF`) and
  `<out>.ramtrace.json` (`format: "ramtrace-1"`).
- `--input-offset D` applies pad line `k` to MAME frame `k + D` (so emulator
  frame `f` reads pad line `f - D`).

### Why a naive frame notifier wrote nothing (and no error)

Inspected directly in upstream `mamedev/mame` (`master`):

1. **`util::notifier_subscription` lifetime (primary cause):**
   `emu.add_machine_frame_notifier(cb)` (`src/frontend/mame/luaengine.cpp:994`)
   wraps `util::notifier::subscribe` via `make_notifier_adder`
   (`src/frontend/mame/luaengine.ipp:595-612`), returning a
   `util::notifier_subscription` userdata. Its destructor
   (`src/lib/util/notifier.h:56-61`) immediately sets `(*m_live)[m_index] = false`,
   unsubscribing the callback. A script that discards the return value (or drops
   its local reference before the next GC cycle) silently unsubscribes and
   produces **no file and no error**. `trace.lua` stores both `frame_sub` and
   `stop_sub` in `_G.ratnes_mame_tracer`.
2. **Error reporting:** callback errors are caught inside `make_notifier_adder`
   (`luaengine.ipp:605-609`) and logged via
   `osd_printf_error("[LUA ERROR] error in machine frame callback: %s\n", ...)`,
   which goes to stderr/error output; `-verbose` reveals verbose logs and
   `-console` opens the interactive Lua console. `trace.lua` also catches errors
   with `pcall`, calls `emu.print_error`, and writes a JSON status file
   (`RATNES_MAME_LOG`) so `trace.py` never treats a silent Lua failure as success.
3. **Autoboot delay:** `OPTION_AUTOBOOT_DELAY` defaults to `"0"`
   (`src/emu/emuopts.cpp`), and `trace.py` passes `-autoboot_delay 0` explicitly.

### Memory, input ports, power-on state, and sampling point

From upstream `mamedev/mame`:

- **Internal RAM:** mapped in `nes_state::nes_map`
  (`src/mame/nintendo/nes.cpp:387`) as
  `map(0x0000, 0x07ff).ram().mirror(0x1800).share("mainram")`.
  `trace.lua` reads `manager.machine.devices[":maincpu"].spaces["program"]:read_u8(a)`
  for `a = 0..2047`.
- **Controllers:** default slots `ctrl1` and `ctrl2` use `nes_joypad`
  (`src/mame/nintendo/nes.cpp:435-436`), defining `PORT_START("JOYPAD")`
  (`src/devices/bus/nes_ctrl/joypad.cpp:54-62`) at `:ctrl1:joypad:JOYPAD` and
  `:ctrl2:joypad:JOYPAD` with bit masks:
  `0x01`=A, `0x02`=B, `0x04`=Select, `0x08`=Start, `0x10`=Up, `0x20`=Down,
  `0x40`=Left, `0x80`=Right. `trace.lua` looks up fields by `field.mask` (rather
  than localized `%p` names) and calls `field:set_value(1)` / `field:set_value(0)`.
  Soft reset calls `manager.machine:soft_reset()`.
- **Power-on RAM:** `nes_state::machine_start` (`src/mame/nintendo/nes.cpp:147-151`)
  fills `$0000-$07FF` with alternating `0x00`, `0xFF` bytes (a deliberate
  compromise documented in a comment: *Minna no Taabou* fails with all `0x00`,
  Sachen's *Dancing Block* fails with all `0xFF`, *Terminator 2* skips its
  copyright screen with all `0x00`). Live verification of `power_on_ram_first16`
  is recorded automatically by `trace.lua` once MAME runs.
- **CPU/PPU alignment:** **not modeled.** `ppu2c0x` is a scanline-level device
  driven by `scanline_tick` / `hblank_timer`, with no master-clock divider phase
  parameter and no odd-frame skipped dot logic.
- **Sample point:** `emu.add_machine_frame_notifier` runs in
  `lua_engine::on_machine_frame` (`MACHINE_NOTIFY_FRAME`, once per MAME video
  frame). By comparison, Mesen 2's `emu.eventType.endFrame` fires inside
  `NesPpu::SendFrame()` at scanline 240, dot 0 (`Core/NES/NesPpu.cpp:1411-1416`).

## Known limitations of MAME's NES driver (from source)

All items below come directly from comments and code in upstream `mamedev/mame`:

| Component | Location | Known limitation / hack |
| --- | --- | --- |
| PPU general timing | `src/devices/video/ppu2c0x.cpp:13-25` | Explicit "Current known bugs": mid-scanline register updates are imprecise; mentions Micro Machines, Mach Rider, and Rad Racer road glitches. |
| PPU scanline/hblank model | `src/devices/video/ppu2c0x.cpp:232, 614` | Scanline-based rather than dot-based. `m_hblank_timer` uses `m_cpu->cycles_to_attotime(260) / 3` with comment `??? FIXME - hardcoding NTSC, need better calculation`. |
| PPU NMI delay | `src/devices/video/ppu2c0x.cpp:572-588` | Sets `PPU_STATUS_VBLANK` at the end of scanline 240 / start of 241, then schedules NMI 4 CPU cycles later (`m_nmi_timer->adjust(m_cpu->cycles_to_attotime(4))`). |
| PPU odd-frame dot skip | `src/devices/video/ppu2c0x.h`, `ppu2c0x.cpp` | No odd-frame 340-dot pre-render scanline skip appears in `ppu2c0x`. |
| PPU `$2004` writes during rendering | `src/devices/video/ppu2c0x.cpp:1261` | `TODO: however writes during rendering do perform a glitchy increment to the address`. |
| Controller open bus | `src/mame/nintendo/nes.cpp:273, 281, 296, 310` | `nes_in0_r` / `nes_in1_r` / `fc_in0_r` / `fc_in1_r` hardcode `uint8_t ret = 0x40;` instead of returning CPU open-bus bits 7–5. |
| APU frame sequencer | `src/devices/sound/nes_apu.cpp:87` | `m_samps_per_sync = m_frame_clocks / 4; // FIXME: tables are 4-step mode ONLY`. |
| APU DC decay | `src/devices/sound/nes_apu.cpp:227` | `TODO: sound channels should *ALL* have DC volume decay`. |
| APU triangle ultrasonic | `src/devices/sound/nes_apu.cpp:349-351` | `FIXME: This halts ultrasonic frequencies` (`if (freq < 2) return;`), noting Crash Man's stage in Mega Man 2. |
| APU DMC centerline | `src/devices/sound/nes_apu.cpp:450` | `TODO: centerline naughtiness`. |
| APU triangle write latency | `src/devices/sound/nes_apu.cpp:571-587` | `this is somewhat of a hack` — uses `write_latency = (m_samps_per_sync + 239) / 240` to delay linear counter countdown. |
| RP2A03 APU IRQ | `src/devices/cpu/m6502/rp2a03.cpp:73` | Comment: `games relying on the APU_IRQ don't seem to work anyway? (nes software list : timelord, mig29sf, firehawk)`. |
| MMC3 IRQ clocking | `src/devices/bus/nes/mmc3.cpp:206-223` | Clocks via `hblank_irq` (once per scanline) rather than PPU A12 rising edges. Line 218 comments out `\|\| !m_mmc3_alt_irq`, noting it breaks *Rampart* and *Joe & Mac US*. |

Because of these scanline-level approximations and alternating `00`/`FF` RAM fill,
MAME is most valuable as an independent lineage check for game logic, mapper
banking, and CPU/controller disagreement — not for dot-exact PPU races or
`dmc_dma_during_read4` tests.

## Validation: MAME vs Mesen

A temporary Mesen 2.1.1 tracer and shift-search comparator (`-3..+3`, matching
the shared definition) were placed in `~/.cache/ratnes/work/mame/`.

| # | ROM | Mapper | Mesen 2.1.1 (120f) | MAME 0.289 (120f) | Shift | First diff | Next 600f diffs |
| ---: | --- | ---: | --- | --- | ---: | --- | ---: |
| 1 | `instr_test-v5/rom_singles/01-basics.nes` | 0 | OK (0.79 s) | pending (`mame` installing) | — | — | — |
| 2 | `instr_timing/rom_singles/1-instr_timing.nes` | 0 | OK (0.69 s) | pending | — | — | — |
| 3 | `cpu_dummy_writes/cpu_dummy_writes_oam.nes` | 0 | OK (0.98 s) | pending | — | — | — |
| 4 | `cpu_interrupts_v2/rom_singles/1-cli_latency.nes` | 0 | OK (0.80 s) | pending | — | — | — |
| 5 | `ppu_vbl_nmi/rom_singles/01-vbl_basics.nes` | 0 | OK (0.79 s) | pending | — | — | — |
| 6 | `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes` | 0 | OK (0.73 s) | pending | — | — | — |
| 7 | `ppu_open_bus/ppu_open_bus.nes` | 0 | OK (0.76 s) | pending | — | — | — |
| 8 | `ppu_read_buffer/test_ppu_read_buffer.nes` | 3 | OK (0.49 s) | pending | — | — | — |
| 9 | `apu_test/rom_singles/1-len_ctr.nes` | 0 | OK (0.81 s) | pending | — | — | — |
| 10 | `mmc3_test_2/rom_singles/1-clocking.nes` | 4 | OK (0.88 s) | pending | — | — | — |

All 10 Mesen traces started with RAM `$0000-$0007` = `00 00 00 00 00 00 00 00`
at frame 0 (default Mesen power-on RAM fill). Note that MAME's alternating
`00 FF` fill may cause differences on ROMs that read uninitialized RAM.

**Super Mario Bros. (`smb-warps-happylee.fm2`):** fetched and converted to
`~/.cache/ratnes/work/mame/smb-warps-happylee.pad` (17,867 lines after dropping
frame 0, `|1|........|........||`). Its `romChecksum` MD5
(`8e3630186e35d477231bf8fd50e54cdd`) matches `Super Mario Bros. (World).zip`
(`sha1` of file `33d23c2f2cfa4c9efec87f7bc1321ce3ce6c89bd`, mapper 0, 32 KiB
PRG / 8 KiB CHR).

- **Mesen 2.1.1 (`--input-offset 0`, 34.50 s):** reaches the end condition of
  [docs/optimality.md](optimality.md) at frame **17865** (2 ending
  frames captured: 17865 and 17866). Recorded transitions
  `(frame, mode, world, level)`:
  `(0, 0, 1, 1) -> (40, 1, 1, 1) -> (1942, 1, 1, 2) -> (3764, 1, 4, 1) -> (6040, 1, 4, 2) -> (7721, 1, 8, 1) -> (10811, 1, 8, 2) -> (12954, 1, 8, 3) -> (15055, 1, 8, 4) -> (17865, 2, 8, 4)`.
  Saved as `~/.cache/ratnes/work/mame/traces/mesen_smb_off0.ramtrace.gz` and
  `.ramtrace.json`.
  (Side note on Mesen 2's Lua API: calling `emu.setInput(empty, 1, 0)` on port 1
  interfered with port 0 input delivery in `--testrunner` mode, so the temporary
  Mesen tracer sets port 0 only via `emu.setInput(e, 0, 0)`.)
- **MAME 0.289:** pending `mame` installation. Once available, sweep
  `--input-offset` over `-2..+2` and record the offset reaching the end condition
  of [docs/optimality.md](optimality.md).

## Survey of other reference systems

| System | arm64 Mac? | Headless / no display? | Scriptable RAM/frame or cycle/bus? | Install / run notes | Best use for ratnes |
| --- | --- | --- | --- | --- | --- |
| **Mesen 2.1.1** | Yes (native Apple Silicon) | Yes (`--testrunner`) | Yes: Lua per-frame RAM, CPU/PPU/APU events, memory callbacks | Already installed | Primary cycle-accurate behavioural reference & fast corpus runner |
| **MAME 0.289** | Yes (Homebrew bottle) | Yes (`-video none -sound none`) | Yes: Lua `add_machine_frame_notifier`, `spaces["program"]:read_u8`, `ioport` | `brew install mame`; run via `tools/compare/mame/trace.py` | Independent lineage tie-breaker for game logic, mappers, CPU/pad |
| **FCEUX 2.8.1** | Yes (Homebrew bottle, Qt6) | **No native `--no-gui`**; Qt `QT_QPA_PLATFORM=offscreen` or `minimal` untested on macOS | Yes: Lua (`--loadlua`), FM2 playback (`--playmov`), memory/register hooks, `memory.registerread/write/exec` | `brew install fceux` (deps: `ffmpeg`, `libarchive`, `minizip`, `qtbase`, `sdl2-compat`, `x264`, `x265`) | Canonical reference for published FM2 TAS movies (`ppudead = 2` quirks) |
| **Nestopia UE 1.53.2** | Yes (Homebrew bottle, FLTK; **deprecated upstream**) | No headless CLI mode | No Lua scripting | `brew install nestopia-ue` (deprecated; disabled 2027-09-15; core moved to `jgemu/nestopia` + `jgemu/qtea`) | Manual/GUI sanity checks only; poor fit for automated tracing |
| **puNES** | No Homebrew formula; Qt build targets Linux/BSD/Windows | No dedicated headless CLI runner | No Lua scripting | Build from source (`punesemu/puNES`) with Qt/CMake; macOS unsupported upstream | High-accuracy visual/manual spot checks only |
| **ares** | Yes (nightly macOS builds; note Homebrew `ares` is a *different* tool, `bee-san/Ares`) | No headless mode | No Lua scripting | Download nightly from `ares-emulator/ares` releases or build from source | High-accuracy multi-system core; requires C++ harness changes to dump RAM |
| **BizHawk** | No native modern macOS / arm64 build | Windows / Linux Mono only (x86_64 VM needed on arm64 Mac) | Yes: Lua & C#.NET (`EmuHawkMono.sh`) | Not viable natively on arm64 Mac per `TASEmulators/BizHawk` README | Useful only on Linux/Windows hosts (e.g., running NesHawk/QuickNES) |
| **MetalNES** (`iaddis/metalnes`) | Built for macOS (CMake/Xcode; last pushed 2022-04-14, MIT) | App has ImGui GUI, but core (`wire_module`, `handler_nes_system`) is plain C++ and can be driven headlessly | Yes (in C++): exposes `u1.ram`, `u4.ram`, every CPU/PPU register/pin, `handler_log` wire traces, Blargg `$6000` check | Build CMake target with small C++ driver calling `system_state::Create` / `step` | **Hardware evidence** for short NROM traces (CPU+PPU+glue logic together) |
| **Visual 2C02 / 2A03** (Quietust) | Browser JS (platform-independent) | Interactive web UI (not designed for CLI; limited uplink) | Node/pin tracing & register read/write sequences (`W 1 1e`) in UI; no full-console RAM/frame dump | Web UI at `qmtpro.com/~nes/chipimages/` (avoid hammering uplink); wiki doc `nesdev.org/wiki/Visual_2C02` | **Hardware evidence** for isolated PPU or APU dot-level edge cases |
| **Visual 6502 / `perfect6502`** | Yes (C library builds anywhere) | Yes (pure headless C) | Yes (in C): half-cycle exact bus, pins, and internal node state | Clone `mist64/perfect6502`, `make` | **Hardware evidence** for 6502 core micro-architecture (no 2A03 APU/DMA, no PPU) |
| **BreakNES** (`emu-russia/breaknes`, from `ogamespec/breaks`) | C++ WIP (gate-level from transistor schematics) | WIP | Gate-level schematics/HDL (`ogamespec/breaks`) + books | Repo last pushed 2026-10-15 | Complementary die-derived schematic reference for 6502/2A03/2C02 |

### FCEUX details (from `TASEmulators/fceux` source & Homebrew formula)

- **Homebrew formula (`Formula/f/fceux.rb`):** `fceux 2.8.1` has arm64 macOS
  bottles (`arm64_golden_gate`, `arm64_tahoe`, `arm64_sequoia`) and builds with
  `-DQT6=ON`. Dependencies: `ffmpeg`, `libarchive`, `minizip`, `qtbase`,
  `sdl2-compat`, `x264`, `x265`. It installs `src/fceux.app/Contents/MacOS/fceux`
  to `bin/fceux` and bundles `luaScripts`, `palettes`, and `tools` in `pkgshare`.
- **CLI flags (`src/drivers/Qt/fceuWrapper.cpp:827-887, 933-937`):**
  - `--no-gui` is explicitly rejected:
    `printf("Error: Qt/SDL version does not support --no-gui option.\n"); exit(1);`
  - `src/drivers/Qt/main.cpp:631` unconditionally instantiates `QApplication`
    and calls `consoleWindow->show()`.
  - Supported automation flags: `--playmov f`, `--loadlua f`, `--no-config 1`,
    `--sound 0`, `--volume 0`, `--newppu {0|1}`, `--pal {0|1}`, `--pauseframe x`.
    The ROM path must be the final argument.
- **How to run without a visible display (once installed):**
  Homebrew's own formula test uses `QT_QPA_PLATFORM=minimal` on headless Linux.
  On macOS, try `QT_QPA_PLATFORM=offscreen` (or `minimal`) with:
  ```sh
  brew install fceux
  QT_QPA_PLATFORM=offscreen fceux \
      --no-config 1 --sound 0 --volume 0 \
      --playmov movie.fm2 --loadlua script.lua game.nes
  ```
  Note: this combination has **not** been executed in this session because
  `fceux` is not installed; Qt/SDL video initialization on macOS under
  `offscreen`/`minimal` must be verified when installed.
- **Recent addition worth watching:** upstream `master` also has an optional
  compile-time `__FCEU_TEST_SERVER_ENABLE__` mode (`--test-server-port`,
  `fceuWrapperTestFrameAdvance` in `src/drivers/Qt/main.cpp` and
  `fceuWrapper.cpp:735-761`) for headless step-by-step control over a socket.

### Transistor-level simulators (deep dive)

These are the only references that constitute **evidence about hardware** rather
than another behavioral reimplementation.

#### MetalNES (`https://github.com/iaddis/metalnes`)

- **What it simulates:** a full NTSC NES-001 board at the switch (transistor)
  level, defined in `data/system-def/nes-001.js`:
  - `2a03` CPU/APU/DMA: **10,958** lines in `2a03/transdefs.txt`, **27,710**
    lines in `2a03/segdefs.txt`.
  - `2c02` PPU: **16,757** lines in `2c02/transdefs.txt`, **35,614** lines in
    `2c02/segdefs.txt`.
  - Glue & support chips: `SRAM2K` (`u1` CPU RAM, `u4` CIRAM), `74LS373` (`u2`),
    `74LS139` (`u3`), `74LS368` (`u7`, `u8`), `74HC04` (`u9`), `nes-cic1` (`u10`),
    two `nes-pad` ports (`4021` shift register), and `nes-cart72` / `cart-mmu0`
    (**NROM / mapper 0 only** — README states "No MMU support").
  - Includes voltage-ladder models for composite video (`ppu.vid_`) and audio.
  - Repository license: MIT; last push `2022-04-14` (`1957` stars).
- **Speed:** `handler_clock.h` toggles the master clock `clk` once per
  `wire_module::step(1)`, so one CPU cycle = 12 master clocks = 24 half-cycles
  (~714,732 half-cycles per NTSC frame). On modern desktop CPUs, MetalNES is
  widely reported in community benchmarks at tens of master half-cycles per
  second (not frames per second — wait time is **hours per frame** on a single
  core, though `handler_nes_system.h:480` labels this readout `cycles/sec`).
  *Note: not benchmarked locally in this session.* That makes it suitable only
  for short reset sequences, single-instruction / DMA / PPU-dot probes, and
  focused test snippets — not full games or 120-frame test suites.
- **What can be extracted:** `source/metalnes/handler_nes_system.h` directly
  binds and exposes:
  - Memories: `u1.ram` (2 KiB CPU RAM), `u4.ram` (2 KiB CIRAM), `cart.prg.rom`,
    `cart.chr.rom`, `cart.chrram.ram`, `cart.eram.ram` (already includes a
    Blargg `$6000` `DE B0 61` completion detector!).
  - CPU state & pins: `cpu.a/x/y/p/s/ir/pcl/pch/ab/db/rw/sync/nmi/irq/clk0`.
  - PPU state & pins: `ppu.hpos/vpos/vbl_flag/spr_overflow/spr0_hit/ab/db/io_ab/io_db/in_vblank/int/vid_`.
  - Inputs: `port0.buttons[7:0]`, `port1.buttons[7:0]`.
  - Arbitrary wire logging via `handler_log` (`source/metalnes/handler_log.h`).
- **What it would take:** write a small standalone C++ harness linking
  `COMMON_SOURCE` from `CMakeLists.txt` (skipping ImGui/CoreAudio GUI loop),
  calling `nesrom::LoadFromFile`, `system_state::Create`, and stepping
  `_wires->step(...)` while dumping `u1.ram` or per-CPU-cycle `(ab, db, rw, sync)`
  and PPU `(hpos, vpos, int)` tuples to stdout/file. For ratnes, the highest-value
  experiments would be isolated few-hundred-cycle reproductions of the open
  hardware discrepancies (e.g., `double_2007_read`, `$2002` flag read timing
  relative to M2, `$2001` write delay vs CPU/PPU alignment, and implicit DMC abort).

#### Visual 2C02, Visual 2A03, and Visual 6502 / `perfect6502`

- **Visual 2C02** (Quietust, documented at `https://www.nesdev.org/wiki/Visual_2C02`):
  simulates the isolated NTSC 2C02 PPU (no attached CPU or cart; pattern/nametable
  RAM is 1 KiB mirrored). Supports four reset presets (power-on, pre-render
  even/odd, post-render odd), scripted register access sequences (`W 1 1e`),
  direct inspection of palette/primary/secondary OAM, and arbitrary node tracing.
  Ideal for verifying single-dot PPU timing questions (`$2001` delay, `$2002`
  flag clear/set, `$2007` double read) with minimal setup.
- **Visual 2A03** (Quietust): same core for the isolated NTSC 2A03 CPU+APU+DMA.
- **`perfect6502`** (`https://github.com/mist64/perfect6502`, Michael Steil,
  last pushed `2026-04-06`): headless C extraction of the NMOS 6502 netlist from
  Visual 6502. Per its README, it is half-cycle exact and achieves roughly
  **1/30th of a 1 MHz 6502** on a high-end 2025 CPU — orders of magnitude faster
  than full-NES MetalNES, making it practical for exhausting 6502-only opcode/bus
  cycle questions (but it does not include Ricoh's BCD disable, APU, DMA, or PPU).
- **Breaks / BreakNES** (`https://github.com/ogamespec/breaks`,
  `https://github.com/emu-russia/breaknes`, WIP, last pushed `2026-10-15`):
  die-derived schematics, PDF books (6502 revB5, APU revA6, PPU revB8), and
  "die-perfect" HDL converted to a logic-gate-level emulator — faster in concept
  than switch-level simulation and a useful cross-check on Visual 2C02/2A03
  node interpretations.

## Summary of remaining work

This adapter has never run against a real MAME and is currently parked because
Homebrew's MAME install hangs on extraction on this machine. On a host where
MAME is already installed:

1. Run `tools/compare/mame/trace.py` on the 10 public test ROMs and compare
   against `~/.cache/ratnes/work/mame/traces/mesen/` using
   `~/.cache/ratnes/work/mame/compare_traces.py`.
2. Record MAME's actual observed `power_on_ram_first16`, confirm port tag lookup
   and `read_u8` timing, and update the results table above.
3. Run `tools/compare/mame/trace.py` on `~/.cache/ratnes/work/mame/roms/smb.nes`
   with `~/.cache/ratnes/work/mame/smb-warps-happylee.pad` across
   `--input-offset` values `-2..+2`, confirm which offset reaches the end condition
   of [docs/optimality.md](optimality.md), compare against `mesen_smb_off0.ramtrace.gz`, and record
   that default in `trace.py` and this document.
