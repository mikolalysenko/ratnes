# Claims

This file separates three things that are easy to blur: what is proved, what is tested, and what is
neither. "Hardware accurate" is a goal here, and this file is the only place that says how close
the code is to it.

## Proved

What the checked build gives every Rattle program: the executable that
[the hosted job](../.github/workflows/check.yml) produces has no undefined behaviour. It may still
panic, loop forever or emulate the console wrongly.

Beyond that, one function so far, as a first check that handwritten contracts go through the
hosted build:

| Function | Theorem |
|---|---|
| `nes::ram_index` | Returns for every address without panicking, and its result is the address modulo 2048, so it is always inside the console's RAM |

The first real theorem planned is totality of `cycle`: for every ROM that `parse` accepts and
every state reachable from `power_on`, one step returns and does not panic. After that, `cycle` is
to be proved equal to a specification of the console written in AnTT
([design](design.md#why-rattle-and-how-the-proofs-will-attach)). Neither exists yet.

## Tested

Accuracy is defined by a matrix of test programs that were written against real consoles, not by
whether games look right. A row counts only when the hosted job runs it on the checked executable.

| Suite | What it pins | Status |
|---|---|---|
| Per-cycle CPU traces (SingleStepTests `nes6502`) | Every bus access of all 256 opcodes: address, data, read or write | **all 2,560,000 cases pass** (`tests/test_cpu.py`) |
| `nestest` | Official and unofficial opcodes, flags, cycle counts, reset length, three dots per cycle | **all 8,991 lines match the golden log** (`tests/test_nestest.py`) |
| blargg `instr_test-v5`, `instr_test-v3`, `nes_instr_test`, `instr_misc`, `instr_timing` | Instruction behaviour and timing through a whole console | **all 54 ROMs pass** |
| blargg `cpu_reset`, `cpu_dummy_writes`, `cpu_exec_space` | Reset, dummy writes, running code from every address | **all 6 pass** |
| blargg `cpu_interrupts_v2` | Interrupt polling and hijacking | 1 of 6 passes |
| blargg `apu_test`, `apu_reset`, `apu_mixer` | APU counters, frame counter timing, reset, channel output | 15 of 19 pass |
| blargg `sprdma_and_dmc_dma` | DMA timing | 0 of 2: DMA is not written yet |
| blargg `ppu_vbl_nmi`, `ppu_open_bus`, `ppu_read_buffer`, `oam_read`, `oam_stress` | PPU flags, timing to the dot, open bus, sprite memory | 7 of 15 pass |
| blargg `mmc3_test`, `mmc3_test_2` | MMC3 banking and its scanline counter | 8 of 12 pass |
| ROMs that report only on screen or by sound (163 of them, among them the sprite hit and overflow tests, `cpu_dummy_reads`, `branch_timing_tests`) | Sprite 0 hit, sprite overflow, much else | not judged yet: listed in `tests/expected/screen.txt` |
| AccuracyCoin | A broad sweep of the above in one ROM | not run yet |

The rows from blargg's on are a summary of [`tests/expected/blargg.txt`](../tests/expected/blargg.txt),
which records what every ROM of [the collection](../tools/fetch-test-roms.sh) does, pass or not.
`tests/test_blargg.py` asserts each line exactly, so a fix has to update the file and a regression
fails the suite. `python3 tests/blargg_matrix.py --markdown` prints the table by suite. Twelve ROMs
need a board that is not written.

Constants that no test here checks yet are marked `UNPINNED` in the source.

## Not claimed

- **That it matches your console.** Consoles differ by revision and by chance. Each known difference
  is a parameter ([nondeterminism.md](nondeterminism.md)), and a result holds for the parameters it
  was run with.
- **Analog behaviour.** The semantics ends at digital values: palette indices and DAC inputs.
  Colours, composite video artifacts, audio filtering and bus capacitance over long times are
  outside it.
- **Boards that are not listed as supported,** and peripherals other than two standard controllers.
- **Anything about an unproved build.** `make dev` and `make fast` check no proof.
