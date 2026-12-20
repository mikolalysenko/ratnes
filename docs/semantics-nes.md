# Console semantics (`crates/nes`)

This document records the formal specifications and theorems for `crates/nes`, what is proved
directly on the Rattle implementation versus in `specs/`/`proofs/`, and what remains before
`Nes::cycle` has a complete end-to-end AnTT specification.

See [design.md](design.md) for the machine model and [proving.md](proving.md) for proof
conventions.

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
  (`$4016`/`$4017`), and OAM DMA (`$4014`), `cpu_read_spec` / `cpu_write_spec` parameterized only
  over `PpuBusHooks`, and the counter-free cycle factoring (`CoreState`, `core_of`,
  `with_counters`, `same_except_counters`, `cycle_spec`).
- [`crates/nes/specs/Theorems.antt`](../crates/nes/specs/Theorems.antt): statements of all
  console theorems.
- [`crates/nes/proofs/Theorems.antt`](../crates/nes/proofs/Theorems.antt): proofs of those
  theorems.
- [`crates/nes/proofs/Invariants.antt`](../crates/nes/proofs/Invariants.antt): loop invariants
  and decreasing measures for `state-get_u64`, `state-load_console`, `impl-Nes-run_ppu`, and
  `impl-Nes-run_frame`.
- [`crates/nes/proofs/Lib.antt`](../crates/nes/proofs/Lib.antt): `default_tactic = auto` plus
  `impl-Nes-run_ppu-loop-self-preserved` and `impl-Nes-read_external-returns-clause-map_ram`.

## Specified and proved on the implementation (`.rt`)

`crates/nes` is `#![total]` with **zero** `#[partial]` functions (`"nes": 0` in
`tests/test_rules.py`).

### Clock (`clock.rt`)

- `clock::timing` ensures `result ≡ specs.timing_spec region` (plus divider/offset bounds).
- `Clock::power_on` ensures `result ≡ specs.clock_power_on timing alignment` (plus
  `ppu_div ≤ ppu_wait ≤ 2 * ppu_div - 1`).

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

`Nes::cycle` guarantees (with no precondition): `keeps_region`, `keeps_rom`, `master_advances`,
`cycles_advances`, `wait_step`, and `progress`. After `perform_bus_access` and advancing the
PPU to `lines_at`, on a `$2002` read (`is_ppu_status_read`) `Nes::cycle` calls
`refresh_status_sprites` to patch bits 6–5 (sprite 0 hit and sprite overflow) of the returned
data byte, `bus`, `ppu.io_latch` (resetting `latch_age[5..=6]`), and `internal_bus` /
`dma.oam_latch` with the flags as they stand at `lines_at`. `cpu_read_spec` models the bus
read itself (at `read_at`) and leaves this late-cycle `$2002` sprite-flag patch to the future
step-level `cycle` specification. `Nes::run_frame` is total for every `Nes` state and ensures
`keeps_rom`.

## Theorems in `crates/nes/specs/Theorems.antt`

All 19 theorems are stated and proved in `crates/nes/proofs/Theorems.antt`:

### Clock
- `NtscSteadyThreeDots`: for `1 ≤ w ≤ 4`, `dots_in_cycle Ntsc w ≡ 3` and `next_wait Ntsc w ≡ w`.
- `PalFiveCyclesSixteenDots`: for `1 ≤ w ≤ 5`, `cycle_clock_run Pal w 5 ≡ (16, w)`.
- `DendySteadyThreeDots`: for `1 ≤ w ≤ 5`, `dots_in_cycle Dendy w ≡ 3` and `next_wait Dendy w ≡ w`.
- `AlignmentShiftsDotOffsets`: `dot_offsets_from (w + s) step (lim + s) fuel ≡ map (λ x. x + s) (dot_offsets_from w step lim fuel)`.
- `AlignmentShiftsPowerOn`: power-on `alignment` shifts the `k`-th dot completion master clock by `alignment % ppu_div r`.
- `TimingInstantsOrdered`: for every region, `read_at < write_at < lines_at < cpu_div`.

### Controller ports
- `PortsReadStrobeReloads`: when `out_strobe ≡ true`, reading reloads `shift = pads` and returns `pads[port] & 1`.
- `PortsReadReleaseShifts`: when `out_strobe ≡ false` and `oe ≡ 0`, reading and releasing `port` returns `shift[port] & 1` and shifts `(shift[port] / 2) | 128`.
- `PortsContiguousReadNoShift`: holding `/OE` low across contiguous reads does not shift `shift`.
- `PadsOnlyViaPortsRead`: `cpu_read_spec` ignores `pads` at every address except `$4016` and `$4017`.
- `PadsOnlyViaPortsWrite`: `cpu_write_spec` ignores `pads` at every address (including `$4016`).

### DMA
- `OamDmaPut513`: starting from idle DMC on a PUT cycle (`odd = false`), `dma_start_oam` runs for **513** cycles, copies `page_bytes mem page 0 256` in order, and ends idle (`oam_active = false`, `oam_pending = false`, `oam_offset = 0`).
- `OamDmaGet514`: starting from idle DMC on a GET cycle (`odd = true`), `dma_start_oam` runs for **514** cycles with the same copy and post-state.

### Memory map and counters
- `RamMirroring`: for `k < 4`, `off < 2048`, `decode_cpu_read` / `decode_cpu_write` map `k * 2048 + off` to `Ram off`.
- `PpuMirroring`: for `k < 1024`, `off < 8`, `decode_cpu_read` / `decode_cpu_write` map `8192 + k * 8 + off` to `PpuReg off`.
- `CpuWriteBelow2000`: writing below `$2000` updates only `bus`, `internal_bus`, and `ram[addr % 2048]`.
- `CpuWriteBelow2000PreservesOtherRam`: every index `i ≠ addr % 2048` is unchanged.
- `CpuReadBelow2000`: reading below `$2000` returns `(ram[addr % 2048], 0)` and updates only `bus`.
- `CountersDoNotSteer`: over `cycle_spec`, two consoles equal except in `counters` remain equal except in `counters` and produce identical output.

## What `Nes::cycle` still waits for

Every console-owned part (`clock`, `ports`, `dma`), the cartridge (`crates/cart`), and the APU
(`crates/apu`) now have complete deterministic functional contracts. Completing an end-to-end
specification of `Nes::cycle` (and the full bus without `PpuBusHooks`, plus `CountersDoNotSteer`
directly on `Nes::cycle`) waits only for:

1. **`crates/cpu`**: functional `ensures` contracts on `Cpu::{pins, clock}` (in progress separately).
2. **`crates/ppu`**: functional `ensures` contracts on `Ppu::{tick, read, write, reset, nmi}` (not yet started).
3. **Final composition in `crates/nes`**: plug those two into `cpu_read_spec`, `cpu_write_spec`, `run_ppu`, `perform_bus_access`, and `cycle_spec` (including the late-cycle `$2002` `refresh_status_sprites` patch), and discharge the refinement theorem for `Nes::cycle`.
