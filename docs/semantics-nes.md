# Console semantics (`crates/nes`)

This document records the formal specifications and theorems proved for `crates/nes`, what is
already proved directly on the Rattle implementation versus against parametric specs, and what
remains before the whole `Nes::cycle` transition has a single end-to-end AnTT specification.

See [design.md](design.md) for the machine model and [proving.md](proving.md) for proof
conventions.

## Files

- [`crates/nes/specs/Clock.antt`](../crates/nes/specs/Clock.antt): `cpu_div`, `ppu_div`, and
  re-exports of `dots_to_vblank` and `frame_dots` from `Rattle.ppu.specs`.
- [`crates/nes/specs/MemoryMap.antt`](../crates/nes/specs/MemoryMap.antt): the 2A03 CPU bus
  decoder (`BusTarget`, `decode_external`, `decode_cpu_read`, `decode_cpu_write`), concrete
  RAM/open-bus/cartridge bus helpers, parametric `cpu_read_spec` / `cpu_write_spec`, and the
  counter-free cycle factoring (`CoreState`, `core_of`, `with_counters`, `same_except_counters`,
  `cycle_spec`).
- [`crates/nes/specs/Theorems.antt`](../crates/nes/specs/Theorems.antt): statements of the
  console theorems.
- [`crates/nes/proofs/Theorems.antt`](../crates/nes/proofs/Theorems.antt): proofs of those
  theorems.
- [`crates/nes/proofs/Invariants.antt`](../crates/nes/proofs/Invariants.antt): loop invariants
  and decreasing measures for `state-get_u64`, `state-load_console`, `impl-Nes-run_ppu`, and
  `impl-Nes-run_frame`.
- [`crates/nes/proofs/Lib.antt`](../crates/nes/proofs/Lib.antt): `default_tactic = auto` plus
  `impl-Nes-run_ppu-loop-self-preserved` and `impl-Nes-read_external-returns-clause-map_ram`.

## What is specified and proved on the implementation (`.rt`)

`crates/nes` is `#![total]` with **zero** `#[partial]` functions (`"nes": 0` in
`tests/test_rules.py`).

### ROM immutability (`keeps_rom`)

- `crates/cart/src/lib.rt`: `Cart::cpu_write`, `ppu_read`, `ppu_write`, `ppu_addr`, and
  `cpu_clock` ensure `self.new.rom ≡ self.old.rom` (`cpu_read` already ensures
  `self.new ≡ self.old`).
- `crates/ppu/src/{lib,background,registers,sprites}.rt`: every PPU function taking
  `cart: &mut Cart` (17 functions, including `Ppu::tick`, `Ppu::read`, `Ppu::write`) ensures
  `cart.new.rom ≡ cart.old.rom`.
- `crates/nes/src/lib.rt`: `run_ppu`, `perform_bus_access`, `read_external`, `read_cpu`,
  `read_dma_bus`, `write`, `Nes::cycle`, and `Nes::run_frame` all ensure
  `self.new.cart.rom ≡ self.old.cart.rom`.

### `Nes::cycle` and `Nes::run_frame`

`Nes::cycle` guarantees (with no precondition on the console state):
- `keeps_region`: `(self.new.region ≡ self.old.region) × (self.new.ppu.region ≡ self.old.ppu.region)`
- `keeps_rom`: `self.new.cart.rom ≡ self.old.cart.rom`
- `master_advances`: `self.new.counters.master ≡ (self.old.counters.master + specs.cpu_div self.old.region) % 2 ^ 64`
- `cycles_advances`: `self.new.counters.cycles ≡ (self.old.counters.cycles + 1) % 2 ^ 64`
- `wait_step`: if `cpu_div < old.clock.ppu_wait`, `new.clock.ppu_wait ≡ old.clock.ppu_wait - cpu_div`; otherwise `1 ≤ new.clock.ppu_wait ≤ ppu_div`
- `progress`: either `counters.vblanks` changes, or it stays equal and `dots_to_vblank` does not increase (and strictly decreases whenever `old.clock.ppu_wait ≤ cpu_div`).

`Nes::run_frame` is total for every `Nes` state (no precondition), using the lexicographic
measure `cond (eqb counters.vblanks frame) ((ppu_wait - cpu_div) * frame_dots + dots_to_vblank + 1) 0`,
and ensures `keeps_rom`.

### CPU memory map (https://www.nesdev.org/wiki/CPU_memory_map)

Address decoding covers:
- `$0000-$1FFF` (`addr < 8192`): internal 2 KiB RAM, mirrored at `addr % 2048` (`Ram`).
- `$2000-$3FFF` (`8192 ≤ addr < 16384`): 8 PPU registers, mirrored at `addr & 7` (`PpuReg`).
- `$4014`: OAM DMA page register (`OamDma`).
- `$4015`: internal APU status / DMC control (`ApuStatus`; reads leave external `bus` unchanged).
- `$4016` / `$4017`: controller ports 0 / 1 (`JoyPort`; `$4017` writes go to `ApuReg`).
- `$4000-$4013`: APU channel registers (`ApuReg` on write; external open bus on read).
- `$4018-$401F`: unmapped test space (`OpenBus`).
- `$4020-$FFFF` (`16416 ≤ addr`): cartridge space (`CartSpace`; `None` from `cart_cpu_read`
  returns `self.bus`).

Directly proved on `crates/nes/src/lib.rt`:
- `read_external`: `map_ram`, `map_open_bus`, `map_cart`, `keeps_pos`, `keeps_rom`.
- `read_cpu`: `map_ram` (returns `(ram[addr % 2048], 0)` and sets only `bus`), `map_open_bus`
  (excludes `$4015`/`$4016`/`$4017`), `map_cart`, `keeps_pos`, `keeps_rom`.
- `write`: `map_ram` (updates only `ram[addr % 2048]`, `bus`, and `internal_bus`), `map_open_bus`
  (`$4018-$401F` updates only `bus` and `internal_bus`), `map_cart` (uses `cart_cpu_write`),
  `keeps_pos`, `keeps_rom`.
- `perform_bus_access`, `read_dma_bus`: `keeps_pos` (including `self.new.counters ≡ self.old.counters`)
  and `keeps_rom`.
- `run_ppu`: `keeps_counters` for `master` and `cycles`, and `counters_delta` showing `frames`
  and `vblanks` only change by the wrapping delta of `ppu.frame` and `ppu.vblanks`.

## Theorems in `crates/nes/specs/Theorems.antt`

All six are proved in `crates/nes/proofs/Theorems.antt`:

- `RamMirroring`: for `k < 4` and `off < 2048`, `decode_cpu_read (k * 2048 + off) ≡ Ram off`
  and `decode_cpu_write (k * 2048 + off) ≡ Ram off`.
- `PpuMirroring`: for `k < 1024` and `off < 8`, `decode_cpu_read (8192 + k * 8 + off) ≡ PpuReg off`
  and `decode_cpu_write (8192 + k * 8 + off) ≡ PpuReg off`.
- `CpuWriteBelow2000`: for `addr < 8192`, `cpu_write_spec h nes addr byte pads` equals
  `record nes { bus = byte; internal_bus = byte; ram = set nes.ram (addr % 2048) byte }`.
- `CpuWriteBelow2000PreservesOtherRam`: for `addr < 8192` and `i ≠ addr % 2048`,
  `get_or (cpu_write_spec h nes addr byte pads).ram i 0 ≡ get_or nes.ram i 0`.
- `CpuReadBelow2000`: for `addr < 8192`, `cpu_read_spec h nes addr pads` equals
  `(record nes { bus = get_or nes.ram (addr % 2048) 0 }, get_or nes.ram (addr % 2048) 0, 0)`.
- `CountersDoNotSteer`: for any `h : CycleHooks` and `nes1`, `nes2` with
  `same_except_counters nes1 nes2`, stepping `cycle_spec` gives `same_except_counters r1.0 r2.0`
  and `r1.1 ≡ r2.1`.

## Plan for the rest of `Nes::cycle`

Closing the gap from the parametric specs (`cpu_read_spec`, `cpu_write_spec`, `cycle_spec`) to a
single concrete end-to-end theorem `Nes::cycle ≡ nes_cycle_spec` needs functional `ensures`
contracts from each subsystem, in order:

1. **`crates/nes/src/ports.rt` and `crates/nes/src/dma.rt`** (owned by `crates/nes`):
   specify `Ports::{write, tick, read_port, finish_bus}` and
   `Dma::{step, start_oam, start_dmc_*, note_reload_during_load, finish_*, record_bus, reset}`
   and plug them into `BusHooks` and `CycleHooks`.
2. **`crates/apu`**: functional `ensures` specs on `Apu::{clock, read_status, write, reset, irq,
   dmc_request, dmc_supply, levels}` (needed for `$4000-$4013`, `$4015`, `$4017`, DMC reload/abort
   timing, and audio output equality in `cycle`).
3. **`crates/ppu`**: functional `ensures` specs on `Ppu::{tick, read, write, reset, nmi}` (needed
   for `$2000-$3FFF`, `$2004` OAM writes, video output equality, and proving `run_ppu` matches an
   iterated `ppu_tick` spec).
4. **`crates/cpu`**: functional `ensures` specs on `Cpu::{pins, clock}` (needed to connect
   `cycle` to `cycle_spec` without opaque hooks).
5. **End-to-end `cycle` and `CountersDoNotSteer` on `Nes::cycle`**: once steps 1–4 expose
   deterministic functional specs, prove `Nes::cycle` refines the concrete `cycle_spec`, yielding
   `CountersDoNotSteer` directly on `Nes::cycle` as a corollary (and the full `read_cpu` / `write`
   / `read_dma_bus` / `perform_bus_access` equality theorems).
