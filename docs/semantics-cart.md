# Cartridge Formal Semantics (`crates/cart`)

This document describes the formal specification of `crates/cart` in `crates/cart/specs/`, how
the Rattle implementation is proved to compute it, the example theorems proved over the
specification, and a recipe for doing the same on the next crate.

## What is specified

All specification files are AnTT modules under `crates/cart/specs/`, re-exported through
`crates/cart/specs/Lib.antt` so `.rt` contracts can refer to every definition as `specs.NAME`.
Bazel picks up `specs/**/*.antt` automatically via `rattle_library` — no `BUILD.bazel` changes
were needed.

| File | Contents | NESdev sources |
|---|---|---|
| `crates/cart/specs/Addressing.antt` | `bank_offset`, `last_bank`, `second_last_bank`, `read_prg_ram`, `write_prg_ram`, `read_chr`, `write_chr`, `ciram_index` | Mirroring, CPU memory map, PPU memory map |
| `crates/cart/specs/Mmc5.antt` | MMC5 (5): banks, RAM chips, ExRAM and fill mode, vertical split, line counter and interrupt, and what each PPU read changes | MMC5 |
| `crates/cart/specs/Boards.antt` | NROM (0), MMC1 (1), UxROM (2), CNROM (3), MMC3/MMC6 (4), AxROM (7), MMC2/MMC4 (9, 10), Color Dreams (11), CPROM (13), VRC2/VRC4 (21, 22, 23, 25), Action 53 (28), BNROM/NINA-001 (34), GxROM (66), Sunsoft FME-7 (69), Camerica (71), Irem 74HC161/32 (78), TxSROM (118), UNROM 180 (180), the single-latch boards, and the register-file boards | See [docs/boards.md](boards.md) and NESdev wiki links beside each board |
| `crates/cart/specs/Sound.antt` | What the Namco 163, VRC6, Sunsoft 5B and MMC5 put out, and the clocks and registers of the last three | Namco 163 audio, VRC6 audio, Sunsoft 5B audio, MMC5 audio |
| `crates/cart/specs/Opll.antt` | An operator of the YM2413, and the VRC7's sound | VRC7 audio, [measurements of a YM2413](https://github.com/andete/ym2413) |
| `crates/cart/specs/Ines.antt` | `parse_mirroring`, `nes2_ram_size`, `nes2_rom_size`, `parse_ines_header`, `parse_nes2_header`, `parse_rom`, `declared_sizes` | iNES, NES 2.0 |
| `crates/cart/specs/Cart.antt` | Top-level `Cart` operations: `cart_arrangement`, `cart_irq`, `cart_cpu_clock`, `cart_ppu_addr`, `cart_ppu_read_state`, `cart_cpu_read`, `cart_cpu_read_ack`, `cart_cpu_read_board`, `cart_cpu_read_vram`, `cart_snoop_vram`, `cart_cpu_write`, `cart_ppu_read_val`, `cart_ppu_write_cart`, `cart_ppu_write_ciram`, and construction: `cart_new_board`, `cart_new_prg_ram_len`, `cart_new_chr_ram_len`, `cart_new_vram_len`, `load_trainer_prefix`, `cart_new_prg_ram`, `cart_new` | All of the above, iNES trainer, four-screen mirroring |
| `crates/cart/specs/Theorems.antt` | `Access`, `step_access`, `run_accesses`, and the theorem statements proved in `crates/cart/proofs/Theorems.antt` and `crates/cart/specs/Facts.antt` | NROM, Mirroring, iNES, NES 2.0 |
| `crates/cart/specs/Facts.antt` | Exported proofs of `Cart::new` and iNES/NES 2.0 header size theorems (importable by other crates as `Rattle.cart.specs.Facts`) | NROM, iNES, NES 2.0 |
| `crates/cart/specs/Mmc1laws.antt` | Laws of the MMC1, stated and proved in plain arithmetic for other crates (`Rattle.cart.specs.Mmc1laws`): the serial port write by write and as five writes, the write with bit 7 set, ROM reads in PRG mode 3, 8 KiB of cartridge RAM as plain memory, and what leaves the registers alone | MMC1 |
| `crates/cart/specs/Many.antt` and `Many*.antt` | `cart_cpu_clock` repeated `n` times (`cart_clocks`) and its closed form for each board with a clock, how long the interrupt line stays as it is (`cart_quiet`), and what clocks leave alone (`ManyReads`) | As for the boards |
| `crates/cart/specs/Sides.antt`, `Hush.antt`, `Places.antt` | For `crates/quick`: the boards on which the program and the picture chip keep out of each other's way (`two_sided`, `Kept`, `worked`), for how long their interrupt line stays as it is whatever the picture chip does (`Hush`, `cart_hush`), and where they put the program and the RAM at $6000 (`cart_rom_place`, `cart_ram_place`) | As for the boards |
| `crates/cart/specs/Lib.antt` | Root module re-exporting all submodules and definitions (including `Facts`) | — |

### Coverage

All functions in `crates/cart` are `#![total]` (0 `#[partial]`, 0 axioms). Every function in
`crates/cart/src/` except `board::name` (human-readable mapper name string) and
`Cart::set_mmc3_revision` carries a semantic or codec `ensures` clause tied to `specs.*`:

- `crates/cart/src/board.rt`: `bank_offset`, `last_bank`, `second_last_bank`, `read_prg_ram`,
  `write_prg_ram`, `read_chr`, `write_chr`, `ciram_index`
- `crates/cart/src/board/*.rt`: all 49 board modules (`event`, `nrom`, `mmc1`, `uxrom`, `cnrom`, `mmc3`,
  `mmc5`, `axrom`, `bnrom`, `nina001`, `gxrom`, `colordreams`, `cprom`, `camerica`, `vrc24`,
  `fme7`, `mmc24`, `action53`, `irem78`, `txsrom`, `unrom180`, `latch`, `paged` with
  `paged_write`, `paged_low`, `paged_rambo`, `paged_irq` and `paged_key`, `ntbank` with `ntbank_write`, `ntbank_n163`, `ntbank_vrc6` and `ntbank_flash`,
  `fcg` with `fcg_serial`, `mmc3x` with `mmc3x_write`, `multi` with `multi_write`,
  `disk` with `disk_write`, `menu` with `menu_write`, `outer` with `outer_write`, `mmc3multi` with `mmc3multi_write`,
  `mmc3port` with `mmc3port_write`, `mmc3clone` with `mmc3clone_write`, `jy` with `jy_units` and `jy_mmc3`, `vrcclone` with
  `vrcclone_write`, `mmc3ext` with `mmc3ext_write`,
  `counted` with `counted_write`, `autochr` with `autochr_write` and `microwire`,
  `mmc1multi` with `mmc1multi_write`,
  `lone` with `lone_write`, `multichip` with `multichip_write`, `mmc3vram` with `mmc3vram_555`,
`mmc3chip` with `mmc3chip_flash` and `mmc3chip_latch`, `vrc5`, `tilebank`, `pic`, `ramcart` with `copier`, `copier_write`,
  `coolgirl`, `coolgirl_line`, `coolgirl_clock`, `coolgirl_write` and `coolgirl_high`,
  `fds` with `fds_drive` and `fds_sound`,
  `exp` with `exp_latch`, `exp_latch_write`, `exp_mmc3`, `exp_mmc3_write`, `exp_regs`, `exp_mmc1`, `exp_vrc`, `exp_lone` and `exp_host` with `guise`;
  see [docs/boards.md](boards.md)); the last twenty-six are specified in `specs/Ntbank.antt`, `specs/Fcg.antt`, `specs/Serial.antt`,
  `specs/Mmc3x.antt`, `specs/Multi.antt`, `specs/Disk.antt`, `specs/Menu.antt`, `specs/Outer.antt`, `specs/Mmc3multi.antt`,
  `specs/Mmc3port.antt`, `specs/Mmc3clone.antt`, `specs/Jy.antt`,
  `specs/Vrcclone.antt`, `specs/Mmc3ext.antt`,
  `specs/Counted.antt`, `specs/Autochr.antt` (with `specs/Microwire.antt`), `specs/Mmc1multi.antt`,
  `specs/Lone.antt`, `specs/Multichip.antt`, `specs/Mmc3vram.antt`, `specs/Mmc3chip.antt`, `specs/Vrc5.antt`, `specs/Tilebank.antt`, `specs/Pic.antt`, `specs/Ramcart.antt` (with `specs/Copier.antt` and `specs/Coolgirl.antt`), `specs/Fds.antt`
  (with `specs/FdsSound.antt`) and `specs/Exp.antt` (with `specs/ExpLatch.antt`, `specs/ExpMmc3.antt`, `specs/ExpRegs.antt`, `specs/ExpMmc1.antt`, `specs/ExpVrc.antt`, `specs/ExpLone.antt`, `specs/ExpHost.antt`, `specs/Guise.antt` and `specs/ExpOneBus.antt`)
- `crates/cart/src/ines.rt`: `parse_mirroring`, `nes2_ram_size`, `nes2_rom_size`, `parse_ines`,
  `parse_nes2`, `parse`
- `crates/cart/src/lib.rt`: `build_board`, `build_paged`, `build_ntbank`, `build_fcg`, `build_mmc3x`, `build_multi`,
  `build_disk`, `build_menu`, `build_outer`, `build_mmc3multi`, `build_mmc3port`, `build_mmc3clone`, `build_jy`, `build_vrcclone`, `build_mmc3ext`, `build_counted`, `build_autochr`, `build_mmc1multi`, `build_lone`, `build_multichip`, `build_mmc3vram`, `build_mmc3chip`, `build_vrc5`, `build_tilebank`, `build_pic`, `build_ramcart`, `build_exp`, `least_prg_ram`, `sat_add_usize`, `initial_prg_ram_len`, `initial_chr_ram_len`, `initial_vram_len`,
  `ppu_read_chr`, `ppu_write_chr`, `Cart::{new, fit_chip, cpu_read, cpu_read_ack, snoop,
  cpu_write, plain_read, ppu_read, ppu_write, ppu_addr, cpu_clock, irq, arrangement}`
- `crates/cart/src/state.rt`: canonical savestate codec for all 49 board variants (tags 0..=48)

### Hardware notes and differences from literal code

- **`ciram_index` is written by nametable page**, not by copying the code's bit-mask formula.
  For `nt = (addr / 1024) % 4` and `within = addr % 1024`, the spec directly encodes which
  1 KiB CIRAM page each of the four nametables maps to; `board-ciram_index-returns-clause-sem`
  in `crates/cart/proofs/Lib.antt` proves that `((offset >> 1) & 0x400) | (offset & 0x3FF)`,
  `offset & 0x7FF`, `offset & 0x3FF`, and `0x400 | (offset & 0x3FF)` compute the exact same
  mapping.
- **Mirroring terminology**: `Mirroring` and `board::Arrangement` in `crates/cart` follow iNES
  **mirroring** names rather than "arrangement" names:
  - `Horizontal` (horizontal mirroring / vertical arrangement, CIRAM A10 = PPU A11, iNES
    `flags6 & 1 == 0`): `$2000` and `$2400` share page 0; `$2800` and `$2C00` share page 1.
  - `Vertical` (vertical mirroring / horizontal arrangement, CIRAM A10 = PPU A10, iNES
    `flags6 & 1 == 1`): `$2000` and `$2800` share page 0; `$2400` and `$2C00` share page 1.
- **`bank_offset` and powers of two**: `board::bank_offset`'s `requires` checks only
  `(0 < len) × (0 < bank_size)` and does not require `bank_size` to be a power of two (though
  all callers pass 1024, 4096, 8192, 16384, or 32768). Rather than strengthening a `pub`
  function's precondition, `specs.bank_offset` uses `bit_and addr (bank_size - 1)` and
  `BankOffsetPow2` in `specs/Theorems.antt` proves that this equals `addr % bank_size` whenever
  `0 < bank_size` and `bit_and bank_size (bank_size - 1) ≡ 0`.
- **Single code rewrite for provability**: In `crates/cart/src/lib.rt` (`ppu_read`, `ppu_write`,
  `arrangement`), `self.rom.header.mirroring == Mirroring::FourScreen` was replaced with an
  equivalent `match self.rom.header.mirroring { Mirroring::FourScreen => true, _ => false }`
  because the derived `PartialEq::eq` impl exposes no `ensures` clause to callers. Behaviour is
  identical on every input.
- **Target width**: `ines.rt` runs under `#![targets("x86_64-linux")]`, so `specs/Ines.antt`
  uses `limit = 2 ^ 64` for `checked_add` and `nes2_rom_size` overflow checks.
- **No axioms, no `#[partial]`, no `BUILD.bazel` changes.**

## How functions are tied to the specification

Each specified function carries named `ensures` clauses relating its return value and/or
mutated references to the corresponding `specs.*` definition:

```rust
pub fn cpu_read(prg: &[u8], prg_ram: &[u8], addr: u16) -> Option<u8>
    ensures sem { result ≡ specs.nrom_cpu_read prg.now prg_ram.now addr }
```

For methods that mutate both board state and RAM (or CIRAM), both post-states are tied:

```rust
pub fn cpu_write(&mut self, prg_ram: &mut [u8], addr: u16, data: u8)
    ensures sem_board { self.new ≡ specs.mmc1_cpu_write_board self.old addr «data» }
    ensures sem_ram { prg_ram.new ≡ specs.mmc1_cpu_write_ram self.old prg_ram.old addr «data» }
```

`data` is a reserved keyword in AnTT, so parameters named `data` are written `«data»` in `.rt`
clauses and named `byte` in `.antt` files.

## Theorems stated in `specs/` and proved in `proofs/`

All theorems are declared as `abbrev pub` types in `crates/cart/specs/Theorems.antt` and
proved in `crates/cart/proofs/Theorems.antt` (re-exported via `pub mod Theorems` in
`crates/cart/proofs/Lib.antt` so the build always checks them):

1. **NROM immutability** (over any finite sequence `ops : List Access` of `CpuRead`,
   `CpuWrite`, `PpuRead`, `PpuWrite`, `PpuAddr`, `CpuClock`):
   - `NromRomStateInvariant`: `(run_accesses c ops).board ≡ Board.Nrom` and
     `(run_accesses c ops).rom ≡ c.rom`.
   - `NromCpuRomInvariant`: for `32768 ≤ addr`,
     `cart_cpu_read (run_accesses c ops) addr ≡ cart_cpu_read c addr`.
   - `NromPpuChrRomInvariant`: for `0 < length c.rom.chr`, `bit_and addr 16383 < 8192`, and
     any `ciram1 ciram2`,
     `cart_ppu_read_val (run_accesses c ops) addr ciram1 ≡ cart_ppu_read_val c addr ciram2`.
2. **`ciram_index` mirroring**:
   - `CiramHorizontalMirroring`: for `off < 1024`, `$2000+off` and `$2400+off` both equal
     `off`; `$2800+off` and `$2C00+off` both equal `1024 + off`.
   - `CiramVerticalMirroring`: for `off < 1024`, `$2000+off` and `$2800+off` both equal `off`;
     `$2400+off` and `$2C00+off` both equal `1024 + off`.
   - `CiramUpperMirroring`: for every `arr : Arrangement` and `off < 3840`,
     `ciram_index arr (12288 + off) ≡ ciram_index arr (8192 + off)` (`$3000-$3EFF` mirrors
     `$2000-$2EFF`).
3. **Header / ROM size consistency**:
   - `ParseSizesMatch`: if `parse_rom image ≡ Ok rom`, then
     `declared_sizes image ≡ Ok (length rom.trainer, length rom.prg, length rom.chr)` and
     `0 < length rom.prg`.
4. **Power-of-two bank masking**:
   - `BankOffsetPow2`: when `0 < bank_size` and `bit_and bank_size (bank_size - 1) ≡ 0`,
     `bank_offset len bank_size bank addr` computes the offset with `addr % bank_size`.

## Recipe for the next crate

### What went through automatically with `auto`

With `pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic` in `proofs/Lib.antt`
and `abbrev pub` on every definition in `specs/`, **42+ of the 54 semantic contracts proved
with zero hand proofs**, including:

- All of `nrom.rt`, `uxrom.rt`, `cnrom.rt`, `axrom.rt`, `mmc1.rt`
- All of `mmc3.rt` except `Mmc3::new`
- `Cart::cpu_read`, `Cart::cpu_write`, `Cart::ppu_addr`, `Cart::ppu_clock`, `Cart::irq`,
  `Cart::arrangement`, and `Cart::ppu_write`
- `board::{bank_offset, last_bank, second_last_bank, read_prg_ram, write_prg_ram, write_chr}`
  and `ines::parse_mirroring`

### Shapes that needed hand proofs

Only **7 functions** needed explicit answers in `crates/cart/proofs/Lib.antt` (plus the 2
pre-existing totality goals):

1. **Array literal vs `replicate`**: `[0u8; 8]` in `Mmc3::new` lowers to `replicate 8 0`, so
   `board-mmc3-impl-Mmc3-new-returns-clause-sem` imports `replicate` from `native.List` and
   closes with `unfolding replicate` + `refl`.
2. **`get_elem?` vs `get_or`**: Indexing `xs[i]` gives `get_elem? xs i ≡ Some v`, while specs
   using `get_or xs i 0` need a 3-line helper using `native.List.get_elem?-eq-get_or`.
3. **`slice::to_vec`**: Use `equal_clones` from `Rattle.core.specs.Lemmas.Traits.Clone` to turn
   `AreClones Equal xs ys` into `ys ≡ xs`.
4. **Shift/multiply truncation inside `usize` or `u16`**: `(64 * 2 ^ nibble) % 2 ^ 64`,
   `(1 * 2 ^ exp) % 2 ^ 64`, `(msb * 256) % 2 ^ 64`, and `((byte8 & 15) * 256) % 65536` drop
   their `%` via `native.Nat.mod-eq_of_lt` + `native.Bits.{two-pow-le-two-pow, two-pow-lt-two-pow}`.
5. **Independent bit-math spec (`ciram_index`)**: Proved via `bit_and-two-pow-sub-one`,
   `bit_and-two-pow`, `bit_and-eq-zero`, `bit_and-zero`, `bit_and_comm`, `bit_or-eq-add`, and
   `test_bit_def`.
6. **Derived `PartialEq` on enums**: `x == Variant` produces an opaque call with no `ensures`.
   Replacing it with `match x { Variant => true, _ => false }` lets `auto` prove the callers
   directly.
7. **Theorems using `specs.*` definitions**: Keep theorem statements in `specs/Theorems.antt`
   and their proofs in `proofs/Theorems.antt`, imported by `pub mod Theorems` in
   `proofs/Lib.antt` (otherwise AnTT skips the file).

### AnTT gotchas that cost round trips

- `data` is reserved in AnTT: rename binders to `byte` in `.antt` and write `«data»` in `.rt`
  `ensures` clauses.
- `get_or` takes `(list, index, default)`, **not** `(default, list, index)`.
- `let x = elim ...` requires a type annotation (`let x : T = elim ...`).
- `let` uses `=`, never `:=` (a single `:=` aborts parsing the whole file and hides all other
  errors).
- `replicate` lives in `native.List`, not `RattleGenerated.Prelude`.
- `×` is built in; do not import `◌×◌`.
- Implicit binders in a signature come **after** the colon: `f : {A : Type 0} → ...`, not
  `f {A : Type 0} : ...`.
- Under `rw p (...)`, AnTT checks the argument before rewriting the goal, so `_` arguments
  often fail to infer; pass explicit `let` bindings or use `grind`.
- `rw` does not always unfold `ciram_index` or `let`-bound `cond` terms; `grind` with the
  branch hypotheses does.
- For `x ≡ y` across `lhs` and `rhs`, build an explicit `mid` step and chain `lhs ∙ mid ∙ sym rhs`
  rather than calling `rw` on `sym rhs`.
- `mod-eq_of_lt (omega p)` leaves `{m}` undetermined; hoist the bound into a typed `let`.
- `tuple1 ≡ tuple2` requires prefix notation `◌≡◌ {A = T1 × T2 × T3} tuple1 tuple2`.
- `check_bound` on `[u8; 2048]` gives `i < 2048`; combine with `known.ranges.ciram-length`
  via `omega` when a lemma expects `i < length ciram.now`.

## Cost and verification

- Hosted proof iterations: **11 runs** of `tools/prove.sh` (~3m20s–3m58s each for proof-only
  runs, **6m01s** for the final `--test` run).
- Final verification:
  - Command: `RATNES_PROVE_LINES=2000 tools/prove.sh --test sem-cart`
  - Result: `proved and tested: every goal and every test of try/sem-cart at ab61f6ba60f8f5bdd5ad08224fcccaee05e3f2e6`
  - Exit code: `0`

## Many cycles at once (`cart::many`)

[crates/cart/src/many.rt](../crates/cart/src/many.rt) takes a cartridge through a whole stretch of
CPU cycles. `Cart::cpu_clock` stays the reference, and nothing in the emulator calls `many` yet.

- `many::clock(cart, n)` ensures `cart.new ≡ specs.cart_clocks n cart.old`, which is `cart_cpu_clock`
  repeated `n` times, for every board and every `n`. The boards that `many::known` names have a
  closed form, those without a clock need none, and any other takes its clocks one by one.
- `many::quiet(cart)` gives a number of cycles in which `cart_irq` is proved to stay as it is
  (`cart_quiet_holds`).
- [`ManyReads`](../crates/cart/specs/ManyReads.antt) proves that clocks change nothing that the CPU
  reads from $6000 up and nothing that the picture chip reads.
- `many::apart`, `many::sound` and `many::beside` are the clock in three parts, which may be done at
  different times: the board's own counters, its sound chip, and what goes with the picture chip's
  accesses. [`ManyParts`](../crates/cart/specs/ManyParts.antt) proves that together they are
  `cart_clocks`, and [`ManyAccess`](../crates/cart/specs/ManyAccess.antt) and
  [`ManyApart`](../crates/cart/specs/ManyApart.antt) which accesses may come between them.

The sound chips have closed forms too: the VRC6, the Sunsoft 5B, the Namco 163 and the MMC5 in
[crates/cart/src/many_sound.rt](../crates/cart/src/many_sound.rt), and the VRC7 in
[crates/cart/src/many_opll.rt](../crates/cart/src/many_opll.rt). That one takes its samples channel by
channel, as only the slow counters are common to all six
([`ManyVrc7`](../crates/cart/specs/ManyVrc7.antt)).

## Savestate codec (`crates/cart/src/state.rt`, GitHub issue #11)

All **13 / 13** codec functions in `crates/cart/src/state.rt` are specified against
`crates/cart/specs/StateCodec.antt` and proved in `crates/cart/proofs/StateCodec.antt` and
`crates/cart/proofs/Lib.antt` (with zero axioms, zero `#[partial]`, and no `BUILD.bazel`
changes).

### Reusing `Codec.antt`

`crates/cart/BUILD.bazel` depends only on `@rattle//library/std`, not on `crates/apu`, so
`crates/cart/specs/Codec.antt` and `crates/cart/proofs/Codec.antt` are copied verbatim from
`crates/apu` (changing only the import path `Rattle.apu.specs.Codec` → `Rattle.cart.specs.Codec`
in `proofs/Codec.antt`). No existing lemma needed generalising, and `crates/apu` was not modified.
Cart-specific fixed-length byte slice and length-prefixed RAM helpers live in
`crates/cart/specs/StateCodec.antt` and `crates/cart/proofs/StateCodec.antt`.

### Files added/updated

- `crates/cart/specs/Codec.antt`, `crates/cart/proofs/Codec.antt`: copied primitive byte codec.
- `crates/cart/specs/StateCodec.antt`: `decode_fixed_bytes`, `encode_ram` / `decode_ram`,
  `board_tag`, `same_board`, `encode_revision` / `decode_revision`, validity predicates
  (`Mmc1Valid`, `Mmc3Valid`, `AxromValid`, `BoardValid`, `CartMutableValid`), per-board encoders
  and decoders for all 6 boards (`Nrom`, `Mmc1`, `Uxrom`, `Cnrom`, `Mmc3`, `Axrom`),
  `encode_cart` / `encode_key` (`= encode_cart`), and `decode_cart_body`.
- `crates/cart/proofs/StateCodec.antt`: `decode-fixed-bytes-append`, `decode-encode-ram`,
  `decode-encode-revision`, per-board `decode-encode-*`, `decode-encode-board-raw`,
  `decode-encode-board`, `decode-encode-cart`, `decode-encode-cart-same-rom`,
  `encode-board-prefix-inj`, `encode-ram-prefix-inj`, `key-injective-mutable`, and
  `key-injective-same-rom`.
- `crates/cart/proofs/Invariants.antt`: strengthened `state-load_mmc3`'s `while i < 8` loop
  invariant with `length now.regs ≡ 8` and `take now.i now.regs ≡ take now.i (drop now.pos.old now.data.now)`.
- `crates/cart/proofs/Lib.antt`: exports `pub mod Codec` and `pub mod StateCodec`, adds
  `append_assoc` to `default_tactic`, and proves `state-get_u8`, `state-get_u32`,
  `state-get_ram`, and `state-load_mmc3` (loop invariant + all 14 return goals).
- `crates/cart/src/board/{mmc1,mmc3,axrom}.rt`: added the 8 `ghost` invariants enforced by
  `state.rt` (see below).
- `crates/cart/src/state.rt`: `ensures codec` attached to all **13 / 13** functions (`put_bool`,
  `put_u32`, `get_u8`, `get_bool`, `get_u32`, `get_ram`, `save_board`, `load_mmc1`, `load_mmc3`,
  `load_board`, `save`, `key`, `load`).

### Board `ghost` invariants added

Auditing `crates/cart/src/state.rt`'s checks against the board structs in
`crates/cart/src/board/*.rt` found **8** bounds enforced by `load` that were missing as `ghost`
fields (only `Mmc1::count ≤ 4` existed before). All 8 are inductive on every board method and
have now been added and proved as `ghost` invariants:

- `crates/cart/src/board/mmc1.rt` (`Mmc1`, checked by `load_mmc1`):
  - `shift_ok: { shift ≤ 31 }` (`0x1F`)
  - `control_ok: { control ≤ 31 }` (`0x1F`)
  - `chr_bank0_ok: { chr_bank0 ≤ 31 }` (`0x1F`)
  - `chr_bank1_ok: { chr_bank1 ≤ 31 }` (`0x1F`)
  - `prg_bank_ok: { prg_bank ≤ 31 }` (`0x1F`)
  - `write_cooldown_ok: { write_cooldown ≤ 2 }`
- `crates/cart/src/board/mmc3.rt` (`Mmc3`, checked by `load_mmc3`):
  - `a12_low_cycles_ok: { a12_low_cycles ≤ 8 }`
- `crates/cart/src/board/axrom.rt` (`Axrom`, checked by `load_board`):
  - `prg_bank_ok: { prg_bank ≤ 7 }`

Additionally:
- `save` writes `cart.prg_ram.len() as u32`, `cart.chr_ram.len() as u32`, and
  `cart.vram.len() as u32` (truncating modulo `2 ^ 32` on 64-bit targets without a check).
  `encode_ram` models the truncation explicitly (`length ram % (2 ^ 32)`) so `save`'s
  `ensures codec` holds unconditionally, while `CartMutableValid` requires each RAM vector's
  length to be `< 2 ^ 32` for the round trip.
- Because `Rattle.cart.types` exposes bare AnTT records without `ghost` fields (the same as
  `Rattle.apu.types`), `BoardValid` remains an explicit hypothesis inside `CartMutableValid`
  for the pure AnTT theorems in `crates/cart/proofs/StateCodec.antt` (matching `ApuValid` in
  `crates/apu/specs/StateCodec.antt`). At the Rattle level, every `Mmc1`, `Mmc3`, and `Axrom`
  value carries these 8 bounds unconditionally.

### How the ROM is handled in the theorems

The immutable `rom` (`header`, `trainer`, `prg`, `chr`) is omitted from both `save` and `key`,
and passed separately to `load(rom, data)`.

- `load` has no `requires` and returns `Result<(Cart, usize), CartStateError>`:
  - On `Ok (cart, pos)`: `pos ≤ length data.now` and
    `decode_cart_body cart.rom cart.board (length cart.prg_ram) (length cart.chr_ram) (length cart.vram) data.now ≡ Ok (cart, drop pos data.now)`.
  - This clause takes the board and the lengths from the result, and it says nothing about `Err`.
- `load_like`, which `load` and the console's `restore` go through, has a second clause, `asked`: on `Ok (cart, pos)` the
  bytes decode with the ROM, the kind of board and the lengths that were asked for. Its `Err` arm is `⊤` too, so no theorem
  rules out that a good state is refused. Tests cover that (`tests/test_board_m34.py`).
- `decode-encode-cart`: for any `t_rom`, any `t_board` with `same_board t_board c.board ≡ true`,
  any trailing bytes `rest`, and `CartMutableValid c`:
  `decode_cart_body t_rom t_board (length c.prg_ram) (length c.chr_ram) (length c.vram) (encode_cart c ++ rest) ≡ Ok (record c { rom = t_rom }, rest)`.
- `decode-encode-cart-same-rom`: when `t_rom = c.rom` and `rest = []`, returns `Ok (c, [])`.
- `key-injective-mutable`: for any `a b : Cart` satisfying `CartMutableValid` with
  `encode_key a ≡ encode_key b`, all mutable fields agree:
  `(a.board ≡ b.board) × (a.prg_ram ≡ b.prg_ram) × (a.chr_ram ≡ b.chr_ram) × (a.vram ≡ b.vram)`.
  The **only** fields omitted by `key` are the immutable `rom` (`header`, `trainer`, `prg`, `chr`).
- `key-injective-same-rom`: if additionally `a.rom ≡ b.rom`, then `a ≡ b`.

### Verification

- `RATNES_PROVE_LINES=3000 tools/prove.sh codec-cart`:
  `proved: every goal of proof/codec-cart at f90ad891d06c42980cdf8559511ce5460b72a976`

## `Cart::new` specification, contracts, and exported facts (`crates/cart/specs/Facts.antt`)

To discharge the console crate's `CartNewNromSpec` hypothesis in `crates/nes/specs/Theorems.antt`
and make iNES 1.0 / NES 2.0 PRG and PRG RAM sizes visible across crate boundaries, `Cart::new`
now has a full functional specification in `crates/cart/specs/Cart.antt`, `sem` and `keeps_rom`
contracts in `crates/cart/src/lib.rt`, and exported theorem proofs in `crates/cart/specs/Facts.antt`
(re-exported through `crates/cart/specs/Lib.antt`).

For provability, `Cart::new`'s `for i in 0..rom.trainer.len()` loop was rewritten as the
equivalent `while i < rom.trainer.len()` loop (with loop invariant `impl-Cart-new` in
`crates/cart/proofs/Invariants.antt`), and `rom.header.mirroring == Mirroring::FourScreen` was
replaced with the equivalent `match` expression used by `ppu_read`, `ppu_write`, and
`arrangement`. Runtime behaviour is unchanged.

### Contracts on `Cart::new` (`crates/cart/src/lib.rt`)

```rust
    pub fn new(rom: Rom) -> Result<Cart, CartError>
        ensures sem { result ≡ specs.cart_new rom }
        ensures keeps_rom {
            elim result [
                Ok c ↦ c.rom ≡ rom
                | Err _ ↦ ⊤
            ]
        }
```

### Specification (`crates/cart/specs/Cart.antt`)

```antt
abbrev pub cart_new_board : Header → Result Board CartError
cart_new_board h =
    cond (eqb h.mapper 0)
        (Ok Board.Nrom)
        (cond (eqb h.mapper 1)
            (Ok (Board.Mmc1 mmc1_new))
            (cond (eqb h.mapper 2)
                (Ok (Board.Uxrom (uxrom_new h.submapper)))
                (cond (eqb h.mapper 3)
                    (Ok (Board.Cnrom (cnrom_new h.submapper)))
                    (cond (eqb h.mapper 4)
                        (let rev : Mmc3Revision = cond h.nes2
                            (cond (eqb h.submapper 1)
                                Mmc3Revision.Mmc6
                                (cond (eqb h.submapper 4)
                                    Mmc3Revision.Alt
                                    Mmc3Revision.SharpB))
                            Mmc3Revision.SharpB in
                         Ok (Board.Mmc3 (mmc3_with_revision rev)))
                        (cond (eqb h.mapper 7)
                            (Ok (Board.Axrom (axrom_new h.submapper)))
                            (Err (CartError.UnsupportedMapper h.mapper)))))))

abbrev pub cart_new_prg_ram_len : Rom → ℕ
cart_new_prg_ram_len rom =
    let total = min (rom.header.prg_ram + rom.header.prg_nvram) (2 ^ 64 - 1) in
    cond (not (eqb (length rom.trainer) 0) && ltb total 4608)
        8192
        total

abbrev pub cart_new_chr_ram_len : Rom → ℕ
cart_new_chr_ram_len rom =
    min (rom.header.chr_ram + rom.header.chr_nvram) (2 ^ 64 - 1)

abbrev pub cart_new_vram_len : Rom → ℕ
cart_new_vram_len rom =
    elim rom.header.mirroring [
        Mirroring.FourScreen ↦ 4096
        | _ ↦ 0
    ]

abbrev pub load_trainer_prefix : (dst src : List ℕ) → (base k : ℕ) → List ℕ
load_trainer_prefix dst src base k =
    let n = min k (length dst - base) in
    take base dst ++ take n src ++ drop (base + n) dst

abbrev pub cart_new_prg_ram : Rom → List ℕ
cart_new_prg_ram rom =
    load_trainer_prefix (replicate (cart_new_prg_ram_len rom) 0) rom.trainer 4096 (length rom.trainer)

abbrev pub cart_new : Rom → Result Cart CartError
cart_new rom =
    elim (cart_new_board rom.header) [
        Err e ↦ Err e
        | Ok board ↦ Ok (record {
            rom = rom;
            board = board;
            prg_ram = cart_new_prg_ram rom;
            chr_ram = replicate (cart_new_chr_ram_len rom) 0;
            vram = replicate (cart_new_vram_len rom) 0;
        })
    ]
```

### Exported theorems (`crates/cart/specs/Theorems.antt`, proved in `crates/cart/specs/Facts.antt`)

- `CartNewNrom` (`cart_new_nrom`): parsed mapper 0 always succeeds with `Board.Nrom`, preserves `rom`,
  and yields the three RAM lengths (used to prove `CartNewNromSpec` from outside `crates/cart`).
- `CartNewNromOk` (`cart_new_nrom_ok`): same postconditions framed on `cart_new rom ≡ Ok c`.
- `CartNewNromNoTrainer` (`cart_new_nrom_no_trainer`): when `rom.trainer ≡ []`, all three RAM
  lengths depend only on `rom.header`.
- `CartNewUnsupportedMapper` (`cart_new_unsupported_mapper`): any mapper that
  has no board of its own and that `latch_kind` does not know yields `Err (CartError.UnsupportedMapper rom.header.mapper)`.
- `ParseInesSizes` (`parse_ines_sizes`) / `ParseRomInesSizes` (`parse_rom_ines_sizes`): exact
  PRG and PRG RAM lengths for iNES 1.0 headers, including `8192 ≤ prg_ram + prg_nvram` and
  `0 < byte4 → 0 < prg_len`.
- `ParseNes2Sizes` (`parse_nes2_sizes`) / `ParseRomNes2Sizes` (`parse_rom_nes2_sizes`): exact
  `nes2_rom_size` and `nes2_ram_size` equations for NES 2.0 headers and `0 < byte4 → 0 < prg_len`.
- `CartNewInesPrgRamGe8192` (`cart_new_ines_prg_ram_ge_8192`): every cartridge constructed from
  an iNES 1.0 image parsed by `parse_rom` has at least 8192 bytes of PRG RAM (so no iNES 1.0
  image can satisfy an empty-PRG-RAM assumption).

Verbatim statements:

```antt
abbrev pub CartNewNrom : Type 0
CartNewNrom =
    (rom : Rom)
    → rom.header.mapper ≡ 0
    → (c : Cart)
      × (cart_new rom ≡ Ok c)
      × (c.board ≡ Board.Nrom)
      × (c.rom ≡ rom)
      × (length c.prg_ram ≡ cart_new_prg_ram_len rom)
      × (length c.chr_ram ≡ cart_new_chr_ram_len rom)
      × (length c.vram ≡ cart_new_vram_len rom)

abbrev pub CartNewNromOk : Type 0
CartNewNromOk =
    (rom : Rom) (c : Cart)
    → rom.header.mapper ≡ 0
    → cart_new rom ≡ Ok c
    → (c.board ≡ Board.Nrom)
      × (c.rom ≡ rom)
      × (length c.prg_ram ≡ cart_new_prg_ram_len rom)
      × (length c.chr_ram ≡ cart_new_chr_ram_len rom)
      × (length c.vram ≡ cart_new_vram_len rom)

abbrev pub CartNewNromNoTrainer : Type 0
CartNewNromNoTrainer =
    (rom : Rom)
    → rom.header.mapper ≡ 0
    → rom.trainer ≡ []
    → (c : Cart)
      × (cart_new rom ≡ Ok c)
      × (c.board ≡ Board.Nrom)
      × (c.rom ≡ rom)
      × (length c.prg_ram ≡ min (rom.header.prg_ram + rom.header.prg_nvram) (2 ^ 64 - 1))
      × (length c.chr_ram ≡ min (rom.header.chr_ram + rom.header.chr_nvram) (2 ^ 64 - 1))
      × (length c.vram ≡ elim rom.header.mirroring [ Mirroring.FourScreen ↦ 4096 | _ ↦ 0 ])

abbrev pub CartNewUnsupportedMapper : Type 0
CartNewUnsupportedMapper =
    (rom : Rom)
    → (rom.header.mapper ≡ 0 → ⊥)
    → (rom.header.mapper ≡ 1 → ⊥)
    → (rom.header.mapper ≡ 2 → ⊥)
    → (rom.header.mapper ≡ 3 → ⊥)
    → (rom.header.mapper ≡ 4 → ⊥)
    → (rom.header.mapper ≡ 7 → ⊥)
    → cart_new rom ≡ Err (CartError.UnsupportedMapper rom.header.mapper)

abbrev pub ParseInesSizes : Type 0
ParseInesSizes =
    (image : List ℕ) (mirroring : Mirroring) (battery has_trainer : Bool)
    → let triple = parse_ines_header image mirroring battery has_trainer in
      let h = triple.0 in
      let prg_len = triple.1 in
      let byte4 = get_or image 4 0 in
      let byte8 = get_or image 8 0 in
      let clean = eqb (bit_and (get_or image 7 0) 12) 0
          && eqb (get_or image 12 0) 0
          && eqb (get_or image 13 0) 0
          && eqb (get_or image 14 0) 0
          && eqb (get_or image 15 0) 0 in
      let prg_ram_total = cond clean (cond (eqb byte8 0) 8192 (byte8 * 8192)) 8192 in
      (prg_len ≡ byte4 * 16384)
      × (h.prg_ram ≡ cond battery 0 prg_ram_total)
      × (h.prg_nvram ≡ cond battery prg_ram_total 0)
      × (h.prg_ram + h.prg_nvram ≡ prg_ram_total)
      × (8192 ≤ h.prg_ram + h.prg_nvram)
      × (0 < byte4 → 0 < prg_len)

abbrev pub ParseNes2Sizes : Type 0
ParseNes2Sizes =
    (image : List ℕ) (mirroring : Mirroring) (battery has_trainer : Bool)
    (h : Header) (prg_len chr_len : ℕ)
    → parse_nes2_header image mirroring battery has_trainer ≡ Ok (h, prg_len, chr_len)
    → let byte4 = get_or image 4 0 in
      let byte9 = get_or image 9 0 in
      let byte10 = get_or image 10 0 in
      (nes2_rom_size byte4 (bit_and byte9 15) 16384 ≡ Ok prg_len)
      × (nes2_ram_size (bit_and byte10 15) ≡ h.prg_ram)
      × (nes2_ram_size (byte10 / 16) ≡ h.prg_nvram)
      × (0 < byte4 → 0 < prg_len)

abbrev pub ParseRomInesSizes : Type 0
ParseRomInesSizes =
    (image : List ℕ) (rom : Rom)
    → eqb (bit_and (get_or image 7 0) 12) 8 ≡ false
    → parse_rom image ≡ Ok rom
    → let byte4 = get_or image 4 0 in
      let byte8 = get_or image 8 0 in
      let battery = not (eqb (bit_and (get_or image 6 0) 2) 0) in
      let clean = eqb (bit_and (get_or image 7 0) 12) 0
          && eqb (get_or image 12 0) 0
          && eqb (get_or image 13 0) 0
          && eqb (get_or image 14 0) 0
          && eqb (get_or image 15 0) 0 in
      let prg_ram_total = cond clean (cond (eqb byte8 0) 8192 (byte8 * 8192)) 8192 in
      (length rom.prg ≡ byte4 * 16384)
      × (rom.header.prg_ram ≡ cond battery 0 prg_ram_total)
      × (rom.header.prg_nvram ≡ cond battery prg_ram_total 0)
      × (rom.header.prg_ram + rom.header.prg_nvram ≡ prg_ram_total)
      × (8192 ≤ rom.header.prg_ram + rom.header.prg_nvram)
      × (0 < length rom.prg)
      × (0 < byte4 → 0 < length rom.prg)

abbrev pub ParseRomNes2Sizes : Type 0
ParseRomNes2Sizes =
    (image : List ℕ) (rom : Rom)
    → eqb (bit_and (get_or image 7 0) 12) 8 ≡ true
    → parse_rom image ≡ Ok rom
    → let byte4 = get_or image 4 0 in
      let byte9 = get_or image 9 0 in
      let byte10 = get_or image 10 0 in
      (nes2_rom_size byte4 (bit_and byte9 15) 16384 ≡ Ok (length rom.prg))
      × (nes2_ram_size (bit_and byte10 15) ≡ rom.header.prg_ram)
      × (nes2_ram_size (byte10 / 16) ≡ rom.header.prg_nvram)
      × (0 < length rom.prg)
      × (0 < byte4 → 0 < length rom.prg)

abbrev pub CartNewInesPrgRamGe8192 : Type 0
CartNewInesPrgRamGe8192 =
    (image : List ℕ) (rom : Rom) (c : Cart)
    → eqb (bit_and (get_or image 7 0) 12) 8 ≡ false
    → parse_rom image ≡ Ok rom
    → cart_new rom ≡ Ok c
    → 8192 ≤ length c.prg_ram
```

### Cross-crate import check

Temporarily appending `scratch_cart_new_nrom_exists` and `scratch_cart_new_nrom_ok` to
`crates/nes/proofs/Theorems.antt` (importing `cart_new` from `Rattle.cart.specs.Cart` and
`cart_new_nrom`, `cart_new_nrom_ok` from `Rattle.cart.specs.Facts`) derived
`CartNewNromSpec c rom.prg` for any mapper-0 `rom` with `0 < length rom.prg`:

- `RATNES_PROVE_LINES=2000 tools/prove.sh sem-cart2`:
  `proved: every goal of proof/sem-cart2 at 11923347727b442ef0450f859bea95adf5be2231`

The scratch block was then removed so `crates/nes/proofs/Theorems.antt` is byte-identical to
`main`.

## Review findings (`issue #23`, lane `cart23`)

### Implemented in `crates/cart`

- **Item 9 — MMC1 consecutive-cycle write filter** (`board/mmc1.rt`, `specs/Boards.antt`):
  `Mmc1::cpu_write_with_chr` now arms `write_cooldown = 2` on every write entering the
  cartridge (`$4020-$FFFF`, including PRG RAM even when disabled), not only `$8000-$FFFF`.
  Bit 7 reset still takes effect on consecutive writes.
  (`UNPINNED`: writes to `$0000-$401F` do not reach `Cart::cpu_write` because
  `crates/nes/src/lib.rt` only forwards `addr >= 0x4020`.)
- **Item 2 (submapper 2) — MMC3 hard-wired mirroring** (`lib.rt`, `specs/Cart.antt`):
  NES 2.0 mapper 4 submapper 2 (`TEROM`/`TFROM`) ignores `$A000` mirroring changes and keeps
  the header's mirroring. Submappers 0 (`SharpB`), 1 (`Mmc6`), and 4 (`Alt`) were already
  wired at `c2001f5` and passing `mmc3_irq_tests/5.MMC3_rev_A.nes`,
  `mmc3_test_2/rom_singles/6-MMC3_alt.nes`, and `mmc3_test/6-MMC6.nes`.
- **Item 1 — MMC1 `SOROM`/`SUROM`/`SXROM`/`SZROM`** (`board/mmc1.rt`, `lib.rt`,
  `specs/Boards.antt`, `specs/Cart.antt`):
  `cpu_read_with_chr` and `cpu_write_with_chr` wire bit 4 of the CHR register to PRG-ROM A18 when
  PRG ROM > 256 KiB (`SUROM`/`SXROM`), bit 3 to PRG-RAM A13 for 16 KiB PRG RAM with
  CHR <= 8 KiB (`SOROM`), bit 4 to PRG-RAM A13 for 16 KiB PRG RAM with CHR > 8 KiB
  (`SZROM`), and bits 2–3 to PRG-RAM A13/A14 for 32 KiB PRG RAM (`SXROM`).
  Existing `Mmc1::cpu_read` and `Mmc1::cpu_write` signatures are preserved (defaulting
  `large_chr = false`).
  In 4 KiB CHR mode that is `active_chr_bank`: the register of the pattern-table half that the PPU's A12 selects at
  that moment. With other bits in the two registers, "the PRG-ROM and/or RAM will be bankswitched/enabled as the PPU
  renders" ([MMC1](https://www.nesdev.org/wiki/MMC1#SOROM,_SUROM_and_SXROM)). `mmc1_rom_settled` and `mmc1_ram_settled` say
  when it makes no difference where the PPU is. Only then does the fast core run a block on a map of the program's memory
  (`crates/quick/src/pages.rt`), or the program apart from the picture (`crates/cart/src/apart.rt`).
- **Padded NROM-368.** After resolving the header format, `wired_header`
  selects mapper 474 submapper 1 for a mapper-0 image with 49,152 PRG
  bytes, no battery or trainer and no explicit NES 2.0 PRG RAM. This is
  the wiring shown by `ratnes info`. The first 2,048 bytes are padding.
  Reads in `$4800–$FFFF` address PRG at `address - $4000`. The original
  lengths survive, including the implicit iNES RAM size. ROM occupies
  that address range and writes cannot change it. See
  [NROM-368](https://www.nesdev.org/wiki/NROM-368) and the
  [cartridge tests](../tests/test_board_nrom368.py).
- **Item 10a — NES 2.0 image-size fallback** (`ines.rt`, `specs/Ines.antt`,
  `specs/Theorems.antt`, `specs/Facts.antt`):
  `parse_rom` and `declared_sizes` check `nes2_fits` and fall back to `parse_ines_header`
  when a header with `byte 7 & 0x0C == 0x08` declares a trainer+PRG+CHR size exceeding
  `image.len()`, or one that no number holds. What follows the ROM is then nobody's. `ParseRomInesSizes`, `ParseRomNes2Sizes`, and `CartNewInesPrgRamGe8192`
  now discriminate on `rom.header.nes2` instead of `byte 7 & 0x0C == 0x08`.

### Skipped / blocked outside `crates/cart`

- **Item 3 (iNES 1.0 default 8 KiB PRG RAM):** Skipped per lane rules; changes what NROM
  sees at `$6000-$7FFF` and requires the lower-bound owner (`CartNewInesPrgRamGe8192` and
  `crates/nes` / `crates/lift` assumptions). Would need per-mapper iNES 1.0 PRG RAM defaults
  in `parse_ines` (or board-side gating), updating `tests/test_cart.py`
  (`test_ines_default_prg_ram_present_and_zero_init`,
  `test_info_ines_defaults_and_field_order`,
  `test_ines_diskdude_heuristic_ignores_bytes_7_to_15`,
  `test_ines_archaic_flag7_bit2_ignores_bytes_7_to_15`), and updating
  `ParseInesSizes` / `ParseRomInesSizes` / `CartNewInesPrgRamGe8192`.
- **Item 2 (submappers 3 `MC-ACC` and 5 `T9552`):** Done. `MC-ACC` is an `Mmc3Revision`; `T9552` is a
  kind of `mmc3clone`, which `build_mmc3` chooses.
- **Item 4 (NES 2.0 RAM shift 15):** Done. The wiki reserves no count, so 15 is 2 MiB
  (`test_every_ram_shift_count_is_a_size` in `tests/test_cart.py`). Two tests had asserted a refusal.
- **Item 5 (NES 2.0 region value 2, multiple-region):** Requires extending `Region` (or
  adding a `Header` field), which affects `crates/exact/src/compare.rt`, `crates/nes`,
  `crates/ppu`, `crates/movie`, `crates/lift`, and `src/`.
- **Item 6 (MMC3 `$C001` reload glitch and `OR $80/$F0/$FF`):** done since, as
  `specs.mmc3_restart_irq` and `Mmc3::irq_reload_held`; `tests/test_mmc3_reload.py` holds a
  recorded picture of a Sharp MMC3B against it. The sub-cycle phase of M2's falling edge
  remains `UNPINNED` because `cart.cpu_clock()` runs once per CPU cycle in `crates/nes/src/lib.rt`.
  The filter on A12 takes three falls of M2 since December 2026, as the chip does
  ([pinning.md](pinning.md#the-mmc3s-filter-on-a12-a12_low_threshold)).
- **Item 7 (PPU open bus when no CHR):** Done since: `read_chr` gives the low byte of the address, which the
  PPU's shared pins still hold
  ([`Open_bus_behavior`](https://www.nesdev.org/wiki/Open_bus_behavior#PPU_open_bus)). It was 0 before.
- **Item 8 (`flags6` bit 3 mapper-specific):** Conflicts with existing tests
  `test_four_screen_vram_zero_init_mirror_and_override`, `test_nrom_32k_and_four_screen`,
  and `test_info_nes2_all_fields` in `tests/test_cart.py`.
- **Items 10b, 10c, 10d:** `10b` (`prg_len == 0`) conflicts with `test_refusals` (`no_prg`)
  and `0 < length rom.prg` theorems; `10c` (iNES 0.7) conflicts with
  `test_ines_archaic_flag7_bit2_ignores_bytes_7_to_15`; `10d` (battery vs NVRAM validation)
  has valid NES 2.0 exceptions (mapper-internal battery-backed RAM / self-flashable PRG ROM).
