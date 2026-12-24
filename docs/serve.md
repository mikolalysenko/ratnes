# `ratnes serve` framed binary protocol

`ratnes serve` exposes the console over stdin/stdout as a small,
resynchronisable binary protocol so that an external front end (such as the
reference tkinter player in `tools/play/play.py`) can display frames, handle
input, manage savestate slots, and record `.rnm` movies without linking a
windowing library into the verified program.

```sh
ratnes serve ROM [--region ntsc|pal|dendy] [--movie-out FILE.rnm] [--fds-bios FILE]
```

`ROM` can be a `.fds` disk image with `--fds-bios FILE` ([docs/disk-system.md](disk-system.md)).

## Frame envelope

All multi-byte integers are **little-endian**. Every message in both directions
begins with a 16-byte header followed by `payload_len` bytes of payload:

| Offset | Size | Field | Description |
|---:|---:|---|---|
| `0` | `4` | `magic` | ASCII `RNSV` (`52 4E 53 56`) |
| `4` | `1` | `version` | Protocol version (`1`) |
| `5` | `1` | `msg_type` | Message kind (see tables below) |
| `6` | `2` | `flags` | `0` on requests; error code on `ERROR` responses |
| `8` | `4` | `seq` | Client sequence number, echoed in the response |
| `12` | `4` | `payload_len` | Payload length in bytes |

Because every message starts with `RNSV` and states its `payload_len`, both
sides can resynchronise by scanning forward for `RNSV` if noise or a corrupted
message appears on the stream. The server refuses any request with
`payload_len > 1024` without allocating it.

## Startup greeting

Immediately after loading the ROM and powering on (before reading stdin), the
server writes one `HELLO` frame (`msg_type = 0x80`, `flags = 0`, `seq = 0`,
`payload_len = 16`):

| Offset | Size | Field | Value |
|---:|---:|---|---|
| `0` | `1` | `region` | `0` = NTSC, `1` = PAL, `2` = Dendy |
| `1` | `3` | `reserved` | `0, 0, 0` |
| `4` | `4` | `width` | `256` |
| `8` | `4` | `height` | `240` |
| `12` | `4` | `sample_rate` | `48000` (mono 16-bit signed PCM) |

## Client requests

| `msg_type` | Name | `payload_len` | Payload |
|---:|---|---:|---|
| `0x01` | `STEP` | `4` | `u8 pad0`, `u8 pad1`, `u8 cmd`, `u8 reserved (0)` |
| `0x02` | `SAVE` | `1` | `u8 slot` (`0..=3`, corresponding to UI slots 1–4) |
| `0x03` | `LOAD` | `1` | `u8 slot` (`0..=3`) |
| `0x04` | `QUIT` | `0` | (empty) |

- Controller bytes (`pad0`, `pad1`) use the standard NES bit order:
  bit 0 = A, bit 1 = B, bit 2 = Select, bit 3 = Start, bit 4 = Up, bit 5 = Down,
  bit 6 = Left, bit 7 = Right.
- `cmd` bit 0 asserts soft reset (`r`) for this frame; bit 1 triggers a power
  cycle (`p`) before this frame runs (ignored on frame `0`, matching
  `ratnes run`). Bits 2–7 must be `0`.
- `SAVE` stores the machine state using `Nes::save` along with the session's
  `frame_index` and `total_cycles`, how far the sound had come between two
  samples, and the inputs recorded so far for `--movie-out`.
- `LOAD` restores all of these from a slot. The recorded `.rnm` then holds the
  inputs that led to that slot and whatever is played after it, also when the
  slot was saved on another branch; and the same inputs after the same slot give
  the same picture and the same sound.
- Clean EOF on stdin flushes `--movie-out` (if set) and exits with status `0`.

## Server responses

| `msg_type` | Name | `flags` | Payload |
|---:|---|---:|---|
| `0x80` | `HELLO` | `0` | Startup metadata (16 bytes; see above) |
| `0x81` | `FRAME` | `0` | Frame header + picture + audio (see below) |
| `0x82` | `ACK` | `0` | `u8 op`, `u8 slot`, `u16 reserved (0)`, `u32 state_len` (8 bytes) |
| `0xFF` | `ERROR` | `error_code` | UTF-8 error description |

### `FRAME` payload

| Offset | Size | Field | Description |
|---:|---:|---|---|
| `0` | `8` | `frame_index` | Completed frame count since power-on (1-based after first `STEP`) |
| `8` | `8` | `total_cycles` | Monotonic CPU cycles executed (accumulated across power cycles) |
| `16` | `4` | `video_len` | `122880` (`256 * 240 * 2`) |
| `20` | `4` | `audio_len` | Number of audio bytes (`2 * sample_count`) |
| `24` | `video_len` | `video` | `256 x 240` little-endian `u16` values (`pixel & 0x01FF`: bits 0–5 palette index, bits 6–8 emphasis) |
| `24 + video_len` | `audio_len` | `audio` | Mono 16-bit little-endian signed PCM samples at `48000` Hz |

The `video` payload matches the exact bytes hashed by `ratnes run --hash`.
Palette conversion (2C02 RGB + emphasis attenuation) lives in the client,
outside the machine semantics.

### Error codes (`flags` on `ERROR`)

| Code | Meaning |
|---:|---|
| `1` | Bad frame magic, truncated header/payload, or unsupported protocol version |
| `2` | Unknown message type |
| `3` | Bad payload length, payload over `1024` bytes, or invalid field value |
| `4` | `LOAD` requested an empty savestate slot |
| `5` | Savestate decode/restore error |
| `6` | Power cycle failed |
| `7` | Failed to write `--movie-out` on `QUIT` |

Malformed requests produce an `ERROR` response without crashing the server;
subsequent valid frames continue normally.

## Recording (`--movie-out FILE.rnm`)

When `--movie-out FILE.rnm` is given, every executed `STEP` is appended as a
frame line (`f <flags> <pad0> <pad1>`) with `rom-sha256` and `rom-md5`
(PRG+CHR) in the header, matching `ratnes run --record`. The file is written on
`QUIT` or clean EOF on stdin.

## Reference front end (`tools/play/play.py`)

`tools/play/play.py` uses only the Python 3 standard library:

- **Default / `--tk` mode** starts `ratnes serve` via
  `tools/play/serve_client.py` and displays frames in a tkinter window with
  keyboard input, pause, single-frame advance, savestate slots 1–4, optional
  `--movie-out FILE.rnm` recording, and optional `--wav FILE` sample capture.
  Live audio output is out of scope.
- **Browser mode** (when `--host`, `--port`, `--state`, or `--movie` is given)
  retains the existing local HTTP viewer backed by `ratnes pipe`.
