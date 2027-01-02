# Pipe protocol (`ratnes-pipe 1`)

`ratnes pipe` exposes a running console over standard input and standard output so that a separate
front-end process can feed controller inputs, display frames, inspect memory, and save/load state.
Because `ratnes` has no windowing library, all presentation lives outside the emulator process
(see [design.md](design.md)).

## Command line

```text
ratnes pipe ROM [--movie FILE] [--force] [--record FILE.rnm] [--reset-wiring front-loader|ignored]
            [--console nes-001|nes-101|famicom|av-famicom] [--fds-bios FILE]
            [--early-noise] [--keep-frame-phase] [--swap-duty]
            [--power-on-ppu FILE] [--power-on-vblank] [--power-on-sprite-overflow]
```

- `ROM` is an iNES or NES 2.0 image, or a `.fds` disk image with `--fds-bios FILE` ([docs/disk-system.md](disk-system.md)).
- `--movie FILE` loads an `.fm2` or `.rnm` movie, applies its `PowerOn` parameters at startup, and
  enables the `step_movie` command. It refuses the movies that `ratnes run` can't replay, and those with coins for a
  Vs. System, since it has no panel.
  A movie with `e` lines (cycle events) is played as `ratnes run` plays it, but can't be combined with
  `--record`, which holds whole frames.
- The [APU wiring options](nondeterminism.md#apu-wiring) select noise, frame reset and
  pulse duty circuits. The selected wiring survives movie power cycles and state saves.
  These options cannot be combined with `--record`.
- The [PPU cold start options](nondeterminism.md#ppu-cold-start) set the initial nametable,
  sprite and palette memories and two status flags. Movie power cycles reuse the image.
  The options cannot be combined with `--record`.
- `--force` bypasses the ROM hash mismatch check when loading `--movie`.
- `--record FILE.rnm` records every executed frame (`step`, `step_n`, `step_movie`, `reset`) and
  writes the resulting `.rnm` movie on `quit` or end-of-input.
- `--reset-wiring ignored` makes a console whose reset does not reach the PPU (Famicom, NES-101);
  the default is the front loader. A `.rnm` movie cannot express it, so `--record` refuses it.
- `--console NAME` names the console instead (without it an NES-001, or a Famicom for the few games that need one:
  `docs/nondeterminism.md`): its reset wiring, unless `--reset-wiring` says otherwise, and how its
  pads are clocked (`Wires::gated` in [docs/nondeterminism.md](nondeterminism.md)). With `famicom` the second pad has
  no Select, and its Start stands for noise at its microphone. `--record` refuses `nes-101` and `av-famicom`, which a movie
  cannot name.

Frame steps call `Nes::run_frame`, and cycle/subframe steps call `Nes::cycle`. The pipe adds no
machine behaviour of its own.

## Encoding and framing

- Commands are written to **stdin**, one per line, in valid UTF-8, terminated by `\n` (or `\r\n`).
  NUL bytes (`0x00`), bare `\r` bytes, blank lines, leading/trailing spaces, and multiple
  consecutive spaces are invalid. Maximum command line length is 4096 bytes.
- Tokens are separated by a single ASCII space (`0x20`).
- Every command produces exactly one reply on **stdout**, flushed before the next command is read.
- Diagnostic messages (if startup fails) are written to **stderr**.

### Startup greeting

After loading the ROM (and optional movie), before reading any command, `ratnes pipe` writes:

```text
ok ratnes-pipe 1 <region> <width> <height> <sample_rate>\n
```

Example:

```text
ok ratnes-pipe 1 ntsc 256 240 48000\n
```

- `<region>` is `ntsc`, `pal`, or `dendy`.
- `<width>` and `<height>` are `256` and `240`.
- `<sample_rate>` is `48000` (Hz, mono 16-bit signed PCM).

If startup fails (missing/invalid ROM, unsupported mapper, bad arguments, unreadable movie),
nothing is written to stdout, an error message is written to stderr, and `ratnes` exits non-zero.

### Reply shapes

Every reply begins with a single UTF-8 header line terminated by `\n`. A reader can frame every
reply from the first token alone:

1. **Text OK reply** (no payload):
   ```text
   ok <fields...>\n
   ```
2. **Error reply** (no payload):
   ```text
   err <message>\n
   ```
   A bad command never crashes the process and leaves the machine state unchanged.
3. **Single binary payload** (`data`):
   ```text
   data <byte_len>\n
   <exact byte_len bytes>end\n
   ```
4. **Frame payload** (`frame`, video followed by audio):
   ```text
   frame <frames> <cycles> <video_len> <audio_len>\n
   <exact video_len bytes><exact audio_len bytes>end\n
   ```
   - Video bytes: `256 * 240` little-endian `u16` values (`video_len = 122880`), each masked with
     `0x01FF` (bits 0–5 are the palette index, bits 6–8 are the PPUMASK emphasis bits). This is the
     exact byte sequence hashed by `ratnes run --hash`.
   - Audio bytes: little-endian signed `i16` mono samples at 48 kHz (`audio_len = 2 * N`), produced
     by the same integer mixer, resampler and filters as `ratnes run --wav`. Silence is 0.
   - Both `data` and `frame` end with the 4-byte literal trailer `end\n` immediately after the
     declared byte count (with no extra separator newline before `end\n`).

## Controller byte encoding

Controller arguments (`<pad0>`, `<pad1>`) are exactly 2 hexadecimal digits (`00`..`ff`, case
insensitive). Bit assignments match `crates/nes/src/lib.rt` and `crates/movie/src/lib.rt`:

| Bit | Mask | Button |
|---|---|---|
| 0 | `0x01` | A |
| 1 | `0x02` | B |
| 2 | `0x04` | Select |
| 3 | `0x08` | Start |
| 4 | `0x10` | Up |
| 5 | `0x20` | Down |
| 6 | `0x40` | Left |
| 7 | `0x80` | Right |

## Commands

### Branching a video search

These optional v1 commands let a client try many inputs from one frame.
They are unavailable with `--record`. A pipe returning `err unknown command`
for `snapshot 0` supports the original file-based `save`, `load` and `step` path.

| Command | Effect and reply |
|---|---|
| `snapshot <slot>` | Save the current machine in a numbered slot. The `data` reply contains the same bytes as a state file. |
| `recall <slot>` | Restore a slot. The reply is `ok loaded <frames> <cycles>`. |
| `trial <slot> <pad0> <pad1>` | Restore the slot and run one frame with the two hexadecimal pad bytes. |
| `trial <pad0> <pad1>` | Run one more trial frame from the current state. |
| `branches <slot> <workers> <pairs>` | Evaluate 1–64 inputs independently from the slot, using 1–16 workers. |

Slots are decimal 0–255 and local to the process. The combined limit on
serialized bytes is 16 MiB. Saving again replaces that slot. An over-budget
request keeps the old contents and returns `err snapshot budget exceeded`.
Unfilled slots cannot be recalled. As with `load`, recall resets the audio
resampler and leaves the movie cursor in place. Recalling the initial
zero-cycle state also resets the cursor and clears the partial picture.

The first `trial` sends a `frame` reply with zero audio bytes. Each subsequent
trial sends another frame, or `ok same <frames> <cycles>` if all pixels equal
the preceding **trial** picture. Other commands do not change this reference.
Both replies advance the machine. Identical pictures can hide different RAM
or timing, so compare full snapshots before merging paths. To reproduce
continuous audio, replay the selected movie with ordinary frame steps.

For example, `branches 2 4 000001000080` tries idle, A on the first pad,
then Right on the second. Each group of four hex digits is a pair of
controller bytes, player one first. Every branch runs one frame from slot
2 with a clean output buffer. This command leaves the live machine, movie
cursor, snapshots and previous trial picture unchanged. At a mid-frame
snapshot the part of the picture before that point therefore stays blank.

The reply starts with `branches 3\n` in this example, followed by three
records in input order. Each record has this layout.

```text
child <state_bytes> <offset> <picture_bytes>\n<state><picture>end\n
```

Read exactly the two indicated lengths before the four-byte trailer.
The first child has a complete 122,880-byte picture. Each later child can
replace a span of that **previous child's** picture, starting at byte
`offset`. Copy whole rows (512 bytes per row). Zero picture bytes means
an identical picture. A full state is always present. There is no audio.
Read the whole reply before issuing another command.

For keyboard cartridges, images over 16 MiB or snapshots over 128 KiB,
the pipe returns `err branches unavailable`. Use individual `trial` commands
in that case or if an older pipe returns `err unknown command`.

### `step <pad0> <pad1>`

Steps one frame via `Nes::run_frame` with `Input { pads: [pad0, pad1], reset: false }` and returns
both the video frame and its resampled audio.

- Reply: `frame <frames> <cycles> <video_len> <audio_len>\n<video><audio>end\n`

### `step_n <count> <pad0> <pad1>`

Steps `<count>` frames (decimal `u64`) via `Nes::run_frame` with `want_audio = false`, without
returning video or audio. The final frame's pixels remain available to `hash`.

- Reply: `ok stepped <count> <frames> <cycles>\n`

Note: because `step_n` disables audio generation, the audio resampler phase does not advance
during skipped frames. Video, machine state, and frame hashes are unaffected because audio output
never feeds back into `Nes`.

### `step_cycles <count> <pad0> <pad1> [reset]`

Steps `<count>` CPU cycles (decimal `u64`) via `Nes::cycle` with `want_audio = false`, holding
`Input { pads: [pad0, pad1], reset }` where `reset` is `true` if the optional literal token
`reset` is given and `false` otherwise. Not recorded into `--record`.

- Reply: `ok cycles <count> <frames> <cycles> <scanline> <dot>\n`

### `hold_reset <count>`

Keeps the reset button down for `<count>` CPU cycles more (decimal `u64`) via `Nes::hold_reset`, right after
a `step_cycles 1 <pad0> <pad1> reset`, whose cycle has put the CPU at the start of its reset sequence. The
CPU, the APU and the cartridge's side of the CPU's clock stand still; the PPU goes on with the picture unless
the console wires its reset to it (`--reset-wiring`). It is an error if the last cycle wasn't one with `reset`.
Not recorded into `--record`.

- Reply: `ok cycles <count> <frames> <cycles> <scanline> <dot>\n`

### `step_subframe <hex_pairs>`

Steps through a non-empty sequence of 1 to 1000 controller input records encoded as contiguous
4-hex-digit `<pad0><pad1>` pairs (no spaces). Each record is held via `Nes::cycle` with `reset = false` and `want_audio = false` until either a
vertical blank starts (`frames` advances) or the external controller strobe pin (`ports.out_strobe`)
transitions from high to low. Stops early after the first record that reaches a vertical blank
boundary, or when all records in the command have been consumed. Not recorded into `--record`.

- Reply: `ok subframe <consumed> <vblank> <stepped_cycles> <frames> <cycles> <scanline> <dot> <PC>\n`
  where `<consumed>` is the number of records consumed, `<vblank>` is `1` if the command stopped on
  a vertical blank boundary and `0` otherwise, `<stepped_cycles>` is the CPU cycles executed by
  this command, and `<PC>` is the CPU program counter in 4 uppercase hex digits.

**A strobe that ends as a vertical blank starts.** If `$4016.0` was cleared on a PUT cycle and
`ports.out_strobe` falls on the following GET cycle together with a vertical blank, that cycle ends
two records: the strobe ends the record being held, and the vertical blank ends the next record,
after zero cycles, so that record never reaches the console. The command consumes that next record
if it has one. If it has none, the record is *owed*: the next `step_subframe` consumes its first
record for it, for zero cycles, before stepping, and counts it in `<consumed>`. Either way the
records that drive the console, and the machine state after each, do not depend on how a client
splits its records into commands.

- A command that holds only the owed record replies `ok subframe 1 0 0 ...`: the vertical blank
  that ended that record was reported by the command before.
- These commands drop an owed record: `step`, `step_n`, `step_cycles`, `step_movie` and `reset`
  once their arguments are valid (`step_n 0` and `step_cycles 0` too, though they step nothing),
  and `load` once the state is restored. An error reply changes nothing, and `ppu`, `peek`, `time`,
  `hash`, `movie`, `palette` and `save` keep it.
- `save` does not write an owed record into the state file, and `load` drops it: a client that
  saves where a record is owed and later loads that state must skip that record itself.
- The reply does not say which records ran zero cycles. To find out whether a record was the owed
  one, send it alone: its reply has `<stepped_cycles>` `0` exactly when it was. Every other
  record drives at least one cycle, except a next record that the command itself consumed as
  above, which is always its last. `tools/compare/subframe/replay.py` sends each record that holds
  Start alone until one has driven the console, for that reason.

### `ppu`

Reports the PPU's current scanline and dot along with the frame count, CPU cycle count, and CPU
program counter without stepping the machine.

- Reply: `ok ppu <scanline> <dot> <frames> <cycles> <PC>\n`

### `step_movie`

Steps one frame using the next frame from the movie passed with `--movie`. If the movie frame has
its `power` flag set, the machine is power-cycled first (matching `ratnes run`). Advances the movie
cursor by 1. The movie's `e` lines take effect at their cycles, which are counted over the movie's own
frames and go on when the power is switched. A movie with nothing but `e` lines lasts to the end of the frame in
which the last one comes.

- Reply: `frame <frames> <cycles> <video_len> <audio_len>\n<video><audio>end\n`
- Errors: `err no movie loaded`, `err end of movie`.

### `skip_movie <count>`

Does what `<count>` `step_movie` commands do, without sending pictures or sound. It stops early where the movie
ends.

- Reply: `ok skipped <done> <cursor> <frames> <cycles>\n`, where `<done>` is the number of frames played.
- Errors: `err no movie loaded`, `err end of movie` if there was no frame left to begin with.

### `movie`

Reports the loaded movie's playback cursor and total frame count (`0 0` when no movie is loaded). A movie with
nothing but `e` lines has the total 0.

- Reply: `ok movie <cursor> <total>\n`

### `palette`

Returns the 512-entry 24-bit RGB lookup table for the ROM's region (computed with the same
`2C02G_wiki.pal` table and emphasis rules as `ratnes run --png`). Entry `p` (0–511) is 3 bytes
`(R, G, B)` at offset `3 * p`.

- Reply: `data 1536\n<1536 bytes>end\n`

### `reset`

Performs a one-frame soft reset via `Nes::run_frame` with `Input { pads: [0, 0], reset: true }`
(matching a movie frame with the `r` flag). On a front loader the PPU restarts at the top of the
picture, so the frame ends one start of vertical blank later, after 241 lines instead of 262.

- Reply: `ok reset <frames> <cycles>\n`

### `save <path>`

Serializes the machine state with `Nes::save` and writes it to `<path>`. `<path>` is everything
after the single space following `save` (so paths containing spaces are allowed).

- Reply: `ok saved <byte_len>\n`

### `load <path>`

Reads `<path>` and restores it with `Nes::restore`. On error, the machine state is left unchanged. The sound
begins a new sample here, so the same state followed by the same inputs always gives the same sound.

With `--record` the recording goes back to the inputs that led to that state. It can only be one that this session
saved: nothing says how the console came to any other, and `load` refuses it. The movie's cursor stays where it is.

- Reply: `ok loaded <frames> <cycles>\n`

### `peek <addr> [count]`

Reads `count` bytes (decimal `1`..`2048`, default `1`) from the console's 2 KiB internal RAM
starting at `<addr>` (1–4 hex digits, `0000`..`07ff`). `addr + count` must not exceed `2048`.

- Reply: `ok peek <ADDR> <HEXBYTES>\n` where `<ADDR>` is 4 uppercase hex digits and `<HEXBYTES>`
  is `2 * count` uppercase hex digits with no separators.

### `time`

Reports the elapsed frame count, CPU cycles, master clocks, formatted timestamp (`h:mm:ss.mmm`,
truncated), and exact rational time `seconds + rem_num / rem_den` seconds using the region's
crystal frequency.

- Reply: `ok time <frames> <cycles> <master> <hms_ms> <seconds> <rem_num> <rem_den>\n`

### `hash`

Reports the lowercase hex SHA-256 of the most recent frame's raw 9-bit pixels (122,880 bytes,
matching `ratnes run --hash`).

- Reply: `ok hash <frames> <cycles> <sha256_hex>\n`

### `quit`

Writes the `--record` file (if requested), replies `ok bye\n`, flushes stdout, and exits with
status 0. End-of-input on stdin also writes the `--record` file and exits with status 0.
