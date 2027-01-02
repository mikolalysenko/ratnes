# Try ratnes and sentar

**ratnes** runs a cartridge, replays controller movies and measures timing.
**sentar** tries to recover a movie from a recording. Use them together to
check whether a particular sequence of button presses reproduces what you saw.

## Get started

Choose a [release archive](https://github.com/mikolalysenko/ratnes/releases)
for your computer. Each archive includes `ratnes`, `sentar`, `ratnes-route`,
a private Python 3.13 runtime, NumPy and the sentar search helpers. Extract the **whole**
archive. Keep `app` and `python` next to the executables. There are no
cartridge images in the download.

Open **guide.html** in the extracted folder for an offline walkthrough.
Choose your shell, inspect each demo input and build commands for your
own game. The guide runs locally. It leaves your files untouched until
you save a question or run a command.

| Computer | Archive suffix | Run from the extracted folder |
|---|---|---|
| Linux on x86-64 | `linux-x86_64.tar.gz` | `./ratnes --version` and `./sentar --version` |
| Mac with Apple silicon | `macos-arm64.tar.gz` | `./ratnes --version` and `./sentar --version` |
| Intel Mac | `macos-x86_64.tar.gz` | `./ratnes --version` and `./sentar --version` |
| Windows on x64 | `windows-x86_64.zip` | `.\ratnes.exe --version` and `.\sentar.exe --version` |

Use a recent x86-64 Linux system with glibc 2.34 or newer and an x86-64-v3
CPU, macOS 11 or newer, or Windows 10/11 on x64. The Mac builds have no
Apple notarization and the Windows build has no publisher signature.
Check the archive against the release's `SHA256SUMS` before opening it.
Use `sha256sum FILE` on Linux, `shasum -a 256 FILE` on macOS, or
`Get-FileHash FILE -Algorithm SHA256` in PowerShell. Compare the full hash
beside the same filename. The inner `SHA256SUMS` covers the extracted files.

For a self-test from the extracted directory, run
`./python/bin/python3.13 -I -B -X utf8 app/smoke.py .` on Linux or macOS, or
`.\python\python.exe -I -B -X utf8 app\smoke.py .` in PowerShell. It checks
the files, runs all three commands and tests a replay in a temporary directory.
Add `--planner` to test C compilation and translated search.

## Reconstruct twelve pictures

Run these commands in a writable directory containing the executables.
No game download, network access or video decoder is needed for this example.

### Linux and macOS

```sh
./sentar demo example
./ratnes info example/dots.nes
./sentar example/dots.nes example/clip.rgb --raw --start 7 --pads all --exhaustive 0 -o example/guess.rnm --review example/review.html
./sentar verify example/dots.nes example/clip.rgb example/guess.rnm -o example/check.json
./ratnes run example/dots.nes --movie example/guess.rnm --time --hash --png example/last.png --wav example/replay.wav
```

### Windows PowerShell

```powershell
.\sentar.exe demo example
.\ratnes.exe info example\dots.nes
.\sentar.exe example\dots.nes example\clip.rgb --raw --start 7 --pads all --exhaustive 0 -o example\guess.rnm --review example\review.html
.\sentar.exe verify example\dots.nes example\clip.rgb example\guess.rnm -o example\check.json
.\ratnes.exe run example\dots.nes --movie example\guess.rnm --time --hash --png example\last.png --wav example\replay.wav
```

The demo generates a small NROM program locally. Eight dots move between two
heights, one per button. A ninth dot advances each frame. The recording
begins after seven idle rows, so `--start 7` puts the search at the correct
point. Each raw frame is 256 × 240 RGB pixels. `--pads all` considers all 256
button combinations, including opposite directions. `--exhaustive 0` allows
zero mismatched pixels per picture.

Sentar can try many buttons at once. Add `--threads 4` to the search to
use up to four CPUs, or `--threads 1` to run one trial at a time. The
default uses up to eight CPUs for wide input sets.

Look for **12/12 exact pictures**, **1 matching history** and **19 movie
rows** including the idle opening. The replay ends after **563,442 CPU
cycles**. The last picture hash starts with `3cb2a35583219764`. Open
`example/review.html` in a browser to inspect the pictures side by side.

| File | What to look for |
|---|---|
| `answers.txt` | The twelve input rows used to make the recording. The search never reads this file. |
| `guess.rnm` | The replayable movie. Compare the first controller column of its last twelve rows with the answer key. |
| `guess.json` | Picture scores, candidates and the settings used for the search. Keep it beside the movie for verification. |
| `check.json` | A compact record of the independent replay check. |
| `last.png`, `replay.wav` | The final frame and captured sound. The example deliberately produces no music. |
| `press.txt`, `start.pads` | A route question and the first seven frames for the translated planner below. |

The columns in `RLDUTSBA` stand for Right, Left, Down, Up, Start, Select, B
and A. A dot means released. The all-buttons row is deliberate and tests
a combination a standard directional pad cannot normally produce.
Choose a new directory or output filename to repeat the exercise. Sentar
protects existing results from accidental replacement.

## Search for a button press

Find a goal by comparing the same frame with different inputs. This first
command works without a compiler. In PowerShell, use `.\ratnes-route.exe`
and `.\ratnes.exe` in place of `./ratnes-route` and `./ratnes`.

```sh
./ratnes-route probe example/dots.nes --start-frames 7 --buttons "A,B"
./ratnes search example/dots.nes --start-movie example/guess.rnm --start-frames 7 --buttons "-,A,B" --goal eq:0000:01 --max-depth 2 --write-movie example/press.rnm
./ratnes run example/dots.nes --movie example/press.rnm --peek 0000
```

The probe shows `0000  00  01  02`. At address `0000`, the example stores
`00` for idle, `01` for A and `02` for B. The search starts after the
first seven rows and asks for the shortest way to store `01`.
The search reports `found depth 1 moves A`. Replay prints `peek 0000=01`.
The result is about this start, allowed moves and RAM test. See the
[search guide](https://github.com/mikolalysenko/ratnes/blob/main/docs/search.md)
for multi-byte conditions, avoiding states and the limits of beam search.

## Plan a longer route

For larger problems, try a beam. It keeps the highest-scoring states at
each depth. This example starts from power-on, waits seven frames with no
buttons pressed and tries sixteen possible inputs on two CPU threads.

```sh
./ratnes search example/dots.nes --start-frames 7 --buttons "-,R,L,U,D,B,RB,LB,UB,DB,RA,LA,UA,DA,AB,A" --goal eq:0000:01 --max-depth 2 --beam 8 --score 0000 --threads 2 --write-movie example/beam.rnm
./ratnes run example/dots.nes --movie example/beam.rnm --peek 0000
```

In PowerShell use `.\ratnes.exe` for `./ratnes`. The expected answer is
`found depth 1 frames 1 moves A`. A beam can miss a valid or shorter route.
Use an existing `--start-movie` to skip setup such as a title screen. Omit
`--threads` to use up to 16 available CPUs.

For a second player, try `--buttons "-,R,-/R,R/R,RA/R,R/RA"`. Each comma
starts a move. `RA/R` means Right and A on pad 1 with Right on pad 2.
Use `--hold 3` to try three frames per move. The emulator still tests
the goal after each frame and can end the last move early.

On another game, [probe inputs](https://github.com/mikolalysenko/ratnes/blob/main/docs/route.md#find-a-goal)
from a movie with `--start-movie`. If the intro ignores input, try
`--buttons "T,A" --hold 4 --scan 600`. Try `--hold 10 --after 5` to find
effects that last after you release the buttons. Compare `--peek` readings
before and after making progress. For example,
if `0011` and `0010` are the high and low bytes of a distance, use
`--score 0011+0010 --goal ge:0011+0010:0100` to seek a distance of at
least 256. Addresses and values are hexadecimal. Try a small button set,
then widen the beam. Increase `--max-states` if a layer reaches the cap
before the best states are selected. Replay any movie you plan to use.

## Translate a game for faster search

For a [supported NTSC board](https://github.com/mikolalysenko/ratnes/blob/main/docs/route.md#which-games),
`ratnes-route` compiles the game for your computer and searches across CPU
cores. It needs a local C compiler. Use Clang or GCC on Linux, Apple Clang
on macOS, or x64 Clang with Visual Studio C++ build tools and the Windows SDK
on Windows. Set `CC` to a compiler path if it is outside your usual search
path. The built-in `ratnes search` needs no compiler.

From the directory where you ran `sentar demo example`, compare both
planner CPUs against the emulator, then search for a button press.

```sh
./ratnes-route check example/dots.nes --movie example/guess.rnm
./ratnes-route search example/press.txt -o example/translated.fm2
./ratnes run example/dots.nes --movie example/translated.fm2 --peek 0000
```

```powershell
.\ratnes-route.exe check example\dots.nes --movie example\guess.rnm
.\ratnes-route.exe search example\press.txt -o example\translated.fm2
.\ratnes.exe run example\dots.nes --movie example\translated.fm2 --peek 0000
```

Expect `19 frames equal` twice, a goal at frame 8 and `peek 0000=01`.
For your own game, start with `ratnes-route check GAME.nes`. Without a
movie this compares 1,200 frames of sample inputs. If the planner stops or
RAM differs, use `ratnes search`. A match covers only that input sequence.

Open `press.txt` to see the
starting movie, allowed inputs, score and goal. Use paths relative to
that file. The planner can also try to shorten a movie with
`ratnes-route improve QUESTION MOVIE -o shorter.fm2`. For wide searches
try `--gpu` on a computer with an OpenCL 1.2 driver. Compilation takes
time on the first run. Measure the same query a second time to compare
search speeds.

Use your own questions or ones you trust. A question can ask the compiler
to build and run a custom C file. Generated code contains game data. Keep
the cache private and out of your project. Its default location is
`~/.cache/ratnes-route` and `ROUTE_CACHE` overrides it. The planner uses
heuristics. Replay its output on `ratnes` before relying on it.

## Measure speed

From the extracted folder, try the generated cartridge or replace
`example/dots.nes` with an uncompressed game. Use the same image, inputs,
settings and machine for comparisons.

```sh
./python/bin/python3.13 -I -B app/tools/bench/speed.py ./ratnes --rom example/dots.nes --wall --seed 17 --frames 6000
./python/bin/python3.13 -I -B app/tools/bench/beam.py ./ratnes example/dots.nes --threads 4
```

```powershell
.\python\python.exe -I -B app\tools\bench\speed.py .\ratnes.exe --rom example\dots.nes --wall --seed 17 --frames 6000
.\python\python.exe -I -B app\tools\bench\beam.py .\ratnes.exe example\dots.nes --threads 4
```

The first command measures elapsed time including startup. It prints
frames per second and a multiple of the console's normal rate. By default
the emulator draws only the frames needed for output or attached devices.
Add `--extra=--draw-all` to draw every frame and `--sound` to include
audio generation. The second command runs the same beam with one and
four workers and checks that their layer reports match before comparing
times. It uses two mutually exclusive goals so every run goes the full
distance. Its logical steps per second can include moves that share work.
These are separate measurements. A recording with image matching, a wider
beam or a different game can have very different costs.

## Use your own cartridge and recording

Use an image you have the right to use. Keep the region and power-on
settings consistent across recording and replay. Start with a short segment.

```sh
./ratnes info game.nes
./ratnes run game.nes --frames 120 --hash --time --png frame.png --wav audio.wav
./ratnes movie info run.fm2
./ratnes run game.nes --movie run.fm2 --time --lag-frames
```

The first two commands need only the game. The last two also need a matching
input movie. The CLI runs offline. Use `--png`, `--wav` or the
[interactive player](https://github.com/mikolalysenko/ratnes/tree/main/tools/play)
to see or hear the result.

For video files, put **ffmpeg** and **ffprobe** on PATH. You can first try
a lossless video made from the same example.

```sh
./sentar demo video-example --video
./sentar video-example/dots.nes video-example/clip.mkv --fps native --start 7 --pads all --exhaustive 0 --lift -o video-example/guess.rnm
./sentar verify video-example/dots.nes video-example/clip.mkv video-example/guess.rnm
```

Use `--fps native` only when each picture represents one emulated frame.
For a recording beginning at power-on, start with timestamps and the
default input search. In PowerShell use `.\sentar.exe` and `.\ratnes.exe`.

```sh
./sentar game.nes capture.mp4 --frames 120 -o candidate.rnm --review comparison.html
./sentar verify game.nes capture.mp4 candidate.rnm
./ratnes run game.nes --movie candidate.rnm --time
```

Check the review before extending the search. If the opening is wrong,
check the cartridge revision, crop, timing and idle prefix first. If the
recording has compression or missing frames, an exact search can have no
match. A beam can discard a valid history. Two different inputs may give
the same visible result. A replay alone cannot identify the player or
establish cheating.

## Scope and further reading

The Linux archive carries the Rattle-built ratnes and liftcheck from the
project's hosted proof job. Its [claims and limits](https://github.com/mikolalysenko/ratnes/blob/main/docs/properties.md)
apply to the specific verified functions. The Mac and Windows executables
are optimized native Rust builds from the same emulator sources. Their
translation and compilation are **unverified**. Use the checked Linux build
for proof-related work. Sentar, its helpers and the translated route planner
are outside that proof on every platform.

`sentar --help` lists commands. Each has its own help, such as
`sentar verify --help`. Pass `--ratnes PATH` or set `RATNES` to select a
different emulator. Some advanced video analyses use Node.js on PATH.
Remote builder modes require a configured source checkout.

- [Sentar guide and recording recipes](https://github.com/mikolalysenko/ratnes/blob/main/tools/sentar/README.md)
- [Recording alignment and SMB route analysis](https://github.com/mikolalysenko/ratnes/blob/main/tools/docs/sentar/route.md)
- [Movie format](https://github.com/mikolalysenko/ratnes/blob/main/docs/movie-format.md) and [timing splits](https://github.com/mikolalysenko/ratnes/blob/main/docs/timing.md)
- [Route planner](https://github.com/mikolalysenko/ratnes/blob/main/docs/route.md) and [building from source](https://github.com/mikolalysenko/ratnes/blob/main/tools/release/README.md)
