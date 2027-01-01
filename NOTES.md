# Notes on `twins-cycle`

## Specification notes

### `Hush` and `frame.irq_flag`

The brief asks for `Hush u` to include that "the frame counter's interrupt is inhibited and its flag is down", and to prove that a cycle's `apu_clock` keeps `Hush`.

In `crates/apu/specs/Frame.antt` (`frame_step_ntsc` / `frame_step_pal`), 2A03 hardware sets `frame.irq_flag = true` on cycles 29828 and 29829 (NTSC) or 33252 and 33253 (PAL) of a 4-step sequence even when `frame.irq_inhibit = true`, then clears it on cycle 29830 / 33254 (matching AccuracyCoin Frame Counter IRQ tests J-M). The interrupt output `apu_irq u = (u.frame.irq_flag && not u.frame.irq_inhibit) || u.dmc.irq_flag` remains `false` because `irq_flag` is gated by `not irq_inhibit`.

Specifically, `frame_raises` in `crates/apu/specs/Frame.antt` is defined as:

```antt
abbrev pub frame_raises : frame-FrameCounter → Bool
frame_raises f = elim f.pending_mode [
    None ↦ not f.five_step
  | Some five ↦ not five && not (eqb f.pending_delay 1)
  ]
```

Concrete counterexample showing `frame.irq_flag ≡ false` is not preserved by `apu_clock`:

```antt
u = record (apu_power_on false) {
  frame = record (frame_power_on false) {
    irq_inhibit = true;
    irq_flag = false;
    five_step = false;
    pending_mode = None;
    pending_delay = 0;
    cycle = 29827;
  };
}
```

On this state, `u.frame.irq_inhibit ≡ true`, `u.frame.irq_flag ≡ false`, and `u.dmc` is idle with `irq_flag ≡ false`. Stepping one cycle increments `cycle` to `29828`, where `frame_step_ntsc` evaluates `frame_raises f` (`None ↦ not false = true`) and sets `irq_flag = true`. Thus `(apu_clock u).frame.irq_flag ≡ true ≢ false`.

Resolution: `Hush u` is defined in `crates/apu/specs/Hush.antt` as:

```antt
Hush u =
  (u.frame.irq_inhibit ≡ true)
  × (u.dmc.irq_flag ≡ false)
  × (u.dmc.bytes_remaining ≡ 0)
  × (u.dmc.sample_buffer ≡ None)
```

This keeps the full meaning of `Hush`: `apu_irq u ≡ false` (`hush_irq`), `apu_dmc_request u ≡ None` (`hush_dmc_request`), and `apu_clock` preserves `Hush` (`hush_clock`) in both 4-step and 5-step modes and across pending `$4017` mode changes (whereas restricting to `five_step ≡ true` would exclude inhibited 4-step mode and the 3-4 cycles after writing `$4017`). Note also that the DMC's delayed-start / pending DMA state (`dmc_phase`, `dmc_enable_delay`, `dmc_disable_delay`, `dmc_after_load`) lives on `Nes.dma` rather than `Apu.dmc`, and is covered by `dma_idle n.dma` in `allowed`.

### Well-formedness hypotheses on RAM and `odd_cycle`

- `twins` takes `length a.ram ≡ 2048`, `length b.ram ≡ 2048`, `ByteList a.ram`, and `ByteList b.ram` as hypotheses (needed so `bit_and x 255 ≡ bit_and y 255` implies `x ≡ y` on reads and `addr % 2048 < length ram` on writes). Preservation lemmas `cycle_ram_length`, `cycle_ram_bytes`, and `cycle_ram_bytes_core` are proved alongside `twins` (and `Rattle.nes.specs.Range.nes_cycle_body_ranged` preserves `NesByteValid`).
- Equality of `apu.odd_cycle` is NOT needed in `Twin` because under `DmaIdle` (`Picture.dma-rests`), `dma_step` returns `(d, BusOwner.Cpu)` regardless of `odd_cycle`, and under `Hush`, `update_dmc_after_apu_spec` reduces to the identity without inspecting `odd_cycle`.

## Pre-rebase runs (on old main `37bc1cf5`, superseded)

- Old run 1: `crates/apu/specs/Hush.antt` passed; `crates/apu/specs/Lib.antt:51` refused `pub from Hush use Hush, ...` due to name clash with `pub mod Hush`. Fixed by removing `Hush` from the re-export list.
- Old run 2: Proved Part 1 (`twins`) cleanly on `37bc1cf5` (`exit 0`).
- Worktree was then moved to `018e6f95` (late PPU register store completion: `LastAccess.Entered`, `read_ends`, `write_ends`, `store_ends`, `entered_by`, `access_instant`). Adapted `crates/nes/specs/Twins.antt` (`read-ends-rest`, `write-ends-rest`, `read-ppu-rest`, `write-ppu-rest`, `read-twins`, `access-twins`, `rest-ram`, `cycle_ram_length`, `cycle_ram_bytes`). Hosted run numbering below restarts from 1 on `018e6f95`.

## Hosted proof runs (on `018e6f95`)

### Run 1
- **Status**: Proved (`exit 0`, `proved: every goal of proof/twins-cycle at 11cfb57f9bdd76ecfea5d41df6869d9ca461a83d`).
- **What was checked**: `crates/apu/specs/Hush.antt` and Part 1 (`twins`, `cycle_ram_length`, `cycle_ram_bytes`, `cycle_ram_bytes_core`) in `crates/nes/specs/Twins.antt` on `018e6f95`.
- **Next change**: Implement Part 2 (`twins_work` for MMC1 8 KiB `cart.prg_ram`, plus preservation lemmas `cycle_mmc1_board`, `cycle_mmc1_prg_ram_length`, `cycle_mmc1_prg_ram_bytes`, `cycle_mmc1_prg_ram_bytes_core`) in `crates/nes/specs/Twins.antt` and re-export in `crates/nes/specs/Lib.antt`.

### Run 2
- **Status**: Refused locally before pushing (`exit 2`, did not start a hosted run).
- **What was refused and why**: `tools/prove.sh` fetched `origin/main`, which has since advanced to `c92f85b2` (removing two PNG/GIF files under `runs/media/` that are still present in this worktree's `HEAD` at `018e6f95`). Because `tools/prove.sh` compares the working tree against `origin/main`, those two older binary files appear as added relative to `origin/main`, causing `tools/prove.sh` to refuse with `prove.sh: refusing to publish binary files:` and `exit 2`.
- **Blocked**: Per the brief and `AGENTS.md`, no git command that mutates the branch/index may be run, `tools/prove.sh` and files outside the named list may not be modified, and a `prove.sh` refusal may not be worked around. Reporting the block so the worktree can be moved to `c92f85b2` before running `tools/prove.sh` on Part 2 (`twins_work`).

## Hosted proof runs (on `c92f85b2`)

### Run 1
- **Status**: Refused (`exit 1`).
- **What was refused and why**: `crates/nes/specs/Twins.antt:1378:47` used `open` as a binder name, and `open` is a reserved word in AnTT (`open t use {…}`).
- **Change made**: Renamed the `open` binder to `writable` in `after_work_mask`, `mask-work-below-16384`, and `access-work-twins` in `crates/nes/specs/Twins.antt` (verified no other reserved words from `antt-elab/src/token.rs` appear as binders).

### Run 2
- **Status**: Refused (`exit 1`).
- **What was refused and why**: Everything through `twins_work` and `mmc1-write-step` (as well as `update-by-cart`, `update-cart`, and `rest-keeps-mmc1`) checked cleanly! The only refusal was in `write-work-step` (`crates/nes/specs/Twins.antt:2872-2888`): passing `_` for `c' : Cart` in `work-step-same n.cart _ byte ...` left the unused `.rom`, `.chr_ram`, and `.vram` fields of `_` underconstrained because `WorkStep` mentions only `c'.board` and `c'.prg_ram`.
- **Change made**: Removed `work-step-same` and constructed the `WorkStep` triple directly in both `write-work-step` and `access-work-step` (`(hm, refl, λ hbl _. hbl)` and `(rc.1, ap length rc.0, λ hbl _. subst ByteList (sym rc.0) hbl)`), eliminating all `_ : Cart` metavariables.

### Run 3
- **Status**: Proved (`exit 0`, `proved: every goal of proof/twins-cycle at cff2e6b1965227cee2136f84935cd4579970b32f`).
- **What was checked**: Every goal across the whole repository, including `crates/apu/specs/Hush.antt` (`Hush`, `hush_irq`, `hush_dmc_request`, `frame_clock_keeps_inhibit`, `hush_clock`, `hush_reset`), Part 1 of `crates/nes/specs/Twins.antt` (`twins`, `cycle_ram_length`, `cycle_ram_bytes`, `cycle_ram_bytes_core`), and Part 2 of `crates/nes/specs/Twins.antt` (`twins_work`, `cycle_mmc1_board`, `cycle_mmc1_prg_ram_length`, `cycle_mmc1_prg_ram_bytes`, `cycle_mmc1_prg_ram_bytes_core`).

## Hosted proof runs for Part 3 (`Blind.antt`, on `c92f85b2`)

### Part 3 Run 1
- **Status**: Refused (`exit 1`).
- **What was refused and why**: In `crates/nes/specs/Blind.antt`, three definitions (`twin_work_back:62`, `twin_work_through:69`, `twin_work_mmc1:101`) each omitted one `_` wildcard for the console arguments before the proof hypotheses. Everything else not depending on `twin_work_back`/`twin_work_through` (including `rest_apu`, `hush_rest_apu`, `blind`, `blind_twin`, `blind_well_formed`, `blind_same`, `fork-clear-byte`, `fork-set-byte`, `fork-bytes`, `twin_fork`, `twin_fork_work`) checked cleanly.
- **Change made**: Added the missing `_` binder in `twin_work_back`, `twin_work_through`, and `twin_work_mmc1` in `crates/nes/specs/Blind.antt`.
