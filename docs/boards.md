# Supported Cartridge Boards (`crates/cart`)

All cartridge boards live under `crates/cart/src/board/`, have functional specifications in
`crates/cart/specs/Boards.antt` and `crates/cart/specs/Cart.antt`, byte-range lemmas in
`crates/cart/specs/Range.antt` (not yet for the single-latch and register-file boards), and canonical savestate codecs in `crates/cart/src/state.rt` /
`crates/cart/specs/StateCodec.antt`.

| Mapper | Submappers | Board / Chip | PRG Banking | CHR Banking | Mirroring | Bus Conflicts | IRQ | Power-On State | Notes / NESdev Reference |
|---|---|---|---|---|---|---|---|---|---|
| 0 | — | NROM | 16 or 32 KiB fixed | 8 KiB fixed | Header | No | No | Fixed | [NROM](https://www.nesdev.org/wiki/NROM) |
| 0 | — | NROM-368 | 46 KiB at `$4800–$FFFF` | 8 KiB fixed | Header | No | No | Fixed | [NROM-368](https://www.nesdev.org/wiki/NROM-368) uses the last 46 KiB of a padded 48 KiB image, as on 474.1. No battery, trainer or NES 2.0 PRG RAM. Use `ratnes search` for this board. The translated planner and lifted NROM proofs exclude it. |
| 1 | — | MMC1 (SxROM) | 16/32 KiB switchable | 4/8 KiB switchable | Dynamic (4-way) | No | No | `control = 0x0C` (fix last PRG bank), `UNPINNED` bank regs | Consecutive-write filter via `cpu_clock`. On SOROM, SUROM, SXROM and SZROM the CHR register that the PPU's A12 selects also banks PRG ROM and RAM, so different upper bits in the two switch them as the PPU renders; [MMC1](https://www.nesdev.org/wiki/MMC1#SOROM,_SUROM_and_SXROM) |
| 155 | — | MMC1A | As mapper 1; `$E000` bit 4 lets bit 3 choose the fixed bank's 128 KiB half | As mapper 1 | As mapper 1 | No | No | As mapper 1 | PRG RAM can't be disabled. Pinned by the [banks read on an MMC1A](https://forums.nesdev.org/viewtopic.php?t=23619); [MMC1](https://www.nesdev.org/wiki/MMC1#ASIC_Revisions) |
| 161 | — | Mapper 1 by [another number](https://www.nesdev.org/wiki/INES_Mapper_161) | As 1 | As 1 | As 1 | No | No | As 1 | |
| 105 | — | NES-EVENT (MMC1) | First 128 KiB ROM: 32 KiB by CHR lines 2 and 1; second: as MMC1. The first 32 KiB until line 4 rises | 8 KiB RAM, fixed | As mapper 1 | No | Yes: a level, CPU cycle counter bit 29 with bits 28 to 25 as the DIP switches choose | Locked, counter 0 | Switches fixed as in the tournament, 6.25 minutes. The counter's switches from [a hardware study](http://kevtris.org/mappers/nes_custom/NES_EVENT.html); [NES-EVENT](https://www.nesdev.org/wiki/NES-EVENT) |
| 2 | 0, 1 (none), 2 (AND) | UxROM | 16 KiB `$8000` + fixed last `$C000` | 8 KiB fixed | Header | Unless submapper 1 ([NES 2.0 submappers](https://www.nesdev.org/wiki/NES_2.0_submappers): with submapper 0 an emulator should "enforce bus conflicts for mappers 2 and 3") | No | `UNPINNED` (`bank = 0`) | [UxROM](https://www.nesdev.org/wiki/UxROM) |
| 3 | 0, 1 (none), 2 (AND) | CNROM | 16 or 32 KiB fixed | 8 KiB switchable | Header | Unless submapper 1 ([NES 2.0 submappers](https://www.nesdev.org/wiki/NES_2.0_submappers): with submapper 0 an emulator should "enforce bus conflicts for mappers 2 and 3") | No | `UNPINNED` (`bank = 0`) | [CNROM](https://www.nesdev.org/wiki/CNROM) |
| 4 | 0 (SharpB), 1 (MMC6), 3 (MC-ACC), 4 (Alt); 5 is a clone of the MMC3, below | MMC3 / MMC6 / MC-ACC | Two 8 KiB switchable + two fixed | Two 2 KiB + four 1 KiB | Dynamic (H/V) | No | Yes (PPU A12 rising edge; MC-ACC: [every eighth falling edge](https://forums.nesdev.org/viewtopic.php?p=242427#p242427)) | `UNPINNED` (regs 0; MMC6 RAM disabled) | CLI `--board-revision` overrides iNES 1.0; [MMC3](https://www.nesdev.org/wiki/MMC3), [MMC6](https://www.nesdev.org/wiki/MMC6) |
| 5 | — | MMC5 / [MMC5A](#mmc5a) (ExROM) | 32 / 16+16 / 16+8+8 / four 8 KiB (ROM & RAM) + 8 KiB RAM `$6000` | 8 / 4 / 2 / 1 KiB, 10-bit (`$5130`), separate 8x16 sprite (Set A) & BG (Set B), ExGrafix 4 KiB per-tile | Per-quadrant (`$5105`): CIRAM 0/1, ExRAM, Fill (`$5106-$5107`) | No | Yes (PPU `/RD` 3-match scanline counter, `$5203-$5204`) | PRG mode 3, `$5117 = $FF`, RAM locked, ExRAM mode 3, split and IRQ off; `UNPINNED` other regs | ExRAM modes 0–3 (incl. mode 1 ExGrafix attributes + 4 KiB banks), vertical split (`$5200-$5202`), 8x8→16 multiplier (`$5205-$5206`), PRG RAM protect (`$5102-$5103`), `$2000`/`$2001` bus snoop; [sound](#sound-chips-cratescartsrcboardsoundrt) (`$5000-$5015`); [how it follows the PPU](#the-mmc5-and-the-ppus-reads-mmc5_ppurt); [MMC5](https://www.nesdev.org/wiki/MMC5) |
| 7 | 0, 1 (none), 2 (AND) | AxROM | 32 KiB switchable | 8 KiB fixed | Dynamic (1-screen) | Submapper 2 only | No | `UNPINNED` (`prg_bank = 0`, lower NT) | [AxROM](https://www.nesdev.org/wiki/AxROM) |
| 9 | — | MMC2 (PxROM) | 8 KiB `$8000` + fixed last three 8 KiB | Two pairs of 4 KiB (`$FD`/`$FE` post-read latches) | Dynamic (H/V) | No | No | `UNPINNED` (regs 0, latches `$FD`) | Latch 0 triggers only on `$0FD8`/`$0FE8`; latch 1 on `$1FD8-$1FDF`/`$1FE8-$1FEF`; [MMC2](https://www.nesdev.org/wiki/MMC2) |
| 10 | — | MMC4 (FxROM) | 16 KiB `$8000` + fixed last 16 KiB | Two pairs of 4 KiB (`$FD`/`$FE` post-read latches) | Dynamic (H/V) | No | No | `UNPINNED` (regs 0, latches `$FD`) | Both latches trigger on full 8-byte ranges (`$xFD8-$xFDF`/`$xFE8-$xFEF`); [MMC4](https://www.nesdev.org/wiki/MMC4) |
| 11 | 0, 1 (none), 2 (AND) | Color Dreams / Wisdom Tree | 32 KiB switchable (bits 1..0) | 8 KiB switchable (bits 7..4) | Header | Submapper 2 only (74HC377 has none on most boards) | No | `UNPINNED` (`prg_bank = 0, chr_bank = 0`) | [Color Dreams](https://www.nesdev.org/wiki/Color_Dreams) |
| 13 | — | CPROM | 32 KiB fixed | 4 KiB fixed bank 0 + 4 KiB switchable bank 0..3 | Header | Yes (AND) | No | `UNPINNED` (`chr_bank = 0`) | Plain iNES 1.0 gets 16 KiB CHR RAM; [CPROM](https://www.nesdev.org/wiki/CPROM) |
| 21 | 0 (4a\|4c), 1 (VRC4a), 2 (VRC4c) | Konami VRC4 | Two 8 KiB switchable (with swap mode) + two fixed | Eight 1 KiB (9-bit split lo/hi) | Dynamic (4-way) | No | Yes (CPU cycle / scanline 114-114-113 prescaler) | `UNPINNED` (regs 0; iNES 1.0 enables WRAM) | The chip decodes `$6000-$6FFF` for its RAM, and `$9002` switches it; 8 KiB have a circuit of their own, are always there and fill `$7FFF` (also on 23 and 25). [VRC2 and VRC4](https://www.nesdev.org/wiki/VRC2_and_VRC4), [VRC IRQ](https://www.nesdev.org/wiki/VRC_IRQ) |
| 22 | — | Konami VRC2a | Two 8 KiB switchable + two fixed | Eight 1 KiB (8-bit split, right-shifted by 1) | Dynamic (H/V) | No | No | `UNPINNED` (regs 0) | Without PRG RAM `$6000-$6FFF` shows 0 on D0, where the board grounds the chip's EEPROM pin, and open bus above; [VRC2 and VRC4](https://www.nesdev.org/wiki/VRC2_and_VRC4) |
| 23 | 0 (4f\|4e), 1 (VRC4f), 2 (VRC4e), 3 (VRC2b) | Konami VRC2b / VRC4e / VRC4f | Two 8 KiB switchable (+ VRC4 swap) + two fixed | Eight 1 KiB (8-bit VRC2 / 9-bit VRC4) | Dynamic (H/V on VRC2; 4-way on VRC4) | No | VRC4 variants only | `UNPINNED` (regs 0; iNES 1.0 enables WRAM) | A VRC2b's latch of one bit answers at `$6000-$6FFF` when PRG RAM is absent, with open bus above; [VRC2 and VRC4](https://www.nesdev.org/wiki/VRC2_and_VRC4) |
| 25 | 0 (4b\|4d), 1 (VRC4b), 2 (VRC4d), 3 (VRC2c) | Konami VRC2c / VRC4b / VRC4d | Two 8 KiB switchable (+ VRC4 swap) + two fixed | Eight 1 KiB (8-bit VRC2 / 9-bit VRC4) | Dynamic (H/V on VRC2; 4-way on VRC4) | No | VRC4 variants only | `UNPINNED` (regs 0; iNES 1.0 enables WRAM) | A VRC2c's board keeps the chip off the bus at `$6000`; [VRC2 and VRC4](https://www.nesdev.org/wiki/VRC2_and_VRC4) |
| 27 | — | [Mapper 23's VRC4f](https://www.nesdev.org/wiki/INES_Mapper_027), by another number | As 23 | As 23 | As 23 | No | Yes | As 23 | `UNPINNED`: its page only believes it |
| 28 | — | Action 53 | 32 KiB / UNROM #180 / UNROM #2 with 32–256 KiB outer bank | 8 KiB switchable (up to 32 KiB) | Dynamic (H/V/1-screen, `$00`/`$01` bit 4 in 1-screen mode) | No | No | `outer_bank = 0xFF`, `mode[5:2] = 0`; `UNPINNED` `sel`/`chr`/`inner`/`mode[1:0]` | Register select at `$5000-$5FFF`, values at `$8000-$FFFF`; [Action 53](https://www.nesdev.org/wiki/Action_53) |
| 34 | 0 (heuristic), 1 (NINA-001), 2 (BNROM) | BNROM / NINA-001 | 32 KiB switchable | BNROM: 8 KiB fixed; NINA-001: two 4 KiB | Header | BNROM: Yes (AND); NINA-001: No | No | `UNPINNED` (banks 0) | Submapper 0 selects NINA-001 iff CHR ROM > 8 KiB; [INES Mapper 034](https://www.nesdev.org/wiki/INES_Mapper_034) |
| 66 | — | GxROM (GNROM / MHROM) | 32 KiB switchable (bits 5..4) | 8 KiB switchable (bits 1..0) | Header | Yes (AND) | No | `UNPINNED` (`prg_bank = 0, chr_bank = 0`) | [GxROM](https://www.nesdev.org/wiki/GxROM) |
| 69 | — | Sunsoft FME-7 / 5A / 5B | Three 8 KiB (`$8000-$DFFF`) + fixed last (`$E000`) + ROM/banked RAM (`$6000`) | Eight 1 KiB | Dynamic (4-way) | No | Yes (16-bit CPU-cycle down-counter) | `UNPINNED` (regs 0; `$E000` fixed last) | [Sound](#sound-chips-cratescartsrcboardsoundrt) as if every one of them were a 5B (`$C000-$FFFF`), which a header can't say; RAM of 2, 32 or 512 KiB has no pin for the enable bit of command `$8`, so it always answers; [Sunsoft FME-7](https://www.nesdev.org/wiki/Sunsoft_FME-7) |
| 71 | 0 (BF9093 + Fire Hawk heuristic), 1 (BF9097 1-screen) | Camerica / Codemasters | 16 KiB `$8000` (`$C000-$FFFF` write) + fixed last `$C000` | 8 KiB fixed | Header, or dynamic 1-screen (submapper 1 / Fire Hawk `$9000-$9FFF` write) | No | No | `UNPINNED` (`prg_bank = 0`) | [INES Mapper 071](https://www.nesdev.org/wiki/INES_Mapper_071) |
| 78 | 0 (1-screen default), 1 (Cosmo Carrier), 3 (Holy Diver) | Irem 74HC161/32 | 16 KiB `$8000` + fixed last `$C000` | 8 KiB switchable (bits 7..4) | Dynamic (submapper 3: H/V; submapper 0/1: 1-screen) | Yes (AND) | No | `UNPINNED` (banks 0, `mirror_bit = false`) | Submapper 0 default is 1-screen; [INES Mapper 078](https://www.nesdev.org/wiki/INES_Mapper_078) |
| 118 | — | TxSROM (TKSROM / TLSROM) | MMC3 (two 8 KiB switchable + two fixed) | MMC3 (two 2 KiB + four 1 KiB, bit 7 masked off CHR) | Per-slot CIRAM A10 driven by CHR bank bit 7 (`$A000` ignored) | No | Yes (MMC3 A12 rising edge) | `UNPINNED` (reuses `Mmc3::new()`) | Reuses `Mmc3` unmodified; arbitrary 1 KiB/2 KiB nametable mapping; [INES Mapper 118](https://www.nesdev.org/wiki/INES_Mapper_118) |
| 180 | — | UNROM variant (Crazy Climber) | Fixed first 16 KiB `$8000` + switchable 16 KiB `$C000` | 8 KiB fixed | Header | Yes (AND) | No | `UNPINNED` (`prg_bank = 0`) | 74HC08 AND gate inverts UNROM; [INES Mapper 180](https://www.nesdev.org/wiki/INES_Mapper_180) |

## Single-latch boards (`crates/cart/src/board/latch.rt`)

Boards whose whole state is the byte last latched, plus one more register on 72, 92 and 232. One
module, one specification and one codec serve them all; `LatchKind` says where the latch answers
and how its bits are wired. All power on with the latch at 0 (`UNPINNED`: undefined on hardware).
"AND" is a bus conflict: the latch sees the written byte ANDed with the ROM byte at that address.

| Mapper | Latch at | PRG | CHR | Mirroring | Conflicts |
|---|---|---|---|---|---|
| [38](https://www.nesdev.org/wiki/INES_Mapper_038) | `$7000-$7FFF` | 32 KiB | 8 KiB | Header | No |
| [70](https://www.nesdev.org/wiki/INES_Mapper_070), [152](https://www.nesdev.org/wiki/INES_Mapper_152) | `$8000-$FFFF` | 16 KiB + fixed last | 8 KiB | Header; 152: one screen, bit 7 | AND |
| [72](https://www.nesdev.org/wiki/INES_Mapper_072) | `$8000-$FFFF`, on a 0-to-1 command bit | 16 KiB + fixed last | 8 KiB | Header | AND |
| [92](https://www.nesdev.org/wiki/INES_Mapper_092) | `$8000-$FFFF`, on a 0-to-1 command bit | Fixed first + 16 KiB at `$C000` | 8 KiB | Header | AND |
| [77](https://www.nesdev.org/wiki/INES_Mapper_077) | `$8000-$FFFF` | 32 KiB | 2 KiB at `$0000`, then 6 KiB of RAM | Four nametables, if the header says so | AND |
| 79, 146 ([NINA-03/06](https://www.nesdev.org/wiki/NINA-003-006)) | `$4100-$5FFF`, A8 set | 32 KiB | 8 KiB | Header | No |
| [86](https://www.nesdev.org/wiki/INES_Mapper_086) | `$6000-$6FFF`, `$E000-$EFFF` | 32 KiB | 8 KiB | Header | No |
| [87](https://www.nesdev.org/wiki/INES_Mapper_087), [101](https://www.nesdev.org/wiki/INES_Mapper_101) | `$6000-$7FFF` | Fixed | 8 KiB (87: bits swapped) | Header | No |
| [89](https://www.nesdev.org/wiki/INES_Mapper_089) | `$8000-$FFFF` | 16 KiB + fixed last | 8 KiB | One screen, bit 3 | AND |
| [93](https://www.nesdev.org/wiki/INES_Mapper_093) | `$8000-$FFFF` | 16 KiB + fixed last | RAM, enabled by bit 0 | Header | AND |
| [94](https://www.nesdev.org/wiki/INES_Mapper_094) | `$8000-$FFFF` | 16 KiB (bits 4..2) + fixed last | Fixed | Header | AND |
| [96](https://www.nesdev.org/wiki/INES_Mapper_096) | `$8000-$FFFF`, and PPU A9 and A8 as the bus turns to `$2000-$2FFF` | 32 KiB | RAM: 4 KiB by the PPU latch + the outer 16 KiB's last | Header | AND |
| [97](https://www.nesdev.org/wiki/INES_Mapper_097) | `$8000-$BFFF` | Fixed last + 16 KiB at `$C000` | Fixed | H/V, bit 7 | No |
| [107](https://www.nesdev.org/wiki/INES_Mapper_107) | `$8000-$FFFF` | 32 KiB | 8 KiB | Header | No (`UNPINNED`) |
| [113](https://www.nesdev.org/wiki/INES_Mapper_113) | `$4100-$5FFF`, A8 set | 32 KiB | 8 KiB | H/V, bit 7 | No |
| [133](https://www.nesdev.org/wiki/INES_Mapper_133), [145](https://www.nesdev.org/wiki/INES_Mapper_145) | `$4100-$5FFF`, A8 set | 32 KiB; 145: fixed | 8 KiB | Header | No |
| [140](https://www.nesdev.org/wiki/INES_Mapper_140) | `$6000-$7FFF` | 32 KiB | 8 KiB | Header | No |
| [144](https://www.nesdev.org/wiki/INES_Mapper_144) | `$8000-$FFFF` | 32 KiB | 8 KiB | Header | ROM's bit 0 always wins, the rest AND |
| [148](https://www.nesdev.org/wiki/INES_Mapper_148), [149](https://www.nesdev.org/wiki/INES_Mapper_149) | `$8000-$FFFF` | 32 KiB; 149: fixed | 8 KiB | Header | AND |
| [184](https://www.nesdev.org/wiki/INES_Mapper_184) | `$6000-$7FFF` | Fixed | Two 4 KiB (upper one of 4..7) | Header | No |
| [185](https://www.nesdev.org/wiki/CNROM#Mapper_185) | `$8000-$FFFF` | Fixed | Fixed, and off unless the latch holds the right value | Header | AND |
| [232](https://www.nesdev.org/wiki/INES_Mapper_232) | Outer `$8000-$BFFF`, inner `$C000-$FFFF` | 16 KiB + block's last, in 64 KiB blocks | Fixed | Header | No |
| [240](https://www.nesdev.org/wiki/INES_Mapper_240) | `$4020-$5FFF` | 32 KiB | 8 KiB | Header | No |
| [241](https://www.nesdev.org/wiki/INES_Mapper_241) | `$8000-$FFFF` | 32 KiB | Fixed | Header | No |

The two games for mapper 96 use the [Oeka Kids drawing tablet](controllers.md#tablet-and-dial).
Connect it to the expansion port with `--device tablet`.

Mapper 185 is a CNROM board whose latch only switches its 8 KiB of CHR ROM on or off, as a copy
protection. [Submappers 4 to 7](https://www.nesdev.org/wiki/NES_2.0_submappers) name the latch value
that switches it on. Most images carry no submapper. The wiki suggests that the first two reads of
`$2007` then find the ROM off, but the cartridge can't tell those from the PPU's own fetches, and one
game draws before it tests. ratnes takes the first value latched for a wrong one instead: in the wiki's
table every game tests a wrong value against a right one whose low two bits differ. That stands in for
what the image doesn't say, and is `UNPINNED` for the games not tried here. While the ROM is off the PPU reads the address's low byte with bit 0 set, for a pull-up resistor that one
cartridge is known to have.

Mapper 232 submapper 1 (Aladdin Deck Enhancer) swaps the outer bank's two bits.
Mapper 241's LPC chip is still missing. `tests/test_board_latch.py` checks
the wiring against the wiki's register diagrams on synthetic images. The measurements
below do not come from a console.

### Jaleco speech

A [NES 2.0 miscellaneous ROM](https://www.nesdev.org/wiki/NES_2.0#Miscellaneous_ROM_Area)
of 32 KiB provides the µPD7756C's mask data. Mapper 18 also accepts a 12 KiB
µPD7755C. Without that ROM the board keeps the same banks and interrupt timing
and has no speech output.

| Board | Pins |
| --- | --- |
| [SS88006](https://www.nesdev.org/wiki/INES_Mapper_018) | Writes matching `$F003` with mask `$F003` send D7–D2 to the message selector. D1 asserts START and D0 asserts RESET. |
| [JF-17](https://www.nesdev.org/wiki/INES_Mapper_072) and [JF-19](https://www.nesdev.org/wiki/INES_Mapper_092) | A4–A0 select the message. D5 and D4 after the bus conflict drive active-low RESET and START. |
| [JF-13](https://www.nesdev.org/wiki/INES_Mapper_086) | Writes at `$7000–$7FFF` and `$F000–$FFFF` select a message on D3–D0 and use the same active-low controls. |
| [Bootleg JF-13](https://github.com/gmestanley/NintendulatorNRS-DBG/blob/b685625310ec026afa844340d94503f9767b72df/src-mappers/src/iNES/mapper086.cpp) | Mapper 86 submapper 1 has a [UM5100](https://datasheet.octopart.com/UM5100-United-Microelectronics-Corp-datasheet-181464117.pdf). D4 low at `$7000–$7FFF` starts one of sixteen 2 KiB CVSD messages. D7 at `$5000–$5FFF` selects a slower bit clock. |

The [NEC manual](https://bitsavers.trailing-edge.com/components/nec/speech/uPD7755_uPD7756_Users_Manual.pdf)
gives a 640 kHz clock, nine converter bits and a minimum reset width. The
decoder reads a big-endian directory, skips a dummy byte and handles silence,
repeat and fixed or counted ADPCM blocks. The delta table and block timings
follow [MAME](https://github.com/mamedev/mame/blob/master/src/devices/sound/upd7759.cpp).
Use `--board-revision upd7756-word` for the word offsets used by
[NintendulatorNRS](https://github.com/gmestanley/NintendulatorNRS-DBG/blob/b685625310ec026afa844340d94503f9767b72df/src-mappers/src/Hardware/Sound/s_upd7756.cpp).
The default is byte offsets. `upd7756-awake` and `upd7756-word-awake` skip
the power ramp and oscillator restart. These switches leave the bootleg board alone.

`tests/test_board_voice.py` exercises the message directory, bus conflicts,
simultaneous IRQ counting, all 64 dividers, the decoder, a held START, the reset
window, CVSD playback, WAV output and state restoration on synthetic images.
`UNPINNED` on hardware are the pointer convention of each dump, oscillator phase,
wake delays, time between blocks, short reset pulses, accumulator overflow,
the choice of message on a held START (last selector here, possibly live bus
pins), UM5100 divider and analogue response, and gain and filtering in the mixer.

### Nanjing and Taikee speech

[Mapper 163](https://www.nesdev.org/wiki/INES_Mapper_163) submapper 1 and
[mapper 419](https://www.nesdev.org/wiki/NES_2.0_Mapper_419) share a three-bit
ADPCM decoder. A rising clock edge transfers the high nibble of a byte and a
falling edge the low nibble. On the NJ-YUYIN0106, writes to `$5000` and
`$5200` also select PRG banks. The feedback port returns inverted ACK on D2.
On the TK-8007, set `$410D` to `$30`, put the nibble on `$410F` and strobe
OUT2 at `$4016`. ACK and READY appear on `$4017` bits 3 and 4 and inverted
on `$410F` bits 4 and 5. Other bits of the cartridge ports float.

The speech clock runs at 45/11 MHz with a programmable divider. Command `$04`
loads twelve frames and resets the predictor. Command `$06` requests a refill
in groups of eight bytes. `$07` aborts. `$55 $AA` resets the chip even in a
partial transfer. Each frame produces 21 samples, least significant bit first.
Bit 63 mutes a whole frame. `tests/test_adpcm3.py` checks a complete message
against a separate decoder at each sample boundary for all three regions,
as well as the FIFO, bus timing, per-board pins, WAV and state round trips.

One short probe distinguishes three transfers. Send `$04`, `$06` or
`$06 $55 $AA $06`, each followed by `$03` and 95 zero bytes. After 224 NTSC
CPU cycles the first signed sample should be +4 in each case. Running the
[NRS decoder](https://github.com/gmestanley/NintendulatorNRS-DBG/blob/b685625310ec026afa844340d94503f9767b72df/src-mappers/src/Hardware/Sound/s_ADPCM3Bit.cpp)
with a 16/7 clock ratio and its output filter bypassed gave 0, +4 and −1.
Its `$04` path discards the buffer and its reset check only recognizes
`$55` in command position. The test follows the protocol on the wiki.

`UNPINNED` on hardware are the signed clamps, predictor retention during silence
and underrun, the initial divider (512), zero divider (one clock), phase at
start, pause after streaming 96 bytes (16,384 ticks), reset wiring, the 163
port mask and how its bit swap affects speech, the inverted GPIO pins, READY
outside a refill, and mixer gain. The pause and pin assignments follow
[NintendulatorNRS](https://github.com/gmestanley/NintendulatorNRS-DBG/blob/b685625310ec026afa844340d94503f9767b72df/src-mappers/src/Hardware/Sound/s_ADPCM3Bit.cpp).
The shared VT video, opcode and extra sound restrictions below still apply
to mapper 419. The wireless sports controllers are separate peripherals.

## Register-file boards (`crates/cart/src/board/paged.rt`)

Boards made of a chip that latches bank numbers, a nametable wiring and perhaps an interrupt
counter. One state (`Paged`: sixteen bank registers, an index, a mode byte, a counter), one
specification and one codec serve them all; `PagedKind` names the chip and its wiring. The
registers power on at 0 (`UNPINNED`: undefined on hardware), except 65's PRG banks 0 and 1, 246's
last bank at `$E000`, 365's likewise (`UNPINNED`), and the RAMBO-1's measured state.

The Namco 108 has four PRG bank bits, enough for its 128 KiB. An image over that size on its
mappers (a translation of mapper 76's one game) was never on this chip; ratnes gives it the six
bits of the MMC3's registers, which changes nothing for images the chip can hold.

| Chip | Mapper | PRG | CHR | Mirroring | IRQ |
|---|---|---|---|---|---|
| Namco 108 | [206](https://www.nesdev.org/wiki/INES_Mapper_206) | 8+8 KiB + fixed last 16; submapper 1: fixed 32 | 2+2+1+1+1+1 KiB | Header | Three games for the Vs. System have [a protection chip](vs-system.md#the-protection-chips) beside it |
| Namco 108 | [88](https://www.nesdev.org/wiki/INES_Mapper_088), [154](https://www.nesdev.org/wiki/INES_Mapper_154) | As 206 | As 206; `$1000-$1FFF` from the second 64 KiB | Header; 154: one screen, bit 6 | — |
| Namco 108 | [95](https://www.nesdev.org/wiki/INES_Mapper_095) | As 206 | As 206 | Per nametable, from CHR bank bit 5 | — |
| Namco 108 | [76](https://www.nesdev.org/wiki/INES_Mapper_076) | As 206 | Four 2 KiB | Header | — |
| Namco 175, 340 | [210](https://www.nesdev.org/wiki/INES_Mapper_210) | 8+8+8 KiB + fixed last | Eight 1 KiB | 175: header; 340: register | — |
| Jaleco SS 88006 | [18](https://www.nesdev.org/wiki/INES_Mapper_018) | 8+8+8 KiB + fixed last | Eight 1 KiB | Register | CPU cycles, down, 4/8/12/16 bits |
| Sachen 74LS374N | [150](https://www.nesdev.org/wiki/INES_Mapper_150), [243](https://www.nesdev.org/wiki/INES_Mapper_243) | 32 KiB | 8 KiB | Register, incl. three nametables on one page | — |
| Sachen 8259 | [137](https://www.nesdev.org/wiki/INES_Mapper_137) and its second number [109](https://www.nesdev.org/wiki/INES_Mapper_109), [138, 139, 141](https://www.nesdev.org/wiki/Sachen_8259) and 141's second number [135](https://www.nesdev.org/wiki/INES_Mapper_135) | 32 KiB | 137: four 1 KiB + fixed; 138/139/141: four 2 KiB, times 1/4/2 | Register, incl. three nametables on one page | — |
| TXC 05-00002-010 | [36](https://www.nesdev.org/wiki/INES_Mapper_036), [132](https://www.nesdev.org/wiki/INES_Mapper_132), [173](https://www.nesdev.org/wiki/INES_Mapper_173) | 32 KiB; 173: fixed | 8 KiB | Header | — |
| JV001 | [136](https://www.nesdev.org/wiki/INES_Mapper_136), [147](https://www.nesdev.org/wiki/INES_Mapper_147), [172](https://www.nesdev.org/wiki/INES_Mapper_172) | 32 KiB; 172: fixed | 8 KiB | Header; 172: register | — |
| Irem G-101 | [32](https://www.nesdev.org/wiki/INES_Mapper_032) | 8+8 KiB + fixed last 16, `$8000`/`$C000` swap; submapper 1: no swap | Eight 1 KiB | Register; submapper 1: one screen | — |
| Irem H3001 | [65](https://www.nesdev.org/wiki/INES_Mapper_065) | 8+8 KiB + fixed last 16, `$8000`/`$C000` swap | Eight 1 KiB | Register | CPU cycles, 16 bits, down to 0 |
| Taito TC0190, TC0690 | [33](https://www.nesdev.org/wiki/INES_Mapper_033), [48](https://www.nesdev.org/wiki/INES_Mapper_048) | 8+8 KiB + fixed last 16 | 2+2+1+1+1+1 KiB | Register | 48: falls of PPU A12 |
| Konami VRC1 | [75](https://www.nesdev.org/wiki/VRC1), [151](https://www.nesdev.org/wiki/INES_Mapper_151) | 8+8+8 KiB + fixed last | Two 4 KiB | Register | — |
| Konami VRC3 | [73](https://www.nesdev.org/wiki/VRC3) | 16 KiB + fixed last | RAM | Header | CPU cycles, up, 16 or 8 bits |
| Sunsoft 3 | [67](https://www.nesdev.org/wiki/INES_Mapper_067) | 16 KiB + fixed last | Four 2 KiB | Register | CPU cycles, 16 bits, down |
| Taito X1-005 | [80](https://www.nesdev.org/wiki/Taito_X1-005), [207](https://www.nesdev.org/wiki/INES_Mapper_207) | 8+8+8 KiB + fixed last | 2+2+1+1+1+1 KiB | Register; 207: per nametable, from CHR bank bit 7 | — |
| Taito X1-017 | [82, 552](https://www.nesdev.org/wiki/Taito_X1-017) | 8+8+8 KiB + fixed last; 82 and 552 order the bank bits differently | 2+2+1+1+1+1 KiB, halves can swap | Register | CPU cycles, down, 16 to 4,112 |
| NTDEC | [112](https://www.nesdev.org/wiki/INES_Mapper_112) | 8+8 KiB + fixed last 16 | 2+2+1+1+1+1 KiB, the last four with a ninth bit | Register | — |
| NTDEC TC-112 | [193](https://www.nesdev.org/wiki/INES_Mapper_193) | 8 KiB + fixed last 24 | 4+2+2 KiB | Header until its register is written | — |
| Daou DIS23C01 | [156](https://www.nesdev.org/wiki/INES_Mapper_156) | 16 KiB + fixed last | Eight 1 KiB, 10 bits | One screen until its register is written | — |
| Zemina | [190](https://www.nesdev.org/wiki/INES_Mapper_190) | 16 KiB + fixed first | Four 2 KiB | Header | — |
| G0151-1 | [246](https://www.nesdev.org/wiki/INES_Mapper_246) | Four 8 KiB; A17 forced high around the vectors | Four 2 KiB | Header | — |
| Asder PC-95 | [365](https://www.nesdev.org/wiki/NES_2.0_Mapper_365) | Four 8 KiB, the last always odd | Eight 1 KiB of RAM | Header | — |
| Tengen RAMBO-1 | [64](https://www.nesdev.org/wiki/RAMBO-1), [158](https://www.nesdev.org/wiki/INES_Mapper_158) | 8+8+8 KiB + bank `$1F`, `$8000`/`$C000` swap | 2+2+1+1+1+1 KiB or eight 1 KiB, halves can swap | Register; 158: per nametable, from CHR bank bit 7 | Rises of PPU A12, or every 4 CPU cycles |

- **Mapper 48's interrupt** follows a [hardware probe of the TC0690](https://forums.nesdev.org/viewtopic.php?t=18277):
  the counter steps on every fall of PPU A12 between pattern table reads, with no filter, and
  requests an interrupt when it wraps; `$C002`/`$C003` only mask it. A later post there says that one
  game needs a write of `$C000` to acknowledge as well; the probe did not show that, so it is not
  modelled. That nametable reads leave the last A12 level alone is `UNPINNED`.
- 151 is a VRC1 in a Vs. System, whose header says that there are four nametables.
- 365 is a computer. One of its registers from `$C000` up arranges the nametables; the wiki doesn't know which, so
  here the header does. Its keyboard, printer and tape are not modelled.
- Mapper 210 without a submapper is taken for a 175 when the header has a battery, else for a 340.
- **PRG RAM inside the chip.** The X1-005 has 128 bytes at `$7F00`, seen twice, behind a key; the X1-017
  has 5 KiB in three pieces with a key each, and pulls the bus to 0 wherever nothing answers; 246 has
  2 KiB at `$6800`. These sit in the header's PRG RAM, so a header that gives none leaves them out.
- **Mapper 82's interrupt** follows a [probe of the chip](https://forums.nesdev.org/viewtopic.php?p=246602#p246602).
  No game uses it. Whether the counter wraps at 0 is `UNPINNED`; here it stops.
- **Mapper 112's ninth CHR bit** (`$C000`) is missing from the wiki. It is taken from
  [MAME](https://github.com/mamedev/mame/blob/master/src/devices/bus/nes/ntdec.cpp), another emulator,
  because a 512 KiB game cannot be reached without it. When the bit takes effect is `UNPINNED`.
- **RAMBO-1** follows a [study of the chip](https://github.com/teaguecl/nes_tengen_rambo1_research) on a
  test rig and in a console, which corrects the wiki on the interrupt counter, the first pulse after
  `$C001` and the state at power-on. One 8-bit counter serves both clocks: PPU A12, which must have
  been low for 16 falls of M2, or a divider by 4. The study's six test ROMs, which pass on a console,
  run in `tests/test_board_rambo.py`. `UNPINNED`: the A12 filter's state at power-on, which the study
  found between 0 and 10. Mapper 158's wiring comes from the wiki alone.
- Not modelled: mapper 156's interrupt line, which its page says is always asserted and never used;
  the X1-017 pulling down reads of the console's own registers and the extra CHR EPROM of one mapper 173 game.
- `tests/test_board_paged.py` checks the wiring against the register diagrams on synthetic images; no
  test from hardware covers these boards, mapper 64 apart.

## Boards that map the nametables page by page (`crates/cart/src/board/ntbank.rt`)

On the boards above, the pattern tables are CHR and the nametables the console's 2 KiB (or RAM of the
board's own). These chips decide it for each 1 KiB, so a nametable can be a page of CHR ROM, and on the
Namco 163 a pattern table can be the console's RAM. One state (`Ntbank`), one specification
(`crates/cart/specs/Ntbank.antt`) and one codec serve them; `NtbankKind` names the chip and its wiring.
The registers power on at 0 (`UNPINNED`: undefined on hardware).

| Chip | Mapper | PRG | CHR | Nametables | IRQ |
|---|---|---|---|---|---|
| Namco 129, 163 | [19](https://www.nesdev.org/wiki/INES_Mapper_019) | 8+8+8 KiB + fixed last | Eight 1 KiB, each CHR or the console's RAM | Four 1 KiB, the same choice | CPU cycles, 15 bits, up to `$7FFF` |
| Konami VRC6 | [24, 26](https://www.nesdev.org/wiki/VRC6); 26 swaps A0 and A1 | 16+8 KiB + fixed last | Eight 1 KiB, four 2 KiB, or 4+2 | Register, with or without the banks' lowest bits; CHR ROM or the console's RAM | [VRC](https://www.nesdev.org/wiki/VRC_IRQ): scanlines or CPU cycles |
| Konami VRC7 | [85](https://www.nesdev.org/wiki/VRC7); submapper 1: A3, 2: A4, none: either, but `$E008` doesn't stop the sound chip as `$E000` does | 8+8+8 KiB + fixed last | Eight 1 KiB | Register | VRC |
| Sunsoft 4 | [68](https://www.nesdev.org/wiki/INES_Mapper_068) | 16 KiB + fixed last | Four 2 KiB | Register; the console's RAM or two pages of the last 128 KiB of CHR ROM | — |
| UNROM 512 | [30](https://www.nesdev.org/wiki/UNROM_512) | 16 KiB + fixed last; flash | 8 of 32 KiB of RAM | Header: two pages, one by register, or four in the last 8 KiB of CHR RAM; submapper 3: register | — |
| GTROM | [111](https://www.nesdev.org/wiki/GTROM) | 32 KiB; flash | 8 of 16 KiB of RAM | Four and `$3000-$3EFF`, one of two sets, in 16 KiB of RAM | — |
| NES-4MROM-512 | [595](https://www.nesdev.org/wiki/NES_2.0_Mapper_595) | 16 KiB + fixed last; flash | 8 KiB of RAM | Four, in the other 8 KiB of that RAM | — |
| One ROM | [218](https://www.nesdev.org/wiki/INES_Mapper_218) | Fixed 32 KiB | The console's 2 KiB | The same 2 KiB, with its A10 on PPU A10, A11, A12 or A13 by the header | — |
| *Double Dragon II* copies | [127](https://www.nesdev.org/wiki/INES_Mapper_127), experimental | Four 8 KiB slots | Eight 1 KiB pages | Four separate CIRAM selects | Two proposed circuits below |
| A copy of *Gryzor* | [326](https://www.nesdev.org/wiki/NES_2.0_Mapper_326) | 8+8+8 KiB + fixed last | Eight 1 KiB | One of the console's two pages each, by a register | — |
| Discrete logic in place of the 163 | [330](https://www.nesdev.org/wiki/NES_2.0_Mapper_330) | 8+8+8 KiB + fixed last | Eight 1 KiB | One of the console's two pages each, by a register | CPU cycles, 15 bits, up to the carry that clears its own switch |
| Two copies of licensed games | [417](https://www.nesdev.org/wiki/NES_2.0_Mapper_417); submapper 1: *RoboCop* | 8+8+8 KiB + fixed last | Eight 1 KiB | One of the console's two pages each, by a register, or on submapper 1 by bit 7 of the first four CHR banks | CPU cycles: 1,024 after `$8030` is written, or 4,096 on submapper 1; the counter never stops |

- **Mapper 127 is experimental.** The [wiki](https://www.nesdev.org/wiki/INES_Mapper_127)
  names one game and gives no registers. [Several boards of this family](https://forums.nesdev.org/viewtopic.php?p=283728#p283728)
  use the same address mask, $8073. They disagree about the destinations.
  Both options use $8000–$8003 for PRG, $8010–$8013 and $8020–$8023 for
  CHR, and $8040 to disable and acknowledge IRQ. Only a fresh enable
  after a disable starts the interval again. Power-up selects PRG page
  15 in all four slots. The state stores their inverted low four bits.
  - By default use the [historical Nintendulator assignment](https://github.com/gmestanley/NintendulatorNRS-DBG/blob/adc6a7436d851f7d11e7254d9cc4cce865759319/src-mappers/src/iNES/mapper127.cpp).
    The last slot selects pages 12 through 15. $8050–$8053 set CIRAM A10,
    and $8030 enables the interrupt after 256 CPU clocks.
  - With `--board-revision dd2-90`, use [the board marked 90 1 11](http://krzysiobal.com/carts/?action=view&id=90).
    On its [schematic](http://krzysiobal.com/carts/?action=getfile&id=90&type=s&seq=0&thumb=0),
    U5 sends $8030–$8033 to the CIRAM bank register and $8050 to the
    interrupt enable. U9 reads the middle two entries in reverse order.
    U8 and U12 route D5 to CHR A16 and D6 to A15, assuming physical ROM
    order. The last PRG page stays fixed. With JP3, JP4, JP5 and JP7
    closed, U2 sees M2 and Q7, Q9 and Q11 of the 4020. Their first
    coincidence is 64 + 256 + 1,024 = 1,344. The falling edge of M2
    after that count clocks U1B, so the model interrupts on clock 1,345.
  - [Tests](../tests/test_mapper127.py) exercise both layouts on synthetic
    iNES and NES 2.0 images. UNPINNED are the mapper assignment itself,
    reset values, power-up pages, the last bank's output enable, CHR
    dump order, jumper settings and the exact IRQ phase. No physical
    board or game image has been used to confirm either layout.
- **The Namco 163's RAM.** 128 bytes behind an address and a data port, in the cartridge's `vram`
  with the port and the sound's two counters. The [sound channels](https://www.nesdev.org/wiki/Namco_163_audio)
  keep their phases there, where a program can read them, so they run: one of the enabled channels every
  15 CPU cycles. That they take turns from channel 8 down, and what the RAM holds at power-on, is `UNPINNED`.
  Where the header has a battery, `--save-ram` keeps these bytes too, after the rest: some games save there.
- **Mapper 68's second cartridge.** One game takes a small cartridge on top, whose ROM answers for
  107,520 CPU cycles after a write to `$6000` with the RAM off. NES 2.0 marks it with submapper 1. An iNES
  header cannot, so ratnes goes by the size of PRG ROM: more than the main cartridge's 128 KiB and less
  than the 256 KiB an ordinary board can hold.
- **The flash chip of 30, 111 and 595** (`ntbank_flash.rt`) follows the
  [data sheet of the SST39SF040](https://ww1.microchip.com/downloads/en/DeviceDoc/20005022C.pdf): program
  a byte (which only clears bits), erase 4 KiB or everything, identify, and the two status bits while
  it is busy. On mapper 30 the header's battery bit says that a game uses it. `Rom` never changes, so
  `vram` holds how the chip differs from the image. `UNPINNED`: how long it is busy, here the data
  sheet's typical 14 us, 18 ms and 70 ms at an NTSC console's clock (a chip may take 20 us, 25 ms and
  100 ms); the bits other than DQ7 and DQ6 while it is; and whether a wrong write that could begin a
  command begins one.
- Mapper 30 has bus conflicts without the battery bit or with submapper 2. Not modelled: its
  submapper 4's LEDs and GTROM's.
- 595's bank register takes one bit at a time, from bit 0 of a write to `$C000-$FFFF`, and shows what it holds after
  each. `UNPINNED`: that it starts at 0.
- The pages of 326 and 330 only link to a forum. The registers here are those that people there traced on the boards:
  [326](https://forums.nesdev.org/viewtopic.php?p=218722#p218722),
  [330](https://forums.nesdev.org/viewtopic.php?p=220157#p220157). `UNPINNED`: that their registers start at 0, and
  that 330's RAM is always on.
- A read of GTROM's register latches what is on the open bus, as its page says.
- The VRC's page says in one place that every write to the control register resets the prescaler and in
  another that a write with the enable bit set does. The second is implemented, `UNPINNED`.
- [What the 163, the VRC6 and the VRC7 add to the console's sound](#sound-chips-cratescartsrcboardsoundrt).
- Not modelled: the Namco 163 with CHR RAM beside its CHR ROM, which no known board has.
- `tests/test_board_ntbank.py` and `tests/test_board_flash.py` check the wiring against the register
  diagrams, and the flash chip against its data sheet, on synthetic images; no test from hardware covers
  these boards.

## Bandai's boards and their serial EEPROMs (`crates/cart/src/board/fcg.rt`, `fcg_serial.rt`)

One state (`Fcg`), one specification (`specs/Fcg.antt`) and one codec for the
[FCG-1, FCG-2 and LZ93D50](https://www.nesdev.org/wiki/Bandai_FCG_board). PRG is 16 KiB and the last
16 KiB, the nametables come from a register, and a 16-bit counter goes down once a CPU cycle and
requests an interrupt when it holds 0.

| Chip | Mapper | Registers | CHR | Saves in |
|---|---|---|---|---|
| FCG-1, FCG-2 | [16](https://www.nesdev.org/wiki/INES_Mapper_016) submapper 4 | `$6000-$7FFF`; writes change the counter itself | Eight 1 KiB | — |
| LZ93D50 | 16 submapper 5 | `$8000-$FFFF`; writes change a latch, copied by `$800A` | Eight 1 KiB | X24C02, with a battery in the header |
| Either | 16 without a submapper | Both ranges | Eight 1 KiB | X24C02, with a battery |
| LZ93D50 | [159](https://www.nesdev.org/wiki/INES_Mapper_159) | As submapper 5 | Eight 1 KiB | X24C01 |
| LZ93D50, BA-JUMP2 | [153](https://www.nesdev.org/wiki/INES_Mapper_153) | As submapper 5; bit 0 of `$8000` picks 256 KiB of PRG | 8 KiB of RAM | 8 KiB of RAM, enabled by `$800D` |
| LZ93D50P, Datach | [157](https://www.nesdev.org/wiki/INES_Mapper_157) | As submapper 5 | 8 KiB of RAM | X24C02, and an X24C01 on the game cartridge with a battery |

- **The EEPROMs** (`specs/Serial.antt`) follow Xicor's data sheets for the
  [X24C02](https://www.radiodetali.perm.ru/goodstech/102546_17791.pdf) and the
  [X24C01](https://xdevs.com/doc/xDevs.com/K1801/X24C01SM-3.5.pdf) edge by edge: start, stop,
  acknowledgements, four-byte pages, sequential reads, and the X24C01 taking its word address where the
  X24C02 takes a device address. Contents and state are in the cartridge's `vram`.
- `UNPINNED`: a byte is stored when it has been received, not in the write cycle of about 5 ms after a
  stop, during which a real chip answers nobody; the contents of a new chip, here 0; what the registers
  hold at power-on, here 0.
- The [Datach scanner](controllers.md#barcode-readers) drives D3. In the
  EEPROM window the remaining undriven pins retain the [actual CPU bus
  value](../tests/test_cart_pins.py), including on indexed loads that cross a page.
- Mapper 153 still assumes that its four outer-bank registers agree.
  The PPU address selects one on hardware.
- `tests/test_board_fcg.py` checks the registers against the wiki and drives the EEPROMs as the data
  sheets' figures do; no test from hardware covers these boards.
- *Famicom Jump II* shows a black screen from RAM that holds zeros, here and in Mesen.
  [The wiki](https://www.nesdev.org/wiki/INES_Mapper_153) says the same of the console, and that a reset
  gets it going. So it is here: with a reset in frame 120 the game shows its title screen.

## Boards with registers around an MMC3 (`crates/cart/src/board/mmc3x.rt`, `mmc3x_write.rt`)

One state (`Mmc3x`), one specification (`specs/Mmc3x.antt`) and one codec. The MMC3 inside is the one of
mapper 4, with its own specification; these boards change the lines around it. "And, or" below act on
the page number that the MMC3 puts out, whose two fixed pages are 62 and 63.

| Mapper | What is around the MMC3 |
|---|---|
| [37](https://www.nesdev.org/wiki/INES_Mapper_037), [47](https://www.nesdev.org/wiki/INES_Mapper_047), [49](https://www.nesdev.org/wiki/INES_Mapper_049), [52](https://www.nesdev.org/wiki/INES_Mapper_052) | A register at `$6000-$7FFF`, written as the MMC3's RAM would be, picks a block of PRG and CHR; 49 can also bank PRG by 32 KiB; 52 can lock the register, and its submappers 13 and 14 have 8 KiB of CHR RAM too |
| [44](https://www.nesdev.org/wiki/INES_Mapper_044) | Bits 0-2 of `$A001` pick the block |
| [45](https://www.nesdev.org/wiki/INES_Mapper_045), [251](https://www.nesdev.org/wiki/INES_Mapper_251) | Four registers written in turn at `$6000`: masks and outer lines for CHR and PRG, and a lock; `$6001` starts over |
| [410](https://www.nesdev.org/wiki/NES_2.0_Mapper_410) | 45, with 8 KiB of CHR RAM, on the PPU's own lines, while bit 6 of the third register is set |
| [205](https://www.nesdev.org/wiki/INES_Mapper_205), [131](https://www.nesdev.org/wiki/INES_Mapper_131) | A register at `$6000-$7FFF` picks one of four blocks |
| [367](https://www.nesdev.org/wiki/NES_2.0_Mapper_367) | 205 whose register takes A0 and A1 of a write's address in place of the data |
| [74](https://www.nesdev.org/wiki/INES_Mapper_074), [192](https://www.nesdev.org/wiki/INES_Mapper_192), [194](https://www.nesdev.org/wiki/INES_Mapper_194) | CHR pages 8-9, 8-11 or 0-1 are RAM |
| [119](https://www.nesdev.org/wiki/INES_Mapper_119) (TQROM), [191](https://www.nesdev.org/wiki/INES_Mapper_191) | Bit 6, or bit 7, of the CHR page picks RAM; 191 with all of its CHR ROM has an outer bank at `$90AA` |
| [245](https://www.nesdev.org/wiki/INES_Mapper_245) | CHR is 8 KiB of RAM, and the MMC3's CHR A11 is PRG A19 |
| [262](https://www.nesdev.org/wiki/NES_2.0_Mapper_262) | `$4100` has a high CHR line for each 2 KiB, or picks 8 KiB of CHR RAM |
| [114](https://www.nesdev.org/wiki/INES_Mapper_114), [182](https://www.nesdev.org/wiki/INES_Mapper_182), [115](https://www.nesdev.org/wiki/INES_Mapper_115), [248](https://www.nesdev.org/wiki/INES_Mapper_248), [123](https://www.nesdev.org/wiki/INES_Mapper_123), [187](https://www.nesdev.org/wiki/INES_Mapper_187) | A register can bank PRG by 16 or 32 KiB instead; 114 and 123 mix up the MMC3's registers |
| [189](https://www.nesdev.org/wiki/INES_Mapper_189), [196](https://www.nesdev.org/wiki/INES_Mapper_196) | PRG by 32 KiB; 196 wires the MMC3's A0 to another line |
| [197](https://www.nesdev.org/wiki/INES_Mapper_197) | CHR in pages of twice the size |
| [250](https://www.nesdev.org/wiki/INES_Mapper_250) | The MMC3's A0 is A10 and its data is A0-A7 |
| [472](https://www.nesdev.org/wiki/NES_2.0_Mapper_472) | 52 with its bits in another order |
| [473](https://www.nesdev.org/wiki/NES_2.0_Mapper_473) | Four registers at `$4800`: until the first is written, the last page of the first 512 KiB everywhere; then 8 KiB four times, or an MMC3 with up to 2 MiB of PRG, whose registers can be locked |
| [254](https://www.nesdev.org/wiki/INES_Mapper_254) | RAM reads are garbled until `$8000` has been written |

- The pages of 472 and 473 have no registers. Those here are from [472's board](http://krzysiobal.com/carts/?action=view&id=494)
  and from [a description of 473's](https://forums.nesdev.org/viewtopic.php?p=288190#p288190). `UNPINNED`: that a reset takes 472 back to its menu, as it does 52;
  473's last two pages with 2 MiB, and that it answers at those four addresses only.
- An iNES header cannot declare CHR RAM beside CHR ROM, so for mappers 74, 119, 191, 192 and 194 the
  mapper number decides its size.
- `UNPINNED`: what the registers hold at power-on, here 0, with all of CHR within reach on 45; the solder
  pads of 115 and the jumper of 262, here open; the seven lines of 187's protection read that no game
  asks for; that the MMC3s are Sharp's, except in 114, whose games need the other interrupt.
- Not modelled: 45's menu switch at `$5000-$5FFF`; the solder pad of 205 that forces block 3; the
  multiplexer of 250 on one board, which fixes two PRG pages.
- `tests/test_board_mmc3x.py` checks the registers against the wiki; no test from hardware covers these
  boards.

## Boards that choose whole games at once (`crates/cart/src/board/multi.rt`, `multi_write.rt`)

Mostly multicarts. One state (`Multi`), one specification (`specs/Multi.antt`) and one codec. A latch or two
hold a PRG bank of 16 or 32 KiB, an 8 KiB CHR bank and the mirroring. Many of these boards latch the address
lines of a write to `$8000-$FFFF` and ignore its data.

| Mapper | What picks the banks |
|---|---|
| [58](https://www.nesdev.org/wiki/INES_Mapper_058) and [213](https://www.nesdev.org/wiki/INES_Mapper_213), [59](https://www.nesdev.org/wiki/INES_Mapper_059), [61](https://www.nesdev.org/wiki/INES_Mapper_061), [200](https://www.nesdev.org/wiki/INES_Mapper_200), [201](https://www.nesdev.org/wiki/INES_Mapper_201), [202](https://www.nesdev.org/wiki/INES_Mapper_202), [212](https://www.nesdev.org/wiki/INES_Mapper_212), [225](https://www.nesdev.org/wiki/INES_Mapper_225) and [255](https://www.nesdev.org/wiki/INES_Mapper_255), [227](https://www.nesdev.org/wiki/INES_Mapper_227), [229](https://www.nesdev.org/wiki/INES_Mapper_229), [231](https://www.nesdev.org/wiki/INES_Mapper_231), [242](https://www.nesdev.org/wiki/INES_Mapper_242), [290](https://www.nesdev.org/wiki/NES_2.0_Mapper_290) | The address lines of a write to `$8000-$FFFF`. 59 can lock its latch and show its jumpers in place of the ROM; submapper 1 of 61 and of 200 is wired differently; 225 has four nibbles of RAM at `$5800`; 227 and 242 can protect CHR RAM |
| [15](https://www.nesdev.org/wiki/INES_Mapper_015), [62](https://www.nesdev.org/wiki/INES_Mapper_062), [228](https://www.nesdev.org/wiki/INES_Mapper_228) | Address lines and data. 15 has four PRG layouts, one of them a single 8 KiB page |
| [177](https://www.nesdev.org/wiki/INES_Mapper_177), [188](https://www.nesdev.org/wiki/INES_Mapper_188), [203](https://www.nesdev.org/wiki/INES_Mapper_203) | The data. 188 also reads its microphone at `$6000-$7FFF` |
| [41](https://www.nesdev.org/wiki/INES_Mapper_041), [46](https://www.nesdev.org/wiki/INES_Mapper_046) | An outer register at `$6000` and an inner one at `$8000` |
| [57](https://www.nesdev.org/wiki/INES_Mapper_057), [221](https://www.nesdev.org/wiki/INES_Mapper_221), [226](https://www.nesdev.org/wiki/INES_Mapper_226) | Two registers at `$8000-$FFFF`; 221 takes both from the address lines |
| [178](https://www.nesdev.org/wiki/INES_Mapper_178) | Four registers at `$4800-$4803` |
| [234](https://www.nesdev.org/wiki/INES_Mapper_234) | Two registers at `$FF80-$FF9F` and `$FFE8-$FFF7`, which take the byte on the bus when the CPU reads there, or writes. Bits 5 to 0 of the first lock it until a reset |
| [60](https://www.nesdev.org/wiki/INES_Mapper_060) | The reset button: each press shows the next of four games |
| [230](https://www.nesdev.org/wiki/INES_Mapper_230) | The data, and the reset button: each press changes between the board's two chips |
| [143](https://www.nesdev.org/wiki/INES_Mapper_143) | None: 32 KiB of PRG, 8 KiB of CHR and a protection read at `$4100-$5FFF` |

- An iNES header cannot say which wiring a cartridge has, so a battery in the header picks the variant of
  15, 227 and 242 that never protects CHR RAM, and 242 with more than 512 KiB of PRG has a second chip.
- `UNPINNED`: that every latch holds 0 at power-on; that 178 answers at exactly those four addresses; that
  188's microphone reads low when nobody sings; that only 41, 188 and 234 have bus conflicts; the solder
  pads and switches, here all 0; that 230 starts with its 128 KiB chip, and that its bank goes back to 0
  when the chip changes.
- Images of 59 are also found numbered 60, whose own board has no register at all. The header cannot tell
  them apart, so 60 is taken at its word.
- Not modelled: the speech chips of 177 and 178; the infrared sensor and the solder pads of 178; the
  lockout chip's register of 234; what the PPU reads when 234 selects CHR ROM that is not there (here the
  banks repeat).
- `tests/test_board_multi.py` checks the registers against the wiki; no test from hardware covers these
  boards.

## The disk system's games on cartridges (`crates/cart/src/board/disk.rt`, `disk_write.rt`)

Unlicensed cartridges of Famicom Disk System games, and two copies of *Super Mario Bros. 3* made of the same
parts. One state (`Disk`), one specification (`specs/Disk.antt`) and one codec. A disk game was one program in
RAM, so most of the ROM is at fixed places, a piece or two of it is banked, often at `$6000`, and a counter of
CPU cycles stands in for the disk system's timer.

| Mapper | What is banked | Interrupt |
|---|---|---|
| [40](https://www.nesdev.org/wiki/INES_Mapper_040) | 8 KiB at `$C000`, by a register at `$E000`; submapper 1 is a multicart with one more, which takes address lines | 4,096 cycles after it is enabled, for 4,096 |
| [42](https://www.nesdev.org/wiki/INES_Mapper_042) | 8 KiB at `$6000`, 8 KiB of CHR and the mirroring | 24,576 cycles, for 8,192 |
| [43](https://www.nesdev.org/wiki/INES_Mapper_043), [368](https://www.nesdev.org/wiki/NES_2.0_Mapper_368) | 8 KiB at `$C000`, by `$4022`, in a scrambled order; 43 has 2 KiB of ROM at `$5000`, and 368 a latch that can be read | 4,096 cycles |
| [50](https://www.nesdev.org/wiki/INES_Mapper_050), [416](https://www.nesdev.org/wiki/NES_2.0_Mapper_416) | The same game by `$4020`; 416 is a multicart, with 50's registers in the mode for it | 4,096 cycles; 50's takes itself back like 40's |
| [357](https://www.nesdev.org/wiki/NES_2.0_Mapper_357) | The same game on a multicart that picks by switches, here set to it | 4,096 cycles |
| [142](https://www.nesdev.org/wiki/INES_Mapper_142), [56](https://www.nesdev.org/wiki/INES_Mapper_056) | Kaiser's KS202: 8 KiB at `$6000`, `$8000`, `$A000` and `$C000`; 56 has RAM at `$6000`, a high PRG line for each window, eight 1 KiB CHR banks and the mirroring beside it | 16 bits, counting up to the overflow |
| [106](https://www.nesdev.org/wiki/INES_Mapper_106) | Four PRG and eight CHR banks and the mirroring, in 16 registers | 16 bits; it always runs, and stops at `$FFFF` by itself |
| [108](https://www.nesdev.org/wiki/INES_Mapper_108) | 8 KiB at `$6000`, or 8 KiB of CHR, or both: four boards, one for each submapper | None |
| [120](https://www.nesdev.org/wiki/INES_Mapper_120), [125](https://www.nesdev.org/wiki/INES_Mapper_125), [306](https://www.nesdev.org/wiki/NES_2.0_Mapper_306), [415](https://www.nesdev.org/wiki/NES_2.0_Mapper_415) | 8 KiB at `$6000`; 125 has RAM at `$C000` | None |
| [304](https://www.nesdev.org/wiki/NES_2.0_Mapper_304) | 8 KiB at `$6000` | 5,750 cycles |
| [535](https://www.nesdev.org/wiki/NES_2.0_Mapper_535) | 8 KiB at `$6000`; RAM at `$B800-$D7FF` | 7,560 cycles |
| [549](https://www.nesdev.org/wiki/NES_2.0_Mapper_549) | 8 KiB at `$6000`, by the address of a write | None |
| [302](https://www.nesdev.org/wiki/NES_2.0_Mapper_302), [305](https://www.nesdev.org/wiki/NES_2.0_Mapper_305) | Eight, or four, banks of 2 KiB from `$6000`. The fixed ones of 305 are in reverse order | None |
| [307](https://www.nesdev.org/wiki/NES_2.0_Mapper_307), [522](https://www.nesdev.org/wiki/NES_2.0_Mapper_522) | An MMC3's pair of registers for two PRG banks; 307 also has one for each nametable | None |
| [309](https://www.nesdev.org/wiki/NES_2.0_Mapper_309) | 8 KiB at `$8000`; RAM at `$6000` | None |
| [312](https://www.nesdev.org/wiki/NES_2.0_Mapper_312) | 16 KiB at `$8000`, by a register at `$6000` | None |
| [346](https://www.nesdev.org/wiki/NES_2.0_Mapper_346) | 32 KiB, by a write to one of two addresses | None |
| [103](https://www.nesdev.org/wiki/INES_Mapper_103), [347](https://www.nesdev.org/wiki/NES_2.0_Mapper_347) | *Doki Doki Panic*, with RAM in the middle of the ROM: 103 has 16 KiB of it and can switch it off for reads; 347 has 8 KiB, and its banks are 3 KiB and 1 KiB | None |
| [538](https://www.nesdev.org/wiki/NES_2.0_Mapper_538) | One register for the banks at `$6000` and `$8000` | None |
| [539](https://www.nesdev.org/wiki/NES_2.0_Mapper_539) | 8 KiB at `$A000`, with RAM in six pieces over the ROM | None |
| [548](https://www.nesdev.org/wiki/NES_2.0_Mapper_548) | 16 KiB at `$8000`, which waits in a latch until a second write | Asked for from 23,680 to 24,319 cycles |
| [303](https://www.nesdev.org/wiki/NES_2.0_Mapper_303) | 16 KiB at `$8000`, which waits in a latch until `$5100` is written; RAM at `$6000` | The disk system's timer by `$4020`, `$4021` and `$4030`: once, one cycle after the count gets to 0 |
| [554](https://www.nesdev.org/wiki/NES_2.0_Mapper_554) | 8 KiB at `$6000` and 8 KiB of CHR, by reading certain addresses | None |

- An iNES header has no submapper: 108's boards are told apart by the CHR memory and the mirroring, as its page
  says. Nor can it declare 103's 16 KiB of RAM, so the mapper number does.
- `UNPINNED`: the registers' values at power-on, but for those that the pages give (56's high lines, 106's PRG
  banks, 346, 548), here 0; the address masks that the pages do not know, where a register answers only at the
  address given; the lengths of 304's and 535's counters, which the pages take from another emulator, and
  whether 304 has a working one at all; what a counter does when nobody answers its interrupt, unless the page
  says so; the length of 548's; that a write to `$C000` answers the KS202's; three fixed banks of 416, taken from
  mapper 50; the address lines of 539's RAM; that 303's `$4021` starts its timer, for the board's page has no
  `$4022`, with which a program starts the disk system's; the other bits of its `$4030`, here 0.
- 549's page has no registers; they are from [its board](https://forums.nesdev.org/viewtopic.php?p=242567#p242567), as is the order of the ROM's banks.
- Not modelled: 357's switches, which only the disk game's position is for.
- These cartridges have no sound chip, though many of the games still write to the disk system's.
- `tests/test_board_disk.py` checks the registers, the RAM's places and the counters against the wiki; no test
  from hardware covers these boards.

## Multicarts with one latch (`crates/cart/src/board/menu.rt`, `menu_write.rt`)

More multicarts and a few single games. One state (`Menu`), one specification (`specs/Menu.antt`) and one codec.
A write to `$8000-$FFFF` latches address lines, the byte, or both; the latch holds a PRG bank of 16 or 32 KiB,
often with the upper 16 KiB fixed as on UNROM, an 8 KiB CHR bank and the mirroring.

| Mapper | What the latch takes |
|---|---|
| [63](https://www.nesdev.org/wiki/INES_Mapper_063), [81](https://www.nesdev.org/wiki/INES_Mapper_081), [174](https://www.nesdev.org/wiki/INES_Mapper_174), [214](https://www.nesdev.org/wiki/INES_Mapper_214), [217](https://www.nesdev.org/wiki/INES_Mapper_217), [235](https://www.nesdev.org/wiki/INES_Mapper_235), [261](https://www.nesdev.org/wiki/NES_2.0_Mapper_261), [288](https://www.nesdev.org/wiki/NES_2.0_Mapper_288), [300](https://www.nesdev.org/wiki/NES_2.0_Mapper_300), [338](https://www.nesdev.org/wiki/NES_2.0_Mapper_338), [340](https://www.nesdev.org/wiki/NES_2.0_Mapper_340), [341](https://www.nesdev.org/wiki/NES_2.0_Mapper_341), [349](https://www.nesdev.org/wiki/NES_2.0_Mapper_349), [385](https://www.nesdev.org/wiki/NES_2.0_Mapper_385), [402](https://www.nesdev.org/wiki/NES_2.0_Mapper_402), [541](https://www.nesdev.org/wiki/NES_2.0_Mapper_541); [39](https://www.nesdev.org/wiki/INES_Mapper_039), [54](https://www.nesdev.org/wiki/INES_Mapper_054), [110](https://www.nesdev.org/wiki/INES_Mapper_110), [129](https://www.nesdev.org/wiki/INES_Mapper_129), [301](https://www.nesdev.org/wiki/NES_2.0_Mapper_301) are second numbers of 241, 201, 243, 58 and 242 | The address lines. 235 has one to four ROMs, and no ROM answers for the empty sockets; 63's menu finds out in the same way how many games there are; 402 can show the last 8 KiB at `$6000`; 541 hears `$C000-$FFFF` only |
| [29](https://www.nesdev.org/wiki/INES_Mapper_029), [271](https://www.nesdev.org/wiki/NES_2.0_Mapper_271), [285](https://www.nesdev.org/wiki/NES_2.0_Mapper_285), [299](https://www.nesdev.org/wiki/NES_2.0_Mapper_299), [379](https://www.nesdev.org/wiki/NES_2.0_Mapper_379), [381](https://www.nesdev.org/wiki/NES_2.0_Mapper_381), [409](https://www.nesdev.org/wiki/NES_2.0_Mapper_409), [429](https://www.nesdev.org/wiki/NES_2.0_Mapper_429), [453](https://www.nesdev.org/wiki/NES_2.0_Mapper_453), [481](https://www.nesdev.org/wiki/NES_2.0_Mapper_481) | The byte. 285's submapper 1 and 429's submappers 1 and 2 are wired differently; 381 changes to its other half at each reset |
| [265](https://www.nesdev.org/wiki/NES_2.0_Mapper_265) and its second number [128](https://www.nesdev.org/wiki/INES_Mapper_128), [375](https://www.nesdev.org/wiki/NES_2.0_Mapper_375), [378](https://www.nesdev.org/wiki/NES_2.0_Mapper_378), [380](https://www.nesdev.org/wiki/NES_2.0_Mapper_380), [382](https://www.nesdev.org/wiki/NES_2.0_Mapper_382), [414](https://www.nesdev.org/wiki/NES_2.0_Mapper_414), [435](https://www.nesdev.org/wiki/NES_2.0_Mapper_435), [438](https://www.nesdev.org/wiki/NES_2.0_Mapper_438), [449](https://www.nesdev.org/wiki/NES_2.0_Mapper_449), [454](https://www.nesdev.org/wiki/NES_2.0_Mapper_454), [519](https://www.nesdev.org/wiki/NES_2.0_Mapper_519) | Both: usually the game's bank in the byte, and the outer bank and the mode in the address lines, which one of them can lock |

- `UNPINNED`: that the latches hold 0 at power-on, but for 429's; that 63's submapper 1 has no ROM in the
  missing banks either; that 235 shows vertical mirroring for a clear A13, where its page says one thing in the
  table and another in the note on the 74'153; the outer lines of 285 in its 32 KiB mode; that 409 hears all of `$8000-$FFFF`; that
  only 271, 381, 382, 414 and 429's submapper 2 have bus conflicts.
- Nor have the pages of 277, 279 and 280. The registers are those of the boards that people traced:
  [277](https://forums.nesdev.org/viewtopic.php?p=211420#p211420), a byte; [279](http://krzysiobal.com/carts/?action=view&id=29), a byte at `$7000-$7FFF`, with
  bit 7 for a lock and other wiring for some of its banks; [280](https://forums.nesdev.org/viewtopic.php?p=211772#p211772), the address lines and the byte in
  turn, for its reset button changes between a multicart and a 128 KiB game with UNROM's wiring. `UNPINNED`: which of the
  two 280 starts with, and that the game's ROM comes last in the image.
- The pages of 214 and 217 have no registers. [Those here](https://forums.nesdev.org/viewtopic.php?p=294026#p294026) are
  the ones that a person who dumped the cartridges worked out; 217's are also on
  [its board's page](http://krzysiobal.com/carts/?action=view&id=131).
- The solder pads and switches that some games read in place of the ROM's lowest address lines are all 0.

## Multicarts with an outer register (`crates/cart/src/board/outer.rt`, `outer_write.rt`)

One state (`Outer`), one specification (`specs/Outer.antt`) and one codec. Beside the latch of the game's own
board, these keep an outer bank or a mode in a register of its own.

| Mapper | Where the registers are |
|---|---|
| [289](https://www.nesdev.org/wiki/NES_2.0_Mapper_289), [319](https://www.nesdev.org/wiki/NES_2.0_Mapper_319), [332](https://www.nesdev.org/wiki/NES_2.0_Mapper_332), [434](https://www.nesdev.org/wiki/NES_2.0_Mapper_434), [439](https://www.nesdev.org/wiki/NES_2.0_Mapper_439), [493](https://www.nesdev.org/wiki/NES_2.0_Mapper_493) | The outer one at `$6000-$7FFF`, the game's at `$8000-$FFFF` |
| [294](https://www.nesdev.org/wiki/NES_2.0_Mapper_294), [314](https://www.nesdev.org/wiki/NES_2.0_Mapper_314), [403](https://www.nesdev.org/wiki/NES_2.0_Mapper_403), [437](https://www.nesdev.org/wiki/NES_2.0_Mapper_437), [470](https://www.nesdev.org/wiki/NES_2.0_Mapper_470), [487](https://www.nesdev.org/wiki/NES_2.0_Mapper_487), [521](https://www.nesdev.org/wiki/NES_2.0_Mapper_521) | The outer one at `$4100-$5FFF`; 437 takes it from the address lines. 487 holds NINA-03 games and Color Dreams games, and hears each at its own address |
| [166](https://www.nesdev.org/wiki/INES_Mapper_166), [167](https://www.nesdev.org/wiki/INES_Mapper_167), [236](https://www.nesdev.org/wiki/INES_Mapper_236), [237](https://www.nesdev.org/wiki/INES_Mapper_237), [274](https://www.nesdev.org/wiki/NES_2.0_Mapper_274), [293](https://www.nesdev.org/wiki/NES_2.0_Mapper_293), [310](https://www.nesdev.org/wiki/NES_2.0_Mapper_310), [320](https://www.nesdev.org/wiki/NES_2.0_Mapper_320), [324](https://www.nesdev.org/wiki/NES_2.0_Mapper_324), [335](https://www.nesdev.org/wiki/NES_2.0_Mapper_335), [336](https://www.nesdev.org/wiki/NES_2.0_Mapper_336), [337](https://www.nesdev.org/wiki/NES_2.0_Mapper_337), [350](https://www.nesdev.org/wiki/NES_2.0_Mapper_350), [389](https://www.nesdev.org/wiki/NES_2.0_Mapper_389), [390](https://www.nesdev.org/wiki/NES_2.0_Mapper_390), [396](https://www.nesdev.org/wiki/NES_2.0_Mapper_396) and its second number [431](https://www.nesdev.org/wiki/NES_2.0_Mapper_431), [533](https://www.nesdev.org/wiki/NES_2.0_Mapper_533) | All of them at `$8000-$FFFF`, told apart by the address or by a mode bit. 236 (which is 390 too) and 389 take them from the address lines; 324 takes its outer bank when bit 7 rises; 533's latch can be read at `$E000-$EFFF` |
| [31](https://www.nesdev.org/wiki/INES_Mapper_031) | Eight 4 KiB PRG banks at `$5000-$5FFF` |
| [122](https://www.nesdev.org/wiki/INES_Mapper_122) | Two 4 KiB CHR banks at `$8000-$FFFF` |
| [286](https://www.nesdev.org/wiki/NES_2.0_Mapper_286) | Four 2 KiB CHR and four 8 KiB PRG banks, in address lines; a PRG write counts only if its solder pad's line is high |

- `UNPINNED`: that the registers hold 0 at power-on, but for those of 31, 286, 314 and the boards that a reset
  clears; 237's order of outer lines, and what its A0 does to a read; that 286's first pad is the one
  connected; which value of 310's bit is which mirroring; 314's fixed bank in UNROM mode, and the addresses its
  registers answer at; that 320's lowest outer line counts for nothing in its 256 KiB mode; that bits 4 to 7
  conflict on 336's submapper 1; that 521's bank has four bits; that 533's latch always wins over the ROM; that
  only 324, 336's submapper 1, 434, 493 and 533 have bus conflicts.
- The solder pads and switches are all 0, except 286's first.
- `tests/test_board_menu.py` checks both modules against the wiki; no test from hardware covers these boards.
- Three of these numbers have a game here to try. The one on 521 gives the same pictures as Mesen 2.1.1; the
  menu and the first game of 389 and the lessons of 533, behind its protection check, run, but Mesen refuses
  both numbers, so nothing else says how they should look.

## Multicarts around an MMC3 (`crates/cart/src/board/mmc3multi.rt`, `mmc3multi_write.rt`)

One state (`Mmc3Multi`: an `Mmc3` and eight bytes of registers), one specification (`specs/Mmc3multi.antt`)
and one codec. The registers are at `$6000-$7FFF`, where one game's RAM would be, and on most boards a write
reaches them only while the MMC3 enables that RAM. They choose which lines of the MMC3's bank numbers still
count and what stands in place of the others; for games of another board, they also choose which of the CPU's
A13 and A14 the MMC3 sees.

| Mapper | The outer register |
|---|---|
| [267](https://www.nesdev.org/wiki/NES_2.0_Mapper_267), [287](https://www.nesdev.org/wiki/NES_2.0_Mapper_287), [291](https://www.nesdev.org/wiki/NES_2.0_Mapper_291), [315](https://www.nesdev.org/wiki/NES_2.0_Mapper_315), [334](https://www.nesdev.org/wiki/NES_2.0_Mapper_334), [345](https://www.nesdev.org/wiki/NES_2.0_Mapper_345), [348](https://www.nesdev.org/wiki/NES_2.0_Mapper_348), [361](https://www.nesdev.org/wiki/NES_2.0_Mapper_361), [364](https://www.nesdev.org/wiki/NES_2.0_Mapper_364), [457](https://www.nesdev.org/wiki/NES_2.0_Mapper_457) | One, in the byte |
| [392](https://www.nesdev.org/wiki/NES_2.0_Mapper_392) | One, in the byte, which takes one game and then nothing; until then, a menu in a ROM of 32 KiB with 8 KiB of CHR RAM |
| [321](https://www.nesdev.org/wiki/NES_2.0_Mapper_321), [322](https://www.nesdev.org/wiki/NES_2.0_Mapper_322), [327](https://www.nesdev.org/wiki/NES_2.0_Mapper_327), [339](https://www.nesdev.org/wiki/NES_2.0_Mapper_339), [344](https://www.nesdev.org/wiki/NES_2.0_Mapper_344), [366](https://www.nesdev.org/wiki/NES_2.0_Mapper_366), [393](https://www.nesdev.org/wiki/NES_2.0_Mapper_393), [430](https://www.nesdev.org/wiki/NES_2.0_Mapper_430), [443](https://www.nesdev.org/wiki/NES_2.0_Mapper_443), [444](https://www.nesdev.org/wiki/NES_2.0_Mapper_444), [458](https://www.nesdev.org/wiki/NES_2.0_Mapper_458), [460](https://www.nesdev.org/wiki/NES_2.0_Mapper_460) | One, in the address lines. 327, 339 and 366 can lock it |
| [376](https://www.nesdev.org/wiki/NES_2.0_Mapper_376), [391](https://www.nesdev.org/wiki/NES_2.0_Mapper_391), [395](https://www.nesdev.org/wiki/NES_2.0_Mapper_395), [412](https://www.nesdev.org/wiki/NES_2.0_Mapper_412), [432](https://www.nesdev.org/wiki/NES_2.0_Mapper_432), [441](https://www.nesdev.org/wiki/NES_2.0_Mapper_441) | 391 a byte and an address line, 441 a byte, 376, 395 and 432 two bytes, 412 four. All but 376 can lock them; of 432, only submappers 2 and 3 |
| [372](https://www.nesdev.org/wiki/NES_2.0_Mapper_372), [373](https://www.nesdev.org/wiki/NES_2.0_Mapper_373), [401](https://www.nesdev.org/wiki/NES_2.0_Mapper_401) | Four in turn at `$6000`, as on 45, until one of them locks them; `$6001` clears them |
| [134](https://www.nesdev.org/wiki/INES_Mapper_134) | Four, for games of MMC3 and of CNROM; the lock leaves CNROM's two bits free |
| [126](https://www.nesdev.org/wiki/INES_Mapper_126), [422](https://www.nesdev.org/wiki/NES_2.0_Mapper_422), [534](https://www.nesdev.org/wiki/NES_2.0_Mapper_534) | Four: outer bank, size, CHR bank with a lock for each line, and the mode: UNROM, AxROM and NROM games, and 16 or 32 KiB pages |

- The page of 356 is not covered: its board changes to four screens as it runs.
- `UNPINNED`: the registers at power-on (15 in the third of 372, 373 and 401, else 0); that 134 and 267 need no
  RAM enable; for 422, that CHR A17 is still the MMC3's in the 8 KiB CHR mode, that bit 5 inverts the chip for
  the CHR line too, and that a lock stays until a reset; that the MMC3 banks 327's CHR RAM; that the pads of
  134 and 432 drive all eight data lines; that 432's NROM-256 bit holds A14 low by itself; the bits of 287
  named II, on which its page contradicts itself; that 393's latch hears all of `$8000-$FFFF`.
- The solder pads that some menus read are all 0.
- `tests/test_board_mmc3multi.py` checks the module against the wiki's tables; no test from hardware covers
  these boards.

## Multicarts around an MMC3 with registers elsewhere (`crates/cart/src/board/mmc3port.rt`, `mmc3port_write.rt`)

One state (`Mmc3Port`: an `Mmc3`, eight bytes of registers, and which 1 KiB of the pattern tables the PPU's
address last lay in), one specification (`specs/Mmc3port.antt`) and one codec. `$6000-$7FFF` stays free for the
MMC3's RAM.

| Mapper | Where the outer registers are |
|---|---|
| [455](https://www.nesdev.org/wiki/NES_2.0_Mapper_455), [456](https://www.nesdev.org/wiki/NES_2.0_Mapper_456) | `$4100`. 455 takes the address lines as well as the byte |
| [260](https://www.nesdev.org/wiki/NES_2.0_Mapper_260), [370](https://www.nesdev.org/wiki/NES_2.0_Mapper_370), [411](https://www.nesdev.org/wiki/NES_2.0_Mapper_411), [445](https://www.nesdev.org/wiki/NES_2.0_Mapper_445) | `$5000-$5FFF`: three registers with a lock on 260, one of address lines on 370, two on 411, four with a lock on 445 |
| [333](https://www.nesdev.org/wiki/NES_2.0_Mapper_333), [353](https://www.nesdev.org/wiki/NES_2.0_Mapper_353), [383](https://www.nesdev.org/wiki/NES_2.0_Mapper_383), [467](https://www.nesdev.org/wiki/NES_2.0_Mapper_467), [516](https://www.nesdev.org/wiki/NES_2.0_Mapper_516), [545](https://www.nesdev.org/wiki/NES_2.0_Mapper_545) | Among the MMC3's own, told apart by one more address line or by several. The MMC3 of 333, 467 and 516 doesn't see those writes |
| [313](https://www.nesdev.org/wiki/NES_2.0_Mapper_313) | Nowhere: each reset shows the next game, whose size depends on the submapper |

- 353 wires each of its four outer banks in its own way. The first has CIRAM A10 on the MMC3's CHR A17, as TLSROM
  does; so has one bank of 370. The third has PRG A17 there, so the CPU's bank follows the PPU's address, and
  8 KiB of CHR RAM where that line is high. The fourth takes CPU A14 for PRG A17 while it is low.
- 383's PAL keeps one line: PRG A16 is the MMC3's while the CPU reads `$8000-$BFFF`, and stays for `$C000-$FFFF`.
- `UNPINNED`: 0 in the registers at power-on where a page doesn't say; that resets leave all but 313, 353 and 456
  alone; the MMC3B's interrupt counter for them all; which address lines 353, 370, 411, 455 and 467 compare; that
  467's MMC3 misses the outer writes and that 353's and 545's doesn't; where submapper 4 of 313 keeps its last
  three games; that 383's read already sees the line that it brings in; that 260's latch hears every write to
  `$8000-$FFFF`.
- The switches and pads that 260 and 370 read are all 0.
- `tests/test_board_mmc3port.py` checks the module against the wiki's tables; no test from hardware covers these
  boards.

## Clones of the MMC3 (`crates/cart/src/board/mmc3clone.rt`, `mmc3clone_write.rt`)

One state (`Mmc3Clone`: an `Mmc3`, 16 bytes that each board uses in its own way, and which 1 KiB of the pattern
tables the PPU's address last lay in), one specification (`specs/Mmc3clone.antt`) and one codec.

| Mapper | What differs from an MMC3 |
|---|---|
| [12](https://www.nesdev.org/wiki/INES_Mapper_012) | A register at `$4132` holds CHR A18 for either pattern table. The interrupt counter is the MMC3A's |
| [121](https://www.nesdev.org/wiki/INES_Mapper_121) | A guard at `$8001` and `$8003` puts PRG banks in place of the MMC3's, and an array at `$5000-$5FFF` answers reads. More than 256 KiB of PRG ROM means the board with an outer bank; the other wires CHR A18 to PPU A12 |
| [165](https://www.nesdev.org/wiki/INES_Mapper_165) | 4 KiB CHR banks, two for each pattern table, chosen by latches as on the MMC2; bank 0 is 4 KiB of RAM |
| [195](https://www.nesdev.org/wiki/INES_Mapper_195), [536](https://www.nesdev.org/wiki/NES_2.0_Mapper_536), [537](https://www.nesdev.org/wiki/NES_2.0_Mapper_537) | 8 KiB of CHR RAM covers two or four of the CHR ROM's pages: the last page from `$80` on that the PPU wrote to says which. Some boards have 4 KiB more of PRG RAM at `$5000` |
| [198](https://www.nesdev.org/wiki/INES_Mapper_198), [199](https://www.nesdev.org/wiki/INES_Mapper_199), [223](https://www.nesdev.org/wiki/INES_Mapper_223) | Seven bits of PRG bank, 12 KiB of RAM at `$5000-$7FFF`, and 8 KiB of CHR RAM that nothing banks. The last 128 KiB of 198's ROM are a chip of their own |
| [208](https://www.nesdev.org/wiki/INES_Mapper_208) | 32 KiB PRG banks and the mirroring in a register at `$4800`, and a guard at `$5000-$5FFF` that changes the bytes written to it. Submapper 1 has neither, and takes its PRG bank from the MMC3's register 6 |
| [215](https://www.nesdev.org/wiki/INES_Mapper_215) | Outer banks and NROM games by `$5000` and `$5001`; `$5007` changes the order of the MMC3's addresses and bank numbers |
| [219](https://www.nesdev.org/wiki/INES_Mapper_219) | A second set of bank registers behind `$8000` and `$8001`, which `$8002` turns on, and an outer bank at `$5002` and `$5003` |
| [249](https://www.nesdev.org/wiki/INES_Mapper_249), 4 submapper 5 | The T9552: `$5000` picks one of four orders for PRG A14 to A17 and of eight for CHR A12 to A17. An image for 249 is ordered as with 0 there, one for submapper 5 as with 2, which every known game writes |
| [263](https://www.nesdev.org/wiki/NES_2.0_Mapper_263), [325](https://www.nesdev.org/wiki/NES_2.0_Mapper_325) | Crossed lines: 263's address and data, 325's address and bank outputs |
| [369](https://www.nesdev.org/wiki/NES_2.0_Mapper_369) | A multicart whose games are for an NROM, the MMC3, and mapper 40, whose bank and counter are here too |
| [399](https://www.nesdev.org/wiki/NES_2.0_Mapper_399) | BATMAP-000: two 8 KiB PRG and two 4 KiB CHR banks of its own behind `$8000` and `$8001`; the mirroring and the interrupt are the MMC3's |
| [513](https://www.nesdev.org/wiki/NES_2.0_Mapper_513) | The MMC3's CHR A16 and A17 are PRG A19 and A20, so the CPU's bank follows the PPU's address |

- The page of 208 gives a table of 256 bytes for its guard. The code has the few gates that make the same table,
  and the test compares all of it.
- An iNES header cannot declare 165's and 195's CHR RAM or the RAM at `$5000` of 198 and 199, so the mapper
  number does. For 195 only a NES 2.0 header can say that the RAM at `$5000` is there.
- Submapper 1 of 12 is another device, a RAM cartridge for disks, and is not covered.
- An iNES header has no submapper, so an image for the T9552 in the chips' own order has to have a NES 2.0
  header. Without one it is a plain MMC3, which shows the games right, but not what they show before they write to
  `$5000`.
- `UNPINNED`: 0 in the registers at power-on where a page doesn't say, and 3 in 219's outer bank, which its page
  asks for; that resets leave all but 215's outer bank alone; the MMC3B's interrupt counter for all but 12; that
  the bit which 12's game reads for its language is 1; that 121 has the one array of its page and not the second
  that an emulator has; the addresses that turn 165's latches, from the MMC2 but for their low bits; that 198
  doesn't bank its CHR RAM; which address lines 219's outer bank compares, and that its MMC3 misses the writes
  meant for the second set; that 325's two lines to A0 are joined by an OR; that bank 3 of 513, which would turn
  on two chips at once, shows the third; that 536 and 537 are 195, whose text their pages have; for 369, that a
  value of the outer register that its page doesn't list is an NROM game, that the second of these starts at 32 KiB,
  that both MMC3 games have 128 KiB of CHR ROM, and that the outer register needs A13 low.
- `tests/test_board_mmc3clone.py`, and `tests/test_t9552.py` for the T9552, check the module against the wiki's
  tables; no test from hardware covers these boards.

## J.Y. Company's ASIC (`crates/cart/src/board/jy.rt`, `jy_units.rt`, `jy_mmc3.rt`)

One state (`Jy`: the registers at `$8000-$8003`, `$9000-$9007`, `$A000-$A007`, `$B000-$B007` and `$D000-$D003`, two CHR
latches, the interrupt counter `JyIrq` and the multiplier `JyCalc`), one specification (`specs/Jy.antt`) and one codec.
The chip has PRG banks of 8, 16 or 32 KiB, CHR banks of 1, 2, 4 or 8 KiB, latches as on the MMC4, nametables from CHR
ROM or from either page of the console's RAM, and an interrupt counter that counts CPU cycles, rises of PPU A12, reads
of the PPU or writes of the CPU, up or down. The boards differ in the outer banks that `$D003` selects:

| Mapper | PRG outer bank | CHR outer bank | |
|---|---|---|---|
| [35](https://www.nesdev.org/wiki/J.Y._Company_ASIC), [209](https://www.nesdev.org/wiki/J.Y._Company_ASIC), [211](https://www.nesdev.org/wiki/J.Y._Company_ASIC) | 512 KiB | 256 or 512 KiB | One board. The wiki has no board that behaves as 211 was once thought to |
| [90](https://www.nesdev.org/wiki/J.Y._Company_ASIC), [160](https://www.nesdev.org/wiki/INES_Mapper_160) | 512 KiB | 256 or 512 KiB | A jumper turns off the chip's own nametable registers |
| [281](https://www.nesdev.org/wiki/NES_2.0_Mapper_281) | 256 KiB | 256 KiB | One number for both |
| [282](https://www.nesdev.org/wiki/NES_2.0_Mapper_282), [358](https://www.nesdev.org/wiki/NES_2.0_Mapper_358), [363](https://www.nesdev.org/wiki/NES_2.0_Mapper_363), [386](https://www.nesdev.org/wiki/NES_2.0_Mapper_386) | 256 KiB | 256 or 512 KiB | The bits in three orders. The page of 363 is a copy of that of 358 |
| [388](https://www.nesdev.org/wiki/NES_2.0_Mapper_388) | 256 KiB | 256 or 512 KiB | A fourth order, and the jumper of 90 |
| [387](https://www.nesdev.org/wiki/NES_2.0_Mapper_387) | 128 KiB | 256 or 512 KiB | The order of 386 |
| [295](https://www.nesdev.org/wiki/NES_2.0_Mapper_295), [397](https://www.nesdev.org/wiki/NES_2.0_Mapper_397) | 128 KiB, 256 KiB | 128 KiB | One number for both; 397 leaves PRG A17 to the bank registers |

- The boards whose pages mask `$D003` with `$F003` don't wire the CPU's A11 to the chip, so that their registers answer
  at twice the addresses and the multiplier not at all.
- The cartridge sees the CPU's writes from `$4000` on. A counter set to count writes therefore misses those to the
  console's RAM and to the PPU. No known game counts writes.
- `UNPINNED`: 0 in every register at power-on, and that a reset changes none; the solder pads at `$5000`, `$5400` and
  `$5C00`, which choose a menu's title, read as 0; what the multiplier shows before its eight cycles are over; that a
  write counts before it takes effect; that PRG mode 3 also turns round the bank at `$6000`; that the outer CHR bank
  holds for ROM nametables; that 282's CHR A19 is low while the board ignores its bit. The mode that `$C007` configures
  is unknown and does nothing here.
- [394](https://www.nesdev.org/wiki/NES_2.0_Mapper_394), Realtec's HSK007 (`jy_mmc3.rt`), is this chip for some games
  and an MMC3 for the others. `$5009` chooses between them, or a BNROM, and has PRG and CHR A18 and A19 (submapper 1
  gives CHR A18 a bit of its own); `$500B` has the MMC3's A17 lines and the BNROM's bank. `$D003` has no outer bank here.
  `UNPINNED`: the addresses of the two registers beyond "A3 must be set" (here `$5009` and `$500B` under the mask
  `$F80B`); that each chip keeps its registers, and counts, while the other is in place, where FCEUmm starts it again;
  that only the chip in place holds the interrupt line; that the BNROM has the MMC3's CHR and nametables; that A11 is
  wired to J.Y.'s chip; that a reset is as power-on. In 96 random runs FCEUmm showed the same banks and nametables,
  but for its nametables that stay closed to writes after they have shown CHR ROM. On two lines it differs from the page,
  which ratnes follows and the runs left alone: with J.Y.'s chip, `$500B` also drives A17 there, and submapper 0 takes
  CHR A18 from bit 2.
- `tests/test_board_jy.py` and `tests/test_board_jy_mmc3.py` check the module against the wiki's tables; no test from
  hardware covers these boards.

## Around a VRC2 or VRC4 (`crates/cart/src/board/vrcclone.rt`, `vrcclone_write.rt`)

One state (`VrcClone`: the `Vrc24` of [`vrc24.rt`](../crates/cart/src/board/vrc24.rt), 16 bytes of registers, which
1 KiB the PPU's address last lay in, and a counter), one specification (`specs/Vrcclone.antt`) and one codec.

| Mapper | What it adds to its chip |
|---|---|
| [183](https://www.nesdev.org/wiki/INES_Mapper_183) | VRC4, and a PRG ROM bank at `$6000` that the address of a write there picks |
| [222](https://www.nesdev.org/wiki/INES_Mapper_222) | VRC2, and an interrupt from two four-bit counters behind a prescaler of 128 cycles: the upper one steps as the lower becomes 15 |
| [252](https://www.nesdev.org/wiki/INES_Mapper_252), [253](https://www.nesdev.org/wiki/INES_Mapper_253) | VRC4; CHR pages 6 and 7, or 4 and 5, are RAM |
| [266](https://www.nesdev.org/wiki/NES_2.0_Mapper_266) | VRC4 with the CPU's A13 and A14 crossed, inside 32 KiB of PRG; a four-bit converter |
| [272](https://www.nesdev.org/wiki/NES_2.0_Mapper_272) | VRC2, and a PAL that can hold the nametables on one page and counts falls of the PPU's A13: an interrupt at the 86th, two lines of the picture |
| [273](https://www.nesdev.org/wiki/NES_2.0_Mapper_273) | VRC2, and an interrupt from two counters of the 7400 series: 8 bits, stepped every 256 cycles |
| [298](https://www.nesdev.org/wiki/NES_2.0_Mapper_298) | VRC4 whose `$F003` drops the interrupt but doesn't touch the counter's switch |
| [308](https://www.nesdev.org/wiki/NES_2.0_Mapper_308) | VRC2 with an interrupt counter of 12 and 4 bits |
| [362](https://www.nesdev.org/wiki/NES_2.0_Mapper_362) | VRC4; the two highest bits of the CHR register that the PPU's address picks are PRG A17 and A18. `$F003` as on 298 |
| [384](https://www.nesdev.org/wiki/NES_2.0_Mapper_384), [450](https://www.nesdev.org/wiki/NES_2.0_Mapper_450) | VRC4 or VRC2 with an outer bank of 128 KiB; 384's can be locked |
| [398](https://www.nesdev.org/wiki/NES_2.0_Mapper_398) | VRC4; the address of a write picks a second CHR chip and 32 KiB of PRG, whose A15 follows the PPU's address |
| [447](https://www.nesdev.org/wiki/NES_2.0_Mapper_447) | VRC4 with an outer bank, and games of 16 or 32 KiB |
| [448](https://www.nesdev.org/wiki/NES_2.0_Mapper_448) | VRC4 for interrupts and nametables; UNROM, UOROM or AOROM banks |
| [520](https://www.nesdev.org/wiki/NES_2.0_Mapper_520) | VRC4 with CHR RAM; bit 3 of the CHR register that the PPU's address picks is PRG A18 |
| [524](https://www.nesdev.org/wiki/NES_2.0_Mapper_524) ([900218](https://www.nesdev.org/wiki/UNIF/900218)) | VRC2, and a counter that holds the interrupt line low for 1,024 cycles out of 2,048 |
| [525](https://www.nesdev.org/wiki/NES_2.0_Mapper_525) | No VRC, but discrete logic at a VRC2's addresses |
| [527](https://www.nesdev.org/wiki/NES_2.0_Mapper_527) | VRC2 whose CHR A17 picks the nametable, as on 207 |
| [528](https://www.nesdev.org/wiki/NES_2.0_Mapper_528) | An FME-7's banks without its index register, and a VRC4's interrupt counter |
| [529](https://www.nesdev.org/wiki/NES_2.0_Mapper_529) | VRC4; its second PRG register picks 16 KiB at `$8000`. A 93C56 to save in, if the header has 256 bytes of saved RAM |
| [530](https://www.nesdev.org/wiki/NES_2.0_Mapper_530) | VRC4 with two pairs of ROM lines crossed: PRG A14 with A16, CHR A15 with A16 |
| [542](https://www.nesdev.org/wiki/NES_2.0_Mapper_542) | VRC4; the console's second KiB of RAM can take the place of the tiles at `$0C00` |
| [544](https://www.nesdev.org/wiki/NES_2.0_Mapper_544) | VRC4 with a third PRG bank, a page for each nametable, and 2 KiB of CHR RAM that writes to CHR ROM place |

- 447 and 448 take their outer bank from the VRC4's RAM enable output, so the bank only changes while the VRC4 has its
  RAM on.
- 222's page has no more than its games. Its registers are read off
  [the schematic of a board](https://forums.nesdev.org/viewtopic.php?p=248713#p248713), CTC-31. *Super Bros. 8* has the
  same number and [another board](https://forums.nesdev.org/viewtopic.php?t=12654), which `ratnes` doesn't have.
  `UNPINNED`: that the change from counting to loading gives the counters no edge.
- The pages of 272 and 273 only link to a forum. The registers here are those that people there measured on the boards:
  [272's PAL](https://forums.nesdev.org/viewtopic.php?p=205789#p205789),
  [273's counters](https://forums.nesdev.org/viewtopic.php?p=205658#p205658). `UNPINNED`: that 272's PAL and 273's and
  524's counters start cleared and halted.
- 266's converter makes no sound here.
- `UNPINNED`: 0 in the registers whose pages don't say what they start with, and that a reset changes none; that 252's,
  253's and 544's RAM needs no switch; that the RAM of the VRC4's clones ends at `$6FFF`, as the chip's decoder has it; the last 16 KiB of PRG at `$C000` on 525; that 448's AOROM register takes every
  write to ROM; that 528's second game follows the first in the image; that 542's two addresses reach the VRC4 as well.
  544's page says that its interrupt "seems to occur one M2 cycle later than on an original VRC4": here it doesn't.
- 529's serial EEPROM is that of `microwire.rt` (see 164 below), with 128 words of 16 bits. `UNPINNED`: the seven lines beside its output at `$5000`, here open bus; and that all eight of
  362's CHR registers are missing where A2 is high, which its page says of the first.
- `tests/test_board_vrcclone.py` checks the module against the wiki's tables; no test from hardware covers these boards.

## The 8025 and the AA6023 (`crates/cart/src/board/mmc3ext.rt`, `mmc3ext_write.rt`)

Two chips that are an MMC3 and more. One state (`Mmc3Ext`: an `Mmc3`, 16 bytes of outer registers, the bank registers
with all their bits, and which 1 KiB of the pattern tables the PPU's address last lay in), one specification
(`specs/Mmc3ext.antt`) and one codec.

| Mapper | Chip and boards |
|---|---|
| [176](https://www.nesdev.org/wiki/INES_Mapper_176), [179](https://www.nesdev.org/wiki/INES_Mapper_179) | 8025. Outer banks at `$5010-$5013`, modes for NROM, UNROM and CNROM games, and on submappers 1 and 2 an extended mode with four more bank registers. Submapper 2 (FS005) has 32 KiB of PRG RAM; 3, 4 and 5 differ in where the highest PRG lines come from |
| [268](https://www.nesdev.org/wiki/NES_2.0_Mapper_268), and [224](https://www.nesdev.org/wiki/INES_Mapper_224) for its submapper 1 | AA6023, sold as SMD132 and SMD133. Six outer registers at `$6000`, `$7000` or `$5000`, with a lock; PRG ROM of up to 64 MiB. All twelve submappers |
| [523](https://www.nesdev.org/wiki/NES_2.0_Mapper_523) | FS005 with 2 KiB CHR banks and nametables that the board wires |

- The page of 268 links to the data sheets of the AA6023A and the AA6023B. They settle what the page leaves open: that
  bits 6 to 4 of the third register turn CHR lines off, that the interrupt line rests in the mode for small games, and
  that CPU A14 holds PRG A18 and A19 high in the mode for large UNROM games.
- They contradict it in one place: with bit 0 of the fifth register clear, the sheets have 4 KiB of CHR RAM beside the
  ROM where the page has none. ratnes follows the page.
- `UNPINNED`: that; the Sharp interrupt counter of the 8025; its solder pad, in the setting that its page says is good
  for any image; that its latch for UNROM and CNROM games takes every write to ROM; its PRG modes 6 and 7; all eight
  PRG bits in submapper 2's extended mode; the values that the AA6023's bank registers start with; where the 4 KiB of
  RAM at `$5000` lie that it can turn on; that a reset leaves the 8025 and both MMC3s alone.
- The AA6023's modes for more hardware on the board (`$xxx5`, bits 3 to 0) are not covered: no known cartridge has it.
- `tests/test_board_mmc3ext.py` checks the module against the wiki's tables and the data sheets; no test from hardware
  covers these boards.

## Boards with a counter of their own (`crates/cart/src/board/counted.rt`, `counted_write.rt`)

Unlicensed chips and discrete logic with an interrupt counter that is no copy of a known one. One state (`Counted`: 16
bytes of registers, the CHR banks, a 16-bit counter, a prescaler, and an `Mmc3` for how long the PPU's A12 was low), one
specification (`specs/Counted.antt`) and one codec.

| Mapper | Board | Counter |
|---|---|---|
| [83](https://www.nesdev.org/wiki/INES_Mapper_083), [264](https://www.nesdev.org/wiki/NES_2.0_Mapper_264) | Cony's chip, on five boards that the submappers of 83 tell apart | 16 bits, up or down to 0, of CPU cycles or rises of the PPU's A12 |
| [91](https://www.nesdev.org/wiki/INES_Mapper_091) | JY830623C; submapper 1 is EJ-006-1 | 64 rises of A12; submapper 1: 16 bits, five down for every four CPU cycles |
| [104](https://www.nesdev.org/wiki/INES_Mapper_104) | *Pegasus 5-in-1*: 256 KiB for each game, by a register that locks | A capacitor that holds the registers clear after power-on: here for 131,072 CPU cycles |
| [117](https://www.nesdev.org/wiki/INES_Mapper_117) | Future Media | 8 bits of scanlines, down to 0 |
| [168](https://www.nesdev.org/wiki/INES_Mapper_168) | RacerMate Challenge 2, with 64 KiB of CHR RAM of which half has a battery and starts protected | 12 bits of CPU cycles; bit 10 is the line |
| [328](https://www.nesdev.org/wiki/NES_2.0_Mapper_328) | RT-01, a test cartridge of 16 KiB whose EPROM has weak bits at two places | None; a count of cycles stands for the noise |
| [359](https://www.nesdev.org/wiki/NES_2.0_Mapper_359), [540](https://www.nesdev.org/wiki/NES_2.0_Mapper_540) | SB-5013, and one with 2 KiB CHR banks | 16 bits of CPU cycles down to 0, or an MMC3's |
| [471](https://www.nesdev.org/wiki/NES_2.0_Mapper_471) | Impact Soft IM1 | None: each fall of A12 is an interrupt |
| [526](https://www.nesdev.org/wiki/NES_2.0_Mapper_526) | BJ-56 | 13 bits of CPU cycles; bit 12 is the line |

- The bicycle that 168's program is for is not modelled.
- 104's program writes to its bank register in cycle 101,077 and needs that write to come to nothing, which it does
  because the capacitor is still charging. How long it charges is not measured and differs from board to board; `UNPINNED`.
- **328 is the one board here whose reads real hardware doesn't repeat.** Its program adds up 128 bytes until the sum
  changes, so that some bits must differ between one read and the next; the page gives the bits (0, 2 and 3) and no
  values. ratnes takes them from the count of CPU cycles and the address, so that a replay stays exact. No model can be
  right about the values themselves.
- `UNPINNED`: 0 in the registers whose pages don't say what they start with, and that a reset changes none; that Cony's
  solder pads read 0; that any bit of `$8318` has its chip count A12, and that a write to `$8201` with the mode's bit
  clear stops the counter; which address lines its four bytes of RAM see; where 91's counters go once they have fired,
  and that all of `$8000-$9FFF` is its outer register; that 117 filters A12 as an MMC3 does, and which address lines it
  decodes; that 359's inner and outer banks are ORed, and that turning its interrupt off also acknowledges it; which of
  526's two registers does what (both do both), and that its last bank starts at `$E000`; RAM at `$6000` on 117, 471 and
  526, if the header has it.
- `tests/test_board_counted.py` checks the module against the wiki's tables; no test from hardware covers these boards.

## Boards that switch their CHR RAM by the nametable address (`crates/cart/src/board/autochr.rt`, `autochr_write.rt`)

Chinese boards for long role-playing games and learning computers. They remember a bit of the address of the PPU's last
nametable fetch (`ppu_addr`; attribute fetches don't count), and with it they show other tiles in the lower half of the
screen. One state (`AutoChr`: 16 bytes of registers, that bit, and the PPU's A13), one specification
(`specs/Autochr.antt`) and one codec.

| Mapper | Board | CHR RAM |
|---|---|---|
| [162](https://www.nesdev.org/wiki/INES_Mapper_162), [163](https://www.nesdev.org/wiki/INES_Mapper_163) | FS304; FC-001, with a feedback bit at `$5500` | Two halves of 4 KiB by A9, while bit 7 of `$5000` is set |
| [164](https://www.nesdev.org/wiki/INES_Mapper_164) | cy2000-3, with a 93C66 to save in | The same, and one bit for each dot: A0 picks half of a tile |
| [558](https://www.nesdev.org/wiki/NES_2.0_Mapper_558) | YC-03-09, with a 93C66 or saved RAM | Unbanked |
| [257](https://www.nesdev.org/wiki/NES_2.0_Mapper_257) | Dongda's PEC-586 in China, whose program is spread over the last KiB of every 8 KiB of ROM | As 164 |
| [371](https://www.nesdev.org/wiki/NES_2.0_Mapper_371) | The same computer in Spain: a ROM of 64 KiB and one of 512 KiB | As 164 |
| [497](https://www.nesdev.org/wiki/NES_2.0_Mapper_497) | Subor's LOGO cartridge | 32 KiB; the upper 4 KiB by A8 and A9 |
| [514](https://www.nesdev.org/wiki/NES_2.0_Mapper_514), [518](https://www.nesdev.org/wiki/NES_2.0_Mapper_518) | Subor Karaoke, and Subor's learning cartridges | The lower 4 KiB, for reads only, by the console's own nametable |

The 93C66 is a serial EEPROM of 512 bytes (`microwire.rt`, `specs/Microwire.antt`), after the
[CAT93C66 data sheet](https://www.onsemi.com/pdf/datasheet/cat93c66-d.pdf). Its contents and state are in `Cart::vram`.
What the header calls saved RAM is this chip, always on 164 and at 512 bytes on 558, so it is not mapped at `$6000`.

- Mapper 163 submapper 1 adds [speech](#nanjing-and-taikee-speech) and uses its ACK in place of the feedback bit.
- Not modelled: 518's speech chip (its port reads as ready and at the end of a message),
  518's disk drive and its 128 KiB of further RAM; the tape recorder of 257 and 371, whose input stays low; and 371's
  guard, which resets the console when a program reads `$D100-$D1FF` of the ROM's first half.
- The page of 257 has no registers for its submapper 1, the Russian computer, so `ratnes` refuses it.
- `UNPINNED`: that Subor's boards keep their registers in a reset; what 163's two highest PRG lines do where a board of up
  to 1 MiB ties them together; 0 in the port bits that the pages don't show; that 558's input is 1 without an EEPROM;
  that 518 looks at A8 to A11 for its registers; that a reset gives 257 and 371 what they have at power-on; that 371's
  smaller ROM comes first in the image, and that nothing answers for the numbers that its page doesn't list.
  Of the EEPROM: that a write takes no time (the data sheet has up to
  5 ms, with the output low), that the output is 1 while the chip doesn't drive it, that it starts with zeros, and that a
  write with too few bits does nothing.
- `tests/test_board_autochr.py` checks the module against the wiki's tables and the data sheet; no test from hardware
  covers these boards.

## Multicarts around an MMC1 (`crates/cart/src/board/mmc1multi.rt`, `mmc1multi_write.rt`)

An `Mmc1` behind an outer bank register, one specification (`specs/Mmc1multi.antt`) and one codec. Two submappers of
mapper 1 are here too, whose boards wire the chip differently.

| Mapper | Board | Outer register |
|---|---|---|
| 1 submapper 5 | [SEROM, SHROM, SH1ROM](https://www.nesdev.org/wiki/NES_2.0_submappers) | None: 32 KiB of PRG that the MMC1 doesn't bank |
| 1 submapper 7 | [Kaiser KS-7058](https://www.nesdev.org/wiki/INES_Mapper_171) | None: the nametables are wired as the header says |
| [297](https://www.nesdev.org/wiki/NES_2.0_Mapper_297) | TXC 01-22110-000: one game for an MMC1, and one for a latch like mapper 70's | `$4120`, mask `$E100` |
| [323](https://www.nesdev.org/wiki/NES_2.0_Mapper_323) | FARID_SLROM_8-IN-1 | Data at `$6000-$7FFF`, if the MMC1 enables RAM, until locked |
| [374](https://www.nesdev.org/wiki/NES_2.0_Mapper_374) | Four games, the next one with each reset | The resets |
| [404](https://www.nesdev.org/wiki/NES_2.0_Mapper_404) | JY012005; inner PRG banks of 128 or 256 KiB | Data at `$6000-$7FFF`, until locked |
| [461](https://www.nesdev.org/wiki/NES_2.0_Mapper_461) | CM-9309: two games for an MMC1A, four of NROM-128 with a CHR chip of their own | Address bits 0 to 3 at `$6000-$7FFF` |
| [543](https://www.nesdev.org/wiki/NES_2.0_Mapper_543) | CH-501; two chips of 32 KiB of saved RAM, one wired as on SOROM and one as on SNROM | Four bits, one by one at `$5000-$5FFF` |
| [550](https://www.nesdev.org/wiki/NES_2.0_Mapper_550) | JY820845C: one block of games for an MMC1, three for a latch like MHROM's | Address bits 0 to 3 at `$7000-$7FFF`, until locked |

- `UNPINNED`: that 297's latch and MMC1 each see only the writes of their own game, and that no latch has bus conflicts;
  that 404's and 550's registers don't depend on the MMC1's bit that enables RAM; that the MMC1 also banks 461's second
  CHR chip; that only 323 and 374 notice a reset.
- `tests/test_board_mmc1multi.py` checks the module against the wiki's tables; no test from hardware covers these boards.

## Boards of one game or one multicart (`crates/cart/src/board/lone.rt`, `lone_write.rt`)

One state (`Lone`: 16 bytes of registers and the PPU's A12), one specification (`specs/Lone.antt`) and one codec.

| Mapper | Board | What is its own |
|---|---|---|
| [51](https://www.nesdev.org/wiki/INES_Mapper_051) | F-13-G; submapper 1: 820718C | *11-in-1 Ball Games*: 32 KiB, or UNROM in 128 KiB, and ROM at `$6000` in both |
| [55](https://www.nesdev.org/wiki/INES_Mapper_055) | BTL-MARIO1-MALEE2 | 2 KiB of ROM at `$6000-$6FFF` and 2 KiB of RAM at `$7000-$7FFF`, each twice; no register |
| [99](https://www.nesdev.org/wiki/INES_Mapper_099) | The [Vs. System](https://www.nesdev.org/wiki/Vs._System) without a daughterboard | Bit 2 of `$4016` picks 8 KiB of CHR, and the half of a 16 KiB ROM at `$8000-$9FFF`; 2 KiB of RAM at `$6000`, four times; four nametables, whatever the header says |
| [216](https://www.nesdev.org/wiki/INES_Mapper_216) | — | *Magic Jewelry II*, *Bonza*: address lines A0 to A3 are the banks, and `$5000` has two card readers |
| [233](https://www.nesdev.org/wiki/INES_Mapper_233) | 42-in-1 | A latch, one of whose layouts has the first nametable three times and the second once |
| [244](https://www.nesdev.org/wiki/INES_Mapper_244) | — | *Decathlon*: one byte is either the PRG or the CHR bank, with its lines in one of several orders |
| [433](https://www.nesdev.org/wiki/NES_2.0_Mapper_433) | NC-20MB | 233, but bit 6 alone picks between the two usual mirrorings |
| [283](https://www.nesdev.org/wiki/NES_2.0_Mapper_283) | GS-2004, GS-2013 | ROM at `$6000`: a chip of 8 KiB at the end of the image, or the last 8 KiB of the first 256 |
| [329](https://www.nesdev.org/wiki/NES_2.0_Mapper_329) | Keyboard Transformer | *Family BASIC* with a PC keyboard: no register for banks, and a shift register at `$5000` |
| [331](https://www.nesdev.org/wiki/NES_2.0_Mapper_331), [130](https://www.nesdev.org/wiki/INES_Mapper_130) | NS03 | Two registers of PRG and CHR banks; the PPU's A12 picks the one that gives the PRG bank |
| [352](https://www.nesdev.org/wiki/NES_2.0_Mapper_352) | — | Games of 32 KiB PRG and 8 KiB CHR, one after the other at each reset |
| [354](https://www.nesdev.org/wiki/NES_2.0_Mapper_354) | FAM250, 810139C; submapper 1: 810331C | Mapper 15's modes by address lines, and one with 8 KiB of ROM at `$6000` |
| [360](https://www.nesdev.org/wiki/NES_2.0_Mapper_360) | Bit Corp's 3150 | Five switches in place of a menu |
| [400](https://www.nesdev.org/wiki/NES_2.0_Mapper_400) | retroUSB's 8-BIT XMAS 2017 | Outer banks at `$7000` and `$7800`, 32 KiB of CHR RAM |
| [418](https://www.nesdev.org/wiki/NES_2.0_Mapper_418) | 821007C | *Highway Star*: 16 KiB beside the last 16, and the mirroring, in two latches |
| [452](https://www.nesdev.org/wiki/NES_2.0_Mapper_452) | DS-9-27 | 8 KiB of RAM in place of any 8 KiB of `$8000-$FFFF` |
| [474](https://www.nesdev.org/wiki/NES_2.0_Mapper_474) | NROM-383; submapper 1: NROM-368 | ROM from `$4020`, or from `$4800`, to `$FFFF`; no register |
| [515](https://www.nesdev.org/wiki/NES_2.0_Mapper_515) | *Family Noraebang* | UNROM's banks, a second cartridge plugged into this one, a music chip, and a converter for the microphone |
| [517](https://www.nesdev.org/wiki/NES_2.0_Mapper_517) | *Kkachi-wa Nolae Chingu* | UNROM's banks and a microphone |
| [551](https://www.nesdev.org/wiki/NES_2.0_Mapper_551) | Mapper 178 with CHR ROM | Registers at `$4800-$4803` |
| [553](https://www.nesdev.org/wiki/NES_2.0_Mapper_553) | Sachen 3013 | `$8000-$BFFF` reads as `$3A` |

- Not modelled: 360's switches, which are all off, so that only its first game runs; 400's lights and display;
  216's cards, whose readers are empty; 329's keyboard, on which no key is pressed, and its tape; 515's music chip; and
  what the microphones of 515 and 517 hear, which is silence.
- 216's page has no registers. Those here are from [the circuit diagram](https://forums.nesdev.org/viewtopic.php?p=288068#p288068) of *Bonza*'s board. `UNPINNED`:
  that *Magic Jewelry II*, whose image has the other mirroring in its header, has the same latch, and what a line of a
  reader without a card reads as.
- 244's page has no registers either. The game has two tables of what to write for each bank, in the four and the seven
  keys that it may use, and writes over the byte that it reads there: the lines' orders here are those that make its
  tables right. `UNPINNED`: the key that it doesn't use, and that the board hears all of `$8000-$FFFF`.
- 329 and 515 have circuit diagrams ([329](http://krzysiobal.com/carts/?action=view&id=488), [515](http://krzysiobal.com/carts/?action=view&id=105)). `UNPINNED`: that 515 follows
  the four address lines that its page gives, and not the two that the diagram has; that 517's register has six bits.
- 51's page has no registers. Those here are traced on two boards, [820718C](https://forums.nesdev.org/viewtopic.php?p=233412#p233412)
  and [F-13-G](https://forums.nesdev.org/viewtopic.php?p=248952#p248952). The page gives submapper 1 to a third, 850828C.
  `UNPINNED`: that it is like 820718C, whose number is of the same kind. The usual image is F-13-G's: both end with *Double
  Dribble*.
- 418's page has no registers either. Those here are from [the circuit diagram](https://forums.nesdev.org/viewtopic.php?p=256955#p256955) of one of its two boards.
  `UNPINNED`: which latch is at `$8001` and which at `$9001`, for the text beside the diagram says the opposite.
- 99's memories stand in sockets. From an empty one the CPU reads open bus, and the PPU the low byte of its address, which
  [was on the same lines](https://www.nesdev.org/wiki/Open_bus_behavior#PPU_open_bus). `UNPINNED`: that an image with less than
  32 KiB of PRG has the sockets at the end, where the vectors are, and that a reset leaves the pin as it was. The rest of the
  Vs. System is in [docs/vs-system.md](vs-system.md). `tests/test_board_vs.py` checks the board.
  In a [DualSystem](vs-system.md#dualsystem) the two boards share the 2 KiB RAM and each has
  its own PRG sockets. `tests/test_dualsystem.py` checks the pair.
- 474 is described [on the forum](https://forums.nesdev.org/viewtopic.php?p=288104#p288104).
- 233's page doubts its own description, which its author could not test: `ratnes` follows it, `UNPINNED`.
- `UNPINNED`: that registers start at 0 (354's page says so); that 360's switches pick a CHR bank of the same number;
  that the lines A1 to A8 pick 452's bank, for the page shows twelve of the sixteen bits, in that order.
- `tests/test_board_lone.py` checks the module against the wiki's tables; no test from hardware covers these boards.

## Several chips in one (`crates/cart/src/board/multichip.rt`, `multichip_write.rt`)

An MMC1, an MMC3 and a VRC2 or VRC4 on one board, of which one at a time has the ROM. The state (`MultiChip`) holds
the state of all three and 8 bytes of registers; the specification is `specs/Multichip.antt`, over those of the chips.

| Mapper | Board | Chips | What puts one in place |
|---|---|---|---|
| [14](https://www.nesdev.org/wiki/INES_Mapper_014) | SL-1632 | MMC3, VRC2 | `$A131`, with CHR A18 for each of three parts of the pattern tables |
| [116](https://www.nesdev.org/wiki/INES_Mapper_116) | SOMARI-P | MMC1, MMC3, VRC2 | `$4100` (mask `$E100`), with CHR A18; submapper 2 has a Huang-2, whose MMC1 has a line less for PRG |
| [351](https://www.nesdev.org/wiki/NES_2.0_Mapper_351) | Techline XB | MMC1, MMC3, VRC4 | `$5000`, with a CHR bank; `$5001` a PRG bank, `$5002` how large the game is and whether its tiles are RAM |
| [556](https://www.nesdev.org/wiki/NES_2.0_Mapper_556) | JY-215 | MMC3, VRC4 | The third of four registers in turn at `$5000`, which are those of mapper 45 but for that |

- A chip keeps its registers while another is in place. `UNPINNED`: that it counts nothing then, and that its interrupt
  doesn't reach the CPU.
- 116: the two cartridges of submappers 0 and 1 differ in whether the MMC1's serial register starts over when it is put
  in place. Submapper 3 is a multicart that shows its next game with each reset.
- 351: in CHR RAM mode the CHR ROM continues the PRG ROM. `UNPINNED`: how a small game's lines and the outer bank's meet.
- 14: the wiki quotes one emulator in which the nametables follow the VRC2 only, and says that others disagree. Here they
  follow the chip in place, `UNPINNED`.
- `tests/test_board_multichip.py` checks the module against the wiki's tables; no test from hardware covers these boards.

## An MMC3 with more memory for the PPU (`crates/cart/src/board/mmc3vram.rt`, `mmc3vram_555.rt`)

The state (`Mmc3Vram`) is an MMC3 and 8 bytes of registers; the specification is `specs/Mmc3vram.antt`. The nametables on
the cartridges of 356 and 512 are `Cart::vram`, 4 KiB whatever the header says.

| Mapper | Board | Beside the MMC3 |
|---|---|---|
| [269](https://www.nesdev.org/wiki/NES_2.0_Mapper_269) | Games Xplosion 121-in-1 | Four registers in turn at `$5000` (mask `$F008`), much like mapper 45's. The tiles lie in PRG ROM, with the bits of each byte in another order |
| [356](https://www.nesdev.org/wiki/NES_2.0_Mapper_356) | JY-208 | Mapper 45's registers at `$6000`, of which the third also chooses between CHR ROM and 8 KiB of RAM, and between the console's nametables and four on the cartridge |
| [512](https://www.nesdev.org/wiki/NES_2.0_Mapper_512) | Zhongguo Daheng | `$4100` (mask `$C100`): CHR ROM, CHR ROM with four nametables on the cartridge, or 8 KiB of CHR RAM |
| [555](https://www.nesdev.org/wiki/NES_2.0_Mapper_555) | Nintendo Campus Challenge 1991 | `$5800` picks the menu or one of three games, one of them with CHR RAM as on TQROM; 2 KiB of RAM at `$5000`; a timer whose end `$5A00` shows |

- 555's page only names the cartridge. The registers here are those that its program uses: the values that it writes to
  `$5800` for each game, and the three bits of `$5A00` that it looks at. `UNPINNED`: the time that the timer runs. Two
  other emulators have 5 minutes and 6.25; here it is NES-EVENT's 6.25, with the switches that set it in the state.
  Also `UNPINNED`: which addresses each register answers to, the banks for values that the program never writes, and that
  a reset leaves the game in place. The desk that kept the scores isn't connected.
- 269: the page's text and its own start value don't agree on what the CHR mask counts. Here it is as on mapper 45, which
  the page says this board extends, `UNPINNED`. The order of the bits is the page's formula; its table has the same
  order with the names of its rows exchanged.
- `UNPINNED`: that the CHR RAM of 356 and 512 is on the PPU's own lines rather than the MMC3's, that 356 has no RAM at
  `$6000`, that 512's register answers only below `$6000`, and what a reset does to 269 and 512.
- 512's game uses its RAM without ever enabling it, so that chip has no such switch.
- `tests/test_board_mmc3vram.py` checks the module against the wiki's tables; no test from hardware covers these boards.
  The game of 512 shows its board, status line and text as it should. Of 555's, the menu
  and the first game start as they should, and so do the other two when the menu is made to begin with them.

## An MMC3 with one more chip (`crates/cart/src/board/mmc3chip.rt`, `mmc3chip_flash.rt`, `mmc3chip_latch.rt`)

The state (`Mmc3Chip`) is an MMC3, 8 bytes of registers, a timer and a counter; the specification is
`specs/Mmc3chip.antt`. What a program has changed in a flash chip is in `Cart::vram`, as for mappers 30 and 111, and
`--save-ram` keeps the whole chip. 292's four bytes are in `Cart::vram` as well.

| Mapper | Board | Beside the MMC3 |
|---|---|---|
| [292](https://www.nesdev.org/wiki/NES_2.0_Mapper_292) | Dragon Fighter by Flying Star (BMW8544) | A latch of the byte that the CPU wrote last, to any address. A read of `$6000-$7FFF` moves it into one of two CHR registers, which bit 5 of the last write there chooses; both only while the MMC3 has RAM enabled |
| [406](https://www.nesdev.org/wiki/NES_2.0_Mapper_406) | Haradius Zero | PRG ROM is a flash chip, an MX29F040 or, on submapper 1, an AM29F040. The MMC3's A0 is the CPU's A1; on submapper 1 its registers at `$8000` and `$E000` have changed places |
| [451](https://www.nesdev.org/wiki/NES_2.0_Mapper_451) | Haratyler HG and MP | PRG ROM is an A29040B flash chip. The registers take the address: mirroring at `$A000`, a counter of scanlines at `$C000`, one of four sets of banks at `$E000` |
| [594](https://www.nesdev.org/wiki/NES_2.0_Mapper_594) | Rinco FSG2 | An 8 KiB page of ROM at `$6000` (`$9000`), a choice of 512 KiB blocks (`$B000`), and at `$5000` a queue of 1,024 bytes for an ADPCM decoder |

- The commands, the 64 KiB sectors, the status bits (DQ7, DQ6, DQ3, DQ2) and the times of the flash chips are those of
  the [MX29F040C's data sheet](https://makerselectronics.com/wp-content/uploads/2025/05/MX29F040C.pdf). `UNPINNED`:
  that the AM29F040 and the A29040B do the same beyond their identity, the typical times (9 us, 0.7 s and 4 s, at an
  NTSC console's clock), and that DQ2 and DQ6 start high.
- Not here: suspending an erase, naming more sectors within the first 30 us of one, and DQ5, with which a chip may lock
  up when a byte is programmed that has not been erased. Here such a byte keeps the bits that both have set.
- 292 is why the cartridge sees every CPU write (`Cart::snoop`), and not only those from `$4020` up. `UNPINNED`: its
  registers at power-on, that the board has no RAM of its own, that the MMC3's write protection doesn't matter to the
  index, and that the bytes of an OAM DMA are latched like others. Its page suspects that bits 7 and 6 of the index give
  the MMC3's own CHR banks when they are 0; nobody has tried it, and here they do nothing. No image with this number
  was at hand. Two other emulators take the byte from fixed addresses in RAM, which fits the one game only.
- 451's MP3 player isn't there: `$6003` is open bus.
- 594 feeds the [MSM6585](https://datasheet.datasheetarchive.com/originals/library/Datasheet-027/DSA00482771.pdf#page=7)
  at 4, 8, 16 or 32 kHz. Each sample updates the 12-bit predictor and step index. Both are saved along with the
  FIFO, its read pointer and the fractional phase. A full FIFO rejects further writes. Only D6 drives the bus on reads
  of `$5001`. The default follows NESdev, where D6 falls at 512 bytes. Select `--board-revision am7202a` to use the
  [chip's /HF threshold of 513](https://rocelec.widen.net/content/fpsxe16aba/original/AMDIS02260-1.pdf?u=5oefqw&download=true#page=7).
  The upper nibble plays first. Use `talkman-low` or `am7202a-low` for the opposite order at either threshold.
  `tests/test_talkman.py` covers both wirings, the full FIFO, all 784 step and code pairs and the audio path.
  The host approximates the specified 1.6 to 12.8 kHz filter with a seventh-order Butterworth response.
  The console wiring, oscillator, gain, analog response, FIFO-empty hold, decoder state across a FIFO reset,
  `$9001` and simultaneous setting of both high bits of `$B000` remain `UNPINNED` on a physical Talkman.
- `tests/test_board_mmc3chip.py` checks the module against the wiki's tables and the data sheet; no test from hardware
  covers these boards.

## Konami's Q-Ta adapter (`crates/cart/src/board/vrc5.rt`)

Mapper [547](https://www.nesdev.org/wiki/NES_2.0_Mapper_547): an adapter with a VRC5, 128 KiB of programs and a ROM of Japanese characters, into
which the cartridges of a correspondence school go. The state (`Vrc5`) is the chip's 16 registers as last written, its
counter, and what it has seen of the PPU's reads; the specification is `specs/Vrc5.antt`.

- **Background tiles.** Beside the console's nametables the adapter has 2 KiB of its own (QTRAM, here `Cart::vram`),
  with a bank for each tile: one of the two halves of CHR RAM, or 4 KiB of the character ROM, which has one bit for a
  dot. Sprites and programs see CHR RAM through `$D500`. `UNPINNED`: how the chip tells a background tile from a
  sprite. Here it is by the reads before it: a nametable and then an attribute byte, or one address in a nametable
  [twice](https://www.nesdev.org/wiki/PPU_rendering).
- **Characters.** A program writes a character's two-byte code (JIS X 0208) and reads the tile and the bank of its
  picture. The page's text counts rows and columns from `$21`, its table from `$20`. Only the second gives the codes
  of あ, ア, 一 and 人 their pictures in the ROM, and only then do the games' texts make sense.
- The counter is 16 bits wide and goes up with every CPU cycle; PRG ROM and RAM have a bit that picks the adapter's
  chip or the cartridge's.
- `UNPINNED`: the registers' first values, here 0; that A0 to A7 don't matter; that a program reads the console's
  nametables, not QTRAM; the characters that no code should name.
- `tests/test_board_vrc5.py` checks the module against the page. The four games of it that were tried show their first
  screens, with text; no test from hardware covers the adapter.

## Boards that choose tiles by what the PPU has just read (`crates/cart/src/board/tilebank.rt`)

One module holds three (`TilebankKind`), with 16 registers, latches for what was read, a counter and two queues; its
specification is `specs/Tilebank.antt`.

| Mapper | Board | What it does |
|---|---|---|
| [284](https://www.nesdev.org/wiki/NES_2.0_Mapper_284) and its second number [102](https://www.nesdev.org/wiki/INES_Mapper_102) | UNL-DripGame | *Drip*: 16 KiB of PRG and four times 2 KiB of CHR, an attribute byte for each tile, and an interrupt after a count of cycles |
| [495](https://www.nesdev.org/wiki/NES_2.0_Mapper_495) | N-46 | *Punch-Out!!*: an MMC2 of discrete logic, whose latches also choose the nametables |
| [560](https://www.nesdev.org/wiki/NES_2.0_Mapper_560) | C/E BASIC; submapper 1: Subor's | Tile numbers of 14 bits, whose upper bits the board keeps as the program writes them to the other nametable |

- 284 follows [its author's text](https://www.qmtpro.com/~nes/drip/dripmap.txt). Its two channels of samples aren't heard;
  their queues fill and drain, so that a program reads the right flags. The switch for the language is off. `UNPINNED`:
  that it knows an attribute byte by its address; that the FPGA is ready at once; that a sample too many is lost.
- 495's page has the registers for tiles `$FD` and `$FE` the wrong way round. On
  [the schematic](https://forums.nesdev.org/viewtopic.php?p=301488#p301488), PPU A4, high in `$FD`, goes through the latch
  to the line that is CPU A10 for writes: `$E400` and `$EC00` are `$FD`'s. The gate that knows the two tiles needs `/RD`
  high, so the latch changes before such a tile is read, where [an MMC2's](https://www.nesdev.org/wiki/MMC2) changes after it.
- In mode 0 of Hongda's 560 the CHR ROM's A11 is held low on
  [the schematic](https://forums.nesdev.org/viewtopic.php?p=272727#p272727), as the page's text says; its table has PPU A12
  there. The mode changes with the first write after a read, so an instruction that writes twice changes it once.
  `UNPINNED`: that Subor's does the same; that its two upper bits stand for the halves of a tile's row, for which the page
  names A8 and not A3; that the latch still finds the tile number's byte on the board's bus when the attributes are read.
- The two nametable bits of 495 give an arrangement that has no name here, with its own page only at lower right. The
  PPU's reads and writes follow it.
- `tests/test_board_tilebank.py` checks the module against the pages, and two pictures as the console draws them. No test
  from hardware covers these boards, and no image of them was at hand.

## A board with a microcontroller (`crates/cart/src/board/pic.rt`)

[355](https://www.nesdev.org/wiki/NES_2.0_Mapper_355) is *3D Block* and *Block Force*: 32 KiB of PRG ROM, 8 KiB of CHR RAM, and a PIC16C54, a whole
small computer that watches the CPU's lines A4 to A14 and pulls `/IRQ`. The image has the chip's program behind PRG and
CHR, as a miscellaneous ROM of 512 words, and the module runs it. Its specification, `specs/Pic.antt`, has a function for
each group of instructions.

- The clocks, the registers and the instructions follow [Microchip's data sheet](https://trackballs.eu/media/MicroSpeed/FastTRAP/PIC16C5X.pdf), DS30453B. The CPU's M2 is the
  chip's clock, with four clocks to an instruction. The chip reads its pins as the second of them begins and changes them
  as the next instruction does, so it answers on `/IRQ` three CPU cycles after it saw an address.
- The game asks for an interrupt by running one of eight equal loops from `$E180` on. The chip looks three times for an
  address there, and then at A4 to A6 for which loop it is.
- Not modelled: the counter TMR0 and its prescaler, the watchdog, SLEEP and the oscillator's choices, which this program
  doesn't use; and the address lines while the CPU is below `$4020`, of which a cartridge isn't told here. The chip sees
  address 0 then, so it can't take such an access for one of the loops, but if an NMI comes between its last look and its
  reading of A4 to A6, it may read 0 there where the real one would read bits of an address in RAM.
- `UNPINNED`: which CPU cycle begins an instruction; how long the chip takes to start, for which the data sheet has 18 ms
  as typical and the module no delay; what W, the RAM and the ports' latches hold then (0 here, and STATUS as the data
  sheet has it); that the chip reads its own pin on `/IRQ` as 1 while that is an input, whatever else pulls it.
- `tests/test_board_pic.py` runs made-up programs that put their registers out on `/IRQ`, and compares every instruction
  with a model of the data sheet's tables. The game shows its whole playfield, whose halves come from different pattern
  tables; with the chip's program erased, one half is drawn from the wrong one.

## Copiers' RAM cartridges (`crates/cart/src/board/copier.rt`)

[6](https://www.nesdev.org/wiki/INES_Mapper_006) and [8](https://www.nesdev.org/wiki/INES_Mapper_008) (Front Fareast's Magic Card 1M and 2M),
[12 submapper 1](https://www.nesdev.org/wiki/INES_Mapper_012) (Magic Card 4M), [17](https://www.nesdev.org/wiki/INES_Mapper_017) (Super Magic Card),
[561](https://www.nesdev.org/wiki/NES_2.0_Mapper_561) (Bung's Super Game Doctor) and [562](https://www.nesdev.org/wiki/NES_2.0_Mapper_562) (Venus's Turbo Game Doctor) are
images of games as a disk held them for a copier: a cartridge with RAM in place of ROM, which its BIOS fills from the
disk. The module is the cartridge after that, with the registers that the pages say the BIOS leaves. The first four use the
register set of the [Super Magic Card](https://www.nesdev.org/wiki/Super_Magic_Card), as their pages ask.

- All memory is RAM: 512 KiB for PRG, writable while bit 1 of the address of the last write to `$42FC-$42FF` is clear, 256
  KiB for CHR, 32 KiB at `$6000` and 4 KiB at `$5000`. The module keeps it exclusive-ored with what the image has for each
  place, PRG in the bytes that rewritable flash chips use too, so a save state has it all.
- The bank modes: eight by a latch, of which the header's submapper gives the first; two with a register for each 8 KiB;
  1 KiB CHR banks; the MMC4's way of choosing them; and nametables in CHR memory. Bung and Venus have two latch modes of
  their own.
- The interrupts: a counter that goes up to 0, by the CPU's cycles or by every rise of PPU A12; Bung's; Venus's, which runs
  to a target; and the disk system's own, every 1,792 master clocks, for which some of these games write `$4025`. The disk
  system's other registers aren't there (issue #39).
- The start: a disk can bring code that runs before the game. The Magic Cards' BIOS calls it at `$7003`, a Super Magic Card
  jumps to it in place of the game, and Bung's and Venus's images say in a miscellaneous ROM where it goes and what to
  call. The module has no BIOS, so the CPU's reset vector leads to `JSR start`, `JMP ($FFFC)` at `$5FF0`, seen until both
  are read, or straight to a Super Magic Card's code.
- Not modelled: the BIOS with its menu and its save states, the pass-through mode, the disk drive and the parallel port;
  what a disk put into the console's own RAM; the copies of the APU's and the PPU's registers that a Magic Card keeps at
  `$5000` and `$5800`; the BIOS pages that a Turbo Game Doctor shows at `$4800`.
- `UNPINNED`: where the short program is; what the 1 KiB CHR banks start as; that a write to `$8000-$FFFF` leaves the bank
  registers alone in a Magic Card's 4M mode; that `$4504-$4507` set the CHR bank too outside it; that Bung's and Venus's own
  two modes protect CHR memory; that Venus's counter goes by the CPU's cycles and restarts at `$8000`; that clearing bit 7
  of `$4025` takes that interrupt back; that a reset leaves everything as it is.
- `tests/test_board_ramcart.py` checks the module against the pages' tables, and starts a console with each kind of
  start-up code. No test from hardware covers these cartridges, and no image of one was at hand.

## COOLGIRL (`crates/cart/src/board/coolgirl.rt` and four more)

[342](https://www.nesdev.org/wiki/NES_2.0_Mapper_342) is a homebrew multicart for up to 128 MiB of games. Its one programmable chip can do as
49 other mapper numbers. The menu copies a game's pictures into 512 KiB of CHR RAM, says at `$5000-$5007` where the game is, which address
lines it doesn't have, which mapper it wants and how the banks are arranged, and locks those registers. The
[author's sources](https://github.com/ClusterM/coolgirl-famicom-multicart) have the chip's logic; the semantics in `specs/Coolgirl.antt` say
what that logic does, and are not a copy of it.

- `coolgirl.rt` has the registers, the banks and the reads; `coolgirl_write.rt` and `coolgirl_high.rt` the writes; `coolgirl_clock.rt` what
  happens as M2 falls; `coolgirl_line.rt` what the PPU's address and reads count.
- The author's file leaves some mappers out, since not all of them fit into the chip at once. Here all of them are in: 0, 1, 2, 3, 4, 5, 7, 9, 10, 11, 18,
  21, 22, 23, 25, 30, 32, 33, 34, 36, 38, 42, 48, 65, 66, 67, 69, 70, 71, 73, 75, 78, 79, 83, 87, 89, 90, 93, 97, 112, 118, 133, 146, 152, 163, 184,
  189, 206 and 228.
- They are not always as on the boards they stand for, and `ratnes` keeps the chip's way: a bank at `$C000` that mapper 65 doesn't
  have; no CHR banks for mapper 30; no cycle mode in the VRC4's timer; the FME-7's interrupt a cycle later; the VRC3's counter started only by a
  write that finds it going; the MMC2's new bank in the very read that asks for it; an MMC3 whose counter gives no interrupt while it stays
  at 0; an MMC5 and a J.Y. chip with only what one or two games need. The second of two writes in a row is ignored for every mapper.
- **Not here:** programming the flash chip; the way back to the menu, which is to hold Left, Start, B and A while a game reads the controller;
  and the test for a new famiclone.
- `UNPINNED`: how long A12 was low is measured in falls of M2, where the chip counts its rises. CHR RAM and the console's RAM are as every other board has
  them at power-on.
- `tests/test_board_coolgirl.py` gives the chip and the boards of 41 of these mappers the same writes, and compares banks and
  nametables after each. The other tests are the wiki's tables and cycle counts worked out from the author's logic. FCEUmm's core,
  whose code for this mapper is by the same author, showed the same as `ratnes` in 1,596 images of random writes, but for a few
  things in which it doesn't follow that logic: the PRG modes 2 and 3; a mask for A14 inside a 32 KiB bank; mapper 118 with four nametables; the
  halved bank numbers of a VRC2a with CHR banks of more than 1 KiB; and mapper 83's registers for PRG bank C and, with flag 2, at four addresses of
  the third CHR bank. The interrupts weren't compared with it. No test from hardware covers this cartridge.

## The Famicom Disk System (`crates/cart/src/board/fds.rt`, `fds_drive.rt`, `fds_sound.rt`)

[20](https://www.nesdev.org/wiki/INES_Mapper_020) is Nintendo's RAM adapter with its disk drive: 32 KiB of RAM, a timer, a watchdog over the RAM's refresh,
the drive bit by bit and a wavetable channel. The disks are the image's miscellaneous ROM. [docs/disk-system.md](disk-system.md)
has how to run one, what is modelled, and what is `UNPINNED`; `tests/test_board_fds.py` checks it with programs of its own.

## Sound chips (`crates/cart/src/board/sound.rt`)

A Famicom leads its sound through the cartridge, which may add some of its own. The chips that do so are part of the
machine: their state is in `Cart::vram`, every step has a specification, and `Cart::sound` says what they put out in a
CPU cycle, in the chip's own steps before its converter. How loud that is beside the console's sound depends on the
board's resistors, and is left to the program that writes the sound (`src/cartsound.rt`). Both go through the console's filters
together (`src/wav.rt`), which `--sound-filter` chooses.

| Chip | Mappers | Channels | Code |
|---|---|---|---|
| [Namco 163](https://www.nesdev.org/wiki/Namco_163_audio) | 19 | One to eight waves from its RAM, one after another | `ntbank_n163.rt` |
| [Konami VRC6](https://www.nesdev.org/wiki/VRC6_audio) | 24, 26 | Two pulses and a sawtooth | `ntbank_vrc6.rt` |
| [Konami VRC7](https://www.nesdev.org/wiki/VRC7_audio) | 85, but not submapper 1, whose board doesn't lead the sound anywhere | Six of FM synthesis | `vrc7_sound.rt`, `opll.rt` |
| [Sunsoft 5B](https://www.nesdev.org/wiki/Sunsoft_5B_audio) | 69 | Three square waves with a noise and an envelope | `fme7_sound.rt` |
| [Famicom Disk System](https://www.nesdev.org/wiki/FDS_audio) | 20 | One wave, with a unit that bends its pitch | `fds_sound.rt` |
| [Nintendo MMC5](https://www.nesdev.org/wiki/MMC5_audio) | 5 | Two pulses as the console's, and a converter | `mmc5_sound.rt` |

- A program can see the MMC5's: `$5015` says which of its pulses are still counting, and its converter, which a program
  writes to or has listen to its reads from `$8000-$BFFF`, interrupts at a 0.
- The VRC7's operators are those of Yamaha's YM2413, as [measured on that chip](https://github.com/andete/ym2413): the
  tables of the logarithm and the power, the bits that are dropped between them, the envelopes' rates and turns, the
  feedback, and that a modulator runs a sample behind its carrier.
- Loudness goes by [the usual level of each chip](https://www.nesdev.org/wiki/NSFe#mixe) against one of the console's
  pulses: the VRC6 and the MMC5 as loud, the 5B 1.3 dB quieter at volume 12, the VRC7 11 dB louder with a patch that is
  almost a square wave. The 163's boards differ: 12, 16.5 or 18.75 dB louder by submapper 3, 4 or 5, and silent by
  submappers 1 and 2, whose boards don't lead it anywhere.
- `tests/test_board_sound.py` has a second model of each chip, written from the pages above, and compares every
  step of the outputs; it also measures the loudness. The levels at which
  the VRC7's amplifier cuts off, and what its test register does, are from recordings of a cartridge.
- `UNPINNED`: the state at power-on, here silent; the MMC5's 7,424 cycles between two clocks of its envelopes, the bits
  of `$5010` and `$5015` that nobody describes, and that it is an MMC5A; which bit of the 5B's shift register is heard;
  that the 5B's amplifier is linear, which it isn't where it is loud; that the VRC7's cuts off as sharply and at the same
  levels on every cartridge as on the one that was recorded; that a sample of the VRC7, which has an oscillator of
  its own, takes 36 CPU cycles, that it takes a register at once, and that its attack is sudden from a rate of 60 on
  and not by the patch's number alone.

## Boards known only from other emulators

Nobody has published how these boards work, as far as we could find: their pages on the wiki give a name or a game, and
no more. Their numbers are supported all the same, because other emulators run images with them. What `ratnes` does for
them comes from the outside of those emulators: small test images wrote to the boards' registers, and what the PRG, CHR,
nametables and reads then were is what the tables here say. No emulator's source was read for it. This is the weakest
evidence in this file: it says what emulators agree on, not what a cartridge does, and **all of it is `UNPINNED`**.

| Mapper | Name | Module | Registers |
|---|---|---|---|
| [53](https://www.nesdev.org/wiki/INES_Mapper_053) | Supervision 16-in-1 | `lone` | `$6000-$7FFF`: bits 0-3 a game of 128 KiB, bit 4 the game in place of the menu, bit 5 horizontal mirroring; `$8000-$FFFF`: bits 0-2 the game's 16 KiB at `$8000`. The menu's 32 KiB follow 2 MiB of games; `$6000-$7FFF` reads the 16th 8 KiB of the game |
| [170](https://www.nesdev.org/wiki/INES_Mapper_170) | *Shiko Game Syu* | `lone` | NROM; `$7001` and `$7777` read bit 7 as bit 6 of the last byte written to `$6502` or `$7000` |
| [175](https://www.nesdev.org/wiki/INES_Mapper_175) | Kaiser's 15-in-1 | `lone` | `$8000` bit 2 mirroring, `$A000` bits 0-3 a bank of 16 KiB PRG, seen twice, and 8 KiB CHR, which counts from the next read of `$FFFC` on |
| [204](https://www.nesdev.org/wiki/INES_Mapper_204) | 4-in-1, 64-in-1 and others | `lone` | Address lines A0 to A2 a bank of 16 KiB PRG, seen twice, and 8 KiB CHR; 6 and 7 are one game of 32 KiB; A4 horizontal mirroring |
| [428](https://www.nesdev.org/wiki/NES_2.0_Mapper_428) | 1000000-in-1 (KB-46), 14-in-1 (FL-14A) | `lone` | `$6001`: bits 0-2 CHR, bit 3 horizontal mirroring, bit 4 32 KiB, bits 5-7 PRG; `$6002`: bits 6 and 7 give the lower two CHR lines to the latch at `$8000-$FFFF` |
| 500, 501, 502 (no page) | Multicarts of UNROM games, of AxROM games, and of both | `lone` | `$6000-$6FFF`, A0 low: bits 0-3 count 128 KiB, to which the game's bank is added. A0 high: bit 7 locks both registers, though not the game's latch at `$8000-$FFFF`; 500 and 502: bit 0 vertical mirroring; 502: bit 1 or 2 32 KiB banks, bit 1 also one screen by the latch's bit 4, bits 4 and 5 a game of 128, 256, 512 KiB or 1 MiB |
| [238](https://www.nesdev.org/wiki/INES_Mapper_238) | *Contra Fighter* | `mmc3clone` | An MMC3 and a guard at `$4020-$7FFF`, which answers 0, 2, 2 or 3 for the last byte's lower two bits |
| [258](https://www.nesdev.org/wiki/NES_2.0_Mapper_258) | 158B | `mmc3clone` | An MMC3 with 128 KiB of PRG and 215's NROM modes at `$5000`; the guard's lower half at `$5000-$5FFF` is 0, 0, 0, 1, 2, 4, 15, 0 by A0 to A2 |
| [259](https://www.nesdev.org/wiki/NES_2.0_Mapper_259) | F-15 | `mmc3multi` | An MMC3 whose PRG bank is `$6000-$7FFF` bits 0-3: 16 KiB twice, or 32 KiB with bit 3 |
| [377](https://www.nesdev.org/wiki/NES_2.0_Mapper_377) | JY-111 | `mmc3multi` | 267, but the MMC3 has 128 KiB of PRG: bits 1, 2 and 5 of `$6000-$7FFF` are A17, A18 and A19 of PRG and CHR; bit 7 locks |
| [420](https://www.nesdev.org/wiki/NES_2.0_Mapper_420) | Kasheng A971210 | `mmc3multi` | Four registers at `$6000-$6003`, with copies up to `$7FFF`. 0: bit 7 puts 32 KiB of bits 1-3 in place of the MMC3's banks, bit 5 leaves the MMC3 128 KiB; 3: bit 5 leaves it 256 KiB, bit 2 is PRG A18; 1: bit 7 leaves it 128 KiB of CHR and is CHR A18, bit 2 is CHR A17; 2: nothing seen |
| [421](https://www.nesdev.org/wiki/NES_2.0_Mapper_421) | SC871115C | `jy` | J.Y. Company's ASIC; `$D003`: bit 2 512 KiB of PRG, or bit 1 one of two times 256 KiB; bits 0 and 1 are put on top of a CHR bank of 512 KiB |

- Where the emulators disagree, `ratnes` does what most do. Mesen 2 and one other give 258 no outer bank, and two give it
  215's: its images of 128 KiB can't show which. One emulator has 53's menu before the games and a lock on its register.
- 377's page says that it is 267 "except it has an outer 256KiB PRG-ROM bank", which is what 267's own page gives 267.
  Both emulators that have 377 move its PRG by 128 KiB.
- What a reset does was measured with the emulators' reset button. It has 175's first game again; it clears the outer
  registers and the lock of 377, 420, 428, 500, 501 and 502 in both emulators that have them; and it changes nothing in 170,
  204, 259 and 421. For 53 and 258 Mesen keeps the registers, as `ratnes` does, and one emulator clears them. That one starts
  the MMC3 again too, which `ratnes` leaves to the game, as on its other multicarts.
- The emulators are not independent of each other. Mesen 2 and Mesen's older core are versions of one program, and
  authors read each other's code: that two agree says less than two measurements would.
- For 500 to 502, one emulator has at least one more bit in the outer register, for images of more than 2 MiB, and shows
  ROM at `$7000-$7FFF`, where the other and `ratnes` have open bus.
- For 420, one emulator lets bit 5 of register 3 take a line from the 128 KiB of register 0's too, and has it for A18 of the
  32 KiB banks; the other doesn't, and neither does `ratnes`.
- Left out, because the emulators that have the number run different boards for it: 343.
- `tests/test_board_lone.py`, `test_board_mmc3clone.py`, `test_board_mmc3multi.py` and `test_board_jy.py` pin these tables.
  Over random register writes, `ratnes` and four other cores agree wherever those agree among themselves, but for the
  MMC3's registers before their first write, which are 0 here and 0, 2, 4, 5, 6, 7, 0 and 1 there.

## Experimental boards (`crates/cart/src/board/exp.rt`)

These boards have a number, and at most a name on the wiki, and we found no description of any of them. Other emulators run
images with their numbers. For these, unlike for the boards of the section above, an emulator's **source was read** for what each
register selects: [FCEUmm's](https://github.com/libretro/libretro-fceumm/tree/fb919fb/src/boards), one file for each board.
Nothing was copied from it; the code and the specifications are our own.

So the proofs say that `ratnes` does what these tables say, and the tests that this is what FCEUmm does. Nothing says that a
cartridge does the same, and **all of it is `UNPINNED`**. `ratnes info` prints `experimental: yes` for these numbers and for
those of the section above, and the README counts both apart from the boards that somebody has described.

### A latch (`exp_latch.rt`)

`A` is the address of the last write to `$8000-$FFFF`, `D` its byte and `R0` to `R3` are registers elsewhere. `32K(b)` is the 32 KiB
with the 16 KiB bank `b`, `16K(b)` that bank twice, `UNROM(b)` bank `b` at `$8000` and `b | 7` at `$C000`. CHR is 8 KiB; a dash
is one bank, as a rule of RAM. H and V are horizontal and vertical mirroring, lower and upper are one screen.

| Mapper | Name | PRG | CHR | Nametables |
|---|---|---|---|---|
| 459 | 8-in-1 | `A & 4 ? 32K((A >> 5) << 1) : UNROM((A >> 5) << 1)` | `((A & 3) \| ((A >> 2) & 4) \| ((A >> 4) & 8)) & (A & 8 ? 0x0F : 8)` | `A & 0x100 ? H : V` |
| 462 | 971107-00G | `R0 & 0x40 ? 32K((((R0 >> 3) & 0x18) \| (D & 7)) << 1) : UNROM(((R0 >> 2) & 0x38) \| (D & 7))` | — | `R0 & 0x40 ? D & 0x10 ? upper : lower : (R0 & 0x10) == 0 ? H : V` |
| 463 | YH810X1 | `(R0 & 4) == 0 ? 32K(R1) : 16K(R1)` | `R2` | `R0 & 1 ? H : V` |
| 464 | NTDEC 9012 | `A & 0x40 ? 32K(A >> 7) : 16K(A >> 7)` | `A & 0x1F` | `A & 0x20 ? H : V` |
| 465 | ET-120 | `A & 0x200 ? UNROM(((A >> 2) & 0x18) \| ((A >> 5) & 0x20) \| (D & 7)) : A & 1 ? 32K(((A >> 2) & 0x1F) \| ((A >> 5) & 0x20)) : 16K(((A >> 2) & 0x1F) \| ((A >> 5) & 0x20))` | — | `A & 2 ? H : V` |
| 466 | Keybyte Computer | `R0 & 0x40 ? (R0 & 0x10) == 0 ? 32K((R1 << 5) \| ((R0 << 1) & 0x1E) \| ((R0 >> 5) & 1)) : 16K((R1 << 5) \| ((R0 << 1) & 0x1E) \| ((R0 >> 5) & 1)) : UNROM((R1 << 5) \| ((R0 << 1) & 0x18) \| (D & 7))` | — | `R0 & 0x80 ? H : V` |
| 476 | Croaky Karaoke | `R2 & 4 ? 32K(R0 << 1) : 16K(R0)` | — | `R2 & 1 ? H : V` |
| 477 | 15-in-1 | `D & 0x0E ? 0xFF, D : 32K(D)` | `D` | header |
| 482 | K-1079 | `(D & 0x80) == 0 ? 32K(D & 0x3F) : 16K(D & 0x3F)` | — | `D & 0x40 ? H : V` |
| 485 | 0359 | `(D & 0x20) == 0 ? 32K((D & 0x1F) \| (R0 << 5)) : 16K((D & 0x1F) \| (R0 << 5))` | — | `D >> 6`: 0 lower, 1 V, 2 H, 3 upper |
| 488 | HC001 | `A & 4 ? 32K((A << 1) \| ((A >> 4) & 1)) : 16K((A << 1) \| ((A >> 4) & 1))` | `A` | header |
| 489 | N-80 | `(D & 0x1F) == 2 ? 32K(D) : 16K(D)` | `D` | `D >> 6`: 0 the last nametable alone in the second KiB, 1 V, 2 H, 3 upper |
| 491 | Sane Ting 5-in-1 | `(A & 8) == 0 ? 32K(A) : 16K(A)` | `D` | `A & 0x10 ? H : V` |
| 492 | K-3069/12-28 | `A & 0x20 ? 32K(A >> 3) : 16K(A >> 3)` | `((A >> 1) & 3) \| ((A >> 2) & 0x0C)` | `A & 1 ? H : V` |
| 494 | CH512K/OK-103 | `A & 0x100 ? (A & 1) == 0 ? 32K(A >> 2) : 16K(A >> 2) : UNROM(A >> 2)` | `((A >> 5) & 7) \| ((A >> 1) & 8)` | `A & 2 ? H : V` |
| 564 | bd23.pcb | `32K(D << 1)` | — | `D & 0x20 ? D & 0x10 ? upper : lower : D & 0x10 ? H : V` |
| 573 | 5068 | `A & 2 ? ((A << 3) & 0x10) \| (D & 0x0F), ((A << 3) & 0x10) \| 0x0F : UNROM(((A << 3) & 0x18) \| (D & 7))` | — | header |
| 574 | FC-40 | `A & 0x40 ? 32K((((A >> 2) & 0x3FF8) \| (D & 7)) << 1) : A & 0x20 ? 32K((((A >> 2) & 0x3FFC) \| (D & 3)) << 1) : 32K((((A >> 2) & 0x3FFC) \| (A & 3)) << 1)` | — | `A & 0x60 ? D & 0x10 ? upper : lower : D & 0x10 ? H : V` |
| 575 | W-03 | `(A & 6) == 6 ? 32K(A) : 16K(A)` | `A` | `A & 8 ? H : V` |
| 576 | J-2096 | `(A & 0x100) == 0 ? 32K(A >> 4) : 16K(A >> 4)` | `A` | `A & 0x200 ? H : V` |
| 577 | KN-29 | `16K(A)` | `A >> 1` | header |
| 579 | T-215 | `A & 0x200 ? UNROM((A >> 2) & 0x1F) : A & 1 ? 32K((A >> 2) & 0x1F) : 16K((A >> 2) & 0x1F)` | — | `A & 2 ? H : V` |
| 580 | ET-156 | `A & 1 ? 32K(A >> 4) : 16K(A >> 4)` | `A & 1 ? ((A >> 3) & 0x1FFC) \| ((A >> 2) & 3) : ((A >> 3) & 0x1FFE) \| ((A >> 2) & 1)` | `A & 2 ? H : V` |
| 581 | ET-82 | `A & 0x20 ? 32K(((A >> 1) & 0x20) \| (A & 0x1F)) : UNROM(((A >> 1) & 0x20) \| (A & 0x1F))` | — | `A & 0x80 ? H : V` |
| 582 | A9778 | `(R1 << 3) \| (R0 & 7), (R3 << 3) \| (R2 & 7)` | — | header |
| 583 | 8203 | `A & 0x20 ? 32K((((A >> 1) & 0x7FF8) \| (D & 7)) << 1) : (A & 0x18) == 0x18 ? (A & 0xFFF0) \| ((A << 3) & 8) \| (D & 3), (A & 0xFFF0) \| ((A << 3) & 8) \| 3 : UNROM((A & 0xFFF0) \| ((A << 3) & 8) \| (D & 7))` | — | `A & 0x20 ? D & 0x10 ? upper : lower : (A & 0x18) == 0x18 ? H : V` |
| 584 | ST-32 | `R0 & 0x20 ? 32K(R0) : 16K(R0)` | `R1` | `(R1 & 0x20) == 0 ? H : V` |
| 585 | FE-01-1 | `A & 1 ? 32K(A >> 1) : 16K(A >> 1)` | `A >> 1` | `(A & 0x10) == 0 ? H : V` |
| 586 | HN-02 | `(A & 8) == 0 ? 32K(A) : 16K(A)` | `A` | `(A & 8) == 0 ? H : V` |
| 589 | 810706 | `A & 0x20 ? UNROM(((A >> 1) & 8) \| (D & 7)) : 16K(0x10 \| ((A >> 1) & 7))` | — | `A & 1 ? H : V` |
| 590 | 810430 | `D & 8 ? 32K(D) : 16K(D)` | `D` | header |
| 591 | 07027/810543 | `(A & 0x0C) == 0x0C ? 32K(A >> 1) : 16K(A >> 1)` | `A` | `(A & 8) == 0 ? H : V` |
| 592 | 8-in-1 1991 | `16K(D)` | `D` | `D & 8 ? H : V` |
| 592, submapper 1 | The same with 32 KiB | `32K(D << 1)` | `D` | `D & 8 ? H : V` |
| 599 | ET-133A | Two chips, see below | `((A >> 6) & 0x3FC) \| (D & 3)` | `A & 2 ? H : V` |
| 603 | J-2061 | `16K(A >> 2)` | `A` | header |
| 606 | T4IN1 | `R0 & 0x80 ? 32K((((R0 >> 2) & 8) \| ((R0 >> 4) & 4) \| (D & 3)) << 1) : UNROM(((R0 >> 1) & 0x10) \| ((R0 >> 3) & 8) \| (D & 7))` | — | `R0 & 0x80 ? D & 0x10 ? upper : lower : D & 0x10 ? H : V` |
| 607 | 4705 | `R0 & 0x10 ? UNROM((R0 << 3) \| (D & 7)) : 32K((((R0 << 3) & 4) \| ((D >> 1) & 3)) << 1)` | — | `R0 & 0x20 ? H : V` |
| 608 | A-23 | `UNROM((A << 3) \| (D & 7))` | — | `(A & 4) == 0 ? H : V` |
| 610 | J-2042 | `(R0 & 0x10) == 0 ? 32K(R0 << 1) : 16K(R0 << 1)` | `(R0 << 2) \| (D & 3)` | `R0 & 8 ? H : V` |
| 611 | T-124/43-117/831049 | `(A & 0x0C) == 0x0C ? 32K(A >> 2) : 16K(A >> 2)` | `((A >> 1) & 4) \| (A & 3)` | header |
| 612 | K-3004 | `UNROM((R0 << 3) \| (D & 7))` | — | header |
| 619 | 68-in-1 | `(A & 0x1000) == 0 ? 32K(A >> 6) : 16K(A >> 6)` | `A` | `A & 0x2000 ? H : V` |
| 622 | 3945 | `A & 0x10 ? 32K(((A >> 2) & 8) \| (A & 7)) : 16K(((A >> 2) & 8) \| (A & 7))` | `((A >> 2) & 8) \| (A & 7)` | `A & 8 ? H : V` |
| 623 | J-2083 | `R0 & 8 ? UNROM(D & 0x0F) : 32K(D)` | — | header |
| 624 | KL-08/KL-09B | `(A & 1) == 0 ? 32K(A >> 1) : 16K(A >> 1)` | `A >> 1` | `(A & 0x10) == 0 ? H : V` |
| 625 | ET-20 | `A & 8 ? UNROM(((D >> 1) & 0x40) \| (((A << 5) ^ (D >> 2)) & 0x20) \| (D & 0x1F)) : (D & 0x20) == 0 ? 32K(((D >> 1) & 0x40) \| (((A << 5) ^ (D >> 2)) & 0x20) \| (D & 0x1F)) : 16K(((D >> 1) & 0x40) \| (((A << 5) ^ (D >> 2)) & 0x20) \| (D & 0x1F))` | — | `(D & 0x40) == 0 ? H : V` |
| 626 | 90-in-1 | `A & 0x200 ? 32K((A << 1) \| ((A >> 8) & 1)) : 16K((A << 1) \| ((A >> 8) & 1))` | — | `A & 0x80 ? H : V` |
| 627 | 821134 | `A & 0x40 ? 32K(A >> 2) : 16K(A >> 2)` | `((A >> 1) & 0x1C) \| (A & 3)` | `A & 0x80 ? H : V` |
| 628 | GC004 | `A & 0x200 ? (A & 1) == 0 ? 32K(A >> 2) : 16K(A >> 2) : UNROM(A >> 2)` | `((A >> 6) & 4) \| ((A >> 5) & 3)` | `A & 2 ? H : V` |
| 632 | FC-71 | `UNROM(((A >> 1) & 0x7FF8) \| (D & 7))` | — | header |
| 633 | P012IN1 | `D == 0x32 ? 0x1A, 0x1B : UNROM(((D >> 1) & 0x78) \| (D & 7))` | — | `D & 0x20 ? H : V` |
| 634 | 125 | `D & 0x80 ? 32K((D >> 4) << 1) : 16K(D >> 4)` | `D` | `D & 1 ? H : V` |
| 639 | 3933 | `32K(((A << 2) \| ((D >> 4) & 3)) << 1)` | `(A << 2) \| (D & 3)` | `A & 4 ? H : V` |

- Registers: 462 `$A000-$BFFF`; 463 `$5000-$5FFF` with A4 high, by A0 and A1; 466 `$5000-$5FFF` by A11, and what it keeps is
  the address's lower byte; 476 `$5000-$5FFF` by A8 and A9; 485, 610 and 623 `$5000-$5FFF`; 582 `$8000-$FFFF` by A13 and A14, all
  `$FF` at power-on; 584 `$4020-$7FFF` with A8 high, by A13; 606 and 607 `$6000-$7FFF`, where 606's locks itself with bit 4.
- Locks on `A`: 465 bit 9 (the byte changes only after it is set), 573 bit 5, 574 bit 7 (bits 0 and 1 still change), 579 bit 9
  (bits 2-4 still change), 581 bit 5, 599 bit 14, 625 bit 3 (and then only bits 0-2 of `D` change). 564's byte locks itself with
  bit 5. Taken only as an address line rises: 583 by A7, 632 by A6, 639 by A5. 589 takes the lines as D3 falls, and 608 those of
  an address with A4 low and A3 high.
- The ROM takes part in a write on 477, 573 and 632: a 0 of either wins. On 477 resistors have the lower half of the ROM's byte
  win while D3 is set.
- 599 has a chip of 256 or 512 KiB and one of 128 KiB. A10 picks the second, which has the CHR ROM; the games of the first have
  CHR RAM. A7 low: bank `A >> 2` at `$8000` and the chip's first at `$C000`; A7 high: 32 KiB or 16 KiB twice by A0.
- 579 and 581 protect CHR RAM by A7 and by A5. 573 reads as open bus with A4 high in images of more than 128 KiB, 466 with bit 0
  of `R1` in images of less than 1 MiB, and 607 with bit 2 or 3 of its register.
- Many of these boards have solder pads, which tell the menu what to list; the emulator tries another setting at each reset. Here
  they are open: 482 reads 0 where A0 and A1 are high, and 488 with A8 high and 624 with A5 high show the ROM with A0 to A3 low.
- 476's cartridge has controllers of its own with their buttons in another order. That isn't modelled.
- PRG RAM at `$6000-$7FFF` is as the header has it, but for 584, 606 and 607, which have none.
- `tests/test_board_exp.py` has a chain of ten writes for each. Up to 592, and for 599 and 603, FCEUmm's libretro core ran these
  chains, and 648 images of random writes besides, without a difference in a bank. The rows of 466 and of those from 606 up come
  from a second reading of the source. The core ran 180 images of random writes for the latter, without a difference in a bank; it
  crashes on 466, which has only the reading.

### An MMC3 with a register beside it (`exp_mmc3.rt`)

`P` is the 8 KiB page that the MMC3 has on its lines for slot `s` of `$8000-$FFFF`, and `C` its 1 KiB page for slot `k` of the pattern
tables. `P[m; o]` takes the lines of the mask `m` from `P` and the others from `o`, and `C[m; o]` the same. `32K(b)` and `16K(b)`
are a 32 KiB bank and a 16 KiB bank that is seen twice, both without the MMC3. `C2` is `C` with the MMC3's CHR lines wired one up: it
has 2 KiB banks and `k`'s lowest line comes from the PPU. `R0` and `R1` are the registers beside it, and `M0` to `M5` the MMC3's own
CHR registers.

| Mapper | Name | PRG | CHR |
|---|---|---|---|
| 475 | DH-1016 | `R1 & 1 ? (R0 & 3) == 3 ? 32K(((R0 << 2) & 0x0C) \| ((R0 >> 2) & 3)) : (P & 0x0F) \| ((R0 << 4) & 0xF0) : 32K(((R0 >> 4) & 3) \| 0x10)` | `R1 & 1 ? (C & 0x7F) \| ((R0 << 7) & 0x180) : (C & 0x7F) \| 0x200` |
| 478 | WE7HGX | `P[(R0 & 0x0C) == 0x0C ? 3 : 0x0F; R0 << 2]` | `C[(R0 & 0x0C) == 0x0C ? 0x1F : 0x7F; R0 << 5]` |
| 480 |  | `P[R0 & 0x20 ? 0x1F : 0x0F; R0 << 4]` | `C[R0 & 0x20 ? 0xFF : 0x7F; R0 << 7]` |
| 480, submapper 1 |  | `P[(R0 & 0x1F) == 0x1F ? 0x1F : 0x0F; R0 << 4]` | `C[(R0 & 0x1F) == 0x19 ? 0xFF : 0x7F; R0 << 7]` |
| 480, submapper 2 |  | `R0 & 0x20 ? 32K((R1 & 3) \| (R0 << 2)) : P[(R0 & 0x0E) == 0x0E ? 0x1F : 0x0F; R0 << 4]` | `R0 & 0x10 ? k < 4 ? k < 2 ? (M0 << 1) \| (k & 1) \| 0x800 : (M1 << 1) \| (k & 1) \| 0x802 : ((k < 6 ? M2 : M5) << 1) \| (k & 1) \| 0x800 : C[(R0 & 0x0F) == 3 \|\| (R0 & 0x0F) == 0x0F ? 0xFF : 0x7F; R0 << 7]` |
| 484 |  | `P[R0 & 0x80 ? 0x1F : 0x3F; (R0 << 5) & 0x20]` | `C` |
| 490 | K-3101 | `R0 & 0x20 ? 32K(R0 >> 1) : 16K(R0)` | `C[0xFF; R0 << 4]` |
| 503 | ET-170 | `R0 & 0x10 ? 32K(R0 >> 1) : 16K(R0)` | `C[0x7F; R0 << 4]` |
| 504 | K-3054 | `P[R0 & 2 ? 0x0F : 0x1F; R0 << 4]` | `C[R0 & 2 ? 0x7F : 0xFF; R0 << 7]` |
| 505 | 5426757A-Y2-230630 | `R0 & 1 ? (P & 0x1F) \| (R0 & 0x60) : 32K((R0 >> 2) \| (R1 << 6))` | `(C & (R1 & 1 ? 0x7F : 0xFF)) \| ((R1 << 7) & 0x100) \| (R0 & 0x80)` |
| 506 | GA-009 | `P[(R0 & 3) == 3 ? 0x1F : 0x0F; ((R0 << 5) & 0x20) \| ((R0 << 3) & 0x10)]` | `C[R0 & 3 ? 0x7F : 0xFF; ((R0 << 7) & 0x100) \| (((R0 << 7) ^ 0x80) & 0x80)]` |
| 507 | A-018 | `P[R0 & 0x20 ? 0x0F : 0x1F; R0]` | `C[R0 & 0x20 ? 0x7F : 0xFF; R0 << 3]` |
| 508 | JY-014 | `R0 & 0x80 ? P[0x1F; R0 >> 1] : R0 & 0x20 ? 32K(((R0 & 0x0F) \| ((R0 >> 2) & 0x30)) >> 1) : 16K((R0 & 0x0F) \| ((R0 >> 2) & 0x30))` | `k` |
| 509 | K-3022 | `R0 & 0x20 ? P[R0 & 0x10 ? 0x1F : 0x0F; R0 << 1] : R0 & 6 ? 32K(R0 >> 1) : 16K(R0)` | `C[R0 & 0x10 ? 0xFF : 0x7F; R0 << 4]` |
| 510 | FC-53A | `P[R0 & 0x20 ? 0x0F : 0x1F; ((R0 << 2) & 0x20) \| ((R0 >> 2) & 0x10)]` | `C[R0 & 1 ? 0xFF : 0x7F; (R0 << 6) & 0x180]` |
| 511 | 1n4148 | `P[0x0F; R0 << 4]` | `C[0xFF; R0 << 7]` |
| 511, submapper 1 |  | `P[0x0F; R0 << 4]` | `C[0x7F; R0 << 7]` |
| 566 | ET-149 | `P[R0 & 4 ? 0x0F : 0x1F; ((R0 << 4) & 0x10) \| ((R0 << 2) & 0x20) \| ((R0 << 1) & 0xC0)]` | `C[R0 & 2 ? 0x7F : 0xFF; ((R0 << 7) & 0x80) \| ((R0 << 4) & 0x700)]` |
| 567 | Top Ten Variety | `P[0x0F; R0 << 4]` | `R0 == 0x0F ? (C2 & 0x1FF) \| 0x400 : (C & 0x7F) \| ((R0 << 7) & 0x380)` |
| 568 | T-227 | `P[R0 & 0x20 ? 0x1F : 0x0F; R0 << 1]` | `C[R0 & 0x20 ? 0xFF : 0x7F; R0 << 4]` |
| 568, submapper 1 |  | `P[0x0F; (R0 & 0x20) \| ((R0 << 1) & 0x10)]` | `C[0x7F; (R0 << 3) & 0x180]` |
| 569 | 820315-C | `P[0x0F; R0 << 4]` | `R0 & 4 ? C2[0x1FF; R0 << 7] : C[R0 & 2 ? 0xFF : 0x7F; R0 << 7]` |
| 572 | F-648 | `P[0x1F; R0 << 5]` | `C[0x7F; R0 << 7]` |
| 578 | 910610 | `P[(R0 & 6) == 6 ? 0x1F : 0x0F; R0 << 4]` | `C[(R0 & 6) == 6 ? 0xFF : 0x7F; R0 << 7]` |
| 596 | FC-49 | `P[R0 & 4 ? 0x1F : 0x0F; R0 << 4]` | `C[0x7F; R0 << 7]` |
| 597 | GN-27 | `P[0x0F; R0 << 4]` | `C[R0 & 1 ? 0xFF : 0x7F; ((R0 << 6) & 0x80) \| ((R0 & 2) == 0 ? (R0 << 8) & 0x100 : 0)]` |
| 616 | K-3044 | `P[0x0F; R0 << 4]` | `C[0x7F; R0 << 7]` |
| 618 | FC 4-in-1 (NS32) | `R0 & 2 ? (P & 0x0F) \| ((R0 >> 1) & 0x20) \| ((R0 << 2) & 0x10) : 32K(((R0 >> 3) & 8) \| (R0 & 4) \| ((R0 << 1) & 2) \| ((R0 >> 4) & 1))` | `R0 & 0x80 ? (C2 & 0x1FF) \| 0x200 : C \| ((R0 << 6) & 0x100)` |
| 618, submapper 1 |  | `(P & 0x0F) \| (R0 << 4)` | `R0 & 0x80 ? (C2 & 0x1FF) \| 0x200 : C \| ((R0 << 7) & 0x100)` |
| 618, submapper 2 |  | `R1 & 4 ? 32K(((R0 << 1) & 0x0E) \| ((R0 >> 4) & 1)) : (P & 0x0F) \| ((R0 << 3) & 0x30)` | `C[R1 & 4 ? 0xFF : R0 & 0x80 ? 0x3F : 0x7F; ((R0 << 5) & 0x100) \| ((R0 << 1) & 0x80) \| ((R0 >> 1) & 0x40)]` |
| 620 | 4782/820226 | `R0 & 0x40 ? 16K(((R0 >> 3) & 0x0E) \| (R0 >> 7)) : 32K((R0 >> 4) & 7)` | `(C & 0x7F) \| ((R0 << 1) & 0x80)` |
| 629 | Rinco 12-in-1 | `R0 & 0x40 ? 32K(R0 >> 4) : P & 0x0F` | `(C & 0x7F) \| ((R0 << 1) & 0x80)` |
| 630 | 200-in-1 | `P[0x0F; R0 << 3]` | `C[0x7F; R0 << 6]` |
| 631 | YS4IN1 | `(P & 0x0F) \| ((R0 >> 2) & 0x30)` | `C[R0 & 0x10 ? 0xFF : R0 & 0x20 ? 0x3F : 0x7F; ((R0 << 7) & 0x180) \| ((R0 << 1) & 0x40)]` |

Some give the MMC3 fewer of the CPU's lines for games of another board, and then `P` is the following, where `own(s)` is the MMC3's
page in slot `s`:

| Mapper | `P` |
|---|---|
| 504 | `(R0 & 0x0B) == 3 ? (own(s & 1) & 0x3E) \| (s & 1) : own(s)` |
| 511 | `R0 & 4 ? R0 & 2 ? (own(s & 1) & 0x3E) \| (s & 1) : (own(s & 1) & 0x3C) \| s : own(s)` |
| 567 | `R0 == 8 ? (own(s & 1) & 0x3C) \| s : own(s)` |
| 568 | `R0 & 2 ? R0 & 1 ? (own(0) & 0x3C) \| s : (own(0) & 0x3E) \| (s & 1) : own(s)` |
| 569 | `R0 & 8 ? (own(0) & 0x3C) \| s : own(s)` |
| 597 | `R0 & 4 ? R0 & 0x10 ? (own(0) & 0x3E) \| (s & 1) : (own(0) & 0x3C) \| s : own(s)` |
| 630 | `R0 & 8 ? (own(s & 1) & 0x3C) \| s : R0 & 4 ? (own(s & 1) & 0x3C) \| ((R0 << 1) & 2) \| (s & 1) : own(s)` |

- `R0` is the lower byte of the address of a write to `$6000-$7FFF`, but for these: 507, 508, 510, 578, 596, 620 and 631 take the
  data; 484 takes the data of a write to `$5000-$5FFF`; 475 takes the data, and the address in its other half; 629 takes bits 4 and
  5 of the data. 478 has the address in `R0` and the data in `R1`, and 618 the reverse. 505 has the address in both, its lower byte
  turned by `$1C`. 620 hears `$4020-$7FFF` with A8 high, and 578 also a write to `$8000-$FFFF` with A1 high, which its MMC3 doesn't
  get.
- 480, submapper 2: while bit 4 or 5 of `R0` is set, a write goes to `R1`: `A >> 4` with A8 high, or else D0 and D4 in bits 1 and 0.
  478 hears `$6000` only while bit 5 or 6 of `R1` is set. With bit 7 clear a write to `$8000-$FFFF` doesn't reach its MMC3 but
  puts D0 and D1 on lines 3 and 4 of its six CHR banks.
- The MMC3 lets the writes through with its RAM controls. 567, 569, 597, 616, 618, 629, 630 and 631 need `$A001` to have the RAM on
  and not protected, and the others not protected. 475, 478, 480 and 484, and 620 below `$6000`, always take them. The MMC3's RAM is
  on at power-on here, and off there.
- `R0` at power-on is 0 but `$FE` on 505, `$0F` on 508, `$C2` on 618 (`$C3` with submapper 1, 0 with submapper 2) and `$40` on 620.
  `R1` is 0 but `$F0` on 478, 3 on 480 and 1 on 618.
- Locked until a reset: 509 by bit 5, 510 by anything but 0, 572 and 596 by bit 3. 484 locks itself by bit 7 for good.
- One screen: 566 with bit 7 of `R0` and 618, submapper 2, with bit 3 of `R1`: the first or the second KiB by bit 7 of the MMC3's
  first CHR page. The others have the MMC3's mirroring.
- 480, submapper 1, with bit 5 and 616 with bit 2 show 8 KiB of CHR RAM instead of the ROM.
- Solder pads, open here: 490 with bit 7 and 597 with bit 5 show the ROM with A0 low, 503 with bit 5 and 511 with bit 3 with A0
  and A1 low, and 568 with bit 6 with A0 to A3 low. 505, 507 and 508 read 0 at `$6000-$7FFF`.
- 509, 510 and 596 have RAM at `$6000-$7FFF` that reads whatever `$A001` says. 484's is an MMC3's usual RAM; there it is always on.
  Elsewhere `$6000-$7FFF` is open bus.
- `tests/test_board_exp_mmc3.py` has a chain of eight writes for each. Up to 597 FCEUmm's core ran these chains (but 475's, which
  need a reset) and 832 images of random writes besides, without a difference in a bank once the MMC3's registers were written; its
  MMC3 starts with 0, 2, 4, 5, 6, 7, 0 and 1 in them. The rows of 475 and from 616 up come from a second reading of the source;
  the core ran 180 images of random writes for these, without a difference from then on either. A core has 616's CHR RAM only if
  the header declares it.

### A few plain registers (`exp_regs.rt`)

`R0` to `R7` are byte registers, `A` and `D` the address and the data of a write, and `s` is the slot of 8 KiB at `$8000-$FFFF`. `32K`,
`16K` and `UNROM` are as for the latches, `two(a, b)` is bank `a` at `$8000` and `b` at `$C000`, and `8K(p)` an 8 KiB page. CHR is
8 KiB and doesn't switch unless the table says so.

| Mapper | Name | Registers | PRG | CHR | Nametables |
|---|---|---|---|---|---|
| 181 | | `$8000-$FFFF`: `R0 = D` | `32K(0)` | Reads `$FF` with `R0 & 1` | header |
| 239 | OK-043 | `$8000-$FFFF`: `R0 = A & 0xFF` | `R0 & 4 ? 32K(R0) : 16K(R0)` | `R0` | `R0 & 0x10 ? H : V` |
| 343 | I030 | `$5000-$5FFF`: `R0 = D`; `$8000-$FFFF`: `R1 = D`, where a 0 of the ROM wins | `(R0 & 7) == 0 ? 32K(((R0 << 2) \| (R1 & 3)) << 1) : UNROM((R0 << 3) \| (R1 & 7))` | | `R0 & 8 ? H : V` |
| 343, submapper 1 | | The same | `UNROM((R0 << 3) \| (R1 & 7))` | | The same |
| 486 | KS7009 | `$8000-$9FFF`: `R[A & 7] = D` | `8K(R6)`, `8K(R7)` and the last two | 2 KiB `R0 >> 1` and `R1 >> 1`, 1 KiB `R2` to `R5` | header |
| 557 | NTDEC 2718 | `$8000-$9FFF`: the index at even addresses, `R[index & 7] = D` at odd ones | `8K(R6 & 15)`, `8K(R7 & 15)`, `8K(14)` and `8K(15)` | | `R5 & 0x20 ? H : V` |
| 587 | 3355 | `$8000-$FFFF`: `R0 = D` until its bit 7 is set, and then `R1 = D` | `R0 & 2 ? two((R0 & 0xF8) \| (R1 & 7), R0 \| 7) : R0 & 0x80 ? 32K((R0 & 0xF8) \| ((R1 & 3) << 1)) : 16K((R0 & 0xF8) \| (R1 & 7))` | | `R0 & 4 ? (R1 & 0x10 ? upper : lower) : R0 & 1 ? H : V` |
| 588 | ET-81 | `$E000-$EFFF`: `R0 = D`; `$F000-$FFFF`: `R1 = D` | `32K((R0 >> 3) & 14)`; `8K(8 \| (R1 & 7))` at `$6000` | `R0 & 15` | `R0 & 0x80 ? H : V` |
| 598 | K-3021, 3936 | `$8000-$FFFF`: `R[D >> 7] = D` | `UNROM((R1 & 0x18) \| (R0 & 7))` | | `R1 & 3`: lower, V, H, upper |
| 605 | New Star TX5, 8IN1 | `$8000-$BFFF`: `R0 = D`, `R2 = A & 0xFF`, `R3 = A >> 8`; `$C000-$FFFF`: `R1 = D` | See below | | `R0 & 1 ? H : V` |
| 609 | 63-100 | `$4020-$5FFF` with A8 high: `R0 = D` | `8K(R0)`, but bit 0 is `s & 1` with `R0 & 0x20` and bit 1 is `s & 2` with `R0 & 0x40` | | `R0 & 0x80 ? H : V` |
| 614 | New Star 9135 | `$8000-$BFFF`: `R0 = D`, `R1 = A & 0xFF`; `$C000-$FFFF`: `R2 = D` | With `q = (R0 & 0x30) \| ((R1 & 1) << 3)`: `!(R0 & 8) ? UNROM(q \| (R2 & 7)) : R0 & 0x40 ? 32K(q \| (R0 & 6)) : 16K(q \| (R2 & 7))` | | `R0 & 0x80 ? H : V` |
| 615 | LB12in1 | `$6000-$7FFF`: `R0 = D`, `R1 = A & 0xFF`; `$8000-$FFFF`: `R2 = D` | With the same `q`: `!(R0 & 8) ? 32K(q \| (R0 & 6)) : R0 & 0x20 && R1 & 1 ? two(q \| (R0 & 4) \| (R2 & 3), q \| (R0 & 4) \| 3) : UNROM(q \| (R2 & 7))` | | `R0 & 0x80 ? H : V` |
| 640 | N6-H/D+RAM | `$8000-$BFFF`: `R0 = D` with A8 low, `R1 = D` with A8 high; `$6000-$7FFF` and `$C000-$FFFF`: bits 0-2 of `R0` | `!(R1 & 8) ? two(R0, R0 \| 7) : R1 & 4 ? 16K(R0) : 32K(R0)` | | `R1 & 1 ? H : V` |

- 605, with `q = (R2 >> 3) & 0x18`: `!(R3 & 1) ? 32K(q | R1)`, or else `R2 & 0x20 ? UNROM(q | (R1 & 7))`, or else, for games of 64 KiB,
  `two(q | (R1 & 7), q | (R1 & 4) | 3)`.
- 640 has four bytes of RAM at `$5000-$5FFF`, by A0 and A1. A reset leaves them, and clears the registers of all but 181, 486 and
  557, which have nothing that notices one.
- The wiki has one sentence on 343, of a multicart of four games that go by resets. FCEUmm has another board under that number, with
  a register at `$5000`, and Mesen's older core has a third. `ratnes` follows FCEUmm.
- 557 is a Namco 108 with 8 KiB of RAM and one bank of CHR RAM, where line 5 of the last KiB's bank turns the nametables. Its
  registers end at `$9FFF`, as on mapper 206; Mesen's old core has them up to `$FFFF`.
- `R7` starts with 1 on 486 and 557, and all else with 0.
- `tests/test_board_exp_regs.py` has a chain of writes for each, whose values come from a second reading of FCEUmm's source.
  FCEUmm's core, that reading and `ratnes` showed the same banks in 524 images of random writes.

### An MMC1 with a register beside it (`exp_mmc1.rt`)

`P` is the 16 KiB bank that the MMC1 has on its lines for a half of `$8000-$FFFF`, and `C` its 4 KiB page for a pattern table. `R` is
the register beside it, or on 483 and 613 the number of resets; `A` and `D` are the address and the data of a write. `32K(b)` and
`16K(b)` are a 32 KiB bank and a 16 KiB bank that is seen twice, both without the MMC1.

| Mapper | Name | Register | PRG | CHR |
|---|---|---|---|---|
| 483 | 3927 | None: a reset goes to the next of seven games | 0 to 2: `R << 3 \| P & 7`; 3 to 5: `32K(9 + R)`; 6: `32K(15)` | 0 to 2: `R << 5 \| C`; 3 to 5: 8 KiB `$24 + R * 4 + (D & 3)`; 6: `$78 \| C & 7` |
| 498 | K-3011 | `A` at `$6000-$7FFF` | `R & $20`: `(R >> 1) & $20 \| R & $18 \| P & 7`; else `R & 5`: `32K(R >> 1)`; else `16K(R)` | `(R << 1) & $80 \| (R << 2) & $60 \| C` |
| 499 | FC-41 | The same, until bit 3 is set | `R << 3 \| P & 7` | `R << 5 \| C` |
| 546 | 03-101 | `A` at `$8000-$80FF` and `$9000-$90FF` | `R & $10`: `$10 \| P`; else `R & $20`: `32K(R >> 1)`; else `16K(R)` | 8 KiB of RAM, protected by bit 7 |
| 613 | S5668 3366 | None: resets are counted | Even: `R << 3 \| P & 7`; odd: an MMC3's, with `R << 4` above its lowest four lines | Even: `R << 5 \| C`; odd: the MMC3's, with `R << 7` above its lowest seven |
| 621 | A bootleg | The MMC1's own | `P` | `C` |
| 637 | KL003 | `A` at `$6000-$7FFF` | `R << 3 \| Q & 7` | `R << 5 \| C` |
| 638 | ET-4337 | `A` at `$6000-$7FFF` | `32K(R)` | `R << 3 \| C & 7` |

- 483's games 3 to 5 are CNROM's: `D` is the last write to `$8000-$FFFF`, the nametables have vertical mirroring, and the MMC1 hears
  nothing. The MMC1 has the nametables in all others, but for 613's odd games, where the MMC3 has them, and the interrupts.
- 546's MMC1 gets a write to its register too.
- 621's registers take all five bits at once from a write to `$6000-$7FFF`: `A & 3` is the register, and `D7` does what it does on the
  serial port, which still works. Such a write drops the bits that the port already had. FCEUmm puts the five bits through the port
  instead, so that a load that was left half done runs into it: the one difference that the comparison found.
- `Q` on 637 is `P`; or with bit 2 the lower half's `P` in both halves, whose lowest line is the half's if bit 1 is clear. Bit 3 puts
  solder pads, open here, in the place of the ROM's A0 and A1.
- 498, 499, 621, 637 and 638 have an MMC1A, whose RAM is always on. On 621 bit 4 of its PRG register has bit 3 pick the 128 KiB of
  both halves, as [the MMC1's page](https://www.nesdev.org/wiki/MMC1) says; the others don't use that line. 483 and 546 have an
  MMC1B, where the bit switches the RAM off. 613 has no RAM.
- A reset clears 498's, 499's, 546's, 637's and 638's register. The MMC1 and the MMC3 have no pin for a reset and keep theirs; FCEUmm
  clears them.
- `tests/test_board_exp_mmc1.py` has a chain of writes for each, whose values come from a second reading of FCEUmm's source. FCEUmm's
  core, that reading and `ratnes` showed the same banks in 360 images of random writes, but for 621's half-done loads, and in 16 of
  483 and 613 that ran again after each of eight resets, once the chips' registers were written.

### A VRC4 or VRC2 with something beside it (`exp_vrc.rt`)

`P` is the 8 KiB page that the chip has on its lines for slot `s` of `$8000-$FFFF`, with `$FE` and `$FF` for the two fixed ones, and `C`
its 1 KiB page for slot `k` of the pattern tables. `R` is the register beside it, and `P[m; o]`, `C[m; o]`, `32K` and `16K` are as for
the MMC3s. *Lines* are the CPU's for the chip's A0 and A1; where there are two, either will do.

| Mapper | Name | Chip | Lines | Register | PRG | CHR |
|---|---|---|---|---|---|---|
| 559 | Subor Sango II | VRC4 | A10, A11 | See below | `P & $1F`; `$C000`: `R & $1F` | `C` |
| 563 | J-2020 | VRC2 | A0, A1 | `D` at `$F018` | `P[$1F; R << 4]` | `C[$FF; R << 7]` |
| 563, any other submapper | | VRC2 | A0, A1 | The same | `P[$0F; R << 4]`, `R & 2`: `$1F` | `C[$7F; R << 7]`, `R & 2`: `$FF` |
| 565 | J-33-C | VRC2 | A3, A2 | None | `P & $1F` | `C`, of nine lines |
| 570 | 9052 | VRC4 | A0, A1 | `A` at `$5000-$5FFF` | `P[$0F; R << 4]` | `R & 3`: `$200 \| (R & 2) << 7 \| C & $FF`; else `C` |
| 571 | JC-011 | VRC4 | A2, A3; `R & $10`: A3, A2 | `A` at `$6000-$7FFF` until bit 0 is set | `R & $20`: `P[$0F; R << 1]`, `R & $10`: `$1F`; else `R & 6`: `32K(R >> 1)`; else `16K(R)` | `C[$7F; R << 4]`, `R & $10`: `$FF` |
| 571, submapper 1 | | VRC4 | The same | The same | The same, but 32 KiB only with both bits of `R & 6` | The same |
| 571, submapper 2 | | VRC4 | The same | `A` at `$7000-$7FFF` | The same, but always 32 KiB | The same |
| 617 | AD-301 | VRC4 | A0 or A2, A1 or A3 | `A` at `$6000-$7FFF` until bit 3 is set | `P[$0F; R << 4]`, `R & 4`: `$1F` | `C[$FF; R << 7]`, `R & 2`: `$7F` |
| 617, submapper 1 | | VRC4 | The same | The same | `P[$0F; R << 4]`, `R & 2`: `$1F` | `C[$FF; o]`, `R & 1`: `$7F`, with `o = (R << 8) & $100 \| (R << 6) & $80` |
| 635 | A 19-in-1 | VRC4 | A0 or A2, A1 or A3; `R & $30` of `$20`: the other way round | `A` at `$6000-$7FFF` until bit 0 is set | `Q[$0F; R << 3]`, `R & $0E` of 4: `$7F` | `E[$7F; R << 6]`, `R & $0E` of 0: `$3FF` |

- 559 has the data's upper four lines on the chip as well: from `$B000` up a write with A10 high gives it `D >> 4`. Where the chip has
  no register, `$9C00-$9FFF`, a write with A2 high says in bit 0 which page of the console's RAM the nametable `A & 3` shows, and one
  with A2 low is `R`. The chip's own mirroring does nothing.
- 563's interrupts count the falls of the PPU's A12, and come with every sixteenth, two lines of the picture. By `A & $1C` a write to
  `$F000-$FFFF` allows them and clears the count (8), stops them ($0C) or clears the count ($1C); each such write takes a pending one
  back. FCEUmm has a comment that says so and counts lines instead.
- 565's counter goes up in the 64th cycle of every 112 and interrupts when it gets to 0. By `A & $0C` a write to `$F000-$FFFF` loads it (0)
  or switches it by bit 0 (4). Switched off, it takes a pending interrupt back.
- On 635 one game has the last 128 KiB of the PRG ROM for its second half and another those of the CHR ROM. `Q` is
  `P & $0F` with `$70` if bit 4 of `P` is set and `$20` if not, and `E` is `C & $7F` with `$380` if bit 7 of `C` is set.
- A VRC4 switches its RAM off with bit 0 of `$9002`, but not a chip of 8 KiB. 571 has 2 KiB: its register is off with them.
- A reset clears the register, but on 559 and 565. The chip has no pin for a reset and keeps what it has; FCEUmm clears it on 563 and 570.
- The chip is `vrc24.rt`'s, which answers for the mirroring at `$9001` as well as at `$9000`, and whose CHR registers start with 0.
  FCEUmm's ignores `$9001`, and its CHR registers start with 0 to 7.
- `tests/test_board_exp_vrc.py` has a chain of writes for each, whose values come from a second reading of FCEUmm's source. FCEUmm's
  core and that reading showed the same banks in 256 images of random writes, and so did `ratnes`, but for these two differences. The
  interrupts of 563 and 565 were not compared.

### Boards with a register for each bank (`exp_lone.rt`), and one with a serial EEPROM (`fcg.rt`)

| Mapper | Name | Where it is from |
|---|---|---|
| 84 | PC-SMB2J, a cartridge that the emulator fwNES ran | [The wiki's page](https://www.nesdev.org/wiki/INES_Mapper_084), whose registers were found by running images in fwNES |
| 100 | Games changed to run in the emulator Nesticle, whose MMC3 has a register for each bank | [The wiki's page](https://www.nesdev.org/wiki/INES_Mapper_100) |
| 171 | Kaiser KS-7058, as other emulators have it | Mesen |
| 186 | [Study Box](https://www.nesdev.org/wiki/Fukutake_Study_Box), a tape drive for lessons | The registers and memories from that page; what they answer without a tape from Mesen and FCEUmm |
| 413 | Super Russian Roulette | FCEUmm |
| 636 | A cartridge with a speech chip | FCEUmm |

- 84 has 8 KiB of PRG ROM by each of `$8000-$8003`, 1 KiB of CHR by each of `$A000-$A007`, and its mirroring by bit 0 of `$D000`, where
  1 for horizontal is a guess. It has interrupts by `$C002`, `$C003` and `$E000`, but the page doesn't know how they count, so there are none here.
- 100: on an MMC3 bits 6 and 7 of `$8000` turn all banks round. Here they only say where the next write of `$8001` goes, so that all eight
  pages of CHR and three of PRG can be chosen. The rest is an MMC3, and the image's trainer is at `$7000`.
- 171 has two 4 KiB banks of CHR, written at `$F000` and `$F080` of the addresses that `$F080` masks. [The wiki](https://www.nesdev.org/wiki/INES_Mapper_171)
  has since given the number to a computer (which isn't here), calls the KS-7058 a clone of the MMC1 (submapper 7 of mapper 1) and has a
  copy of it with two plain registers as 122. An image with the old number runs in other emulators with these two registers.
- 186 has 32 KiB of RAM by bits 6 and 7 of `$4200` at `$6000-$7FFF`, 16 KiB by bits 0 and 1 at `$5000-$5FFF`, whose first page is at `$4400-$4FFF`
  too, 16 KiB of ROM by `$4201` at `$8000`, and four nametables. **There is no tape**: no byte comes, nothing interrupts, and the drive
  takes every bit of a command and does nothing. An image of the machine's own ROM is all that can run.
- 413 has 8 KiB of PRG ROM by registers 0 to 2 at `$6000`, `$8000` and `$A000`, fixed ones at `$5000`, `$D000` and `$E000`, 4 KiB of CHR by register 3
  at `$0000` and the last but two at `$1000`; a write to `$E000-$FFFF` has the register in its upper two bits. Its counter is the MMC3's, with
  the four registers at `$8000`, `$9000`, `$A000` and `$B000`. Reads of `$C000-$CFFF` give the byte of the image's miscellaneous ROM at a place that is
  shifted in through D7 of `$C000` and moves on after each read if bit 1 of `$D000` is set. FCEUmm doesn't move it on twice within six
  cycles; here every read counts.
- 636 has 32 KiB of PRG ROM by bits 1 to 4 and 7 of a write to `$8000-$FFFF`. A write to `$6000-$7FFF` drives a 24C02, the clock with bit 2 and the data
  with bit 0, and a read has the chip's answer in bit 0. The chip here is the X24C02 of [Bandai's boards](#bandais-boards-and-their-serial-eeproms-cratescartsrcboardfcgrt-fcg_serialrt),
  which lets its line go high when it has nothing to say; FCEUmm's holds it low until it is first asked. Nobody knows what the speech chip does.
- FCEUmm's core and `ratnes` showed the same banks in 20 images of random writes for 636 and 28 for 413, and in 12 for 186, but for what is on the
  Study Box's page and not in FCEUmm: the RAM at `$5000` and the four nametables. No emulator at hand runs 84 or 100.
  `tests/test_board_exp_lone.py` and `tests/test_board_fcg.py` check all six.

### Multicarts that imitate other boards (`exp_host.rt`, `guise.rt`)

| Mapper | Name | Where it is from |
|---|---|---|
| 446 | Mindkids' SMD172B_FPGA | [The wiki's page](https://www.nesdev.org/wiki/NES_2.0_Mapper_446) for the registers and most boards; FCEUmm for submappers 0 and 4 and for what the page leaves open |
| 468 | BlazePro's multicarts | [The wiki's page](https://www.nesdev.org/wiki/NES_2.0_Mapper_468) for the list of boards; FCEUmm for the registers |

The logic chip of such a cartridge takes the part of the board of the game that is chosen: an MMC1, an MMC3, a VRC6. `guise.rt` has 36 of them. Where
`ratnes` has the chip already (MMC1, MMC2, MMC3, MMC4, MMC6, FME-7, VRC2, VRC4), the imitation is that chip, with the widths of its registers.
The VRC1, VRC3, VRC6, VRC7, H3001 and the others are written again there, without their sound, which nobody says that the multicarts have.

- 446 chooses with bits 0 to 4 of `$5000`; bit 7 puts the board on and closes all of `$5000-$5FFF` until a reset. `$5001` and `$5002` are the lines above a
  game, `$5003` the mask that says which lines are its own (inverted in submapper 2), `$5004` its mirroring and the size of its CHR, bit 2 of
  `$5005` protects the CHR RAM, bits 0 and 1 choose a page of the PRG RAM, and `$5006` is the outer bank of CHR.
- The page and FCEUmm differ on 446 in three places. `$08` of submapper 2 is a GNROM on the page and an SUROM in FCEUmm, and `$10` is a VRC6 with
  exchanged lines (mapper 26) on the page and with straight ones (mapper 24) in FCEUmm; `ratnes` has FCEUmm's, which runs the images. The mask
  holds for every board here, as on the page, where FCEUmm lays the outer bank over all lines of a BNROM, a CNROM and Konami's latch.
- 446's ROM is a flash chip, and writes to it do nothing here.
- 468 chooses with the upper half of `$5700`, whose other bits are the size of the game and its mirroring; `$5701`, `$5601` and, in submapper 1, `$5702` are
  the lines above it. Submapper 0 has a serial chip at `$5301` and submapper 1 at `$5601`: 16 bytes, which answers a write with one of 512
  numbers. One multicart looks its games up in that table. What the bytes hold isn't saved with `--save-ram`.
- In 468's Nanjing board each half of the screen can have its own 4 KiB of CHR RAM. Here the PPU's A9 chooses when A13 rises, as on
  [mapper 163](https://www.nesdev.org/wiki/INES_Mapper_163); FCEUmm changes it at scanlines 128 and 240.
- `tests/expected/board-exp-host.txt` has random writes for 91 choices of a board and the banks after them, and FCEUmm's core has the same banks at
  each look. The core differs from `ratnes` where a game writes bits that the real chip doesn't have (a VRC4 has five for a PRG
  bank), where a VRC4 gets `$9001`, which changes the mirroring here, where a chip has switched its RAM off, and in a guise of an MMC3 with
  mapper 189's register, which takes the address for the data when the write is at `$6000-$7FFF`.
- Not compared with anything: the interrupts, and `$07`, `$0D`, `$0F` and `$10` of 446's submapper 2, which only the page has.

### Consoles whose CPU and PPU share one address space (`exp_onebus.rt`, `exp_onebus_write.rt`)

Plug-and-play games have the NES on one chip, which VR Technology's VT02 began, and that chip has a cartridge's bank registers in itself.
An image of such a game needs that console, not a board. `ratnes` has the part that games written for a VT02 use.

| Mapper | Name | Where it is from |
|---|---|---|
| 256 | The console by itself; the submappers exchange the bank registers | The wiki's pages for its [registers](https://www.nesdev.org/wiki/VT02%2B_Registers), its [PRG](https://www.nesdev.org/wiki/VT02%2B_PRG-ROM_Bankswitching) and [CHR banks](https://www.nesdev.org/wiki/VT02%2B_CHR-ROM_Bankswitching) and [the mapper](https://www.nesdev.org/wiki/NES_2.0_Mapper_256); FCEUmm for submapper 5 |
| 270 | With outer banks of 16 MiB, by `$412C` | [The wiki's page](https://www.nesdev.org/wiki/NES_2.0_Mapper_270); FCEUmm for how each submapper wires them |
| 408 | Konami's *Arcade Advanced*: 16 MiB by `$4139` or, with a serial ROM, by `$410F` | [The wiki's page](https://www.nesdev.org/wiki/NES_2.0_Mapper_408); FCEUmm for the MMC1, the UNROM and the serial ROM |
| 419 | Taikee TK-8007 with [three-bit ADPCM](#nanjing-and-taikee-speech) and 256's register permutations | [Mapper 419](https://www.nesdev.org/wiki/NES_2.0_Mapper_419) |
| 436 | ZLX-08 | [The wiki's page](https://www.nesdev.org/wiki/NES_2.0_Mapper_436); FCEUmm for submapper 1 |

- The registers are an MMC3's twice over: at `$8000-$FFFF`, unless bit 3 of `$410B` turns those off, and at `$2012-$2017` (CHR) and
  `$4101-$4108` (interrupts, bank select, mirroring, PRG). `$410A`, `$410B`, `$4100`, `$2018` and `$201A` add more lines above the banks. The MMC3 here
  is the [revision](https://www.nesdev.org/wiki/MMC3#IRQ_Specifics) that interrupts when its counter becomes 0, and not each time that it is 0.
- A NES has its PPU's registers again at `$2010-$201F`. For these mappers the console (`crates/nes/src/vt.rt`) keeps writes there from the PPU
  and hands them to the board at `$4F10-$4F1F`, which is where `cartcheck` has them.
- Without CHR ROM the PPU sees the PRG ROM (`one_space`).
- With bit 7 of `$410B` the timer counts lines instead of rises of A12. Here the third read in a row of one nametable address is a line, as for the MMC5.
- 270 has CHR RAM by `$4242`, and 408 by bit 3 of `$4100`. 408's `$410B` can also put an MMC1 or a UNROM at `$8000-$FFFF`. Its serial ROM is
  the image's miscellaneous ROM: after the command `$20`, `$4139` shows its bits one by one.
- The [wiki](https://www.nesdev.org/wiki/VT02%2B_Registers) leaves bit 0 of `$4101` in place, which FCEUmm clears; here it stays. The wiki's row for submapper 5 of 256 leaves two
  banks without a register, so here it has the order that FCEUmm gives it, which is submapper 1's at `$2012-$2017`. A write to `$4102` clears the counter here, and in FCEUmm it only reloads it.
- **Not here:** the VT03's pictures with 16 colours and its longer CHR addresses, the second half of the sound chip and its samples,
  the DMA's other targets (`$4034`), the RS-232 port, light guns, and video RAM as CHR RAM. A game that needs one of these will look
  or sound wrong. Submappers 10 to 15, whose CPU has exchanged bits in its opcodes, are refused.
- FCEUmm's core and `ratnes` showed the same banks and mirroring in 108 images of random writes of 2 MiB and in 72 of 32 MiB, for every submapper.
  The programs in them ran on both whole consoles. `tests/expected/board-exp-onebus.txt` has 36 of these runs. Not compared: the interrupts, the serial ROM.

## Resets

Most boards do not notice a reset: they keep their registers, and the game's reset handler sets them.
What 44 and 254 do no source says (`UNPINNED`: they keep them). These do, in `Cart::reset`:

| Mapper | Hears it by | What it does |
|---|---|---|
| [37](https://www.nesdev.org/wiki/INES_Mapper_037), [105](https://www.nesdev.org/wiki/INES_Mapper_105) | The lockout chip, so only on a front loader (`--reset-wiring front-loader`) | Clears the outer bank; locks the first 32 KiB of PRG in again |
| [45](https://www.nesdev.org/wiki/INES_Mapper_045) (and [251](https://www.nesdev.org/wiki/INES_Mapper_251)), [410](https://www.nesdev.org/wiki/NES_2.0_Mapper_410), [52](https://www.nesdev.org/wiki/INES_Mapper_052) | Any reset | Clears the outer registers and the lock |
| [15](https://www.nesdev.org/wiki/INES_Mapper_015), [41](https://www.nesdev.org/wiki/INES_Mapper_041), [59](https://www.nesdev.org/wiki/INES_Mapper_059), [226](https://www.nesdev.org/wiki/INES_Mapper_226), [227](https://www.nesdev.org/wiki/INES_Mapper_227), [228](https://www.nesdev.org/wiki/INES_Mapper_228), [234](https://www.nesdev.org/wiki/INES_Mapper_234), [242](https://www.nesdev.org/wiki/INES_Mapper_242) | Any reset | Clears every latch, and with it the locks of 59 and 234. For 228 the wiki says only that its games expect it |
| [235](https://www.nesdev.org/wiki/INES_Mapper_235), [237](https://www.nesdev.org/wiki/INES_Mapper_237), [274](https://www.nesdev.org/wiki/NES_2.0_Mapper_274), [301](https://www.nesdev.org/wiki/NES_2.0_Mapper_301), [310](https://www.nesdev.org/wiki/NES_2.0_Mapper_310), [332](https://www.nesdev.org/wiki/NES_2.0_Mapper_332), [375](https://www.nesdev.org/wiki/NES_2.0_Mapper_375), [380](https://www.nesdev.org/wiki/NES_2.0_Mapper_380), [435](https://www.nesdev.org/wiki/NES_2.0_Mapper_435), [439](https://www.nesdev.org/wiki/NES_2.0_Mapper_439), [449](https://www.nesdev.org/wiki/NES_2.0_Mapper_449) | Any reset | Clears every register, and with them the locks of 237, 375 and 439 |
| [126](https://www.nesdev.org/wiki/INES_Mapper_126), [134](https://www.nesdev.org/wiki/INES_Mapper_134), [372](https://www.nesdev.org/wiki/NES_2.0_Mapper_372), [373](https://www.nesdev.org/wiki/NES_2.0_Mapper_373), [401](https://www.nesdev.org/wiki/NES_2.0_Mapper_401), [412](https://www.nesdev.org/wiki/NES_2.0_Mapper_412), [422](https://www.nesdev.org/wiki/NES_2.0_Mapper_422), [457](https://www.nesdev.org/wiki/NES_2.0_Mapper_457), [458](https://www.nesdev.org/wiki/NES_2.0_Mapper_458), [460](https://www.nesdev.org/wiki/NES_2.0_Mapper_460), [534](https://www.nesdev.org/wiki/NES_2.0_Mapper_534) | Any reset | Clears the outer registers and their locks, but not the MMC3 |
| [353](https://www.nesdev.org/wiki/NES_2.0_Mapper_353), [456](https://www.nesdev.org/wiki/NES_2.0_Mapper_456) | Any reset | Clears the outer bank, but not the MMC3 |
| [175](https://www.nesdev.org/wiki/INES_Mapper_175) | Any reset | Shows the first game |
| [5](https://www.nesdev.org/wiki/MMC5) | Any reset, since M2 stops | PRG mode 3 with the last bank at `$E000`, PRG RAM locked, ExRAM mode 3, `$5130`, `$5200` and `$5201` 0, the line interrupt off; the other registers stay |
| [377](https://www.nesdev.org/wiki/NES_2.0_Mapper_377), [420](https://www.nesdev.org/wiki/NES_2.0_Mapper_420), [428](https://www.nesdev.org/wiki/NES_2.0_Mapper_428), 500, 501, 502 | Any reset | Clears the outer registers and the lock, but not the MMC3 or the game's latch (`UNPINNED`) |
| [215](https://www.nesdev.org/wiki/INES_Mapper_215) | Any reset | Shows the last outer bank again; the mode and the scrambling stay |
| [268](https://www.nesdev.org/wiki/NES_2.0_Mapper_268) | Any reset | Clears the six outer registers and their locks; the MMC3 stays |
| [324](https://www.nesdev.org/wiki/NES_2.0_Mapper_324), [470](https://www.nesdev.org/wiki/NES_2.0_Mapper_470) | Any reset | Clears the outer bank, and 324's lock, but not the game's bank |
| [313](https://www.nesdev.org/wiki/NES_2.0_Mapper_313) | Any reset | Shows the next game |
| [60](https://www.nesdev.org/wiki/INES_Mapper_060), [230](https://www.nesdev.org/wiki/INES_Mapper_230), [381](https://www.nesdev.org/wiki/NES_2.0_Mapper_381) | Any reset | Shows the next game; changes to the other chip; changes to the other half |
| [162](https://www.nesdev.org/wiki/INES_Mapper_162), [163](https://www.nesdev.org/wiki/INES_Mapper_163), [164](https://www.nesdev.org/wiki/INES_Mapper_164), [558](https://www.nesdev.org/wiki/NES_2.0_Mapper_558), [257](https://www.nesdev.org/wiki/NES_2.0_Mapper_257), [371](https://www.nesdev.org/wiki/NES_2.0_Mapper_371) | Any reset | Gives the registers what they have at power-on |
| [323](https://www.nesdev.org/wiki/NES_2.0_Mapper_323) | Any reset | Clears the outer bank and the lock, but not the MMC1 |
| [374](https://www.nesdev.org/wiki/NES_2.0_Mapper_374) | Any reset | Shows the next game |
| [51](https://www.nesdev.org/wiki/INES_Mapper_051) | Any reset | Shows the menu; submapper 0 keeps the mirroring |
| [354](https://www.nesdev.org/wiki/NES_2.0_Mapper_354) | Any reset | Clears the latch |
| [280](https://www.nesdev.org/wiki/NES_2.0_Mapper_280) | Any reset | Clears the latch and changes to the other ROM |
| [472](https://www.nesdev.org/wiki/NES_2.0_Mapper_472) | Any reset | Shows the menu (`UNPINNED`) |
| [352](https://www.nesdev.org/wiki/NES_2.0_Mapper_352) | Any reset | The next game. `UNPINNED`: that they come in the image's order |
| [116](https://www.nesdev.org/wiki/INES_Mapper_116), submapper 3 | Any reset | Shows the next game, with the MMC3 in place |
| [269](https://www.nesdev.org/wiki/NES_2.0_Mapper_269), [356](https://www.nesdev.org/wiki/NES_2.0_Mapper_356) | Any reset | As at power-on (269: `UNPINNED`) |
| [351](https://www.nesdev.org/wiki/NES_2.0_Mapper_351) | Any reset | Clears the registers |
| [394](https://www.nesdev.org/wiki/NES_2.0_Mapper_394) | Any reset | As at power-on (`UNPINNED`) |
| [556](https://www.nesdev.org/wiki/NES_2.0_Mapper_556) | Any reset | As at power-on (`UNPINNED`) |
| [560](https://www.nesdev.org/wiki/NES_2.0_Mapper_560), submapper 1 | Any reset | Shows mode 1 |
| 459 to 639, the [experimental](#experimental-boards-cratescartsrcboardexprt) latches | Any reset | As at power-on, but 462 keeps its latch, and 612 shows the next 128 KiB (`UNPINNED`) |
| 475 to 631, the [experimental](#an-mmc3-with-a-register-beside-it-exp_mmc3rt) MMC3s | Any reset | The register beside it as at power-on, but 484 keeps its own, and 475 and 629 show their other half; the MMC3 stays, where FCEUmm clears it (`UNPINNED`) |
| 181 to 640, the [experimental](#a-few-plain-registers-exp_regsrt) boards with plain registers | Any reset | The registers are 0 again, but 181, 486 and 557 keep theirs, and 640 its four bytes (`UNPINNED`) |
| 483, 498, 499, 546, 613, 637, 638, the [experimental](#an-mmc1-with-a-register-beside-it-exp_mmc1rt) boards with an MMC1 | Any reset | 483 and 613 go to the next game, and the others' register is 0 again; the MMC1 and the MMC3 keep theirs (`UNPINNED`) |
| 563, 570, 571, 617, 635, the [experimental](#a-vrc4-or-vrc2-with-something-beside-it-exp_vrcrt) boards with a VRC | Any reset | The register beside the chip is 0 again, and 563's interrupts are off; the chip keeps what it has (`UNPINNED`) |
| 446, 468, the [experimental](#multicarts-that-imitate-other-boards-exp_hostrt-guisert) multicarts that imitate other boards | Any reset | As at power-on: 446 shows its menu; 468's serial chip keeps its bytes (`UNPINNED`) |
| 256, 270, 408, 419, 436, the [experimental](#consoles-whose-cpu-and-ppu-share-one-address-space-exp_onebusrt-exp_onebus_writert) consoles on one chip | Any reset | As at power-on (`UNPINNED`) |
| [342](https://www.nesdev.org/wiki/NES_2.0_Mapper_342) | Never | The chip has no reset line; its registers, and the lock, stay |
| [355](https://www.nesdev.org/wiki/NES_2.0_Mapper_355) | Never | The chip's `/MCLR` has [only a resistor](https://forums.nesdev.org/viewtopic.php?p=222580#p222580) |
| [20](https://www.nesdev.org/wiki/INES_Mapper_020) | Any reset | Nothing by itself; Nintendo's program writes 0 to `$4023` as it starts. The disk stays in the drive |
| [6](https://www.nesdev.org/wiki/INES_Mapper_006), [8](https://www.nesdev.org/wiki/INES_Mapper_008), [12](https://www.nesdev.org/wiki/INES_Mapper_012) submapper 1, [17](https://www.nesdev.org/wiki/INES_Mapper_017), [561](https://www.nesdev.org/wiki/NES_2.0_Mapper_561), [562](https://www.nesdev.org/wiki/NES_2.0_Mapper_562) | Any reset | The game starts without its start-up code; memory and banks stay (`UNPINNED`: the BIOS would show its menu) |

`tests/test_board_mmc3x.py`, `tests/test_board_event.py`, `tests/test_board_multi.py`, `tests/test_board_menu.py`,
`tests/test_board_mmc3multi.py`, `tests/test_board_mmc3port.py`, `tests/test_board_mmc3clone.py`,
`tests/test_board_autochr.py`, `tests/test_board_mmc1multi.py`, `tests/test_board_lone.py`, `tests/test_board_multichip.py`, `tests/test_board_mmc3vram.py`, `tests/test_board_mmc3chip.py`, `tests/test_board_vrc5.py`, `tests/test_board_tilebank.py`, `tests/test_board_pic.py`, `tests/test_board_ramcart.py`, `tests/test_board_coolgirl.py`, `tests/test_board_fds.py`, `tests/test_board_exp.py`, `tests/test_board_exp_mmc3.py`, `tests/test_board_exp_regs.py`, `tests/test_board_exp_mmc1.py`, `tests/test_board_exp_vrc.py`, `tests/test_board_exp_lone.py`, `tests/test_board_exp_host.py` and `tests/test_reset.py` check them against the wiki. `UNPINNED`: whether 44 clears its block, which the wiki asks too; here it does not.

## Battery-backed RAM (`--save-ram FILE`)

Both `ratnes run` and `ratnes pipe` accept an opt-in `--save-ram FILE` flag to load
battery-backed NVRAM at startup (if `FILE` exists) and write it back on clean exit:

- iNES 1.0 headers with Flags 6 bit 1 set ([INES](https://www.nesdev.org/wiki/INES)) persist
  `prg_nvram` as raw bytes (typically 8 KiB, compatible with standard `.sav` files).
- NES 2.0 headers ([NES 2.0](https://www.nesdev.org/wiki/NES_2.0#PRG-RAM_Area)) persist
  `prg_nvram` followed immediately by `chr_nvram` when CHR NVRAM is declared.
- Mapper 19 images with a battery add the 128 bytes inside the Namco 163
  ([INES Mapper 019](https://www.nesdev.org/wiki/INES_Mapper_019)) at the end, whatever sizes the header gives.
- Mapper 30 images with a battery, and mapper 111 and 595 images, save the whole flash chip, as many bytes as the
  image's PRG ROM, and nothing else.
- Mapper 16 and 159 images with a battery persist their EEPROM alone, 256 and 128 bytes. Mapper 157
  images persist the Datach's own 256 bytes, then with a battery the game cartridge's 128. Mapper 164 images, and
  558 images with 512 bytes of saved RAM, persist the 512 bytes of theirs, and 529 images the 256 bytes that
  their header must declare.
- Power cycles preserve the battery-backed slices when `--save-ram` is active.
- Runs without `--save-ram` never touch save files, keeping headless runs and movie replays
  deterministic. The ROM image itself is never written.
- Refused on ROMs with no battery-backed RAM, when an existing file's length does not match
  those sizes, or alongside `--blargg`.

## The MMC5 and the PPU's reads (`mmc5_ppu.rt`)

The chip sees only the PPU's address and read lines, so it finds the lines, the tiles and the sprites by counting
reads. ratnes counts them as the chip does. The mechanism is from [a traced die](https://github.com/benboldtumd/mmc5-decap),
and it gives what people [measured at the chip's pins](https://forums.nesdev.org/viewtopic.php?t=17841). `tests/test_board_mmc5_ppu.py`
feeds the cartridge whole lines of reads and compares each byte with the descriptions.

- A line starts at the read after three of one nametable address, whatever its own address is. Line 240 ends the
  frame, and the next one is line 0 again.
- Reads 130 to 161 of a line get the sprites' CHR banks, and on line 0 also reads 2 to 4: so the third tile of
  line 0 has a wrong pattern with 8x16 sprites, as on the hardware.
- Writing `$2001` ends all substitutions, but changes neither the "in frame" flag nor the line counter nor a pending
  interrupt. The end of a frame drops a pending interrupt only if the last reads were the three equal ones. The wiki's
  text says otherwise in both cases; the [later](https://forums.nesdev.org/viewtopic.php?p=234372#p234372)
  [measurements](https://forums.nesdev.org/viewtopic.php?p=234452#p234452) and the die decide here.
- With 8x8 sprites only `$5120-$5127` count, also for `$2007`; `$5128-$512B` count again once they are written with
  8x16 sprites on.
- `$5120-$512B` keep ten bits made with the CHR mode at the time of the write.
- PRG RAM: banks 4 to 7 are open bus with one chip of 8 or 32 KiB, and a second chip with 16 or 64 KiB. An iNES 1.0
  header cannot say which it is, and gets 64 KiB, all of it saved if there is a battery.
- The split's tiles use the PPU's own row in a tile, as on every board that was sold ("CL" wiring).
- `UNPINNED`: the two bits of a CHR register that have no source in the 4 and 8 KiB modes (here 1); `$3000-$3EFF`, where
  the chip neither answers nor turns the console's RAM on (here open bus); a split scroll of 239 or more on its first line;
  the counters at power-on.
- `$4014` ends the frame, as reading `$FFFA` or `$FFFB` does: so the die shows it. In the same place it has reads of
  `$2002` with bit 7 set, which is not modelled, because that bit rises a whole line after the frame's last read.

## MMC5A

`--board-revision mmc5a` selects the [late chip](https://www.nesdev.org/wiki/MMC5#MMC5A)
for mapper 5. The normal mapper 5 path leaves these four registers on open bus.
For a PCB with one or both inputs high, see [the board choices](nondeterminism.md).
The model uses sheets 8, 26 and 27 of the [traced circuit](https://github.com/benboldtumd/mmc5-decap).

- `$520A` writes the high eight bits of a 16-bit down counter. `$5209` writes the
  low eight bits and starts a nonzero count. Both writes change the live counter.
  If the count was four, an immediate `LDA $5209` finds bit 7 set on its data cycle.
  A read clears only this IRQ. Scanline and PCM interrupts can keep the IRQ line low.
- Pins 97 (CL3) and 98 (SL3) have independent controls. `$5207` selects direction
  and function. `$5208` reads the pin levels and writes output latches. In strobe
  mode a read pulls CL3 low and a write pulls SL3 low during high M2 in
  `$5800-$5BFF`. The range has no internal storage.
- `cartcheck` accepts `mmc5a 40` to fit the chip with CL3 high and SL3 low.
  `pins 5800 r 1` samples a read at high M2 without advancing the machine.
  `tests/test_board_mmc5a.py` covers direction, strobe priority, countdown,
  IRQ sources, clocks in three regions, reset, save and restore.
- **UNPINNED on hardware** are a write of zero during a countdown, reloading
  with an interrupt still pending, unused read bits, the exact IRQ sampling
  phase, and externally driven outputs. Reset assumes that M2 stopped long
  enough to be detected. No external memory is connected to these strobes.
  The factory test mode and electrical contention are not modelled.

## Not yet supported

- **Other sound in cartridges** ([#40](https://github.com/mikolalysenko/ratnes/issues/40)): the disk system's channel in the boards that carry its games on cartridges, some of which still write to it; the speech chips and converters of the boards that say so above.
