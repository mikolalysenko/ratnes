# What hardware leaves to chance

Two consoles, or one console switched on twice, do not behave identically. ratnes never hides such
a difference behind a constant or a random number: each is a field of `PowerOn` in
[`crates/nes/src/lib.rt`](../crates/nes/src/lib.rt), and a run is a function of its ROM, its
`PowerOn` and its inputs.

## Modeled console revision

With default settings (`region = ntsc` and `PowerOn::default()`), ratnes models a
**front-loading NES-001** console:

- **CPU:** post-mid-1990 **RP2A03G** (same DMC implicit-stop behaviour as RP2A03H;
  [`DMA`](https://www.nesdev.org/wiki/DMA)). `PowerOn::default()` sets
  `unexpected_dmc_reload: true` (matching AccuracyCoin `Implicit Abort Behavior 1`); setting it to
  `false` (`power-on.unexpected-dmc-reload 0`) selects pre-mid-1990 RP2A03G and earlier revisions.
  The clock divider is NTSC 12:4 (236.25 MHz / 11). `HaltRepeat` and low-5-bit DMA register
  conflicts follow the 2A03 ([`DMA#Register_conflicts`](https://www.nesdev.org/wiki/DMA#Register_conflicts)).
- **PPU:** **RP2C02G** (NTSC). `Ppu::warmup_enabled` defaults to `true` (2C02G behaviour),
  `Ppu::oam_prerender_copy` defaults to `true` on NTSC (2C02C/E/G/H), and PNG rendering uses
  `2C02G_wiki.pal` ([`src/png.rt`](../src/png.rt)). `warming_up` clears at pre-render dot 1
  (`(261, 1)` NTSC, `(311, 1)` PAL/Dendy), matching
  [`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state) and Visual 2C02
  (`UNPINNED` on hardware test ROMs; pinned synthetically in `tests/test_warmup.py`).
- **Controllers and expansion port:** two standard 4021 shift-register controllers on
  `$4016`/`$4017` and an empty expansion port
  ([`Controller_reading`](https://www.nesdev.org/wiki/Controller_reading)). `/OE` rising-edge
  deduplication matches NES-001 and AV Famicom; the RF Famicom, Twin Famicom and Famicom Titler,
  which clock on every read cycle, are `--console famicom` (`Wires::gated` below). `$4016`/`$4017` reads return bits 7–5 from external open bus,
  bits 4–1 as `0`, and bit 0 from the controller. The lines that are open on the NES-101 (`$4016.D2`) and the
  Famicoms (`$4016.D3–D4`), and the microphone in the first Famicom's second pad, come with `--console`.
  `OUT1`/`OUT2` output latches are unmodeled; levels on `D1`–`D4` come from a device outside, in `Wires`.
- **Reset wiring:** the front loader's: `/RST` restarts the PPU at `(0, 0)` and the cartridge's
  lockout chip with the CPU (`Ppu::reset_wired`; `--reset-wiring ignored`, or `--console` with the name
  of one of the other consoles).
- **A Famicom for a few games:** [`tools/boards/famicom.txt`](../tools/boards/famicom.txt) lists 23 images by
  checksum, such as *F1 Race*, *Family Tennis* and *Magic John*. They write to the PPU at once after power-on, which
  an NES ignores and a Famicom doesn't, so on an NES 18 of them show a grey screen for ever and the others run
  differently. Without `--console` they get the first Famicom, with all that comes with it, in `run`, `pipe` and
  `serve`; `search` and `opening`, which know only the NES, refuse them. `ratnes info` prints `console: famicom`.
  No header can say this ([`NES 2.0`](https://www.nesdev.org/wiki/NES_2.0)).

Other `region` values select **PAL** (RP2A07 CPU + RP2C07 PPU, 16:5 divider) or **Dendy**
(UA6527P CPU + UA6538 PPU, 15:5 divider), subject to the caveats in the table below.

Because `PowerOn` parameters exist specifically for differences *within* or *across* revisions,
default values follow the NES-001 / RP2A03G / RP2C02G hardware above except where noted:
`ane_magic` (`$EE`) and `lxa_magic` (`$FF`) are die- and temperature-dependent values (not fixed
to one RP2A03G sample); `ram`, `alignment`, `power_on_oam`, `power_on_palette`, `power_on_vblank`,
and `power_on_sprite_overflow` default to deterministic zero/`false` values rather than random
power-up states; and `latch_decay_dots` is `UNPINNED`.


| Parameter | What varies on hardware | Default | Who needs to care |
|---|---|---|---|
| `ram` | The contents of the 2 KiB of RAM at power-on | All zero | Games that read RAM before writing it, RNG seeding, movie sync |
| `alignment` | The phase between the CPU's and the PPU's clock dividers, fixed at power-on | 0 | Anything timed to the dot: sprite 0 hit races, NMI at the edge of vblank, and the dot in which a write to `$2001`, `$2006` or `$2007` acts while the PPU renders ([the chip's own dots](semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks)) |
| `dot_offset` | Which of the dots of a CPU cycle the PPU's dots fall on. `alignment` only places the CPU within one dot (0 to 3 master clocks on NTSC); an NTSC CPU cycle is 12 master clocks, three dots, so "for a given power-up PPU events can occur on one of three relative alignments with the CPU clock they fall within" ([`PPU_frame_timing`](https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment)), and the dividers "start in random states" at power-on and reset ([`Consistent_frame_synchronization`](https://www.nesdev.org/wiki/Consistent_frame_synchronization)). ratnes defines it as the PPU's starting dot on scanline 0 at the CPU's first cycle: the PPU stands at `(0, lead)` there with `lead = clock::lead_dots(timing, dot_offset)`, which is six dots plus `dot_offset` modulo 3 on NTSC and Dendy (6 to 8) and modulo 4 on PAL; `alignment` and `get_first` are independent of it. The six dots (`clock::RELEASE_LEAD`) are the two CPU cycles by which the way from the release of `/RST` to the first instruction is longer than the seven cycles of the reset sequence: on a front loader the two chips are released together, and the page's figures for the first instruction (register writes ignored for about 29,658 cycles, the vertical blank flag first set after about 27,384) put the picture nine to ten cycles in by then ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)). The netlists of the two chips, simulated together from a common release, have the PPU 25.4, 26.1, 26.9 or 27.6 dots in at the first opcode. In those four runs (`alignment`, `dot_offset`, `get_first`) is (0, 0, 0), (3, 0, 0), (2, 2, 1) and (1, 1, 1): so a front loader may reach only four of the 24 combinations offered here, but that is one simulation without the board's own delays, and all 24 stay available. On a Famicom, whose PPU does not wait for the CPU's reset, the lead is UNPINNED. On NTSC this `lead` is the `lead` of the R1 theorem's `R1.Picture` ([optimality.md](optimality.md)), and R1 spans every value below nine; the `liftcheck` witness boots at offset 0 and refuses a movie with a non-zero `power-on.dot-offset`. That the PPU leads rather than lags, and the PAL/Dendy reduction, are modelling choices (UNPINNED). `--power-on-dot-offset N`, `.rnm` `power-on.dot-offset` | 0 | The same as `alignment`: together they give all 12 NTSC master-clock phases |
| `get_first` | Whether the CPU's first cycle is a GET or a PUT cycle, the two halves of an APU cycle: "At power-on, whether the first CPU cycle is get or put is random" ([`DMA`](https://www.nesdev.org/wiki/DMA)). `alignment` and `dot_offset` do not touch it. The parity is the phase of the APU's single clock divider: "The sequencer is clocked on every other CPU cycle, so 2 CPU cycles = 1 APU cycle" ([`APU_Frame_Counter`](https://www.nesdev.org/wiki/APU_Frame_Counter)), and the pulse, noise and DMC timers "are clocked only on every second CPU cycle" ([`APU`](https://www.nesdev.org/wiki/APU)). Every APU-clocked unit sits downstream of that divider, so a console whose divider starts in the other phase has the whole APU shifted by one CPU cycle. ratnes therefore makes `true` the power-on APU clocked once (`Apu::power_on_with_phase`, spec `apu_power_on_phase pal swapped_duty get_first`), not the power-on APU with only `odd_cycle` flipped. DMC reloads stay on GET cycles, which AccuracyCoin `DMC Reload Timing`, `Explicit DMA Abort` and `Implicit DMA Abort` pin ([semantics-apu.md](semantics-apu.md), Difference 3), and the frame counter keeps its relation to GET and PUT: a `$4017` write takes effect 3 or 4 CPU cycles later depending on the half it lands in, so the counter's phase follows the divider's. Flipping only `odd_cycle` would put DMC reloads on PUT, a state no console reaches. `false` is byte-identical to `Apu::power_on`. R1 spans both values (`R1Power.power` uses `apu_power_on_phase false false get_first`); the `liftcheck` witness boots with `false` and refuses a movie with `power-on.get-first 1`. Which phase a given console takes is random; the one-cycle shift's direction (the APU one cycle ahead rather than behind) is UNPINNED. `--power-on-get-first 0\|1`, `.rnm` `power-on.get-first` | `false` (first cycle PUT, as ratnes always did) | OAM DMA length (513 or 514 cycles), DMC DMA timing, frame IRQ timing |
| `ane_magic` | The constant that the unstable opcode ANE (`$8B`) ORs into A, which depends on the chip and its temperature | `$EE`, the value in the recorded traces (not pinned on a console) | Code that runs data as instructions, which is what arbitrary code execution does |
| `lxa_magic` | The same for LXA (`$AB`) | `$FF`, with which blargg's `instr_test-v5` passes; the recorded traces show `$EE` | The same |
| `unexpected_dmc_reload` | Whether an implicit DMC stop in the same APU cycle as a load DMA triggers an unexpected 4-cycle reload DMA ([`DMA`](https://www.nesdev.org/wiki/DMA)): post-mid-1990 RP2A03G/H do; in earlier revisions the output unit misses the byte, which waits in the buffer until the unit is due again (the netlist of the Visual 2A03; [`pinning.md`](pinning.md)). The wiki describes the second fetch only for samples of one byte. ratnes makes it for longer ones too and fetches the next byte, since the fetch starts when the buffer is empty while the channel still counts as active, and a longer sample keeps it active anyway. That is a conclusion, UNPINNED, and *Kick Master* depends on it. `run` and `pipe` take `--power-on-unexpected-dmc-reload` | `true` (post-mid-1990; matches AccuracyCoin `Implicit Abort Behavior 1`) | Cycle-exact DMC DMA code and AccuracyCoin `Implicit DMA Abort` |

The VRC7 has an oscillator of its own, whose phase and exact frequency beside the console's are left to chance too. A
program can't notice, and only the sound depends on it: a sample of the chip takes 36 CPU cycles here
([boards.md](boards.md#sound-chips-cratescartsrcboardsoundrt)).

Parameters of single chips sit beside the chip's other state and are set by its `power_on`:

| Field | What varies on hardware | Default |
|---|---|---|
| `Ppu::power_on_oam`, `Ppu::power_on_palette` | Sprite and palette memory at power-on ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)). A reset leaves both as they are; for the palette that is what the page says, but for sprite memory it has "unspecified", because its cells lose their charge while nothing refreshes them, and ratnes doesn't model that. Palette presets are defined in [`crates/ppu/src/palette.rt`](../crates/ppu/src/palette.rt) (`PowerOnPalette`) and selected via `--power-on-palette NAME` on `ratnes run`, `ratnes pipe`, and `ratnes search`, or via the optional `.rnm` header key `power-on.palette` (CLI overrides the movie header): `zero` (all zeros, default, keeps default power-on state bit-identical) or `blargg-nes` (the 32-byte table measured on blargg's NTSC NES, from `blargg_ppu_tests_2005.09.15b/source/power_up_palette.asm` and `readme.txt`: *"Reports whether initial values in palette at power-up match those that my NES has. These values are probably unique to my NES."*). | All zero (`zero`) |
| `Ppu::power_on_vblank`, `Ppu::power_on_sprite_overflow` | Initial `$2002` vertical-blank (bit 7) and sprite-overflow (bit 5) flags at power-on; undefined on hardware and often set ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)). Set via `Ppu::power_on_with_flags` or [the cold start options](#ppu-cold-start). | `false`, `false` |
| `Ppu::latch_decay_dots` | How long an undriven bit of the PPU's I/O latch holds its value. The sources differ: the readme of blargg's `ppu_open_bus` has about 600 ms, and [`PPU_registers`](https://www.nesdev.org/wiki/PPU_registers) "at least one bit in this value decays after 3ms to 30ms, faster when the PPU is warm". Here all bits last equally long | About 600 ms (UNPINNED) |
| `Ppu::warmup_enabled` | Whether the PPU ignores `$2000`/`$2001`/`$2005`/`$2006` writes until pre-render dot 1 (`(261, 1)` NTSC, `(311, 1)` PAL/Dendy) after power-on or PPU reset ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)). Selected via `--ppu-warmup on\|off` of `ratnes run` and `ratnes pipe` (default `on`; `pipe` refuses `--record` with `off`, which a movie cannot express). All standard 2C02/2C07 PPUs enforce the lockout when CPU and PPU reset together (NES-001 front-loader: cold-boot hangs ROMs such as `scrolltest/scroll.nes` that enable NMI immediately without a warm-up wait); original Famicom / Twin Famicom tie PPU `/RST` to +5V with an RC capacitor delay on CPU `/RST` so the PPU starts ~1 frame ahead (`Magic John`, `The Lord of King`), which `--console famicom`, a movie with a microphone and the games of `tools/boards/famicom.txt` choose too (UNPINNED: the wiki says that the time has not been measured); and the menu of a flash cartridge also starts a ROM with a PPU that is past it (`--ppu-warmup off`). Of the NES-101 and the AV Famicom at power-on that page says nothing, so they start as the NES-001 does. | `true` (`on`) |
| `Ppu::oam_prerender_copy` | Whether rendering starting on pre-render dot 0 with `OAMADDR >= 8` copies the 8-byte row at `OAMADDR & $F8` over `OAM[0..8]` ([`PPU_registers#OAMADDR_precautions`](https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions), [`Errata#Video`](https://www.nesdev.org/wiki/Errata#Video)): occurs on 2C02C/E/G/H (NTSC) and UA6538 (Dendy), not on 2C07 (PAL), 2C02 letterless/A/B/D, or 2C03/2C04/2C05. The same chips copy a row the other way in dot 0 of the line after the picture ([semantics-ppu.md](semantics-ppu.md#rules); UNPINNED on consoles). For the Dendy the sources disagree: the wiki says that it has this fault, and the [photographs of a UA6538](https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/umc6538.md) show the 2C07's circuit at OAM's address, and the 2C07 doesn't have it. ratnes follows the wiki; `UNPINNED`. Set with the chip (`--ppu`, next row). | `true` on NTSC/Dendy (`!forced_oam_refresh`); `false` on PAL |
| `Ppu::memories_readable`, `Ppu::skips_dot` | Which PPU of the region it is ([`PPU_variants`](https://www.nesdev.org/wiki/PPU_variants)). OAM and palette can be read back only on the 2C02G, the 2C02H and the PAL PPUs; on the others `$2004` is as a register that can only be written, and `$2007` reads the memory outside also at `$3F00-$3FFF`. The 2C03, 2C04 and 2C05 leave out no dot of an odd frame. `Ppu::set_chip` sets both, with `oam_prerender_copy`, for `Chip::Late` (`2c02g`), `Chip::Early` (`2c02e`) and `Chip::Rgb` (`2c03`). Selected via `--ppu 2c02g\|2c02e\|2c03` of `ratnes run` and `ratnes pipe` (`pipe` refuses `--record` with it, which a movie cannot express); an image for the Vs. System has the `2c03` without it ([vs-system.md](vs-system.md#the-ppu)). Not modelled: the 2C02 without a letter, A, B and D, which copy no row, and the 2C05-99 | `true`, `true` |
| `SpriteState::addr_copies` | Whether a write to `$2003`, or a switch of rendering by `$2001` with a row open, copies rows of OAM. On the 2C02G OAMADDR first takes the byte that was on the bus and then the CPU's, and each change can copy the row that is open over the next one; which rows, and whether at all, follows from the position of the clocks ([`PPU_registers#OAMADDR_precautions`](https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions); [the chip's own dots](semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks)). Selected via `--oam-addr-copies on\|off` of `ratnes run` and `ratnes pipe` (`pipe` refuses `--record` with `on`, which a movie cannot express). It is off by default, so that sprites loaded after a write to `$2003` arrive whole in every position, and always off on a 2C07 or UA6538, which holds such a write for the pixel clock ([the registers of a 2C07](semantics-ppu.md#the-registers-of-a-2c07)). With it on, blargg's `oam_stress` passes in positions 0 and 1 and fails in 2 and 3, where its readme has "this passes only for one of the four random PPU-CPU synchronizations at power/reset"; `oam_read` passes in position 1, prints one of its readme's other patterns in position 0, and shows more damage in 2 and 3 than any of them. So the rule is not exact yet. For writes to `$2003` with rendering off it gives what a console gave: "Failed tests: 67" and "67 63" of `test_ppu_read_buffer.nes`, and both results of `cpu_dummy_writes_oam.nes` ([test-roms.md](test-roms.md#two-tests-that-consoles-fail)). | `false` (`off`) |
| `Ppu::slow_rise` | Whether the CPU raises a line of the data bus so slowly that the PPU misses the bit. The registers follow the bus from M2's rise on, and the CPU's byte comes a little later ([`PPU_registers`](https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition)). In one position of the clocks a dot ends in between and sees the byte that was on the bus before. With this parameter the next position also sees a bit low that has to rise. blargg saw the fault of `$2000` [in two positions, and reliably in one](https://forums.nesdev.org/viewtopic.php?p=112424#p112424). [Another console](https://forums.nesdev.org/viewtopic.php?p=231283#p231283) showed it after 47 of 90 resets, and the faults where no bit has to rise after 20 to 25 of 90. A real console need not do the same each time; here it is always or never. Which position it is follows from lidnariq's [account](https://forums.nesdev.org/viewtopic.php?p=231289#p231289), and no test pins it. Selected via `--slow-rise on\|off` of `ratnes run` and `ratnes pipe` (`pipe` refuses `--record` with `on`). | `false` (`off`) |
| `Ppu::reset_wired` | What the console's reset reaches ([`PPU_power_up_state`](https://www.nesdev.org/wiki/PPU_power_up_state)). `true` (NES-001): it restarts the PPU at the top of the picture (`Ppu::restart_dot`), clears its registers and re-arms `warming_up = warmup_enabled`, keeping `v`, `vblank`, its memories and the counters; and it resets the lockout chip, which some cartridges listen to ([mapper 37](https://www.nesdev.org/wiki/INES_Mapper_037)). `false` (Famicom, NES-101): it reaches neither. Cartridges that notice a reset by the CPU's clock stopping do so on both ([boards.md](boards.md#resets)). Selected via `--reset-wiring front-loader\|ignored` of `ratnes run` and `ratnes pipe`; `pipe` refuses `--record` with `ignored`, which a movie cannot express. `--console nes-101\|famicom\|av-famicom` chooses `false` too | `true` (`front-loader`) |
| `Ppu::restart_dot` | Which of the dots of a CPU cycle the PPU's dots fall on after a reset that reaches it. /RST restarts the PPU's clock divider ([`PPU_pinout`](https://www.nesdev.org/wiki/PPU_pinout)), but the CPU's runs on, so a reset draws a new relation between the two, as power-on does. A game that waits for vertical blank by reading `$2002`, or counts on the length of its NMI handler, can run differently after each. Selected via `--reset-dot-offset N` of `ratnes run` and `ratnes pipe`, counted as `dot_offset` is; `pipe` refuses `--record` with it, which a movie cannot express. Mesen restarts at one fixed relation, 1 in ratnes's count, whatever its start was. Not modelled: the part of the relation below one dot, which `alignment` sets at power-on, stays the same through a reset. UNPINNED: no source says how a console's reset button is spread over the three | the power-on's `dot_offset` |
| `Nes::hold_reset` | For how long the reset button stays down. The CPU stands still meanwhile, and on a Famicom, whose reset doesn't reach the PPU, the picture goes on ([`CPU_pinout`](https://www.nesdev.org/wiki/CPU_pinout), [`PPU_pinout`](https://www.nesdev.org/wiki/PPU_pinout)), so where in the picture the game starts again is up to the hand. Selected via `--reset-hold N` of `ratnes run`, in CPU cycles after a movie's reset (default 0; a tenth of a second is about 179,000), and `hold_reset N` of `ratnes pipe`. A movie has no field for it. | 0 |
| `Wires::gated` | How the pads are clocked. On the NES-001, the NES-101 and the AV Famicom, reads of `$4016` or `$4017` in one cycle after another are one long read to a pad, which moves on by one button. On the first Famicom, the Twin Famicom and the Famicom Titler, "additional hardware outside the 2A03 only passes joypad 1 /OE and joypad 2 /OE through during one half of the clock cycle, meaning the joypad sees a clock on every single CPU read cycle" ([`DMA`](https://www.nesdev.org/wiki/DMA#Register_conflicts)). So a DMC transfer that halts the CPU on such a read costs two or three buttons there, and one on the others. Selected via `--console famicom` of `ratnes run` and `ratnes pipe`, which also leaves out the second pad's Select and Start, which [it doesn't have](https://www.nesdev.org/wiki/Standard_controller#Famicom). It is no part of a save state; a movie says it with `microphone 1`. Pinned on both kinds by a program with its author's results (`dmc_dma_start_test_v2` in `tests/test_suites_dma.py`) | `false` (`nes-001`) |
| `--console` (`src/console.rt`) | Which bits of `$4016` keep what the bus had, because nothing is on their lines: none on the NES-001, D2 on the NES-101, D3 and D4 on the Famicoms ([`Controller_reading`](https://www.nesdev.org/wiki/Controller_reading#Unconnected_data_lines_and_open_bus)). The host puts the bus's bits on the lines before each cycle (`Wires::ports`), so in a cycle that a DMA shares with a read of `$4016` it is the byte before the DMA's (UNPINNED). [allpads](https://github.com/pinobatch/allpads-nes) finds the right console for each name. | `nes-001`; `famicom` for the games of `tools/boards/famicom.txt` |
| The microphone of the first Famicom's second pad | While the second pad's Start is held (it has no such button; FCEUX uses the bit the same way), `$4016.D2` changes every 1,985 CPU cycles; otherwise it is 0. On a console it is one bit of the sound: in a voice [recorded on a Famicom](https://forums.nesdev.org/viewtopic.php?p=248866#p248866) it is 1 for about half of the time, in runs with a median of 1,804 cycles, and 0 with one of 2,419. The square wave is a stand-in (UNPINNED), and the sound that the microphone mixes into the console's own is not modelled. | silent |
| `BgState::write_latch` | With rendering off, the first location written through the octal latch by successive writes to `$2007` can receive the low address byte, the AND with the new byte, or the new byte. Use `--ppudata-latch` with `address`, `and` or `data`. See the [measured cases and limits](semantics-ppu.md). | Address |
| `BgState::attribute_feedback` | During a background attribute fetch, the first of two consecutive writes to `$2007` can leave the CPU's data connected to six scroll counters. `--attribute-feedback on` lets low bits win as in the [coupled switch simulation](semantics-ppu.md). UNPINNED on a physical console. | Off, retains the charge |
| `SpriteState::fast_carry` | A short carry from OAMADDR may reach the end latch as a write to `$2004` finishes. `--oam-carry ideal` accepts that pulse. The [estimated delay](semantics-ppu.md#end-of-oam) rejects it. UNPINNED on physical consoles. | `delayed` |
| Mappers 18, 72, 86 and 92 | [Jaleco speech](boards.md#jaleco-speech) defaults to byte offsets and a cold DAC. `--board-revision upd7756-word` takes word offsets. Append `-awake` to either `upd7756` or `upd7756-word` for an already running oscillator and biased DAC. |
| Mapper 5 | `--board-revision mmc5a` fits a [timer and two pins](boards.md#mmc5a). External levels default to 0. Add `-40` for CL3 high, `-80` for SL3 high or `-c0` for both high. The setting applies when the board releases a pin. |
| Mapper 127 | [Double Dragon II boards](boards.md) have conflicting register assignments. With `--board-revision dd2-90`, use the 90 1 11 schematic, including its CHR address order, CIRAM select lines and 4020 counter. Physical timing and matching image order are UNPINNED. | Historical Nintendulator register assignment |
| `Mmc3::revision` (`crates/cart/src/board/mmc3.rt`) | Which MMC3-family chip is on the board: Sharp MMC3B/C (`sharp-b`, IRQ on every reload to 0), Sharp MMC3A (`alt`, IRQ only on non-zero → 0 or `$C001` reload), NEC MMC3A (`nec-a`) and NEC MMC3B/C (`nec-b`), which are as `alt` except that a write to `$C001` sets bits 4 to 7 or all bits of the counter at once and not bit 7 alone (UNPINNED: only the wiki has it), Nintendo MMC6 (`mmc6`, 1 KiB internal RAM protection + Sharp IRQ), or Acclaim MC-ACC (`mc-acc`, which counts every eighth fall of A12, of any length; in thirteen of Acclaim's games, whose iNES 1.0 images don't say so). Chosen from the NES 2.0 submapper (1 = `mmc6`, 3 = `mc-acc`, 4 = `alt`, otherwise `sharp-b`) when declared, or via `ratnes run --board-revision NAME` (`sharp-b`, `alt`, `nec-a`, `nec-b`, `mmc6`, `mc-acc`). Note: `.rnm` movie headers do not yet carry this field. | `sharp-b` (the later Sharp behaviour) |
| `Apu::swapped_duty` (`crates/apu/src/lib.rt`) | Clone CPU quirk on UMC UA6527 / UA6527P / UA6540: swaps pulse duty cycles 1 (25%) and 2 (50%), leaving 0 (12.5%) and 3 (25% negated) unchanged ([`APU_Pulse`](https://www.nesdev.org/wiki/APU_Pulse), [`CPU_variants`](https://www.nesdev.org/wiki/CPU_variants)). Set via `Apu::power_on_with_swapped_duty`; not yet exposed on `nes::PowerOn`. | `false` (Ricoh 2A03 / 2A07) |
| `region` (`crates/cart/src/lib.rt`, `Nes::region`) | Console TV system and clock dividers (`ntsc`, `pal`, or `dendy`). Taken from `--region` if given, else from the movie's `region` header when the ROM header does not explicitly state one (disagreements with an explicit header are refused), else from the ROM header. PAL/Dendy PPU details marked `UNPINNED`: exact 3-dot `$2002` VBL/NMI suppression window width (enabled on both), PAL 2C07 forced OAM refresh dot parity / dot-340 edge / `$2004` read & write glitch on scanlines `265..=310`, PAL/Dendy 252×239 black border crop, and warm-up end instant at pre-render dot 1 (now matches `PPU_power_up_state` on all regions, `UNPINNED` on hardware test ROMs). A PAL 2A07 halts for DMA only in a cycle that fetches an opcode, so DMA repeats no read of a register. That was [measured on the chip's bus](https://forums.nesdev.org/viewtopic.php?p=300927) in April 2025 and is pinned by `tests/test_pal_dma_traces.py` ([pinning.md](pinning.md), "The 2A07 halts at opcodes"). Dendy `vblank_start_line` is `291` (`crates/ppu/src/timing.rt:86`, pinned by `tests/test_ppu_regions.py::test_dendy_vblank_starts_on_line_291_not_241` and at the console level by `tests/test_region_timing.py`; #27). | `ntsc` (for untagged/dirty iNES 1.0 and multi-region NES 2.0) |

Outside the console:

| Setting | What varies on hardware | Default |
|---|---|---|
| `--ntsc 0\|1\|2` (`src/ntsc.rt`) | The phase of the colour subcarrier against the picture, one of three thirds of a cycle, which is settled when the PPU starts ([`NTSC_video`](https://www.nesdev.org/wiki/NTSC_video#Color_Artifacts)). It changes only the decoded picture, never the machine | Off: `--png` writes the palette's colours |
| `--sound-filter nes\|famicom\|none` (`src/wav.rt`) | What the sound goes through after the converters. An NES has a high-pass filter at 90 Hz and a low-pass filter at 14 kHz, a Famicom only a high-pass filter at 37 Hz ([`APU_Mixer`](https://www.nesdev.org/wiki/APU_Mixer)). `none` is the plain mix of the converters' levels, for measurements. It changes only `--wav`, never the machine | What the console has (`--console`). UNPINNED for the NES-101 and the AV Famicom, which the page doesn't mention |
| `Vaus::period` (`crates/nes/src/vaus.rt`) | How many CPU cycles the Arkanoid controller's converter takes for one step, set by its own oscillator ([`Arkanoid_controller`](https://www.nesdev.org/wiki/Arkanoid_controller)) | 25 (UNPINNED), and its counter and latches start at 0 (UNPINNED). `--vaus expansion:...` plugs it into the 15-pin port of a Famicom, where its data line comes in at bit 1 of `$4017` and its button at bit 1 of `$4016` |
| `Zapper::leak`, `Zapper::hold` (`crates/nes/src/zapper.rt`), and the light that reaches the gun (`src/zapper.rt`) | How fast the light gun's sensor forgets, how long its trigger's line stays up, how large a spot it sees and how much each colour gives. Guns and televisions differ ([`Zapper`](https://www.nesdev.org/wiki/Zapper)) | Fitted together to [one console, gun and television](https://forums.nesdev.org/viewtopic.php?p=127780#p127780), measured with 45 colours; each number alone is UNPINNED. The trigger's line stays up for 148,900 cycles, 5 frames |
| `FourPads::adapter` (`crates/nes/src/fourpads.rt`), `--four-player four-score\|hori\|simple` | Which adapter brings the third and fourth controllers to the console ([`Four_player_adapters`](https://www.nesdev.org/wiki/Four_player_adapters)) | The Four Score, and with `--console famicom` the simple one. Its registers start at 0 (UNPINNED) |
| `--empty-port 1\|2` (`src/plugged.rt`) | Whether a controller is plugged into a port at all. "When no controller is connected, the corresponding status bit will report 0" ([`Standard_controller`](https://www.nesdev.org/wiki/Standard_controller)), also after the eight buttons, where a standard controller gives 1. A Famicom's controllers don't come off | A controller in both ports with no button held, also for a movie that says `none` |
| `Panel::fall` (`crates/nes/src/vs.rt`) | How many CPU cycles a coin in a Vs. System holds its contact closed: [50 to 80 ms were measured](https://forums.nesdev.org/viewtopic.php?p=127443#p127443) | 116,000, which is 65 ms |
| `Panel::patience` (`crates/nes/src/vs.rt`) | How many CPU cycles its watchdog waits for a read of `$4017`: [1.23 to 1.33 s on one board](https://forums.nesdev.org/viewtopic.php?p=127443#p127443) | 2,290,000, which is 1.28 s |

To add one: add the field with a default that matches the commonest console, add a row here with a
link to the evidence, and never read host state (time, randomness, the environment) to fill it.

## APU wiring

The [sound options](semantics-apu.md#original-famicom-apu) select the early
noise divider and feedback (`--early-noise`), frame sequencer reset wiring
(`--keep-frame-phase`) and exchanged pulse duty bits (`--swap-duty`).
Each is off by default. All three work independently on `run`, `pipe` and
`apucheck`. The region still sets clock speed. Use both of the first two on
a first-generation NTSC Famicom, or the third on a clone such as a UA6527.
See [CPU variants](https://www.nesdev.org/wiki/CPU_variants). RNM v1 recording
refuses these options.

## PPU cold start

Both `run` and `pipe` accept `--power-on-vblank` and `--power-on-sprite-overflow`.
Each sets one flag in the initial value of `$2002`. They can be used alone or with
`--power-on-ppu FILE`, a binary image of 2337 bytes. Use the same image and settings
to repeat a boot. No host randomness is sampled.

| Offset | Length | Contents |
|---:|---:|---|
| 0 | 1 | Initial PPUSTATUS bits 7 and 5. All other bits must be clear. |
| 1 | 2048 | Two physical [CIRAM pages](https://www.nesdev.org/wiki/PPU_memory_map), before cartridge mirroring. |
| 2049 | 256 | [OAM](https://www.nesdev.org/wiki/PPU_OAM) in byte order. Bits 2 through 4 of each attribute byte are discarded. |
| 2305 | 32 | [Palette](https://www.nesdev.org/wiki/PPU_palettes) at `$3F00–$3F1F`. Only six bits per color exist. The values at `$3F00/04/08/0C` supply their four aliases at `$3F10/14/18/1C`. |

The file takes precedence over a movie palette. An explicit `--power-on-palette`
takes precedence over both. A movie power event reapplies the original image from
memory. A reset or state load leaves the image alone and uses live or restored
memory. These options apply to both sides of a DualSystem. Recording refuses them,
since RNM v1 cannot describe them. The default stays zero. OAM decay and the
distribution of startup bits between consoles are unknown.

In the core, `Nes::set_power_on_picture` applies a normalized `PictureOn` before the
first cycle. [Launch.antt](../crates/nes/specs/Launch.antt) proves that this step
keeps the machine deterministic and that a second installation replaces the first.
[CPU probes](../tests/test_ppu_power_on.py) check the file layout and reads.

## Remaining parameters

Known gaps, to be turned into parameters as each part is written: per-bit decay of the open bus
latches, the PPU's alignment within a dot and the APU's alignment at reset, and CPU/APU revision
differences that ratnes currently fixes to the commonest NTSC console:
- DMC load DMA delay of 2 APU cycles (common revision, vs. 3 APU cycles on rare revisions).
- The DMC's timer after power-on and reset. Reset empties its LFSR on the RP2A03G, which puts the
  first tick 512 APU cycles later (`DMC_RESET_TIMER` in `crates/apu/src/dmc.rt`: the chip netlist's
  [`DPCM_FreqLFSR`](https://github.com/emu-russia/breaks/blob/master/HDL/APU/dpcm.v), which also
  reproduces the sixteen NTSC rates). [`CPU_power_up_state`](https://www.nesdev.org/wiki/CPU_power_up_state)
  has "0? (revision-dependent?)" for the LFSR at power and "?" after a reset, so another revision
  may keep its count through a reset. `UNPINNED` but for its parity.
- The secondary OAM address at power-on (`SpriteState::oam2_addr`, which starts at 0). Nothing sets it
  before the first rendered line, and that line copies OAM row 0 over the row it names, the same
  corruption that [turning rendering off](https://www.nesdev.org/wiki/PPU_errata) in the middle of a
  line causes. In a switch-level simulation of the [Visual 2C02](https://www.nesdev.org/wiki/Visual_2C02)
  netlist the counter came up as 3; a program that loaded OAM and then turned rendering on for the
  first time during vblank lost sprites 6 and 7 to copies of sprites 0 and 1, in all four clock
  alignments, and one that had rendered a frame before loading OAM lost nothing. With 0 the copy
  changes nothing, so ratnes never shows it. `UNPINNED`: the value on a console is not known.
- What the registers of a cartridge's chip hold at power-on. ratnes starts them at 0 unless the board's page says
  something else, and few pages do. It can show: *Megami Tensei II* fills the letters of its opening with a tile from a bank
  of the Namco 163 that it has never chosen. In bank 0 that tile has a zigzag pattern, and Mesen, which leaves the bank
  unconnected, draws other dots there. [Its page](https://www.nesdev.org/wiki/INES_Mapper_019) says only that the
  chip's sound RAM and its sound switch wake up at random. `UNPINNED`: the value on a cartridge is not known.
- Palette entries that change when rendering is turned off or on in the middle of the picture. **Not
  modelled.** The palette's address changes at once with the end of rendering; if that falls into the second
  half of a dot, while an entry is being read, cells of the newly chosen entry can take bits of the old one
  ([`PPU_signals`](https://www.nesdev.org/wiki/PPU_signals),
  [`Errata`](https://www.nesdev.org/wiki/Errata)). It needs `v & $3F00 = $3F00`, or `v & $3C00 = $3C00`
  during an attribute fetch, and one of the four clock positions. What comes out is not a rule one could
  compute: [one owner's list](https://forums.nesdev.org/viewtopic.php?p=280966#p280966) has whole entries
  copied, but also single bits, so that a colour appeared that no entry had held. On
  [another console](https://forums.nesdev.org/viewtopic.php?p=281083#p281083) other entries changed, and on
  [a third](https://forums.nesdev.org/viewtopic.php?p=274007#p274007) the fault went away while the machine
  stayed on. ratnes keeps the palette as it was written.
- Reads of the palette through `$2007`, which on some consoles return wrong bytes in one of the four clock
  positions ([`PPU_registers`](https://www.nesdev.org/wiki/PPU_registers#Reading_palette_RAM)). **Not
  modelled**: the page doesn't say what is read instead. ratnes returns the entry.
- When a PPU register is sampled within the CPU cycle. That is no parameter on NTSC: each kind of access has
  its own instant (`Timing` in `crates/nes/src/clock.rt`, `access_at` in `crates/nes/src/lib.rt`), `Moment`
  tells the PPU where in its dot M2 rises and falls and the CPU's byte arrives, and the effects follow in all
  four positions of the clocks ([pinning.md](pinning.md#the-cpus-cycle-among-the-dots),
  [semantics-ppu.md](semantics-ppu.md#the-chips-own-dots-register-effects-in-all-four-positions-of-the-clocks)).
  They agree with the 2A03 and 2C02 netlists run as one console with a console's delay between the chips. What
  differs is listed there under "Known differences". The delay is one number for all consoles here; whether
  real ones differ in it is not known. The instants of PAL consoles and the Dendy are `UNPINNED` but for the time
  from PAL's `flag_at` to the change of greyscale ([pinning.md](pinning.md#pal-and-the-dendy)). A board takes a write later, when M2 falls (`UNPINNED`, see
  [semantics-nes.md](semantics-nes.md)).
- `SH*` (`$93`/`$9B`/`$9C`/`$9E`/`$9F`) high-byte corruption formula (AND with `A & X & (H + 1)`).
- `$4016`/`$4017` open-bus upper 3 bits (bits 7–5 open bus, bits 4–0 driven).
- Whether a Dendy's CPU, which sees the end of a DMC sample one APU cycle later than an RP2A03
  ([semantics-apu.md](semantics-apu.md#the-end-of-a-sample-on-a-dendy)), also raises the DMC's interrupt later:
  [`CPU_variants`](https://www.nesdev.org/wiki/CPU_variants) only suspects it. It follows the RP2A03 here.
