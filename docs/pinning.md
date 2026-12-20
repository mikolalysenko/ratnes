# Which timing constants the hardware tests actually pin

This file records the results of ±1 mutation experiments run via `tools/prove.sh --test pin`
against the checked executables, the full `nes-test-roms` suite, `AccuracyCoin`, and (after
the merge adding `--region pal`) the ten `pal_apu_tests` ROMs. Each run changed one constant
(plus its matching `specs/` entry when one exists), waited for the hosted job, and restored
the file byte-for-byte before the next run (`git diff --stat` checked to show only
`docs/pinning.md` between runs).

Synthetic unit tests and recorded probes in `tests/test_*.py` do **not** count as pinning a
hardware behaviour; they are listed separately below each hardware result.

## Summary of tested constants

| Group | File / location | Constant / behaviour | Value | Hardware source cited | One lower | One higher | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `crates/nes/src/clock.rt` | NTSC `read_at` | `5` | None cited (Mesen model) | `4`: pass | `6`: pass | **not pinned** |
| 1 | `crates/nes/src/clock.rt` | NTSC `write_at` | `7` | None cited (Mesen model) | `6`: pass | `8`: fail (5 HW; 5 synth) | **pinned one way** (≤ 7) |
| 1 | `crates/nes/src/clock.rt` | NTSC `lines_at` | `11` | `https://www.nesdev.org/wiki/CPU_interrupts` | `10`: pass | `12`: fail (13 HW; 4 synth) | **pinned one way** (≤ 11) |
| 2 | `crates/ppu/src/lib.rt` | `MASK_RENDER_DELAY_DOTS` | `2` | `https://www.nesdev.org/wiki/PPU_registers#PPUMASK` | `1`: fail (2 HW; 1 synth) | `3`: pass HW (1 synth) | **pinned one way** (≥ 2) |
| 2 | `crates/ppu/src/lib.rt` | `V_COPY_DELAY_DOTS` | `3` | `https://www.nesdev.org/wiki/PPU_scrolling#Register_controls` | `2`: fail (1 HW; 2 synth) | `4`: tied by proof | **pinned one way / tied by proof** |
| 2 | `crates/ppu/src/lib.rt` | `sprite0_hit` pipeline delay | `1` dot | `https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS` | `0`: fail (1 HW; 2 synth) | `2`: fail (3 HW; 3 synth) | **pinned** |
| 2 | `crates/ppu/src/sprites.rt` | `sprite_overflow` pipeline delay | `1` dot | `https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS`, `PPU_sprite_evaluation` | `0`: fail (1 HW) | `2`: fail (1 HW) | **pinned** |
| 2 | `crates/ppu/src/lib.rt` | `DEFAULT_LATCH_DECAY_DOTS` | `3_221_590` | `https://www.nesdev.org/wiki/PPU_registers` (`registers.rt`) | `3_221_589`: pass | `3_221_591`: pass | **not pinned** |
| 2 | `crates/ppu/src/lib.rt` | `PPUDATA_READ_COOLDOWN_DOTS` | `6` | `https://www.nesdev.org/wiki/PPU_registers#PPUDATA` | `5`: pass | `7`: tied by proof | **not pinned / tied by proof** |
| 2 | `crates/ppu/src/lib.rt` | `out_pipe` video output pipeline | `2` dots | `https://www.nesdev.org/wiki/PPU_rendering` | `1`: fail (1 HW; 2 synth) | `3`: fail (1 HW; 2 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag set dot | `1` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `0`: fail (9 HW; 3 synth) | `2`: fail (21 HW; 12 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag set scanline | `241` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `240`: fail (40 HW; 22 synth) | `242`: fail (40 HW; 15 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag clear dot | `1` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `0`: fail (8 HW; 3 synth) | `2`: fail (7 HW; 3 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | VBL flag clear scanline | `261` | `https://www.nesdev.org/wiki/PPU_frame_timing` | `260`: fail (9 HW; 3 synth) | `0` (wrap): fail (10 HW; 3 synth) | **pinned** |
| 3 | `crates/ppu/src/lib.rt` | `odd_skip_latched` dot | `338` | `https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames` | `337`: fail (2 HW; 1 synth) | `339`: fail (2 HW; 2 synth) | **pinned** |
| 3 | `crates/ppu/src/timing.rt` | `skip_last_dot` (`dots_per_line - 2`) | `339` | `https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames` | `338`: tied by proof | `340`: fail (12 HW; 4 synth) | **pinned one way / tied by proof** |
| 3 | `crates/ppu/src/lib.rt` | `copy_horizontal` dot | `257` | `https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline` | `256`: fail (1 HW; 1 synth) | `258`: pass | **pinned one way** (≥ 257) |
| 3 | `crates/ppu/src/lib.rt` | `copy_vertical` start dot | `280` | `https://www.nesdev.org/wiki/PPU_scrolling#During_dots_280_to_304_of_the_pre-render_scanline` | `279`: pass | `281`: pass | **not pinned** |
| 3 | `crates/ppu/src/lib.rt` | `copy_vertical` end dot | `304` | `https://www.nesdev.org/wiki/PPU_scrolling#During_dots_280_to_304_of_the_pre-render_scanline` | `303`: pass | `305`: pass | **not pinned** |
| 3 | `crates/ppu/src/lib.rt` | Sprite clear/eval boundary | `64` | `https://www.nesdev.org/wiki/PPU_sprite_evaluation` | `63`: fail (39 HW; 17 synth) | `65`: fail (39 HW; 17 synth) | **pinned** |
| 4 | `crates/nes/src/dma.rt` | Abort activates pending OAM branch | enabled | `https://www.nesdev.org/wiki/DMA` | disabled: pass | — | **not pinned** |
| 4 | `crates/nes/src/dma.rt` | `start_dmc_load` odd-cycle delay | `3` | `https://www.nesdev.org/wiki/DMA` | `2`: fail (3 HW) | `4`: pass | **pinned one way** (≥ 3) |
| 5 | `crates/apu/src/length.rt` | `halt_pending` 1-cycle delay | `1` cycle | `https://www.nesdev.org/wiki/APU_Length_Counter` | `0` (immediate): fail (1 HW) | not run | **pinned one way** (≥ 1) |
| 5 | `crates/apu/src/length.rt` | `flush_pending` `prev_counter == 0` guard | enabled | `https://www.nesdev.org/wiki/APU_Length_Counter` | removed: fail (1 HW; 1 synth) | — | **pinned** (behaviour) |
| 5 | `crates/apu/src/frame.rt` | `$4017` write delay (`odd_cycle ? 4 : 3`) | `3`/`4` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `2`/`3`: fail (17 HW; 11 synth) | `4`/`5`: tied by proof | **pinned one way / tied by proof** |
| 5 | `crates/apu/src/frame.rt` | NTSC frame counter step 1 | `7457` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `7456`: pass HW (1 synth) | `7458`: pass HW (1 synth) | **not pinned** |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter step 1 | `8313` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `8312`: pass HW (1 synth) | `8314`: pass HW (1 synth) | **not pinned** |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter step 2 | `16627` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `16626`: fail (4 HW; 1 synth) | `16628`: fail (4 HW; 1 synth) | **pinned** |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter step 3 | `24939` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `24938`: pass HW (1 synth) | `24940`: pass HW (1 synth) | **not pinned** |
| PAL | `crates/apu/src/frame.rt` | PAL frame counter IRQ set 1 | `33252` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `33251`: fail (6 HW; 1 synth) | collides with `33253` | **pinned one way** (≥ 33252) |
| PAL | `crates/apu/src/frame.rt` | PAL 5-step half-frame | `41565` | `https://www.nesdev.org/wiki/APU_Frame_Counter` | `41564`: fail (1 HW; 1 synth) | collides with `41566` | **pinned one way** (≥ 41565) |
| PAL | `crates/apu/src/noise.rt` | `NOISE_PERIOD_PAL[0]` | `4` | `https://www.nesdev.org/wiki/APU_Noise` | `3`: pass | `5`: pass | **not pinned** |
| PAL | `crates/apu/src/noise.rt` | `NOISE_PERIOD_PAL[8]` | `188` | `https://www.nesdev.org/wiki/APU_Noise` | `187`: pass | `189`: pass | **not pinned** |
| PAL | `crates/apu/src/noise.rt` | `NOISE_PERIOD_PAL[15]` | `3778` | `https://www.nesdev.org/wiki/APU_Noise` | `3777`: pass | `3779`: pass | **not pinned** |
| PAL | `crates/apu/src/dmc.rt` | `DMC_RATE_PAL[0]` | `398` | `https://www.nesdev.org/wiki/APU_DMC` | `397`: pass | `399`: pass | **not pinned** |
| PAL | `crates/apu/src/dmc.rt` | `DMC_RATE_PAL[8]` | `176` | `https://www.nesdev.org/wiki/APU_DMC` | `175`: pass | `177`: pass | **not pinned** |
| PAL | `crates/apu/src/dmc.rt` | `DMC_RATE_PAL[15]` | `50` | `https://www.nesdev.org/wiki/APU_DMC` | `49`: pass HW (1 synth) | `51`: pass HW (1 synth) | **not pinned** |
| 6 | `crates/ppu/src/lib.rt` | `PPUDATA_READ_DELAY_DOTS` | `6` | `https://www.nesdev.org/wiki/PPU_rendering` | `5`: pass HW (1 synth) | `7`: tied by proof | **not pinned / tied by proof** |
| 6 | `crates/nes/src/lib.rt` | `ane_magic` | `0xEE` | `https://www.nesdev.org/wiki/CPU_unofficial_opcodes` | `0xED`: pass | `0xEF`: pass | **not pinned** |
| 6 | `crates/cart/src/board/axrom.rt` | `Axrom::new` submapper 0 `bus_conflicts` | `false` (`== 2`) | `https://www.nesdev.org/wiki/AxROM` | flipped (`!= 1`): pass HW (1 synth) | — | **not pinned** |
| 6 | `crates/cart/src/board/cnrom.rt` | `Cnrom::new` submapper 0 `bus_conflicts` | `true` (`!= 1`) | `https://www.nesdev.org/wiki/CNROM` | flipped (`== 2`): pass HW (1 synth) | — | **not pinned** |
| 6 | `crates/cart/src/board/uxrom.rt` | `Uxrom::new` submapper 0 `bus_conflicts` | `true` (`!= 1`) | `https://www.nesdev.org/wiki/UxROM` | flipped (`== 2`): pass HW (1 synth) | — | **not pinned** |
| 6 | `crates/cart/src/board/mmc1.rt` | `Mmc1::new` power-on `control` | `0x0C` | `https://www.nesdev.org/wiki/MMC1` | `0x0B`: pass HW (2 synth) | `0x0D`: pass | **not pinned** |
| 6 | `crates/cart/src/board/mmc1.rt` | `Mmc1::prg_ram_enabled` (bit 4 gate) | enabled (MMC1B/C) | `https://www.nesdev.org/wiki/MMC1` | `true` (MMC1A): pass HW (1 synth) | — | **not pinned** |

## Detailed failure lists

- **NTSC `write_at = 8`** (`crates/nes/src/clock.rt`):
  - blargg: `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`fail 02`)
  - pictures: `nmi_sync/demo_ntsc.nes` (shifted 3 px right instead of 2 px), `scanline-a1/scanline.nes`, `scanline/scanline.nes` (frame 121: 28 err px instead of 10)
  - synthetic: `probe:p04_ppumask_off`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`
- **NTSC `lines_at = 12`** (`crates/nes/src/clock.rt`):
  - AccuracyCoin: `PPU VBlank Timing / NMI at VBlank end` (`fail 1`)
  - blargg: `cpu_interrupts_v2/cpu_interrupts.nes` (`fail 01`), `cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes` (`fail 01`), `mmc3_test/4-scanline_timing.nes` (`fail 02` vs `fail 0C`), `mmc3_test_2/rom_singles/4-scanline_timing.nes` (`fail 02` vs `fail 0C`), `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/06-suppression.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes` (`fail 01`), `ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes` (`fail 01`)
  - onscreen: `vbl_nmi_timing/5.nmi_suppression.nes` (`FAILED #6`), `vbl_nmi_timing/6.nmi_disable.nes` (`FAILED #4`), `vbl_nmi_timing/7.nmi_timing.nes` (`FAILED #4`)
  - synthetic: `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p05_nmi_enable_delay`
- **`MASK_RENDER_DELAY_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `1`: AccuracyCoin: `Advanced Background Evaluation / BG Serial In` (`fail 2`), `Advanced Sprite Evaluation / Frozen OAM2 Increment` (`fail 2`); synthetic: `probe:p04_ppumask_off`
  - At `3`: hardware tests all pass; synthetic: `probe:p04_ppumask_off`
- **`V_COPY_DELAY_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `2`: AccuracyCoin: `Advanced Background Evaluation / Hybrid Addresses` (`fail 2`); synthetic: `test_hybrid_address_nt_fetch_uses_new_high_and_old_low`, `probe:p14_v_copy_delay`
  - At `4`: tied by proof to `Ppu::v_copy_delay_ok: { v_copy_delay ≤ 3 }` (`registers-write_addr`, `state-load_regs_and_flags`)
- **`sprite0_hit` pipeline** (`crates/ppu/src/lib.rt`):
  - At `0` dots: AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`); synthetic: `test_sprite0_hit_exact_dot_and_behind_bg`, `probe:p03_sprite0_hit`
  - At `2` dots: AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`); onscreen: `sprite_hit_tests_2005.10.05/09.timing_basics.nes` (`FAILED #3`), `sprite_hit_tests_2005.10.05/10.timing_order.nes` (`FAILED #3`); synthetic: `test_sprite0_hit_exact_dot_and_behind_bg`, `test_sprite0_hit_suppressed_at_x255_and_left_edge`, `probe:p03_sprite0_hit`
- **`sprite_overflow` pipeline** (`crates/ppu/src/sprites.rt`):
  - At `0` dots and `2` dots: AccuracyCoin: `Sprite Evaluation / $2002 flag timing` (`fail 2`)
- **`PPUDATA_READ_COOLDOWN_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `5`: all proofs and tests pass
  - At `7`: tied by proof to `Ppu::ppudata_read_cooldown_ok: { ppudata_read_cooldown ≤ 6 }` (`registers-read_data`, `state-load_regs_and_flags`)
- **`out_pipe` video output pipeline** (`crates/ppu/src/lib.rt`):
  - At `1` dot: pictures: `nmi_sync/demo_ntsc.nes` (`y=121` at `x=81..82`, 1 px right); synthetic: `test_greyscale_emphasis_and_backdrop_hack`, `test_video_output_pipe_delays_grayscale_two_dots`
  - At `3` dots: pictures: `nmi_sync/demo_ntsc.nes` (`y=121` at `x=79..80`, -1 px); synthetic: same two `test_ppu.py` tests
- **VBL flag set dot** (`crates/ppu/src/lib.rt`, keeping `vblanks += 1` at `(241, 1)`):
  - At `0`: blargg: `cpu_interrupts_v2/cpu_interrupts.nes`, `cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/05-nmi_timing.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes`; onscreen: `vbl_nmi_timing/5.nmi_suppression.nes`, `vbl_nmi_timing/6.nmi_disable.nes`, `vbl_nmi_timing/7.nmi_timing.nes`; synthetic: `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p05_nmi_enable_delay`
  - At `2`: AccuracyCoin: `Advanced Background Evaluation / ALE + Read`, `PPU Misc. / $2007 Stress Test`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank beginning`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg: `mmc3_test/4-scanline_timing.nes`, `mmc3_test_2/rom_singles/4-scanline_timing.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen: `vbl_nmi_timing/2.vbl_timing.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`, `vbl_nmi_timing/5.nmi_suppression.nes`; pictures: `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes`; synthetic: `test_2002_vblank_race_conditions`, `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_off`, `probe:p05_nmi_enable_delay`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p17_mid_2000_nt`
- **VBL flag set scanline** (`crates/ppu/src/lib.rt`, keeping `vblanks += 1` at `(241, 1)`):
  - At `240`: AccuracyCoin (20): `Advanced Background Evaluation / ALE + Read`, `Advanced Background Evaluation / Stale BG Shift Registers`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Advanced Sprite Evaluation / Misaligned OAM2 Address`, `Advanced Sprite Evaluation / Sprites On Scanline 0`, `Advanced Sprite Evaluation / Stale Sprite Shift Regs`, `PPU Misc. / $2007 Stress Test`, `PPU Misc. / Address $2004 behavior`, `PPU Misc. / Rendering Flag Behavior`, `PPU VBlank Timing / NMI Control`, `PPU VBlank Timing / NMI Suppression`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank beginning`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`, `Sprite Evaluation / Arbitrary Sprite zero`, `Sprite Evaluation / Misaligned OAM behavior`, `Sprite Evaluation / OAM Corruption`, `Sprite Evaluation / Sprite 0 Hit behavior`, `Sprite Evaluation / Suddenly Resize Sprite`; blargg (8): `mmc3_test/4-scanline_timing.nes`, `mmc3_test_2/rom_singles/4-scanline_timing.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen (9): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `mmc3_irq_tests/4.Scanline_timing.nes`, `sprite_hit_tests_2005.10.05/09.timing_basics.nes`, `sprite_hit_tests_2005.10.05/10.timing_order.nes`, `sprite_overflow_tests/3.Timing.nes`, `vbl_nmi_timing/2.vbl_timing.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`, `vbl_nmi_timing/5.nmi_suppression.nes`; pictures (3): `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes`; synthetic (22): `test_fm2_playback_drops_lead_frame_and_reports_count`, `test_movie_inputs_arrive_in_right_frames_and_stops_at_end`, `test_step_n_equals_single_steps`, `test_2002_vblank_race_conditions`, `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_on`, `probe:p04_ppumask_off`, `probe:p05_nmi_enable_delay`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p16_smb_sprite0_poll`, `probe:p17_mid_2000_nt`, `test_avoid_trap_finds_longer_path_and_deduplicates`, `test_beam_dead_end_narrow_misses_wider_finds_and_replays`, `test_hold_partial_goal_movie_and_exhaustive_claim`, `test_shortest_path_direct_and_replay`, `test_press_and_ram_splits_and_intervals`
  - At `242`: AccuracyCoin (18): `Advanced Background Evaluation / ALE + Read`, `Advanced Background Evaluation / BG Serial In`, `Advanced Background Evaluation / Hybrid Addresses`, `Advanced Background Evaluation / Stale BG Shift Registers`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Advanced Sprite Evaluation / Misaligned OAM2 Address`, `Advanced Sprite Evaluation / Sprites On Scanline 0`, `Advanced Sprite Evaluation / Stale Sprite Shift Regs`, `PPU Misc. / $2004 Stress Test`, `PPU Misc. / Rendering Flag Behavior`, `PPU Misc. / t Register Quirks`, `PPU VBlank Timing / NMI Suppression`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank beginning`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`, `Sprite Evaluation / Sprite 0 Hit behavior`, `Sprite Evaluation / Suddenly Resize Sprite`; blargg (8): `mmc3_test/4-scanline_timing.nes`, `mmc3_test_2/rom_singles/4-scanline_timing.nes`, `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/06-suppression.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen (11): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `mmc3_irq_tests/4.Scanline_timing.nes`, `sprite_hit_tests_2005.10.05/09.timing_basics.nes`, `sprite_hit_tests_2005.10.05/10.timing_order.nes`, `sprite_hit_tests_2005.10.05/11.edge_timing.nes`, `sprite_overflow_tests/3.Timing.nes`, `sprite_overflow_tests/5.Emulator.nes`, `vbl_nmi_timing/2.vbl_timing.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`, `vbl_nmi_timing/5.nmi_suppression.nes`; pictures (3): `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes`; synthetic (15): `test_2002_vblank_race_conditions`, `test_vblank_and_nmi_exact_dots`, `probe:p01_vbl_set`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_on`, `probe:p04_ppumask_off`, `probe:p05_nmi_enable_delay`, `probe:p06_odd_frame`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p16_smb_sprite0_poll`, `probe:p17_mid_2000_nt`, `test_run_writes_state_and_key`
- **VBL flag clear dot** (`crates/ppu/src/lib.rt`):
  - At `0`: AccuracyCoin (3): `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (1): `vbl_nmi_timing/4.vbl_clear_timing.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
  - At `2`: AccuracyCoin (3): `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (1): `vbl_nmi_timing/4.vbl_clear_timing.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
- **VBL flag clear scanline** (`crates/ppu/src/lib.rt`):
  - At `260`: AccuracyCoin (3): `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (2): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
  - At `0` (wrapped past `261`): AccuracyCoin (4): `PPU VBlank Timing / NMI Control`, `PPU VBlank Timing / NMI at VBlank end`, `PPU VBlank Timing / VBlank end`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/03-vbl_clear_time.nes`, `ppu_vbl_nmi/rom_singles/07-nmi_on_timing.nes`; onscreen (2): `blargg_ppu_tests_2005.09.15b/vbl_clear_time.nes`, `vbl_nmi_timing/4.vbl_clear_timing.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (3): `test_vblank_and_nmi_exact_dots`, `probe:p02_vbl_clear`, `probe:p05_nmi_enable_delay`
- **`odd_skip_latched` dot** (`crates/ppu/src/lib.rt`):
  - At `337`: blargg: `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`, `10-even_odd_timing Failed #2`), `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`fail 02`); synthetic: `probe:p06_odd_frame`
  - At `339`: blargg: `ppu_vbl_nmi/ppu_vbl_nmi.nes` (`fail 01`, `10-even_odd_timing Failed #3`), `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes` (`fail 03`); synthetic: `test_odd_frame_skip_latched_at_dot_338`, `probe:p06_odd_frame`
- **`skip_last_dot`** (`crates/ppu/src/timing.rt`):
  - At `338` (`dots_per_line - 3`): tied by proof to `timing-advance_dot` `ensures step`
  - At `340` (`dots_per_line - 1`, disables skip): AccuracyCoin (4): `Advanced Background Evaluation / BG Serial In`, `Advanced Background Evaluation / Hybrid Addresses`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Sprite Evaluation / $2002 flag timing`; blargg (3): `ppu_vbl_nmi/ppu_vbl_nmi.nes`, `ppu_vbl_nmi/rom_singles/09-even_odd_frames.nes`, `ppu_vbl_nmi/rom_singles/10-even_odd_timing.nes`; onscreen (2): `vbl_nmi_timing/1.frame_basics.nes`, `vbl_nmi_timing/3.even_odd_frames.nes`; pictures (3): `nmi_sync/demo_ntsc.nes`, `scanline-a1/scanline.nes`, `scanline/scanline.nes` (flipped to pass); synthetic (4): `test_ppu_rendering_scroll_8x16_odd_skip_and_controllers`, `test_odd_frame_skip_latched_at_dot_338`, `test_odd_frame_skip_when_rendering_on`, `probe:p06_odd_frame`
- **`copy_horizontal` dot** (`crates/ppu/src/lib.rt`):
  - At `256`: AccuracyCoin: `PPU Misc. / $2007 Stress Test` (`fail 2`); synthetic: `probe:p17_mid_2000_nt`
  - At `258`: all proofs and tests pass
- **Sprite clear/eval boundary `64`** (`crates/ppu/src/lib.rt`):
  - At `63` and `65` (identical failure set): AccuracyCoin (22): `Advanced Background Evaluation / ALE + Read`, `Advanced Background Evaluation / Attributes As Tiles`, `Advanced Background Evaluation / BG Serial In`, `Advanced Background Evaluation / Hybrid Addresses`, `Advanced Background Evaluation / Stale BG Shift Registers`, `Advanced Sprite Evaluation / Frozen OAM2 Increment`, `Advanced Sprite Evaluation / Misaligned OAM2 Address`, `Advanced Sprite Evaluation / Sprites On Scanline 0`, `Advanced Sprite Evaluation / Stale Sprite Shift Regs`, `PPU Misc. / $2004 Stress Test`, `PPU Misc. / $2007 read w/ rendering`, `PPU Misc. / Address $2004 behavior`, `PPU Misc. / INC $4014`, `PPU Misc. / Rendering Flag Behavior`, `PPU Misc. / t Register Quirks`, `Sprite Evaluation / $2002 flag timing`, `Sprite Evaluation / Arbitrary Sprite zero`, `Sprite Evaluation / Misaligned OAM DMA`, `Sprite Evaluation / Misaligned OAM behavior`, `Sprite Evaluation / Sprite 0 Hit behavior`, `Sprite Evaluation / Sprite overflow behavior`, `Sprite Evaluation / Suddenly Resize Sprite`; blargg (1): `ppu_read_buffer/test_ppu_read_buffer.nes`; onscreen (15): `sprite_hit_tests_2005.10.05/01.basics.nes`–`10.timing_order.nes`, `sprite_overflow_tests/1.Basics.nes`–`5.Emulator.nes`; pictures (1): `nmi_sync/demo_ntsc.nes`; synthetic (17): `test_arbitrary_sprite_zero_and_misaligned_oam_realign`, `test_misaligned_oam2_address_and_frozen_overflow`, `test_stale_sprite_counters_tick_during_fblank_and_dot339_reset`, `test_8x16_sprites`, `test_8x8_sprites_flips_priority_and_clipping`, `test_sprite0_hit_exact_dot_and_behind_bg`, `test_sprite0_hit_suppressed_at_x255_and_left_edge`, `test_sprite_overflow_and_diagonal_bug`, `probe:p02_vbl_clear`, `probe:p03_sprite0_hit`, `probe:p04_ppumask_on`, `probe:p04_ppumask_off`, `probe:p09_scroll_write_at`, `probe:p09b_scroll_write_off`, `probe:p14_v_copy_delay`, `probe:p16_smb_sprite0_poll`, `probe:p17_mid_2000_nt`
- **`start_dmc_load` odd-cycle delay** (`crates/nes/src/dma.rt`):
  - At `2`: AccuracyCoin: `APU Registers and DMA tests / DMA + $2002 Read` (`fail 2`), `APU Registers and DMA tests / Implicit DMA Abort` (`fail 2`), `CPU Behavior 2 / DMA Landing on Write` (`fail 7`)
  - At `4`: all proofs and tests pass
- **`halt_pending` 1-cycle delay** (`crates/apu/src/length.rt`):
  - At `0` (immediate): onscreen: `blargg_apu_2005.07.30/10.len_halt_timing.nes` (`fail $03`)
- **`flush_pending` `prev_counter == 0` guard** (`crates/apu/src/length.rt`):
  - Removed: onscreen: `blargg_apu_2005.07.30/11.len_reload_timing.nes` (`fail $04`); synthetic: `test_reload_race_with_half_frame_clock`
- **`$4017` write delay `odd_cycle ? 4 : 3`** (`crates/apu/src/frame.rt`):
  - At `2`/`3`: AccuracyCoin (3): `APU Tests / Frame Counter 4-step`, `APU Tests / Frame Counter 5-step`, `APU Tests / Frame Counter IRQ`; blargg (8): `apu_test/apu_test.nes`, `apu_test/rom_singles/4-jitter.nes`, `apu_test/rom_singles/5-len_timing.nes`, `apu_test/rom_singles/6-irq_flag_timing.nes`, `cpu_interrupts_v2/cpu_interrupts.nes`, `cpu_interrupts_v2/rom_singles/3-nmi_and_irq.nes`, `cpu_interrupts_v2/rom_singles/4-irq_and_dma.nes`, `cpu_interrupts_v2/rom_singles/5-branch_delays_irq.nes`; onscreen (6): `blargg_apu_2005.07.30/04.clock_jitter.nes`, `05.len_timing_mode0.nes`, `06.len_timing_mode1.nes`, `07.irq_flag_timing.nes`, `08.irq_timing.nes`, `10.len_halt_timing.nes`; synthetic (11): `test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq`, `test_4017_write_delay_both_parities`, `test_ntsc_4step_exact_timings`, `test_ntsc_5step_exact_timings`, `test_pal_4step_exact_timings`, `test_pal_5step_exact_timings`, `test_reload_race_with_half_frame_clock`, `test_32_steps_at_exact_period`, `probe:p07_frame_irq_inhibit`, `probe:p08_4017_parity`, `probe:p13_len_halt_reload`
  - At `4`/`5`: tied by proof to `FrameCounter::pending_delay_bound: { pending_delay ≤ 4 }` (`frame-impl-FrameCounter-write`)
- **`DMC_RATE_PAL[15]` `50`** (`crates/apu/src/dmc.rt`):
  - At `49` and `51`: hardware tests all pass (including `pal_apu_tests`); synthetic: `test_apu.py::test_short_sample_playback_and_rate_tables`
- **PAL 5-step half-frame `41565`** (`crates/apu/src/frame.rt`):
  - At `41564`: onscreen: `pal_apu_tests/06.len_timing_mode1.nes` (`FAILED: #4`); synthetic: `test_apu.py::test_pal_5step_exact_timings`
- **PAL frame counter IRQ set 1 `33252`** (`crates/apu/src/frame.rt`):
  - At `33251`: onscreen: `pal_apu_tests/04.clock_jitter.nes` (`FAILED: #2`), `05.len_timing_mode0.nes` (`FAILED: #5`), `06.len_timing_mode1.nes` (`FAILED: #5`), `07.irq_flag_timing.nes` (`FAILED: #2`), `10.len_halt_timing.nes` (`FAILED: #5`), `11.len_reload_timing.nes` (`FAILED: #3`); synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **PAL frame counter step 3 `24939`** (`crates/apu/src/frame.rt`):
  - At `24938` and `24940`: hardware tests all pass (including `pal_apu_tests`); synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **PAL frame counter step 2 `16627`** (`crates/apu/src/frame.rt`):
  - At `16626` (`FAILED: #2`) and `16628` (`FAILED: #3`): onscreen: `pal_apu_tests/05.len_timing_mode0.nes`, `06.len_timing_mode1.nes`, `10.len_halt_timing.nes`, `11.len_reload_timing.nes`; synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **PAL frame counter step 1 `8313`** (`crates/apu/src/frame.rt`):
  - At `8312` and `8314`: hardware tests all pass (including `pal_apu_tests`); synthetic: `test_apu.py::test_pal_4step_exact_timings`
- **NTSC frame counter step 1 `7457`** (`crates/apu/src/frame.rt`):
  - At `7456` and `7458`: hardware tests all pass; synthetic: `test_ntsc_4step_exact_timings`
- **`Mmc1::prg_ram_enabled`** (`crates/cart/src/board/mmc1.rt`):
  - Always `true` (MMC1A): hardware tests all pass; synthetic: `test_cart.py::test_mmc1_shift_register_modes_mirroring_and_ram`
- **`Mmc1::new` power-on `control`** (`crates/cart/src/board/mmc1.rt`):
  - At `0x0B`: hardware tests all pass; synthetic: `test_cart.py::test_mmc1_consecutive_write_and_bit7_reset`, `test_cart.py::test_mmc1_shift_register_modes_mirroring_and_ram`
- **`Uxrom::new` submapper 0 `bus_conflicts`** (`crates/cart/src/board/uxrom.rt`):
  - Flipped (`false` for submapper 0): hardware tests all pass; synthetic: `test_cart.py::test_uxrom_banking_and_bus_conflicts (submapper=0)`
- **`Cnrom::new` submapper 0 `bus_conflicts`** (`crates/cart/src/board/cnrom.rt`):
  - Flipped (`false` for submapper 0): hardware tests all pass; synthetic: `test_cart.py::test_cnrom_banking_and_bus_conflicts (submapper=0)`
- **`Axrom::new` submapper 0 `bus_conflicts`** (`crates/cart/src/board/axrom.rt`):
  - Flipped (`true` for submapper 0): hardware tests all pass; synthetic: `test_cart.py::test_axrom_banking_mirroring_and_bus_conflicts (submapper=0)`
- **`PPUDATA_READ_DELAY_DOTS`** (`crates/ppu/src/lib.rt`):
  - At `5`: hardware tests all pass; synthetic: `test_ale_read_conflict_fills_buffer_and_holds_latch`
  - At `7`: tied by proof to `Ppu::ppudata_read_pending_ok: { ppudata_read_pending ≤ 6 }` (`registers-read_data`, `state-load_regs_and_flags`)

## Constants to check against Super Mario Bros.

Because the published Super Mario Bros. replay is not part of the hosted job, these constants
that came out **not pinned** or **pinned one way** are listed with the passing mutation
direction(s) to check whether SMB still reaches the ending:

- `crates/nes/src/clock.rt` NTSC `read_at` (`5`): check `4` and `6`
- `crates/nes/src/clock.rt` NTSC `write_at` (`7`): check `6`
- `crates/nes/src/clock.rt` NTSC `lines_at` (`11`): check `10`
- `crates/ppu/src/lib.rt` `MASK_RENDER_DELAY_DOTS` (`2`): check `3`
- `crates/ppu/src/lib.rt` `DEFAULT_LATCH_DECAY_DOTS` (`3_221_590`): check `3_221_589` and `3_221_591`
- `crates/ppu/src/lib.rt` `PPUDATA_READ_COOLDOWN_DOTS` (`6`): check `5`
- `crates/ppu/src/lib.rt` `copy_horizontal` dot (`257`): check `258`
- `crates/ppu/src/lib.rt` `copy_vertical` start dot (`280`): check `279` and `281`
- `crates/ppu/src/lib.rt` `copy_vertical` end dot (`304`): check `303` and `305`
- `crates/nes/src/dma.rt` abort activates pending OAM branch: check disabled
- `crates/nes/src/dma.rt` `start_dmc_load` odd-cycle delay (`3`): check `4`
- `crates/apu/src/frame.rt` NTSC frame counter step 1 (`7457`): check `7456` and `7458`
- `crates/nes/src/lib.rt` `ane_magic` (`0xEE`): check `0xED` and `0xEF`
- `crates/ppu/src/lib.rt` `PPUDATA_READ_DELAY_DOTS` (`6`): check `5`

## Notes on experiment execution

- **79 completed runs** logged (`run_01`–`run_17` in pass 1; `f01`–`f34` in pass 2; `g01`–`g08` and `p01`–`p20` in pass 3).
- Every mutation was restored byte-for-byte after its run (`git diff --stat` checked to show only `docs/pinning.md` between runs).
- Temporary multi-line edits for 2-dot sprite flag pipelines (`sprite0_hit_pending`, `sprite_overflow_pending`) and 3-dot `out_pipe` also updated `crates/ppu/src/state.rt` and were restored byte-for-byte.
- `run_02_read_at_6.log` hit a transient GitHub API 403 during polling; run `50551729400` was checked directly and returned `completed success`.

## `crates/` comment changes

No `crates/` files were edited in this branch; recommended updates for maintainers:

- **Remove `UNPINNED` (pinned both ways):** none of the `UNPINNED` constants tested so far are pinned both ways.
  - Note: `crates/apu/src/length.rt` (`halt_pending` at line 24, `flush_pending` at line 96) now have hardware test coverage (`10.len_halt_timing.nes` fails without the `halt_pending` delay; `11.len_reload_timing.nes` fails without the `prev_counter == 0` guard).
- **Add `UNPINNED` (not pinned or pinned one way, currently lacking `UNPINNED`):**
  - `crates/ppu/src/lib.rt`: `PPUDATA_READ_COOLDOWN_DOTS` (currently says "Pinned by `dmc_dma_during_read4/double_2007_read.nes`", but `5` passes all tests and `7` is only tied by proof).
  - `crates/ppu/src/lib.rt`: `copy_horizontal` dot `257` (`258` passes).
  - `crates/ppu/src/lib.rt`: `copy_vertical` dots `280–304` (`279`, `281`, `303`, `305` all pass).
  - `crates/ppu/src/timing.rt`: `skip_last_dot` `339` (`338` is only tied by proof).
  - `crates/nes/src/dma.rt`: `start_dmc_load` odd-cycle delay `3` (`4` passes).
  - `crates/apu/src/frame.rt`: `$4017` write delay `3`/`4` (`4`/`5` is only tied by proof).
  - `crates/apu/src/frame.rt`: NTSC frame counter step 1 `7457` (`7456` and `7458` pass all hardware tests).
  - `crates/apu/src/frame.rt`: PAL frame counter step 1 `8313` (`8312` and `8314` pass all hardware tests).
  - `crates/apu/src/frame.rt`: PAL frame counter step 3 `24939` (`24938` and `24940` pass all hardware tests).
  - `crates/apu/src/frame.rt`: PAL frame counter IRQ set 1 `33252` (pinned one way, ≥ 33252; `33253` collides with the next arm).
  - `crates/apu/src/frame.rt`: PAL 5-step half-frame `41565` (pinned one way, ≥ 41565; `41566` collides with the next arm).
  - `crates/apu/src/noise.rt`: `NOISE_PERIOD_PAL` entries `[0]` (`4`), `[8]` (`188`), and `[15]` (`3778`) (`±1` all pass every proof and test; `test_noise_period_tables_ntsc_and_pal` only checks indices 2 and 9).
  - `crates/apu/src/dmc.rt`: `DMC_RATE_PAL` entries `[0]` (`398`), `[8]` (`176`), and `[15]` (`50`) (`±1` all pass every hardware test; only index 15 is checked by synthetic `test_short_sample_playback_and_rate_tables`).

## Not yet run

- PAL and Dendy rows of `crates/ppu/src/timing.rt`, `crates/ppu/specs/Timing.antt`, and `crates/nes/src/clock.rt`: not run, pending #28.
- PAL frame counter steps `33253`, `33254`, and `41566` in `crates/apu/src/frame.rt`: upper/lower mutations collide with adjacent match arms or `FrameCounter::cycle_bound`.
- Remaining PAL APU table entries (`NOISE_PERIOD_PAL` and `DMC_RATE_PAL` other than first `[0]`, middle `[8]`, and last `[15]`).
- NTSC frame counter steps other than step 1 (`7457`), remaining `crates/nes/src/dma.rt` delays (`enable_delay`, `disable_delay`, `after_load`), CPU interrupt polling constants, and `halt_pending` delay > 1 cycle in `crates/apu/src/length.rt`.
