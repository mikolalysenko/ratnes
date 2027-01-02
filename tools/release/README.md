# Building and testing a release

For installation, command examples and expected results see the
[quick start](../../docs/quickstart.md). To build from source, start at the
repository root. No cartridge files, local game index or credentials go
into the archives. The build generates its own test programs.

## What ships

Each archive contains `ratnes`, `sentar`, `ratnes-route`, a private Python runtime, NumPy,
the sentar modules, the probe, playback and search benchmarks, and the
shared library for picture comparisons and the optional SMB lift. An
[offline walkthrough](../../docs/guide.html) builds commands and route
files in a browser without accessing the game or recording.
Keep the directory together. The three commands take paths relative to your
working directory. See `BUILD.txt` for the source revision and compiler
information, `SHA256SUMS` for file hashes and `notices/` for licenses.
NumPy also supplies licenses inside its `.dist-info` directory.

`ratnes-route` launches the translated planner with the private interpreter.
The planner uses a local C compiler to build the emulator for each game.
The release test generates a cartridge, compiles it, finds a controller
sequence and replays the result with the packaged `ratnes`.

| Target | Emulator | Distribution |
|---|---|---|
| `linux-x86_64` | Rattle, optimized by the hosted check, with `liftcheck` | `.tar.gz` |
| `macos-arm64` | Native Rust, Apple silicon | `.tar.gz` |
| `macos-x86_64` | Native Rust, Intel | `.tar.gz` |
| `windows-x86_64` | Native Rust, x64 | `.zip` |

Use Linux for the [formal claims](../../docs/properties.md). The proof
covers specific functions and contracts. Beam search and sentar are
heuristics. Replaying a successful movie checks that witness. It cannot
show that a shorter or different movie is impossible.

The pinned Rattle compiler targets x86-64 Linux. On macOS and Windows,
[native.py](native.py) copies the Rust-dialect sources into a temporary
directory, removes proof syntax from those copies, adapts the library
interfaces and builds them with rustc. The lane operations are in
[lanes.rs](lanes.rs). Those builds report `native Rust, unverified`.
The native emulator uses optimization level 3, whole-program link-time
optimization, one code generation unit and overflow checks.
[profile_native.py](profile_native.py) trains a temporary executable on
generated programs with and without audio and video, plus a beam search.
The final compile uses the merged profile. Rattle uses the separate
[emulator profile](../profile/README.md). Neither the native translation
nor a matching set of test results transfers the Rattle proofs.

The Windows build uses Rust's [static C runtime](https://doc.rust-lang.org/reference/linkage.html#static-and-dynamic-c-runtimes)
for the executables in the root folder and `app/probe.exe`. The bundled
Python interpreter has its own runtime DLLs in `python/`. The other
executables run in separate directories with their own
[DLL search paths](https://learn.microsoft.com/en-us/windows/win32/dlls/dynamic-link-library-search-order#search-order-for-unpackaged-apps).
Packaging checks the built programs for Visual C++ runtime references
that a developer machine could satisfy from a system installation.

The launchers, probe, Python modules, C picture operations and C lift are outside the proofs on
all platforms. The specialized CPU/OpenCL planner in
[tools/route](../../docs/route.md) builds game-specific code from a
source checkout. The generic `ratnes search` command is included on all
four platforms. FFmpeg and Node.js are optional external tools for
particular recording formats and analyses.

## Hosted build

1. Set the same version in [src/main.rt](../../src/main.rt) and
   [tools/sentar/__init__.py](../sentar/__init__.py). Review changes to
   [runtime.json](runtime.json) as part of dependency updates.
2. Run [the release workflow](../../.github/workflows/release.yml) on
   the exact branch and revision to ship. The Linux job waits for a
   successful [check](../../.github/workflows/check.yml) on the same
   branch and commit, then uses its `ratnes-checked` artifact unchanged.
   A proof and test snapshot named `try/release-*` also exercises the
   packaging matrix. The workflow has read-only repository permissions.
3. Check the four package jobs and the comparison job. Download
   `ratnes-sentar` from the comparison job. It contains the four archives
   and an outer checksum file. The per-target artifacts also contain JSON
   test results, which are for comparison only.
4. Extract and test the archive for your machine. Use the source SHA
   recorded in `BUILD.txt` as the release target. Upload the archives and
   outer checksum file to the draft. Publishing is a separate manual step.

Example using the GitHub CLI after the check has started on `main`.

```sh
gh workflow run release.yml --ref main
gh run list --workflow release.yml --branch main
gh run watch RUN_ID --exit-status
gh run download RUN_ID -n ratnes-sentar -D release
(cd release && shasum -a 256 -c SHA256SUMS)
```

## Rebuild on a target machine

Use a clean checkout, Python 3, a stable Rust toolchain for the target
with standard-library notices, a native C compiler and `zstd`. Windows
uses Clang and the MSVC linker. The scripts run on the target OS and CPU.
They require writable work and temporary directories. The output
directory must be new or empty. Use a fresh work directory for a new
release. The commands below are for a POSIX shell, including Git Bash.

```sh
rev=$(git rev-parse HEAD)
python3 -B tools/release/build.py macos-arm64 --revision "$rev" --work "$WORK" --out "$OUT"
```

Set `WORK` and `OUT` to absolute paths first. For Intel Mac substitute
`macos-x86_64`. On Windows use `python` and `windows-x86_64`. On Linux,
download `ratnes-checked` from the successful check for that revision.
A local rebuild relies on the caller to supply the correct artifact.

```sh
gh run download CHECK_RUN_ID -n ratnes-checked -D "$WORK/checked"
python3 -B tools/release/build.py linux-x86_64 --revision "$rev" \
  --checked "$WORK/checked/ratnes-linux-x86_64.tar.gz" --work "$WORK" --out "$OUT"
```

The asset manifest pins URLs and SHA-256 digests for Python 3.13.18,
the matching full Python build for third-party notices and NumPy 2.6.0.
Cached files under `$WORK/assets` go through the same checks. For native
profile training set `LLVM_PROFDATA` to a matching executable or use
rustup's compiler tools. If they are absent the script reads the LLVM
tools URL and digest from the toolchain manifest and extracts the needed
files in the work directory. It leaves the toolchain unchanged. The CI
runner toolchain can change, so use the published hashes for the
distributed archives.

## Recheck a build

[build.py](build.py) extracts the archive into a temporary directory,
checks its file hashes and runs [smoke.py](smoke.py) with its bundled
interpreter. It checks the example pictures, recovered pads, timing,
states, sound, screenshot, exact search, parallel beam and winning movie.
To repeat this after extraction, run the self-test in the quick start.
Append `--video` to also test a lossless FFV1 recording with FFmpeg.
Append `--planner` to compare every RAM byte of the 19-frame example on
both planner CPUs and replay the translated search. This needs a C compiler.

[parity.py](parity.py) compares every picture from 119 generated programs
over 24 frames each, plus audio, final states and search keys. Each
target also replays them without drawing and checks the same state, key
and audio. Compare the JSON files from the four builds with Linux first.

```sh
python3 -B tools/release/parity.py linux-x86_64.json macos-arm64.json macos-x86_64.json windows-x86_64.json
```

For broader private testing, [library.py](../bench/library.py) accepts an
index of legally obtained cartridges. Set `RATNES_GAMES` to a directory
with `index.tsv` and `nes-zips/`. Each tab-separated row needs columns
named `zip` (archive filename), `file` (member path) and `mapper` (number).
Use the same index order on each machine. Per-row digests are optional
and should stay local.

```sh
python3 -B tools/bench/library.py /path/to/ratnes --jobs 2 --frames 600
python3 -B tools/bench/library.py /path/to/ratnes --jobs 2 --frames 600 --pairs
python3 -B tools/bench/speed.py /path/to/ratnes --against /path/to/previous \
  --list play.txt --frames 6000 --repeat 3 --seed 17
```

The library run samples a picture every 60 frames and compares replays
with and without video. It also compares one and four CPU workers on a
two-layer beam with an unreachable goal. Compare the printed aggregate
hash across machines using the same controller setting. `--pairs` drives
both gamepads in the input movie and the beam. It tests determinism on those inputs, with no claim
that each game is completable. The speed test uses process CPU time on
Unix. Repeat it with `--sound` to include audio capture.
