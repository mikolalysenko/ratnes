# MAME RAM tracer

> **Untested against a real MAME:** this adapter has only been syntax-checked
> and mock-tested because Homebrew's MAME install hangs during extraction on
> this machine and was abandoned. See
> [docs/compare-libretro.md](../../../docs/compare-libretro.md) for the active
> libretro-based reference emulators (Nestopia, FCEUmm, QuickNES, Mesen).

Runs MAME headlessly on a `.nes` or `.zip` ROM and writes a `ramtrace-1` pair
(`<out>.ramtrace.gz` and `<out>.ramtrace.json`).

Uses Python 3 standard library only and locates MAME via `--mame`,
`$RATNES_REF_MAME`, or `mame` on `PATH`.

## Usage

```sh
python3 tools/compare/mame/trace.py ROM.nes [INPUT.pad] -o OUT_BASE \
    [--frames N] [--input-offset D] [--region ntsc|pal] \
    [--mame PATH] [--work-dir DIR] [--verbose]
```

- `ROM.nes` (or `.zip`): unzipped automatically into the scratch directory.
- `INPUT.pad`: optional pad file (`RLDUTSBA[|RLDUTSBA][ reset]`, `#` headers skipped).
- `--input-offset D`: pad line `k` is applied to MAME frame `k + D`.
- `--frames N`: defaults to the pad line count, or 120 when no pad file is given.
- `--region`: `ntsc` selects machine `nes`; `pal` selects `nespal`.
- `--work-dir`: directory where MAME runs (it writes `cfg/`, `nvram/`, etc. into cwd).
  Defaults to a temporary directory that is cleaned up after the run.

## Files

- `trace.lua`: MAME Lua script driven by `RATNES_MAME_*` environment variables.
  Stores the `util::notifier_subscription` returned by `emu.add_machine_frame_notifier`
  in `_G.ratnes_mame_tracer` so Lua GC does not unsubscribe it.
- `trace.py`: Python wrapper that prepares the ROM, invokes MAME from a scratch
  directory, verifies the raw byte count, and writes `.ramtrace.gz` and `.ramtrace.json`.

See [docs/compare-mame.md](../../../docs/compare-mame.md) for MAME caveats,
validation results against Mesen, and the survey of other reference emulators.
