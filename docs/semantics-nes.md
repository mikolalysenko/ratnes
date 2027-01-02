# Console semantics (`crates/nes`)

This document records the formal specifications and theorems for `crates/nes`, what is proved
directly on the Rattle implementation versus in `specs/`/`proofs/`, and what remains before
`Nes::cycle` has a complete end-to-end AnTT specification.

See [design.md](design.md) for the machine model and [proving.md](proving.md) for proof
conventions.

## Modeled console revision

With default settings (`region = ntsc`, `PowerOn::default()`), `crates/nes` models a
**front-loading NES-001** with a **post-mid-1990 RP2A03G** CPU (same DMC implicit-stop behaviour
as RP2A03H), an **RP2C02G** PPU, two standard 4021 controllers on `$4016`/`$4017`, and an empty
expansion port. See [nondeterminism.md](nondeterminism.md#modeled-console-revision) for the exact
evidence in the code, how `PowerOn` parameters select across revisions/power-up states, and which
chip-level options (`Ppu::power_on_vblank` / `power_on_sprite_overflow`,
`Ppu::oam_prerender_copy`, `Ppu::slow_rise`, `SpriteState::addr_copies`, `Apu::swapped_duty`) are not yet wired into `nes::PowerOn`.

**Reset.** The CPU resets on the first cycle with the line low (`reset_edge`), and with it the APU,
the DMA unit, and the cartridge if it notices (`cart_reset`). Whether the PPU does is
`Ppu::reset_wired`; if so the beam goes back to the top of the picture, at the dot `Ppu::restart_dot`
(`Nes::set_reset_dot_offset`), so `progress` bounds the
dots to vertical blank by `bounded` alone on that cycle.

`cycle` knows the button only as something that is pressed: it goes on with the reset sequence whether the line is
still low or not. The time for which it stays low is `Nes::hold_reset` (`specs.hold_reset_spec`), one CPU cycle a
call, right after the `cycle` in which the line fell. The CPU, the APU, the DMA unit and the cartridge's side of M2
stand still, since low `/RST` holds the CPU and turns its pins off
([`CPU_pinout`](https://www.nesdev.org/wiki/CPU_pinout)). The PPU stands still too where the reset is wired to it,
and otherwise goes on with the picture
([`PPU_pinout`](https://www.nesdev.org/wiki/PPU_pinout): "the screen does not clear as you hold down the reset
button"). On a front loader the time therefore changes nothing but the count of cycles; on a Famicom it decides where
in the picture the game starts again. The console needs two cycles more from the release to the first instruction than
the seven of the sequence. They are in the PPU's lead at power-on and on a front loader (`clock::RELEASE_LEAD`), and
on a Famicom they are part of the time given. `UNPINNED`: that the halves of the APU's cycle and the clocks' position
are the same after it.

Hardware sources for console variants:
[`CPU_pinout`](https://www.nesdev.org/wiki/CPU_pinout),
[`Controller_reading`](https://www.nesdev.org/wiki/Controller_reading),
[`DMA#Register_conflicts`](https://www.nesdev.org/wiki/DMA#Register_conflicts),
[`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state).

## Files

- [`crates/nes/specs/Clock.antt`](../crates/nes/specs/Clock.antt): `cpu_div`, `ppu_div`,
  `timing_spec`, `clock_power_on`, `dots_in_cycle`, `next_wait`, `dot_offsets_from`,
  `dot_offsets`, `cycle_clock_run`, and re-exports of `dots_to_vblank` / `frame_dots`.
- [`crates/nes/specs/Ports.antt`](../crates/nes/specs/Ports.antt): `ports_power_on`,
  `ports_write`, `ports_tick`, `ports_read_port`, `ports_finish_bus`.
- [`crates/nes/specs/Dma.antt`](../crates/nes/specs/Dma.antt): complete transition specs for
  all 18 `Dma` methods plus `run_dma_cycles` and `page_bytes`.
- [`crates/nes/specs/MemoryMap.antt`](../crates/nes/specs/MemoryMap.antt): the 2A03 CPU bus
  decoder (`BusTarget`, `decode_external`, `decode_cpu_read`, `decode_cpu_write`), concrete
  helpers for RAM, open bus, cartridge, APU (`$4000-$4013`, `$4015`, `$4017`), controller ports
  (`$4016`/`$4017`), and OAM DMA (`$4014`), `ppu_early_write_dot`, `cpu_read_spec` /
  `cpu_write_spec` parameterized only over `PpuBusHooks` (whose `ppu_write` receives pre-write
  `nes.bus` and `ppu_early_write_dot nes.region nes.clock`), the counter-free cycle factoring
  (`CoreState`, `core_of`, `with_counters`, `same_except_counters`, `cycle_spec`), and the RAM
  frame predicates (`ram_write_frame`, `ram_bus_frame`, `ram_cycle_frame`).
- [`crates/nes/specs/CpuView.antt`](../crates/nes/specs/CpuView.antt): what `Nes::cycle`
  passes to `Cpu::clock` (`nrom_prg_byte`, `cpu_read_data_claim`, `bus_access_data_claim`,
  `cpu_data_view`, `is_ppu_status_read_spec`, `cpu_rdy_view`, `ppu_nmi_view`, `cpu_irq_view`,
  `cpu_lines_view`), and `runs_on`, whether the CPU runs on in a cycle whatever DMA asks for.
- [`crates/nes/specs/RunsOn.antt`](../crates/nes/specs/RunsOn.antt): what `runs_on` comes to where the
  region or the kind of the cycle is known; see [Which cycles DMA can halt](#which-cycles-dma-can-halt).
- [`crates/nes/specs/NesCycle.antt`](../crates/nes/specs/NesCycle.antt): concrete
  `CycleHooks` instance (`ppu_bus_hooks`, `run_ppu_loop_spec`, `run_ppu_spec`,
  `refresh_status_sprites_spec`, `takes_again`, `take_pins`, `settle_read`, `read_external_spec`,
  `read_cpu_spec`, `read_dma_bus_spec`,
  `write_spec`, `perform_bus_access_spec`, `update_dmc_after_apu_spec`, `nes_cycle_body`,
  `nes_step_core_spec`, `nes_cycle_hooks`, `CpuPinsOf`, `CpuClockOf`,
  `perform_bus_access_pins_exact`, `nes_cycle_post`, parameterized only over
  `CpuHooks`), plus `RunFramePrefix`, `RunFrameExec`, `iter_cycle`, `nes_run_frame_post`,
  `zero_ram`, and `is_ram_fill_zero`.
- [`crates/nes/specs/Lines.antt`](../crates/nes/specs/Lines.antt): the same cycle with levels on the
  controller ports' lines from outside (`Nes::cycle_lines` with a `Wires`): one word for each port, whose bit 0 says that no
  standard controller is plugged in and whose bits 1 to 4 are D1 to D4. Bit 8 says that D5 to D7 are driven too (`drive_lines`,
  `perform_bus_access_lines_spec`, `nes_cycle_lines_body`, `nes_cycle_lines_post`). A `Wires` also says
  whether the PPU is a 2C05, with two registers exchanged and an identifier in PPUSTATUS (`wired_register`,
  `refresh_status`; a write comes at the instant of the register that it lands in, `register_of`), and whether something outside holds /IRQ low (`pulled`), and
  whether M2 gates the pads' clock, as on the first Famicoms (`gated`, `ports_end`). `Nes::cycle` is the case
  where all of it is zero, and `nes_cycle_lines_post_zero` proves that its contract then is `nes_cycle_post`.
- [`crates/nes/specs/Vaus.antt`](../crates/nes/specs/Vaus.antt): the Arkanoid controller
  (`crates/nes/src/vaus.rt`), a device beside the console that makes such lines from its knob, its button and
  the console's OUT0 and read strobes.
- [`crates/nes/specs/Zapper.antt`](../crates/nes/specs/Zapper.antt): the light gun (`crates/nes/src/zapper.rt`), a
  device of the same kind: a charge that light fills and time drains, with two thresholds, and the trigger's line. How much
  light comes in is the host's to say (`src/zapper.rt`), and nothing is proved about that.
- [`crates/nes/specs/Devices.antt`](../crates/nes/specs/Devices.antt) describes the OUT0–OUT2
  latches and the parallel and serial [controller protocols](controllers.md). It includes the
  Family BASIC keyboard counter, column selection and output levels. The host (`src/keyboard.rt`)
  supplies the key presses and adds the keyboard's lines to those of `$4017`
  ([Family_BASIC_Keyboard](https://www.nesdev.org/wiki/Family_BASIC_Keyboard)). A cartridge that was sold with one has it
  plugged in by itself: *Family BASIC* and *Playbox BASIC* wait for ever without it, because a missing keyboard looks like one
  with every key held down. `ratnes run --keyboard` holds keys: `none`, or `[FRAME=]KEY[+KEY...][,...]` with the names of the
  matrix, where `YEN`, `COMMA`, `HOME`, `CTR`, `GRPH`, `KANA`, `LSHIFT`, `RSHIFT` and the arrows are words and the others are
  what is printed on the key. The time that the matrix takes to settle is not modelled, a saved state does not hold the
  keyboard's row, and the data recorder is missing. [`tests/test_keyboard.py`](../tests/test_keyboard.py) checks the matrix.
- [`crates/nes/specs/FourPads.antt`](../crates/nes/specs/FourPads.antt): the adapters for four controllers
  (`crates/nes/src/fourpads.rt`), two shift registers that follow OUT0 and the read strobes.
- [`crates/nes/specs/Vs.antt`](../crates/nes/specs/Vs.antt): the panel of the Vs. System
  (`crates/nes/src/vs.rt`), a device of the same kind: coin slots, switches and a watchdog. `vs_cycle_post` is a cycle of that
  console, whose PPU may be a 2C05 ([docs/vs-system.md](vs-system.md)).
- [`crates/nes/specs/Vt.antt`](../crates/nes/specs/Vt.antt): the consoles on one chip (`crates/nes/src/vt.rt`), whose bank registers at
  `$2010-$201F` belong to the board: `vt_cycle_post` is a cycle with `ONE_BUS` on the wires, or a NES's for any other board.
- [`crates/nes/specs/Theorems.antt`](../crates/nes/specs/Theorems.antt): statements of all
  console theorems (including beam-valid `PpuBeamValid`, `PpuTickStepValid`,
  `NtscPreRenderStepValid`, `iter_ppu_cv`, `PpuTickKeepsBoardSpec`, and
  `ConsolePreservesNromBoardDirect`).
- [`crates/nes/specs/Facts.antt`](../crates/nes/specs/Facts.antt): exported `pub` proofs of
  all console theorems (re-exported from [`crates/nes/specs/Lib.antt`](../crates/nes/specs/Lib.antt)
  and [`crates/nes/proofs/Theorems.antt`](../crates/nes/proofs/Theorems.antt)), including
  `output_does_not_steer`, `nes_cycle_body_indep_out`, `nes_cycle_body_indep_counters`,
  `nes_cycle_post_to_step_core`, `run_frame_exec_matches_iter`,
  `console_preserves_nrom_board_direct`, and all R1 field lemmas so downstream crates
  (`crates/exact`, `crates/lift`) can import them directly.
- [`crates/nes/specs/EqualFutures.antt`](../crates/nes/specs/EqualFutures.antt) and
  [`EqualFrames.antt`](../crates/nes/specs/EqualFrames.antt): a cycle as one written function
  (`nes_cycle_lines_fn`), and that equal state keys give equal futures; see
  [Equal keys, equal futures](#equal-keys-equal-futures).
- [`crates/nes/specs/SuppressNmi.antt`](../crates/nes/specs/SuppressNmi.antt): once the PPU is warm, its
  interrupt line is the vertical blank flag and the enable bit of `$2000`, and nothing else (`nmi_by_flag`).
  On a PAL or Dendy console that is the enable bit as it has got to the output (`nmi_enabled`), some dots after
  the write ([the registers of a 2C07](semantics-ppu.md#the-registers-of-a-2c07)).
  The PPU's state has one more bit in that line, `suppress_nmi`, which no known part of the chip holds.
  While it is set on a warm PPU the flag is down, and can't rise before the dot that clears both
  (`UnseenNmi`). Every cycle of the console keeps that (`unseen_cycle`, `unseen_held`), and it holds at
  power-on (`unseen_power_on`). It isn't shown for a state that was loaded from a file.
- [`Picture.antt`](../crates/nes/specs/Picture.antt), [`Blocks.antt`](../crates/nes/specs/Blocks.antt)
  and [`Beam.antt`](../crates/nes/specs/Beam.antt) in `crates/nes/specs`: cycles whose dots the picture
  chip does later; see [Frames by blocks](#frames-by-blocks-cratesquick).
- [`crates/nes/proofs/Theorems.antt`](../crates/nes/proofs/Theorems.antt): thin re-export of
  `Rattle.nes.specs.Facts` under the legacy module path.
- [`crates/nes/proofs/Invariants.antt`](../crates/nes/proofs/Invariants.antt): loop invariants
  and decreasing measures for `state-get_u64`, `state-load_console`, `impl-Nes-run_ppu`
  (including fuel `5` and `run_ppu_loop_spec`), and `impl-Nes-run_frame` (including
  `RunFramePrefix` / `RunFrameExec`).
- [`crates/nes/proofs/Lib.antt`](../crates/nes/proofs/Lib.antt): `default_tactic = auto` plus
  proofs of `impl-Nes-run_ppu-*`, `impl-Nes-read_external-*`, `impl-Nes-perform_bus_access-*`,
  `impl-Nes-cycle-*` (including `cycle_sem`, `master_advances`, `cycles_advances`, `wait_step`,
  `progress`, `ram_frame`), `impl-Nes-run_frame-*` (including `exec_sem`), `impl-Nes-power_on-returns-clause-ok_state`,
  `impl-Nes-read_cpu-returns-clause-cpu_data`, and `ports-impl-Ports-finish_bus-returns-clause-sem`.

## Specified and proved on the implementation (`.rt`)

`crates/nes` is `#![total]` with **zero** `#[partial]` functions (`"nes": 0` in
`tests/test_rules.py`).

### Clock (`clock.rt`)

- `clock::timing` ensures `result ≡ specs.timing_spec region` (plus divider/offset bounds).
- `Clock::power_on` ensures `result ≡ specs.clock_power_on timing alignment` (plus
  `ppu_div ≤ ppu_wait ≤ 2 * ppu_div - 1`).
- `clock::lead_dots` ensures `result ≡ specs.lead_dots timing dot_offset` (the six dots of
  `clock::RELEASE_LEAD`, and `dot_offset` modulo the dots that begin in one CPU cycle, rounded
  up: 3 on NTSC and Dendy, 4 on PAL) and `result < 10`.

### Controller ports (`ports.rt`)

References: https://www.nesdev.org/wiki/Standard_controller,
https://www.nesdev.org/wiki/Controller_reading.

- `Ports::power_on`, `write`, `tick`, `read_port`, and `finish_bus` each carry `ensures sem`
  tying them to `specs.ports_*` (preserving existing `port < 2`, `result ≤ 1`, `oe ≤ 3` clauses).

### DMA (`dma.rt`)

References: https://www.nesdev.org/wiki/DMA, https://www.nesdev.org/wiki/APU_DMC.

- All 18 methods of `Dma` (`power_on`, `reset`, `start_oam`, `start_dmc_load`,
  `start_dmc_enable_delay`, `start_dmc_disable`, `start_dmc_abort`, `note_reload_during_load`,
  `finish_dmc_read`, `start_dmc_reload`, `cancel_dmc`, `finish_oam_read`, `advance_dmc_trigger`,
  `step`, `step_unhalted`, `step_oam`, `is_repeated_joy_read`, `record_bus`) carry `ensures sem`
  tying them to `specs.dma_*`.

### ROM immutability (`keeps_rom`)

- `crates/cart/src/lib.rt`: `cpu_write`, `ppu_read`, `ppu_write`, `ppu_addr`, and `cpu_clock`
  ensure `self.new.rom ≡ self.old.rom` (`cpu_read` ensures `self.new ≡ self.old`).
- `crates/ppu/src/{lib,background,registers,sprites}.rt`: all 17 `&mut Cart` functions
  (including `Ppu::tick`, `Ppu::read`, `Ppu::write`) ensure `cart.new.rom ≡ cart.old.rom`.
- `crates/nes/src/lib.rt`: `run_ppu`, `perform_bus_access`, `read_external`, `read_cpu`,
  `read_dma_bus`, `write`, `Nes::cycle`, and `Nes::run_frame` ensure
  `self.new.cart.rom ≡ self.old.cart.rom`.

### CPU memory map (`lib.rt`, https://www.nesdev.org/wiki/CPU_memory_map)

The [CPU bus](https://www.nesdev.org/wiki/Open_bus_behavior#CPU_open_bus)
can retain part of a byte. The Bandai serial EEPROM drives D4 and
[Datach](https://www.nesdev.org/wiki/INES_Mapper_157) also drives D3
for reads at $6000–$7FFF. `cart_float` selects the lines to retain
from the preceding cycle. For example, `LDA $5FFF,X` with X = 1
first reads $5F00. With no expansion device there, that leaves $5F
on the bus. With SDA high and the barcode line low, $6000 then
returns $57 on Datach. A direct `LDA $6000` gives $70.

The [tests](../tests/test_cart_pins.py) exercise both absolute and
indirect indexed reads. The page proof for accelerated execution now
also requires evidence that a cached result drives the entire byte.
Undriven physical levels on clone boards and the charge held between
reads remain UNPINNED.

Only `$2000-$3FFF` (the PPU registers) remains parameterized (`PpuBusHooks`):

- `read_external`: `map_ram`, `map_open_bus`, `map_cart`, `keeps_pos`, `keeps_rom`.
- `read_cpu`: `map_ram`, `map_4015` (via `apu_read_status`), `map_4016` / `map_4017` (via
  `ports_read_port`), `map_open_bus`, `map_cart`, `keeps_pos`, `keeps_rom`.
- `write`: `map_ram`, `map_oam_dma` (via `dma_start_oam`), `map_4016` (via `ports_write`),
  `map_4015` (via `apu_write`, `apu_dmc_request`, `dmc_is_active`, and `dma_on_4015_write`),
  `map_apu` (`$4000-$4013`, `$4017` via `apu_write`), `map_open_bus` (`$4018-$401F`),
  `map_cart` (via `cart_cpu_write`), `keeps_pos`, `keeps_rom`.
- `perform_bus_access`, `read_dma_bus`: `keeps_pos` (including `counters` unchanged) and
  `keeps_rom`.
- `run_ppu`: `keeps_counters` (`master`, `cycles`), `counters_delta` (`frames`, `vblanks`),
  `past_until`, `wait_mono`, `wait_skip`, `wait_upper`, `progress`, `keeps_rom`.

### `Nes::cycle` and `Nes::run_frame`

`Nes::cycle` guarantees (with no precondition): `keeps_region`, `keeps_rom`, `ram_frame`,
`cycle_sem` (`specs.nes_cycle_post`), `whole` (`specs.nes_cycle_lines_fn`), `master_advances`,
`cycles_advances`, `reset_held_is`, `wait_step`, and `progress`. After `perform_bus_access` and advancing the PPU to `lines_at`,
on a `$2002` read (`is_ppu_status_read`, proved against `specs.is_ppu_status_read_spec`; a held cycle
that repeats such a read counts too) `Nes::cycle` calls `refresh_status_sprites` through `settle_read` to patch bits 6–5
(sprite 0 hit and sprite overflow) of the returned data byte, `bus`, `ppu.io_latch`
(resetting `latch_age[5..=6]`), and `internal_bus` / `dma.oam_latch` with the flags as they
stand at `lines_at`. The other case of `settle_read` is the second of two reads of `$2007` in
neighbouring cycles while the PPU renders (`takes_again`): it takes the byte from the PPU's pins
(`Ppu::take_pins`; [semantics-ppu.md](semantics-ppu.md), "Rules", 4). `settle_read` is included directly
in `nes_cycle_body` (while `cpu_read_spec` models the bus read at `read_at`).

### Which cycles DMA can halt

References: https://www.nesdev.org/wiki/DMA, and for the 2A07 what a PAL chip did on its bus,
https://forums.nesdev.org/viewtopic.php?p=300927, with the explanation,
https://forums.nesdev.org/viewtopic.php?p=300912.

In each cycle `Dma::step` is told whether the CPU runs on whatever DMA asks for. `Nes::runs_on` answers that
(its clause `sem` gives `specs.runs_on`), and it is all that the region changes about DMA:

- The **2A03** (NTSC, and the Dendy's clone of it) runs on when it writes. DMA can halt it in any read.
- The **2A07** (PAL) runs on in every cycle that doesn't fetch an opcode, be it a read or a write: the core's
  SYNC line takes the place of R/W. `Cpu::fetches_opcode`
  ([`Fetches.antt`](../crates/cpu/specs/Fetches.antt)) is true in the first cycle of an instruction and in
  the first cycle of an interrupt's or a reset's sequence, which fetches an opcode and throws it away.

What a transfer then does on the bus is the same in all of them. A held cycle reads the address on the bus
once more, with all that such a read does to a register, and a byte that DMA reads while the CPU is held at
`$4000-$401F` comes from the APU's registers and the controller ports too. On PAL the address on the bus
is then that of an opcode, so DMA repeats a read of `$2002`, `$2007`, `$4015`, `$4016` or `$4017` only in a
program that runs from there.

[`RunsOn.antt`](../crates/nes/specs/RunsOn.antt) says what `runs_on` comes to: on NTSC it is the write
(`runs_on_ntsc`), and in every console a fetch of an opcode can be halted (`fetch_halts`) and a write of
the CPU can't (`write_runs_on`). `PalHaltsAtFetchesOnly` ([`Theorems.antt`](../crates/nes/specs/Theorems.antt))
is the rule for PAL as a theorem about the bus.

[`tests/test_pal_dma_traces.py`](../tests/test_pal_dma_traces.py) has ratnes run the three loops whose traces
were measured, and [`tests/test_region_dma.py`](../tests/test_region_dma.py) looks at the registers in every
region. Still `UNPINNED` for the 2A07 are a fetch that is aborted, DMA at the first cycle of an interrupt,
and programs that run from `$4000-$401F`; [pinning.md](pinning.md#the-2a07-halts-at-opcodes) has the list.

`Nes::run_frame` is total for every `Nes` state and ensures `keeps_region`, `keeps_rom`,
`next_frame`, and `exec_sem` (`specs.nes_run_frame_post`): there exists `k ≥ 1` and a
`RunFrameExec nes_cycle_step old.counters.vblanks input k old out_old new out_new` showing it
iterated `Nes::cycle` with the same `input` through the first cycle that changes
`counters.vblanks`, with no earlier cycle changing it. `RunFrameExecMatchesIter` proves that
for any deterministic single-cycle function agreeing with `step`, `RunFrameExec` equals
`iter_cycle step_fn input k n0 o0` and no `j < k` changes `counters.vblanks`. Its clause `whole`
(`specs.nes_run_frame_written`) is the same account with `nes_cycle_lines_fn` for the cycle.

### Equal keys, equal futures

`Nes::key` leaves out what no later cycle reads: the `counters`, `ports.polled`, and the PPU's `frame`,
`vblanks` and four `power_on_*` fields. Two consoles that differ in nothing else (`NesKeyEq`) go on
alike, as long as the host does the same with both.

- **One function for a cycle.** By the clause `whole` of `Nes::cycle_lines`, the new console and the new
  outputs are `nes_cycle_lines_fn old out input lines`; for `Nes::cycle` the lines are `no_lines`. This
  function is `nes_cycle_lines_body` with the CPU in it. The CPU's part is `cpu_cycle`
  ([`Whole.antt`](../crates/cpu/specs/Whole.antt)), which the clause `whole` of `Cpu::clock` promises for
  every state, every byte and all levels of the lines, so for resets and unofficial opcodes too.
- **Cycles** ([`EqualFutures.antt`](../crates/nes/specs/EqualFutures.antt)). A `HostCycle` is what a host does
  with the console for one cycle: it runs it, with an input and with levels on the lines (`RunCycle`), or
  it holds the reset line (`HoldReset`, for `Nes::hold_reset`). `equal_futures`: take two consoles in
  `NesKeyEq` and any list of such cycles, the same for both. Afterwards they are in `NesKeyEq` again,
  whatever is in their outputs, and outputs that were equal are equal. So both have done the same to an
  output, to the picture and to the sound. `SameFuture` says it with equal keys at the end.
- **Frames** ([`EqualFrames.antt`](../crates/nes/specs/EqualFrames.antt)). `Nes::run_frame` stops at the first
  cycle that changes `counters.vblanks`, which the key leaves out. Two such consoles see each vertical
  blank begin in the same cycle, so their frames take equally many cycles. `equal_frames` and `SameFrames`
  say of any number of frames what the other two say of cycles. One premise comes with them,
  `CountsFit`: the two counts of vertical blanks are numbers of 64 bits, as their types in the program say.

The clauses `futures` and `frames` of `Nes::key` put this together with its clause `injective`, for two
consoles with the same ROM and equal keys. They assume `Ordinary` of the one and `NesKeyValid` of the
other. That is what the types of the fields say, and two things more: the two bits of the CPU's status
byte that no flag owns stand as the CPU keeps them, and each of the cartridge's memories is under 4 GiB.
This is assumed at the start only, not of the consoles after each cycle.

The proof compares a console with `keyed_nes` of it, the same console with fixed values in the fields
that the key leaves out. It goes through a cycle part by part, and each part makes the same of both, but
for these fields ([`Keyed.antt`](../crates/ppu/specs/Keyed.antt) has the PPU's parts).

`quick::run_frame` does not promise this yet. Its account of a frame is `nes_run_frame_post`, and what
that says of the CPU (`CpuClockOf`) leaves some cycles open; see the end of
[what is proved](properties.md#proved).

### `Counters::zero` and `Nes::power_on`

- `Counters::zero` ensures `result ≡ record { master = 0; cycles = 0; frames = 0; vblanks = 0 }`.
- `nes::ppu_power_on_ahead` ensures `result ≡ specs.ppu_power_on_ahead region dot_offset`:
  the power-on PPU with its dot counter `lead_dots` dots into the top scanline.
  `ppu_power_on_ahead_zero` (in `specs/Clock.antt`) proves that offset 0 is `ppu_power_on` with
  its dot counter at 6.
- `Nes::power_on` ensures `ok_state`: when `Ok(nes)`, `region`, `clock` (and
  `ppu_div ≤ ppu_wait ≤ 2 * ppu_div - 1`), `counters` (all zero), `ppu`
  (`ppu_power_on_ahead region config.dot_offset`), `apu`
  (`apu_power_on_phase (is_pal region) false config.get_first`, which is
  `apu_power_on (is_pal region)` when `get_first` is false), `ports` (`ports_power_on`), `dma`
  (`dma_power_on` with `unexpected_dmc_reload = config.unexpected_dmc_reload`), `bus = 0`,
  `internal_bus = 0`, `reset_held = false`, `cpu.ane_const = config.ane_magic`,
  `cpu.lxa_const = config.lxa_magic`, `bit_and cpu.p 0x30 = 0x20`, `length ram = 2048`, and
  `is_ram_fill_zero config.ram = true → ram = zero_ram`.

## Frames by blocks (`crates/quick`)

[`crates/quick`](../crates/quick/src/lib.rt) runs a frame without going through each cycle. The
processor runs whole instructions (`cpu::block`) as long as every access is to plain memory or reads
where nobody answers, and the picture chip and the sound chip stay behind by as many cycles.
`Nes::cycle` stays the reference:
`quick::run_frame` ensures the postcondition of `Nes::run_frame`,

    specs.nes_run_frame_post nes.old nes.new
        (specs.told quick.old.heard out.old) (specs.told quick.new.heard out.new) input

for every console, cartridge and input, and whatever `quick` holds from before. The sound goes to
`Quick::heard`, in runs of cycles with the same levels, and `told` is the output with these runs written
out cycle by cycle after `Output::audio`.

It rests on one fact about the console, `cycle_behind` in
[`Picture.antt`](../crates/nes/specs/Picture.antt). `picture k` is the dots of `k` cycles in which
nobody accesses the picture chip, and `side` is everything else that a cycle does. If the access has
nothing to do with the chip, the chip can do its dots later:

    cycle (picture k nes) = picture (k + 1) (side nes)

`Hidden` says when. DMA is idle and the DMC asks for nothing, the access goes neither to a register
nor to the chip, and nothing that the chip does on the cartridge's bus changes what the access finds
there, or the other way round (`Apart`). The cartridge's clock goes in two parts
([`ManyParts.antt`](../crates/cart/specs/ManyParts.antt)): what has to do with the chip's bus is part
of `picture`, and the rest part of `side`.
[`Blocks.antt`](../crates/nes/specs/Blocks.antt) says it of all the cycles of a block at once
(`block_behind`), and [`Beam.antt`](../crates/nes/specs/Beam.antt) for how many cycles the chip's
interrupt line holds still and no vertical blank begins (`calm_by`). For how many the cartridge's line
does, whatever the chip reads, is in [`Hush.antt`](../crates/cart/specs/Hush.antt): an MMC3 needs so many
rises of the chip's address line 12 until its counter is at 0, and three cycles before each.

Three boards count what the chip reads, and with a look at the lines to come their interrupt is further
away ([`rises.rt`](../crates/quick/src/rises.rt)):

- The MMC3 counts once in a line of the picture at most, not before dot 257, if all sprites of a line
  have their patterns in the same half of the pattern tables ([`Rises.antt`](../crates/ppu/specs/Rises.antt)).
  The code takes that as given with sprites of 8 rows, and with 16 if all that can be seen are in the upper half.
- The MMC5 begins three of its own lines in one of the picture at most, and nothing happens before the
  one that `$5203` names ([`QuietMmc5.antt`](../crates/quick/specs/QuietMmc5.antt)). The look ahead can
  start within a line too: before dot 257 it goes up to there, and from dots 321 to 339 up to the line's
  end ([`WithinMmc5.antt`](../crates/quick/specs/WithinMmc5.antt)). From dots 257 to 320 and 340 there is
  none, and the cycles go one by one.
- The TC0690 (mapper 48) counts once in a line at most under the same condition as the MMC3, and once more
  at the first tile ([`Falls.antt`](../crates/ppu/specs/Falls.antt)). Where that doesn't hold, no block
  begins in the picture while the board waits to ask for its interrupt.

The dots that the chip owes needn't go from cycle to cycle.
[`Dots.antt`](../crates/nes/specs/Dots.antt) says how many of them can come at once: as many as the
board's clock can wait for (`CanWait`, `picture_skips`). Of the boards on which blocks run, only the MMC3
and the MMC5 have a clock that acts on the same state as the chip's reads (`cart::many::mixes`), and on
the others all of them can (`picture_at_once`). `quick` does those of the lines after the picture, and with
rendering off those of the others, in closed form ([`Stretches.antt`](../crates/ppu/specs/Stretches.antt)).

With rendering on a line of the picture is one step. Where its bytes come from depends on the board:

- From a table of where the board's memories lie, made once for all the lines that are owed
  ([`line.rt`](../crates/quick/src/line.rt), [`Look.antt`](../crates/quick/specs/Look.antt)).
  [`Given.antt`](../crates/ppu/specs/Given.antt) says what such a line leaves in the chip and on the screen
  for bytes that are read beforehand (`line_given`). [`look.rt`](../crates/quick/src/look.rt) has the
  boards: those where a page of 1 KiB stays where it is for the whole line and has a name in the table.
  Boards that wire the nametables themselves are among them: mappers 95, 137 to 139, 150, 207 and 243.
  If the chip owes five such lines or more from dot 0 on, they are one step
  ([`jump.rt`](../crates/quick/src/jump.rt), [`ManyLines.antt`](../crates/ppu/specs/ManyLines.antt)). Only
  the first is drawn from the chip's registers. The others are drawn from the place where each starts to
  fetch and from the sprites that one search finds for all of them.
- From the board itself, which gets the line's 170 reads in the chip's order
  ([`reads.rt`](../crates/quick/src/reads.rt), [`Varied.antt`](../crates/ppu/specs/Varied.antt)). So the
  board may hear them and answer by them. This is for every board that no table knows and whose clock has
  nothing to do with the chip's reads: MMC2 and MMC4, mappers 48, 77 and 141, a Namco 163 that shows the
  console's own RAM in the pattern tables, boards with a latch that has switched the patterns off, and
  cartridges with RAM for four screens on any board but an MMC3. An MMC2 or MMC4 answers the four reads of
  a tile at once if the tile turns none of its latches
  ([`TilesLatched.antt`](../crates/quick/specs/TilesLatched.antt)).
- On the MMC5 in the same way, while it knows that a frame is being drawn. No line has three of the
  processor's cycles between two reads, which is what would end the frame, so the cycles can come behind
  the last read ([`WaitsMmc5.antt`](../crates/quick/specs/WaitsMmc5.antt)). A tile's four reads are one
  look at the board there too ([`TilesMmc5.antt`](../crates/quick/specs/TilesMmc5.antt)).

In each case `quick` draws the pixels ([`Draw.antt`](../crates/quick/specs/Draw.antt)) and finds out whether
sprite 0 meets the background. A line that has begun goes dot by dot to its end. So do the pre-render line,
the lines of an MMC3 with RAM for four screens, and those of an MC-ACC, whose counter would have to hear of
every pattern.

The MMC3 counts the rises of the chip's address line 12, and only those that come after some cycles of
the processor in which the line was low. So there the cycles have to come in their places within the
line. [`Woven.antt`](../crates/nes/specs/Woven.antt) writes cycles with dots in them as dots with cycles
in between (`picture_woven`). A board that only looks at that address line leaves the chip and the
screen as they are without it, and of the 341 dots of a line it notices some twenty, in which the line
may change ([`Watch.antt`](../crates/ppu/specs/Watch.antt)).
[`Clocks.antt`](../crates/quick/specs/Clocks.antt) says how many cycles are over at each of them, and
[`clocks.rt`](../crates/quick/src/clocks.rt) goes through them.

The sound chip's cycles come at once in the same way
([`Held.antt`](../crates/apu/specs/Held.antt)): `apu_clocks` says what they leave, and `levels_each`
which levels are heard after each of them.

In [`crates/quick/specs`](../crates/quick/specs/Behind.antt), `real owed behind nes out` is the
console that `nes` stands for while the picture chip is `owed` cycles behind and the sound chip
`behind`. Each step of the loop, a block or a single `Nes::cycle` after both chips have caught up,
leads from one such console to the next by cycles of `Nes::cycle` (`Went`), and only the last of a
frame begins a vertical blank.

A block can start on these boards ([`pages.rt`](../crates/quick/src/pages.rt)), if program ROM is made of
whole 4 KiB pages:

- NROM, MMC1, UxROM, CNROM, MMC3, AxROM, MMC2, MMC4, BNROM, NINA-001, GxROM, Color Dreams, CPROM, Camerica,
  Irem's mapper 78, UNROM with the first bank fixed (mapper 180), VRC2, VRC4, Bandai's boards with an FCG or
  an LZ93D50, and the FME-7
- the MMC5, while its split screen is off and its converter doesn't listen to what the program reads
- the boards made of one latch (`cart::board::latch`) but for mapper 96
- the boards made of a register file (`cart::board::paged`), the TC0690 of mapper 48 among them, but for
  mappers 64, 158 and 246 and the two Vs. System boards with the chips marked 126 and 127
- of the boards that map the nametables page by page (`cart::board::ntbank`) the Namco 163, the VRC6, the
  VRC7 and the Sunsoft 4 without a second cartridge

On these boards a block finds the same memory whatever the picture chip has done meanwhile, and the chip
can't tell what the program does to cartridge RAM ([`Sides.antt`](../crates/cart/specs/Sides.antt)). Of what
the chip does to the board a block finds the interrupt line alone, which the bounds above are about. Every
other board goes by `Nes::cycle` alone. So does any cartridge with a sound chip of its own while the sound is
wanted, since [`src/cartsound.rt`](../src/cartsound.rt) listens to it after each cycle.

## Lifting-theorem facts (issue #25, reduction R1 in [optimality.md](optimality.md))

Five console-side facts are proved for R1 without modifying `crates/ppu`, `crates/apu`,
`crates/cart`, or `crates/cpu`. Where another crate does not yet export a fact needed by a
composition, it is stated explicitly as a hypothesis below.

1. **RAM changes only when the CPU writes it.**
   - Proved directly on `Nes::write` (`ram_write_frame`), `Nes::perform_bus_access`
     (`ram_bus_frame`), and `Nes::cycle` (`ram_cycle_frame`), with `keeps_ram` on `run_ppu`,
     `update_dmc_after_apu`, `refresh_status_sprites`, `read_external`, `read_cpu`, and
     `read_dma_bus`.
   - On any `Nes::cycle`, either `self.new.ram ≡ self.old.ram`, or there exist `addr < 8192`
     and `byte < 256` such that `(dma_step old.dma true old.apu.odd_cycle).1 ≡ BusOwner.Cpu`
     and `self.new.ram ≡ set old.ram (addr % 2048) byte`.
   - Companion theorems in `Theorems.antt`: `DmaCpuOwnerImpliesWriteCpuOwner` and
     `RamUnchangedOnDmaCycle` (no OAM read, OAM write, DMC read, or DMA halt cycle ever
     changes RAM, whatever the cartridge does).
   - The `ram_cycle_frame` theorem quantifies over a write address and
     byte. The stronger `nes_cycle_post` also fixes the first read of
     the CPU pins and identifies the write direction used by the bus.

2. **What the CPU is given (`crates/nes/specs/CpuView.antt`).**
   - `cpu_read_data_claim` (proved on `Nes::read_cpu` and as `bus_access_data_claim` on
     `Nes::perform_bus_access`):
     - `< $2000`: internal 2 KiB RAM byte (`addr % 2048`).
     - `>= $8000` on `Board::Nrom` (non-empty PRG): `nrom_prg_byte prg addr =
       get_or prg ((addr - 32768) % length prg) 0` (`Nrom16kMirroring` proves `$C000-$FFFF`
       mirrors `$8000-$BFFF` for 16 KiB images; `Nrom32kDirect` proves direct indexing for
       32 KiB images).
     - `$4016` / `$4017`: `read_joy_val nes port pads`; `JoyReadLatchBits` proves bits 7–5
       (`0xE0 = 224`) come from `nes.bus` (preserved across `run_ppu` by `keeps_bus`), bits
       4–1 (`0x1E = 30`) are 0, and bit 0 comes from `ports_read_port` (preserved across
       `run_ppu` by `keeps_ports`).
     - Everywhere else (`$2000-$3FFF`, `$4000-$4015`, `$4018-$7FFF`, non-NROM `$8000+`): no
       claim (`⊤`).
   - `StatusReadFalseOnCpuViewAddrs` proves `is_ppu_status_read_spec` is `false` on every
     claimed address, so `refresh_status_sprites` never alters those reads. `is_data_read` is false
     there by computation: a claimed address is below `$2000` or above `$3FFF`.
   - `cpu_rdy_view` matches `lines.rdy` in `Nes::cycle` (now computed by `match owner {
     BusOwner::Cpu => true, _ => false }`).
   - `ppu_nmi_view` matches `Ppu::nmi()`'s `ensures` formula sampled at `timing.lines_at`.
   - `cpu_irq_view` combines `apu_irq` (sampled before `apu.clock()`) and `cart_irq`
     (sampled at `timing.lines_at`; `NromCartIrqFalse` proves it is always `false` on NROM).
   - *Hypotheses on other crates*: `PpuTickKeepsBoard` (`crates/ppu` exports
     `cart.new.rom ≡ cart.old.rom` but not `cart.new.board ≡ cart.old.board`); `PpuNmiSemantics`
     (`crates/ppu` exports `Ppu::nmi`'s formula over `vblank`/`ctrl`/`suppress_nmi` but not how
     `tick`/`read`/`write`/`reset` update them); `CpuPinsPure` (same reason as Fact 1).

3. **CPU-visible cycle kinds and DMA hold bounds.**
   - With `input.reset = false`, `Nes::cycle` advances `counters.cycles` by 1 mod `2^64` and
     sets `reset_held = false`.
   - `DmaCycleTwoKinds`: every cycle is either CPU-owned (`rdy = true`) or held (`rdy = false`,
     `owner ≠ Cpu`), and while held RAM is unchanged (by Fact 1).
   - `DmaNeverHaltsOnWrite`: when `oam_active = false` and `dmc_phase` is not `Dummy` or
     `Read`, `dma_step` never halts a cycle in which the CPU runs on, such as a write.
   - `PalHaltsAtFetchesOnly`: with the same two conditions, on PAL the CPU has the bus in every cycle
     that doesn't fetch an opcode.
   - Hold bounds: OAM DMA takes 513 (PUT) or 514 (GET) cycles when no DMC DMA intervenes
     (`OamDmaPut513`, `OamDmaGet514`); DMC DMA finishes in 3 cycles for load (`DmcLoadHold3`),
     4 cycles for reload (`DmcReloadHold4`), and 1 cycle for abort (`DmcAbortHold1`).
   - Silent DMC (`DmcSilent`): `DmcSilentStepPreserved`, `DmcSilentApuPreserved`, and
     `DmcSilentWrite4015Preserved` prove that if the DMC starts silent and no write to `$4015`
     sets bit 4 (`byte & 0x10 == 0`), no DMC DMA ever starts or runs.

4. **One tick per frame and per-region minimum CPU cycles.**
   - `Nes::run_frame` exits on the first cycle after which `counters.vblanks` changes
     (`next_frame`).
   - *Hypothesis on `crates/ppu` (`PpuTickStepHyp`)*: `Ppu::tick` raises `vblanks` by 1 mod
     `2^64` and moves to `(241, 2)` iff `(scanline, dot) = (241, 1)`, and otherwise leaves
     `vblanks` unchanged and lowers `dots_to_vblank` by 1 (or by 2 on NTSC odd-frame skip
     `(261, 339) -> (0, 0)`).
   - Under `PpuTickStepHyp`, `PpuNoVblankBeforeDots` proves that on PAL and Dendy, `k ≤
     dots_to_vblank` ticks cannot hit `(241, 1)`.
   - Exact per-region clock-divider lower bounds on CPU cycles between consecutive `(241, 1)`
     vblank starts (accounting for post-vblank dots in the previous cycle and NTSC's odd-frame
     skip):
     - **NTSC (`NtscMinCyclesPerFrame`)**: **29,780** cycles (`29,779` run `89,337 < 89,338` dots).
     - **PAL (`PalMinCyclesPerFrame`)**: **33,247** cycles (for every `1 ≤ w ≤ 5`, `33,246` run
       strictly fewer than `frame_dots Pal - dots_in_cycle Pal w` dots).
     - **Dendy (`DendyMinCyclesPerFrame`)**: **35,464** cycles (`35,463` run `106,389` dots,
       reaching `(291, 1)` without yet ticking it).

5. **Power-on parameters other than `ram`.**
   - `ane_magic` and `lxa_magic` are copied only to `cpu.ane_const` / `cpu.lxa_const`.
     `MagicConstsIgnoredByCpuRead` and `MagicConstsIgnoredByCpuWrite` prove they never enter
     `cpu_read_spec` or `cpu_write_spec`'s RAM; in `crates/cpu`, only unofficial opcodes `$8B`
     and `$AB` read them.
   - `unexpected_dmc_reload` is copied only to `dma.unexpected_dmc_reload`.
     `UnexpectedDmcReloadIgnoredWhenSilent` proves that under `DmcSilent` it never affects
     `dma_note_dmc_output_empty` or `dma_step` (and `update_dmc_after_apu` is a no-op when
     `dmc_request = None` and `buf_before = false`).
   - `alignment` sets only `clock.ppu_wait`. `AlignmentIgnoredByRamAndPortsAndNrom` proves it
     never enters RAM reads, joypad reads, NROM PRG reads, or `cpu_rdy_view`; it can reach RAM
     only indirectly through oracle reads (`$2000-$3FFF`, PPU NMI timing, or mapper/APU timing).
   - Nothing found in `crates/nes` contradicts R1's treatment of oracle reads as arbitrary.
     (The late-cycle `$2002` `refresh_status_sprites` patch is inside the oracle region
     `$2000-$3FFF`, and `unexpected_dmc_reload` only shifts cycle timing when DMC is active.)

## Theorems in `crates/nes/specs/Theorems.antt`

All 42 theorems (plus helper definitions `DmcSilent`, `PpuTickStepHyp`, and `iter_ppu`) are stated and proved in `crates/nes/proofs/Theorems.antt`:

### Clock
- `NtscSteadyThreeDots`: for `1 ≤ w ≤ 4`, `dots_in_cycle Ntsc w ≡ 3` and `next_wait Ntsc w ≡ w`.
- `PalFiveCyclesSixteenDots`: for `1 ≤ w ≤ 5`, `cycle_clock_run Pal w 5 ≡ (16, w)`.
- `DendySteadyThreeDots`: for `1 ≤ w ≤ 5`, `dots_in_cycle Dendy w ≡ 3` and `next_wait Dendy w ≡ w`.
- `AlignmentShiftsDotOffsets`: `dot_offsets_from (w + s) step (lim + s) fuel ≡ map (λ x. x + s) (dot_offsets_from w step lim fuel)`.
- `AlignmentShiftsPowerOn`: power-on `alignment` shifts the `k`-th dot completion master clock by `alignment % ppu_div r`.
- `TimingInstantsOrdered`: for every region, `flag_at < read_at < write_at`,
  `read_at ≤ byte_at ≤ write_at ≤ lines_at` and `lines_at < cpu_div`. **Model
  property, not a hardware claim** (see [Qualifications](#qualifications-on-model-theorems) below).

### Controller ports
- `PortsReadStrobeReloads`: when `out_strobe ≡ true`, reading reloads `shift = pads` and returns `pads[port] & 1`.
- `PortsReadReleaseShifts`: when `out_strobe ≡ false` and `oe ≡ 0`, reading and releasing `port` returns `shift[port] & 1` and shifts `(shift[port] / 2) | 128`.
- `PortsContiguousReadNoShift`: holding `/OE` low across contiguous reads does not shift
  `shift`. **NES-001 / AV Famicom model only** (see
  [Qualifications](#qualifications-on-model-theorems) below).
- `PadsOnlyViaPortsRead`: `cpu_read_spec` ignores `pads` at every address except `$4016` and `$4017`.
- `PadsOnlyViaPortsWrite`: `cpu_write_spec` ignores `pads` at every address (including `$4016`).

### DMA
- `OamDmaPut513`: starting from idle DMC on a PUT cycle (`odd = false`), `dma_start_oam` runs for **513** cycles, copies `page_bytes mem page 0 256` in order, and ends idle (`oam_active = false`, `oam_pending = false`, `oam_offset = 0`).
- `OamDmaGet514`: starting from idle DMC on a GET cycle (`odd = true`), `dma_start_oam` runs for **514** cycles with the same copy and post-state.

### Memory map and counters
- `RamMirroring`: for `k < 4`, `off < 2048`, `decode_cpu_read` / `decode_cpu_write` map `k * 2048 + off` to `Ram off`.
- `PpuMirroring`: for `k < 1024`, `off < 8`, `decode_cpu_read` / `decode_cpu_write` map `8192 + k * 8 + off` to `PpuReg off`.
- `CpuWriteBelow2000`: writing below `$2000` updates only `bus`, `internal_bus`, `ram[addr % 2048]`, and what the
  cartridge takes note of (`cart_snoop_vram`), since it has the CPU's address, data and R/W lines.
- `CpuWriteBelow2000Unheard`: with every board but the MMC5 and those of `Mmc3Chip` (`HearsNoWrites`) that last part
  is nothing.
- `CpuWriteBelow2000PreservesOtherRam`: every index `i ≠ addr % 2048` is unchanged.
- `CpuReadBelow2000`: reading below `$2000` returns `(ram[addr % 2048], 0)` and updates only `bus`.
- `CountersDoNotSteer`: over `cycle_spec`, two consoles equal except in `counters` remain equal except in `counters` and produce identical output.

### Qualifications on model theorems

Two theorems in `crates/nes/specs/Theorems.antt` are true of ratnes's model rather than of every
NES/Famicom hardware variant:

- **`TimingInstantsOrdered`** ([`Theorems.antt`](../crates/nes/specs/Theorems.antt)):
  - *What it assumes:* the sub-cycle constants in `timing_spec`
    ([`Clock.antt`](../crates/nes/specs/Clock.antt)), which count master clocks from the start of a
    CPU cycle: `flag_at` 2, `read_at` 5, `byte_at` 5, `write_at` 7, `lines_at` 7 of 12 on NTSC;
    4, 7, 7, 10, 10 of 16 on PAL and of 15 on the Dendy.
  - *Why it is not a hardware requirement:* on the 2A03
    ([`CPU_pinout`](https://www.nesdev.org/wiki/CPU_pinout)), every CPU cycle is either a read
    (`R/W` high) or a write (`R/W` low), never both, so hardware defines no ordering between
    the instants of the two. What pins each NTSC instant is in [`pinning.md`](pinning.md#the-cpus-cycle-among-the-dots);
    of PAL's only the time from `flag_at` to the change of greyscale (`LATE_WAY`) is pinned, and the Dendy's are all
    `UNPINNED`.
  - *Changed 2026-12-23:* until then the theorem said `read_at < write_at < lines_at < cpu_div`,
    of `5, 7, 11, 12` on NTSC. The tests that run in all four positions of the clocks need
    `write_at` and `lines_at` to be equal, so the middle `<` became `≤`.
  - *Proved vs assumed:* proved unconditionally in
    [`Facts.antt`](../crates/nes/specs/Facts.antt) (one `omega` for each part, on the
    literal table entries). It is not assumed as a hardware axiom by downstream crates.
- **`PortsContiguousReadNoShift`**
  ([`Theorems.antt:108-115`](../crates/nes/specs/Theorems.antt)):
  - *What it assumes:* `out_strobe = false`, `oe` already holding the same port bit (`1` for
    `$4016`, `2` for `$4017`), `length p.shift = 2`, and two standard 4021 controllers wired with
    **NES-001 / AV Famicom** `/OE` rising-edge clocking and 2A03 contiguous-read `/OE` hold
    ([`Controller_reading`](https://www.nesdev.org/wiki/Controller_reading),
    [`DMA#Register_conflicts`](https://www.nesdev.org/wiki/DMA#Register_conflicts)).
  - *Where it does not hold:* original RF Famicom, Twin Famicom, and Famicom Titler clock the
    controller shift register on every read cycle rather than holding `/OE` low across contiguous
    reads: `ports_end` with `gated`, which `ratnes run --console famicom` sets. (A PAL console's 2A07 isn't halted at a read of a controller: [Which cycles DMA can halt](#which-cycles-dma-can-halt).)
  - *Proved vs assumed:* proved unconditionally in
    [`Facts.antt:164-170`](../crates/nes/specs/Facts.antt) directly from `ports_read_port` and
    `ports_finish_bus` in [`Ports.antt`](../crates/nes/specs/Ports.antt). Downstream, R1's `ports`
    requirement ([`Machine.antt:623`](../crates/lift/specs/Machine.antt),
    [semantics-r1.md](semantics-r1.md)) relies on it under the NES-001 standard-controller
    assumption documented in [semantics-lift.md](semantics-lift.md).

## DMA corner cases (issue #24)

Hardware references: [`DMA`](https://www.nesdev.org/wiki/DMA),
[`DMA#Bugs`](https://www.nesdev.org/wiki/DMA#Bugs),
[`DMA#Register_conflicts`](https://www.nesdev.org/wiki/DMA#Register_conflicts),
[`APU_DMC`](https://www.nesdev.org/wiki/APU_DMC).

| Corner case (issue #24) | What the code does | What NESdev says | Test pinning status |
|---|---|---|---|
| **Finding 1:** Implicit-stop DMC DMA abort / unexpected reload | `Dma::finish_dmc_read` sets `dmc_after_load = 3` after a load `DmcRead` (`dma.rt:249-256`). In `update_dmc_after_apu` (`lib.rt:441-496`) and `note_dmc_output_empty` (`dma.rt:228-243`): when `dmc_after_load == 3` (same APU cycle) and `unexpected_dmc_reload == true`, schedules a 4-cycle reload DMA (`Halt`, `dmc_wait_get = false`); when `false`, performs 0 extra cycles (and re-requests pending sample byte on next rollover if `dmc_before.is_some()`). When `dmc_after_load == 1` (previous APU cycle) and `!dmc_active`, schedules 1-cycle `Abort` on next PUT cycle (dropped if CPU writes). | Matches `DMA#Bugs`: post-mid-1990 RP2A03G/H performs an unexpected 4-cycle reload DMA on same-APU-cycle implicit stop (earlier revisions do not); previous-APU-cycle implicit stop performs a 1-cycle abort on the next PUT cycle, dropped on a CPU write cycle. | **Pinned.** `tests/test_console.py::test_implicit_stop_unexpected_reload_parameter`, `test_implicit_stop_abort_dropped_on_write_cycle`, AccuracyCoin `Implicit DMA Abort` (147/147 pass). `dmc_after_load = 3` is pinned both ways in [`pinning.md`](pinning.md). |
| **Finding 4:** `Abort` vs pending OAM DMA on PUT cycle | In `Dma::step` (`dma.rt:323-347`, `Dma.antt:205-218`), on a PUT cycle (`!is_get`) with `dmc_phase == Abort`, `dmc_phase` clears to `Idle`. On `cpu_write == true` and `!oam_active`, returns `BusOwner::Cpu` (leaving `oam_pending` set to retry next cycle). On `cpu_write == false`, `!oam_active`, and `oam_pending == true`, the **current** code sets `oam_active = true; oam_have_byte = false;` and returns `HaltRepeat` (sharing the halt cycle rather than delaying OAM by 1 cycle). *(Note: the original issue #24 body described an earlier revision, `ee2947e`, that omitted this `oam_pending` activation.)* | On the 2A03 (`DMA`), DMA units can only halt the CPU on read cycles and share the halt cycle when both are active/pending (they overlap rather than serializing an extra halt cycle). | **None (marked `UNPINNED`).** [`pinning.md`](pinning.md) records that disabling the `if self.oam_pending` branch passes every hardware and synthetic test. |
| **Finding 5:** `$4015` disable on a GET cycle 1 cycle before a delayed load DMA hits `Halt` | `Dma::start_dmc_disable` (`dma.rt:199-204`) sets `dmc_disable_delay = odd_cycle ? 3 : 2` and clears `dmc_enable_delay`. `advance_dmc_trigger` (`dma.rt:296-302`, `Dma.antt:162`) decrements `dmc_disable_delay` first and cancels only when `dmc_disable_delay == 0 && dmc_phase == DmcPhase::Delay`. Once `dmc_delay` reaches `0` and enters `Halt` (or `HaltNow`/`Dummy`/`Read`), an expiring `dmc_disable_delay` does **not** cancel it (see trace below). | `DMA` / `DMA#Bugs` document that explicit `$4015` disable acts with internal APU-cycle delay and can trigger a 1-cycle abort or let a reload run when close to a halt. The wiki summary reviewed does not give a worked example confirming or refuting cancelling a delayed load DMA specifically when disable is written on GET 1 cycle before `Delay -> Halt`. | **Pinned by the 2A03's netlist** for every distance that a program can reach. Two writes to `$4015` are 4 cycles apart or more, or 1 in a read-modify-write instruction, whose first write can't start a sample: it writes back what it read, and bit 4 reads 1 only while a sample plays. The group `stop` of [`tests/test_apu_edges.py`](../tests/test_apu_edges.py) has the chip's answers for 4 and 6 to 14 cycles, started then stopped and the other way round, in both halves of the APU's cycle. ratnes gives the same in all of them, and in 320 programs that go up to 24 cycles. So `t=2` is a case of the model only. `start_dmc_disable`'s `3`/`2` delay itself is pinned both ways by AccuracyCoin `Explicit DMA Abort` ([`pinning.md`](pinning.md)). |
| **Finding 6:** Dead `dma_cancel_dmc` | Removed from `crates/nes/src/dma.rt` and `crates/nes/specs/Dma.antt`. | N/A | N/A |
| **Section 5, item 1:** `read_dma_bus` conflicts on `DmcRead` | In `Nes::read_dma_bus`, when `cpu_addr ∈ $4000..=$401F` and `is_dmc == true`: for `dma_addr & $1F == $15` the code calls `apu.read_status()` (clearing the frame IRQ) and gives the sample channel the status with bit 5 of the byte before, `apu_val \| (bus & $20)`, while the byte on the pins stays `ext`; for `$16` and `$17` it shifts the controller and gives the channel the byte on the pins after applying the port's lines (`dma_pins`). For `OamRead` with `$15` the byte is `apu_val \| (bus & $20)` too. | `DMA#Register_conflicts`: the 2A03 reads `$4015` and ignores the value on the external data bus; a controller's bits corrupt the read. | **Pinned by the 2A03's netlist** for `$4015`: [`tests/test_dma_registers.py`](../tests/test_dma_registers.py) has the bytes that the chip's sample buffer held (`$11` with `$FF` on the pins). Bit 5 is `UNPINNED` where the buffer had a 1 before: there the simulator joins two undriven nodes and knows no charges. Which of the cartridge and the controller wins a data line is `UNPINNED`. AccuracyCoin's "Internal Data Bus", test 2, shows that bit 5 on the internal bus stays as it was. |
| **DMA on the 2A07 (PAL)** | `Nes::runs_on` lets DMA halt the CPU at the fetch of an opcode only (`Cpu::fetches_opcode`). Held cycles and the reads of DMA do what they do on the 2A03. See [Which cycles DMA can halt](#which-cycles-dma-can-halt). | The wiki says that the 2A07 doesn't repeat reads of registers, and that nobody knows how. The forum has the answer: [measured](https://forums.nesdev.org/viewtopic.php?p=300927) on a PAL chip's bus, and [explained](https://forums.nesdev.org/viewtopic.php?p=300912) by the core's SYNC line in the place of R/W. | **Pinned** by [`tests/test_pal_dma_traces.py`](../tests/test_pal_dma_traces.py), which runs the measured loops, and by [`tests/test_region_dma.py`](../tests/test_region_dma.py) for the registers. `UNPINNED`: a fetch that is aborted, DMA at the first cycle of an interrupt, programs that run from `$4000-$401F`. |
| **DMC delay constants** (`start_dmc_load`, `start_dmc_enable_delay`, `start_dmc_disable`) | `odd_cycle ? 3 : 2` for all three (`dma.rt:183, 194, 202`). | Load halts on GET of the 2nd following APU cycle; enable/disable windows track APU cycle parity. | `start_dmc_load`: **pinned one way** (`≥ 3`/`≥ 2`). `start_dmc_enable_delay`: **pinned one way** (`≥ 3`/`≥ 2`, AccuracyCoin `Delta Modulation Channel`). `start_dmc_disable`: **pinned both ways** (AccuracyCoin `Explicit DMA Abort`). See [`pinning.md`](pinning.md). |

The [Family BASIC keyboard](https://www.nesdev.org/wiki/Family_BASIC_Keyboard) makes it possible to test
a collision without an assumption about which driver wins. The keyboard is enabled and no keys are held,
so the controller and keyboard together drive `$1E` on D0 to D4. Put `$5E` at `$C017`. All driven bits
agree. In the four versions of `image` in [test_dma_registers.py](../tests/test_dma_registers.py) with
`keyboard=True` and `at_c015=0xFF`, the Visual 2A03 selected the second port for the version with one
NOP. Its `joy2` pin was low, OUT2 was high, and `pcm_buf0` through `pcm_buf7` held `$5E` after the fetch.
The other three versions read the ROM alone and got the same byte. The preceding `$C015` fetch, which
put `$11` in the sample buffer in that version alone, identifies the collision even if the phase changes.
This checks the timing and the path from pins to buffer. The keyboard's outputs come from its published
matrix, outside the simulated chip. The strength of opposing drivers remains unmeasured.

For a fetch of `$C016` with the first port selected, the console's
[unconnected lines](https://www.nesdev.org/wiki/Controller_reading#Unconnected_data_lines_and_open_bus)
have a different source than during an ordinary pad read. The DMA memory
drives D3 and D4 on Famicom and AV Famicom, and D2 on NES-101. The same
two [pin tests](../tools/hwtests/README.md) put `$F8` or `$E4` in the PCM
buffer while the previous bus value was `$40`. The controller wiring
carries both that previous value and a mask so `dma_level` can substitute
the new bits. The test avoids opposing drivers on the measured lines.

#### Trace of Finding 5 (`advance_dmc_trigger` and `test_dmc_disable_on_delayed_load_halt_does_not_cancel`)

Starting from `STX $4015` (`$10`) at `t = 0`:

- **GET parity (`t = 0` is GET, `odd_cycle = true`):** `start_dmc_load` sets `Delay`, `dmc_delay = 3`,
  `dmc_wait_get = true`. `t = 1` (PUT): `delay 3 → 2`. `t = 2` (GET): `delay 2 → 1`. `t = 3` (PUT):
  `delay 1 → 0`, `Delay → Halt`. `t = 4` (GET): `Halt → HaltNow`.
  - If `$4015 = $00` writes at **`t = 2` (GET, 1 cycle before `Delay → Halt`)**: `disable_delay = 3`,
    which decrements at `t = 3` (`2`, phase `Halt`), `t = 4` (`1`, phase `HaltNow`/`Dummy`), and
    reaches `0` at `t = 5` (phase `Dummy` or `HaltNow`), where `phase == Delay` is false — **not
    cancelled**.
  - If `$4015 = $00` writes at **`t = 4` (GET, as in `STX $4015; STA $4015`)**: `cpu_write = true`
    prevents halting on `t = 4`, `disable_delay = 3` is set, the CPU halts at `t = 5` (PUT,
    `Dummy`), aligns at `t = 7` (PUT, `Read`, where `disable_delay` reaches `0` and fails
    `phase == Delay`), and executes `DmcRead` at `t = 8` (4 stolen cycles → 24 total).
  - By contrast, consecutive writes (`t = 0` GET `$10`, `t = 1` PUT `$00`) set `disable_delay = 2`,
    which decrements to `0` at `t = 3` *before* `dmc_delay` is decremented in `advance_dmc_trigger`,
    so `phase == Delay` holds and the load DMA **is** cancelled.
- **PUT parity (`t = 0` is PUT, `odd_cycle = false`):** `start_dmc_load` sets `Delay`, `dmc_delay = 2`.
  In `STX $4015; STA $4015`, the CPU halts at `t = 3` (GET, `STA` operand high byte), executes
  `DmcRead` at `t = 5` (GET), and `STA $4015` does not write until `t = 6` (3 stolen cycles → 23
  total), after the load DMA has already finished.

Other remaining items from issue #24 (outside DMA): `cycle_spec` in
[`MemoryMap.antt:299-306`](../crates/nes/specs/MemoryMap.antt) still uses unbounded `ℕ` `+`
instead of `% 2 ^ 64` (unlike `Nes::cycle` and `nes_cycle_post`); cartridge bus visibility outside
`$4020-$FFFF` (Finding 7), `OUT1`/`OUT2` latches (Finding 8), and expansion input bits `D1`–`D4`
remain unmodeled.

## Status of `cycle_spec` instance and R1 field mapping

Every component except `crates/cpu` (`Cpu::{pins, clock}`) now has a complete deterministic
functional `ensures sem` contract:

- **Concrete in `nes_cycle_hooks`**: Clock (`Clock.antt`), Ports (`Ports.antt`), DMA
  (`Dma.antt`), Cart (`crates/cart/specs/Cart.antt`), APU (`crates/apu/specs/Apu.antt`), and
  PPU (`crates/ppu/specs/{Ppu,Registers,Timing}.antt`).
- `CpuHooks` selects the CPU pin and clock functions. The
  [CPU contracts](semantics-cpu.md#clock-agreement-and-instruction-boundaries)
  fix the pins unconditionally. They fix the clock on released RESET
  when the CPU is holding a read or executing an admitted step. The clause
  `whole` of `Cpu::clock` fixes it in every case, but `CpuClockOf` does not
  have that clause yet.
- **Strengthened `nes_cycle_post`**: keeps the original six conjuncts first and in the same
  order (`core_of new`, `out_new`, `master`, `cycles`, `frames`, `vblanks` mod `2^64`), and
  appends:
  1. `CpuPinsOf old.cpu pins1` (exact `Cpu::pins` contract on the old CPU),
  2. `cw2 ≡ pins1.write` (discharged via `perform_bus_access`'s `pins_exact` clause and
     `cpu_pins_exact_eq` on `BusOwner::Cpu`, and by irrelevance of `cw2` on all four DMA
     owners),
  3. `CpuClockOf b.0.cpu b.2 b.3 cpu_next` (every `ensures` clause of `Cpu::clock`, thirteen
     components).
  `exec_sem` on `Nes::run_frame` strengthens automatically because `nes_cycle_step` wraps
  `nes_cycle_post`.
- **Pointwise canonical corollary (`nes_cycle_post_to_step_core`)**: exported in
  `crates/nes/specs/Facts.antt` (and re-exported from `Rattle.nes.specs`). Given
  `s : nes_cycle_post old new out_old out_new input`, `ch : CpuHooks`,
  `CpuPinsOf old.cpu (ch.pins old.cpu)`, and `s.2 ≡ ch.clock b.0.cpu b.2 b.3` (pointwise for
  this one cycle, avoiding any vacuous global determinism premise over `CpuClockOf`), it
  concludes:
  1. `core_of new ≡ r.0`
  2. `out_new ≡ r.1`
  3. `new.counters.vblanks ≡ (old.counters.vblanks + r.3) % (2 ^ 64)`
  4. `r.3 < 2 ^ 64`
  5. `new.counters.master ≡ (old.counters.master + cpu_div old.region) % (2 ^ 64)`
  6. `new.counters.cycles ≡ (old.counters.cycles + 1) % (2 ^ 64)`
  7. `new.counters.frames ≡ (old.counters.frames + r.2) % (2 ^ 64)`
  8. `r.2 < 2 ^ 64`
  where `r = nes_step_core_spec ch (core_of old) input out_old`.
- **Output independence**: `ppu_tick_indep_video`, `nes_cycle_body_indep_out`, and
  `output_does_not_steer` are all exported in `crates/nes/specs/Facts.antt` and prove that the
  `Output` buffer passed in never steers the new console state, returned data byte, control
  lines, or frame/vblank deltas.
- **Corollaries of `cycle_sem`**: `keeps_region`, `keeps_rom`, `ram_frame`,
  `master_advances`, `cycles_advances`, `reset_held_is`, `wait_step`, and `progress` all
  follow from `nes_cycle_body` once the component preservation clauses are supplied. (All are
  also kept proved directly on `Nes::cycle`.)

### R1 field-by-field mapping (`crates/lift/specs/R1.antt`)

| R1 field | Exported proof(s) in `Rattle.nes.specs.Facts` | Notes / open hypotheses |
|---|---|---|
| `initial` | `power_on_implies_r1_ready` (plus `Nes::power_on` `ok_state`, `Counters::zero` `sem`) | Conditional on `CpuPowerOnSpec` and `CartNewNromSpec`. |
| `writes` | `r1_ram_write_matches_granted`, `dma_cpu_owner_implies_write_cpu_owner`, `ram_unchanged_on_dma_cycle` (plus `ram_cycle_frame`) | `Nes::cycle` now proves `cw2 ≡ pins1.write` via `cpu_pins_exact_eq`. |
| `memory` | `r1_memory_view`, `cpu_read_below_2000`, `nrom_16k_mirroring`, `nrom_32k_direct`, `nrom_cart_irq_false` (plus `cpu_read_data_claim`, `keeps_rom`) | Unconditional. |
| `pads` | `r1_pads_view`, `joy_read_latch_bits` | Unconditional. Bits 1–4 are `0`, bits 5–7 come from `nes.bus`, bit 0 matches `pads` (strobe high) or `shift` (strobe low). |
| `sampling` | `ports_write_put_delays_out_strobe`, `ports_write_get_propagates_out_strobe`, `ports_write_low_put_then_get_samples_next_pads` | Unconditional. PUT (`odd_cycle = false`) delays `out_strobe` propagation until the following GET (`odd_cycle = true`). |
| `gap` | `ntsc_min_cycles_per_frame`, `ntsc_min_cycles_per_frame_with_dma`, `ntsc_no_prerender_before_dots`, `ntsc_min_cycles_per_prerender` | `ntsc_no_prerender_before_dots` uses beam-valid `NtscPreRenderStepValid` over `iter_ppu_cv`. |
| `preserves` | `console_preserves_clock_ntsc`, `console_preserves_ports_oe`, `console_preserves_nrom_board_direct`, `console_preserves_nrom_board` | `console_preserves_nrom_board_direct` is unconditional (`cart_cpu_clock` leaves `Board.Nrom` unchanged; `CartClockKeepsBoard` is false on MMC1/MMC3). |
| `ports` | `ports_read_when_strobe_high`, `ports_read_when_strobe_low`, `ports_read_strobe_reloads`, `ports_read_release_shifts`, `ports_contiguous_read_no_shift`, `pads_only_via_ports_read`, `pads_only_via_ports_write` | Unconditional. |
| `dma` | `dma_hold_bounds` (`oam_dma_put_513`, `oam_dma_get_514`, `dmc_load_hold_3`, `dmc_reload_hold_4`, `dmc_abort_hold_1`), `dmc_silent_*_preserved` | Unconditional. |
| `ticks` (console part) | `run_frame_exec_matches_iter`, `instruction_window_cycles_bound` (plus `Nes::run_frame` `exec_sem`) | Unconditional. |

### Beam hypotheses status and wanted from other crates

**Discharged or restated in `proof-nes8`:**
- `PpuTickStepHyp` → replaced by beam-valid pointwise **`PpuTickStepValid`** over actual
  `ppu_tick p c vid` with `PpuBeamValid p = (p.scanline < lines_for p.region) × (p.dot < 341)`
  and `PpuBeamValid p'` preserved (`iter_ppu_cv` allows `(Cart, Video)` to vary per dot).
  On executable calls, `Ppu::tick` already exports `ensures step` and `Ppu` carries ghosts
  `scanline_ok` / `dot_ok`.
- `NtscPreRenderStepHyp` → replaced by beam-valid pointwise **`NtscPreRenderStepValid`** over
  actual `ppu_tick p c vid` and `iter_ppu_cv`.
- `CartClockKeepsBoard` → unnecessary for NROM (`console_preserves_nrom_board_direct` proves
  `(cart_cpu_clock c).board ≡ Board.Nrom` directly from `cart_cpu_clock`; the global form is
  false on MMC1/MMC3 because those boards update internal counters).
- `PpuTickKeepsBoard` → `crates/ppu/src/lib.rt` exports `ensures keeps_board` on `Ppu::tick`
  (and `read`/`write`), which allows MMC3 internal state updates while keeping non-MMC3 boards
  (including NROM) literally equal. `PpuTickKeepsBoardSpec` matches that exact predicate.

**Wanted from other crates:**
1. **`crates/ppu`**:
   - Re-export proof terms from `crates/ppu/specs/` (not only `crates/ppu/proofs/Theorems.antt`,
     which is private to `ppu`) for:
     - `PpuTickStep` (discharging `PpuTickStepValid` for pure AnTT callers; plus beam-validity
       preservation `PpuBeamValid p → PpuBeamValid (ppu_tick p c vid).0`).
     - `PpuTickKeepsBoard`, `PpuReadKeepsBoard`, `PpuWriteKeepsBoard` (discharging
       `PpuTickKeepsBoardSpec`).
     - `PpuNmiSemantics` (currently proved in `crates/ppu/proofs/Theorems.antt:3240` but not
       exported from `specs/`).
   - Add and export **`NtscPreRenderStepValid`** on `ppu_tick` (exact step for NTSC `(261, 1)`
     and `dots_to_prerender`, matching `ppu_tick_step`).
   - Add and export **`ppu_tick` video independence**:
     `(p : Ppu) (c : Cart) (v1 v2 : Video) → ((ppu_tick p c v1).0 ≡ (ppu_tick p c v2).0) × ((ppu_tick p c v1).1 ≡ (ppu_tick p c v2).1)`
     so `crates/nes/specs/Facts.antt` does not have to restate `ppu_tick`'s internal branches.
   - Add and export **`reg_write` preserves `frame` and `region`**:
     `(p : Ppu) (reg byte : ℕ) (c : Cart) → ((reg_write p reg byte c).0.frame ≡ p.frame) × ((reg_write p reg byte c).0.region ≡ p.region)`
     so `crates/nes/proofs/Lib.antt` does not have to restate `reg_write_oam_data`'s branches
     (such as PAL's forced OAM refresh window).

### CPU and cartridge contracts available to callers

The successful `devices` clause on `Nes::power_on` fixes every CPU
field to `cpu_power_on` with the two configured magic constants.
It also gives `cart_new rom ≡ Ok nes.cart`. These conclusions use
`Cpu::power_on` and `Cart::new` directly. Mapper zero and nonempty
PRG are still properties of the supplied ROM. Neither follows just
from a successful power-on with an arbitrary cartridge.

`CpuClockOf` carries the `live`, `held` and `extra` clauses at
positions 7, 8 and 9, after its original seven components. These
are the hypotheses used by `ClockFn.cpu_clock_eq_fn`. A held fetch
can see a DMA byte that would be an unofficial instruction if
executed. The guard on the byte applies only to a granted fetch.

Positions 10, 11 and 12 are `unoff`, `batch3` and `jammed`. So a cycle
of the console also promises what the processor does with an opcode
that the 6502's manual doesn't name, if RDY is high and no reset or
interrupt is asked for or pending, and what it does once a JAM has
stopped it, if RDY is high and no reset is asked for. In general it
stays open what such an opcode does while an interrupt is asked for or
pending, or in a write with RDY low: `live` and `rdy_write` ask for an
official one. The clauses `whole` of `Nes::cycle` and `Nes::cycle_lines`
leave none of this open; see
[Equal keys, equal futures](#equal-keys-equal-futures).

For the cycles of `cpu::block`, whose opcodes are all official,
[`ClockHolds`](../crates/cpu/specs/ClockHolds.antt) proves these three
from `cpu_clock_fn` like the rest: no byte is an opcode of both kinds,
and where both kinds use the same addressing mode and operation (NOP,
and `SBC` with an immediate operand) both say the same of a cycle.

### Observing the CPU clock

[`nes::watch::frame`](../crates/nes/src/watch.rt) is an opt-in
observer. It calls the same `Nes::cycle` and stops at the first
change to the vblank counter, even if the guard has failed.
[`Walk`](../crates/nes/specs/Walk.antt) records the unfinished
prefix or the first complete frame. Its two conclusions give an
execution unconditionally and a monitored execution on success.
The observer adds no fields to the console or its savestate.

On each cycle the observer checks that Reset is low, the previous
Reset latch is clear and the CPU satisfies the
[sequencer guard](semantics-cpu.md#checking-the-sequencer).
On a possible fetch it steps a copy of the DMA unit with the
current parity and a read. For a fetch the pin contract guarantees
this direction. Only if the CPU owns this cycle is the returned
internal bus interpreted as an opcode.

[`WatchData.retain`](../crates/nes/specs/WatchData.antt) ties that
byte to the actual data argument of `Cpu::clock`, including the
late sprite bits on a PPUSTATUS read. It also identifies the
pre-clock CPU through all the intervening bus and device updates.
[`WatchStep.checked`](../crates/nes/specs/WatchStep.antt) then uses
`cpu_pins_eq_fn` and `cpu_clock_eq_fn` on the cycle receipt.
[`Watch.Checks`](../crates/nes/specs/Watch.antt) retains the
fetch observation and that clock equality at every step. Its
`Determinate` component also covers **any** cycle satisfying the
contract from the same console, input and output buffers. This
allows a second replay to use its own witnesses for each call.
[`SameFrame`](../crates/exact/proofs/SameFrame.antt) extends the
argument to different initial output buffers for a whole frame.

[`WatchTests`](../tests/test_nes.py) exercises all 256 opcode bytes
on the final cycle, the same jam opcode before and after a DMA stall,
an unofficial instruction that finishes before the boundary, Reset
and a program using both controllers and both DMA engines. It
compares the entire returned console and the audio and video buffers
with `run_frame` on both acceptance and rejection.

## PAL and Dendy timing & DMA notes (`region2`)

- **Dendy vertical blank start line (`291`, issue #27):** Updated `ppu_no_vblank_before_dots`
  in [`crates/nes/specs/Facts.antt`](../crates/nes/specs/Facts.antt) to split on
  `region_timing p.region` (`241` for PAL, `291` for Dendy) instead of assuming `241` for both.
  Pinned at the console level by [`tests/test_region_timing.py`](../tests/test_region_timing.py)
  (first-vblank and first-NMI CPU cycles after power-on, and CPU cycles from VBL rising to
  pre-render clearing: 20 lines / ~2,273 cycles NTSC, 70 lines / ~7,459 cycles PAL, 20 lines /
  ~2,273 cycles Dendy).
- **Sub-cycle instants for PAL and Dendy (`UNPINNED`, #28 undecided list):**
  [`crates/nes/src/clock.rt`](../crates/nes/src/clock.rt) assumes PAL `(cpu_div=16, ppu_div=5,
  read_at=7, write_at=10, byte_at=7, lines_at=10, flag_at=4)` and Dendy `(cpu_div=15, ppu_div=5,
  read_at=7, write_at=10, byte_at=7, lines_at=10, flag_at=4)`. They follow from NTSC's and the shape of each CPU's clock. Only
  PAL's time from `flag_at` to the change of greyscale is pinned, to 15 or 16, by `nmi_sync/demo_pal.nes`
  ([pinning.md](pinning.md#pal-and-the-dendy)).
- **When a board takes a write (`access_at` in [`crates/nes/src/lib.rt`](../crates/nes/src/lib.rt)
  and [`CpuView.antt`](../crates/nes/specs/CpuView.antt); `UNPINNED`):** "For both reads and writes,
  data is only guaranteed or required to be valid at the falling edge of this signal"
  ([Cartridge_connector](https://www.nesdev.org/wiki/Cartridge_connector)), which is M2, and M2's
  fall ends the cycle. A CPU write to `$4020` or above therefore happens after the dots up to
  `lines_at`, and what the PPU reads in a dot that ends sooner than some 140 ns after the fall, the
  time that a memory needs to answer, still comes from the old bank.
  `test_a_board_takes_a_write_when_m2_falls` in
  [`tests/test_clock_edges.py`](../tests/test_clock_edges.py) pins the first dot with the new bank
  in all four positions of the clocks, but its expected picture comes from this argument and not from
  a console: the instant could be up to two master clocks later.
  The PPU's edges on A12 up to `lines_at` now come before a write that turns a board's interrupt off
  or reloads its counter. Reads of a board still happen at `read_at`, and IRQ is sampled after the
  write: whether a write that acknowledges an interrupt is in time for the sample of its own cycle
  is not known.
- **DMA on the PAL console's 2A07 (#28 item 5):** the chip can be halted at the fetch of an opcode only.
  That was [measured](https://forums.nesdev.org/viewtopic.php?p=300927) on a PAL chip's bus and is
  [explained](https://forums.nesdev.org/viewtopic.php?p=300912) by the core's SYNC line in the place of R/W.
  It is why DMA on PAL doesn't repeat reads of `$2002`, `$2007`, `$4015`, `$4016` and `$4017`
  ([DMA#Register_conflicts](https://www.nesdev.org/wiki/DMA#Register_conflicts)). The rule and what is
  `UNPINNED` about it are under [Which cycles DMA can halt](#which-cycles-dma-can-halt).
- **Dendy clone `swapped_duty` on `PowerOn`:** `Apu::swapped_duty` and
  `Apu::power_on_with_swapped_duty` are implemented and proved in `crates/apu` (see
  [semantics-apu.md](semantics-apu.md)); exposing a `swapped_duty` field on `nes::PowerOn`
  also requires updating the struct literals in `src/run.rt:502` and
  `tools/statecheck/src/main.rt:156`.

## PPUCTRL dot-257 bit-0 race (`ppurace`)

Hardware references:
[`PPU_registers#Bit_0_race_condition`](https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition),
[`PPU_scrolling#At_dot_257_of_each_scanline`](https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline).

- In `Nes::write` (`crates/nes/src/lib.rt`), the console captures `let prev_bus = self.bus;`
  *before* writing `self.bus = data;`. For PPU register writes (`$2000-$3FFF`) it hands the PPU that
  byte and the write's `Moment` (`clock::moment`, `ppu_moment` in
  [`Clock.antt`](../crates/nes/specs/Clock.antt)): where among the dots M2 rises, where the CPU's own
  byte arrives and where M2 falls. A dot that ends between the first two sees `prev_bus`. That
  happens in one of the four positions of the clocks, the default one. The two instants come from the
  2C02's netlist with a console's delay between the chips ([pinning.md](pinning.md)).
- `PpuBusHooks.ppu_write` (`MemoryMap.antt`) now takes
  `Ppu → ℕ → ℕ → ℕ → Moment → Cart → (Ppu × Cart)`, and `ppu_bus_hooks` (`NesCycle.antt`) binds it
  to `reg_write_with_bus`. All `crates/nes` specs and proofs (`MemoryMap`, `NesCycle`, `Facts`,
  `Range`, `proofs/Lib`) are updated accordingly.
- Because `prev_bus` is the pre-write CPU data bus (`nes.bus`), absolute `STA $2000` passes
  `$20` (even -> glitches in alignment 0), `STA $2100` passes `$21` (odd -> never glitches),
  and indexed stores (`STA $1FF0,X`, `STA $2100,X`, `STA ($00),Y`) pass the byte returned by
  their cycle-4/5 dummy read. Tested by [`tests/test_ppuctrl_257.py`](../tests/test_ppuctrl_257.py)
  (the one cell that glitches is alignment 0; which of the consoles' positions blargg saw it in is
  not in the post, so the numbering stays `UNPINNED`).
