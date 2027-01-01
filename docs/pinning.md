# Which timing constants the hardware tests actually pin

This file records the results of ±1 mutation experiments run via `tools/prove.sh --test pin`
against the checked executables, the full `nes-test-roms` suite, `AccuracyCoin`, and (after
the merge adding `--region pal`) the ten `pal_apu_tests` ROMs. Each run changed one constant
(plus its matching `specs/` entry when one exists), waited for the hosted job, and restored
the file byte-for-byte before the next run (`git diff --stat` checked to show only
`docs/pinning.md` between runs).

Synthetic unit tests and recorded probes in `tests/test_*.py` do **not** count as pinning a
hardware behaviour; they are listed separately below each hardware result.

Two entries below are about code that is gone since save format 20: `PPUDATA_READ_COOLDOWN_DOTS` and
`ppuaddr_nonrender_delay`. An access to `$2006` or `$2007` outside rendering now ends when it does on
the simulated chips, in each position of the clocks, as one in the picture did before
([semantics-ppu.md](semantics-ppu.md)). `tests/test_clock_edges.py` holds the rows that pin it.

## Summary of tested constants

| Group | File / location | Constant / behaviour | Value | Hardware source cited | One lower | One higher | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `crates/nes/src/clock.rt` | NTSC `read_at` | `5` | None cited (Mesen model) | `3`: fail (9 HW + 1 AC); `4`: pass (`a=0`), fail (`a=1`, 9 HW) | `6`: pass; `8`: fail (8 HW + 11 AC) | **pinned to dot interval** (`[4,7]` at `a=0`, `[5,8]` at `a=1`) |
| 1 | `crates/nes/src/clock.rt` | NTSC `write_at` | `7` | None cited (Mesen model) | `3`: fail (1 HW + 3 AC); `6`: pass (`a=0`); `4`: fail (`a=1`, 2 HW) | `8`: fail (5 HW, `a=0`), pass (`a=1`); `9`: fail (`a=1`, 4 HW) | **pinned to dot interval** (`[4,7]` at `a=0`, `[5,8]` at `a=1`) |
| 1 | `crates/nes/src/clock.rt` | NTSC `lines_at` | `11` | `https://www.nesdev.org/wiki/CPU_interrupts` | `7`: fail (7 HW + 8 AC); `10`: pass (`a=0`); `8`: fail (`a=1`, 9 HW) | `12`: fail (13 HW, `a=0`), pass (`a=1`) | **pinned to dot interval** (`[8,11]` at `a=0`, `[9,12]` at `a=1`) |
| 2 | `crates/ppu/src/lib.rt` | `MASK_RENDER_DELAY_DOTS` | `2` | `https://www.nesdev.org/wiki/PPU_registers#PPUMASK` | `1`: fail (2 HW; 1 synth) | `3`: pass HW (1 synth); `4`: fail (2 AC); `5`: fail (5 AC) | **pinned to range** (`2..=3`) |
| 2 | `crates/ppu/src/lib.rt` | `V_COPY_DELAY_DOTS` | `3` | `https://www.nesdev.org/wiki/PPU_scrolling#Register_controls` | `2`: fail (1 HW; 2 synth) | `4–7`: pass HW/pics (1 synth) | **pinned one way** (≥ 3) |
| 2 | `crates/ppu/src/lib.rt` | `sprite0_hit` pipeline delay | `1` dot | `https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS` | `0`: fail (1 HW; 2 synth) | `2`: fail (3 HW; 3 synth) | **pinned** |
| 2 | `crates/ppu/src/sprites.rt` | `sprite_overflow` pipeline delay | `1` dot | `https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS`, `PPU_sprite_evaluation` | `0`: fail (1 HW) | `2`: fail (1 HW) | **pinned** |
| 2 | `crates/ppu/src/lib.rt` | `DEFAULT_LATCH_DECAY_DOTS` | `3_221_590` | `https://www.nesdev.org/wiki/PPU_registers` (`registers.rt`) | `3_221_589`: pass | `3_221_591`: pass | **not pinned** |
| 2 | `crates/ppu/src/lib.rt` | `PPUDATA_READ_COOLDOWN_DOTS` | `6` | `https://www.nesdev.org/wiki/PPU_registers#PPUDATA` | `5`: pass, `4`: pass, `3`: fail (1 HW; 1 synth) | `7`: fail (3 HW; proof-blocked in checked build) | **pinned to range** (4..=6) |
| 2 | `crates/ppu/src/lib.rt` | `out_pipe` video output pipeline | `2` dots | `https://www.nesdev.org/wiki/PPU_rendering` | `1`: fail (1 HW; 2 synth) | `3`: fail (1 HW; 2 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag set dot | `1` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `0`: fail (9 HW; 3 synth) | `2`: fail (21 HW; 12 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag set scanline | `241` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `240`: fail (40 HW; 22 synth) | `242`: fail (40 HW; 15 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag clear dot | `1` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `0`: fail (8 HW; 3 synth) | `2`: fail (7 HW; 3 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag clear scanline | `261` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `260`: fail (9 HW; 3 synth) | `0` (wrap): fail (10 HW; 3 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | `odd_skip_latched` dot | `338` | `https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames` | `337`: fail (2 HW; 1 synth) | `339`: fail (2 HW; 2 synth) | **pinned** |
| 3 | `crates/ppu/src/timing.rt` | `skip_last_dot` (`dots_per_line - 2`) | `339` | `https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames` | `338`: fail (4 HW; 2 synth; proof-blocked in checked build) | `340`: fail (12 HW; 4 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | `copy_horizontal` dot (visible) | `257` | `https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline` | `256`: fail (2 HW; 1 synth) | `258`: pass HW/pics; `259`: fail (1 AC) | **pinned to range** (`257..=258`; exact `257` by synth) |
| 3 | `crates/ppu/src/lib.rt` | `copy_horizontal` dot (pre-render) | `257` | `https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline` | `256`: fail (1 HW; 1 synth) | `258`, `259`, `270`: pass HW/pics (disabled fails 1 AC) | **pinned one way** (≥ 257; exact `257` by synth) |
| 3 | `crates/ppu/src/lib.rt` | `copy_vertical` start dot | `280` | `https://www.nesdev.org/wiki/PPU_scrolling#During_dots_280_to_304_of_the_pre-render_scanline` | `279`: pass HW (new synth fails) | `281`: pass HW; `282..=302`, `295..=304`: pass HW (disabled fails 2 HW + AC) | **not pinned on HW** (exact `280` by synth) |
| 3 | `crates/ppu/src/lib.rt` | `copy_vertical` end dot | `304` | `https://www.nesdev.org/wiki/PPU_scrolling#During_dots_280_to_304_of_the_pre-render_scanline` | `303`: pass HW; `280..=290`, `285..=300`: pass HW | `305`: pass HW (new synth fails) | **not pinned on HW** (exact `304` by synth) |
| 3 | `crates/ppu/src/lib.rt` | Sprite clear/eval boundary | `64` | `https://www.nesdev.org/wiki/PPU_sprite_evaluation` | `63`: fail (39 HW; 17 synth) | `65`: fail (39 HW; 17 synth) | **pinned** |
| 4 | `crates/nes/src/dma.rt` | Abort activates pending OAM branch | enabled | `https://www.nesdev.org/wiki/DMA` | disabled: pass HW/AC (new synth `test_pin_dma.py` fails) | — | **not pinned on HW** (new synth `test_pin_dma.py`) |
| 4 | `crates/nes/src/dma.rt` | `start_dmc_load` odd-cycle (get) delay | `3` | `https://www.nesdev.org/wiki/DMA` | `2`: fail (3 HW) | `4`: pass (equiv to `3`); `5`: fail (3 HW + 2 AC) | **pinned to window** (`3..=4`) |
| 4 | `crates/nes/src/dma.rt` | `start_dmc_load` even-cycle (put) delay | `2` | `https://www.nesdev.org/wiki/DMA` | `1`: fail (1 AC; 1 synth) | `3`: pass (equiv to `2`); `4`: fail (2 AC; 1 synth) | **pinned to window** (`2..=3`) |
| 5 | `crates/apu/src/length.rt` | `halt_pending` 1-cycle delay | `1` cycle | `https://www.nesdev.org/wiki/APU_Length_Counter` | `0` (immediate): fail (1 HW) | `2` cycles: fail (2 HW) | **pinned** |
| 5 | `crates/apu/src/length.rt` | a load in a clock's cycle counts only if the counter was empty (until 2026-12-31 the `prev_counter == 0` guard in `flush_pending`) | enabled | `https://www.nesdev.org/wiki/APU_Length_Counter` | removed: fail (1 HW; 1 synth) | — | **pinned** (behaviour) |
| 5 | `crates/apu/src/frame.rt` | `$4017` write delay (`odd_cycle ? 4 : 3`) | `3`/`4` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `2`/`3`: fail (17 HW; 11 synth) | `4`/`5`: fail (12 HW; 7 synth; proof-blocked in checked build) | **pinned** |
| 5 | `crates/apu/src/frame.rt` | NTSC frame counter step 1 | `7457` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `7456`: pass HW (1 synth) | `7458`: pass HW (1 synth) | **not pinned** |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter step 1 | `8313` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `8312`: pass HW (1 synth) | `8314`: pass HW (1 synth) | no ROM; [the chip's own table](#the-chips-own-tables) |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter step 2 | `16627` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `16626`: fail (4 HW; 1 synth) | `16628`: fail (4 HW; 1 synth) | **pinned** |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter step 3 | `24939` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `24938`: pass HW (1 synth) | `24940`: pass HW (1 synth) | no ROM; [the chip's own table](#the-chips-own-tables) |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter IRQ set 1 | `33252` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `33251`: fail (6 HW; 1 synth) | `33253` (arm removed): fail (7 HW; 1 synth) | **pinned** |
| PAL | `crates/apu/src/frame.rt` | PAL 5-step half-frame | `41565` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `41564`: fail (1 HW; 1 synth) | `41566` (tick moved): fail (1 HW; 1 synth) | **pinned** |
| PAL | `crates/apu/src/noise.rt` | `NOISE_PERIOD_PAL[0]` | `4` | `https://www.nesdev.org/wiki/APU_Noise` | `3`: pass | `5`: pass | no ROM; [the chip's own table](#the-chips-own-tables) |
| PAL | `crates/apu/src/noise.rt` | `NOISE_PERIOD_PAL[8]` | `188` | `https://www.nesdev.org/wiki/APU_Noise` | `187`: pass | `189`: pass | no ROM; [the chip's own table](#the-chips-own-tables) |
| PAL | `crates/apu/src/noise.rt` | `NOISE_PERIOD_PAL[15]` | `3778` | `https://www.nesdev.org/wiki/APU_Noise` | `3777`: pass | `3779`: pass | no ROM; [the chip's own table](#the-chips-own-tables) |
| PAL | `crates/apu/src/dmc.rt` | `DMC_RATE_PAL[0]` | `398` | `https://www.nesdev.org/wiki/APU_DMC` | `397`: pass | `399`: pass | no ROM; [the chip's own table](#the-chips-own-tables) |
| PAL | `crates/apu/src/dmc.rt` | `DMC_RATE_PAL[8]` | `176` | `https://www.nesdev.org/wiki/APU_DMC` | `175`: pass | `177`: pass | no ROM; [the chip's own table](#the-chips-own-tables) |
| PAL | `crates/apu/src/dmc.rt` | `DMC_RATE_PAL[15]` | `50` | `https://www.nesdev.org/wiki/APU_DMC` | `49`: pass HW (1 synth) | `51`: pass HW (1 synth) | no ROM; [the chip's own table](#the-chips-own-tables) |
| 6 | `crates/ppu/src/lib.rt` | `PPUDATA_READ_DELAY_DOTS` | `6` | `https://www.nesdev.org/wiki/PPU_rendering` | `5`: pass HW/pics (1 synth); `4`: fail (2 AC; 1 synth) | `7`: fail (2 AC; 1 synth; proof-blocked in checked build) | **pinned to range** (`5..=6`) |
| 6 | `crates/ppu/src/lib.rt` | `PPUDATA_WRITE_DELAY_DOTS` | `6` | `https://www.nesdev.org/wiki/PPU_glitches#PPU-internal_bus_conflicts` | not mutated on HW | not mutated on HW | **not pinned on HW** (`UNPINNED`; synth `test_ppudata_write_conflict.py`) |
| 6 | `crates/nes/src/lib.rt`, `crates/ppu/src/registers.rt` | PPUCTRL bit-0 dot-257 early-write window `(read_at, write_at]` | 2 master clocks (NTSC aligns 2, 3) | `https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition` | not mutated on HW | not mutated on HW | **believed / UNPINNED** (synth `test_ppuctrl_257.py` locks `[(2, 8), (3, 8)]`) |
| 6 | `crates/nes/src/lib.rt` | `access_at`: CPU writes to `$4020` and above | `lines_at` | `https://www.nesdev.org/wiki/Cartridge_connector` | `write_at`: fail (1 synth) | not mutated | **not pinned on HW** (`UNPINNED`; synth `test_clock_edges.py`, `test_a_board_takes_a_write_when_m2_falls`) |
| 6 | `crates/nes/src/lib.rt` | `access_at`: CPU writes to `$2003` | `read_at` | `https://www.nesdev.org/wiki/PPU_registers#OAMADDR` | `write_at`: fail (34 of 432 runs in `tests/test_clock_edges.py`) | not mutated | **pinned** by the 2C02's netlist |
| 6 | `crates/nes/src/lib.rt` | `ane_magic` | `0xEE` | `https://www.nesdev.org/wiki/CPU_unofficial_opcodes` | `0xED`: pass | `0xEF`: pass | **not pinned** |
| 6 | `crates/cart/src/board/axrom.rt` | `Axrom::new` submapper 0 `bus_conflicts` | `false` (`== 2`) | `https://www.nesdev.org/wiki/AxROM` | flipped (`!= 1`): pass HW (1 synth) | — | **not pinned** |
| 6 | `crates/cart/src/board/cnrom.rt` | `Cnrom::new` submapper 0 `bus_conflicts` | `true` (`!= 1`) | `https://www.nesdev.org/wiki/CNROM` | flipped (`== 2`): pass HW (1 synth) | — | **not pinned** |
| 6 | `crates/cart/src/board/uxrom.rt` | `Uxrom::new` submapper 0 `bus_conflicts` | `true` (`!= 1`) | `https://www.nesdev.org/wiki/UxROM` | flipped (`== 2`): pass HW (1 synth) | — | **not pinned** |
| 6 | `crates/cart/src/board/mmc1.rt` | `Mmc1::new` power-on `control` | `0x0C` | `https://www.nesdev.org/wiki/MMC1` | `0x0B`: pass HW (2 synth) | `0x0D`: pass | **not pinned** |
| 6 | `crates/cart/src/board/mmc1.rt` | `Mmc1::prg_ram_enabled` (bit 4 gate) | enabled (MMC1B/C) | `https://www.nesdev.org/wiki/MMC1` | `true` (MMC1A): pass HW (1 synth) | — | **not pinned** |

## After the PPU's model of the clocks' four positions (issue #42)

The sweeps below were made when the delays of `$2001`, `$2006` and `$2007` were constants. They are
gone from the code since, and their rows are kept as the record of what was measured then:
`MASK_RENDER_DELAY_DOTS`, `V_COPY_DELAY_DOTS`, `PPUDATA_READ_DELAY_DOTS`,
`PPUDATA_WRITE_DELAY_DOTS`, `odd_skip_latched` and `vis_oam_corrupt_dot`. The line numbers of
`crates/ppu` in the tables, and in `tools/pin/manifest_ppu.json`, are those of that time too.

The dot in which such an access acts now follows from the position of the clocks (`Moment`; the
rules are in [semantics-ppu.md](semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks)),
and this is what pins it:

| What | Pinned by |
| --- | --- |
| `$2001`, `$2006`, `$2007` in all four positions | the 2C02's netlist: `tests/test_clock_edges.py`, 201 programs, 77 of them with `$2007` twice or more in neighbouring cycles |
| the same in position 0 | AccuracyCoin (147 of 147), which held the constants to `2..=3`, `>= 3` and `5..=6` |
| the colour after `$2006` and `$2007` with rendering off and `v` in the palettes | the 2C02's netlist: `tests/test_palette_hack.py`, nine programs in all four positions |
| `$2007` twice in neighbouring cycles, outside rendering | recorded on consoles, for each position: `double_2007_read.nes`, `dma_2007_read.nes`, `dma_2007_write.nes`, `read_write_2007.nes` |
| `$2003` while rendering, and the rows of OAM that it copies (`--oam-addr-copies on`) | the 2C02's netlist: the groups `3v`, `3s`, `w3` and `134` there |
| OAM's row copies in dot 0 of the pre-render line and of the line after the picture | the 2C02's netlist: the group `le` there |
| the odd frame's missing dot, decided at the end of dot 339 | `ppu_vbl_nmi/10-even_odd_timing.nes`, and the netlist |
| all of these on PAL consoles and the Dendy | nothing: UNPINNED |

## The CPU's cycle among the dots

A CPU cycle of an NTSC console is 12 master clocks and a dot is 4, so three dots begin in each CPU
cycle, and the two dividers can wake in four positions: the dots begin at master clocks 4, 8 and 12
of the CPU's cycle, or at 3, 7 and 11, or 2, 6 and 10, or 1, 5 and 9
([CPU-PPU clock alignment](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment)).
An access therefore needs a last master clock at which a dot that begins still counts for it, and
since 2026-12-23 that instant is not the same for every kind of event. Before, one instant served
all reads and one all writes, and only the first position was right.

| Event | Last master clock | Pinned by |
| --- | --- | --- |
| Vertical blank flag set or cleared, for a read of `$2002` (`flag_at`) | 2 | AccuracyCoin's "VBlank beginning" and "VBlank end" in all four positions: neither 1 nor 3 passes |
| Dot whose byte of OAM a read of `$2004` gets | 3 | the simulated chips in all four positions, and AccuracyCoin's "$2004 Stress Test" |
| Sprite flags cleared, overflow set, for a read of `$2002` | 7 | AccuracyCoin's "$2002 flag timing" |
| Sprite 0 hit, for a read of `$2002` | 5 | the same test; the chip raises it in the middle of a dot |
| NMI goes low (`lines_at`) | 7 | blargg's `vbl_nmi_timing` and `ppu_vbl_nmi`, whose results per position their author lists ([forum](https://forums.nesdev.org/viewtopic.php?p=58523#p58523)) |
| NMI goes high at the end of the vertical blank | 6 | AccuracyCoin's "NMI at VBlank end", which has both the last enabling that still gives an NMI and the first that does not |
| M2 rises, for a write to a register that follows the bus: `$2000`, `$2003`, `$2005`, `$2006` | 3 | the simulated chips in all four positions |
| The CPU's byte is there, for the same registers | 4 | the same; in the position 4, 8, 12 a dot ends between the two and sees the byte that was on the bus before |
| A write to `$2007` while the PPU renders (`read_at`) | 5 | the simulated chips: with 7, `INC $2007` leaves `v` a step away around dot 256; 6 was not tried |
| The CPU reads a register of the cartridge that follows the PPU, such as the MMC5's `$5204` (`read_at`) | 5 | UNPINNED. The byte stays on the bus until M2 falls, at 10, so a change up to two dots later could still be seen; we know of no program or measurement that tells |
| Greyscale from a write to `$2001`, in the picture (`byte_at`) | 5, or 6 if the byte before had bit 0 clear | `nmi_sync/demo_ntsc.nes`: its line begins at 80 and 81 in all four positions with 5 only |
| M2 falls, for what waits for it: `$2001`'s other bits, `$2004`, `$2007` (`SEND_DELAY`) | 10 | AccuracyCoin in all four positions: neither 9 nor 11 passes |
| A byte written to `$2004` outside the picture is stored: the next cycle's access to a PPU register still replaces it | the end of the next CPU cycle | for `INC $2004`: the simulated chips in all four positions, and a console on which all 42 opcodes of `cpu_dummy_writes_oam.nes` failed ([forum](https://forums.nesdev.org/viewtopic.php?t=8738&start=30), 2012). For sprite DMA out of `$20`: the simulated chips, and two consoles on which number 67 of `test_ppu_read_buffer.nes` failed in every run ([forum](https://forums.nesdev.org/viewtopic.php?t=8847), 2012). For a write right before a read: the simulated chips only, UNPINNED by a console. Whether the second write of `INC` stores as well hangs on 23 ns in two of the positions |
| The second write to `$2006` ends, for the copy of `t` to `v` (`COPY_DELAY`) | 11 | `split_scroll_test_v2` with its author's counts from 90 resets of a console; AccuracyCoin passes with 10 and with 11 |

`tests/test_pin_clock.py` pins the ones that a program can see to one master clock each,
`tests/test_clock_edges.py` the ones read from the chips, and `tests/test_clock_positions.py` runs the
programs of the last column in the four positions.

### The delay between the chips

The dots here are numbered 2 master clocks later than the PPU's pins would have them, which is a
matter of naming. The rest follows from the chips and from the way between them. A console's PPU is
selected some 40 ns after M2 rises, and the CPU's byte comes about 80 ns later
([timing diagram of the 2A03G](https://www.nesdev.org/wiki/PPU_glitches#Hardware_explanation)). The
PPU's byte needs time for the way back. In the usual switch-level simulation of the two chips
([Visual 2C02](https://www.nesdev.org/wiki/Visual_2C02)) wires cost none, and programs that pass on
consoles fail there. With 3 master clocks (140 ns) for the way there and back they pass.

A program can't tell which part of the 3 lies on which way: only their sum moves a dot from one side
of an access to the other. The simulation that `tests/test_clock_edges.py` and
`tests/test_ppu_eval_stop.py` take their values from has all of it on the CPU's lines to the PPU. We know
of no measurement of the sum with a probe on a console: it is what the programs of the table require.

The one figure that the simulation does not give is greyscale's. Its picture turns grey half a dot
sooner than the line of `nmi_sync/demo_ntsc.nes` does on its author's console. The netlist has no
delays inside the chip, and the colour's way out is long: the emphasis of blue needs 100 to 120 ns
through a 2C02 ([forum](https://forums.nesdev.org/viewtopic.php?p=257086#p257086)). So the console's
figure stands.

### `$2006` misses a dot that `$2001` still makes

`split_scroll_test_v2` finds the dot of the vertical blank flag by reading `$2002`, and writes `$2006` at the
end of a line, at two neighbouring dots in turn. Its author ran it on an NTSC front loader
([1](https://forums.nesdev.org/viewtopic.php?p=231274#p231274),
[2](https://forums.nesdev.org/viewtopic.php?p=231283#p231283)). At its first setting, 40,39, the picture
jittered after 24, 26 and 23 of 30 resets, and there "appears to be another PPU alignment" in which it jitters
at 3F,38, a dot earlier. With the end of the write at 10, eight master clocks or exactly two dots after the
flag's 2, no position can differ from another, and ratnes jittered at 40,39 in all of them. With 11 one of the
four does: 73 of 90 resets are near three in four. In that position, and in no other, ratnes also does all
that the author reports of 3F,10, 3E,10 and 40,11. The posts don't say in which alignment they saw those.

The simulated chips had given 10. But in the position 3, 7, 11 M2 falls only 23 ns before a dot begins, and
the simulation has no delays in its gates. With the write's end 23 ns later it agrees with 11, byte for byte,
in all 18 programs with random writes to `$2006`. `tests/test_clock_edges.py` and `tests/test_palette_hack.py` have the bytes and colours of that run:
seven rows and three pictures changed, all in that position. The same 23 ns would also move `$2001`, which
AccuracyCoin and blargg's `10-even_odd_timing` rule out. So on the chip `$2001`'s write still makes that dot
and `$2006`'s doesn't. Why is not known; a longer way through the gates would do it.

What `v` gets when the copy falls into the dot that steps it agrees with a console too. The author's
`split_scroll_delay` moves its write by a random number of cycles, and they
[listed](https://forums.nesdev.org/viewtopic.php?p=230336#p230336), from a video of a Famicom AV, where the
picture went for each of 22 values. Of 4,000 pictures on ratnes, 1,000 from each position, 113 showed the
fault. All of them went where the list says: `$0120` to `$01E0` and `$0300` to `$0380` to `$0100`, `$0200` to
`$02E0` to `$0000`. `$0100` never fails, there as here. `$03A0` had no fault in this sample.

### What changed in each position

| Position | AccuracyCoin before | now | blargg's NMI programs | `INC2007Alignment` |
| --- | --- | --- | --- | --- |
| 4, 8, 12 (the default) | 147 of 147 | 147 | pass | its author's values for one position |
| 3, 7, 11 | 146 | 147 | fail, by one dot, as on the author's console | for another |
| 2, 6, 10 | 145 | 147 | pass | for the third |
| 1, 5, 9 | 141 | 147 | pass | for the fourth |

*Super Mario Bros.* polls the vertical blank flag as it starts, so where its first frame falls can
hang on that read. When the constants were first tried out (2026-12-20, below), one movie of the
whole game (1715, 17,826 frames) lost sync in the positions 2, 6, 10 and 3, 7, 11. Later corrections
had cured that before this one: the code just before it replays the movie to its end from all 32
power-on states tried, the four positions with four dot offsets and both halves of the CPU's first
cycle. So does this one, from all 72 with nine dot offsets.

In blargg's table every event but the start of the sprite 0 hit comes a dot sooner in the position
3, 7, 11, counted from the start of the vertical blank flag. With `flag_at` 2 and `lines_at` 7 the
NMI, the ends of the sprite flags and the start of the overflow flag do so in ratnes too. In 2, 6, 10
the hit starts a dot later than in the default, as in the table's fourth row. One column differs: the
end of the vertical blank comes a dot sooner in two of the table's four rows, and in ratnes in none.
AccuracyCoin and `nmi_sync` contradict that column, and so does Breaknes, a simulation of the chips'
gates ([compare-breaknes.md](compare-breaknes.md)). Of these events the author's programs print only
the NMI and the vertical blank by the dot, so for the sprite flags the agreement is worked out from
the two constants.

### PAL and the Dendy

On PAL a cycle is 16 master clocks and a dot 5, so there is one position only, which passes through
all of its 16 places from cycle to cycle ([forum](https://forums.nesdev.org/viewtopic.php?p=58523#p58523)).
M2 is high for 19 half clocks of 32 on the 2A07 and for 15 of 24 on the 2A03
([CPU variants](https://www.nesdev.org/wiki/CPU_variants)), that is for 9.5 master clocks and for 7.5. The PAL
instants are NTSC's, set out from M2's rise and fall in the same way, with the delays between the chips
taken as the same number of nanoseconds:

| Event | NTSC, of 12 | PAL, of 16 | How it follows |
| --- | --- | --- | --- |
| M2 rises | 2.5 | 4.5 | 9.5 before it falls |
| The vertical blank flag freezes for a read (`flag_at`) | 2 | 4 | with M2's rise |
| The CPU's byte has reached a register (`byte_at`) | 5 | 7 | 2.5 after the rise |
| The CPU looks at NMI and IRQ (`lines_at`) | 7 | 10 | 90 to 140 ns before the fall: 10 or 11 |
| M2 falls (`SEND_DELAY`) | 10 | 14 | |

**The 2C07's registers differ from the 2C02's.** The project
[breaks](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/pal.md) has photographs of the
2C07's die with its transistors marked. (We had written here that nobody had published the circuit. That was wrong.)

- **Greyscale** (`$2001` bit 0) leaves its register through a transistor that conducts only while `$2001`
  isn't being written. So it changes when the write *ends*. On a 2C02 it goes out at once.
- **The NMI's enable bit** (`$2000` bit 7) has the same transistor.
- **Rendering on or off** passes two flip-flops and two latches that the pixel clock drives. It changes one to two
  dots later than on a 2C02, always in the middle of a dot.
- A write to `$2003` goes through a circuit that holds it for the pixel clock, and another latch keeps OAM's address to the
  end of a dot when rendering goes off. ratnes has neither yet, only what follows from them: there no write makes the
  chip copy a row of OAM (`Ppu::set_oam_addr_copies`).

The first point explains a console's picture. `nmi_sync/demo_pal.nes` waits for the vertical blank flag and then
switches greyscale on for a few cycles. Its author, who ran it on a console, writes where the line that it draws
can begin after a reset, and put marks there: column 82, 83 or 84. Scaled from NTSC alone the line would begin some
two dots too far left. Greyscale has to come 13 to 15 master clocks after the flag's instant, where NTSC has 3, and the
difference is M2's high half. With the circuit in place one number is left: the way from M2's fall to the picture
(`LATE_WAY`). Of 0 to 8 master clocks only 5 and 6, 190 to 230 ns, give the three columns and no other in the 40 starts
that ratnes's parameters allow. (Mesen 2.1.1 draws the line from column 81 in 21 of 33 starts.)

Until 1 January 2027 ratnes had no such circuit. It had `byte_at` 15 and `flag_at` 1, which put this line where the
console has it, but moved every write to `$2000`, `$2005` and `$2006` along with it, two dots too late, and it let the CPU see an NMI
half a cycle too late.

**The Dendy's chips have been looked at as well.** The same project has a page on the
[UA6538](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/umc6538.md). It lists what this PPU shares
with the 2C07: the NMI's output behind a latch, the circuit that switches rendering, the one for `$2003` and the one that
keeps OAM's address. It doesn't name greyscale's transistor. In the project's
[drawing](https://github.com/emu-russia/breaks/blob/master/Logisim/6538_PPU.circ) the UA6538's registers are the 2C07's but for
one latch on an emphasis bit, and both drawings leave out greyscale's transistor, which the photograph of the 2C07 shows. So
ratnes takes it to be there in both, and `timing::late_bits` holds for
both. The project also has the circuit of the
[UA6527P's clock divider](https://github.com/emu-russia/breaks/tree/master/Docs/UMC6527P). Followed step by step with a small
script, it divides by 15 and holds its output high for 18 half clocks of 30. Taking that output for M2 gives the Dendy's
instants in the way of the table above, of 15 clocks: M2 rises at 4 and falls at 13, `flag_at` 4, `byte_at` and `read_at` 7,
`lines_at` and `write_at` 10. Before, they were 2, 6, 6, 9 and 8, scaled from NTSC.

**What no program or measurement has checked:** the PAL values of the table other than the distance from `flag_at` to greyscale
(`demo_pal.nes` gives the same columns with every `lines_at` from 4 to 16), the switching of rendering, and all
of the Dendy's values: they follow from two circuits, not from a console.
`tools/hwtests/regions.s` is a ROM that shows on a console's screen when the enable bit takes effect and whether the CPU sees the NMI
6 or 9 master clocks after the flag ([what each number means](../tools/hwtests/README.md#a-rom-for-pal-consoles-and-the-dendy)). Nobody has run it on one yet.

The sections below are the record of what was measured with the older model, one instant for reads
and one for writes. Where they name `read_at`, `write_at` or `lines_at` of `5`, `7` and `11`, those
are its values.

## Detailed failure lists

- **NTSC `write_at = 8`** (`crates/nes/src/clock.rt`):
  - blargg: `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`fail 02`)
  - pictures: `nmi_sync/demo_ntsc.nes` (shifted 3 px right instead of 2 px), `scanline-a1/scanline.nes`, `scanline/scanline.nes` (frame 121: 28 err px instead of 10)
  - synthetic: `probe:p04_ppumask_off`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`
- **NTSC `lines_at = 12`** (`crates/nes/src/clock.rt`):
  - AccuracyCoin: `PPU VBlank Timing / NMI at VBlank end` (`fail 1`)
  - blargg: `cpu_interrupts_v2/cpu_interrupts.nes` (`fail 01`), `cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes` (`fail 01`), `mmc3_test/4-scanline_timing.nes` (`fail 02` vs `fail 0C`), `mmc3_test_2/rom_singles/4-scanline_timing.nes` (`fail 02` vs `fail 0C`), `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/06-suppression.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes` (`fail 01`)
  - onscreen: `vbl_nmi_timing/5.nmi_suppression.nes` (`FAILED #6`), `vbl_nmi_timing/6.nmi_disable.nes` (`FAILED #4`), `vbl_nmi_timing/7.nmi_timing.nes` (`FAILED #4`)
  - synthetic: `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p05_nmi_enable_delay`
- **`MASK_RENDER_DELAY_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `1`: AccuracyCoin: `Advanced Background Evaluation / BG Serial In` (`fail 2`), `Advanced Sprite Evaluation / Frozen OAM2 Increment` (`fail 2`); synthetic: `probe:p04_ppumask_off`
  - At `2` (current `main`, unproved builder check `mask30`): AccuracyCoin 147/147 pass, `scanline/scanline.nes` pass, `scanline-a1/scanline.nes` pass, `nmi_sync/demo_ntsc.nes` pass, `sprite_hit_tests_2005.10.05/05.left_clip.nes` pass; `probe:p04_ppumask_off` = `[00, 40×14, 00, 40×8]`, `probe:p04_ppumask_on` = `[5E×24]`
  - At `3`: hardware tests all pass (AccuracyCoin 147/147, `scanline/scanline.nes`, `scanline-a1/scanline.nes`, `nmi_sync/demo_ntsc.nes`, `05.left_clip.nes`); `probe:p04_ppumask_off` = `[00, 40×13, 00×2, 40×8]`, `probe:p04_ppumask_on` = `[5E×24]`
  - At `4` (unproved builder check `mask30`): AccuracyCoin 2 fail: `Advanced Background Evaluation / BG Serial In` (`fail 2`), `Advanced Sprite Evaluation / Misaligned OAM2 Address` (`fail 4`); `probe:p04_ppumask_off` = `[00, 40×12, 00×3, 40×8]`; `scanline`, `scanline-a1`, `demo_ntsc`, `05.left_clip.nes` still pass
  - At `5` (unproved builder check `mask30`): AccuracyCoin 5 fail: `Advanced Background Evaluation / BG Serial In` (`fail 2`), `Advanced Sprite Evaluation / Frozen OAM2 Increment` (`fail 3`), `Advanced Sprite Evaluation / Misaligned OAM2 Address` (`fail 4`), `Advanced Sprite Evaluation / Stale Sprite Shift Regs` (`fail 5`), `PPU Misc. / $2007 Stress Test` (`fail 2`); `probe:p04_ppumask_off` = `[00, 40×11, 00×4, 40×8]`; `scanline`, `scanline-a1`, `demo_ntsc`, `05.left_clip.nes` still pass
  - Note (`mask30`): `probe:p04_ppumask_off` does **not** directly pin `MASK_RENDER_DELAY_DOTS`; its moving zero run `[00, 40×(16−d), 00×(d−1), 40×8]` comes from cross-frame carryover of stale BG/sprite-0 shift registers (see `docs/semantics-ppu.md` section *PPUMASK delay and left-column clipping (`mask30`, issue #30 task 2)*).
- **Left-column clipping (`$2001` bits 1–2) at `out_pipe` exit** (`crates/ppu/src/lib.rt`, unproved builder check `mask30`):
  - Moving bits 1–2 gating from `sample_pixel` (pipe entry) to `gate_pipe_pixel` (pipe exit, keeping live `(self.mask & 0x06) == 0x06` for sprite-0 hit) passes AccuracyCoin 147/147, `scanline/scanline.nes`, `scanline-a1/scanline.nes`, `nmi_sync/demo_ntsc.nes`, and `sprite_hit_tests_2005.10.05/05.left_clip.nes`. **Not pinned** by existing hardware tests.
- **`V_COPY_DELAY_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `2`: AccuracyCoin: `Advanced Background Evaluation / Hybrid Addresses` (`fail 2`); synthetic: `test_hybrid_address_nt_fetch_uses_new_high_and_old_low`, `probe:p14_v_copy_delay`
  - At `4`: a wait of 4 now means the second dot after the copy (`V_COPIED`), so it can't be tried without another change. Before, the proof of `Ppu::v_copy_delay_ok` refused it.
- **`sprite0_hit` pipeline** (`crates/ppu/src/lib.rt`):
  - At `0` dots: AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`); synthetic: `test_sprite0_hit_exact_dot_and_behind_bg`, `probe:p03_sprite0_hit`
  - At `2` dots: AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`); onscreen: `sprite_hit_tests_2005.10.05/09.timing_basics.nes` (`FAILED #3`), `sprite_hit_tests_2005.10.05/10.timing_order.nes` (`FAILED #3`); synthetic: `test_sprite0_hit_exact_dot_and_behind_bg`, `test_sprite0_hit_suppressed_at_x255_and_left_edge`, `probe:p03_sprite0_hit`
- **`sprite_overflow` pipeline** (`crates/ppu/src/sprites.rt`):
  - At `0` dots and `2` dots: AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`)
- **`PPUDATA_READ_COOLDOWN_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `5`: all proofs and tests pass
  - At `7`: tied by proof to `Ppu::ppudata_read_cooldown_ok: { ppudata_read_cooldown ≤ 6 }` (`registers-read_data`, `state-load_regs_and_flags`)
- **`out_pipe` video output pipeline** (`crates/ppu/src/lib.rt`):
  - At `1` dot: pictures: `nmi_sync/demo_ntsc.nes` (`y=121` at `x=81..82`, 1 px right); synthetic: `test_greyscale_emphasis_and_backdrop_hack`, `test_video_output_pipe_delays_grayscale_two_dots`
  - At `3` dots: pictures: `nmi_sync/demo_ntsc.nes` (`y=121` at `x=79..80`, -1 px); synthetic: same two `test_ppu.py` tests
- **VBL flag set dot** (`crates/ppu/src/lib.rt`, keeping `vblanks += 1` at `(241, 1)`):
  - At `0`: blargg: `cpu_interrupts_v2/cpu_interrupts.nes`, `cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes`; onscreen: `vbl_nmi_timing/5.nmi_suppression.nes`, `vbl_nmi_timing/6.nmi_disable.nes`, `vbl_nmi_timing/7.nmi_timing.nes`; synthetic: `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p05_nmi_enable_delay`
  - At `2`: AccuracyCoin: `Advanced Background Evaluation / ALE + Read`, `PPU Misc. / $2007 Stress Test`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank beginning`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg: `mmc3_test/4-scanline_timing.nes`, `mmc3_test_2/rom_singles/4-scanline_timing.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen: `vbl_nmi_timing/2.vbl_timing.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`, `vbl_nmi_timing/5.nmi_suppression.nes`; pictures: `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes`; synthetic: `test_2002_vblank_race_conditions`, `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_off`, `probe:p05_nmi_enable_delay`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p17_mid_2000_nt`
- **VBL flag set scanline** (`crates/ppu/src/lib.rt`, keeping `vblanks += 1` at `(241, 1)`):
  - At `240`: AccuracyCoin (20): `Advanced Background Evaluation / ALE + Read`, `Advanced Background Evaluation / Stale BG Shift Registers`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Advanced Sprite Evaluation / Misaligned OAM2 Address`, `Advanced Sprite Evaluation / Sprites On Scanline 0`, `Advanced Sprite Evaluation / Stale Sprite Shift Regs`, `PPU Misc. / $2007 Stress Test`, `PPU Misc. / Address $2004 behavior`, `PPU Misc. / Rendering Flag Behavior`, `PPU VBlank Timing / NMI Control`, `PPU VBlank Timing / NMI Suppression`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank beginning`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`, `Sprite Evaluation / Arbitrary Sprite zero`, `Sprite Evaluation / Misaligned OAM behavior`, `Sprite Evaluation / OAM Corruption`, `Sprite Evaluation / Sprite 0 Hit behavior`, `Sprite Evaluation / Suddenly Resize Sprite`; blargg (8): `mmc3_test/4-scanline_timing.nes`, `mmc3_test_2/rom_singles/4-scanline_timing.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen (9): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `mmc3_irq_tests/4.Scanline_timing.nes`, `sprite_hit_tests_2005.10.05/09.timing_basics.nes`, `sprite_hit_tests_2005.10.05/10.timing_order.nes`, `sprite_overflow_tests/3.Timing.nes`, `vbl_nmi_timing/2.vbl_timing.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`, `vbl_nmi_timing/5.nmi_suppression.nes`; pictures (3): `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes`; synthetic (22): `test_fm2_playback_drops_lead_frame_and_reports_count`, `test_movie_inputs_arrive_in_right_frames_and_stops_at_end`, `test_step_n_equals_single_steps`, `test_2002_vblank_race_conditions`, `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_on`, `probe:p04_ppumask_off`, `probe:p05_nmi_enable_delay`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p16_smb_sprite0_poll`, `probe:p17_mid_2000_nt`, `test_avoid_trap_finds_longer_path_and_deduplicates`, `test_beam_dead_end_narrow_misses_wider_finds_and_replays`, `test_hold_partial_goal_movie_and_exhaustive_claim`, `test_shortest_path_direct_and_replay`, `test_press_and_ram_splits_and_intervals`
  - At `242`: AccuracyCoin (18): `Advanced Background Evaluation / ALE + Read`, `Advanced Background Evaluation / BG Serial In`, `Advanced Background Evaluation / Hybrid Addresses`, `Advanced Background Evaluation / Stale BG Shift Registers`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Advanced Sprite Evaluation / Misaligned OAM2 Address`, `Advanced Sprite Evaluation / Sprites On Scanline 0`, `Advanced Sprite Evaluation / Stale Sprite Shift Regs`, `PPU Misc. / $2004 Stress Test`, `PPU Misc. / Rendering Flag Behavior`, `PPU Misc. / t Register Quirks`, `PPU VBlank Timing / NMI Suppression`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank beginning`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`, `Sprite Evaluation / Sprite 0 Hit behavior`, `Sprite Evaluation / Suddenly Resize Sprite`; blargg (8): `mmc3_test/4-scanline_timing.nes`, `mmc3_test_2/rom_singles/4-scanline_timing.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen (11): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `mmc3_irq_tests/4.Scanline_timing.nes`, `sprite_hit_tests_2005.10.05/09.timing_basics.nes`, `sprite_hit_tests_2005.10.05/10.timing_order.nes`, `sprite_hit_tests_2005.10.05/11.edge_timing.nes`, `sprite_overflow_tests/3.Timing.nes`, `sprite_overflow_tests/5.Emulator.nes`, `vbl_nmi_timing/2.vbl_timing.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`, `vbl_nmi_timing/5.nmi_suppression.nes`; pictures (3): `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes`; synthetic (15): `test_2002_vblank_race_conditions`, `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_on`, `probe:p04_ppumask_off`, `probe:p05_nmi_enable_delay`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p16_smb_sprite0_poll`, `probe:p17_mid_2000_nt`, `test_run_writes_state_and_key`
- **VBL flag clear dot** (`crates/ppu/src/lib.rt`):
  - At `0`: AccuracyCoin (3): `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (1): `vbl_nmi_timing/4.vbl_clear_timing.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
  - At `2`: AccuracyCoin (3): `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (1): `vbl_nmi_timing/4.vbl_clear_timing.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
- **VBL flag clear scanline** (`crates/ppu/src/lib.rt`):
  - At `260`: AccuracyCoin (3): `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (2): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
  - At `0` (wrapped past `261`): AccuracyCoin (4): `PPU VBlank Timing / NMI Control`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (2): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
- **`odd_skip_latched` dot** (`crates/ppu/src/lib.rt`):
  - At `337`: blargg: `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`, `10-even_odd_timing Failed #2`), `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`fail 02`); synthetic: `probe:p06_odd_frame`
  - At `339`: blargg: `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`, `10-even_odd_timing Failed #3`), `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`fail 03`); synthetic: `test_odd_frame_skip_latched_at_dot_338`, `probe:p06_odd_frame`
- **`skip_last_dot`** (`crates/ppu/src/timing.rt`):
  - At `338` (`dots_per_line - 3`): tied by proof to `timing-advance_dot` `ensures step`
  - At `340` (`dots_per_line - 1`, disables skip): AccuracyCoin (4): `Advanced Background Evaluation / BG Serial In`, `Advanced Background Evaluation / Hybrid Addresses`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/09-even_odd_frames.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen (2): `vbl_nmi_timing/1.frame_basics.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`; pictures (3): `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes` (flipped to pass); synthetic (4): `test_ppu_rendering_scroll_8x16_odd_skip_and_controllers`, `test_odd_frame_skip_latched_at_dot_338`, `test_odd_frame_skip_when_rendering_on`, `probe:p06_odd_frame`
- **`copy_horizontal` dot** (`crates/ppu/src/lib.rt`):
  - At `256`: AccuracyCoin: `PPU Misc. / $2007 Stress Test` (`fail 2`); synthetic: `probe:p17_mid_2000_nt`
  - At `258`: all proofs and tests pass
- **Sprite clear/eval boundary `64`** (`crates/ppu/src/lib.rt`):
  - At `63` and `65` (identical failure set): AccuracyCoin (22): `Advanced Background Evaluation / ALE + Read`, `Advanced Background Evaluation / Attributes As Tiles`, `Advanced Background Evaluation / BG Serial In`, `Advanced Background Evaluation / Hybrid Addresses`, `Advanced Background Evaluation / Stale BG Shift Registers`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Advanced Sprite Evaluation / Misaligned OAM2 Address`, `Advanced Sprite Evaluation / Sprites On Scanline 0`, `Advanced Sprite Evaluation / Stale Sprite Shift Regs`, `PPU Misc. / $2004 Stress Test`, `PPU Misc. / $2007 read w/ rendering`, `PPU Misc. / Address $2004 behavior`, `PPU Misc. / INC $4014`, `PPU Misc. / Rendering Flag Behavior`, `PPU Misc. / t Register Quirks`, `Sprite Evaluation / $2002 flag timing`, `Sprite Evaluation / Arbitrary Sprite zero`, `Sprite Evaluation / Misaligned OAM DMA`, `Sprite Evaluation / Misaligned OAM behavior`, `Sprite Evaluation / Sprite 0 Hit behavior`, `Sprite Evaluation / Sprite overflow behavior`, `Sprite Evaluation / Suddenly Resize Sprite`; blargg (1): `ppu_read_buffer/test_ppu_read_buffer.nes`; onscreen (15): `sprite_hit_tests_2005.10.05/01.basics.nes`–`10.timing_order.nes`, `sprite_overflow_tests/1.Basics.nes`–`5.Emulator.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (17): `test_arbitrary_sprite_zero_and_misaligned_oam_realign`, `test_misaligned_oam2_address_and_frozen_overflow`, `test_stale_sprite_counters_tick_during_fblank_and_dot339_reset`, `test_8x16_sprites`, `test_8x8_sprites_flips_priority_and_clipping`, `test_sprite0_hit_exact_dot_and_behind_bg`, `test_sprite0_hit_suppressed_at_x255_and_left_edge`, `test_sprite_overflow_and_diagonal_bug`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_on`, `probe:p04_ppumask_off`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p16_smb_sprite0_poll`, `probe:p17_mid_2000_nt`
- **`start_dmc_load` odd-cycle delay** (`crates/nes/src/dma.rt`):
  - At `2`: AccuracyCoin: `APU Registers and DMA tests / DMA + $2002 Read` (`fail 2`), `APU Registers and DMA tests / Implicit DMA Abort` (`fail 2`), `CPU Behavior 2 / DMA Landing on Write` (`fail 7`)
  - At `4`: all proofs and tests pass
- **`halt_pending` 1-cycle delay** (`crates/apu/src/length.rt`):
  - At `0` (immediate): onscreen: `blargg_apu_2005.07.30/10.len_halt_timing.nes` (`fail $03`)
- **A load in a clock's cycle counts only if the counter was empty** (`crates/apu/src/length.rt`; the `prev_counter == 0` guard at that time):
  - Removed: onscreen: `blargg_apu_2005.07.30/11.len_reload_timing.nes` (`fail $04`); synthetic: `test_reload_race_with_half_frame_clock`
- **`$4017` write delay `odd_cycle ? 4 : 3`** (`crates/apu/src/frame.rt`):
  - At `2`/`3`: AccuracyCoin (3): `APU Tests / Frame Counter 4-step`, `APU Tests / Frame Counter 5-step`, `APU Tests / Frame Counter IRQ`; blargg (8): `apu_test/apu_test.nes`, `apu_test/rom_singles/4-jitter.nes`, `apu_test/rom_singles/5-len_timing.nes`, `apu_test/rom_singles/6-irq_flag_timing.nes`, `cpu_interrupts_v2/cpu_interrupts.nes`, `cpu_interrupts_v2/rom_singles/3-nmi_and_irq.nes`, `cpu_interrupts_v2/rom_singles/4-irq_and_dma.nes`, `cpu_interrupts_v2/rom_singles/5-branch_delays_irq.nes`; onscreen (6): `blargg_apu_2005.07.30/04.clock_jitter.nes`, `05.len_timing_mode0.nes`, `06.len_timing_mode1.nes`, `07.irq_flag_timing.nes`, `08.irq_timing.nes`, `10.len_halt_timing.nes`; synthetic (11): `test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq`, `test_4017_write_delay_both_parities`, `test_ntsc_4step_exact_timings`, `test_ntsc_5step_exact_timings`, `test_pal_4step_exact_timings`, `test_pal_5step_exact_timings`, `test_reload_race_with_half_frame_clock`, `test_32_steps_at_exact_period`, `probe:p07_frame_irq_inhibit`, `probe:p08_4017_parity`, `probe:p13_len_halt_reload`
  - At `4`/`5`: tied by proof to `FrameCounter::pending_delay_bound: { pending_delay ≤ 4 }` (`frame-impl-FrameCounter-write`)
- **The clocks of a `$4017` write with bit 7** (`crates/apu/src/frame.rt`):
  - On the cycle of the counter's reset, where ratnes had them until 2026-12-22: `test_apu_2` tests 1, 5 and 11 fail in
    every power-on state, since a write whose clock meets the sequence's half-frame step clocks the units twice.
  - One cycle before the reset, where they are now: read off the 2A03's transistor netlist
    ([Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03)) at both parities. In the same run its own steps start 7,457, 14,913,
    22,371, 29,829 and 37,281 cycles after a reset, as in ratnes. Synthetic: `test_4017_clock_that_meets_a_step_counts_once`.
    UNPINNED for the 2A07.
- **The cycles between a `$4017` write and its reset** (`crates/apu/src/frame.rt`): the old sequence runs on until the
  counter restarts, but already in the new mode.
  - The rule, for a write in cycle W of the old sequence. The step that raises the interrupt flag (29,828) asks for the new
    mode from W itself, and a restart in the same cycle comes first. The last step of four (29,829) asks for it from W + 1. The
    last step of five (37,281) clocks the units in both modes. With the inhibit bit set, the flag still shows for two cycles; a
    write that lifts the inhibit in just those two makes the flag stay if the new mode has four steps, and go if it has five.
  - Read off the 2A03's transistor netlist, in 540 programs with the second write at every distance around the steps and at both
    parities. **Not checked on a console**, and no document that we know has it. UNPINNED for the 2A07, which gets the same rule.
  - ratnes before 2026-12-30 kept the old mode until the restart, and failed 16 of the 136 tests "FRAME COUNTER" of `tools/hwtests`.
    Synthetic: `test_4017_mode_changes_before_the_reset`, and the ROM itself in `tests/test_hwtests.py`.
- **Two `$4017` writes in neighbouring cycles**, as in `INC $4017` (`crates/apu/src/frame.rt`):
  - If the first waits for 3 cycles, its reset comes, and the second makes none of its own. The second's mode is the one
    that the sequence goes on in. The clocks of bit 7 go by the first, since they ask for the mode of the cycle before.
  - If the first waits for 4 cycles, both resets fall on the same cycle, and nothing tells them apart.
  - Read off the 2A03's transistor netlist with `ASL`, `LSR`, `ROR` and `DEC` at both parities. **Not checked on a console.**
    UNPINNED for the 2A07. ratnes before 2026-12-30 let the second write wait for 4 cycles more in the first case.
- **The noise's first shift, `NOISE_RESET_TIMER` `2047`**, in APU cycles (`crates/apu/src/noise.rt`; until 2026-12-31 `4095` CPU cycles):
  - No test ROM can see it. In the same simulation the noise's shift register first moves with the 4,096th cycle after
    `/RST` rises, and always in the half of the APU cycle in which the pulses' sequencers move. Its bit comes out one cycle later. Synthetic:
    `test_apu22.py::test_noise_first_shift_and_its_parity`.
- **`DMC_RATE_PAL[15]` `50`** (`crates/apu/src/dmc.rt`):
  - At `49` and `51`: hardware tests all pass (including `pal_apu_tests`); synthetic: `test_apu.py::test_short_sample_playback_and_rate_tables`
- **PAL 5-step half-frame `41565`** (`crates/apu/src/frame.rt`):
  - At `41564`: onscreen: `pal_apu_tests/06.len_timing_mode1.nes` (`FAILED: #4`); synthetic: `test_apu.py::test_pal_5step_exact_timings`
- **PAL frame counter IRQ set 1 `33252`** (`crates/apu/src/frame.rt`):
  - At `33251`: onscreen: `pal_apu_tests/04.clock_jitter.nes` (`FAILED: #2`), `05.len_timing_mode0.nes` (`FAILED: #5`), `06.len_timing_mode1.nes` (`FAILED: #5`), `07.irq_flag_timing.nes` (`FAILED: #2`), `10.len_halt_timing.nes` (`FAILED: #5`), `11.len_reload_timing.nes` (`FAILED: #3`); synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **PAL frame counter step 3 `24939`** (`crates/apu/src/frame.rt`):
  - At `24938` and `24940`: hardware tests all pass (including `pal_apu_tests`); synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **PAL frame counter step 2 `16627`** (`crates/apu/src/frame.rt`):
  - At `16626` (`FAILED: #2`) and `16628` (`FAILED: #3`): onscreen: `pal_apu_tests/05.len_timing_mode0.nes`, `06.len_timing_mode1.nes`, `10.len_halt_timing.nes`, `11.len_reload_timing.nes`; synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **PAL frame counter step 1 `8313`** (`crates/apu/src/frame.rt`):
  - At `8312` and `8314`: hardware tests all pass (including `pal_apu_tests`); synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **NTSC frame counter step 1 `7457`** (`crates/apu/src/frame.rt`):
  - At `7456` and `7458`: hardware tests all pass; synthetic: `test_ntsc_4step_exact_timings`
- **`Mmc1::prg_ram_enabled`** (`crates/cart/src/board/mmc1.rt`):
  - Always `true` (MMC1A): hardware tests all pass; synthetic: `test_cart.py::test_mmc1_shift_register_modes_mirroring_and_ram`
- **`Mmc1::new` power-on `control`** (`crates/cart/src/board/mmc1.rt`):
  - At `0x0B`: hardware tests all pass; synthetic: `test_cart.py::test_mmc1_consecutive_write_and_bit7_reset`, `test_cart.py::test_mmc1_shift_register_modes_mirroring_and_ram`
- **`Uxrom::new` submapper 0 `bus_conflicts`** (`crates/cart/src/board/uxrom.rt`):
  - Flipped (`false` for submapper 0): hardware tests all pass; synthetic: `test_cart.py::test_uxrom_banking_and_bus_conflicts (submapper=0)`
- **`Cnrom::new` submapper 0 `bus_conflicts`** (`crates/cart/src/board/cnrom.rt`):
  - Flipped (`false` for submapper 0): hardware tests all pass; synthetic: `test_cart.py::test_cnrom_banking_and_bus_conflicts (submapper=0)`
- **`Axrom::new` submapper 0 `bus_conflicts`** (`crates/cart/src/board/axrom.rt`):
  - Flipped (`true` for submapper 0): hardware tests all pass; synthetic: `test_cart.py::test_axrom_banking_mirroring_and_bus_conflicts (submapper=0)`
- **`PPUDATA_READ_DELAY_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `5`: hardware tests all pass; synthetic: `test_ale_read_conflict_fills_buffer_and_holds_latch`
  - At `7`: tied by proof to `Ppu::ppudata_read_pending_ok: { ppudata_read_pending ≤ 6 }` (`registers-read_data`, `state-load_regs_and_flags`)

## Constants to check against Super Mario Bros.

*(All items below, plus every other NTSC NROM `UNPINNED` site and not-pinned/one-way
constant, have now been measured and classified in
[Super Mario Bros. sensitivity sweep (smbpin)](#super-mario-bros-sensitivity-sweep-smbpin).)*

Because the published Super Mario Bros. replay is not part of the hosted job, these constants
that came out **not pinned** or **pinned one way** are listed with the passing mutation
direction(s) to check whether SMB still reaches the ending:

- `crates/nes/src/clock.rt` NTSC `read_at` (`5`): check `4` and `6`
- `crates/nes/src/clock.rt` NTSC `write_at` (`7`): check `6`
- `crates/nes/src/clock.rt` NTSC `lines_at` (`11`): check `10`
- `crates/ppu/src/lib.rt` `MASK_RENDER_DELAY_DOTS` (`2`, pinned to `2..=3` by AccuracyCoin under `write_at = 7`): check `3`
- `crates/ppu/src/lib.rt` `DEFAULT_LATCH_DECAY_DOTS` (`3_221_590`): check `3_221_589` and `3_221_591`
- `crates/ppu/src/lib.rt` `PPUDATA_READ_COOLDOWN_DOTS` (`6`): check `5`
- `crates/ppu/src/lib.rt` `copy_horizontal` dot (`257`): check `258`
- `crates/ppu/src/lib.rt` `copy_vertical` start dot (`280`): check `279` and `281`
- `crates/ppu/src/lib.rt` `copy_vertical` end dot (`304`): check `303` and `305`
- `crates/nes/src/dma.rt` abort activates pending OAM branch: check disabled
- `crates/nes/src/dma.rt` `start_dmc_load` odd-cycle delay (`3`): check `4`
- `crates/apu/src/frame.rt` NTSC frame counter step 1 (`7457`): check `7456` and `7458`
- `crates/nes/src/lib.rt` `ane_magic` (`0xEE`): check `0xED` and `0xEF`
- `crates/ppu/src/lib.rt` `PPUDATA_READ_DELAY_DOTS` (`6`): check `5`

## Notes on experiment execution

- **79 completed runs** logged (`run_01`–`run_17` in pass 1; `f01`–`f34` in pass 2; `g01`–`g08` and `p01`–`p20` in pass 3).
- Every mutation was restored byte-for-byte after its run (`git diff --stat` checked to show only `docs/pinning.md` between runs).
- Temporary multi-line edits for 2-dot sprite flag pipelines (`sprite0_hit_pending`, `sprite_overflow_pending`) and 3-dot `out_pipe` also updated `crates/ppu/src/state.rt` and were restored byte-for-byte.
- `run_02_read_at_6.log` hit a transient GitHub API 403 during polling; run `50551729400` was checked directly and returned `completed success`.

## Unproved batched mutation pass (gpin)

Follow-up mutations run unproved on the shared builder (`tools/builder.sh`, `dev`/`fast` and `*check`
tools) to resolve previously proof-blocked directions, unrun `UNPINNED` sites, additional DMA delays,
PAL clock/PPU settings, and CPU interrupt-polling/hijacking/RDY behaviour (issue #17).

### Additional constants and behaviours tested

| Area | File / location | Constant / behaviour | Value | One lower / alt A | One higher / alt B | Verdict |
| --- | --- | --- | --- | --- | --- | --- |
| APU | `crates/apu/src/frame.rt` | `FrameCounter::reset` delay (`odd_cycle ? 4 : 3`) | `3`/`4` | `2`/`3`: pass HW & existing synth | `4`/`5`: pass HW & existing synth | **not pinned on HW**. Since 2026-12-30 there is no such delay any more: ["What a reset leaves of the APU"](#what-a-reset-leaves-of-the-apu) |
| DMA | `crates/nes/src/dma.rt` | `start_dmc_enable_delay` (`odd_cycle ? 3 : 2`) | `3`/`2` | `2`/`1`: fail (1 AC: `Delta Modulation Channel` `fail L`) | `4`/`3`: pass | **pinned one way** (≥ 3/2) |
| DMA | `crates/nes/src/dma.rt` | `start_dmc_disable` (`odd_cycle ? 3 : 2`) | `3`/`2` | `2`/`1`: fail (1 AC: `Explicit DMA Abort` `fail 2`) | `4`/`3`: fail (1 AC: `Explicit DMA Abort` `fail 2`) | **pinned** |
| DMA | `crates/nes/src/dma.rt` | `finish_dmc_read` `dmc_after_load` | `3` | `2`: fail (1 AC: `Implicit DMA Abort` `fail 2`; 2 synth) | `4`: fail (1 AC: `Implicit DMA Abort` `fail 2`; 2 synth) | **pinned** |
| PAL | `crates/nes/src/clock.rt` | PAL `read_at` | `7` | `6`: pass `pal_apu_tests` | `8`: pass `pal_apu_tests` | **not pinned** (`pal_apu_tests`) |
| PAL | `crates/nes/src/clock.rt` | PAL `write_at` (now `byte_at`, `7`: see "PAL and the Dendy" above) | `14` (was `9`) | `9`: fail `nmi_sync/demo_pal.nes` (1 px left); `13`: fail `demo_pal` at `alignment=4` (`x=81`) | `15`: blocked by `TimingInstantsOrdered` (`write_at < lines_at = 15`) | **pinned** (`nmi_sync/demo_pal.nes` + `test_pal_and_ntsc_ppumask_write_instant_dot`) |
| PAL | `crates/nes/src/clock.rt` | PAL `lines_at` | `15` | `14`: pass `pal_apu_tests` | `16`: pass `pal_apu_tests` | **not pinned** |
| PAL | `crates/ppu/src/timing.rt` | PAL `lines_per_frame` / `pre_render_line` | `312` / `311` | `311` / `310`: pass `pal_apu_tests` (2 synth fail) | `313` / `312`: pass `pal_apu_tests` (1 synth fail) | **not pinned on HW** |
| PAL | `crates/ppu/src/lib.rt` | Forced OAM refresh dot parity `(dot & 1) == 0` | even | odd: pass `test_ppu_regions.py` | — | **not pinned** |
| PAL | `crates/ppu/src/lib.rt` | Forced OAM refresh excludes dot 0 (`dot >= 1`) | `dot >= 1` | `dot >= 0`: fail `test_ppu_regions.py` | — | **not pinned on HW** |
| PAL/Dendy | `crates/ppu/src/registers.rt` | `$2002` VBL/NMI suppression width (`dot == 2 \|\| 3`) | 3 dots | `dot == 2` only: fail `test_ppu_regions.py` (2) | — | **not pinned on HW** |
| PPU | `crates/ppu/src/lib.rt` | `warming_up = false` placement | pre-render dot 1 (moved from `finish_frame`) | `finish_frame` vs pre-render dot 1: pass all tested HW ROMs (synth `tests/test_warmup.py` pins pre-render dot 1) | — | **not pinned on HW** |
| CPU (#17) | `crates/cpu/src/modes.rt` | RTI restores `P` before polling on cycle 6 | enabled | delayed after `poll`: fail (`cpu_interrupts`, `1-cli_latency` `fail 0A`) | — | **pinned** |
| CPU (#17) | `crates/cpu/src/modes.rt` | PLP polls before restoring `P` (1-instr delay) | enabled | polled after `P`: fail (`cpu_interrupts`, `1-cli_latency` `fail 07`) | — | **pinned** |
| CPU (#17) | `crates/cpu/src/modes.rt` | Branch step 2 does not poll | enabled | `poll` added on step 2: fail (`5-branch_delays_irq` `fail 01`) | — | **pinned** |
| CPU (#17) | `crates/cpu/src/modes.rt` | Branch step 3 (page cross) calls `poll_or` | enabled | `poll_or` removed: fail (`5-branch_delays_irq` `fail 01`) | — | **pinned** |
| CPU (#17) | `crates/cpu/src/interrupts.rt` | Interrupt hijacking check at step 3 | step 3 | disabled / step 2 / step 4: all fail (`2-nmi_and_brk`, `3-nmi_and_irq`) | — | **pinned** |
| CPU (#17) | `crates/cpu/src/lib.rt` | RDY ignored on write cycles (`!self.pins().write`) | enabled | RDY halts writes: pass `4-irq_and_dma`, `sprdma_and_dmc_dma`, `dma_2007_write`, AccuracyCoin | — | **not pinned** (synth `test_cpu.py::test_sync_and_rdy_drop`) |

### Detailed failures from the unproved pass

- **`apu_halt_pending_d2`** (`crates/apu/src/length.rt`, 2-cycle delay): onscreen: `blargg_apu_2005.07.30/10.len_halt_timing.nes` (`fail $02`), `pal_apu_tests/10.len_halt_timing.nes` (`FAILED: #2`).
- **`apu_frame_write_4_5`** (`crates/apu/src/frame.rt`, `odd_cycle ? 5 : 4`): blargg (4): `apu_test/rom_singles/4-jitter.nes` (`fail 05`), `5-len_timing.nes` (`fail 03`), `6-irq_flag_timing.nes` (`fail 03`), `cpu_interrupts_v2/rom_singles/3-nmi_and_irq.nes` (`fail 01`); onscreen (8): `blargg_apu_2005.07.30/04.clock_jitter.nes` (`fail $05`), `05.len_timing_mode0.nes` (`fail $03`), `06.len_timing_mode1.nes` (`fail $03`), `07.irq_flag_timing.nes` (`fail $03`), `08.irq_timing.nes` (`fail $03`), `10.len_halt_timing.nes` (`fail $03`), `pal_apu_tests/04.clock_jitter.nes` (`FAILED: #3`), `05.len_timing_mode0.nes` (`FAILED: #3`); synthetic (7): `test_apu.py::FrameCounterTests`.
- **`apu_pal_33252_to_33253`** (`crates/apu/src/frame.rt`, arm `33252` removed): onscreen (7): `pal_apu_tests/04.clock_jitter.nes` (`FAILED: #3`), `05.len_timing_mode0.nes` (`FAILED: #5`), `06.len_timing_mode1.nes` (`FAILED: #5`), `07.irq_flag_timing.nes` (`FAILED: #3`), `08.irq_timing.nes` (`FAILED: #3`), `10.len_halt_timing.nes` (`FAILED: #5`), `11.len_reload_timing.nes` (`FAILED: #3`); synthetic: `test_pal_4step_exact_timings`.
- **`apu_pal_41565_to_41566`** (`crates/apu/src/frame.rt`, tick moved to `41566`): onscreen: `pal_apu_tests/06.len_timing_mode1.nes` (`FAILED: #5`); synthetic: `test_pal_5step_exact_timings`.
- **`ppu_skip_last_dot_338`** (`crates/ppu/src/timing.rt`, `dots_per_line - 3`): blargg: `ppu_vbl_nmi/rom_singles/09-even_odd_frames.nes` (`fail 03`), `10-even_odd_timing.nes` (`fail 02`); onscreen: `vbl_nmi_timing/1.frame_basics.nes` (`FAILED: #.4`), `3.even_odd_frames.nes` (`FAILED #3`); synthetic (2): `test_odd_frame_skip_latched_at_dot_338`, `test_odd_frame_skip_when_rendering_on`.
- **`ppu_read_delay_7`** (`crates/ppu/src/lib.rt`, `PPUDATA_READ_DELAY_DOTS = 7`): AccuracyCoin (2): `Advanced Background Evaluation / ALE + Read` (`fail 2`), `PPU Misc. / $2007 Stress Test` (`fail 2`); synthetic: `test_ale_read_conflict_fills_buffer_and_holds_latch`.
- **`ppu_read_cooldown_3` / `7`** (`crates/ppu/src/lib.rt`, `PPUDATA_READ_COOLDOWN_DOTS`): at `3`: onscreen `dmc_dma_during_read4/double_2007_read.nes` (`22 33 44 55 66 | 33 44 55 66 77`), synthetic `test_ppudata_back_to_back_read_cooldown`; at `7`: AccuracyCoin (3): `DMA + $2007 Read` (`fail 3`), `DMA + $2007 Write` (`fail 1`), `APU Register Activation` (`fail 1`). At `4`: passes all tested HW and synthetic tests.
- **`ppu_copy_horiz_vis_256` / `pre_256`** (`crates/ppu/src/lib.rt`): visible `256` fails `sprite_hit_tests_2005.10.05/10.timing_order.nes` (`FAILED #3`), AccuracyCoin `$2007 Stress Test` (`fail 2`), and `test_scrolled_background_crossing_nametables`. Pre-render `256` fails AccuracyCoin `Advanced Sprite Evaluation / Sprites On Scanline 0` (`fail 2`) and `test_scrolled_background_crossing_nametables`. Both `258` pass all tested HW tests (including AccuracyCoin).
- **`dma_load_put_1`** (`crates/nes/src/dma.rt`): AccuracyCoin `Implicit DMA Abort` (`fail 2`); synthetic `test_implicit_stop_abort_dropped_on_write_cycle`. `dma_load_put_3` passes all tested HW (including AccuracyCoin) and synthetic tests.
- **`dma_enable_delay_1_2`**, **`dma_disable_delay_1_2` / `4_3`**, **`dma_after_load_2` / `4`** (`crates/nes/src/dma.rt`): see table above.

### New synthetic pin tests (`tests/test_pin_*.py`)

- `tests/test_pin_apu.py`:
  - `PalTablePinTests::test_noise_period_table_pal_all_16` (all 16 `NOISE_PERIOD_PAL` entries vs `https://www.nesdev.org/wiki/APU_Noise`). Source check confirmed no file in `pal_apu_tests/source` touches `$400E`.
  - `PalTablePinTests::test_dmc_rate_table_pal_all_16` (all 16 `DMC_RATE_PAL` entries vs `https://www.nesdev.org/wiki/APU_DMC`). Source check confirmed only `prefix_apu.a` mentions `$4010`.
  - `FrameCounterResetDelayPinTests::test_frame_counter_reset_delay_both_parities` (`3` even / `4` odd after reset vs `https://www.nesdev.org/wiki/APU_Frame_Counter`).
- `tests/test_pin_ppu.py`:
  - `ScrollCopyPinTests::test_copy_horizontal_visible_at_dot_257` and `test_copy_horizontal_prerender_at_dot_257` (exact dot `257`, not `256` or `258`).
  - `ScrollCopyPinTests::test_copy_vertical_prerender_dots_280_to_304` (exact boundaries `279`, `280`, `304`, `305`).
- `tests/test_pin_dma.py`:
  - `DmaAbortOamOverlapPinTests::test_abort_activates_pending_oam_without_extra_delay` (verifies `513` vs `515` cycles when a 1-cycle implicit DMC abort overlaps a pending `$4014` OAM DMA write; killed by `dma_abort_oam_off`).

## Round 2 findings (alignment sweep, CPU #17, DMA, PPU, NTSC frame counter)

### Power-on alignment and clock offsets (`crates/nes/src/clock.rt`, issue #14)

With `cpu_div = 12` and `ppu_div = 4`, the three PPU dots in each CPU cycle fall at:
`a=0: {4, 8, 12}`, `a=1: {5, 9, 13}`, `a=2: {6, 10, 14}`, `a=3: {7, 11, 15}`.
Hardware tests require `read_at` and `write_at` between dot 1 and dot 2, and `lines_at`
between dot 2 and dot 3:

- **`alignment = 0`** (`read_at=5, write_at=7, lines_at=11`): passes all tested suites (incl. AC and pictures).
- **`alignment = 1`** (`read_at=5, write_at=7, lines_at=11`): passes all tested suites (incl. AC and pictures).
- **`alignment = 2` and `3`** (`read_at=5, write_at=7, lines_at=11`): both fail 9 blargg/screen ROMs (`2-nmi_and_brk`, `ppu_vbl_nmi/05-08,10`, `vbl_nmi_timing/5-7`), pass AC; with `read_at = 7` both **pass all** (incl. `nmi_sync`, `scanline`, `scanline-a1`).
- **`alignment = 0` bounds**:
  - `read_at = 3`: fail (9 blargg/screen + 1 AC `NMI at VBlank end`); `read_at = 4, 6`: pass (incl. pictures); `read_at = 8`: fail (8 blargg/screen + 11 AC).
  - `write_at = 3`: fail (1 blargg `10-even_odd_timing` + 3 AC); `write_at = 6`: pass (incl. pictures); `write_at = 8`: fail (5 HW).
  - `lines_at = 7`: fail (7 blargg/screen + 8 AC); `lines_at = 10`: pass (incl. pictures); `lines_at = 12`: fail (13 HW).
- **`alignment = 1` bounds**:
  - `read_at = 4`: fail (9 blargg/screen); `read_at = 6`: pass.
  - `write_at = 4`: fail (`10-even_odd_timing`, `nmi_sync`); `write_at = 5`: pass; `write_at = 9`: fail (`10-even_odd_timing`, `nmi_sync`, `scanline`, `scanline-a1`).
  - `lines_at = 8`: fail (7 blargg/screen + `scanline`, `scanline-a1`); `lines_at = 9`: pass.

### Remaining CPU (#17), DMA, PPU, and NTSC APU frame-counter mutations

| Area | File / location | Constant / behaviour | Mutation result | Verdict |
| --- | --- | --- | --- | --- |
| CPU (#17) | `crates/cpu/src/interrupts.rt` | RESET pushes are reads (`!is_reset`) | writes enabled: fail (`ram_after_reset` `fail 03`, `registers` `fail 04`) | **pinned** |
| CPU (#17) | `crates/cpu/src/interrupts.rt` | NMI edge detection (`lines.nmi && !cpu.nmi_prev`) | level-triggered: fail (`2-nmi_and_brk`, `04-nmi_control`, `05-nmi_timing` timeout; `7.nmi_timing` `#2`) | **pinned** |
| CPU (#17) | `crates/cpu/src/modes.rt` | `MODE_IMP` (`CLI`/`SEI`) polls before executing | poll after: fail (`cpu_interrupts`, `1-cli_latency` `fail 04`, `3-nmi_and_irq`) | **pinned** |
| CPU (#17) | `crates/cpu/src/interrupts.rt` | IRQ gated by `!I` flag | ungated: fail (5 `cpu_interrupts_v2` ROMs: `no-signature`) | **pinned** |
| CPU (#17) | `crates/cpu/src/interrupts.rt` | IRQ level detection (`irq_line = lines.irq`) | edge-triggered: fail (5 `cpu_interrupts_v2` ROMs) | **pinned** |
| CPU (#17) | `crates/cpu/src/modes.rt` | Branch step 1 calls `poll` | removed: fail (`5-branch_delays_irq` `fail 01`) | **pinned** |
| DMA | `crates/nes/src/dma.rt` | `start_dmc_enable_delay` (`odd_cycle ? 3 : 2`) | `2`/`1`: fail (AC `Delta Modulation Channel` `fail L`); `4`/`3`, `5`/`4`, `6`/`5`: pass all (incl. AC) | **pinned one way** (≥ 3/2) |
| PPU | `crates/ppu/src/lib.rt` | `MASK_RENDER_DELAY_DOTS = 2` | `1`: fail (2 AC); `3`: pass HW/pics; `4`: fail (2 AC); `5`: fail (5 AC) | **pinned to range** (`2..=3`) |
| PPU | `crates/ppu/src/lib.rt` | `PPUDATA_READ_DELAY_DOTS = 6` | `4`: fail (2 AC); `5`: pass HW/pics; `7`: fail (2 AC) | **pinned to range** (`5..=6`) |
| PPU | `crates/ppu/src/lib.rt` | `V_COPY_DELAY_DOTS = 3` | `2`: fail (1 AC); `4`, `5`, `6`, `7`: pass AC/pics (fail synth) | **pinned one way** (≥ 3) |
| PPU | `crates/ppu/src/lib.rt` | `copy_horizontal` visible `257` | `256`: fail (2 HW); `258`: pass HW/pics; `259`: fail (AC `$2007 Stress Test`) | **pinned to range** (`257..=258`) |
| PPU | `crates/ppu/src/lib.rt` | `copy_horizontal` pre-render `257` | `256`/off: fail (AC `Sprites On Scanline 0`); `258`, `259`, `270`: pass AC/pics | **pinned one way** (≥ 257) |
| PPU | `crates/ppu/src/lib.rt` | `copy_vertical` `280..=304` | off: fail (`01.basics`, `09.timing_basics`, AC); `282..=302`, `285..=300`, `295..=304`, `280..=290`: pass HW/pics | **not pinned on HW** (synth `test_pin_ppu.py`) |
| PPU | `crates/ppu/src/lib.rt` | `warming_up = false` at pre-render dot 1 (moved from `timing.rt::finish_frame`) | `finish_frame` vs pre-render dot 1: pass AC, full `ppu_vbl_nmi`, `vbl_nmi_timing`, `blargg_ppu_tests_2005.09.15b`, `sprite_hit_tests`, `sprite_overflow_tests`, `oam_read`, `oam_stress`, `ppu_open_bus`, `ppu_read_buffer`, `nmi_sync`, `scanline`, `scanline-a1` (synth `tests/test_warmup.py` pins exact dot 1 on NTSC/PAL/Dendy) | **not pinned on HW** |
| PAL | `crates/ppu/src/lib.rt` | Forced OAM refresh bounds (`265..=310`, `dot >= 1`, incl. `340`) | `266`, `309`, `339`, `dot >= 0` all fail `test_ppu_regions.py`; parity passes `test_ppu_regions.py` | **not pinned on HW** |
| Cart | `crates/cart/src/board/mmc1.rt` | `control = 0x0C` | `0x08` and `0x00` both fail `test_cart.py` (`mmc1_consecutive_write_and_bit7_reset`, `mmc1_shift_register_modes_mirroring_and_ram`) | **not pinned on HW** |
| APU | `crates/apu/src/frame.rt` | NTSC `14913` | `14912` / `14914`: both fail 5 HW (`5-len_timing`, `05,06,10,11`) + synth | **pinned** |
| APU | `crates/apu/src/frame.rt` | NTSC `22371` | `22370` / `22372`: both pass HW (fail synth `test_ntsc_4step_exact_timings`) | **not pinned on HW** |
| APU | `crates/apu/src/frame.rt` | NTSC `29828` | `29827` / removed (`29829`): both fail 11 HW + synth | **pinned** |
| APU | `crates/apu/src/frame.rt` | NTSC `29829` | moved to `29828` / `29830`: both fail 2 HW (`5-len_timing`, `05.len_timing_mode0`) + synth | **pinned** |
| APU | `crates/apu/src/frame.rt` | NTSC `29830` | moved to `29829` (4 HW) / `29831` (2 HW): both fail + synth | **pinned** |
| APU | `crates/apu/src/frame.rt` | NTSC `37281` | `37280` / `37282`: both fail 2 HW (`5-len_timing`, `06.len_timing_mode1`) + synth | **pinned** |
| APU | `crates/apu/src/frame.rt` | NTSC `37282` | moved to `37281` / `37283`: both fail 2 HW (`5-len_timing`, `06.len_timing_mode1`) | **pinned** |

Note on `origin/main` divergence: between Round 1 and Round 2, `origin/main` landed Dendy `vblank_start_line = 291`, `oam_prerender_copy`, the odd-frame skip dummy NT read at `(0, 0)`, and new `UNPINNED` comments in `bnrom.rt`, `nina001.rt`, and PAL 2A07 `nes/src/lib.rt` (`575`, `695`); none of those lines were mutated in Round 2.

## `crates/` comment changes applied

Removed `UNPINNED` (now pinned both ways by hardware tests):
- `crates/apu/src/length.rt`: `halt_pending` 1-cycle delay (`10.len_halt_timing.nes` both ways, plus `pal_apu_tests/10.len_halt_timing.nes`).
- `crates/apu/src/length.rt`: a load in a clock's cycle counts only if the counter was empty (`11.len_reload_timing.nes`).
- `crates/apu/src/frame.rt`: `$4017` write delay `odd_cycle ? 4 : 3` (`apu_test`, `blargg_apu_2005.07.30`, `pal_apu_tests`, `cpu_interrupts_v2`).
- `crates/apu/src/frame.rt`: PAL frame counter `33252` (`pal_apu_tests/04-08, 10-11`).
- `crates/apu/src/frame.rt`: PAL frame counter `41565` (`pal_apu_tests/06.len_timing_mode1.nes`).
- `crates/ppu/src/timing.rt`: `skip_last_dot` `dots_per_line - 2` (`ppu_vbl_nmi/09-10`, `vbl_nmi_timing/1,3`, plus 12 HW tests at `340`).

Kept `UNPINNED` (with updated evidence and synthetic test citations where NESdev specifies the value):
- Hardware-variable / analog parameters: `ane_magic`, `DEFAULT_LATCH_DECAY_DOTS`, `MASK_RENDER_DELAY_DOTS`, `PPUDATA_READ_DELAY_DOTS` (range `≤ 6`), `PPUDATA_READ_COOLDOWN_DOTS` (range `4..=6`), `Mmc1::control`, `Mmc1::prg_ram_enabled`.
- What would pin the remaining `UNPINNED` constants on hardware:
  - `crates/nes/src/clock.rt` (NTSC `read_at`, `write_at`, `lines_at`; PAL/Dendy offsets): sub-dot PPU/CPU race test ROMs run across all four power-on alignments (`0..3`), plus PAL and Dendy PPU/NMI timing ROMs.
  - `crates/apu/src/noise.rt`, `crates/apu/src/dmc.rt`: a PAL hardware test ROM that times `$400E` LFSR shifts and `$4010` DMC sample-completion periods.
  - `crates/apu/src/frame.rt` (`reset` delay, NTSC `7457`, PAL `8313`/`24939`): a hardware ROM measuring envelope/linear-counter quarter-frame transitions directly on those exact cycles, and one that measures where the counter stands after `/RST` to the cycle (`START`).
  - `crates/cart/src/board/{uxrom,axrom,cnrom}.rt`: NES 2.0 submapper-0 test ROMs writing conflicting values to `$8000-$FFFF`.
  - `crates/nes/src/dma.rt` (`start_dmc_load` upper bounds, abort activating pending OAM): a test ROM timing a 1-cycle implicit DMC abort that lands on the same PUT cycle as a pending `$4014` OAM DMA write, and verifying exact load DMA halt cycle parity on hardware.
  - `crates/ppu/src/lib.rt` (`V_COPY_DELAY_DOTS = 4`, `copy_horizontal = 258`, `copy_vertical` `280..=304`): a hardware ROM reading/observing `v` on the exact boundary dots (`257`/`258`, `279`/`280`, `304`/`305`, and 4 dots after `$2006` write 2).
  - `crates/ppu/src/lib.rt:399`, `crates/ppu/src/registers.rt:148,211,238`, `crates/ppu/src/timing.rt:36,61,63,77,79`: PAL 2C07 and Dendy UA6538 hardware PPU test ROMs covering forced OAM refresh parity/dot-340 edge, `$2004` reads/writes on lines `265..=310`, `$2002` VBL/NMI suppression window width, and frame geometry.
  - `crates/ppu/src/lib.rt` (`warming_up = false` in `tick_pre_render` dot 1; moved from `timing.rt::finish_frame` in lane `warmup`): a hardware test ROM writing `$2000`/`$2001`/`$2005`/`$2006` at pre-render dot 0 vs dot 1 of frame 0 right after power-on/reset (currently pinned only by synthetic `tests/test_warmup.py`; `AccuracyCoin`'s `TEST_PPUResetFlag` only tests an early write right after reset, not the pre-render edge).

## Round 3 findings (PAL 2A07 DMA, new boards, PAL steps `33253`/`33254`/`41566`, Dendy)

### 1. PAL 2A07 DMA suppression (`crates/nes/src/lib.rt`) and new board defaults

- **PAL 2A07 `HaltRepeat` suppression (`crates/nes/src/lib.rt:575`)**, replaced on 2027-01-01 by the measured rule ([The 2A07 halts at opcodes](#the-2a07-halts-at-opcodes)):
  - New synthetic test `tests/test_pin_pal_dma.py`:
    - `test_dmc_halt_repeat_does_not_clear_2002_vbl_on_pal` (NTSC loses VBL on `HaltRepeat`; PAL always reads `$80`).
    - `test_dmc_dma_does_not_double_clock_4016_on_pal` (NTSC observes extra `/OE` clock on read 8; PAL always reads `0`).
  - Both fail when `suppress` is mutated to `false` (`PAL must never clear VBL on HaltRepeat: [0, 128, ...]`; `PAL must not double-clock $4016: [0, 0, 0, 0, 1, 0, 0, 0]`). Kept `UNPINNED` because the exact 2A07 dummy-read mechanism is undocumented on NESdev.
- **PAL 2A07 `read_dma_bus` (`lib.rt:702`) & `is_ppu_status_read` (`lib.rt:836`)**: kept `UNPINNED`; not isolated by `test_pin_pal_dma.py` (would need a DMA read from `$xx15/$xx16/$xx17` overlapping `cpu_addr` in `$4000..=$401F`, and a `HaltRepeat` over `$2002` overlapping a sprite-0-hit rising edge respectively).
- **PPU `registers.rt:295`** (second `$2006` write outside rendering): immediate copy vs hardware's alignment-dependent 1–1.5 dot delay; kept `UNPINNED` for the cartridge. The picture follows when the chip's does (`pixel::hold`, `tests/test_palette_hack.py`).
- **New board power-on defaults (`0` -> `1` mutation against existing `tests/test_board_*.py`)**: all remain `UNPINNED` because NESdev documents power-on state as undefined on hardware (and `vrc24.rt:73` microwire upper 7 bits return `0` due to `Cart::cpu_read` returning `Option<u8>`):
  - Caught by existing tests: `bnrom` (`test_bnrom_prg_switching_bus_conflicts_and_wrapping`), `gxrom` (`test_gxrom_prg_chr_switching_bus_conflicts_and_state`), `nina001` (`test_nina001_prg_chr_switching_and_ram_overlap`), `camerica` (`test_camerica_prg_switching_no_bus_conflicts_and_mirroring`).
  - Not caught (tests write registers before reading): `colordreams`, `cprom`, `vrc24`, `fme7`.

### 2. PAL frame-counter steps `33253`, `33254`, and `41566` (`crates/apu/src/frame.rt`)

All three are now **pinned both ways** by `pal_apu_tests` (run unproved with arm shifts):

| Step | Moved earlier | Moved later | Verdict |
| --- | --- | --- | --- |
| `33253` | `33252`: fail `pal_apu_tests/05.len_timing_mode0.nes` (`FAILED: #4`) + `test_pal_4step_exact_timings` | `33254`: fail `pal_apu_tests/05.len_timing_mode0.nes` (`FAILED: #5`) + `test_pal_4step_exact_timings` | **pinned** |
| `33254` | `33253`: fail `pal_apu_tests/05.len_timing_mode0.nes` (`FAILED: #6`), `07.irq_flag_timing.nes` (`FAILED: #4`) + `test_pal_4step_exact_timings` | `33255`: fail `pal_apu_tests/05.len_timing_mode0.nes` (`FAILED: #7`) + `test_pal_4step_exact_timings` | **pinned** |
| `41566` | `41565`: fail `pal_apu_tests/06.len_timing_mode1.nes` (`FAILED: #6`) | `41567`: fail `pal_apu_tests/06.len_timing_mode1.nes` (`FAILED: #7`) | **pinned** |

Together with earlier runs (`16627`, `33252`, `41565`), every PAL frame-counter step except `8313` and `24939` is pinned both ways by `pal_apu_tests`.

### 3. Dendy test ROM survey and checks

- No standalone automated pass/fail Dendy test ROM repository was found on GitHub or NESdev forums (unlike `pal_apu_tests` for PAL). Public references point to:
  - **`240pee/240pee-bnrom.nes`** (Damian Yerrick's 240p Test Suite, which includes a TV-system check reporting NTSC/PAL/Dendy), **already fetched** inside `nes-test-roms` by `tools/fetch-test-roms.sh` (so no change to `tools/fetch-test-roms.sh` was needed). Now boots cleanly (`rc=0`) on `--region ntsc`, `--region pal`, and `--region dendy` (reaches menu/warning screen without controller input).
  - Existing NTSC test ROMs run by Eugene.S on real Dendy hardware (`oam_read`, `oam_stress`, and `thefox`'s OAM decay test).
- Existing suite ROMs run with `--region dendy`:
  - **Pass**: `oam_read/oam_read.nes`, `oam_stress/oam_stress.nes`, `apu_test/rom_singles/1-len_ctr.nes`, `apu_test/rom_singles/5-len_timing.nes`, `cpu_interrupts_v2/rom_singles/1-cli_latency.nes`, `sprite_hit_tests_2005.10.05/01.basics.nes`.
  - **Fail as expected** (hardcoded NTSC VBL line `241` vs Dendy `291` / frame length): `ppu_vbl_nmi/rom_singles/01-vbl_basics.nes` (`fail 02`), `02-vbl_set_time.nes` (`fail 01`), `05-nmi_timing.nes` (`fail 01`), `06-suppression.nes` (`fail 01`), `09-even_odd_frames.nes` (`fail 02`), `sprite_hit_tests_2005.10.05/09.timing_basics.nes` (`FAILED #3`).

## The cycle in which the DMC's interrupt flag reaches the CPU (`Nes::irq_seen`)

The fetch of a sample's last byte raises the DMC's interrupt flag
([APU DMC](https://www.nesdev.org/wiki/APU_DMC#Memory_reader)). Call the cycle of that fetch F. The
wiki doesn't say in which cycle the CPU first sees the flag, and ratnes used F until December 2026.

- **Test ROMs give an upper bound.** With the flag seen from F or from F + 1 on, AccuracyCoin, the
  blargg tests and the pin tests all pass. From F + 2 on, AccuracyCoin's `CPU Interrupts / Interrupt
  flag latency` fails (error 8) and so does `apu_test/apu_test.nes`. No test ROM separates F from F + 1.
- **The chip gives the rest.** In a switch-level simulation of the
  [Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03) netlist, the flag changes only at the start of
  a put cycle. A DMA fetches in a get cycle, so the flag can't rise in F, and F + 1 is the first cycle
  in which it can. With the upper bound from the consoles that leaves F + 1.
- **The simulation alone says F + 3, and consoles say no.** The pulse that reports the fetched byte
  begins at the instant in which the latch that has to catch it closes. The simulation has no gate
  delays and closes the latch first, so the pulse waits for the next APU clock, two cycles later.
  AccuracyCoin's own code, run on the simulated chip, then stops with error 8 as well. On a die the
  pulse has one small gate to pass, and the latch's clock two stages and the 539 gates that hang on it.
  If the latch is made to catch the pulse, the flag rises at the start of F + 1 and the same
  code gets through its tests 8, 9, A and B. (C needs a PPU, which that run left out.) Bit 4 of `$4015`
  and the sample's address and length change with the flag, so `tests/test_apu_edges.py` has the
  chip's answers from a simulation with this one change.
- **Stopping the DMC just before a fetch is a tie of the same kind.** AccuracyCoin's "Explicit DMA Abort"
  writes `$00` to `$4015` at 16 distances from a fetch and counts the cycles that the CPU loses. Its author's
  console and ratnes lose `4 4 4 4 4 4 3 4 1 1 0 0 0 0 0 0`. The same code on the simulated chip, with the
  change above, loses `4 4 4 4 4 4 3 4 4 4 0 0 0 0 0 0`: at two of the distances it still makes the
  whole fetch. One random program of `tests/test_apu_edges.py`'s kinds runs into this, so the file leaves it out.
- **A stop one or two cycles later is no tie, and the byte is kept.** If `$4015` stops the channel in the cycle in
  which the output unit takes the buffer, or in the next one, the CPU loses the same cycles on the chip and in ratnes: the
  whole fetch runs. Until 2026-12-29 ratnes then threw the byte away, as Mesen 2.1.1 does. On the chip it goes into the
  buffer (`pcm_loadbuf` asks only the clock and the fetch), and if it was the sample's last, the interrupt flag rises
  (`set_pcm_irq` asks the loop flag and the byte counter), although the channel is off. So the byte is played,
  `$4015` reads `$80` where it read `$00`, and a new start makes no fetch, because the buffer is full. The wiki
  doesn't describe this case. For the extra fetch of an implicit stop it says that the byte "goes into the sample
  buffer and is played" ([DMA](https://www.nesdev.org/wiki/DMA)), which follows from the same rule. Group `kept` of
  `tests/test_apu_edges.py`: 156 programs, of which 72 failed before. **Not checked on a console.**
- **A load in the cycle in which the output unit is due**, on chips from before the middle of 1990
  (`unexpected_dmc_reload = false`; the netlist is such a chip). The wiki says only that they don't make the extra
  fetch of later chips. The netlist shows why: `pcm_loadsr` comes in the first half of the cycle and
  `pcm_loadbuf` in the second, so the output unit finds an empty buffer. It is silent for eight steps, and the byte
  waits in the buffer until it is due again. Until 2026-12-29 ratnes let it take the byte at once and
  put the next fetch off. `Dmc::unseen` now has this. Group `early` of `tests/test_apu_edges.py`: 139 programs, run
  with `--power-on-unexpected-dmc-reload 0`. **Not checked on a console.**
- **What a program can see**: the CPU polls its interrupt line in the cycle before an instruction's
  last. If the fetch holds up an instruction's last cycle, F is that poll, and one more instruction
  runs before the interrupt. `tests/test_pin_dma.py` (`DmcInterruptFlagPinTests`) has both parities.

The rule needs no new state: the flag can only rise between the start and the end of F, so in a cycle
in which the DMC fetches, the CPU gets the line as it was at the start of the cycle.

## What a reset leaves of the APU

Until 2026-12-30 a reset wrote the last value to `$4017` once more, with a write's delay of 3 or 4 cycles, and at power-on the frame
counter began at 0. The wiki has it a little differently: "after reset or power-up, APU acts as if $4017 were written with $00 from 9 to 12
clocks before first instruction begins". [`apu_reset/4017_timing`](https://github.com/christopherpow/nes-test-roms/blob/master/apu_reset/4017_timing.s)
accepts any delay from 6 to 12, so it didn't notice.

We then held `/RST` down in a switch-level simulation of the 2A03 (the netlist of [Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03)), after a program
had filled all registers, and compared every node of the APU's registers and counters before and after. Two programs, one with four and one with
five steps in `$4017`, gave the same list:

| Unit | Empty after a reset | As the program left it |
| --- | --- | --- |
| Pulses | Period, timer, place in the duty cycle, length, the sweep's divider, the envelope's divider and level | Duty, volume, the envelope's flags, the whole sweep register |
| Triangle | Period, timer, step, length, linear counter | The linear counter's reload value and flags |
| Noise | Period index, timer (its LFSR), length, the envelope's divider and level | Volume, flags, mode, the shift register |
| DMC | Timer, output unit, bytes left, bits 6 to 1 of the level | Rate, loop and interrupt flags, address, length, bit 0 of the level |
| Frame counter | Its place, the interrupt flag | The mode and the inhibit bit of `$4017` |

The frame counter's LFSR is held at its start for as long as `/RST` is low, and runs from then on. We released `/RST` at each of 48 half clocks of the
crystal, and there are two outcomes, by the half of the CPU cycle in which that is:

| The first cycle of the CPU's reset sequence | The counter there | At the first instruction | A read sees the interrupt flag from this cycle on, the first instruction's fetch being 0 |
| --- | --- | --- | --- |
| GET | 2 | 9 | 29,819 |
| PUT | -1: it is at 0 one cycle later | 6 | 29,822 |

That is what blargg measured on a console. His [`09.reset_timing`](https://github.com/christopherpow/nes-test-roms/blob/master/blargg_apu_2005.07.30/source/09.reset_timing.asm) wants no flag in cycle 29,818
and one in cycle 29,824, and says that "an extra delay of 1-3 causes failure sometimes, 4 always": so the flag came as early as 29,819 and never later than 29,822. The wiki's 9 and 12
clocks are the same two numbers. A `$4017` write as such would leave the counter's parity against GET and PUT open, and here it is the same in both rows, as it has to be.

With five steps no clock comes at the reset itself, as one does with a write. `FrameCounter::power_on` and `FrameCounter::reset` have both rows, and
`tests/test_pin_apu.py::FlagAfterResetTests` reads `$4015` in those cycles.

Only the frame counter's place can be seen by a program. The rest is in the sound: a pulse that is switched on again after a reset without a new period is silent.
[The wiki](https://www.nesdev.org/wiki/CPU_power_up_state) marks most of these registers "unchanged?", with the question mark. `tests/test_pin_apu.py::ResetTests` checks the table through the sound chip's outputs.

`UNPINNED`: all of it on the 2A07, and on a chip of another revision than the netlist's. Also where the timers of the noise and the DMC start if the first cycle is a GET
cycle. Their LFSRs are transparent during the reset, and in the simulation three ones run in as it ends, which gives the DMC's first tick after 440 cycles in place of 1,020. How far they
run on a chip is a matter of delays that such a simulation doesn't have, so ratnes starts from zero in both cases. In the PUT case the simulation does too, and the DMC's first
fetches come in the same cycles.


## A `$4011` write in the output unit's cycle

[APU_DMC](https://www.nesdev.org/wiki/APU_DMC) says that if the output unit changes the level at the same time, "the output
level is occasionally not changed properly", without a rule. The rule comes from the transistor netlist of the
[Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03), run at switch level with the five channels' levels read in every cycle:

| Old level | Next bit of the sample | Level after the cycle |
|---|---|---|
| 0 to 125 | 1 | old level + 2, with bit 0 of the written value |
| 2 to 127 | 0 | old level - 2, with bit 0 of the written value |
| 126, 127 | 1 | the written value |
| 0, 1 | 0 | the written value |

Six of the seven bits are an up/down counter, and bit 0 stands beside it. A write in any other cycle just sets the level.
80 random programs of 9,000 cycles had 14 such writes, and ten more programs wrote `$4011` in every phase of the output
unit from levels at and near both ends; all follow the table. No console was measured. Tests: `tests/test_apu22.py`
(`test_dmc_4011_write_in_the_output_units_cycle`).

## When a channel starts and stops

Until 2026-12-31 a write to a sound register worked at once in ratnes, except for the length counter's halt flag and its load. On the chip
most of them go through a latch that opens in every second cycle. We ran the netlist of the
[Visual 2A03](https://www.nesdev.org/wiki/Visual_2A03) at switch level, read the five channels' levels in every cycle, and wrote down the rules that
give the same levels in every one of 2,625 programs. Of these, 2,098 aim one write at a clock of the frame counter, or at one of the cycles around it, and the rest are
random. **No console was measured.** What consoles have shown, by the test ROMs of blargg and others, fits.

Then we asked a second chip, an RP2A03G that the authors of [emu-russia/breaks](https://github.com/emu-russia/breaks) read from photographs, independently
of the first. On the 574 programs of `tests/test_sound_levels.py` its five channels have the same levels in every cycle. One gate had to be
corrected for that: in the project's Verilog a pulse channel falls silent with a period below 4. The gate does have an input for bit 2 on the chip, but
[nothing is connected to it](https://www.nesdev.org/wiki/Talk:APU_Sweep), and blargg found the limit of 8 on
[a NES of 1988](https://www.nesdev.org/apu_ref.txt).

The two halves of an APU cycle are called PUT and GET here ([DMA](https://www.nesdev.org/wiki/DMA)). The latches take what the CPU has written on PUT
cycles, and the counters and timers run on GET cycles.

**Length counter** ([wiki](https://www.nesdev.org/wiki/APU_Length_Counter))

- A 0 in the channel's bit of `$4015` reaches the latch with the next PUT cycle, and the GET cycle after it empties the counter. So the channel
  goes on for one cycle after a write on PUT, and for two after one on GET.
- A load makes the channel audible in its own cycle, also if it is off. A channel that is off loses the counter again with the next GET cycle.
  So `$4015` and a load in neighbouring cycles, as a read-modify-write instruction could make them, aren't the same as with a cycle between them.
- A load in the cycle of a half-frame clock is lost if the counter was running, halted or not. If it was empty, it takes the value whole.
- The halt flag counts from the cycle after the write on.

**Envelope, sweep and linear counter** ([envelope](https://www.nesdev.org/wiki/APU_Envelope), [sweep](https://www.nesdev.org/wiki/APU_Pulse#Sweep_unit),
[triangle](https://www.nesdev.org/wiki/APU_Triangle))

- The flags that restart them (the envelope's start, the sweep's reload, the triangle's reload) count from the cycle after the write on. A write in
  the cycle of the clock isn't seen by it, and is there for the next one. But if the flag was up already, that clock serves both, and the
  second one is lost. For the linear counter this only holds with the control flag clear, since the flag stays up otherwise.
- All settings work at once, also in the cycle of a clock: volume, loop and constant volume, the linear counter's value and control flag, the sweep's enable bit, divider
  period and shift, and what they mean for muting.
- The sweep's new period is the sum that the adder showed in the cycle before. A write to the channel's period or to the sweep register in the cycle
  of the clock decides only whether the period changes, not to what.
- The sum has eleven bits and no sign: on the first channel, period 0 with negate on and shift 0 would give `$7FF`.
- **The sweep leaves the period alone while the length counter is empty.** The
  [wiki](https://www.nesdev.org/wiki/APU_Pulse#Sweep_unit) doesn't name this condition. A program can hear it: switch a channel off, let the sweep clock a few
  times, and switch it on again without a new period.

**What comes out**

- The pulse channels have a latch before the output, which opens on PUT cycles. It holds whether the channel plays: length counter, muting and the
  wave's step. The sequencer steps on GET cycles, so the step is heard one cycle later, and so are a stop and a start. The volume
  doesn't go through the latch.
- The noise has one for its register's bit. An empty length counter silences it at once, though.
- The triangle and the samples have none.
- `$4003` and `$4007` put the wave back to its first step, except on a GET cycle in which the sequencer steps anyway. Then the step wins.

Tests: `tests/test_sound_levels.py` plays 574 of the programs and compares the levels in each cycle with the recordings in
`tools/hwtests/sound_expected.txt` (`tools/hwtests/sound.py` makes them). For each rule above we turned the rule around in a model and made sure that
at least one of the programs notices. Single cases are in `tests/test_apu.py` and `tests/test_pin_apu.py`.

The published netlist isn't right everywhere. Its table of the noise's periods has a switch too many, so rate 12 takes 964 cycles in it, where the other fifteen
rates are exactly the known ones and consoles take [762](https://www.nesdev.org/wiki/APU_Noise). `tools/hwtests/netlist.py` leaves it out.

`UNPINNED`: all of this on the 2A07, which gets the same rules, and on other revisions of the 2A03.

## The chips' own tables

The timers of the noise and the samples and the frame counter are shift registers, each with a table of switches that says where it starts or
ends. emu-russia/breaks has these tables from photographs, of an
[RP2A03G](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/APU/noise.md) and of a PAL console's
[2A07](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/APU/pal.md). `tests/test_chip_tables.py` steps the registers and turns both
sets into CPU cycles. All 64 periods of the noise and the samples and all ten steps of the frame counter are the ones that ratnes has. For PAL
no test ROM measures the noise, the samples or the first and third step, so this is the evidence for them.

The PAL picture chip, the [2C07](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/pal.md), has tables for the lines and the
dots. They say what ratnes does: a line ends after dot 340 and a frame after line 311, the vertical blank's flag goes up on line 241 and
rendering begins again on line 311, line 0 is black, and OAM's refresh begins on line 265. The project also finds that the circuit that leaves out a dot on
NTSC does something else on PAL. Not in these tables: in which dots of a line OAM's address counts during the refresh, and when a write to `$2003`
or `$2004` arrives then.

## The MMC3's filter on A12 (`A12_LOW_THRESHOLD`)

The MMC3 clocks its counter when PPU A12 rises, if the line was low long enough before. ratnes asked for four falls of M2
until December 2026, because three had let `mmc3_test/4-scanline_timing.nes` count the gap at the start of each line.
Since dot 0 of a line puts out its pattern address, that gap is gone, and three pass as well.

- **The chip**: three flip-flops in a row, clocked as M2 falls and all cleared while A12 is high. "The IRQ timer is ticked
  after PPU_A12 has been low for 3 falling edges of M2" ([a study of the MMC3C's
  die](https://github.com/furrtek/SiliconRE/tree/master/Nintendo/MMC3C)), and the
  [wiki](https://www.nesdev.org/wiki/MMC3#IRQ_Specifics) has the same number.
- **What it changes**: with the background at `$1000`, A12 is low for 8 dots where an odd frame leaves out a dot. Those hold two
  or three falls of M2. Two frames last a whole number of CPU cycles, so a console that is started in one of 8 of the 12
  phases gets a clock too many in every second frame, and in the other 4 it never does.
- **On a console**: the wiki says that in *Wario's Woods* "with some PPU-CPU reset alignments the bottom line of the green
  grass of the play area may flicker black on the rightmost ~48 pixels". Pictures of four frames in a row from ratnes, in all 12
  phases: in 8 of them line 215, at the foot of the play area, changes from frame to frame, from a column between 205 and 220 to
  its right end, and in the other 4 it does not.
- **Test**: `tests/test_mmc3_a12.py`. Which phases shake is UNPINNED.

## A hardware measurement that fits only some power-on phases

A real *Alien 3* cartridge with Acclaim's MC-ACC [counted 241 interrupts in a frame](https://forums.nesdev.org/viewtopic.php?p=128148#p128148)
with a latch of 0. The post doesn't say in which phase of the dividers. ratnes counts 241 in eight of the twelve NTSC
phases and 226 in the other four, and since the PPU's start moved by six dots (2026-12-22,
`nes::clock::RELEASE_LEAD`) the default phase is one of those four. The test's handler writes `$C001` within a few dots of the
last of the line's eight A12 pulses; two cycles later it counts 241 in every phase. The post doesn't give its handler's
code, so 226 has no measurement for or against it. `tests/test_mcacc.py` holds all twelve counts.

## The 2A07 halts at opcodes

The 2A03 can be halted for DMA in any cycle in which its core reads. The 2A07, the processor of PAL consoles, can be halted only in a cycle
that fetches an opcode: where the 2A03 looks at the core's R/W line, the 2A07 seems to look at SYNC. That is why a PAL console never loses a
button press to a sample. It also moves nearly every sample fetch: the fetch waits for the next opcode, up to seven cycles, and takes 3 cycles
as often as 4.

- **Measured** by lidnariq on a PAL chip's bus, 4 April 2025, https://forums.nesdev.org/viewtopic.php?p=300927 : three loops with a sample at
  rate `$F`. `tests/test_pal_dma_traces.py` has ratnes run the same loops. It halts at the same opcodes, for as many cycles, at the same
  distances. The first loop also settles which half of the APU's cycle the fetch is due in: with the other half it comes out otherwise. In our copy of
  the post the distances of that loop stand one line off; the lengths of its instructions allow only one order.
- **Argued** there, not measured (https://forums.nesdev.org/viewtopic.php?p=300912 and the posts after it): SYNC; that the first cycle of an
  interrupt's sequence counts as the fetch of an opcode, which it is; that sprite DMA is as on the 2A03, since a store to `$4014` is followed by
  an opcode.
- ratnes until 2026: halted at any read and hid the repeated reads of `$2000-$401F`. Mesen 2.1.1 has the rule too.
- `UNPINNED`: the fetch that is aborted after one cycle, and the second fetch after a one-byte sample, on the 2A07 (they follow the rule, with "no
  opcode" in the place of "a write"); the first cycle of an interrupt; a jammed 2A07, whose sample channel then gets no bytes; programs that run
  from `$2000` to `$401F`, whose opcodes DMA reads again as on the 2A03.

## Not yet run

- `test_cpu.py::test_sync_and_rdy_drop` on the `cpu_rdy_halts_writes` mutant (requires Rattle test compiler).
- Automated menu navigation into `240pee`'s timing screen to read the displayed `NTSC`/`PAL`/`Dendy` string.


## Repeatable mutation tool (`tools/pin/unpinned.py`)

`tools/pin/unpinned.py` automates listing the remaining `UNPINNED` sites under `crates/` and
running batched mutation checks headless in a single builder invocation without modifying the
source tree:

```sh
# List every UNPINNED site (file, line, constant, current value, kind, proof status)
python3 -B tools/pin/unpinned.py list
python3 -B tools/pin/unpinned.py list --crate apu --crate ppu --json

# Dry-run mutant generation (±1, pair ±1, range bounds, bool flip, array elements)
python3 -B tools/pin/unpinned.py mutate --force-unproved --dry-run \
    --select crates/apu/src/frame.rt:79 --select crates/ppu/src/lib.rt:33

# Explicit target/alternatives when the UNPINNED comment sits on a struct field or prose line
python3 -B tools/pin/unpinned.py mutate --force-unproved --dry-run \
    --target crates/nes/src/clock.rt:61:read_at=4,6

# Run a batch on the shared builder (mutates only a copy under /work/unpin)
RATNES_TIMEOUT=300 tools/builder.sh run python3 -B tools/pin/unpinned.py mutate \
    --force-unproved \
    --select crates/apu/src/frame.rt:79 \
    --select crates/apu/src/frame.rt:164 \
    --select crates/apu/src/frame.rt:223 \
    --select crates/ppu/src/lib.rt:33 \
    --select crates/ppu/src/lib.rt:598 \
    --tests tests/test_pin_apu.py tests/test_apu.py tests/test_pin_ppu.py
```

Key behaviours (covered by `tests/test_pin_tool.py` on a synthetic tree, no builder required):

- **Source tree untouched.** Copies the tree into `--work` (default `/work/unpin` inside the
  sandbox, else a temp directory), refuses a `--work` path inside the source tree, restores
  each mutated file from the original bytes after each mutant, and checks SHA-256 hashes of
  the source files at the end.
- **Proof guard.** Detects files carrying proofs (`ensures`, `requires`, `ghost`, `invariant`,
  `#[total]`, `#![total]`, `.antt` files, or crates with `#![total]` / `proofs/*.antt`) and
  refuses to mutate them by default.
  - Pass `--allow-proved` to run the prover (`--prover-cmd`, or `bazel build //crates/<crate>`
    when `bazel` is available) and report which proof goals each mutant breaks **instead of**
    running tests.
  - Pass `--force-unproved` to explicitly run an unproved test batch against mutants (matching
    the unproved pass above).
- **Minimal rebuilds without stale binaries.** Infers build targets from `--tests` (`apucheck`,
  `ppucheck`, `cpucheck`, `cartcheck`, `statecheck`, `liftcheck`, `dev`) and tracks
  `dirty_targets` across crate switches so a restored crate's executable is rebuilt before the
  next mutant runs. Grouping same-crate selectors minimizes rebuilds.
- **Documented alternatives.** Use `--alts`, `--alt-expr OLD=>NEW`, `--array-indices`,
  `--all-elements`, or `--manifest path.json` for non-`±1` mutations.
- **Note on synthetic vs hardware tests.** Passing `tests/test_pin_*.py` or unit tests in
  `tests/` kills mutants synthetically; only hardware test ROMs remove an `UNPINNED` mark.

### Demonstration run (five real constants, synthetic tests)

Ran headless via `tools/builder.sh run` (command above, `RATNES_TIMEOUT=300`):

```text
File:Line                    Constant                  Mutant     Status    Killed By / Detail                                                                        Time
---------------------------  ------------------------  ---------  --------  ----------------------------------------------------------------------------------------  ----
crates/apu/src/frame.rt:79   self.pending_delay        3/2        KILLED    test_pin_apu.FrameCounterResetDelayPinTests.test_frame_counter_reset_delay_both_parities  0.6s
crates/apu/src/frame.rt:79   self.pending_delay        5/4        KILLED    test_pin_apu.FrameCounterResetDelayPinTests.test_frame_counter_reset_delay_both_parities  0.6s
crates/apu/src/frame.rt:164  arm_7457                  7456       KILLED    test_apu.FrameCounterTests.test_ntsc_4step_exact_timings                                  0.6s
crates/apu/src/frame.rt:164  arm_7457                  7458       KILLED    test_apu.FrameCounterTests.test_ntsc_4step_exact_timings                                  0.6s
crates/apu/src/frame.rt:223  arm_8313                  8312       KILLED    test_apu.FrameCounterTests.test_pal_4step_exact_timings                                   0.7s
crates/apu/src/frame.rt:223  arm_8313                  8314       KILLED    test_apu.FrameCounterTests.test_pal_4step_exact_timings                                   0.6s
crates/ppu/src/lib.rt:33     DEFAULT_LATCH_DECAY_DOTS  3_221_589  SURVIVED  -                                                                                         1.2s
crates/ppu/src/lib.rt:33     DEFAULT_LATCH_DECAY_DOTS  3_221_591  SURVIVED  -                                                                                         0.7s
crates/ppu/src/lib.rt:598    dot                       256        KILLED    test_pin_ppu.ScrollCopyPinTests.test_copy_horizontal_visible_at_dot_257                   0.6s
crates/ppu/src/lib.rt:598    dot                       258        KILLED    test_pin_ppu.ScrollCopyPinTests.test_copy_horizontal_visible_at_dot_257                   0.6s

Summary (10 mutant(s)): KILLED=8, SURVIVED=2
```

Notice the `1.2s` on the first PPU mutant (`DEFAULT_LATCH_DECAY_DOTS = 3_221_589`): switching
from `apu` to `ppu` rebuilt clean `apucheck` alongside the mutated `ppucheck` before running
tests.

## Full mutation sweep (Round 2, `tools/pin/unpinned.py`)

Batched headless sweeps run on the shared builder via `tools/pin/unpinned.py --force-unproved`
using the three manifests in `tools/pin/` (`manifest_apu.json`, `manifest_ppu.json`,
`manifest_nes.json`). All numeric values were mutated at `±1`, and dot/cycle positions at
`±1` and `±2` (clamped at 0 for unsigned literals). All kills below are **synthetic / unit**
tests (`tests/test_apu.py`, `tests/test_pin_apu.py`, `tests/test_ppu.py`, `tests/test_pin_ppu.py`,
`tests/test_ppu_regions.py`, `tests/test_console.py`, `tests/test_nes.py`,
`tests/test_region_dma.py`, `tests/test_region_timing.py`, `tests/test_timing.py`); hardware
test ROM verdicts remain in the sections above.

Totals measured: **APU** 264 mutants (`KILLED=201, SURVIVED=63`), **PPU** 186 mutants
(`KILLED=132, SURVIVED=54`), **NES** 74 mutants (`KILLED=28, SURVIVED=46`).
Total: **524 mutants measured** (`KILLED=361, SURVIVED=163`).

| Site | Constant | Value | Mark | Mutant verdicts & killing test | Survivor note / what pins it |
| --- | --- | --- | --- | --- | --- |
| `crates/apu/src/frame.rt:79` | `reset_pending_delay` | `4/3` | UNPINNED (HW) | `2/1`: KILLED (FrameCounterResetDelayPinTests.test_frame_counter_reset_delay_both_parities); `3/2`: KILLED (FrameCounterResetDelayPinTests.test_frame_counter_reset_delay_both_parities); `5/4`: KILLED (FrameCounterResetDelayPinTests.test_frame_counter_reset_delay_both_parities); `6/5`: KILLED (FrameCounterResetDelayPinTests.test_frame_counter_reset_delay_both_parities) | This constant is gone since 2026-12-30, and the test with it: ["What a reset leaves of the APU"](#what-a-reset-leaves-of-the-apu) |
| `crates/apu/src/frame.rt:100` | `write_pending_delay` | `4/3` | pinned | `2/1`: KILLED (FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, FrameCounterTests.test_4017_write_delay_both_parities, +6); `3/2`: KILLED (FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, FrameCounterTests.test_4017_write_delay_both_parities, +6); `5/4`: KILLED (EnvelopeTests.test_decay_stops_at_zero_when_no_loop, EnvelopeTests.test_decay_with_loop, +11); `6/5`: KILLED (EnvelopeTests.test_decay_stops_at_zero_when_no_loop, EnvelopeTests.test_decay_with_loop, +12) | — |
| `crates/apu/src/frame.rt:164` | `ntsc_step_1` | `7457` | UNPINNED (HW) | `7455`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `7456`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `7458`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `7459`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:167` | `ntsc_step_2` | `14913` | pinned | `14911`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `14912`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `14914`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `14915`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:171` | `ntsc_step_3` | `22371` | pinned | `22369`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `22370`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `22372`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `22373`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:174` | `ntsc_irq_set_1` | `29828` | pinned | `29826`: KILLED (FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, FrameCounterTests.test_ntsc_4step_exact_timings); `29827`: KILLED (FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, FrameCounterTests.test_ntsc_4step_exact_timings); `29829`: KILLED (FrameCounterTests.test_4017_inhibit_clears_irq, FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, +1); `29830`: KILLED (FrameCounterTests.test_4017_inhibit_clears_irq, FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, +1) | — |
| `crates/apu/src/frame.rt:182` | `ntsc_step_4_irq_set_2` | `29829` | pinned | `29827`: KILLED (FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, FrameCounterTests.test_ntsc_4step_exact_timings); `29828`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `29830`: KILLED (FrameCounterTests.test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq, FrameCounterTests.test_ntsc_4step_exact_timings); `29831`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:189` | `ntsc_4step_reset` | `29830` | pinned | `29828`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `29829`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `29831`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings); `29832`: KILLED (FrameCounterTests.test_ntsc_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:195` | `ntsc_5step_half` | `37281` | pinned | `37279`: KILLED (FrameCounterTests.test_ntsc_5step_exact_timings); `37280`: KILLED (FrameCounterTests.test_ntsc_5step_exact_timings); `37282`: KILLED (FrameCounterTests.test_ntsc_5step_exact_timings); `37283`: KILLED (FrameCounterTests.test_ntsc_5step_exact_timings) | — |
| `crates/apu/src/frame.rt:201` | `ntsc_5step_reset` | `37282` | unmarked (finding) | `37280`: KILLED (FrameCounterTests.test_ntsc_5step_exact_timings); `37281`: **SURVIVED**; `37283`: **SURVIVED**; `37284`: **SURVIVED** | Fixed synthetically: added `test_pin_apu.py::test_ntsc_5step_wrap_at_37282` (NESdev `APU_Frame_Counter`). HW: `blargg_apu_2005.07.30/06.len_timing_mode1.nes` (if extended past wrap). |
| `crates/apu/src/frame.rt:223` | `pal_step_1` | `8313` | UNPINNED (HW) | `8311`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `8312`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `8314`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `8315`: KILLED (FrameCounterTests.test_pal_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:226` | `pal_step_2` | `16627` | pinned | `16625`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `16626`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `16628`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `16629`: KILLED (FrameCounterTests.test_pal_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:232` | `pal_step_3` | `24939` | UNPINNED (HW) | `24937`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `24938`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `24940`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `24941`: KILLED (FrameCounterTests.test_pal_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:238` | `pal_irq_set_1` | `33252` | pinned | `33250`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33251`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33253`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33254`: KILLED (FrameCounterTests.test_pal_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:245` | `pal_step_4_irq_set_2` | `33253` | pinned | `33251`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33252`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33254`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33255`: KILLED (FrameCounterTests.test_pal_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:252` | `pal_4step_reset` | `33254` | pinned | `33252`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33253`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33255`: KILLED (FrameCounterTests.test_pal_4step_exact_timings); `33256`: KILLED (FrameCounterTests.test_pal_4step_exact_timings) | — |
| `crates/apu/src/frame.rt:260` | `pal_5step_half` | `41565` | pinned | `41563`: KILLED (FrameCounterTests.test_pal_5step_exact_timings); `41564`: KILLED (FrameCounterTests.test_pal_5step_exact_timings); `41566`: KILLED (FrameCounterTests.test_pal_5step_exact_timings); `41567`: KILLED (FrameCounterTests.test_pal_5step_exact_timings) | — |
| `crates/apu/src/frame.rt:266` | `pal_5step_reset` | `41566` | unmarked (finding) | `41564`: KILLED (FrameCounterTests.test_pal_5step_exact_timings); `41565`: **SURVIVED**; `41567`: **SURVIVED**; `41568`: **SURVIVED** | Fixed synthetically: added `test_pin_apu.py::test_pal_5step_wrap_at_41566` (NESdev `APU_Frame_Counter`). HW: `pal_apu_tests/06.len_timing_mode1.nes` (if extended past wrap). |
| `crates/apu/src/dmc.rt:9` | `DMC_RATE_NTSC` | `16 entries` | unmarked (finding) | KILLED (2): [15]=53, [15]=55 by DmcTests.test_dmc_address_wrap_and_loop, DmcTests.test_short_sample_playback_and_rate_tables; DmcTests.test_short_sample_playback_and_rate_tables; SURVIVED (30): [0]=427, [0]=429, [1]=379, [1]=381, [2]=339, [2]=341, [3]=319, [3]=321, [4]=285, [4]=287, [5]=253, [5]=255, [6]=225, [6]=227, [7]=213, [7]=215, [8]=189, [8]=191, [9]=159, [9]=161, [10]=141, [10]=143, [11]=127, [11]=129, [12]=105, [12]=107, [13]=83, [13]=85, [14]=71, [14]=73 | Fixed synthetically: added `test_pin_apu.py::test_dmc_rate_table_ntsc_all_16` (NESdev `APU_DMC`). HW: no ROM in suite measures all 16 `$4010` rates. |
| `crates/apu/src/dmc.rt:19` | `DMC_RATE_PAL` | `16 entries` | UNPINNED (HW) | ALL 32 KILLED (DmcTests.test_short_sample_playback_and_rate_tables, PalTablePinTests.test_dmc_rate_table_pal_all_16; PalTablePinTests.test_dmc_rate_table_pal_all_16) | — (all 16 killed synthetically by `test_pin_apu.py::test_dmc_rate_table_pal_all_16`). |
| `crates/apu/src/noise.rt:12` | `NOISE_PERIOD_NTSC` | `16 entries` | unmarked (finding) | KILLED (5): [0]=3, [0]=5, [2]=15, [2]=17, [9]=255 by NoiseTests.test_noise_mode0_and_mode1_sequences_ntsc; NoiseTests.test_noise_period_tables_ntsc_and_pal; SURVIVED (27): [1]=7, [1]=9, [3]=31, [3]=33, [4]=63, [4]=65, [5]=95, [5]=97, [6]=127, [6]=129, [7]=159, [7]=161, [8]=201, [8]=203, [9]=253, [10]=379, [10]=381, [11]=507, [11]=509, [12]=761, [12]=763, [13]=1015, [13]=1017, [14]=2033, [14]=2035, [15]=4067, [15]=4069 | Fixed synthetically: added `test_pin_apu.py::test_noise_period_table_ntsc_all_16` (NESdev `APU_Noise`). HW: no ROM in suite measures all 16 `$400E` periods. |
| `crates/apu/src/noise.rt:22` | `NOISE_PERIOD_PAL` | `16 entries` | UNPINNED (HW) | ALL 32 KILLED (NoiseTests.test_noise_period_tables_ntsc_and_pal, PalTablePinTests.test_noise_period_table_pal_all_16; PalTablePinTests.test_noise_period_table_pal_all_16) | — (all 16 killed synthetically by `test_pin_apu.py::test_noise_period_table_pal_all_16`). |
| `crates/apu/src/length.rt:10` | `LENGTH_TABLE_0_15` | `16 entries` | pinned | ALL 32 KILLED (FrameCounterTests.test_4017_write_delay_both_parities, FrameCounterTests.test_ntsc_4step_exact_timings, +5; FrameCounterTests.test_ntsc_4step_exact_timings, FrameCounterTests.test_ntsc_5step_exact_timings, +4; LengthCounterTests.test_all_32_length_table_entries) | — |
| `crates/apu/src/length.rt:11` | `LENGTH_TABLE_16_31` | `16 entries` | pinned | ALL 32 KILLED (LengthCounterTests.test_all_32_length_table_entries) | — |
| `crates/ppu/src/lib.rt:33` | `DEFAULT_LATCH_DECAY_DOTS` | `3_221_590` | UNPINNED | `3_221_589`: **SURVIVED**; `3_221_591`: **SURVIVED** | Analog/temperature-dependent (~600 ms by the readme of blargg's `ppu_open_bus`, but "3ms to 30ms" for the first bit by NESdev `PPU_registers`); no HW ROM or exact synth test can pin ±1 dot. |
| `crates/ppu/src/lib.rt:44` | `PPUDATA_READ_DELAY_DOTS` | `6` | UNPINNED (HW) | `4`: KILLED (PpuAccuracyTests.test_ale_read_conflict_fills_buffer_and_holds_latch, PpuAccuracyTests.test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0, +2); `5`: KILLED (PpuAccuracyTests.test_ale_read_conflict_fills_buffer_and_holds_latch, PpuAccuracyTests.test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0, +2); `7`: KILLED (PpuRegisterTests.test_2007_during_rendering_increments_coarse_x_and_y, PpuAccuracyTests.test_ale_read_conflict_fills_buffer_and_holds_latch, +3); `8`: KILLED (PpuRegisterTests.test_2007_during_rendering_increments_coarse_x_and_y, PpuAccuracyTests.test_ale_read_conflict_fills_buffer_and_holds_latch, +3) | — (killed synthetically; HW range `5..=6` per AccuracyCoin `ALE + Read` / `$2007 Stress Test`). |
| `crates/ppu/src/lib.rt:55` | `PPUDATA_READ_COOLDOWN_DOTS` | `6` | UNPINNED (HW) | `4`: **SURVIVED**; `5`: **SURVIVED**; `7`: KILLED (PpuRegisterTests.test_2007_buffer_increment_and_palette_special_case, PpuPaletteTests.test_ppudata_back_to_back_read_cooldown); `8`: KILLED (PpuRegisterTests.test_2007_buffer_increment_and_palette_special_case, PpuPaletteTests.test_ppudata_back_to_back_read_cooldown) | `4, 5` survived synth (`7, 8` killed); HW range `4..=6` (`3` fails `double_2007_read.nes`, `7` fails 3 AC tests). Alignment-dependent; synth could pin default `6` only if modelling a fixed alignment. |
| `crates/ppu/src/lib.rt:67` | `MASK_RENDER_DELAY_DOTS` | `2` | UNPINNED (HW) | `0`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_horizontal_visible_at_dot_257, +26); `1`: **SURVIVED**; `3`: **SURVIVED**; `4`: KILLED (PpuAccuracyTests.test_bg_serial_in_shifts_ones_into_high_bitplane, PpuAccuracyTests.test_misaligned_oam2_address_and_frozen_overflow, +1) | `1, 3` survived synth (`0, 4` killed); HW range `2..=3` (`1` fails 2 AC, `4` fails 2 AC). Console-dependent delay (2..5 dots, NESdev `PPU_registers#PPUMASK`). |
| `crates/ppu/src/lib.rt:76` | `V_COPY_DELAY_DOTS` | `3` | UNPINNED (HW) | `1`: KILLED (PpuAccuracyTests.test_hybrid_address_nt_fetch_uses_new_high_and_old_low); `2`: KILLED (PpuAccuracyTests.test_hybrid_address_nt_fetch_uses_new_high_and_old_low); `4`: KILLED (PpuAccuracyTests.test_hybrid_address_nt_fetch_uses_new_high_and_old_low); `5`: KILLED (PpuAccuracyTests.test_hybrid_address_nt_fetch_uses_new_high_and_old_low) | — (killed synthetically; HW `>= 3` per AccuracyCoin `Hybrid Addresses`). |
| `crates/ppu/src/lib.rt:404` | `vblank_set_dot` | `1` | pinned | `0`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +3); `2`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +4); `3`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +4) | — |
| `crates/ppu/src/lib.rt:410` | `pal_forced_oam_refresh` | `lines 265..=310, dot>=1, even` | UNPINNED | `line>=264`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310); `line>=266`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310); `line<=309`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310); `line<=311`: **SURVIVED**; `dot>=0`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310); `dot>=2`: **SURVIVED**; `odd_parity`: **SURVIVED** | `line<=311, dot>=2, odd_parity` survived synth (no PAL 2C07 HW ROM in suite). Needs PAL 2C07 `$2004` timing ROM; exact parity and dot 340 edge are undocumented on NESdev `PPU_OAM`. |
| `crates/ppu/src/lib.rt:538` | `vis_oam_corrupt_dot` | `1` | unmarked (finding) | `0`: **SURVIVED**; `2`: **SURVIVED**; `3`: **SURVIVED** | `0, 2, 3` survived synth; `test_oam_row_corruption_deferred_until_dot_1` only checks corruption happens before end of scanline. HW: AccuracyCoin `Sprite Evaluation / OAM Corruption`. Synth could inspect OAM row right after dot 0 vs dot 1. |
| `crates/ppu/src/lib.rt:542` | `vis_dot0_check` | `0` | unmarked (finding) | `1`: **SURVIVED**; `2`: KILLED (PpuAccuracyTests.test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0) | `1` survived synth (`2` killed). HW: `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` / AccuracyCoin `BG Serial In` (odd-frame skip RD half at `(0,0)`). |
| `crates/ppu/src/lib.rt:565` | `vis_counting_reset_dot1` | `1` | unmarked (finding) | `0`: **SURVIVED**; `2`: **SURVIVED**; `3`: **SURVIVED** | `0, 2, 3` survived synth. HW: AccuracyCoin `Advanced Sprite Evaluation / Stale Sprite Shift Regs`. Synth could inspect `counting_reset_pending` effect at `(0,0)` vs `(0,1)`. |
| `crates/ppu/src/lib.rt:572` | `vis_sprite_clear_end` | `64` | pinned | `62`: KILLED (PalDendyBorderTests.test_pal_sprite0_hit_works_inside_border, PpuRenderingTests.test_8x16_sprites, +9); `63`: KILLED (PalDendyBorderTests.test_pal_sprite0_hit_works_inside_border, PpuRenderingTests.test_8x16_sprites, +9); `65`: KILLED (PalDendyBorderTests.test_pal_sprite0_hit_works_inside_border, PpuRenderingTests.test_8x16_sprites, +8); `66`: KILLED (PalDendyBorderTests.test_pal_sprite0_hit_works_inside_border, PpuRenderingTests.test_8x16_sprites, +9) | — |
| `crates/ppu/src/lib.rt:579` | `vis_inc_y_dot` | `256` | pinned | `254`: KILLED (PpuAccuracyTests.test_2007_during_rendering_no_double_increment_dot16_and_dot256); `255`: KILLED (PpuAccuracyTests.test_2007_during_rendering_no_double_increment_dot16_and_dot256); `257`: KILLED (PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, PpuRenderingTests.test_scrolled_background_crossing_nametables, +1); `258`: KILLED (PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, PpuRenderingTests.test_scrolled_background_crossing_nametables, +1) | — |
| `crates/ppu/src/lib.rt:584` | `vis_flush_px254_dot` | `257` | pinned | `255`: KILLED (PalDendyBorderTests.test_dendy_border_crops_to_252x239, PalDendyBorderTests.test_pal_border_crops_to_252x239, +6); `256`: KILLED (PalDendyBorderTests.test_dendy_border_crops_to_252x239, PalDendyBorderTests.test_pal_border_crops_to_252x239, +6); `258`: KILLED (PalDendyBorderTests.test_dendy_border_crops_to_252x239, PalDendyBorderTests.test_ntsc_has_no_border, +7); `259`: KILLED (PpuPaletteTests.test_video_output_pipe_delays_grayscale_two_dots, PpuRenderingTests.test_scrolled_background_crossing_nametables, +1) | — |
| `crates/ppu/src/lib.rt:586` | `vis_flush_px255_dot` | `258` | pinned | `256`: KILLED (PalDendyBorderTests.test_dendy_border_crops_to_252x239, PalDendyBorderTests.test_ntsc_has_no_border, +7); `257`: KILLED (PalDendyBorderTests.test_dendy_border_crops_to_252x239, PalDendyBorderTests.test_ntsc_has_no_border, +7); `259`: KILLED (PpuPaletteTests.test_video_output_pipe_delays_grayscale_two_dots); `260`: KILLED (PpuPaletteTests.test_video_output_pipe_delays_grayscale_two_dots) | — |
| `crates/ppu/src/lib.rt:602` | `vis_copy_horiz_dot` | `257` | UNPINNED (HW) | `255`: KILLED (ScrollCopyPinTests.test_copy_horizontal_visible_at_dot_257, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +3); `256`: KILLED (ScrollCopyPinTests.test_copy_horizontal_visible_at_dot_257, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +3); `258`: KILLED (ScrollCopyPinTests.test_copy_horizontal_visible_at_dot_257, PpuAccuracyTests.test_tv_bitwise_and_conflict_2007_and_2006); `259`: KILLED (ScrollCopyPinTests.test_copy_horizontal_visible_at_dot_257, PpuAccuracyTests.test_tv_bitwise_and_conflict_2007_and_2006) | — (killed synthetically by `test_pin_ppu.py`; HW range `257..=258`). |
| `crates/ppu/src/lib.rt:613` | `vis_dot339_reset_pending` | `339` | unmarked (finding) | `337`: **SURVIVED**; `338`: **SURVIVED**; `340`: KILLED (PpuRenderingTests.test_8x16_sprites, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +2) | `337, 338` survived synth (`340` killed) because `counting_reset_pending` is only applied at dot 340. HW: AccuracyCoin `Stale Sprite Shift Regs`. |
| `crates/ppu/src/lib.rt:616` | `vis_dot340_apply_reset` | `340` | pinned | `338`: KILLED (PpuRenderingTests.test_8x16_sprites, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +2); `339`: KILLED (PpuRenderingTests.test_8x16_sprites, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +2) | — |
| `crates/ppu/src/lib.rt:673` | `pre_dot339_reset_pending` | `339` | unmarked (finding) | `337`: **SURVIVED**; `338`: **SURVIVED**; `340`: KILLED (PpuAccuracyTests.test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0) | `337, 338` survived synth (`340` killed) for the same reason as line 613. HW: AccuracyCoin `Stale Sprite Shift Regs`. |
| `crates/ppu/src/lib.rt:676` | `pre_dot340_apply_reset` | `340` | pinned | `338`: KILLED (PpuAccuracyTests.test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0); `339`: KILLED (PpuAccuracyTests.test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0) | — |
| `crates/ppu/src/lib.rt:692` | `pre_vblank_clear_dot` | `1` | pinned | `0`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region, PpuTimingTests.test_vblank_and_nmi_exact_dots); `2`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region, PpuTimingTests.test_vblank_and_nmi_exact_dots, +1); `3`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region, PpuTimingTests.test_vblank_and_nmi_exact_dots, +1) | — |
| `crates/ppu/src/lib.rt:707` | `odd_skip_latch_dot` | `338` | unmarked (finding) | `336`: **SURVIVED**; `337`: **SURVIVED**; `339`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338); `340`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuTimingTests.test_odd_frame_skip_when_rendering_on, +1) | `336, 337` survived synth (`339, 340` killed). Pinned both ways on HW by `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`337` fails `#2`, `339` fails `#3`). Synth could toggle `$2001` between dots 337 and 338. |
| `crates/ppu/src/lib.rt:721` | `pre_oam2_overflow_clear` | `63/255` | unmarked (finding) | `62/255`: **SURVIVED**; `64/255`: **SURVIVED**; `63/254`: **SURVIVED**; `63/256`: **SURVIVED** | All 4 survived synth. HW: AccuracyCoin `Advanced Sprite Evaluation / Frozen OAM2 Increment` and `Sprite Evaluation / Misaligned OAM2 Address`. |
| `crates/ppu/src/lib.rt:724` | `pre_oam2_addr_clear` | `64/256` | unmarked (finding) | `63/256`: **SURVIVED**; `65/256`: **SURVIVED**; `64/255`: **SURVIVED**; `64/257`: **SURVIVED** | All 4 survived synth. HW: AccuracyCoin `Misaligned OAM2 Address` and `PPU Misc. / Address $2004 behavior`. |
| `crates/ppu/src/lib.rt:729` | `pre_inc_y_dot` | `256` | unmarked (finding) | `254`: **SURVIVED**; `255`: **SURVIVED**; `257`: **SURVIVED**; `258`: **SURVIVED** | Fixed synthetically: added `test_pin_ppu.py::ScrollCopyPinTests::test_inc_y_prerender_at_dot_256` (NESdev `PPU_scrolling#At_dot_256_of_each_scanline`). |
| `crates/ppu/src/lib.rt:741` | `pre_copy_horiz_dot` | `257` | UNPINNED (HW) | `255`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +3); `256`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +3); `258`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257); `259`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257) | — (killed synthetically by `test_pin_ppu.py`; HW `>= 257`). |
| `crates/ppu/src/lib.rt:749` | `pre_copy_vert_window` | `280..=304` | UNPINNED (HW) | `lo=278`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, PpuAccuracyTests.test_tv_bitwise_and_conflict_2007_and_2006); `lo=279`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, PpuAccuracyTests.test_tv_bitwise_and_conflict_2007_and_2006); `lo=281`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, PpuAccuracyTests.test_tv_bitwise_and_conflict_2007_and_2006); `lo=282`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, PpuAccuracyTests.test_tv_bitwise_and_conflict_2007_and_2006); `hi=302`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304); `hi=303`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304); `hi=305`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304); `hi=306`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304) | — (killed synthetically by `test_pin_ppu.py`). |
| `crates/ppu/src/timing.rt:50` | `dots_per_line` | `341 (NTSC)` | pinned | `339`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +24); `340`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +18); `342`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +19); `343`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +19) | — |
| `crates/ppu/src/timing.rt:51` | `visible_lines` | `240 (NTSC)` | pinned | `239`: KILLED (PpuRenderingTests.test_8x16_sprites, PpuRenderingTests.test_8x8_sprites_flips_priority_and_clipping, +3); `241`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +19) | — |
| `crates/ppu/src/timing.rt:52` | `post_render_line` | `240 (NTSC)` | unmarked (metadata) | `239`: **SURVIVED**; `241`: **SURVIVED** | Dead field: never read in `crates/ppu/src/`. |
| `crates/ppu/src/timing.rt:53` | `vblank_start_line` | `241 (NTSC)` | pinned | `239`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region, PpuTimingTests.test_2002_vblank_race_conditions, +1); `240`: KILLED (PpuTimingTests.test_2002_vblank_race_conditions, PpuTimingTests.test_vblank_and_nmi_exact_dots); `242`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region, PpuTimingTests.test_2002_vblank_race_conditions, +1); `243`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region, PpuTimingTests.test_2002_vblank_race_conditions, +1) | — |
| `crates/ppu/src/timing.rt:54` | `vblank_end_line` | `260 (NTSC)` | unmarked (metadata) | `259`: **SURVIVED**; `261`: **SURVIVED** | Dead field: never read in `crates/ppu/src/`. |
| `crates/ppu/src/timing.rt:55` | `pre_render_line` | `261 (NTSC)` | pinned | `259`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +9); `260`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +9); `262`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +13); `263`: KILLED (ScrollCopyPinTests.test_copy_horizontal_prerender_at_dot_257, ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, +13) | — |
| `crates/ppu/src/timing.rt:56` | `lines_per_frame` | `262 (NTSC)` | pinned | `260`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, VblankSuppressionTests.test_vblank_length_in_dots_per_region, +14); `261`: KILLED (ScrollCopyPinTests.test_copy_vertical_prerender_dots_280_to_304, VblankSuppressionTests.test_vblank_length_in_dots_per_region, +13); `263`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuTimingTests.test_odd_frame_skip_when_rendering_on, +5); `264`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuTimingTests.test_odd_frame_skip_when_rendering_on, +5) | — |
| `crates/ppu/src/timing.rt:57` | `odd_frame_skip` | `true (NTSC)` | pinned | `false`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuTimingTests.test_odd_frame_skip_when_rendering_on, +1) | — |
| `crates/ppu/src/timing.rt:58` | `vblank_suppress_enabled` | `true (NTSC)` | pinned | `false`: KILLED (PpuTimingTests.test_2002_vblank_race_conditions) | — |
| `crates/ppu/src/timing.rt:59` | `forced_oam_refresh` | `false (NTSC)` | pinned | `true`: KILLED (PpuAccuracyTests.test_prerender_dot0_oamaddr_ge_8_copies_row0) | — |
| `crates/ppu/src/timing.rt:66` | `dots_per_line` | `341 (PAL)` | [on the chip](#the-chips-own-tables) | `339`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, PalForcedOamRefreshTests.test_pal_oam_write_locked_on_lines_265_to_310, +2); `340`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, +1); `342`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, PalForcedOamRefreshTests.test_pal_oam_write_locked_on_lines_265_to_310, +2); `343`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, PalForcedOamRefreshTests.test_pal_oam_write_locked_on_lines_265_to_310, +2) | — (killed synthetically by `test_ppu_regions.py`). |
| `crates/ppu/src/timing.rt:67` | `visible_lines` | `240 (PAL)` | UNPINNED | `239`: **SURVIVED**; `241`: KILLED (PalDendyBorderTests.test_pal_prerender_dot0_does_not_copy_oam_row0, PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, +3) | `239` survived synth (`241` killed). No PAL PPU HW ROM in suite; synth could check rendering on scanline 239. |
| `crates/ppu/src/timing.rt:68` | `post_render_line` | `240 (PAL)` | UNPINNED (metadata) | `239`: **SURVIVED**; `241`: **SURVIVED** | Dead field: never read in `crates/ppu/src/`. |
| `crates/ppu/src/timing.rt:69` | `vblank_start_line` | `241 (PAL)` | [on the chip](#the-chips-own-tables) | `239`: KILLED (VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, VblankSuppressionTests.test_vblank_length_in_dots_per_region); `240`: KILLED (VblankSuppressionTests.test_pal_vblank_and_nmi_suppression); `242`: KILLED (VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, VblankSuppressionTests.test_vblank_length_in_dots_per_region); `243`: KILLED (VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, VblankSuppressionTests.test_vblank_length_in_dots_per_region) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:70` | `vblank_end_line` | `310 (PAL)` | UNPINNED (metadata) | `309`: **SURVIVED**; `311`: **SURVIVED** | Dead field: never read in `crates/ppu/src/`. |
| `crates/ppu/src/timing.rt:71` | `pre_render_line` | `311 (PAL)` | [on the chip](#the-chips-own-tables) | `309`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, VblankSuppressionTests.test_vblank_length_in_dots_per_region); `310`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, VblankSuppressionTests.test_vblank_length_in_dots_per_region); `312`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region); `313`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:72` | `lines_per_frame` | `312 (PAL)` | [on the chip](#the-chips-own-tables) | `310`: KILLED (PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, VblankSuppressionTests.test_vblank_length_in_dots_per_region); `311`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region); `313`: **SURVIVED**; `314`: **SURVIVED** | `313, 314` survived synth (`310, 311` killed) because `pre_render_line` wrapped on `>=` without full-frame count check at 312 vs 313 in `ppucheck` (caught by `test_timing.py` / `test_region_timing.py` on `ratnes-dev`). |
| `crates/ppu/src/timing.rt:73` | `odd_frame_skip` | `false (PAL)` | [on the chip](#the-chips-own-tables) | `true`: survived until 2026-12-31 | `true` is what NTSC has, and `VblankSuppressionTests.test_only_ntsc_leaves_out_a_dot` tells the two apart. |
| `crates/ppu/src/timing.rt:74` | `vblank_suppress_enabled` | `true (PAL)` | UNPINNED | `false`: KILLED (VblankSuppressionTests.test_pal_vblank_and_nmi_suppression) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:75` | `forced_oam_refresh` | `true (PAL)` | UNPINNED | `false`: KILLED (PalDendyBorderTests.test_pal_prerender_dot0_does_not_copy_oam_row0, PalForcedOamRefreshTests.test_pal_oam_addr_refreshes_lines_265_to_310, +1) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:83` | `dots_per_line` | `341 (Dendy)` | UNPINNED | `339`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +1); `340`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +1); `342`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +1); `343`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +1) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:84` | `visible_lines` | `240 (Dendy)` | UNPINNED | `239`: **SURVIVED**; `241`: KILLED (PalForcedOamRefreshTests.test_dendy_no_forced_oam_refresh, VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, +2) | `239` survived synth (`241` killed). No Dendy HW ROM in suite (#28). |
| `crates/ppu/src/timing.rt:85` | `post_render_line` | `240 (Dendy)` | UNPINNED (metadata) | `239`: **SURVIVED**; `241`: **SURVIVED** | Dead field: never read in `crates/ppu/src/`. |
| `crates/ppu/src/timing.rt:86` | `vblank_start_line` | `291 (Dendy)` | UNPINNED | `289`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241); `290`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241); `292`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +1); `293`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_dendy_vblank_starts_on_line_291_not_241, +1) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:87` | `vblank_end_line` | `310 (Dendy)` | UNPINNED (metadata) | `309`: **SURVIVED**; `311`: **SURVIVED** | Dead field: never read in `crates/ppu/src/`. |
| `crates/ppu/src/timing.rt:88` | `pre_render_line` | `311 (Dendy)` | UNPINNED | `309`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region); `310`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region); `312`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region); `313`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:89` | `lines_per_frame` | `312 (Dendy)` | UNPINNED | `310`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region); `311`: KILLED (VblankSuppressionTests.test_vblank_length_in_dots_per_region); `313`: **SURVIVED**; `314`: **SURVIVED** | `313, 314` survived synth (same as PAL line 72). |
| `crates/ppu/src/timing.rt:90` | `odd_frame_skip` | `false (Dendy)` | UNPINNED | `true`: survived until 2026-12-31 | `true` is what NTSC has, and `VblankSuppressionTests.test_only_ntsc_leaves_out_a_dot` tells the two apart. |
| `crates/ppu/src/timing.rt:91` | `vblank_suppress_enabled` | `true (Dendy)` | UNPINNED | `false`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:92` | `forced_oam_refresh` | `false (Dendy)` | UNPINNED | `true`: KILLED (PalForcedOamRefreshTests.test_dendy_no_forced_oam_refresh) | — (killed synthetically). |
| `crates/ppu/src/timing.rt:198` | `skip_last_dot` | `dots_per_line - 2` | pinned | `-1 (340)`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuTimingTests.test_odd_frame_skip_when_rendering_on, +1); `-3 (338)`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuTimingTests.test_odd_frame_skip_when_rendering_on, +1); `-4 (337)`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuTimingTests.test_odd_frame_skip_when_rendering_on, +1) | — |
| `crates/ppu/src/timing.rt:239` | `warming_up_clear` | `false` | UNPINNED | `true`: KILLED (PpuTimingTests.test_odd_frame_skip_latched_at_dot_338, PpuRegisterTests.test_warmup_ignores_ctrl_mask_scroll_addr_until_frame_end) | — (killed synthetically; HW needs frame-0 pre-render write test ROM). |
| `crates/ppu/src/registers.rt:150` | `vblank_suppress_dot1` | `dot == 1` | pinned | `0`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, +1); `2`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, +1); `3`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, +1) | — |
| `crates/ppu/src/registers.rt:155` | `vblank_suppress_dot2_3` | `dot == 2 || 3` | UNPINNED (PAL/Dendy) | `dot==2_only`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, +1); `dot==3_only`: KILLED (VblankSuppressionTests.test_dendy_vblank_and_nmi_suppression, VblankSuppressionTests.test_pal_vblank_and_nmi_suppression, +1); `dot==2..=4`: KILLED (PpuTimingTests.test_2002_vblank_race_conditions) | — (killed synthetically; HW width unverified on PAL/Dendy). |
| `crates/ppu/src/registers.rt:213` | `pal_2004_read_value` | `oam[oam_addr]` | UNPINNED | `0xFF`: KILLED (PpuRegisterTests.test_io_latch_per_bit_decay_2002_and_palette_2007) | — (killed synthetically; undocumented on NESdev `PPU_OAM`). |
| `crates/ppu/src/registers.rt:242` | `oam_data_write_glitch` | `wrapping_add(4) & 0xFC` | UNPINNED (PAL) | `+1`: KILLED (PalForcedOamRefreshTests.test_pal_oam_write_locked_on_lines_265_to_310, PpuRegisterTests.test_2004_oam_mask_and_during_rendering); `noop`: KILLED (PalForcedOamRefreshTests.test_pal_oam_write_locked_on_lines_265_to_310, PpuRegisterTests.test_2004_oam_mask_and_during_rendering) | — (killed synthetically; exact PAL write glitch unverified). |
| `crates/ppu/src/registers.rt:300` | `ppuaddr_nonrender_delay` | `0` | UNPINNED | `delayed`: KILLED (PpuRegisterTests.test_2007_buffer_increment_and_palette_special_case, PpuPaletteTests.test_ppudata_back_to_back_read_cooldown) | — (killed synthetically). |
| `crates/nes/src/clock.rt:65` | `cpu_div` | `12 (NTSC)` | pinned | `11`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region, +2); `13`: KILLED (PowerFlagTests.test_power_flags_and_nametable, RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, +3) | — |
| `crates/nes/src/clock.rt:65` | `ppu_div` | `4 (NTSC)` | pinned | `3`: KILLED (PowerFlagTests.test_power_flags_and_nametable, RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, +3); `5`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region, +2) | — |
| `crates/nes/src/clock.rt:65` | `read_at` | `5 (NTSC)` | UNPINNED | `3`: **SURVIVED**; `4`: **SURVIVED**; `6`: **SURVIVED**; `7`: **SURVIVED** | All `3,4,6,7` survived synth. HW (alignment 0) pins to `[4,7]`; needs sub-dot race ROM across alignments `0..3`. |
| `crates/nes/src/clock.rt:65` | `write_at` | `7 (NTSC)` | UNPINNED | `5`: **SURVIVED**; `6`: **SURVIVED**; `8`: **SURVIVED**; `9`: **SURVIVED** | All `5,6,8,9` survived synth. HW (alignment 0) pins to `[4,7]`; needs sub-dot race ROM across alignments `0..3`. |
| `crates/nes/src/clock.rt:65` | `lines_at` | `11 (NTSC)` | UNPINNED | `9`: **SURVIVED**; `10`: **SURVIVED**; `12`: **SURVIVED** | All `9,10,12` survived synth. HW (alignment 0) pins to `[8,11]`; `12` fails 13 HW tests (`ppu_vbl_nmi/05-08`, `vbl_nmi_timing/5-7`, `cpu_interrupts_v2/2`). |
| `crates/nes/src/clock.rt:67` | `cpu_div` | `16 (PAL)` | UNPINNED | `15`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region, +1); `17`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region, +1) | — (killed synthetically by `test_timing.py` / `test_region_timing.py`). |
| `crates/nes/src/clock.rt:67` | `ppu_div` | `5 (PAL)` | UNPINNED | `4`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region, +1); `6`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region, +1) | — (killed synthetically). |
| `crates/nes/src/clock.rt:67` | `read_at` | `7 (PAL)` | UNPINNED | `5`: **SURVIVED**; `6`: **SURVIVED**; `8`: **SURVIVED**; `9`: **SURVIVED** | All `5,6,8,9` survived synth; `6,8` pass `pal_apu_tests`. Needs PAL PPU/CPU race ROM. |
| `crates/nes/src/clock.rt:67` | `write_at` | `9 (PAL)` | UNPINNED | `7`: **SURVIVED**; `8`: **SURVIVED**; `10`: **SURVIVED**; `11`: **SURVIVED** | All `7,8,10,11` survived synth; `8,10` pass `pal_apu_tests`. Needs PAL PPU/CPU race ROM. |
| `crates/nes/src/clock.rt:67` | `lines_at` | `15 (PAL)` | UNPINNED | `13`: **SURVIVED**; `14`: **SURVIVED**; `16`: **SURVIVED** | All `13,14,16` survived synth; `14,16` pass `pal_apu_tests`. Needs PAL NMI/IRQ edge ROM. |
| `crates/nes/src/clock.rt:68` | `cpu_div` | `15 (Dendy)` | UNPINNED | `14`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region); `16`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region) | — (killed synthetically). |
| `crates/nes/src/clock.rt:68` | `ppu_div` | `5 (Dendy)` | UNPINNED | `4`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region); `6`: KILLED (RegionVblankTimingTests.test_first_vblank_and_first_nmi_cycle_per_region, RegionVblankTimingTests.test_vblank_duration_cpu_cycles_per_region) | — (killed synthetically). |
| `crates/nes/src/clock.rt:68` | `read_at` | `6 (Dendy)` | UNPINNED | `4`: **SURVIVED**; `5`: **SURVIVED**; `7`: **SURVIVED**; `8`: **SURVIVED** | All `4,5,7,8` survived synth; no Dendy HW ROM in suite (#28). |
| `crates/nes/src/clock.rt:68` | `write_at` | `8 (Dendy)` | UNPINNED | `6`: **SURVIVED**; `7`: **SURVIVED**; `9`: **SURVIVED**; `10`: **SURVIVED** | All `6,7,9,10` survived synth; no Dendy HW ROM in suite (#28). |
| `crates/nes/src/clock.rt:68` | `lines_at` | `14 (Dendy)` | UNPINNED | `12`: **SURVIVED**; `13`: **SURVIVED**; `15`: **SURVIVED** | All `12,13,15` survived synth; no Dendy HW ROM in suite (#28). |
| `crates/nes/src/dma.rt:186` | `start_dmc_load_delay` | `3/2` | UNPINNED (HW) | `1/0`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, RegionDmaConflictTests.test_dmc_dma_2002_ppustatus_conflict, +4); `2/1`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, RegionDmaConflictTests.test_dmc_dma_2002_ppustatus_conflict, +4); `4/3`: **SURVIVED**; `5/4`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, RegionDmaConflictTests.test_dmc_dma_2002_ppustatus_conflict, +4) | `4/3` survived synth (`1/0, 2/1, 5/4` killed). HW pins `2` (3 AC) and `4/3` race is equivalent except on `dmc_disable_delay` race. |
| `crates/nes/src/dma.rt:197` | `start_dmc_enable_delay` | `3/2` | unmarked (finding) | `1/0`: **SURVIVED**; `2/1`: **SURVIVED**; `4/3`: **SURVIVED**; `5/4`: **SURVIVED** | All 4 survived synth. On HW (`docs/pinning.md`), `2/1` fails AC `Delta Modulation Channel` `fail L`, while `4/3` passes HW (pinned one way only, `>= 3/2`). |
| `crates/nes/src/dma.rt:205` | `start_dmc_disable_delay` | `3/2` | unmarked (finding) | `1/0`: **SURVIVED**; `2/1`: **SURVIVED**; `4/3`: **SURVIVED**; `5/4`: **SURVIVED** | All 4 survived synth. Pinned both ways on HW by AC `Explicit DMA Abort` (`2/1` and `4/3` fail `fail 2`). |
| `crates/nes/src/dma.rt:237` | `dmc_after_load_reload` | `3` | pinned | `1`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter); `2`: KILLED (ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter); `4`: KILLED (ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter); `5`: KILLED (ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter) | — |
| `crates/nes/src/dma.rt:241` | `dmc_after_load_abort` | `1` | pinned | `0`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter, +1); `2`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter); `3`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter) | — |
| `crates/nes/src/dma.rt:256` | `finish_dmc_read_after_load` | `3` | pinned | `1`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter); `2`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter); `4`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle, ConsoleDmaTests.test_implicit_stop_unexpected_reload_parameter); `5`: KILLED (ConsoleDmaTests.test_implicit_stop_abort_dropped_on_write_cycle) | — |
| `crates/nes/src/dma.rt:347` | `abort_activates_oam_pending` | `enabled` | UNPINNED | `disabled`: **SURVIVED** | `disabled` survived synth and HW. Needs ROM timing a 1-cycle implicit DMC abort on the same PUT cycle as a pending `$4014` OAM DMA write. |
| `crates/nes/src/lib.rt:65` | `ane_magic` | `0xEE` | UNPINNED | `0xED`: **SURVIVED**; `0xEF`: **SURVIVED** | `0xED, 0xEF` survived synth and HW. Hardware-variable analog magic byte (`docs/nondeterminism.md`). |
| `crates/nes/src/lib.rt:581` | `pal_halt_repeat_suppress` | `PAL` | UNPINNED | `disabled`: KILLED (RegionDmaConflictTests.test_dmc_dma_2002_ppustatus_conflict, RegionDmaConflictTests.test_dmc_dma_2007_ppudata_conflict, +3) | — (killed synthetically by `test_region_dma.py`). |
| `crates/nes/src/lib.rt:726` | `pal_read_dma_bus_suppress` | `PAL` | UNPINNED | `disabled`: KILLED (RegionDmaConflictTests.test_dmc_dma_other_joypad_low5_conflict) | — (killed synthetically by `test_region_dma.py`). |
| `crates/nes/src/lib.rt:839` | `pal_is_2002_read_suppress` | `PAL` | UNPINNED | `disabled`: **SURVIVED** | `disabled` survived synth; `pal_halt_repeat_suppress` at line 581 already skips `$2000..$4020` reads, masking line 839 unless called directly on a late-cycle M2-fall sprite-flag edge. |

### Cart boards (`tools/pin/manifest_cart.json`, 18 mutants) and `.antt` specs (11 sites)

`manifest_cart.json` covers all 12 `UNPINNED` board files under `crates/cart/src/board/`
(`axrom.rt:32`, `bnrom.rt:29`, `camerica.rt:43`, `cnrom.rt:24`, `colordreams.rt:35`,
`cprom.rt:27`, `fme7.rt:56`, `gxrom.rt:31`, `mmc1.rt:51`, `mmc1.rt:75`, `nina001.rt:33`,
`uxrom.rt:27`, `vrc24.rt:142`, `vrc24.rt:149`). Stage 2 did not execute in builder run 3
because the selected board test files also invoke `statecheck` while only `cartcheck` was
built (within the 3-builder-run limit). Prior hardware-suite results for `axrom`, `cnrom`,
`uxrom`, and `mmc1` are recorded in the summary table above (`not pinned` on HW; killed
synthetically by `tests/test_cart.py`). Remaining power-on bank defaults are undefined on
hardware (NESdev discrete mapper docs).

The 11 `.antt` `UNPINNED` comment sites are non-executable specs/proof notes mirroring
the `.rt` rows above or lift reserve parameters: `crates/lift/proofs/R1Timing.antt:23`,
`R1Beam.antt:167`, `R1Rates.antt:78`, `crates/nes/specs/NesCycle.antt:145`,
`crates/ppu/specs/Timing.antt:24,49,66`, `Theorems.antt:294,346`, `Ppu.antt:453`, and
`Registers.antt:120`.

### Synthetic pin tests added in Round 2

- `tests/test_pin_apu.py`: `PalTablePinTests::test_noise_period_table_ntsc_all_16` (all 16
  `NOISE_PERIOD_NTSC` entries vs `https://www.nesdev.org/wiki/APU_Noise`),
  `test_dmc_rate_table_ntsc_all_16` (all 16 `DMC_RATE_NTSC` entries vs
  `https://www.nesdev.org/wiki/APU_DMC`),
  `FrameCounterResetDelayPinTests::test_ntsc_5step_wrap_at_37282` and
  `test_pal_5step_wrap_at_41566` (vs `https://www.nesdev.org/wiki/APU_Frame_Counter`).
- `tests/test_pin_ppu.py`: `ScrollCopyPinTests::test_inc_y_prerender_at_dot_256`
  (vs `https://www.nesdev.org/wiki/PPU_scrolling#At_dot_256_of_each_scanline`).

## PPUCTRL dot-257 bit-0 race & PPUDATA write conflict (`ppurace`)

1. **PPUCTRL (`$2000`) bit-0 race condition at dot 257 (`BELIEVED` / `UNPINNED`):**
   - **Code:** `crates/nes/src/lib.rt` (`Nes::write` captures pre-write `nes.bus` before updating `self.bus = data` and computes `early_dot = ppu_wait > read_at + ppu_div && ppu_wait <= write_at + ppu_div`), `crates/ppu/src/registers.rt` (`write_with_bus` copies `prev_bus & 1` into `v` bit 10 when `early_dot && ppu.dot == 258 && in_render_line && ppu.rendering_enabled()`).
   - **Hardware sources:**
     - `https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition`
     - `https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline`
   - **Status:** **Believed, not pinned by hardware capture.** The early-write open-bus window `(read_at, write_at]` (2 master clocks: 0.5 NTSC dot, 0.4 PAL/Dendy dot) reuses the existing sub-cycle clock instants in `crates/nes/src/clock.rt` with no new hidden constant. On NTSC (`read_at = 5`, `write_at = 7`, `ppu_div = 4`), steady-state alignments 2 (dot at 6) and 3 (dot at 7) fall inside `(read_at, write_at]`, whereas alignments 0 (dot at 4) and 1 (dot at 5) do not. `tests/test_ppuctrl_257.py` locks the resulting believed cells `[(2, 8), (3, 8)]` for `$2000` (and `[]` for `$2100`) and verifies that indexed stores (`STA $1FF0,X`, `STA $2100,X`, `STA ($00),Y`) drive bit 0 from the pre-write `nes.bus` byte left by the dummy read rather than the address high byte.
   - **What would pin it:** capturing `tests/test_ppuctrl_257.py`'s `$2000`/`$2100` and indexed-store ROMs on real NTSC (2C02G) and PAL/Dendy hardware across all power-on CPU-PPU alignments to determine which alignment phases actually glitch and the exact width of the early-write open-bus window.

2. **`PPUDATA_WRITE_DELAY_DOTS = 6` (`UNPINNED`):**
   - **Code:** `crates/ppu/src/lib.rt` (`PPUDATA_WRITE_DELAY_DOTS = 6`, encoded as `ppudata_read_pending` states `7..=12`, completing at `PPUDATA_WRITE_FINISH = 7` without asserting RD so it collides with dot 257's horizontal copy and pre-render dots `280..=304`'s vertical copy just like `$2007` reads).
   - **Hardware sources:**
     - `https://www.nesdev.org/wiki/PPU_glitches#PPU-internal_bus_conflicts`
     - `https://www.nesdev.org/wiki/PPU_scrolling#$2007_reads_and_writes`
   - **Status:** **Not pinned on hardware (`UNPINNED`).** Assumed equal to `PPUDATA_READ_DELAY_DOTS` (`6` dots, itself pinned to range `5..=6` by AccuracyCoin `ALE + Read` and `$2007 Stress Test`) because both share the 2C02's `$2007` access state machine. `tests/test_ppudata_write_conflict.py` synthetically verifies that a mid-rendering `$2007` write colliding with dot 257 corrupts `t`'s horizontal bits via bitwise AND and leaves no RD latch conflict.
   - **What would pin it:** a hardware test ROM on real 2C02G (and 2C07/UA6538) sweeping a mid-rendering `$2007` write dot-by-dot across scanline dot 257 (and pre-render dots `280..=304`), checking which exact write-to-dot offset corrupts `t`'s horizontal/vertical bits on the next scanline across alignments.

## Super Mario Bros. sensitivity sweep (smbpin)

This sweep was run on 2026-12-20, and its line numbers and values are those of that day. One result
no longer holds: movie 1715 does not lose sync at `alignment` 2 or 3 any more. On 2026-12-23 it was
replayed on the code just before the model of
[The CPU's cycle among the dots](#the-cpus-cycle-among-the-dots), from 32 power-on states with
8 in each position, and reached its end in 17,826 frames from every one.

Every constant listed in [Constants to check against Super Mario Bros.](#constants-to-check-against-super-mario-bros)
plus every remaining `UNPINNED` site and not-pinned/one-way constant on the **NTSC NROM** path
(CPU, PPU, APU, DMA, console clock) was mutated in a scratch copy using `tools/pin/unpinned.py`'s
copy/edit/SHA-256 machinery, built with `make fast`, and replayed across all **18,400 frames** of
Super Mario Bros. (World) TASVideos publication `1715` (`smb-warps-happylee.fm2`, matching
`tests/games_smb.py` and `tests/games_timing.py`).

Every run compared:
- all 2,048 bytes of internal RAM on **every frame** (`1..18400`, full-run baseline RAM SHA-256
  `2d4a3ea7087535e7`);
- exact per-frame CPU cycle counts (baseline final `547,958,889`);
- all nine splits from `tests/games_timing.py` (`1-1` at `40`, `1-2` at `1942`, `4-1` at `3812`,
  `4-2` at `6040`, `8-1` at `7769`, `8-2` at `10811`, `8-3` at `12954`, `8-4` at `15055`,
  victory `end` at `17865`, `start..end = 17,826` frames, `master = 6,384,673,224`,
  `0:04:57.275`), plus the game's final state at victory;
- 49 checkpoint video frame SHA-256 hashes (including frames `17865`, `17867`, `18400`, all level
  splits, and every 500th frame).

Accounting for all **82 `UNPINNED` marks** in `crates/`:
- **22** NTSC NROM `.rt` marks: all measured and classified below (plus 6 additional NTSC NROM
  not-pinned/one-way constants from earlier rounds and `PowerOn::alignment` 0–3, totaling **74**
  full-run replays across Batches A1, A2, B1, B2, C2, D1, D2, E, plus 2 shifted-input controls).
- **27** non-NROM board marks (`crates/cart/src/board/*`): skipped (SMB is NROM, mapper 0).
- **17** PAL/Dendy `.rt` marks (`clock.rt:36`, `nes/lib.rt:575,704,838`, `noise.rt:17`,
  `frame.rt:225,234,244`, `dmc.rt:14`, `ppu/lib.rt:437`, `registers.rt:148,214,242`,
  `timing.rt:36,61,63,81`): skipped (SMB (World) is NTSC).
- **16** non-executable `.antt` spec/proof comments (13 mirroring `.rt` sites above, 3 lift proof
  reserve notes in `crates/lift/proofs/{R1Timing,R1Beam,R1Rates}.antt`): skipped.

### Classification table (NTSC NROM path)

| File / location | Constant / behaviour | Default | Directions tested | SMB 1715 outcome | Classification | Pinning evidence (HW ROMs / NESdev / synthetic) |
| --- | --- | --- | --- | --- | --- | --- |
| `crates/nes/src/clock.rt:65` | NTSC `read_at` | `5` | `a=0`: `4`, `6`, `7` (inside HW `[4,7]`); `3`, `8` (outside). Cross-alignment: `a=2` (`5` vs `6`), `a=3` (`5` vs `7`) | `a=0` `4,6,7,8`: **identical** (`vic=17865`, 0 RAM/vid diffs). `a=0` `3` & `a=2,3` `5`: **desync at frame 3** (`vic=None`, the boot vblank-wait read hits `(241,1)`). `a=2` `6` & `a=3` `7`: **sync restored** (`vic=17865`, 0 RAM/vid diffs). Shifted `+1f`: `0` post-boot RAM diffs, `start..end=17,826` | **SMB-sensitive** (boot-to-victory across `a=0..3` and at `read_at <= 3`; **insensitive** at fixed `a=0` inside `[4,7]` and on `start..end` gameplay) | HW (`a=0` `[4,7]`): `ppu_vbl_nmi/02,03,05-08,10`, `vbl_nmi_timing/5-7`, `cpu_interrupts_v2/2`, AC `NMI at VBlank end`. NESdev: `PPU_frame_timing`, `PPU_registers#PPUSTATUS`, `CPU_pinout`. Synth: **`tests/test_pin_clock.py`** (kills `3`, `8`). Sub-dot across `a=0..3`: **open question** below. |
| `crates/nes/src/clock.rt:65` | NTSC `write_at` | `7` | `a=0`: `4`, `5`, `6` (inside `[4,7]`); `3`, `8` (outside). `a=3` (`read_at=7`): `6` | All **identical** RAM/splits/video (`vic=17865`, 0 RAM/vid diffs; `a=3` has expected +1 cycle at frame 2 only) | **SMB-insensitive** | HW (`a=0` `[4,7]`): `ppu_vbl_nmi/10`, `nmi_sync`, `scanline`, AC. NESdev: `PPU_frame_timing#Even/Odd_Frames`. Synth: **`tests/test_pin_clock.py`** (kills `3`, `8`). |
| `crates/nes/src/clock.rt:65` | NTSC `lines_at` | `11` | `a=0`: `8`, `9`, `10` (inside `[8,11]`); `7`, `12` (outside). `a=3` (`read_at=7`): `10` | All **identical** RAM/splits/video (`vic=17865`, 0 RAM/vid diffs) | **SMB-insensitive** | HW (`a=0` `[8,11]`): `ppu_vbl_nmi/05-08`, `vbl_nmi_timing/5-7`, `cpu_interrupts_v2/2`, AC. NESdev: `CPU_interrupts`. Synth: **`tests/test_pin_clock.py`** (kills `7`, `12`). |
| `crates/nes/src/lib.rt:64` | `PowerOn::alignment` *(parameter)* | `0` | `1`, `2`, `3` (with default `read_at=5`) | `a=1`: `vic=17865`, 0 RAM/vid diffs (+1 cyc at frame 2). `a=2,3`: **desync at frame 3** (`vic=None`, the boot vblank-wait read hits `(241,1)`); shifted `+1f` has 0 post-boot RAM diffs and `start..end=17,826` | **SMB-sensitive** (boot phase only; `start..end` invariant) | Real hardware parameter (`docs/nondeterminism.md`, `PPU_frame_timing#CPU-PPU_clock_alignment`, `ppu_vbl_nmi/readme.txt`). Coupled to `read_at` open question below. |
| `crates/nes/src/lib.rt:65` | `ane_magic` | `0xEE` | `0xED`, `0xEF` | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB executes 0 `ANE` (`$8B`) opcodes (`docs/mario-coverage.md`). Hardware-variable (`docs/nondeterminism.md`). |
| `crates/cpu/src/lib.rt:511` | RDY ignored on write cycles | `!self.pins().write` | halts writes (`!lines.rdy`) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | NESdev `CPU_interrupts` / `DMA`; synth `tests/test_cpu.py::test_sync_and_rdy_drop`. |
| `crates/ppu/src/lib.rt:33` | `DEFAULT_LATCH_DECAY_DOTS` | `3_221_590` | `3_221_589`, `3_221_591`, `536_932` (~100 ms), `100` dots, `10_738_636` (~2 s) | All identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB never branches on decayed `$2002` bits 4–0. Analog/temperature-dependent (~600 ms, `PPU_registers`). |
| `crates/ppu/src/lib.rt:44` | `PPUDATA_READ_DELAY_DOTS` | `6` | `5` (HW range `5..=6`) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB never reads `$2007` during rendering (`ppu.r2007_rendering == 0`). HW `5..=6` (AC `ALE + Read`, `$2007 Stress Test`); synth `test_ppu.py`. |
| `crates/ppu/src/lib.rt:55` | `PPUDATA_READ_COOLDOWN_DOTS` | `6` | `4`, `5` (HW range `4..=6`) | Both identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB performs no back-to-back `$2007` reads within 6 dots. HW `4..=6` (`double_2007_read.nes`, 3 AC tests). |
| `crates/ppu/src/lib.rt:67` | `MASK_RENDER_DELAY_DOTS` | `2` | `3` (HW `2..=3`), `4`, `5` (full NESdev 2–5 range) | All identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB only enables rendering mid-frame twice (on blank transitions, never near sprite-0 hit). HW `2..=3` (AC). |
| `crates/ppu/src/lib.rt:76` | `V_COPY_DELAY_DOTS` | `3` | `4`, `5` (HW `>= 3`) | Both identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB never writes `$2006` during rendering (`ppu.w2006_rendering.total == 0`). HW `>= 3` (AC `Hybrid Addresses`); synth `test_ppu.py`. |
| `crates/ppu/src/lib.rt:492` | `apply_mask_active` mid-`$2007` flush | enabled | disabled (`if false`) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB never reads `$2007` during rendering. Synth `tests/test_ppu30.py`. |
| `crates/ppu/src/background.rt:238`, `sprites.rt:482` | Left-column clipping (`$2001` bits 1–2) | pipe entry | disabled (dominance check) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB keeps `$2001` bits 1–2 set whenever rendering (`ppu.mask_or = 0x1E`). |
| `crates/ppu/src/lib.rt:631` | `copy_horizontal` (visible) | `257` | `258` (HW range `257..=258`) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB writes `$2005`/`$2000` on scanline 31 at dots `91..163`, well before dot 257. Synth `tests/test_pin_ppu.py`. |
| `crates/ppu/src/lib.rt:780` | `copy_horizontal` (pre-render) | `257` | `258`, `270` (HW `>= 257`) | Both identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB finishes VBlank scroll writes well before dot 257. Synth `tests/test_pin_ppu.py`. |
| `crates/ppu/src/lib.rt:788` | `copy_vertical` (pre-render) | `280..=304` | start `279`, `281`; end `303`, `305`; narrowed `290..=295` | All identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB does not modify `t` during pre-render dots `279..=305`. Synth `tests/test_pin_ppu.py`. |
| `crates/ppu/src/lib.rt:738` | `warming_up = false` clear placement | pre-render `(261,1)` | disabled (power-on), VBL1 `(241,1)`, `finish_frame` `(261,340)`, frame 1 pre-render `(261,1)` | All identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB waits two VBlanks before enabling rendering/NMI; its lone frame-0 `$2000` write (`$10`) is overwritten after VBL2. Synth `tests/test_warmup.py`. |
| `crates/ppu/src/registers.rt:189` | `$2004` reads on pre-render `0..=256` | `257..=340` | `0..=340` | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB never reads `$2004`. |
| `crates/ppu/src/registers.rt:302` | `$2006` write 2 outside rendering | immediate (`0` dots) | delayed `1` dot, `2` dots | Both identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | Next `$2007` access is at least 12 PPU dots (4 CPU cycles) later. |
| `crates/nes/src/dma.rt:186` | `start_dmc_load` delay | `3/2` | `4/2`, `3/3`, `4/3` | All identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB performs 0 DMC DMAs (`DMC DMA reads: 0`). |
| `crates/nes/src/dma.rt:197` | `start_dmc_enable_delay` | `3/2` | `4/3` (HW `>= 3/2`) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB performs 0 DMC DMAs. |
| `crates/nes/src/dma.rt:347` | Abort activates pending OAM | enabled | disabled (`if false`) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB performs 0 DMC DMAs / aborts. Synth `tests/test_pin_dma.py`. |
| `crates/apu/src/frame.rt:79` | `FrameCounter::reset` delay | `4/3` | `3/2`, `5/4` | Both identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB keeps `I=1` (`SEI`, 0 `CLI`) and performs 0 `$4015` reads; APU state never feeds back to CPU (`Observability.antt`). Synth `tests/test_pin_apu.py`. |
| `crates/apu/src/frame.rt:164` | NTSC frame counter step 1 | `7457` | `7456`, `7458` | Both identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | Same (`I=1`, 0 `$4015` reads). Synth `tests/test_apu.py`. |
| `crates/apu/src/frame.rt:171` | NTSC frame counter step 3 | `22371` | `22370`, `22372` | Both identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | Same (`I=1`, 0 `$4015` reads). Synth `tests/test_apu.py`. |
| `crates/apu/src/noise.rt:57`, `apu/lib.rt:119` | `Noise::power_on` `timer_counter` | `0` | `1` | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | Unobservable via CPU interface (`crates/apu/specs/Observability.antt`). |
| `crates/apu/src/noise.rt:12` | `NOISE_PERIOD_NTSC` | `[4..4068]` | all 16 entries `-1` | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | Unobservable via CPU interface (`Observability.antt`). Synth `tests/test_pin_apu.py`. |
| `crates/apu/src/dmc.rt:120` | DMC `$4011` write / `output_level` | `data & 0x7F` | `0` (race dominance check) | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | `output_level` is unobservable via CPU interface (`Observability.antt`). Since 2026-12-31 a write in the output unit's cycle follows the chip: ["A `$4011` write in the output unit's cycle"](#a-4011-write-in-the-output-units-cycle). |
| `crates/apu/src/dmc.rt:9` | `DMC_RATE_NTSC` | `[428..54]` | all 16 entries `-1` | Identical (`vic=17865`, 0 RAM/cyc/vid diffs) | **SMB-insensitive** | SMB performs 0 DMC DMAs (`$4015` bit 4 always 0). Synth `tests/test_pin_apu.py`. |

### Mechanism of the sole SMB-sensitive timing edge (`read_at` × `PowerOn::alignment`)

Tracing the game's boot code pinpoints the single cycle behind all five `VICTORY_CHANGED`
runs (`a=0, read_at=3`; `a=2, read_at=5`; `a=3, read_at=5`; and `a=3, read_at=5` with
`write_at=6` or `lines_at=10`):

- Early in boot the game polls `$2002` in a tight loop until it sees the vblank flag. The read
  that decides it lands on CPU cycle `27,395`.
- At `a=0` (`read_at ∈ {4,5,6,7}`), `a=1` (`read_at=5`), `a=2` (`read_at=6`), and `a=3`
  (`read_at=7`), that read lands on PPU dot **`(241, 2)`**: the flag reads `1`, the loop exits, and all 18,400 frames replay identically (`vic = 17865`,
  `start..end = 17,826` frames, RAM SHA-256 `2d4a3ea7087535e7`).
- When `read_at` shifts 1 PPU dot earlier (`a=0, read_at=3` or `a=2,3` with `read_at=5`), the
  same read lands on **`(241, 1)`**, triggering the 2C02 VBL-suppression race
  (`https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing`). The loop reads `0`, misses
  frame 0's VBlank, and spins one extra full frame (`29,781` cycles), shifting boot by `+1` frame
  (the first RAM difference appears on frame 3) and desyncing the
  unshifted fixed-frame movie `1715` in World 1-1 (`vic = None`).
- **Gameplay invariance control (`+1`-frame movie shift):** Replaying `1715` shifted `+1` frame
  later on both `a=2, read_at=5` and `a=0, read_at=3` produced **zero RAM differences across all
  18,397 post-boot frames** (`frames 4..18400`, including stack) and hit victory at split frame
  `17866` (`start = 41`, `end = 17866`), preserving the exact **`start..end = 17,826` frames**
  duration. Thus the sensitivity affects power-on-to-title-screen boot duration (`+1` frame on
  alignments hitting `(241, 1)`), not gameplay physics or start-to-end optimal time.

### Synthetic pin test added (`tests/test_pin_clock.py`)

Added `tests/test_pin_clock.py` using `tests/harness.py` (NROM synthetic ROMs, ~0.17 s), pinning
at `alignment = 0`:
- `test_ntsc_read_at_dot_interval_4_to_7`: kills `read_at = 3` and `read_at = 8` via `(241, 1)`
  vs `(241, 2)` `$2002` VBL reads (`PPU_frame_timing#VBL_Flag_Timing`, `PPU_registers#PPUSTATUS`);
- `test_ntsc_write_at_dot_interval_4_to_7`: kills `write_at = 3` and `write_at = 8` via `(261, 338)`
  odd-frame skip latching (`PPU_frame_timing#Even/Odd_Frames`);
- `test_ntsc_lines_at_dot_interval_8_to_11`: kills `lines_at = 7` and `lines_at = 12` via NMI
  penultimate-cycle sampling at master clocks `8` and `12` (`CPU_interrupts`);
- `test_boot_vblank_wait_241_1_suppression_adds_one_frame`: directly reproduces SMB's 7-cycle
  `LDA $2002; BPL` boot loop missing VBlank when landing on `(241, 1)`.

Verified via `tools/pin/unpinned.py mutate --force-unproved`: **6/6** boundary mutants (`read_at`
`3`/`8`, `write_at` `3`/`8`, `lines_at` `7`/`12`) killed. No default constant in `crates/` was
changed (`read_at = 5` is within physical RP2A03G M2 rising-edge timing and faithfully exhibits
both alignment classes documented by blargg).

### Open questions for proof reviewers

The first of these is answered since 2026-12-23: [the CPU's cycle among the
dots](#the-cpus-cycle-among-the-dots). The questions as they stood:

Two coupled boot-phase questions remain undecided by NESdev documentation and existing test ROMs,
and affect power-on-to-victory timing on SMB by up to 1 frame (though **not** `start..end`
gameplay timing):

1. **Exact sub-dot M2 access offsets across the four NTSC CPU-PPU alignments (`crates/nes/src/clock.rt`
   `read_at = 5`, `write_at = 7`, `lines_at = 11` vs `PowerOn::alignment ∈ {0, 1, 2, 3}`):**
   - On a real NTSC RP2A03G, M2 has a ~15/24 (~7.5 master-clock = 1.875-dot) high duty cycle
     (`https://www.nesdev.org/wiki/CPU_pinout`). Blargg's `ppu_vbl_nmi/readme.txt` confirms that
     real consoles do shift `$2002` VBL timing by 1 PPU dot on some power-on alignments
     (`02-vbl_set_time`: `03 - V ; after some resets this is - -`), causing some `ppu_vbl_nmi`
     tests to fail on real hardware in those alignments.
   - In `ratnes`, `read_at = 4, 5, 6, 7` are identical at `a = 0` but change **how many** of the 4
     alignments exhibit the 1-dot-earlier `$2002` read (`read_at = 4`: 3/4; `5`: 2/4; `6`: 1/4;
     `7`: 0/4 — hiding the hardware shift). Neither NESdev nor `/roms` fixes which integer
     (`4`, `5`, or `6`) matches real RP2A03G + RP2C02G electrical M2/`/DBE` propagation delay.
   - **What would decide it:** Running `ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes` and
     `06-suppression.nes` across repeated power cycles on a front-loader NES-001 (RP2A03G +
     RP2C02G) while capturing master clock, M2, and `/DBE` on a logic analyzer/oscilloscope (or
     running coupled Visual 2A03 + Visual 2C02 across all 4 divider phases) to record the exact
     phase mapping and fraction of alignments that produce `03 - -` vs `03 - V`.
2. **Initial PPU dot when the CPU exits `/RST` (settled for a front loader on 2026-12-22 by
   `nes::clock::RELEASE_LEAD`, see `dot_offset` in `docs/nondeterminism.md`; the text below is
   from before, when `ratnes` started six dots earlier):**
   - `ratnes` executed the first reset-vector opcode at PPU dot `(0, 21)` (matching `nestest`),
     whereas Mesen 2.1.1 starts at `(0, 25)` (`docs/compare-leads.md`) and real hardware varies
     across resets (`https://www.nesdev.org/wiki/PPU_power_up_state`). Because the game's boot
     vblank-wait loop advances by 21 dots per iteration, shifting the initial reset dot by ±1 dot
     moves its `$2002` read directly onto or off `(241, 1)`, causing the same ±1-frame
     power-on-to-title-screen shift while leaving `start..end` gameplay invariant.
   - **What would decide it:** Measuring power-on-to-first-VBlank / reset-exit PPU dot
     distribution on a real NES-001 (and power-cycling an SMB cartridge to observe whether
     boot-to-first-NMI occasionally adds 1 frame), and exposing the initial reset dot as an
     explicit `PowerOn` parameter quantified over by the optimality theorem.

