# APU Formal Semantics (`crates/apu`)

The base functional specification, CPU-observability non-interference proof, and savestate
codec proofs for `crates/apu` are documented in [semantics.md](semantics.md). This page
records the PAL and Dendy clone additions (`region2`, issue #28).

## Dendy / clone CPU pulse duty swap (`Apu::swapped_duty`)

- **Wiki sources:**
  - [APU_Pulse](https://www.nesdev.org/wiki/APU_Pulse): certain Famiclone CPUs swap the two
    duty-cycle select bits (`$4000`/`$4004` bits 6–7), exchanging duty 1 (25%) and duty 2
    (50%) while leaving duty 0 (12.5%) and duty 3 (25% negated) unchanged.
  - [CPU_variants](https://www.nesdev.org/wiki/CPU_variants): UMC UA6527, UA6527P, and UA6540
    have swapped pulse duty cycles, while TA-03NP1 and UM6561F-2/AF-2 match RP2A03.
- **Implementation & spec:**
  - Added `pub swapped_duty: bool` to `Apu` ([crates/apu/src/lib.rt](../crates/apu/src/lib.rt)),
    defaulting to `false` in `Apu::power_on(pal)`, with
    `Apu::power_on_with_swapped_duty(pal, swapped_duty)` for explicit configuration.
  - Added `Pulse::output_for(&self, swapped_duty: bool)` in
    [crates/apu/src/pulse.rt](../crates/apu/src/pulse.rt) (with `Pulse::output` delegating to
    `output_for(false)`) and mirrored it as `effective_duty` / `pulse_output_for` in
    [crates/apu/specs/Pulse.antt](../crates/apu/specs/Pulse.antt) and `apu_power_on_swapped` /
    `apu_levels` in [crates/apu/specs/Apu.antt](../crates/apu/specs/Apu.antt).
  - Carried `swapped_duty` through the APU savestate and search-key codec
    ([crates/apu/src/state.rt](../crates/apu/src/state.rt),
    [crates/apu/specs/StateCodec.antt](../crates/apu/specs/StateCodec.antt),
    [crates/apu/proofs/StateCodec.antt](../crates/apu/proofs/StateCodec.antt)), preserving
    full round-trip (`decode-encode-apu-exact`) and key injectivity (`key-injective`).
- **Theorems proved in [crates/apu/proofs/Observability.antt](../crates/apu/proofs/Observability.antt):**
  - `swapped-duty-pattern`: for every `Pulse`, `swapped_duty = true` maps duty `0 -> 0`,
    `1 -> 2`, `2 -> 1`, `3 -> 3` definitionally in `pulse_output_for`.
  - `swapped-duty-unobservable`: `apu_power_on_swapped pal true` and
    `apu_power_on_swapped pal false` are `ObsEq`, so `swapped_duty` never alters `apu_irq`,
    `apu_dmc_request`, or `$4015` status under any finite sequence of `ApuEvent`s.
- **Unowned follow-ups needed to expose on `nes::PowerOn` and CLI:**
  - `src/run.rt:502` (`to_nes_power_on`) and `tools/statecheck/src/main.rt:156` construct
    `nes::PowerOn { ... }` as struct literals and must be updated when adding `swapped_duty` to
    `nes::PowerOn`.
  - `tools/apucheck/src/main.rt` has no flag yet to power on `Apu` with `swapped_duty = true`.
  - `docs/savestate-format.md` should note the trailing `swapped_duty: bool` byte in the
    `"APU\0"` section.

## Dendy / clone DMC status bit quirk (`UNPINNED`, not implemented)

- **Wiki source:** [CPU_variants](https://www.nesdev.org/wiki/CPU_variants) (under `UA6527P`
  and `UM6561xx-2`): *"DMC status bit is cleared 1 APU cycle later than on RP2A03 CPUs. The
  cause is not known. This changes the timing for DMC DMA implicit-stop glitches (the sample
  must be started 1 APU cycle earlier to trigger the glitches), and it is suspected that it
  delays DMC IRQ by 1 APU cycle."*
- **Status:** Because NESdev states the hardware cause is unknown and the DMC IRQ effect is
  only suspected, no speculative mechanism is implemented; `crates/apu` retains RP2A03 DMC
  status timing across all regions (`UNPINNED`).
