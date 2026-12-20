# Which timing constants the hardware tests actually pin

This file records the results of ±1 mutation experiments run via `tools/prove.sh --test pin`
against the checked executables, the full `nes-test-roms` suite, and `AccuracyCoin` (base
commit `0791601`). Each run changed one constant, verified proofs and tests, and restored the
file byte-for-byte before the next run.

Synthetic unit tests and recorded probes in `tests/test_*.py` do **not** count as pinning a
hardware behaviour; they are listed separately below each hardware result.

## Summary of tested constants

| Group | File and line | Constant / behaviour | Value | Hardware source cited | One lower | One higher | Synthetic tests failing (separate) | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `crates/nes/src/clock.rt:58` | NTSC `read_at` | `5` | None cited (comment: Mesen model) | `4`: **pass** (all proofs and tests) | `6`: **pass** (all proofs and tests) | None | **not pinned** |
| 1 | `crates/nes/src/clock.rt:58` | NTSC `write_at` | `7` | None cited (comment: Mesen model) | `6`: **pass** (all proofs and tests) | `8`: **fail** — blargg: `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`, `10-even_odd_timing Failed #2`: clock skipped too soon relative to enabling BG), `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`fail 02`); pictures: `nmi_sync/demo_ntsc.nes` (`y=121` shifted to `x=83..84`, 3 px right instead of 2), `scanline/scanline.nes` & `scanline-a1/scanline.nes` (frame 121: 28 err px instead of 10) | `test_probes.py`: `p04_ppumask_off`, `p06_odd_frame`, `p09_scroll_write_at`, `p09b_scroll_write_off`, `p14_v_copy_delay` | **pinned one way** (upper bound ≤ 7) |
| 1 | `crates/nes/src/clock.rt:58` | NTSC `lines_at` | `11` | `https://www.nesdev.org/wiki/CPU_interrupts` | `10`: **pass** (all proofs and tests) | `12`: **fail** — AccuracyCoin: `PPU VBlank Timing / NMI at VBlank end` (`fail 1`); blargg: `cpu_interrupts_v2/cpu_interrupts.nes` (`fail 01`), `cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes` (`fail 01`), `mmc3_test/4-scanline_timing.nes` (`fail 02` vs `fail 0C`), `mmc3_test_2/rom_singles/4-scanline_timing.nes` (`fail 02` vs `fail 0C`), `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/06-suppression.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes` (`fail 01`); onscreen: `vbl_nmi_timing/5.nmi_suppression.nes` (`FAILED #6`), `vbl_nmi_timing/6.nmi_disable.nes` (`FAILED #4`), `vbl_nmi_timing/7.nmi_timing.nes` (`FAILED #4`) | `test_probes.py`: `p01_vbl_set`, `p02_vbl_clear`, `p03_sprite0_hit`, `p05_nmi_enable_delay` | **pinned one way** (upper bound ≤ 11; matches comment that 8–11 are equivalent at alignment 0) |
| 2 | `crates/ppu/src/lib.rt:47` | `MASK_RENDER_DELAY_DOTS` | `2` | `https://www.nesdev.org/wiki/PPU_registers#PPUMASK` | `1`: **fail** — AccuracyCoin: `Advanced Background Evaluation / BG Serial In` (`fail 2`), `Advanced Sprite Evaluation / Frozen OAM2 Increment` (`fail 2`) | `3`: **pass** (all hardware tests pass; only synthetic probe fails) | `test_probes.py`: `p04_ppumask_off` (both `1` and `3`) | **pinned one way** (lower bound ≥ 2) |
| 2 | `crates/ppu/src/lib.rt:53` | `V_COPY_DELAY_DOTS` | `3` | `https://www.nesdev.org/wiki/PPU_scrolling#Register_controls` | `2`: **fail** — AccuracyCoin: `Advanced Background Evaluation / Hybrid Addresses` (`fail 2`) | `4`: **tied by proof** to `Ppu::v_copy_delay_ok: { v_copy_delay ≤ 3 }` (`registers-write_addr` at `crates/ppu/src/registers.rt:214` and `state-load_regs_and_flags` at `crates/ppu/src/state.rt:400`; tests did not run) | At `2`: `test_ppu.py::test_hybrid_address_nt_fetch_uses_new_high_and_old_low`, `test_probes.py::p14_v_copy_delay` | **pinned one way / tied by proof** (≥ 3 by AccuracyCoin; ≤ 3 by `Ppu::v_copy_delay_ok`) |
| 2 | `crates/ppu/src/lib.rt:529` | `sprite0_hit` pipeline delay | `1` dot | `https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS` | `0` dots: **fail** — AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`) | `2` dots: **fail** — AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`); onscreen: `sprite_hit_tests_2005.10.05/09.timing_basics.nes` (`FAILED #3`), `sprite_hit_tests_2005.10.05/10.timing_order.nes` (`FAILED #3`) | `0`: `test_ppu.py::test_sprite0_hit_exact_dot_and_behind_bg`, `test_probes.py::p03_sprite0_hit`. `2`: both above plus `test_ppu.py::test_sprite0_hit_suppressed_at_x255_and_left_edge` | **pinned** |
| 2 | `crates/ppu/src/sprites.rt:231` | `sprite_overflow` pipeline delay | `1` dot | `https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS`, `https://www.nesdev.org/wiki/PPU_sprite_evaluation` | `0` dots: **fail** — AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`) | `2` dots: **fail** — AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`) | None | **pinned** |
| 2 | `crates/ppu/src/lib.rt:30` | `DEFAULT_LATCH_DECAY_DOTS` | `3_221_590` | `https://www.nesdev.org/wiki/PPU_registers` (`registers.rt:19`; no URL on `lib.rt:28-30`) | `3_221_589`: **pass** (all proofs and tests) | `3_221_591`: **pass** (all proofs and tests) | None | **not pinned** |
| 3 | `crates/ppu/src/lib.rt:291` | VBL flag set dot (keeping `vblanks += 1` at `(241, 1)`) | `1` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `0`: **fail** — blargg: `cpu_interrupts_v2/cpu_interrupts.nes` (`fail 01`), `cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes` (`fail 01`), `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/06-suppression.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes` (`fail 01`); onscreen: `vbl_nmi_timing/5.nmi_suppression.nes` (`FAILED #6`), `vbl_nmi_timing/6.nmi_disable.nes` (`FAILED #4`), `vbl_nmi_timing/7.nmi_timing.nes` (`FAILED #4`) | Not run (blocked by `tools/prove.sh`) | `test_ppu.py::test_vblank_and_nmi_exact_dots`, `test_probes.py::p01_vbl_set`, `test_probes.py::p05_nmi_enable_delay` | **incomplete** (lower bound pinned; upper bound not run) |

## Notes on experiment execution

- **17 completed runs** (16 full + 1 proof failure at `V_COPY_DELAY_DOTS = 4`).
- The 2-dot pipeline tests for `sprite0_hit` and `sprite_overflow` temporarily widened
  `sprite0_hit_pending` / `sprite_overflow_pending` from `bool` to `u8` (with matching 1-byte
  `out.push` / `get_u8` in `crates/ppu/src/state.rt`), then restored all files byte-for-byte.
  (An initial attempt for `sprite0_hit` 2-dot failed to compile because line 440 of
  `crates/ppu/src/lib.rt` and `put_u8` in `state.rt` were missed; the retry ran cleanly.)
- **Blocker at run 18 (VBL set dot = `2`):** `origin/main` advanced to `776d625`, adding binary
  GIF files in commit `a0d590b` (`docs/media/smb-1-1-bound.gif`, `docs/media/smb-1-1-physics.gif`,
  `docs/media/smb-8-4-axe.gif`). Because this worktree is based on `0791601` and `tools/prove.sh`
  runs `git diff --cached --numstat origin/main | awk '$1 == "-" { print $3 }'`, `tools/prove.sh`
  refused to publish with exit code 2 (treating those three GIFs as binary deletions relative to
  `origin/main`).
- **Not yet run** (due to the blocker above):
  - Remainder of Group 3 (`crates/ppu/src/timing.rt` & `lib.rt` / `sprites.rt`): VBL set dot `2`,
    VBL set scanline (`240`, `242`), VBL clear dot (`0`, `2`), VBL clear scanline, odd-frame
    skipped dot (`odd_skip_latched` at `338`, `skip_last_dot` at `339`), horizontal scroll copy
    (`257`), vertical scroll copy (`280–304`), sprite evaluation/fetch boundaries (`64`, `257`,
    `320`, `321`, `336`, `337`, `340`).
  - Group 4: `crates/nes/src/dma.rt` and DMC/OAM DMA cycle counts; CPU interrupt polling point
    (`crates/cpu`).
  - Group 5: `crates/apu` frame counter step cycles (`frame.rt`), the two `UNPINNED` length
    counter delays (`length.rt`), and `$4017` write delay (`frame.rt`).
  - Group 6: remaining `UNPINNED` marks (`crates/ppu/src/lib.rt:38` `PPUDATA_READ_DELAY_DOTS`,
    `crates/nes/src/lib.rt:52` `ane_magic`, PAL/Dendy constants in `clock.rt` and `timing.rt`,
    and the 6 marks in `crates/cart/src/board/`).

## `crates/` comment changes

None made. Every tested constant that is **not pinned** or **pinned one way** already carried
`UNPINNED` (or was already documented as non-exact for `lines_at`), and both constants that are
**pinned** both ways (`sprite0_hit` and `sprite_overflow` 1-dot pipelines) already had no
`UNPINNED` mark. No `UNPINNED` mark was removed.
