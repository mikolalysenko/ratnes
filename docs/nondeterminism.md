# What hardware leaves to chance

Two consoles, or one console switched on twice, do not behave identically. ratnes never hides such
a difference behind a constant or a random number: each is a field of `PowerOn` in
[`crates/nes/src/lib.rt`](../crates/nes/src/lib.rt), and a run is a function of its ROM, its
`PowerOn` and its inputs.

| Parameter | What varies on hardware | Default | Who needs to care |
|---|---|---|---|
| `ram` | The contents of the 2 KiB of RAM at power-on | All zero | Games that read RAM before writing it, RNG seeding, movie sync |
| `alignment` | The phase between the CPU's and the PPU's clock dividers, fixed at power-on | 0 | Anything timed to the dot: sprite 0 hit races, NMI at the edge of vblank |

To add one: add the field with a default that matches the commonest console, add a row here with a
link to the evidence, and never read host state (time, randomness, the environment) to fill it.

Known gaps, to be turned into parameters as each part is written: the unstable opcodes' "magic"
constants, the PPU's power-on register state and warm-up period, OAM and palette contents at
power-on, open bus decay, and the DMC's interaction with controller reads.
