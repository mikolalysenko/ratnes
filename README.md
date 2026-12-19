# ratnes

<img src="ratnes-logo.jpg" alt="ratnes: we have nintendo at home" width="320">

A hardware-accurate NES emulator in [Rattle](https://github.com/anthropics/rattle), for x86-64 Linux. Research experiment, built in the open.

The goal is an emulator that doubles as a formal semantics of the console: one deterministic step function over an explicit machine state, pinned to real hardware by test ROMs and, in time, tied by proofs to a specification that tools can reason about. That is what it takes to ask questions of a game and get answers you can trust: whether a room is reachable, whether a glitch can run arbitrary code, whether a tool-assisted run really does what it claims.

* [Design](docs/design.md) says how the machine is modelled and where each part lives.
* [Claims](docs/properties.md) separates what is proved from what is tested, and says what is not claimed.

**Status.** Early. Every chip is written and stepped one CPU cycle and one PPU dot at a time. The CPU matches 2.56 million recorded hardware traces, every opcode included, and 91 of the 127 hardware test ROMs that report a verdict in memory pass; [each ROM's outcome is recorded](tests/expected/blargg.txt) and may only improve. Sprite DMA is missing, so few games run yet, and nothing is shown or heard: the picture and sound have no output yet. [Claims](docs/properties.md) has the test matrix and what is proved, and work is tracked in [the issues](https://github.com/mikolalysenko/ratnes/issues).

## Building

The compiler runs on x86-64-v3 Linux. It is a third-party build of an unaudited preview, so keep it in a sandbox.

```sh
tools/preview-toolchain.sh ../rattle     # pinned Rattle source and compiler, checked by hash
make dev RATTLE=../rattle/rattle         # seconds, proves nothing: for iteration only
make test RATTLE=../rattle/rattle        # the test suite, against the unproved build
make check                               # Bazel: prove every goal, then optimize
```

`tools/sandbox.sh` runs a command beside the compiler with no network, no capabilities and a memory limit. From a machine that can't run the compiler, `tools/builder.sh dev` and `tools/builder.sh test` do the same on a Linux builder over ssh. The [hosted job](.github/workflows/check.yml) proves the build on each push and runs the test suite against the checked executable.

## ROMs

ratnes ships no ROM images and none belong in this repository. The tests fetch freely distributed test ROMs by hash. To run a game, dump a cartridge that you own.

The logo was drawn by an image model. Nintendo and NES are trademarks of Nintendo, which has nothing to do with this project.
