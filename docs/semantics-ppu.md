# 2C02 PPU Savestate Codec Semantics

This document covers the formal specification and proof of the canonical
little-endian savestate and search-key codec for `crates/ppu`
([crates/ppu/src/state.rt](../crates/ppu/src/state.rt), GitHub issues #11 and
#25).

The wire format is documented in [savestate-format.md](savestate-format.md)
(format version `6`).

## Files

| File | Role |
|---|---|
| [crates/ppu/specs/Codec.antt](../crates/ppu/specs/Codec.antt) | Reusable primitive byte-codec specs (copied verbatim from `crates/apu/specs/Codec.antt`) |
| [crates/ppu/proofs/Codec.antt](../crates/ppu/proofs/Codec.antt) | Reusable round-trip and injectivity lemmas (copied verbatim from `crates/apu/proofs/Codec.antt`, import path changed to `Rattle.ppu.specs.Codec`) |
| [crates/ppu/specs/StateCodec.antt](../crates/ppu/specs/StateCodec.antt) | Encoding/decoding specs for `BgState`, `SpriteState`, `Ppu`, `PpuValid`, `PpuKeyValid`, `KeyEq`, `encode_ppu`, `encode_key`, `decode_ppu`, `decode_key_into` |
| [crates/ppu/proofs/StateCodec.antt](../crates/ppu/proofs/StateCodec.antt) | Round-trip (`decode-encode-ppu`, `decode-encode-ppu-exact`), template key round-trip (`decode-key-into-encode-key`), and key injectivity (`key-injective`, `key-injective-full`) |
| [crates/ppu/src/state.rt](../crates/ppu/src/state.rt) | `ensures codec` on all 19 codec functions, plus `ensures valid` and `ensures roundtrip` on `save`, and `ensures valid` and `ensures key_injective` on `key` (zero `requires` on `save`, `key`, `load`) |
| [crates/ppu/proofs/Lib.antt](../crates/ppu/proofs/Lib.antt) | Discharges the codec goals for `state.rt` and the three `Ppu` invariant goals affected by tightening `mask_delay_ok` and adding `out_pipe_ok` |
| [crates/ppu/proofs/Invariants.antt](../crates/ppu/proofs/Invariants.antt) | Strengthened loop invariants for the 6 `state-*` loop functions (`state-get_u64`, `state-get_bytes`, `state-save_spr`, `state-load_spr`, `state-write_common`, `state-load_regs_and_flags`) |

## Field Audit and Findings

Every field of `Ppu`, `BgState`, and `SpriteState` is carried by `save`, `load`,
and `key` (except the 4 fields intentionally omitted from `key` listed below).
In particular, both recently added fields—`ppudata_read_cooldown` (six-dot
`$2007` read cooldown) and `out_pipe: [u8; 2]` (two-dot video output
pipeline)—are serialized, deserialized, and range-checked in
`crates/ppu/src/state.rt`.

Two mismatches between `Ppu`'s `ghost` invariants in
[crates/ppu/src/lib.rt](../crates/ppu/src/lib.rt) and the checks enforced by
`state::load` were found and fixed:

1. **`Ppu::mask_delay_ok` was too weak.** It stated `mask_delay ≤ 5`, while
   `MASK_RENDER_DELAY_DOTS` is `2` and `state::load` rejects `mask_delay > 2`.
   Tightened to `mask_delay ≤ 2` (all existing methods in `crates/ppu` already
   preserved it).
2. **`Ppu::out_pipe` had no `ghost` invariant.** `state::load` rejects
   `out_pipe[0] > 31 || out_pipe[1] > 31`. Added
   `ghost out_pipe_ok: { (get_or out_pipe 0 0 ≤ 31) × (get_or out_pipe 1 0 ≤ 31) }`
   (with `ghost { from native.List use get_or };`).

Two minor stale documentation notes were observed (left unchanged because they
are outside this task's owned files / comments):

- `crates/ppu/src/lib.rt:130` describes `ppudata_read_pending` as `(0..=3)`,
  while `PPUDATA_READ_DELAY_DOTS = 6` and `ppudata_read_pending_ok` allows
  `≤ 6`.
- `docs/savestate-format.md:133` still names old `SpriteState` evaluation
  fields (`eval_n`, `eval_m`, `eval_found`, `eval_copying`,
  `eval_overflow_check`, `eval_overflow_skip`, `eval_done`) above the v3
  additions paragraph that lists the current fields (`oam2_addr`,
  `oam2_overflow`, `eval_copy_step`, etc.).

## What `key` Omits and Why

`encode_common include_full p` writes the exact same bytes for `save` (`true`)
and `key` (`false`) except for four fields:

| Field | Size | Why omitted from `key` |
|---|---|---|
| `frame` | 8 B (`u64` LE) | Monotonic frame counter; never read by `Ppu::tick` or register logic |
| `vblanks` | 8 B (`u64` LE) | Monotonic vblank counter; never read by `Ppu::tick` or register logic |
| `power_on_oam` | 256 B | Copied once into `oam` during `Ppu::power_on`; never read again, not even on reset |
| `power_on_palette` | 32 B | Copied once into `palette` during `Ppu::power_on`; never read again, not even on reset |

`latch_decay_dots` and `warmup_enabled` are **kept** in `key` because
`tick_decay` and `Ppu::reset` still read them.

## Validity Predicates and Theorems

In `crates/ppu/specs/StateCodec.antt`:

- `BgValid bg`: `latch_at ≤ 3` and the four 16-bit shifter fields `< 2^16`.
- `SprValid spr`: `secondary_oam` length `32`, `oam2_addr ≤ 31`,
  `eval_copy_step ≤ 3`, `fetch_addr_lo < 2^16`, and the six 8-element arrays
  have length `8`.
- `PpuKeyValid p`: `scanline < ppu_lines_for p.region`, `dot < 341`,
  `ciram`/`oam`/`palette` lengths (`2048`/`256`/`32`), `latch_decay_dots < 2^64`,
  `mask_delay ≤ 2`, `v_copy_delay ≤ 3`, `v ≤ 32767`, `t ≤ 32767`,
  `fine_x ≤ 7`, `ppudata_read_pending ≤ 6`, `ppudata_read_cooldown ≤ 6`,
  `out_pipe` length `2` with both entries `≤ 31`, `latch_age` length `8` with
  all entries `< 2^64`, `BgValid p.bg`, and `SprValid p.spr`.
- `PpuValid p`: `PpuKeyValid p` together with `frame < 2^64`, `vblanks < 2^64`,
  `length power_on_oam ≡ 256`, and `length power_on_palette ≡ 32`.
- `KeyEq a b`:
  ```antt
  record b {
    frame = a.frame;
    vblanks = a.vblanks;
    power_on_oam = a.power_on_oam;
    power_on_palette = a.power_on_palette;
  } ≡ a
  ```

Proved in `crates/ppu/proofs/StateCodec.antt`:

- `decode-encode-ppu : (p : Ppu) (rest : List ℕ) → PpuValid p → decode_ppu p.region (encode_ppu p ++ rest) ≡ Ok (p, rest)`
- `decode-encode-ppu-exact : (p : Ppu) → PpuValid p → decode_ppu p.region (encode_ppu p) ≡ Ok (p, [])`
- `decode-key-into-encode-key : (tmpl p : Ppu) (rest : List ℕ) → PpuKeyValid p → decode_key_into tmpl (encode_key p ++ rest) ≡ Ok (record p { frame = tmpl.frame; vblanks = tmpl.vblanks; power_on_oam = tmpl.power_on_oam; power_on_palette = tmpl.power_on_palette }, rest)`
- `key-injective : (a b : Ppu) → PpuKeyValid a → PpuKeyValid b → encode_key a ≡ encode_key b → KeyEq a b`
- `key-injective-full`: equal keys plus equal `frame`, `vblanks`, `power_on_oam`, and `power_on_palette` imply `a ≡ b`.

On the Rust side (`crates/ppu/src/state.rt`), with no `requires` on `save`,
`key`, or `load`:

- `save(ppu, out)`:
  - `ensures codec { out.new ≡ out.old ++ specs.encode_ppu ppu.now }`
  - `ensures valid { specs.PpuValid ppu.now }`
  - `ensures roundtrip { specs.decode_ppu ppu.now.region (specs.encode_ppu ppu.now) ≡ Ok (ppu.now, []) }`
- `key(ppu, out)`:
  - `ensures codec { out.new ≡ out.old ++ specs.encode_key ppu.now }`
  - `ensures valid { specs.PpuKeyValid ppu.now }`
  - `ensures key_injective { (other : types.Ppu) → specs.PpuKeyValid other → specs.encode_key ppu.now ≡ specs.encode_key other → specs.KeyEq ppu.now other }`
- `load(data, expect_region)`:
  - on `Ok (ppu, n)`: `n ≤ length data`, `decode_ppu expect_region data ≡ Ok (ppu, drop n data)`, and `PpuValid ppu`.
  - on `Err e`: `decode_ppu expect_region data ≡ Err e`.

Every valid `Ppu` value satisfies `PpuValid` and `PpuKeyValid` unconditionally
from the type's `ghost` invariants and integer/array widths.

## Mutation Checks

Both mutations were checked with `RATNES_PROVE_LINES=2000 tools/prove.sh codec-ppu`
and then reverted:

1. **Drop one field from `save`** (commented out
   `out.push(ppu.ppudata_read_cooldown);` in `write_common` in
   `crates/ppu/src/state.rt`): rejected in `//crates/ppu:ppu` at
   `state-write_common-loop-i-init` (`Lib.antt:737`: missing `borrow-push-15`)
   and `state-write_common-returns-clause-codec` (`Lib.antt:769`: missing
   `push-15`).
2. **Swap two adjacent fields in the spec** (swapped
   `encode_u8 p.ppudata_read_pending` and `encode_u8 p.ppudata_read_cooldown`
   in `encode_regs_and_flags` in `crates/ppu/specs/StateCodec.antt`): rejected
   in `//crates/ppu:ppu` at `decode-encode-regs-and-flags`
   (`StateCodec.antt:240`) and `state-write_common-returns-clause-codec`
   (`Lib.antt:783`: `ppudata_read_cooldown ∷ ppudata_read_pending` vs
   `ppudata_read_pending ∷ ppudata_read_cooldown`).

## Verification

- `RATNES_PROVE_LINES=4000 tools/prove.sh codec-ppu`:
  `proved: every goal of proof/codec-ppu at 79f169dd11e2d5c4640ea6a229f82e18efcae3e1`
- Full `--test` run recorded after restoring both mutations (see below).
