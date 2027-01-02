# sentar

[Watch the 56-second demo](https://raw.githubusercontent.com/mikolalysenko/ratnes/main/tools/docs/sentar/sentar.mp4) · [Walkthrough and interactive player](../docs/sentar/README.md) · [Public recordings](recordings.md) · [Controlled experiments](experiments.md)

**sentar** runs ratnes backwards in one limited sense. Give it a ROM and a recording.
It tries different controller inputs in the real emulator, writes a playable
[`.rnm`](../../docs/movie-format.md) and checks that movie again from power-on.
It writes a JSON report beside the movie, including where the pictures disagree
and which other inputs the search found.

The [downloadable archives](https://github.com/mikolalysenko/ratnes/releases)
include both commands, a private runtime and the optional helpers. Start with
the [twelve-picture example](../../docs/quickstart.md). It generates a cartridge
and recording with `./sentar demo example` or `.\sentar.exe demo example`.
For local commands in this guide, replace `python3 tools/sentar` with the path
to that executable. Commands in other `tools/` directories need a source checkout.

For a standalone SMB cartridge, [search a route from power-on](../docs/sentar/route.md).
Use [`route --auto`](../docs/sentar/route.md#search-a-two-warp-attempt-automatically)
for a trimmed two-warp attempt. It fits a fixed TV camera, reads the scenes
and searches from reset without a guide. It then uses the replay to refine
jump timing and rank possible starts. Check [the picture-by-picture fit](../docs/sentar/route.md#check-the-fit-to-the-recording)
in `alignment.csv`, including timing alternatives and residual errors.
For a steady 30 fps transfer with two display frames per picture, try
[`--paired`](../docs/sentar/route.md#recordings-with-two-display-frames-per-picture).
Add [`--refine-positions`](../docs/sentar/route.md#refine-controls-on-a-fixed-picture-grid)
to revisit steering and jump timing while holding the picture clock fixed.
The `route` command can also
[find a TV in a stream](../docs/sentar/route.md#find-the-tv-in-a-stream),
measure a short opening, [read a video with a guide](../docs/sentar/route.md#measure-a-guided-tv-recording)
or use a plan of measured poses and scroll. It can save every RAM snapshot,
test individual button flips and verify alternate movies against the entire
Ratnes picture and audio stream.

A match establishes that a replay fits the measured pictures under the stated
assumptions. A human, a script and an edited recording can produce the same pictures.
A mismatch can come from timing, an unmodelled button combination, a different ROM,
power-on state, palette, camera or a search that discarded the right branch.
**Never use a match or a mismatch alone to accuse a player.**

## Choose the evidence

| What you have | What to try | Output |
|---|---|---|
| An untrimmed 60 Hz [Mario stream](#mario-recording-presets) | `python3 tools/sentar game.nes stream.webm --preset smb --frames 600 -o run.rnm` | Locate gameplay, fit the opening and infer a checked segment |
| A recording and matching ROM | `python3 tools/sentar game.nes capture.mp4 --frames 120 -o guess.rnm` | A beam-search hypothesis checked by fresh replay |
| A short clip with many possible controllers | [Group unobserved buttons](#reduce-the-search-with-lifted-controller-reads) with `--exhaustive 0 --lift` | Counts and alternatives for every surviving path |
| A clean, long emulator capture | Add `--track 0 --keep-prefix --fps native` | A movie matching the measured pixels up to the first unresolved mismatch |
| Extra footage after the finish | Add [`--through`](#stop-at-a-finish-cue) with a replay cue reference | Stop at the finish and time the run when both cues agree with the replay |
| A recording with missing or extra frames | Add [`--track 20 --jitter 2`](#repair-the-capture-clock) after calibrating the error limit | A checked RNM and the clock adjustments, with every picture retained |
| A successful or partial tracking pass | [`--extend run.json`](#resume-a-partial-search) | Reopen the tail and continue with the previous geometry and controls |
| A previously aligned recording | Add [`--map prior.json`](#repeat-a-comparison-on-the-same-clock) | A new search or candidate check on the same picture schedule |
| A movie and its sentar report | [`python3 tools/sentar verify game.nes capture.mp4 guess.rnm`](#independently-check-a-reconstruction) | A fresh replay and comparison against the original measurements |
| A timer or finish cue outside the search area | [`verify --cues`](#independently-test-two-visible-events) with two rectangles | A second timing measurement from adjacent pictures, plus before and after crops |
| Two replays with the same visible events | [`verify --cues-from`](#locate-both-events-in-another-replay) with a saved check | Find the start and finish again, without supplying times for the new recording |
| A score or timer masked during extraction | [`verify --holdout`](#check-every-reading-in-a-hidden-region) | Picture counts, missed intervals and a check of whether one clock can explain the disagreements |
| Two movies from one video | [`python3 tools/sentar inputs one.rnm two.rnm`](#compare-two-recovered-movies) | Agreement on the video clock, including missed presses and extra releases |
| A known opening somewhere in a stream | `python3 tools/sentar sync game.nes video.mp4 --prefix opening.rnm -o times.json` | Candidate video and movie rows and presentation times |
| A good opening with the wrong animation phase | [Fit the Start press](#fit-the-start-press) with `--candidate opening.rnm --start 195 --fit-menu 24` | A retimed movie and alternative waits, with the gameplay held fixed |
| A menu script and no gameplay inputs | Add `--fit-menu 24` to `--track` with `--boot` or `--prefix` | Estimate the initial hold, fit the menu timing and track the game |
| Several Start positions fit the intro | [Check other Start timings](#check-other-start-timings) with `--track` and `--audit-menu 24` | Which openings also fit all recovered gameplay, and where others fail |
| Two videos with the same start or finish cue | `python3 tools/sentar splits ref.mp4 other.mp4 --mark 664,204,22,30,12 -o marks.json` | Matching transition and other plausible times, without a ROM |
| Two visible events in a replay report | `python3 tools/sentar time recovered.json 664 18542` | Elapsed console frames, video time and the effect of gaps |
| Uncertain frame alignment near a timing cue | [`--audit-clock 2`](#test-alternative-alignments) | Other possible movie rows for each picture and bounds for the two marks |
| A readable controller display | Add `--display profile.json` | A movie based on the display with gaps identified |
| A test of blind recovery | Add `--check-display profile.json` | Agreement and button timing against a display hidden during search |
| A jump that might be unnecessary | [Remove each press in turn](#remove-one-press-at-a-time) with `--audit-presses A` | The first conflicting picture or a replay that still fits |
| Long stretches where a button seems stuck down | [`--trim-holds 96 --rest-pads .,RB`](#test-long-button-holds) | A second input history that produces exactly the same raw pictures |
| Left+Right or Up+Down in a replay | Add [`--audit-opposites`](#test-opposing-directions-together) | Which opposing pairs can be removed together, with a second RNM if successful |
| A possible source TAS | `python3 tools/sentar scan game.nes clip.mp4 --tas reference.fm2 -o scan.json --review scan.html` | Intervals to review against a supplied movie |
| A fixed room with disappearing objects and two counters | [Count visible updates](#check-a-stationary-room) with `tally` | A check for more joint changes than disappearances, with crops of each transition |
| Two recordings, including a TV and a direct feed | `python3 tools/sentar compare direct.mp4 camera.mp4 -o clocks.json` | A picture-by-picture correspondence without a ROM |
| Footage that may be slowed down or sped up | Add [`--speed auto`](#recognize-a-speed-change) to `compare` or `scan` | A playback rate estimate and the number of distinct anchors supporting it |

[Synchronize](#synchronize-an-untrimmed-video) · [Transfer marks](#transfer-timing-marks-between-runs) · [TV footage](#handle-a-recording) ·
[Controller displays](#read-or-hide-a-controller-display) · [Long captures](#track-a-long-clean-recording) ·
[TAS comparisons](#look-for-a-known-tas) · [Two recordings](#compare-two-recordings) ·
[Limits and reports](#read-the-report)

### From a stream to a timed RNM

Try the [untrimmed WebM of Niftski's 4:54.299](https://archive.org/details/youtube-gWerwfLe-MU)
with your copy of the two-game cartridge. Run from the repository
root with a [built copy of ratnes](#start-with-a-short-clip). The search
can take many minutes. Use a scratch volume for the temporary frames.

```sh
combo='Super Mario Bros. + Duck Hunt (USA).nes'
video=gWerwfLe-MU.webm
ex=tools/sentar/examples
python3 tools/sentar "$combo" "$video" --preset smb-combo-stream \
    --through "$ex/kryisu-hidden.json" --cue-shift 1 -o inferred.rnm --review inferred.html
python3 tools/sentar verify "$combo" "$video" inferred.rnm --audit-clock 2 \
    --cues-from "$ex/kryisu-hidden.json" --cue-shift 1 \
    --holdout 204,22,30,12 --holdout 24,24,48,8 --holdout 152,24,24,8 \
    -o timed.json --review timed.html
python3 tools/sentar time timed.json --chart clock.svg
```

The first command [finds the game screen](#mario-recording-presets),
fits the menu, infers inputs and [stops at the axe](#stop-at-a-finish-cue).
The finish cue comes from a **different run**. The second command
checks the RNM afresh, finds the two events again and tests the clock
against pixels hidden from the search. Neither command needs the posted
time, a gameplay input file or the picture numbers of the two events.
A different recording may need a [longer search](#resume-a-partial-search).

![Timeline of gaps and repeats in the 4:54.299 reconstruction](examples/niftski-clock.svg)

To skip the search, substitute [the example movie](examples/niftski-run.rnm)
at `"$ex/niftski-run.rnm"` for `inferred.rnm` in the second command.
The [measurements](recordings.md#checking-the-clock-with-hidden-pixels)
include a check against the score, level and timer that the search could
never see. Inspect the pictures and timing uncertainties in `timed.html`.

### A complete public recording

We reconstructed [Kryisu’s recorded 4:57.976](https://archive.org/details/4-57_20261130)
twice. With the counter and all buttons masked, sentar found a
[full-length movie](examples/kryisu-hidden.rnm) from the menu onward.
It recovered **195 of 197 A presses** on the same video picture as the display,
with one extra press. Both methods put 17,908 console frames between the
two [timing cues](recordings.md#check-the-time-independently).

```sh
python3 tools/sentar 'Super Mario Bros. + Duck Hunt (USA).nes' '4 57.mp4' \
    --preset smb-combo --frames 18854 --time 664 18542 -o hidden.rnm --review hidden.html
```

![Presses, releases and whole pad agreement through the ending](examples/kryisu-run.svg)

The first movie in the chart uses the display. The second hides it.
Only **9,995 of 18,854** complete pad readings agreed. Some buttons
can stay down for hundreds of extra rows without changing the screen.
See [the full experiment](recordings.md#blind-test-on-the-same-recording)
for the calibration, counter check, extra press and two misses.

For the display-assisted reconstruction we assumed 11 idle rows.
The profile read 19,180 distinct
controller rows, with 264 repeated pictures and 296 gaps. A fresh replay
reached the ending with 107,850 points. Download the [movie](examples/kryisu-reconstruction.rnm)
and [gap list](examples/kryisu-gaps.csv). The [display profile](examples/kryisu.json)
describes this particular video layout and counter font.
In a [noisy half-size re-encode](recordings.md#degrade-the-complete-recording)
the recovered RNM was byte-identical, even with six one-row counter errors.

```sh
python3 tools/sentar 'Super Mario Bros. + Duck Hunt (USA).nes' '4 57.mp4' \
  --skip 74 --start 11 --display tools/sentar/examples/kryisu.json \
  --beam 2 --lookahead 8 --time 664 18542 -o recovered.rnm --review recovered.html
```

The standalone Super Mario Bros. ROM with a different title wait reached 8-2
before diverging. The cartridge, menu inputs and start time matter even when the
opening level looks identical.

See [real recordings](recordings.md) for recent Mario runs, a CRT camera,
a disputed clip and controls.

[Experiments and reproduction commands](experiments.md) include a five-minute
generated video with 18,000 known inputs, a reordered 30 Hz recording, a
comparison with Mesen, a two-player clip and an exhaustive test of whether
two pictures require opposing directions.

## Start with a short clip

The examples below run from the repository root with Python 3.9+, FFmpeg and ffprobe.
The basic search uses the standard library. Select a local ratnes executable via `--ratnes PATH`, `$RATNES` or
the normal build directory. The ROM can also be a ZIP containing a single
`.nes` file. sentar records both hashes and binds the movie to the cartridge.
Use a checked executable for untrusted inputs.

Recent builds keep the initial console and a ring of recent branch points
in the emulator. The [pipe](../../docs/pipe-protocol.md) accepts `snapshot`,
`recall` and `trial`. It sends a repeat marker only after comparing every
pixel with the preceding trial. The cache holds at most 256 snapshots and
16 MiB of state data. A cache miss loads the full saved bytes. With an
older ratnes, sentar detects the missing command and uses temporary files
automatically. The recovered movie still has to replay from power-on.

For beam or exhaustive searches, sentar tries sets of 16 or more inputs
in parallel on up to eight available CPUs. Set `--threads 4` to cap that
work at four CPUs, or `--threads 1` to run one trial at a time. Valid
values are 1–16. Each [`branches` reply](../../docs/pipe-protocol.md#branching-a-video-search)
contains complete child states in the original order. Unchanged rows can
be omitted from the picture. Steps that allow timing jitter, small input
sets and older pipes use individual trials. The separate lift, tracking
and backtracking algorithms have their own schedules.

For a complete example without a commercial game, try the
[12-frame test cartridge](experiments.md#when-the-buttons-are-visible).

```sh
python3 tools/sentar game.nes capture.mp4 --frames 120 --refine 1 -o guess.rnm --review guess.html
python3 tools/video export game.nes -m guess.rnm -o replay.mp4
```

On a Mac with the project's [builder](../builder.sh), build once and then run
sentar with `--builder`. Extraction sends the selected normalized screen
pictures, timestamps, video hash and search parameters to the builder.
With `--map` it also sends the selected row numbers and hashes from the earlier report.
Masks exclude pixels from scoring. **They do not redact the transferred pictures.**
The `sync`, `scan` and `verify` commands render movies on the builder and compare locally.
Input challenges send selected movie intervals, prior pads and trial controls too.
`compare` and `splits` stay entirely local.
Keep recordings and outputs outside the checkout if you want the original
files to stay local. Use trusted inputs with the development
build and set `TMPDIR` on a volume with room for the compressed frame cache.

```sh
tools/builder.sh dev
python3 tools/sentar --builder /games/game.nes capture.mp4 --frames 120 --refine 1 -o guess.rnm
```

By default the ROM and optional movie paths refer to files already on the
builder. Use `--send-rom`, `--send-prefix`, `--send-candidate` or `--send-tas` to transfer the
corresponding local file to that builder. Each flag sends the **entire** file,
including every member of a ZIP or any unused rows of a movie. The worker checks its SHA-256 and
stores it in the sandbox's temporary directory. Keep ROMs outside the checkout.
As usual, the builder also copies the working tree with its normal exclusions.

```sh
export TMPDIR="$(mktemp -d "$HOME/nas/mini/scratch/sentar.XXXXXXXX")"
python3 tools/sentar --builder --send-rom ~/games/game.nes ~/Movies/capture.mp4 \
    --frames 120 --crop auto --refine 1 -o "$TMPDIR/opening.rnm" --review "$TMPDIR/opening.html"
python3 tools/sentar --builder --send-rom ~/games/game.nes ~/Movies/capture.mp4 \
    --prefix "$TMPDIR/opening.rnm" --send-prefix --skip 120 --frames 120 --crop auto \
    --refine 1 -o "$TMPDIR/extended.rnm" --review "$TMPDIR/extended.html"
```

This continuation assumes adjacent clips at one picture per console frame.
Check the timestamp map and crop for each clip. A different opening that looks
equally good can change later play. Rerun a longer overlapping interval if the
second clip diverges. The shared builder normally times out after 900 seconds.
Start with short clips, especially with a large alphabet or `--refine`.

All output files must be new. `--report PATH` moves the JSON. All indices are zero-based.
The movie includes the known opening. Inferred rows start at `start_frame` in the report.
Run `python3 tools/sentar --help` for all arguments.

### Mario recording presets

Try a short segment first. These commands take the original stream plus
the matching image of the cartridge. All outputs are new files.

```sh
python3 tools/sentar game.nes stream.webm --preset smb --frames 600 \
    -o start.rnm --review start.html
python3 tools/sentar game.nes stream.webm --extend start.json --frames 3000 \
    -o more.rnm --review more.html
```

The presets encode assumptions from [specific digital recordings](recordings.md).
They never read game memory, load a reference TAS or read a controller display.
The fitted opening and every inferred input are hypotheses. Choose the matching
**NTSC** cartridge and layout. Use the ordinary options for a different setup.

| Assumption | `--preset smb` | `--preset smb-combo` |
| --- | --- | --- |
| Game | Standalone Super Mario Bros. | Super Mario Bros. + Duck Hunt |
| Layout | Find the game rectangle, restore eight rows of overscan on both sides vertically | Full 256×240 playfield, including the border |
| Mask | Top 64 rows for the stream graphics | Lower-left 48×24 controller overlay |
| Search window | First 1,800 pictures | First 900 pictures |
| Script before fitting | `.:40,T,.:154` | `.:12,T:6,.:155,T:3,.:260,T:4,.:162` |
| Start search radius | 60 rows | 25 rows |
| Pads | `.,R,B,RB,BA,RBA,DB,RDB,DBA,RDBA,LBA,LB` | Those pads plus `RD,RDA,RA,A,D` |
| Rescue depth | 10 rows | 12 rows |

`--preset smb-combo-stream` uses the two-game cartridge script with
the stream layout and search settings in the first column. It also
uses [earlier menu cuts](#time-the-wait-on-the-title-screen) when
automatically synchronizing. Its trial budget is 750,000 steps, up
from 390,000 for the other two presets. Check which cartridge is shown in the intro.
Two games can look alike for minutes and differ when an enemy appears.

Shared defaults are `--fps native --scale-filter neighbor --metric luma
--track 38 --pixel-limit 48 --bad-lines 1 --jitter 40 --rewind 160
--lookback 3072 --lookahead 4 --rescue 24 --keep-prefix --progress 250`.
For native raw RGB input there is no crop, overscan or resampling.
The assumptions about the pads **exclude opposing directions**. Finding
a replay this way establishes nothing about whether those combinations
occurred. Test unusual inputs separately.

Explicit options override these defaults. Use `--sync 5400` for a longer
intro. A positive `--skip` without `--sync` starts at the given picture.
Supply a crop if the game does not fill the video and automatic
synchronization is off. An explicit `--ignore` list replaces the preset
mask. Use `--fps timestamps` to follow the container times. A supplied
`--boot`, `--prefix` or `--start` replaces the opening and automatic
synchronization. With `--candidate` the preset only supplies the image,
sampling and controller defaults. Use `--extend` on its own to pick up
settings from a previous search.

### Synchronize an untrimmed video

If the initial controller sequence is known, sentar can find the end of that
sequence in the stream before inferring the next input. Use a recorded
opening with `--prefix`, or script a short NTSC opening with `--boot`.
The example below waits 40 console rows, presses Start for one row, then
waits 154. This particular opening works for our standalone Mario examples.

```sh
python3 tools/sentar sync game.nes stream.mp4 --boot .:40,T,.:154 \
    --frames 1800 --crop auto -o times.json
python3 tools/sentar game.nes stream.mp4 --boot .:40,T,.:154 \
    --sync 1800 --crop auto --frames 130 --pads .,R,RB,RBA -o opening.rnm
```

The first command only locates the start. The second reuses that procedure
and writes the assumed opening plus the inferred segment. In `sync`,
`--frames` limits the search, by default to 1,800 pictures. In extraction,
`--sync N` limits the search and `--frames` counts pictures **after** alignment.
Both searches begin after `--skip` and can stop at end of file. Use `--start N`
to take just the first N rows of a prefix. With `--candidate`, specify `--start`
to separate the known opening from the segment under test.

Sentar looks for a strong change in the last 90 rows of the opening and
checks the surrounding scene. `--anchor J` selects the transition into a
particular movie row J. The report shows up to eight ranked matches.
`anchor_video_frame` and `anchor_movie_frame` locate the change.
`transition_window_seconds` brackets it between consecutive presentation
timestamps when available. `video_frame`, `seconds` and `movie_frame` identify
the first selected observation. All frame indices start at zero.

The elapsed time from the transition sets the frame clock. The fractional
remainder, `phase`, follows the search into the clip. If a 30 Hz camera misses
the first unknown console row, `lead` inserts an unobserved input. For manual
alignment specify `--lead N` instead of `--sync`. Inspect the assumed waiting
period separately. Matching the start of a level does not determine when
the console was powered on.

A repeated restart or static menu can leave several times plausible.
`sync` exits 1 with an `ambiguous` or `no_match` report when it cannot choose.
Automatic extraction stops before writing a movie in those cases. Narrow
the interval with `--skip` or select a different anchor. Scores rank
candidates and have no probabilistic interpretation.

### Fit the Start press

A game can enter the same level on the same video picture with different
animation phases. The first enemy or animated block can then disagree
with the replay even when the player moves correctly.

Start with a short candidate. In this example its first 195 rows are
the opening. The recording includes the intro.

```sh
python3 tools/sentar game.nes stream.mp4 --candidate opening.rnm --start 195 \
    --sync 1800 --crop sync --overscan 8 --frames 130 --fps native \
    --fit-menu 60 --max-trials 90000 -o timed.rnm --review timed.html
```

The opening must end with player one pressing Start alone for one or
more rows, followed by at least two idle rows. Sentar moves that press
up to 60 rows earlier or later, within the preceding idle interval on
the early side. It preserves the press duration. It finds a transition
in the last 90 idle rows, then looks for it within ±60 rows of its old
delay after Start. Use `--anchor J` to select a specific onset in that
wait. The two adjacent pictures must both be in the wait. The combined
grid error must be less than half the change at the original transition.
An absent or tied best transition excludes that trial.

Each surviving opening is followed by exactly the same proposed gameplay
inputs on the original sample clock. The best score wins. Ties favor the
smallest change, then the earliest press. The report lists every attempt
in `menu_fit`, the original and new row numbers, and `tied_presses`.
`same_raw` compares the complete gameplay picture sequence of each scored
trial with the winner, including unsampled rows. If requested, refinement
runs **after** this comparison. The `synchronization` section always
describes the original opening. The output movie contains the revised
one. A fixed `--map` would constrain the absolute row numbers, so use a
fresh synchronization or an explicit video `--skip`.

This is a local search. It assumes the proposed moves are a reasonable
fit, and a later scene can still disambiguate tied starts. The menu
search has its own `--max-trials` frame budget. Exceeding it aborts the
comparison. Choose a short gameplay segment containing visible motion.

If you have **no gameplay movie**, use `--track` with `--boot` or
`--prefix` and `--fit-menu`. Sentar ranks every allowed initial hold
on up to 48 console steps of the original timeline. Ties favor fewer
pressed buttons and then the lower numeric pad. This is only an estimate
for fitting the menu and starting the tracker. During the search, any
input can change, including the first. Each picture still has to pass
the specified limits. Check `menu_fit.pilot` for the chosen hold and
ties. Use a small pad list. With an immediate sequence of taps or
little visible motion, fit a short candidate instead. Use `--resume`
only after the opening is settled.

### Time the wait on the title screen

Add `--menu-cues` to `--sync` with `--fit-menu` when the intro shows
a menu appearing, then disappearing just after Start. For example,
the [two-game cartridge stream](https://www.youtube.com/watch?v=gWerwfLe-MU&t=17s)
shows the selection screen, the title, the world number and gameplay.
The first level can look identical after several different waits.

Sentar measures the largest cut during up to 600 idle rows before
Start and another in the first 32 rows afterwards. For a script with
Select presses during that wait, the observation window extends across
the toggles up to 1,200 rows. The fitted Start can still move only in
the final idle stretch after Select. Sentar searches for
each pair of adjacent pictures near the expected time, relative to the
final transition. It ignores weak, missing and closely tied matches.
The interval from the first cut estimates the total wait. The interval
from the second estimates how much of it follows the button press.
This assumes the second cut follows the press by a consistent delay.

The lowest gameplay score still wins. Among those tied, prefer
the smallest sum of absolute timing errors, then the usual shortest
change to the script. A skipped or duplicated picture can shift a cut.
Check `menu_fit.cues`, the signed interval differences in
`menu_fit.cue_errors` and the original list of `tied_presses`.
These cues never remove alternatives from the list. A short or edited
intro may give no useful evidence.

### Check other Start timings

Use `--audit-menu N` with `--track` to test the final movie against nearby
Start positions. It uses the same transition test as `--fit-menu`. It
keeps every gameplay input, picture assignment relative to gameplay,
mask and image limit fixed. The original opening stays in the output.
You can also check an existing reconstruction with its picture map.

```sh
ex=tools/sentar/examples
python3 tools/sentar 'Super Mario Bros. + Duck Hunt (USA).nes' '4 57.mp4' \
    --preset smb-combo --candidate "$ex/kryisu-hidden.rnm" \
    --map "$ex/kryisu-hidden.json" --track 38 --audit-menu 25 \
    --max-trials 390000 --review alternatives.html -o alternatives.rnm
```

The report's `menu_audit.attempts` lists the nearest alternatives first.
`fits` means the alternative passes every observation, and `same_raw`
compares the entire gameplay picture chain, even in gaps. A mismatch
records the first failing step and the video pictures assigned there.
An absent or ambiguous menu transition leaves a timing unresolved.
The check has a separate `--max-trials` budget. When that runs out the
movie is still saved and the audit status is `trial_limit`.

In `--review`, use **Compare Start timings** to see where an alternative
first fails. Switch between the failed trial and the saved replay to
inspect both differences against the recording. The page samples one
trial at each of up to eight distinct late failures. The JSON report
lists all attempted positions.

Choose a comparison that begins **after** the menu wait. Leave out
`--preroll` and `--resume` for this check. Even if every tested opening
fails, another press duration, gameplay sequence or clock may match.

### Transfer timing marks between runs

Use `splits` when you can identify a timer appearing, a scene changing or
another visible event on **one** recording. Give it the first reference
picture showing the change and a rectangle around the feature. Sentar looks
for that change in another recording, without a movie, ROM or predicted
finish time. A single mark works for synchronizing two starts. Multiple
marks must occur in order but can be arbitrarily far apart.

For [two Mario recordings](recordings.md#transfer-the-start-and-finish) we
used the timer appearing at 400 and the sprites vanishing at the axe.

```sh
python3 tools/sentar splits '4 57.mp4' stream.webm \
    --mark 664,204,22,30,12 --mark 18542,205,96,47,64 \
    --crop 686,0,1234,1080 --overscan 8 --shift 2 \
    -o splits.json --review splits.html
```

Each `--mark FRAME,X,Y,W,H` uses an absolute, zero-based reference picture
number and normalized screen pixels. Use `--ref-crop`, `--ref-corners`,
`--ref-overscan` and `--ref-skip` for the first video. The corresponding
unprefixed options apply to the second. Keep the preceding picture of
each event. The review shows it beside the onset, outlines the rectangles
and lets you inspect alternative matches.

For each mark, sentar samples up to 64 changing pixels, using each pixel's
most changed channel. The directed change measures how far the target moves
from preferring the before picture toward preferring the after picture.
A perfect transition scores 1 before penalties. `--min-change` defaults to
0.35. Color errors in the rectangle and the scene reduce the score, as do
missing edges elsewhere on the screen. This helps distinguish a small
object disappearing from the entire room going dark. The winning shift
is shared by the two pictures. Crossfades, similar levels and moving
cameras can still fool it.

The report ranks complete sequences by summed score. A margin of 0.05 or
less between the two best sequences gives `ambiguous`. No complete sequence
gives `no_match`. Both exit 1 with a report and no elapsed time. Review the
top matches and narrow the search by trimming the interval if needed.

For an aligned sequence, `elapsed` gives both recording clocks between the
first and last marks. The sampling range allows the event to have occurred
anywhere between consecutive observations. It excludes clock drift and
misidentification. `--map recovered.json` also gives console time if the
second video has a verified extraction covering both pictures. The video
file hash must match. Check the replay and its alignment independently.

### Time two events

Pick the first **source video picture number** that shows each event,
counting from zero before any trimming. Use `--time FIRST LAST` with
`--review` during extraction to include the two pictures and their
immediate predecessors in the HTML. The same calculation is available
afterwards with no ROM, emulator or video.

```sh
python3 tools/sentar time recovered.json 664 18542
python3 tools/sentar time recovered.json 664 18542 --json
python3 tools/sentar time tools/sentar/examples/kryisu-hidden.json --chart clock.svg
python3 tools/sentar time tools/sentar/examples/kryisu-reconstruction.json 664 18542 \
    --video '4 57.mp4'
```

Omit both numbers to use the saved marks. `--chart` plots cumulative
movie steps minus source picture intervals from the first mark. Each
skipped step adds one, and each repeat subtracts one. A steady slope
is normal when the rates differ, including a 60 Hz recording of an
NTSC console. This chart uses the picture schedule, independently of
the timestamps or the search's clock adjustments.

The [full recording](recordings.md#check-the-time-independently) yields
17,908 console frames or **4:57.976**, against 17,878 intervals in the MP4.
Sentar subtracts the two movie row numbers and divides by the region's
[rational frame rate](../video/presets.py). The comparison clock uses
timestamps or the explicit frame rate and is absent with `--fps native`.

`--time` on a video also looks up the two **original presentation times**
and their predecessors where available, even with `--fps native`. This
separates the file's playback clock from assumptions made during extraction.
Use `time --video` to request these times later. The file hash must match.
Compact records also work with `time` and `splits --map`. They store the
picture positions without per-picture timestamps, so supply the recording
to look up the video time. A repeated timestamp or a missing predecessor
prevents a sampling range on that clock.

For an event first seen at row 104 after row 101, the earliest possible
onset is 102 and the latest is 104 on this alignment. The timing report
uses both endpoints' windows to bracket the elapsed frames. If either
mark lacks a prior observation or repeats the preceding movie row, there
is no such bracket. This range only accounts for missing observations.
A wrong alignment, replay divergence or different timing rule can move
either event. Inspect the images and check the category's rules.

### Test alternative alignments

The tracker returns one clock. A stationary frame can fit more than one
row. With `--audit-clock N` (1–16), sentar checks every recorded picture
against each movie row up to N positions earlier and later, including rows
left unsampled by the search. It keeps only placements that can appear in a
complete nondecreasing sequence. No source picture can be discarded. This
audit allows repeats and gaps regardless of the original drift budget. It
holds the movie, masks, registration and image limits fixed.

For a marked interval, `time` also gives separate lower bounds for
unsampled steps and repeats across those ordered alignments. Each
bound comes from a dynamic program over the possible rows, allowing
the two endpoints to move. The two minima may occur on different
alignments. These counts depend on the recovered movie and the
search radius. A recording can have other explanations.

```sh
python3 tools/sentar game.nes video.mkv --track 20 --jitter 4 --audit-clock 2 \
    --frames 600 --time 60 480 -o timed.rnm --review timed.html
python3 tools/sentar verify game.nes video.mkv timed.rnm --audit-clock 4 \
    --time 60 480 -o clock.json
python3 tools/sentar time clock.json 101 340
```

The audit works with `--track`, `--backtrack` and `--exhaustive`. With
`--candidate --track T`, the supplied movie must meet the hard limits.
It is checked once on the supplied schedule and once more by replay.
There is no attempt to repair failed rows. Use the same crop, masks and
sampling as the extraction. To test the pictures just before a start,
combine `--map`, `--candidate` and `--preroll N`. That adds N preceding
video pictures and N preceding console rows to the comparison, paired
one to one. It needs a map starting at its first sampled row.

In the JSON, `clock_audit.alternatives` lists each movable picture and
its possible movie rows. Any omitted picture is fixed in this test.
Combining two individually valid choices can still be impossible.
`timing.clock_audit.mapped_range` gives the shortest and longest intervals
between the sampled marks over **complete** placements. The separate
`frame_range` includes unsampled rows where each event might first
have appeared. It is absent if any placement lacks a distinct preceding
row at either mark. These ranges do not cover a different input history,
a different definition of the event, or drift outside the tested radius.
Rerun `verify --audit-clock` to recompute the test. A plain `verify` exports
the basic verification record without any earlier audit results.

### Align the start

The first selected picture is the **output of the first unknown input**. By default
that is movie row 0. For a clip taken in the middle of gameplay, supply the known
opening. No input after the requested prefix is used.

```sh
python3 tools/sentar game.nes clip.mkv --prefix opening.fm2 --start 190 \
    --frames 75 --pads .,A,B,BA,R,RB,RBA,L,LB,LBA --beam 8 --lookahead 2 -o segment.rnm
```

- `--skip N` discards N **video pictures** first. `--frames N` takes exactly N more.
- `--start N` supplies N **console frames** of idle input. With `--prefix`, it
  uses the first N frames of an RNM or FM2 movie. Omitting N uses the entire prefix.
  ratnes checks the ROM binding and writes the power-on settings. Use frame movies
  that [pipe can record](../../docs/pipe-protocol.md), without cycle events.
- `--find-start N` tries 0 through N additional idle frames against up to eight
  initial steps, assuming no input in the sample. It takes the earliest tied offset.
  A frozen title screen can leave many offsets tied. An arbitrary mid-game state
  cannot in general be recovered this way.
- `--pads` is the alphabet of allowed controller bytes. Use `.` for idle and
  combinations of `RLDUTSBA` for Right, Left, Down, Up, Start, Select, B, A.
  The default `--pads common` tries 46 choices. These include any zero, one or two directions
  with any combination of A and B, plus Start alone and Select alone.
  `--pads all` includes all 256 bytes. `--pads no-opposites` tries all 144 bytes without
  Left+Right or Up+Down. The allowed inputs depend on the controller and category.
  No resets, subframe inputs or game-specific RAM rules
  are inferred.
- Player two stays released by default. `--pads2` takes the same choices as
  `--pads` and tries their Cartesian product. For example, `--pads .,R,RA
  --pads2 .,R,RA` tries nine pairs per state and frame. Using `all` on both
  tries 65,536 pairs **per state and frame**. Start with small sets.
  With two players, the report writes each joint input as `P1/P2`, such as
  `R......./.......A`. Keep these pairs together. An opposing row is one on
  which at least one player holds an opposing pair on their own controller.

### Handle a recording

```sh
python3 tools/sentar game.nes phone.mp4 --skip 15 --frames 90 \
    --corners 145,67,1150,85,130,660,1152,670 --overscan 8 --shift 1 \
    --ignore 0,0,256,24 --jitter 1 -o attempt.rnm
```

- `--crop auto` asks FFmpeg to detect black bars over up to 300 pictures.
  If the opposite edges imply a centered 4:3 or square-pixel viewport within
  four pixels, sentar can put back small asymmetric black margins belonging
  to the game. This assumes ordinary centered padding.
  Inspect the resulting `settings.crop`. A dark game can fool the detector.
  Use `--crop X,Y,W,H` for known borders, or `--corners` for the four fixed corners of
  a TV, in source pixels ordered top left, top right, bottom left, bottom right.
  FFmpeg rectifies and area-resamples the screen to 256×240.
- For an emulator enlarged by nearest-neighbor scaling, try
  `--scale-filter neighbor`. It samples a pixel near each center, avoiding
  averaging across uneven pixel boundaries. It can amplify camera noise.
  Use `--ref-scale-filter` for a second video's reference.
- `--crop sync` uses a large transition in the supplied opening to find a
  stationary game screen inside a stream layout. Use it with `sync` or
  `--sync N`. Sentar compares changes in a low-resolution pass, measures
  the strongest matching rectangle again at full resolution and decodes
  that rectangle for synchronization. This first pass sees the entire
  frame. Use a fixed crop for an experiment that must hide an overlay
  throughout. The geometry estimate can use a different occurrence of
  the scene than the timing anchor. Check `screen` and `crop` in the sync
  report. Small sprites, slow fades, a moving camera or a change of
  layout can defeat detection. Set `--overscan` separately.
- `--overscan 8` maps a 224-line picture to rows 8–231. Repeat `--ignore X,Y,W,H`
  for internal overlays in NES coordinates. `--shift N` allows up to N pixels of
  per-picture translation and excludes that margin on each side. It can hide real
  motion, so leave it off for stable recordings.
- `--calibrate N` during synchronization fits one scale and translation for the
  entire clip. It uses the last aligned opening picture before the unknown
  inputs, independently moving each edge by up to N normalized pixels
  (1–24). Supply a crop or corners first. The report records the left, top,
  right and bottom offsets, the fitting pair and excluded borders. Sampling
  uses nearest pixels. Large overlaid graphics, a nearly blank frame or very
  different colors can bias the fit. Compare with calibration disabled.
- `--metric edges` helps with TV colors and blur. It compares the direction of
  brightness changes five pixels apart, looking for a change of the same
  polarity within two pixels. Each missing edge costs 128. One eighth of the
  ordinary color score helps distinguish flat screens. This affects ranking.
  The replay report still shows measured RGB error. This ranking mode
  cannot be used with hard limits.
- `--metric luma` compares brightness, which can survive video compression
  better than color. It rounds `(77R + 150G + 29B) / 256` to an integer.
  It can miss color changes of equal brightness. With `--track` or
  `--backtrack`, the 8×8 bound applies to luma and the report adds
  `worst_luma_mae` alongside the RGB measurements. The exact picture
  count and heat map always use RGB. `--exhaustive` only accepts RGB.
- With `--track` or `--backtrack`, add `--pixel-limit 48` to reject
  individual differences above 48 levels in any visible RGB channel
  (or in brightness with `--metric luma`). This can detect a shifted
  sprite even when its tile average still fits. Use `--bad-lines 1`
  to allow those larger differences on at most one scanline per
  picture. **Every visible pixel still counts toward the tile bound**.
  Choose limits using a known good replay of representative footage.
  Low-resolution video and chroma subsampling can affect several lines.
- By default, presentation timestamps relative to the first selected picture are
  rounded to the nearest console frame at the [region rate](../video/presets.py).
  A 30 Hz video can leave every second input unseen. The search branches on those
  steps too. Multiple observations of one step must all fit. Use `--fps native` for
  one picture per step or `--fps 60000/1001` to replace incorrect timestamps.
  `--raw` takes a headerless 256×240 RGB24 file at native rate unless overridden.
- `--jitter N` lets the count of emulated frames deviate from the timestamp map
  by at most N. In the beam, each observed step after the first can repeat the previous
  picture or advance two frames holding the same input. Both cost a penalty.
  The [long-run tracker](#repair-the-capture-clock) uses a local timing search.
  This handles occasional duplicates or drops with misleading timestamps. It
  does not model edits, rolling shutter, interlacing or blended frames.

### Read or hide a controller display

Use `--display profile.json` for a recording with a readable button overlay.
The profile describes the normalized 256×240 screen, after crop, perspective
and overscan, before optional fine calibration. This mode reads one pad.
Buttons omitted from the profile are assumed released, so include every
button that could matter. For example, these are the two face buttons on
one layout. Use the [complete profile](examples/kryisu.json) for Kryisu.

```json
{
  "buttons": {"A": [36,233,1,1], "B": [31,233,1,1]},
  "threshold": 210,
  "pressed": "light",
  "margin": 18,
  "ignore": [[0,216,48,24]]
}
```

Each rectangle is `[x,y,width,height]`. Match the average brightness of
each button against `threshold` in 0–255. Brightness is the integer part of
`(red + 2×green + blue) / 4`. Use `pressed: "dark"` for dark active buttons.
If any measurement is closer to the threshold than `margin`, the readout
is unknown. Use `ignore` to cover the entire overlay. The tool also
excludes button and counter boxes, including a margin for `--shift`.

An optional `counter` gives the leftmost digit's `x` and `y`, its `width` and
`height`, horizontal `step`, number of `digits`, brightness `threshold` and ten
integer `templates` for digits 0 through 9. A dark pixel sets bit
`row × width + column` within that digit. Bit zero is the top left. This
recognizer requires exact glyph masks by default. It accepts up to nine digits, each
at most 256 pixels. It assumes one count per input row and no wraparound.
It can interpolate up to 30 consecutive unreadable counter pictures between
known endpoints. The counter cannot run backwards or advance by more than
30 rows beyond the number of pictures elapsed. Split the capture if it does.

Repeated observations share a row. A missing or unreadable row gets the
union of its closest readable neighbors and optional `--gap-pads` choices.
Conflicting readings become alternatives. The beam tries these inputs against
gameplay. When adjacent readings agree, a hidden tap can still be missed.
Inspect `inputs[].source` and `tried`, plus the report's `display` counts.
`--start` still sets the initial state. A displayed counter value does not
reconstruct missing gameplay before the clip.

For a **zero-based movie row counter** and an idle unseen opening, use
`--counter-start N` instead of manually setting `--start`. This checks up
to N pictures after `--skip` for a counter in 0–30, either at the beginning
or immediately after a decrease. Four more readings must confirm the new
sequence. Each increment must be 0–4 and the five readings must span at
least two steps. Multiple starts or no start stop the search. Narrow the
window or provide the opening manually. The report records the assumed
idle prefix and the five readings. A one-based, unrelated or deliberately
altered counter can give a plausible but wrong start.

If recompression damages the digits, try `--fit-counter` with `--display`.
This fits two brightness levels per picture, rejects contrast below 40
levels and ranks the ten templates by how strongly the wrong pixels
disagree with the fitted threshold. A digit with a cost of at least
0.75 times the contrast is discarded. At most eight numbers survive.
A separate search chooses a nondecreasing sequence of these readings.
Deviating from the timestamp cadence costs 0.10 per row in normalized
brightness units. This can correct a damaged glyph or smooth away a real
timing irregularity. Check the original, nearest and selected readings in
`display.counter_fit.edits` and compare with a strict run. Counter fitting
never uses the game, a TAS or the button readings to choose the digits.

To **evaluate blind inference**, use `--check-display profile.json` instead.
The solver gets the exclusion rectangles and uses neither the buttons nor the
counter for timing or input selection. After independent replay, the client
measures agreement at each readable video picture. `display_check` reports
button equality, matching press and release times, extra and missing events,
and the modal difference between the visible counter and movie row. Edge
scores compare adjacent readable video pictures. They do not resolve a tap
between samples. A display can be inaccurate, delayed or edited.

### Track a long clean recording

```sh
python3 tools/sentar game.nes capture.mkv --fps native --track 0 \
    --rewind 96 --lookahead 3 --max-trials 200000 --keep-prefix -o trace.rnm
```

Tracking starts on the timestamp map and tries to hold the last input. When a
picture fails, it restores earlier checkpoints to try taps, releases, chord
changes and changes in hold duration. The search can revise up to a recent
window of `--rewind` rows, bounded by `--max-states`. The current state and
an optional shared trial checkpoint use space in that window. Lookahead
helps rank repairs. Every accepted row still has to pass the same local
8×8 bound as `--backtrack`. Only one path is retained.

Use `--lookback 3072` to reconsider older releases of a direction. A short
pause while running can change the outcome of a turn many seconds later.
For each controller axis the tracker looks for a release of 1–16 rows
followed by at least 32 rows in the same direction, beyond the ordinary
rewind window. It moves the release up to four rows either way and tries
holding, releasing or reversing at the new mismatch. The other buttons
stay on their original rows. Every proposal must use allowed pads.

After a reversal followed by an unchanged pad for at least 64 rows,
the tracker also revisits the last 16 rows of the approach to the
turn. It tests a one-row reversal or pause followed by a release just
before turning. Both changes may be invisible until motion resumes.

This keeps one extra checkpoint per 64 rows, subject to `--max-states`.
The horizon is measured in **console rows** within this search, so a
continuation may also need a longer `--resume`. The tracker plays through
every intervening observation and rebuilds dependent checkpoints and
the replay hash after a change. It spends the same `--max-trials` budget
as other repairs. Inspect `search.history_attempts` and
`search.history_repairs` in the report when this search runs. The default
outside the Mario presets is `--lookback 0`.

Use `--rescue 8` to try several histories in the last 16 available rows
when cheaper local repairs fail. This is an additional beam, ranked by
how long holding each new pad continues to match, with fewer opposing
inputs and fewer changes breaking ties. Use `--rescue-window N` to change
the depth, still bounded by the retained checkpoints. If those rows cannot explain
the mismatch, it can reopen up to 48 rows by varying just one directional
axis on one controller at a time. It also tries pairs of directional
taps around the start of longer holds in the retained history. A small
change there can take many pictures to become visible. These searches
share the trial budget. The beam can use fewer branches, or none, if the checkpoint ring already
occupies the available `--max-states`. The saved movie is still only
one witness.

Try `--rescue-ahead 12` with `--rescue` for bursts of rapid input changes.
After the beam finds a match it can test up to 12 more rows from the
surviving states, branching on every allowed pad. It stops before a layer
that might exhaust the trial budget, or at the last matched picture if
the next layer fails. This can avoid repeatedly searching the same window.
`--lookahead` still ranks the branches by trying a single continuation.
The extra beam depth costs trials and is off by default.

With RGB and `--track 0` a single different unmasked channel fails. Use a calibrated
positive bound for a noisy screen, or try the beam if a single damaged
frame would stop the search. Tracking failure never proves impossibility.
`--keep-prefix` saves the verified part if at least one observation fit.
The exit code is still 3. Resume with `--prefix trace.rnm`, taking an overlap
with `--start` and `--skip` if a visually silent early choice may have caused
the failure. Use the picture map to count rows when the frame rates differ.

### Repair the capture clock

If a capture device drops frames or repeats them with new timestamps,
try a small amount of timing freedom on a short, well-aligned clip.

```sh
python3 tools/sentar game.nes capture.mkv --track 0 --fps native --jitter 2 \
    --rewind 32 --keep-prefix --time 100 600 --review timing.html -o timing.rnm
```

This allows the assigned console row to move up to two rows in either
direction from one picture per step. Omit `--fps native` to measure that
offset from the presentation timestamps. The tracker keeps **every**
observation and requires each one to meet the same image bound. It can
associate two observations with one row, split a group at a transition,
or insert up to three unseen rows at a mismatch within the drift bound.
It can also revisit an unseen row or try a button change on either side
of a gap. The corrections are local. They can miss a cut, infer a timing
change where the buttons changed or put a gap at the wrong end of a
stationary scene.

With `--rescue`, the tracker can also withdraw a recent gap and
reconsider an earlier pause together with a later change of direction.
During a long hold it can try a brief release of A or B up to 96 rows
back. A stationary scene can hide such a press. With lookahead enabled
the tracker can preview up to 24 additional rows to reach the next
visible change before assigning another repeat.
This helps when an input whose effect was initially invisible eventually
changes a sprite's position. To reach those earlier inputs increase
`--rewind` and the trial budget. `search.withdrawn_gaps` counts successful
withdrawals. Only the final edits appear in the list below.

When one to three missing rows coincide with a new input and an equal
number of repeats, the distant clock can look correct. After simpler
repairs fail, `--rescue` with `--jitter` tries moving such a group onto
one row. It tests two nearby input changes in the previous six rows.
Similarity between recorded pictures only suggests the edit. The replay
must pass the image limits for **every** member of the group. See
`search.stutters` for successes and `search.clock_edits` for the changes
in offset.

Another failure can show up much later. Two identical pictures might
have been a repeat, or an unobserved row might belong between them. The
next moving object can expose the error. With `--rescue`, sentar revisits
up to 16 earlier input changes in the last 128 rows, subject to the
available checkpoints. It tries pairing adjacent observations on one
row or inserting a gap, with the neighboring pads. Every reassigned
picture and the entire held-input preview must fit. The drift limit
applies at intermediate edits as well as at the end. `search.retimed_windows`
counts successful repairs of this kind.

Sometimes a nearby repeat and gap cancel out. In a window of up to
15 console rows the tracker can retry an earlier pause before a brief
turn, including a change in how long an action was held. It can move
internal observations by up to two rows, preserving their order,
the endpoint assignments and the drift limit. It chooses a placement
with the least total clock adjustment, then the least movement from the
prior map. It rejects a repair if it needs more total clock adjustment
than the original. `search.balanced_windows` counts this subset of the
retimed windows.

`search.clock_edits` records the first affected video picture and movie
row of each adjustment. A positive `shift` moves that picture later in
the movie. `drift` is the running offset and `preview_matches` counts
the nearby observations used to choose it. `slips` sums absolute changes,
so a drop and a repeat count even when their offsets cancel. The timing
report also gives the interval before corrections and the net change.
Treat these as alternative clock hypotheses. Inspect the original
timestamps and both sides of the transition before timing a run.

`search.costliest` lists up to ten steps that took at least 100 trials
each. `video_frame` is the first observation at that step, `rewind` is how
far back the accepted repair started in console rows, and `resolved`
means the search advanced or revised its alignment at that point. Later
edits can supersede that choice. These counts describe search effort
and do not measure the likelihood of a splice.

### Resume a partial search

The simplest continuation uses a full tracking report from the same recording.
When a hold fails and tracking stops, check `search.rejected`. The review
shows the source, rejected hold and difference in a separate panel.
These measurements use no local shift and describe one failed prediction.
The verified movie ends before it. This prediction can be absent when the
budget ran out before a picture was tested.

```sh
python3 tools/sentar game.nes capture.mkv --extend partial.json --resume 64 \
    --frames 610 --max-trials 375000 -o continued.rnm --review continued.html
```

By default `--extend` expects the same-stem RNM. Use `--prefix` to give
a different location. On the builder, supply `--send-prefix` for a local RNM.
The report stays local. Sentar checks the movie, ROM image, region and video
against the previous report. It reuses the sampling and image settings,
pad lists and tracking budgets. Override the search limits when necessary.
The previous display masks are kept. Repeat `--check-display` if you want
new held-out numbers.

The default overlap is 96 movie rows or the available length if shorter.
If that starts on an unsampled row, sentar backs up to a sampled one.
It includes repeated pictures of that row. Check `continuation` for the
selected row and picture. The timeline is fitted again from that point.
Only the new comparison interval appears in this report. Use
[`--map` with both reports](#repeat-a-comparison-on-the-same-clock)
to check the whole movie. You can also select the overlap manually.

If the last report covers too few rows, repeat `--extend` with earlier
reports in order. For example, `--extend partial.json --extend continued.json
--resume 1400 --lookback 3072` can reach back into `partial.json` while
using the movie, settings and controls from `continued.json`. The same
coverage and movie links as `--map` are checked. The new picture count
must include the overlap. Increase `--frames` accordingly.

For example, suppose `partial.rnm` contains 3,032 rows from a recording
with one picture per console step, starting at power-on. To reconsider the
last 64 rows, start reading the video at picture 2,968.

```sh
python3 tools/sentar game.nes capture.mkv --fps native --prefix partial.rnm \
    --resume 64 --skip 2968 --frames 610 --track 0 --rewind 96 --rescue 128 \
    --pads B,BA,RB,RBA,LB,LBA,DB,DBA,RLB,RLBA,RDB,LDB,RLDB,L \
    --max-trials 375000 --keep-prefix -o continued.rnm --review continued.html
```

Sentar plays the first 2,968 rows unchanged. It tries each of the final
64 pads of the prefix before other choices and checks it against the
recording. It can revise those guesses when a later picture disagrees.
`--frames` includes the overlap. `search.resumed` counts the guesses
covered by the result and `search.revised` counts how many changed.
Each of these rows records its `previous_pad` next to the new `pad`.
The review includes pictures at the first changed inputs.
The original file is untouched. Use an input alphabet covering the
reopened rows. A small alphabet can greatly reduce the cost.

With `--rescue` and either `--resume` or `--jitter`, the short beam tries the already
accepted continuation after each proposed change. This can reveal a
single tap even if holding that tap for another row would fail. The
beam keeps one guess for each distinct forecast state, up to its width.
Only the chosen row is carried forward. Two guesses that converge on
this forecast may respond differently to other future inputs.
On a flexible clock, rescue also tries a pause between opposite directions
and revisits old turns together with the release of a recent A or B press.
It can try reversing direction on the same row as that press. During
an isolated reversal the local beam can vary short pauses on approach
and adjust their duration after the turn while preserving action buttons
and the other controller. See `search.coasting_turns` for those recoveries.
Those edits can be dozens of frames apart. If movement involved both axes,
it can try them together around the release of a held button, preserving
the other buttons and the other controller. This is useful when approaching
a ladder or pipe. `search.crossings` counts these extra searches. The same
trial budget and image limits apply to every revised input sequence.

This needs `--track` and `--prefix`. Omit `--start` and `--sync`.
When timing differs, find the appropriate `--skip` from the previous
report. The new fixed timeline begins there. Check for phase shifts on
recordings with skipped or duplicated pictures. Only the part starting
at the overlap is compared on this pass. Use `--candidate` on the entire
result for a final independent check.

### Check or improve an existing movie

Use `--candidate` to measure an existing RNM or FM2 against a recording.
This is useful for checking a recovery made in chunks, measuring errors on a
known control recording, or doing a later audit without repeating the beam search.

```sh
python3 tools/sentar game.nes capture.mp4 --candidate guess.rnm --frames 120 \
    --review checked.html -o checked.rnm
python3 tools/sentar game.nes clip.mkv --candidate guess.rnm --start 190 --frames 75 \
    --refine 1 -o revised.rnm
```

The supplied movie determines the initial state and the inputs to compare.
The first selected picture corresponds to row `--start` (default 0). The output
includes the opening through the final comparison. Later rows are omitted.
Use ordinary gamepad inputs without resets or other commands in the selected
rows. The timing must be fixed. Use `--map` to retain a previous alignment
that included clock adjustments. This mode takes the place of `--prefix`
and the initial search. It also works with `--sync` and a supplied `--start`.

By itself, this checks just one movie and records its actual controller bytes.
Even a poor fit can exit 0. Compare `pictures` and the visual review.
With `--candidate`, `--pixel-limit T` is diagnostic. Read
`summary.line_check` for the number of affected pictures and violations
of the requested allowance, and `pictures[].over_limit_lines` for each
picture's zero-based line numbers in emulator coordinates. The review
includes up to 12 early examples.
`--audit` checks alternatives and `--refine N` can also change the supplied
inputs in the output copy. In those cases the chosen pad lists must include
every candidate input in the segment. On the builder, use `--send-candidate`
for a local file. The report records the source movie's `candidate_sha256`.

### Independently check a reconstruction

Use `verify` to play the RNM again and remeasure each selected picture without
repeating a potentially expensive input search. By default it reads the
same-stem JSON beside the movie. An extraction report or a compact verification
record works. Use the exact source encode and cartridge.

```sh
python3 tools/sentar verify game.nes capture.mp4 guess.rnm --review comparison.html
python3 tools/sentar verify game.nes capture.mp4 guess.rnm --record guess.json -o compact.json
python3 tools/sentar verify --builder /games/game.nes capture.mp4 guess.rnm \
    --send-movie --record compact.json
```

Only a successful check writes the optional compact record or review.
With `--builder`, `--send-movie` transfers the local RNM. Otherwise give
the path to the movie on the builder and, if different, a local `--record`.
Keep recordings outside the checkout.

The `check-v1` record binds the video, ROM image, movie and raw replay
pictures by SHA-256. It stores the selected viewport, masks, registration,
error settings, event marks and the picture numbers where the clock changes.
Rows between changes advance one for one. It also binds the complete list
of image measurements, positions and times. A different FFmpeg build can
decode the same video differently. For a partial extraction the check covers
only the returned prefix and omits the whole-capture digest. The raw replay
check starts at `start_frame` and covers even unsampled movie rows from
there onward. Earlier rows are played from power-on to get there.

This reproduces a comparison, including a poor one. It cannot authenticate
an untrusted recording or record, establish which inputs were unique,
or repeat a button audit. Read the full report for those search results.
The regenerated review shows one candidate. Use `--map` with the compact
record or the full report for new searches or different error settings.

### Independently test two visible events

`verify --cues` compares the picture before each mark with the first
picture showing the event. Choose two rectangles in normalized NES
coordinates. For these comparisons only, they **override the masks**.
This lets you check the timer after recovering gameplay with the HUD
hidden. Anyone receiving the HTML can see those crops.

```sh
python3 tools/sentar verify 'Super Mario Bros. + Duck Hunt (USA).nes' '4 57.mp4' \
    tools/sentar/examples/kryisu-hidden.rnm --time 664 18542 \
    --cues 204,22,30,12 205,96,47,64 --review transitions.html -o transitions.json
python3 tools/sentar time transitions.json 664 18542
```

For each mark, inspect up to eight RNM rows on either side of the
assigned row. Change the radius with `--cue-window N` (1–120). Apply
the recorded tile and pixel limits to just the rectangle. A row is a
match when its predecessor matches only the earlier observation and
the row itself matches only the later one, using one registration for
both. The review shows those four crops for each unique match. The
result keeps every match and counts ordered pairs. The interval is
unique only when there is one such pair. A cropped opening or a mark
at the end of a movie can limit the window.

This check needs a recorded `--track` or `--backtrack` bound, and a
video picture before each mark. If the first mark starts the selected
clip within a longer file, sentar reads the preceding picture separately.
An edit, a dropped picture or an overlay can leave no adjacent pair.
The cue check cannot prove that no pictures were dropped. It makes no
change to the recorded clock or inputs. A plain `verify` discards
previous cue results. Supply the rectangles again to recompute them.
The compact JSON stores the measurements, never the images.

### Locate both events in another replay

The first command creates a timing reference. The second uses it on a
different recording and RNM. You only need the reference **JSON** for
this step. You can use the included [Kryisu check](examples/kryisu-hidden.json)
as a reference for these two Mario events.

```sh
python3 tools/sentar verify game.nes first.mp4 first.rnm --time 664 18542 \
    --cues 144,16,96,18 205,96,47,64 -o marks.json
python3 tools/sentar verify game.nes second.webm second.rnm --cues-from marks.json \
    -o timed.json --review events.html
```

When a cue has one matching row, the check saves a SHA-256 digest of the
**rendered RGB** in its rectangle immediately after the change. The larger
first box includes the level number along with the timer. This distinguishes
the first `400` from starts of other levels. The second box includes the
axe. Pick a rectangle that looks identical after the event across runs.
The approach to that event can differ.

`--cues-from` ignores any saved times in both records. It scans the new
replay for entries into those two exact patches, then tests each against
nearby adjacent video pictures using the [same checks](#independently-test-two-visible-events).
The recording itself can differ in color or compression within the
stored limits. The target replay must use compatible graphics and palette.
The tool never takes a movie, command or file path from the reference.

Add `--cue-shift 1` for a one-pixel scrolling difference between the two
games. This searches up to one pixel on **each axis** in the target replay
for each event. The same translated rectangle is then checked in the video.
The patch still has to match exactly between replays. Adjacent positions
showing the same event on the same picture and row count once. The nearest
one wins. `location.shifts` records the offsets. The default is zero and
the maximum is four. The recording's own registration stays fixed.

One pair in order on both clocks gives new marks. If there is no such
pair, or more than one, the replay check still runs. The command writes
a report with empty marks and exits 1. See `location.appearances`,
`location.confirmed` and up to two example pairs of `[movie row, video
picture]` in `location.examples`. Missing the picture before a cut or
recording several attempts can prevent a unique match. Inspect both
transitions in the HTML before using the time.

### Stop at a finish cue

If the stream continues after the run, use the same reference to
bound a tracking pass. For example, start with the untrimmed
[two-game cartridge recording](recordings.md#from-the-stream-to-the-axe).

```sh
ref=tools/sentar/examples/kryisu-hidden.json
python3 tools/sentar "$combo" "$video" --preset smb-combo-stream \
    --through "$ref" --cue-shift 1 -o through.rnm --review through.html
python3 tools/sentar verify "$combo" "$video" through.rnm \
    --cues-from "$ref" --cue-shift 1 -o events.json --review events.html
```

The first command needs neither timestamp. It decodes the selected
video in advance as usual, so consider `--frames` to limit the data
transferred or stored for long broadcasts. The search stops on the
first tracked row where the **rendered** finish patch matches the
reference exactly, a video picture fits that patch and the preceding
video picture fails it at the same registration. This check includes
any pixels hidden from normal tracking. A patch repeated earlier in
the game can stop a movie early. Choose a distinctive one.

The fresh power-on replay then looks for **both** transitions in the
tracked interval. It compares adjacent pictures, using the preceding
video picture even when the start is the first tracked picture. Each
transition has to distinguish the two sides at the same registration.
It tests pictures mapped within eight rows of a replay transition.
One ordered pair must survive. Both placements must agree with the
tracked clock, including the finish that stopped the search. Only then
does it report an automatic time. An explicit `--time` takes precedence.

See `through.match` and `location` in the report. When sentar supplies
the timing marks itself it sets `through.timed` to true.
With one confirmed transition apiece, inspect the before and after
crops for each in the HTML. A verified stop can have **no time** if
the recording lacks the picture before the start, the clock disagrees
or more than one start fits. The second command rechecks the movie,
looks on both sides of the tracked interval where available and
checks other nearby replay transitions at each mark. Neither test
examines later finishes beyond this movie.
If tracking reaches the end of the selected pictures without the cue,
it saves the checked replay and returns 1. An unresolved search still
returns 3. Use `--through` with `--track`, including the tracking presets.

### Check every reading in a hidden region

An independent check is especially useful on a run without a controller
display. Hide the HUD during tracking. After the usual verification,
test the timer and score against every recorded picture.

```sh
python3 tools/sentar verify game.nes stream.webm run.rnm \
    --holdout 204,22,30,12 --holdout 24,24,48,8 --audit-clock 2 \
    --review hidden.html -o hidden.json
```

Each rectangle must lie entirely inside the original mask. The comparison
keeps the recorded registration and applies the same tile and scanline
limits separately in each area. It checks rendered pixels, so it also
covers blank screens, animations and changes between digits. The review
shows the first mismatch in each rectangle. The JSON lists inclusive
source intervals in `holdout.regions[].intervals`.

With [`--audit-clock`](#test-alternative-alignments), sentar also computes
the fewest pictures that still fail on **one ordered alignment**. Even if
every picture has a match in isolation, two matches can require the clock
to go backwards. The calculation breaks ties by first moving fewer pictures
and then minimizing the total distance moved. `holdout.moves` lists one
solution as pairs of video picture and proposed movie row.
`holdout.remaining` shows its unresolved intervals. Other solutions may
place them elsewhere.

The check leaves the RNM, saved alignment and timing marks intact.
A failed region does not change the exit status of a successful replay.
Inspect the images for overlays, mismatched palettes or capture artifacts
before drawing conclusions. Supply the flags again to repeat the test.

### Save a clock fitted to the hidden regions

If the timer keeps changing while the playfield is stationary, the
timer can tell repeated pictures apart. To use that evidence, ask
for a second verification record. Check the resulting alignment in
a new replay without allowing any further movement.

```sh
python3 tools/sentar verify game.nes stream.webm run.rnm \
    --holdout 204,22,30,12 --holdout 24,24,48,8 --audit-clock 2 \
    -o original-audit.json --fit-clock fitted.json
python3 tools/sentar verify game.nes stream.webm run.rnm --record fitted.json \
    --holdout 204,22,30,12 --holdout 24,24,48,8 --review fitted.html
```

The new file requires a simultaneous match on **every** picture,
including the original playfield, with unchanged image shifts. If no
such alignment exists, sentar exits 1 without creating `fitted.json`.
The original audit and its review always describe the input clock.
The fitted record preserves the movie and the two source picture
numbers, if present. A moved mark can change the elapsed time. Use
`time fitted.json` to read the new result and repeat any cue checks
with `verify --record fitted.json`.

`clock_fit` records the old measurement hash and picture schedule,
the radius, rectangles and number of moves. The regions used for fitting
are now part of the model. Use another part of the screen for an
independent test.

### Compare two recovered movies

Try this from the repository root with Python alone. Each RNM has an
adjacent JSON report or compact verification record. The comparison checks
the two movie hashes and requires a common source video hash. It does no
emulation. Use [verify](#independently-check-a-reconstruction) to check
either claim against the video.

```sh
ex=tools/sentar/examples
python3 tools/sentar inputs "$ex/kryisu-reconstruction.rnm" "$ex/kryisu-hidden.rnm" \
    --chart compare.svg -o compare.json
```

Each source picture in the overlap contributes one pair of pads, even when
the two reconstructions used different menu timings, cartridges or clock
corrections. A missing row has no vote. A repeat counts again. A press or
release counts at the first **sampled** picture with the changed value.
An entire tap may disappear between samples. The first picture has no
observed edge. A nonzero offset means the second movie's row number minus
the first one's. The reported mode is the most frequent offset.

The chart shows button A on player one. Choose `--player 2 --button B`
to plot the other port and a different button. Use `--reference-report` and
`--other-report` when the records live elsewhere. The JSON lists sampled
press and release times for every button and both histories. The raw frame
chain comparison is only reported for the same region, ROM and row interval.
Identical hashes in a pair of records still need independent verification.

### Repeat a comparison on the same clock

After a search with skipped pictures, a variable capture rate or a
visible frame counter, reuse the exact picture positions in the report.

```sh
python3 tools/sentar game.nes capture.mkv --map timing.json --candidate timing.rnm \
    --audit-opposites -o checked.rnm --review checked.html
python3 tools/sentar game.nes capture.mkv --map timing.json --prefix timing.rnm \
    --skip 400 --frames 50 --pads no-opposites --beam 12 -o another.rnm
```

The first command takes the same pictures in the same order. The second
uses the existing movie only up to the row corresponding to video
picture 400 and searches again over 50 pictures on this clock. Use
absolute video indices inside the original report. For a partial result,
only the interval already compared is available. The report itself
supplies no controller inputs. Provide the same crop, masks, palette
and other image settings if the measurements need to be comparable.

Sentar checks the video and ROM hashes, region and sequence of picture
positions. The map fixes timing, so omit `--lead`, `--sync`, `--jitter`,
`--resume`, `--display` and `--find-start`. With a complete comparison
of the same interval, `mapping.same_raw` checks the **entire** emulator
picture chain, including unseen steps. Two RNMs can match every sampled
picture and still differ there. A matching chain establishes agreement
with the earlier replay, subject to the accuracy of that report.

Repeat `--map` with full reports to check an extraction continued in pieces.
Compact records omit the preceding movie hash needed to check a resume.
For example,
suppose `continued.rnm` was made with `--prefix partial.rnm --resume 64`.

```sh
python3 tools/sentar game.nes capture.mkv --map partial.json --map continued.json \
    --candidate continued.rnm -o whole.rnm --review whole.html
```

Each new report must extend the covered video without leaving a gap.
Its clock replaces the overlapping tail of the previous one. If it used
`--resume`, its prefix hash must agree with the preceding movie hash.
Review the seam. A repeated picture or a skipped row there may reflect a
new alignment. The combined check replays the entire candidate and
measures each picture exactly once. Only a single complete map can
provide the earlier raw chain for comparison.

## What the search establishes

**Beam search** is the default. Every branch uses [ratnes pipe](../../docs/pipe-protocol.md)
to restore a complete state, apply a candidate pad and render the picture. The default score is
the sum over compared RGB channels of the absolute difference after discarding the low
bit, capped at 56 per channel to limit outliers. A nonidentical picture costs at least
one. A timing edit costs 1,680. For registration, a sparse sample picks the shift.
When states coincide, equally good incoming histories share the same future.

`--beam 8` keeps eight states per step. A held-input forecast of `--lookahead 2`
steps helps with delayed reactions. Forecast costs halve at each step and affect only
pruning. Ties favour fewer timing edits, then fewer rows with opposing directions,
then fewer button changes and held buttons.
Expect roughly pictures × beam × pad choices × (1 + lookahead) frame evaluations
at native rate. A wider beam and a more focused pad list can help. The best result
may still be a poor fit. Even one surviving history does not imply uniqueness.
For very large expansions, beam mode ranks candidates in batches of
`--max-states` distinct states (at least twice the beam width), carrying the
current best into the next batch to limit memory. This extra pruning can affect
the result. The report counts these events in `search.batch_prunes`.

**Backtracking** looks for a single movie within an explicit local error bound.
It can recover a sequence the beam prunes too early. It can also spend its
entire budget trying to explain a difference caused many frames earlier.

```sh
python3 tools/sentar game.nes clip.mp4 --start 12 --frames 60 \
    --pads .,R,RA --backtrack 25 --max-trials 20000 --audit -o first.rnm
```

With RGB and `--backtrack T` every 8×8 tile on every observed picture must have a
mean absolute RGB channel error of at most T, using the original 8-bit values.
Only unmasked pixels count, even in partially visible tiles. Zero means exact
normalized RGB. The first shift that fits is used, trying zero first. Pick T
from representative footage with known inputs and check `worst_tile_mae` in the
report. Too loose a bound can hide motion and allow many misleading replays.

The search tries holding the previous input first, then small button changes.
It goes back one row when all continuations fail. It remembers failed
states by exact saved bytes and step. `--max-states` limits the combined stack
and failed state cache. Older failures can be evicted, but the stack needs one
entry per console step. `--max-trials` limits tested branches, excluding the
optional audit. `--progress` counts trials during backtracking. Start and timing
must be fixed. This mode accepts `--audit` and excludes `--refine`, `--outliers`,
`--jitter` and `--find-start`. A successful run stops at the first witness.

**Looking back.** `--refine N` can fix a choice whose effect first appeared long
after the beam discarded it. Holding the timing map and all other inputs fixed, try
every allowed substitution in every inferred movie row. Replay its suffix until it
rejoins the original savestate, reaches the end or cannot beat the best loss even
with a perfect remaining suffix. If two trials reach identical saved bytes at
the same row, their remaining costs and first later picture differences can be
reused. The cache is cleared after each edit. Apply the best strict improvement and repeat up to
N changes. This is a local search. It can miss fixes requiring several changes at
once. Each pass takes up to a quadratic number of frame steps in the clip length,
times the number of pad choices. Use short clips.

`--audit` checks each single-row substitution against **raw emulated pictures**
through the end of the clip, including unobserved frames. It stops on a different
sampled picture or exact state reconvergence. This runs automatically after refinement.
Each alternative in this mode is a witness for one change to the chosen movie.
The test is stricter than looking alike after capture. The last input of a game
with delayed reactions can remain completely unknown.

For a closer look, `inputs[i].flips` records single-button toggles allowed by
the pad lists. `first_change` gives the first movie row whose raw pixels would
change if you flipped just that button on `inputs[i].frame` and left all later inputs
unchanged. `first_sampled_change` counts only rows with a recorded picture.
A null value means no effect on those pictures through the end of the clip.
Missing buttons were outside the search choices. This measures sensitivity
of the selected replay, including any changes masked by overscan or noise.
It cannot establish that a particular button was necessary in every replay.

When there are gaps, `history_scope` is `sampled_edits`. An edit in `possible`
preserves all emulated pictures at recorded times. The subset in `raw_possible`
also preserves the missing pictures. The review marks choices in the difference
with an asterisk. For example, in a 30 Hz recording an edit may affect only
the pictures between samples. No amount of denoising can recover that evidence.

### Test long button holds

A tracker keeps holding the last input until a picture forces it to change.
On a loading screen this can leave every button pressed for several seconds.
Try a second history on the identical picture schedule.

```sh
python3 tools/sentar game.nes capture.mp4 --candidate run.rnm --map run.json \
    --trim-holds 96 --rest-pads .,RB --pads .,R,B,RB,RBA \
    -o shorter.rnm --review shorter.html
```

Include all the original chords in `--pads` and, for two players, `--pads2`.
Use `--trim-holds N` with either `--track` or `--candidate`. Each constant
stretch of at least N inferred rows is split into blocks of at most 16 rows.
For each block try replacing player one's chord with each preferred chord
in order, stopping at the original. The default is neutral. Player two stays
fixed. Run `--refine` separately first if you want to change the pictures.

Every accepted block must preserve **every raw console picture**, including
those the camera missed. It also has to reach the same full saved state
after eight more rows, or match all remaining pictures to the end of the
movie. A different final state can affect any later extension. Each test
keeps earlier accepted edits. The output gets another replay from power-on.

In the JSON, `holds.edits` lists changed intervals and `holds.changed` counts
changed rows. The separate list `holds.independent_blocks` contains changes
that can each be applied to the original movie in any combination. They start
after earlier edits have rejoined and also rejoin before the end. K such
blocks give a lower bound of 2^K distinct histories with the same pictures.
`holds.limited` means the additional `--max-trials` budget ran out. A failed
edit rules out only that specific change. With `history_scope: hold_variants`
the input stripes compare the two full histories. With `--audit` they instead
describe individual alternatives around the new movie.

### Test opposing directions together

If a replay contains Left+Right or Up+Down, try removing those directions
**together across the whole inferred segment**. For each pair on either
controller, the test can keep both, keep either one or remove both. It
fixes the rest of the buttons and the alignment. Only the inferred rows
can change. A known prefix stays intact.

```sh
python3 tools/sentar game.nes recording.mkv --fps native \
    --candidate guess.rnm --audit-opposites --max-trials 100000 \
    -o checked.rnm --review directions.html
```

Use the original timing, start and frame selection. A candidate check
uses fixed timing. For a changing alignment, request the audit during
the original extraction. The comparison asks whether each edit history
preserves **all raw emulator pixels at sampled rows**, even behind a
mask. It can differ between samples. It does not compare against an
input display. The reduced choices can lie outside the search alphabet.

The test keeps every distinct surviving emulator state and counts all
paths into it. It minimizes the number of opposing rows, then the number
of opposing axes, then the number of buttons removed. If it improves the
movie, it writes **`checked.reduced.rnm`** beside the original. Both
movies get fresh replays from power-on. The review cycles through the
original rows and shows the edits in that one alternative.

The JSON field `direction_audit` includes the following results.

- `source_rows` lists every opposing row tested. `histories` counts
  surviving deletion histories, including the original.
- `minimum_rows` is the smallest number of opposing rows in any one
  surviving movie. `required_rows` lists rows that still have an opposing
  pair in **every** survivor. Different survivors can keep different rows.
- `edits` gives the replacements for one minimum movie. If it differs,
  `all_raw_equal` includes missing pictures and `same_final_state`
  compares complete saved bytes. The alternative may diverge later.
- `--max-states` caps the number of distinct states per step.
  `--max-trials` gives this audit its own budget of alternate frame
  steps. A cutoff exits 3, keeps the original verified movie and
  withholds the minimum and the second RNM.

In a [known TAS test](experiments.md#can-five-extra-opposing-rows-be-removed)
this removed five spurious opposing rows and preserved all 11 in the
source. A minimum here only covers deletion of these directions. An
earlier timing change or a different button can still yield another
explanation. Use a short exhaustive test when you need to include every
other combination as well.

### Remove one press at a time

Would the footage still match if the player skipped a jump? Delete
each whole A press separately, keep the other buttons and the video
clock fixed and run until a mismatch, an exact state rejoin or the end
of the selected footage. To repeat this on a previously tracked run,
use the same video settings and matching thresholds as the original.

```sh
python3 tools/sentar game.nes clip.mp4 --candidate run.rnm --map run.json \
    --track 0 --audit-presses A --save-fewer --max-trials 250000 \
    -o checked.rnm --review holds.html
```

Use `BA` to try B and A separately or `A/BA` to test both pads.
Holds are clipped to the measured suffix. A press at a boundary may
have started earlier or continued later. Check `press_audit.events`
and select a hold in the HTML review. For up to 256 changed comparisons
you can inspect the same 80×80 crop of the recording, the replay and
the replay with the button released.

| Status | What the experiment found |
| --- | --- |
| `conflict` | The edit first fails at the reported picture, possibly long after the press |
| `fits` | A sampled raw picture changes, but the selected regions and error limits still pass |
| `unsampled` | Only raw pictures missing from the recording change |
| `unchanged` | Every raw picture through the rejoin or end stays identical |
| `trial_limit` | The separate frame budget ran out. The audit stops and the command returns 3 |

With `--save-fewer`, sentar chooses the largest set of successful edits
whose tested intervals do not overlap, counting each interval up to its
state rejoin or the end. It tests the combination and replays it again
from power-on. A completed audit with at least one such edit also saves
`checked.fewer.rnm` and a compact `checked.fewer.json` for
[`verify`](#independently-check-a-reconstruction). The original movie
is preserved. This gives a concrete alternative, with no claim to the
fewest possible presses. A failed deletion rules out that one edit only.

### Test individual press and release times

**How precise was that jump?** Try `--audit-edges 12` to shift each press
and release by up to 12 console rows. This also works on a supplied
`--candidate`. It leaves the movie unchanged.

```sh
python3 tools/sentar game.nes take.mkv --candidate proposed.rnm --fps native \
    --audit-edges 12 -o checked.rnm --review transitions.html
```

In the review, select a transition to see which alternative rows worked.
In JSON, `edge_audit.events` gives the tested range, player and button.
The test keeps the initial and final pad fixed and never lets two changes
of the same button cross or cancel. It changes one bit over the interval
between the original and proposed transitions. Other buttons and the
video clock stay fixed. The resulting combinations can fall outside the
original pad list. `introduces_opposition` flags times that create an
opposing pair. Inspect these when testing controller restrictions.

- `sampled_matches` preserves the raw console pictures at all recorded
  times, including areas excluded from the video comparison.
- `raw_matches` also preserves every unsampled console picture.
- Both lists include the original time. A match at two offsets does
  not imply a match in between. Each alternative was tested separately.

This audit can be expensive on long clips. It restores the closest earlier
checkpoint and stops at the first different sampled picture, identical
saved state after the edit, or the end. A raw difference might be invisible
after cropping or compression. Even a transition with no successful shift
might be movable if other inputs are allowed to change too.

**Exhaustive mode** is for short, well-aligned clips.

```sh
python3 tools/sentar game.nes lossless.mkv --start 7 --frames 5 \
    --pads .,A,B --fps native --exhaustive 0 -o exact.rnm
```

`--exhaustive T` retains every history satisfying a hard bound of T on **each**
unmasked 8-bit RGB channel on every picture. Zero means exact normalized RGB.
`--outliers N` allows up to N pixels per picture to exceed T. A pixel counts once
even if all three channels differ. The best shift minimizes the number of outliers.
Each pad history counts once regardless of how many shifts fit. Timing and start
must be fixed. Equal complete
savestates share all future trials, with a graph of incoming edges for counting and
finding alternatives. A picture alone never identifies a state. This can grow
exponentially. Exceeding `--max-states` stops the run as inconclusive. This is a
finite search in Python, outside the formal proofs of the emulator.

`--fold-final` counts the last level without saving every terminal state.
It preserves the representative movie, history counts, alternatives and
opposing-direction bounds. Earlier levels still need room for every distinct
state. This is useful for a 30 Hz observation spanning two controller rows.

### Reduce the search with lifted controller reads

For fixed-clock `--exhaustive` or `--backtrack` searches add `--lift`.
This is most useful with two controllers, unpolled rows, or games that
only read some buttons. For example, start at power-on with a lossless
RGB recording, one picture per emulated frame.

```sh
python3 tools/sentar game.nes boot.mkv --fps native --frames 3 \
    --pads all --pads2 all --exhaustive 0 --lift --fold-final -o boot.rnm
```

On the first three pictures of the [3416 replay](../../runs/mario-3416.fm2),
the game never sampled either pad. Sentar ran **3 frame trials instead of
196,608**, plus three observer replays. The JSON lists every allowed
button pair for each row, including Start and opposing directions.
There were **281,474,976,710,656** matching histories. Even rejecting
opposite directions leaves 8,916,100,448,256. A movie that starts with
three neutral rows is only one witness. This reduction depends on the
actual trace. The same game often reads both pads completely.

The release archives include a native, unverified observer for `--lift`.
Building the helper with Rattle requires the matching Rattle sources and a Linux
toolchain. In a source checkout, `--builder` builds it in the sandbox for one invocation.
On a Linux checkout set `RATTLE` as for `make dev`, or set
`SENTAR_PROBE` to a trusted matching binary built as follows.

```sh
make -f Makefile -f tools/sentar/probe.mk SENTAR_PROBE="$PWD/build/sentar-probe" sentar-probe
export SENTAR_PROBE="$PWD/build/sentar-probe"
```

The [observer](port_trace.rt) runs the real machine and collects the
effective strobe and read signals, including reads during DMA. It uses
[the controller sampling result](../../docs/semantics-search.md#controller-timing),
the [lifted port operations](../../crates/lift/src/bus.rt) and the
[abstract byte domain](../../crates/lift/src/abs.rt). For each port
it tests all 256 values and checks the resulting mask against the full
membership table. Each new branch gets its own trace. Reading A can
change whether the game asks for B.

Matching responses suffice to reject siblings that have the same
picture. To share a future, the ending shift registers must also
match or the observer must see the next row replace their contents
before use. The search retains every represented label and history
in exhaustive mode. It still checks the selected RNM from power-on.

The observer checks both the full saved state and the raw 9-bit picture
against the pipe. Unsupported opcodes, an excessive trace, unusual
wiring or disagreement disable grouping or stop the command. Look at
`search.lift` for the helper digest, checks, fallbacks and the number
of logical actions covered by the reported frame trials. The helper
adds work, so a game that reads every button can run more slowly.
The new driver and search are tested runtime code. The existing proofs
cover primitives and simulation lemmas. They establish no end-to-end
proof of the reported history count or video match.

### Add a game-specific lift

Add `--game-lift smb` or `--game-lift smb-combo` to a fixed-clock
`--exhaustive` search. It includes `--lift`. This is useful when
a game reads a whole pad, saves it in RAM, then uses only some bits.
Try the same short search with and without the option. Here `full.mkv`
is the [lossless export](experiments.md#testing-a-specific-input-restriction)
of the included movie. Use the standalone NTSC cartridge.

```sh
game='Super Mario Bros. (World).nes'
python3 tools/sentar "$game" full.mkv --fps native --prefix runs/mario-3416.fm2 \
    --start 188 --skip 188 --frames 2 --pads all --exhaustive 0 --fold-final \
    --game-lift smb -o title.rnm
```

| Two rows, 256 choices per row | Ordinary frame trials | With game lift | Extra observer runs | Matching histories |
| --- | ---: | ---: | ---: | ---: |
| 188–189 | 65,792 | 1,280 | 1,025 | 65,536 |
| 450–451 | 65,792 | 33,536 | 641 | 32,768 |

Both methods returned the same RNM, raw replay hash, per-row alternatives,
history count and direction constraints. On the first example, 256 first-row
states formed four groups of 64. Each group needed a new check for **each**
of the 256 possible continuations. Of those 1,024 checks, 448 had to carry
earlier RAM values forward. The reduction in frame trials is larger than
the speedup because the observer runs the console too.

#### Write a profile

Copy [smb.json](lifts/smb.json) and pass the path to `--game-lift`.
The file is data. Its SHA-256 binding is to the complete cartridge image
inside any ZIP, including its header. Use `rom_sha256` in a previous report.
`name` accepts up to 64 letters, digits, hyphens or underscores.

```json
{
  "version": 1,
  "name": "smb",
  "rom_sha256": "0b3d9e1f01ed1668205bab34d6c82b0e281456e137352e4f36a9b2cfa3b66dea",
  "ram": [
    {"address": "06fc", "keep": "00"},
    {"address": "074a", "keep": "30"}
  ]
}
```

List 1–32 distinct internal RAM addresses in four-digit hex, `0000`
to `07ff`. In each two-digit `keep` mask a 1 requires equality. With
`30`, bits 4 and 5 must match. These represent Start and Select in the
game's **stored** button order. The other six bits are candidates for
reuse. With `00` the whole byte may vary. The profiles draw on the
[earlier RAM measurements](../../docs/lift.md) and include both ports.

#### What makes reuse safe

The rest of the complete [savestate](../../docs/savestate-format.md)
must agree byte for byte. The [guard](ram_guard.rt) observes the real
next step for one parent, starting with only the bits that actually varied.
It uses Ratnes's DMA arbitration, mirrored RAM index, abstract bytes and CPU
clock. A write erases that cell's differences. A read of varying bits
requires the same complete CPU result for every permitted value and every
combination of IRQ and NMI. The next bus transfer must also replace the
possibly different bus values before anything can use them. A DMA conflict,
a sensitive read or uncertain open bus causes separate searches. When
every difference is gone, [Quick](../../crates/quick/src/lib.rt) can finish
the row. A cell left untouched keeps its own old value for each parent.

Look under `search.lift.game` for the exact profile, shared actions,
refusals by cause and how many cases carried RAM to the next step.
A bad profile can cost extra time. It cannot itself assert equivalence
or authorize dropping an input. The [differential tests](../../tests/test_sentar_lift.py)
include a deliberately wrong profile that tries to hide a visible Start
press. The runtime checks and Python integration have no formal proof.

### Check a proposed restriction

For a short clip, try `--pads all --exhaustive T --outliers N`. Set T and N from
other footage of the same setup before testing the disputed clip. The
`constraints` object in a successful exhaustive report gives the following.

- `minimum_outliers` is the smallest **per-picture** pixel budget at tolerance
  T that allows any history. This is the maximum over pictures for the chosen
  replay, minimized over matching histories. The replay attains it.
- `minimum_outliers_without_opposites` repeats the calculation excluding every
  row with Left+Right or Up+Down. A null value means none fit within N.
  `histories_without_opposites` counts such histories at the original budget N.
- `min_opposing_frames` and `max_opposing_frames` bound the number of rows
  containing either opposing pair across whole histories. `forced_opposing_rows`
  gives the specific rows on which all histories agree that a pair occurred.
  A pair might be required somewhere even if its exact position is uncertain.

These conclusions apply only to the inferred segment, allowed pads and initial
state, and only within the timing and image bounds. If no history fits at all,
the model itself failed to explain the pictures. No conclusion about a particular
restriction follows. See the [measured example](experiments.md#testing-a-specific-input-restriction).

## Look for a known TAS

```sh
python3 tools/sentar scan game.nes stream.mp4 --tas suspect.fm2 \
    --crop auto -o align.json --review align.html
```

This command plays a supplied RNM or FM2 once, then looks for local
correspondences in the recording. It can find excerpts out of order.
It exports a JSON report and optional offline review. **The reference
buttons in the report come from the supplied movie.** A match cannot show
that a person pressed those buttons. Use an ordinary two-gamepad movie
without commands or cycle events. For the builder, `--send-tas` transfers
a local movie.

1. Index a grid of brightness and contrast features from the replay. Vote for
   plausible time offsets in blocks of 120 video pictures. Discard very common
   features. The index can miss a match with no distinctive visible content.
2. Use dynamic programming in narrow bands near those offsets. Allow local
   changes in frame cadence, a restart after an edit or a gap outside the
   reference. Pick one spatial translation for the entire recording and
   refine nearby rows with staggered RGB samples.
3. Compare the full visible area. Check moving pixels in both directions,
   plus severe color disagreements in the worst 8×8 tile. Segments have
   **inclusive** endpoints. The first transition across a cut never counts.
   Repeated identical reference pictures do not add distinct motion.
4. For each full block inside a match, branch from the actual reference
   state. Check how well alternative controls explain the aligned samples.
   Verify a second unmodified playback by hash before accepting the results.

| Option | Default | What it measures |
| --- | ---: | --- |
| `--min-run` | 90 | Minimum consecutive video pictures |
| `--min-motion` | 20 | Minimum distinct changing reference images |
| `--min-motion-score` | 0.60 | Average overlap of moving pixels, from 0 to 1 |
| `--max-mae` | 22 | Maximum mean absolute RGB channel error per picture |
| `--max-conflict` | 32 | Maximum mean count of severe disagreements in the worst 8×8 tile |
| `--motion-window` | 1 | Measure motion between pictures this far apart, up to 60 |
| `--smooth` | off | Average complete, visible 4×4 cells in the retrieval grid |
| `--speed` | 1 | Scale the recording clock relative to the reference, or estimate it with `auto` |
| `--steady N` | off | Fit a single clock offset and allow ±N reference rows around it, 0–12 |
| `--challenge` | 12 | Full reference rows per control test, zero disables the second playback |

A pixel moves if a channel changes by more than 36 levels. With at least 24
moving pixels on either side, motion overlap is twice the shared count
divided by the sum of the counts. A severe disagreement is a channel at
least 192 facing a value at most 64, with one side consistently bright or
dark across its 5×5 neighborhood. The scanner also splits around sustained
local disagreement over up to 31 informative transitions. Tune the layout
on other footage. Changing a threshold after seeing a match makes it an
exploratory result.

**Read the challenges before interpreting a match.** Blocks are anchored
to multiples of the block size in the reference. Earlier state and the
picture alignment stay fixed. Releasing both pads or continuing the
previous inputs can give exactly the same pictures during automatic motion.
A block has visible signal if the sum of absolute channel changes between
replays reaches 3,072 over the aligned observations. Otherwise `gain` is null.
For a visible block the score is

```text
gain = (error(recording, alternative) − error(recording, reference))
       / error(reference, alternative)
```

All errors here are sums of absolute channel differences. Values above 0.10
favor the reference and below −0.10 favor the alternative. Check `tested`,
`visible`, `favored` and `contradicted` separately. These are heuristic
comparisons of a few alternatives. They have no calibrated false-positive
rate. Blocks can be dependent or cover repeated excerpts. The report's
`summary` totals these counts across spans. `unresponsive_spans` counts
only spans with at least one tested block and no visible response to
either intervention.

For a block with simultaneous Left+Right or Up+Down, sentar also tries
keeping either direction or neither for each conflict, leaving every other
button alone. Up to three conflicting axes across both players and all rows
give at most 27 trials. Larger cases report `too_many_axes`. The direction
comparison requires a preference across **all** translations allowed by
`--shift`. Inspect `segments[].blocks[].directions`, including the gain
range. These tests can use later pictures even if the original row was
never sampled. An untested earlier input, different initial state or a
different alignment could still explain the clip.

The review samples boundaries and representative pictures. The JSON
records every alignment, including proposed rows outside the accepted
segments and null rows with no match. Only the segments passed the filters.
Both `review` and `no_segment` are normal outcomes with exit 0.

### Search the missing rooms

The [Badabun demonstration](../docs/sentar/badabun.md) combines a known
TAS, a room search and independent visual checks. For the same analysis,
use the 1920×1080 copy of the [original upload](https://www.youtube.com/watch?v=OWn0XgBJuLI),
the standalone NTSC cartridge specified in [the SMB profile](lifts/smb.json),
FFmpeg, Ratnes and a C compiler on the machine doing the search. Pick new
output paths. The optional builder runs the ROM and lift in its sandbox.

```sh
game='Super Mario Bros. (World).nes'
python3 tools/sentar scan "$game" original.mp4 --preset badabun \
    --recover rooms --audio --timeline alignment.csv --test-pair longest \
    --review review.html -o report.json
python3 tools/sentar verify "$game" original.mp4 rooms/1-1-000429.rnm
```

The preset selects the [klmz 1080M input file](examples/klmz-1080m.rnm),
game rectangle, hidden regions, timer box and opposition check for this
particular upload. For other recordings, supply `--tas` and your own crop.
The room search currently targets the SMB any% route and known transitions.
The preset does **not** run a blind reconstruction.

* `--timeline` includes unmatched pictures and intervening reference rows.
  `--timecode X,Y,W,H` reads the separate drop-frame counter and measures
  how often it advances, skips a value or freezes. Pass `off` to disable it.
* `--test-opposites N` changes a whole continuous opposing hold on one
  axis, tries each single direction and neither, then follows the replay
  for up to N more rows. `--test-pair ROW` or `longest` checks all 65,536
  P1 pairs against two exact reference pictures with the same earlier
  state, P2 and subsequent release. The fixed conditions matter.
* `--recover DIR` finds rooms between transitions, estimates Mario’s
  trajectory and searches from the corresponding reference state.
  `--room-beam` limits retained alternatives per step. The default is 64,
  doubled for a vine. `--audio` estimates pitch and lag against the replay
  and adds a score for likely jump sounds. A different mix, an edit or
  commentary may make these estimates unreliable.
* Add `--compare-run NAME FILE X,Y,W,H` once per comparison recording.
  The playfield fit excludes the top band. A separate test looks for
  disagreements across a horizontal cut in that band.
* Check `inputs.csv`, `status.csv` and `discrepancies.csv` inside the
  directory. Each RNM includes a reference prefix, the proposed room and
  a tail. Keep its JSON alongside it for verification. The compressed
  RAM streams are simulated. Even a byte-for-byte match between the lift
  and Ratnes cannot tell you the recorded console’s hidden state.

See the [measurements, examples and limits](../docs/sentar/badabun.md).

## Compare two recordings

```sh
python3 tools/sentar compare direct.mp4 camera.mp4 \
    --ref-crop 600,0,1320,1080 --ref-overscan 8 \
    --corners 145,67,1150,85,130,660,1152,670 --steady 3 --motion-window 5 \
    -o offset.json --review offset.html
```

The first recording is the reference. Give its options the `--ref-` prefix
(`--ref-skip`, `--ref-frames`, `--ref-fps`, `--ref-crop`, `--ref-corners`,
`--ref-overscan` or `--ref-raw`). Both screens use the same `--ignore`
rectangles and the larger overscan margin. The reference clock uses its
average picture rate. Use timestamps or numeric rates for both recordings,
or use native steps for both. A steady offset works for two views from a
single stream. Leave it off when looking for cuts.

Use `video_frame` and `reference_frame` for absolute picture indices,
`video_time` and `reference_time` for presentation seconds when available.
The raw clock offset in `clock.reference_offset` counts reference rows
relative to the two selected starts. For a lag in seconds, subtract the
aligned timestamps in moving scenes. Compare several spans. Screens can
repeat and capture hardware can buffer different amounts over time.

### Recognize a speed change

For a clip containing one continuous replay try

```sh
python3 tools/sentar compare normal.mp4 replay.mp4 --speed auto \
    --motion-window 3 -o pace.json --review pace.html
python3 tools/sentar scan game.nes slow.mp4 --tas reference.fm2 --speed 1/2 \
    --smooth -o half.json --review half.html
```

`1/2` means the target plays at half the reference speed. Values from
`1/8` through `8` are accepted. Rates apply to the expected step
positions after accounting for the two frame rates. The report retains
the original frame numbers and presentation times.

Automatic estimation samples up to 360 pictures. It skips ambiguous or
repeated matches and fits a line through separated pairs of corresponding
times. At least 10 anchors and 60% of the votes must agree within three
reference rows. The fit must cover at least half the span of the anchors
and 24 rows on each clock. A small fraction with denominator at most 12
is preferred if it changes the fitted interval by at most one row.
Inspect `pace` in JSON. An inconclusive fit leaves the nominal clock in
place. Matching and motion tests still run. A speed estimate alone cannot
establish a shared source or explain why the playback rate changed.

Use `--smooth` to reduce interference from dither or scaling during
retrieval. Final color and motion measurements use the original pixels.
Separate a montage into passages when the rate changes between edits.
See [a slow-motion repeat and a control](recordings.md#a-slow-motion-repeat).

### Check a stationary room

In [one disputed recording](recordings.md#count-the-coins), the two counters
changed together **12** times while **11** coins disappeared. To check the
same interval, use the 1080p archive and the layout for its particular crop.
This command needs only the video, Python, FFmpeg and ffprobe.

```sh
python3 tools/sentar tally badabun.mp4 --skip 430 --frames 100 \
    --crop 748,22,1138,1028 --overscan 8 \
    --layout tools/sentar/examples/badabun-tally.json \
    -o room.json --review room.html
```

This test assumes a stationary camera, bright objects on black, and at most
one joint update per disappearance. Several pickups can share an update.
Check that the objects cannot reappear and there are no other ways for
both counters to change. A flashing glyph, video blend or edit can also
make a single update look like several. Inspect the transitions in the
offline HTML before drawing conclusions.

To check another crop, copy [the regular layout](examples/smb-tally.json).
All boxes use `[x, y, width, height]` in the normalized 256×240 image,
including any overscan padding. Keep them disjoint, inside the recording.

| Layout field | What to select | What sentar checks |
| --- | --- | --- |
| `sites` | A small patch in each object's bright center | Mean luma ≤8 for empty or ≥24 for occupied in at least 80% of pictures at each end |
| `counters` | Two or more numeric fields, excluding animated icons | Each field changes between the same two adjacent pictures |
| `guard` | One high-contrast patch that should stay fixed, such as the level number | Fewer than four pixels differ from the first reading by 80 or more |

Use `--window 12` (default) for twelve settled pictures at **each** end.
Only the endpoints determine how many objects disappeared. This lets
the player pass in front of objects during play. The counters are measured
throughout. For each change sentar counts pixels whose absolute luma
difference is at least 80, 96 or 112. It requires at least 4, 5 or 6
such pixels respectively in **each** counter. It does no digit recognition.

| Status | Interpretation | Exit |
| --- | --- | --- |
| `excess_updates` | All three counts exceed the disappearances. Check the model and review these pictures. | 0 |
| `within_bound` | All counts fit the bound. Missing pictures can hide an excess. | 0 |
| `threshold_sensitive` | The settings disagree about the excess. | 1 |
| `inconclusive` | Unclear or new objects, unstable endpoints, flicker, guard change or low contrast. Inspect `issues`. | 1 |

The JSON contains video and capture fingerprints, the layout, endpoint
votes and per-transition measurements. The report records the observed
pattern. It cannot identify an edit, a source movie or a player.

## Read the report

Add `--review guess.html` for a self-contained, offline visual comparison.
Use the arrow keys or click the error bars. The gallery keeps the highest
8×8 tile error in each of up to 16 intervals over the clip. For brightness
comparisons it keeps both RGB and luma peaks. Switch units to change the
bar heights and tile outlines. The difference image always shows channel
differences. **Most affected scanlines** selects the picture with the most
lines over the limit. **Inspect a repair** jumps to costly searches and
shows the final replay at that picture. Timing marks, clock changes and
up to 24 sampled audit rows can add pictures, including the preceding
picture. The display opens at the largest error, or at an
opposing input on an exact match when available. It shows the registered
recording, verified replay and amplified channel differences.
Excluded pixels are gray. The illustrated
pad starts on that movie row, which may affect a later picture.

The controller history below the pictures includes **every** inferred row.
Click a column, use the slider or type a movie row to inspect it. Stripes mean
the reported alternatives disagree on a button. Orange marks a missing picture.
Browsing inputs keeps the picture panels fixed. Choose “Back to shown picture”
to return to the associated input. For two controllers, switch players to
inspect each button history. Alternatives still show both players together.
In exhaustive mode, if every matching history requires opposing directions
on specific rows, a button below the history cycles through those rows.
It selects the corresponding picture too when it is in the gallery.
The HTML embeds screen images and inputs.
The JSON contains measurements for **every** picture and no images.

- Exit 0 and `status: replayed` mean a new ratnes process replayed the movie and
  matched the search's chain of raw frame hashes, final saved bytes and picture
  score. This check is against the search. Inspect the actual recording errors.
- For input search, exit 1 and `no_match` mean exhaustion of the chosen model. For backtracking,
  `search.stopped_at_step` is the first step no branch could reach successfully.
  Exit 3 with `state_limit` or `trial_limit` means an incomplete search.
  Tracking loss also returns 3. Incomplete runs write a report without a movie
  unless `--keep-prefix` can save a verified `partial` movie. Exit 2 indicates
  a usage, decoding or replay error.
- `pictures` maps each video frame to a movie row, with the applied shift,
  differing pixel count, mean absolute channel error (MAE), maximum channel error
  and worst 8×8 tile MAE and origin. These use full precision. A small screen-wide
  error can still hide a visibly misplaced sprite. Inspect the worst frames.
- `inputs` lists the chosen pad and the possible pads at each inferred row.
  `common` indicates the value of each bit across these choices in `RLDUTSBA`
  order. A dot means released, a letter pressed and `?` unknown.
  These are marginal sets. Mixing choices from separate histories may fail.
  `histories` counts matching input strings in exhaustive mode. In beam mode it
  counts retained histories tied in loss, slip count and length, including distinct
  alignments. In unaudited backtracking, `first_match` reports just the chosen
  witness. In a simple movie check, `candidate` reports just the supplied rows.
  The value one says nothing about uniqueness. With `--audit` or
  `--refine` it instead counts the chosen movie plus
  individual substitutions preserving its sampled raw pictures. In that case
  `refinement.raw_histories` counts replays preserving every picture. Check `history_scope`
  for the distinction. Counts are decimal strings or hexadecimal for very large counts.
- The report also records the search limits, input alphabet, screen geometry and
  SHA-256 hashes of the video, ROM, prefix if any, executable and resulting movie.
  `capture_sha256` identifies the normalized input to the solver. Hash each
  relative timestamp (little-endian binary64 seconds, −1 for native rate)
  followed by that picture's 256×240 RGB24 bytes, in sequence, with a single
  SHA-256 digest. The builder and client must agree on this hash.

## Tests

```sh
tools/builder.sh run env RATNES=/work/build/ratnes-dev python3 -B -m unittest discover -v -s tests -p 'test_sentar*.py'
python3 -B -m unittest discover -v -s tests -p 'test_sentar*.py' -k SentarVideo
```

The first command drives real ratnes with synthetic cartridges made by the test harness.
The second includes FFmpeg coverage on machines where the builder lacks it.
