# What hardware leaves to chance

Two consoles, or one console switched on twice, do not behave identically. ratnes never hides such
a difference behind a constant or a random number: each is a field of `PowerOn` in
[`crates/nes/src/lib.rt`](../crates/nes/src/lib.rt), and a run is a function of its ROM, its
`PowerOn` and its inputs.

| Parameter | What varies on hardware | Default | Who needs to care |
|---|---|---|---|
| `ram` | The contents of the 2 KiB of RAM at power-on | All zero | Games that read RAM before writing it, RNG seeding, movie sync |
| `alignment` | The phase between the CPU's and the PPU's clock dividers, fixed at power-on | 0 | Anything timed to the dot: sprite 0 hit races, NMI at the edge of vblank |
| `ane_magic` | The constant that the unstable opcode ANE (`$8B`) ORs into A, which depends on the chip and its temperature | `$EE`, the value in the recorded traces (not pinned on a console) | Code that runs data as instructions, which is what arbitrary code execution does |
| `lxa_magic` | The same for LXA (`$AB`) | `$FF`, with which blargg's `instr_test-v5` passes; the recorded traces show `$EE` | The same |

Parameters of single chips sit beside the chip's other state and are set by its `power_on`:

| Field | What varies on hardware | Default |
|---|---|---|
| `Ppu::power_on_oam`, `Ppu::power_on_palette` | Sprite and palette memory at power-on | All zero |
| `Ppu::latch_decay_dots` | How long an undriven bit of the PPU's I/O latch holds its value | About 600 ms (UNPINNED) |
| `Ppu::warmup_enabled` | Whether the PPU ignores some register writes until the end of its first frame, which depends on the chip revision | Yes |
| MMC3's revision (`crates/cart/src/board/mmc3.rt`) | Whether the IRQ counter fires when it is reloaded with zero | The later Sharp behaviour |

To add one: add the field with a default that matches the commonest console, add a row here with a
link to the evidence, and never read host state (time, randomness, the environment) to fill it.

Known gaps, to be turned into parameters as each part is written: per-bit decay of the open bus
latches, the PPU's and APU's own alignment to the CPU clock at reset, and CPU/APU revision
differences that ratnes currently fixes to the commonest NTSC console:
- Controller `/OE` deduplication (`$4016`/`$4017` consecutive reads clock once, matching US NES /
  AV Famicom rather than Famicom).
- DMC load DMA delay of 2 APU cycles (common revision, vs. 3 APU cycles on rare revisions).
- DMC implicit abort behaviour (post-mid-1990 2A03G/H, vs. pre-mid-1990 revisions).
- `SH*` (`$93`/`$9B`/`$9C`/`$9E`/`$9F`) high-byte corruption formula (AND with `A & X & (H + 1)`).
- `$4016`/`$4017` open-bus upper 3 bits (bits 7–5 open bus, bits 4–0 driven).
