# APU Formal Semantics (`crates/apu`)

The base functional specification, CPU-observability non-interference proof, and savestate
codec proofs for `crates/apu` are documented in [semantics.md](semantics.md). This page
records the PAL and Dendy clone additions (`region2`, issue #28).

## Many cycles at once (`apu::many`)

[crates/apu/src/many.rt](../crates/apu/src/many.rt) runs the chip for a whole stretch of CPU
cycles without going through them one at a time. `Apu::clock` stays the reference:

- `many::advance(apu, n)` ensures `apu.new ≡ specs.apu_clocks n apu.old`, which is `apu_clock`
  repeated `n` times. It holds for every state and every `n`, with no condition on either.
- `many::quiet(apu)` gives a number of cycles in which the interrupt line, the DMC's request for a
  byte and its sample buffer are proved to stay as they are (`specs.Quiet`). A caller that lets the
  CPU run ahead needs exactly that.

The laws that other crates may import are in
[crates/apu/specs/Many.antt](../crates/apu/specs/Many.antt): how stretches add up
(`apu_clocks-add`), when the interrupt line rises (`irq-steady`, `irq-rises`) and when the DMC asks
for a byte (`request-steady`, `request-comes`). `crates/quick` calls `many`.

## Latches between the CPU and the channels (`Apu::settle`)

A write to a channel's register goes into a `_pending` field, and `settle`, at the end of each cycle, moves it to where the
frame counter's clocks see it. On PUT cycles `settle` also opens the output latches of the pulse channels and the noise (`gate`).
So `apu_clock` reads: the triangle's and the DMC's timers, the frame counter with its quarter and half frame clocks, on GET cycles the
timers of the pulses and the noise, and then `apu_settle`. The rules and their source are in [pinning.md](pinning.md) ("When a channel
starts and stops").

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
  - `Pulse::is_open(&self, swapped_duty: bool)` in [crates/apu/src/pulse.rt](../crates/apu/src/pulse.rt) says
    whether the wave is at its high level, and `Pulse::settle` latches it for the output. Their specifications are
    `effective_duty`, `pulse_is_open` and `pulse_settle` in
    [crates/apu/specs/Pulse.antt](../crates/apu/specs/Pulse.antt), and `apu_power_on_swapped` and
    `apu_settle` in [crates/apu/specs/Apu.antt](../crates/apu/specs/Apu.antt).
  - Carried `swapped_duty` through the APU savestate and search-key codec
    ([crates/apu/src/state.rt](../crates/apu/src/state.rt),
    [crates/apu/specs/StateCodec.antt](../crates/apu/specs/StateCodec.antt),
    [crates/apu/proofs/StateCodec.antt](../crates/apu/proofs/StateCodec.antt)), preserving
    full round-trip (`decode-encode-apu-exact`) and key injectivity (`key-injective`).
- **Theorems proved in [crates/apu/proofs/Observability.antt](../crates/apu/proofs/Observability.antt):**
  - `swapped-duty-pattern`: for every `Pulse`, `swapped_duty = true` maps duty `0 -> 0`,
    `1 -> 2`, `2 -> 1`, `3 -> 3` in `pulse_is_open`.
  - `swapped-duty-unobservable`: `apu_power_on_swapped pal true` and
    `apu_power_on_swapped pal false` are `ObsEq`, so `swapped_duty` never alters `apu_irq`,
    `apu_dmc_request`, or `$4015` status under any finite sequence of `ApuEvent`s.
- **Power-on clock phase (`Apu::power_on_with_phase`):** "At power-on, whether the first CPU
  cycle is get or put is random" ([DMA](https://www.nesdev.org/wiki/DMA)).
  `power_on_with_phase(pal, swapped_duty, get_first)` ensures
  `result ≡ specs.apu_power_on_phase pal swapped_duty get_first`, which is
  `apu_power_on_swapped pal swapped_duty` when `get_first` is false and that state clocked once
  (`apu_clock`) when it is true, so every APU-clocked unit keeps its phase against GET and PUT.
  `Apu::power_on` and its ensures are unchanged. `nes::PowerOn::get_first` selects it.
- Use `--swap-duty` with `run`, `pipe` or `apucheck`. The setting is independent of
  the timing region. A Dendy stays at the old default unless selected explicitly,
  since both wirings are documented for CPUs sold under the same label.

## Original Famicom APU

The [letterless 2A03](https://www.nesdev.org/wiki/CPU_variants) used two
circuits which changed on the 2A03E. Use both options together for those
features, or separately for chips that have only one of them.

- `--early-noise` ignores bit 7 of `$400E`. The [feedback](https://www.nesdev.org/wiki/APU_Noise)
  always comes from bits 0 and 1, and the interval at index 15 is 2046 CPU
  cycles. `Noise.antt` checks both properties. The same tap and period are
  used by `many::advance` and `held::record`.
- `--keep-frame-phase` leaves the [frame LFSR](https://www.nesdev.org/wiki/CPU_power_up_state)
  in place on reset. A write to `$4017` still restarts it. `Frame.antt` proves
  that the position is preserved for either parity. Reset clears the IRQ latch
  and leaves a pending `$4017` write in flight. These two details and the
  interval before the first noise shift on a letterless part are UNPINNED.

The [tests](../tests/test_apu_revisions.py) exercise all 16 rates, both
taps, both pulses, both parities of reset and all eight wiring combinations.
The `apucheck` command `batch N` compares every DAC level to a single-cycle
run and checks the final state and codec. The early M2 duty cycle, which affects
the external bus, is outside these options.

## The end of a sample on a Dendy

- **Wiki source:** [CPU_variants](https://www.nesdev.org/wiki/CPU_variants) (under `UA6527P`
  and `UM6561xx-2`): *"DMC status bit is cleared 1 APU cycle later than on RP2A03 CPUs. The
  cause is not known. This changes the timing for DMC DMA implicit-stop glitches (the sample
  must be started 1 APU cycle earlier to trigger the glitches), and it is suspected that it
  delays DMC IRQ by 1 APU cycle."*
- **Measured:** [pictures](https://forums.nesdev.org/viewtopic.php?p=286151#p286151) of four of Fiskbit's
  programs on a UA6527P and on a TA-03NP1. Against an RP2A03, the status bit falls two cycles later, both
  implicit-stop cases come from a sample started two cycles earlier, and an explicit stop is the same.
- **Here:** with `Region::Dendy`, `Dma::end_late` lets `dmc_after_load` count from 5 instead of 3, and
  `$4015` keeps bit 4 while it is 3 or more. One delay gives all four pictures
  (`tests/test_suites_dma.py`), and `tests/test_dendy_sample_end.py` checks it with programs of its own.
- **`UNPINNED`:** the DMC's interrupt, which comes as on an RP2A03; `$4015` read by a DMA in those two
  cycles; and the chips of this kind in consoles that aren't a Dendy (`UM6561`, `T1818P`), which have no
  setting of their own.

## Spec-review findings (issue #22)

- **Difference 1 — Frame IRQ flag with `$4017` inhibit set ([APU_Frame_Counter](https://www.nesdev.org/wiki/APU_Frame_Counter)):**
  - **NTSC (settled):** `frame_step_ntsc` sets `irq_flag = true` on cycles `29828` and `29829`
    even when `irq_inhibit` is set, then sets `irq_flag = !irq_inhibit` on `29830` while
    keeping `apu_irq` gated by `!irq_inhibit`. Pinned by AccuracyCoin `Frame Counter IRQ`
    tests J–M (passing; see [compare-probes.md](compare-probes.md) `p07_frame_irq_inhibit`)
    and `tests/test_apu.py::test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq`.
  - **A second `$4017` write just before or in those cycles:** `frame_raises`, `frame_held_flag` and `drop` in
    `frame_write` say what the new mode and inhibit bit do before the counter restarts; the rule and where it
    comes from are in [pinning.md](pinning.md) ("The cycles between a `$4017` write and its reset").
  - **Power-on and reset on 2A03E and later**. The counter begins at `frame_start = 2` if the CPU's reset sequence begins with a GET cycle, and
    is at 0 one cycle later if it begins with a PUT cycle. A reset leaves the mode and the inhibit bit. `apu_reset` empties the periods and counters of the other
    channels too. The table and where it comes from are in [pinning.md](pinning.md) ("What a reset leaves of the APU").
  - **PAL (`UNPINNED` with inhibit set):** `frame_step_pal` mirrors NTSC on `33252`/`33253`
    /`33254` (checked synthetically in `tests/test_apu22.py`). `pal_apu_tests/07.irq_flag_timing.a`
    only tests `$4017 = $00`, and `03.irq_flag.a` does not probe cycles `33252`/`33253`.
- **A `$4011` write in the cycle in which the output unit moves the level:**
  - [APU_DMC](https://www.nesdev.org/wiki/APU_DMC) says that *"the output level is occasionally not
    changed properly."* The 2A03's transistor netlist gives the rule: six of the seven bits are a counter.
    If it moves in that cycle, it moves on from its old value, and only bit 0 takes the written one. At
    the end of its range it doesn't move, and the written level stays as it is. `dmc_write_level` in
    `crates/apu/specs/Dmc.antt`, `tests/test_apu22.py`.
- **Difference 3 — GET/PUT timer parity ([APU](https://www.nesdev.org/wiki/APU), [DMA](https://www.nesdev.org/wiki/DMA)):**
  - Comments across `crates/apu/src/` and `crates/apu/specs/` now share one convention matching
    `crates/nes/src/dma.rt` and `crates/nes/specs/Ports.antt`: `odd_cycle == false` is PUT
    (even CPU cycle from power-on; `$4017` write delay = 3; deferred `$4015` IRQ clear on
    PUT→GET) and `odd_cycle == true` is GET (odd CPU cycle; `$4017` write delay = 4). The delay
    is that of the counter's reset; the quarter and half frame clocks of a write with bit 7 come
    one cycle before it, on a PUT cycle like every step of the sequence (`frame_clock`).
  - **Pulse and DMC (GET, `odd_cycle == true`):** `dmc_power_on` starts `timer_counter` at the odd
    `dmc_reset_timer = 1023`, so its even-period reloads fall on GET cycles alongside
    `pulse1`/`pulse2`. Reset empties the timer's 9-bit LFSR, and from 0 it takes 512 APU cycles to
    reach its reload state ([chip netlist](https://github.com/emu-russia/breaks/blob/master/HDL/APU/dpcm.v),
    `DPCM_FreqLFSR`). The parity was found by mutating it (then `1`) to `0`, which fails
    AccuracyCoin `Explicit DMA Abort` (`fail 2`), `Implicit DMA Abort` (`fail 2`), and `DMC Reload
    Timing` (`fail 1`). Also checked in
    `tests/test_apu22.py::test_dmc_timer_reloads_on_get_cycles_matching_pulse`.
  - **Noise (GET, from the netlist):** until 2026-12-22 `noise_power_on` had `timer_counter = 0`, which
    reloads on PUT cycles, as a guess. In a switch-level simulation of the 2A03 the noise's shift register moves in
    the same half of the APU cycle as the pulses' sequencers, and reset empties the timer's 11-bit LFSR, which then
    takes 2,048 APU cycles to its reload. So `noise_power_on` and `noise_reset` set `noise_reset_timer = 2047`, in APU
    cycles, the counterpart of `dmc_reset_timer`. No CPU access can see any of this (`Observability.antt`), only the sound output.
  - **Noise shift register at power-on:** all zeros, from which the first clock shifts in a 1
    ([CPU power up state](https://www.nesdev.org/wiki/CPU_power_up_state), from a
    [recording of a console](https://forums.nesdev.org/viewtopic.php?p=172797#p172797)). The noise page's 1 gives
    the same bits from the first clock on, but would keep the channel silent before it.
- **Cosmetic doc anchors:** Updated broken/redirected NESdev URLs in `crates/apu/` comments:
  `APU#Power-up_state` and `APU#After_reset` → `CPU_power_up_state`, `APU#Status_($4015)` →
  `APU#Status`, `APU_Sweep` → `APU_Pulse#Sweep_unit`, and `APU_registers` → `APU#Registers`.
- **`pal_apu_tests` region:** Already fixed in `tests/host_screen.py` (all 10 ROMs run with
  `--region pal` and pass in `tests/expected/onscreen.txt`).
