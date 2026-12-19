# Hardware Comparison Probes

Small, self-contained NROM probe ROMs that make specific NES hardware timings
visible in CPU RAM at `$0300` onward (with completion marker `$D0, $0D` at
`$03FE..$03FF`).

Results and three-way analysis live in
[`docs/compare-probes.md`](../../../docs/compare-probes.md).

## Files

- `asm6502.py` — minimal zero-dependency 6502 assembler (official opcodes
  only, exact cycle-delay helpers, same-page branch assertions).
- `common.py` — reset preamble, completion marker, solid test CHR tiles, and
  blargg-style 1-PPU-dot `sync_vbl` synchronization routine.
- `ppu_probes.py` — probes `p01`–`p06`, `p09`, `p09b`, `p14`.
- `apu_probes.py` — probes `p07`, `p08`, `p13`, `p15`.
- `bus_probes.py` — probes `p10`, `p11`, `p12`.
- `__init__.py` — probe registry (`PROBES`), metadata, and RAM extraction.
- `runner.py` — CLI to build ROMs and run them in Mesen 2 or a local `ratnes`.

## Usage

Paths come from environment variables or command-line flags (defaults use `~`):

- `RATNES_REF_MESEN` (default: `~/.cache/ratnes/ref/mesen-2.1.1/Mesen.app/Contents/MacOS/Mesen`)
- `RATNES_REF_MAME` (default: `mame` on `PATH`)
- `RATNES_PROBES_DIR` (default: `~/.cache/ratnes/work/probes`)

```sh
# Build all probe .nes images under $RATNES_PROBES_DIR/roms
python3 -m tools.compare.probes.runner build

# Run all probes in Mesen 2 (headless --testrunner)
python3 -m tools.compare.probes.runner mesen --json ~/.cache/ratnes/work/probes/mesen.json

# Run a subset of probes in a local ratnes binary
python3 -m tools.compare.probes.runner ratnes --bin /work/build/ratnes-dev p01_vbl_set p02_vbl_clear

# Run in ratnes via the shared Linux builder
tools/builder.sh run sh -c 'make OUT=/work/build RATTLE=/rattle/rattle dev && python3 -m tools.compare.probes.runner ratnes --bin /work/build/ratnes-dev --work /work/probes --json /work/probes/ratnes.json'
```

## Notes

- Python 3 standard library only; no external assembler is required.
- PPU probes synchronize via `sync_vbl` (rendering off) so their sweeps are
  anchored to the earliest PPU dot at which `$2002` returns bit 7 = 1, making
  them independent of CPU/PPU power-on alignment.
- APU parity probes (`p07`, `p08`, `p15`) sweep both parities (A and B) by
  inserting a 3-cycle odd shift so initial APU parity differences do not hide
  the behavior.
- Another emulator is not hardware: agreement between ratnes and Mesen pins
  nothing and removes no `UNPINNED` mark. Disagreements are leads to settle
  against hardware test ROMs or NESdev documentation.
