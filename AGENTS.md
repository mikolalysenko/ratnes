# Working on ratnes

ratnes is a hardware-accurate NES emulator written in Rattle. Read [docs/design.md](docs/design.md)
before changing anything: it fixes how the machine is modelled, and the code has to keep to it.

## Rattle is not Rust

Rattle looks like Rust and most Rust you write will compile, but it is its own language with its
own standard library, and its compiler only runs on x86-64 Linux. A checkout of its source (docs,
library, examples) is at the path your brief gives as `RATTLE_SRC`. Read these when you are stuck,
not before:

- `$RATTLE_SRC/rattle/docs/GUIDE.md` — the language in one page.
- `$RATTLE_SRC/rattle/tests/dialect/README.md` — how the Rust dialect differs from Rust.
- `$RATTLE_SRC/rattle/library/{core,alloc,std}/src` — the library. If a method you expect is
  missing, `grep -rn 'fn NAME' $RATTLE_SRC/rattle/library` before working around it.

What you need to know up front:

- Source files end in `.rt`. A crate's root starts with `#![dialect(Rust)]` and
  `#![targets("x86_64-linux")]`; other files start with `#![dialect(Rust)]`.
- In this dialect `+ - * << >>`, indexing and slicing **abort the process** on overflow or a bad
  index, as debug Rust does. Registers wrap on the hardware, so write `wrapping_add`,
  `wrapping_sub` and masks (`& 0xFF`, `& 0x7FF`) wherever a value can wrap. `as` truncates.
- A panic kills the process with SIGILL. If a test dies with that signal, look for an overflow or
  an index out of range.
- There is no `static mut`, `union`, `include_bytes!`, procedural macro or `unsafe` in this
  project. Constant tables are arrays of plain integers (`const T: [u8; 256] = [...]`), never of
  tuples or structs.
- Formatting (`format!`, `{:02X}`), `Vec`, `String`, `Option`, `Result`, `std::fs::read`,
  `std::env::args` exist. Buffered writers do not: build a `String` or `Vec<u8>` and write it once.

## How the code must be shaped

These rules exist so that the code can later be proved correct. They are not style preferences.

- **State is plain data.** Structs, fixed arrays, `Vec<u8>`, integers, bools and enums. No
  references between parts, no `Rc`, `RefCell`, `Box<dyn ..>`, callbacks, globals or statics.
- **No IO and no host state in `crates/`.** No files, clocks, randomness or environment. Only
  `src/` and `tools/` do IO.
- **Enums, not traits, for variants** (boards, addressing modes, operations). No `dyn`.
- **Small functions.** Keep each body under about 60 lines and each `match` under about 40 arms.
  Split a big dispatch into groups that call helpers. A 256-arm `match` in one function is not
  acceptable. A contract's clauses do not count towards the length; write them one term to a line
  and never join lines to get under a limit.
- **Plain control flow.** `for`, `while`, `if`, `match` with plain arms. No match guards, no
  closures that capture `&mut`, no iterator chains in the machine's logic.
- **No hidden hardware constants.** If real consoles differ on something, it is a parameter
  ([docs/nondeterminism.md](docs/nondeterminism.md)), not a literal in the code.
- **Proved code stays proved.** A function marked `#[total]` or carrying an `ensures` is checked
  by the hosted job on every push. If you change one, run `tools/prove.sh` before you finish. Never
  remove a mark or a clause, add an axiom, or mark a function `#[partial]` to get past a failure
  without saying so in your report.
- **Keep the public interfaces** in each crate's `lib.rt` unless your brief says to change them.
  Other crates and other people depend on them.

## Hardware facts need a source and a test

You will remember NES behaviour imperfectly. Treat what you remember as a guess.

- Before implementing a behaviour, read the relevant page of the NESdev wiki
  (https://www.nesdev.org/wiki/) and put its URL in a comment beside the code.
- A behaviour counts as right only when a test pins it. Say in your report which behaviours are
  tested and which are only believed.
- Mark a timing constant that no test checks with the word `UNPINNED` in a comment.

## Building and testing

You cannot compile on this machine. Use exactly these, from the repository root:

```sh
tools/builder.sh dev      # compile everything without proofs; a few seconds
tools/builder.sh test     # compile, then run the Python suite in tests/
tools/builder.sh run /work/build/ratnes-dev run /ratnes/some.file --cycles 100
```

Those builds check no proof. To have the proofs of your working tree checked, when your brief
asks for proofs:

```sh
tools/prove.sh NAME          # every proof, on the hosted job; 4 to 14 minutes, by how much changed
tools/prove.sh --test NAME   # the proofs, then the whole suite on the checked executables
```

It prints `proved`, or the compiler's account of each goal that it could not prove: what is
known there, the goal, and how to answer it in the crate's `proofs/` folder. It publishes your
tree to a scratch branch of the public repository, so it refuses ROM images, binaries and
anything that looks private; never work around a refusal. `NAME` is the one your brief gives.

They copy your working tree to a shared Linux builder and run inside a sandbox with no network.
Inside it the tree is at `/ratnes` (read-only), build output is in `/work/build`, and test ROMs
are in `/roms` (also `$RATNES_ROMS`). The builder is small and shared: runs queue behind a lock,
so compile when you have something to check, not in a tight loop, and never start more than one
at a time.

Do not ssh anywhere yourself, do not install anything, and do not try to run a Rattle compiler
locally.

Tests are Python `unittest` files, `tests/test_*.py`, that drive the built executables.
`tests/harness.py` builds synthetic ROM images so that tests need no file from outside the
repository. Never add a ROM image to the repository.

## Boundaries

- Change only the files your brief lists. If you need a change elsewhere (the `Makefile`, a
  `BUILD.bazel`, another crate's interface, `tools/builder.sh`, `tools/sandbox.sh`, CI), stop and
  say so in your report instead of making it.
- Do not run `git` commands that change anything: no commit, push, checkout, reset or stash. Your
  work is reviewed from the working tree. (`tools/prove.sh` publishes a snapshot for you without
  touching your branch.)
- Do not weaken or delete a test to make it pass. If a test is wrong, say why in your report.

## Your report

End with: what you built, the exact command and the last lines of output for each test you ran,
every hardware behaviour that is implemented but not pinned by a test, and anything you could not
finish.
