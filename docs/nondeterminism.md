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
| `unexpected_dmc_reload` | Whether an implicit DMC stop in the same APU cycle as a load DMA triggers an unexpected 4-cycle reload DMA ([`DMA`](https://www.nesdev.org/wiki/DMA)): post-mid-1990 RP2A03G/H do; earlier revisions do not | `true` (post-mid-1990; matches AccuracyCoin `Implicit Abort Behavior 1`) | Cycle-exact DMC DMA code and AccuracyCoin `Implicit DMA Abort` |

Parameters of single chips sit beside the chip's other state and are set by its `power_on`:

| Field | What varies on hardware | Default |
|---|---|---|
| `Ppu::power_on_oam`, `Ppu::power_on_palette` | Sprite and palette memory at power-on | All zero |
| `Ppu::power_on_vblank`, `Ppu::power_on_sprite_overflow` | Initial `$2002` vertical-blank (bit 7) and sprite-overflow (bit 5) flags at power-on; undefined on hardware and often set ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)). Set via `Ppu::power_on_with_flags`; not yet exposed on `nes::PowerOn`. | `false`, `false` |
| `Ppu::latch_decay_dots` | How long an undriven bit of the PPU's I/O latch holds its value | About 600 ms (UNPINNED) |
| `Ppu::warmup_enabled` | Whether the PPU ignores some register writes until the end of its first frame, which depends on the chip revision | Yes |
| `Ppu::oam_prerender_copy` | Whether rendering starting on pre-render dot 0 with `OAMADDR >= 8` copies the 8-byte row at `OAMADDR & $F8` over `OAM[0..8]` ([`PPU_registers#OAMADDR_precautions`](https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions), [`Errata#Video`](https://www.nesdev.org/wiki/Errata#Video)): occurs on 2C02C/E/G/H (NTSC) and UA6538 (Dendy), not on 2C07 (PAL), 2C02 letterless/A/B/D, or 2C03/2C04/2C05. Not yet exposed via `nes::PowerOn` or CLI alongside `--board-revision`. | `true` on NTSC/Dendy (`!forced_oam_refresh`); `false` on PAL |
| `ResetWiring` (`Ppu::reset_for`) | How console `/RST` is wired to the PPU ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)): `FrontLoader` (NES-001) restarts the PPU at `(0, 0)` while preserving `vblank` and `vblanks`; `Ignored` (Famicom / NES-101 top-loader) does not reach the PPU at all. Legacy `Ppu::reset` is still called by `Nes::cycle` until `nes::PowerOn` wires `reset_wiring`. | `FrontLoader` (pending `crates/nes` wiring) |
| `Mmc3::revision` (`crates/cart/src/board/mmc3.rt`) | Which MMC3-family chip is on the board: Sharp MMC3B/C (`sharp-b`, IRQ on every reload to 0), Sharp MMC3A / NEC MMC3 (`alt`, IRQ only on non-zero → 0 or `$C001` reload), or Nintendo MMC6 (`mmc6`, 1 KiB internal RAM protection + Sharp IRQ). Chosen from the NES 2.0 submapper (1 = `mmc6`, 4 = `alt`, otherwise `sharp-b`) when declared, or via `ratnes run --board-revision NAME` (`sharp-b`, `alt`, `mmc6`). Note: `.rnm` movie headers do not yet carry this field. | `sharp-b` (the later Sharp behaviour) |
| `Apu::swapped_duty` (`crates/apu/src/lib.rt`) | Clone CPU quirk on UMC UA6527 / UA6527P / UA6540: swaps pulse duty cycles 1 (25%) and 2 (50%), leaving 0 (12.5%) and 3 (25% negated) unchanged ([`APU_Pulse`](https://www.nesdev.org/wiki/APU_Pulse), [`CPU_variants`](https://www.nesdev.org/wiki/CPU_variants)). Set via `Apu::power_on_with_swapped_duty`; not yet exposed on `nes::PowerOn`. | `false` (Ricoh 2A03 / 2A07) |
| `region` (`crates/cart/src/lib.rt`, `Nes::region`) | Console TV system and clock dividers (`ntsc`, `pal`, or `dendy`). Taken from `--region` if given, else from the movie's `region` header when the ROM header does not explicitly state one (disagreements with an explicit header are refused), else from the ROM header. Dendy `vblank_start_line` is `291` (240 visible, 51 post-render, 20 vblank, 1 pre-render; [`Cycle_reference_chart`](https://www.nesdev.org/wiki/Cycle_reference_chart), pinned by `tests/test_ppu_regions.py` and `tests/test_region_timing.py`). PAL/Dendy details kept `UNPINNED`: sub-cycle instants (`read_at`/`write_at`/`lines_at` in `crates/nes/src/clock.rt`), exact 3-dot `$2002` VBL/NMI suppression window width (assumed equal to NTSC on both), PAL 2A07 DMC DMA dummy-read mechanism and register-conflict suppression (currently uses 2A03 behaviour in all regions; [`DMA#Register_conflicts`](https://www.nesdev.org/wiki/DMA#Register_conflicts)), PAL 2C07 forced OAM refresh dot parity / dot-340 edge / `$2004` read & write glitch on scanlines `265..=310`, mid-screen OAM corruption on the 2C07 (assumed same `oam_corrupt_pending` rule as 2C02), pre-render line `311` sprite row comparator (assumed `311 & 0xFF = 55` mirroring NTSC `261 & 0xFF = 5`), PAL/Dendy 252×239 black border crop, and warm-up end instant (~1 scanline late on all regions vs `PPU_power_up_state`). | `ntsc` (for untagged/dirty iNES 1.0 and multi-region NES 2.0) |

To add one: add the field with a default that matches the commonest console, add a row here with a
link to the evidence, and never read host state (time, randomness, the environment) to fill it.

Known gaps, to be turned into parameters as each part is written: per-bit decay of the open bus
latches, the PPU's and APU's own alignment to the CPU clock at reset, and CPU/APU revision
differences that ratnes currently fixes to the commonest NTSC console:
- Controller `/OE` deduplication (`$4016`/`$4017` consecutive reads clock once, matching US NES /
  AV Famicom rather than Famicom).
- DMC load DMA delay of 2 APU cycles (common revision, vs. 3 APU cycles on rare revisions).
- `SH*` (`$93`/`$9B`/`$9C`/`$9E`/`$9F`) high-byte corruption formula (AND with `A & X & (H + 1)`).
- `$4016`/`$4017` open-bus upper 3 bits (bits 7–5 open bus, bits 4–0 driven).
- Dendy clone UA6527P / UM6561xx-2 DMC status bit cleared 1 APU cycle later than on RP2A03
  ([`CPU_variants`](https://www.nesdev.org/wiki/CPU_variants): cause is not known and DMC IRQ
  delay is only suspected; `UNPINNED`, currently follows RP2A03).
