# What runs, for the optimizer

`ratnes.txt` says which calls and blocks of the emulator ran often when it was last measured. `make
racecheck` and `make fast` give it to the compiler with `--profile`. O3 then inlines the hot calls, places
spills, and orders blocks and functions by it. The file reaches only those choices, so no theorem depends
on it, and a wrong or old one costs only speed. `make racecheck PROFILE=` builds without.

With it `racecheck quick` runs 1.25 times as fast on the median game of `games.txt` (from 1.10 to 1.39),
and 1.27 times on that of `slow.txt` (from 1.18 to 1.85). That is with the profile against without, on the
same source, by `speed.py --race quick --frames 900 --seed 5 --repeat 9 --yardstick`. Twenty games that are
in no list gained as much, 1.25. Rare boards gain less: ten of `boards.txt` gained 1.17, and one of them
nothing. Training on `boards.txt` too made up for that, but cost the other games one or two percent.

## Remaking it

```sh
tools/builder.sh run tools/profile/remake.sh
tools/builder.sh run cat /work/build/profile/ratnes.txt > tools/profile/ratnes.txt
```

It takes about five minutes, and needs the games that `tools/bench` names (`RATNES_GAMES`), but no
network, no antt and no Cargo. `remake.sh` takes these steps:

1. `build.py` copies the pinned compiler's sources, applies `counting.patch`, puts `compiler/` in place of
   the command's own front end, and has the prebuilt compiler build that. In the result O3 marks each
   block, and the linker turns the marks into counters. The prover is left out, since it is antt, which
   this can't build.
2. That compiler builds racecheck, `train.py` plays the games on it, and `counts.py` writes the calls that
   ran most. This goes on, with the calls so far as the profile, until a round finds no new one.
3. It builds racecheck once more with those calls, and the same games give how often each block ran. The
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
helps. On a source with a thousand new lines, among them new ways to draw and to make sound, the old
profile gave 1.28 times the speed on the median of twelve games without the picture, where a new one gave
1.31. What was new got less: with the picture 1.19 against 1.21, and `ratnes run` 1.16 against 1.27. So
remake it after larger changes to `crates/quick`, not after each.

## In a proved build

`//:ratnes` doesn't use the profile yet. The rule takes one:

```python
exports_files(["ratnes.txt"])            # in a new tools/profile/BUILD.bazel
profile = "//tools/profile:ratnes.txt",  # in the rattle_binary of //:ratnes, beside o3 = True
```

The profile is an input of the last step alone, the program's verdict, so the crates' theorems stay as
they are. That build hasn't been tried.
