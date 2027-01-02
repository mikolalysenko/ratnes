# Savestate and Search Key Format

This document specifies the canonical binary formats emitted by `Nes::save` and
`Nes::key`, and parsed by `Nes::load` and `Nes::restore`. All multi-byte
integers are little-endian. Booleans are encoded as a single byte (`0` = `false`,
`1` = `true`); any other byte is rejected on load. `Option<T>` values are encoded
as a tag byte (`0` = `None`, `1` = `Some` followed by `T`).

Format version: **`28`** (`nes::FORMAT_VERSION`).

Changelog:
- Version `28`: `dma.last_access` in `CONS` has a fourth case, in `save` and `key`: a write to `$2004` that stored in dot 0 of the pre-render line, where the next cycle's byte can still get in. Three bytes follow: OAMADDR, the secondary address, which names the row that takes the copy, and the byte that the write replaced.
- Version `27`: `PPU\0` has `late_wait` and `nmi_on` (`bool`) after `out_wait`: dots until greyscale and the NMI's enable bit follow a write on a 2C07 or UA6538, and that bit as it has got to its output. Both are 0 on a 2C02. `mask_delay` can be up to 4.
- Version `26`: `APU\0` has what the CPU wrote to a channel and the channel hasn't seen yet, in `save` and `key`: `start_pending` in `Envelope`, `reload_pending` in `Sweep`, `enabled_pending` in `LengthCounter` and `linear_reload_pending` in `Triangle`. `LengthCounter` lost `prev_counter`. New at the end of `Pulse` are `sum_before` (`Option<u16>`) and `gate` (`bool`), and at the end of `Noise` `gate`. The noise's `timer_counter` counts APU cycles now.
- Version `25`: added `copy_lets` (`u16`) to `PPU\0` behind `v_copy_delay`, in `save` and `key`: what a second write to `$2006` in a row finds of the copy that has just ended. `latch_follows` goes up to 4, for what the PPU's latch follows, and bit 15 of the sprites' `fetch_row` says that the sprite isn't on the line.
- Version `24`: two fields of `PPU\0` hold more, in `save` and `key`. `v_copy_delay` goes up to 5, since the two dots after a copy from `$2006` count too, and the bits 2 to 5 of `addr_held` are the wait for the pulse of a write to `$2004` that ends while the PPU renders.
- Version `23`: `dma.prev_read` in `CONS` became `dma.last_access` with a third case, in `save` and `key`: the byte in OAM that a write to `$2004` replaced in the cycle before, which the PPU's late store may still change.
- Version `22`: added `last_byte` (`bool`) to `APU\0` at the end of the DMC, in `save` and `key`: whether the byte that a stopped channel may still get is the sample's last. After it `unseen` (`bool`): whether the byte in the buffer came too late for the output unit's next clock.
- Version `21`: added `slow_rise` (`bool`) to `PPU\0` behind `restart_dot`, in `save` and `key`: whether the CPU raises a bit so slowly that the PPU's registers miss it.
- Version `20`: `PPU\0` has one way for an access to `$2006` or `$2007`, in `save` and `key`. Gone are `ppudata_read_cooldown` and the pixels' `held_wait`, `held` and `held_last`. New are `latch_follows` in `ppudata_read_cooldown`'s place and `own` at the pixels' end.
- Version `19`: added `restart_dot` (`u8`) to `PPU\0` behind `skips_dot`, in `save` and `key`: the dot at which the PPU restarts on a reset.
- Version `18`: `PPU\0` follows a pixel through the chip's own latches, in `save` and `key`. Gone are `out_pipe` and `sprite0_hit_pending`. New are `ctrl_out`, `mask_out` and `out_wait` in `out_pipe`'s place and a section `PixelState` at the end, and `latch_at` in the background keeps the whole attribute byte, and the sprites end with `row_turns` (`bool`).
- Version `17`: the sprites in `PPU\0` have `eval_copies` (`bool`) behind `eval_from`, and `addr_held` became a `u8`, in `save` and `key`: what a write to `$2003` leaves of evaluation's own step.
- Version `16`: added `memories_readable` and `skips_dot` (both `bool`) to `PPU\0` behind `reset_wired`, in `save` and `key`: which PPU of the region it is.
- Version `15`: every MMC3 has `irq_reload_held` behind `irq_reload`, in `save` and `key`: whether the last clock of its counter answered a write to `$C001`. `revision` has two more values, for the MMC3s made by NEC.
- Version `14`: `PPU\0` follows the PPU's model of register effects by the position of the clocks, in `save` and `key`. Gone are `oam_corrupt_pending` and `odd_skip_latched`, and in the sprites `eval_oam1_overflow`, `eval_oam2_full`, `eval_done_mode`, `fetch_pat_lo`, `fetch_pat_hi` and `fetch_addr_lo`. New are `early`, `was_on`, `next_access` and `addr_high` in the background and `eval_end`, `addr_held`, `addr_copies`, `fetch_tile`, `fetch_attr` and `fetch_row` in the sprites. `ppudata_read_cooldown` goes up to 18. `addr_latch` holds the low half of the address of the last access or fetch, and no longer follows `$2006`.
- Version `13`: added `eval_from` (`u8`) to the sprites in `PPU\0`, in `save` and `key`: OAMADDR before the last step of sprite evaluation.
- Version `12`: board tag `46` in `CART` begins with a byte that says which kind of cartridge it is, and gained mapper 342.
- Version `11`: the MMC5 (board tag `19` in `CART`) follows the PPU's reads as the chip does and has the vertical split; bit 1 of `vram[1025]` tells the CHR set written last.
- Version `10`: J.Y. Company's ASIC (board tag `33` in `CART`) gained `mode`, `outer` and an MMC3, for mapper 394.
- Version `9`: added `reset_wired` (`bool`) to `PPU\0`, in `save` and `key`.
- Version `8`: `out_pipe` in `PPU\0` became two `u16`, each `<= 511`: the palette index of the pixel in front in bits 0-4, and the opaque pixel it covers in bits 5-8. `CART` gained board tags `20` and `21`.
- Version `7`: added `Mmc3Revision::Mmc6` (`2`) and `mmc6_ram_protect` (`<= 15`) to MMC3 in `CART`; added `power_on_vblank` (`bool`, save only), `power_on_sprite_overflow` (`bool`, save only), and `oam_prerender_copy` (`bool`) to `PPU\0`.
- Version `6`: replaced `dma.dmc_reload_after_load` with `dma.dmc_after_load` (`<= 3`) and
  `dma.unexpected_dmc_reload` (`bool`) in `CONS`; added `ppudata_read_cooldown` (`<= 6`) and
  `out_pipe` (`[u8; 2]`, each `<= 31`) in `PPU\0`.
- Version `5`: added `sprite0_hit_pending` and `sprite_overflow_pending` in `PPU\0`.
- Version `4`: added `internal_bus`, `ports.out_strobe`, `ports.oe`,
  `dma.dmc_enable_delay`, `dma.dmc_disable_delay`, `dma.dmc_reload_after_load`,
  and `DmcPhase::Abort` (`6`) in `CONS`; added `rdy_dropped` in `CPU\0`; added
  `frame.irq_clear_pending` in `APU\0`.
- Version `3`: the PPU gained the state of its sprite evaluation and of register writes
  that take effect a few dots later (see `PPU\0` below).
- Version `2`: removed `Clock::master` and `Clock::cycles` from `CONS` (now
  stored only in `Nes::counters`); added `Nes::restore` for in-place loading
  without copying the ROM image.
- Version `1`: initial format.

## Core Guarantee for Search

> **If two machines loaded with the same ROM produce equal byte sequences from
> `Nes::key`, then for every future sequence of `Input` values they behave
> identically forever** (producing the same video pixels, the same audio DAC
> levels, and equal keys after every cycle), regardless of their `Counters`,
> legacy host-facing counters, `ports.polled`, `ppu.power_on_oam`,
> `ppu.power_on_palette`, `ppu.power_on_vblank`, or
> `ppu.power_on_sprite_overflow`.

This is proved for `Nes::cycle`, `Nes::cycle_lines`, `Nes::hold_reset` and `Nes::run_frame`: the
clauses `futures` and `frames` of `Nes::key`
([semantics-nes.md](semantics-nes.md#equal-keys-equal-futures)). `quick::run_frame` does not promise
it yet. `Nes::save` and `Nes::key` append exactly the bytes that
[`crates/nes/specs/StateCodec.antt`](../crates/nes/specs/StateCodec.antt) writes down, and two
machines with the same ROM and equal keys are equal in every field but the ones named above; with
equal savestates they are equal in every field. The theorems assume that each of the cartridge's
memories is under 4 GiB and that the two bits of the CPU's status byte that no flag owns stand as
the CPU keeps them.

Every state struct (`Nes`, `Cpu`, `Ppu`, `Apu`, `Cart` and everything inside
them) derives `Clone`, `PartialEq`, and `Eq`. Forking a state is `nes.clone()`.

## Outer Framing

| Format | Magic (4 bytes) | Version (u16 LE) | Sections |
|---|---|---|---|
| Savestate (`Nes::save`) | `RNST` (`52 4E 53 54`) | `28` | `CONS`, `CPU\0`, `PPU\0`, `APU\0`, `CART` |
| Search key (`Nes::key`) | `RNKY` (`52 4E 4B 59`) | `28` | `CONS`, `CPU\0`, `PPU\0`, `APU\0`, `CART` |

Each section is framed as:

```
tag: [u8; 4]
payload_len: u32 (LE)
payload: [u8; payload_len]
```

Sections must appear in the exact order listed above. `Nes::load` rejects:

- wrong or short magic (`BadMagic`)
- wrong version (`BadVersion`)
- unexpected section tag (`BadSectionTag`)
- truncated input (`Truncated`)
- payload length mismatch (`BadSectionLength`)
- trailing bytes after `CART` (`TrailingBytes`)
- invalid boolean bytes (`InvalidBool`)
- out-of-range enum tags (`InvalidEnumTag`)
- values violating machine invariants (`InvalidValue`)
- region mismatch vs. the ROM (`RegionMismatch`)
- board tag mismatch vs. the ROM mapper (`MapperMismatch`)
- PRG RAM / CHR RAM / VRAM length mismatch vs. the board (`LengthMismatch`)

The immutable ROM image is **never** included in either format; `Nes::load`
takes the `Rom` explicitly, and `Nes::restore(&mut self, bytes)` loads into an
existing `Nes` with the same ROM without copying the ROM image (leaving `self`
unchanged on any error).

## Fields in `save` but Omitted from `key`

| Field | Reason omitted from `key` |
|---|---|
| `Nes::counters` (`master`, `cycles`, `frames`, `vblanks`) | Monotonic host-facing counts ("how long this took"). Never read by `Nes::cycle` or any chip. |
| `Ppu::frame`, `Ppu::vblanks` | Monotonic counters kept for `tools/ppucheck` (PPU standalone tests). Never read by `Ppu::tick`. |
| `Ports::polled` | Set when `$4016`/`$4017` is read so the host can detect lag frames; never read inside `crates/`. |
| `Ppu::power_on_oam` (256 B) | Copied into `oam` once during `Ppu::power_on` and never read again (not even on reset). |
| `Ppu::power_on_palette` (32 B) | Copied into `palette` once during `Ppu::power_on` and never read again (not even on reset). |
| `Ppu::power_on_vblank` (1 B) | Applied once to `vblank` during `Ppu::power_on_with_flags` and never read again (not even on reset). |
| `Ppu::power_on_sprite_overflow` (1 B) | Applied once to `sprite_overflow` during `Ppu::power_on_with_flags` and never read again (not even on reset). |

Fields that *are* kept in `key` because future execution can still observe them:

- `Cpu::ane_const`, `Cpu::lxa_const` (read by unofficial opcodes `$8B` and `$AB`)
- `Ppu::latch_decay_dots` (read every dot by I/O latch decay)
- `Ppu::warmup_enabled` (read by `Ppu::reset`)
- `Ppu::reset_wired` (read by `Ppu::reset`, and by `Nes::cycle` for the cartridge's lockout chip)
- `Ppu::restart_dot` (read by `Ppu::reset`)
- `Ppu::slow_rise` (read by writes to `$2000`, `$2001`, `$2005` and `$2006`)
- `Ppu::memories_readable` (read by reads of `$2004` and `$2007`), `Ppu::skips_dot` (read at the end of the pre-render line)
- `Ppu::oam_prerender_copy` (read on pre-render dot 0 when rendering starts with `oam_addr >= 8`)
- `BgState::attribute_feedback` and `BgState::write_latch` (read during consecutive writes to `$2007`)
- `SpriteState::addr_copies` (read by writes to `$2003`) and `fast_carry` (read by the write pulse of `$2004`)
- `Clock::ppu_wait` (relative master-clock countdown to the next PPU dot)
- `Mmc1::write_cooldown` (relative 2-cycle countdown replacing the old absolute cycle counter)

## Sections

### `CONS` (Console)

Owner: `crates/nes/src/state.rt`.

1. `region`: `u8` (`0` = NTSC, `1` = PAL, `2` = Dendy; must match ROM region)
2. `clock.ppu_wait`: `u64` (validated: `1 <= ppu_wait <= 2 * ppu_div - 1`)
3. *(save only)* `counters.master`: `u64`
4. *(save only)* `counters.cycles`: `u64`
5. *(save only)* `counters.frames`: `u64`
6. *(save only)* `counters.vblanks`: `u64`
7. `ram`: `[u8; 2048]`
8. `bus`: `u8`, `internal_bus`: `u8`
9. `ports.strobe`: `bool`, `ports.out_strobe`: `bool`, `ports.oe`: `u8` (`<= 3`)
10. `ports.shift`: `[u8; 2]`
11. *(save only)* `ports.polled`: `bool`
12. `dma.oam_page`: `u8`, `oam_offset`: `u8`, `oam_pending`: `bool`, `oam_active`: `bool`, `oam_latch`: `u8`, `oam_have_byte`: `bool`
13. `dma.dmc_phase`: `u8` (`0` = Idle, `1` = Delay, `2` = Halt, `3` = HaltNow, `4` = Dummy, `5` = Read, `6` = Abort)
14. `dma.dmc_delay`: `u8`, `dmc_addr`: `u16`, `dmc_wait_get`: `bool`, `dmc_enable_delay`: `u8` (`<= 3`), `dmc_disable_delay`: `u8` (`<= 3`), `dmc_after_load`: `u8` (`<= 5`, over 3 only on a Dendy), `unexpected_dmc_reload`: `bool`
15. `dma.last_access`: a tag, `u8`. `0`: nothing that matters. `1`: a read, and its address follows (`u16`). `2`: a write to `$2004` that stored, and the byte that it replaced follows (`u8`). `3`: one that stored in dot 0 of the pre-render line; OAMADDR (`u8`) and the secondary address (`u8`) in that dot follow, and the byte that it replaced (`u8`)
16. `reset_held`: `bool`

### `CPU\0` (6502 Core)

Owner: `crates/cpu/src/state.rt`. Identical in `save` and `key`.

1. Registers: `a`, `x`, `y`, `s`, `p` (validated: `(p & 0x30) == 0x20`), `pc` (`u16`), `ane_const`, `lxa_const`
2. Sequencer: `phase` (`0` = Fetch, `1` = Exec, `2` = Interrupt, `3` = Jammed), `opcode`, `mode` (`<= 34`), `op` (`<= 75`), `step` (`<= 7`), `ptr`, `addr_lo`, `addr_hi`, `data`, `crossed` (`bool`)
3. Interrupts: `int_kind` (`0` = Reset, `1` = Nmi, `2` = Irq, `3` = Brk), `vec_nmi`, `nmi_prev`, `nmi_pending`, `irq_line`, `run_nmi`, `run_irq`, `reset_prev`, `rdy_dropped` (all `bool`)

### `PPU\0` (2C02 Picture Processing Unit)

Owner: `crates/ppu/src/state.rt`.

1. `region`: `u8` (must match ROM region)
2. `scanline`: `u16` (`< lines_per_frame`), `dot`: `u16` (`< dots_per_line`)
3. *(save only)* `frame`: `u64`, `vblanks`: `u64`
4. `ciram`: `[u8; 2048]`, `oam`: `[u8; 256]`, `palette`: `[u8; 32]`
5. `latch_decay_dots`: `u64`
6. *(save only)* `power_on_oam`: `[u8; 256]`, `power_on_palette`: `[u8; 32]`, `power_on_vblank`: `bool`, `power_on_sprite_overflow`: `bool`
7. `warmup_enabled`: `bool`, `oam_prerender_copy`: `bool`, `reset_wired`: `bool`, `memories_readable`: `bool`, `skips_dot`: `bool`, `restart_dot`: `u8`, `slow_rise`: `bool`
8. Registers: `ctrl`, `mask`, `rendering_active` (`bool`), `mask_next_active` (`bool`), `mask_delay` (`<= MASK_WAIT_MAX`), `v_copy_delay` (`<= V_COPIED`), `copy_lets` (`u16 <= 0x7FFF`), `oam_addr`, `v` (`u16 <= 0x7FFF`), `t` (`u16 <= 0x7FFF`), `fine_x` (`<= 7`), `w` (`bool`), `read_buffer`, `addr_latch`, `bus_data`, `ppudata_read_pending` (`<= PPUDATA_PENDING_MAX`), `latch_follows` (`<= FOLLOWS_BUFFER`), `ctrl_out`, `mask_out`, `out_wait` (`<= OUT_WAIT_MAX`), `late_wait` (`<= LATE_WAIT_MAX`), `nmi_on` (`bool`), `io_latch`, `latch_age` (`[u64; 8]`)
9. Flags: `vblank`, `sprite0_hit`, `sprite_overflow`, `sprite_overflow_pending`, `suppress_vbl`, `suppress_nmi`, `odd_frame`, `warming_up` (all `bool`)
10. Background (`BgState`): `latch_nt`, `latch_at`, `latch_lo`, `latch_hi`, `shift_pat_lo`, `shift_pat_hi`, `shift_at_lo`, `shift_at_hi` (last four `u16`), one `u8` with `early` in bit 0 and `write_latch` in bits 6 and 7 (0 address, 1 AND, 2 data, 3 invalid, bits 1 to 5 zero), one `u8` with `was_on` in bit 0 and `attribute_feedback` in bit 7 (all other bits zero, existing 0 and 1 keep feedback off), `next_access` (`<= 12`), `addr_high` (`<= 63`)
11. Sprites (`SpriteState`): `secondary_oam` (`[u8; 32]`), `oam2_addr` (`<= 31`), `oam2_overflow` (`bool`), `eval_copy_step` (`<= 3`), `eval_end` (`bool`), `sprite0_in_next` (`bool`), `oam_read_latch`, `eval_from`, `eval_copies` (`bool`), `addr_held` (`u8`: in bits 0 and 1 what a write to `$2003` holds, `0` to `2`, and `3` counts as `0`; in bit 2 that the pulse of a write to `$2004` comes in this dot, and in bits 3 to 5 in one of the next three), one `u8` with `addr_copies` in bit 0 and `fast_carry` in bit 7 (other bits must be zero, existing 0 and 1 keep the latch delay), `fetch_tile`, `fetch_attr`, `fetch_row` (`u16`), `pat_lo` (`[u8; 8]`), `pat_hi` (`[u8; 8]`), `attr` (`[u8; 8]`), `x` (`[u8; 8]`), `is_zero` (`[bool; 8]`), `active` (`[bool; 8]`), `counting_reset_pending` (`bool`), `row_turns` (`bool`)
12. Pixels on their way to the screen (`PixelState`): `tile_lo`, `tile_hi`, `attr_lo`, `attr_hi`, `sprite`, `fine_x` (`<= 7`), `mask`, `out` (`[u8; 2]`, each `<= 31`), `color` (`<= 63`), `own` (`<= 63`: `v` as an address in the palette when the last dot began, with bit 5 set, or 0)

### `APU\0` (2A03 Audio Processing Unit)

Owner: `crates/apu/src/state.rt`. Identical in `save` and `key`.

1. `pal`: `bool` (must match `region == Region::Pal`), `odd_cycle`: `bool`
2. `pulse1`, `pulse2` (`Pulse`): `duty` (`<= 3`), `duty_pos` (`<= 7`), `timer_period` (`u16 <= 0x07FF`), `timer_counter` (`u16 <= 0x07FF`), `Envelope`, `Sweep` (`ones_complement` must be `true` for pulse1, `false` for pulse2), `LengthCounter`, `sum_before` (`Option<u16>`, `<= 0x07FF`: the sweep's sum from before a write in this cycle), `gate` (`bool`: what the output latch holds)
3. `triangle` (`Triangle`): `control_flag` (`bool`), `linear_reload_value` (`<= 127`), `linear_counter` (`<= 127`), `linear_reload_flag` (`bool`), `linear_reload_pending` (`bool`), `timer_period` (`u16 <= 0x07FF`), `timer_counter` (`u16 <= 0x07FF`), `step` (`<= 31`), `LengthCounter`
4. `noise` (`Noise`): `pal` (`bool`, matches `apu.pal`), `mode` (bit 0) and `early` (bit 7) in one byte, `period_index` (`<= 15`), `timer_counter` (`u16`), `shift` (`u16 <= 0x7FFF`), `Envelope`, `LengthCounter`, `gate` (`bool`)
5. `dmc` (`Dmc`): `pal` (`bool`, matches `apu.pal`), `irq_enable`, `irq_flag`, `loop_flag`, `rate_index` (`<= 15`), `timer_counter` (`u16`), `output_level` (`<= 127`), `sample_address` (`u16`), `sample_length` (`u16`), `current_address` (`u16`), `bytes_remaining` (`u16`), `sample_buffer` (`Option<u8>`), `shift_register`, `bits_remaining` (`<= 8`), `silence`, `last_byte`, `unseen` (`bool`)
6. `frame` (`FrameCounter`): `pal` (`bool`, matches `apu.pal`), `five_step` (bit 0) and `keeps_phase` (bit 7) in one byte, `irq_inhibit`, `irq_flag`, `irq_clear_pending`, `cycle` (`u32 <= 37281` NTSC or `<= 41565` PAL), `pending_mode` (`Option<bool>`), `pending_delay` (`<= 4`)
7. `swapped_duty` (`bool`)

The high bit in each packed byte selects a [hardware variation](semantics-apu.md#original-famicom-apu).
Bits 1 through 6 must be clear. The default encodings and section lengths are unchanged.
Readers predating this extension reject the new settings as invalid booleans.

Sub-structs:
- `Envelope`: `start` (`bool`), `start_pending` (`bool`), `loop_flag` (`bool`), `constant_volume` (`bool`), `volume` (`<= 15`), `divider` (`<= 15`), `decay_level` (`<= 15`)
- `Sweep`: `enabled` (`bool`), `period` (`<= 7`), `negate` (`bool`), `shift` (`<= 7`), `divider` (`<= 7`), `reload` (`bool`), `reload_pending` (`bool`), `ones_complement` (`bool`)
- `LengthCounter`: `enabled` (`bool`), `enabled_pending` (`bool`), `counter` (`u8`), `halt` (`bool`), `halt_pending` (`bool`), `reload_pending` (`u8`)

### `CART` (Cartridge Mutable State)

Owner: `crates/cart/src/state.rt`. Identical in `save` and `key`.

1. `board` tag (`u8`, must match ROM mapper):
   - `0`: NROM (mapper 0) — no extra fields
   - `1`: MMC1 (mappers 1 and 155) — `shift` (`<= 0x1F`), `count` (`<= 4`), `control` (`<= 0x1F`), `chr_bank0` (`<= 0x1F`), `chr_bank1` (`<= 0x1F`), `prg_bank` (`<= 0x1F`), `write_cooldown` (`<= 2`), `ppu_a12` (`bool`)
   - `2`: UxROM (mapper 2) — `bank` (`u8`), `bus_conflicts` (`bool`)
   - `3`: CNROM (mapper 3) — `bank` (`u8`), `bus_conflicts` (`bool`)
   - `4`: MMC3 (mapper 4) — `bank_select` (`u8`), `regs` (`[u8; 8]`), `mirror_horizontal`, `prg_ram_enable`, `prg_ram_write_protect` (all `bool`), `irq_latch`, `irq_counter`, `irq_reload`, `irq_reload_held`, `irq_enabled`, `irq_pending`, `revision` (`0` = SharpB, `1` = Alt, `2` = Mmc6, `3` = McAcc, `4` = NecA, `5` = NecB), `a12_last` (`bool`), `a12_low_cycles` (`<= 8`; for McAcc the pulses of A12 counted, `0` to `7`), `mmc6_ram_protect` (`<= 15`)
   - `5`: AxROM (mapper 7) — `prg_bank` (`<= 7`), `nametable_high` (`bool`), `bus_conflicts` (`bool`)
   - `6` to `19`: the other boards written before version `8`; `crates/cart/specs/StateCodec.antt` gives each layout
   - `20`: the single-latch boards — kind tag (`u8`, `latch_kind_tag`), `reg` (`u8`), `aux` (`u8`)
   - `21`: the register-file boards — kind tag (`u8`, `paged_kind_tag`), `sel` (`u8`), `mode` (`u8`), `regs` (`[u8; 16]`), `irq_ctl` (`u8`), `irq_count` (`u16`), `irq_latch` (`u16`), `irq_pending` (`bool`), `a12_last` (`bool`)
   - `22`: the boards that map nametables page by page — kind tag (`u8`, `ntbank_kind_tag`, including `15` for 127 and `16` for 127 with `dd2-90`), `mode` (`u8`), `regs` (`[u8; 16]`), `irq_ctl` (`u8`), `irq_count` (`u16`), `irq_scaler` (`u16`), `irq_latch` (`u8`), `irq_pending` (`bool`)
   - `23`: Bandai's boards — kind tag (`u8`, `fcg_kind_tag`), `regs` (`[u8; 16]`), `irq_count` (`u16`), `irq_latch` (`u16`), `irq_pending` (`bool`)
   - `24`: boards with registers around an MMC3 — kind tag (`u8`, `mmc3x_kind_tag`), `regs` (`[u8; 8]`), then the MMC3 as in tag `4`
   - `25`: boards that choose whole games at once — kind tag (`u8`, `multi_kind_tag`), `regs` (`[u8; 8]`)
   - `26`: NES-EVENT (mapper 105) — the MMC1 as in tag `1`, `unlocked` (`bool`), `held` (`bool`), `timer` (`u32`), `switches` (`u8`)
   - `27`: the disk system's games on cartridges — kind tag (`u8`, `disk_kind_tag`), `regs` (`[u8; 16]`), `irq_on` (`bool`), `irq_count` (`u16`), `irq_pending` (`bool`)
   - `28`: multicarts with one latch — kind tag (`u8`, `menu_kind_tag`), `regs` (`[u8; 8]`)
   - `29`: multicarts with an outer register — kind tag (`u8`, `outer_kind_tag`), `regs` (`[u8; 16]`)
   - `30`: multicarts around an MMC3 — kind tag (`u8`, `mmc3multi_kind_tag`), `regs` (`[u8; 8]`), then the MMC3 as in tag `4`
   - `31`: multicarts around an MMC3 with registers elsewhere — kind tag (`u8`, `mmc3port_kind_tag`), `regs` (`[u8; 8]`), `place` (`u8`), then the MMC3 as in tag `4`
   - `32`: clones of the MMC3 — kind tag (`u8`, `mmc3clone_kind_tag`), `regs` (`[u8; 16]`), `place` (`u8`), then the MMC3 as in tag `4`
   - `33`: J.Y. Company's ASIC — kind tag (`u8`, `jy_kind_tag`), `regs` (`[u8; 16]`), `high` (`[u8; 16]`), `latches` (`u8`); the timer: `enabled` (`bool`), `mode`, `prescaler`, `counter`, `flip` (`u8`), `pending`, `a12` (`bool`); the multiplier: `factor` (`u8`), `moved` (`u16`), `rest` (`u8`), `product` (`u16`), `sum`, `test` (`u8`); then, for mapper 394, `mode` and `outer` (`u8`) and an MMC3 as tag `4` has it
   - `34`: boards around a VRC2 or VRC4 — kind tag (`u8`, `vrcclone_kind_tag`), `regs` (`[u8; 16]`), `place` (`u8`), `count` (`u16`), then the VRC as in tag `12`
   - `35`: the 8025 and the AA6023 — kind tag (`u8`, `mmc3ext_kind_tag`), `regs` (`[u8; 16]`), `banks` (`[u8; 16]`), `place` (`u8`), then the MMC3 as in tag `4`
   - `36`: boards with a counter of their own — kind tag (`u8`, `counted_kind_tag`), `regs` (`[u8; 16]`), `banks` (`[u8; 16]`), `count` (`u16`), `step` (`u8`), `on` and `line` (`bool`), then the MMC3 as in tag `4`
   - `37`: boards that switch their CHR RAM by the nametable address — kind tag (`u8`, `autochr_kind_tag`), `regs` (`[u8; 16]`), `seen` (`u8`), `high` (`bool`); a serial EEPROM's contents and state are in the cartridge's `vram`
   - `38`: multicarts around an MMC1 — kind tag (`u8`, `mmc1multi_kind_tag`), `outer`, `latch` and `step` (`u8`), `horizontal` (`bool`), then the MMC1 as in tag `1`
   - `39`: boards of one game or one multicart — kind tag (`u8`, `lone_kind_tag`), `regs` (`[u8; 16]`), `a12` (`bool`)
   - `40`: boards with several chips in one — kind tag (`u8`, `multichip_kind_tag`), `regs` (`[u8; 8]`), then an MMC1 as in tag `1`, an MMC3 as in tag `4` and a VRC as in tag `12`
   - `41`: an MMC3 with more memory for the PPU — kind tag (`u8`, `mmc3vram_kind_tag`), `regs` (`[u8; 8]`), then an MMC3 as in tag `4`
   - `42`: an MMC3 with a flash chip, an ADPCM queue or a write latch — kind tag (`u8`, `mmc3chip_kind_tag`), `regs` (`[u8; 8]`), `timer` (`u32`), `count` (`u16`), then an MMC3 as in tag `4`
   - `43`: Konami's Q-Ta adapter — `regs` (`[u8; 16]`), `irq_count` (`u16`), `irq_on` (`bool`), `irq_pending` (`bool`), `phase` (`u8`), `last` (`u16`), `bank` (`u8`)
   - `44`: Boards that choose tiles by the PPU's reads — `kind` (`u8`: 0 mapper 284, 1 mapper 495, 2 mapper 560, 3 its submapper 1), `regs` (`[u8; 16]`), `low_fd` (`bool`), `high_fd` (`bool`), `latch` (`u8`), `bus` (`u8`), `last` (`u16`), `irq_count` (`u16`), `irq_on` (`bool`), `irq_pending` (`bool`), then `fill` (`u16`) and `left` (`u16`) of each of the two queues
   - `45`: PIC16C54 of mapper 355 — file registers 0 to 15 (`[u8; 16]`) and 16 to 31 (`[u8; 16]`), `w` (`u8`), `pc` (`u16`), `newer` (`u16`), `older` (`u16`), `tris_a` (`u8`), `tris_b` (`u8`), `bus` (`u16`), `seen` (`u16`), `phase` (`u8`), `idle` (`bool`). Its program is part of the ROM image and isn't saved
   - `46`: Cartridges that a program fills — which (`u8`: 0 a copier's, 1 COOLGIRL), then for COOLGIRL `regs` (`[u8; 64]`), `irqs` (`[u8; 64]`), `lines` (`[u8; 64]`); for a copier's `kind` (`u8`: 0 mappers 6 and 8, 1 mapper 12 submapper 1, 2 mapper 17, 3 mapper 561, 4 mapper 562), `mode` (`u8`), `wide` (`u8`), `latch` (`u8`), `chr8` (`u8`), `setup` (`u8`), `prg` (`[u8; 4]`), `chr` (`[u8; 12]`), `count` (`u16`), `target` (`u16`), `irq_on` (`bool`), `irq_pending` (`bool`), `line` (`bool`), `page` (`u8`), `low_fe` (`bool`), `high_fe` (`bool`), `fds_on` (`bool`), `fds_pending` (`bool`), `fds_count` (`u16`), `start` (`u16`), `boot` (`u8`). Memory is in PRG RAM, CHR RAM and `vram`, exclusive-ored with the image
   - `47`: Famicom Disk System — `reload` (`u16`), `count` (`u16`), `timer_on` (`bool`), `timer_repeats` (`bool`), `timer_irq` (`bool`), `enable` (`u8`), `control` (`u8`), `ext` (`u8`), `row` (`u8`), `watch` (`u16`), `watch_irq` (`bool`), `used_ram` (`bool`); the link: `out` (`u8`), `got` (`u8`), `flag` (`bool`), `shifter` (`u8`), `bits` (`u8`), `marked` (`bool`), `sends_crc` (`bool`), `crc` (`u16`), `thirds` (`u8`); the drive: `side` (`u8`), `head` (`u8`), `wait` (`u32`), `place` (`u32`); the sound: `low`, `high`, `bend_low`, `bend_high`, `master`, `speed`, `loud`, `sample`, `counter`, `cycle` (all `u8`), `wave_at` (`u32`), `table_at` (`u32`), then the envelopes `volume` and `bend`, each `control` (`u8`), `part` (`u16`), `step` (`u8`), `gain` (`u8`). The sound's memory and what was written to the disks are in `vram`
   - `48`: Experimental boards — `family` (`u8`: 0 the latch boards, 1 the MMC3s, 2 the plain registers, 3 the MMC1s, 4 the VRCs, 5 the boards with a register for each bank, 6 the multicarts that imitate other boards, 7 the consoles on one chip), then for a latch board `kind` (`u8`, in the order of `ExpLatchKind`), `lines` (`u16`), `value` (`u8`), `regs` (`[u8; 4]`); for an MMC3 with a register beside it `kind` (`u8`, in the order of `ExpMmc3Kind`), `regs` (`[u8; 4]`), then the MMC3 as in tag 4; for plain registers `kind` (`u8`, in the order of `ExpRegsKind`), `index` (`u8`), `regs` (`[u8; 8]`); for an MMC1 with a register beside it `kind` (`u8`, in the order of `ExpMmc1Kind`), `outer` (`u8`), `latch` (`u8`), then the MMC1 as in tag 1 and an MMC3 as in tag 4; for a VRC `kind` (`u8`, in the order of `ExpVrcKind`), `outer` (`u8`), `tables` (`[u8; 4]`), `on`, `pending`, `a12` (`bool`), `ticks` (`u8`), `count` (`u8`), then the VRC as in tag 12; for a register for each bank `kind` (`u8`, in the order of `ExpLoneKind`), `regs` (`[u8; 16]`), `pointer` (`u32`), then an MMC3 as in tag 4; for a multicart that imitates other boards `kind` (`u8`: 0 mapper 446, 1 mapper 468), `submapper` (`u8`), `regs` (`[u8; 16]`), `kept` (`[u8; 16]`), then the board imitated: `guise` (`u8`, in the order of `Guise`), its chip (`u8`: 0 none, 1 the timer of a VRC4 as in tag 12, 2 an MMC1 as in tag 1, 3 an MMC3 as in tag 4, 4 a VRC as in tag 12, 5 an MMC2 or MMC4, 6 an FME-7, each as in its own tag), `own` (`[u8; 16]`), `count` (`u16`), `pending` (`bool`); for a console on one chip `kind` (`u8`: 0 mapper 256, 1 mapper 270, 2 mapper 408, 3 mapper 436), `submapper` (`u8`), `cpu` (`[u8; 64]`, $4100 to $413F), `ppu` (`[u8; 16]`, $2010 to $201F), `own` (`[u8; 16]`), `seen` (`u16`), `same` (`u8`), then an MMC3 as in tag 4
   - `49` MMC5A — `timer` (`u16`), `running`, `pending` (two bools), `control`, `output`, `inputs` (three bytes), then the MMC5 fields of tag 19. Both tags load with a mapper 5 header. The saved tag determines the revision.
   - `50` Jaleco latch with speech — same fields as tag 20
   - `51` Jaleco SS88006 with speech — same fields as tag 21

   - `52` NJ-YUYIN0106 — same fields as tag 37
   - `53` TK-8007 — same fields as tag 48, family 7

   The Jaleco speech boards store 26 more bytes after the first 4096 bytes of `vram`.
   The NEC decoder saves the pins, selector, reset age, message, state, configuration,
   predictor, index, divider, nibble count, read position, delay, loop address, repeat
   count, header flag and two 24-bit counters for oscillator phase and idle time.
   UM5100 saves the message, active flag, integrator, bit history, rate, step,
   bit position and cycles left to the next bit in that area.

   Tags 52 and 53 use 4216 bytes of `vram`. Starting at offset 4096 the first
   twelve bytes give data, clock, high nibble, escape, command, head slot,
   fill, position, ADPCM index, signed predictor, play flag and divider low
   latch. Then come the divider and elapsed ticks (two bytes each), fractional
   phase (three bytes), ACK hold (two bytes), GPIO direction, mute, a reserved
   byte and the 96-byte circular queue at offset 4120.
   The mask ROM stays in the image.
2. `prg_ram`: `u32` length (must match board) + raw bytes
3. `chr_ram`: `u32` length (must match board) + raw bytes
4. `vram`: `u32` length (must match board) + raw bytes

A board's memory has these lengths since its sound is emulated, so that an older state of it is refused with
`LengthMismatch`: `vram` 1,055 for mapper 5, 132 for 19, 4,116 for 24 and 26, 4,129 for 69 and 4,226 for 85.
States of other boards are as they were, and so is the format's version.

## State Hash (`crates/hash`)

`hash::murmur3::hash128(bytes)` computes **MurmurHash3_x64_128** (Austin Appleby,
2011, seed `0`, SMHasher verification checksum `0x6384BA69`). That it does so for every
input is proved against [`Murmur3.antt`](../crates/hash/specs/Murmur3.antt).

It is a fast, **non-cryptographic** 128-bit hash for in-memory hash tables.
Two distinct keys can collide. An exhaustive search MUST compare the full key
bytes themselves whenever two hashes match; it may never treat equal hashes
alone as proof of equal states.
