# What runs, for the optimizer

`ratnes.txt` says which calls and blocks of the emulator ran often when it was last measured. `//:ratnes`
and `make fast` give it to the compiler with `--profile`. O3 then inlines the hot calls, places spills, and
orders blocks and functions by it. The file reaches only those choices, so no theorem depends on it, and a
wrong or old one costs only speed. `make fast PROFILE=` builds without. In the proved build it is an input of
the last step alone, the program's verdict, so the crates' theorems stay as they are.

With it `ratnes run` is about 1.2 times as fast: 1.22 on the median of the 35 games of `games.txt`, and from
1.1 to 1.5 on most. That is with the profile against without, on the same source, on a machine that had other
work, by `speed.py ratnes-fast --against ratnes-plain --frames 400 --seed 5`.

## Remaking it

```sh
tools/builder.sh run tools/profile/remake.sh
tools/builder.sh run cat /work/build/profile/ratnes.txt > tools/profile/ratnes.txt
```

It takes about 25 minutes, and needs the games that `tools/bench` names (`RATNES_GAMES`), but no
network, no antt and no Cargo. `remake.sh` takes these steps:

1. `build.py` copies the pinned compiler's sources, applies `counting.patch`, puts `compiler/` in place of
   the command's own front end, and has the prebuilt compiler build that. In the result O3 marks each
   block, and the linker turns the marks into counters. The prover is left out, since it is antt, which
   this can't build.
2. That compiler builds `ratnes`, `train.py` plays the games on it, and `counts.py` writes the calls that
   ran most. This goes on, with the calls so far as the profile, until a round finds no new one.
3. It builds `ratnes` once more with those calls, and the same games give how often each block ran. The
   order matters: once the hot calls are inlined, the functions have other blocks.
4. The file is the lines of the calls, followed by those of the functions.

Never use the counting compiler for anything else. No theorem covers it, and its programs carry counters.

| File | What it is |
|---|---|
| `counting.patch` | The compiler's own patch from its `tools/profile`, changed so that every program is counted |
| `compiler/` | A front end that only does `rattle build`, cut down from the compiler's |
| `routines.py` | Takes the routines that antt would print for the linker out of an executable instead |
| `counts.py` | Runs a counting program, reads its counters as it exits, and writes the profile's lines |
| `train.py` | The mix of games and modes that is measured |

The first two are under the compiler's licence (`LICENSE-RATTLE`), and name the files that they are taken from.
`counts.py` chooses the lines as a file in the compiler's patch does, and says which.
With another version of the compiler the patch may no longer apply; then start again from the patch in
that version's `tools/profile`.

## When to remake it

A function that has changed finds most of its counts again by its blocks' marks, so an old profile still
helps. New functions get nothing from it. So remake it after larger changes to `crates/quick`, not after each.
