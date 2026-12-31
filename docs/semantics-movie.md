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
| [specs/Time.antt](../crates/movie/specs/Time.antt) | Exact crystal frequency fractions (`crystal_hz_spec`), normalized elapsed time validity (`ElapsedValid`), `from_master_spec`, `for_region_spec`, `millis_truncated_spec`, fixed-width decimal digits (`encode_dec2`, `encode_dec3`), `format_hms_ms_spec`, and inverse `parse_hms_ms_spec` |
| [specs/Base64.antt](../crates/movie/specs/Base64.antt) | RFC 4648 Section 3.5 & 4 `encode_b64`, `decode_b64`, `decode_b64_char`, and `.rnm` `fraw` field wrappers `encode_b64_field`/`decode_b64_field` (with UTF-8 check) |
| [specs/Input.antt](../crates/movie/specs/Input.antt) | `command_bits_spec`, `raw_ports_for_spec`, `empty_frame`, `frame_at`, `FrameInput`, `frame_input`, and `frame_presses` |
| [specs/Rnm.antt](../crates/movie/specs/Rnm.antt) | Complete `.rnm` version 1 encoder (`encode_movie : Movie → List ℕ`), decoder (`decode_movie : List ℕ → Option Movie`), modular `RnmSeen = List (List ℕ)` / `decode_power_on_field` / `is_power_on_key` / `mk_rnm_seen`, and validity predicate (`MovieValid : Movie → Type 0`) |
| [specs/Fm2.antt](../crates/movie/specs/Fm2.antt) | FCEUX FM2 export/import subset (`fm2_encode`, `fm2_decode`), lossy projection (`fm2_project`), and validity predicate (`Fm2Valid`) |
| [specs/Blocks.antt](../crates/movie/specs/Blocks.antt) | What SHA-256 and MD5 share: a message with its padding (`over_message`), taken block by block |
| [specs/Sha256.antt](../crates/movie/specs/Sha256.antt) | `sha256_digest`, written from FIPS 180-4 |
| [specs/Md5.antt](../crates/movie/specs/Md5.antt) | `md5_digest`, written from RFC 1321 |
| [specs/Lib.antt](../crates/movie/specs/Lib.antt) | Re-exports every definition into `specs.NAME` |

## What stays tested, not specified

- `MovieError::describe` remains proved `#[total]` without a text spec.

## What is proved

### 1. Code matches specification (`ensures sem` in `crates/movie/src/`)

- `lib.rt`: `Region::as_str`, `PowerOn::default`, `PortDevice::{from,to}_fm2_id`,
  `ExpansionDevice::{from,to}_fm2_id`, `Frame::empty`, `Frame::command_bits`,
  `Header::default`, `Movie::new`, `Movie::raw_ports_for`, `push_hex_byte`,
  `parse_u64`, `parse_u32`, `split_lines`.
- `time.rt`: `crystal_hz`, `gcd` (`ensures is_gcd`), `from_master`, `for_region`,
  `millis_truncated`, `push_dec2`, `push_dec3`, `format_hms_ms`.
- `base64.rt`: `encode`, `decode`, `decode_char`.
- `md5.rt` / `sha256.rt`: `to_hex`, `from_hex`, `hex_nibble`, and the hashes
  themselves: `sha256(data)` is `specs.sha256_digest data` and `md5(data)` is
  `specs.md5_digest data` for every `data`. The contracts of `update` and
  `finish` say what each of them does to the blocks taken in and the bytes held.
  [`HashExamples.antt`](../crates/movie/proofs/HashExamples.antt) has the prover
  compute published digests from the two specifications, three for SHA-256 and
  the seven of RFC 1321 for MD5, as a check that they were copied without a slip.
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
| [proofs/Rnm.antt](../crates/movie/proofs/Rnm.antt) | `decode-power-on-step` | Self-contained round-trip for `encode_power_on` (isolated so adding a `PowerOn` field only adds one `decode-po-*-step` call), including the clock-phase keys `power-on.get-first` (`decode-po-bool-step`) and `power-on.dot-offset` (`decode-po-dec-step`, decimal, omitted at its default `0`; `HeaderValid` bounds it below 256) |
| [proofs/Rnm.antt](../crates/movie/proofs/Rnm.antt) | `decode-encode-movie` | `(m : Movie) → MovieValid m → decode_movie (encode_movie m) ≡ Some m` |
| [proofs/Rnm.antt](../crates/movie/proofs/Rnm.antt) | `parse-deterministic` | `decode_movie bs ≡ Some m1 → decode_movie bs ≡ Some m2 → m1 ≡ m2` |
| [proofs/Rnm.antt](../crates/movie/proofs/Rnm.antt) | `same-movie-same-replay` | Equal decoded `Movie`s yield identical `frame_input`, `frame_presses`, `events`, `header.power_on`, and `header.region` |
| [proofs/Fm2.antt](../crates/movie/proofs/Fm2.antt) | `fm2-decode-encode` | `(m : Movie) → Fm2Valid m → fm2_decode (fm2_encode m) ≡ Some (fm2_project m)` |
| [proofs/Time.antt](../crates/movie/proofs/Time.antt) | `from_master_none_iff`, `from_master_exact` | Exact `None` characterization (`hz_num = 0 ∨ hz_den = 0 ∨ u64_max < (master * hz_den) / hz_num`) and exact rational equation `(e.seconds * e.rem_den + e.rem_num) * hz_num ≡ master * hz_den * e.rem_den` with `ElapsedValid e` and `e.rem_num = 0 → e.rem_den = 1` |
| [proofs/Time.antt](../crates/movie/proofs/Time.antt) | `elapsed_rational_unique` | Any two `ElapsedValid` values representing equal rational numbers are identical (`a ≡ b`) |
| [proofs/Time.antt](../crates/movie/proofs/Time.antt) | `for_region_never_overflows`, `for_region_exact` | For every `master ≤ u64_max` and every `Region`, `for_region_spec` never overflows and satisfies `ElapsedValid` and the exact rational equation |
| [proofs/Time.antt](../crates/movie/proofs/Time.antt) | `millis_truncated_bounds` | `ms < 1000` and `ms * rem_den ≤ rem_num * 1000 < (ms + 1) * rem_den` (exact floor truncation, never rounding) |
| [proofs/Time.antt](../crates/movie/proofs/Time.antt) | `parse_format_hms_ms`, `format_hms_ms_injective` | `parse_hms_ms_spec (format_hms_ms_spec e) ≡ Some (e.seconds, millis_truncated_spec e)` for `ElapsedValid e`, hence `format_hms_ms_spec` is injective on `(seconds, millis_truncated_spec)` |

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
  `< 256` (`power_on.unexpected_dmc_reload` is a boolean, default `true`,
  omitted when `true` and written as `0` when `false`), `length ports ≡ 2`,
  `Other(id)` device IDs `< 2^32`, text fields (`rom_filename`, `savestate`,
  `comments`, `subtitles[i].text`, `extras[i].value`) are valid UTF-8 without
  LF/CR/NUL, `guid` (if present) is non-empty and clean, and `extras[i].key`
  is non-empty valid UTF-8 without space/LF/CR/NUL.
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
  2. `header.power_on` (`ram`, `alignment`, `ane_magic`, `lxa_magic`,
     `unexpected_dmc_reload`) → `default_power_on` (`Fill(0)`, alignment `0`,
     `ane_magic = 0xEE`, `lxa_magic = 0xFF`, `unexpected_dmc_reload = true`)
  3. `events` (`Vec<CycleEvent>`) → `[]`
  4. `header.ports` when `header.fourscore == true` →
     `[PortDevice::Gamepad, PortDevice::None]` (because FM2 omits `port0` and
     `port1` lines when `fourscore 1` is written)
- **Preserved** (for `Fm2Valid m`, which additionally requires `version == 3`,
  `PortDevice::Other(id)` with `5 ≤ id < 2^32`, `ExpansionDevice::Other(id)`
  with `1 ≤ id < 2^32`, no `|`/`\n`/`\r`/`\0` in raw port strings (with
  `fourscore`, `port2` may have `|`: it is `pad3|pad4|port2`), no `extras`
  key colliding with a known FM2 header key or starting with tab/`|`, and
  `raw_ports` present iff `Fm2NeedsRaw h` holds — with each raw port field
  compatible with `fm2_decode_port` when `fourscore == false`: `Gamepad`
  decodes to `Some 0`, `None` is empty, and expansion `None` has empty
  `port2`): every other header field, every frame's `pads`, `reset`, `power`,
  `extra_commands`, and every raw port frame.

## State of the proofs

Updated after every hosted `tools/prove.sh codec-movie` run.

### Accepted by hosted job (snapshot `cc423b2c`, **proved**, 0 errors)

Every goal of `//crates/movie:movie` and all downstream targets proved at
snapshot `cc423b2c3c94918fb0ccab7b1a175d872ec5c72b` (exit code 0, 0 axioms,
0 `#[partial]`):

- **Specs** (`crates/movie/specs/`): `Text.antt`, `Base64.antt`, `Input.antt`,
  `Rnm.antt`, `Fm2.antt`, `Blocks.antt`, `Sha256.antt`, `Md5.antt`, `Lib.antt`.
- **Source contracts** (`crates/movie/src/`): `lib.rt`, `time.rt`, `md5.rt`,
  `sha256.rt`, `base64.rt`, `fm2.rt`, `rnm.rt`.
- **Proof modules** (`crates/movie/proofs/`): `Time.antt`, `Text.antt`,
  `Base64.antt`, `Helpers.antt`, `Invariants.antt`, `Lib.antt`, `Rnm.antt`,
  `Fm2.antt`, `Blocks.antt`, `Sha256.antt`, `Md5.antt`, `HashExamples.antt`.
- **Key theorems**: `decode-encode-b64`, `decode-encode-b64-field`,
  `decode-power-on-step`, `encode-header-reassoc`, `decode-encode-header-p1`,
  `decode-encode-header-p2`, `decode-encode-header`, `decode-encode-frames`,
  `decode-encode-events`, `decode-encode-movie`, `parse-deterministic`,
  `same-movie-same-replay`, `fm2-decode-encode-header`,
  `fm2-decode-lead-frame`, `fm2_decode_encode_frames`, `fm2-decode-encode`.

### Failing (0)

None.

### Mutation check (snapshot `26fa0efb`, **rejected** as expected)

- **Mutation**: commented out the `power-on.unexpected-dmc-reload` write block
  in `crates/movie/src/rnm.rt` (`write_power_on`, lines 308–313).
- **Result**: `tools/prove.sh codec-movie` exited 1 (`//crates/movie:movie`
  failed at `crates/movie/proofs/Lib.antt:487:38`:
  `known.if-lxa_magic-ne255` has no field `out` because the final field write
  was removed from `write_power_on`'s postcondition proof).
- **Restored**: `crates/movie/src/rnm.rt` restored to its proved contents and
  checked with `git diff crates/movie/src/rnm.rt`.

### Final run (snapshot `6dbe60b2`, **proved and tested**)

`tools/prove.sh --test codec-movie` exited 0 (8m53s):

`proved and tested: every goal and every test of try/codec-movie at 6dbe60b2ce084090b0faf71676618569aa91075d`

### Time arithmetic and formatter (`ppu11`, issue #11)

- **Specs & proofs added**: `crates/movie/specs/Time.antt` (re-exported from `specs/Lib.antt`),
  `ensures sem` on `crystal_hz`, `from_master`, `for_region`, `millis_truncated`, `push_dec2`,
  `push_dec3`, and `format_hms_ms` in `crates/movie/src/time.rt`, and standalone theorems
  (`crystal_hz_bounds`, `from_master_none_iff`, `from_master_exact`, `elapsed_rational_unique`,
  `for_region_never_overflows`, `for_region_exact`, `millis_truncated_bounds`,
  `parse_format_hms_ms`, `format_hms_ms_injective`) in `crates/movie/proofs/Time.antt`.
- **Proved** (snapshot `07eaae68`): `tools/prove.sh ppu11` exited 0
  (`proved: every goal of proof/ppu11 at 07eaae688b7e54fbb84959cfd419e9ddb4a31fb3`).
- **Code mutation check** (snapshot `b89350ff`, **rejected** as expected): changed
  `out.push('.')` to `out.push(':')` in `format_hms_ms`; `//crates/movie:movie` failed at
  `crates/movie/src/time.rt:150` (`time-format_hms_ms`, `goal returns-clause-sem`). Restored.
- **Spec mutation check** (snapshot `8f268287`, **rejected** as expected): changed
  `ntsc_hz_den = 11` to `12` in `crates/movie/specs/Time.antt`; `//crates/movie:movie` failed
  at `crates/movie/src/time.rt:37` (`time-crystal_hz`, `goal returns-clause-sem`, `11` vs `12`).
  Restored.

## Adding a `PowerOn` field (cost for issue #14)

`RnmSeen` is a list of seen key byte strings (`List (List ℕ)`) and power-on
header decoding is factored into `decode_power_on_field` and `is_power_on_key`
so that adding a new optional `PowerOn` field (for example, PPU dot at reset or
APU parity at power-on) is a local change and does not touch sibling header
branches in `specs/Rnm.antt` or `proofs/Rnm.antt`:

1. **`crates/movie/src/lib.rt` & `rnm.rt`**: add the field to `PowerOn`,
   `PowerOn::default`, `Seen`, `Seen::new`, `write_power_on`, and one
   `else if` branch in `parse_header_line`.
2. **`crates/movie/specs/Rnm.antt`**: add the default constant and field to
   `default_power_on`, one line to `encode_power_on`, one branch to
   `decode_power_on_field`, one disjunct to `is_power_on_key`, and one
   parameter/`seen_cons` line to `mk_rnm_seen`.
3. **`crates/movie/proofs/Invariants.antt`**: pass the new `now.seen.<field>`
   argument to `mk_rnm_seen` in `rnm-parse.loop-idx`.
4. **`crates/movie/proofs/Lib.antt`**: extend the `seen_has_eq_field` and
   `rnm_mk_seen_equiv_at` tuples by one entry, pass the new field to
   `mk_rnm_seen` call sites, and add one `inl w` branch in
   `rnm-parse_header_line-returns-clause-sem` (and one `false` conjunct in
   `rnm_header_line_fallthrough`).
5. **`crates/movie/proofs/Rnm.antt`**: add one `decode-po-*-step` call in
   `decode-power-on-step` (and one `seen_has ... ≡ false` parameter), plus the
   field's `not_po` line in `decode-encode-header`.
6. **`crates/movie/proofs/Fm2.antt`**: no proof change is needed for the
   projection because `fm2_project_header` resets `power_on` to
   `default_power_on` directly.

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

3. **`time::push_dec2` and `time::push_dec3`** (`crates/movie/src/time.rt`):
   replace the zero-padded `{:02}` and `{:03}` format specifiers in
   `format_hms_ms` while keeping plain `format!("{}:", hours)` for `hours`.
   - **Why:** same as `push_hex_byte` above — Rattle's `Arguments::flags` and
     `Arguments::width` carry no `text` specification, whereas plain `{}` for
     decimal integers is fully specified.
   - **Equivalence:** pushes the exact same 2-digit (`n < 100`) and 3-digit
     (`n < 1000`) zero-padded ASCII decimal bytes.
