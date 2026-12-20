# Formal Semantics of `crates/movie`

This document describes the formal specification and proofs attached to
`crates/movie` (GitHub issue #11), complementing the prose format reference in
[movie-format.md](movie-format.md) and the overview in
[semantics.md](semantics.md).

## What is specified

`crates/movie/BUILD.bazel` needs no changes: `@rattle//bazel:rules.bzl` picks
up `crates/movie/specs/**/*.antt` and `crates/movie/proofs/**/*.antt`
automatically.

| File | Defines |
|---|---|
| [specs/Text.antt](../crates/movie/specs/Text.antt) | Reusable ASCII byte constants, `split_once_byte`, `split_lines_spec`, `split_spaces_exact_spec`, decimal `decode_u64`/`u32`/`u8` (reusing `core`'s `Decimal.of_natural`), lowercase/case-insensitive hex, `"0"`/`"1"` booleans, and 8-character `RLDUTSBA` gamepad encoding |
| [specs/Base64.antt](../crates/movie/specs/Base64.antt) | RFC 4648 Section 3.5 & 4 `encode_b64`, `decode_b64`, `decode_b64_char`, and `.rnm` `fraw` field wrappers `encode_b64_field`/`decode_b64_field` (with UTF-8 check) |
| [specs/Input.antt](../crates/movie/specs/Input.antt) | `command_bits_spec`, `raw_ports_for_spec`, `empty_frame`, `frame_at`, `FrameInput`, `frame_input`, and `frame_presses` |
| [specs/Rnm.antt](../crates/movie/specs/Rnm.antt) | Complete `.rnm` version 1 encoder (`encode_movie : Movie → List ℕ`), decoder (`decode_movie : List ℕ → Option Movie`), and validity predicate (`MovieValid : Movie → Type 0`) |
| [specs/Fm2.antt](../crates/movie/specs/Fm2.antt) | FCEUX FM2 export/import subset (`fm2_encode`, `fm2_decode`), lossy projection (`fm2_project`), and validity predicate (`Fm2Valid`) |
| [specs/Lib.antt](../crates/movie/specs/Lib.antt) | Re-exports every definition into `specs.NAME` |

## What stays tested, not specified

- **`md5::md5` (and `Md5`)**: tested against RFC 1321 vectors in
  `tests/test_movie.py`, proved `#[total]`, not functionally specified.
- **`sha256::sha256` (and `Sha256`)**: tested against FIPS 180-4 / RFC 6234
  vectors in `tests/test_movie.py`, proved `#[total]`, not functionally
  specified.
- The byte-hex helpers `md5::to_hex`, `md5::from_hex`, `sha256::to_hex`, and
  `sha256::from_hex` *are* specified and proved (they format and parse digests
  for `.rnm` headers).
- `time::format_hms_ms` and `MovieError::describe` remain proved `#[total]`
  without text specs; the exact time arithmetic in `crates/movie/src/time.rt`
  (`crystal_hz`, `gcd`, `from_master`, `for_region`, `millis_truncated`) keeps
  its existing exact-rational and coprimality contracts.

## What is proved

### 1. Code matches specification (`ensures sem` in `crates/movie/src/`)

- `lib.rt`: `Region::as_str`, `PowerOn::default`, `PortDevice::{from,to}_fm2_id`,
  `ExpansionDevice::{from,to}_fm2_id`, `Frame::empty`, `Frame::command_bits`,
  `Header::default`, `Movie::new`, `Movie::raw_ports_for`, `push_hex_byte`,
  `parse_u64`, `parse_u32`, `split_lines`.
- `base64.rt`: `encode`, `decode`, `decode_char`.
- `md5.rt` / `sha256.rt`: `to_hex`, `from_hex`, `hex_nibble`.
- `rnm.rt`: `write` (`result ≡ specs.encode_movie movie.now`), `parse`
  (`Ok m ↔ decode_movie bytes.now ≡ Some m`, `Err _ ↔ decode_movie bytes.now ≡ None`),
  plus field/line helpers.
- `fm2.rt`: `write` (`result ≡ specs.fm2_encode movie.now`), `parse`
  (`Ok m ↔ fm2_decode bytes.now ≡ Some m`, `Err _ ↔ fm2_decode bytes.now ≡ None`),
  plus port/pad/lead-frame helpers.

### 2. Theorems in `crates/movie/proofs/`

| Proof module | Theorem | Statement |
|---|---|---|
| [proofs/Base64.antt](../crates/movie/proofs/Base64.antt) | `decode-encode-b64` | `(bs : List ℕ) → bytes_below 256 bs → decode_b64 (encode_b64 bs) ≡ Ok bs` |
| [proofs/Base64.antt](../crates/movie/proofs/Base64.antt) | `decode-encode-b64-field` | `(bs : List ℕ) → bytes_below 256 bs → is_utf8 bs ≡ true → decode_b64_field (encode_b64_field bs) ≡ Some bs` |
| [proofs/Rnm.antt](../crates/movie/proofs/Rnm.antt) | `decode-encode-movie` | `(m : Movie) → MovieValid m → decode_movie (encode_movie m) ≡ Some m` |
| [proofs/Rnm.antt](../crates/movie/proofs/Rnm.antt) | `parse-deterministic` | `decode_movie bs ≡ Some m1 → decode_movie bs ≡ Some m2 → m1 ≡ m2` |
| [proofs/Rnm.antt](../crates/movie/proofs/Rnm.antt) | `same-movie-same-replay` | Equal decoded `Movie`s yield identical `frame_input`, `frame_presses`, `events`, `header.power_on`, and `header.region` |
| [proofs/Fm2.antt](../crates/movie/proofs/Fm2.antt) | `fm2-decode-encode` | `(m : Movie) → Fm2Valid m → fm2_decode (fm2_encode m) ≡ Some (fm2_project m)` |

### 3. Frame input semantics

`crates/movie/specs/Input.antt` defines `frame_at`, `raw_ports_for_spec`,
`command_bits_spec`, `FrameInput`, `frame_input`, and `frame_presses`. Because
`crates/movie` does not depend on `crates/nes`, `FrameInput` mirrors the
console's per-cycle `Input` (`pads`, `reset`) together with frame-level
`power`, `extra_commands`, and optional preserved `RawPortFrame`. The term
`frame_presses m k port button` states whether button bitmask `button` is held
on controller `port` during frame `k` of movie `m` (with out-of-range frames
evaluating to empty input, matching `src/run.rt::frame_for`).

## `MovieValid`: what `.rnm` requires for round-trip

`MovieValid m` collects the exact preconditions under which
`decode_movie (encode_movie m) ≡ Some m`:

- **Header**: `version < 2^32`, `emu_version` (if present) `< 2^32`,
  `rerecord_count < 2^64`, `rom_sha256` is 32 bytes (`< 256`), `rom_md5` is
  16 bytes (`< 256`), `power_on.alignment`/`ane_magic`/`lxa_magic`/fill byte
  `< 256`, `length ports ≡ 2`, `Other(id)` device IDs `< 2^32`, text fields
  (`rom_filename`, `savestate`, `comments`, `subtitles[i].text`, `extras[i].value`)
  are valid UTF-8 without LF/CR/NUL, `guid` (if present) is non-empty and
  clean, and `extras[i].key` is non-empty valid UTF-8 without space/LF/CR/NUL.
- **Raw ports**: `raw_ports` indices are strictly increasing, each `< length frames`,
  and each port string is valid UTF-8 bytes `< 256`.
- **Frames**: each frame has 2 pad bytes `< 256`, `extra_commands < 256` with
  bits 0 and 1 clear (`bit_and extra_commands 3 ≡ 0`); raw frames have
  `pads ≡ [0, 0]`; non-raw frames have `pad ≡ 0` on any non-gamepad port when
  `fourscore` is `false`.
- **Events**: each event has `cycle < 2^64`, 2 pad bytes `< 256`, and cycles
  appear in non-decreasing order.

## FM2: exact fields preserved and lost

`fm2_project m` captures the exact lossy projection of FM2 export followed by
import:

- **Lost**:
  1. `header.rom_sha256` → `None`
  2. `header.power_on` (`ram`, `alignment`, `ane_magic`, `lxa_magic`) →
     `default_power_on` (`Fill(0)`, alignment `0`, `ane_magic = 0xEE`,
     `lxa_magic = 0xFF`)
  3. `events` (`Vec<CycleEvent>`) → `[]`
  4. `header.ports` when `header.fourscore == true` →
     `[PortDevice::Gamepad, PortDevice::None]` (because FM2 omits `port0` and
     `port1` lines when `fourscore 1` is written)
- **Preserved** (for `Fm2Valid m`, which additionally requires `version == 3`,
  no `|`/`\n`/`\r`/`\0` in raw port strings, no `extras` key colliding with a
  known FM2 header key or starting with tab/`|`, and `raw_ports` present iff
  `Fm2NeedsRaw h` holds): every other header field, every frame's `pads`,
  `reset`, `power`, `extra_commands`, and every raw port frame.

## Justified source changes

Two pure, behaviour-preserving helpers were introduced in
`crates/movie/src/lib.rt` because the corresponding Rattle standard library
items lack text-level `ensures` clauses:

1. **`crate::push_hex_byte`** (6 call sites: `md5::to_hex`, `sha256::to_hex`,
   `rnm::write_power_on` ×3, `rnm::format_flags`): replaces
   `format!("{:02x}", byte)` using a 16-byte lowercase hex table.
   - **Why:** Rattle's `std::fmt::eager::Arguments::flags` and `width` only
     carry `KeepsOutcome` (`after.is_ok ≡ before.is_ok`) and do not specify the
     formatted `text` when width/padding options are set. Plain
     `format!("{}", ...)` calls (decimal integers and strings) *are* fully
     specified by the standard library and were left unchanged.
   - **Equivalence:** produces the exact same two lowercase ASCII hex bytes for
     every `u8`.

2. **`crate::str_eq`** (63 call sites: 42 in `rnm.rt`, 21 in `fm2.rt`): replaces
   `a == b` on `&str` with a byte-by-byte comparison loop.
   - **Why:** Rattle's `core::str::traits::impl PartialEq for &str` omits an
     `ensures` clause (even though `core::slice::comparing::are_equal` inside
     it ensures `result ≡ specs.cmp.text_eq ...`).
   - **Equivalence:** returns `true` iff the two `&str` values have identical
     length and identical byte sequences (`specs.bytes_eq_b a.now b.now`).
