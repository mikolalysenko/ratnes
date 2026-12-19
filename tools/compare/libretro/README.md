# Headless libretro RAM tracer

Runs pinned libretro NES cores (`nestopia`, `fceumm`, `quicknes`, `mesen`)
through a minimal C frontend (`host.c`, libc + `dlopen` only) and emits
`ramtrace-1` pairs (`<out>.ramtrace.gz` and `<out>.ramtrace.json`).

## Build

```sh
tools/compare/libretro/build.sh [nestopia fceumm quicknes mesen]
```

Clones each core at its pinned commit in `pins.json`, compiles the core and
`host` under `$RATNES_LIBRETRO_DIR` (default `~/.cache/ratnes/work/mame/libretro`).
Requires only `cc`/`clang`, `make`, `git`, and Python 3.

## Run

```sh
python3 tools/compare/libretro/trace.py --core nestopia ROM.nes [INPUT.pad] \
    -o OUT_BASE [--frames N] [--input-offset D] [--opt KEY=VAL]... [--verbose]
```

See [docs/compare-libretro.md](../../../docs/compare-libretro.md) for licenses,
pinned commits, option choices, SMB input-offset calibration, and comparison
results against Mesen 2.1.1.
