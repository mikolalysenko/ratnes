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
      hardware test that passes ([mario-coverage.md](mario-coverage.md), being written).
- [ ] AccuracyCoin passes whole: 139 of 147 today (#18).
- [ ] No constant on the game's path is marked `UNPINNED`.
- [x] Movies record and replay; a run's time is exact, from the master clock.
- [ ] The time between two events (first Start press, the axe in 8-4) is a command, not a
      subtraction done by hand.
- [ ] It can be watched and played (#12).

Verified:

- [ ] `cycle` is total: for every state and every input it returns and does not panic (#10).
      In progress crate by crate.
- [ ] Equal state keys give equal futures, as a theorem and not only as a test.
- [ ] `cycle` computes a written specification of the console (#11).

What no proof will give: that the specification matches a real console. That stays tested,
which is why the first list is as long as the second.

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
whether games look right. A row counts only when the hosted job runs it on the checked executable,
except the last, which says so.

| Suite | What it pins | Status |
|---|---|---|
| Per-cycle CPU traces (SingleStepTests `nes6502`) | Every bus access of all 256 opcodes: address, data, read or write | **all 2,560,000 cases pass** (`tests/test_cpu.py`) |
| `nestest` | Official and unofficial opcodes, flags, cycle counts, reset length, three dots per cycle | **all 8,991 lines match the golden log** (`tests/test_nestest.py`) |
| blargg `instr_test-v5`, `instr_test-v3`, `nes_instr_test`, `instr_misc`, `instr_timing` | Instruction behaviour and timing through a whole console | **all 54 ROMs pass** |
| blargg `cpu_reset`, `cpu_dummy_writes`, `cpu_dummy_reads`, `cpu_exec_space`, `branch_timing_tests` | Reset, dummy accesses, running code from every address, branch timing | **all 10 pass** |
| blargg `cpu_interrupts_v2` | Interrupt polling, hijacking, the branch quirk, interrupts during DMA | **all 6 pass** |
| blargg `apu_test`, `apu_reset`, `apu_mixer`, `blargg_apu_2005.07.30` | APU counters, frame counter timing, reset, the DMC, channel output | **all 30 pass** |
| blargg `sprdma_and_dmc_dma` | The cycles that sprite DMA and DMC DMA steal | **both pass** |
| blargg `ppu_vbl_nmi`, `vbl_nmi_timing`, `ppu_open_bus`, `ppu_read_buffer`, `oam_read`, `oam_stress` | Vblank and NMI to the dot, open bus, the read buffer, sprite memory | **all 22 pass** |
| blargg `sprite_hit_tests`, `sprite_overflow_tests` | Sprite 0 hit and sprite overflow, their timing and the overflow bug | **all 16 pass** |
| blargg `blargg_ppu_tests` | Palette RAM, sprite RAM, VRAM access, vblank clear time | 4 of 5: `power_up_palette` expects one console's power-on palette, which is a [chance parameter](nondeterminism.md) |
| blargg `mmc3_test`, `mmc3_test_2`, `mmc3_irq_tests` | MMC3 banking and its scanline counter | 13 of 18: scanline timing fails in both suites (sub-test 12), and three ROMs test the other chip revision, which cannot pass together with the default one |
| blargg `pal_apu_tests` | The APU on a PAL console | 3 of 10: the ROMs carry no region flag and run as NTSC (#13) |
| Other ROMs that report only on screen or by sound (104 of them) | Much else | not judged yet: listed in `tests/expected/screen.txt` |
| AccuracyCoin | 147 tests of CPU, PPU, APU, DMA and controller details in one ROM | **139 of 147 pass**; each test is recorded in [`tests/expected/accuracycoin.txt`](../tests/expected/accuracycoin.txt) and #18 lists the rest |
| A published tool-assisted run of Super Mario Bros. (TASVideos 1715, 17,868 frames of frame-perfect input made on FCEUX) | Everything a game depends on at once, over five minutes | **replays from power-on to the ending**, with the one-frame offset that FCEUX's power-on needs ([movie format](movie-format.md)). Not run by the hosted job: it needs the game |

The rows from blargg's on are a summary of [`tests/expected/blargg.txt`](../tests/expected/blargg.txt)
(verdicts that a ROM leaves in memory: 110 of 127 pass) and
[`tests/expected/onscreen.txt`](../tests/expected/onscreen.txt) (verdicts read off the screen: 50
of 59), which record what every ROM of [the collection](../tools/fetch-test-roms.sh) does, pass or
not. `tests/test_blargg.py` and `tests/test_host.py` assert each line exactly, so a fix has to
update the file and a regression fails the suite. `tools/matrix.sh` regenerates both. Twelve ROMs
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
