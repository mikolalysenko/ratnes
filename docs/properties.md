# Claims

This file separates three things that are easy to blur: what is proved, what is tested, and what is
neither. "Hardware accurate" is a goal here, and this file is the only place that says how close
the code is to it.

## Where this is going, and the gate before it

The aim is one result: the fastest possible completion of Super Mario Bros., counted from the
first press of Start to the end of the last castle, **found** (a movie that does it) and
**proved** (no input sequence does it sooner). Other games come after.

That result is only worth something if the machine it is proved about is right, so the search
does not start until the emulator passes this gate. Each line names where its evidence is.

Works, for this game (an NROM cartridge on an NTSC console with one controller):

- [x] A published 17,868-frame run replays from power-on to the ending (`tests/games_smb.py`).
- [ ] Every behaviour of the machine that the game exercises during that run is pinned by a
      hardware test that passes. [mario-coverage.md](mario-coverage.md) lists them: `$2002`'s
      flag timing passes (`147` of `147` on AccuracyCoin), and a 74-replay sensitivity sweep
      found `21` of `22` NTSC NROM `UNPINNED` constants insensitive across the full run
      ([pinning.md](pinning.md)). The one that was not, `read_at × alignment`, shifted the boot by
      one frame and is gone: the movie now replays from every power-on state tried.
- [x] AccuracyCoin passes whole, 147 of 147 (#18). The last test, Implicit DMA Abort, depends on
      the revision of the chip, so it became a power-on parameter
      ([nondeterminism.md](nondeterminism.md)); the default is the later chips' behaviour.
- [ ] No constant on the game's path is marked `UNPINNED`.
- [x] Movies record and replay; a run's time is exact, from the master clock.
- [x] The time between two events (first Start press, the axe in 8-4) is a command:
      `ratnes run --split ... --interval start..end` ([timing.md](timing.md)). By it the
      published run takes 17,826 frames, 296 + 12039893/19687500 seconds (4:56.611).
- [x] It can be watched and played (#12). `tools/play/play.py` drives both a desktop front end
      (`ratnes serve`) and a browser front end with 48 kHz Web Audio and gamepad input
      (`ratnes pipe`). The executable runs on x86-64 Linux only (the hosted job publishes one
      as the artifact `ratnes-checked`).

Verified:

- [x] `cycle` is total: for every state, every cartridge and every input it returns and does
      not panic, and `run_frame` returns (#10). All eleven crates are proved total with no
      exemption.
- [x] Equal state keys give equal futures, as a theorem and not only as a test: the clauses
      `futures` and `frames` of `Nes::key`, for `Nes::cycle`, `Nes::cycle_lines`,
      `Nes::hold_reset` and `Nes::run_frame`
      ([semantics-nes.md](semantics-nes.md#equal-keys-equal-futures)). `quick::run_frame` does
      not promise it yet; the end of [Proved](#proved) says why.
- [x] `cycle` computes the specification needed for R1 and exact search (#11): `CPU7/8`
      (`cpu_clock_eq_fn`, `Cpu::sync`, `monitor.rt`, plus all 105 unofficial opcodes via
      `unoff`/`batch3`, for cycles with RDY high and no reset or interrupt asked for or pending, and a standalone Lean 4 export covering all `256/256` opcodes), `NES9`
      (`cycle_sem`, `exec_sem`, `ok_state`), `93` specified PPU functions (machine + savestate
      codec), and `R1Console.lower`/`.exact` discharge all chip premises on `main`.

What no proof will give: that the specification matches a real console. That stays tested,
which is why the first list is as long as the second.

## Proved

![ratnes verification and hardware accuracy snapshot](media/progress-dashboard.svg)

What the checked build gives every Rattle program: the executable that
[the hosted job](../.github/workflows/check.yml) produces has no undefined behaviour. It may still
panic, loop forever or emulate the console wrongly.

Beyond that, **totality**, crate by crate: every function of the crate returns and does not
panic, for every input and every state that satisfies the type's invariants. The hosted job
checks it on every push, and `tests/test_rules.py` keeps a crate from quietly losing it.
[proving.md](proving.md) says how it is done.

| Crate | What is total | Functions | Left `#[partial]` |
|---|---|---:|---:|
| `crates/cpu` | `pins`, `clock`, reset and power-on, the savestate codec: for every CPU state, bus byte and line level | 182 | 0 |
| `crates/apu` | `clock`, `write`, `read_status`, `irq`, the DMC's request and supply, `levels`, reset, the codec | 153 | 0 |
| `crates/cart` | The iNES and NES 2.0 parser for every byte string; every board's reads, writes, clock and IRQ | 2804 | 0 |
| `crates/movie` | The `.rnm` and FM2 parsers for every input; base64; the time arithmetic | 94 | 0 |
| `crates/ppu` | `tick`, the eight registers' reads and writes, `nmi`, reset, the codec: for every PPU state and cartridge | 298 | 0 |
| `crates/nes` | `cycle`, `run_frame`, `power_on`, the bus, DMA, the controller ports, `save`, `load`, `restore`, `key`: for every console state, cartridge and input | 169 | 0 |
| `crates/quick` | `run_frame` by whole blocks of instructions: for every console state, cartridge and input | 586 | 0 |
| `crates/hash` | SHA-256, MD5 and MurmurHash3 | 15 | 0 |
| `crates/search` | The table of seen states, the search tree, the beam's heap | 26 | 0 |
| `crates/exact` | Exact breadth-first search, prefix replay, and its edge-replaying certificate checker | 93 | 0 |
| `crates/lift` | The lifted machine **L**, proved interpreter, bit-level abstract step, R1 console discharge (`R1Console`, `R1Boundary`), RLFT v1/v2/v3 certificate checkers, and `--joint` contract-book verifier | 1370 | 0 |

Proving the CPU total found a bug that no test had: the savestate loader refused a state saved
in the last cycle of an eight-cycle instruction.

**A written semantics**, crate by crate (#11). A crate's `specs/` folder defines, from the
hardware's documentation, what each of its functions computes, as mathematics; each function
carries `ensures sem`, and the checker proves the code computes exactly that.
[semantics.md](semantics.md) says how.

| Crate | Specified and proved | Not yet |
|---|---|---|
| `crates/apu` | Channel and frame clocks, register reads and writes, audio output, and all 27 codec functions in `state.rt`. `ObsEq` omits 56 of 104 fields and the sample byte. | |
| `crates/cart` | Every board's reads, writes and registers (49 board modules covering 607 mapper numbers: NROM, MMC1/SNROM, UxROM, CNROM, AxROM, MMC2/MMC4, MMC3/MMC6, MMC5, Color Dreams, CPROM, VRC2/VRC4, BNROM, NINA-001/002, GxROM, FME-7, Camerica, Action 53, Mapper 78, TxSROM, UNROM-180, the single-latch boards, the register-file boards, the nametable-banking boards, the Bandai boards with serial EEPROMs, the boards with registers around an MMC3, the multicarts that choose whole games at once, NES-EVENT, the disk system's games on cartridges, the multicarts with one latch, those with an outer register, two modules of those around an MMC3, clones of the MMC3, J.Y. Company's ASIC, boards around a VRC2 or VRC4, the 8025 and the AA6023, boards with a counter of their own, boards that switch CHR RAM by themselves, multicarts around an MMC1, boards of one game or multicart, boards with several chips in one, MMC3 boards with more memory for the PPU, MMC3 boards with a flash chip or an ADPCM queue, the VRC5, boards that choose tiles by the PPU's last reads, a PIC16C54 that runs its own program, copiers' RAM cartridges, the Famicom Disk System, the experimental boards), the sound chips of the Namco 163, VRC6, VRC7, Sunsoft 5B and MMC5, nametable mapping, the header parsers, `Cart::new` (board selection and ROM preservation); `save`, `key` and `load` against a written encoding ([semantics-cart.md](semantics-cart.md)) | The codec theorems assume each RAM is under 2^32 bytes |
| `crates/cpu` | All **256 / 256 opcodes** (151 official + 105 unofficial including `JAM`/unstable, proved against the code's bit tricks); decode tables and exact bus pins for all 256 opcodes; `save`, `key` and `load` with round-trip and key injectivity; `CPU7/8` clock function (`cpu_clock_eq_fn`), `Cpu::sync`, sequencer monitor (`monitor.rt`), interrupt polling, vector hijacking, stalled-run grant equivalence (what a held read changes included), and core range preservation ([semantics-cpu.md](semantics-cpu.md)); one written function for the whole of `Cpu::clock`, for every state, byte and level of its lines, resets and unofficial opcodes included (`cpu_cycle`, the clause `whole`, [`Whole.antt`](../crates/cpu/specs/Whole.antt)); independent zero-Mathlib Lean 4 export passing `51,200 / 51,200` SingleStepTests cases ([lean.md](lean.md)) | |
| `crates/ppu` | `93` specified functions (`74` machine functions across `palette`, `timing`, `background`, `sprites`, `registers`, `Ppu::tick`/reset/NMI/pixel output, plus all `19` savestate codec functions `save`, `key`, `load` with `PpuValid`/`PpuKeyValid`, round-trip, and `KeyEq` key injectivity with no preconditions); `20+` proved theorem groups (NTSC 89,342/89,341-dot frames, PAL/Dendy 106,392-dot frames, VBlank set only at `(vblank_start_line, 1)`, NMI rise/fall, warm-up lock, board-generic ROM & board invariance, pre-render-to-VBL bounds; [semantics-ppu.md](semantics-ppu.md)) | |
| `crates/nes` | The clock, controller ports, DMA unit (all 18 methods), memory map; `NES9` devices & power-on (`get_first`, `dot_offset`), `cycle_sem`, `exec_sem`, `ok_state`, NROM cycle range preservation, opt-in `nes::watch::frame` observer, Vs. System panel (`Vs.antt`); `70` exported console theorems ([semantics-nes.md](semantics-nes.md)) | |
| `crates/movie` | `.rnm` and FM2 parsers and writers proved equal to written codecs, with exact `.rnm` and FM2 round-trip theorems; exact time arithmetic (`crystal_hz`, `from_master`, `for_region`, `millis_truncated`) and `h:mm:ss.mmm` formatter (`format_hms_ms`) with canonical rational uniqueness, truncation bounds, and formatter round-trip/injectivity ([semantics-movie.md](semantics-movie.md)) | |
| `crates/hash` | SHA-256, MD5 and MurmurHash3_x64_128 compute the digests of their standards for every input ([semantics-hash.md](semantics-hash.md)) | |
| `crates/exact` | Verified single-frame exhaustive BFS solver, full-state edge-replaying certificate checker (`6` postconditions), proved prefix inspection/replay, per-cycle input reduction, and `Direct.Answer` quantifying over raw `nes_run_frame_post` competitors with no CPU premise when the sequencer monitor passes ([semantics-search.md](semantics-search.md)) | Unproved host CLI/movie loading wrapper |
| `crates/lift` | Lifted machine **L**, proved interpreter, bit-level abstract step; **Theorem R1 discharged on `main`** (`R1Console.lower`/`.exact`, `R1Choices.span` incl. whole-dot lead `0..8` and GET/PUT parity, `R1Seeded` across all 65,536 initial shift pairs, `R1Interval.checked`/`.tight`, `R1Boundary`, itineraries/deadline bands/checkpoints `R257`–`R333`, no `Chips` premise; [semantics-r1.md](semantics-r1.md)); **Theorem R3** across **RLFT v1, v2, and v3** (`GridTrack`, `GF_FREEZE`, `KIND_ZERO`, `RBLK v2`, `--observe`, `witness --visits`) plus proved **book-of-contracts** and **`--joint`** multi-book rely-guarantee checker ([semantics-lift.md](semantics-lift.md)); CI proof-checked `liftcheck` (run `50776528171`, `a3e7451`, SHA-256 `7c565ded…`) accepted `168` frames from Start for any initial shift registers (`R314`, `15,718,281` members), and that of run `51530700725` (`1469692`, SHA-256 `cc1cd4e9…`) **`372` frames** by a certificate for `152` frames and a contract book for `220` more (gap `17,454`; earlier joint bracket `[165, 17826]` in one run, full milestone log in [optimality.md](optimality.md)) | Scope of `R1Console`/`R1Choices`: NTSC NROM, CPU RAM filled with `0`, Reset off, standard US NES controllers, unproved host CLI wrapper (`tools/liftcheck`) |

**A faster way to the same console** ([`crates/quick`](../crates/quick/src/lib.rt)). `ratnes run`,
`search`, `serve` and the frame steps of `pipe` run their frames by `quick::run_frame`. The processor
runs whole instructions there while the picture chip and the sound chip stay behind, and they catch up
when somebody looks: the picture chip by whole lines, and the sound chip by runs of cycles in which its
levels stay the same. What it ensures is the postcondition of `Nes::run_frame`,
`specs.nes_run_frame_post`, for every console, cartridge and input: the same number of cycles of the
same `Nes::cycle`, and so the same console, picture and sound at the end of the frame. The checker
proves it, with no axiom. Blocks run on NROM, MMC1, UxROM, CNROM, MMC3, AxROM, MMC2, MMC4, MMC5, BNROM,
NINA-001, GxROM, Color Dreams, CPROM, Camerica, mappers 78 and 180, VRC2, VRC4, VRC6, VRC7, FME-7, Sunsoft 4,
Namco 163, Bandai's boards with an FCG or an LZ93D50, and nearly all boards made of one latch or of a
register file, the TC0690 among them. A sprite DMA in the vertical blank is copied in one piece on these
boards. On every other board each cycle is one of `Nes::cycle`, and on these too where no block can start:
for an access to the picture chip's registers, during any other DMA, right before an interrupt line may move
or a vertical blank begins, and while reset is held. For an access that the picture chip has no part in, such
as one to the sound chip or the pads, that chip can still stay behind. A cartridge with a sound chip of its
own goes by `Nes::cycle` while its sound is wanted.
[semantics-nes.md](semantics-nes.md#frames-by-blocks-cratesquick) has the exceptions among the boards and
says how it is proved.

The first theorem stated against a specification
([`crates/apu/proofs/Observability.antt`](../crates/apu/proofs/Observability.antt)): what the
CPU can observe of the APU (the IRQ line, a read of `$4015`, the DMC's request for a byte),
now and after any sequence of clocks, register writes, reads, supplied bytes and resets,
depends only on the APU region and clock parity, the four length counters, the frame
counter, thirteen fields of the DMC (including `last_byte` and `unseen`) and whether
its sample buffer is full. Both executions use the same `early` flag on a supply.
This theorem covers the APU alone. Which APU outputs the console passes to the CPU
remains a separate question.

A specification is only as right as its reading of the documentation. Two things guard it:
the code it is proved equal to passes the hardware test ROMs, and each specification is read
against its sources by someone who did not write it.

Some other functional facts are proved as well:

| Function | Theorem |
|---|---|
| `nes::ram_index` | Its result is the address modulo 2048, so it is always inside the console's RAM |
| `cart::ciram_index` | A nametable address lands inside the console's 2 KiB of nametable RAM, for every arrangement |
| `Apu::read_status` | Bit 5 of the result is never set (on the console it is open bus) |
| `Apu::levels` | Each channel's level is inside its DAC's range (15, or 127 for the DMC) |
| `movie::time` | `crystal_hz`, `from_master`, `for_region`, `millis_truncated`, and `format_hms_ms` compute their written specifications ([`crates/movie/specs/Time.antt`](../crates/movie/specs/Time.antt)); `for_region` never overflows for any `u64` master clock count and produces the unique canonical reduced mixed fraction; `millis_truncated` computes exact floor truncation; `format_hms_ms` round-trips through `parse_hms_ms_spec` and is injective on `(seconds, millis_truncated)` ([`crates/movie/proofs/Time.antt`](../crates/movie/proofs/Time.antt)) |
| `Cpu` | The two fixed bits of the status register hold after power-on and after every flag update |
| `Ppu::tick` | Each dot either raises the count of vertical blanks by one or brings the next one closer, by a distance defined in [`crates/ppu/specs`](../crates/ppu/specs/Lib.antt) that is always less than a frame. The proof that `run_frame` returns rests on it |
| `Nes::cycle` | The master clock advances by exactly the region's CPU divider and the cycle count by one; each cycle either starts a new vertical blank or does not move away from it |
| `Nes::run_frame` | It returns: its loop's measure is the distance to the next vertical blank |
| `Nes::cycle`, `Nes::run_frame` | The cartridge's ROM bytes are unchanged: a game cannot rewrite itself |
| The memory map | A write below `$2000` changes the one byte of RAM at the address modulo 2048, and the bus latch, and no other byte of RAM; a read there returns that byte ([`crates/nes/proofs/Theorems.antt`](../crates/nes/proofs/Theorems.antt)) |
| `Nes::save`, `Nes::key` | They append the bytes of a written encoding. Two consoles with the same ROM and equal savestates are equal; with equal keys they are equal but for the counters, `ports.polled` and the PPU's six fields of `KeyEq` ([`crates/nes/proofs/StateCodec.antt`](../crates/nes/proofs/StateCodec.antt)). The two assumptions of the CPU's and the cartridge's codecs stay. Decoding is not specified for the whole console yet |
| `Nes::key`, with `Nes::cycle`, `Nes::cycle_lines`, `Nes::hold_reset` and `Nes::run_frame` | Equal keys give equal futures. Two consoles with the same ROM and equal keys are given the same cycles (the same inputs, the same levels on the lines, the reset line held in the same ones) or the same frames (the same inputs). After each of them their keys are equal again, and both have done the same to their outputs, the picture and the sound ([`crates/nes/specs/EqualFutures.antt`](../crates/nes/specs/EqualFutures.antt), [`EqualFrames.antt`](../crates/nes/specs/EqualFrames.antt)). Assumed are the same two things as for the codecs, and only at the start |
| The codecs of the APU, the cartridge, the CPU and the PPU | Decoding what `save` wrote gives back the same state; two states with equal keys are equal (for a cartridge given the same ROM; for the PPU modulo the six omitted counter/power-on fields `KeyEq`) ([`crates/apu/proofs/StateCodec.antt`](../crates/apu/proofs/StateCodec.antt), [`crates/cart/proofs/StateCodec.antt`](../crates/cart/proofs/StateCodec.antt), [`crates/cpu/proofs/StateCodec.antt`](../crates/cpu/proofs/StateCodec.antt), [`crates/ppu/proofs/StateCodec.antt`](../crates/ppu/proofs/StateCodec.antt)). For the APU and PPU this holds of every state the program can reach, with no hypothesis; for the cartridge it assumes each RAM is under 2^32 bytes; for the CPU it assumes the two unused bits of the status byte hold their fixed pattern, which the code keeps but the type does not yet carry |
| The movie formats | `parse` and `write` compute the written decoding and encoding of `.rnm` and of FM2; for every valid movie, decoding its `.rnm` encoding gives the same movie back, and decoding its FM2 encoding gives the part of it that FM2 can carry; two files that decode to the same movie replay the same ([`crates/movie/proofs/Rnm.antt`](../crates/movie/proofs/Rnm.antt), [`crates/movie/proofs/Fm2.antt`](../crates/movie/proofs/Fm2.antt), [semantics-movie.md](semantics-movie.md)). SHA-256 and MD5 compute the digests of FIPS 180-4 and RFC 1321 for every input ([`crates/hash/proofs/Sha256.antt`](../crates/hash/proofs/Sha256.antt), [`crates/hash/proofs/Md5.antt`](../crates/hash/proofs/Md5.antt)) |
| The clock | NTSC and Dendy run exactly three PPU dots per CPU cycle in steady state, PAL sixteen every five cycles; the power-on alignment shifts every dot by a constant ([`crates/nes/proofs/Theorems.antt`](../crates/nes/proofs/Theorems.antt)) |
| The controller ports | The buttons reach the machine only through reads of `$4016` and `$4017`: every other read and every write gives the same result whatever is held |
| OAM DMA | With no DMC DMA in the way, it takes 513 or 514 cycles and copies the 256 bytes of the page written to `$4014`, in order |
| NROM cartridges | No sequence of CPU or PPU accesses changes the board, the ROM, or what a later read of PRG or CHR ROM returns ([`crates/cart/proofs/Theorems.antt`](../crates/cart/proofs/Theorems.antt)). Super Mario Bros. is one |
| `cart::ciram_index` | Horizontal and vertical arrangements mirror the four nametables onto the console's two as documented |
| `Nes::cycle`, `Nes::cycle_lines`, `Nes::hold_reset` | In a console that runs from power-on, once the PPU has warmed up, its NMI output is the vblank flag gated by its enable bit and nothing else, whatever the program does: the state's own bit `suppress_nmi` can't be seen in it. (On a PAL or Dendy console that is the enable bit as it has got to the output, a few dots after the write.) A state loaded from a file isn't covered ([`crates/nes/specs/SuppressNmi.antt`](../crates/nes/specs/SuppressNmi.antt)) |
| `Ppu::nmi`, `Ppu::read` | The NMI output is the vblank flag gated by its enable bit; reading `$2002` clears the vblank flag and the write toggle |
| `Ppu::write`, `Ppu::tick` | On an NTSC console the enable bit is that of `$2000` itself. On the others a write to `$2000` leaves the NMI output as it is, and the bit follows after one to three dots ([`crates/ppu/specs/LateBits.antt`](../crates/ppu/specs/LateBits.antt)) |

What is not proved yet: that equal state keys give equal futures in `quick::run_frame` too.
`Nes::cycle_lines` computes one written function of the console, its outputs, the input and the lines
(`nes_cycle_lines_fn`, its clause `whole`), with the CPU in it; `Nes::cycle` is the case with nothing on
the lines, and `Nes::run_frame` is as many of these cycles as the frame takes. `quick::run_frame` promises
the older account of a frame, `nes_run_frame_post`. What that says of the CPU (`CpuClockOf`, a list of the
other clauses of `Cpu::clock`) leaves something open in a few cycles: the one in which the reset line
falls, those in which it stays low, the first one after that, and those of an unofficial opcode, above all
while an interrupt is asked for or pending and in a write with RDY low. With `cpu_cycle` in `CpuClockOf` as
well, the theorem can be carried over to the frames by blocks
([design](design.md#why-rattle-and-how-the-proofs-attach)).

## Tested

Accuracy is defined by a matrix of test programs that were written against real consoles, not by
whether games look right. A row counts only when the hosted job runs it on the checked executable,
except the last, which says so.

| Suite | What it pins | Status |
|---|---|---|
| Per-cycle CPU traces (SingleStepTests `nes6502`) | Every bus access of all 256 opcodes: address, data, read or write | **all 2,560,000 cases pass** (`tests/test_cpu.py`) |
| `nestest` | Official and unofficial opcodes, flags, cycle counts, reset length, three dots per cycle | **all 8,991 lines match the golden log** (`tests/test_nestest.py`) |
| blargg `instr_test-v5`, `instr_test-v3`, `nes_instr_test`, `instr_misc`, `instr_timing` | Instruction behaviour and timing through a whole console | **all 54 ROMs pass** |
| blargg `cpu_reset`, `cpu_dummy_writes`, `cpu_dummy_reads`, `cpu_exec_space`, `branch_timing_tests` | Reset, dummy accesses, running code from every address, branch timing | **9 of 10 pass**; the other, `cpu_dummy_writes_oam`, [fails on a console too](test-roms.md#two-tests-that-consoles-fail) |
| blargg `cpu_interrupts_v2` | Interrupt polling, hijacking, the branch quirk, interrupts during DMA | **all 6 pass** |
| blargg `apu_test`, `apu_reset`, `apu_mixer`, `blargg_apu_2005.07.30` | APU counters, frame counter timing, reset, the DMC, channel output | **all 30 pass** |
| blargg `sprdma_and_dmc_dma` | The cycles that sprite DMA and DMC DMA steal | **both pass** |
| blargg `ppu_vbl_nmi`, `vbl_nmi_timing`, `ppu_open_bus`, `ppu_read_buffer`, `oam_read`, `oam_stress` | Vblank and NMI to the dot, open bus, the read buffer, sprite memory | **21 of 22 pass**; the other, `test_ppu_read_buffer`, [fails on consoles too](test-roms.md#two-tests-that-consoles-fail) |
| blargg `sprite_hit_tests`, `sprite_overflow_tests` | Sprite 0 hit and sprite overflow, their timing and the overflow bug | **all 16 pass** |
| blargg `blargg_ppu_tests` | Palette RAM, sprite RAM, VRAM access, vblank clear time, power-up palette | **all 5 pass** (`power_up_palette` runs with `--power-on-palette blargg-nes`, a [chance parameter](nondeterminism.md)) |
| blargg `mmc3_test`, `mmc3_test_2`, `mmc3_irq_tests` | MMC3 banking and its scanline counter | **all 18 pass** (three alternate-revision ROMs run with `--board-revision alt`) |
| blargg `pal_apu_tests` | The APU on a PAL console | **all 10 pass** (run with `--region pal`) |
| `dmc_tests` & `volume_tests` (`audio.txt`) | DMC waveform/status and nonlinear APU mixer ratios | **all 5 pass** (`tests/expected/audio.txt`) |
| Other ROMs that report only on screen or by sound (82 of them) | Much else | Awaiting verdicts in `tests/expected/screen.txt` |
| AccuracyCoin | 147 tests of CPU, PPU, APU, DMA and controller details in one ROM | **147 of 147 pass**; each test is recorded in [`tests/expected/accuracycoin.txt`](../tests/expected/accuracycoin.txt) |
| `holy-mapperel` v0.02, `Famicom-Tests/saxtest`, `full_nes_palette`, Tengen RAMBO-1 | Banking/WRAM/mirroring across 16 mappers, `SAX` addressing modes, 448-patch composite palette, mapper 64 | **40 of 40**, **1 of 1**, **1 of 1**, and **6 RAMBO-1 ROMs pass** ([`holy_mapperel.txt`](../tests/expected/holy_mapperel.txt), [`famicom_tests.txt`](../tests/expected/famicom_tests.txt), [`demos.txt`](../tests/expected/demos.txt), `tests/test_board_rambo.py`) |
| A published tool-assisted run of Super Mario Bros. (TASVideos 1715, 17,868 frames of frame-perfect input made on FCEUX) | Everything a game depends on at once, over five minutes | **replays from power-on to the ending**, with the one-frame offset that FCEUX's power-on needs ([movie format](movie-format.md)). Not run by the hosted job: it needs the game |

The rows from blargg's on are a summary of [`tests/expected/blargg.txt`](../tests/expected/blargg.txt)
(verdicts that a ROM leaves in memory: 112 of 115 pass, 0 unsupported, 1 unreadable),
[`tests/expected/onscreen.txt`](../tests/expected/onscreen.txt) (verdicts read off the screen: 73
of 73 pass, including `dmc_dma_during_read4/double_2007_read.nes` and `nrom368/test1.nes`), and
[`tests/expected/pictures.txt`](../tests/expected/pictures.txt) (pixel checks: 15 of 15 pass,
including `nmi_sync/demo_ntsc.nes` and `exram/mmc5exram.nes`), which record what every ROM of
[the collection](../tools/fetch-test-roms.sh) does, pass or not. `tests/test_blargg.py` and
`tests/test_host.py` assert each line exactly, so a fix has to update the file and a regression
fails the suite. `tools/matrix.sh` regenerates them.

Constants that no test here checks yet are marked `UNPINNED` in the source.

## Not claimed

- **That it matches your console.** Consoles differ by revision and by chance. Each known difference
  is a parameter ([nondeterminism.md](nondeterminism.md)), and a result holds for the parameters it
  was run with.
- **Analog behaviour.** The semantics ends at digital values: palette indices and DAC inputs.
  Colours, composite video artifacts, audio filtering and bus capacitance over long times are
  outside it.
- **Unlisted boards and peripherals.** The [controller specifications](semantics-nes.md) cover
  digital device steps. Host input scripts, physical switches and the [hardware limits](controllers.md#hardware-limits)
  remain outside those guarantees.
- **Anything about an unproved build.** `make dev` and `make fast` check no proof.
