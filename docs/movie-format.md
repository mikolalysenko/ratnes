# Native movie format (`.rnm`)

`.rnm` is ratnes's line-oriented UTF-8 input movie format. It is designed to
be strict, deterministic, readable, and easy to diff in version control.

## File encoding and structure

- Encoding: valid UTF-8. NUL bytes (`0x00`) are forbidden.
- Line endings: LF (`\n`) when written; parsers accept LF or CRLF (`\r\n`).
  A bare CR (`\r`) inside a line is an error.
- Blank lines are forbidden anywhere before the final trailing newline.
- Comments are stored as `comment <text>` header lines. There is no `#`
  comment syntax.
- A file consists of four ordered sections:
  1. **Version line** (line 1): exactly `rnm 1`.
  2. **Header**: one `key value` (or `key`) pair per line.
  3. **Frames** (zero or more lines): `f ...` or `fraw ...`.
  4. **Cycle events** (zero or more lines): `e ...`.

Any unknown header key, duplicate singleton header key, missing required
header key, out-of-order section, or malformed line is a parse error.

## Grammar

```abnf
movie       = version-line *header-line *frame-line *event-line
version-line = "rnm 1" EOL
EOL         = LF / CRLF

header-line = singleton-line / repeatable-line
frame-line  = "f " frame-flags " " port-field " " port-field EOL
            / "fraw " u8-dec " " b64-field " " b64-field " " b64-field EOL
event-line  = "e " u64-dec " " event-flags " " pad-field " " pad-field EOL

frame-flags = "."
            / ["r"] ["p"] ["+" hex-byte]   ; non-empty; extra byte != 00, bits 0..1 clear
event-flags = "."
            / ["r"] ["p"]                  ; non-empty

port-field  = pad-field / "-"              ; "-" only when port is not a gamepad (and not fourscore)
pad-field   = R L D U T S B A              ; each position is its letter or "."
R = "R" / "."
L = "L" / "."
D = "D" / "."
U = "U" / "."
T = "T" / "."
S = "S" / "."
B = "B" / "."
A = "A" / "."

b64-field   = "-" / 1*base64-char          ; "-" encodes empty string; otherwise RFC 4648 base64
hex-byte    = 2HEXDIG                      ; lowercase or uppercase on read; lowercase on write
```

## Header keys

### Required singleton keys

| Key | Value | Meaning |
|---|---|---|
| `region` | `ntsc`, `pal`, or `dendy` | Console crystal and divider timing |
| `power-on.ram` | `fill:XX` or `stripes` | Initial 2 KiB RAM state (`XX` = 2 hex digits; `stripes` = 4 bytes `$00`, 4 bytes `$FF`, repeating) |
| `power-on.alignment` | decimal `0..255` | Initial phase between CPU and PPU clock dividers |
| `port0` | `none`, `gamepad`, `zapper`, `powerpad`, `arkanoid`, or `other:<u32>` | Device attached to controller port 0 |
| `port1` | `none`, `gamepad`, `zapper`, `powerpad`, `arkanoid`, or `other:<u32>` | Device attached to controller port 1 |
| `port2` | `none` or `other:<u32>` | Device attached to the expansion port |

`power-on.ram` and `power-on.alignment` correspond directly to `PowerOn` in
`crates/nes/src/lib.rt` (see [nondeterminism.md](nondeterminism.md)).

### Optional singleton keys

| Key | Value | Meaning |
|---|---|---|
| `rom-sha256` | 64 hex digits | SHA-256 of the ROM image (canonical hash for standalone recordings; may be omitted when converted from FM2) |
| `rom-md5` | 32 hex digits | MD5 of the ROM image (retained for FM2 `romChecksum` round-trips) |
| `rom-filename` | UTF-8 text | Original ROM file name |
| `fm2-version` | decimal `u32` | Source FM2 format version (default `3`) |
| `emu-version` | decimal `u32` | Source emulator version number |
| `guid` | non-empty UTF-8 text | Movie GUID (from FM2) |
| `rerecord-count` | decimal `u64` | Number of rerecords |
| `fourscore` | `0` or `1` | NES Four Score adapter attached |
| `microphone` | `0` or `1` | Famicom controller 2 microphone enabled |
| `fds` | `0` or `1` | Famicom Disk System movie |
| `new-ppu` | `0` or `1` | FCEUX `NewPPU` flag |
| `savestate` | UTF-8 text | Embedded savestate payload (preserved from FM2) |
| `power-on.ane-magic` | 2 hex digits | Unstable opcode ANE (`$8B`) magic byte (defaults to `ee` when absent, matching `nes::PowerOn::default()`; omitted when writing the default) |
| `power-on.lxa-magic` | 2 hex digits | Unstable opcode LXA (`$AB`) magic byte (defaults to `ff` when absent, matching `nes::PowerOn::default()`; omitted when writing the default) |
| `power-on.unexpected-dmc-reload` | `0` or `1` | Whether an implicit DMC stop in the same APU cycle as a load DMA triggers an unexpected 4-cycle reload DMA (defaults to `1` = post-mid-1990 RP2A03G/H; omitted when writing the default) |

### Repeatable keys

| Key | Value | Meaning |
|---|---|---|
| `comment` | UTF-8 text | Free-form comment line (order preserved) |
| `subtitle` | `<u64-frame> <text>` | Subtitle shown at the given frame (order preserved) |
| `extra` | `<key>` or `<key> <value>` | Unrecognized header key preserved verbatim from FM2 |

## Frame lines

Each frame line describes one frame's controller state and console commands:

- `f <flags> <pad0> <pad1>` — standard frame line.
  - `<flags>` encodes soft reset (`r`, bit 0), power cycle (`p`, bit 1), and
    optional extra command bits (`+XX`, bits 2..7 such as FDS insert/select
    `04`/`08` and VS coin `10`). `.` means no commands.
  - `<pad0>` and `<pad1>` use the 8-character `RLDUTSBA` gamepad encoding
    (bit 7 down to bit 0: Right, Left, Down, Up, Start, Select, B, A), with `.`
    for released buttons. A non-gamepad or unplugged port (when `fourscore` is
    `0`) must be written as `-`.
- `fraw <cmd-u8> <p0> <p1> <p2>` — raw port frame, used when `fourscore` is
  `1` or a port holds a non-gamepad/expansion device. `<cmd-u8>` is the decimal
  command bitmask (`0..255`). `<p0>`, `<p1>`, and `<p2>` are RFC 4648 base64
  encodings of the raw port strings, or `-` for empty.

## Cycle-stamped events

Cycle-stamped event lines record input changes at exact CPU cycle offsets
since power-on:

```text
e <cycle> <flags> <pad0> <pad1>
```

- `<cycle>` is an unsigned 64-bit decimal CPU cycle count.
- Events must appear in non-decreasing `<cycle>` order.
- `<flags>` may be `.`, `r`, `p`, or `rp` (extra command bits are rejected).
- `<pad0>` and `<pad1>` always use the 8-character `RLDUTSBA` encoding.

## Full example

```text
rnm 1
rom-sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
region ntsc
power-on.ram fill:00
power-on.alignment 0
port0 gamepad
port1 none
port2 none
fm2-version 3
rerecord-count 12
comment author example
subtitle 1 opening frame
f . ........ -
f . R......A -
f r ...UT... -
e 29780 . R....... ........
e 29792 . ........ ........
```

## Versioning

Line 1 is always `rnm <major>`. This specification defines version `1`.
Readers must reject any version other than `1` with an explicit error. Any
incompatible change to syntax, field meaning, or required keys increments the
major version.

## Time formatting

When `ratnes` reports elapsed time (`ratnes movie time MASTER (ntsc|pal|dendy)`),
time is computed as exact integer rational arithmetic:

```text
seconds + rem_num / rem_den = master * hz_den / hz_num
```

using the region crystal frequencies from `crates/nes/src/clock.rt`:

- `ntsc`: `236250000 / 11` Hz
- `pal`: `212813700 / 8` Hz
- `dendy`: `212813700 / 8` Hz

Formatted timestamps use `h:mm:ss.mmm` and **truncate** sub-millisecond
fractions (never round). Hours are not wrapped at 24.

## Frame boundary

The console itself defines where one frame ends and the next begins (in
`crates/nes/src/lib.rt`, `run_frame` steps `cycle` until `Nes::frames()`,
which counts vertical blank starts, advances). Frame `k` of a `Movie` is held
from frame boundary `k` to `k + 1`, with frame `0` running from power-on.

### FCEUX FM2 offset

In FCEUX's source (`ppu.cpp`), after power-on and after reset the emulator sets
`ppudead = 2`, suppressing the vblank flag and NMI for two frames. On real
hardware (and in ratnes), the PPU sets its first vblank flag 241 scanlines
after power-on. So FCEUX's first vblank occurs at the start of its frame 2,
whereas ours occurs at the start of our frame 1, and FM2 frame `k` corresponds
to our frame `k - 1`.

- On FM2 parse, the first frame is dropped. It may carry a reset or power
  command (movies recorded from power-on often start with one, restating the
  power-on that a `Movie` already starts from), but if it has any button
  pressed (or non-blank raw port input), parsing fails with an error rather
  than silently losing input. An FM2 with no frames stays empty.
- On FM2 write, one blank frame is prepended before frame `0` when the movie
  is non-empty. An empty movie stays empty.

**Known gap:** a reset in the middle of an FM2 also costs FCEUX two dead
frames (`ppudead = 2`). Mid-movie reset offset handling is neither implemented
nor tested.
