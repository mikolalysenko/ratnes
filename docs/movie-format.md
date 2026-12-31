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
| `microphone` | `0` or `1` | The second controller is a Famicom's: it has a microphone, and `T` in its field stands for somebody who blows into it, as in FCEUX |
| `fds` | `0` or `1` | Famicom Disk System movie |
| `new-ppu` | `0` or `1` | FCEUX `NewPPU` flag |
| `savestate` | UTF-8 text | Embedded savestate payload (preserved from FM2) |
| `power-on.ane-magic` | 2 hex digits | Unstable opcode ANE (`$8B`) magic byte (defaults to `ee` when absent, matching `nes::PowerOn::default()`; omitted when writing the default) |
| `power-on.lxa-magic` | 2 hex digits | Unstable opcode LXA (`$AB`) magic byte (defaults to `ff` when absent, matching `nes::PowerOn::default()`; omitted when writing the default) |
| `power-on.unexpected-dmc-reload` | `0` or `1` | Whether an implicit DMC stop in the same APU cycle as a load DMA triggers an unexpected 4-cycle reload DMA (defaults to `1` = post-mid-1990 RP2A03G/H; omitted when writing the default) |
| `power-on.palette` | `zero` or `blargg-nes` | Initial contents of PPU palette RAM (`$3F00-$3F1F`) at power-on (defaults to `zero`, all zero bytes; `blargg-nes` is the table measured on blargg's NTSC NES in `blargg_ppu_tests_2005.09.15b`; omitted when writing the default; see [nondeterminism.md](nondeterminism.md)) |
| `power-on.get-first` | `0` or `1` | Whether the CPU's first cycle is a GET cycle (`nes::PowerOn::get_first`; defaults to `0`, a PUT cycle, when absent; omitted when writing the default; see [nondeterminism.md](nondeterminism.md)) |
| `power-on.dot-offset` | decimal `0..255` | Whole PPU dots by which the PPU leads the CPU at power-on, on top of `power-on.alignment` and of the six dots every start has (`nes::PowerOn::dot_offset`, reduced modulo 3 on NTSC and Dendy and modulo 4 on PAL; defaults to `0` when absent; omitted when writing the default) |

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
  - With `fourscore 1`, `<p0>` and `<p1>` are the first two pads and `<p2>` is everything after them in an
    FM2 line, `pad3|pad4|port2`.
  - For a `zapper`, the string is FM2's `X Y B Q Z`: the pixel the gun points at, whether the trigger is pulled
    (`1`), and two numbers of FCEUX's own model, which ratnes keeps and does not use. A pixel off the screen points
    away from it.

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

### Event semantics (version 1 clarification)

The original version 1 specification gave only the syntax of `e` lines. The rules
below clarify their exact meaning during replay so that recordings are
unambiguous and replay requires no lookahead:

- **Cycle origin and duration:** `<cycle>` is the 0-based CPU cycle count since
  initial power-on (`Nes::counters.cycles` immediately before `Nes::cycle` runs
  that cycle). An event applies right before cycle `<cycle>` executes. Its
  `pads` and `reset` hold on cycle `<cycle>` and every subsequent cycle until
  either a later event arrives or the next frame boundary begins (where that
  frame's `f` line takes over with its own `pads` and `reset`).
- **Frame boundary order:** When a frame boundary and an event fall on the same
  cycle (including cycle `0`), the frame boundary takes effect first (applying
  the frame's `power` cycle if set, then setting active input from the frame's
  `f` line), and then the event(s) at that cycle apply in file order.
- **Same-cycle events:** Multiple events stamped with the same `<cycle>` apply
  in file order before that cycle executes. The last event supplies the `pads`
  and `reset` seen on that cycle; if any of them carries `p`, the console power
  cycles before that cycle runs.
- **Reset (`r`):** `r` asserts the console Reset line (`Input::reset = true`)
  from cycle `<cycle>` until the next event (without `r`) or the next frame
  boundary (whose `f` line lacks `r`), whichever comes first. Because
  `Nes::cycle` triggers reset on the rising edge of `input.reset`, asserting `r`
  for one cycle followed by an event without `r` on `<cycle> + 1` produces the
  same 7-cycle CPU reset sequence (and PPU/APU/DMA reset) as holding it longer;
  a subsequent event with `r` does not re-trigger reset unless an intervening
  event or frame boundary first released it. How long a button stayed down is
  not in a movie; `ratnes run --reset-hold N` adds a time after each `f` line's
  reset, in which the CPU stands still. The cycles of that time are not among
  those that `e` lines count.
- **Power (`p`):** `p` is an instantaneous action, not a held level. Immediately
  before cycle `<cycle>` executes, the console is re-created via
  `Nes::power_on` using the movie's `PowerOn` parameters; then cycle `<cycle>`
  runs with the event's `pads` and `reset` (so `rp` power-cycles and asserts
  Reset on the fresh machine). Monotonic host counters (total cycles, total
  master clocks, and completed frame count) continue accumulating across the
  power cycle.
- **Events at or after the last frame:** For a movie with one or more `f` lines
  (`N > 0`) run without `--frames` or `--cycles`, replay stops when frame
  `N - 1` completes (at frame boundary `N`). Events stamped at or after the
  cycle where frame `N` begins are not reached and are neither applied nor
  re-emitted by `--record`. When `--frames` or `--cycles` extends the run past
  frame `N - 1`, frame boundaries `k >= N` reset active input to empty
  (`pads = [0, 0]`, `reset = false`, `power = false`) and events stamped in the
  extended range fire normally.
- **Pure-event movies (events with no `f` lines):** A movie with zero `f` lines
  and one or more `e` lines starts with empty input (`pads = [0, 0]`,
  `reset = false`) and changes input only on `e` lines; frame boundaries do not
  reset it. Without `--frames` or `--cycles`, replay steps cycle by cycle
  through the last event's `<cycle>` inclusive (`total_cycles == last + 1`).
  With `--frames` or `--cycles`, replay stops at the requested limit. When
  recording (`--record`) a pure-event movie, no `f` lines are emitted so
  record-then-replay is the identity.
- **Empty movies:** A movie with zero `f` lines and zero `e` lines executes
  `0` cycles and `0` frames unless `--frames` or `--cycles` is given.

## Replay support and refusals

`ratnes run --movie` either replays a movie faithfully or exits non-zero with
a single line on stderr naming the unsupported feature and its 1-based line
number, before executing a single frame. `ratnes movie info` reports the same
check as `replayable: yes`, `replayable: with a disk` or `replayable: no (line N: REASON)`.

**Replayed:**
- Standard controllers on `port0`/`port1` (`gamepad`, or `none` when no button
  is pressed on that port in any `f` or `e` line), with `port2 none`. A port with `none` has a controller that
  nobody holds, unless `ratnes run --empty-port 1` or `2` takes it out.
- Frame lines (`f`) with `.`, `r`, `p`, or `rp` flags.
- Cycle-stamped events (`e`) with `.`, `r`, `p`, or `rp` flags (see semantics
  above). When no event falls within a frame (and no per-cycle host hook such
  as `--cycles`, `--trace`, `--wav`, `--coverage`, or `--pc` is active),
  `ratnes run` steps the frame with `Nes::run_frame`.
- `PowerOn` parameters (`power-on.ram`, `power-on.alignment`,
  `power-on.ane-magic`, `power-on.lxa-magic`, `power-on.unexpected-dmc-reload`,
  `power-on.palette`, `power-on.get-first`, `power-on.dot-offset`). Passing
  `--power-on-palette`, `--power-on-get-first`, `--power-on-dot-offset` or
  `--power-on-unexpected-dmc-reload` on the command line overrides the movie header.
- ROM hash verification (`rom-sha256`, `rom-md5`) unless `--force` is passed.
- Non-hardware metadata keys: `fm2-version`, `emu-version`, `guid`,
  `rerecord-count`, `rom-filename`, `new-ppu`/`NewPPU`, `comment`, `subtitle`,
  and FM2 `binary 0` (text mode).
- Region (`region` header in `.rnm`, `palFlag`/`dendy` in `.fm2`), resolved as
  described below.

### Region precedence and refusals

`ratnes run` and `ratnes pipe` determine the console region (and preserve it
across every power cycle) from `--region`, the movie's `region` header, and the
ROM header, in this order:

1. **`--region ntsc|pal|dendy` on the command line** always wins, overriding
   both the movie and the ROM header (settling any disagreement).
2. **Without `--region`, when a movie is loaded:** the host checks whether the
   ROM header *explicitly states* a single region:
   - NES 2.0 (`rom.header.nes2 == true`): states a single region when byte 12
     bits 1..0 are `0` (`ntsc`), `1` (`pal`), or `3` (`dendy`); value `2`
     (multi-region) does **not** state one.
   - iNES 1.0 (`rom.header.nes2 == false`): states `pal` only when the header is
     clean (`(byte7 & 0x0C) == 0` and bytes 12–15 are all zero) and byte 9 bit 0
     is `1`. Byte 9 bit 0 = `0` and dirty/archaic headers (e.g. `DiskDude!`) do
     **not** state a region.
   - If the ROM header does **not** state a region, the movie's region is used.
   - If the ROM header states the **same** region as the movie, that region is
     used.
   - If the ROM header states a **different** region than the movie, replay is
     refused before frame 0 with one line on stderr naming both:
     `ratnes: movie region '<M>' does not match ROM header region '<H>'; pass --region to override`
     (`--force` only overrides ROM hash mismatches, not region mismatches).
3. **Without `--region` or a movie:** the parsed ROM header's region is used
   (defaulting to `ntsc` for untagged/dirty iNES 1.0 and multi-region NES 2.0).

A movie with `fourscore 1` is played on a Four Score, or with `--console famicom` on the Famicom's simple adapter;
`--four-player four-score|hori|simple` says which ([nondeterminism.md](nondeterminism.md)). One with a `zapper` on a
port has a light gun there, aimed as its frames say. States, keys and recordings (`--save-state`, `--save-key`,
`--record`) cannot hold either, `ratnes pipe` and `ratnes search` have two standard controllers only, and all of them
refuse such a movie.

A movie with `microphone 1` runs on a Famicom (`--console famicom`, see [nondeterminism.md](nondeterminism.md)): nothing
else has a microphone. `--record` with `--console famicom` writes it. It refuses the other consoles and every option
that a movie has no field for. Its PPU also takes the
program's first writes, which an NES-001's ignores until the end of the first picture.

`--record` always writes the region the console actually ran in. `ratnes info`
continues to report what the ROM header says, and `ratnes movie info` continues
to report the movie's own `region` header.

**Refused (non-zero exit before frame 0):**
- `fds 1` / `FDS 1` (Famicom Disk System), unless the game is a disk ([docs/disk-system.md](disk-system.md)).
- `savestate` header (movie starting from a savestate rather than power-on).
- Devices on `port0` or `port1` other than a gamepad and a light gun (`powerpad`, `arkanoid`, `other:<id>`).
- Any expansion device on `port2` (`other:<id>`), except FCEUX's device 3, the Famicom's four-player adapter, in a
  movie with `fourscore 1`.
- Any raw port frame (`fraw`, or FM2 frames parsed into `raw_ports`) in a movie with neither `fourscore 1` nor a
  `zapper`. In a movie with one of them, a frame that is not `fraw`, or whose fields do not fit the devices.
- Cycle events in a movie with `fourscore 1` or a `zapper`.
- Extra command bits on any frame line (`+XX` / FM2 bits 2..7 such as FDS disk
  insert `0x04`, FDS disk select `0x08`, VS coin `0x10`). With a disk, the first two are replayed, and for a Vs. System the last.
- Cycle events that press buttons on a port declared `none`.
- A movie whose `region` disagrees with the single region explicitly stated by
  a ROM header, unless `--region` is passed.
- Any unknown header key preserved in `extras` (RNM `extra <key> [value]` or
  unrecognized FM2 header keys such as `RAMInitOption` / `RAMInitSeed`), other
  than `binary 0`.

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

FM2 files may have blank lines, in the header and between frames. The
[format's page](https://fceux.com/web/FM2.html) does not mention them, but
published movies have them. They mean nothing: the parser skips them, and the
writer makes none.

**Known gap:** a reset in the middle of an FM2 also costs FCEUX two dead
frames (`ppudead = 2`). Mid-movie reset offset handling is neither implemented
nor tested.

## BK2 import (BizHawk)

BizHawk's `.bk2` format is a zip archive containing `Header.txt`,
`Input Log.txt`, and optional metadata such as `SyncSettings.json`
([BK2Format](https://tasvideos.org/Bizhawk/BK2Format)). Import is handled
outside the verified crates by the untrusted host converter
`tools/movie/bk2_to_rnm.py` (Python standard library only, using `zipfile`):

```sh
python3 tools/movie/bk2_to_rnm.py INPUT.bk2 -o OUTPUT.rnm \
    [--region ntsc|pal|dendy] [--ram fill:XX|stripes] \
    [--alignment N] [--rom PATH]
```

Replay the resulting `.rnm` with `ratnes run ROM --movie OUTPUT.rnm` (pass
`--rom ROM` during conversion to emit `rom-sha256` for automatic verification).

- **Input mapping:** Columns are read by name from the `LogKey:` line in
  `Input Log.txt`. Both standard controllers (`P1` and `P2`, buttons
  `Up`, `Down`, `Left`, `Right`, `Start`, `Select`, `B`, `A`) are normalized
  to `RLDUTSBA`. A controller port absent from `LogKey:` is emitted as `none`
  with `-` in frame lines. `Reset` maps to frame flag `r` and `Power` maps to
  frame flag `p` (`rp` when both are set). Unlike FM2, no leading frame is
  dropped by default.
  - When `LogKey:` is empty (as observed in some BizHawk archives imported from
    FM2), BizHawk's `Bk2Controller` keeps the core's default
    `ControllerDefinition`. When `Core` is `NesHawk` (or unset) and
    `SyncSettings.json` unambiguously specifies non-Famicom `ControllerNES` /
    `UnpluggedNES` ports with no expansion device, `bk2_to_rnm.py` infers that
    default layout (`#Power|Reset|#P1 Up..A|#P2 Up..A|`, matching `NES.Core.cs`
    and `NESControllers.cs`; note `Fm2Import.cs` adds `Reset` before `Power`
    at import time, whereas runtime `NES.Core.cs` orders `Power` before
    `Reset`) and records a `comment bk2 note ...` line. Otherwise an empty
    `LogKey:` is refused.
  - Extra trailing empty `|` segments on a frame line (after all groups defined
    by `LogKey:`) are ignored, matching BizHawk's `Bk2Controller.SetFromMnemonic`
    skipping consecutive `|` delimiters. Non-empty extra groups and missing
    groups are refused.
- **Region:** Resolved from `--region`, then `Header.txt` (`PAL 1`/`true`) and
  `SyncSettings.json` (`RegionOverride` / `Region`, mapping `NTSC`/`1`,
  `PAL`/`2`, `Dendy`/`3`; `Auto`/`0` falls through). Conflicting explicit
  header and sync-settings regions are refused unless `--region` overrides.
  Defaults to `ntsc` when unspecified.
- **Power-on RAM:** Defaults to `fill:00` (matching `PowerOn::default()`), or
  maps `SyncSettings.json` uniform `InitialWRamStatePattern` / repeating
  `00 00 00 00 FF FF FF FF` stripes (`RamState` values are also mapped when
  unambiguous). Override with `--ram` and `--alignment`.
- **ROM hashes:** BizHawk's `Header.txt` `SHA1`/`MD5`/`CRC32` values are
  preserved as `comment bk2 ...` lines rather than `rom-md5`, because `ratnes`
  compares `rom-md5` against PRG+CHR without the iNES header whereas BizHawk
  hashes the whole image. Pass `--rom PATH` to emit `rom-sha256`.
- **Refusals (non-zero exit with a message on stderr):** Non-NES platforms
  (including `FDS`), cores other than `NesHawk`/`QuickNES` (including
  `SubNESHawk`), savestate- or SaveRAM-anchored archives
  (`StartsFromSavestate`/`StartsFromSaveRam`, `CoreState*`, `Core.bin`,
  `Greenzone`, `SaveRam*`), Four Score, Zapper or other peripherals, `P3`/`P4`
  or non-NES controller columns (including `Reset Cycle`, `FDS`, `Coin`, or
  other systems' buttons), localized non-ASCII `LogKey:` column names (upstream
  BizHawk uses English button names), analog/comma-separated input, duplicate
  or unknown `LogKey:` columns, empty `LogKey:` without an unambiguous
  `NesHawk` controller layout in `SyncSettings.json`, malformed frame lines,
  and invalid `SyncSettings.json` or unsupported `InitialWRamStatePattern`.
- **Why `SubNESHawk` is refused:** In BizHawk's source
  (`src/BizHawk.Emulation.Cores/Consoles/Nintendo/SubNESHawk/SubNESHawk.IEmulator.cs`
  and `.../NES/NES.Core.cs`), each `SubNESHawk` log line is one poll-based
  subframe ending on either a `$4016.0` falling-edge strobe
  (`controller_was_latched`) or VBlank (`frame_is_done`), with no boundary
  marker in `Input Log.txt`. Its `Reset Cycle` axis (`0..500000`) counts PPU
  steps (`do_single_step` calls) from the last VBlank or `SoftReset()`, not CPU
  cycles since power-on. Neither can be converted statically into `.rnm` `f`
  and `e` lines without running the core.
