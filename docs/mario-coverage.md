# Super Mario Bros. (World, NROM, NTSC) Coverage

Generated from the `--coverage` output of TASVideos publication 1715
(`smb-warps-happylee.fm2`, run for 18,400 frames to the ending) by
`tests/games_coverage.py --render-md`.

## Run summary

- Total CPU cycles: `547,958,889`
- Total instructions fetched: `176,521,402`
- Frames completed: `18,400` (lag frames: `23`)
- PPU normal frames: `9,424`, odd-frame skips: `8,975`
- `ppu.mask_or`: `0x1E`
- OAM DMAs: `18,377` (odd `9,379`, even `8,998`)
- DMC DMA reads: `0`, aborts: `0`
- `$2002` reads: `2,887,241` (halt repeats: `0`, near VBL set: `1`, near VBL clear: `458`)
- `$4015` reads: `0`
- Sprite 0 hits: `16,848`, sprite overflow sets: `239`
- 8x16 sprite cycles: `0`

## Behaviours exercised

| Category | Behaviour | Count | Pinning test(s) | Status |
| --- | --- | --- | --- | --- |
| CPU | Official 6502 opcodes (110 distinct bytes executed) | 176,521,402 | SingleStepTests `nes6502` (2,560,000 cases, `tests/test_cpu.py`), `nestest` (8,991 lines, `tests/test_nestest.py`), `blargg:instr_test-v5/official_only.nes` (pass), `blargg:instr_timing/instr_timing.nes` (pass), `blargg:instr_misc/instr_misc.nes` (pass) | pinned |
| Interrupts | Reset sequence (`$FFFC/$FFFD`) | 1 | `blargg:cpu_reset/registers.nes` (pass), `blargg:cpu_reset/ram_after_reset.nes` (pass), `nestest` (`tests/test_nestest.py`) | pinned |
| Interrupts | NMI sequence (`$FFFA/$FFFB`) and polling | 18,377 | `blargg:ppu_vbl_nmi/rom_singles/05-nmi_timing.nes` (pass), `blargg:cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes` (pass), `blargg:cpu_interrupts_v2/rom_singles/3-nmi_and_irq.nes` (pass), `accuracycoin:PPU VBlank Timing / NMI Timing` (pass) | pinned |
| Bus | Open-bus dummy reads of write-only `$4000-$4014` (indexed stores) | 7,334 | `accuracycoin:CPU Behavior / Open Bus` (pass), `blargg:instr_misc/rom_singles/04-dummy_reads_apu.nes` (pass) | pinned |
| PPU reg | `$2000` (PPUCTRL) | R 0 / W 72,907 | `blargg:ppu_vbl_nmi/rom_singles/04-nmi_control.nes` (pass), `accuracycoin:PPU VBlank Timing / NMI Control` (pass) | pinned |
| PPU reg | `$2001` (PPUMASK) | R 0 / W 36,755 | `accuracycoin:PPU Misc. / Rendering Flag Behavior` (pass) | pinned |
| PPU reg | `$2002` (PPUSTATUS) | R 2,887,241 / W 0 | `blargg:ppu_vbl_nmi/rom_singles/01-vbl_basics.nes` (pass), `accuracycoin:Sprite Evaluation / $2002 flag timing` (fail 1) | pinned but failing |
| PPU reg | `$2003` (OAMADDR) | R 0 / W 18,377 | `blargg:oam_read/oam_read.nes` (pass), `accuracycoin:PPU Misc. / Address $2004 behavior` (pass) | pinned |
| PPU reg | `$2005` (PPUSCROLL) | R 0 / W 110,338 | `accuracycoin:PPU Misc. / t Register Quirks` (pass) | pinned |
| PPU reg | `$2006` (PPUADDR) | R 0 / W 106,608 | `accuracycoin:PPU Misc. / t Register Quirks` (pass) | pinned |
| PPU reg | `$2007` (PPUDATA) | R 315 / W 181,858 | `blargg:ppu_read_buffer/test_ppu_read_buffer.nes` (pass), `blargg:ppu_open_bus/ppu_open_bus.nes` (pass) | pinned |
| PPU | Warm-up write ignoring (`$2000/$2001/$2005/$2006` in frame 0) | 1 | `tests/test_ppu.py::test_warmup_ignores_ctrl_mask_scroll_addr_until_frame_end` (no blargg/AccuracyCoin test ROM pins warm-up locking) | pinned |
| PPU | `$2002` read near VBL set (`241, 1`) | 1 | `blargg:ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes` (pass), `blargg:ppu_vbl_nmi/rom_singles/06-suppression.nes` (pass), `accuracycoin:PPU VBlank Timing / NMI Suppression` (pass) | pinned |
| PPU | `$2002` read near VBL clear (`261, 1`) | 458 | `blargg:ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes` (pass), `onscreen:vbl_nmi_timing/4.vbl_clear_timing.nes` (pass), `accuracycoin:PPU VBlank Timing / VBlank end` (pass) | pinned |
| PPU | VBL / NMI suppression by `$2002` read race | VBL 0 / NMI 1 | `blargg:ppu_vbl_nmi/rom_singles/06-suppression.nes` (pass), `accuracycoin:PPU VBlank Timing / NMI Suppression` (pass) | pinned |
| PPU | Sprite 0 hit detection and clearing | 16,848 | `onscreen:sprite_hit_tests_2005.10.05/01.basics.nes` (pass), `onscreen:sprite_hit_tests_2005.10.05/09.timing_basics.nes` (pass), `onscreen:sprite_hit_tests_2005.10.05/10.timing_order.nes` (pass), `onscreen:sprite_hit_tests_2005.10.05/11.edge_timing.nes` (pass), `accuracycoin:Sprite Evaluation / Sprite 0 Hit behavior` (pass), `accuracycoin:Sprite Evaluation / $2002 flag timing` (fail 1) | pinned but failing |
| PPU | Sprite overflow flag | 239 | `onscreen:sprite_overflow_tests/1.Basics.nes` (pass), `onscreen:sprite_overflow_tests/3.Timing.nes` (pass), `accuracycoin:Sprite Evaluation / Sprite overflow behavior` (pass) | pinned |
| PPU | Mid-frame rendering enable/disable (`$2001` bits 3–4) | on 2 / off 0 (active on 2 / off 0) | `accuracycoin:PPU Misc. / Rendering Flag Behavior` (pass) | pinned |
| PPU | Mid-rendering `$2000` writes (nametable select) | 34,983 | `accuracycoin:PPU Misc. / t Register Quirks` (pass) | pinned |
| PPU | Mid-rendering `$2005` writes (split scroll) | 34,062 (w0 17,031 / w1 17,031) | `accuracycoin:PPU Misc. / t Register Quirks` (pass) | pinned |
| PPU | NTSC odd-frame dot-340 skip | 8,975 | `blargg:ppu_vbl_nmi/rom_singles/09-even_odd_frames.nes` (pass), `blargg:ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (pass), `onscreen:vbl_nmi_timing/3.even_odd_frames.nes` (pass) | pinned |
| DMA | OAM DMA (`$4014`) on odd/even cycles | 18,377 (odd 9,379 / even 8,998) | `blargg:sprdma_and_dmc_dma/sprdma_and_dmc_dma.nes` (pass), `blargg:sprdma_and_dmc_dma/sprdma_and_dmc_dma_512.nes` (pass), `accuracycoin:Sprite Evaluation / Misaligned OAM DMA` (pass) | pinned |
| APU/IO reg | `$4000` | R 0 / W 8,819 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4001` | R 0 / W 7,649 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4002` | R 879 / W 959 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4003` | R 879 / W 879 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4004` | R 0 / W 13,794 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4005` | R 0 / W 13,451 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4006` | R 2,005 / W 2,061 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4007` | R 2,005 / W 2,005 | `blargg:apu_mixer/square.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4008` | R 0 / W 645 | `blargg:apu_mixer/triangle.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$400A` | R 783 / W 783 | `blargg:apu_mixer/triangle.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$400B` | R 783 / W 783 | `blargg:apu_mixer/triangle.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$400C` | R 0 / W 1,011 | `blargg:apu_mixer/noise.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$400E` | R 0 / W 1,009 | `blargg:apu_mixer/noise.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$400F` | R 0 / W 1,009 | `blargg:apu_mixer/noise.nes` (pass), `blargg:apu_test/rom_singles/1-len_ctr.nes` (pass) | pinned |
| APU/IO reg | `$4011` | R 0 / W 18,343 | `blargg:apu_test/rom_singles/7-dmc_basics.nes` (pass), `blargg:apu_mixer/dmc.nes` (pass) | pinned |
| APU/IO reg | `$4014` | R 0 / W 18,377 | `blargg:sprdma_and_dmc_dma/sprdma_and_dmc_dma.nes` (pass) | pinned |
| APU/IO reg | `$4015` | R 0 / W 19,068 | `blargg:apu_test/rom_singles/3-irq_flag.nes` (pass), `accuracycoin:APU Tests / APU Register Activation` (pass) | pinned |
| APU/IO reg | `$4016` | R 147,016 / W 36,754 | `accuracycoin:APU Tests / Controller Strobing` (pass), `accuracycoin:APU Tests / Controller Clocking` (pass) | pinned |
| APU/IO reg | `$4017` | R 147,016 / W 18,342 | `blargg:apu_test/rom_singles/6-irq_flag_timing.nes` (pass), `accuracycoin:APU Tests / Frame Counter 4-step` (pass), `accuracycoin:APU Tests / Frame Counter 5-step` (pass) | pinned |
| APU | Channel `pulse1` enabled via `$4015` | 18,832 | `blargg:apu_mixer/square.nes` (pass), `accuracycoin:APU Tests / Length Counter` (pass) | pinned |
| APU | Channel `pulse2` enabled via `$4015` | 18,990 | `blargg:apu_mixer/square.nes` (pass), `accuracycoin:APU Tests / Length Counter` (pass) | pinned |
| APU | Channel `triangle` enabled via `$4015` | 18,932 | `blargg:apu_mixer/triangle.nes` (pass), `accuracycoin:APU Tests / Length Counter` (pass) | pinned |
| APU | Channel `noise` enabled via `$4015` | 19,033 | `blargg:apu_mixer/noise.nes` (pass), `accuracycoin:APU Tests / Length Counter` (pass) | pinned |
| APU | Frame counter 5-step mode | IRQ on 0 / off 18,342 | `accuracycoin:APU Tests / Frame Counter 5-step` (pass), `onscreen:blargg_apu_2005.07.30/06.len_timing_mode1.nes` (pass) | pinned |
| APU | Frame IRQ enabled / asserted | en writes 0 / asserted 1 | `accuracycoin:APU Tests / Frame Counter IRQ` (pass), `blargg:apu_test/rom_singles/3-irq_flag.nes` (pass) | pinned |
| APU | Frame IRQ flag `$4015.6` raised (even if inhibited) | 1 | `blargg:apu_test/rom_singles/3-irq_flag.nes` (pass), `blargg:apu_test/rom_singles/6-irq_flag_timing.nes` (pass) | pinned |
| Ports | Controller polling (total 18,400 frames, 23 lag frames) | non-lag 18,377 | `accuracycoin:APU Tests / Controller Strobing` (pass), `accuracycoin:APU Tests / Controller Clocking` (pass) | pinned |

## Timing-sensitive `$2002` reads

- Distinct `(scanline, dot)` bins for `$2002` reads: `28068`
- Reads within VBL set window (`(240,338)..(241,6)`): `1` across `1` bins
- Reads within VBL clear window (`(260,338)..(261,6)`): `458` across `10` bins
- Reads within +/-6 dots of observed sprite-0 hit window: `11,263` across `18` bins

### Mid-rendering `$2000` / `$2005` / `$2006` writes

| Register | Distinct `(scanline, dot)` | Total writes | Top positions `(scanline, dot): count` |
| --- | --- | --- | --- |
| `$2000` | 12505 | 34,983 | `(31,148): 723`, `(31,154): 720`, `(31,163): 716`, `(31,151): 703`, `(31,160): 684` |
| `$2005` | 127 | 34,062 | `(31,115): 1,392`, `(31,114): 1,187`, `(31,116): 1,187`, `(31,91): 723`, `(31,97): 720` |
| `$2006` | 0 | 0 | none |

### Controller reads per frame

| Port | Reads/frame distribution (`N: frames`) |
| --- | --- |
| $4016 | `0: 23`, `8: 18,377` |
| $4017 | `0: 23`, `8: 18,377` |
| `$4016` writes | `0: 23`, `2: 18,377` |

### Interrupt phases (NMI)

- NMI edges during DMA: `0`
- NMI edge instruction cycle (1-based, end-of-cycle `ppu.nmi()` sample): `cyc 1: 6,148`, `cyc 2: 6,105`, `cyc 3: 6,125`
- Top opcodes completed immediately before NMI: `$4C` (JMP): 18,377

## `UNPINNED` constants in `crates/`

| Location | Comment / declaration | Can SMB's run depend on it? |
| --- | --- | --- |
| `crates/nes/src/clock.rt:17` | `/// write, takes effect. UNPINNED: these follow the model that Mesen uses,` | YES (`read_at`, `write_at`) — SMB reads `$2002` near vblank/sprite-0 and writes `$2000`/`$2005` during rendering; exact read/write instant shifts dot alignment by 0–1 dot |
| `crates/nes/src/clock.rt:30` | `/// instant is not pinned. PAL and Dendy: UNPINNED.` | NO (`lines_at` PAL/Dendy) — SMB (World) is NTSC |
| `crates/nes/src/lib.rt:51` | `// fails. ane_magic: UNPINNED on a console (no test ROM runs ANE); $EE` | NO (`ane_magic`) — SMB executes no ANE (`$8B`) opcodes |
| `crates/apu/src/length.rt:24` | `/// UNPINNED: exact 1-CPU-cycle delay vs APU-cycle alignment awaits test ROMs.` | MAYBE (`halt_pending`) — SMB uses all four length-counter channels; comment predates passing `blargg_apu_2005.07.30/10.len_halt_timing.nes`, though exact cycle phase may still matter if a halt write races a half-frame clock |
| `crates/apu/src/length.rt:86` | `/// UNPINNED: exact cycle phase of halt/reload races awaits blargg length ROMs.` | MAYBE (`flush_pending`) — SMB uses all four length-counter channels; comment predates passing `blargg_apu_2005.07.30/10.len_halt_timing.nes` and `11.len_reload_timing.nes` |
| `crates/cart/src/board/uxrom.rt:23` | `/// UNPINNED: submapper 0 default not yet verified against test ROMs.` | NO — SMB (World) is NROM (mapper 0) |
| `crates/cart/src/board/axrom.rt:27` | `/// UNPINNED: submapper 0 default not yet verified against test ROMs.` | NO — SMB (World) is NROM (mapper 0) |
| `crates/cart/src/board/mmc3.rt:17` | `/// UNPINNED: not yet verified against a blargg MMC3 IRQ test ROM.` | NO — SMB (World) is NROM (mapper 0) |
| `crates/cart/src/board/cnrom.rt:20` | `/// UNPINNED: submapper 0 default not yet verified against test ROMs.` | NO — SMB (World) is NROM (mapper 0) |
| `crates/cart/src/board/mmc1.rt:22` | `/// UNPINNED: power-on control register varies across early MMC1 revisions.` | NO — SMB (World) is NROM (mapper 0) |
| `crates/cart/src/board/mmc1.rt:60` | `/// UNPINNED: MMC1A ignores bit 4 and keeps PRG RAM always enabled.` | NO — SMB (World) is NROM (mapper 0) |
| `crates/ppu/src/lib.rt:28` | `/// UNPINNED: varies between consoles, temperatures, and bits.` | MAYBE (`DEFAULT_LATCH_DECAY_DOTS`) — SMB reads `$2002` (open bus bits 4–0) and writes `$2000`–`$2007` every frame, refreshing the latch well before ~600 ms; not pinned by a test |
| `crates/ppu/src/lib.rt:35` | `/// UNPINNED: one value stands in for a delay that depends on the alignment of` | NO (`PPUDATA_READ_DELAY_DOTS`) — SMB never reads `$2007` during rendering (`ppu.r2007_rendering == 0`) |
| `crates/ppu/src/lib.rt:43` | `/// UNPINNED: consoles differ, so this belongs with the power-on parameters` | YES (`MASK_RENDER_DELAY_DOTS`) — SMB switches rendering on mid-frame (`ppu.render_on.visible > 0`) |
| `crates/ppu/src/lib.rt:50` | `/// UNPINNED: no test here checks the exact dot.` | NO (`V_COPY_DELAY_DOTS`) — SMB never writes `$2006` during rendering (`ppu.w2006_rendering.total == 0`) |
| `crates/ppu/src/lib.rt:432` | `// UNPINNED: pipeline may delay flag visibility by 1 dot on real 2C02.` | YES (`sprite0_hit` visibility) — SMB polls `$2002` waiting for sprite 0 hit every gameplay frame for the status-bar split |
| `crates/ppu/src/timing.rt:28` | `/// verified on this pass; PAL and Dendy values are UNPINNED placeholders` | NO — SMB (World) is NTSC |
| `crates/ppu/src/timing.rt:43` | `// UNPINNED: PAL timing from https://www.nesdev.org/wiki/PPU_frame_timing` | NO — SMB (World) is NTSC |
| `crates/ppu/src/timing.rt:55` | `// UNPINNED: Dendy timing from https://www.nesdev.org/wiki/PPU_frame_timing` | NO — SMB (World) is NTSC |

## Executed opcodes

| Byte | Mnemonic | Mode | Kind | Count |
| --- | --- | --- | --- | --- |
| `$05` | `ORA` | `zp` | official | 787,689 |
| `$09` | `ORA` | `imm` | official | 95,249 |
| `$0A` | `ASL` | `acc` | official | 1,295,800 |
| `$0D` | `ORA` | `abs` | official | 25,204 |
| `$0E` | `ASL` | `abs` | official | 4,992 |
| `$10` | `BPL` | `rel` | official | 1,969,451 |
| `$15` | `ORA` | `zpx` | official | 15 |
| `$18` | `CLC` | `imp` | official | 2,052,806 |
| `$19` | `ORA` | `aby` | official | 17 |
| `$1D` | `ORA` | `abx` | official | 175 |
| `$20` | `JSR` | `abs` | official | 2,556,080 |
| `$24` | `BIT` | `zp` | official | 26,793 |
| `$25` | `AND` | `zp` | official | 16,918 |
| `$26` | `ROL` | `zp` | official | 43,516 |
| `$29` | `AND` | `imm` | official | 4,458,283 |
| `$2A` | `ROL` | `acc` | official | 510,443 |
| `$2C` | `BIT` | `abs` | official | 45,958 |
| `$2D` | `AND` | `abs` | official | 35,008 |
| `$2E` | `ROL` | `abs` | official | 5,010 |
| `$30` | `BMI` | `rel` | official | 541,851 |
| `$38` | `SEC` | `imp` | official | 723,929 |
| `$39` | `AND` | `aby` | official | 38,907 |
| `$3D` | `AND` | `abx` | official | 40,206 |
| `$40` | `RTI` | `imp` | official | 18,377 |
| `$45` | `EOR` | `zp` | official | 18,377 |
| `$46` | `LSR` | `zp` | official | 163,341 |
| `$48` | `PHA` | `imp` | official | 1,097,847 |
| `$49` | `EOR` | `imm` | official | 75,913 |
| `$4A` | `LSR` | `acc` | official | 3,016,331 |
| `$4C` | `JMP` | `abs` | official | 85,816,336 |
| `$4E` | `LSR` | `abs` | official | 18 |
| `$60` | `RTS` | `imp` | official | 2,403,082 |
| `$65` | `ADC` | `zp` | official | 418,491 |
| `$68` | `PLA` | `imp` | official | 1,403,843 |
| `$69` | `ADC` | `imm` | official | 1,148,636 |
| `$6A` | `ROR` | `acc` | official | 163,743 |
| `$6C` | `JMP` | `ind` | official | 152,998 |
| `$6D` | `ADC` | `abs` | official | 63,326 |
| `$75` | `ADC` | `zpx` | official | 148,909 |
| `$78` | `SEI` | `imp` | official | 1 |
| `$79` | `ADC` | `aby` | official | 535,081 |
| `$7D` | `ADC` | `abx` | official | 196,455 |
| `$7E` | `ROR` | `abx` | official | 128,639 |
| `$84` | `STY` | `zp` | official | 364,942 |
| `$85` | `STA` | `zp` | official | 4,454,404 |
| `$86` | `STX` | `zp` | official | 725,775 |
| `$88` | `DEY` | `imp` | official | 1,554,099 |
| `$8A` | `TXA` | `imp` | official | 122,902 |
| `$8C` | `STY` | `abs` | official | 63,227 |
| `$8D` | `STA` | `abs` | official | 1,196,856 |
| `$8E` | `STX` | `abs` | official | 38,202 |
| `$90` | `BCC` | `rel` | official | 1,787,777 |
| `$91` | `STA` | `izy` | official | 61,610 |
| `$94` | `STY` | `zpx` | official | 3,565 |
| `$95` | `STA` | `zpx` | official | 259,318 |
| `$98` | `TYA` | `imp` | official | 484,560 |
| `$99` | `STA` | `aby` | official | 3,224,813 |
| `$9A` | `TXS` | `imp` | official | 1 |
| `$9D` | `STA` | `abx` | official | 879,494 |
| `$A0` | `LDY` | `imm` | official | 853,011 |
| `$A2` | `LDX` | `imm` | official | 516,381 |
| `$A4` | `LDY` | `zp` | official | 735,684 |
| `$A5` | `LDA` | `zp` | official | 2,850,011 |
| `$A6` | `LDX` | `zp` | official | 886,827 |
| `$A8` | `TAY` | `imp` | official | 1,146,005 |
| `$A9` | `LDA` | `imm` | official | 1,709,171 |
| `$AA` | `TAX` | `imp` | official | 299,036 |
| `$AC` | `LDY` | `abs` | official | 580,003 |
| `$AD` | `LDA` | `abs` | official | 5,187,964 |
| `$AE` | `LDX` | `abs` | official | 174,513 |
| `$B0` | `BCS` | `rel` | official | 1,097,681 |
| `$B1` | `LDA` | `izy` | official | 948,364 |
| `$B4` | `LDY` | `zpx` | official | 103,331 |
| `$B5` | `LDA` | `zpx` | official | 1,829,764 |
| `$B6` | `LDX` | `zpy` | official | 20 |
| `$B9` | `LDA` | `aby` | official | 1,435,786 |
| `$BC` | `LDY` | `abx` | official | 82,531 |
| `$BD` | `LDA` | `abx` | official | 2,549,577 |
| `$BE` | `LDX` | `aby` | official | 493,211 |
| `$C0` | `CPY` | `imm` | official | 539,235 |
| `$C4` | `CPY` | `zp` | official | 68 |
| `$C5` | `CMP` | `zp` | official | 538,622 |
| `$C6` | `DEC` | `zp` | official | 150,351 |
| `$C8` | `INY` | `imp` | official | 5,393,973 |
| `$C9` | `CMP` | `imm` | official | 3,064,298 |
| `$CA` | `DEX` | `imp` | official | 1,588,306 |
| `$CC` | `CPY` | `abs` | official | 398 |
| `$CD` | `CMP` | `abs` | official | 55,440 |
| `$CE` | `DEC` | `abs` | official | 112,445 |
| `$D0` | `BNE` | `rel` | official | 5,250,064 |
| `$D5` | `CMP` | `zpx` | official | 51,606 |
| `$D6` | `DEC` | `zpx` | official | 2,435 |
| `$D8` | `CLD` | `imp` | official | 1 |
| `$D9` | `CMP` | `aby` | official | 37,587 |
| `$DD` | `CMP` | `abx` | official | 74,138 |
| `$DE` | `DEC` | `abx` | official | 58,844 |
| `$E0` | `CPX` | `imm` | official | 466,234 |
| `$E4` | `CPX` | `zp` | official | 5 |
| `$E5` | `SBC` | `zp` | official | 98,391 |
| `$E6` | `INC` | `zp` | official | 182,959 |
| `$E8` | `INX` | `imp` | official | 940,726 |
| `$E9` | `SBC` | `imm` | official | 305,000 |
| `$ED` | `SBC` | `abs` | official | 158,113 |
| `$EE` | `INC` | `abs` | official | 24,261 |
| `$F0` | `BEQ` | `rel` | official | 5,606,245 |
| `$F5` | `SBC` | `zpx` | official | 647,356 |
| `$F6` | `INC` | `zpx` | official | 805 |
| `$F9` | `SBC` | `aby` | official | 227,231 |
| `$FD` | `SBC` | `abx` | official | 935 |
| `$FE` | `INC` | `abx` | official | 870 |
