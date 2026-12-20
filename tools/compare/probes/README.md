# Hardware Comparison Probes

Small, self-contained NROM probe ROMs that make specific NES hardware timings
visible in CPU RAM at `$0300` onward (with completion marker `$D0, $0D` at
`$03FE..$03FF`).

Results, per-probe tables, and hardware evidence live in
[`docs/compare-probes.md`](../../../docs/compare-probes.md). Recorded outputs
for both ratnes and Mesen 2.1.1 live in
[`tests/expected/probes.json`](../../../tests/expected/probes.json).

## Files

- `asm6502.py` — minimal zero-dependency 6502 assembler (official opcodes
  only, exact cycle-delay helpers, same-page branch assertions).
- `common.py` — reset preamble, completion marker, solid test CHR tiles, and
  blargg-style 1-PPU-dot `sync_vbl` synchronization routine.
- `ppu_probes.py` — probes `p01`–`p06`, `p09`, `p09b`, `p14`, `p16`–`p18`.
- `apu_probes.py` — probes `p07`, `p08`, `p13`, `p15`.
- `bus_probes.py` — probes `p10`, `p11`, `p12`.
- `__init__.py` — probe registry (`PROBES`), metadata, and RAM extraction.
- `runner.py` — CLI to build ROMs, run them in Mesen 2 or a local `ratnes`,
  and re-record the ratnes half of `tests/expected/probes.json`.

## Usage

Paths come from environment variables or command-line flags (defaults use `~`):

- `RATNES_REF_MESEN` (default: `~/.cache/ratnes/ref/mesen-2.1.1/Mesen.app/Contents/MacOS/Mesen`)
- `RATNES_REF_MAME` (default: `mame` on `PATH`)
- `RATNES_PROBES_DIR` (default: `~/.cache/ratnes/work/probes`)

```sh
# Build all probe .nes images under $RATNES_PROBES_DIR/roms
python3 -m tools.compare.probes.runner build

# Run all probes in Mesen 2 (headless --testrunner with standard NES controllers)
python3 -m tools.compare.probes.runner mesen --json ~/.cache/ratnes/work/probes/mesen.json

# Run a subset of probes in a local ratnes binary (with optional --alignment 0..3)
python3 -m tools.compare.probes.runner ratnes --bin /work/build/ratnes-dev --alignment 0 p16_smb_sprite0_poll

# Re-record the ratnes half of tests/expected/probes.json after a deliberate accuracy change
python3 -m tools.compare.probes.runner record --bin /work/build/ratnes-dev
```

## Notes

- Python 3 standard library only; no external assembler is required.
- Mesen 2 is invoked with `--nes.port1.type=NesController --nes.port2.type=NesController`
  because its `--testrunner` default has no controller plugged in.
- PPU sweep probes synchronize via `sync_vbl` (rendering off) so their sweeps
  are anchored to the earliest PPU dot at which `$2002` returns bit 7 = 1,
  making them independent of CPU/PPU power-on alignment. `p16_smb_sprite0_poll`
  also includes an unsynchronized reset-relative check (`align`) sensitive to
  `--alignment`.
- APU parity probes (`p07`, `p08`, `p15`) sweep both parities (A and B) by
  inserting a 3-cycle odd shift so initial APU parity differences do not hide
  the behavior.
- Another emulator is not hardware: agreement between ratnes and Mesen pins
  nothing and removes no `UNPINNED` mark. Disagreements are leads to settle
  against hardware test ROMs or NESdev documentation.
